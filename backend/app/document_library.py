"""Account-owned document removal and durable file cleanup."""
import asyncio
import logging
import re
import sqlite3
from contextlib import closing

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app import database, sources
from app.auth import current_user, same_origin
from app.embeddings import passage_vectors

router = APIRouter()
logger = logging.getLogger(__name__)
STORED_NAME = re.compile(r"[0-9a-f]{32}\.(?:pdf|docx)")


def stored_path(filename):
    if not STORED_NAME.fullmatch(filename):
        raise ValueError("Invalid stored filename")
    root = sources.UPLOAD_DIRECTORY.resolve()
    path = (root / filename).resolve()
    if path.parent != root or path.name != filename:
        raise ValueError("Invalid stored file location")
    return path


def remove_queued_file(filename):
    try:
        stored_path(filename).unlink(missing_ok=True)
        with closing(sqlite3.connect(database.DATABASE_PATH)) as db, db:
            db.execute("DELETE FROM pending_file_deletions WHERE stored_filename = ?", (filename,))
    except (ValueError, OSError, sqlite3.Error) as error:
        logger.warning("Document file cleanup will retry (%s)", type(error).__name__)
        return False
    return True


def retry_file_deletions():
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        names = db.execute("SELECT stored_filename FROM pending_file_deletions").fetchall()
    for (filename,) in names:
        remove_queued_file(filename)


async def sweep_file_deletions():
    while True:
        try:
            await run_in_threadpool(retry_file_deletions)
        except sqlite3.Error:
            logger.exception("Could not read the document deletion queue")
        await asyncio.sleep(60)


@router.delete("/api/documents/{document_id}", status_code=204,
               dependencies=[Depends(same_origin)])
def delete_document(document_id: int, user: dict = Depends(current_user)):
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT stored_filename FROM documents WHERE id = ? AND owner_id = ?",
            (document_id, user["id"]),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Document not found.")
        filename, = row
        if filename:
            try:
                stored_path(filename)
            except ValueError as error:
                raise HTTPException(500, "The stored file location could not be verified.") from error
            db.execute("INSERT OR IGNORE INTO pending_file_deletions VALUES (?)", (filename,))
        # Foreign keys delete the extracted sections and passages. A trigger clears FTS.
        db.execute("DELETE FROM documents WHERE id = ? AND owner_id = ?", (document_id, user["id"]))

    passage_vectors.cache_clear()
    if filename and not remove_queued_file(filename):
        return JSONResponse({"message": "Removed from your library and search. File cleanup will retry."},
                            status_code=202)
    return Response(status_code=204)
