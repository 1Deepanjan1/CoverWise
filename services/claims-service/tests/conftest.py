import sys
from datetime import date, timedelta
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_DIR.parents[0] / "common"))
sys.path.insert(0, str(SERVICE_DIR))

from coverwise_common.testing import setup_test_env  # noqa: E402

_tmp = setup_test_env("claims")
import os  # noqa: E402

os.environ["CLAIM_DOCUMENTS_DIR"] = str(_tmp / "claim-documents")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import clients  # noqa: E402
from app.main import app  # noqa: E402
from coverwise_common.errors import ApiError  # noqa: E402


class FakePolicies:
    def __init__(self):
        self.policies = {}
        self.notifications = []

    def add(self, pid, user_id=5, status="ACTIVE", insured_name="Asha Verma"):
        today = date.today()
        self.policies[pid] = {
            "id": pid,
            "user_id": user_id,
            "status": status,
            "insured_name": insured_name,
            "nominee_name": None,
            "policy_number": f"CW-HLT-2026-{pid:06d}",
            "plan_name": "Aster Care Plus",
            "category": "health",
            "sum_insured": 500000,
            "start_date": (today - timedelta(days=30)).isoformat(),
            "end_date": (today + timedelta(days=300)).isoformat(),
        }
        return pid

    def get_policy(self, pid, request_id=None):
        if pid not in self.policies:
            raise ApiError(404, "Policy not found")
        return self.policies[pid]


@pytest.fixture()
def fake(monkeypatch):
    f = FakePolicies()
    monkeypatch.setattr(clients, "get_policy", f.get_policy)
    monkeypatch.setattr(clients, "notify", lambda *a, **k: f.notifications.append(a))
    return f


@pytest.fixture()
def client(fake):
    with TestClient(app) as c:
        yield c
