"""OCR for claim documents: the shared engine in coverwise_common.ocr (also used by KYC)."""

from coverwise_common.ocr import (  # noqa: F401 - re-exported for routes and tests
    MAX_OCR_PAGES,
    NoOcrEngine,
    OcrEngine,
    OcrResult,
    TesseractEngine,
    find_tesseract,
    get_ocr_engine,
)
