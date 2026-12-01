import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_DIR.parents[0] / "common"))
sys.path.insert(0, str(SERVICE_DIR))

from coverwise_common.testing import setup_test_env  # noqa: E402

setup_test_env("policy")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import clients  # noqa: E402
from app.main import app  # noqa: E402
from coverwise_common.errors import ApiError  # noqa: E402


class FakeQuotes:
    def __init__(self):
        self.quotes = {}
        self.used = []
        self.notifications = []

    def add(self, qid, user_id=5, status="ACTIVE", expired=False, category="health", trip_days=None):
        inputs = {"age": 30}
        if trip_days:
            inputs["trip_days"] = trip_days
        self.quotes[qid] = {
            "id": qid,
            "user_id": user_id,
            "status": status,
            "is_expired": expired,
            "plan_id": 1,
            "plan_name": "Aster Care Plus",
            "provider_name": "Aster",
            "category": category,
            "inputs": inputs,
            "sum_insured": 500000,
            "total_premium": 11800,
            "term_years": 1,
            "valid_until": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
        }
        return qid

    def get_quote(self, qid, request_id=None):
        if qid not in self.quotes:
            raise ApiError(404, "Quote not found")
        return self.quotes[qid]


@pytest.fixture()
def fake(monkeypatch):
    f = FakeQuotes()
    monkeypatch.setattr(clients, "get_quote", f.get_quote)
    monkeypatch.setattr(clients, "mark_quote_used", lambda qid, rid=None: f.used.append(qid))
    monkeypatch.setattr(clients, "notify", lambda *a, **k: f.notifications.append(a))
    return f


@pytest.fixture()
def client(fake):
    with TestClient(app) as c:
        yield c
