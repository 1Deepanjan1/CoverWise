"""Digital KYC: upload, OCR extraction, cross-verification, privacy, and manual admin approval.

All identity documents are fictional (tests/kyc_docs.py).
"""

import itertools
import json
from datetime import date

import pytest
from kyc_docs import (
    AADHAAR,
    AADHAAR_BAD,
    LICENCE,
    PAN,
    PASSPORT,
    aadhaar_lines,
    card_png,
    licence_lines,
    new_pan,
    pan_lines,
    passport_lines,
    text_pdf,
)

from app import kyc_checks
from coverwise_common import ocr
from coverwise_common.testing import auth_header, internal_header

ADMIN = auth_header(1, "admin")
_ids = itertools.count(500)
HAS_TESSERACT = ocr.find_tesseract() is not None


@pytest.fixture(autouse=True)
def ocr_engine(monkeypatch):
    monkeypatch.delenv("OCR_ENGINE", raising=False)
    ocr.get_ocr_engine.cache_clear()
    yield
    ocr.get_ocr_engine.cache_clear()


def _customer(client, name="Asha Verma", dob="1990-08-15"):
    uid = next(_ids)
    headers = auth_header(uid)
    body = {"full_name": name} | ({"date_of_birth": dob} if dob else {})
    assert client.put("/customers/me", json=body, headers=headers).status_code == 200
    return uid, headers


def _submit(client, headers, data, doc_type="PAN", name="card.pdf", consent=True):
    content_type = "application/pdf" if name.endswith(".pdf") else "image/png"
    return client.post(
        "/customers/me/kyc",
        files={"file": (name, data, content_type)},
        data={"doc_type": doc_type, "consent": str(consent).lower()},
        headers=headers,
    )


def _latest(client, headers):
    return client.get("/customers/me/kyc", headers=headers).json()


def _codes(sub):
    return {f["code"] for f in sub["findings"] or []}


def test_matching_pan_passes_checks_and_never_exposes_the_full_number(client):
    _, h = _customer(client)
    r = _submit(client, h, text_pdf(pan_lines(number=PAN)))
    assert r.status_code == 201, r.text
    assert r.json()["verification_status"] == "PENDING"
    body = _latest(client, h)
    sub = body["submissions"][0]
    assert sub["verification_status"] == "CHECKS_PASSED", sub["findings"]
    assert body["status"] == "UNDER_REVIEW" and body["can_submit"] is False
    assert sub["extracted"]["id_number_masked"] == "XXXXXX821K"
    assert sub["extracted"]["name"] == "ASHA VERMA" and sub["extracted"]["date_of_birth"] == "1990-08-15"
    assert PAN not in json.dumps(body)
    assert "sha256" not in sub and "ocr_text_preview" not in sub and "id_number_hash" not in sub
    detail = client.get(f"/customers/kyc/{sub['id']}", headers=ADMIN).json()
    assert PAN not in json.dumps(detail) and "XXXXXX821K" in detail["ocr_text_preview"]


def test_consent_profile_and_account_type_are_required(client):
    _, h = _customer(client)
    r = _submit(client, h, text_pdf(pan_lines()), consent=False)
    assert r.status_code == 400 and r.json()["error"]["code"] == "CONSENT_REQUIRED"
    _, no_dob = _customer(client, dob=None)
    r = _submit(client, no_dob, text_pdf(pan_lines()))
    assert r.status_code == 409 and r.json()["error"]["code"] == "PROFILE_INCOMPLETE"
    assert _submit(client, ADMIN, text_pdf(pan_lines())).status_code == 403
    assert client.post("/customers/me/kyc", data={"doc_type": "PAN", "consent": "true"}).status_code == 401


@pytest.mark.parametrize(
    "data,name,message",
    [
        (b"MZ\x90\x00 not an image", "id.png", "does not match"),
        (b"just text", "id.txt", "Only PDF"),
        (b"%PDF-1.4 /JavaScript (app.alert(1))", "id.pdf", "scripts"),
    ],
    ids=["renamed-exe", "text-file", "active-pdf"],
)
def test_unsafe_files_are_rejected(client, data, name, message):
    _, h = _customer(client)
    r = _submit(client, h, data, name=name)
    assert r.status_code == 400 and message in r.json()["error"]["message"]
    assert _latest(client, h)["status"] == "NOT_SUBMITTED"


