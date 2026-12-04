"""Live: digital KYC through the gateway (consent, upload, OCR checks, privacy, manual admin approval).

The identity document is fictional and generated on the fly, with a random fictional PAN per run.
"""

import json
import random
import string
import time

from tests.conftest import API, make_pdf, register_customer


def _fictional_pan() -> str:
    letters = random.choices(string.ascii_uppercase, k=4)
    return f"{letters[0]}{letters[1]}{letters[2]}P{letters[3]}{random.randint(0, 9999):04d}Z"


def _wait_checked(http, h, timeout=30.0) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        body = http.get(f"{API}/customers/me/kyc", headers=h).json()
        if body["status"] != "PENDING" or time.monotonic() > deadline:
            return body
        time.sleep(0.5)


def test_kyc_upload_checks_and_admin_approval(http, admin_headers):
    _, h = register_customer(http, "Kavya Rao")
    profile = http.put(f"{API}/customers/me", headers=h, json={"full_name": "Kavya Rao", "date_of_birth": "1992-03-04"})
    assert profile.status_code == 200, profile.text
    assert http.get(f"{API}/customers/me/kyc", headers=h).json()["status"] == "NOT_SUBMITTED"

    pan = _fictional_pan()
    card = make_pdf(
        ["SPECIMEN - FICTIONAL", "Permanent Account Number", pan, "Name", "KAVYA RAO", "Date of Birth", "04/03/1992"]
    )
    no_consent = http.post(
        f"{API}/customers/me/kyc",
        headers=h,
        files={"file": ("pan.pdf", card, "application/pdf")},
        data={"doc_type": "PAN"},
    )
    assert no_consent.status_code == 400
    r = http.post(
        f"{API}/customers/me/kyc",
        headers=h,
        files={"file": ("pan.pdf", card, "application/pdf")},
        data={"doc_type": "PAN", "consent": "true"},
    )
    assert r.status_code == 201, r.text

    body = _wait_checked(http, h)
    sub = body["submissions"][0]
    assert body["status"] == "UNDER_REVIEW" and sub["verification_status"] == "CHECKS_PASSED", sub["findings"]
    assert pan not in json.dumps(body) and sub["extracted"]["id_number_masked"].endswith(pan[-4:])

    # identity fields are locked while KYC is open; others can change
    assert http.put(f"{API}/customers/me", headers=h, json={"full_name": "Someone Else"}).status_code == 409
    _, stranger = register_customer(http)
    assert http.get(f"{API}/customers/kyc/{sub['id']}/file", headers=stranger).status_code == 404
    assert http.get(f"{API}/customers/kyc", headers=h).status_code == 403

    listed = http.get(f"{API}/customers/kyc", headers=admin_headers, params={"status": "OPEN"}).json()
    assert any(s["id"] == sub["id"] for s in listed)
    detail = http.get(f"{API}/customers/kyc/{sub['id']}", headers=admin_headers).json()
    assert detail["ocr_engine"] == "pdf-text" and pan not in json.dumps(detail)
    download = http.get(f"{API}/customers/kyc/{sub['id']}/file", headers=admin_headers)
    assert download.status_code == 200 and download.headers["content-disposition"].startswith("attachment")

    decision = http.post(
        f"{API}/customers/kyc/{sub['id']}/review", headers=admin_headers, json={"decision": "VERIFIED"}
    )
    assert decision.status_code == 200, decision.text
    final = http.get(f"{API}/customers/me/kyc", headers=h).json()
    assert final["status"] == "VERIFIED" and final["can_submit"] is False
    notes = http.get(f"{API}/notifications", headers=h).json()
    assert any(n["type"] == "KYC_VERIFIED" for n in notes)
