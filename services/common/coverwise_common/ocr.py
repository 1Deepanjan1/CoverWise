"""Text extraction (OCR) for uploaded documents behind a small interface. Used by claims and KYC.

- "tesseract" (default): local and free. A PDF's text layer is read with pdfium; scanned pages and images
  are OCR'd by the Tesseract binary, called directly with fixed arguments and no shell.
- "none": no OCR. Every document goes to manual review, which is useful where Tesseract isn't installed.
- Future engines (e.g. Azure AI Document Intelligence) implement the same `extract()` method and are
  selected with OCR_ENGINE; nothing else changes.
"""

import io
import logging
import shutil
import subprocess  # noqa: S404 - runs the Tesseract binary with fixed arguments, never a shell
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from coverwise_common import config

logger = logging.getLogger("coverwise.ocr")

MAX_OCR_PAGES = 5  # pages read per PDF; keeps processing time bounded
MIN_TEXT_LAYER_CHARS = 40  # below this, a PDF page is treated as scanned and OCR'd
TESSERACT_TIMEOUT_S = 60
WINDOWS_DEFAULT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")


@dataclass
class OcrResult:
    text: str
    engine: str
    pages: int = 0
    notes: list[str] = field(default_factory=list)


class OcrEngine(Protocol):
    name: str

    def extract(self, data: bytes, kind: str) -> OcrResult: ...


class NoOcrEngine:
    name = "none"

    def extract(self, data: bytes, kind: str) -> OcrResult:
        return OcrResult(text="", engine=self.name, notes=["OCR is not available on this server"])


class TesseractEngine:
    name = "tesseract"

    def __init__(self, command: str):
        self.command = command

    def _ocr_image(self, image) -> str:
        """OCR one PIL image: grayscale PNG through stdin, text from stdout."""
        buf = io.BytesIO()
        image.convert("L").save(buf, format="PNG")
        proc = subprocess.run(  # noqa: S603 - fixed argument list, no shell, input is image bytes only
            [self.command, "stdin", "stdout", "-l", "eng", "--psm", "4"],
            input=buf.getvalue(),
            capture_output=True,
            timeout=TESSERACT_TIMEOUT_S,
            check=True,
        )
        return proc.stdout.decode("utf-8", "replace")

    def extract(self, data: bytes, kind: str) -> OcrResult:
        from PIL import Image

        if kind != "pdf":
            with Image.open(io.BytesIO(data)) as img:
                return OcrResult(text=self._ocr_image(img), engine=self.name, pages=1)

        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(data)
        texts, notes, used = [], [], set()
        try:
            total = len(pdf)
            for index in range(min(total, MAX_OCR_PAGES)):
                page = pdf[index]
                text = page.get_textpage().get_text_range()
                if len(text.strip()) >= MIN_TEXT_LAYER_CHARS:
                    used.add("pdf-text")
                else:  # scanned page: render at ~200 dpi and OCR it
                    text = self._ocr_image(page.render(scale=200 / 72).to_pil())
                    used.add("tesseract")
                texts.append(text)
            if total > MAX_OCR_PAGES:
                notes.append(f"Only the first {MAX_OCR_PAGES} of {total} pages were read")
        finally:
            pdf.close()
        engine = "+".join(sorted(used)) or self.name
        return OcrResult(text="\n".join(texts), engine=engine, pages=min(total, MAX_OCR_PAGES), notes=notes)


def find_tesseract() -> str | None:
    configured = config.env("TESSERACT_CMD")
    if configured:
        return configured if Path(configured).is_file() else None
    found = shutil.which("tesseract")
    if found:
        return found
    return str(WINDOWS_DEFAULT) if WINDOWS_DEFAULT.is_file() else None


@lru_cache(maxsize=1)
def get_ocr_engine() -> OcrEngine:
    choice = (config.env("OCR_ENGINE", "tesseract") or "tesseract").lower()
    if choice == "tesseract":
        command = find_tesseract()
        if command:
            return TesseractEngine(command)
        logger.warning("tesseract_not_found_manual_review_only")
        return NoOcrEngine()
    if choice == "none":
        return NoOcrEngine()
    raise RuntimeError(f"Unsupported OCR_ENGINE '{choice}' (supported: tesseract, none)")