def test_one_open_submission_at_a_time(client):
    _, h = _customer(client)
    assert _submit(client, h, text_pdf(pan_lines())).status_code == 201
    r = _submit(client, h, text_pdf(pan_lines(dob="15-08-1990")))
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATE"


def test_name_and_date_of_birth_mismatches_are_flagged(client):
    _, h = _customer(client)
    _submit(client, h, text_pdf(pan_lines(name="RAVI KUMAR", dob="01/01/1985")))
    sub = _latest(client, h)["submissions"][0]
    assert sub["verification_status"] == "FLAGGED"
    assert {"NAME_MISMATCH", "DOB_MISMATCH"} <= _codes(sub)
    assert all(f["message"] for f in sub["findings"])


def test_aadhaar_check_digit_and_year_of_birth(client):
    _, h = _customer(client)
    _submit(client, h, text_pdf(aadhaar_lines(number=AADHAAR_BAD)), doc_type="AADHAAR")
    bad = _latest(client, h)["submissions"][0]
    assert "INVALID_ID_NUMBER" in _codes(bad) and bad["verification_status"] == "FLAGGED"

    _, h2 = _customer(client)
    _submit(client, h2, text_pdf(aadhaar_lines(number=AADHAAR, dob_line="Year of Birth: 1990")), doc_type="AADHAAR")
    ok = _latest(client, h2)["submissions"][0]
    assert ok["verification_status"] == "CHECKS_PASSED", ok["findings"]
    assert "YEAR_OF_BIRTH_ONLY" in _codes(ok) and ok["extracted"]["id_number_masked"] == f"XXXX XXXX {AADHAAR[-4:]}"


def test_wrong_document_type_is_flagged(client):
    _, h = _customer(client)
    _submit(client, h, text_pdf(aadhaar_lines()), doc_type="PAN")
    sub = _latest(client, h)["submissions"][0]
    assert "TYPE_MISMATCH" in _codes(sub) and sub["verification_status"] == "FLAGGED"


def test_expired_passport_is_flagged_and_valid_licence_passes(client):
    _, h = _customer(client)
    _submit(client, h, text_pdf(passport_lines(expiry=date(2020, 1, 1))), doc_type="PASSPORT")
    assert "EXPIRED" in _codes(_latest(client, h)["submissions"][0])
    _, h2 = _customer(client)
    _submit(client, h2, text_pdf(licence_lines(number=LICENCE)), doc_type="DRIVING_LICENCE")
    sub = _latest(client, h2)["submissions"][0]
    assert sub["verification_status"] == "CHECKS_PASSED", sub["findings"]
    assert sub["extracted"]["id_number_masked"].endswith("1234")


def test_id_number_on_another_account_is_flagged_without_revealing_it(client):
    _, a = _customer(client)
    shared = new_pan()
    _submit(client, a, text_pdf(pan_lines(number=shared)))
    _, b = _customer(client)
    _submit(client, b, text_pdf(pan_lines(number=shared, dob="15-08-1990")))  # same PAN, different file
    sub = _latest(client, b)["submissions"][0]
    assert sub["verification_status"] == "FLAGGED"
    finding = next(f for f in sub["findings"] if f["code"] == "ID_IN_USE")
    assert "another" not in finding["message"].lower() and "admin_message" not in finding
    admin_view = client.get(f"/customers/kyc/{sub['id']}", headers=ADMIN).json()
    assert "another account" in next(f for f in admin_view["findings"] if f["code"] == "ID_IN_USE")["admin_message"]


def test_same_file_on_another_account_is_flagged(client):
    data = text_pdf(passport_lines())
    _, a = _customer(client)
    _submit(client, a, data, doc_type="PASSPORT")
    _, b = _customer(client)
    _submit(client, b, data, doc_type="PASSPORT")
    assert "DUPLICATE_DOCUMENT" in _codes(_latest(client, b)["submissions"][0])


