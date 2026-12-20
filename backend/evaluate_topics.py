"""Compare Docwise providers on fictional movies and education PDFs and DOCX files."""
import argparse
import secrets
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from io import BytesIO
from statistics import median
from time import perf_counter

import httpx
import pymupdf
from docx import Document

from app import database
from evaluate_answers import contains


@dataclass(frozen=True)
class Case:
    question: str
    source: str | None = None
    expected: tuple[tuple[str, ...], ...] = ()
    quote: str = ""


@dataclass(frozen=True)
class Fixture:
    topic: str
    filename: str
    sections: tuple[str, ...]
    cases: tuple[Case, ...]

    def file_bytes(self):
        if self.filename.endswith(".pdf"):
            with pymupdf.open() as pdf:
                for text in self.sections:
                    page = pdf.new_page()
                    if page.insert_textbox(pymupdf.Rect(55, 55, 540, 730), text, fontsize=12) < 0:
                        raise ValueError("Fixture text did not fit the PDF page.")
                return pdf.tobytes()
        doc = Document()
        for section in self.sections:
            doc.add_paragraph(section)
        stream = BytesIO()
        doc.save(stream)
        return stream.getvalue()


FIXTURES = (
    Fixture("Movies", "Lantern Orbit festival notes.pdf", (
        "Lantern Orbit is a fictional science fiction film. This festival guide introduces the film, its director, and its screening schedule.",
        "The screening of Lantern Orbit begins at 6:40 p.m. in the Cedar Theater. Mira Vale directed the film.",
    ), (
        Case("Who directed Lantern Orbit?", "Page 2", (("Mira Vale",),), "Mira Vale"),
        Case("What time can I watch the film?", "Page 2", (("6:40 p.m.", "6:40 pm", "18:40"),), "6:40 p.m."),
        Case("How much does a ticket to Lantern Orbit cost?"),
    )),
    Fixture("Movies", "Paper Comet film club.docx", (
        "Paper Comet is a fictional animated film. This handout explains the film club's viewing and discussion activities.",
        "The post-film discussion is led by Rina Sol. Members meet in the Birch Room to discuss the film.",
    ), (
        Case("Who leads the post film discusion?", "Paragraph 2", (("Rina Sol",),), "Rina Sol"),
        Case("What is this document about?", "Paragraph 1", (("Paper Comet",), ("film club", "viewing", "discussion", "animated film")), "Paper Comet"),
        Case("Who composed the music for Paper Comet?"),
    )),
    Fixture("Education", "Water Lab course guide.pdf", (
        "The Water Lab course teaches students to test water samples and record their results. This is the course guide.",
        "Students must submit their field notebook by Friday at 5 p.m. The notebook should include a table of measurements.",
    ), (
        Case("When is the field notebook due?", "Page 2", (("Friday",), ("5 p.m.", "5 pm", "17:00")), "Friday at 5 p.m."),
        Case("What is this PDF about?", "Page 1", (("Water Lab",), ("water samples", "test water", "course guide")), "Water Lab"),
        Case("What percentage of the final grade is the field notebook worth?"),
    )),
    Fixture("Education", "Map Skills workshop.docx", (
        "The Map Skills workshop teaches students to read scale bars and plot coordinates on paper maps.",
        "Bring a ruler marked in centimeters. The organizer supplies pencils and paper maps.",
    ), (
        Case("What measuring tool do I need to bring?", "Paragraph 2", (("ruler",),), "ruler"),
        Case("What does the Map Skills workshop teach?", "Paragraph 1", (("scale bars", "scale bar"), ("plot coordinates", "plotting coordinates")), "scale bars and plot coordinates"),
        Case("How many students can enroll in the Map Skills workshop?"),
    )),
)


def score(case, result):
    claims = result.get("claims", [])
    if case.source is None:
        return {"abstained": result.get("status") == "not_mentioned"}
    passing = [
        claim for claim in claims
        if all(any(contains(claim["sentence"], word) for word in group) for group in case.expected)
    ]
    # A summary may split its facts across citations.
    sentence = " ".join(c["sentence"] for c in claims)
    correct = all(any(contains(sentence, word) for word in group) for group in case.expected)
    cited = bool(passing) and any(
        c["source_label"] == case.source and contains(c["quote"], case.quote) for c in passing
    )
    return {"correct": correct, "cited": cited}


