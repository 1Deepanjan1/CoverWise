"""P2: deterministic KYC assessment (app/kyc_assessment.py) and its read-only internal endpoint. Fictional documents."""

import ast
import itertools
import json
from pathlib import Path

import pytest
from kyc_docs import new_pan, pan_lines, text_pdf
from test_internal_kyc_summary import _customer, _submit

from app import kyc_assessment
from coverwise_common import ocr
from coverwise_common.testing import auth_header, internal_header

ADMIN = auth_header(1, "admin")
_ids = itertools.count(9700)


@pytest.fixture(autouse=True)
def ocr_engine(monkeypatch):
    monkeypatch.delenv("OCR_ENGINE", raising=False)
    ocr.get_ocr_engine.cache_clear()
    yield
    ocr.get_ocr_engine.cache_clear()


def summary(*codes, status="CHECKS_PASSED", rejected=0, file_available=True, severity=None):
    sev = severity or {}
    return {
        "id": 31,
        "doc_type": "PAN",
        "verification_status": status,
        "review_decision": None,
        "file_available": file_available,
        "findings": [{"code": c, "severity": sev.get(c, "flag")} for c in codes],
        "customer_history": {"submissions": 1 + rejected, "rejected": rejected},
    }


def signals(id_shared=0, file_shared=0):
    return {"id_shared_with_accounts": id_shared, "file_shared_with_accounts": file_shared}


# ---------------------------------------------------------------- notes
def test_clean_submission_looks_consistent():
    r = kyc_assessment.assess(summary(), signals())
    assert (r["status"], r["note"], r["identity"]["band"]) == ("ASSESSED", "LOOKS_CONSISTENT", "LOW")
    assert r["reasons"] == [] and r["missing_information"] == [] and r["advisory"] is True


def test_informational_findings_keep_it_consistent():
    r = kyc_assessment.assess(summary("YEAR_OF_BIRTH_ONLY", "NOTE", severity={"YEAR_OF_BIRTH_ONLY": "info"}), signals())
    assert r["note"] == "LOOKS_CONSISTENT" and [x["code"] for x in r["reasons"]] == ["YEAR_OF_BIRTH_ONLY"]


@pytest.mark.parametrize("code", ["INVALID_ID_NUMBER", "TYPE_MISMATCH", "EXPIRED", "UNDERAGE"])
def test_hard_failures_are_likely_invalid(code):
    r = kyc_assessment.assess(summary(code), signals())
    assert r["note"] == "LIKELY_INVALID" and r["reasons"][0]["hard_failure"] is True


@pytest.mark.parametrize(
    ("code", "severity"),
    [
        ("NAME_MISMATCH", "flag"),
        ("DOB_MISMATCH", "flag"),
        ("NAME_UNCERTAIN", "review"),
        ("PAN_NOT_INDIVIDUAL", "review"),
    ],
)
def test_mismatches_need_attention(code, severity):
    r = kyc_assessment.assess(summary(code, severity={code: severity}), signals())
    assert r["note"] == "NEEDS_ATTENTION"
    reason = r["reasons"][0]
    assert reason["evidence"] == [{"type": "finding", "ref": 31, "detail": code}] and reason["next_step"]


def test_missing_information_is_listed_and_needs_attention():
    codes = ("MISSING_DOB", "PROFILE_DOB_MISSING", "MISSING_EXPIRY")
    r = kyc_assessment.assess(summary(*codes, severity=dict.fromkeys(codes, "review") | {"MISSING_EXPIRY": "info"}), {})
    assert r["note"] == "NEEDS_ATTENTION"
    assert r["missing_information"] == [
        "date of birth not readable",
        "expiry date not readable",
        "date of birth missing from the customer's profile",
    ]


def test_pending_and_unreadable_documents_get_no_note():
    pending = kyc_assessment.assess(summary(status="PENDING"), signals())
    assert pending["status"] == "CHECKS_PENDING" and pending["note"] is None
    for code in ("CHECK_FAILED", "NO_TEXT"):
        r = kyc_assessment.assess(summary(code, status="MANUAL_REVIEW", severity={code: "review"}), signals())
        assert r["status"] == "MANUAL_CHECK" and r["note"] is None and "by hand" in r["recommended_actions"][0]


