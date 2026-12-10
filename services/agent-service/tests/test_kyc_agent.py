"""P2 KYC Verification Agent: assess -> identity_risk -> explain -> human review, advisory only.

Offline: FakeServices stands in for customer-service; the fake AI provider is the default."""

import json

import pytest
from conftest import AGENT_DB, CHECKPOINT_DB, restart_graph
from test_fraud_agent import StubModel
from test_graph_flows import ADMIN, ALICE, OTHER_ADMIN, nodes, start
from test_tool_security import admin_state, call

from app import kyc, tools
from coverwise_common.errors import ApiError
from coverwise_common.testing import auth_header


def reason(code="NAME_MISMATCH", severity="high", text="The name on the document does not match the profile name."):
    return {
        "code": code,
        "category": "match",
        "severity": severity,
        "hard_failure": code in ("EXPIRED", "INVALID_ID_NUMBER"),
        "reason": text,
        "evidence": [{"type": "finding", "ref": 31, "detail": code}],
        "next_step": "Compare the document image with the profile.",
    }


IDENTITY_REASONS = {
    "MEDIUM": ["ID number on 1 other account(s)"],
    "HIGH": ["ID number on 1 other account(s)"],
    "NOT_CHECKED": ["identity check incomplete: the ID number could not be read, so it was not compared with other "
                    "accounts (only the uploaded file was compared, and it matched no other account)"],
}  # fmt: skip


def assessed(services, note, band="LOW", reasons=(), status="ASSESSED", missing=()):
    base = services.kyc_assessment(31)
    services.assessments[31] = {
        **base,
        "status": status,
        "note": note,
        "identity": {"band": band, "reasons": IDENTITY_REASONS.get(band, []), "signals_available": True,
                     "id_compared": band != "NOT_CHECKED"},
        "reasons": list(reasons),
        "missing_information": list(missing),
        "recommended_actions": ["Confirm each listed item on the document image before deciding."],
    }  # fmt: skip


def kyc_path(run):
    return [n for a, n, _ in nodes(run) if a == "kyc_agent"]


LOOP = ["plan", "act", "plan", "assess"]  # one tool round: summary and assessment need only the submission id


# ---------------------------------------------------------------- conditional routing
@pytest.mark.parametrize(
    ("note", "band", "reasons", "path", "priority"),
    [
        ("LOOKS_CONSISTENT", "LOW", [], LOOP + ["explain", "finish"], "NORMAL"),
        ("NEEDS_ATTENTION", "LOW", [reason()], LOOP + ["explain", "finish"], "NORMAL"),
        ("NEEDS_ATTENTION", "NOT_CHECKED", [reason("MISSING_ID_NUMBER")], LOOP + ["explain", "finish"], "NORMAL"),
        ("NEEDS_ATTENTION", "MEDIUM", [reason("ID_IN_USE")], LOOP + ["identity_risk", "explain", "finish"], "NORMAL"),
        ("LIKELY_INVALID", "HIGH", [reason("ID_IN_USE"), reason("DUPLICATE_DOCUMENT")],
         LOOP + ["identity_risk", "explain", "finish"], "HIGH"),
    ],
)  # fmt: skip
def test_kyc_review_routes_on_the_assessment(client, services, note, band, reasons, path, priority):
    assessed(services, note, band, reasons)
    run = start(client, "kyc_review", 31)
    state = run["state"]
    assert run["status"] == "WAITING_REVIEW"  # every outcome goes to a person
    assert kyc_path(run) == path
    assert (state["kyc"]["note"], state["kyc"]["band"], state["kyc"]["priority"]) == (note, band, priority)
    assert run["summary"]["kyc_note"] == note and run["summary"]["kyc_band"] == band
    assert {f["code"] for f in state["findings"]} == {r["code"] for r in reasons}
    assert state["draft"]["recommendation"] is None and state["draft"]["kyc"]["note"] == note


@pytest.mark.parametrize(
    ("status", "trace"),
    [
        ("CHECKS_PENDING", "automatic checks still running: no note yet, recheck later"),
        ("MANUAL_CHECK", "manual check needed (MANUAL_CHECK)"),
    ],
)
def test_pending_or_unreadable_documents_skip_the_note(client, services, status, trace):
    assessed(services, None, "LOW", status=status)
    run = start(client, "kyc_review", 31)
    assert kyc_path(run) == LOOP + ["finish"] and run["status"] == "WAITING_REVIEW"
    assert trace in [t["reason"] for t in run["state"]["trace"]]
    assert run["state"]["kyc"]["note"] is None and "explanation" not in run["state"]["kyc"]


