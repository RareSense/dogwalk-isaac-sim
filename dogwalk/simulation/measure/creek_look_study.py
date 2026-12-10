"""Creek look study (checklist WORLD-04): render the released creek views under look variants and score them.

    python creek_look_study.py <build> <views.json> <release folder> <mask folder> <sky.exr> <trace.jsonl.gz> <out>
        [--views east-walk-08,south-walk-08,west-walk-08] [--variants baseline,sky-0.5,...]

The released water is a metallic surface (ripple normals, roughness texture) at 40% opacity that reflects only
the released sky (screen-space reflections off, reflected light source = sky), over a refracted view of the
bed (water-settings.json, measurements.json in creek-sites/rtx-water-components). Removing the sky reflection
changes the released water by 35 to 69 levels of 255; ripples and refraction by 5 to 8. The installed native
water instead shows a fixed emission texture over a transmitting surface, and the native sky is a uniform dome.

Variants (applied in the session layer and Kit settings, one after another in one run):
  baseline           the installed look
  sky-<k>            the released sky radiance map (sky.exr, captured from the release) as a dome light that
                     only adds specular reflection, at k times the brightness of the scene's sky dome, and the
                     water rebuilt as the release has it: metallic, no emission, ripple normals and roughness,
                     40% opacity. The scene's own dome keeps its diffuse light and stops adding reflections.
  sky-<k>-noreflect  also turn off RTX's ray-traced reflections, so surfaces reflect the dome sky only
  sky-<k>-nogi       also turn off RTX's indirect diffuse light (the release has none)
Each view is scored with image_metrics on the release's water mask and on the whole frame.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from pathlib import Path
import sys
import traceback

import numpy as np
from PIL import Image

from image_metrics import difference, load_rgb

SIZE = (640, 360)
WATER_OPACITY = 0.4
SKY_DOME = "/World/Sky"
REFLECTION_DOME = "/World/Look/ReleasedSkyReflection"


def masked_difference(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> dict:
    """image_metrics.difference restricted to the masked pixels (the release's water)."""
    keep = mask.astype(bool)
    return difference(a[keep][None], b[keep][None])


def parse_variant(name: str) -> dict:
    """'baseline', 'sky-<k>', 'sky-<k>-noreflect' or 'sky-<k>-nogi' (nogi implies noreflect)."""
    if name == "baseline":
        return {"name": name, "sky": None, "reflections": True, "gi": True}
    parts = name.split("-")
    if parts[0] != "sky" or len(parts) < 2:
        raise ValueError(f"Unknown variant {name!r}")
    extra = set(parts[2:])
    if not extra <= {"noreflect", "nogi"}:
        raise ValueError(f"Unknown variant {name!r}")
    return {"name": name, "sky": float(parts[1]), "reflections": not extra, "gi": "nogi" not in extra}


def apply_variant(stage, settings, variant: dict, sky_file: Path, base: dict) -> None:
    from pxr import Sdf, UsdLux, UsdShade
    from simulation.creek_flow import MATERIAL
    sky = UsdLux.DomeLight.Get(stage, SKY_DOME)
    reflection = UsdLux.DomeLight.Define(stage, REFLECTION_DOME)
    surface = UsdShade.Shader.Get(stage, MATERIAL + "/Surface")
    settings.set("/rtx/reflections/enabled", variant["reflections"])
    settings.set("/rtx/indirectDiffuse/enabled", variant["gi"])
    if variant["sky"] is None:
        sky.GetPrim().GetAttribute("inputs:specular").Set(base["sky_specular"])
        reflection.GetPrim().SetActive(False)
        surface.GetInput("metallic").Set(base["metallic"])
        emission = surface.GetInput("emissiveColor")
        if base["emission_source"] is not None and not emission.HasConnectedSource():
            emission.ConnectToSource(base["emission_source"])
        return
    reflection.GetPrim().SetActive(True)
    reflection.CreateTextureFileAttr(Sdf.AssetPath(str(sky_file)))
    reflection.CreateTextureFormatAttr(UsdLux.Tokens.latlong)
    reflection.CreateIntensityAttr(base["sky_intensity"] * variant["sky"])
    reflection.CreateDiffuseAttr(0.0)
    reflection.CreateSpecularAttr(1.0)
    reflection.GetPrim().CreateAttribute("visibleInPrimaryRay", Sdf.ValueTypeNames.Bool).Set(False)
    sky.CreateSpecularAttr(0.0)
    surface.GetInput("metallic").Set(1.0)
    emission = surface.GetInput("emissiveColor")
    emission.DisconnectSource()
    emission.Set((0.0, 0.0, 0.0))
    surface.GetInput("opacity").Set(WATER_OPACITY)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("build", "views", "release", "masks", "sky", "trace", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--views", dest="view_names", default="east-walk-08,south-walk-08,west-walk-08")
    parser.add_argument("--variants", default="baseline,sky-0.5,sky-1,sky-2,sky-1-noreflect,sky-1-nogi")
    args = parser.parse_args()
    variants = [parse_variant(v) for v in args.variants.split(",")]
    wanted = args.view_names.split(",")
    views = [v for v in json.loads(args.views.read_text())["views"] if v["file"][:-4] in wanted]
    if len(views) != len(wanted):
        raise SystemExit(f"Views not found: {sorted(set(wanted) - {v['file'][:-4] for v in views})}")
    root = args.build.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with gzip.open(args.trace, "rt", encoding="utf-8") as stream:
        sample = json.loads(next(stream))
    sys.path[:0] = [str(root), str(Path(__file__).resolve().parent)]
    sys.argv = sys.argv[:1]
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": True, "multi_gpu": False, "create_new_stage": False, "sync_loads": True,
                         "extra_args": ["--/app/settings/persistent=false", "--/renderer/scenePartitioning/enabled=true"]})
    status = 2
    try:
        import carb.settings
        import omni.replicator.core as rep
        import omni.timeline
        import omni.usd
        from pxr import Gf, UsdLux, UsdShade
        from isaac_objects import Z_UP, usd_matrix
        from simulation.creek_flow import MATERIAL
        from simulation.native_gameplay import NativeGameplay
        from simulation.player_camera_fade import FadeArt, PlayerCameraFade
        ctx = omni.usd.get_context()
        ctx.disable_save_to_recent_files()
        scene = root / "DOGWALK-Simulation"
        if not ctx.open_stage(str(scene / "pond-preview/DOGWALK-World.usda")):
            raise RuntimeError("Could not open the native scene")
        stage = ctx.get_stage()
        stage.SetEditTarget(stage.GetSessionLayer())
        # Before the first render: building it later makes RTX rebuild the expanded art in one long GPU job.
        fade_art = FadeArt(stage, root / "data/camera-fade.json")
        settings = carb.settings.get_settings()
        surface = UsdShade.Shader.Get(stage, MATERIAL + "/Surface")
        emission = surface.GetInput("emissiveColor").GetConnectedSource()
        sky = UsdLux.DomeLight.Get(stage, SKY_DOME)
        base = {"sky_intensity": sky.GetIntensityAttr().Get(), "sky_specular": sky.GetPrim().GetAttribute("inputs:specular").Get() or 1.0,
                "metallic": surface.GetInput("metallic").Get(), "emission_source": emission[0] if emission else None}
        game = NativeGameplay(stage, scene, root / "data", sample)
        timeline = omni.timeline.get_timeline_interface()
        timeline.play()
        timeline.commit()
        for _ in range(60):
            app.update()
        timeline.pause()
        timeline.commit()
        camera = game.camera
        product = rep.create.render_product(str(camera.GetPath()), SIZE)
        rgb = rep.AnnotatorRegistry.get_annotator("rgb")
        hdr = rep.AnnotatorRegistry.get_annotator("HdrColor")
        depth = rep.AnnotatorRegistry.get_annotator("distance_to_image_plane")
        for annotator in (rgb, hdr, depth):
            annotator.attach(product)
        fade = PlayerCameraFade(stage, camera, fade_art)
        # A second cut-away pass in linear colour: the release's own grade is applied to it offline
        # (picture_compose.release_post) to fit the one exposure scale between the two renderers.
        hdr_fade = PlayerCameraFade(stage, camera, fade_art, color="HdrColor")
        hdr_format: dict = {}
        results = []
        for variant in variants:
            apply_variant(stage, settings, variant, args.sky.resolve(), base)
            for view in views:
                sample["creek_v"] = float(view["creek_v"])
                game.update(sample)
                matrix = np.eye(4)
                matrix[:3] = Z_UP @ np.asarray(view["m"], float).reshape(3, 4)
                game.camera_transform.Set(usd_matrix(matrix))
                camera.GetHorizontalApertureAttr().Set(36.)
                camera.GetVerticalApertureAttr().Set(20.25)
                camera.GetFocalLengthAttr().Set(20.25 / (2 * math.tan(math.radians(float(view["fov_y"])) / 2)))
                camera.GetClippingRangeAttr().Set(Gf.Vec2f(.05, 160.))
                fade.prepare(SIZE)
                hdr_fade.prepare(SIZE)
                for _ in range(8):
                    rep.orchestrator.step(rt_subframes=4, delta_time=0., pause_timeline=False)
                distances = np.asarray(depth.get_data()).squeeze()
                picture, _ = fade.compose(np.asarray(rgb.get_data()), distances)
                name = f"{variant['name']}-{view['file']}"
                Image.fromarray(picture[:, :, :3]).save(out / name)
                try:
                    # The linear colour is new to this study; a problem with it must not lose the scores below.
                    raw = np.asarray(hdr.get_data())
                    if not hdr_format:
                        hdr_format.update(dtype=str(raw.dtype), shape=list(raw.shape))
                        print("STUDY_HDR", hdr_format, flush=True)
                    linear, linear_depth = hdr_fade.compose(raw, distances)
                    np.save(out / (name[:-4] + "-hdr.npy"), np.asarray(linear)[:, :, :3].astype(np.float16))
                    # Depth along the view axis, for fitting the release's distance fog later.
                    np.save(out / (name[:-4] + "-depth.npy"), np.asarray(linear_depth).astype(np.float16))
                except Exception:
                    traceback.print_exc()
                    sys.stdout.flush()
                native = load_rgb(out / name)
                release = load_rgb(args.release / f"released-{view['file']}")
                mask = np.asarray(Image.open(args.masks / view["file"]).convert("L")) > 127
                if release.shape != native.shape:
                    release = np.asarray(Image.fromarray(release.astype(np.uint8)).resize(SIZE, Image.Resampling.LANCZOS), np.float32)
                    mask = np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).resize(SIZE, Image.Resampling.NEAREST)) > 127
                results.append({"variant": variant["name"], "view": view["file"], "site": view["site"],
                                "water": masked_difference(native, release, mask), "frame": difference(native, release),
                                "water_mean_rgb": native[mask].mean(0).round(2).tolist(),
                                "release_water_mean_rgb": release[mask].mean(0).round(2).tolist()})
                print("STUDY", variant["name"], view["file"], results[-1]["water"]["mean_abs"], results[-1]["frame"]["mean_abs"], flush=True)
        summary = {}
        for variant in variants:
            rows = [r for r in results if r["variant"] == variant["name"]]
            summary[variant["name"]] = {"water_mean_abs": round(float(np.mean([r["water"]["mean_abs"] for r in rows])), 3),
                                        "frame_mean_abs": round(float(np.mean([r["frame"]["mean_abs"] for r in rows])), 3)}
        (out / "study.json").write_text(json.dumps({"variants": summary, "views": results, "hdr_format": hdr_format,
                                                    "base": {k: v for k, v in base.items() if k != "emission_source"}}, indent=2))
        print("STUDY_SUMMARY", json.dumps(summary), flush=True)
        status = 0
        # The two cut-away passes share one camera; closing the second raised "Accessed invalid null prim"
        # (look-study-20261204). The results are written by now, so cleanup must not fail the study.
        for pass_ in (fade, hdr_fade):
            try:
                pass_.close()
            except Exception as error:
                print("STUDY cleanup:", error, flush=True)
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
    finally:
        app.close(exit_code=status)


if __name__ == "__main__":
    main()
