"""Import validator query logs (UTF-8 JSON Lines) as checksummed replay fixtures."""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping

from bt_replay.schema import MinerResponse, ReplayFixture, load_fixture, save_fixture

FIELDS = (
    "uid", "hotkey", "query_id", "response_text", "latency_ms",
    "timestamp_block", "quality_score", "payload_bytes", "status_code", "metadata",
)
SOURCES = ("captured_validator_log", "synthetic_deterministic", "imported_jsonl")
_MISSING = object()


class JsonlImportError(ValueError):
    """The log, field mapping, or output path is invalid."""


def parse_mapping(items: list[str] | None) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for item in items or []:
        if "=" not in item:
            raise JsonlImportError(f"Invalid mapping {item!r}; expected FIELD=log.path")
        field, path = (part.strip() for part in item.split("=", 1))
        if field not in FIELDS:
            raise JsonlImportError(f"Unknown mapping field {field!r}; choose from {', '.join(FIELDS)}")
        if not path or any(not p for p in path.split(".")):
            raise JsonlImportError(f"Invalid log path in mapping {item!r}")
        if field in mapping:
            raise JsonlImportError(f"Field {field!r} is mapped more than once")
        mapping[field] = path
    return mapping


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate JSON key {k!r}")
        out[k] = v
    return out


def _get(obj: dict[str, Any], field: str, mapping: Mapping[str, str], default: Any = _MISSING) -> Any:
    if field not in mapping:
        value = obj.get(field, _MISSING)
    else:
        value = obj
        for part in mapping[field].split("."):
            if isinstance(value, dict) and part in value:
                value = value[part]
            else:
                value = _MISSING
                break
    if value is _MISSING:
        if default is _MISSING:
            raise ValueError(f"missing required field {field!r}")
        return default
    if value is None:
        raise ValueError(f"field {field!r} must not be null")
    return value


def _int(value: Any, field: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{field!r} must be an integer >= {minimum}, got {value!r}")
    return value


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field!r} must be a number, got {value!r}")
    try:
        return float(value)
    except OverflowError as exc:
        raise ValueError(f"{field!r} is too large") from exc


def _str(value: Any, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value):
        raise ValueError(f"{field!r} must be {'a' if allow_empty else 'a non-empty'} string")
    return value


