"""Live: claim supporting documents through the gateway (upload, automatic checks, access control, admin review).

All documents are fictional and generated on the fly.
"""

import time
import uuid
from datetime import date

from tests.conftest import API, make_pdf, register_customer

CARD = {"card_number": "4111 1111 1111 1111", "card_expiry": "12/30", "card_cvv": "123", "card_holder": "Meera Iyer"}


def _active_policy(http, h, insured="Meera Iyer") -> dict:
    plans = http.get(f"{API}/catalog/plans", params={"category": "health"}).json()
    plan = next(p for p in plans if p["min_age"] <= 35 <= p["max_age"])
    quote = http.post(
        f"{API}/quotes", headers=h, json={"plan_id": plan["id"], "age": 35, "members": 1, "term_years": 1}
    )
    assert quote.status_code == 201, quote.text
    policy = http.post(f"{API}/policies", headers=h, json={"quote_id": quote.json()["id"], "insured_name": insured})
    assert policy.status_code == 201, policy.text
    pay = http.post(
        f"{API}/payments",
        headers={**h, "Idempotency-Key": uuid.uuid4().hex},
        json={**CARD, "policy_id": policy.json()["id"]},
    )
    assert pay.status_code == 201, pay.text
    return policy.json()


def _wait_checked(http, url, h, timeout=30.0) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        body = http.get(url, headers=h).json()
        if all(d["verification_status"] != "PENDING" for d in body["documents"]) or time.monotonic() > deadline:
            return body
        time.sleep(0.5)


def test_claim_documents_end_to_end(http, admin_headers):
    _, h = register_customer(http, "Meera Iyer")
    policy = _active_policy(http, h)
    claim = http.post(
        f"{API}/claims",
        headers=h,
        json={
            "policy_id": policy["id"],
            "claim_type": "hospitalization",
            "incident_date": date.today().isoformat(),
            "amount_claimed": 30000,
            "description": "Day-care procedure at a fictional hospital (e2e test).",
        },
    ).json()
    docs_url = f"{API}/claims/{claim['id']}/documents"
    number = f"E2E-{uuid.uuid4().hex[:6].upper()}"
    invoice = make_pdf(
        [
            "Lotus Care Hospital (fictional)",
            f"Invoice No: {number}",
            f"Invoice Date: {date.today():%d/%m/%Y}",
            "Patient Name: Meera Iyer",
            "Grand Total: Rs. 30,000.00",
        ]
    )

    # Upload through the gateway; checks run in the background
    r = http.post(
        docs_url, headers=h, files={"file": ("invoice.pdf", invoice, "application/pdf")}, data={"doc_type": "invoice"}
    )
    assert r.status_code == 201, r.text
    doc = r.json()
    body = _wait_checked(http, docs_url, h)
    checked = body["documents"][0]
    assert checked["verification_status"] == "CHECKS_PASSED", checked["findings"]
    assert checked["extracted"]["invoice_number"] == number and checked["extracted"]["amount"] == 30000.0
    assert body["summary"]["overall"] == "CHECKS_PASSED"

    # Malicious upload rejected; strangers can't see or download
    bad = http.post(docs_url, headers=h, files={"file": ("invoice.pdf", b"MZ\x90\x00" * 64, "application/pdf")})
    assert bad.status_code == 400
    _, stranger = register_customer(http)
    assert http.get(docs_url, headers=stranger).status_code == 404
    assert http.get(f"{docs_url}/{doc['id']}/file", headers=stranger).status_code == 404

    # Admin sees details, downloads, verifies; the claim decision stays manual
    admin_doc = http.get(docs_url, headers=admin_headers).json()["documents"][0]
    assert admin_doc["ocr_engine"] == "pdf-text" and number in admin_doc["ocr_text_preview"]
    f = http.get(f"{docs_url}/{doc['id']}/file", headers=admin_headers)
    assert f.status_code == 200 and f.content == invoice and f.headers["content-disposition"].startswith("attachment")
    r = http.post(f"{docs_url}/{doc['id']}/review", headers=admin_headers, json={"decision": "VERIFIED"})
    assert r.status_code == 200 and r.json()["review_decision"] == "VERIFIED"
    assert http.get(f"{API}/claims/{claim['id']}", headers=h).json()["status"] == "SUBMITTED"
    review = f"{API}/claims/{claim['id']}/review"
    assert http.post(review, headers=admin_headers, json={"action": "start_review"}).status_code == 200
    r = http.post(review, headers=admin_headers, json={"action": "approve", "amount_approved": 30000})
    assert r.status_code == 200 and r.json()["status"] == "APPROVED"
    # Closed claims accept no more documents
    late = http.post(docs_url, headers=h, files={"file": ("more.pdf", make_pdf(["Extra page"]), "application/pdf")})
    assert late.status_code == 409