# ---------------------------------------------------------------- duplicate identity indicators
@pytest.mark.parametrize(
    ("codes", "sig", "rejected", "band", "note"),
    [
        ((), signals(), 0, "LOW", "LOOKS_CONSISTENT"),
        (("ID_IN_USE",), signals(id_shared=1), 0, "MEDIUM", "NEEDS_ATTENTION"),
        (("DUPLICATE_DOCUMENT",), signals(file_shared=2), 0, "MEDIUM", "NEEDS_ATTENTION"),
        ((), signals(), 2, "MEDIUM", "NEEDS_ATTENTION"),
        (("ID_IN_USE", "DUPLICATE_DOCUMENT"), signals(1, 1), 0, "HIGH", "LIKELY_INVALID"),
        (("ID_IN_USE",), signals(id_shared=1), 1, "HIGH", "LIKELY_INVALID"),
        ((), signals(id_shared=1), 0, "MEDIUM", "NEEDS_ATTENTION"),  # counted even when this file had no finding
        # ID number unreadable: "no match" only covers the file, so LOW becomes NOT_CHECKED ...
        (("MISSING_ID_NUMBER",), signals(), 0, "NOT_CHECKED", "NEEDS_ATTENTION"),
        # ... but positive indicators are kept
        (("MISSING_ID_NUMBER", "DUPLICATE_DOCUMENT"), signals(file_shared=1), 0, "MEDIUM", "NEEDS_ATTENTION"),
        (("MISSING_ID_NUMBER",), signals(), 2, "MEDIUM", "NEEDS_ATTENTION"),
        (("MISSING_ID_NUMBER", "DUPLICATE_DOCUMENT"), signals(file_shared=1), 1, "HIGH", "LIKELY_INVALID"),
    ],
)
def test_identity_band(codes, sig, rejected, band, note):
    r = kyc_assessment.assess(summary(*codes, rejected=rejected), sig)
    assert (r["identity"]["band"], r["note"]) == (band, note)
    assert any("fraud screen" in a for a in r["recommended_actions"]) == (band in ("MEDIUM", "HIGH"))
    assert r["identity"]["id_compared"] is ("MISSING_ID_NUMBER" not in codes)


def test_unreadable_id_number_is_not_checked_rather_than_low():
    """Regression: a wrong PAN with no readable number, someone else's name and no DOB was shown as LOW risk."""
    s = summary("MISSING_ID_NUMBER", "NAME_MISMATCH", "MISSING_DOB")
    r = kyc_assessment.assess(s, signals())
    assert (r["status"], r["note"], r["identity"]["band"]) == ("ASSESSED", "NEEDS_ATTENTION", "NOT_CHECKED")
    assert r["identity"]["id_compared"] is False
    assert r["identity"]["reasons"] == [kyc_assessment.ID_NOT_CHECKED_REASON]
    assert "not compared with other accounts" in r["identity"]["reasons"][0]
    assert kyc_assessment.ID_NOT_CHECKED_ACTION in r["recommended_actions"]
    assert {x["code"] for x in r["reasons"]} == {"MISSING_ID_NUMBER", "NAME_MISMATCH", "MISSING_DOB"}


@pytest.mark.parametrize("code", ["NO_TEXT", "CHECK_FAILED"])
def test_manual_check_without_an_id_number_is_not_checked(code):
    r = kyc_assessment.assess(summary(code), signals())
    assert (r["status"], r["identity"]["band"]) == ("MANUAL_CHECK", "NOT_CHECKED")
    assert kyc_assessment.ID_NOT_CHECKED_ACTION in r["recommended_actions"]


def test_read_id_number_with_no_indicators_stays_low():
    r = kyc_assessment.assess(summary("NAME_MISMATCH"), signals())
    assert r["identity"] == {**r["identity"], "band": "LOW", "reasons": [], "id_compared": True}


def test_signals_unavailable_is_reported():
    r = kyc_assessment.assess(summary(), None)
    assert r["identity"]["signals_available"] is False and r["note"] == "LOOKS_CONSISTENT"


# ---------------------------------------------------------------- guarantees
def test_every_known_check_code_has_a_rule():
    import re

    source = (Path(kyc_assessment.__file__).parent / "kyc_checks.py").read_text(encoding="utf-8")
    emitted = set(re.findall(r'_finding\(\s*"([A-Z_]+)"', source)) - {"NOTE"}
    assert emitted <= set(kyc_assessment.RULES), emitted - set(kyc_assessment.RULES)


def test_never_tells_the_admin_to_approve_or_reject():
    for code in kyc_assessment.RULES:
        for r in (kyc_assessment.assess(summary(code), signals(1, 1)), kyc_assessment.assess(summary(code), {})):
            for text in r["recommended_actions"] + [x["reason"] for x in r["reasons"]]:
                assert not any(w in text.lower() for w in ("approve", "reject the", "verify the customer")), text


