"""Read-only KYC summary for the agent-service (GET /internal/customers/kyc/{id}/summary). Fictional documents."""

import itertools
import json

import pytest
from kyc_docs import new_pan, pan_lines, text_pdf

from coverwise_common import ocr
from coverwise_common.testing import auth_header, internal_header

ADMIN = auth_header(1, "admin")
_ids = itertools.count(9000)


@pytest.fixture(autouse=True)
def ocr_engine(monkeypatch):
    monkeypatch.delenv("OCR_ENGINE", raising=False)
    ocr.get_ocr_engine.cache_clear()
    yield
    ocr.get_ocr_engine.cache_clear()


def _customer(client, name="Asha Verma", dob="1990-08-15"):
    uid = next(_ids)
    headers = auth_header(uid)
    assert (
        client.put("/customers/me", json={"full_name": name, "date_of_birth": dob}, headers=headers).status_code == 200
    )
    return uid, headers


def _submit(client, headers, data):
    r = client.post(
        "/customers/me/kyc",
        files={"file": ("card.pdf", data, "application/pdf")},
        data={"doc_type": "PAN", "consent": "true"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_summary_needs_the_internal_token(client):
    _, h = _customer(client)
    sid = _submit(client, h, text_pdf(pan_lines(number=new_pan())))
    url = f"/internal/customers/kyc/{sid}/summary"
    assert client.get(url).status_code in (401, 403)
    assert client.get(url, headers=ADMIN).status_code in (401, 403)
    assert client.get("/internal/customers/kyc/999999/summary", headers=internal_header()).status_code == 404


def test_summary_has_findings_but_no_identity_data(client):
    uid, h = _customer(client)
    pan = new_pan()  # unique per test: a shared number would (correctly) be flagged as ID_IN_USE
    sid = _submit(client, h, text_pdf(pan_lines(number=pan)))
    r = client.get(f"/internal/customers/kyc/{sid}/summary", headers=internal_header())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user_id"] == uid and body["verification_status"] == "CHECKS_PASSED"
    assert body["fields_found"] == {"name": True, "date_of_birth": True, "id_number": True}
    assert body["customer_history"] == {"submissions": 1, "rejected": 0, "is_latest": True}
    assert body["overall_status"] == "UNDER_REVIEW" and body["review_decision"] is None
    text = json.dumps(body)
    masked = "X" * (len(pan) - 4) + pan[-4:]
    for leaked in (pan, masked, "ASHA VERMA", "Asha Verma", "1990-08-15", "sha256", "storage_key", "ocr"):
        assert leaked not in text, leaked


def test_summary_explains_cross_account_findings_without_naming_the_account(client):
    other, a = _customer(client)
    shared = new_pan()
    _submit(client, a, text_pdf(pan_lines(number=shared)))
    _, b = _customer(client)
    sid = _submit(client, b, text_pdf(pan_lines(number=shared, dob="15-08-1990")))
    body = client.get(f"/internal/customers/kyc/{sid}/summary", headers=internal_header()).json()
    finding = next(f for f in body["findings"] if f["code"] == "ID_IN_USE")
    assert finding["severity"] == "flag" and "another account" in finding["message"]
    assert str(other) not in json.dumps(body["findings"])


def test_summary_is_read_only(client):
    _, h = _customer(client)
    sid = _submit(client, h, text_pdf(pan_lines(number=new_pan())))
    before = client.get("/customers/me/kyc", headers=h).json()
    client.get(f"/internal/customers/kyc/{sid}/summary", headers=internal_header())
    assert client.get("/customers/me/kyc", headers=h).json() == before
    url = f"/internal/customers/kyc/{sid}/summary"
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)(url, headers=internal_header()).status_code == 405
