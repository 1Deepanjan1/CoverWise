import sys
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_DIR.parents[0] / "common"))
sys.path.insert(0, str(SERVICE_DIR))

from coverwise_common.testing import setup_test_env  # noqa: E402

setup_test_env("payment")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import clients  # noqa: E402
from app.main import app  # noqa: E402
from coverwise_common.errors import ApiError  # noqa: E402


class FakePolicyService:
    def __init__(self):
        self.policies = {}
        self.activations = []
        self.notifications = []
        self.fail_activation = False

    def add(self, pid, user_id=5, status="PENDING_PAYMENT", amount=11800.0):
        self.policies[pid] = {
            "id": pid,
            "user_id": user_id,
            "status": status,
            "premium_amount": amount,
            "policy_number": f"CW-HLT-2026-{pid:06d}",
        }
        return pid

    def get_policy(self, pid, request_id=None):
        if pid not in self.policies:
            raise ApiError(404, "Policy not found")
        return self.policies[pid]

    def activate_policy(self, pid, payment_id, request_id=None):
        self.activations.append((pid, payment_id))
        if self.fail_activation:
            raise ApiError(503, "policy service is unavailable")
        self.policies[pid]["status"] = "ACTIVE"
        return self.policies[pid]


@pytest.fixture()
def fake(monkeypatch):
    f = FakePolicyService()
    monkeypatch.setattr(clients, "get_policy", f.get_policy)
    monkeypatch.setattr(clients, "activate_policy", f.activate_policy)
    monkeypatch.setattr(clients, "notify", lambda *a, **k: f.notifications.append(a))
    return f


@pytest.fixture()
def client(fake):
    with TestClient(app) as c:
        yield c
