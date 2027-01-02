"""Command-line interface for bt-replay: record, import-jsonl, run, diff, fuzz, report, verify."""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path
from typing import Any

from bt_replay.adversarial import run_adversarial_suite
from bt_replay.diff import DriftBudget, compare_runs
from bt_replay.jsonl_import import SOURCES, import_jsonl, parse_mapping, write_imported_fixture
from bt_replay.recorder import record_live_fixture
from bt_replay.report import generate_html_report
from bt_replay.runner import ReplayRunner, RunResult, ScoringFn
from bt_replay.schema import load_fixture, save_fixture


def _load_callable(spec: str) -> ScoringFn:
    if ":" not in spec:
        raise ValueError(f"Callable spec must be 'module.path:function_name', got {spec!r}")
    mod_name, attr_name = spec.split(":", 1)
    if str(Path.cwd()) not in sys.path:
        sys.path.insert(0, str(Path.cwd()))
    mod = importlib.import_module(mod_name)
    fn = getattr(mod, attr_name)
    if not callable(fn):
        raise TypeError(f"{spec!r} is not callable")
    return fn


def _cmd_record(args: argparse.Namespace) -> int:
    fixture = record_live_fixture(
        netuid=args.netuid,
        network=args.network,
        seed=args.seed,
        max_responders=args.max_responders,
        fixture_id=args.fixture_id,
    )
    out = save_fixture(fixture, args.output)
    print(
        f"Recorded fixture '{fixture.fixture_id}' -> {out} "
        f"(netuid={fixture.metagraph.netuid}, block={fixture.metagraph.block}, "
        f"uids={fixture.metagraph.num_uids}, responses={len(fixture.responses)}, "
        f"sha256={fixture.sha256[:12]}...)"
    )
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    try:
        fixture = load_fixture(args.fixture, verify=True)
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(
        f"OK: {args.fixture} | schema={fixture.schema_version} | netuid={fixture.metagraph.netuid} "
        f"({fixture.metagraph.subnet_name}) | block={fixture.metagraph.block} | "
        f"uids={fixture.metagraph.num_uids} | responses={len(fixture.responses)} | "
        f"metagraph={fixture.provenance.metagraph_source} | responses={fixture.provenance.responses_source} | "
        f"sha256={fixture.sha256[:16]}..."
    )
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    fixture = load_fixture(args.fixture)
    fn = _load_callable(args.scoring)
    runner = ReplayRunner()
    res = runner.run(fixture, fn, label=args.label or args.scoring, seed=args.seed)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(res.to_dict(), indent=2) + "\n", encoding="utf-8")
    print(
        f"Run '{res.scoring_label}' on {fixture.fixture_id}: "
        f"ok={res.ok}, weighted_uids={len(res.normalized_weights)}, output_sha256={res.output_sha256[:12]}..."
    )
    if not res.ok:
        for err in res.invariant_errors:
            print(f"  INVARIANT ERROR: {err}", file=sys.stderr)
        return 1
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    fixture = load_fixture(args.fixture)
    runner = ReplayRunner()

    if args.baseline.endswith(".json") and Path(args.baseline).exists():
        base_run = RunResult.from_dict(json.loads(Path(args.baseline).read_text(encoding="utf-8")))
    else:
        base_run = runner.run(fixture, _load_callable(args.baseline), label=args.baseline)

    if args.candidate.endswith(".json") and Path(args.candidate).exists():
        cand_run = RunResult.from_dict(json.loads(Path(args.candidate).read_text(encoding="utf-8")))
    else:
        cand_run = runner.run(fixture, _load_callable(args.candidate), label=args.candidate)

    budget = DriftBudget(
        max_l1_distance=args.max_l1,
        max_uid_delta=args.max_uid_delta,
        min_spearman=args.min_spearman,
        max_top_k_churn=args.max_top_k_churn,
        top_k=args.top_k,
    )
    hotkeys = {n.uid: n.hotkey for n in fixture.metagraph.neurons}
    report = compare_runs(base_run, cand_run, budget=budget, hotkeys_by_uid=hotkeys)

    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")

    m = report.metrics
    status = "PASS" if report.passed else "FAIL"
    print(f"=== bt-replay diff [{status}] ({base_run.scoring_label} -> {cand_run.scoring_label}) ===")
    print(f"  Fixture        : {fixture.fixture_id} (netuid={fixture.metagraph.netuid}, block={fixture.metagraph.block})")
    print(f"  L1 distance    : {m.l1_distance:.6f} (budget <= {budget.max_l1_distance:.6f})")
    print(f"  Max UID delta  : {m.max_uid_delta:.6f} at UID {m.max_uid_delta_uid} (budget <= {budget.max_uid_delta:.6f})")
    print(f"  Spearman rho   : {m.spearman_rho:.6f} (budget >= {budget.min_spearman:.6f})")
    print(f"  Kendall tau    : {m.kendall_tau:.6f} | Cosine: {m.cosine_similarity:.6f}")
    print(f"  Top-{m.top_k} churn  : {m.top_k_churn:.4f} ({m.top_k_overlap}/{m.top_k} overlap, budget <= {budget.max_top_k_churn:.4f})")
    print(f"  Max u16 delta  : {m.max_u16_delta} | Gini: {m.baseline_gini:.4f} -> {m.candidate_gini:.4f}")
    if report.failures:
        print("  CI Gate Failures:")
        for f in report.failures:
            print(f"    - {f}")
        return 1
    return 0


