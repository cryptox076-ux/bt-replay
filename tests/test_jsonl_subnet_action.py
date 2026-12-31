"""Tests for JSONL import, the Taoshidev SN8 adapter and the composite CI gate."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from bt_replay.adversarial import run_adversarial_suite
from bt_replay.cli import main
from bt_replay.jsonl_import import JsonlImportError, import_jsonl, parse_mapping
from bt_replay.runner import ReplayRunner
from bt_replay.schema import load_fixture

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "fixtures" / "sn8_finney_live.json"


@pytest.fixture(scope="module")
def base():
    return load_fixture(BASE)


def write_log(tmp_path, records):
    p = tmp_path / "log.jsonl"
    p.write_text("".join(
        (r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)) + "\n"
        for r in records
    ), encoding="utf-8")
    return p


def test_import_uid_hotkey_and_provenance(tmp_path, base):
    n0, n1 = base.metagraph.neurons[:2]
    text = "预测\u2028response"
    log = write_log(tmp_path, [
        {"uid": n0.uid, "query_id": "q1", "response_text": text, "metadata": {"actual": [1, 2]}},
        "",
        {"hotkey": n1.hotkey, "response_text": "", "status_code": 503},
    ])
    out = tmp_path / "out.json"
    assert main(["import-jsonl", "--log", str(log), "--base-fixture", str(BASE),
                 "--source", "captured_validator_log", "-o", str(out)]) == 0
    fx = load_fixture(out)
    assert fx.verify_checksum()
    assert fx.metagraph == base.metagraph
    assert len(fx.responses) == 2
    assert fx.responses[0].hotkey == n0.hotkey
    assert fx.responses[0].response_text == text
    assert fx.responses[0].payload_bytes == len(text.encode("utf-8"))
    assert fx.responses[0].timestamp_block == base.metagraph.block
    assert fx.responses[1].uid == n1.uid
    assert fx.responses[1].status_code == 503
    assert fx.provenance.responses_source == "captured_validator_log"
    assert fx.provenance.metagraph_source == base.provenance.metagraph_source
    assert hashlib.sha256(log.read_bytes()).hexdigest() in fx.provenance.notes
    again = import_jsonl(log, BASE, source="captured_validator_log")
    assert again.sha256 == fx.sha256
    assert import_jsonl(log, BASE).provenance.responses_source == "imported_jsonl"


@pytest.mark.parametrize("bad, message", [
    ("{not json", "Expecting"),
    ("[1, 2]", "must be a JSON object"),
    ('{"uid": 0, "uid": 1, "response_text": "x"}', "duplicate JSON key"),
    ({"uid": 99999, "response_text": "x"}, "not in the base metagraph"),
    ({"hotkey": "unknown", "response_text": "x"}, "not in the base metagraph"),
    ({"response_text": "x"}, "missing miner identity"),
    ({"uid": 0}, "missing required field"),
    ({"uid": True, "response_text": "x"}, "must be an integer"),
    ({"uid": 0, "response_text": 12}, "must be"),
    ({"uid": 0, "response_text": "x", "hotkey": "wrong"}, "does not match"),
    ({"uid": 0, "response_text": "x", "typo": 1}, "unknown field"),
    ({"uid": 0, "response_text": "x", "metadata": []}, "must be a JSON object"),
    ({"uid": 0, "response_text": "x", "quality_score": float("nan")}, "not finite"),
])
def test_invalid_line_fails_without_replacing_output(tmp_path, capsys, bad, message):
    log = write_log(tmp_path, [{"uid": 0, "query_id": "first", "response_text": "ok"}, bad])
    out = tmp_path / "out.json"
    out.write_text("previous", encoding="utf-8")
    assert main(["import-jsonl", "--log", str(log), "--base-fixture", str(BASE), "-o", str(out)]) == 2
    err = capsys.readouterr().err
    assert f"{log}:2:" in err
    assert message in err
    assert out.read_text(encoding="utf-8") == "previous"


def test_duplicates_empty_nonfinite_and_overwrites(tmp_path):
    row = {"uid": 0, "query_id": "q", "response_text": "x"}
    log = write_log(tmp_path, [row, row])
    with pytest.raises(JsonlImportError, match="duplicate response"):
        import_jsonl(log, BASE)

    empty = write_log(tmp_path, ["", "  "])
    with pytest.raises(JsonlImportError, match="no responses"):
        import_jsonl(empty, BASE)

    log = write_log(tmp_path, [{**row, "quality_score": float("inf")}])
    fx = import_jsonl(log, BASE, allow_nonfinite=True)
    assert fx.responses[0].quality_score == float("inf")

    before = log.read_bytes()
    assert main(["import-jsonl", "--log", str(log), "--base-fixture", str(BASE),
                 "--allow-nonfinite", "-o", str(log)]) == 2
    assert log.read_bytes() == before
    base_copy = tmp_path / "base.json"
    base_copy.write_bytes(BASE.read_bytes())
    assert main(["import-jsonl", "--log", str(log), "--base-fixture", str(base_copy),
                 "--allow-nonfinite", "-o", str(base_copy)]) == 2
    assert base_copy.read_bytes() == BASE.read_bytes()


def test_reject_tampered_base_and_bad_mapping(tmp_path):
    data = json.loads(BASE.read_text(encoding="utf-8"))
    data["metagraph"]["block"] += 1
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(data), encoding="utf-8")
    log = write_log(tmp_path, [{"uid": 0, "response_text": "x"}])
    with pytest.raises(ValueError, match="checksum"):
        import_jsonl(log, bad)
    for mapping in (["uid"], ["nope=x"], ["uid="], ["uid=a", "uid=b"], ["uid=a..b"]):
        with pytest.raises(JsonlImportError):
            parse_mapping(mapping)


def test_mapped_synthetic_example_is_reproducible():
    from examples.sn8_taoshi import build_fixture as b

    assert b.LOG.read_text(encoding="utf-8") == b.build_log()
    fx = import_jsonl(b.LOG, BASE, mapping=parse_mapping(b.MAP), source="synthetic_deterministic",
                      fixture_id="sn8_blk9833943_jsonl_predictions")
    saved = load_fixture(b.FIXTURE)
    assert fx.sha256 == saved.sha256
    assert len(fx.responses) == 30
    assert fx.provenance.responses_source == "synthetic_deterministic"


def test_sn8_vendored_code_and_scores():
    pytest.importorskip("numpy")
    from examples.sn8_taoshi.scoring import UPSTREAM_PATH, UPSTREAM_SHA256, score_guarded, score_upstream, upstream

    assert hashlib.sha256(UPSTREAM_PATH.read_bytes()).hexdigest() == UPSTREAM_SHA256
    license_text = (UPSTREAM_PATH.parent / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text
    # Independent hand-check: a constant error of 2 gives weighted RMSE 2.
    s = upstream()
    assert s.score_response([3.0, 4.0, 5.0], [1.0, 2.0, 3.0]) == pytest.approx(2.0)
    assert s.score_response([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) == pytest.approx(0.0)

    fx = load_fixture(ROOT / "fixtures" / "sn8_jsonl_predictions.json")
    runner = ReplayRunner()
    a = runner.run(fx, score_upstream)
    b = runner.run(fx, score_guarded)
    assert a.ok and b.ok
    assert a.output_sha256 == b.output_sha256  # clean log: guards change nothing
    assert sum(a.normalized_weights.values()) == pytest.approx(1.0)
    for r in fx.responses:
        if r.status_code != 200:
            assert r.uid not in a.normalized_weights

    # Use exponential scaling independently: lower error must receive more weight.
    errors = {r.uid: float(s.score_response(json.loads(r.response_text), r.metadata["actual"]))
              for r in fx.responses if r.status_code == 200}
    best = min(errors, key=errors.get)
    worst = max(errors, key=errors.get)
    assert a.normalized_weights[best] == max(a.normalized_weights.values())
    assert worst not in a.normalized_weights

    raw = run_adversarial_suite(fx, score_upstream)
    guarded = run_adversarial_suite(fx, score_guarded)
    assert {o.name for o in raw.outcomes if not o.passed} == {"duplicate_responses", "stale_responses"}
    assert guarded.passed_count == guarded.total_count == 6


def test_sn8_edge_cases():
    pytest.importorskip("numpy")
    from examples.sn8_taoshi.scoring import score_guarded, score_upstream

    fx = load_fixture(ROOT / "fixtures" / "sn8_jsonl_predictions.json")
    good = [r for r in fx.responses if r.status_code == 200]
    perfect = [replace(r, response_text=json.dumps(r.metadata["actual"])) for r in good[:1]]
    assert score_upstream(fx.metagraph, perfect) == {good[0].uid: 1.0}
    invalid = [
        replace(good[0], response_text="[1]"),
        replace(good[1], response_text="[NaN, 1]"),
        replace(good[2], response_text='{"oops": 1}'),
        replace(good[3], metadata={}),
    ]
    assert score_upstream(fx.metagraph, invalid + good[4:8]) == score_upstream(fx.metagraph, good[4:8])
    copied = replace(good[1], response_text=json.dumps(json.loads(good[0].response_text)))
    assert copied.response_text != good[0].response_text
    result = score_guarded(fx.metagraph, [good[0], copied] + good[2:6])
    assert good[0].uid not in result and good[1].uid not in result
    assert score_upstream(fx.metagraph, []) == {}


@pytest.mark.skipif(sys.platform == "win32", reason="composite gate script uses bash")
@pytest.mark.parametrize("case, expected", [
    ("pass", 0),
    ("drift", 1),
    ("fuzz", 1),
    ("tampered", 1),
    ("saved", 0),
])
def test_action_gate(tmp_path, case, expected):
    out = tmp_path / "artifacts with spaces"
    env = dict(os.environ)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT)])
    fixture = ROOT / "fixtures" / "sn1_finney_live.json"
    baseline = "examples.subnet_validator.scoring_v2:score_miners"
    candidate = baseline
    if case == "drift":
        baseline = "examples.subnet_validator.scoring_v1:score_miners"
    elif case == "fuzz":
        baseline = candidate = "examples.subnet_validator.scoring_v1:score_miners"
    elif case == "tampered":
        data = json.loads(fixture.read_text(encoding="utf-8"))
        data["seed"] = 123456
        fixture = tmp_path / "tampered.json"
        fixture.write_text(json.dumps(data), encoding="utf-8")
    elif case == "saved":
        baseline = str(ROOT / "fixtures" / "sn1_v1_baseline.json")

    github_output = tmp_path / "github_output"
    summary = tmp_path / "summary"
    env.update({
        "BT_FIXTURE": str(fixture),
        "BT_BASELINE": baseline,
        "BT_CANDIDATE": candidate,
        "BT_MAX_L1": "0.22" if case == "saved" else "0.05",
        "BT_MAX_UID_DELTA": "0.06" if case == "saved" else "0.02",
        "BT_MIN_SPEARMAN": "0.95",
        "BT_MAX_TOP_K_CHURN": "0.10",
        "BT_TOP_K": "10",
        "BT_FUZZ": "true",
        "BT_REPORT": "false" if case == "saved" else "true",
        "BT_OUTPUT_DIR": str(out),
        "GITHUB_OUTPUT": str(github_output),
        "GITHUB_STEP_SUMMARY": str(summary),
    })
    proc = subprocess.run(["bash", str(ROOT / "scripts" / "action_gate.sh")], cwd=ROOT, env=env,
                          text=True, capture_output=True)
    assert proc.returncode == expected, proc.stdout + proc.stderr
    assert f"result={'pass' if expected == 0 else 'fail'}" in github_output.read_text()
    assert "bt-replay" in summary.read_text()
    if case == "tampered":
        assert not (out / "diff.json").exists()
    else:
        assert (out / "diff.json").exists()
    if case in ("pass", "drift", "fuzz"):
        assert (out / "report.html").exists()
