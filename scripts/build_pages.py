"""Regenerate both GitHub Pages reports and link them together."""

from pathlib import Path

from bt_replay.cli import main as cli

ROOT = Path(__file__).resolve().parents[1]


def run(args):
    rc = cli(args)
    if rc:
        raise SystemExit(rc)


def add(path: Path, marker: str, content: str) -> None:
    text = path.read_text(encoding="utf-8")
    if marker not in text:
        raise RuntimeError(f"marker {marker!r} not found in {path}")
    path.write_text(text.replace(marker, content + marker, 1), encoding="utf-8")


def main():
    import os
    os.chdir(ROOT)
    main_page = ROOT / "docs" / "index.html"
    sn8_page = ROOT / "docs" / "sn8.html"
    run([
        "report", "--fixture", "fixtures/sn1_finney_live.json",
        "--extra-fixture", "fixtures/sn8_finney_live.json",
        "--extra-fixture", "fixtures/sn8_jsonl_predictions.json",
        "--baseline", "examples.subnet_validator.scoring_v1:score_miners",
        "--candidate", "examples.subnet_validator.scoring_v2:score_miners",
        "--baseline-label", "scoring_v1 (baseline)",
        "--candidate-label", "scoring_v2 (hardened)",
        "--max-l1", "0.05", "--max-uid-delta", "0.005",
        "-o", str(main_page),
    ])
    run([
        "report", "--fixture", "fixtures/sn8_jsonl_predictions.json",
        "--baseline", "examples.sn8_taoshi.scoring:score_upstream",
        "--candidate", "examples.sn8_taoshi.scoring:score_guarded",
        "--baseline-label", "Taoshidev historical SN8 scoring",
        "--candidate-label", "Same scoring + example input guards",
        "-o", str(sn8_page),
    ])
    add(main_page, '  <div class="alert honesty">',
        '  <div class="alert honesty"><strong>Open-source subnet example:</strong> '
        '<a href="sn8.html">SN8 historical Taoshidev scoring, imported from JSONL →</a></div>\n\n')
    add(sn8_page, '  <div class="alert honesty">',
        '  <div class="alert honesty"><a href="index.html">← Back to the main report</a><br>'
        '<strong>Worked example:</strong> scoring functions from '
        '<a href="https://github.com/taoshidev/time-series-prediction-subnet/blob/'
        '5660ff464526daaf2fe2d63e6d0a5ad1416071f5/vali_objects/scoring/scoring.py">'
        'taoshidev/time-series-prediction-subnet @ 5660ff4</a> (MIT), the historical 2024 SN8 implementation. '
        'This is not the current Vanta incentive mechanism. The metagraph is real; the prediction log is synthetic. '
        'Upstream historical code aggregates one round here; its persistent historical weighting is omitted.</div>\n\n')


if __name__ == "__main__":
    main()