def _cmd_fuzz(args: argparse.Namespace) -> int:
    fixture = load_fixture(args.fixture)
    fn = _load_callable(args.scoring)
    suite = run_adversarial_suite(fixture, fn, label=args.label or args.scoring)
    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(suite.to_dict(), indent=2) + "\n", encoding="utf-8")
    print(f"=== bt-replay fuzz ({suite.scoring_label}): {suite.passed_count}/{suite.total_count} passed ===")
    for o in suite.outcomes:
        tag = "PASS" if o.passed else "FAIL"
        detail = o.error or "; ".join(o.invariant_errors + o.policy_violations) or f"max_w={o.max_uid_weight:.4f}, uids={o.active_weighted_uids}"
        print(f"  [{tag}] {o.name:<22} ({o.category}): {detail}")
    return 0 if suite.all_passed else 1


def _cmd_report(args: argparse.Namespace) -> int:
    fixture = load_fixture(args.fixture)
    runner = ReplayRunner()
    base_fn = _load_callable(args.baseline)
    cand_fn = _load_callable(args.candidate)
    base_run = runner.run(fixture, base_fn, label=args.baseline_label or args.baseline)
    cand_run = runner.run(fixture, cand_fn, label=args.candidate_label or args.candidate)
    budget = DriftBudget(
        max_l1_distance=args.max_l1,
        max_uid_delta=args.max_uid_delta,
        min_spearman=args.min_spearman,
        max_top_k_churn=args.max_top_k_churn,
        top_k=args.top_k,
    )
    hotkeys = {n.uid: n.hotkey for n in fixture.metagraph.neurons}
    drift = compare_runs(base_run, cand_run, budget=budget, hotkeys_by_uid=hotkeys)
    adv_base = run_adversarial_suite(fixture, base_fn, label=base_run.scoring_label)
    adv_cand = run_adversarial_suite(fixture, cand_fn, label=cand_run.scoring_label)

    secondary_fixtures: list[Any] = []
    for extra_path in args.extra_fixture or []:
        secondary_fixtures.append(load_fixture(extra_path))

    out = generate_html_report(
        fixture=fixture,
        drift=drift,
        adv_baseline=adv_base,
        adv_candidate=adv_cand,
        output_path=args.output,
        extra_fixtures=secondary_fixtures,
    )
    print(f"Generated static HTML report -> {out}")
    return 0


