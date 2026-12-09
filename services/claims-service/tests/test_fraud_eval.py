"""Evaluation gate for the deterministic fraud scorer on the synthetic scenarios
(data-seed/agents/fraud_scenarios.json).

Targets from the approved plan: HIGH recall >= 0.9 and at most 10% of normal claims at MEDIUM or above. The scenarios
were written together with the fraud-v1 weights, so this checks consistency with the documented rules (and catches
regressions when weights change); it is not a measure of real-world accuracy.
"""

import fraud_eval
import pytest


@pytest.fixture(scope="module")
def metrics():
    return fraud_eval.evaluate()


def test_scenario_set_covers_every_band_and_signal(metrics):
    from app import fraud

    assert metrics["counts"]["HIGH"] >= 10 and metrics["counts"]["MEDIUM"] >= 8 and metrics["counts"]["NORMAL"] >= 12
    raised = {code for r in metrics["rows"] for code in r["signals"]}
    assert raised == set(fraud.SIGNALS), set(fraud.SIGNALS) - raised


def test_high_risk_recall_meets_the_target(metrics):
    missed = [r["id"] for r in metrics["rows"] if r["label"] == "HIGH" and r["band"] != "HIGH"]
    assert metrics["high_recall"] >= 0.9, missed


def test_normal_claims_are_rarely_flagged(metrics):
    flagged = [(r["id"], r["band"]) for r in metrics["rows"] if r["label"] == "NORMAL" and r["band"] != "LOW"]
    assert metrics["normal_flagged_rate"] <= 0.10, flagged


def test_every_expected_signal_is_raised_and_explained(metrics):
    assert [(r["id"], r["missing"]) for r in metrics["rows"] if r["missing"]] == []
    assert metrics["all_explained"]


def test_scores_are_deterministic(metrics):
    again = fraud_eval.evaluate()
    assert [(r["id"], r["score"], r["signals"]) for r in again["rows"]] == [
        (r["id"], r["score"], r["signals"]) for r in metrics["rows"]
    ]
