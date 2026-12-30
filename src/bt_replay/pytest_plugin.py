"""Pytest plugin for deterministic Bittensor validator scoring replay and drift gating."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import pytest

from bt_replay.adversarial import AdversarialSuiteResult, run_adversarial_suite
from bt_replay.diff import DriftBudget, DriftReport, compare_runs
from bt_replay.runner import ReplayRunner, RunResult, ScoringFn, assert_valid_weights
from bt_replay.schema import ReplayFixture, load_fixture


class BtReplayHelper:
    """Ergonomic pytest fixture helper exposed as 'bt_replay'."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.runner = ReplayRunner()

    def load(self, path: str | Path, *, verify: bool = True) -> ReplayFixture:
        p = Path(path)
        if not p.is_absolute():
            candidate = self.root / p
            if candidate.exists():
                p = candidate
        return load_fixture(p, verify=verify)

    def run(
        self,
        fixture: ReplayFixture,
        scoring_fn: ScoringFn,
        *,
        label: str | None = None,
        seed: int | None = None,
    ) -> RunResult:
        return self.runner.run(fixture, scoring_fn, label=label, seed=seed)

    def assert_valid(self, result: RunResult) -> None:
        assert_valid_weights(result)

    def assert_deterministic(
        self,
        fixture: ReplayFixture,
        scoring_fn: ScoringFn,
        *,
        repeats: int = 3,
    ) -> RunResult:
        first = self.run(fixture, scoring_fn)
        assert_valid_weights(first)
        for i in range(1, repeats):
            nxt = self.run(fixture, scoring_fn)
            assert nxt.output_sha256 == first.output_sha256, (
                f"Non-deterministic scoring output on repeat {i + 1}: "
                f"{nxt.output_sha256} != {first.output_sha256}"
            )
        return first

    def assert_no_drift(
        self,
        baseline: RunResult,
        candidate: RunResult,
        *,
        budget: DriftBudget | None = None,
        fixture: ReplayFixture | None = None,
    ) -> DriftReport:
        hotkeys = {n.uid: n.hotkey for n in fixture.metagraph.neurons} if fixture else None
        report = compare_runs(baseline, candidate, budget=budget, hotkeys_by_uid=hotkeys)
        if not report.passed:
            details = "\n  - ".join(report.failures)
            raise AssertionError(
                f"Scoring drift gate failed ({baseline.scoring_label} -> {candidate.scoring_label}) "
                f"on fixture '{report.fixture_id}':\n  - {details}"
            )
        return report

    def assert_adversarial_safe(
        self,
        fixture: ReplayFixture,
        scoring_fn: ScoringFn,
        *,
        label: str | None = None,
    ) -> AdversarialSuiteResult:
        suite = run_adversarial_suite(fixture, scoring_fn, label=label)
        if not suite.all_passed:
            failed = [
                f"{o.name}: {o.error or '; '.join(o.invariant_errors + o.policy_violations)}"
                for o in suite.outcomes
                if not o.passed
            ]
            raise AssertionError(
                f"Adversarial suite failed ({suite.passed_count}/{suite.total_count} passed) for "
                f"'{suite.scoring_label}':\n  - " + "\n  - ".join(failed)
            )
        return suite


@pytest.fixture
def bt_replay(request: pytest.FixtureRequest) -> BtReplayHelper:
    """Provides the bt-replay deterministic regression testing helper."""
    return BtReplayHelper(Path(str(request.config.rootpath)))


@pytest.fixture
def load_bt_fixture(bt_replay: BtReplayHelper) -> Callable[[str | Path], ReplayFixture]:
    """Shortcut fixture returning a loader for versioned bt-replay JSON fixtures."""
    return bt_replay.load
