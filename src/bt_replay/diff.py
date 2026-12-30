"""Version-to-version validator scoring drift metrics and CI gate enforcement."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

from bt_replay.runner import RunResult


@dataclass(frozen=True)
class DriftBudget:
    """Configurable CI thresholds; exceeding any budget fails the regression gate."""

    max_l1_distance: float = 0.05
    max_uid_delta: float = 0.02
    min_spearman: float = 0.95
    max_top_k_churn: float = 0.10
    top_k: int = 10
    require_valid_weights: bool = True


@dataclass(frozen=True)
class UidDelta:
    uid: int
    hotkey: str
    baseline_weight: float
    candidate_weight: float
    delta: float
    abs_delta: float
    baseline_u16: int
    candidate_u16: int
    baseline_rank: int | None
    candidate_rank: int | None


@dataclass(frozen=True)
class DriftMetrics:
    l1_distance: float
    l2_distance: float
    max_uid_delta: float
    max_uid_delta_uid: int | None
    cosine_similarity: float
    spearman_rho: float
    kendall_tau: float
    top_k: int
    top_k_overlap: int
    top_k_churn: float
    baseline_gini: float
    candidate_gini: float
    gini_delta: float
    max_u16_delta: int
    uids_compared: int
    uids_added: int
    uids_removed: int


@dataclass(frozen=True)
class DriftReport:
    fixture_id: str
    baseline_label: str
    candidate_label: str
    metrics: DriftMetrics
    budget: DriftBudget
    passed: bool
    failures: tuple[str, ...]
    per_uid: tuple[UidDelta, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "fixture_id": self.fixture_id,
            "baseline_label": self.baseline_label,
            "candidate_label": self.candidate_label,
            "metrics": asdict(self.metrics),
            "budget": asdict(self.budget),
            "passed": self.passed,
            "failures": list(self.failures),
            "per_uid": [asdict(u) for u in self.per_uid],
        }


def _ranks(values: list[float]) -> list[float]:
    n = len(values)
    indexed = sorted(enumerate(values), key=lambda x: -x[1])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def _spearman(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    if n < 2:
        return 1.0 if xs == ys else 0.0
    rx = _ranks(xs)
    ry = _ranks(ys)
    mx = sum(rx) / n
    my = sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    dy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if dx == 0.0 or dy == 0.0:
        return 1.0 if rx == ry else 0.0
    return max(-1.0, min(1.0, num / (dx * dy)))


def _kendall(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    if n < 2:
        return 1.0 if xs == ys else 0.0
    concordant = 0
    discordant = 0
    for i in range(n):
        for j in range(i + 1, n):
            dx = xs[i] - xs[j]
            dy = ys[i] - ys[j]
            prod = dx * dy
            if prod > 0:
                concordant += 1
            elif prod < 0:
                discordant += 1
    denom = concordant + discordant
    if denom == 0:
        return 1.0 if xs == ys else 0.0
    return (concordant - discordant) / denom


def _gini(values: list[float]) -> float:
    pos = sorted(v for v in values if v > 0.0)
    n = len(pos)
    if n == 0:
        return 0.0
    total = sum(pos)
    if total <= 0.0:
        return 0.0
    weighted = sum((2 * (i + 1) - n - 1) * v for i, v in enumerate(pos))
    return weighted / (n * total)


def compare_runs(
    baseline: RunResult,
    candidate: RunResult,
    *,
    budget: DriftBudget | None = None,
    hotkeys_by_uid: dict[int, str] | None = None,
) -> DriftReport:
    """Compare two RunResult objects and evaluate them against a DriftBudget."""
    b = budget or DriftBudget()
    hotkeys = hotkeys_by_uid or {}

    all_uids = sorted(set(baseline.normalized_weights) | set(candidate.normalized_weights))
    xs = [baseline.normalized_weights.get(u, 0.0) for u in all_uids]
    ys = [candidate.normalized_weights.get(u, 0.0) for u in all_uids]

    l1 = sum(abs(x - y) for x, y in zip(xs, ys))
    l2 = math.sqrt(sum((x - y) ** 2 for x, y in zip(xs, ys)))

    max_delta = 0.0
    max_uid: int | None = None
    max_u16_delta = 0
    for u, x, y in zip(all_uids, xs, ys):
        d = abs(y - x)
        if d > max_delta:
            max_delta = d
            max_uid = u
        u16_d = abs(candidate.u16_weights.get(u, 0) - baseline.u16_weights.get(u, 0))
        if u16_d > max_u16_delta:
            max_u16_delta = u16_d

    dot = sum(x * y for x, y in zip(xs, ys))
    nx = math.sqrt(sum(x * x for x in xs))
    ny = math.sqrt(sum(y * y for y in ys))
    cosine = dot / (nx * ny) if nx > 0.0 and ny > 0.0 else (1.0 if nx == ny else 0.0)

    spearman = _spearman(xs, ys)
    kendall = _kendall(xs, ys)

    base_order = [u for u, _ in sorted(baseline.normalized_weights.items(), key=lambda kv: (-kv[1], kv[0]))]
    cand_order = [u for u, _ in sorted(candidate.normalized_weights.items(), key=lambda kv: (-kv[1], kv[0]))]
    base_rank_map = {u: idx + 1 for idx, u in enumerate(base_order)}
    cand_rank_map = {u: idx + 1 for idx, u in enumerate(cand_order)}

    k = min(b.top_k, max(len(base_order), len(cand_order), 1))
    base_top = set(base_order[:k])
    cand_top = set(cand_order[:k])
    overlap = len(base_top & cand_top)
    churn = 1.0 - (overlap / k) if k > 0 else 0.0

    b_gini = _gini(list(baseline.normalized_weights.values()))
    c_gini = _gini(list(candidate.normalized_weights.values()))

    uids_added = len(set(candidate.normalized_weights) - set(baseline.normalized_weights))
    uids_removed = len(set(baseline.normalized_weights) - set(candidate.normalized_weights))

    per_uid = tuple(
        sorted(
            (
                UidDelta(
                    uid=u,
                    hotkey=hotkeys.get(u, ""),
                    baseline_weight=round(baseline.normalized_weights.get(u, 0.0), 8),
                    candidate_weight=round(candidate.normalized_weights.get(u, 0.0), 8),
                    delta=round(candidate.normalized_weights.get(u, 0.0) - baseline.normalized_weights.get(u, 0.0), 8),
                    abs_delta=round(abs(candidate.normalized_weights.get(u, 0.0) - baseline.normalized_weights.get(u, 0.0)), 8),
                    baseline_u16=baseline.u16_weights.get(u, 0),
                    candidate_u16=candidate.u16_weights.get(u, 0),
                    baseline_rank=base_rank_map.get(u),
                    candidate_rank=cand_rank_map.get(u),
                )
                for u in all_uids
            ),
            key=lambda d: (-d.abs_delta, d.uid),
        )
    )

    metrics = DriftMetrics(
        l1_distance=round(l1, 8),
        l2_distance=round(l2, 8),
        max_uid_delta=round(max_delta, 8),
        max_uid_delta_uid=max_uid,
        cosine_similarity=round(cosine, 8),
        spearman_rho=round(spearman, 8),
        kendall_tau=round(kendall, 8),
        top_k=k,
        top_k_overlap=overlap,
        top_k_churn=round(churn, 8),
        baseline_gini=round(b_gini, 8),
        candidate_gini=round(c_gini, 8),
        gini_delta=round(c_gini - b_gini, 8),
        max_u16_delta=max_u16_delta,
        uids_compared=len(all_uids),
        uids_added=uids_added,
        uids_removed=uids_removed,
    )

    failures: list[str] = []
    if b.require_valid_weights:
        if not baseline.ok:
            failures.append(f"Baseline '{baseline.scoring_label}' has invariant errors: {'; '.join(baseline.invariant_errors)}")
        if not candidate.ok:
            failures.append(f"Candidate '{candidate.scoring_label}' has invariant errors: {'; '.join(candidate.invariant_errors)}")
    if metrics.l1_distance > b.max_l1_distance:
        failures.append(f"L1 drift {metrics.l1_distance:.6f} exceeds budget {b.max_l1_distance:.6f}")
    if metrics.max_uid_delta > b.max_uid_delta:
        failures.append(f"Max UID delta {metrics.max_uid_delta:.6f} (UID {metrics.max_uid_delta_uid}) exceeds budget {b.max_uid_delta:.6f}")
    if metrics.spearman_rho < b.min_spearman:
        failures.append(f"Spearman rank correlation {metrics.spearman_rho:.6f} below budget {b.min_spearman:.6f}")
    if metrics.top_k_churn > b.max_top_k_churn:
        failures.append(f"Top-{k} churn {metrics.top_k_churn:.4f} exceeds budget {b.max_top_k_churn:.4f}")

    return DriftReport(
        fixture_id=candidate.fixture_id,
        baseline_label=baseline.scoring_label,
        candidate_label=candidate.scoring_label,
        metrics=metrics,
        budget=b,
        passed=len(failures) == 0,
        failures=tuple(failures),
        per_uid=per_uid,
    )
