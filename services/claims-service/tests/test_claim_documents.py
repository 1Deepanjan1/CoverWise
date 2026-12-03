"""Claim supporting documents: upload security, access control, automatic checks and manual review."""

import itertools
import re
from datetime import date, timedelta

import pytest

from app import ocr, verification
from coverwise_common.testing import auth_header
from docs import (
    encrypted_pdf,
    huge_dimension_png,
    invoice_lines,
    invoice_png,
    invoice_text,
    javascript_pdf,
    png_to_jpeg,
    scanned_pdf,
    text_pdf,
)

H = auth_header(5)
OTHER = auth_header(6)
ADMIN = auth_header(1, "admin")
_ids = itertools.count(1000)
HAS_TESSERACT = ocr.find_tesseract() is not None


@pytest.fixture(autouse=True)
def ocr_engine(monkeypatch):
    monkeypatch.delenv("OCR_ENGINE", raising=False)
    ocr.get_ocr_engine.cache_clear()
    yield
    ocr.get_ocr_engine.cache_clear()


def _claim(client, fake, **kw):
    pid = fake.add(next(_ids), **kw)
    body = {
        "policy_id": pid,
        "claim_type": "hospitalization",
        "incident_date": (date.today() - timedelta(days=3)).isoformat(),
        "amount_claimed": 45000,
        "description": "Hospitalised for 3 days due to dengue fever (fictional).",
    }
    r = client.post("/claims", json=body, headers=H)
    assert r.status_code == 201, r.text
    return r.json()


def _upload(client, claim_id, data, name="invoice.pdf", doc_type="invoice", headers=H):
    return client.post(
        f"/claims/{claim_id}/documents",
        files={"file": (name, data, "application/octet-stream")},
        data={"doc_type": doc_type},
        headers=headers,
    )


def _docs(client, claim_id, headers=H):
    r = client.get(f"/claims/{claim_id}/documents", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- upload validation & security


def test_text_pdf_upload_is_checked_and_passes(client, fake):
    claim = _claim(client, fake)
    r = _upload(client, claim["id"], text_pdf(invoice_lines()))
    assert r.status_code == 201, r.text
    assert r.json()["verification_status"] == "PENDING" and r.json()["filename"] == "invoice.pdf"
    body = _docs(client, claim["id"])  # TestClient runs the background check before returning
    doc = body["documents"][0]
    assert doc["verification_status"] == "CHECKS_PASSED", doc["findings"]
    assert doc["extracted"]["invoice_number"] == "SH-INV-20417" and doc["extracted"]["amount"] == 45000.0
    assert "ocr_text_preview" not in doc and "sha256" not in doc  # admin-only fields
    assert body["summary"]["overall"] == "CHECKS_PASSED" and "not prove" in body["summary"]["disclaimer"]
    events = client.get(f"/claims/{claim['id']}", headers=H).json()["events"]
    assert any("Supporting document uploaded" in e["note"] for e in events)


@pytest.mark.parametrize(
    ("name", "data", "status"),
    [
        ("malware.exe", b"MZ\x90\x00" + b"\x00" * 100, 400),  # disallowed extension
        ("invoice.pdf", b"MZ\x90\x00" + b"\x00" * 100, 400),  # executable renamed to .pdf
        ("photo.jpg", invoice_png(), 400),  # PNG content with a .jpg name
        ("invoice.pdf", b"%PDF-1.4 this is not really a pdf", 400),  # damaged PDF
        ("bill.png", invoice_png()[:400], 400),  # truncated image
        ("script.pdf", javascript_pdf(), 400),  # active content
        ("locked.pdf", encrypted_pdf(), 400),  # encrypted
        ("bomb.png", huge_dimension_png(), 400),  # decompression bomb
        ("empty.pdf", b"", 400),
        ("big.pdf", b"%PDF-" + b"0" * (5 * 1024 * 1024), 413),  # over 5 MB
    ],
    ids=[
        "exe",
        "exe-as-pdf",
        "png-as-jpg",
        "damaged-pdf",
        "truncated-png",
        "javascript-pdf",
        "encrypted-pdf",
        "decompression-bomb",
        "empty",
        "oversize",
    ],
)
def test_malicious_or_invalid_files_are_rejected(client, fake, name, data, status):
    claim = _claim(client, fake)
    r = _upload(client, claim["id"], data, name=name)
    assert r.status_code == status, r.text
    assert _docs(client, claim["id"])["documents"] == []


def test_filenames_are_sanitised_and_downloads_are_attachments(client, fake):
    claim = _claim(client, fake)
    jpeg = png_to_jpeg(invoice_png(number="FN-5001"))
    r = _upload(client, claim["id"], jpeg, name='..\\..\\<script>evil".JPEG')
    assert r.status_code == 201, r.text
    doc = r.json()
    assert re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]*\.jpg", doc["filename"]), doc["filename"]
    assert ".." not in doc["filename"] and doc["content_type"] == "image/jpeg"
    f = client.get(f"/claims/{claim['id']}/documents/{doc['id']}/file", headers=H)
    assert f.status_code == 200 and f.content == jpeg
    assert f.headers["content-disposition"].startswith("attachment;")
    assert f.headers["x-content-type-options"] == "nosniff" and "no-store" in f.headers["cache-control"]


