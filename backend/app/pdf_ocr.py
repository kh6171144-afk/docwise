"""Read raster text locally and keep its original PDF page coordinates."""
import base64
import json
import os
import re
import subprocess
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

import pymupdf


class OcrUnavailable(RuntimeError):
    pass


class PageRecognizer:
    """Keep one Windows text recognizer for the duration of a PDF upload."""

    def __init__(self):
        self.process = None
        self.messages = Queue()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.process is not None:
            try:
                self.process.stdin.close()
            except BrokenPipeError:
                pass
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()

    def _receive(self):
        try:
            line = self.messages.get(timeout=20)
            if line is None:
                raise OcrUnavailable("Windows OCR stopped unexpectedly.")
            data = json.loads(line)
        except (Empty, ValueError) as error:
            raise OcrUnavailable("Windows OCR did not return a readable result.") from error
        if data.get("error"):
            raise OcrUnavailable(data["error"])
        return data

    def read(self, png):
        if os.name != "nt":
            raise OcrUnavailable("Image OCR requires Windows with an installed OCR language.")
        try:
            if self.process is None:
                script = Path(__file__).with_name("windows_ocr.ps1").read_text(encoding="utf-8")
                command = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
                self.process = subprocess.Popen(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
                )
                def read_lines():
                    with self.process.stdout as output:
                        for line in output:
                            self.messages.put(line)
                    self.messages.put(None)

                Thread(target=read_lines, daemon=True).start()
                self._receive()
            self.process.stdin.write(base64.b64encode(png).decode("ascii") + "\n")
            self.process.stdin.flush()
            return self._receive()["words"]
        except (OSError, KeyError) as error:
            raise OcrUnavailable("Could not run the local Windows OCR engine.") from error


def text_rows(cells):
    """Collect nearby baselines so that OCR table cells stay on the same row."""
    rows = []
    for cell in sorted(cells, key=lambda cell: (cell["rect"][1] + cell["rect"][3]) / 2):
        rect = cell["rect"]
        center = (rect[1] + rect[3]) / 2
        if rows:
            anchor = rows[-1][0]["rect"]
            if abs(center - (anchor[1] + anchor[3]) / 2) <= min(rect[3] - rect[1], anchor[3] - anchor[1]) * .65:
                rows[-1].append(cell)
                continue
        rows.append([cell])
    return [sorted(row, key=lambda cell: cell["rect"][0]) for row in rows]


def join_words(row):
    cells = []
    for word in row:
        previous = cells[-1] if cells else None
        if previous:
            x0, y0, x1, y1 = previous["rect"]
            left, top, right, bottom = word["rect"]
            if left - x1 <= max(y1 - y0, bottom - top) * .75:
                previous["text"] += " " + word["text"]
                if word.get("alternates"):
                    previous.setdefault("alternates", []).extend(word["alternates"])
                previous["rect"] = [x0, min(y0, top), max(x1, right), max(y1, bottom)]
                continue
        cells.append(word.copy())
    return cells


def row_text(row):
    return " | ".join(cell["text"] for cell in row)


def raster_words(page, region, scale, recognizer, threshold=None):
    raster = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=region, alpha=False,
                             colorspace=pymupdf.csGRAY if threshold is not None else pymupdf.csRGB)
    image = raster
    if threshold is not None:
        # Invert bright labels against a darker chart background.
        levels = bytes(0 if level >= threshold else 255 for level in range(256))
        image = pymupdf.Pixmap(pymupdf.csGRAY, raster.width, raster.height,
                              raster.samples.translate(levels), False)
    words = []
    for word in recognizer.read(image.tobytes("png")):
        text = " ".join(word["text"].split())
        x0, y0, x1, y1 = word["rect"]
        if text:
            rect = [(raster.x + x0) / scale, (raster.y + y0) / scale,
                    (raster.x + x1) / scale, (raster.y + y1) / scale]
            words.append({"text": text, "rect": [round(value, 2) for value in rect]})
    return words


