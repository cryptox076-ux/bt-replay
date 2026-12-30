"""Example pytest regression test suite for a Bittensor subnet validator using bt-replay."""

from __future__ import annotations

from bt_replay import DriftBudget
from examples.subnet_validator.scoring_v1 import score_miners as score_v1
from examples.subnet_validator.scoring_v2 import score_miners as score_v2


def test_scoring_v2_is_deterministic_on_live_sn1_fixture(bt_replay):
    fixture = bt_replay.load("fixtures/sn1_finney_live.json")
    result = bt_replay.assert_deterministic(fixture, score_v2, repeats=3)
    assert len(result.normalized_weights) >= 16


def test_scoring_v2_passes_all_adversarial_attacks(bt_replay):
    fixture = bt_replay.load("fixtures/sn1_finney_live.json")
    suite = bt_replay.assert_adversarial_safe(fixture, score_v2, label="scoring_v2")
    assert suite.passed_count == 6


def test_scoring_v2_stays_within_approved_migration_budget_vs_v1(bt_replay):
    """Demonstrates CI drift gating when intentionally upgrading v1 -> v2."""
    fixture = bt_replay.load("fixtures/sn1_finney_live.json")
    base = bt_replay.run(fixture, score_v1, label="scoring_v1")
    cand = bt_replay.run(fixture, score_v2, label="scoring_v2")

    # Approved migration budget allows small trust_boost adjustments, rejects large silent shifts
    report = bt_replay.assert_no_drift(
        base,
        cand,
        fixture=fixture,
        budget=DriftBudget(
            max_l1_distance=0.22,
            max_uid_delta=0.06,
            min_spearman=0.95,
            max_top_k_churn=0.20,
        ),
    )
    assert report.passed