def import_jsonl(
    log_path: str | Path,
    base_fixture_path: str | Path,
    *,
    mapping: Mapping[str, str] | None = None,
    source: str = "imported_jsonl",
    allow_nonfinite: bool = False,
    fixture_id: str | None = None,
) -> ReplayFixture:
    """Replace the base fixture's responses with log entries, keeping its metagraph.

    The input is never partially imported: any invalid line raises an error with
    its physical line number. Blank lines are ignored.
    """
    mapping = dict(mapping or {})
    for field in mapping:
        if field not in FIELDS:
            raise JsonlImportError(f"Unknown mapping field {field!r}")
    if source not in SOURCES:
        raise JsonlImportError(f"Unknown source {source!r}; choose from {', '.join(SOURCES)}")

    base = load_fixture(base_fixture_path, verify=True)
    path = Path(log_path)
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise JsonlImportError(f"{path}: log is not valid UTF-8: {exc}") from exc

    by_uid = {n.uid: n for n in base.metagraph.neurons}
    by_hotkey = {n.hotkey: n for n in base.metagraph.neurons}
    responses: list[MinerResponse] = []
    seen: set[tuple[int, str]] = set()

    # Split only on JSONL newlines; str.splitlines() also splits Unicode separators inside strings.
    for lineno, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line, object_pairs_hook=_unique_object)
            if not isinstance(obj, dict):
                raise ValueError("each line must be a JSON object")

            if not mapping:
                unknown = sorted(set(obj) - set(FIELDS))
                if unknown:
                    raise ValueError(
                        f"unknown field(s) {', '.join(unknown)}; put extra data in 'metadata' or use --map"
                    )

            uid = _get(obj, "uid", mapping, default=None) if ("uid" in mapping or "uid" in obj) else None
            hotkey = _get(obj, "hotkey", mapping, default=None) if (
                "hotkey" in mapping or "hotkey" in obj
            ) else None
            if uid is None and hotkey is None:
                raise ValueError("missing miner identity: provide 'uid' or 'hotkey'")

            if uid is not None:
                uid = _int(uid, "uid")
                neuron = by_uid.get(uid)
                if neuron is None:
                    raise ValueError(f"UID {uid} is not in the base metagraph")
            else:
                hotkey = _str(hotkey, "hotkey")
                neuron = by_hotkey.get(hotkey)
                if neuron is None:
                    raise ValueError(f"hotkey {hotkey!r} is not in the base metagraph")
            if hotkey is not None:
                hotkey = _str(hotkey, "hotkey")
                if hotkey != neuron.hotkey:
                    raise ValueError(f"hotkey does not match UID {neuron.uid} in the base metagraph")

            query_id = _str(_get(obj, "query_id", mapping, default=f"jsonl-line-{lineno}"), "query_id")
            key = (neuron.uid, query_id)
            if key in seen:
                raise ValueError(f"duplicate response for UID {neuron.uid}, query_id {query_id!r}")
            seen.add(key)

            response_text = _str(_get(obj, "response_text", mapping), "response_text", allow_empty=True)
            latency = _number(_get(obj, "latency_ms", mapping, default=0.0), "latency_ms")
            quality = _number(_get(obj, "quality_score", mapping, default=0.0), "quality_score")
            for name, value in (("latency_ms", latency), ("quality_score", quality)):
                if not allow_nonfinite and not math.isfinite(value):
                    raise ValueError(f"{name!r} is not finite; use --allow-nonfinite to keep it for fault testing")
            block = _int(_get(obj, "timestamp_block", mapping, default=base.metagraph.block), "timestamp_block")
            payload = _int(
                _get(obj, "payload_bytes", mapping, default=len(response_text.encode("utf-8"))),
                "payload_bytes",
            )
            status = _int(_get(obj, "status_code", mapping, default=200), "status_code", minimum=100)
            if status > 599:
                raise ValueError("'status_code' must be <= 599")
            metadata = _get(obj, "metadata", mapping, default={})
            if not isinstance(metadata, dict):
                raise ValueError("'metadata' must be a JSON object")

            responses.append(MinerResponse(
                uid=neuron.uid,
                hotkey=neuron.hotkey,
                query_id=query_id,
                response_text=response_text,
                latency_ms=latency,
                timestamp_block=block,
                quality_score=quality,
                payload_bytes=payload,
                status_code=status,
                metadata=metadata,
            ))
        except (ValueError, TypeError, RecursionError) as exc:
            raise JsonlImportError(f"{path}:{lineno}: {exc}") from exc

    if not responses:
        raise JsonlImportError(f"{path}: log contains no responses")

    digest = hashlib.sha256(raw).hexdigest()
    note = (
        f"Miner responses imported from JSONL ({len(responses)} records, log SHA-256 {digest}); "
        f"source declared by importer: {source}. Metagraph and its recording time are retained "
        f"from fixture {base.fixture_id} (SHA-256 {base.sha256})."
    )
    provenance = replace(base.provenance, responses_source=source, notes=note)
    return replace(
        base,
        fixture_id=fixture_id or f"{base.fixture_id}__jsonl_{digest[:12]}",
        provenance=provenance,
        responses=tuple(responses),
        sha256="",
    ).with_checksum()


def write_imported_fixture(
    fixture: ReplayFixture,
    output: str | Path,
    *,
    protected: tuple[str | Path, ...] = (),
) -> Path:
    """Atomically write an imported fixture without replacing any input file."""
    dest = Path(output)
    for src in protected:
        p = Path(src)
        if dest.resolve() == p.resolve() or (dest.exists() and p.exists() and os.path.samefile(dest, p)):
            raise JsonlImportError(f"output path {dest} would overwrite input file {p}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".bt-replay-", suffix=".tmp", dir=str(dest.parent))
    os.close(fd)
    try:
        save_fixture(fixture, tmp)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return dest
