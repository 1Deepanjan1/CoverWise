"""Deterministic fraud scorer (app/fraud.py): one test per signal, bands, explainability and guarantees."""

import ast
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from app import fraud

TODAY = date(2026, 12, 9)
START = TODAY - timedelta(days=200)  # an established policy unless a test says otherwise


def claim(**kw):
    base = {
        "id": 1,
        "claim_number": "CLM-2612-AAAAAA",
        "incident_date": (TODAY - timedelta(days=5)).isoformat(),
        "amount_claimed": 40000,
        "created_at": TODAY.isoformat(),
    }
    return {**base, **kw}


def doc(i=1, **kw):
    base = {
        "id": i,
        "doc_type": "invoice",
        "sha256": f"sha-{i}",
        "verification_status": "CHECKS_PASSED",
        "review_decision": None,
        "extracted": {"invoice_number": f"INV-{i}", "amount": 40000.0, "provider": "Sunrise Hospital", "date": None},
        "findings": [],
    }
    return {**base, **kw}


POLICY = {"policy_number": "CW-HLT-1", "start_date": START.isoformat(), "end_date": None, "sum_insured": 500000}
KYC_OK = {"user_id": 5, "status": "VERIFIED", "id_shared_with_accounts": 0, "file_shared_with_accounts": 0}


def run(c=None, documents=None, others=(), prior=(), policy=POLICY, kyc=KYC_OK):
    return fraud.assess(
        c or claim(), [doc()] if documents is None else documents, list(others), list(prior), policy, kyc, TODAY
    )


def codes(result):
    return {s["code"]: s["points"] for s in result["signals"]}


def test_clean_claim_is_low_with_every_check_listed():
    r = run()
    assert r["score"] == 0 and r["band"] == "LOW" and r["signals"] == []
    assert {c["code"] for c in r["checks"]} == set(fraud.SIGNALS) and all(c["available"] for c in r["checks"])
    assert r["recommended_actions"][0] == fraud.BAND_ACTIONS["LOW"] and r["advisory"] is True


@pytest.mark.parametrize(
    ("other", "code", "points"),
    [
        ({"sha256": "sha-1", "same_customer": False}, "DUPLICATE_FILE_OTHER_CUSTOMER", 65),
        ({"sha256": "sha-1", "same_customer": True}, "DUPLICATE_FILE_SAME_CUSTOMER", 45),
        ({"invoice_number": "inv- 1", "same_customer": False}, "DUPLICATE_INVOICE_OTHER_CUSTOMER", 65),
        ({"invoice_number": "INV-1", "same_customer": True}, "DUPLICATE_INVOICE_SAME_CUSTOMER", 45),
    ],
)
def test_duplicate_documents(other, code, points):
    r = run(others=[{"claim_number": "CLM-2611-BBBBBB", "provider": "Sunrise Hospital", **other}])
    assert codes(r) == {code: points}
    sig = r["signals"][0]
    assert "CLM-2611-BBBBBB" in sig["reason"]
    assert {"type": "claim", "ref": "CLM-2611-BBBBBB"}.items() <= sig["evidence"][1].items()
    assert r["band"] == ("HIGH" if points == 65 else "MEDIUM")


def test_invoice_from_a_different_provider_or_the_same_file_is_not_an_invoice_duplicate():
    other = {"claim_number": "X", "invoice_number": "INV-1", "same_customer": False}
    assert run(others=[{**other, "provider": "Totally Different Clinic Pvt Ltd"}])["signals"] == []
    # same file: reported once, as a file duplicate
    assert set(codes(run(others=[{**other, "sha256": "sha-1"}]))) == {"DUPLICATE_FILE_OTHER_CUSTOMER"}


def test_many_matches_add_evidence_not_points():
    others = [{"claim_number": f"CLM-{i}", "sha256": "sha-1", "same_customer": False} for i in range(3)]
    r = run(others=others)
    assert codes(r) == {"DUPLICATE_FILE_OTHER_CUSTOMER": 65} and len(r["signals"][0]["evidence"]) == 4


