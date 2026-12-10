"""What the release's FXAA does to a native-player run's pictures (checklist LOOK-02, UI-06): grade each logged moment
with and without it and compare both with the release's own picture of the same tick.

    python fxaa_effect.py <check run folder made with --grade release> <data folder> [--json out.json]

Uses each moment's saved linear colour (<tick>-<phase>-hdr.npy), the release's picture (-source.png) and the interface
mask (-ui-alpha.png: pixels the interface covers are left out), at full resolution, because FXAA works on single
pixels. The grade is the data folder's release-grade.json at the run's exposure, without fog, glow and depth of field,
so the two pictures differ by FXAA alone.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from simulation.picture_compose import load_color_lut, release_post  # noqa: E402

MIN_FREE_SHARE = 0.5    # moments mostly covered by the interface (menus) have no 3D picture to compare


def moment(run: Path, stem: str, cube: np.ndarray, exposure: float) -> dict | None:
    ui = np.asarray(Image.open(run / f"{stem}-ui-alpha.png"))
    free = ui < 8
    if free.mean() < MIN_FREE_SHARE:
        return None
    hdr = np.load(run / f"{stem}-hdr.npy").astype(np.float32)
    release = np.asarray(Image.open(run / f"{stem}-source.png").convert("RGB"), np.int32)
    errors = {}
    for name, fxaa in (("without", False), ("with", True)):
        picture = release_post(hdr, cube, exposure, fxaa=fxaa).astype(np.int32)
        errors[name] = float(np.abs(picture - release)[free].mean())
    return {"view": stem, "free_share": round(float(free.mean()), 3), "without_fxaa": round(errors["without"], 3),
            "with_fxaa": round(errors["with"], 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", type=Path)
    parser.add_argument("data", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    settings = json.loads((args.data / "release-grade.json").read_text(encoding="utf-8"))
    cube = load_color_lut(args.data / settings["lut"])
    exposure = 2.0 ** settings["exposure_stops"]
    rows = []
    for path in sorted(args.run.glob("*-hdr.npy")):
        stem = path.name[:-len("-hdr.npy")]
        if (row := moment(args.run, stem, cube, exposure)) is not None:
            rows.append(row)
            print(f"{stem:26s} without {row['without_fxaa']:7.3f}  with {row['with_fxaa']:7.3f}", flush=True)
    summary = {key: round(statistics.median(r[key] for r in rows), 3) for key in ("without_fxaa", "with_fxaa")} if rows else {}
    summary["better"] = sum(r["with_fxaa"] < r["without_fxaa"] for r in rows)
    summary["moments"] = len(rows)
    print(json.dumps(summary))
    if args.json:
        args.json.write_text(json.dumps({"run": str(args.run), "summary": summary, "moments": rows}, indent=1))


if __name__ == "__main__":
    main()
