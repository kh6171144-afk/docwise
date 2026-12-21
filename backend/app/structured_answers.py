"""Answer a few structured comparison and list questions from PDF text."""
import re
import sqlite3
from contextlib import closing
from datetime import datetime

import pymupdf
from fastapi import HTTPException

from app import database
from app.sources import pdf_file

ORDINALS = {word: i for i, word in enumerate(
    ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth"), 1
)}
SECTION_HEADING = re.compile(r"^[ \t]*\d+(?:\.\d+)+[ \t]+([^\n]+)", re.M)
BULLET = re.compile(r"^[ \t]*[•▪◦][ \t]+", re.M)
FREQUENCY_ROW = re.compile(
    r"^[ \t]*(\d{3,4}[ \t]*[x×][ \t]*\d{3,4}|\d{3,4}[ip])"
    r"(?=[ \t\n]|$)[ \t]*(?:\n[ \t]*)?(\d{2,3})(?=[ \t]*[✓✔])",
    re.I | re.M,
)
DATE_VALUE = r"\d{1,2}[ \t]+[A-Za-z]{3,9}[ \t]+(?:19|20)\d{2}"
DEADLINE = re.compile(r"\b(?:end|deadline|closes?)\s*:\s*(" + DATE_VALUE + ")", re.I)


def compact(text):
    return " ".join(text.split())


def scoped_rows(document_id):
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        db.row_factory = sqlite3.Row
        return list(db.execute(
            "SELECT id, page_number, source_label, text FROM chunks "
            "WHERE document_id = ? AND page_number IS NOT NULL ORDER BY chunk_index",
            (document_id,),
        ))


def cited(row, sentence, quote):
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        passages = db.execute(
            "SELECT passage_index, text FROM passages WHERE section_id = ? ORDER BY passage_index",
            (row["id"],),
        ).fetchall()
    start = compact(quote).split()[:4]
    anchor = " ".join(start)
    passage_index = next((i for i, text in passages if anchor in compact(text)), 0)
    return {
        "sentence": sentence,
        "quote": quote.strip(),
        "section_id": row["id"],
        "passage_index": passage_index,
        "source_label": row["source_label"],
    }


def ordinal_bullet(question, rows):
    requested = re.search(
        r"\b(" + "|".join(ORDINALS) + r"|\d{1,2}(?:st|nd|rd|th))\s+bullet(?: point)?\s+"
        r"(?:for|in|under)\s+(?:the\s+)?([a-z][a-z ]{0,40})[?.!\s]*$", question, re.I
    )
    if not requested:
        return None
    ordinal, heading = requested.groups()
    ordinal = ordinal.casefold()
    count = ORDINALS[ordinal] if ordinal in ORDINALS else int(ordinal[:-2])
    if count < 1:
        return None
    heading = compact(heading).casefold()
    qualifier = re.search(r"\bapproval of\s+([^,?]+?),", question, re.I)
    matches = []
    for row in rows:
        if qualifier and compact(qualifier.group(1)).casefold() not in compact(row["text"]).casefold():
            continue
        text = row["text"]
        headings = list(SECTION_HEADING.finditer(text))
        for i, match in enumerate(headings):
            if compact(match.group(1)).casefold() != heading:
                continue
            has_next_heading = i + 1 < len(headings)
            end = headings[i + 1].start() if has_next_heading else len(text)
            block = text[match.end():end]
            starts = list(BULLET.finditer(block))
            if starts:
                matches.append((row, block, starts, has_next_heading))
    if len(matches) != 1:
        return None

    row, block, bullet_starts, has_next_heading = matches[0]
    if count >= len(bullet_starts) and not has_next_heading:
        return None  # A list may continue on the next page.
    if count > len(bullet_starts):
        return {"claims": [], "status": "not_mentioned",
                "message": f"I found {len(bullet_starts)} bullet points in that section, so it has no {ordinal} bullet point."}
    start = bullet_starts[count - 1].end()
    end = bullet_starts[count].start() if count < len(bullet_starts) else len(block)
    quote = block[start:end].strip()
    return {"claims": [cited(row, compact(quote), quote)]}


