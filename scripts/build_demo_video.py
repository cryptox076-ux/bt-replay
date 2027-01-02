#!/usr/bin/env python3
"""Build a captioned walkthrough from actual bt-replay command executions."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap

ROOT = Path(__file__).resolve().parents[1]
V1 = "examples.subnet_validator.scoring_v1:score_miners"
V2 = "examples.subnet_validator.scoring_v2:score_miners"
F1 = "fixtures/sn1_finney_live.json"
PAGES = "https://cryptox076-ux.github.io/bt-replay/"


def run_cli(args, tmp, expected=0, python=None):
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT), env.get("PYTHONPATH", "")])
    actual = [a.replace("{tmp}", str(tmp)) for a in args]
    p = subprocess.run([python or sys.executable, "-m", "bt_replay.cli", *actual],
                       cwd=ROOT, env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, timeout=90)
    output = p.stdout.replace(str(tmp), "/tmp/bt-demo")
    if p.returncode != expected:
        raise RuntimeError(f"bt-replay {shlex.join(args)}: exit {p.returncode}, "
                           f"expected {expected}\n{output}")
    return {"command": ["bt-replay", *[a.replace("{tmp}", "/tmp/bt-demo") for a in args]],
            "exit_code": p.returncode, "expected_exit": expected, "output": output}


def screenshot(url, path):
    browser = next((shutil.which(n) for n in ("google-chrome", "chromium", "chromium-browser")
                    if shutil.which(n)), None)
    if not browser:
        return False
    try:
        subprocess.run([browser, "--headless=new", "--no-sandbox", "--disable-gpu",
                        "--hide-scrollbars", "--window-size=1280,850",
                        f"--user-data-dir={path.parent / 'chrome'}",
                        f"--screenshot={path}", url],
                       check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return path.exists() and path.stat().st_size > 0


def collect(tmp, live=False, screenshots=True, python=None):
    scenes = []

    def add(title, caption, commands=(), duration=12, extra=None, image=None):
        results = [run_cli(args, tmp, expected, python) for args, expected in commands]
        scenes.append(dict(title=title, caption=caption, results=results,
                           duration=duration, extra=extra, image=image))

    add("bt-replay: replay before setting weights",
        "Deterministic regression tests for Bittensor validator scoring. "
        "This captioned walkthrough shows actual command output; no wallet or TAO is required.",
        duration=8, extra="Record a public metagraph.\nTest scoring against faulty miner responses.\n"
        "Compare scoring versions and block unexpected drift.\nReview the HTML regression report.")
    if live:
        add("1. Record a live Finney metagraph",
            "Record the public SN1 metagraph in read-only mode. "
            "The miner responses attached to this snapshot are deterministic synthetic data.",
            [(["record", "--netuid", "1", "--network", "finney", "-o", "{tmp}/sn1_live.json"], 0),
             (["verify", "{tmp}/sn1_live.json"], 0)], 13)
    add("Verify recorded fixture integrity",
        "The bundled metagraphs are real Finney snapshots. "
        "Each fixture records its provenance and a SHA-256 checksum.",
        [(["verify", F1], 0), (["verify", "fixtures/sn8_finney_live.json"], 0)], 12)
    add("2. Faulty miner responses expose baseline problems",
        "The v1 example fails several of the six adversarial cases. "
        "This non-zero exit is expected in the demonstration and would fail a CI check.",
        [(["fuzz", "--fixture", F1, "--scoring", V1], 1)], 14)
    add("Compare with the hardened scoring function",
        "Replay the same six perturbations against v2. The hardened example passes every case.",
        [(["fuzz", "--fixture", F1, "--scoring", V2], 0)], 11)
    diff = ["diff", "--fixture", F1, "--baseline", "fixtures/sn1_v1_baseline.json", "--candidate", V2]
    add("3. Allow a change within the drift budget",
        "Compare the saved v1 baseline with v2. Under this budget, the difference is accepted.",
        [(diff + ["--max-l1", "0.22", "--max-uid-delta", "0.06", "--min-spearman", "0.95"], 0)], 12)
    add("Block the same change with a stricter budget",
        "Use tighter thresholds on the same two versions. "
        "The drift gate now exits with an error, which stops the CI job.",
        [(diff + ["--max-l1", "0.05", "--max-uid-delta", "0.005", "--min-spearman", "0.95"], 1)], 12)
    add("4. Import a validator query log",
        "Map a synthetic SN8 prediction log onto the real recorded SN8 metagraph, "
        "then run the guarded adapter for historical Taoshidev scoring.",
        [(["import-jsonl", "--log", "examples/sn8_taoshi/synthetic_predictions.jsonl",
           "--base-fixture", "fixtures/sn8_finney_live.json",
           "--map", "hotkey=miner.hotkey", "--map", "query_id=query.id",
           "--map", "response_text=response.text", "--map", "latency_ms=response.latency_ms",
           "--map", "status_code=response.status", "--map", "timestamp_block=block",
           "--map", "metadata=context", "--source", "synthetic_deterministic",
           "-o", "{tmp}/sn8_imported.json"], 0),
         (["run", "--fixture", "{tmp}/sn8_imported.json",
           "--scoring", "examples.sn8_taoshi.scoring:score_guarded"], 0)], 14)
    add("5. Generate an HTML regression report",
        "Generate a self-contained report comparing both scoring versions under the stricter drift budget.",
        [(["report", "--fixture", F1, "--baseline", V1, "--candidate", V2,
           "--max-l1", "0.05", "--max-uid-delta", "0.005",
           "-o", "{tmp}/report.html"], 0)], 8)

    image = tmp / "report.png"
    published = bool(screenshots and live and screenshot(PAGES, image))
    captured = published or bool(screenshots and screenshot((tmp / "report.html").as_uri(), image))
    add("Inspect the interactive report",
        ("The published GitHub Pages report" if published else "The locally generated report")
        + " brings drift metrics and adversarial results together for review.",
        duration=12, image=str(image) if captured else None,
        extra=None if captured else PAGES)
    if published:
        scenes[-1]["report_url"] = PAGES

    data = json.loads((ROOT / F1).read_text())
    data["fixture_id"] += "_tampered"
    (tmp / "tampered.json").write_text(json.dumps(data))
    add("6. Reject a modified fixture",
        "Change the identifier of a copied fixture while keeping its original checksum. "
        "Verification rejects the modified file.",
        [(["verify", "{tmp}/tampered.json"], 1)], 9)
    add("Add the gate to a subnet repository",
        "After checking out the subnet repository and setting up Python, "
        "use the reusable GitHub Action to enforce the same checks on pull requests.",
        duration=12, extra="- uses: cryptox076-ux/bt-replay@main\n  with:\n"
        "    fixture: fixtures/round.json\n    baseline: fixtures/baseline.json\n"
        "    candidate: my_subnet.validator:score_miners")
    add("Try bt-replay",
        "Offline replay, adversarial testing and CI drift gating for your own subnet scoring function.",
        duration=8, extra="https://github.com/cryptox076-ux/bt-replay\n\n" + PAGES)
    return scenes


def font(size, mono=False):
    from PIL import ImageFont
    name = "DejaVuSansMono.ttf" if mono else "DejaVuSans.ttf"
    for candidate in (name, "/usr/share/fonts/truetype/dejavu/" + name):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def command_text(command):
    lines, current = [], "$"
    for word in command:
        token = shlex.quote(word)
        if len(current) + len(token) + 3 > 100:
            lines.append(current + " \\")
            current = "   " + token
        else:
            current += " " + token
    return "\n".join([*lines, current])


def render(scene, index, total):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (1280, 720), "#0b1220")
    d = ImageDraw.Draw(im)
    d.text((36, 22), "BT-REPLAY", font=font(17), fill="#38bdf8")
    d.text((1170, 22), f"{index + 1} / {total}", font=font(17), fill="#94a3b8")
    d.text((36, 52), scene["title"], font=font(32), fill="#f8fafc")
    d.rounded_rectangle((28, 108, 1252, 608), radius=12, fill="#111c2e", outline="#26364e")
    if scene.get("image"):
        with Image.open(scene["image"]) as src:
            page = src.convert("RGB")
            height = min(page.height, int(478 * page.width / 1200))
            page = page.crop((0, 0, page.width, height))
            page.thumbnail((1200, 478))
            im.paste(page, ((1280 - page.width) // 2, 119))
    else:
        lines = []
        for r in scene["results"]:
            if lines:
                lines.append(("", "#e2e8f0"))
            lines += [(x, "#7dd3fc") for x in command_text(r["command"]).splitlines()]
            for line in r["output"].rstrip().splitlines():
                color = "#fca5a5" if "[FAIL]" in line else "#86efac" if "[PASS]" in line else "#e2e8f0"
                lines.append((line, color))
            suffix = " (expected rejection)" if r["exit_code"] else ""
            lines.append((f"[exit {r['exit_code']}{suffix}]", "#fcd34d"))
        if scene.get("extra"):
            lines += [(x, "#e2e8f0") for x in scene["extra"].splitlines()]
        for size in range(21, 10, -1):
            f = font(size, mono=True)
            cols = int(1190 / max(1, d.textlength("M", font=f)))
            wrapped = []
            for line, color in lines:
                parts = textwrap.wrap(line, width=cols, replace_whitespace=False,
                                      drop_whitespace=False, subsequent_indent="    ") or [""]
                wrapped.extend((part, color) for part in parts)
            if len(wrapped) * (size + 6) <= 470:
                break
        else:
            raise RuntimeError(f"Scene does not fit on screen: {scene['title']}")
        for i, (line, color) in enumerate(wrapped):
            d.text((44, 124 + i * (size + 6)), line, font=f, fill=color)
    for i, line in enumerate(textwrap.wrap(scene["caption"], width=94)):
        d.text((38, 628 + i * 30), line, font=font(22), fill="#f8fafc")
    return im


def timestamp(seconds):
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d},000"


def generate(output, live=False, python=None):
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is required to generate the video")
    import PIL  # noqa: F401
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bt-demo-") as name:
        tmp = Path(name)
        scenes = collect(tmp, live=live, python=python)
        concat, subs, transcript = [], [], []
        start = 0
        for i, scene in enumerate(scenes):
            frame = tmp / f"frame-{i:02d}.png"
            render(scene, i, len(scenes)).save(frame)
            end = start + scene["duration"]
            concat += [f"file '{frame}'", f"duration {scene['duration']}"]
            subs.append(f"{i+1}\n{timestamp(start)} --> {timestamp(end)}\n{scene['caption']}\n")
            transcript.append(dict(title=scene["title"], start_seconds=start,
                                   duration_seconds=scene["duration"], caption=scene["caption"],
                                   commands=scene["results"],
                                   **({"report_url": scene["report_url"]} if "report_url" in scene else {})))
            start = end
        concat.append(f"file '{tmp / f'frame-{len(scenes)-1:02d}.png'}'")
        listing = tmp / "frames.txt"
        listing.write_text("\n".join(concat) + "\n")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                        "-i", str(listing), "-t", str(start), "-vf", "fps=10",
                        "-c:v", "libx264", "-tune", "stillimage", "-crf", "26",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(output)],
                       check=True)
        output.with_suffix(".srt").write_text("\n".join(subs), encoding="utf-8")
        output.with_suffix(".json").write_text(json.dumps(
            dict(live_recording=live, duration_seconds=start, audio=False, scenes=transcript),
            indent=2) + "\n", encoding="utf-8")
    return start


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, default=ROOT / "docs/demo/bt-replay-demo.mp4")
    parser.add_argument("--live", action="store_true", help="Read a fresh public Finney snapshot")
    parser.add_argument("--cli-python", default=sys.executable,
                        help="Optional separate Python interpreter for bt-replay commands")
    args = parser.parse_args()
    python = os.path.abspath(args.cli_python) if os.path.sep in args.cli_python else args.cli_python
    try:
        duration = generate(args.output, live=args.live, python=python)
    except (RuntimeError, ImportError, subprocess.SubprocessError, OSError) as exc:
        parser.exit(1, f"Demo generation failed: {exc}\n")
    print(f"Wrote {args.output} ({duration} seconds)")


if __name__ == "__main__":
    main()