def test_assessment_outage_falls_back_to_the_stored_findings(client, services):
    services.assessments[31] = ApiError(503, "The customer service is unavailable")
    run = start(client, "kyc_review", 31)
    k = run["state"]["kyc"]
    assert k["status"] == "UNAVAILABLE" and k["error"] == "UPSTREAM_UNAVAILABLE" and run["status"] == "WAITING_REVIEW"
    assert [f["code"] for f in run["state"]["findings"]] == ["NAME_MISMATCH"]  # from the summary's stored checks
    assert "manually" in run["state"]["draft"]["points"][0]["text"]


def test_the_agent_copies_the_assessment_and_never_changes_it(client, services):
    run = start(client, "kyc_review", 31)
    computed = services.kyc_assessment(31)
    k = run["state"]["kyc"]
    assert (k["note"], k["band"]) == (computed["note"], computed["identity"]["band"])
    assert k["reasons"] == computed["reasons"] and k["evidence"] == "kyc_assessment:31"


# ---------------------------------------------------------------- explanation
def _assessment():
    data = {
        "status": "ASSESSED",
        "note": "NEEDS_ATTENTION",
        "doc_type": "PAN",
        "identity": {"band": "MEDIUM", "reasons": ["ID number on 1 other account(s)"]},
        "reasons": [reason(), reason("ID_IN_USE", text="This ID number is on another account's KYC submission.")],
    }
    return kyc.assess({"evidence": {"kyc_assessment:31": {"source": "kyc_assessment", "data": data}}})


def test_template_explanation_by_default(monkeypatch):
    import coverwise_ai.chat

    monkeypatch.setattr(
        coverwise_ai.chat, "get_chat_model", lambda: pytest.fail("no model call with the fake provider")
    )
    out = kyc.explain(_assessment())
    assert out["explained_by"] == "template"
    assert out["text"].startswith("The PAN submission needs attention; identity risk is MEDIUM, from 2 finding(s).")
    assert "ID number on 1 other account(s)" in out["text"]


def test_model_explanation_is_grounded_or_dropped():
    model = StubModel(
        "The name on the document does not match the profile name [1]. "
        "The customer has 4 other accounts [2]. "  # number not in the cited fact
        "This person is clearly committing fraud."  # no citation
    )
    out = kyc.explain(_assessment(), model)
    assert out["explained_by"] == "model" and out["dropped_sentences"] == 2
    assert "4 other accounts" not in out["text"] and "fraud" not in out["text"]


def test_model_failure_falls_back_to_the_template():
    out = kyc.explain(_assessment(), StubModel(error=TimeoutError()))
    assert out["explained_by"] == "template" and out["model_error"] == "TimeoutError"