def test_admin_verifies_or_rejects_and_checks_never_decide(client, notifications):
    uid, h = _customer(client)
    _submit(client, h, text_pdf(pan_lines()))
    sub_id = _latest(client, h)["submissions"][0]["id"]
    assert _latest(client, h)["status"] == "UNDER_REVIEW"  # passed checks are not approval

    assert client.post(f"/customers/kyc/{sub_id}/review", json={"decision": "VERIFIED"}, headers=h).status_code == 403
    r = client.post(f"/customers/kyc/{sub_id}/review", json={"decision": "REJECTED"}, headers=ADMIN)
    assert r.status_code == 400
    r = client.post(
        f"/customers/kyc/{sub_id}/review", json={"decision": "REJECTED", "note": "Image is blurred"}, headers=ADMIN
    )
    assert r.status_code == 200 and r.json()["review_decision"] == "REJECTED"
    body = _latest(client, h)
    assert body["status"] == "REJECTED" and body["can_submit"] is True
    assert body["submissions"][0]["review_note"] == "Image is blurred"
    assert notifications[-1][0] == uid and notifications[-1][1] == "KYC_REJECTED"

    _submit(client, h, text_pdf(pan_lines(dob="15-08-1990")))
    new_id = _latest(client, h)["submissions"][0]["id"]
    assert (
        client.post(f"/customers/kyc/{new_id}/review", json={"decision": "VERIFIED"}, headers=ADMIN).status_code == 200
    )
    body = _latest(client, h)
    assert body["status"] == "VERIFIED" and body["can_submit"] is False and len(body["submissions"]) == 2
    assert (
        client.post(
            f"/customers/kyc/{new_id}/review", json={"decision": "REJECTED", "note": "x"}, headers=ADMIN
        ).status_code
        == 409
    )
    assert notifications[-1][1] == "KYC_VERIFIED"
    assert client.get(f"/internal/customers/{uid}/kyc", headers=internal_header()).json()["status"] == "VERIFIED"
    assert client.get(f"/internal/customers/{uid}/kyc").status_code in (401, 403)


