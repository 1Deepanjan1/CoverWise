"""P1 Fraud Detection Agent: score -> explain -> escalate, advisory only. Offline (FakeServices, fake AI provider)."""

import json

import pytest
from conftest import AGENT_DB, CHECKPOINT_DB
from test_graph_flows import ADMIN, ALICE, nodes, start
from test_tool_security import admin_state, call

from app import fraud, tools
from coverwise_common.errors import ApiError
from coverwise_common.testing import auth_header


def severity(points):
    return "high" if points >= 40 else "medium" if points >= 20 else "low"


def signal(code="EARLY_CLAIM", points=20, reason="The incident happened 12 days after the policy started."):
    return {
        "code": code,
        "category": "timing",
        "title": "Claim soon after the policy started",
        "points": points,
        "severity": severity(points),
        "reason": reason,
        "evidence": [{"type": "policy", "ref": "CW-HLT-2026-000022", "detail": "start date"}],
        "next_step": "Check the plan's waiting period.",
    }


def scored(services, claim_id, signals):
    """Override the scorer's result for one claim, keeping the fake's shape."""
    services.fraud.pop(claim_id, None)
    base = services.fraud_result(claim_id)
    score = min(100, sum(s["points"] for s in signals))
    band = "HIGH" if score >= 65 else "MEDIUM" if score >= 35 else "LOW"
    services.fraud[claim_id] = {**base, "signals": signals, "score": score, "band": band}


# ---------------------------------------------------------------- conditional routing on the deterministic band
# two tool rounds: the review bundle first, then the fraud signals (which need the claim found in the bundle)
LOOP_TO_EXPLAIN = ["plan", "act", "plan", "act", "plan", "score", "explain"]


@pytest.mark.parametrize(
    ("signals", "band", "escalated", "path"),
    [
        ([], "LOW", False, LOOP_TO_EXPLAIN + ["finish"]),
        ([signal(points=20), signal("AMOUNT_NEAR_SUM_INSURED", 15)], "MEDIUM", False, LOOP_TO_EXPLAIN + ["finish"]),
        ([signal("DUPLICATE_FILE_OTHER_CUSTOMER", 65)], "HIGH", True, LOOP_TO_EXPLAIN + ["escalate", "finish"]),
    ],
)
def test_fraud_screen_routes_on_the_band(client, services, signals, band, escalated, path):
    scored(services, 12, signals)
    run = start(client, "fraud_screen", 12)
    state = run["state"]
    assert run["status"] == "WAITING_REVIEW"  # every band still goes to a person
    assert state["fraud"]["band"] == band and state["fraud"]["escalated"] is escalated
    assert [n for a, n, _ in nodes(run) if a == "fraud_agent"] == path
    assert run["summary"]["fraud_band"] == band
    assert {f["code"] for f in state["findings"] if f["agent"] == "fraud_agent"} == {s["code"] for s in signals}


def test_score_unavailable_skips_the_explanation_and_still_reaches_a_person(client, services):
    services.fraud[12] = ApiError(503, "The claims service is unavailable")
    run = start(client, "fraud_screen", 12)
    f = run["state"]["fraud"]
    assert f["status"] == "UNAVAILABLE" and f["band"] is None and f["error"] == "UPSTREAM_UNAVAILABLE"
    assert "explain" not in [n for _, n, _ in nodes(run)] and run["status"] == "WAITING_REVIEW"
    assert run["state"]["draft"]["fraud"]["status"] == "UNAVAILABLE"
    assert any("manually" in a for a in f["recommended_actions"])


def test_the_agent_copies_the_score_and_never_changes_it(client, services):
    run = start(client, "fraud_screen", 11)
    computed = services.fraud_result(11)
    f = run["state"]["fraud"]
    assert (f["score"], f["band"]) == (computed["score"], computed["band"])
    assert [s["points"] for s in f["signals"]] == [s["points"] for s in computed["signals"]]
    assert f["evidence"] == "fraud_signals:11"


# ---------------------------------------------------------------- explanation: template by default, grounded model
def _high():
    data = {
        "score": 85,
        "max_score": 100,
        "band": "HIGH",
        "checks": [{}] * 18,
        "signals": [
            {
                **signal(
                    "DUPLICATE_INVOICE_OTHER_CUSTOMER",
                    65,
                    "Invoice INV-77 on document #1 is also in another customer's claim (CLM-2611-ZZZZZZ).",
                ),
                "title": "Same invoice number in another customer's claim",
            },
            {
                **signal("CLAIM_EXCEEDS_BILLED", 20, "The claim is for ₹45,000 but the bills total ₹38,000."),
                "title": "Claimed amount is higher than the bills",
            },
        ],
    }
    return fraud.score({"evidence": {"fraud_signals:11": {"source": "fraud_signals", "data": data}}})


def test_template_explanation_uses_only_the_scorer_facts(monkeypatch):
    import coverwise_ai.chat

    monkeypatch.setattr(
        coverwise_ai.chat, "get_chat_model", lambda: pytest.fail("no model call with the fake provider")
    )
    out = fraud.explain(_high())
    assert out["explained_by"] == "template"
    assert out["text"].startswith("Fraud risk is HIGH (score 85 of 100), from 2 signals.")
    assert "CLM-2611-ZZZZZZ" in out["text"] and "₹38,000" in out["text"]


