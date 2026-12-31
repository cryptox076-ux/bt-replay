"""Generate the synthetic SN8 prediction log and import it reproducibly."""

from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path

from bt_replay.jsonl_import import import_jsonl, parse_mapping, write_imported_fixture
from bt_replay.schema import load_fixture

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "fixtures" / "sn8_finney_live.json"
LOG = Path(__file__).parent / "synthetic_predictions.jsonl"
FIXTURE = ROOT / "fixtures" / "sn8_jsonl_predictions.json"
MAP = ["hotkey=miner.hotkey", "query_id=query.id", "response_text=response.text",
       "latency_ms=response.latency_ms", "status_code=response.status",
       "timestamp_block=block", "metadata=context"]


def build_log() -> str:
    base = load_fixture(BASE)
    rng = random.Random(20261231)
    actual = [round(100 + 3 * math.sin(i / 3) + i * 0.1, 4) for i in range(100)]
    lines = []
    for i, r in enumerate(base.responses):
        noise = 0.05 + 0.08 * i
        predictions = [round(x + rng.gauss(0, noise), 4) for x in actual]
        status = 503 if i in (27, 28, 29) else 200
        lines.append(json.dumps({
            "miner": {"hotkey": r.hotkey},
            "query": {"id": f"sn8-synthetic-{i:03d}"},
            "block": base.metagraph.block,
            "response": {
                "text": json.dumps(predictions, separators=(",", ":")) if status == 200 else "",
                "latency_ms": r.latency_ms,
                "status": status,
            },
            "context": {"actual": actual, "synthetic": True},
        }, separators=(",", ":")))
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=FIXTURE)
    args = ap.parse_args()
    LOG.write_text(build_log(), encoding="utf-8")
    fx = import_jsonl(LOG, BASE, mapping=parse_mapping(MAP), source="synthetic_deterministic",
                      fixture_id="sn8_blk9833943_jsonl_predictions")
    write_imported_fixture(fx, args.out, protected=(LOG, BASE))
    print(f"Wrote {len(fx.responses)} synthetic responses -> {LOG.relative_to(ROOT)}, {args.out}")


if __name__ == "__main__":
    main()