# ---------------------------------------------------------------- human in the loop and checkpointing
def test_admin_decides_on_the_existing_endpoint_then_the_outcome_is_recorded(client, services):
    run = start(client, "kyc_review", 31)
    assert services.kyc[31]["review_decision"] is None  # the agent decided nothing
    services.kyc[31]["review_decision"] = "VERIFIED"  # the admin decided on the EXISTING KYC review endpoint
    r = client.post(f"/agents/runs/{run['id']}/resume", json={"agreed": False, "note": "Name change"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED", r.text
    task = client.get("/agents/review-tasks", params={"status": "RESOLVED"}, headers=OTHER_ADMIN).json()[0]
    assert (task["observed_outcome"], task["agreed"], task["kyc_note"]) == ("VERIFIED", False, "NEEDS_ATTENTION")


def test_a_paused_kyc_review_resumes_after_a_restart(client, services):
    assessed(services, "LIKELY_INVALID", "HIGH", [reason("ID_IN_USE")])
    run = start(client, "kyc_review", 31)
    restart_graph()
    services.kyc[31]["review_decision"] = "REJECTED"
    r = client.post(f"/agents/runs/{run['id']}/resume", json={"agreed": True}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED", r.text
    state = client.get(f"/agents/runs/{run['id']}", headers=ADMIN).json()["state"]
    assert state["kyc"]["band"] == "HIGH" and state["kyc"]["priority"] == "HIGH"  # state from before the restart
    assert state["hitl"]["observed_outcome"] == "REJECTED"


# ---------------------------------------------------------------- authorization, data and the review queue
def test_the_agent_only_reads(client, services):
    start(client, "kyc_review", 31)
    assert {c[0] for c in services.calls} == {"GET"}
    assert not any("review" in c[2] and "kyc" in c[2] for c in services.calls if c[0] != "GET")


def test_only_the_kyc_agent_may_read_assessments(services):
    state = admin_state("kyc_submission", 31)
    for agent in ("claim_agent", "fraud_agent", "support_agent"):
        result, _ = tools.execute(call("kyc_assessment", agent, submission_id=31), state, None)
        assert result["error"] == "TOOL_NOT_ALLOWED", agent
    result, _ = tools.execute(call("kyc_assessment", "kyc_agent", submission_id=32), state, None)
    assert result["error"] == "OUT_OF_SCOPE"
    customer = {**state, "actor": {"user_id": 5, "role": "customer"}}
    result, _ = tools.execute(call("kyc_assessment", "kyc_agent", submission_id=31), customer, "tok")
    assert result["error"] == "ROLE_FORBIDDEN" and services.calls == []


def test_customers_never_see_kyc_assessments(client, services):
    run = start(client, "kyc_review", 31)  # submission 31 belongs to Alice
    assert client.get(f"/agents/runs/{run['id']}", headers=ALICE).status_code == 404
    assert client.get("/agents/review-tasks", headers=ALICE).status_code == 403
    assert client.post("/agents/cases", json={"kind": "kyc_review", "subject_id": 31}, headers=ALICE).status_code == 403
    reply = client.post("/agents/support/messages", json={"message": "what is my kyc status"}, headers=ALICE).json()
    text = json.dumps(reply).lower()
    for word in ("needs_attention", "needs attention", "identity risk", "mismatch", "band", "finding"):
        assert word not in text, word


def test_review_queue_shows_kyc_notes_and_filters_by_identity_band(client, services):
    assessed(services, "NEEDS_ATTENTION", "MEDIUM", [reason("ID_IN_USE")])
    start(client, "kyc_review", 31)
    start(client, "fraud_screen", 12)  # LOW fraud band
    medium = client.get("/agents/review-tasks", params={"band": "MEDIUM"}, headers=ADMIN).json()
    assert [(t["kind"], t["kyc_note"], t["risk_band"]) for t in medium] == [("kyc_review", "NEEDS_ATTENTION", "MEDIUM")]
    kinds = client.get("/agents/review-tasks", params={"kind": "kyc_review"}, headers=ADMIN).json()
    assert [t["subject_id"] for t in kinds] == [31]


def test_review_queue_lists_p0_drafts_whose_agent_blocks_are_strings(client, services):
    """P0 drafts stored e.g. "fraud": "NOT_SCORED"; listing them must not fail (it returned 500 before this fix)."""
    from app.database import database
    from app.models import ReviewTask

    with database.SessionLocal() as db:
        db.add(
            ReviewTask(
                run_id="legacy-p0-run",
                kind="claim_review",
                subject_type="claim",
                subject_id=7,
                status="RESOLVED",
                advisory={"fraud": "NOT_SCORED", "kyc": None, "recommendation": None},
            )
        )
        db.commit()
    r = client.get("/agents/review-tasks", params={"status": "RESOLVED"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert [(t["subject_id"], t["risk_band"], t["kyc_note"]) for t in r.json()] == [(7, None, None)]
    banded = client.get("/agents/review-tasks", params={"status": "RESOLVED", "band": "HIGH"}, headers=ADMIN)
    assert banded.status_code == 200 and banded.json() == []


def test_no_identity_data_or_tokens_in_state_or_databases(client, services):
    run = start(client, "kyc_review", 31)
    blob_state = json.dumps(run["state"])
    for key in ("id_number", "date_of_birth", "ocr_text", "sha256", "id_hash", "full_name"):
        assert key not in blob_state, key
    token = auth_header(5)["Authorization"].split()[1].encode()
    for path in (CHECKPOINT_DB, AGENT_DB):
        blob = path.read_bytes()
        for leaked in (b"Asha Verma", b"Ravi Verma", token):
            assert leaked not in blob, (path.name, leaked)


def test_unreadable_id_number_is_explained_as_not_checked(client, services):
    assessed(services, "NEEDS_ATTENTION", "NOT_CHECKED", [reason("MISSING_ID_NUMBER"), reason("NAME_MISMATCH")])
    run = start(client, "kyc_review", 31)
    k = run["state"]["kyc"]
    assert (k["band"], k["id_compared"], k["priority"]) == ("NOT_CHECKED", False, "NORMAL")
    assert "identity_risk" not in kyc_path(run)  # no positive indicator: nothing to escalate
    route = [t for t in run["state"]["trace"] if t.get("to") == "explain"][-1]
    assert "not checked" in route["reason"]
    text = " ".join(p["text"] for p in run["state"]["draft"]["points"])
    assert "not checked, because the ID number could not be read" in text
    assert "Identity check: identity check incomplete" in text and "LOW" not in text
    queue = client.get("/agents/review-tasks", params={"band": "NOT_CHECKED"}, headers=ADMIN).json()
    assert [(t["subject_id"], t["risk_band"]) for t in queue] == [(31, "NOT_CHECKED")]
    assert client.get("/agents/review-tasks", params={"band": "LOW"}, headers=ADMIN).json() == []
