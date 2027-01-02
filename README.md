# bt-replay

**Deterministic record/replay regression testing and CI drift gating for Bittensor v11 subnet validator scoring functions.**

[![CI](https://github.com/cryptox076-ux/bt-replay/actions/workflows/ci.yml/badge.svg)](https://github.com/cryptox076-ux/bt-replay/actions/workflows/ci.yml)
[![Live Report](https://img.shields.io/badge/Live%20Report-GitHub%20Pages-38bdf8)](https://cryptox076-ux.github.io/bt-replay/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

Built for the **2026 Bittensor Global Hackathon — Track 2: Developer Tools & Infrastructure**.

---

## Why bt-replay?

Bittensor SDK v11 removed `MockSubtensor` (verified against `RaoFoundation/bittensor` and `bittensor==11.3.18`), leaving subnet teams with a Docker localnet as the official testing path. That works for end-to-end chain tests, but it does **not** give validator developers fast, deterministic CI regression tests for their **off-chain Python scoring/reward functions** before `set_weights()` runs on mainnet.

A single refactor, SDK upgrade, or malformed miner response (duplicate Sybil copy-paste, stale cached reply, `NaN`/`Inf` metric, 12 MB DoS payload, or extreme outlier) can silently shift weight vectors or crash a validator in production.

**`bt-replay` solves this with zero wallet, zero TAO, and zero local node:**

1. **Read-only Mainnet Recorder (`bt-replay record`)** — Captures real public Finney/Testnet metagraph snapshots via `bittensor>=11` into versioned, SHA-256-checksummed JSON fixtures (`schema_version: "1.0"`).
2. **Pytest Replay Harness (`bt_replay` pytest11 plugin)** — Seeded deterministic execution of any Python scoring callable with built-in weight invariant checks and Bittensor u16 quantization (`0..65535`).
3. **Version-to-Version Drift Diff & CI Gate (`bt-replay diff`)** — Compares scoring `v1` vs `v2` (or a saved baseline vs PR branch) on L1/L2 distance, max single-UID delta, cosine similarity, Spearman ρ, Kendall τ, top-K churn, Gini shift, and u16 delta — **exiting non-zero in CI** when drift exceeds your budget.
4. **6-Attack Adversarial Stress Suite (`bt-replay fuzz`)** — Deterministically perturbs real recorded fixtures to test resilience against:
   - `duplicate_responses` (Sybil copy-paste collusion)
   - `stale_responses` (500-block lagged replays)
   - `nan_inf_scores` (`NaN`, `+Inf`, `-Inf`, negative metrics)
   - `oversized_payloads` (12 MB payload DoS)
   - `outlier_domination` (`1e9` score attempting 100% weight capture)
   - `all_failed_responses` (all miners returning HTTP 503 / empty)
5. **Static Interactive HTML Report (`bt-replay report`)** — Self-contained report page ready for GitHub Pages or CI artifacts: **[Live Report Demo](https://cryptox076-ux.github.io/bt-replay/)**.

---

## Data Provenance (Honest Disclosure)

Every fixture explicitly tags what is real on-chain data vs synthetic data in `provenance`:

| Fixture | Metagraph Data | Miner Responses |
|---|---|---|
| `fixtures/sn1_finney_live.json` | **Real recorded Finney mainnet** — SN1 (Apex), block `#9833943`, all 256 live UIDs, SS58 hotkeys/coldkeys, stakes, incentives, dividends, validator permits (`bittensor 11.3.18`, read-only, no wallet/TAO). | **Synthetic deterministic** (`synthetic_deterministic`) — anchored to real recorded UIDs/hotkeys/incentives because off-chain miner query-response payloads are not stored on-chain. |
| `fixtures/sn8_finney_live.json` | **Real recorded Finney mainnet** — SN8 (Vanta), block `#9833943`, all 256 live UIDs. | **Synthetic deterministic** (`synthetic_deterministic`). |
| `fixtures/sn8_jsonl_predictions.json` | Same **real recorded Finney mainnet** SN8 metagraph, block `#9833943`. | **Synthetic deterministic** predictions imported from `examples/sn8_taoshi/synthetic_predictions.jsonl`. |
| Adversarial cases (`bt-replay fuzz`) | **Real recorded Finney mainnet** (inherited from base fixture). | **Adversarial perturbed** (`adversarial_perturbed`) — deterministic fault injections for stress testing. |

---

## Quickstart (One-Command Local Run)

Requires Python 3.10–3.13. Offline replay needs **only `pytest`**; live recording & SDK bridge use the optional `[bittensor]` extra.

```bash
git clone https://github.com/cryptox076-ux/bt-replay.git
cd bt-replay

# Option A: Ultra-lightweight offline CI mode (zero bittensor dependency)
pip install -e .
pytest -v

# Option B: Full mode with Bittensor v11 SDK bridge + live Finney recording
pip install -e ".[bittensor]"
pytest -v
```

### CLI Workflow

```bash
# 1. Verify SHA-256 integrity of recorded Finney fixtures
bt-replay verify fixtures/sn1_finney_live.json

# 2. Record a fresh live metagraph from Finney mainnet (read-only, no wallet/TAO)
bt-replay record --netuid 1 --network finney -o fixtures/my_sn1_snapshot.json

# 3. Stress-test baseline v1 (fails 5/6 attacks) vs hardened v2 (passes 6/6)
bt-replay fuzz --fixture fixtures/sn1_finney_live.json \
  --scoring examples.subnet_validator.scoring_v1:score_miners
bt-replay fuzz --fixture fixtures/sn1_finney_live.json \
  --scoring examples.subnet_validator.scoring_v2:score_miners

# 4. Diff scoring versions and fail CI if drift exceeds budget
bt-replay diff --fixture fixtures/sn1_finney_live.json \
  --baseline fixtures/sn1_v1_baseline.json \
  --candidate examples.subnet_validator.scoring_v2:score_miners \
  --max-l1 0.22 --max-uid-delta 0.06 --min-spearman 0.95

# 5. Generate self-contained interactive HTML report
bt-replay report --fixture fixtures/sn1_finney_live.json \
  --extra-fixture fixtures/sn8_finney_live.json \
  --baseline examples.subnet_validator.scoring_v1:score_miners \
  --candidate examples.subnet_validator.scoring_v2:score_miners \
  -o docs/index.html
```

### Pytest Plugin Integration

Install `bt-replay` and pytest automatically registers the `bt_replay` fixture:

```python
from bt_replay import DriftBudget
from my_subnet.validator import score_miners_v1, score_miners_v2

def test_validator_scoring_regression(bt_replay):
    fixture = bt_replay.load("fixtures/sn1_finney_live.json")

    # 1. Determinism & weight invariants (no NaN/Inf/negative/unknown UID)
    cand = bt_replay.assert_deterministic(fixture, score_miners_v2, repeats=3)

    # 2. Survives all 6 adversarial perturbations
    bt_replay.assert_adversarial_safe(fixture, score_miners_v2)

    # 3. Fails CI if drift from baseline exceeds budget
    base = bt_replay.run(fixture, score_miners_v1, label="v1")
    bt_replay.assert_no_drift(
        base,
        cand,
        fixture=fixture,
        budget=DriftBudget(max_l1_distance=0.10, max_uid_delta=0.02, min_spearman=0.95),
    )
```

## Import a Validator JSONL Log

`bt-replay import-jsonl` replaces the responses in an existing fixture while keeping its verified metagraph:

```bash
bt-replay import-jsonl --log queries.jsonl \
  --base-fixture fixtures/sn8_finney_live.json \
  --source captured_validator_log \
  -o fixtures/my_captured_round.json
```

Each line is one response:

```json
{"uid": 117, "query_id": "q1", "response_text": "[100.1, 101.2]", "latency_ms": 120, "timestamp_block": 9833943, "quality_score": 0.9, "status_code": 200, "metadata": {}}
```

Required fields are `response_text` and either `uid` or `hotkey` (if both are given, they must match the metagraph). Optional fields default to: generated `query_id`, `latency_ms=0`, `quality_score=0`, the metagraph block, UTF-8 response length for `payload_bytes`, `status_code=200`, and empty `metadata`.

For logs with different names, repeat `--map FIELD=path.to.value`, for example `--map hotkey=miner.hotkey`. Other existing fields keep their names. When mapping is enabled, unmapped log fields are ignored. The whole import fails, with the line number, if any line is invalid. `--allow-nonfinite` retains NaN/Inf numbers for fault tests. Declare the source as `captured_validator_log` or `synthetic_deterministic`; otherwise it is tagged `imported_jsonl`.

## Open-Source Subnet Example: Historical SN8

[`examples/sn8_taoshi`](examples/sn8_taoshi/README.md) runs the original MIT-licensed scoring code from Taoshidev's historical SN8 prediction subnet on a JSONL-imported log.

## Reusable GitHub Action

In another subnet repository, check out that repository, set up Python, and add:

```yaml
- uses: actions/checkout@v4
- uses: actions/setup-python@v5
  with:
    python-version: "3.12"
- uses: cryptox076-ux/bt-replay@main
  with:
    fixture: fixtures/round.json
    baseline: fixtures/baseline.json
    candidate: my_subnet.validator:score_miners
```

Optional inputs: `max-l1`, `max-uid-delta`, `min-spearman`, `max-top-k-churn`, `top-k`, `fuzz`, `report`, `extras`, `install`, `working-directory`, `output-dir`, `upload-artifacts`, and `artifact-name`. See [`action.yml`](action.yml) for defaults. `report: "true"` requires both baseline and candidate to be Python callables. The action fails on a bad checksum or a failed gate, writes a job summary, and uploads artifacts. Pin a commit SHA instead of `@main` for reproducible builds. If the action runs in a non-editable virtual environment without pip, install bt-replay yourself and set `install: "false"`.

## Bittensor v11 SDK Bridge

When `bittensor>=11` is installed, any recorded fixture can be converted back into a real `bittensor.Metagraph` object offline:

```python
from bt_replay import load_fixture

fx = load_fixture("fixtures/sn1_finney_live.json")
bt_metagraph = fx.metagraph.to_bittensor_metagraph()  # real bittensor.Metagraph, zero RPC
```

---

## How bt-replay Differs from Existing Track 2 Tools

| Tool Category | Examples | Focus | How `bt-replay` Complements It |
|---|---|---|---|
| **Chain Simulators** | `simnet`, localnet Docker | Simulate Subtensor runtime, stake, extrinsics, and epochs via `substrate=` | `bt-replay` tests **off-chain Python validator scoring functions** before `set_weights()` is ever called, with pytest drift assertions & adversarial miner payloads. |
| **Yuma Consensus Replayers** | `metagraph-replay-lab`, `yumalens`, `tensorscope`, `subverify` | Recompute on-chain Yuma consensus, weight clipping, bonds, and TAO emissions | `bt-replay` gates validator scoring code PRs in CI and exports normalized + u16 weight JSON that can feed directly into Yuma simulators. |
| **Monitoring Dashboards** | `taopulse`, `prunewatch`, `subnetpulse` | Observe live subnet health and deregistration risk post-deployment | `bt-replay` prevents silent weight drift, `NaN` crashes, and Sybil exploits **pre-merge in GitHub Actions**. |

---

## Demo Video

[Watch the 2 minute 25 second walkthrough](docs/demo/bt-replay-demo.mp4).
It is a silent video with burned-in English captions, also available as
[SRT subtitles](docs/demo/bt-replay-demo.srt). The
[transcript](docs/demo/bt-replay-demo.json) contains the captured commands and output.

To regenerate it, install Pillow and ffmpeg in addition to the project's dependencies:

```bash
pip install pillow
python scripts/build_demo_video.py          # offline, bundled fixtures
python scripts/build_demo_video.py --live   # also record a fresh read-only Finney snapshot
```

Chrome or Chromium is optional and captures the HTML report.

## Pitch

See [docs/PITCH.md](docs/PITCH.md) for a summary of the project, its users and its roadmap.

## License

MIT — see [LICENSE](LICENSE). Vendored third-party code retains its original license; see [examples/sn8_taoshi/upstream/LICENSE](examples/sn8_taoshi/upstream/LICENSE).
