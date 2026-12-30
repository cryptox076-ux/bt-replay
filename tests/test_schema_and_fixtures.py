"""Tests for versioned fixture schema, SHA-256 verification, and recorded Finney fixtures."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bt_replay import SCHEMA_VERSION, load_fixture, save_fixture


@pytest.mark.parametrize("fixture_path", ["fixtures/sn1_finney_live.json", "fixtures/sn8_finney_live.json"])
def test_recorded_finney_fixtures_verify_cleanly(fixture_path: str) -> None:
    fx = load_fixture(fixture_path, verify=True)
    assert fx.schema_version == SCHEMA_VERSION
    assert fx.provenance.metagraph_source == "real_finney_mainnet"
    assert fx.provenance.responses_source == "synthetic_deterministic"
    assert fx.metagraph.block > 9_000_000
    assert fx.metagraph.num_uids == 256
    assert len(fx.metagraph.neurons) == 256
    assert len(fx.responses) >= 16
    assert fx.verify_checksum()


def test_tampered_fixture_fails_checksum(tmp_path: Path) -> None:
    fx = load_fixture("fixtures/sn1_finney_live.json")
    out = tmp_path / "tampered.json"
    save_fixture(fx, out)

    raw = json.loads(out.read_text(encoding="utf-8"))
    raw["responses"][0]["quality_score"] = 0.123456
    out.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(ValueError, match="checksum mismatch"):
        load_fixture(out, verify=True)


def test_unsupported_schema_version_rejected(tmp_path: Path) -> None:
    fx = load_fixture("fixtures/sn1_finney_live.json")
    raw = fx.to_dict()
    raw["schema_version"] = "99.0"
    out = tmp_path / "bad_version.json"
    out.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(ValueError, match="Unsupported fixture schema_version"):
        load_fixture(out, verify=False)
