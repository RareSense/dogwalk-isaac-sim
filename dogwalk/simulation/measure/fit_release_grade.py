"""Fit the one exposure scale between Isaac's linear colour and the release, under the release's own post-processing.

    python fit_release_grade.py <study out folder> <release folder> <mask folder> <lut_world_01.png> [--json out]

creek_look_study.py saves, per look variant and view, the player picture as RTX displays it (<variant>-<view>.png),
the linear scene colour (<variant>-<view>-hdr.npy) and the view-axis depth (<variant>-<view>-depth.npy). Here the
release's post-processing (picture_compose.release_post) is applied to the linear colour, in four models:

    grade           exposure, AgX, sRGB and the colour-correction texture
    grade+fog       the release's volumetric fog first (needs the depth files)
    grade+glow      the release's glow laid over the tone-mapped picture
    grade+fog+glow  both

For each look variant and model, one exposure is fitted over all views (whole stops from 2^-14 to 2^4, then quarter
stops around the best). The renderers' units differ by one constant, so it is one scale per lighting setup, never one
per view. Reported: water and whole-frame errors with RTX's own tone mapping and with each model, on the checklist's
scale (image_metrics). The best model's pictures are saved as <variant>-<view>-graded.png.

    python fit_release_grade.py --run <check run folder> <lut_world_01.png> [--json out]
    python fit_release_grade.py --lights <look_study.py out> <release folder> <lut_world_01.png> [--json out]

does the same for a native-player check run made with --grade release, which saves each logged picture's linear
colour (<tick>-<phase>-hdr.npy), depth (-depth.npy), the released interface's alpha (-ui-alpha.png), RTX's own
tone-mapped picture of the same frame (-rtx.png) and the pixels the cut-away replaced (-cut.png), next to the
release's own picture of that tick (-source.png). Pixels under the interface or replaced by the cut-away are left
out, and pictures are compared at half size to keep the fit quick.

--lights reads look_study.py's single-light renders and fits the exposure and the weight of each light
(relative to the sun) under the release's grade (fit_lights), next to the installed and release-colour looks.

    python fit_release_grade.py --compare <look_study.py out> [--compare <out> ...] <release folder> <lut> [--exposure s]

scores look_study.py runs of the same views made differently (for example --paper-materials built and release)
under the release's grade: each run's `installed` renders at its own best exposure and, with --exposure, all at
that one exposure (compare_studies).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from simulation.measure.image_metrics import difference, load_rgb  # noqa: E402
from simulation.picture_compose import load_color_lut, release_post  # noqa: E402

MODELS = {"grade": {}, "grade+fog": {"fog": True}, "grade+glow": {"glow": True},
          "grade+fog+glow": {"fog": True, "glow": True}}
COARSE_STOPS = np.arange(-14.0, 4.01, 1.0)
# Check-run pictures where the interface leaves less of the 3D picture than this are skipped.
MIN_FREE_SHARE = 0.25


def score(native: np.ndarray, release: np.ndarray, mask: np.ndarray, keep: np.ndarray | None = None) -> dict:
    """Errors on the water `mask` and on the whole frame; `keep` limits the frame to pixels that count."""
    frame = difference(native, release) if keep is None else difference(native[keep][None], release[keep][None])
    water = difference(native[mask][None], release[mask][None])["mean_abs"] if mask.any() else None
    return {"water": water, "frame": frame["mean_abs"], "frame_p95": frame["p95"], "frame_visible_share": frame["visible_share"]}


def best_stop(error_at) -> tuple[float, float]:
    """The exposure (in stops) with the lowest error: whole stops first, then quarter stops around the best."""
    errors = {float(s): error_at(s) for s in COARSE_STOPS}
    centre = min(errors, key=errors.get)
    for s in np.arange(centre - 0.75, centre + 0.76, 0.25):
        errors.setdefault(float(s), error_at(s))
    best = min(errors, key=errors.get)
    return best, errors[best]


def load_views(out: Path, release_dir: Path, masks: Path) -> dict[str, list[dict]]:
    """Per look variant, its views: linear colour, depth (or None), RTX's picture, the release and the water mask."""
    variants: dict[str, list[dict]] = {}
    for path in sorted(out.glob("*-hdr.npy")):
        stem = path.name[:-len("-hdr.npy")]
        parts = stem.rsplit("-", 3)
        variant, view = parts[0], "-".join(parts[1:])
        depth = out / f"{stem}-depth.npy"
        variants.setdefault(variant, []).append({
            "view": view, "hdr": np.load(path).astype(np.float32),
            "depth": np.load(depth).astype(np.float32) if depth.is_file() else None,
            "rtx": load_rgb(out / f"{stem}.png"), "release": load_rgb(release_dir / f"released-{view}.png"),
            "mask": np.asarray(Image.open(masks / f"{view}.png").convert("L")) > 127, "keep": None})
    return variants


