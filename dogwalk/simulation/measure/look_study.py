"""Light-balance study (checklist LOOK-02): render released camera views one light at a time.

    python look_study.py <build> <views.json> <trace.jsonl.gz> <out> [--views a,b] [--variants v1,v2]
                         [--paper-materials built|release|release-plain] [--setting /rtx/key=value ...]
                         [--sky <check_release_sky.py output folder>]

<views.json> is a camera-acceptance original.json (18 views at the creek sites, release pictures beside it) or
the creek study's views.json. For each variant and view this saves RTX's picture (<variant>-<view>.png), its
linear colour (-hdr.npy, float16) and view-axis depth (-depth.npy, float16).

Variants, applied one after another in one run:
  installed        the stage's lights as built (colours chosen for RTX's own tone mapping)
  release-colours  every light in the release's own linear colour (native_effects.light_colour "release")
  dark             every light off: what the scene shows by itself (emissive paper, the creek's sky texture)
  only:<light>     one light alone, in the release's colour: Sun, SunSoft, EnvironmentLights, EnvironmentLights2,
                   or Sky (the dome)
--paper-materials renders the paper art with the release's paper material (paper_materials.py, as
run_native_gameplay --paper-materials; the cut-away stays the two-pass one), to measure it against the built one.
--setting changes a Kit setting before anything renders (for example whether RTX blends fractional opacity).
--sky gives the dome (/World/Sky) the release's own sky: check_release_sky.py's release-sky.hdr (mapped as RTX
maps a dome texture), white, at its measured intensity per unit of the release's radiance (release_sky.py).
`only:Sky` then renders that sky alone, so fit_release_grade.py --lights weighs it against the sun.
Light transport is linear in each light's intensity, so `dark` plus weighted (only:<light> - dark) pictures give
the picture under any balance of the same lights. fit_release_grade.py --lights fits those weights under the
release's grade against the release's own pictures.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import traceback

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from study_scene import SIZE, StudyScene, gpu_memory_used_mb, view_name  # noqa: E402

LIGHTS = ("Sun", "SunSoft", "EnvironmentLights", "EnvironmentLights2")
# RTX settings worth knowing beside a look: how fractional opacity (paper alpha, torn edges, trail marks)
# renders, and which renderer mode drew the pictures. study.json also records the path tracer's cost
# settings (simulation/render_settings.py).
SETTINGS = ("/rtx/rendermode", "/rtx/raytracing/fractionalCutoutOpacity", "/rtx/translucency/enabled",
            "/rtx/post/tonemap/op")
DEFAULT_VARIANTS = ("installed,release-colours,dark,only:Sun,only:SunSoft,only:EnvironmentLights,"
                    "only:EnvironmentLights2,only:Sky")


def light_paths():
    return {name: "/World/Lighting/" + name for name in LIGHTS} | {"Sky": "/World/Sky"}


def apply_variant(stage, variant: str, base: dict, release_colours: dict) -> None:
    """Set every studied light's intensity and colour for `variant` (base: the installed values)."""
    from pxr import Gf, UsdLux
    only = variant.split(":", 1)[1] if variant.startswith("only:") else None
    for name, path in light_paths().items():
        light = UsdLux.LightAPI(stage.GetPrimAtPath(path))
        intensity, colour = base[name]
        if variant in ("release-colours", "dark") or only:
            colour = release_colours.get(name, colour)
        if variant == "dark" or (only and only != name):
            intensity = 0.0
        light.GetIntensityAttr().Set(intensity)
        light.GetColorAttr().Set(Gf.Vec3f(*colour))


