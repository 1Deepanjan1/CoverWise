import os
import sys
import tempfile
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_DIR.parents[0] / "common"))
sys.path.insert(0, str(SERVICE_DIR))

from coverwise_common.testing import setup_test_env  # noqa: E402

setup_test_env("document")
os.environ["BLOB_DIR"] = tempfile.mkdtemp(prefix="cw-blobs-")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import clients  # noqa: E402
from app.main import app  # noqa: E402

KNOWLEDGE = SERVICE_DIR.parents[1] / "data-seed" / "knowledge"


class FakeRag:
    def __init__(self):
        self.payloads = []
        self.deactivated = []
        self.error = None

    def index(self, payload, request_id=None):
        if self.error:
            raise self.error
        self.payloads.append(payload)
        return {"indexed": len(payload["chunks"]), "flagged": 0}

    def deactivate(self, document_id, request_id=None):
        self.deactivated.append(document_id)


@pytest.fixture()
def rag(monkeypatch):
    fake = FakeRag()
    monkeypatch.setattr(clients, "index_chunks", fake.index)
    monkeypatch.setattr(clients, "deactivate_document", fake.deactivate)
    return fake


@pytest.fixture()
def client(rag):
    with TestClient(app) as c:
        yield c


def pdf_bytes(name: str) -> bytes:
    return (KNOWLEDGE / name).read_bytes()
