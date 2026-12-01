import sys
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_DIR.parents[0] / "common"))
sys.path.insert(0, str(SERVICE_DIR))

from coverwise_common.testing import setup_test_env  # noqa: E402

setup_test_env("quote")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import clients  # noqa: E402
from app.main import app  # noqa: E402
from coverwise_common.errors import ApiError  # noqa: E402


def make_plan(pid=1, category="health", premium=10000, si=500000, term=1, csr=97.0, rating=4.5, min_age=18, max_age=65):
    return {
        "id": pid,
        "name": f"Plan {pid}",
        "category": {"slug": category, "name": category.title()},
        "provider": {
            "id": pid,
            "name": f"Provider {pid}",
            "slug": f"p{pid}",
            "rating": rating,
            "claim_settlement_ratio": csr,
        },
        "base_premium": premium,
        "sum_insured": si,
        "term_years": term,
        "min_age": min_age,
        "max_age": max_age,
        "is_active": True,
    }


PLANS = {
    1: make_plan(1, premium=10000, si=500000, csr=97.0, rating=4.5),
    2: make_plan(2, premium=8000, si=1000000, csr=99.0, rating=4.1),
    3: make_plan(3, category="life", premium=10000, si=10000000, term=30),
    4: make_plan(4, category="motor", premium=8000, si=600000),
    5: make_plan(5, category="travel", premium=1000, si=4000000),
}


@pytest.fixture()
def client(monkeypatch):
    def fake_get_plan(pid, request_id=None):
        if pid not in PLANS:
            raise ApiError(404, "Plan not found")
        return PLANS[pid]

    monkeypatch.setattr(clients, "get_plan", fake_get_plan)
    with TestClient(app) as c:
        yield c
