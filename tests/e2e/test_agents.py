"""Live: the LangGraph agent-service through the gateway (P0 foundations).

An admin starts an advisory claim review on demand; the Claim agent hands off to the Fraud agent; the run stops at
human review without touching the claim; the admin decides on the EXISTING claims endpoint and resumes the run, which
records the outcome. A customer asks the support agent about their own claim and cannot see anyone else's.
Fake AI provider only; all data is fictional.
"""

import time
from datetime import date

from tests.conftest import API, register_customer
from tests.e2e.test_claim_documents import _active_policy


def _wait_run(http, run_id, headers, timeout=60.0) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        run = http.get(f"{API}/agents/runs/{run_id}", headers=headers)
        assert run.status_code == 200, run.text
        body = run.json()
        if body["status"] != "RUNNING" or time.monotonic() > deadline:
            return body
        time.sleep(0.5)


def _claim(http, h, policy) -> dict:
    r = http.post(
        f"{API}/claims",
        headers=h,
        json={
            "policy_id": policy["id"],
            "claim_type": "hospitalization",
            "incident_date": date.today().isoformat(),
            "amount_claimed": 25000,
            "description": "Fictional day-care procedure (agent e2e test).",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_claim_review_agents_stop_for_a_person_and_record_the_decision(http, admin_headers):
    _, h = register_customer(http, "Kavya Menon")
    policy = _active_policy(http, h, insured="Kavya Menon")
    claim = _claim(http, h, policy)

    assert (
        http.post(
            f"{API}/agents/cases", headers=h, json={"kind": "claim_review", "subject_id": claim["id"]}
        ).status_code
        == 403
    )
    r = http.post(
        f"{API}/agents/cases", headers=admin_headers, json={"kind": "claim_review", "subject_id": claim["id"]}
    )
    assert r.status_code == 202, r.text
    run = _wait_run(http, r.json()["id"], admin_headers)
    assert run["status"] == "WAITING_REVIEW", run
    state = run["state"]
    assert state["completed_agents"] == ["claim_agent", "fraud_agent"]
    assert {k.split(":")[0] for k in state["evidence"]} >= {
        "claim_review_bundle",
        "policy_details",
        "customer_kyc_status",
    }
    assert state["draft"]["advisory"] is True and state["draft"]["recommendation"] is None
    assert any(s["node"] == "human_review" and s["status"] == "waiting" for s in run["steps"])
    # the agents read the claim but did not change it
    assert http.get(f"{API}/claims/{claim['id']}", headers=h).json()["status"] == "SUBMITTED"

    # a person decides on the existing endpoint, then closes the review step
    for body in ({"action": "start_review"}, {"action": "approve", "amount_approved": 25000}):
        assert http.post(f"{API}/claims/{claim['id']}/review", headers=admin_headers, json=body).status_code == 200
    done = http.post(f"{API}/agents/runs/{run['id']}/resume", headers=admin_headers, json={"agreed": True})
    assert done.status_code == 200 and done.json()["status"] == "COMPLETED", done.text
    final = http.get(f"{API}/agents/runs/{run['id']}", headers=admin_headers).json()
    assert final["state"]["hitl"]["observed_outcome"] == "APPROVED"


def test_support_agent_answers_from_the_customers_own_records(http):
    _, alice = register_customer(http, "Nisha Rao")
    claim = _claim(http, alice, _active_policy(http, alice, insured="Nisha Rao"))
    r = http.post(
        f"{API}/agents/support/messages", headers=alice, json={"message": f"Status of claim {claim['claim_number']}?"}
    )
    assert r.status_code == 200, r.text
    assert f"{claim['claim_number']} is submitted" in r.json()["reply"]["text"]
    run = http.get(f"{API}/agents/runs/{r.json()['run_id']}", headers=alice).json()
    assert set(run) == {"id", "status", "reply"}  # no evidence, findings or traces for customers

    _, bob = register_customer(http, "Arjun Das")
    other = http.post(
        f"{API}/agents/support/messages", headers=bob, json={"message": f"Status of claim {claim['claim_number']}?"}
    )
    assert other.status_code == 200 and claim["claim_number"] not in str(other.json()["reply"]["cards"])
    assert http.get(f"{API}/agents/runs/{r.json()['run_id']}", headers=bob).status_code == 404
