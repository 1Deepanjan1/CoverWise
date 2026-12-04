import sys
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_DIR.parents[0] / "common"))
sys.path.insert(0, str(SERVICE_DIR))

from coverwise_common.testing import setup_test_env  # noqa: E402

_tmp = setup_test_env("customer")
import os  # noqa: E402

os.environ["KYC_DOCUMENTS_DIR"] = str(_tmp / "kyc-documents")
os.environ["KYC_HASH_KEY"] = "unit-test-kyc-hash-key"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import kyc_routes  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def notifications(monkeypatch):
    sent = []
    monkeypatch.setattr(kyc_routes, "notify", lambda *a, **k: sent.append(a))
    return sent
