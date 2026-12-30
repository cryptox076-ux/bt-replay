"""Read-only recorder for live public Bittensor metagraphs (no wallet, no TAO, no keys)."""

from __future__ import annotations

import hashlib
import random
from datetime import datetime, timezone
from typing import Any

from bt_replay.schema import (
    SCHEMA_VERSION,
    MetagraphSnapshot,
    MinerResponse,
    NeuronRecord,
    Provenance,
    ReplayFixture,
)


def _balance_to_float(val: Any) -> float:
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    if hasattr(val, "rao"):
        return float(val.rao) / 1e9
    if hasattr(val, "tao"):
        return float(val.tao)
    cleaned = "".join(ch for ch in str(val) if ch in "0123456789.-eE")
    return float(cleaned) if cleaned else 0.0


def snapshot_from_bittensor_metagraph(mg: Any) -> MetagraphSnapshot:
    """Convert a live bittensor>=11 Metagraph object into an immutable MetagraphSnapshot."""
    neurons: list[NeuronRecord] = []
    for n in mg.neurons:
        axon = getattr(n, "axon", None)
        axon_ip = getattr(axon, "ip", None) if axon is not None else None
        axon_port = getattr(axon, "port", None) if axon is not None else None
        neurons.append(
            NeuronRecord(
                uid=int(n.uid),
                hotkey=str(n.hotkey),
                coldkey=str(n.coldkey),
                active=bool(n.active),
                validator_permit=bool(n.validator_permit),
                last_update=int(n.last_update),
                block_at_registration=int(getattr(n, "block_at_registration", 0)),
                rank=float(getattr(n, "rank", 0.0)),
                trust=float(getattr(n, "trust", 0.0)),
                consensus=float(getattr(n, "consensus", 0.0)),
                incentive=float(getattr(n, "incentive", 0.0)),
                dividends=float(getattr(n, "dividends", 0.0)),
                pruning_score=float(getattr(n, "pruning_score", 0.0)),
                emission=_balance_to_float(getattr(n, "emission", 0.0)),
                alpha_stake=_balance_to_float(getattr(n, "alpha_stake", 0.0)),
                tao_stake=_balance_to_float(getattr(n, "tao_stake", 0.0)),
                total_stake=_balance_to_float(getattr(n, "total_stake", 0.0)),
                axon_ip=str(axon_ip) if axon_ip is not None else None,
                axon_port=int(axon_port) if axon_port is not None else None,
            )
        )
    return MetagraphSnapshot(
        netuid=int(mg.netuid),
        mechid=int(getattr(mg, "mechid", 0)),
        subnet_name=str(getattr(mg, "name", f"SN{mg.netuid}")),
        symbol=str(getattr(mg, "symbol", "")),
        block=int(mg.block),
        tempo=int(getattr(mg, "tempo", 99)),
        last_step=int(getattr(mg, "last_step", 0)),
        num_uids=int(getattr(mg, "num_uids", len(neurons))),
        max_uids=int(getattr(mg, "max_uids", 256)),
        neurons=tuple(neurons),
    )


def synthesize_deterministic_responses(
    metagraph: MetagraphSnapshot,
    *,
    seed: int = 42,
    query_id: str | None = None,
    max_responders: int = 64,
) -> tuple[MinerResponse, ...]:
    """Generate deterministic synthetic miner responses grounded in real metagraph UIDs.

    Because off-chain miner query-response payloads are not stored on-chain, this helper
    creates reproducible synthetic responses anchored to real recorded UIDs, hotkeys,
    incentives, and block height. Provenance is explicitly tagged 'synthetic_deterministic'.
    """
    rng = random.Random(seed)
    qid = query_id or f"sn{metagraph.netuid}-blk{metagraph.block}-q001"

    # Prefer active non-validator miners first, then fall back to highest-incentive / active UIDs
    candidates = [n for n in metagraph.neurons if n.active and not n.validator_permit]
    if len(candidates) < 16:
        extras = [n for n in metagraph.neurons if n not in candidates and (n.active or n.incentive > 0)]
        candidates.extend(extras)
    if len(candidates) < 16:
        extras = [n for n in metagraph.neurons if n not in candidates]
        candidates.extend(extras)

    # Sort deterministically by (incentive desc, uid asc) and cap at max_responders
    candidates.sort(key=lambda n: (-n.incentive, n.uid))
    selected = candidates[:max_responders]

    responses: list[MinerResponse] = []
    for idx, neuron in enumerate(selected):
        # Correlate synthetic quality gently with on-chain incentive + deterministic noise
        base_quality = min(0.98, max(0.10, 0.35 + neuron.incentive * 22.0 + rng.uniform(-0.18, 0.25)))
        latency = round(max(45.0, rng.gauss(260.0 + idx * 4.5, 55.0)), 2)
        digest = hashlib.sha256(f"{qid}:{neuron.uid}:{neuron.hotkey}:{seed}".encode()).hexdigest()[:16]
        text = (
            f"miner_uid={neuron.uid} subnet={metagraph.netuid} block={metagraph.block} "
            f"answer_hash={digest} confidence={base_quality:.4f}"
        )
        lag = rng.choice([0, 0, 0, 1, 2, 3])
        responses.append(
            MinerResponse(
                uid=neuron.uid,
                hotkey=neuron.hotkey,
                query_id=qid,
                response_text=text,
                latency_ms=latency,
                timestamp_block=max(0, metagraph.block - lag),
                quality_score=round(base_quality, 6),
                payload_bytes=len(text.encode("utf-8")),
                status_code=200,
                metadata={"synthetic": True, "onchain_incentive": neuron.incentive},
            )
        )
    return tuple(responses)


def record_live_fixture(
    netuid: int,
    *,
    network: str = "finney",
    seed: int = 42,
    max_responders: int = 64,
    fixture_id: str | None = None,
) -> ReplayFixture:
    """Record a real public metagraph snapshot from Bittensor (read-only, no wallet or TAO)."""
    try:
        import bittensor as bt  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "bittensor>=11 is required for live recording. Install with: pip install 'bt-replay[bittensor]'"
        ) from exc

    sub = bt.Subtensor(network=network)
    try:
        mg = sub.subnets.metagraph(netuid)
        snapshot = snapshot_from_bittensor_metagraph(mg)
        endpoint = str(getattr(sub, "endpoint", network))
    finally:
        if hasattr(sub, "close"):
            sub.close()

    responses = synthesize_deterministic_responses(snapshot, seed=seed, max_responders=max_responders)
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    source_tag = f"real_{network}_mainnet" if network == "finney" else f"real_{network}"
    fid = fixture_id or f"sn{netuid}_{network}_blk{snapshot.block}"

    fixture = ReplayFixture(
        schema_version=SCHEMA_VERSION,
        fixture_id=fid,
        seed=seed,
        provenance=Provenance(
            metagraph_source=source_tag,
            responses_source="synthetic_deterministic",
            network=network,
            endpoint=endpoint,
            recorded_at_utc=now_utc,
            bittensor_sdk_version=str(getattr(bt, "__version__", "unknown")),
            notes=(
                "Metagraph neurons, hotkeys, stakes, incentives, and block metadata were recorded "
                "read-only from the live public Bittensor chain (no wallet, no TAO). Miner query-response "
                "payloads are deterministically synthesized for offline scoring regression tests."
            ),
        ),
        metagraph=snapshot,
        responses=responses,
    )
    return fixture.with_checksum()