def test_limits_duplicates_and_closed_claims(client, fake):
    claim = _claim(client, fake)
    first = text_pdf(invoice_lines(number="A-1"))
    assert _upload(client, claim["id"], first).status_code == 201
    assert _upload(client, claim["id"], first).status_code == 409  # same file twice on one claim
    for i in range(2, 6):
        assert _upload(client, claim["id"], text_pdf(invoice_lines(number=f"A-{i}"))).status_code == 201
    r = _upload(client, claim["id"], text_pdf(invoice_lines(number="A-6")))
    assert r.status_code == 409 and r.json()["error"]["code"] == "LIMIT_REACHED"

    closed = _claim(client, fake)
    assert (
        client.post(
            f"/claims/{closed['id']}/review", json={"action": "reject", "remarks": "Not covered"}, headers=ADMIN
        ).status_code
        == 200
    )
    assert _upload(client, closed["id"], first).status_code == 409


def test_access_control(client, fake):
    claim = _claim(client, fake)
    doc = _upload(client, claim["id"], text_pdf(invoice_lines())).json()
    base = f"/claims/{claim['id']}/documents"
    assert _upload(client, claim["id"], text_pdf(["x" * 30]), headers=OTHER).status_code == 404
    assert client.get(base, headers=OTHER).status_code == 404
    assert client.get(f"{base}/{doc['id']}/file", headers=OTHER).status_code == 404
    assert client.get(base).status_code == 401
    assert _upload(client, claim["id"], text_pdf(["x" * 30]), headers=ADMIN).status_code == 404  # only owners upload
    review = {"decision": "VERIFIED"}
    assert client.post(f"{base}/{doc['id']}/review", json=review, headers=H).status_code == 403
    assert client.post(f"{base}/{doc['id']}/recheck", headers=H).status_code == 403
    admin_view = _docs(client, claim["id"], ADMIN)["documents"][0]
    assert admin_view["sha256"] and "SH-INV-20417" in admin_view["ocr_text_preview"]
    assert client.get(f"{base}/{doc['id']}/file", headers=ADMIN).status_code == 200
    other_claim = _claim(client, fake)
    assert client.get(f"/claims/{other_claim['id']}/documents/{doc['id']}/file", headers=H).status_code == 404


# ---------------------------------------------------------------- automatic checks (through the API)


def test_flags_name_mismatch_and_duplicates_across_claims(client, fake):
    claim = _claim(client, fake)
    _upload(client, claim["id"], text_pdf(invoice_lines(name="Rohan Mehta")))
    doc = _docs(client, claim["id"])["documents"][0]
    assert doc["verification_status"] == "FLAGGED"
    assert any(f["code"] == "NAME_MISMATCH" and "Rohan Mehta" in f["message"] for f in doc["findings"])

    original = text_pdf(invoice_lines(number="DUP-77"))
    first = _claim(client, fake)
    _upload(client, first["id"], original)
    second = _claim(client, fake)
    _upload(client, second["id"], original)  # identical file on a second claim
    codes = {f["code"] for f in _docs(client, second["id"])["documents"][0]["findings"]}
    assert "DUPLICATE_FILE" in codes

    third = _claim(client, fake)  # different file, same invoice number and hospital
    _upload(client, third["id"], text_pdf(invoice_lines(number="DUP-77", amount="44,000.00")))
    codes = {f["code"] for f in _docs(client, third["id"])["documents"][0]["findings"]}
    assert "DUPLICATE_INVOICE" in codes