def _half(image: np.ndarray) -> np.ndarray:
    h, w = image.shape[0] // 2, image.shape[1] // 2
    return image[:2 * h, :2 * w].reshape(h, 2, w, 2, *image.shape[2:]).mean(axis=(1, 3))


def load_run(run: Path) -> dict[str, list[dict]]:
    """The logged pictures of a check run made with --grade release, at half size, as one look variant ("run")."""
    views = []
    for path in sorted(run.glob("*-hdr.npy")):
        stem = path.name[:-len("-hdr.npy")]
        depth = np.load(run / f"{stem}-depth.npy").astype(np.float32)
        ui = np.asarray(Image.open(run / f"{stem}-ui-alpha.png"))
        h, w = ui.shape[0] // 2, ui.shape[1] // 2
        free = (ui[:2 * h, :2 * w].reshape(h, 2, w, 2).max(axis=(1, 3)) < 8)   # no interface in any of the four pixels
        if free.mean() < MIN_FREE_SHARE:
            continue   # a menu or full-screen interface: no 3D picture to fit
        rtx = run / f"{stem}-rtx.png"
        cut = run / f"{stem}-cut.png"
        if cut.is_file():
            # RTX's own picture has no cut-away: compare both looks only where the cut-away changed nothing.
            replaced = np.asarray(Image.open(cut))[:2 * h, :2 * w].reshape(h, 2, w, 2).max(axis=(1, 3)) > 127
            free &= ~replaced
        views.append({"view": stem, "hdr": _half(np.load(path).astype(np.float32)), "depth": depth[:2 * h:2, :2 * w:2],
                      "rtx": _half(load_rgb(rtx)) if rtx.is_file() else None, "release": _half(load_rgb(run / f"{stem}-source.png")),
                      "mask": np.zeros((h, w), bool), "keep": free})
    return {"run": views}


def fit(out: Path, release_dir: Path, masks: Path, lut_path: Path) -> dict:
    """The study layout (creek_look_study.py output)."""
    return fit_views(load_views(out, release_dir, masks), lut_path, out)


def fit_views(variants: dict[str, list[dict]], lut_path: Path, out: Path) -> dict:
    cube = load_color_lut(lut_path)
    report = {}
    for variant, views in variants.items():
        entry = {"views": {v["view"]: {"rtx_tonemap": score(v["rtx"], v["release"], v["mask"], v["keep"])}
                           for v in views if v["rtx"] is not None}, "models": {}}
        pictures = {}
        for model, options in MODELS.items():
            if options.get("fog") and any(v["depth"] is None for v in views):
                continue

            def graded(v, stop):
                return release_post(v["hdr"], cube, 2.0 ** stop, depth=v["depth"] if options.get("fog") else None,
                                    glow=options.get("glow", False)).astype(np.float32)

            def frame_error(v, stop):
                picture, keep = graded(v, stop), v["keep"]
                return difference(picture, v["release"]) if keep is None else difference(picture[keep][None], v["release"][keep][None])

            stop, _ = best_stop(lambda s: float(np.mean([frame_error(v, s)["mean_abs"] for v in views])))
            rows = {}
            for v in views:
                picture = graded(v, stop)
                rows[v["view"]] = score(picture, v["release"], v["mask"], v["keep"])
                pictures[(model, v["view"])] = picture
            entry["models"][model] = {"exposure_stops": stop, "views": rows, "mean": mean_scores(rows.values())}
        entry["rtx_mean"] = mean_scores(r["rtx_tonemap"] for r in entry["views"].values())
        best = min(entry["models"], key=lambda m: entry["models"][m]["mean"]["frame"])
        entry["best_model"] = best
        for v in views:
            Image.fromarray(pictures[(best, v["view"])].astype(np.uint8)).save(out / f"{variant}-{v['view']}-graded.png")
        report[variant] = entry
    return report


