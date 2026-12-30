"""Tests for the 6 adversarial perturbation fixtures and suite runner."""

from __future__ import annotations

from bt_replay import generate_adversarial_fixtures, load_fixture, run_adversarial_suite
from examples.subnet_validator.scoring_v1 import score_miners as score_v1
from examples.subnet_validator.scoring_v2 import score_miners as score_v2


def test_generates_six_deterministic_adversarial_cases() -> None:
    fx = load_fixture("fixtures/sn1_finney_live.json")
    cases = generate_adversarial_fixtures(fx)
    names = [c.name for c in cases]
    assert names == [
        "duplicate_responses",
        "stale_responses",
        "nan_inf_scores",
        "oversized_payloads",
        "outlier_domination",
        "all_failed_responses",
    ]
    for c in cases:
        assert c.fixture.verify_checksum()
        assert c.fixture.provenance.responses_source == "adversarial_perturbed"
        assert c.fixture.provenance.metagraph_source == "real_finney_mainnet"


def test_v1_fails_adversarial_suite_and_v2_passes_all() -> None:
    fx = load_fixture("fixtures/sn1_finney_live.json")
    res_v1 = run_adversarial_suite(fx, score_v1, label="v1")
    res_v2 = run_adversarial_suite(fx, score_v2, label="v2")

    assert not res_v1.all_passed
    assert res_v1.passed_count <= 2
    assert res_v2.all_passed
    assert res_v2.passed_count == 6
