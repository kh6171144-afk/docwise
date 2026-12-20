"""Focused evidence for overview and Python code requests."""
import ast
import re
import sqlite3
from contextlib import closing

from app import database

OVERVIEW = re.compile(
    r"\b(?:pdf|document|file|handbook)\b.*\b(?:about|describes?|covers?)\b[\s?!.]*$"
    r"|^\s*(?:summari[sz]e|give (?:me )?an overview of) (?:this|the) (?:pdf|document|file|handbook)[\s?!.]*$",
    re.I,
)
CODE_REQUEST = re.compile(r"\b(?:code|implementation|snippet)\b", re.I)
CODE_QUESTION_WORDS = set(
    "a an the i me what is for of give show write get can could please code snippet implementation python function to implement".split()
)
FUNCTION = re.compile(r"^(?:async )?def (?P<name>\w+)\(", re.M)


def opening_passages(document_id):
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""
            SELECT c.source_label, p.section_id, p.passage_index, p.text
            FROM chunks c JOIN passages p ON p.section_id = c.id
            WHERE c.document_id = ?
            ORDER BY c.chunk_index, p.passage_index LIMIT 5
        """, (document_id,))
        return [dict(row) for row in rows]


def code_terms(text):
    words = set(re.findall(r"[^\W_]+", text.casefold())) - CODE_QUESTION_WORDS
    words.discard("elemnt")
    words.discard("element")  # Generic in questions about array items.
    return {"count" if word in {"counting", "counts"} else word for word in words}


def python_code_answer(document_id, question, passages):
    terms = code_terms(question)
    if not terms or not passages:
        return None

    section_ids = list(dict.fromkeys(p["section_id"] for p in passages))
    markers = ",".join("?" for _ in section_ids)
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        sections = dict(db.execute(
            f"SELECT id, text FROM chunks WHERE document_id = ? AND id IN ({markers})",
            (document_id, *section_ids),
        ))

    candidates = []
    for section_id in section_ids:
        text = sections.get(section_id, "")
        section_passages = [p for p in passages if p["section_id"] == section_id]
        for match in FUNCTION.finditer(text):
            signature = text[match.start():].splitlines()[0]
            source = next((p for p in section_passages if signature in p["text"]), None)
            if source is None:
                continue
            heading = text[:match.start()].rstrip().rsplit("\n", 1)[-1]
            match_terms = code_terms(f"{heading} {match.group('name')}")
            if not terms.issubset(match_terms):
                continue

            lines = text[match.start():].splitlines()
            end = next(
                (i for i, line in enumerate(lines[1:], 1) if line.strip() and not line[0].isspace()),
                len(lines),
            )
            snippet = "\n".join(lines[:end]).rstrip()
            try:
                tree = ast.parse(snippet)
            except SyntaxError:
                continue
            if len(tree.body) == 1 and isinstance(tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
                candidates.append((len(match_terms - terms), match.group("name"), snippet, source))

    if not candidates:
        return None
    candidates.sort(key=lambda candidate: candidate[0])
    best = candidates[0]
    if any(c[0] == best[0] and c[2] != best[2] for c in candidates[1:]):
        return None
    _, name, snippet, source = best
    return {"claims": [{
        "sentence": f"The document provides the Python function {name}.",
        "quote": snippet,
        "format": "code",
        "source_label": source["source_label"],
        "section_id": source["section_id"],
        "passage_index": source["passage_index"],
    }]}
