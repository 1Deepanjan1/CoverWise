import sys
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_DIR.parents[0] / "common"))
sys.path.insert(0, str(SERVICE_DIR))

from coverwise_common.testing import setup_test_env  # noqa: E402

_tmp = setup_test_env("agent")
import os  # noqa: E402

os.environ["AGENT_CHECKPOINT_DB"] = str(_tmp / "checkpoints.db")
os.environ["AI_PROVIDER"] = "fake"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import checkpoint, graph, tools  # noqa: E402
from app.main import app  # noqa: E402
from coverwise_common.errors import ApiError  # noqa: E402
from coverwise_common.security import decode_token  # noqa: E402

CHECKPOINT_DB = _tmp / "checkpoints.db"
AGENT_DB = _tmp / "test.db"


class FakeServices:
    """Stands in for the claims, customer, policy and rag services. Owner routes check the customer's token like the
    real services do (other customers' records are 404). Every call is recorded."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.down: set[str] = set()
        self.claims = {
            11: {
                "id": 11,
                "user_id": 5,
                "policy_id": 21,
                "claim_number": "CLM-2612-AAAAAA",
                "status": "SUBMITTED",
                "claim_type": "hospitalization",
                "category": "health",
                "amount_claimed": 45000.0,
            },
            12: {
                "id": 12,
                "user_id": 6,
                "policy_id": 22,
                "claim_number": "CLM-2612-BBBBBB",
                "status": "SUBMITTED",
                "claim_type": "accident",
                "category": "health",
                "amount_claimed": 90000.0,
            },
        }
        self.policies = {
            21: {
                "id": 21,
                "user_id": 5,
                "plan_id": 3,
                "plan_name": "Aster Care Plus",
                "category": "health",
                "policy_number": "CW-HLT-2026-000021",
                "status": "ACTIVE",
                "sum_insured": 500000.0,
                "start_date": "2026-06-01",
                "end_date": "2027-05-31",
                "insured_name": "Asha Verma",
                "nominee_name": "Ravi Verma",
            },
            22: {
                "id": 22,
                "user_id": 6,
                "plan_id": 4,
                "plan_name": "Kestrel Shield",
                "category": "health",
                "policy_number": "CW-HLT-2026-000022",
                "status": "ACTIVE",
                "sum_insured": 300000.0,
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
                "insured_name": "Neel Rao",
                "nominee_name": None,
            },
        }
        self.fraud: dict[int, dict] = {}  # per-test overrides of the scorer's result
        self.assessments: dict[int, dict | Exception] = {}  # per-test overrides of the KYC assessment
        self.kyc = {
            31: {
                "id": 31,
                "user_id": 5,
                "doc_type": "PAN",
                "verification_status": "FLAGGED",
                "review_decision": None,
                "findings": [{"code": "NAME_MISMATCH", "severity": "flag", "message": "Name differs from profile."}],
            },
        }

    def fraud_result(self, claim_id):
        """What claims-service's deterministic scorer returns (shape of app/fraud.py's assess)."""
        if claim_id in self.fraud:
            if isinstance(self.fraud[claim_id], Exception):
                raise self.fraud[claim_id]
            return self.fraud[claim_id]
        signals = []
        if claim_id == 11:
            signals = [
                {
                    "code": "DUPLICATE_INVOICE_OTHER_CUSTOMER",
                    "category": "documents",
                    "title": "Same invoice number in another customer's claim",
                    "points": 65,
                    "severity": "high",
                    "reason": "Invoice INV-77 on document #1 is also in another customer's claim (CLM-2611-ZZZZZZ).",
                    "evidence": [{"type": "document", "ref": 1, "detail": "invoice #1"},
                                 {"type": "claim", "ref": "CLM-2611-ZZZZZZ", "detail": "same invoice number"}],
                    "next_step": "Confirm with the provider who the invoice was issued to before deciding.",
                },
                {
                    "code": "CLAIM_EXCEEDS_BILLED",
                    "category": "amounts",
                    "title": "Claimed amount is higher than the bills",
                    "points": 20,
                    "severity": "medium",
                    "reason": "The claim is for ₹45,000 but the bills total ₹38,000 (118% of the billed amount).",
                    "evidence": [{"type": "document", "ref": 1, "detail": "billed ₹38,000"}],
                    "next_step": "Ask for bills that cover the difference before settling more.",
                },
            ]  # fmt: skip
        score = min(100, sum(x["points"] for x in signals))
        band = "HIGH" if score >= 65 else "MEDIUM" if score >= 35 else "LOW"
        return {
            "claim_id": claim_id,
            "claim_number": self.claims[claim_id]["claim_number"],
            "claim_status": self.claims[claim_id]["status"],
            "score": score,
            "max_score": 100,
            "band": band,
            "signals": signals,
            "checks": [{"code": f"CHECK_{i}", "category": "documents", "triggered": False, "available": True}
                       for i in range(18)],
            "categories": {"documents": 65 if signals else 0, "amounts": 20 if signals else 0},
            "unavailable": [],
            "recommended_actions": ["Verify every flagged item before deciding, and consider asking a second reviewer."]
            + [x["next_step"] for x in signals]
            + ["The score is advisory: decide on the evidence, not on the score."],
            "weights_version": "fraud-v1",
            "bands": {"HIGH": 65, "MEDIUM": 35, "LOW": 0},
            "advisory": True,
            "disclaimer": "Advisory risk indicators for a reviewer.",
        }  # fmt: skip

    def kyc_assessment(self, sid):
        """What customer-service's deterministic KYC assessment returns (shape of app/kyc_assessment.py)."""
        override = self.assessments.get(sid)
        if isinstance(override, Exception):
            raise override
        if override is not None:
            return override
        sub = self.kyc[sid]
        return {
            "submission_id": sid,
            "user_id": sub["user_id"],
            "doc_type": sub["doc_type"],
            "verification_status": sub["verification_status"],
            "review_decision": sub["review_decision"],
            "status": "ASSESSED",
            "note": "NEEDS_ATTENTION",
            "identity": {"band": "LOW", "reasons": [], "signals_available": True},
            "reasons": [
                {
                    "code": "NAME_MISMATCH",
                    "category": "match",
                    "severity": "high",
                    "hard_failure": False,
                    "reason": "The name on the document does not match the profile name.",
                    "evidence": [{"type": "finding", "ref": sid, "detail": "NAME_MISMATCH"}],
                    "next_step": "Compare the name on the image with the profile; ask about name changes or spelling.",
                }
            ],
            "missing_information": [],
            "categories": ["match"],
            "recommended_actions": [
                "Confirm each listed item on the document image before deciding.",
                "Compare the name on the image with the profile; ask about name changes or spelling.",
                "This note is advisory: decide on the evidence with the existing KYC review.",
            ],
            "rules_version": "kyc-v1",
            "advisory": True,
            "disclaimer": "Advisory note from automatic checks.",
            "overall_status": "UNDER_REVIEW",
        }

    def bundle(self, claim_id):
        c = self.claims[claim_id]
        return {
            "claim": {**c, "description": {"text": "Fictional dengue claim.", "pii_masked": False, "untrusted": True}},
            "events": [{"status": "SUBMITTED", "actor_role": "customer", "created_at": "2026-12-01T10:00:00"}],
            "documents": [
                {
                    "id": 1,
                    "doc_type": "invoice",
                    "verification_status": "FLAGGED",
                    "findings": [{"code": "BILLED_LESS", "severity": "flag", "message": "Billed total lower."}],
                }
            ],
            "summary": {"overall": "FLAGGED", "documents": 1, "notes": ["Billed documents total less than claimed."]},
            "history": {"other_claims_by_customer": 0},
        }

    def __call__(self, method, service, path, *, json=None, token=None, request_id=None, timeout=None):
        self.calls.append((method, service, path, token is not None))
        if service in self.down:
            raise ApiError(503, f"The {service} service is unavailable")
        parts = path.strip("/").split("/")
        if token is None:  # internal (admin tools)
            if path == "/internal/search" and method == "POST":
                return [
                    {
                        "chunk_id": 7,
                        "document_id": 2,
                        "title": "Aster Care Plus wording",
                        "section": "Waiting periods",
                        "score": 0.8,
                        "content": "30-day initial waiting period except accidents.",
                    }
                ]
            if parts[:2] == ["internal", "claims"] and parts[3] == "fraud-signals":
                cid = int(parts[2])
                if cid not in self.claims:
                    raise ApiError(404, "Claim not found")
                return self.fraud_result(cid)
            if parts[:2] == ["internal", "claims"] and parts[3] == "review-bundle":
                cid = int(parts[2])
                if cid not in self.claims:
                    raise ApiError(404, "Claim not found")
                return self.bundle(cid)
            if parts[:2] == ["internal", "policies"]:
                return self.policies[int(parts[2])]
            if parts[:3] == ["internal", "customers", "kyc"] and parts[4] == "assessment":
                sid = int(parts[3])
                if sid not in self.kyc:
                    raise ApiError(404, "KYC submission not found")
                return self.kyc_assessment(sid)
            if parts[:3] == ["internal", "customers", "kyc"]:
                sid = int(parts[3])
                if sid not in self.kyc:
                    raise ApiError(404, "KYC submission not found")
                return self.kyc[sid]
            if parts[:2] == ["internal", "customers"] and parts[3] == "kyc":
                return {"user_id": int(parts[2]), "status": "UNDER_REVIEW"}
            raise AssertionError(f"unexpected internal call {method} {path}")
        user = decode_token(token)  # owner routes: the service decides what this customer may see
        if path == "/claims":
            return [c for c in self.claims.values() if c["user_id"] == user.id]
        if parts[0] == "claims" and len(parts) == 2:
            c = self.claims.get(int(parts[1]))
            if not c or c["user_id"] != user.id:
                raise ApiError(404, "Claim not found")
            return {**c, "events": [{"status": "SUBMITTED", "note": "Submitted", "created_at": "2026-12-01T10:00:00"}]}
        if path == "/customers/me/kyc":
            return {"status": "UNDER_REVIEW", "can_submit": False, "reason": None, "submissions": []}
        if path == "/policies":
            return [p for p in self.policies.values() if p["user_id"] == user.id]
        raise AssertionError(f"unexpected owner call {method} {path}")


@pytest.fixture()
def services(monkeypatch):
    fake = FakeServices()
    monkeypatch.setattr(tools, "transport", fake)
    return fake


@pytest.fixture()
def client(services):
    with TestClient(app) as c:
        yield c


def restart_graph() -> None:
    """Simulate a service restart: drop the compiled graph and the checkpointer, keep the checkpoint file."""
    graph.reset_for_tests()
    checkpoint.reset_for_tests()


@pytest.fixture(autouse=True)
def clean_tables():
    """Each test starts with no runs or review tasks (checkpoints are keyed by unique run ids, so they can stay)."""
    from app.database import database
    from app.models import AgentRun, AgentStep, ReviewTask
    from coverwise_common.db import Base

    database.create_all(Base)
    with database.SessionLocal() as db:
        for model in (AgentStep, ReviewTask, AgentRun):
            db.query(model).delete()
        db.commit()
    yield