def test_missing_information_goes_to_manual_review_and_claim_is_never_changed(client, fake):
    claim = _claim(client, fake)
    _upload(
        client,
        claim["id"],
        text_pdf(["Sunrise Clinic (fictional)", "Patient Name: Asha Verma", "Thank you for visiting, get well soon."]),
    )
    body = _docs(client, claim["id"])
    doc = body["documents"][0]
    assert doc["verification_status"] == "MANUAL_REVIEW"
    assert {"MISSING_AMOUNT", "MISSING_INVOICE_NUMBER", "MISSING_DATE"} <= {f["code"] for f in doc["findings"]}
    assert client.get(f"/claims/{claim['id']}", headers=H).json()["status"] == "SUBMITTED"


def test_unreadable_document_and_no_ocr_engine_mean_manual_review(client, fake, monkeypatch):
    monkeypatch.setenv("OCR_ENGINE", "none")
    ocr.get_ocr_engine.cache_clear()
    claim = _claim(client, fake)
    _upload(client, claim["id"], invoice_png(), name="bill.png")
    doc = _docs(client, claim["id"])["documents"][0]
    assert doc["verification_status"] == "MANUAL_REVIEW"
    assert {"NOTE", "NO_TEXT"} <= {f["code"] for f in doc["findings"]}


def test_check_failure_falls_back_to_manual_review(client, fake, monkeypatch):
    claim = _claim(client, fake)

    def broken(*a, **k):
        raise RuntimeError("policy service down")

    monkeypatch.setattr("app.clients.get_policy", broken)
    _upload(client, claim["id"], text_pdf(invoice_lines()))
    doc = _docs(client, claim["id"])["documents"][0]
    assert doc["verification_status"] == "MANUAL_REVIEW" and doc["findings"][0]["code"] == "CHECK_FAILED"


def test_admin_review_and_recheck(client, fake):
    claim = _claim(client, fake)
    doc = _upload(client, claim["id"], text_pdf(invoice_lines(name="Rohan Mehta"))).json()
    base = f"/claims/{claim['id']}/documents/{doc['id']}"
    assert client.post(f"{base}/review", json={"decision": "REJECTED"}, headers=ADMIN).status_code == 400
    r = client.post(
        f"{base}/review", json={"decision": "VERIFIED", "note": "Name confirmed by phone <b>ok</b>"}, headers=ADMIN
    )
    assert r.status_code == 200 and r.json()["review_decision"] == "VERIFIED" and "<b>" not in r.json()["review_note"]
    assert r.json()["verification_status"] == "FLAGGED"  # the automatic result is kept for the record
    r = client.post(f"{base}/recheck", headers=ADMIN)
    assert r.status_code == 200
    assert _docs(client, claim["id"], ADMIN)["documents"][0]["verification_status"] == "FLAGGED"
    claim_now = client.get(f"/claims/{claim['id']}", headers=ADMIN).json()
    assert claim_now["status"] == "SUBMITTED"  # documents never decide the claim
    assert any("verified by the claims team" in e["note"] for e in claim_now["events"])


def test_summary_flags_billed_total_below_claimed(client, fake):
    claim = _claim(client, fake)
    _upload(client, claim["id"], text_pdf(invoice_lines(amount="20,000.00")))
    summary = _docs(client, claim["id"])["summary"]
    assert summary["billed_total"] == 20000.0 and summary["overall"] == "FLAGGED" and summary["notes"]


# ---------------------------------------------------------------- real local OCR (Tesseract)


