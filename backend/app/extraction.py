import logging
from zipfile import ZipFile

import pymupdf
from docx import Document
from docx.text.paragraph import Paragraph
from fastapi import HTTPException
from pypdf import PdfReader

from app.pdf_ocr import OcrUnavailable, PageRecognizer, row_text, scan_page

logger = logging.getLogger(__name__)


def extract_sections(path, extension):
    """Return source labels, page numbers, text, and optional OCR rows in reading order."""
    sections = []
    try:
        if extension == ".pdf":
            with (path.open("rb") as stream, pymupdf.open(str(path), filetype="pdf") as visual,
                  PageRecognizer() as recognizer):
                reader = PdfReader(stream)
                if reader.is_encrypted:
                    raise HTTPException(422, "Upload an unlocked copy of this PDF.")
                ocr_error = None
                for number, page in enumerate(reader.pages, 1):
                    text = (page.extract_text() or "").strip()
                    if text:
                        sections.append((f"Page {number}", number, text))
                    if ocr_error is None:
                        try:
                            ocr_rows = scan_page(visual[number - 1], text, recognizer)
                        except OcrUnavailable as error:
                            ocr_error = error
                            logger.info("PDF OCR unavailable: %s", error)
                        else:
                            if ocr_rows:
                                recognized = "\n".join(row_text(row) for row in ocr_rows)
                                sections.append((f"Page {number} (OCR)", number, recognized, ocr_rows))
                if not sections and ocr_error:
                    raise HTTPException(503, "Local OCR is unavailable. Install a Windows OCR language to read scanned files.")
        else:
            with ZipFile(path) as archive:
                if sum(entry.file_size for entry in archive.infolist()) > 100 * 1024**2:
                    raise HTTPException(413, "Expanded Word document exceeds 100 MiB.")
            document = Document(path)
            paragraph = table = 0
            for block in document.iter_inner_content():
                if isinstance(block, Paragraph):
                    paragraph += 1
                    if block.text.strip():
                        sections.append((f"Paragraph {paragraph}", None, block.text.strip()))
                else:
                    table += 1
                    for row_number, row in enumerate(block.rows, 1):
                        cells = [cell.text.strip() for cell in row.cells]
                        if any(cells):
                            label = f"Table {table}, row {row_number}"
                            sections.append((label, None, " | ".join(cells)))
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(422, "Could not read this document. Try exporting a fresh copy.") from error

    if not sections:
        raise HTTPException(422, "No readable text was found in this document.")
    return sections
