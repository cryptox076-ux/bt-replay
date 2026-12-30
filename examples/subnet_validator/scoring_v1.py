"""Baseline validator scoring v1.

Intentionally realistic yet naive: multiplies quality_score by a latency factor without
deduplication, staleness filtering, NaN/Inf sanitization, payload-size capping, or
outlier winsorization. Used to demonstrate how bt-replay catches both version drift
and adversarial vulnerabilities in CI.
"""

from __future__ import annotations

from typing import Sequence

from bt_replay.schema import MetagraphSnapshot, MinerResponse


def score_miners(
    metagraph: MetagraphSnapshot,
    responses: Sequence[MinerResponse],
) -> dict[int, float]:
    weights: dict[int, float] = {}
    for resp in responses:
        if resp.status_code != 200:
            continue
        latency_factor = 1.0 / (1.0 + resp.latency_ms / 500.0)
        raw_score = resp.quality_score * latency_factor
        weights[resp.uid] = raw_score
    return weights
