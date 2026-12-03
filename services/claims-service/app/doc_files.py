"""Validation and storage for claim supporting documents.

Uploads are untrusted. A file is accepted only if:
- its extension is allowed;
- its leading bytes (file signature) match that type;
- it is no larger than MAX_FILE_BYTES;
- it parses cleanly: images through Pillow (pixel and size limits), PDFs through pdfium (no password,
  limited pages, no JavaScript, launch actions or embedded files).

Files are stored under random keys and always downloaded as attachments, with the content type we detected
ourselves rather than the one the client sent.
"""

import io
import re
import secrets
from dataclasses import dataclass

from coverwise_ai.storage import LocalBlobStore
from coverwise_common import config
from coverwise_common.errors import ApiError

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_DOCUMENTS_PER_CLAIM = 5
MAX_PDF_PAGES = 20
MAX_IMAGE_PIXELS = 40_000_000  # ~ 8000 x 5000; larger images are rejected (decompression-bomb guard)

KINDS = {
    "pdf": ("application/pdf", (b"%PDF-",)),
    "png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    "jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
}
EXTENSIONS = {".pdf": "pdf", ".png": "png", ".jpg": "jpg", ".jpeg": "jpg"}
# PDF features that can run code or carry hidden payloads; claim documents never need them.
# Raw scan (names followed by a PDF delimiter) plus a structural check that also sees compressed objects.
PDF_ACTIVE_RAW = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFiles?|RichMedia|XFA)(?=[\s/<>\[\]()%])")
ACTIVE_ACTIONS = {"/JavaScript", "/Launch", "/ImportData", "/SubmitForm", "/RichMediaExecute"}
ACTIVE_ANNOTS = {"/FileAttachment", "/RichMedia", "/Screen", "/Movie", "/Sound", "/3D"}


@dataclass(frozen=True)
class ValidatedFile:
    data: bytes
    kind: str  # pdf | png | jpg
    content_type: str
    filename: str


def safe_filename(name: str | None, kind: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]", "_", (name or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]).strip("._")
    stem = (base.rsplit(".", 1)[0] if "." in base else base)[:80] or "document"
    return f"{stem}.{kind}"


def _check_image(data: bytes, kind: str) -> None:
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as img:
            expected = "PNG" if kind == "png" else "JPEG"
            if img.format != expected:
                raise ApiError(400, "File content does not match its extension")
            if img.width * img.height > MAX_IMAGE_PIXELS:
                raise ApiError(400, "Image dimensions are too large")
            img.verify()  # structural check without decoding all pixels
        with Image.open(io.BytesIO(data)) as img:
            img.load()  # full decode catches truncated or corrupt data
    except ApiError:
        raise
    except Image.DecompressionBombError as exc:
        raise ApiError(400, "Image dimensions are too large") from exc
    except Exception as exc:  # noqa: BLE001 - any parser error means "not a valid image"
        raise ApiError(400, "The image file is damaged or not a valid PNG/JPEG") from exc


def _action_is_active(action) -> bool:
    action = action.get_object() if hasattr(action, "get_object") else action
    return hasattr(action, "get") and action.get("/S") in ACTIVE_ACTIONS


def _pdf_has_active_content(data: bytes) -> bool:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data), strict=False)
    if reader.is_encrypted:  # even "no password" encryption hides content from our checks
        raise ApiError(400, "Encrypted or password-protected PDFs are not accepted")
    root = reader.trailer["/Root"].get_object()
    names = root.get("/Names")
    if names is not None and ({"/JavaScript", "/EmbeddedFiles"} & set(names.get_object().keys())):
        return True
    if "/AA" in root or ("/OpenAction" in root and _action_is_active(root["/OpenAction"])):
        return True
    acroform = root.get("/AcroForm")
    if acroform is not None and "/XFA" in acroform.get_object():
        return True
    for page in reader.pages:
        if "/AA" in page:
            return True
        for annot in page.get("/Annots") or []:
            annot = annot.get_object()
            if annot.get("/Subtype") in ACTIVE_ANNOTS or ("/A" in annot and _action_is_active(annot["/A"])):
                return True
    return False


def _check_pdf(data: bytes) -> None:
    try:
        active = bool(PDF_ACTIVE_RAW.search(data)) or _pdf_has_active_content(data)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - unparsable structure: reject rather than guess
        raise ApiError(400, "The PDF file is damaged or not a valid PDF") from exc
    if active:
        raise ApiError(400, "PDFs with scripts, actions or embedded files are not accepted")
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        message = "Password-protected PDFs are not accepted" if "password" in str(exc).lower() else None
        raise ApiError(400, message or "The PDF file is damaged or not a valid PDF") from exc
    try:
        pages = len(pdf)
        if pages == 0:
            raise ApiError(400, "The PDF has no pages")
        if pages > MAX_PDF_PAGES:
            raise ApiError(400, f"PDFs may have at most {MAX_PDF_PAGES} pages")
    finally:
        pdf.close()


def validate_upload(data: bytes, filename: str | None) -> ValidatedFile:
    """Raises ApiError(400/413) unless the bytes are a safe PDF, PNG or JPEG."""
    if not data:
        raise ApiError(400, "The file is empty")
    if len(data) > MAX_FILE_BYTES:
        raise ApiError(413, "Each file must be 5 MB or smaller", "PAYLOAD_TOO_LARGE")
    ext = "." + (filename or "").rsplit(".", 1)[-1].lower() if "." in (filename or "") else ""
    kind = EXTENSIONS.get(ext)
    if not kind:
        raise ApiError(400, "Only PDF, JPG, JPEG and PNG files are accepted")
    content_type, signatures = KINDS[kind]
    if not data.startswith(signatures):
        raise ApiError(400, "File content does not match its extension")
    if kind == "pdf":
        _check_pdf(data)
    else:
        _check_image(data, kind)
    return ValidatedFile(data=data, kind=kind, content_type=content_type, filename=safe_filename(filename, kind))


def new_storage_key(claim_id: int, kind: str) -> str:
    return f"claims/{claim_id}/{secrets.token_hex(16)}.{kind}"


def get_store() -> LocalBlobStore:
    """Claim documents are kept apart from the knowledge base (CLAIM_DOCUMENTS_DIR, a Docker volume in containers)."""
    return LocalBlobStore(config.env("CLAIM_DOCUMENTS_DIR", str(config.REPO_ROOT / "data" / "claim-documents")))
