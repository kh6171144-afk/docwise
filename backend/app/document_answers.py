"""Focused evidence for overview and Python code requests."""
import ast
import re
import sqlite3
from contextlib import closing

from app import database
from app.retrieval import SECTION_BOUNDARY, scope_project
from app.structured_answers import cited, compact

CODE_REQUEST = re.compile(r"\b(?:code|implementation|snippet)\b", re.I)
CODE_QUESTION_WORDS = set(
    "a an the i me what is for of give show write get can could please code snippet implementation python function to implement".split()
)
FUNCTION = re.compile(r"^(?:async )?def (?P<name>\w+)\(", re.M)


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


STACK_REQUEST = re.compile(
    r"\b(?:tech(?:nology)?[ -]stack|technologies"
    r"|(?:tech(?:nology)?|tools|frameworks|languages|libraries)\s+(?:(?:is|are|was|were)\s+)?used)\b"
    r"|\b(?:what|which)\s+tech(?:nology)?\s+(?:do|did|does)\b[^?]{0,80}\buse\b",
    re.I,
)
STACK_COMPONENTS = {
    "frontend", "front end", "ui", "backend", "back end", "server", "database",
    "data storage", "storage", "infrastructure", "deployment", "hosting", "pipeline",
    "agent layer", "ml", "ai", "llm", "models", "safety", "observability", "security",
}
COMPONENT_HEADING = re.compile(
    r"^[ \t]*(?:[-*\u2022][ \t]+)?([A-Za-z][A-Za-z /&-]{1,30}):[ \t]*", re.M
)


def technology_stack_answer(document_id, project=None):
    """Collect explicitly labeled components before asking a model to infer a stack."""
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        db.row_factory = sqlite3.Row
        sections = [dict(row) for row in db.execute(
            "SELECT id, id AS section_id, text, source_label FROM chunks "
            "WHERE document_id = ? AND ocr_rows IS NULL ORDER BY chunk_index",
            (document_id,),
        )]
    projects = {heading["number"] for row in sections
                for heading in SECTION_BOUNDARY.finditer(row["text"]) if heading["number"]}
    if project:
        if project not in projects:
            return None
        sections = scope_project(sections, sections, project)
    elif len(projects) == 1:
        sections = scope_project(sections, sections, next(iter(projects)))
    elif projects:
        return None

    claims = []
    seen = set()
    for row in sections:
        text = row["text"]
        headings = list(COMPONENT_HEADING.finditer(text))
        for index, heading in enumerate(headings):
            label = heading[1]
            if label.casefold().replace("-", " ") not in STACK_COMPONENTS:
                continue
            end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
            value = re.split(r"\n[ \t]*\n|\n[ \t]*\d+\s*/\s*\d+[ \t]*(?:\n|$)",
                             text[heading.end():end], maxsplit=1)[0].rstrip()
            if not value or len(value) > 450:
                continue
            sentence = f"{label}: {compact(value)}"
            key = sentence.casefold()
            if key not in seen:
                quote = text[heading.start():heading.end() + len(text[heading.end():end])].strip()
                # Preserve the original line breaks while dropping the next section or page footer.
                quote = text[heading.start():heading.end()] + value
                claims.append(cited(row, sentence, quote))
                seen.add(key)
    return {"claims": claims} if len(claims) >= 2 else None
