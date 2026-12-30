"""Tests for Bittensor v11 SDK bridge (auto-skips gracefully when bittensor is not installed)."""

from __future__ import annotations

import pytest

from bt_replay import load_fixture

bt = pytest.importorskip("bittensor")


def test_bittensor_v11_has_no_mock_subtensor() -> None:
    assert not hasattr(bt, "MockSubtensor")
    assert not hasattr(getattr(bt, "mock", None), "MockSubtensor")


def test_snapshot_roundtrips_to_bittensor_v11_metagraph() -> None:
    fx = load_fixture("fixtures/sn1_finney_live.json")
    bt_mg = fx.metagraph.to_bittensor_metagraph()
    assert isinstance(bt_mg, bt.Metagraph)
    assert bt_mg.netuid == fx.metagraph.netuid
    assert bt_mg.block == fx.metagraph.block
    assert len(bt_mg.neurons) == fx.metagraph.num_uids
    assert bt_mg.neurons[0].hotkey == fx.metagraph.neurons[0].hotkey