def extreme_frequency(question, rows):
    if not re.search(r"\b(?:least|lowest|minimum|highest|maximum|greatest)\s+frequency\b", question, re.I):
        return None
    if not re.search(r"\bsignal\b", question, re.I):
        return None
    page_reference = re.search(r"\bpage\s+(\d+)\b", question, re.I)
    candidates = []
    for row in rows:
        text = row["text"]
        if not re.search(r"\bsignal name\b.{0,70}\bfrequency\s*\(hz\)", compact(text), re.I):
            continue
        if page_reference:
            printed = re.match(r"^\s*(\d+)\s*\n", text)
            number = int(page_reference.group(1))
            if row["page_number"] != number and not (printed and int(printed.group(1)) == number):
                continue
        # Find frequencies on their original lines, including continuation rows.
        matches = list(FREQUENCY_ROW.finditer(text))
        if len(matches) < 2:
            continue
        frequencies = []
        for i, match in enumerate(matches):
            frequencies.append((int(match.group(2)), compact(match.group(1)), match.group()))
            stop = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            tail = text[match.end():stop]
            for continuation in re.finditer(r"^[ \t]*(\d{2,3})(?=[ \t]*[✓✔])", tail, re.M):
                extension = tail[:continuation.end()]
                frequencies.append((int(continuation.group(1)), compact(match.group(1)), match.group() + extension))
        candidates.append((row, frequencies))
    if len(candidates) != 1:
        return None
    row, frequencies = candidates[0]
    lower = bool(re.search(r"\b(?:least|lowest|minimum)\s+frequency", question, re.I))
    value = (min if lower else max)(frequency for frequency, _, _ in frequencies)
    return {"claims": [
        cited(row, f"{signal} at {frequency} Hz.", quote)
        for frequency, signal, quote in frequencies if frequency == value
    ]}


def latest_application_date(document_id, question, rows):
    if not re.search(r"\b(?:latest|lastest|last|earliest|first)\b", question, re.I):
        return None
    if not (re.search(r"\b(?:application|applicants?)\b", question, re.I)
            and re.search(r"\b(?:end|closing|deadline)\b", question, re.I)):
        return None
    marked = [row for row in rows if "application period" in compact(row["text"]).casefold()
              and len(DEADLINE.findall(row["text"])) >= 2]
    if not marked:
        return None
    try:
        path, _ = pdf_file(document_id)
    except HTTPException:
        return None

    candidates = []
    with pymupdf.open(str(path)) as pdf:
        for row in marked:
            for table in pdf[row["page_number"] - 1].find_tables().tables:
                cells = table.extract()
                if not cells:
                    continue
                date_columns = [i for i, value in enumerate(cells[0])
                                if value and "application period" in compact(value).casefold()]
                if len(date_columns) != 1 or date_columns[0] == 0:
                    continue
                column = date_columns[0]
                for cells_in_row in cells[1:]:
                    if not cells_in_row[0] or not cells_in_row[column]:
                        continue
                    match = DEADLINE.search(cells_in_row[column])
                    if not match:
                        continue
                    name = cells_in_row[0].splitlines()[0].strip()
                    date = compact(match.group(1))
                    name_pattern = r"\s+".join(map(re.escape, name.split()))
                    quote = re.search(name_pattern + r"[\s\S]{0,1200}?\bEnd:\s*(" + DATE_VALUE + ")",
                                      row["text"], re.I)
                    if not quote or compact(quote.group(1)).casefold() != date.casefold():
                        continue
                    try:
                        date_value = datetime.strptime(date, "%d %b %Y")
                    except ValueError:
                        try:
                            date_value = datetime.strptime(date, "%d %B %Y")
                        except ValueError:
                            continue
                    candidates.append((date_value, row, name, date, quote.group()))

    if len(candidates) < 2:
        return None
    first = bool(re.search(r"\b(?:earliest|first)\b", question, re.I))
    target = (min if first else max)(c[0] for c in candidates)
    return {"claims": [
        cited(row, f"{name} — {date}.", quote)
        for value, row, name, date, quote in candidates if value == target
    ]}


def structured_answer(document_id, question):
    if not re.search(r"\b(?:bullet|frequency|application|applicants?)\b", question, re.I):
        return None
    rows = scoped_rows(document_id)
    return (ordinal_bullet(question, rows)
            or extreme_frequency(question, rows)
            or latest_application_date(document_id, question, rows))
