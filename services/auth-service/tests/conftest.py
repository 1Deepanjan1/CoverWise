import os
import sys
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_DIR.parents[0] / "common"))
sys.path.insert(0, str(SERVICE_DIR))

from coverwise_common.testing import CallRecorder, setup_test_env  # noqa: E402

setup_test_env("auth")
os.environ["ADMIN_EMAIL"] = "admin@example.test"
os.environ["ADMIN_PASSWORD"] = "AdminTest123"
os.environ["DEMO_EMAIL"] = "demo@example.test"
os.environ["DEMO_PASSWORD"] = "DemoTest123"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import routes  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def recorder(monkeypatch):
    rec = CallRecorder()
    monkeypatch.setattr(routes, "call_service", rec)
    monkeypatch.setattr(routes, "notify", lambda *a, **k: rec.calls.append(("NOTIFY", a, k)))
    return rec


@pytest.fixture()
def client(recorder):
    with TestClient(app) as c:
        yield c
