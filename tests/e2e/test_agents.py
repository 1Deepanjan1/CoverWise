"""Live: the LangGraph agent-service through the gateway (P0 foundations, P1 Fraud, P2 KYC, P3 Claim Assessment).

An admin starts an advisory claim review on demand; the Claim Assessment agent assesses the claim with cited policy
wording (RAG) and hands off to the Fraud agent; the run stops at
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
    assert state["completed_agents"] == ["fraud_agent", "claim_agent"]  # the fraud agent runs inside the claim agent
    assert {k.split(":")[0] for k in state["evidence"]} >= {
        "claim_review_bundle",
        "claim_assessment",
        "policy_details",
        "customer_kyc_status",
        "policy_wording_search",
    }
    # P3: the claim assessment. The policy started today and this is an illness, so the initial waiting period applies;
    # no documents were uploaded, so evidence is missing. Advisory only.
    c = state["claim"]
    assert c["status"] == "ASSESSED" and c["advisory"] is True, c
    codes = {r["code"] for r in c["reasons"]}
    assert {"INITIAL_WAITING_PERIOD", "NO_DOCUMENTS"} <= codes, codes
    assert c["suggestion"] in ("LIKELY_NOT_PAYABLE", "NEEDS_INFORMATION") and c["missing_evidence"]
    assert c["payable_range"]["high"] <= 25000 and c["payable_range"]["if_admissible"] is True
    # citations come from the real policy wording (rag-service), each from a section that matches its topic
    assert c["citations"], c["coverage"]
    words = {
        "cover": ("covered", "benefit", "about this policy", "sum assured"),
        "exclusions": ("exclusion",),
        "waiting_periods": ("waiting period",),
        "limits": ("co-payment", "limit", "deductible"),
        "claims": ("claim",),
    }
    for cite in c["citations"]:
        assert any(w in cite["section"].lower() for w in words[cite["topic"]]), cite
        assert cite["title"].endswith("Policy Wording") and cite["untrusted"] is True
    assert "Kavya" not in str(c) and "day-care" not in str(c)  # no names, and the description is not copied
    queue = http.get(f"{API}/agents/review-tasks", headers=admin_headers).json()
    assert any(t["subject_id"] == claim["id"] and t["claim_suggestion"] == c["suggestion"] for t in queue)
    mine = http.get(f"{API}/claims/{claim['id']}", headers=h).text.lower()
    assert "payable" not in mine and "assessment" not in mine
    assert http.get(f"{API}/internal/claims/{claim['id']}/assessment", headers=h).status_code in (401, 403, 404)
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


def test_kyc_agent_notes_a_shared_id_and_waits_for_the_admin_decision(http, admin_headers):
    """P2: two accounts submit the same PAN; the KYC agent's note flags it and a person decides on the KYC endpoint."""
    from tests.e2e.test_kyc import _fictional_pan, _wait_checked

    pan = _fictional_pan()
    subs = []
    for name in ("Rohan Iyer", "Rohan Iyer"):
        _, h = register_customer(http, name)
        assert (
            http.put(
                f"{API}/customers/me", headers=h, json={"full_name": name, "date_of_birth": "1991-06-12"}
            ).status_code
            == 200
        )
        card = make_pdf(["SPECIMEN - FICTIONAL", "Permanent Account Number", pan, "Name", name.upper(),
                         "Date of Birth", "12/06/1991", f"Scan {uuid.uuid4().hex[:6]}"])  # fmt: skip
        r = http.post(
            f"{API}/customers/me/kyc",
            headers=h,
            files={"file": ("pan.pdf", card, "application/pdf")},
            data={"doc_type": "PAN", "consent": "true"},
        )
        assert r.status_code == 201, r.text
        subs.append((h, _wait_checked(http, h)["submissions"][0]["id"]))
    h, sid = subs[1]

    case = {"kind": "kyc_review", "subject_id": sid}
    assert http.post(f"{API}/agents/cases", headers=h, json=case).status_code == 403
    r = http.post(f"{API}/agents/cases", headers=admin_headers, json=case)
    assert r.status_code == 202, r.text
    run = _wait_run(http, r.json()["id"], admin_headers)
    assert run["status"] == "WAITING_REVIEW", run
    kyc = run["state"]["kyc"]
    assert (kyc["status"], kyc["note"], kyc["band"]) == ("ASSESSED", "NEEDS_ATTENTION", "MEDIUM"), kyc
    assert "ID_IN_USE" in [x["code"] for x in kyc["reasons"]]
    assert any(s["node"] == "identity_risk" for s in run["steps"])
    blob = str(run["state"])
    assert pan not in blob and pan[-4:] not in blob and "Rohan" not in blob and "1991" not in blob
    assert run["state"]["draft"]["recommendation"] is None

    # the agent decided nothing; the admin decides on the existing KYC endpoint, then closes the review step
    detail = http.get(f"{API}/customers/kyc/{sid}", headers=admin_headers).json()
    assert detail["review_decision"] is None
    assert http.get(f"{API}/agents/runs/{run['id']}", headers=h).status_code == 404
    assert http.get(f"{API}/agents/review-tasks", headers=h).status_code == 403
    queue = http.get(f"{API}/agents/review-tasks", headers=admin_headers, params={"kind": "kyc_review"}).json()
    assert any(t["subject_id"] == sid and t["kyc_note"] == "NEEDS_ATTENTION" for t in queue)
    decision = {"decision": "REJECTED", "note": "Same ID number as another account (fictional test)."}
    assert http.post(f"{API}/customers/kyc/{sid}/review", headers=admin_headers, json=decision).status_code == 200
    done = http.post(f"{API}/agents/runs/{run['id']}/resume", headers=admin_headers, json={"agreed": True})
    assert done.status_code == 200 and done.json()["status"] == "COMPLETED", done.text
    final = http.get(f"{API}/agents/runs/{run['id']}", headers=admin_headers).json()
    assert final["state"]["hitl"]["observed_outcome"] == "REJECTED"
    assert "fraud" not in http.get(f"{API}/customers/me/kyc", headers=h).text.lower()
