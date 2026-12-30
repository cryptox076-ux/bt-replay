"""Versioned fixture schema, SHA-256 provenance verification, and Bittensor v11 SDK bridge."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0"


@dataclass(frozen=True)
class Provenance:
    """Explicitly documents what parts of a fixture are real chain data vs synthetic."""

    metagraph_source: str  # e.g. "real_finney_mainnet" | "real_testnet" | "synthetic"
    responses_source: str  # e.g. "synthetic_deterministic" | "captured_validator_log" | "adversarial_perturbed"
    network: str  # e.g. "finney", "test", "offline"
    endpoint: str
    recorded_at_utc: str
    bittensor_sdk_version: str
    notes: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Provenance":
        return cls(
            metagraph_source=str(data["metagraph_source"]),
            responses_source=str(data["responses_source"]),
            network=str(data["network"]),
            endpoint=str(data.get("endpoint", "")),
            recorded_at_utc=str(data["recorded_at_utc"]),
            bittensor_sdk_version=str(data.get("bittensor_sdk_version", "unknown")),
            notes=str(data.get("notes", "")),
        )


@dataclass(frozen=True)
class NeuronRecord:
    """Read-only public state of a single neuron UID in a Bittensor metagraph."""

    uid: int
    hotkey: str
    coldkey: str
    active: bool
    validator_permit: bool
    last_update: int
    block_at_registration: int
    rank: float
    trust: float
    consensus: float
    incentive: float
    dividends: float
    pruning_score: float
    emission: float
    alpha_stake: float
    tao_stake: float
    total_stake: float
    axon_ip: str | None = None
    axon_port: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NeuronRecord":
        return cls(
            uid=int(data["uid"]),
            hotkey=str(data["hotkey"]),
            coldkey=str(data["coldkey"]),
            active=bool(data["active"]),
            validator_permit=bool(data["validator_permit"]),
            last_update=int(data["last_update"]),
            block_at_registration=int(data.get("block_at_registration", 0)),
            rank=float(data.get("rank", 0.0)),
            trust=float(data.get("trust", 0.0)),
            consensus=float(data.get("consensus", 0.0)),
            incentive=float(data.get("incentive", 0.0)),
            dividends=float(data.get("dividends", 0.0)),
            pruning_score=float(data.get("pruning_score", 0.0)),
            emission=float(data.get("emission", 0.0)),
            alpha_stake=float(data.get("alpha_stake", 0.0)),
            tao_stake=float(data.get("tao_stake", 0.0)),
            total_stake=float(data.get("total_stake", 0.0)),
            axon_ip=data.get("axon_ip"),
            axon_port=int(data["axon_port"]) if data.get("axon_port") is not None else None,
        )


@dataclass(frozen=True)
class MetagraphSnapshot:
    """Immutable, versioned snapshot of a Bittensor subnet metagraph at a specific block."""

    netuid: int
    mechid: int
    subnet_name: str
    symbol: str
    block: int
    tempo: int
    last_step: int
    num_uids: int
    max_uids: int
    neurons: tuple[NeuronRecord, ...]

    @property
    def uids(self) -> list[int]:
        return [n.uid for n in self.neurons]

    @property
    def hotkeys(self) -> list[str]:
        return [n.hotkey for n in self.neurons]

    def by_uid(self, uid: int) -> NeuronRecord | None:
        for n in self.neurons:
            if n.uid == uid:
                return n
        return None

    def active_miners(self) -> list[NeuronRecord]:
        return [n for n in self.neurons if n.active and not n.validator_permit]

    def validators(self) -> list[NeuronRecord]:
        return [n for n in self.neurons if n.validator_permit]

    def to_bittensor_metagraph(self) -> Any:
        """Convert to a real bittensor>=11 Metagraph object when bittensor SDK is installed."""
        import bittensor as bt  # type: ignore[import-untyped]

        bt_neurons = []
        from dataclasses import fields as dc_fields

        field_names = {f.name for f in dc_fields(bt.MetagraphNeuron)}
        for n in self.neurons:
            kwargs: dict[str, Any] = {
                "uid": n.uid,
                "hotkey": n.hotkey,
                "coldkey": n.coldkey,
                "active": n.active,
                "validator_permit": n.validator_permit,
                "last_update": n.last_update,
                "block_at_registration": n.block_at_registration,
                "rank": n.rank,
                "trust": n.trust,
                "consensus": n.consensus,
                "incentive": n.incentive,
                "dividends": n.dividends,
                "pruning_score": n.pruning_score,
                "emission": bt.Balance.from_tao(n.emission),
                "alpha_stake": bt.Balance.from_tao(n.alpha_stake),
                "tao_stake": bt.Balance.from_tao(n.tao_stake),
                "total_stake": bt.Balance.from_tao(n.total_stake),
                "axon": None,
                "identity": None,
                "commitment": None,
            }
            for f in dc_fields(bt.MetagraphNeuron):
                if f.name not in kwargs:
                    if "collateral" in f.name and ("from" in f.name or "to" in f.name or "by" in f.name):
                        kwargs[f.name] = {}
                    elif "collateral" in f.name:
                        kwargs[f.name] = bt.Balance.from_tao(0.0)
                    else:
                        kwargs[f.name] = None
            bt_neurons.append(bt.MetagraphNeuron(**{k: v for k, v in kwargs.items() if k in field_names}))
        return bt.Metagraph(
            netuid=self.netuid,
            mechid=self.mechid,
            name=self.subnet_name,
            symbol=self.symbol,
            block=self.block,
            tempo=self.tempo,
            last_step=self.last_step,
            blocks_since_last_step=max(0, self.block - self.last_step),
            owner_hotkey="",
            owner_coldkey="",
            network_registered_at=0,
            num_uids=self.num_uids,
            max_uids=self.max_uids,
            price=None,
            moving_price=None,
            identity=None,
            neurons=bt_neurons,
            commitments={},
            unregistered_commitments={},
            raw={},
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MetagraphSnapshot":
        neurons = tuple(NeuronRecord.from_dict(n) for n in data["neurons"])
        return cls(
            netuid=int(data["netuid"]),
            mechid=int(data.get("mechid", 0)),
            subnet_name=str(data.get("subnet_name", "")),
            symbol=str(data.get("symbol", "")),
            block=int(data["block"]),
            tempo=int(data.get("tempo", 99)),
            last_step=int(data.get("last_step", 0)),
            num_uids=int(data.get("num_uids", len(neurons))),
            max_uids=int(data.get("max_uids", 256)),
            neurons=neurons,
        )


@dataclass(frozen=True)
class MinerResponse:
    """A miner query-response observation fed to a validator scoring function."""

    uid: int
    hotkey: str
    query_id: str
    response_text: str
    latency_ms: float
    timestamp_block: int
    quality_score: float
    payload_bytes: int
    status_code: int = 200
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MinerResponse":
        return cls(
            uid=int(data["uid"]),
            hotkey=str(data["hotkey"]),
            query_id=str(data["query_id"]),
            response_text=str(data.get("response_text", "")),
            latency_ms=float(data.get("latency_ms", 0.0)),
            timestamp_block=int(data.get("timestamp_block", 0)),
            quality_score=float(data.get("quality_score", 0.0)),
            payload_bytes=int(data.get("payload_bytes", len(str(data.get("response_text", "")).encode("utf-8")))),
            status_code=int(data.get("status_code", 200)),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass(frozen=True)
class ReplayFixture:
    """Top-level versioned JSON fixture combining a metagraph snapshot and miner responses."""

    schema_version: str
    fixture_id: str
    seed: int
    provenance: Provenance
    metagraph: MetagraphSnapshot
    responses: tuple[MinerResponse, ...]
    sha256: str = ""

    def payload_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "fixture_id": self.fixture_id,
            "seed": self.seed,
            "provenance": asdict(self.provenance),
            "metagraph": {
                **{k: v for k, v in asdict(self.metagraph).items() if k != "neurons"},
                "neurons": [asdict(n) for n in self.metagraph.neurons],
            },
            "responses": [asdict(r) for r in self.responses],
        }

    def compute_sha256(self) -> str:
        canonical = json.dumps(self.payload_dict(), sort_keys=True, separators=(",", ":"), allow_nan=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def with_checksum(self) -> "ReplayFixture":
        return ReplayFixture(
            schema_version=self.schema_version,
            fixture_id=self.fixture_id,
            seed=self.seed,
            provenance=self.provenance,
            metagraph=self.metagraph,
            responses=self.responses,
            sha256=self.compute_sha256(),
        )

    def verify_checksum(self) -> bool:
        if not self.sha256:
            return False
        return self.sha256 == self.compute_sha256()

    def to_dict(self) -> dict[str, Any]:
        out = self.payload_dict()
        out["sha256"] = self.sha256 or self.compute_sha256()
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReplayFixture":
        version = str(data.get("schema_version", ""))
        if version != SCHEMA_VERSION:
            raise ValueError(f"Unsupported fixture schema_version={version!r}; expected {SCHEMA_VERSION!r}")
        return cls(
            schema_version=version,
            fixture_id=str(data["fixture_id"]),
            seed=int(data.get("seed", 42)),
            provenance=Provenance.from_dict(data["provenance"]),
            metagraph=MetagraphSnapshot.from_dict(data["metagraph"]),
            responses=tuple(MinerResponse.from_dict(r) for r in data.get("responses", [])),
            sha256=str(data.get("sha256", "")),
        )


def save_fixture(fixture: ReplayFixture, path: str | Path) -> Path:
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    sealed = fixture.with_checksum()
    dest.write_text(json.dumps(sealed.to_dict(), indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return dest


def load_fixture(path: str | Path, *, verify: bool = True) -> ReplayFixture:
    src = Path(path)
    data = json.loads(src.read_text(encoding="utf-8"))
    fixture = ReplayFixture.from_dict(data)
    if verify and not fixture.verify_checksum():
        raise ValueError(
            f"Fixture checksum mismatch in {src}: stored={fixture.sha256!r}, computed={fixture.compute_sha256()!r}"
        )
    return fixture
