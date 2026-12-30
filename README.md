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

### Bittensor v11 SDK Bridge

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

## License

MIT — see [LICENSE](LICENSE).
