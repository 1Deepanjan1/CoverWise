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


WORDING_SECTIONS = {
    "covered": "3. What is covered",
    "exclusions": "6. Exclusions",
    "waiting periods": "4. Waiting periods",
    "co-payment": "5. Co-payment and limits",
    "claim documents": "7. How to make a claim",
}
WORDING_TEXT = {
    "3. What is covered": "In-patient hospitalisation expenses up to the sum insured.",
    "6. Exclusions": "The following are not covered: Cosmetic surgery; Self-inflicted injuries.",
    "4. Waiting periods": "Initial waiting period: 30 days from the policy start date, except for accidents.",
    "5. Co-payment and limits": "Co-payment: 0% of each admissible claim.",
    "7. How to make a claim": "Documents: claim form, discharge summary, original bills, prescriptions.",
}
TOPICS = {
    "cover": ("what is covered sum insured benefits", ["covered", "benefit", "sum assured", "about this policy"]),
    "exclusions": ("exclusions what is not covered", ["exclusion"]),
    "waiting_periods": ("waiting periods initial waiting period pre-existing diseases", ["waiting period"]),
    "limits": ("co-payment limits deductible", ["co-payment", "limit", "deductible"]),
    "claims": ("how to make a claim documents time limit", ["claim"]),
}


def reason(code, effect, text, topic, evidence=None):
    evidence = evidence or [{"type": "claim", "ref": "CLM", "detail": code}]
    return {"code": code, "category": "test", "effect": effect, "reason": text, "next_step": f"Check {code}.",
            "wording_topic": topic, "evidence": evidence}  # fmt: skip


def claim_result(c, suggestion, reasons=(), missing=(), low=None, high=None, status="ASSESSED",
                 topics=("cover", "exclusions", "waiting_periods", "claims")):  # fmt: skip
    """A claims-service claim assessment for claim `c` (shape of app/claim_assessment.assess)."""
    claimed = c["amount_claimed"]
    low = claimed if low is None else low
    high = claimed if high is None else high
    return {
        "claim_id": c["id"], "claim_number": c["claim_number"], "claim_status": c["status"],
        "category": c["category"], "claim_type": c["claim_type"], "amount_claimed": claimed,
        "policy": {"policy_number": "CW-HLT-2026-000021", "status": "ACTIVE", "start_date": "2026-06-01",
                   "end_date": "2027-05-31", "sum_insured": 500000.0, "plan_id": 3},
        "plan_terms_available": True, "status": status,
        "suggestion": None if status != "ASSESSED" else suggestion,
        "reasons": list(reasons), "missing_evidence": list(missing), "inconsistencies": [],
        "payable_range": {"low": low, "high": high, "currency": "INR", "if_admissible": True,
                          "steps": [{"step": "Amount claimed", "low": claimed, "high": claimed}]},
        "wording_topics": [{"topic": t, "query": TOPICS[t][0], "sections": TOPICS[t][1]} for t in topics],
        "categories": ["test"], "rules_version": "claim-v1", "advisory": True,
        "disclaimer": "Advisory assessment.",
        "recommended_actions": ["Obtain or confirm each listed item before deciding."]
        + [r["next_step"] for r in reasons] + ["This assessment is advisory."]
        if status == "ASSESSED"
        else ["Document checks are still running: prepare the AI assessment again once they finish."],
    }  # fmt: skip