def test_profile_identity_is_locked_while_kyc_is_open(client, notifications):
    _, h = _customer(client)
    _submit(client, h, text_pdf(pan_lines()))
    r = client.put("/customers/me", json={"full_name": "Someone Else"}, headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "KYC_LOCKED"
    assert client.put("/customers/me", json={"city": "Pune", "full_name": "Asha Verma"}, headers=h).status_code == 200
    sub_id = _latest(client, h)["submissions"][0]["id"]
    client.post(f"/customers/kyc/{sub_id}/review", json={"decision": "REJECTED", "note": "Wrong name"}, headers=ADMIN)
    assert client.put("/customers/me", json={"full_name": "Asha R Verma"}, headers=h).status_code == 200


def test_access_control_on_files_and_admin_endpoints(client):
    _, h = _customer(client)
    _submit(client, h, text_pdf(pan_lines()))
    sub_id = _latest(client, h)["submissions"][0]["id"]
    own = client.get(f"/customers/kyc/{sub_id}/file", headers=h)
    assert own.status_code == 200 and own.headers["content-disposition"].startswith("attachment")
    assert own.headers["x-content-type-options"] == "nosniff"
    _, stranger = _customer(client)
    assert client.get(f"/customers/kyc/{sub_id}/file", headers=stranger).status_code == 404
    assert client.get(f"/customers/kyc/{sub_id}", headers=h).status_code == 403
    assert client.get("/customers/kyc", headers=h).status_code == 403
    assert client.get(f"/customers/kyc/{sub_id}/file", headers=ADMIN).status_code == 200
    listed = client.get("/customers/kyc?status=CHECKS_PASSED", headers=ADMIN).json()
    assert any(s["id"] == sub_id and s["customer_name"] == "Asha Verma" for s in listed)
    assert all(s["review_decision"] is None for s in listed)


def test_submission_limit(client, monkeypatch, notifications):
    monkeypatch.setattr("app.kyc_routes.MAX_SUBMISSIONS", 2)
    _, h = _customer(client)
    for dob in ("15/08/1990", "15-08-1990"):
        _submit(client, h, text_pdf(pan_lines(dob=dob)))
        sub_id = _latest(client, h)["submissions"][0]["id"]
        client.post(f"/customers/kyc/{sub_id}/review", json={"decision": "REJECTED", "note": "Retake"}, headers=ADMIN)
    body = _latest(client, h)
    assert body["can_submit"] is False and "support" in body["reason"]
    r = _submit(client, h, text_pdf(pan_lines(dob="1990-08-15")))
    assert r.status_code == 409 and r.json()["error"]["code"] == "LIMIT_REACHED"


def test_no_ocr_engine_means_manual_review_and_recheck(client, monkeypatch):
    monkeypatch.setenv("OCR_ENGINE", "none")
    ocr.get_ocr_engine.cache_clear()
    _, h = _customer(client)
    _submit(client, h, card_png(pan_lines()), name="pan.png")
    sub = _latest(client, h)["submissions"][0]
    assert sub["verification_status"] == "MANUAL_REVIEW" and {"NOTE", "NO_TEXT"} <= _codes(sub)
    monkeypatch.delenv("OCR_ENGINE")
    ocr.get_ocr_engine.cache_clear()
    r = client.post(f"/customers/kyc/{sub['id']}/recheck", headers=ADMIN)
    assert r.status_code == 200
    assert client.get(f"/customers/kyc/{sub['id']}", headers=ADMIN).json()["verification_status"] != "PENDING"


def test_check_failure_falls_back_to_manual_review(client, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr("app.kyc_checks.check_document", broken)
    _, h = _customer(client)
    _submit(client, h, text_pdf(pan_lines()))
    sub = _latest(client, h)["submissions"][0]
    assert sub["verification_status"] == "MANUAL_REVIEW" and _codes(sub) == {"CHECK_FAILED"}


@pytest.mark.skipif(not HAS_TESSERACT, reason="Tesseract is not installed on this machine")
@pytest.mark.parametrize(
    "doc_type,lines",
    [("PAN", pan_lines()), ("PASSPORT", passport_lines())],
    ids=["pan-card", "passport"],
)
def test_tesseract_reads_fictional_id_cards(client, doc_type, lines):
    _, h = _customer(client)
    _submit(client, h, card_png(lines), doc_type=doc_type, name="card.png")
    sub = _latest(client, h)["submissions"][0]
    detail = client.get(f"/customers/kyc/{sub['id']}", headers=ADMIN).json()
    assert detail["ocr_engine"] == "tesseract"
    assert sub["verification_status"] == "CHECKS_PASSED", sub["findings"]


# ---- pure functions ---------------------------------------------------------------------------


def test_verhoeff_and_masking():
    assert kyc_checks.verhoeff_valid(AADHAAR) and not kyc_checks.verhoeff_valid(AADHAAR_BAD)
    assert kyc_checks.mask_id("PAN", PAN) == "XXXXXX821K"
    assert kyc_checks.mask_id("AADHAAR", AADHAAR) == f"XXXX XXXX {AADHAAR[-4:]}"
    text = f"PAN {PAN} Aadhaar {AADHAAR[:4]} {AADHAAR[4:8]} {AADHAAR[8:]} passport {PASSPORT} DL {LICENCE} 9876543210"
    masked = kyc_checks.mask_text(text)
    for secret in (PAN, AADHAAR[:4] + " " + AADHAAR[4:8], PASSPORT, "0001234", "9876543210"):
        assert secret not in masked
    assert kyc_checks.id_hash("PAN", PAN) == kyc_checks.id_hash("PAN", PAN) != kyc_checks.id_hash("PAN", "ZZQPV4821L")


def test_extraction_ignores_relatives_and_long_numbers():
    fields = kyc_checks.extract_fields("\n".join(pan_lines()), "PAN", "Asha Verma")
    assert fields["name"] == "ASHA VERMA"  # not the father's name
    vid = "Virtual ID: 9999 0000 4128 7777"
    assert kyc_checks.extract_fields(vid, "AADHAAR")["id_number"] is None
    assert kyc_checks.overall_status(None, None) == "NOT_SUBMITTED"
    assert kyc_checks.overall_status("PENDING", None) == "PENDING"
    assert kyc_checks.overall_status("FLAGGED", None) == "UNDER_REVIEW"
    assert kyc_checks.overall_status("FLAGGED", "VERIFIED") == "VERIFIED"


def test_underage_and_missing_fields():
    profile = kyc_checks.Profile("Asha Verma", date(2015, 1, 1))
    lines = pan_lines(dob="01/01/2015")
    status, fields, findings, digest = kyc_checks.check_document("\n".join(lines), "PAN", profile, "x", [])
    assert status == "FLAGGED" and "UNDERAGE" in {f["code"] for f in findings} and digest
    status, _, findings, digest = kyc_checks.check_document(
        "SPECIMEN document without details", "PAN", profile, "y", []
    )
    assert status == "MANUAL_REVIEW" and digest is None
    assert {"MISSING_ID_NUMBER", "MISSING_NAME", "MISSING_DOB"} <= {f["code"] for f in findings}
