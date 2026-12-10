"""Summarise a native player profile (run_native_gameplay.py --profile writes profile.csv).

    python simulation/summarize_profile.py <profile.csv> [<profile.csv> ...] [--stall-ms 300]

For each file: frames per second, then per column the median, 95th percentile and mean (stage times in
ms, counters as counts), and for the stall frames (frame time above --stall-ms) how often each counter
was non-zero compared with ordinary frames, which points at what the renderer was rebuilding.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path
import statistics

COUNTER_PREFIX = "n_"  # frame_profile.COUNTER_PREFIX
# Counter columns of profiles written before counters had their prefix (4 Dec 2026, runs d and e).
UNPREFIXED_COUNTERS = {"fade_entered", "fade_left", "fade_uninstanced", "fade_near", "usd_resyncs", "usd_changes"}


def is_counter(column: str) -> bool:
    return column.startswith(COUNTER_PREFIX) or column in UNPREFIXED_COUNTERS


def load(path: Path) -> list[dict[str, float]]:
    with path.open(newline="", encoding="ascii") as f:
        return [{k: float(v) for k, v in row.items() if v not in ("", None)} for row in csv.DictReader(f)]


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))]


def summary(rows: list[dict[str, float]], stall_ms: float) -> dict:
    columns = [c for c in rows[0] if c != "tick"]
    stats = {c: {"median": statistics.median(v), "p95": percentile(v, .95), "mean": statistics.fmean(v)}
             for c in columns for v in [[r.get(c, 0.0) for r in rows]]}
    frames = [r["frame_ms"] for r in rows]
    stalls = [r for r in rows if r["frame_ms"] > stall_ms]
    ordinary = [r for r in rows if r["frame_ms"] <= stall_ms]
    counters = [c for c in columns if is_counter(c)]
    share = lambda group, c: sum(1 for r in group if r.get(c, 0) > 0) / len(group) if group else 0.0
    return {"frames": len(rows), "fps_mean": 1000 * len(rows) / sum(frames), "fps_median": 1000 / statistics.median(frames),
            "stats": stats, "stalls": len(stalls), "stall_time_share": sum(r["frame_ms"] for r in stalls) / sum(frames),
            "stall_ticks": [int(r["tick"]) for r in stalls],
            "counter_active": {c: (share(stalls, c), share(ordinary, c)) for c in counters}}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("profiles", nargs="+", type=Path)
    parser.add_argument("--stall-ms", type=float, default=300.0)
    args = parser.parse_args()
    for path in args.profiles:
        s = summary(load(path), args.stall_ms)
        print(f"== {path}: {s['frames']} frames, {s['fps_mean']:.1f} fps mean, {s['fps_median']:.1f} fps median")
        for column, v in s["stats"].items():
            print(f"   {column:16s} median {v['median']:9.2f}   p95 {v['p95']:9.2f}   mean {v['mean']:9.2f}")
        print(f"   stalls > {args.stall_ms:.0f} ms: {s['stalls']} frames, {100 * s['stall_time_share']:.0f}% of the time")
        for counter, (in_stalls, elsewhere) in s["counter_active"].items():
            print(f"   {counter:16s} non-zero in {100 * in_stalls:5.1f}% of stalls vs {100 * elsewhere:5.1f}% of other frames")


if __name__ == "__main__":
    main()
