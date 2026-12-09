"""Live: the LangGraph agent-service through the gateway (P0 foundations, P1 Fraud Detection Agent).

An admin starts an advisory claim review on demand; the Claim agent hands off to the Fraud agent; the run stops at
human review without touching the claim; the admin decides on the EXISTING claims endpoint and resumes the run, which
records the outcome. A customer asks the support agent about their own claim and cannot see anyone else's.
Fake AI provider only; all data is fictional.
"""

import time
import uuid
from datetime import date

from tests.conftest import API, make_pdf, register_customer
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


def _upload(http, h, claim_id, pdf: bytes) -> None:
    r = http.post(
        f"{API}/claims/{claim_id}/documents",
        headers=h,
        files={"file": ("bill.pdf", pdf, "application/pdf")},
        data={"doc_type": "invoice"},
    )
    assert r.status_code == 201, r.text


def test_fraud_agent_flags_a_bill_reused_by_another_customer_without_touching_the_claim(http, admin_headers):
    """P1: the same bill file in two customers' claims is HIGH risk; advisory only and hidden from customers."""
    bill = make_pdf(
        [
            "Lotus Care Hospital (fictional)",
            f"Invoice No: LC-{uuid.uuid4().hex[:8].upper()}",
            f"Invoice Date: {date.today():%d/%m/%Y}",
            "Patient Name: Rhea Kapoor",
            "Grand Total: Rs. 25,000.00",
        ]
    )
    _, first = register_customer(http, "Rhea Kapoor")
    _upload(http, first, _claim(http, first, _active_policy(http, first, insured="Rhea Kapoor"))["id"], bill)
    _, h = register_customer(http, "Arjun Sen")
    claim = _claim(http, h, _active_policy(http, h, insured="Arjun Sen"))
    _upload(http, h, claim["id"], bill)  # the other customer's bill, byte for byte

    case = {"kind": "fraud_screen", "subject_id": claim["id"]}
    r = http.post(f"{API}/agents/cases", headers=admin_headers, json=case)
    assert r.status_code == 202, r.text
    run = _wait_run(http, r.json()["id"], admin_headers)
    assert run["status"] == "WAITING_REVIEW", run
    fraud = run["state"]["fraud"]
    assert fraud["status"] == "SCORED" and fraud["band"] == "HIGH" and fraud["escalated"] is True, fraud
    dup = next(s for s in fraud["signals"] if s["code"] == "DUPLICATE_FILE_OTHER_CUSTOMER")
    assert dup["points"] == 65 and dup["evidence"] and dup["next_step"]
    assert "Rhea" not in str(fraud) and "Arjun" not in str(fraud)  # evidence cites claims and documents, not people
    assert fraud["explanation"]["explained_by"] == "template"  # fake provider: no model call
    assert run["state"]["draft"]["recommendation"] is None

    # advisory only: the claim is unchanged and in the admin's high-risk queue
    assert http.get(f"{API}/claims/{claim['id']}", headers=h).json()["status"] == "SUBMITTED"
    queue = http.get(f"{API}/agents/review-tasks", headers=admin_headers, params={"band": "HIGH"}).json()
    assert any(t["subject_id"] == claim["id"] and t["priority"] == "HIGH" for t in queue)

    # customers never see it
    assert http.get(f"{API}/agents/runs/{run['id']}", headers=h).status_code == 404
    assert http.get(f"{API}/agents/review-tasks", headers=h).status_code == 403
    assert http.get(f"{API}/internal/claims/{claim['id']}/fraud-signals", headers=h).status_code in (401, 403, 404)
    mine = http.get(f"{API}/claims/{claim['id']}", headers=h).text.lower()
    assert "fraud" not in mine and "risk" not in mine
