"""Hardened validator scoring v2.

Fixes the vulnerabilities exposed by bt-replay's adversarial suite and refines latency/incentive weighting:
- Rejects non-200, empty, or oversized (>64 KB) miner payloads.
- Rejects stale responses lagged > 25 blocks behind metagraph.block.
- Deduplicates identical response_text payloads (penalizes Sybil copy-pasters to 0).
- Sanitizes NaN, +/-Inf, and negative quality/latency values.
- Applies a steeper latency decay (p=1.15) and mild on-chain incentive prior from the real metagraph.
- Winsorizes extreme outlier scores and applies a per-UID concentration cap.
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from typing import Sequence

from bt_replay.schema import MetagraphSnapshot, MinerResponse

MAX_PAYLOAD_BYTES = 65_536
MAX_BLOCK_LAG = 25
MAX_QUALITY_CAP = 1.0
MAX_UID_SHARE = 0.20


def score_miners(
    metagraph: MetagraphSnapshot,
    responses: Sequence[MinerResponse],
) -> dict[int, float]:
    # 1. Detect byte-identical copy-paste Sybil clusters
    hashes = [
        hashlib.sha256(r.response_text.strip().encode("utf-8")).hexdigest()
        for r in responses
        if r.response_text.strip()
    ]
    counts = Counter(hashes)

    raw_scores: dict[int, float] = {}
    valid_uids = {n.uid for n in metagraph.neurons}

    for resp in responses:
        if resp.uid not in valid_uids:
            continue
        if resp.status_code != 200 or not resp.response_text.strip():
            continue
        if resp.payload_bytes > MAX_PAYLOAD_BYTES:
            continue
        if metagraph.block - resp.timestamp_block > MAX_BLOCK_LAG:
            continue

        # Penalize duplicate payloads (Sybil copy-paste)
        digest = hashlib.sha256(resp.response_text.strip().encode("utf-8")).hexdigest()
        if counts[digest] > 1:
            continue

        q = resp.quality_score
        lat = resp.latency_ms
        if not (math.isfinite(q) and math.isfinite(lat)):
            continue
        if q <= 0.0 or lat < 0.0:
            continue

        # Winsorize outlier quality scores to [0, MAX_QUALITY_CAP]
        q_capped = min(q, MAX_QUALITY_CAP)
        latency_factor = 1.0 / (1.0 + (lat / 420.0) ** 1.15)
        neuron = metagraph.by_uid(resp.uid)
        incentive_prior = 1.0 + (3.0 * neuron.incentive if neuron else 0.0)
        raw_scores[resp.uid] = q_capped * latency_factor * incentive_prior

    total = sum(raw_scores.values())
    if total <= 0.0:
        return {}

    # Normalize & iteratively cap single-UID concentration
    weights = {u: v / total for u, v in raw_scores.items()}
    if len(weights) >= 5:
        for _ in range(4):
            over = {u: w for u, w in weights.items() if w > MAX_UID_SHARE}
            if not over:
                break
            excess = sum(w - MAX_UID_SHARE for w in over.values())
            under = {u: w for u, w in weights.items() if u not in over}
            under_sum = sum(under.values())
            if under_sum <= 0.0:
                break
            for u in over:
                weights[u] = MAX_UID_SHARE
            for u in under:
                weights[u] = under[u] + excess * (under[u] / under_sum)

    return weights