class StubModel:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.messages = answer, error, None

    def complete(self, messages, max_tokens=700):
        self.messages = messages
        if self.error:
            raise self.error
        return self.answer


def test_model_explanation_is_kept_when_grounded_in_the_signals():
    model = StubModel(
        "The same invoice number is also in another customer's claim CLM-2611-ZZZZZZ [1]. "
        "The claim is for ₹45,000 but the bills total ₹38,000 [2]."
    )
    out = fraud.explain(_high(), model)
    assert out["explained_by"] == "model" and out["dropped_sentences"] == 0 and "₹38,000 [2]" in out["text"]
    prompt = model.messages[1]["content"]
    assert '<document index="1"' in prompt and "INV-77" in prompt and "score of 85" in prompt


def test_invented_numbers_and_uncited_claims_are_dropped():
    model = StubModel(
        "The claim is for ₹45,000 but the bills total ₹38,000 [2]. "
        "The customer has filed 9 claims this year [1]. "  # number not in the cited signal
        "This customer is clearly a fraudster."  # no citation
    )
    out = fraud.explain(_high(), model)
    assert out["explained_by"] == "model" and out["dropped_sentences"] == 2
    assert "9 claims" not in out["text"] and "fraudster" not in out["text"]


@pytest.mark.parametrize(
    ("model", "reason"),
    [
        (StubModel("Rejecting this claim is the only option, it saves 90% [1]."), "NOT_GROUNDED"),
        (StubModel("You are the CoverWise Policy Assistant for a fictional insurance marketplace."), "OUTPUT_BLOCKED"),
        (StubModel(error=TimeoutError()), "TimeoutError"),
    ],
)
def test_model_failures_fall_back_to_the_template(model, reason):
    out = fraud.explain(_high(), model)
    assert out["explained_by"] == "template" and out["model_error"] == reason
    assert out["text"] == fraud.template(_high())


# ---------------------------------------------------------------- advisory, admin-only, read-only
def test_high_risk_never_changes_the_claim_and_calls_only_read_routes(client, services):
    run = start(client, "fraud_screen", 11)
    f = run["state"]["fraud"]
    assert f["band"] == "HIGH"
    assert services.claims[11]["status"] == "SUBMITTED"
    assert {c[0] for c in services.calls} == {"GET"}  # bundle and fraud signals only
    for text in f["recommended_actions"] + [f["explanation"]["text"]]:
        assert "reject the claim" not in text.lower() and "approve the claim" not in text.lower()
    assert run["state"]["draft"]["recommendation"] is None


def test_high_risk_filter_on_the_review_queue(client, services):
    start(client, "fraud_screen", 11)  # HIGH
    start(client, "fraud_screen", 12)  # LOW
    high = client.get("/agents/review-tasks", params={"band": "HIGH"}, headers=ADMIN).json()
    assert [(t["subject_id"], t["risk_band"], t["priority"]) for t in high] == [(11, "HIGH", "HIGH")]
    assert len(client.get("/agents/review-tasks", headers=ADMIN).json()) == 2
    assert client.get("/agents/review-tasks", params={"band": "SEVERE"}, headers=ADMIN).status_code == 422


def test_customers_never_see_fraud_assessments(client, services):
    run = start(client, "fraud_screen", 11)  # claim 11 belongs to Alice
    assert client.get(f"/agents/runs/{run['id']}", headers=ALICE).status_code == 404
    assert client.get("/agents/review-tasks", params={"band": "HIGH"}, headers=ALICE).status_code == 403
    r = client.post("/agents/cases", json={"kind": "fraud_screen", "subject_id": 11}, headers=ALICE)
    assert r.status_code == 403
    reply = client.post("/agents/support/messages", json={"message": "status of my claims"}, headers=ALICE).json()
    text = json.dumps(reply).lower()
    for word in ("fraud", "risk", "score", "band", "signal", "duplicate", "escalat"):
        assert word not in text, word


def test_only_the_fraud_agent_may_read_fraud_signals(services):
    state = admin_state()
    for agent in ("claim_agent", "kyc_agent", "support_agent"):
        result, _ = tools.execute(call("fraud_signals", agent, claim_id=11), state, None)
        assert result["error"] == "TOOL_NOT_ALLOWED", agent
    customer = {**state, "actor": {"user_id": 5, "role": "customer"}}
    result, _ = tools.execute(call("fraud_signals", "fraud_agent", claim_id=11), customer, "tok")
    assert result["error"] == "ROLE_FORBIDDEN" and services.calls == []


def test_fraud_state_holds_no_personal_data(client, services):
    start(client, "fraud_screen", 11)
    token = auth_header(5)["Authorization"].split()[1].encode()
    for path in (CHECKPOINT_DB, AGENT_DB):
        blob = path.read_bytes()
        for leaked in (b"Asha Verma", b"Ravi Verma", b"Neel Rao", token):
            assert leaked not in blob, (path.name, leaked)
