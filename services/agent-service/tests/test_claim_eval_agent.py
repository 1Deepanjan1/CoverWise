"""Gates on the synthetic claim evaluation (agent stage): real rules, published wording text, the agent's own code."""

import pytest
from claim_eval_agent import evaluate

from app import claim


@pytest.fixture(scope="module")
def metrics():
    return evaluate(claim)


def test_final_suggestions_agree_with_the_expected_review(metrics):
    differ = [(r["id"], r["expected"], r["got"]) for r in metrics["rows"] if r["expected"] != r["got"]]
    assert metrics["count"] >= 20 and metrics["agreement"] >= 0.9, differ


def test_quality_gate_fires_as_expected_and_never_raises(metrics):
    assert metrics["gate_ok"] and metrics["never_raised"]
    fired = {rule for r in metrics["rows"] for rule in r["gate"]}
    assert fired >= {"FRAUD_REVIEW_REQUIRED", "COVERAGE_EVIDENCE_MISSING", "HARD_RULE_NOT_IN_WORDING"}


def test_every_citation_is_valid_and_reasons_that_need_wording_are_cited(metrics):
    assert metrics["citations"] >= 60
    assert metrics["citation_validity"] == 1.0  # right section for the topic, quote taken from that section
    assert metrics["reason_citation_coverage"] >= 0.9