LIGHTS = ("Sun", "SunSoft", "EnvironmentLights", "EnvironmentLights2", "Sky")


def fit_lights(out: Path, release_dir: Path, lut_path: Path, steps=(1.0, 0.5, 0.25)) -> dict:
    """look_study.py output: fit the exposure and each light's weight (relative to the sun) under the grade.

    The picture under weights w is dark + sum(w_i (only_i - dark)), times the exposure, because light
    transport is linear in each light's intensity. Coordinate search in quarter-stop steps, starting from the
    stage's own balance and the creek study's exposure (2^1)."""
    cube = load_color_lut(lut_path)
    views = {}
    for path in sorted(out.glob("dark-*-hdr.npy")):
        view = path.name[len("dark-"):-len("-hdr.npy")]
        dark = np.load(path).astype(np.float32)
        parts = [np.load(out / f"only-{light}-{view}-hdr.npy").astype(np.float32) - dark for light in LIGHTS]
        views[view] = {"dark": dark, "parts": parts, "release": load_rgb(release_dir / f"{view}.png"),
                       "installed": np.load(out / f"installed-{view}-hdr.npy").astype(np.float32),
                       "release_colours": np.load(out / f"release-colours-{view}-hdr.npy").astype(np.float32)}
    if not views:
        raise ValueError(f"no light renders (dark-*-hdr.npy) in {out}: did the study run with every variant?")

    def error(hdr_of, stops):
        return float(np.mean([difference(release_post(hdr_of(v), cube, 2.0 ** stops).astype(np.float32), v["release"])["mean_abs"]
                              for v in views.values()]))

    def balanced(weights):
        return lambda v: v["dark"] + sum(w * part for w, part in zip(weights, v["parts"]))

    report = {"views": len(views)}
    for name in ("installed", "release_colours"):
        stop, err = best_stop(lambda st, name=name: error(lambda v: v[name], st))
        report[name] = {"exposure_stops": stop, "frame": round(err, 3)}
    # params: exposure stops, then log2 weights of SunSoft, EnvironmentLights, EnvironmentLights2, Sky (Sun fixed at 1).
    params = np.array([report["release_colours"]["exposure_stops"], 0.0, 0.0, 0.0, 0.0])
    score = lambda p: error(balanced([1.0, *2.0 ** p[1:]]), p[0])
    best = score(params)
    for step in steps:
        improved = True
        while improved:
            improved = False
            for i in range(len(params)):
                for sign in (1, -1):
                    trial = params.copy()
                    trial[i] += sign * step
                    value = score(trial)
                    if value < best - 1e-6:
                        params, best, improved = trial, value, True
    weights = dict(zip(LIGHTS, [1.0, *(2.0 ** params[1:]).round(4).tolist()]))
    report["balanced"] = {"exposure_stops": float(params[0]), "weights": weights, "frame": round(best, 3),
                          "views": {view: difference(release_post(balanced([1.0, *2.0 ** params[1:]])(v), cube, 2.0 ** params[0])
                                                     .astype(np.float32), v["release"]) for view, v in views.items()}}
    for view, v in views.items():
        picture = release_post(balanced([1.0, *2.0 ** params[1:]])(v), cube, 2.0 ** params[0])
        Image.fromarray(picture).save(out / f"balanced-{view}-graded.png")
    return report