def _cmd_import_jsonl(args: argparse.Namespace) -> int:
    try:
        fixture = import_jsonl(
            args.log,
            args.base_fixture,
            mapping=parse_mapping(args.map),
            source=args.source,
            allow_nonfinite=args.allow_nonfinite,
            fixture_id=args.fixture_id,
        )
        out = write_imported_fixture(fixture, args.output, protected=(args.log, args.base_fixture))
    except (OSError, ValueError) as exc:
        print(f"bt-replay import-jsonl: {exc}", file=sys.stderr)
        return 2
    print(
        f"Imported {len(fixture.responses)} JSONL responses -> {out} "
        f"(fixture='{fixture.fixture_id}', source={fixture.provenance.responses_source}, "
        f"sha256={fixture.sha256[:12]}...)"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="bt-replay",
        description="Deterministic record/replay regression testing & CI drift gating for Bittensor validator scoring.",
    )
    sub = p.add_subparsers(dest="command", required=True)

    rec = sub.add_parser("record", help="Record a live public Bittensor metagraph into a versioned JSON fixture (read-only).")
    rec.add_argument("--netuid", type=int, required=True)
    rec.add_argument("--network", default="finney")
    rec.add_argument("--seed", type=int, default=42)
    rec.add_argument("--max-responders", type=int, default=64)
    rec.add_argument("--fixture-id", default=None)
    rec.add_argument("-o", "--output", required=True)
    rec.set_defaults(func=_cmd_record)

    imp = sub.add_parser("import-jsonl", help="Convert a validator JSONL query log into a checksummed replay fixture.")
    imp.add_argument("--log", required=True, help="UTF-8 JSON Lines file, one response per line")
    imp.add_argument("--base-fixture", required=True, help="Existing fixture providing the metagraph snapshot")
    imp.add_argument("--map", action="append", default=[], metavar="FIELD=PATH",
                     help="Read a fixture field from a different (possibly dotted) log path; repeatable")
    imp.add_argument("--source", choices=SOURCES, default="imported_jsonl",
                     help="Declare whether responses were captured from a validator or are synthetic")
    imp.add_argument("--allow-nonfinite", action="store_true",
                     help="Retain NaN/Inf quality and latency values for fault testing")
    imp.add_argument("--fixture-id", default=None)
    imp.add_argument("-o", "--output", required=True)
    imp.set_defaults(func=_cmd_import_jsonl)

    ver = sub.add_parser("verify", help="Verify fixture schema version and SHA-256 integrity.")
    ver.add_argument("fixture")
    ver.set_defaults(func=_cmd_verify)

    run = sub.add_parser("run", help="Run a validator scoring callable deterministically against a fixture.")
    run.add_argument("--fixture", required=True)
    run.add_argument("--scoring", required=True, help="module.path:function_name")
    run.add_argument("--label", default=None)
    run.add_argument("--seed", type=int, default=None)
    run.add_argument("-o", "--output", default=None)
    run.set_defaults(func=_cmd_run)

    dif = sub.add_parser("diff", help="Diff two scoring versions or saved runs and enforce a CI drift budget.")
    dif.add_argument("--fixture", required=True)
    dif.add_argument("--baseline", required=True, help="module:fn or baseline run .json")
    dif.add_argument("--candidate", required=True, help="module:fn or candidate run .json")
    dif.add_argument("--max-l1", type=float, default=0.05)
    dif.add_argument("--max-uid-delta", type=float, default=0.02)
    dif.add_argument("--min-spearman", type=float, default=0.95)
    dif.add_argument("--max-top-k-churn", type=float, default=0.10)
    dif.add_argument("--top-k", type=int, default=10)
    dif.add_argument("--json-out", default=None)
    dif.set_defaults(func=_cmd_diff)

    fuz = sub.add_parser("fuzz", help="Run 6 adversarial perturbation scenarios against a scoring callable.")
    fuz.add_argument("--fixture", required=True)
    fuz.add_argument("--scoring", required=True)
    fuz.add_argument("--label", default=None)
    fuz.add_argument("--json-out", default=None)
    fuz.set_defaults(func=_cmd_fuzz)

    rep = sub.add_parser("report", help="Generate a self-contained static HTML regression & adversarial report.")
    rep.add_argument("--fixture", required=True)
    rep.add_argument("--baseline", required=True)
    rep.add_argument("--candidate", required=True)
    rep.add_argument("--baseline-label", default=None)
    rep.add_argument("--candidate-label", default=None)
    rep.add_argument("--max-l1", type=float, default=0.05)
    rep.add_argument("--max-uid-delta", type=float, default=0.02)
    rep.add_argument("--min-spearman", type=float, default=0.95)
    rep.add_argument("--max-top-k-churn", type=float, default=0.10)
    rep.add_argument("--top-k", type=int, default=10)
    rep.add_argument("--extra-fixture", action="append", default=[])
    rep.add_argument("-o", "--output", required=True)
    rep.set_defaults(func=_cmd_report)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
