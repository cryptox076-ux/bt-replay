"""Tests for the pytest11 bt_replay plugin fixtures."""

from __future__ import annotations

import pytest

from bt_replay import DriftBudget
from examples.subnet_validator.scoring_v1 import score_miners as score_v1
from examples.subnet_validator.scoring_v2 import score_miners as score_v2


def test_pytest_plugin_fixtures_work(bt_replay, load_bt_fixture) -> None:
    fx = load_bt_fixture("fixtures/sn8_finney_live.json")
    r2 = bt_replay.assert_deterministic(fx, score_v2, repeats=2)
    bt_replay.assert_valid(r2)
    bt_replay.assert_adversarial_safe(fx, score_v2)

    r1 = bt_replay.run(fx, score_v1, label="v1")
    with pytest.raises(AssertionError, match="Scoring drift gate failed"):
        bt_replay.assert_no_drift(r1, r2, fixture=fx, budget=DriftBudget(max_l1_distance=0.0001))
