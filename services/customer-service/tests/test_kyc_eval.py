"""Evaluation gate for the P2 KYC assessment on synthetic cases (data-seed/agents/kyc_cases.json).

The cases run through the real automatic checks, then the assessment. Gates: overall agreement >= 0.9 with the expected
note and identity band, and no miss on the cases a reviewer would treat as likely invalid or high identity risk. The
cases were written with kyc-v1, so this measures consistency with the documented rules, not real-world accuracy.
Known difference: K20 (a name with only an initial) passes the existing name check, so the note is LOOKS_CONSISTENT.
"""

import kyc_eval
import pytest


@pytest.fixture(scope="module")
def metrics():
    return kyc_eval.evaluate()


def test_cases_cover_every_note_band_and_the_manual_path(metrics):
    got = {r["got"] for r in metrics["rows"]}
    assert metrics["count"] >= 23
    assert {n for n, _ in got} >= {"LOOKS_CONSISTENT", "NEEDS_ATTENTION", "LIKELY_INVALID", None}
    assert {b for _, b in got} == {"LOW", "MEDIUM", "HIGH", "NOT_CHECKED"}


def test_agreement_with_the_expected_review(metrics):
    differ = [(r["id"], r["expected"], r["got"]) for r in metrics["rows"] if r["expected"] != r["got"]]
    assert metrics["agreement"] >= 0.9, differ


def test_no_miss_on_likely_invalid_or_high_identity_risk(metrics):
    serious = [r for r in metrics["rows"] if r["expected"][0] == "LIKELY_INVALID" or r["expected"][1] == "HIGH"]
    assert serious and all(r["got"] == r["expected"] for r in serious), [(r["id"], r["got"]) for r in serious]


def test_expected_findings_are_raised_cited_and_explained(metrics):
    assert [(r["id"], r["missing_codes"]) for r in metrics["rows"] if r["missing_codes"]] == []
    assert metrics["all_explained"] and all(r["status_ok"] for r in metrics["rows"])


def test_results_hold_no_identity_data(metrics):
    import json

    blob = json.dumps([r["result"] for r in metrics["rows"]])
    for leaked in ("ZZQPV4821K", "4821", "W9876543", "ASHA", "Asha", "Verma", "1990", "KAVYA"):
        assert leaked not in blob, leaked