class FakeServices:
    """Stands in for the claims, customer, policy and rag services. Owner routes check the customer's token like the
    real services do (other customers' records are 404). Every call is recorded."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.down: set[str] = set()
        self.history_calls: list[int] = []
        self.rag_purges: list[dict] = []
        self.rag_down = False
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
        self.claim_assessments: dict[int, dict | Exception] = {}  # per-test overrides of the claim assessment
        self.wording_sections = dict(WORDING_SECTIONS)  # topic word in the query -> section heading returned
        self.searches: list[dict] = []
        self.payments = [
            {"id": 41, "user_id": 5, "transaction_ref": "TXN-2612-ALICE1", "policy_id": 21,
             "policy_number": "CW-HLT-2026-000021", "amount": 11800.0, "currency": "INR", "status": "SUCCESS",
             "activation_status": "ACTIVATED", "card_brand": "VISA", "card_last4": "1111", "failure_reason": None,
             "created_at": "2026-06-01T09:00:00"},
            {"id": 42, "user_id": 6, "transaction_ref": "TXN-2612-BOB001", "policy_id": 22,
             "policy_number": "CW-HLT-2026-000022", "amount": 9000.0, "currency": "INR", "status": "SUCCESS",
             "activation_status": "ACTIVATED", "card_brand": "VISA", "card_last4": "4242", "failure_reason": None,
             "created_at": "2026-01-01T09:00:00"},
        ]  # fmt: skip
        self.my_kyc = {5: {"status": "UNDER_REVIEW", "can_submit": False, "reason": None, "submissions": []}}
        self.claim_docs = {
            11: [
                {
                    "id": 1,
                    "doc_type": "invoice",
                    "verification_status": "VERIFIED",
                    "findings": [{"code": "X", "admin_message": "internal"}],
                    "review_note": "internal",
                }
            ]
        }
        self.answers: dict[str, dict] = {}  # question substring -> assistant reply override
        self.assistant_calls: list[dict] = []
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

    def claim_assessment(self, claim_id):
        """What claims-service's deterministic claim assessment returns (shape of app/claim_assessment.py)."""
        override = self.claim_assessments.get(claim_id)
        if isinstance(override, Exception):
            raise override
        if override is not None:
            return override
        c = self.claims[claim_id]
        return claim_result(c, suggestion="NEEDS_INFORMATION", reasons=[
            reason("CLAIM_EXCEEDS_BILLED", "information", "The claimed amount is more than the billed documents total.",
                   None),
            reason("MISSING_REQUIRED_DOCUMENT", "information", "A required document is missing: discharge summary.",
                   "claims"),
        ], missing=["discharge summary"], low=38000.0, high=38000.0)  # fmt: skip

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
                self.searches.append(json)
                query = (json or {}).get("query", "")
                hits = [
                    {"chunk_id": 100 + i, "document_id": 2, "title": "Aster Care Plus Policy Wording",
                     "section": section, "page_from": 1 + i, "page_to": 1 + i, "score": 0.8,
                     "content": WORDING_TEXT.get(section, "Policy wording text.")}
                    for i, (word, section) in enumerate(self.wording_sections.items()) if word in query
                ]  # fmt: skip
                return hits or [{"chunk_id": 7, "document_id": 2, "title": "Aster Care Plus Policy Wording",
                                 "section": "2. Definitions", "score": 0.8,
                                 "content": "Hospitalisation means admission for at least 24 hours."}]  # fmt: skip
            if parts[:2] == ["internal", "claims"] and parts[3] == "assessment":
                cid = int(parts[2])
                if cid not in self.claims:
                    raise ApiError(404, "Claim not found")
                return self.claim_assessment(cid)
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
            if path == "/internal/conversations/purge" and method == "POST":
                if self.rag_down:
                    raise ApiError(503, "The rag service is unavailable")
                self.rag_purges.append(json)
                return {"deleted": len((json or {}).get("conversation_ids") or []) or 1}
            if parts[:2] == ["internal", "customers"] and parts[3] == "kyc":
                return {"user_id": int(parts[2]), "status": "UNDER_REVIEW"}
            raise AssertionError(f"unexpected internal call {method} {path}")
        user = decode_token(token)  # owner routes: the service decides what this customer may see
        if path == "/agents/support/history" and method == "GET":  # agent-service's own route (P7 memory)
            from app import memory
            from app.database import database

            self.history_calls.append(user.id)
            with database.SessionLocal() as db:
                return memory.history(db, user.id)
        if path == "/claims":
            return [c for c in self.claims.values() if c["user_id"] == user.id]
        if parts[0] == "claims" and len(parts) == 2:
            c = self.claims.get(int(parts[1]))
            if not c or c["user_id"] != user.id:
                raise ApiError(404, "Claim not found")
            return {**c, "events": [{"status": "SUBMITTED", "note": "Submitted", "created_at": "2026-12-01T10:00:00"}]}
        if parts[0] == "claims" and len(parts) == 3 and parts[2] == "documents":
            c = self.claims.get(int(parts[1]))
            if not c or c["user_id"] != user.id:
                raise ApiError(404, "Claim not found")
            return {"documents": self.claim_docs.get(c["id"], []), "summary": {"overall": "OK"}}
        if path == "/customers/me/kyc":
            return self.my_kyc.get(user.id, {"status": "NOT_SUBMITTED", "can_submit": True, "reason": None,
                                             "submissions": []})  # fmt: skip
        if path == "/policies":
            return [p for p in self.policies.values() if p["user_id"] == user.id]
        if parts[0] == "policies" and len(parts) == 2:
            p = self.policies.get(int(parts[1]))
            if not p or p["user_id"] != user.id:
                raise ApiError(404, "Policy not found")
            return {**p, "premium_amount": 11800.0, "term_years": 1, "provider_name": "Aster"}
        if path == "/payments" and method == "GET":
            return [p for p in self.payments if p["user_id"] == user.id]
        if path == "/assistant/chat" and method == "POST":
            self.assistant_calls.append(json)
            question = (json or {}).get("message", "")
            for needle, reply in self.answers.items():
                if needle in question.lower():
                    if isinstance(reply, Exception):
                        raise reply
                    return {"conversation_id": "c" * 8 + "-0000-0000-0000-" + "0" * 12, "message_id": 7, **reply}
            if "waiting" in question.lower():  # each plan has its own wording; unscoped searches find plan 3's
                plan = (json or {}).get("plan_id") or 3
                title = {3: "Aster Care Plus", 4: "Kestrel Shield"}.get(plan, f"Plan {plan}")
                return {"conversation_id": "c" * 8 + "-0000-0000-0000-" + "0" * 12, "message_id": 7,
                        "answer": "The initial waiting period is 30 days from the policy start date, except for "
                                  "accidents [1].", "refused": False, "reason": None,
                        "citations": [{"n": 1, "document_id": 2, "title": f"{title} Policy Wording", "plan_id": plan,
                                       "section": "4. Waiting periods", "page_from": 1, "page_to": 1}]}  # fmt: skip
            return {"conversation_id": "c" * 8 + "-0000-0000-0000-" + "0" * 12, "message_id": 8, "citations": [],
                    "answer": "I couldn't find this in the CoverWise policy documents.", "refused": True,
                    "reason": "no_relevant_documents"}  # fmt: skip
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
    from app.models import AgentRun, AgentStep, ReviewTask, SupportConversation, SupportEscalation
    from coverwise_common.db import Base

    database.create_all(Base)
    with database.SessionLocal() as db:
        for model in (AgentStep, ReviewTask, AgentRun, SupportConversation, SupportEscalation):
            db.query(model).delete()
        db.commit()
    from app import memory

    memory.reset_for_tests()
    yield
