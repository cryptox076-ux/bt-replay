import json
from pathlib import Path
import shutil
import subprocess

import pytest

from bt_replay.cli import main
from scripts import build_demo_video as demo

ROOT = Path(__file__).resolve().parents[1]


def test_verify_reports_tampering_without_traceback(tmp_path, capsys):
    data = json.loads((ROOT / demo.F1).read_text())
    data["fixture_id"] += "_tampered"
    path = tmp_path / "tampered.json"
    path.write_text(json.dumps(data))
    assert main(["verify", str(path)]) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("ERROR:")
    assert "checksum mismatch" in captured.err
    assert "Traceback" not in captured.err


@pytest.mark.parametrize("kind", ["missing", "invalid_json"])
def test_verify_reports_unreadable_fixture(tmp_path, capsys, kind):
    path = tmp_path / "fixture.json"
    if kind == "invalid_json":
        path.write_text("{")
    assert main(["verify", str(path)]) == 1
    assert capsys.readouterr().err.startswith("ERROR:")


def test_verify_keeps_valid_fixture_success(capsys):
    assert main(["verify", str(ROOT / demo.F1)]) == 0
    assert capsys.readouterr().out.startswith("OK:")


def test_offline_demo_collects_expected_results(tmp_path):
    original = (ROOT / demo.F1).read_bytes()
    scenes = demo.collect(tmp_path, screenshots=False)
    commands = [r for s in scenes for r in s["results"]]
    assert all(r["command"][1] != "record" for r in commands)
    assert [r["exit_code"] for r in commands] == [r["expected_exit"] for r in commands]
    fuzz = [r for r in commands if r["command"][1] == "fuzz"]
    assert "1/6 passed" in fuzz[0]["output"]
    assert "6/6 passed" in fuzz[1]["output"]
    assert (tmp_path / "report.html").exists()
    assert (ROOT / demo.F1).read_bytes() == original
    assert 120 <= sum(s["duration"] for s in scenes) <= 180
    assert str(tmp_path) not in json.dumps(scenes)
    assert str(ROOT) not in json.dumps(scenes)
    assert demo.timestamp(0) == "00:00:00,000"
    assert demo.timestamp(145) == "00:02:25,000"


def test_demo_aborts_on_unexpected_exit(tmp_path):
    with pytest.raises(RuntimeError, match="expected 1"):
        demo.run_cli(["verify", demo.F1], tmp_path, expected=1)


def test_render_and_missing_ffmpeg(tmp_path, monkeypatch):
    pytest.importorskip("PIL")
    scene = dict(title="Test", caption="A caption", duration=8, extra="Example", image=None, results=[])
    assert demo.render(scene, 0, 1).size == (1280, 720)
    monkeypatch.setattr(demo.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="ffmpeg"):
        demo.generate(tmp_path / "demo.mp4")


def test_published_demo_transcript_and_subtitles():
    folder = ROOT / "docs" / "demo"
    video = folder / "bt-replay-demo.mp4"
    assert video.is_file() and video.stat().st_size > 0
    data = json.loads((folder / "bt-replay-demo.json").read_text())
    assert data["live_recording"] is True
    assert data["audio"] is False
    assert 120 <= data["duration_seconds"] <= 180
    end = 0
    for scene in data["scenes"]:
        assert scene["start_seconds"] == end
        end += scene["duration_seconds"]
        assert all(c["exit_code"] == c["expected_exit"] for c in scene["commands"])
    assert end == data["duration_seconds"]
    assert demo.timestamp(end) in (folder / "bt-replay-demo.srt").read_text()
    if shutil.which("ffprobe"):
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(video)],
            check=True, capture_output=True, text=True,
        )
        assert abs(float(result.stdout) - end) < 0.5