@pytest.mark.skipif(not HAS_TESSERACT, reason="Tesseract is not installed on this machine")
@pytest.mark.parametrize(("kind", "number"), [("png", "TS-3101"), ("jpg", "TS-3102"), ("scanned_pdf", "TS-3103")])
def test_tesseract_reads_fictional_invoices(client, fake, kind, number):
    png = invoice_png(number=number)
    data, name = {
        "png": (png, "bill.png"),
        "jpg": (png_to_jpeg(png), "bill.jpg"),
        "scanned_pdf": (scanned_pdf(png), "scan.pdf"),
    }[kind]
    claim = _claim(client, fake)
    assert _upload(client, claim["id"], data, name=name).status_code == 201
    doc = _docs(client, claim["id"], ADMIN)["documents"][0]
    assert "tesseract" in doc["ocr_engine"]
    ex = doc["extracted"]
    assert ex["amount"] == 45000.0 and ex["invoice_number"] == number, ex
    assert ex["name"] == "Asha Verma" and ex["date"] == (date.today() - timedelta(days=1)).isoformat()
    assert doc["verification_status"] == "CHECKS_PASSED", doc["findings"]


# ---------------------------------------------------------------- extraction and checks (pure functions)


def _ctx(**kw):
    base = dict(
        insured_name="Asha Verma",
        nominee_name=None,
        incident_date=date(2026, 11, 20),
        amount_claimed=45000,
        sum_insured=500000,
        policy_start=date(2026, 1, 1),
        policy_end=date(2026, 12, 31),
        claim_type="hospitalization",
        today=date(2026, 12, 3),
    )
    return verification.ClaimContext(**{**base, **kw})


def test_extraction_handles_common_formats():
    f = verification.extract_fields(invoice_text(when=date(2026, 11, 21)))
    assert f == {
        "name": "Asha Verma",
        "invoice_number": "SH-INV-20417",
        "date": "2026-11-21",
        "amount": 45000.0,
        "provider": "Sunrise Multispeciality Hospital (fictional)",
    }
    assert verification.parse_date("21 Nov 2026") == date(2026, 11, 21)
    assert verification.parse_date("November 21, 2026") == date(2026, 11, 21)
    assert verification.parse_date("2026-11-21") == date(2026, 11, 21)
    assert verification.parse_date("31/02/2026") is None
    assert verification.extract_fields("Bill No. GH/2026/88\nNet Amount: INR 1,23,450.50")["amount"] == 123450.5


def test_date_of_birth_is_never_used_as_document_date():
    f = verification.extract_fields("Patient Name: Asha Verma\nDate of Birth: 14/02/1990\nBill Date: 22-11-2026")
    assert f["date"] == "2026-11-22"


@pytest.mark.parametrize(
    ("kw", "code"),
    [
        ({"when": date(2026, 12, 9)}, "FUTURE_DATE"),
        ({"when": date(2026, 11, 1)}, "DATE_BEFORE_INCIDENT"),
        ({"amount": "6,00,000.00"}, "AMOUNT_ABOVE_SUM_INSURED"),
        ({"name": "Rohan Mehta"}, "NAME_MISMATCH"),
    ],
)
def test_inconsistencies_are_flagged_with_reasons(kw, code):
    status, _, findings = verification.check_document(
        invoice_text(**{"when": date(2026, 11, 21), **kw}), "invoice", _ctx(), "a" * 64, []
    )
    assert status == "FLAGGED"
    hit = [f for f in findings if f["code"] == code]
    assert hit and hit[0]["severity"] == "flag" and len(hit[0]["message"]) > 20


def test_name_matching_tolerates_initials_and_titles():
    assert verification.name_similarity("Mrs. A. Verma", "Asha Verma") >= 0.6
    assert verification.name_similarity("VERMA ASHA", "Asha Verma") >= 0.9
    assert verification.name_similarity("Ravi Verma", "Asha Verma") < 0.6
    assert verification.name_similarity("Asha Varma", "Asha Verma") >= 0.6  # small OCR slip
    assert verification.name_similarity("Asha Verma", "Rohan Mehta") < 0.6
    status, _, _ = verification.check_document(
        invoice_text(name="Mrs. A. Verma", when=date(2026, 11, 21)), "invoice", _ctx(), "b" * 64, []
    )
    assert status == "CHECKS_PASSED"


def test_death_claims_accept_the_nominee_name():
    ctx = _ctx(claim_type="death", nominee_name="Rahul Verma")
    status, _, _ = verification.check_document(
        invoice_text(name="Rahul Verma", when=date(2026, 11, 21)), "invoice", ctx, "c" * 64, []
    )
    assert status == "CHECKS_PASSED"
