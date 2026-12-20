"""Resolve a citation to the original PDF or extracted Word section."""
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import pymupdf
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from app import database
from app.auth import owned_document, same_origin

router = APIRouter()
UPLOAD_DIRECTORY = Path(__file__).resolve().parents[1] / "storage" / "uploads"


@router.get("/api/documents/{document_id}/sources/{section_id}")
def citation_source(section_id: int, document_id: int = Depends(owned_document)):
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        db.row_factory = sqlite3.Row
        source = db.execute("""
            SELECT d.filename, c.id, c.chunk_index, c.source_label, c.page_number, c.text
            FROM chunks c JOIN documents d ON d.id = c.document_id
            WHERE d.id = ? AND c.id = ?
        """, (document_id, section_id)).fetchone()
        if source is None:
            raise HTTPException(404, "This citation does not belong to that document.")
        pdf = source["page_number"] is not None
        if pdf:
            sections = [source]
        else:
            sections = list(db.execute("""
                SELECT id, source_label, text FROM chunks
                WHERE document_id = ? AND chunk_index BETWEEN ? AND ?
                ORDER BY chunk_index
            """, (document_id, source["chunk_index"] - 1, source["chunk_index"] + 1)))
        return {
            "filename": source["filename"],
            "kind": "pdf" if pdf else "docx",
            "page_number": source["page_number"],
            "section_id": source["id"],
            "source_label": source["source_label"],
            "sections": [
                {"id": row["id"], "label": row["source_label"], "text": row["text"]}
                for row in sections
            ],
        }


def pdf_file(document_id):
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        row = db.execute(
            "SELECT stored_filename, filename FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
    if not row or not re.fullmatch(r"[0-9a-f]{32}\.pdf", row[0] or ""):
        raise HTTPException(404, "The original PDF is not available.")
    path = (UPLOAD_DIRECTORY / row[0]).resolve()
    if path.parent != UPLOAD_DIRECTORY.resolve() or not path.is_file():
        raise HTTPException(404, "The original PDF is not available.")
    return path, row[1]


@router.get("/api/documents/{document_id}/pdf")
def original_pdf(document_id: int = Depends(owned_document)):
    path, filename = pdf_file(document_id)
    return FileResponse(
        path, media_type="application/pdf", filename=filename,
        content_disposition_type="inline",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


class HighlightRequest(BaseModel):
    quote: str = Field(min_length=1, max_length=20000)


@router.post("/api/documents/{document_id}/sources/{section_id}/pdf-preview",
             dependencies=[Depends(same_origin)])
def highlighted_pdf(section_id: int, body: HighlightRequest, document_id: int = Depends(owned_document)):
    source = citation_source(section_id, document_id)
    page_number = source["page_number"]
    if page_number is None:
        raise HTTPException(404, "This citation does not refer to a PDF page.")
    quote = " ".join(body.quote.split())
    page_text = " ".join(source["sections"][0]["text"].split())
    if not quote or quote not in page_text:
        raise HTTPException(422, "The quoted text was not found on the cited page.")

    path, _ = pdf_file(document_id)
    with pymupdf.open(str(path)) as pdf:
        if not 1 <= page_number <= len(pdf):
            raise HTTPException(404, "The cited page is not available.")
        page = pdf[page_number - 1]
        matches = page.search_for(quote, quads=True)
        if not matches:
            raise HTTPException(422, "The PDF text could not be positioned for highlighting.")
        page.add_highlight_annot(matches)
        preview = pdf.tobytes(garbage=3, deflate=True)

    return Response(preview, media_type="application/pdf", headers={
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })
