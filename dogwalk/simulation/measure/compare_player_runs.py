"""Compare the player pictures of two native-player runs of the same route, tick by tick.

    python simulation/measure/compare_player_runs.py <run A folder> <run B folder> [--json out.json]

The native player (run_native_gameplay.py --check) saves, at the same game ticks in every run of a
route, the composed player picture (<tick>-<phase>-player.png) and the released game's own picture of
that tick (<tick>-<phase>-source.png). For each tick both runs have, this reports how much A and B
differ, and how far each is from the release, with the checklist's picture measures (image_metrics).
Used to judge a renderer change, such as the static cut-away pass, against the exact one.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics

from image_metrics import difference, load_rgb


def pictures(folder: Path) -> dict:
    return {p.name[:-len("-player.png")]: p for p in sorted(folder.glob("*-player.png"))}


def compare(a: Path, b: Path) -> dict:
    shared = sorted(pictures(a).keys() & pictures(b).keys())
    views = []
    for stem in shared:
        pa, pb = load_rgb(a / f"{stem}-player.png"), load_rgb(b / f"{stem}-player.png")
        view = {"view": stem, "a_vs_b": difference(pa, pb)}
        source = a / f"{stem}-source.png"
        if source.is_file():
            release = load_rgb(source)
            view["a_vs_release"] = difference(pa, release)
            view["b_vs_release"] = difference(pb, release)
        views.append(view)
    summary = {}
    for key in ("a_vs_b", "a_vs_release", "b_vs_release"):
        values = [v[key]["mean_abs"] for v in views if key in v]
        if values:
            summary[key] = {"median_mean_abs": round(statistics.median(values), 3), "max_mean_abs": max(values),
                            "max_visible_share": max(v[key]["visible_share"] for v in views if key in v)}
    return {"a": str(a), "b": str(b), "views": views, "summary": summary}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    result = compare(args.a, args.b)
    for view in result["views"]:
        line = f"{view['view']:28s} A-B {view['a_vs_b']['mean_abs']:7.3f} ({100 * view['a_vs_b']['visible_share']:5.2f}% visible)"
        if "a_vs_release" in view:
            line += f"   A-release {view['a_vs_release']['mean_abs']:7.3f}   B-release {view['b_vs_release']['mean_abs']:7.3f}"
        print(line)
    print(json.dumps(result["summary"], indent=2))
    if args.json:
        args.json.write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