class StudyPaper:
    """--paper-materials for a study: the release's paper materials, made before the first render, and the
    study camera handed to them at every view (their cut-paper edges march away from it)."""

    def __init__(self, build: Path, mode: str, negative_lights: bool = False):
        self.build, self.mode, self.negative_lights, self.materials = build.resolve(), mode, negative_lights, None

    def convert(self, stage):
        """StudyScene's before_render step."""
        from simulation.paper_materials import CameraTexture, PaperMaterials
        self.materials = PaperMaterials(stage, self.build / "data", cut_away=False, details=self.mode == "release",
                                        camera_texture=CameraTexture(), negative_lights=self.negative_lights)
        print("STUDY paper materials", self.mode, len(self.materials.shaders), "converted,",
              self.materials.vertex_colours, "meshes with vertex colours,", self.materials.vertex_colour_mismatches,
              "skipped", flush=True)

    def follow(self, camera):
        if self.materials is not None:
            self.materials.follow(camera, SIZE)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("build", "views", "trace", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--views", dest="view_names", help="comma-separated view names (default: all)")
    parser.add_argument("--variants", default=DEFAULT_VARIANTS)
    parser.add_argument("--paper-materials", choices=["built", "release", "release-plain"], default="built")
    parser.add_argument("--negative-lights", action="store_true",
                        help="with --paper-materials: the release's negative-light pools (release_darkening.mdl)")
    parser.add_argument("--sky", type=Path, help="check_release_sky.py's output folder: the release's sky on the dome")
    parser.add_argument("--sky-reflections-only", action="store_true",
                        help="with --sky: the release's sky only in reflections, the built dome still lighting the scene")
    parser.add_argument("--no-sky-shadows", action="store_true",
                        help="the sky domes cast no shadows: the release's sky light is ambient that nothing occludes")
    parser.add_argument("--setting", action="append", default=[], metavar="KEY=VALUE",
                        help="a Kit setting to change first (value read as JSON when it parses, else as text)")
    args = parser.parse_args()
    if args.sky:
        sys.path.insert(0, str(args.build.resolve()))
        from simulation.release_sky import missing_sky_files
        if problem := missing_sky_files(args.sky):
            parser.error("--sky: " + problem)
    views = json.loads(args.views.read_text())["views"]
    if args.view_names:
        wanted = set(args.view_names.split(","))
        views = [v for v in views if view_name(v) in wanted]
    variants = args.variants.split(",")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sys.argv = sys.argv[:1]
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": True, "multi_gpu": False, "create_new_stage": False, "sync_loads": True,
                         "extra_args": ["--/app/settings/persistent=false", "--/renderer/scenePartitioning/enabled=true"]})
    status = 2
    try:
        from pxr import UsdLux
        paper = StudyPaper(args.build, args.paper_materials, args.negative_lights)
        scene = StudyScene(app, args.build, args.trace).start(paper.convert if args.paper_materials != "built" else None)
        from simulation.native_effects import light_colour
        import carb
        for item in args.setting:
            key, text = item.split("=", 1)
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                value = text
            carb.settings.get_settings().set(key, value)
        from simulation.render_settings import current as render_settings
        settings = {key: carb.settings.get_settings().get(key) for key in SETTINGS} | render_settings()
        memory = gpu_memory_used_mb()
        print("STUDY settings", json.dumps(settings), "GPU memory MB", memory, flush=True)
        sky = None
        if args.sky:
            from simulation.release_sky import put_on_dome
            sky = put_on_dome(scene.stage, args.sky, reflections_only=args.sky_reflections_only)
            print("STUDY release sky", json.dumps(sky), flush=True)
        unshadowed = []
        if args.no_sky_shadows:
            from simulation.release_sky import unshadow_sky
            unshadowed = unshadow_sky(scene.stage)
            print("STUDY sky domes without shadows", unshadowed, flush=True)
        base = {}
        for name, path in light_paths().items():
            light = UsdLux.LightAPI(scene.stage.GetPrimAtPath(path))
            base[name] = (light.GetIntensityAttr().Get(), tuple(light.GetColorAttr().Get()))
        # The release's own light colours (release-lights.json), in linear light as Godot lights them.
        authored = json.loads((Path(__file__).resolve().parent / "release-lights.json").read_text())["colours"]
        release_colours = {name: tuple(float(c) for c in light_colour(name, rgb, "release")) for name, rgb in authored.items()
                           if not (sky and name == "Sky" and not sky["reflections_only"])}   # the sky texture carries its colour
        rows = []
        for variant in variants:
            for view in views:
                scene.place(view)
                paper.follow(scene.camera)
                apply_variant(scene.stage, variant, base, release_colours)
                picture, linear, depth = scene.render()
                name = f"{variant.replace(':', '-')}-{view_name(view)}"
                Image.fromarray(picture).save(out / f"{name}.png")
                np.save(out / f"{name}-hdr.npy", linear.astype(np.float16))
                np.save(out / f"{name}-depth.npy", depth.astype(np.float16))
                rows.append({"variant": variant, "view": view_name(view), "posed_from": scene.posed_from,
                             "hdr_mean": linear.mean(axis=(0, 1)).round(4).tolist()})
                print("STUDY", variant, view_name(view), rows[-1]["hdr_mean"], flush=True)
        (out / "study.json").write_text(json.dumps({"paper_materials": args.paper_materials,
                                                    "negative_lights": args.negative_lights, "rtx_settings": settings,
                                                    "changed_settings": args.setting, "gpu_memory_mb_after_load": memory,
                                                    "sky": sky, "sky_without_shadows": unshadowed,
                                                    "base": {k: [v[0], list(v[1])] for k, v in base.items()},
                                                    "release_colours": release_colours, "renders": rows}, indent=1))
        print("STUDY_DONE", len(rows), flush=True)
        status = 0
        scene.close()
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
    finally:
        app.close(exit_code=status)


if __name__ == "__main__":
    main()
