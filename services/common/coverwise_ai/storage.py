"""File storage behind a tiny interface. Phase 1: local folder. Later: Azure Blob Storage."""

import re
from pathlib import Path
from typing import Protocol

from coverwise_common import config

_SAFE_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_.-]{0,250}$")


class BlobStore(Protocol):
    def put(self, key: str, data: bytes) -> str: ...

    def get(self, key: str) -> bytes: ...

    def delete(self, key: str) -> bool: ...


class LocalBlobStore:
    """Stores files under BLOB_DIR (default data/blobs). Keys are validated to block path traversal."""

    def __init__(self, root: str | Path | None = None):
        self.root = Path(root or config.env("BLOB_DIR", str(config.REPO_ROOT / "data" / "blobs"))).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if not _SAFE_KEY.match(key) or ".." in key:
            raise ValueError("Invalid storage key")
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("Invalid storage key")
        return path

    def put(self, key: str, data: bytes) -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> bool:
        """Remove a stored file (retention purges). False if it was already gone."""
        path = self._path(key)
        if not path.exists():
            return False
        path.unlink()
        return True


def get_blob_store() -> BlobStore:
    return LocalBlobStore()