def remove_benchmark_account(username):
    # The runner uses the normal local backend. Limit SQL cleanup to its own
    # freshly created empty account and preserve all pre-existing records.
    if not username.startswith("benchmark-") or not database.DATABASE_PATH.is_file():
        return
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("""
            DELETE FROM users WHERE username = ?
            AND NOT EXISTS (SELECT 1 FROM documents WHERE owner_id = users.id)
        """, (username,))


def report(results, provider):
    positives = [row for row in results if row["case"].source]
    negatives = [row for row in results if not row["case"].source]
    successes = [row for row in results if "error" not in row]
    print(f"\n{provider.upper()} RESULTS")
    if not successes:
        print(f"  No answers scored; all {len(results)} attempted requests failed.")
        return
    for topic in ("Movies", "Education"):
        rows = [row for row in positives if row["topic"] == topic]
        print(f"  {topic}: {sum(bool(row.get('correct')) for row in rows)}/{len(rows)} correct, "
              f"{sum(bool(row.get('cited')) for row in rows)}/{len(rows)} correct with citation")
    print(f"  Correct abstentions: {sum(bool(row.get('abstained')) for row in negatives)}/{len(negatives)}")
    print(f"  API errors: {len(results) - len(successes)}/{len(results)} attempted")
    if successes:
        times = sorted(row["seconds"] for row in successes)
        print(f"  Median latency: {median(times):.2f}s; slowest: {times[-1]:.2f}s")


def run(client, providers, uploaded):
    for provider in providers:
        results = []
        for fixture, document_id in uploaded:
            for case in fixture.cases:
                started = perf_counter()
                response = client.post(f"/api/documents/{document_id}/answer", json={
                    "question": case.question, "provider": provider,
                })
                record = {"topic": fixture.topic, "case": case, "seconds": perf_counter() - started}
                result = response.json()
                if response.is_success:
                    record.update(score(case, result))
                else:
                    record["error"] = result.get("detail", str(response.status_code))
                results.append(record)
                print(f"{provider} | {fixture.filename} | {case.question} | {record['seconds']:.2f}s", flush=True)
                for claim in result.get("claims", []):
                    print(f"  {claim['sentence']} [{claim['source_label']}] {claim['quote']!r}", flush=True)
                print("  " + str(record.get("error") or result.get("message") or
                                {k: record[k] for k in ("correct", "cited") if k in record}), flush=True)
                if provider == "gemini" and (
                    "GEMINI_API_KEY" in str(record.get("error"))
                    or "quota or rate limit" in str(record.get("error"))
                ):
                    report(results, provider)
                    print("  Gemini run stopped early because the provider is unavailable.", flush=True)
                    break
            else:
                continue
            break
        else:
            report(results, provider)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--providers", choices=["qwen", "gemini"], nargs="+", default=["qwen"],
                        help="Selecting gemini sends only the fictional evaluation excerpts to Google.")
    args = parser.parse_args()
    username = "benchmark-" + secrets.token_hex(6)
    credentials = {"username": username, "password": "Docwise.9" + secrets.token_hex(16)}
    uploaded = []
    with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False,
                      timeout=httpx.Timeout(260, connect=4)) as client:
        client.post("/api/auth/signup", json=credentials).raise_for_status()
        try:
            client.post("/api/auth/login", json=credentials).raise_for_status()
            for fixture in FIXTURES:
                response = client.post("/api/documents", files={"file": (fixture.filename, fixture.file_bytes())})
                response.raise_for_status()
                uploaded.append((fixture, response.json()["id"]))
            run(client, args.providers, uploaded)
        finally:
            for _, document_id in uploaded:
                try:
                    client.delete(f"/api/documents/{document_id}").raise_for_status()
                except httpx.HTTPError:
                    print(f"Cleanup pending for benchmark document {document_id}.", flush=True)
            try:
                client.post("/api/auth/logout").raise_for_status()
            finally:
                remove_benchmark_account(username)


if __name__ == "__main__":
    main()
