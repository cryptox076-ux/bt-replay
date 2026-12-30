"""Tests for ReplayRunner, u16 quantization, weight invariants, and DriftReport CI gating."""

from __future__ import annotations

import math

import pytest

from bt_replay import (
    DriftBudget,
    ReplayRunner,
    assert_valid_weights,
    compare_runs,
    load_fixture,
    quantize_u16,
)
from examples.subnet_validator.scoring_v1 import score_miners as score_v1
from examples.subnet_validator.scoring_v2 import score_miners as score_v2


def test_runner_determinism_and_u16_quantization() -> None:
    fx = load_fixture("fixtures/sn1_finney_live.json")
    runner = ReplayRunner()
    r1 = runner.run(fx, score_v2, label="v2")
    r2 = runner.run(fx, score_v2, label="v2")

    assert r1.ok
    assert r1.output_sha256 == r2.output_sha256
    assert math.isclose(sum(r1.normalized_weights.values()), 1.0, rel_tol=1e-6)
    assert max(r1.u16_weights.values()) == 65535
    assert min(r1.u16_weights.values()) >= 0


def test_quantize_u16_edge_cases() -> None:
    assert quantize_u16({}) == {}
    q = quantize_u16({0: 0.25, 1: 0.75})
    assert q[1] == 65535
    assert q[0] == round((0.25 / 0.75) * 65535)


def test_invalid_weights_caught_by_invariants() -> None:
    fx = load_fixture("fixtures/sn1_finney_live.json")
    runner = ReplayRunner()

    def bad_scorer(_mg, _resps):
        return {0: float("nan"), 9999: 1.0, 1: -0.5}

    res = runner.run(fx, bad_scorer, label="bad")
    assert not res.ok
    assert len(res.invariant_errors) >= 3
    with pytest.raises(AssertionError, match="failed weight invariants"):
        assert_valid_weights(res)


def test_diff_detects_drift_and_enforces_ci_budget() -> None:
    fx = load_fixture("fixtures/sn1_finney_live.json")
    runner = ReplayRunner()
    r1 = runner.run(fx, score_v1, label="v1")
    r2 = runner.run(fx, score_v2, label="v2")

    # Tight budget must fail CI gate
    strict = compare_runs(
        r1,
        r2,
        budget=DriftBudget(max_l1_distance=0.001, max_uid_delta=0.0005, min_spearman=0.999, max_top_k_churn=0.0),
    )
    assert not strict.passed
    assert strict.metrics.l1_distance > 0.001
    assert len(strict.failures) >= 1

    # Generous migration budget passes
    relaxed = compare_runs(
        r1,
        r2,
        budget=DriftBudget(max_l1_distance=0.25, max_uid_delta=0.06, min_spearman=0.80, max_top_k_churn=0.50),
    )
    assert relaxed.passed