@pytest.mark.parametrize(
    ("finding_codes", "decision", "expected"),
    [
        (["DATE_BEFORE_POLICY"], None, {"DOCUMENT_DATE_BEFORE_POLICY": 25}),
        (["FUTURE_DATE"], None, {"DOCUMENT_DATE_INCONSISTENT": 15}),
        (["DATE_BEFORE_INCIDENT"], None, {"DOCUMENT_DATE_INCONSISTENT": 15}),
        (["NAME_MISMATCH"], None, {"DOCUMENT_NAME_MISMATCH": 20}),
        ([], "REJECTED", {"DOCUMENT_REJECTED_BY_REVIEWER": 25}),
        (["AMOUNT_ABOVE_SUM_INSURED"], None, {"BILLED_ABOVE_SUM_INSURED": 15}),
    ],
)
def test_existing_document_findings_are_reused(finding_codes, decision, expected):
    d = doc(findings=[{"code": c, "severity": "flag", "message": "Asha Verma vs Priya Iyer"} for c in finding_codes])
    r = run(documents=[{**d, "review_decision": decision}])
    assert codes(r) == expected
    assert "Asha" not in str(r) and "Priya" not in str(r)  # reasons never repeat names from finding messages


def test_no_documents_is_a_weak_signal():
    r = run(documents=[])
    assert codes(r) == {"NO_SUPPORTING_DOCUMENTS": 5} and r["signals"][0]["evidence"][0]["ref"] == "CLM-2612-AAAAAA"


@pytest.mark.parametrize(("days", "points"), [(0, 20), (12, 20), (30, 20), (31, 10), (60, 10), (61, None)])
def test_early_claim_after_policy_start(days, points):
    policy = {**POLICY, "start_date": (TODAY - timedelta(days=days + 5)).isoformat()}
    r = run(policy=policy)
    assert codes(r).get("EARLY_CLAIM") == points
    if points:
        assert f"{days} days after the policy started" in r["signals"][0]["reason"]


@pytest.mark.parametrize(("count", "points"), [(1, None), (2, 10), (3, 20), (4, 30), (7, 30)])
def test_frequent_claims_in_the_last_twelve_months(count, points):
    prior = [
        {
            "claim_number": f"CLM-{i}",
            "status": "APPROVED",
            "created_at": (TODAY - timedelta(days=30 * i + 1)).isoformat(),
        }
        for i in range(count)
    ]
    assert codes(run(prior=prior)).get("FREQUENT_CLAIMS") == points


def test_old_claims_do_not_count_as_frequent_but_rejections_are_noted():
    old = [{"claim_number": f"OLD-{i}", "status": "REJECTED", "created_at": "2024-01-01"} for i in range(5)]
    assert codes(run(prior=old)) == {"PRIOR_REJECTED_CLAIMS": 10}


@pytest.mark.parametrize(("claimed", "points"), [(40000, None), (44000, None), (44001, 20), (60000, 20), (60001, 30)])
def test_claim_compared_with_the_bills(claimed, points):
    assert codes(run(c=claim(amount_claimed=claimed))).get("CLAIM_EXCEEDS_BILLED") == points


def test_amount_near_the_sum_insured():
    big = claim(amount_claimed=450000)
    r = run(c=big, documents=[doc(extracted={"invoice_number": "INV-1", "amount": 450000.0, "provider": "X"})])
    assert (
        codes(r) == {"AMOUNT_NEAR_SUM_INSURED": 15} and "90% of the ₹500,000 sum insured" in r["signals"][0]["reason"]
    )