def compare_studies(outs, release_dir: Path, lut_path: Path, fixed_stops: float | None = None,
                    variant: str = "installed") -> dict:
    """Whole-frame error of each look study's `variant` renders against the release's pictures, under the
    release's grade: at the study's best exposure and, with `fixed_stops`, at that shared exposure (per view too).
    Only views every study rendered are scored, so the studies are compared on the same pictures. A study
    that rendered nothing (a run that failed) is listed under `without_renders` and left out; if no study is
    left or they share no view, ValueError, so a queue does not mistake an empty comparison for a result.

    Returns {"views": [shared views], "studies": {out: entry}, "without_renders": [outs]}."""
    cube = load_color_lut(lut_path)
    found = {Path(out): {path.name[len(variant) + 1:-len("-hdr.npy")]: path
                         for path in sorted(Path(out).glob(f"{variant}-*-hdr.npy"))} for out in outs}
    renders = {out: paths for out, paths in found.items() if paths}
    without = [str(out) for out, paths in found.items() if not paths]
    if not renders:
        raise ValueError(f"no {variant} renders in any study: {without}")
    shared = sorted(set.intersection(*(set(views) for views in renders.values())))
    if not shared:
        raise ValueError(f"the studies with {variant} renders share no view: {sorted(map(str, renders))}")
    release = {view: load_rgb(release_dir / f"{view}.png") for view in shared}
    report = {}
    for out, paths in renders.items():
        hdr = {view: np.load(paths[view]).astype(np.float32) for view in shared}

        def errors(stops):
            return {view: difference(release_post(hdr[view], cube, 2.0 ** stops).astype(np.float32), release[view])["mean_abs"]
                    for view in shared}

        stop, error = best_stop(lambda stops: float(np.mean(list(errors(stops).values()))))
        entry = {"views": len(shared), "exposure_stops": stop, "frame": round(error, 3)}
        if fixed_stops is not None:
            per_view = errors(fixed_stops)
            entry["fixed"] = {"exposure_stops": fixed_stops, "frame": round(float(np.mean(list(per_view.values()))), 3),
                              "views": {view: round(value, 3) for view, value in per_view.items()}}
        report[str(out)] = entry
    return {"views": shared, "studies": report, "without_renders": without}


def mean_scores(rows) -> dict:
    """Mean water and frame errors over views; water is None where no view has a water mask."""
    rows = list(rows)
    result = {}
    for key in ("water", "frame"):
        values = [r[key] for r in rows if r[key] is not None]
        result[key] = round(float(np.mean(values)), 3) if values else None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", type=Path, help="a check run folder made with --grade release, instead of the study layout")
    parser.add_argument("--lights", type=Path, help="a look_study.py output folder: fit the light balance (give release and lut)")
    parser.add_argument("--compare", type=Path, action="append",
                        help="a look_study.py output folder to score against the others (repeat; give release and lut)")
    parser.add_argument("--exposure", type=float, help="with --compare, also score every study at this exposure (stops)")
    parser.add_argument("paths", type=Path, nargs="+", help="out release masks lut, or with --run only lut")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if args.lights:
        if len(args.paths) != 2:
            parser.error("with --lights give the release folder and the lut")
        report = fit_lights(args.lights, *args.paths)
        print(json.dumps({k: v for k, v in report.items() if k != "balanced"}, indent=1))
        print(json.dumps({k: v for k, v in report["balanced"].items() if k != "views"}, indent=1))
        if args.json:
            args.json.write_text(json.dumps(report, indent=2))
        return
    if args.compare:
        if len(args.paths) != 2:
            parser.error("with --compare give the release folder and the lut")
        report = compare_studies(args.compare, *args.paths, fixed_stops=args.exposure)
        print(f"{len(report['views'])} shared views; without renders: {report['without_renders'] or 'none'}")
        print(json.dumps({out: {k: v for k, v in entry.items() if k != "fixed"} | (
            {"fixed_frame": entry["fixed"]["frame"]} if "fixed" in entry else {})
            for out, entry in report["studies"].items()}, indent=1))
        if args.json:
            args.json.write_text(json.dumps(report, indent=2))
        return
    if args.run:
        if len(args.paths) != 1:
            parser.error("with --run give only the lut")
        report = fit_views(load_run(args.run), args.paths[0], args.run)
    else:
        if len(args.paths) != 4:
            parser.error("give the study's out, release and masks folders and the lut")
        report = fit(*args.paths)
    show = lambda v: "  n/a " if v is None else f"{v:6.2f}"
    for variant, entry in report.items():
        rtx = entry["rtx_mean"]
        print(f"{variant:22s} RTX tone map          water {show(rtx['water'])}  frame {show(rtx['frame'])}")
        for model, result in entry["models"].items():
            m = result["mean"]
            print(f"{'':22s} {model:15s} 2^{result['exposure_stops']:+5.2f}  water {show(m['water'])}  frame {show(m['frame'])}")
    if args.json:
        args.json.write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
