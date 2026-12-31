# Historical SN8 prediction scoring example

This example replays scoring code from Taoshidev's
[time-series-prediction-subnet](https://github.com/taoshidev/time-series-prediction-subnet),
the historical Bittensor subnet 8 implementation.
Last upstream commit used here: [5660ff464526daaf2fe2d63e6d0a5ad1416071f5](https://github.com/taoshidev/time-series-prediction-subnet/commit/5660ff464526daaf2fe2d63e6d0a5ad1416071f5) (2024-03-22).

- [`upstream/scoring.py`](upstream/scoring.py) is a byte-for-byte copy of
  [`vali_objects/scoring/scoring.py`](https://github.com/taoshidev/time-series-prediction-subnet/blob/5660ff464526daaf2fe2d63e6d0a5ad1416071f5/vali_objects/scoring/scoring.py).
  SHA-256: `d0b771a992ce1731102c00d4200497842694239c1de0623f8f3e7c623dd8c685`.
- Original MIT license: [`upstream/LICENSE`](upstream/LICENSE).
- `scoring.py` loads the unchanged `Scoring` class without importing the rest of the old subnet.
  `RMSE_WEIGHT = 0.001` comes from the same commit's `vali_config.py`.

This is **not** the current Vanta SN8 incentive mechanism. The recorded SN8 Finney
metagraph (block 9833943) is real. The 30 miner predictions in
`synthetic_predictions.jsonl` are synthetic; three of them are failed responses.

## What the adapter does

1. Decodes each miner's JSON prediction array and reads the reference series from `metadata.actual`.
2. Calls upstream `score_response` (exponentially weighted RMSE).
3. Calls upstream `simple_scale_scores` and `weigh_miner_scores`, as the
   [upstream validator](https://github.com/taoshidev/time-series-prediction-subnet/blob/5660ff464526daaf2fe2d63e6d0a5ad1416071f5/neurons/validator.py#L391-L440)
   did for a single round. Equal errors get equal weights.
4. `score_guarded` adds local checks for duplicate predictions, stale or future blocks,
   oversized payloads and repeated miner responses before calling the same scoring code.

The example covers one round only. It omits upstream persistence and historical
weight updates. Use one query round per fixture for this example.

## Run

From the repository root:

```bash
pip install -e ".[examples]"
python -m examples.sn8_taoshi.build_fixture
bt-replay run --fixture fixtures/sn8_jsonl_predictions.json \
  --scoring examples.sn8_taoshi.scoring:score_upstream
bt-replay diff --fixture fixtures/sn8_jsonl_predictions.json \
  --baseline fixtures/sn8_taoshi_baseline.json \
  --candidate examples.sn8_taoshi.scoring:score_guarded
bt-replay fuzz --fixture fixtures/sn8_jsonl_predictions.json \
  --scoring examples.sn8_taoshi.scoring:score_guarded
python scripts/build_pages.py
```

An equivalent direct import command is:

```bash
bt-replay import-jsonl --log examples/sn8_taoshi/synthetic_predictions.jsonl \
  --base-fixture fixtures/sn8_finney_live.json \
  --map hotkey=miner.hotkey --map query_id=query.id \
  --map response_text=response.text --map latency_ms=response.latency_ms \
  --map status_code=response.status --map timestamp_block=block \
  --map metadata=context --source synthetic_deterministic \
  -o /tmp/sn8_imported.json
```

## Observed results

- On the unperturbed log, both adapters produce identical weights for 26 UIDs (L1 distance 0).
- The upstream adapter passes 4 / 6 generic bt-replay adversarial checks. It fails the
  duplicate-response and stale-response policies.
- The guarded adapter passes 6 / 6.
- These checks are bt-replay's example policies, not a claim that the upstream subnet
  violated its own specification. The adapter itself, rather than the upstream scoring
  function, discards failed HTTP responses and malformed JSON.