@pytest.mark.parametrize(
    ("kyc", "expected"),
    [
        ({"status": "VERIFIED", "id_shared_with_accounts": 1}, {"KYC_IDENTITY_SHARED": 35}),
        ({"status": "VERIFIED", "file_shared_with_accounts": 2}, {"KYC_IDENTITY_SHARED": 35}),
        ({"status": "REJECTED"}, {"KYC_REJECTED": 15}),
        ({"status": "NOT_SUBMITTED"}, {"KYC_NOT_VERIFIED": 5}),
        ({"status": "UNDER_REVIEW"}, {"KYC_NOT_VERIFIED": 5}),
    ],
)
def test_identity_signals_from_kyc_counts(kyc, expected):
    assert codes(run(kyc={"user_id": 5, **kyc})) == expected


def test_unavailable_inputs_are_reported_not_guessed():
    r = run(c=claim(amount_claimed=499000), policy=None, kyc=None)
    assert r["unavailable"] == ["policy", "kyc"]
    assert set(codes(r)) == {"CLAIM_EXCEEDS_BILLED"}  # only signals that need neither input
    checks = {c["code"]: c for c in r["checks"]}
    assert not checks["EARLY_CLAIM"]["available"] and not checks["AMOUNT_NEAR_SUM_INSURED"]["available"]
    assert not checks["KYC_NOT_VERIFIED"]["available"] and checks["DUPLICATE_FILE_OTHER_CUSTOMER"]["available"]
    assert any("unavailable (policy, kyc)" in a for a in r["recommended_actions"])


@pytest.mark.parametrize(("score", "band"), [(0, "LOW"), (34, "LOW"), (35, "MEDIUM"), (64, "MEDIUM"), (65, "HIGH")])
def test_band_thresholds(score, band):
    assert fraud.band_for(score) == band


def test_score_is_capped_and_signals_sorted_by_weight():
    d = doc(findings=[{"code": c} for c in ("DATE_BEFORE_POLICY", "NAME_MISMATCH", "FUTURE_DATE")])
    others = [{"claim_number": "X", "sha256": "sha-1", "same_customer": False}]
    r = run(documents=[d], others=others, kyc={"user_id": 5, "status": "REJECTED", "id_shared_with_accounts": 1})
    assert r["score"] == 100 and r["band"] == "HIGH"
    points = [s["points"] for s in r["signals"]]
    assert points == sorted(points, reverse=True)
    assert sum(r["categories"].values()) > 100  # the category breakdown shows the full picture before the cap


def test_every_signal_explains_itself():
    d = doc(findings=[{"code": "DATE_BEFORE_POLICY"}], review_decision="REJECTED")
    r = run(documents=[d], others=[{"claim_number": "X", "invoice_number": "INV-1", "same_customer": True}])
    for s in r["signals"]:
        assert s["title"] and s["reason"] and s["next_step"] and s["evidence"], s["code"]
        assert s["severity"] == fraud.severity_for(s["points"])
        assert s["next_step"] in r["recommended_actions"]


def test_deterministic():
    args = dict(
        documents=[doc(findings=[{"code": "NAME_MISMATCH"}])], others=[{"claim_number": "X", "sha256": "sha-1"}]
    )
    assert run(**args) == run(**args)


def test_recommendations_never_tell_the_reviewer_to_reject():
    texts = [n for _c, _t, n in fraud.SIGNALS.values()] + list(fraud.BAND_ACTIONS.values()) + [fraud.ADVISORY_ACTION]
    for text in texts:
        assert not re.search(r"\b(reject|deny|decline|refuse|cancel)\b", text, re.I), text


def test_scorer_uses_no_protected_or_proxy_attributes_and_has_no_side_effects():
    source = Path(fraud.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    code_only = ast.unparse(  # drop docstrings, which describe the forbidden attributes
        ast.Module(body=[n for n in tree.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))],
                   type_ignores=[])
    )  # fmt: skip
    for word in ("gender", "religion", "caste", "age", "address", "pincode", "city", "state", "name", "dob"):
        assert not re.search(rf"\[['\"]{word}['\"]\]|get\(['\"]{word}['\"]", code_only), word
    for forbidden in (
        "import requests",
        "httpx",
        "sqlalchemy",
        "call_service",
        "session",
        ".commit",
        ".status =",
        "setattr(",
    ):
        assert forbidden not in code_only, forbidden
