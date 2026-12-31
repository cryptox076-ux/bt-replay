"""Replay adapter for Taoshidev's historical SN8 prediction scoring code.

Upstream: https://github.com/taoshidev/time-series-prediction-subnet
Commit:   5660ff464526daaf2fe2d63e6d0a5ad1416071f5
License:  MIT (see upstream/LICENSE)

The vendored scoring file is byte-for-byte unchanged. This loader compiles the
upstream Scoring class without importing the rest of the old subnet, whose
other modules are needed only by methods this single-round example does not use.
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
from collections import Counter
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Sequence

from bt_replay.schema import MetagraphSnapshot, MinerResponse

UPSTREAM_REPO = "taoshidev/time-series-prediction-subnet"
UPSTREAM_COMMIT = "5660ff464526daaf2fe2d63e6d0a5ad1416071f5"
UPSTREAM_PATH = Path(__file__).parent / "upstream" / "scoring.py"
UPSTREAM_SHA256 = "d0b771a992ce1731102c00d4200497842694239c1de0623f8f3e7c623dd8c685"
# Copied from UPSTREAM vali_config.py at the same commit.
RMSE_WEIGHT = 0.001

MAX_PAYLOAD_BYTES = 65_536
MAX_BLOCK_LAG = 25


class IncorrectPredictionSizeError(Exception):
    pass


class MinResponsesException(Exception):
    pass


@lru_cache(maxsize=1)
def upstream():
    try:
        import numpy as np
    except ImportError as exc:
        raise ImportError("The SN8 example needs NumPy: pip install -e '.[examples]'") from exc

    raw = UPSTREAM_PATH.read_bytes()
    if hashlib.sha256(raw).hexdigest() != UPSTREAM_SHA256:
        raise RuntimeError(f"Vendored upstream scoring file was modified: {UPSTREAM_PATH}")
    tree = ast.parse(raw.decode("utf-8"), filename=str(UPSTREAM_PATH))
    nodes = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Scoring"]
    if len(nodes) != 1:
        raise RuntimeError("Upstream Scoring class not found")
    module = ast.Module(body=nodes, type_ignores=[])
    namespace = {
        "math": math,
        "np": np,
        "ndarray": np.ndarray,
        "ValiConfig": SimpleNamespace(RMSE_WEIGHT=RMSE_WEIGHT),
        "IncorrectPredictionSizeError": IncorrectPredictionSizeError,
        "MinResponsesException": MinResponsesException,
    }
    exec(compile(module, str(UPSTREAM_PATH), "exec"), namespace)
    return namespace["Scoring"]


def _vector(value):
    if not isinstance(value, list) or len(value) < 2:
        raise ValueError("prediction series must be a list of at least two numbers")
    out = []
    for x in value:
        if isinstance(x, bool) or not isinstance(x, (int, float)):
            raise ValueError("prediction series contains a non-number")
        try:
            f = float(x)
        except OverflowError as exc:
            raise ValueError("prediction series number is too large") from exc
        out.append(f)
    return out


def _error(metagraph: MetagraphSnapshot, r: MinerResponse) -> float | None:
    valid = {n.uid for n in metagraph.neurons}
    if r.uid not in valid or r.status_code != 200 or not r.response_text.strip():
        return None
    try:
        predictions = _vector(json.loads(r.response_text))
        actual = _vector(r.metadata.get("actual"))
        if any(math.isnan(x) for x in predictions):
            return None
        error = float(upstream().score_response(predictions, actual))
    except ImportError:
        raise
    except (ValueError, TypeError, IncorrectPredictionSizeError, OverflowError, RecursionError):
        return None
    return error if math.isfinite(error) and error >= 0 else None


def _aggregate(errors: dict[int, float]) -> dict[int, float]:
    """Single-round aggregation following the pinned upstream validator."""
    if not errors:
        return {}
    scoring = upstream()
    if len(set(errors.values())) == 1:
        return {uid: 1.0 / len(errors) for uid in errors}
    scaled = scoring.simple_scale_scores(errors)
    ordered = sorted(scaled.items(), key=lambda item: item[1], reverse=True)
    weighed = scoring.weigh_miner_scores(ordered)
    return {int(uid): float(w) for uid, w in weighed}


def score_upstream(metagraph: MetagraphSnapshot, responses: Sequence[MinerResponse]) -> dict[int, float]:
    """Score one prediction round with the historical upstream functions."""
    errors: dict[int, float] = {}
    for r in responses:
        error = _error(metagraph, r)
        if error is not None:
            errors[r.uid] = error
    return _aggregate(errors)


def score_guarded(metagraph: MetagraphSnapshot, responses: Sequence[MinerResponse]) -> dict[int, float]:
    """Same upstream scoring, preceded by bt-replay example input checks.

    These checks are local to this example; they are not part of the upstream subnet.
    """
    counts = Counter(r.response_text.strip() for r in responses if r.response_text.strip())
    uid_counts = Counter(r.uid for r in responses)
    # Compare parsed values too, so whitespace changes do not hide copied predictions.
    parsed_counts: Counter = Counter()
    canonical: list[str | None] = []
    for r in responses:
        key = None
        try:
            key = json.dumps(_vector(json.loads(r.response_text)))
        except (ValueError, TypeError, RecursionError):
            pass
        canonical.append(key)
        if key is not None:
            parsed_counts[key] += 1

    errors: dict[int, float] = {}
    for r, key in zip(responses, canonical):
        size = max(r.payload_bytes, len(r.response_text.encode("utf-8")))
        if size > MAX_PAYLOAD_BYTES:
            continue
        lag = metagraph.block - r.timestamp_block
        if lag < 0 or lag > MAX_BLOCK_LAG:
            continue
        if uid_counts[r.uid] > 1:
            continue
        if counts[r.response_text.strip()] > 1 or (key is not None and parsed_counts[key] > 1):
            continue
        error = _error(metagraph, r)
        if error is not None:
            errors[r.uid] = error
    return _aggregate(errors)
