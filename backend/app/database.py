from contextlib import closing
from pathlib import Path
import json
import sqlite3

from app.chunking import split_section


DATABASE_PATH = Path(__file__).resolve().parents[1] / "data" / "app.db"


def initialize_database() -> None:
    """Create the starter tables and add fields needed for uploaded files."""
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                salt BLOB NOT NULL,
                password_hash BLOB NOT NULL
            );

            CREATE TABLE IF NOT EXISTS login_sessions (
                token_hash BLOB PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS document_id_sequence (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                last_id INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS pending_file_deletions (
                stored_filename TEXT PRIMARY KEY
            );

            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY,
                filename TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'uploaded',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                stored_filename TEXT,
                size_bytes INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY,
                document_id INTEGER NOT NULL,
                chunk_index INTEGER NOT NULL,
                text TEXT NOT NULL,
                page_number INTEGER,
                FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE,
                UNIQUE (document_id, chunk_index)
            );

            CREATE TABLE IF NOT EXISTS passages (
                section_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
                passage_index INTEGER NOT NULL,
                text TEXT NOT NULL,
                PRIMARY KEY (section_id, passage_index)
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY,
                role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )

        # Add these fields to databases created by the earlier starter version.
        existing_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(documents)")
        }
        if "stored_filename" not in existing_columns:
            connection.execute("ALTER TABLE documents ADD COLUMN stored_filename TEXT")
        if "size_bytes" not in existing_columns:
            connection.execute(
                "ALTER TABLE documents ADD COLUMN size_bytes INTEGER NOT NULL DEFAULT 0"
            )
        if "owner_id" not in existing_columns:
            connection.execute("ALTER TABLE documents ADD COLUMN owner_id INTEGER REFERENCES users(id)")
        connection.execute("CREATE INDEX IF NOT EXISTS document_owner ON documents(owner_id)")
        chunk_columns = {row[1] for row in connection.execute("PRAGMA table_info(chunks)")}
        if "source_label" not in chunk_columns:
            connection.execute("ALTER TABLE chunks ADD COLUMN source_label TEXT")
        if "ocr_rows" not in chunk_columns:
            connection.execute("ALTER TABLE chunks ADD COLUMN ocr_rows TEXT")
        # Upgrade extracted sections from earlier uploads in the same transaction.
        if not connection.in_transaction:
            connection.execute("BEGIN IMMEDIATE")
        connection.execute("INSERT OR IGNORE INTO document_id_sequence VALUES (1, 0)")
        connection.execute("""
            UPDATE document_id_sequence
            SET last_id = max(last_id, (SELECT COALESCE(max(id), 0) FROM documents))
            WHERE singleton = 1
        """)
        for section_id, text in connection.execute(
            "SELECT id, text FROM chunks WHERE NOT EXISTS "
            "(SELECT 1 FROM passages WHERE section_id = chunks.id)"
        ):
            save_passages(connection, section_id, text)
        if not connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'passage_search'"
        ).fetchone():
            connection.execute("""
                CREATE VIRTUAL TABLE passage_search USING fts5(
                    text, section_id UNINDEXED, passage_index UNINDEXED,
                    tokenize='porter unicode61'
                )
            """)
            connection.execute("""
                INSERT INTO passage_search(text, section_id, passage_index)
                SELECT text, section_id, passage_index FROM passages
            """)
            connection.execute("""
                CREATE TRIGGER index_new_passage AFTER INSERT ON passages BEGIN
                    INSERT INTO passage_search(text, section_id, passage_index)
                    VALUES (new.text, new.section_id, new.passage_index);
                END
            """)
        connection.execute("""
            CREATE TRIGGER IF NOT EXISTS unindex_deleted_passage AFTER DELETE ON passages BEGIN
                DELETE FROM passage_search
                WHERE section_id = old.section_id AND passage_index = old.passage_index;
            END
        """)
        connection.commit()


def save_passages(connection, section_id, text):
    passages = list(split_section(text))
    connection.executemany(
        "INSERT INTO passages (section_id, passage_index, text) VALUES (?, ?, ?)",
        ((section_id, i, passage) for i, passage in enumerate(passages)),
    )
    return len(passages)


def create_document_record(
    filename: str, stored_filename: str, size_bytes: int, sections, owner_id: int | None = None
) -> tuple[int, int]:
    """Store the document, sections and passages together."""
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        # A stale link must never resolve to a different file after deletion.
        document_id, = connection.execute("""
            UPDATE document_id_sequence SET last_id = last_id + 1
            WHERE singleton = 1 RETURNING last_id
        """).fetchone()
        connection.execute(
            """
            INSERT INTO documents (id, filename, status, stored_filename, size_bytes, owner_id)
            VALUES (?, ?, 'extracted', ?, ?, ?)
            """,
            (document_id, filename, stored_filename, size_bytes, owner_id),
        )
        chunk_count = 0
        for index, (label, page, text, *ocr_rows) in enumerate(sections):
            section = connection.execute(
                "INSERT INTO chunks (document_id, chunk_index, source_label, page_number, text, ocr_rows)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (document_id, index, label, page, text, json.dumps(ocr_rows[0]) if ocr_rows else None),
            )
            chunk_count += save_passages(connection, section.lastrowid, text)
        connection.commit()
        return document_id, chunk_count
