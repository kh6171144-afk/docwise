"""Answer scoped OCR table and chart questions when layout supports the result."""
import json
import re
import sqlite3
from contextlib import closing
from difflib import SequenceMatcher

from app import database
from app.pdf_ocr import row_text
from app.structured_answers import cited

PAGE = re.compile(r"\bpage\s+(\d+)\b", re.I)
SMALLEST_FILE_SUM = re.compile(
    r"\bsum\b.*?\b(\d+|two|three|four|five)\s+files?\b.*?\bsmallest\b.*?\b(?:file\s+size|sizes?)\b", re.I
)
CHART_PERCENTAGE = re.compile(
    r"\bchart\b.*?\bhow much time was spent\s+(.+?)\s+in\s+((?:19|20)\d{2})\b", re.I
)
PERCENT = re.compile(r"(?<!\d)(?:100|[0-9]{1,2})(?:\.\d+)?\s*%")
YEAR = re.compile(r"(?:19|20)[0-9]{2}\.?")
SIZE = re.compile(r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)")
NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5}


def ocr_sections(document_id, page_number):
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        db.row_factory = sqlite3.Row
        return list(db.execute(
            "SELECT id, page_number, source_label, text, ocr_rows FROM chunks "
            "WHERE document_id = ? AND page_number = ? AND ocr_rows IS NOT NULL",
            (document_id, page_number),
        ))


def smallest_file_sum(section, rows, count):
    values = []
    columns = None
    for row in rows:
        texts = [cell["text"].casefold() for cell in row]
        name_column = next((i for i, text in enumerate(texts) if re.search(r"\bfile\s*name\b", text)), None)
        size_column = next((i for i, text in enumerate(texts) if re.search(r"\bfile\s*size\b", text)), None)
        if name_column is not None and size_column is not None and size_column > name_column:
            if columns:
                return None
            left = row[size_column]["rect"][0]
            right = row[size_column + 1]["rect"][0] if size_column + 1 < len(row) else float("inf")
            columns = left - 12, right - 8
            continue
        if columns is None:
            continue
        left, right = columns
        names = [cell["text"] for cell in row if cell["rect"][2] < left]
        filename = next((name for name in names if re.search(r"\.[a-z0-9]{1,8}$", name, re.I)), None)
        if not filename:
            continue
        numbers = [cell["text"].replace(",", "") for cell in row
                   if left <= cell["rect"][0] < right and SIZE.fullmatch(cell["text"])]
        if len(numbers) != 1:
            return None
        values.append((int(numbers[0]), filename, row_text(row)))
    if not 1 <= count <= len(values) or len({filename for _, filename, _ in values}) != len(values):
        return None
    smallest = sorted(values)[:count]
    terms = " + ".join(f"{size:,}" for size, _, _ in smallest)
    return {"message": f"{terms} = {sum(size for size, _, _ in smallest):,}.",
            "claims": [cited(section, f"{filename}: {size:,}.", quote) for size, filename, quote in smallest]}


def center(cell, axis):
    return (cell["rect"][axis] + cell["rect"][axis + 2]) / 2


def matches_label(word, candidates, threshold):
    if any(word in candidate for candidate in candidates):
        return True
    if len(word) < 5:
        return False
    width = len(word)
    return any(
        SequenceMatcher(None, word, candidate[i:i + width]).ratio() >= threshold
        for candidate in candidates
        for i in range(max(1, len(candidate) - width + 1))
    )


def chart_percentage(section, rows, category, year):
    words = set(re.findall(r"[a-z]+", category.casefold())) - {"with", "the", "and", "on", "in", "for"}
    if not words:
        return None
    cells = [cell for row in rows for cell in row]
    markers = [cell for cell in cells if YEAR.fullmatch(cell["text"])]
    target = [cell for cell in markers if cell["text"].rstrip(".") == year]
    if len(target) != 1:
        return None
    marker = target[0]
    header_y = center(marker, 1)
    markers = [cell for cell in markers if abs(center(cell, 1) - header_y) < 24]
    if len(markers) < 2:
        return None

    matches = []
    for cell in cells:
        value = PERCENT.fullmatch(cell["text"])
        if not value or center(cell, 1) <= header_y:
            continue
        x, y = center(cell, 0), center(cell, 1)
        closest_year = min(markers, key=lambda label: abs(center(label, 0) - x))
        if closest_year is not marker:
            continue
        labels = [other for other in cells if 0 < y - center(other, 1) < 30
                  and abs(x - center(other, 0)) < 21]
        label_terms = [
            re.findall(r"[a-z0-9]+", " ".join((other["text"], *other.get("alternates", []))).casefold())
            for other in labels
        ]
        terms = [term for label in label_terms for term in label]
        strong = all(matches_label(word, terms, .8) for word in words)
        weak = False
        if cell.get("corroborated") and len(words) == 2 and all(len(word) >= 6 for word in words):
            first, second = words
            weak = any(
                i != j and matches_label(first, left, .66) and matches_label(second, right, .66)
                for i, left in enumerate(label_terms) for j, right in enumerate(label_terms)
            )
        if strong or weak:
            matches.append(cell)
    if len(matches) != 1:
        return None
    percent = matches[0]["text"]
    return {"claims": [
        cited(section, f"The chart shows {percent} for time spent {category} in {year}.", percent),
        cited(section, f"The chart panel is labeled {year}.", marker["text"]),
    ]}


def ocr_answer(document_id, question):
    page = PAGE.search(question)
    if not page:
        return None
    size = SMALLEST_FILE_SUM.search(question)
    chart = CHART_PERCENTAGE.search(question)
    if not (size or chart):
        return None
    for section in ocr_sections(document_id, int(page[1])):
        rows = json.loads(section["ocr_rows"])
        if size:
            count = NUMBER_WORDS[size[1].casefold()] if not size[1].isdigit() else int(size[1])
            answer = smallest_file_sum(section, rows, count)
        else:
            answer = chart_percentage(section, rows, chart[1], chart[2])
        if answer:
            return answer
    return None
