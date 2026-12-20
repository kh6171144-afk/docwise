"""Compare BM25 and hybrid retrieval without calling an answer model."""
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from app import database
from app.embeddings import embed
from app.retrieval import search

PAGES = [
    "Customers may request a refund within thirty days of purchase.",
    "Project 1: React inventory dashboard. AI: Hybrid retrieval (BM25 + vector search) for catalog questions.",
    "Project 2: Develop a scheduling tool for trainers.",
    "Refrigerate perishable goods immediately after delivery.",
    "The workshop is closed every Tuesday.",
    "Visitors must check in at the North Desk.",
    "Protective goggles are mandatory inside the laboratory.",
    "The service counter accepts equipment returns.",
    "Staff must report a lost badge to security.",
    "Lunch is served in the east courtyard.",
]
CASES = [
    ("paraphrase", "Can I get my money back?", 1),
    ("paraphrase", "Where should food that spoils quickly be kept?", 4),
    ("paraphrase", "Do I need eye protection in the lab?", 7),
    ("exact", "What is project1?", 2),
    ("method", "what am i using for seaching in project1", 2),
    ("method", "what am i using for retrival", 2),
    ("exact", "Which day is the workshop closed?", 5),
    ("exact", "Where is the North Desk?", 6),
]


def main():
    # Fail clearly if the embedding service is unavailable during evaluation.
    with httpx.Client(trust_env=False, timeout=httpx.Timeout(60, connect=3)) as client:
        embed(client, ["Benchmark readiness check"])

    with TemporaryDirectory() as scratch:
        database.DATABASE_PATH = Path(scratch) / "eval.sqlite3"
        database.initialize_database()
        sections = [(f"Page {i}", i, text) for i, text in enumerate(PAGES, 1)]
        doc_id, _ = database.create_document_record("Sample corpus", "sample", 0, sections)
        modes = (
            ("bm25", "bm25", False),
            ("hybrid", "hybrid", False),
            ("hybrid + rerank", "hybrid", True),
        )
        scores = {}
        for kind, question, expected in CASES:
            print(f"{kind} | {question} (expected page {expected})")
            for label, mode, rerank in modes:
                pages = [p["page_number"] for p in search(doc_id, question, mode, rerank)]
                scores.setdefault((kind, label), []).append(expected in pages)
                print(f"  {label}: {pages}")
        for (kind, mode), hits in scores.items():
            print(f"{kind} {mode} hit rate@5: {sum(hits)}/{len(hits)}")
        for label, mode, rerank in modes:
            noise = search(doc_id, "Which planet has the most moons?", mode, rerank)
            print(f"Unrelated question, {label}: {len(noise)} returned")


if __name__ == "__main__":
    main()
