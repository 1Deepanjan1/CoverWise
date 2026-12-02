import os
import sys
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_DIR.parents[0] / "common"))
sys.path.insert(0, str(SERVICE_DIR))

from coverwise_common.testing import setup_test_env  # noqa: E402

setup_test_env("rag")
# Integration run against PostgreSQL + pgvector (e.g. the isolated test container on the VM):
#   $env:RAG_TEST_DATABASE_URL = "postgresql+psycopg://..."; pytest
if os.environ.get("RAG_TEST_DATABASE_URL"):
    os.environ["RAG_DATABASE_URL"] = os.environ["RAG_TEST_DATABASE_URL"]

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import assistant  # noqa: E402
from app.main import app  # noqa: E402
from coverwise_common.testing import internal_header  # noqa: E402

ASTER = [
    (
        "3. What is covered",
        "cover",
        "In-patient hospitalisation expenses up to the sum insured of Rs. 5 lakh. "
        "Cashless treatment is available at 9500 network hospitals.",
    ),
    (
        "4. Waiting periods",
        "waiting_period",
        "Initial waiting period: 30 days except accidents. Pre-existing "
        "diseases are covered after a waiting period of 2 years.",
    ),
    (
        "6. Exclusions",
        "exclusion",
        "Cosmetic surgery, self-inflicted injuries and treatment outside India are not " "covered.",
    ),
]
KESTREL = [
    ("4. Deductible", "general", "A compulsory deductible of Rs. 1,000 applies to each own-damage claim of the car."),
    ("6. How to make a claim", "claims", "Report an accident to the insurer within 24 hours."),
]
INTERNAL = [
    (
        "2. Approval authority",
        "claims",
        "Reviewers may approve claims up to Rs. 2 lakh. Claims above " "Rs. 2 lakh need a second reviewer.",
    )
]


def index_doc(client, document_id, title, sections, version=1, visibility="customer", category=None, plan_id=None):
    body = {
        "document_id": document_id,
        "version": version,
        "title": title,
        "doc_type": "policy_wording",
        "category": category,
        "plan_id": plan_id,
        "provider": "Test",
        "visibility": visibility,
        "chunks": [
            {"ordinal": i, "section": s, "section_type": t, "page_from": 1, "page_to": 1, "content": c}
            for i, (s, t, c) in enumerate(sections)
        ],
    }
    return client.post("/internal/chunks", json=body, headers=internal_header())


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        index_doc(c, 101, "Aster Care Plus Policy Wording", ASTER, category="health", plan_id=1)
        index_doc(c, 102, "Kestrel DriveSafe Policy Wording", KESTREL, category="motor", plan_id=10)
        index_doc(c, 103, "Internal Claims Assessment Guidelines", INTERNAL, visibility="admin")
        yield c


@pytest.fixture(autouse=True)
def clear_cache():
    assistant.answer_cache.clear()
    yield
    assistant.answer_cache.clear()
