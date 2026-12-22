import asyncio
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from starlette.concurrency import run_in_threadpool

from app.answers import router as answer_router
from app.auth import current_user, router as auth_router, same_origin
from app.retrieval import router as retrieval_router
from app.sources import UPLOAD_DIRECTORY, router as source_router
from app.document_library import router as library_router, sweep_file_deletions
from app.extraction import extract_sections
from app.database import create_document_record, initialize_database


def load_local_settings():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", encoding="utf-8-sig")
    if os.name == "nt" and not os.getenv("GEMINI_API_KEY", "").strip():
        # A terminal opened before the user saved the key can have a stale environment.
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as settings:
                key, kind = winreg.QueryValueEx(settings, "GEMINI_API_KEY")
        except OSError:
            return
        if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) and key.strip():
            os.environ["GEMINI_API_KEY"] = key.strip()


load_local_settings()


MAX_UPLOAD_SIZE = 20 * 1024 * 1024  # 20 MiB
READ_CHUNK_SIZE = 1024 * 1024  # Read at most 1 MiB at a time.
SUPPORTED_TYPES = {
    ".pdf": (b"%PDF-", "PDF"),
    ".docx": (b"PK\x03\x04", "DOCX"),
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_database()
    cleanup_task = asyncio.create_task(sweep_file_deletions())
    try:
        yield
    finally:
        cleanup_task.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup_task


app = FastAPI(title="Document Intelligence API", lifespan=lifespan)

app.include_router(retrieval_router)
app.include_router(answer_router)
app.include_router(auth_router)
app.include_router(source_router)
app.include_router(library_router)

# Vite may be opened using either hostname during local development.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def safe_auth_validation(request: Request, error: RequestValidationError):
    if request.url.path in {"/api/auth/signup", "/api/auth/login"}:
        # Validation errors can otherwise echo parts of the submitted credentials.
        return JSONResponse({"detail": "Enter a username and password."}, status_code=422)
    return await request_validation_exception_handler(request, error)


@app.middleware("http")
async def disable_api_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "document-intelligence-api"}


@app.post("/api/documents", status_code=201, dependencies=[Depends(same_origin)])
async def upload_document(file: UploadFile = File(...), user: dict = Depends(current_user)):
    """Accept a PDF or DOCX, save it, and create its SQLite metadata record."""
    temporary_path = None
    saved_path = None

    try:
        # Keep only the supplied name for display; never use it as a disk path.
        original_filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
        if not original_filename:
            raise HTTPException(
                status_code=400, detail="Choose a PDF or DOCX file."
            )

        file_extension = Path(original_filename).suffix.lower()
        file_type = SUPPORTED_TYPES.get(file_extension)
        if file_type is None:
            raise HTTPException(
                status_code=415,
                detail="This upload endpoint accepts PDF and DOCX files only.",
            )

        expected_signature, display_type = file_type
        # Client-provided MIME types can be spoofed, so check the opening bytes too.
        signature = await file.read(8)
        if not signature.startswith(expected_signature):
            raise HTTPException(
                status_code=400,
                detail=f"The file content does not look like a {display_type} file.",
            )
        await file.seek(0)

        UPLOAD_DIRECTORY.mkdir(parents=True, exist_ok=True)
        stored_filename = f"{uuid4().hex}{file_extension}"
        temporary_path = UPLOAD_DIRECTORY / f"{stored_filename}.part"
        saved_path = UPLOAD_DIRECTORY / stored_filename
        size_bytes = 0

        # Stream in chunks so the app does not copy the whole file into memory.
        with temporary_path.open("xb") as destination:
            while chunk := await file.read(READ_CHUNK_SIZE):
                size_bytes += len(chunk)
                if size_bytes > MAX_UPLOAD_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="File is too large. The limit is 20 MiB.",
                    )
                destination.write(chunk)

        sections = await run_in_threadpool(extract_sections, temporary_path, file_extension)
        temporary_path.replace(saved_path)
        document_id, chunk_count = await run_in_threadpool(
            create_document_record,
            filename=original_filename,
            stored_filename=stored_filename,
            size_bytes=size_bytes,
            sections=sections,
            owner_id=user['id'],
        )

        return {
            "id": document_id,
            "filename": original_filename,
            "file_type": display_type,
            "size_bytes": size_bytes,
            "status": "extracted",
            "section_count": len(sections),
            "chunk_count": chunk_count,
            "preview": {"source": sections[0][0], "text": sections[0][2][:500]},
        }

    except HTTPException:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        if saved_path is not None:
            saved_path.unlink(missing_ok=True)
        raise
    except Exception as error:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        if saved_path is not None:
            saved_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=500, detail="Could not save the uploaded document."
        ) from error
    finally:
        await file.close()
