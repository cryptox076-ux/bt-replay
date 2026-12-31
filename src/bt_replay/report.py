"""Self-contained static HTML regression, drift, and adversarial report generator."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Sequence

from bt_replay.adversarial import AdversarialSuiteResult
from bt_replay.diff import DriftReport
from bt_replay.schema import ReplayFixture


def _esc(val: object) -> str:
    return html.escape(str(val), quote=True)


def generate_html_report(
    *,
    fixture: ReplayFixture,
    drift: DriftReport,
    adv_baseline: AdversarialSuiteResult,
    adv_candidate: AdversarialSuiteResult,
    output_path: str | Path,
    extra_fixtures: Sequence[ReplayFixture] = (),
) -> Path:
    """Render a zero-dependency interactive static HTML report suitable for GitHub Pages."""
    m = drift.metrics
    b = drift.budget
    top_uids = drift.per_uid[:20]
    max_bar = max((max(u.baseline_weight, u.candidate_weight) for u in top_uids), default=0.01) or 0.01

    bar_rows: list[str] = []
    for u in top_uids:
        bw = (u.baseline_weight / max_bar) * 100.0
        cw = (u.candidate_weight / max_bar) * 100.0
        sign = "+" if u.delta > 0 else ""
        d_cls = "delta-pos" if u.delta > 0.0005 else ("delta-neg" if u.delta < -0.0005 else "delta-flat")
        hk_short = f"{u.hotkey[:6]}...{u.hotkey[-4:]}" if len(u.hotkey) > 12 else u.hotkey
        rank_str = f"#{u.baseline_rank or '-'} → #{u.candidate_rank or '-'}"
        bar_rows.append(
            f"<tr>"
            f"<td class='mono'>UID {u.uid}</td>"
            f"<td class='mono muted'>{_esc(hk_short)}</td>"
            f"<td><div class='bar-stack'>"
            f"<div class='bar-track'><span class='bar base' style='width:{bw:.1f}%'></span></div>"
            f"<div class='bar-track'><span class='bar cand' style='width:{cw:.1f}%'></span></div>"
            f"</div></td>"
            f"<td class='mono'>{u.baseline_weight:.5f}</td>"
            f"<td class='mono'>{u.candidate_weight:.5f}</td>"
            f"<td class='mono {d_cls}'>{sign}{u.delta:.5f}</td>"
            f"<td class='mono muted'>{u.baseline_u16} → {u.candidate_u16}</td>"
            f"<td class='mono'>{rank_str}</td>"
            f"</tr>"
        )

    adv_rows: list[str] = []
    for ob, oc in zip(adv_baseline.outcomes, adv_candidate.outcomes):
        b_badge = "<span class='pill pass'>PASS</span>" if ob.passed else "<span class='pill fail'>FAIL</span>"
        c_badge = "<span class='pill pass'>PASS</span>" if oc.passed else "<span class='pill fail'>FAIL</span>"
        b_detail = ob.error or "; ".join(ob.invariant_errors + ob.policy_violations) or f"max_w={ob.max_uid_weight:.4f}"
        c_detail = oc.error or "; ".join(oc.invariant_errors + oc.policy_violations) or f"max_w={oc.max_uid_weight:.4f}"
        adv_rows.append(
            f"<tr>"
            f"<td><strong>{_esc(ob.name)}</strong><div class='muted small'>{_esc(ob.category)}</div></td>"
            f"<td class='small'>{_esc(ob.description)}</td>"
            f"<td>{b_badge}<div class='small muted mt4'>{_esc(b_detail)}</div></td>"
            f"<td>{c_badge}<div class='small muted mt4'>{_esc(c_detail)}</div></td>"
            f"</tr>"
        )

    fixture_cards: list[str] = []
    for fx in [fixture, *extra_fixtures]:
        active_cnt = sum(1 for n in fx.metagraph.neurons if n.active)
        val_cnt = sum(1 for n in fx.metagraph.neurons if n.validator_permit)
        fixture_cards.append(
            f"<div class='card'>"
            f"<div class='card-title'>SN{fx.metagraph.netuid} · {_esc(fx.metagraph.subnet_name)}</div>"
            f"<div class='kv'><span>Block</span><strong class='mono'>#{fx.metagraph.block:,}</strong></div>"
            f"<div class='kv'><span>Metagraph</span><strong class='pill pass'>{_esc(fx.provenance.metagraph_source)}</strong></div>"
            f"<div class='kv'><span>Responses</span><strong class='pill warn'>{_esc(fx.provenance.responses_source)}</strong></div>"
            f"<div class='kv'><span>UIDs / Active / Validators</span><strong class='mono'>{fx.metagraph.num_uids} / {active_cnt} / {val_cnt}</strong></div>"
            f"<div class='kv'><span>Recorded UTC</span><strong class='mono'>{_esc(fx.provenance.recorded_at_utc)}</strong></div>"
            f"<div class='kv'><span>SDK / SHA-256</span><strong class='mono'>bt { _esc(fx.provenance.bittensor_sdk_version) } · {fx.sha256[:12]}</strong></div>"
            f"</div>"
        )

    gate_pill = "<span class='pill pass'>CI GATE: PASS</span>" if drift.passed else "<span class='pill fail'>CI GATE: DRIFT BLOCKED</span>"
    failures_html = ""
    if drift.failures:
        items = "".join(f"<li>{_esc(f)}</li>" for f in drift.failures)
        failures_html = f"<div class='alert fail-box'><strong>Triggered CI Drift Gate (non-zero exit in GitHub Actions):</strong><ul>{items}</ul></div>"

    embedded_json = json.dumps(
        {
            "fixture_id": fixture.fixture_id,
            "netuid": fixture.metagraph.netuid,
            "block": fixture.metagraph.block,
            "drift": drift.to_dict(),
            "adversarial_baseline": adv_baseline.to_dict(),
            "adversarial_candidate": adv_candidate.to_dict(),
        },
        indent=2,
    ).replace("</", "<\\/")

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>bt-replay · Deterministic Validator Scoring Regression Report</title>
<style>
  :root {{
    --bg: #0b0f17; --surface: #121826; --surface-2: #182133; --border: #253149;
    --text: #e6edf7; --muted: #8ea0bc; --accent: #38bdf8; --accent-2: #a78bfa;
    --pass: #22c55e; --fail: #ef4444; --warn: #f59e0b;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }}
  .wrap {{ max-width: 1180px; margin: 0 auto; padding: 28px 20px 64px; }}
  header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 16px; border-bottom: 1px solid var(--border); padding-bottom: 20px; margin-bottom: 24px; }}
  h1 {{ margin: 0 0 6px; font-size: 28px; letter-spacing: -0.02em; }}
  .sub {{ color: var(--muted); max-width: 720px; font-size: 14px; }}
  .badges {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }}
  .pill {{ display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; letter-spacing: 0.02em; }}
  .pill.pass {{ background: rgba(34,197,94,0.15); color: #4ade80; border: 1px solid rgba(34,197,94,0.35); }}
  .pill.fail {{ background: rgba(239,68,68,0.15); color: #f87171; border: 1px solid rgba(239,68,68,0.35); }}
  .pill.warn {{ background: rgba(245,158,11,0.15); color: #fbbf24; border: 1px solid rgba(245,158,11,0.35); }}
  .pill.info {{ background: rgba(56,189,248,0.14); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.35); }}
  .grid-kpi {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 14px; margin-bottom: 22px; }}
  .kpi {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; }}
  .kpi .label {{ font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
  .kpi .val {{ font-size: 24px; font-weight: 700; margin: 4px 0 2px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
  .kpi .hint {{ font-size: 12px; color: var(--muted); }}
  .alert {{ border-radius: 10px; padding: 14px 16px; margin-bottom: 22px; font-size: 13px; }}
  .fail-box {{ background: rgba(239,68,68,0.1); border: 1px solid rgba(239,68,68,0.35); color: #fecaca; }}
  .fail-box ul {{ margin: 8px 0 0 18px; padding: 0; }}
  .honesty {{ background: rgba(56,189,248,0.08); border: 1px solid rgba(56,189,248,0.28); color: #cfe8ff; }}
  .tabs {{ display: flex; gap: 8px; margin: 18px 0 16px; flex-wrap: wrap; }}
  .tab-btn {{ background: var(--surface); color: var(--muted); border: 1px solid var(--border); padding: 8px 14px; border-radius: 8px; cursor: pointer; font-weight: 600; font-size: 13px; }}
  .tab-btn.active {{ background: var(--surface-2); color: var(--text); border-color: var(--accent); }}
  .panel {{ display: none; }}
  .panel.active {{ display: block; }}
  .card-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px; margin-bottom: 18px; }}
  .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 16px; }}
  .card-title {{ font-weight: 700; margin-bottom: 10px; font-size: 15px; }}
  .kv {{ display: flex; justify-content: space-between; align-items: center; padding: 5px 0; border-bottom: 1px solid rgba(255,255,255,0.05); font-size: 13px; gap: 12px; }}
  .kv:last-child {{ border-bottom: none; }}
  table {{ width: 100%; border-collapse: collapse; background: var(--surface); border: 1px solid var(--border); border-radius: 12px; overflow: hidden; font-size: 13px; }}
  th, td {{ padding: 10px 12px; text-align: left; border-bottom: 1px solid var(--border); vertical-align: top; }}
  th {{ background: var(--surface-2); color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; }}
  tr:last-child td {{ border-bottom: none; }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
  .muted {{ color: var(--muted); }}
  .small {{ font-size: 12px; }}
  .mt4 {{ margin-top: 4px; }}
  .bar-stack {{ width: 180px; display: flex; flex-direction: column; gap: 4px; }}
  .bar-track {{ height: 7px; background: #0f1623; border-radius: 4px; overflow: hidden; }}
  .bar {{ display: block; height: 100%; border-radius: 4px; }}
  .bar.base {{ background: var(--accent); }}
  .bar.cand {{ background: var(--accent-2); }}
  .legend {{ display: flex; gap: 16px; font-size: 12px; color: var(--muted); margin-bottom: 10px; }}
  .dot {{ display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 6px; vertical-align: middle; }}
  .delta-pos {{ color: #4ade80; }}
  .delta-neg {{ color: #f87171; }}
  .delta-flat {{ color: var(--muted); }}
  pre {{ background: #090d14; border: 1px solid var(--border); border-radius: 10px; padding: 14px; overflow-x: auto; font-size: 12px; color: #cbd5e1; }}
  footer {{ margin-top: 32px; padding-top: 16px; border-top: 1px solid var(--border); color: var(--muted); font-size: 12px; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; }}
  a {{ color: var(--accent); text-decoration: none; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>bt-replay <span class="muted" style="font-weight:400;font-size:18px;">v0.1.0</span></h1>
      <div class="sub">
        Deterministic record/replay regression testing &amp; CI drift gating for Bittensor v11 subnet validator scoring functions.
        Read-only live Finney metagraph fixtures · zero wallet · zero TAO · pytest-native.
      </div>
    </div>
    <div class="badges">
      {gate_pill}
      <span class="pill info">SN{fixture.metagraph.netuid} · Block #{fixture.metagraph.block:,}</span>
      <span class="pill {'pass' if adv_candidate.all_passed else 'fail'}">Candidate Adversarial: {adv_candidate.passed_count}/{adv_candidate.total_count}</span>
    </div>
  </header>

  <div class="alert honesty">
    <strong>Data Provenance Transparency:</strong>
    Primary fixture: metagraph source <code>{_esc(fixture.provenance.metagraph_source)}</code>
    (network <code>{_esc(fixture.provenance.network)}</code>, {fixture.metagraph.num_uids} UIDs,
    recorded {_esc(fixture.provenance.recorded_at_utc)}, Bittensor SDK
    <code>{_esc(fixture.provenance.bittensor_sdk_version)}</code>).
    Miner query-response payloads: <code>{_esc(fixture.provenance.responses_source)}</code>.
    {_esc(fixture.provenance.notes)}
    Adversarial tests generate additional <code>adversarial_perturbed</code> responses.
  </div>

  <div class="grid-kpi">
    <div class="kpi">
      <div class="label">L1 Weight Drift</div>
      <div class="val">{m.l1_distance:.4f}</div>
      <div class="hint">Budget ≤ {b.max_l1_distance:.4f}</div>
    </div>
    <div class="kpi">
      <div class="label">Max Single-UID Delta</div>
      <div class="val">{m.max_uid_delta:.4f}</div>
      <div class="hint">UID {m.max_uid_delta_uid} · Budget ≤ {b.max_uid_delta:.4f}</div>
    </div>
    <div class="kpi">
      <div class="label">Spearman Rank ρ</div>
      <div class="val">{m.spearman_rho:.4f}</div>
      <div class="hint">Kendall τ={m.kendall_tau:.4f} · Budget ≥ {b.min_spearman:.2f}</div>
    </div>
    <div class="kpi">
      <div class="label">Top-{m.top_k} Churn</div>
      <div class="val">{m.top_k_churn * 100:.1f}%</div>
      <div class="hint">{m.top_k_overlap}/{m.top_k} overlap · Budget ≤ {b.max_top_k_churn * 100:.0f}%</div>
    </div>
    <div class="kpi">
      <div class="label">Adversarial Scorecard</div>
      <div class="val">{adv_baseline.passed_count}/{adv_baseline.total_count} → {adv_candidate.passed_count}/{adv_candidate.total_count}</div>
      <div class="hint">baseline vs candidate</div>
    </div>
  </div>

  {failures_html}

  <div class="tabs">
    <button class="tab-btn active" onclick="showTab('drift', this)">1. Scoring Drift Diff (baseline vs candidate)</button>
    <button class="tab-btn" onclick="showTab('adversarial', this)">2. Adversarial Stress Suite (6 Attacks)</button>
    <button class="tab-btn" onclick="showTab('fixtures', this)">3. Recorded Fixtures</button>
    <button class="tab-btn" onclick="showTab('compare', this)">4. Positioning &amp; Raw JSON</button>
  </div>

  <section id="tab-drift" class="panel active">
    <div class="legend">
      <span><span class="dot" style="background:var(--accent)"></span>Baseline: <code>{_esc(drift.baseline_label)}</code></span>
      <span><span class="dot" style="background:var(--accent-2)"></span>Candidate: <code>{_esc(drift.candidate_label)}</code></span>
      <span>Showing top 20 UIDs by absolute weight delta (out of {m.uids_compared} scored UIDs)</span>
    </div>
    <table>
      <thead>
        <tr>
          <th>UID</th><th>Hotkey</th><th>Weight Shift (baseline top / candidate bottom)</th>
          <th>Baseline Weight</th><th>Candidate Weight</th><th>Delta</th><th>u16 Emit</th><th>Rank Shift</th>
        </tr>
      </thead>
      <tbody>
        {''.join(bar_rows)}
      </tbody>
    </table>
  </section>

  <section id="tab-adversarial" class="panel">
    <table>
      <thead>
        <tr>
          <th>Scenario</th><th>Attack / Edge Case</th>
          <th>Baseline ({_esc(adv_baseline.scoring_label)})</th>
          <th>Candidate ({_esc(adv_candidate.scoring_label)})</th>
        </tr>
      </thead>
      <tbody>
        {''.join(adv_rows)}
      </tbody>
    </table>
  </section>

  <section id="tab-fixtures" class="panel">
    <div class="card-grid">
      {''.join(fixture_cards)}
    </div>
    <div class="card">
      <div class="card-title">Reproduce Locally in 3 Commands (No Wallet, No TAO)</div>
      <pre>pip install -e ".[bittensor]"
pytest -v
bt-replay diff --fixture fixtures/sn1_finney_live.json \
  --baseline examples.subnet_validator.scoring_v1:score_miners \
  --candidate examples.subnet_validator.scoring_v2:score_miners</pre>
    </div>
  </section>

  <section id="tab-compare" class="panel">
    <div class="card" style="margin-bottom:16px;">
      <div class="card-title">How bt-replay Differs from Other Bittensor Developer Tools</div>
      <table>
        <thead>
          <tr><th>Tool Category</th><th>Primary Focus</th><th>How bt-replay Complements It</th></tr>
        </thead>
        <tbody>
          <tr>
            <td><strong>Chain Simulators</strong> (e.g. <code>simnet</code>, localnet Docker)</td>
            <td>Simulate Subtensor runtime, stake, extrinsics, and epochs.</td>
            <td><code>bt-replay</code> tests the <em>off-chain Python validator scoring logic</em> before <code>set_weights</code> is ever called, with pytest drift assertions &amp; adversarial miner payloads.</td>
          </tr>
          <tr>
            <td><strong>Yuma Consensus Replayers</strong> (e.g. <code>metagraph-replay-lab</code>, <code>yumalens</code>)</td>
            <td>Recompute on-chain Yuma consensus, clipping, bonds, and TAO emissions.</td>
            <td><code>bt-replay</code> exports normalized + u16 weight vectors per scoring version so teams can gate validator code PRs in CI before feeding weights into Yuma simulators.</td>
          </tr>
          <tr>
            <td><strong>Monitoring Dashboards</strong> (e.g. <code>taopulse</code>, <code>prunewatch</code>)</td>
            <td>Observe live subnet health and deregistration risk after deployment.</td>
            <td><code>bt-replay</code> catches silent weight drift, NaN crashes, and Sybil exploits <em>pre-merge in GitHub Actions</em>.</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="card">
      <div class="card-title">Embedded Machine-Readable Report JSON</div>
      <pre id="raw-json">{_esc(embedded_json[:8000])}</pre>
    </div>
  </section>

  <footer>
    <span>Built for the 2026 Bittensor Global Hackathon · Track 2: Developer Tools &amp; Infrastructure</span>
    <span>MIT License · <a href="https://github.com/cryptox076-ux/bt-replay">github.com/cryptox076-ux/bt-replay</a></span>
  </footer>
</div>
<script>
function showTab(name, btn) {{
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  btn.classList.add('active');
}}
</script>
</body>
</html>
"""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, encoding="utf-8")
    return out
