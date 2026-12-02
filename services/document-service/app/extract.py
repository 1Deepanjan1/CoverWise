"""PDF text extraction: pypdf for running text, pdfplumber for tables."""

import io
import logging

import pdfplumber
from pypdf import PdfReader

logger = logging.getLogger("document.extract")
MAX_PAGES = 200
MIN_TEXT_CHARS = 50


class ExtractionError(ValueError):
    """Raised with a message that is safe to show to an administrator."""


def extract_pages(data: bytes) -> list[str]:
    """Return the text of each page (tables appended as 'a | b | c' rows)."""
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001 - any parser failure means an unusable file
        raise ExtractionError("The file could not be read as a PDF") from exc
    if reader.is_encrypted:
        raise ExtractionError("Encrypted PDFs are not supported")
    if len(reader.pages) > MAX_PAGES:
        raise ExtractionError(f"PDFs are limited to {MAX_PAGES} pages")

    pages = [(page.extract_text() or "").strip() for page in reader.pages]

    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for i, page in enumerate(pdf.pages):
                rows = [
                    " | ".join(cell.strip() for cell in row if cell)
                    for table in page.extract_tables()
                    for row in table
                    if row and any(row)
                ]
                if rows:
                    pages[i] = pages[i] + "\nTable:\n" + "\n".join(rows)
    except Exception as exc:  # noqa: BLE001 - tables are optional; keep the running text
        logger.warning("table_extraction_failed", extra={"error": type(exc).__name__})

    if sum(len(p) for p in pages) < MIN_TEXT_CHARS:
        raise ExtractionError("No extractable text found (scanned PDFs need OCR, planned for a later phase)")
    return pages
