"""Deterministic seeded replay harness, u16 weight quantization, and invariant checks."""

from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from bt_replay.schema import MetagraphSnapshot, MinerResponse, ReplayFixture

U16_MAX = 65535

ScoringFn = Callable[
    [MetagraphSnapshot, Sequence[MinerResponse]],
    Mapping[int, float] | Sequence[float],
]


@dataclass(frozen=True)
class RunResult:
    """Deterministic output of running a validator scoring function against a ReplayFixture."""

    fixture_id: str
    fixture_sha256: str
    scoring_label: str
    seed: int
    raw_weights: dict[int, float]
    normalized_weights: dict[int, float]
    u16_weights: dict[int, int]
    invariant_errors: tuple[str, ...]
    output_sha256: str

    @property
    def ok(self) -> bool:
        return len(self.invariant_errors) == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "fixture_id": self.fixture_id,
            "fixture_sha256": self.fixture_sha256,
            "scoring_label": self.scoring_label,
            "seed": self.seed,
            "raw_weights": {str(k): v for k, v in sorted(self.raw_weights.items())},
            "normalized_weights": {str(k): v for k, v in sorted(self.normalized_weights.items())},
            "u16_weights": {str(k): v for k, v in sorted(self.u16_weights.items())},
            "invariant_errors": list(self.invariant_errors),
            "output_sha256": self.output_sha256,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RunResult":
        return cls(
            fixture_id=str(data["fixture_id"]),
            fixture_sha256=str(data["fixture_sha256"]),
            scoring_label=str(data["scoring_label"]),
            seed=int(data["seed"]),
            raw_weights={int(k): float(v) for k, v in data["raw_weights"].items()},
            normalized_weights={int(k): float(v) for k, v in data["normalized_weights"].items()},
            u16_weights={int(k): int(v) for k, v in data["u16_weights"].items()},
            invariant_errors=tuple(data.get("invariant_errors", ())),
            output_sha256=str(data.get("output_sha256", "")),
        )


def _coerce_weights(
    raw: Mapping[int, float] | Sequence[float],
    valid_uids: set[int],
) -> dict[int, float]:
    if isinstance(raw, Mapping):
        return {int(k): float(v) for k, v in raw.items()}
    return {uid: float(val) for uid, val in enumerate(raw) if uid in valid_uids or float(val) != 0.0}


def validate_weights(
    weights: Mapping[int, float],
    valid_uids: set[int],
    *,
    allow_all_zero: bool = False,
) -> list[str]:
    """Return a list of invariant violations for a validator weight vector."""
    errors: list[str] = []
    if not weights:
        if not allow_all_zero:
            errors.append("Weight vector is empty.")
        return errors

    positive_sum = 0.0
    for uid, val in sorted(weights.items()):
        if uid not in valid_uids:
            errors.append(f"Unknown UID {uid} not present in metagraph.")
        if not isinstance(val, (int, float)) or math.isnan(val) or math.isinf(val):
            errors.append(f"UID {uid} has non-finite weight: {val!r}.")
            continue
        if val < 0.0:
            errors.append(f"UID {uid} has negative weight: {val}.")
            continue
        positive_sum += float(val)

    if not allow_all_zero and positive_sum <= 0.0 and not errors:
        errors.append("Weight vector sum is <= 0 (all weights are zero).")
    return errors


def normalize_weights(weights: Mapping[int, float]) -> dict[int, float]:
    """L1-normalize finite non-negative weights to sum to 1.0."""
    clean = {
        uid: float(val)
        for uid, val in sorted(weights.items())
        if isinstance(val, (int, float)) and math.isfinite(val) and val > 0.0
    }
    total = sum(clean.values())
    if total <= 0.0:
        return {}
    return {uid: round(val / total, 10) for uid, val in clean.items()}


def quantize_u16(normalized_weights: Mapping[int, float]) -> dict[int, int]:
    """Convert normalized float weights into Bittensor Subtensor u16 weight values (0..65535).

    Matches Bittensor's max-normalized u16 emission convention used by set_weights.
    """
    clean = {
        uid: float(val)
        for uid, val in sorted(normalized_weights.items())
        if math.isfinite(val) and val > 0.0
    }
    if not clean:
        return {}
    max_val = max(clean.values())
    if max_val <= 0.0:
        return {}
    return {uid: int(round((val / max_val) * U16_MAX)) for uid, val in clean.items()}


def assert_valid_weights(result: RunResult) -> None:
    """Raise AssertionError if a RunResult violated any weight invariant."""
    if not result.ok:
        joined = "; ".join(result.invariant_errors)
        raise AssertionError(
            f"Validator scoring '{result.scoring_label}' failed weight invariants on fixture "
            f"'{result.fixture_id}': {joined}"
        )


class ReplayRunner:
    """Runs a validator scoring function deterministically against ReplayFixture inputs."""

    def __init__(self, *, allow_all_zero: bool = False) -> None:
        self.allow_all_zero = allow_all_zero

    def run(
        self,
        fixture: ReplayFixture,
        scoring_fn: ScoringFn,
        *,
        label: str | None = None,
        seed: int | None = None,
    ) -> RunResult:
        run_seed = fixture.seed if seed is None else seed
        scoring_label = label or getattr(scoring_fn, "__name__", "scoring_fn")

        # Save and seed Python's RNG for deterministic replay
        rng_state = random.getstate()
        random.seed(run_seed)
        try:
            raw_output = scoring_fn(fixture.metagraph, list(fixture.responses))
        finally:
            random.setstate(rng_state)

        valid_uids = set(fixture.metagraph.uids)
        raw_weights = _coerce_weights(raw_output, valid_uids)
        errors = validate_weights(raw_weights, valid_uids, allow_all_zero=self.allow_all_zero)
        normalized = normalize_weights(raw_weights) if not errors else {}
        u16 = quantize_u16(normalized) if normalized else {}

        canonical = json.dumps(
            {"normalized": normalized, "u16": u16, "errors": errors},
            sort_keys=True,
            separators=(",", ":"),
        )
        out_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

        return RunResult(
            fixture_id=fixture.fixture_id,
            fixture_sha256=fixture.sha256 or fixture.compute_sha256(),
            scoring_label=scoring_label,
            seed=run_seed,
            raw_weights=raw_weights,
            normalized_weights=normalized,
            u16_weights=u16,
            invariant_errors=tuple(errors),
            output_sha256=out_hash,
        )
