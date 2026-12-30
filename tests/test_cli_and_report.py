"""Tests for bt-replay CLI subcommands and static HTML report generation."""

from __future__ import annotations

from pathlib import Path

from bt_replay.cli import main


def test_cli_verify_run_diff_fuzz_report(tmp_path: Path) -> None:
    assert main(["verify", "fixtures/sn1_finney_live.json"]) == 0

    run_json = tmp_path / "run_v1.json"
    assert (
        main(
            [
                "run",
                "--fixture",
                "fixtures/sn1_finney_live.json",
                "--scoring",
                "examples.subnet_validator.scoring_v1:score_miners",
                "-o",
                str(run_json),
            ]
        )
        == 0
    )
    assert run_json.exists()

    # Tight budget must return exit code 1 (CI failure)
    diff_json = tmp_path / "diff.json"
    rc_strict = main(
        [
            "diff",
            "--fixture",
            "fixtures/sn1_finney_live.json",
            "--baseline",
            str(run_json),
            "--candidate",
            "examples.subnet_validator.scoring_v2:score_miners",
            "--max-l1",
            "0.001",
            "--json-out",
            str(diff_json),
        ]
    )
    assert rc_strict == 1
    assert diff_json.exists()

    # Fuzz: v1 fails (rc=1), v2 passes (rc=0)
    assert (
        main(
            [
                "fuzz",
                "--fixture",
                "fixtures/sn1_finney_live.json",
                "--scoring",
                "examples.subnet_validator.scoring_v1:score_miners",
            ]
        )
        == 1
    )
    assert (
        main(
            [
                "fuzz",
                "--fixture",
                "fixtures/sn1_finney_live.json",
                "--scoring",
                "examples.subnet_validator.scoring_v2:score_miners",
            ]
        )
        == 0
    )

    # Static HTML report
    html_out = tmp_path / "report.html"
    assert (
        main(
            [
                "report",
                "--fixture",
                "fixtures/sn1_finney_live.json",
                "--extra-fixture",
                "fixtures/sn8_finney_live.json",
                "--baseline",
                "examples.subnet_validator.scoring_v1:score_miners",
                "--candidate",
                "examples.subnet_validator.scoring_v2:score_miners",
                "-o",
                str(html_out),
            ]
        )
        == 0
    )
    content = html_out.read_text(encoding="utf-8")
    assert "real_finney_mainnet" in content
    assert "synthetic_deterministic" in content
    assert "duplicate_responses" in content
