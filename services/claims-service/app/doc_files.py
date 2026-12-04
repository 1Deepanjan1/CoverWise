"""Claim document storage. Upload validation lives in coverwise_common.uploads (shared with KYC).

Files are stored under random keys and always downloaded as attachments, with the content type detected
by the validator rather than the one the client sent.
"""

import secrets

from coverwise_ai.storage import LocalBlobStore
from coverwise_common import config
from coverwise_common.uploads import (  # noqa: F401 - re-exported for routes and tests
    MAX_FILE_BYTES,
    MAX_IMAGE_PIXELS,
    MAX_PDF_PAGES,
    ValidatedFile,
    safe_filename,
    validate_upload,
)

MAX_DOCUMENTS_PER_CLAIM = 5


def new_storage_key(claim_id: int, kind: str) -> str:
    return f"claims/{claim_id}/{secrets.token_hex(16)}.{kind}"


def get_store() -> LocalBlobStore:
    """Claim documents are kept apart from the knowledge base (CLAIM_DOCUMENTS_DIR, a Docker volume in containers)."""
    return LocalBlobStore(config.env("CLAIM_DOCUMENTS_DIR", str(config.REPO_ROOT / "data" / "claim-documents")))
