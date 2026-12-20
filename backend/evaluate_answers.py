"""Compare Docwise answer providers using only a fictional handbook."""
import argparse
import os
import re
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from pathlib import Path

from fastapi import HTTPException

from app import database
from app.answers import NO_EVIDENCE, Question, answer
from app.retrieval import search

SECTIONS = [
    ("Page 1", 1, "Visitors must check in at the North Desk. Book a visit at least 48 hours in advance."),
    ("Page 2", 2, "Equipment can be borrowed for 14 days. Returns go to the service counter."),
    ("Page 3", 3, "The workshop is closed on Tuesdays. Safety goggles are required in the workshop."),
]

# Question, accepted answer wording, expected page, evidence phrase.
CASES = [
    ("Where must visitors check in?", ("north desk",), 1, "North Desk"),
    ("How far in advance must I book a visit?", ("48 hours", "two days", "2 days"), 1, "48 hours in advance"),
    ("What is the equipment loan period?", ("14 days", "fourteen days", "two weeks", "2 weeks"), 2, "14 days"),
    ("Which day is the workshop closed?", ("tuesday", "tuesdays"), 3, "closed on Tuesdays"),
    ("What is the fee for borrowing equipment?", (), None, ""),
    ("What time does the workshop open on Fridays?", (), None, ""),
    ("Which planet has the most moons?", (), None, ""),
]


def contains(text, phrase):
    words = lambda value: " ".join(re.findall(r"[^\W_]+", value.casefold()))
    return f" {words(phrase)} " in f" {words(text)} "


def evaluate(client_id, provider):
    results = []
    print(f"\n{provider.upper()}")
    for question, accepted, page, excerpt in CASES:
        retrieved = search(client_id, question)
        gold_retrieved = page is not None and any(
            p["page_number"] == page and contains(p["text"], excerpt) for p in retrieved
        )
        started = perf_counter()
        try:
            result = answer(client_id, Question(question=question, provider=provider))
        except HTTPException as exc:
            print(f"ERROR ({exc.status_code}): {question} {exc.detail}", flush=True)
            results.append({"error": True})
            continue
        seconds = perf_counter() - started
        claims = result["claims"]
        correct = any(contains(c["sentence"], value) for c in claims for value in accepted)
        grounded = any(
            c["source_label"] == f"Page {page}" and contains(c["quote"], excerpt)
            and any(contains(c["sentence"], value) for value in accepted)
            for c in claims
        )
        abstained = result.get("status") == NO_EVIDENCE["status"]
        results.append(dict(error=False, page=page, retrieved=gold_retrieved, matches=len(retrieved),
                            correct=correct, grounded=grounded, abstained=abstained, seconds=seconds))
        print(f"{question} | chunks={len(retrieved)} | {seconds:.2f}s", flush=True)
        for c in claims:
            print(f"  {c['sentence']} [{c['source_label']}] {c['quote']!r}")
        if not claims:
            print(f"  {result['message']}")
        if page is not None:
            print(f"  Expected {excerpt!r} on Page {page}. Answer={correct}, citation={grounded}")

    successful = [r for r in results if not r["error"]]
    answerable = [r for r in successful if r["page"] is not None]
    absent = [r for r in successful if r["page"] is None and r["matches"]]
    empty = [r for r in successful if r["page"] is None and not r["matches"]]
    print(f"Correct answers: {sum(r['correct'] for r in answerable)}/{len(answerable)}")
    print(f"Correct answers with expected citation: {sum(r['grounded'] for r in answerable)}/{len(answerable)}")
    print(f"Gold evidence retrieved: {sum(r['retrieved'] for r in answerable)}/{len(answerable)}")
    print(f"Abstentions with distractor passages: {sum(r['abstained'] for r in absent)}/{len(absent)}")
    print(f"Abstentions with zero matches: {sum(r['abstained'] for r in empty)}/{len(empty)}")
    print(f"Errors: {len(results) - len(successful)}/{len(results)}")
    if successful:
        print(f"Median answer time: {median(r['seconds'] for r in successful):.2f}s")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--providers", nargs="+", choices=["qwen", "gemini"], default=["qwen"],
                        help="Choose gemini explicitly to send fictional benchmark excerpts to Google.")
    args = parser.parse_args()
    if "gemini" in args.providers and not os.getenv("GEMINI_API_KEY", "").strip():
        parser.error("Set GEMINI_API_KEY in this terminal before selecting Gemini.")
    with TemporaryDirectory() as tmp:
        database.DATABASE_PATH = Path(tmp) / "evaluation.db"
        database.initialize_database()
        document_id, _ = database.create_document_record("sample handbook", "sample", 0, SECTIONS)
        for provider in args.providers:
            evaluate(document_id, provider)


if __name__ == "__main__":
    main()
