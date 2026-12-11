"""Live, two phases around a restart: paused agent workflows, support conversations and escalations survive restarts,
and the core app is unaffected.

Run by scripts/ci/live-tests.sh (and by hand, natively) with AGENT_RESTART_STATE=<file>:
  AGENT_RESTART_PHASE=prepare  - a customer files a claim; an admin starts an advisory claim review, which pauses at
                                 human review (LangGraph interrupt, checkpoint written). Ids and tokens go to the file.
  ... restart the databases (postgres, knowledge-db) and the services, agent-service included ...
  AGENT_RESTART_PHASE=verify   - the run is still waiting with its evidence (restored from the checkpoint), the claim
                                 and policy are unchanged and readable, a person decides on the existing endpoint, and
                                 the resumed run completes and records that decision.
  P5 adds: a paused KYC review whose human decision is made BEFORE the restart (decision, evidence and review task
  must survive; the resumed run records it), a support conversation waiting for the answer to a clarifying question,
  and an open support escalation that an admin resolves after the restart.
Without AGENT_RESTART_PHASE both tests are skipped: they only make sense around a restart.
Fake AI provider only; all data is fictional; the state file holds throwaway test tokens of a disposable stack.
"""

import json
import os
import uuid
from pathlib import Path

import pytest

from tests.conftest import API, make_pdf, register_customer
from tests.e2e.test_agents import _claim, _wait_run
from tests.e2e.test_claim_documents import _active_policy
from tests.e2e.test_kyc import _fictional_pan, _wait_checked

PHASE = os.getenv("AGENT_RESTART_PHASE", "")
STATE = Path(os.getenv("AGENT_RESTART_STATE", "agent-restart-state.json"))


def _save(key: str, value: dict) -> None:
    saved = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() and STATE.stat().st_size else {}
    saved[key] = value
    STATE.write_text(json.dumps(saved), encoding="utf-8")


def _load(key: str) -> dict:
    return json.loads(STATE.read_text(encoding="utf-8"))[key]


@pytest.mark.skipif(PHASE != "prepare", reason="runs only before a restart (AGENT_RESTART_PHASE=prepare)")
def test_prepare_a_paused_agent_workflow(http, admin_headers):
    _, h = register_customer(http, "Ishaan Kapoor")
    policy = _active_policy(http, h, insured="Ishaan Kapoor")
    claim = _claim(http, h, policy)
    r = http.post(
        f"{API}/agents/cases", headers=admin_headers, json={"kind": "claim_review", "subject_id": claim["id"]}
    )
    assert r.status_code == 202, r.text
    run = _wait_run(http, r.json()["id"], admin_headers)
    assert run["status"] == "WAITING_REVIEW", run
    _save(
        "claim",
        {
            "run_id": run["id"],
            "claim_id": claim["id"],
            "policy_id": policy["id"],
            "customer": h,
            "evidence": sorted(run["state"]["evidence"]),
            "completed_agents": run["state"]["completed_agents"],
        },
    )


@pytest.mark.skipif(PHASE != "prepare", reason="runs only before a restart (AGENT_RESTART_PHASE=prepare)")
def test_prepare_a_paused_kyc_review_with_the_decision_already_made(http, admin_headers):
    name = "Meher Joshi"
    _, h = register_customer(http, name)
    profile = {"full_name": name, "date_of_birth": "1990-03-04"}
    assert http.put(f"{API}/customers/me", headers=h, json=profile).status_code == 200
    card = make_pdf(["SPECIMEN - FICTIONAL", "Permanent Account Number", _fictional_pan(), "Name", name.upper(),
                     "Date of Birth", "04/03/1990", f"Scan {uuid.uuid4().hex[:6]}"])  # fmt: skip
    r = http.post(
        f"{API}/customers/me/kyc",
        headers=h,
        files={"file": ("pan.pdf", card, "application/pdf")},
        data={"doc_type": "PAN", "consent": "true"},
    )
    assert r.status_code == 201, r.text
    sid = _wait_checked(http, h)["submissions"][0]["id"]
    r = http.post(f"{API}/agents/cases", headers=admin_headers, json={"kind": "kyc_review", "subject_id": sid})
    assert r.status_code == 202, r.text
    run = _wait_run(http, r.json()["id"], admin_headers)
    assert run["status"] == "WAITING_REVIEW", run
    # the person decides on the existing KYC endpoint before the restart; the run is resumed only afterwards
    decided = http.post(f"{API}/customers/kyc/{sid}/review", headers=admin_headers, json={"decision": "VERIFIED"})
    assert decided.status_code == 200, decided.text
    _save(
        "kyc",
        {
            "run_id": run["id"],
            "submission_id": sid,
            "customer": h,
            "evidence": sorted(run["state"]["evidence"]),
            "note": run["state"]["kyc"]["note"],
            "steps": len(run["steps"]),
        },
    )


