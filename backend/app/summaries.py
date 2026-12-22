"""Summarize document passages in order while retaining verifiable citations."""
import re
import sqlite3
from contextlib import closing
from functools import lru_cache
from itertools import groupby

import httpx

from app import database
from app.embeddings import embed
from app.multipart_answers import claim_from_passage, phrase_pattern
from app.retrieval import PROJECT_REFERENCE, SECTION_BOUNDARY, one_edit, scope_project
from app.structured_answers import compact

BATCH_CHARACTERS = 10000
MAX_FINAL_INPUTS = 24


SUMMARY_EXAMPLES = (
    "Summarize this entire document from beginning to end.",
    "Give me a brief overview of the whole Word document.",
    "What is this PDF about?",
    "What is this report about?",
    "The whole paper in a nutshell.",
    "Report in a nutshell.",
    "What are the main points and key takeaways from this file?",
    "Give me the gist. What's the big picture?",
    "Give me a quick rundown of what this covers.",
    "Condense the full report into a few sentences.",
    "Write a brief synopsis or abstract.",
    "Recap this file, in a nutshell.",
    "Give me the highlights.",
    "A brief.",
    "Brief me on the document.",
    "Give me a brief of this file.",
    "Summarize.",
    "Please recap the uploaded DOCX.",
    "Could you condense this?",
)
FOCUSED_EXAMPLES = (
    "Explain one specific topic from the document.",
    "Summarize the introduction of this document.",
    "Summarize one project mentioned in the file.",
    "Summarize just the backend section.",
    "How does this report use its summary to explain a decision?",
    "Give me the key points from section four only.",
    "What specific technology is used in this report?",
    "What does the document say about the database?",
    "Give me details about the application deadline.",
    "What is the title of this document?",
    "What is the title of this report?",
    "What are the authors' names?",
    "Compare the two values and calculate the answer.",
    "Who wrote the brief?",
    "What does the brief say about the budget?",
)
EXPLICIT_SUMMARY = {
    "summarize", "summarise", "summary", "tl;dr", "tldr", "recap",
    "summarize this document", "summarize this pdf", "summarize this doc", "summarize this docx",
}


@lru_cache(maxsize=1)
def summary_example_vectors():
    with httpx.Client(trust_env=False, timeout=httpx.Timeout(5, connect=1)) as client:
        return embed(client, (*SUMMARY_EXAMPLES, *FOCUSED_EXAMPLES))


def is_document_summary(question):
    normalized = compact(question).casefold().strip(" .!?")
    if normalized in EXPLICIT_SUMMARY:
        return True
    if normalized.isalpha():
        for keyword in ("brief", "summary", "recap", "synopsis", "overview"):
            if sorted(normalized) == sorted(keyword) and one_edit(normalized, keyword):
                normalized = keyword
                break
    try:
        with httpx.Client(trust_env=False, timeout=httpx.Timeout(5, connect=1)) as client:
            query, = embed(client, [normalized])
        scores = [sum(x * y for x, y in zip(query, example, strict=True)) for example in summary_example_vectors()]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return False
    positive = max(scores[:len(SUMMARY_EXAMPLES)])
    focused = max(scores[len(SUMMARY_EXAMPLES):])
    return positive >= .56 and positive >= focused + .07


def document_batches(document_id):
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        db.row_factory = sqlite3.Row
        passage_rows = db.execute("""
            SELECT c.source_label, p.section_id, p.passage_index, p.text
            FROM chunks c JOIN passages p ON p.section_id = c.id
            WHERE c.document_id = ?
            ORDER BY c.chunk_index, p.passage_index
        """, (document_id,))
        batches, batch, size = [], [], 0
        for row in passage_rows:
            passage = {**dict(row), "text": row["text"][:BATCH_CHARACTERS]}
            length = len(passage["text"])
            if size + length > BATCH_CHARACTERS:
                batches.append(batch)
                batch, size = [], 0
            batch.append(passage)
            size += length
        if batch:
            batches.append(batch)
        if len(batches) == 1 and any(PROJECT_REFERENCE.search(p["text"]) for p in batches[0]):
            sections = list(db.execute(
                "SELECT id, text FROM chunks WHERE document_id = ? ORDER BY chunk_index", (document_id,)
            ))
            named_projects = list(dict.fromkeys(
                heading["number"] for section in sections for heading in SECTION_BOUNDARY.finditer(section["text"])
                if heading["number"]
            ))
            if 2 <= len(named_projects) <= 6:
                project_batches = [
                    scope_project(batches[0], sections, project) for project in named_projects
                ]
                if all(project_batches):
                    return project_batches
    if len(batches) == 1 and len(batches[0]) >= 3:
        # A small document can still have several distinct topics. Give its later
        # passages their own turn instead of letting one part dominate the summary.
        passages = batches[0]
        sections = [list(group) for _, group in groupby(passages, key=lambda p: p["section_id"])]
        if 2 <= len(sections) <= 3:
            return sections
        return [passages[i * len(passages) // 3:(i + 1) * len(passages) // 3] for i in range(3)]
    return batches


def verified_points(generate, prompt, passages):
    evidence = [{"id": index, "text": passage["text"]} for index, passage in enumerate(passages, 1)]
    points = []
    seen = set()
    for claim in generate(prompt, evidence).claims:
        if not 1 <= claim.source <= len(passages) or not claim.quote.strip():
            continue
        passage = passages[claim.source - 1]
        quote = re.search(phrase_pattern(claim.quote), passage["text"])
        key = compact(claim.sentence).casefold().rstrip(".")
        if quote and key and key not in seen:
            points.append(claim_from_passage(passage, claim.sentence, quote.group()))
            seen.add(key)
    return points


def summarize_document(document_id, generate):
    batches = document_batches(document_id)
    if len(batches) == 1:
        points = verified_points(
            generate, "Summarize this entire document in 3 to 6 concise points, or fewer for a short file. "
            "Cover its subject and the main findings or ideas from beginning to end. "
            "Give each point one short exact quote from the source passage.", batches[0],
        )
        return summary_response(points)

    candidates = []
    seen = set()
    for batch in batches:
        points = verified_points(
            generate, "Summarize this part of a larger document in up to 2 distinct points. "
            "Name each distinct project, proposal, or finding discussed here. Prefer their substance to generic tips. "
            "Give each point a short exact quote from its source passage.", batch,
        )
        for point in points[:2]:
            key = compact(point["quote"]).casefold()
            if key not in seen:
                candidates.append(point)
                seen.add(key)

    if len(candidates) <= 6:
        return summary_response(candidates)
    if len(candidates) > MAX_FINAL_INPUTS:
        last = len(candidates) - 1
        candidates = [candidates[i * last // (MAX_FINAL_INPUTS - 1)] for i in range(MAX_FINAL_INPUTS)]

    # Keep original source IDs and quotes when the model condenses the section summaries.
    excerpts = [{**point, "text": point["quote"]} for point in candidates]
    final = verified_points(
        generate, "Write a concise whole-document summary with up to 6 distinct points from "
        "these evidence excerpts in document order. Cover earlier and later material. "
        "Every point must have a short exact quote from the excerpt that supports it.", excerpts,
    )
    return summary_response(final if len(final) >= 3 else [candidates[i * (len(candidates) - 1) // 5] for i in range(6)])


def summary_response(points):
    if points:
        return {"status": "summary", "claims": points[:6]}
    return {"claims": [], "message": "I couldn't verify a summary from the extracted document text."}