def test_the_module_is_pure():
    tree = ast.parse(Path(kyc_assessment.__file__).read_text(encoding="utf-8"))
    imported = {n.names[0].name for n in ast.walk(tree) if isinstance(n, ast.Import | ast.ImportFrom)}
    assert imported == set(), imported  # no database, HTTP or file access
    assert kyc_assessment.assess(summary("NAME_MISMATCH"), signals(1)) == kyc_assessment.assess(
        summary("NAME_MISMATCH"), signals(1)
    )


# ---------------------------------------------------------------- endpoint
def test_endpoint_needs_the_internal_token_and_is_read_only(client):
    _, h = _customer(client)
    sid = _submit(client, h, text_pdf(pan_lines(number=new_pan())))
    url = f"/internal/customers/kyc/{sid}/assessment"
    assert client.get(url).status_code in (401, 403)
    assert client.get(url, headers=ADMIN).status_code in (401, 403)
    assert client.get(url, headers=h).status_code in (401, 403)
    assert client.get("/internal/customers/kyc/999999/assessment", headers=internal_header()).status_code == 404
    assert client.post(url, headers=internal_header()).status_code == 405
    before = client.get(f"/customers/kyc/{sid}", headers=ADMIN).json()
    client.get(url, headers=internal_header())
    after = client.get(f"/customers/kyc/{sid}", headers=ADMIN).json()
    assert (before["verification_status"], before["review_decision"]) == (
        after["verification_status"],
        after["review_decision"],
    )


def test_endpoint_assesses_a_real_check_without_identity_data(client):
    pan = new_pan()
    uid, h = _customer(client)
    sid = _submit(client, h, text_pdf(pan_lines(number=pan)))
    body = client.get(f"/internal/customers/kyc/{sid}/assessment", headers=internal_header()).json()
    assert body["status"] == "ASSESSED" and body["note"] == "LOOKS_CONSISTENT" and body["user_id"] == uid
    text = json.dumps(body)
    for leaked in (pan, pan[-4:], "ASHA", "Asha", "Verma", "1990", "sha256", "hash", "ocr_text"):
        assert leaked not in text, leaked


def test_endpoint_flags_an_id_shared_with_another_account(client):
    pan = new_pan()
    uid_a, a = _customer(client)
    _, b = _customer(client)
    _submit(client, a, text_pdf(pan_lines(number=pan)))
    sid = _submit(client, b, text_pdf(pan_lines(number=pan) + ["Second scan"]))
    body = client.get(f"/internal/customers/kyc/{sid}/assessment", headers=internal_header()).json()
    assert body["identity"]["band"] == "MEDIUM" and body["note"] == "NEEDS_ATTENTION"
    assert "ID_IN_USE" in [r["code"] for r in body["reasons"]]
    assert str(uid_a) not in json.dumps(body["identity"]) + json.dumps(body["reasons"])


def test_endpoint_name_mismatch(client):
    _, h = _customer(client, name="Neel Rao")
    sid = _submit(client, h, text_pdf(pan_lines(name="KAVYA MENON", number=new_pan())))
    body = client.get(f"/internal/customers/kyc/{sid}/assessment", headers=internal_header()).json()
    assert body["note"] == "NEEDS_ATTENTION" and "NAME_MISMATCH" in [r["code"] for r in body["reasons"]]
    assert "KAVYA" not in json.dumps(body) and "Neel" not in json.dumps(body)


def test_likely_invalid_from_identity_risk_alone_does_not_claim_a_hard_failure():
    from app.kyc_assessment import HIGH_IDENTITY_ACTION, NOTE_ACTIONS

    summary = {"id": 3, "doc_type": "PAN", "verification_status": "FLAGGED", "review_decision": None,
               "file_available": True, "findings": [{"code": "ID_IN_USE", "severity": "flag"},
                                                     {"code": "DUPLICATE_DOCUMENT", "severity": "flag"}],
               "customer_history": {"submissions": 1, "rejected": 0}}  # fmt: skip
    result = kyc_assessment.assess(summary, {"id_shared_with_accounts": 1, "file_shared_with_accounts": 1})
    assert (result["note"], result["identity"]["band"]) == ("LIKELY_INVALID", "HIGH")
    assert result["recommended_actions"][0] == HIGH_IDENTITY_ACTION
    assert NOTE_ACTIONS["LIKELY_INVALID"] not in result["recommended_actions"]