@pytest.mark.skipif(PHASE != "prepare", reason="runs only before a restart (AGENT_RESTART_PHASE=prepare)")
def test_prepare_a_support_conversation_and_an_open_escalation(http):
    _, h = register_customer(http, "Kiran Shah")
    claim = _claim(http, h, _active_policy(http, h, insured="Kiran Shah"))
    r = http.post(f"{API}/agents/support/chat", headers=h, json={"message": "status"})
    assert r.status_code == 200, r.text
    asked = r.json()
    assert asked["reply"]["clarification"]["options"] == ["claim", "policy", "payment", "KYC"]
    e = http.post(f"{API}/agents/support/chat", headers=h, json={"message": "Please call me back", "escalate": True})
    assert e.status_code == 200, e.text
    escalation = e.json()["reply"]["escalation"]
    assert escalation["status"] == "OPEN"
    _save(
        "support",
        {
            "customer": h,
            "conversation_id": asked["conversation_id"],
            "claim_number": claim["claim_number"],
            "escalation_id": escalation["id"],
            "escalation_conversation": e.json()["conversation_id"],
        },
    )


@pytest.mark.skipif(PHASE != "prepare", reason="runs only before a restart (AGENT_RESTART_PHASE=prepare)")
def test_prepare_chat_memory(http):
    _, h = register_customer(http, "Anil Rao")
    claim = _claim(http, h, _active_policy(http, h, insured="Anil Rao"))
    r = http.post(f"{API}/agents/support/chat", headers=h, json={"message": "Where is my claim?"})
    assert r.status_code == 200 and claim["claim_number"] in r.json()["reply"]["text"], r.text
    _save("memory", {"customer": h, "conversation_id": r.json()["conversation_id"],
                     "claim_number": claim["claim_number"]})  # fmt: skip


