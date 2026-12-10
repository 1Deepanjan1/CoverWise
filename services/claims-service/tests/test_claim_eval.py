"""Gates on the synthetic claim evaluation (rules stage): data-seed/agents/claim_cases.json through the real checks."""

import json

import pytest
from claim_eval import build, evaluate

from app import claim_assessment, verification


@pytest.fixture(scope="module")
def metrics():
    return evaluate(build(verification, claim_assessment))


def test_cases_cover_every_suggestion_and_the_pending_path(metrics):
    got = {r["got"] for r in metrics["rows"]}
    assert metrics["count"] >= 20
    assert got >= {"LIKELY_PAYABLE", "NEEDS_INFORMATION", "LIKELY_NOT_PAYABLE", None}
    categories = {c["plan"] for c in json.loads(open(build.__globals__["CASES"], encoding="utf-8").read())["cases"]}
    assert len(categories) >= 5  # health (three plans), life, motor, travel


def test_agreement_with_the_expected_review(metrics):
    differ = [(r["id"], r["expected"], r["got"]) for r in metrics["rows"] if r["expected"] != r["got"]]
    assert metrics["agreement"] >= 0.9, differ


def test_no_missed_not_payable_case(metrics):
    missed = [r["id"] for r in metrics["rows"] if r["expected"] == "LIKELY_NOT_PAYABLE" and r["got"] != r["expected"]]
    assert missed == []
    wrongly_payable = [r["id"] for r in metrics["rows"] if r["got"] == "LIKELY_PAYABLE" and r["expected"] != r["got"]]
    assert wrongly_payable == []  # the costly error: calling a claim payable when a reviewer would not


def test_codes_ranges_missing_evidence_and_explanations(metrics):
    assert metrics["codes_raised"] and metrics["ranges_ok"] and metrics["missing_ok"] and metrics["explained"]


def test_no_personal_data_or_description_in_the_results():
    text = json.dumps([r for _, r in build(verification, claim_assessment)])
    for private in ("Asha Verma", "Vikram Sethi", "Ravi Verma", "rhinoplasty", "dengue"):
        assert private not in text
