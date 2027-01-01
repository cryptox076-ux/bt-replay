# bt-replay pitch

**Track:** 2026 Bittensor Global Hackathon, Track 2 — Developer Tools & Infrastructure

## One-line summary

bt-replay lets a Bittensor subnet developer replay validator scoring code on the same recorded inputs and stop a pull request when the resulting weights change unexpectedly.

## Problem

A validator turns miner responses into weights before calling `set_weights()`. A refactor, an SDK upgrade, or a malformed miner response can change those weights without causing an obvious error. Subnet teams need a repeatable way to compare scoring versions offline. Bittensor SDK v11 no longer includes `MockSubtensor`; a local chain is useful for end-to-end tests, but it is more setup than a unit test of a scoring function needs.

## Solution

1. **Record once.** `bt-replay record` reads a public Finney or testnet metagraph without a wallet or TAO and saves a checksummed fixture.
2. **Add responses.** `bt-replay import-jsonl` attaches a validator's query log, with optional field mapping. Every fixture records whether its miner responses are captured or synthetic.
3. **Replay and compare.** The CLI and the automatically discovered pytest plugin run two scoring functions on identical inputs, check weight validity and u16 quantization, and measure drift.
4. **Probe bad inputs.** Six deterministic perturbations cover duplicate, stale, non-finite, oversized, outlier and failed responses.
5. **Review the result.** A self-contained HTML report shows the differences. A composite GitHub Action runs the same gate on pull requests and uploads its artifacts, including when the gate fails.

## Evidence

- Fixtures contain real Finney metagraph snapshots from SN1 and SN8 at block 9833943, with 256 UIDs each. The miner responses bundled with these fixtures are synthetic because the original off-chain responses were not captured.
- On the SN1 demonstration, the baseline scorer passes 1 of 6 adversarial checks and the hardened scorer passes 6 of 6.
- The [historical SN8 example](../examples/sn8_taoshi/README.md) executes an unchanged, MIT-licensed scoring module from Taoshidev's 2024 prediction subnet. It is not the current Vanta incentive mechanism. With 30 synthetic predictions, the original adapter and a locally guarded adapter produce identical weights on the unperturbed log. The original adapter passes 4 of 6 generic checks; the guarded adapter passes 6 of 6. Duplicate-response and stale-response policies are bt-replay's test policies, not a claim about the historical subnet's specification.
- The local test suite passes 41 tests. The optional SDK bridge converts fixtures into real `bittensor.Metagraph` objects offline.

## How it differs

| Tool | Main focus | Relationship to bt-replay |
| --- | --- | --- |
| [simnet](https://github.com/sontrh/simnet) and Docker localnet | Simulating the chain and its runtime | bt-replay tests the Python scoring function that produces weights. Chain simulation can then test how those weights are submitted and processed. |
| [metagraph-replay-lab](https://github.com/laco-dev728/metagraph-replay-lab) | Replaying Yuma consensus and emissions | bt-replay starts one step earlier, with miner responses. Its exported weight vectors can be used as inputs to consensus analysis. |
| Subnet monitoring dashboards | Observing a subnet after deployment | bt-replay gives developers a repeatable check during code review. |

## Who it is for and how to reach them

The first users are subnet developers who maintain Python validator scoring code, and reviewers who need to understand the effect of a scoring change.

- Publish the MIT-licensed package to PyPI and tag versioned releases of the GitHub Action, then list the Action in GitHub Marketplace. Neither has been published there yet; the project currently installs from this repository.
- Propose optional integration tests to open-source subnet maintainers, starting with public issues or examples that use their own scoring functions. No outreach has been sent.
- Keep the core free and open source. Optional paid support for maintaining subnet-specific adapters could fund continued work later.

## Roadmap

1. Add more adapters for current open-source subnet validators and collect feedback from their maintainers.
2. Support custom adversarial checks so each subnet can define its own incentive rules.
3. Add replay of multi-round validator state, including smoothing and historical updates.
4. Build and verify direct adapters between bt-replay exports and chain or consensus simulators.
5. Release versioned packages and a GitHub Marketplace Action.

## Limitations

bt-replay does not simulate chain consensus, sign transactions, or prove that a scoring function is secure. The default adversarial checks are generic test policies. A fixture checksum detects accidental changes or corruption; it is not a signature proving where the data came from.

## Links

- Code: https://github.com/cryptox076-ux/bt-replay
- Interactive report: https://cryptox076-ux.github.io/bt-replay/
- Quick start: [README](../README.md#quickstart-one-command-local-run)
