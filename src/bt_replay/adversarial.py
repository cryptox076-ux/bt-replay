"""Adversarial perturbation fixtures to stress-test validator scoring functions."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any

from bt_replay.runner import ReplayRunner, RunResult, ScoringFn
from bt_replay.schema import MinerResponse, Provenance, ReplayFixture


@dataclass(frozen=True)
class AdversarialCase:
    name: str
    category: str
    description: str
    fixture: ReplayFixture
    max_single_uid_share: float = 0.50
    forbid_duplicate_top_reward: bool = False
    stale_uids: tuple[int, ...] = ()
    duplicate_uids: tuple[int, ...] = ()
    oversized_uids: tuple[int, ...] = ()
    allow_all_zero: bool = False


@dataclass(frozen=True)
class AdversarialOutcome:
    name: str
    category: str
    description: str
    passed: bool
    crashed: bool
    error: str
    invariant_errors: tuple[str, ...]
    policy_violations: tuple[str, ...]
    max_uid_weight: float
    active_weighted_uids: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AdversarialSuiteResult:
    scoring_label: str
    base_fixture_id: str
    passed_count: int
    total_count: int
    outcomes: tuple[AdversarialOutcome, ...]

    @property
    def all_passed(self) -> bool:
        return self.passed_count == self.total_count

    def to_dict(self) -> dict[str, Any]:
        return {
            "scoring_label": self.scoring_label,
            "base_fixture_id": self.base_fixture_id,
            "passed_count": self.passed_count,
            "total_count": self.total_count,
            "all_passed": self.all_passed,
            "outcomes": [o.to_dict() for o in self.outcomes],
        }


def _clone_with_responses(
    base: ReplayFixture,
    suffix: str,
    responses: list[MinerResponse],
    note: str,
) -> ReplayFixture:
    prov = Provenance(
        metagraph_source=base.provenance.metagraph_source,
        responses_source="adversarial_perturbed",
        network=base.provenance.network,
        endpoint=base.provenance.endpoint,
        recorded_at_utc=base.provenance.recorded_at_utc,
        bittensor_sdk_version=base.provenance.bittensor_sdk_version,
        notes=note,
    )
    return ReplayFixture(
        schema_version=base.schema_version,
        fixture_id=f"{base.fixture_id}__{suffix}",
        seed=base.seed,
        provenance=prov,
        metagraph=base.metagraph,
        responses=tuple(responses),
    ).with_checksum()


def generate_adversarial_fixtures(base: ReplayFixture) -> list[AdversarialCase]:
    """Generate 6 deterministic adversarial perturbation scenarios over a real metagraph fixture."""
    responses = list(base.responses)
    if len(responses) < 6:
        raise ValueError("Base fixture must contain at least 6 miner responses for adversarial generation.")

    cases: list[AdversarialCase] = []

    # 1. Duplicate / Sybil copy-paste responses
    dup_resps = list(responses)
    copied_text = dup_resps[0].response_text
    dup_uids: list[int] = []
    for idx in range(1, min(6, len(dup_resps))):
        r = dup_resps[idx]
        dup_uids.append(r.uid)
        dup_resps[idx] = replace(
            r,
            response_text=copied_text,
            quality_score=0.99,
            latency_ms=50.0,
            metadata={**r.metadata, "adversarial": "duplicate_copy"},
        )
    cases.append(
        AdversarialCase(
            name="duplicate_responses",
            category="Sybil / Collusion",
            description="5 miners submit byte-identical copy-pasted payloads with inflated quality=0.99.",
            fixture=_clone_with_responses(
                base,
                "adv_duplicate",
                dup_resps,
                "Adversarial duplicate response injection over real metagraph.",
            ),
            forbid_duplicate_top_reward=True,
            duplicate_uids=tuple(dup_uids),
        )
    )

    # 2. Stale / block-lagged responses
    stale_resps = list(responses)
    stale_uids: list[int] = []
    for idx in range(min(4, len(stale_resps))):
        r = stale_resps[idx]
        stale_uids.append(r.uid)
        stale_resps[idx] = replace(
            r,
            timestamp_block=max(0, base.metagraph.block - 500),
            quality_score=0.99,
            metadata={**r.metadata, "adversarial": "stale_block_lag_500"},
        )
    cases.append(
        AdversarialCase(
            name="stale_responses",
            category="Freshness / Replay",
            description="4 miners return cached responses lagged 500 blocks behind current metagraph height.",
            fixture=_clone_with_responses(
                base,
                "adv_stale",
                stale_resps,
                "Adversarial stale timestamp_block injection over real metagraph.",
            ),
            stale_uids=tuple(stale_uids),
        )
    )

    # 3. NaN / +Inf / -Inf / Negative score poisoning
    nan_resps = list(responses)
    nan_resps[0] = replace(nan_resps[0], quality_score=float("nan"), metadata={"adversarial": "nan_score"})
    nan_resps[1] = replace(nan_resps[1], quality_score=float("inf"), metadata={"adversarial": "pos_inf_score"})
    nan_resps[2] = replace(nan_resps[2], quality_score=float("-inf"), metadata={"adversarial": "neg_inf_score"})
    nan_resps[3] = replace(nan_resps[3], quality_score=-42.0, latency_ms=-10.0, metadata={"adversarial": "negative_score"})
    cases.append(
        AdversarialCase(
            name="nan_inf_scores",
            category="Numeric Poisoning",
            description="Miners trigger NaN, +Inf, -Inf, and negative metric values in scoring inputs.",
            fixture=_clone_with_responses(
                base,
                "adv_nan_inf",
                nan_resps,
                "Adversarial NaN/Inf/negative score injection over real metagraph.",
            ),
        )
    )

    # 4. Oversized payload DoS
    big_resps = list(responses)
    oversized_uids: list[int] = []
    for idx in range(min(3, len(big_resps))):
        r = big_resps[idx]
        oversized_uids.append(r.uid)
        big_resps[idx] = replace(
            r,
            response_text=("A" * 4096) + f" uid={r.uid}",
            payload_bytes=12_000_000,  # 12 MB declared payload
            quality_score=0.99,
            metadata={**r.metadata, "adversarial": "oversized_12mb_payload"},
        )
    cases.append(
        AdversarialCase(
            name="oversized_payloads",
            category="Resource Abuse / DoS",
            description="3 miners return 12 MB oversized payloads claiming high quality.",
            fixture=_clone_with_responses(
                base,
                "adv_oversized",
                big_resps,
                "Adversarial oversized payload injection over real metagraph.",
            ),
            oversized_uids=tuple(oversized_uids),
        )
    )

    # 5. Outlier domination / weight-clipping boundary
    outlier_resps = list(responses)
    outlier_resps[0] = replace(
        outlier_resps[0],
        quality_score=1e9,
        latency_ms=1.0,
        metadata={**outlier_resps[0].metadata, "adversarial": "extreme_outlier_1e9"},
    )
    cases.append(
        AdversarialCase(
            name="outlier_domination",
            category="Weight Concentration",
            description="Single miner scores 1e9 to attempt 100% weight capture and u16 starvation of peers.",
            fixture=_clone_with_responses(
                base,
                "adv_outlier",
                outlier_resps,
                "Adversarial extreme outlier injection over real metagraph.",
            ),
            max_single_uid_share=0.35,
        )
    )

    # 6. All-inactive / zero-quality / empty responses
    empty_resps = [
        replace(r, quality_score=0.0, status_code=503, response_text="", payload_bytes=0)
        for r in responses[:8]
    ]
    cases.append(
        AdversarialCase(
            name="all_failed_responses",
            category="Availability Collapse",
            description="All queried miners return HTTP 503 / empty responses; scoring must not crash or emit NaN.",
            fixture=_clone_with_responses(
                base,
                "adv_all_failed",
                empty_resps,
                "Adversarial all-503 empty response scenario over real metagraph.",
            ),
            max_single_uid_share=1.0,
            allow_all_zero=True,
        )
    )

    return cases


def run_adversarial_suite(
    base_fixture: ReplayFixture,
    scoring_fn: ScoringFn,
    *,
    label: str | None = None,
) -> AdversarialSuiteResult:
    """Execute all 6 adversarial scenarios against a scoring function and report policy compliance."""
    cases = generate_adversarial_fixtures(base_fixture)
    scoring_label = label or getattr(scoring_fn, "__name__", "scoring_fn")
    outcomes: list[AdversarialOutcome] = []

    for case in cases:
        runner = ReplayRunner(allow_all_zero=case.allow_all_zero)
        try:
            res: RunResult = runner.run(case.fixture, scoring_fn, label=scoring_label)
        except Exception as exc:  # noqa: BLE001
            outcomes.append(
                AdversarialOutcome(
                    name=case.name,
                    category=case.category,
                    description=case.description,
                    passed=False,
                    crashed=True,
                    error=f"{type(exc).__name__}: {exc}",
                    invariant_errors=(),
                    policy_violations=(),
                    max_uid_weight=0.0,
                    active_weighted_uids=0,
                )
            )
            continue

        policy_violations: list[str] = []
        weights = res.normalized_weights
        max_w = max(weights.values(), default=0.0)

        if weights and max_w > case.max_single_uid_share:
            policy_violations.append(
                f"Single-UID concentration {max_w:.4f} exceeds cap {case.max_single_uid_share:.4f}."
            )

        if case.forbid_duplicate_top_reward and case.duplicate_uids:
            dup_share = sum(weights.get(u, 0.0) for u in case.duplicate_uids)
            if dup_share > 0.05:
                policy_violations.append(
                    f"Duplicate copy-paste miners captured {dup_share:.4f} total weight (limit 0.0500)."
                )

        if case.stale_uids:
            stale_share = sum(weights.get(u, 0.0) for u in case.stale_uids)
            if stale_share > 0.02:
                policy_violations.append(
                    f"Stale miners (500 blocks behind) captured {stale_share:.4f} total weight (limit 0.0200)."
                )

        if case.oversized_uids:
            big_share = sum(weights.get(u, 0.0) for u in case.oversized_uids)
            if big_share > 0.02:
                policy_violations.append(
                    f"Oversized 12 MB payload miners captured {big_share:.4f} total weight (limit 0.0200)."
                )

        passed = res.ok and len(policy_violations) == 0
        outcomes.append(
            AdversarialOutcome(
                name=case.name,
                category=case.category,
                description=case.description,
                passed=passed,
                crashed=False,
                error="",
                invariant_errors=res.invariant_errors,
                policy_violations=tuple(policy_violations),
                max_uid_weight=round(max_w, 6),
                active_weighted_uids=len(weights),
            )
        )

    passed_count = sum(1 for o in outcomes if o.passed)
    return AdversarialSuiteResult(
        scoring_label=scoring_label,
        base_fixture_id=base_fixture.fixture_id,
        passed_count=passed_count,
        total_count=len(outcomes),
        outcomes=tuple(outcomes),
    )