@pytest.mark.skipif(PHASE != "verify", reason="runs only after a restart (AGENT_RESTART_PHASE=verify)")
def test_chat_memory_survives_the_restart(http):
    """P7: the topic (short-term) and the earlier conversation (episodic) are in the database, not in the process."""
    saved = _load("memory")
    h = saved["customer"]
    body = {"message": "and when was it submitted?", "conversation_id": saved["conversation_id"]}
    r = http.post(f"{API}/agents/support/chat", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["reply"]["intents"] == ["claim_status"] and saved["claim_number"] in r.json()["reply"]["text"]
    new = http.post(f"{API}/agents/support/chat", headers=h, json={"message": "What about my claim from last time?"})
    assert new.status_code == 200 and saved["claim_number"] in new.json()["reply"]["text"], new.text
    history = http.get(f"{API}/agents/support/history", headers=h).json()
    assert any(c["refs"].get("claim_status") == [saved["claim_number"]] for c in history["conversations"]), history


@pytest.mark.skipif(PHASE != "verify", reason="runs only after a restart (AGENT_RESTART_PHASE=verify)")
def test_paused_workflow_and_core_data_survive_the_restart(http, admin_headers):
    saved = _load("claim")
    h, run_id, claim_id = saved["customer"], saved["run_id"], saved["claim_id"]

    # the paused run, its shared state and its open review step are all still there
    run = http.get(f"{API}/agents/runs/{run_id}", headers=admin_headers).json()
    assert run["status"] == "WAITING_REVIEW", run
    assert sorted(run["state"]["evidence"]) == saved["evidence"]
    assert run["state"]["completed_agents"] == saved["completed_agents"]
    tasks = http.get(f"{API}/agents/review-tasks", headers=admin_headers)
    assert tasks.status_code == 200, tasks.text
    assert any(t["run_id"] == run_id and t["status"] == "OPEN" for t in tasks.json()), tasks.json()

    # core application: the customer's policy and claim survived, unchanged by the agents
    policy = http.get(f"{API}/policies/{saved['policy_id']}", headers=h)
    assert policy.status_code == 200 and policy.json()["status"] == "ACTIVE", policy.text
    claim = http.get(f"{API}/claims/{claim_id}", headers=h)
    assert claim.status_code == 200 and claim.json()["status"] == "SUBMITTED", claim.text
    assert any(c["id"] == claim_id for c in http.get(f"{API}/claims", headers=h).json())

    # a person decides on the existing endpoint; the restored graph resumes and records that decision
    for body in ({"action": "start_review"}, {"action": "reject", "remarks": "Fictional: not covered (restart test)."}):
        r = http.post(f"{API}/claims/{claim_id}/review", headers=admin_headers, json=body)
        assert r.status_code == 200, r.text
    done = http.post(f"{API}/agents/runs/{run_id}/resume", headers=admin_headers, json={"agreed": False})
    assert done.status_code == 200 and done.json()["status"] == "COMPLETED", done.text
    final = http.get(f"{API}/agents/runs/{run_id}", headers=admin_headers).json()
    assert final["state"]["hitl"]["observed_outcome"] == "REJECTED"
    assert any(s["node"] == "record_outcome" for s in final["steps"])


@pytest.mark.skipif(PHASE != "verify", reason="runs only after a restart (AGENT_RESTART_PHASE=verify)")
def test_paused_kyc_review_keeps_the_decision_evidence_and_task(http, admin_headers):
    saved = _load("kyc")
    run_id, sid = saved["run_id"], saved["submission_id"]
    run = http.get(f"{API}/agents/runs/{run_id}", headers=admin_headers).json()
    assert run["status"] == "WAITING_REVIEW", run
    assert sorted(run["state"]["evidence"]) == saved["evidence"]
    assert run["state"]["kyc"]["note"] == saved["note"] and len(run["steps"]) == saved["steps"]
    tasks = http.get(f"{API}/agents/review-tasks", headers=admin_headers, params={"kind": "kyc_review"}).json()
    assert any(t["run_id"] == run_id and t["status"] == "OPEN" for t in tasks), tasks
    # the human decision made before the restart is still the decision of record, unchanged by any agent
    detail = http.get(f"{API}/customers/kyc/{sid}", headers=admin_headers).json()
    assert detail["review_decision"] == "VERIFIED", detail
    assert http.get(f"{API}/customers/me/kyc", headers=saved["customer"]).json()["status"] == "VERIFIED"
    done = http.post(f"{API}/agents/runs/{run_id}/resume", headers=admin_headers, json={"agreed": True})
    assert done.status_code == 200 and done.json()["status"] == "COMPLETED", done.text
    final = http.get(f"{API}/agents/runs/{run_id}", headers=admin_headers).json()
    assert final["state"]["hitl"]["observed_outcome"] == "VERIFIED"
    closed = http.get(f"{API}/agents/review-tasks", headers=admin_headers, params={"status": "RESOLVED"}).json()
    assert any(t["run_id"] == run_id for t in closed)


@pytest.mark.skipif(PHASE != "verify", reason="runs only after a restart (AGENT_RESTART_PHASE=verify)")
def test_support_conversation_and_escalation_survive_the_restart(http, admin_headers):
    saved = _load("support")
    h = saved["customer"]
    # the clarifying question asked before the restart is still pending: a one-word answer resolves it
    r = http.post(
        f"{API}/agents/support/chat", headers=h, json={"message": "claim", "conversation_id": saved["conversation_id"]}
    )
    assert r.status_code == 200, r.text
    reply = r.json()["reply"]
    assert reply["intents"] == ["claim_status"] and saved["claim_number"] in reply["text"], reply
    # the open escalation is still in the admin queue, is not duplicated, and only an admin resolves it
    queue = http.get(f"{API}/agents/support/escalations", headers=admin_headers).json()
    assert [e["id"] for e in queue if e["id"] == saved["escalation_id"]] == [saved["escalation_id"]]
    again = http.post(
        f"{API}/agents/support/chat",
        headers=h,
        json={"message": "Still waiting", "escalate": True, "conversation_id": saved["escalation_conversation"]},
    )
    assert again.status_code == 200 and again.json()["reply"]["escalation"]["id"] == saved["escalation_id"]
    done = http.post(
        f"{API}/agents/support/escalations/{saved['escalation_id']}/resolve",
        headers=admin_headers,
        json={"note": "Called back after the restart"},
    )
    assert done.status_code == 200 and done.json()["status"] == "RESOLVED", done.text
