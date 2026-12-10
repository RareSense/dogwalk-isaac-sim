"""Reference measurement: how much the release's own picture changes across its shipped options.

DOGWALK ships three graphics options: shadow quality (DEFAULT or LOW, where LOW shrinks the sun's
shadow map and switches off shadows from local lights), depth of field (near blur) and screen-space
anti-aliasing (FXAA). A player who changes any one of them is still playing DOGWALK as shipped, so
the largest change a single option makes at a moment (the "envelope") is a fair allowance for
"looks like DOGWALK". The art limit (M4) is derived from these numbers.

    python render_variation.py run --runner <official_reference.exe> --pack <DOGWALK.pck> \
        --scripts <folder with release_boot.gd and simulation/> --out <empty folder>
    python render_variation.py compare <out>

`run` plays the "alternate" story route once with a fresh profile. At each capture tick the game is
paused and captured once per variant (render_variation.gd), then variation.json is written with, per
view, each option's effect against the defaults, the envelope over options, and the noise floor
(defaults captured twice, i.e. shader animation and anti-aliasing while paused).
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from image_metrics import difference, load_rgb  # noqa: E402

# One view every 20 s of play across the alternate story route, plus the opening and the ending.
CAPTURE_TICKS = [573, 1512, 1734, 2790] + list(range(3000, 21601, 1200)) + [21936, 22221]
WORLD_PHASES = {"INTRO", "GAMEPLAY", "ENDING"}  # views of the 3D world
METRICS = ("mean_abs", "p95", "visible_share")
# A view measures the options only if the picture barely changes on its own while paused: its noise
# floor must stay under this fraction of the largest option effect. (In the opening cinematic the
# camera keeps moving during a pause, so its views cannot isolate an option.)
MAX_FLOOR_SHARE = 0.5


def launch(runner: Path, pack: Path, scripts: Path, out: Path, timeout_s: int = 2400) -> int:
    """Play the alternate story route with ordinary inputs, capturing CAPTURE_TICKS."""
    out.mkdir(parents=True, exist_ok=False)
    profile = out / "appdata"
    profile.mkdir()
    env = dict(os.environ, APPDATA=str(profile), LOCALAPPDATA=str(profile))
    args = [runner, "--windowed", "--disable-vsync", "--fixed-fps", "60",
            "--main-pack", pack, "--disable-crash-handler", "--log-file", out / "engine.log",
            "--script", scripts / "release_boot.gd", "res://game.tscn", "--",
            "--walking-test", scripts / "simulation" / "walking_test.gd", "--walk-route", "alternate", "--walk-output", out,
            "--measure", scripts / "simulation" / "measure" / "render_variation.gd",
            "--capture-ticks", ",".join(map(str, CAPTURE_TICKS)), "--capture-size", "1280x720"]
    with (out / "console.log").open("wb") as log:
        return subprocess.run([str(a) for a in args], stdout=log, stderr=subprocess.STDOUT, env=env,
                              timeout=timeout_s).returncode


def aggregate(values: list[dict]) -> dict:
    return {key: {"median": sorted(v[key] for v in values)[len(values) // 2], "max": max(v[key] for v in values)}
            for key in METRICS}


def compare(out: Path) -> dict:
    """Per-view option effects, their envelope and the noise floor, aggregated over 3D world views.

    Works with any set of captured variants: every file other than "default" and "default-repeat"
    is an option change compared against "default".
    """
    rows = [json.loads(line) for line in (out / "frames.jsonl").read_text().splitlines() if line.strip()]
    views = []
    for row in rows:
        files = row.get("files", {})
        if row.get("skipped") or "default" not in files or "default-repeat" not in files:
            continue
        base = load_rgb(out / "frames" / files["default"])
        options = {name: difference(base, load_rgb(out / "frames" / file))
                   for name, file in files.items() if name not in ("default", "default-repeat")}
        envelope = {key: max(o[key] for o in options.values()) for key in METRICS}
        floor = difference(base, load_rgb(out / "frames" / files["default-repeat"]))
        valid = floor["mean_abs"] < MAX_FLOOR_SHARE * envelope["mean_abs"]
        views.append({"tick": row["tick"], "phase": row["phase"], "valid": valid, "options": options,
                      "envelope": envelope, "floor": floor})
    world = [v for v in views if v["phase"] in WORLD_PHASES and v["valid"]]
    if not world:
        raise ValueError("No valid world views were captured")
    names = sorted({name for v in world for name in v["options"]})
    return {"views": views, "world_views": len(world),
            "excluded": [{"tick": v["tick"], "phase": v["phase"], "floor": v["floor"]["mean_abs"],
                          "envelope": v["envelope"]["mean_abs"]} for v in views if not v["valid"]],
            "options": {name: aggregate([v["options"][name] for v in world if name in v["options"]]) for name in names},
            "envelope": aggregate([v["envelope"] for v in world]), "floor": aggregate([v["floor"] for v in world]),
            "missing": sorted(set(CAPTURE_TICKS) - {r["tick"] for r in rows})}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--runner", type=Path, required=True)
    run.add_argument("--pack", type=Path, required=True)
    run.add_argument("--scripts", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True)
    again = commands.add_parser("compare")
    again.add_argument("out", type=Path)
    args = parser.parse_args()

    out = args.out.resolve()
    exit_code = None
    if args.command == "run":
        # A route that stops early still leaves usable captures, so compare whatever was captured.
        exit_code = launch(args.runner.resolve(), args.pack.resolve(), args.scripts.resolve(), out)
        print(f"RENDER_VARIATION game exit {exit_code}", flush=True)
    result = compare(out)
    result["game_exit"] = exit_code
    (out / "variation.json").write_text(json.dumps(result, indent=2))
    print("RENDER_VARIATION done", json.dumps({k: result[k] for k in ("world_views", "envelope", "floor", "missing")}),
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
