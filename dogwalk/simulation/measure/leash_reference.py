"""Reference measurement of the released leash: when it goes taut and how it pulls Pinda.

Runs the untouched release (official Godot runner + DOGWALK.pck) headless with the walking test
and `leash_reference.gd`, then summarises the per-tick trace. The summary is the reference that a
translated leash must later match within the limits in `simulation/acceptance/limits.json`.

    python leash_reference.py run --runner <official_reference.exe> --pack <DOGWALK.pck> \
        --scripts <folder with release_boot.gd and simulation/> [--axes x,z] --out <empty folder>
    python leash_reference.py summarise <out>/leash.jsonl

`run` writes leash.jsonl, walking.json, engine.log, console.log and leash-summary.json. It fails if
the dog was blocked during the run (an obstacle turns the pull test into a pushing test).

Findings this encodes (release v1.0.4, measured 2026-12-04):
- The scene sets the leash to 6.0 m (the script default is 6.5 m). Pinda's dragging distance is
  5.5 m; pulling starts at threshold x 5.5 m (ground 0.8, snow 0.9, ice 0.8, road 0.7) and the
  limit counts as reached at 5.25 m.
- Pinda's pull factor uses the previous tick's leash length (one physics tick of lag).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys

TICK_S = 1 / 60
RUN_PHASE = "run away"
HOLD_PHASE = "hold still"


def launch(runner: Path, pack: Path, scripts: Path, axes: str, out: Path, timeout_s: int = 900) -> int:
    """Play the release headless with the walking test and the leash measurement attached.

    The walking test only plays the opening here; the measurement takes the stick at free control,
    so the walking route does not matter. A fresh APPDATA folder inside `out` keeps the user's own
    DOGWALK saves untouched and makes every run start from the title screen with no save.
    """
    out.mkdir(parents=True, exist_ok=False)
    profile = out / "appdata"
    profile.mkdir()
    env = dict(os.environ, APPDATA=str(profile), LOCALAPPDATA=str(profile))
    args = [runner, "--headless", "--audio-driver", "Dummy", "--main-pack", pack, "--disable-crash-handler",
            "--fixed-fps", "60", "--resolution", "1280x720", "--log-file", out / "engine.log",
            "--script", scripts / "release_boot.gd", "res://game.tscn", "--",
            "--walking-test", scripts / "simulation" / "walking_test.gd", "--walk-route", "east", "--walk-output", out,
            "--measure", scripts / "simulation" / "measure" / "leash_reference.gd", "--leash-axes", axes]
    with (out / "console.log").open("wb") as log:
        result = subprocess.run([str(a) for a in args], stdout=log, stderr=subprocess.STDOUT, env=env, timeout=timeout_s)
    return result.returncode


def read_trace(path: Path) -> tuple[dict, list[dict]]:
    """Return (header, samples) from a leash.jsonl trace."""
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines or "header" not in lines[0]:
        raise ValueError(f"{path} has no header line")
    return lines[0]["header"], lines[1:]


def horizontal_speed(velocity: list[float]) -> float:
    """Speed in the ground plane (Godot is Y-up)."""
    return math.hypot(velocity[0], velocity[2])


def expected_pull_factor(length_m: float, threshold: float, dragging_distance_m: float) -> float:
    """The release's pull factor: remap(length / dragging_distance, threshold, 1, 0, 1), floored at 0
    but not capped, so a leash stretched past the dragging distance gives values above 1.

    In the release, `length_m` is the leash length of the previous physics tick (see module notes).
    """
    ratio = length_m / dragging_distance_m
    return max((ratio - threshold) / (1.0 - threshold), 0.0)


def first(samples: list[dict], predicate) -> dict | None:
    return next((s for s in samples if predicate(s)), None)


def summarise(header: dict, samples: list[dict]) -> dict:
    """Reduce a trace to the moments a translated leash has to reproduce."""
    run = [s for s in samples if s["phase"] == RUN_PHASE]
    hold = [s for s in samples if s["phase"] == HOLD_PHASE]
    if not run or not hold:
        raise ValueError("Trace is missing the run-away or hold-still phase")
    t0 = run[0]["tick"]
    seconds = lambda s: round((s["tick"] - t0) * TICK_S, 4) if s else None
    dragging = header["dragging_distance_m"]

    onset = first(run, lambda s: s["leash"]["pull_factor"] > 0)
    # With the one-tick lag, the length that triggered the pull is the previous sample's.
    trigger = samples[samples.index(onset) - 1] if onset else None
    limit = first(run, lambda s: s["leash"]["limit_reached"])
    dragged = first(run, lambda s: s["pinda"]["movement"] == "RUN_DRAGGED")
    longest = max(samples, key=lambda s: s["leash"]["length_m"])
    # Steady pull: the last second of the run, once both characters have settled into it.
    steady = run[-60:]
    dog_speed = statistics.median(horizontal_speed(s["dog"]["velocity"]) for s in steady)
    pinda_speed = statistics.median(horizontal_speed(s["pinda"]["velocity"]) for s in steady)
    # After the dog stops: when the pull ends and when Pinda has slowed to half her pulled speed.
    released = first(hold, lambda s: s["leash"]["pull_factor"] == 0)
    slowed = first(hold, lambda s: horizontal_speed(s["pinda"]["velocity"]) <= 0.5 * pinda_speed)
    # The logged pull factor must follow the release's own formula applied to the previous tick's
    # length. A nonzero error means the trace (or our reading of the source) is wrong.
    formula_error = max(
        (abs(now["leash"]["pull_factor"] - expected_pull_factor(before["leash"]["length_m"], now["leash"]["pull_threshold"], dragging))
         for before, now in zip(samples, samples[1:]) if now["leash"]["held"]), default=0.0)
    # Pushing against an obstacle while the leash pulls would turn this into a pushing test.
    # A brief graze before the pull starts does not affect the measurement.
    blocked = [s for s in run if s["dog"]["state"] == "PUSHING"]
    blocked_during_pull = [s for s in blocked if onset and s["tick"] >= onset["tick"]]
    transitions, previous = [], None
    for s in samples:
        state = (s["pinda"]["state"], s["pinda"]["movement"])
        if state != previous:
            transitions.append({"t_s": seconds(s), "phase": s["phase"], "state": state[0], "movement": state[1]})
            previous = state
    return {
        "constants": {k: header[k] for k in ("maximum_leash_length_m", "leash_locking_threshold_m", "dragging_distance_m",
                                             "catching_up_distance_m", "ground_pull_thresholds")},
        "engine": header["engine"],
        "pull_onset": onset and {"t_s": seconds(onset), "trigger_length_m": trigger["leash"]["length_m"],
                                 "leash_length_m": onset["leash"]["length_m"], "terrain": onset["pinda"]["terrain"],
                                 "threshold": onset["leash"]["pull_threshold"],
                                 "expected_length_m": round(onset["leash"]["pull_threshold"] * dragging, 4)},
        "limit_reached": limit and {"t_s": seconds(limit), "leash_length_m": limit["leash"]["length_m"],
                                    "expected_length_m": round(dragging - 0.25, 4)},
        "pinda_dragged": dragged and {"t_s": seconds(dragged)},
        "longest": {"t_s": seconds(longest), "phase": longest["phase"], "leash_length_m": longest["leash"]["length_m"]},
        "steady_pull": {"dog_speed_m_s": round(dog_speed, 4), "pinda_speed_m_s": round(pinda_speed, 4),
                        "pull_factor": steady[-1]["leash"]["pull_factor"]},
        "after_dog_stops": {"pull_ends_s": round((released["tick"] - hold[0]["tick"]) * TICK_S, 4) if released else None,
                            "pinda_half_speed_s": round((slowed["tick"] - hold[0]["tick"]) * TICK_S, 4) if slowed else None},
        "pull_factor_formula_max_error": round(formula_error, 6),
        "dog_blocked_ticks": len(blocked),
        "dog_blocked_during_pull_ticks": len(blocked_during_pull),
        "run_axes": header.get("run_axes"),
        "pinda_transitions": transitions,
        "samples": len(samples),
    }


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="play the release with the measurement attached, then summarise")
    run.add_argument("--runner", type=Path, required=True, help="official Godot runner for the release")
    run.add_argument("--pack", type=Path, required=True, help="the pinned DOGWALK.pck")
    run.add_argument("--scripts", type=Path, required=True, help="folder holding release_boot.gd and simulation/")
    run.add_argument("--axes", default="-1,-0.25", help="run direction as world stick axes x,z (default: clear west leg)")
    run.add_argument("--out", type=Path, required=True, help="new, empty output folder")
    again = commands.add_parser("summarise", help="summarise an existing leash.jsonl")
    again.add_argument("trace", type=Path)
    args = parser.parse_args()

    if args.command == "summarise":
        print(json.dumps(summarise(*read_trace(args.trace)), indent=2))
        return 0
    code = launch(args.runner.resolve(), args.pack.resolve(), args.scripts.resolve(), args.axes, args.out.resolve())
    trace = args.out / "leash.jsonl"
    walk = json.loads((args.out / "walking.json").read_text()) if (args.out / "walking.json").is_file() else {}
    if code != 0 or not walk.get("success") or not trace.is_file():
        print(f"LEASH_REFERENCE failed: exit {code}, walking test {walk.get('reason')}", flush=True)
        return 1
    summary = summarise(*read_trace(trace))
    summary.update(pack_sha256=digest(args.pack), trace_sha256=digest(trace))
    (args.out / "leash-summary.json").write_text(json.dumps(summary, indent=2))
    usable = (summary["dog_blocked_during_pull_ticks"] == 0 and summary["pull_onset"]
              and summary["pull_factor_formula_max_error"] < 1e-6)
    print("LEASH_REFERENCE", "done" if usable else "unusable",
          json.dumps({k: summary[k] for k in ("pull_onset", "limit_reached", "steady_pull", "dog_blocked_during_pull_ticks",
                                              "pull_factor_formula_max_error")}), flush=True)
    return 0 if usable else 1


if __name__ == "__main__":
    sys.exit(main())