def add_variant(words, variant):
    target = pymupdf.Rect(variant["rect"])
    for word in words:
        original = pymupdf.Rect(word["rect"])
        overlap = (original & target).get_area()
        same_text = variant["text"] == word["text"]
        close = abs(original.x0 - target.x0) < 5 and abs(original.y0 - target.y0) < 7
        if not (same_text and close) and overlap < .55 * min(original.get_area(), target.get_area()):
            continue
        if variant["text"] != word["text"]:
            if variant["text"].endswith("%") and variant["text"][:-1] == word["text"]:
                word["text"] = variant["text"]
                word["rect"] = variant["rect"]
                word["corroborated"] = True
            else:
                alternates = word.setdefault("alternates", [])
                if variant["text"] not in alternates:
                    alternates.append(variant["text"])
        return
    words.append(variant)


def enhance_chart_labels(page, region, words, recognizer):
    # Multiple year labels at the top can identify side-by-side chart panels.
    markers = [
        word for word in words
        if re.fullmatch(r"(?:19|20)[0-9]{2}\.?", word["text"])
        and word["rect"][1] < region.y0 + region.height * .25
    ]
    if len(markers) < 2 or len(markers) > 4:
        return
    if max(word["rect"][1] for word in markers) - min(word["rect"][1] for word in markers) > 12:
        return
    centers = sorted((marker["rect"][0] + marker["rect"][2]) / 2 for marker in markers)
    if any(b - a < region.width * .09 for a, b in zip(centers, centers[1:])):
        return
    edges = [region.x0, *((a + b) / 2 for a, b in zip(centers, centers[1:])), region.x1]
    for left, right in zip(edges, edges[1:]):
        padding = region.width * .01
        panel = pymupdf.Rect(max(region.x0, left - padding), region.y0,
                             min(region.x1, right + padding), region.y1)
        # Read the panel both normally and with lighter lettering isolated.
        for zoom, threshold in ((3.3, None), (2.1, None), (2.1, 200)):
            scale = min(zoom, 1800 / max(panel.width, panel.height))
            for variant in raster_words(page, panel, scale, recognizer, threshold=threshold):
                add_variant(words, variant)


def scan_page(page, native_text, recognizer):
    """Read the main image region, or render the whole page when it has little text."""
    # PyMuPDF annotations use unrotated coordinates. Render in that same frame.
    rotation = page.rotation
    try:
        page.set_rotation(0)
        bounds = page.rect
        if not bounds or bounds.is_empty:
            return []
        region = pymupdf.Rect()
        for image in page.get_image_info():
            rect = pymupdf.Rect(image["bbox"]) & bounds
            if rect.get_area() >= bounds.get_area() * .16 and min(image["width"], image["height"]) >= 90:
                region |= rect
        if region.is_empty:
            if sum(char.isalnum() for char in native_text) >= 24:
                return []
            region = bounds

        scale = min(3.4, 1800 / max(region.width, region.height))
        words = raster_words(page, region, scale, recognizer)
        enhance_chart_labels(page, region, words, recognizer)
        return [join_words(row) for row in text_rows(words)]
    finally:
        page.set_rotation(rotation)


def quote_rects(text, rows, quote):
    """Resolve an exact OCR quote to the boxes spanned by that quote."""
    text = " ".join(text.split())
    quote = " ".join(quote.split())
    start = text.find(quote)
    if not quote or start < 0 or text.find(quote, start + 1) >= 0:
        return []
    end = start + len(quote)
    boxes = []
    cursor = 0
    for row in rows:
        for cell in row:
            offset = text.find(cell["text"], cursor)
            if offset < 0:
                return []
            cursor = offset + len(cell["text"])
            if offset < end and cursor > start:
                boxes.append(pymupdf.Rect(cell["rect"]))
    return boxes
