"""The material cut-away (paper_materials.py, mdl/paper.mdl) against the two-pass cut-away, on the RTX.

    python simulation/check_paper_fade.py <native player folder> <views.json> <trace.jsonl.gz> <out> [<baseline>]

The camera reaches the materials through the shared dynamic texture (paper_materials.CameraTexture), unless
DOGWALK_FADE_CAMERA=inputs (each material's inputs changed every frame: 3.9 s per frame in paper-fade-1).

<views.json>: camera-acceptance original.json, with the release's pictures beside it (<view>.png). For each
view: the two-pass picture (player_camera_fade.py, as the player shows it today) and the one-pass picture
(the player camera's own picture with the paper materials cutting themselves), both against each other
and against the release. With <baseline> (a look_study.py output of the same views with the original
materials, installed-<view>.png), the two-pass picture is also compared with it: the parked paper_fade
materials must look exactly like RTX's own UsdPreviewSurface. Then the frame cost of giving all converted
materials the camera every frame (the cut-away and the cut-paper edges follow it), the same with the cut-paper
edges switched off (what their march costs), and the GPU memory in use after loading. Writes paper-fade.json and the pictures. Every release paper material is converted with all
its details (back faces, specular, tint, textures, edges, wear), so the comparison with <baseline> also shows
what those details change.
"""
import json
import os
from pathlib import Path
import statistics
import sys
import time
import traceback

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent / "measure"))
from study_scene import SIZE, StudyScene, gpu_memory_used_mb, view_name  # noqa: E402


def error(a, b):
    return round(float(np.abs(a.astype(np.float32) - b.astype(np.float32)).mean()), 3)


def main(build: Path, views_file: Path, trace: Path, out: Path, baseline: Path | None = None) -> int:
    out.mkdir(parents=True, exist_ok=True)
    views = json.loads(views_file.read_text())["views"]
    sys.argv = sys.argv[:1]
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": True, "multi_gpu": False, "create_new_stage": False, "sync_loads": True,
                         "extra_args": ["--/app/settings/persistent=false", "--/renderer/scenePartitioning/enabled=true"]})
    status = 2
    try:
        scene = StudyScene(app, build, trace)
        holder = {}

        def convert(stage):
            from simulation.paper_materials import CameraTexture, PaperMaterials
            texture = None if os.environ.get("DOGWALK_FADE_CAMERA") == "inputs" else CameraTexture()
            holder["materials"] = PaperMaterials(stage, build.resolve() / "data", camera_texture=texture)

        scene.start(before_render=convert)
        materials = holder["materials"]
        memory = gpu_memory_used_mb()
        print("PAPER_FADE converted", len(materials.shaders), "with the cut-away", len(materials.fade_shaders), "camera",
              "texture" if materials.camera_texture else "inputs", "GPU memory MB", memory, flush=True)
        rows = []
        for view in views:
            name = view_name(view)
            scene.place(view)
            materials.park()
            two_pass, _, _ = scene.render()
            materials.follow(scene.camera, SIZE)
            one_pass, _ = scene.render_raw()
            release = np.asarray(Image.open(views_file.parent / f"{name}.png").convert("RGB"))
            row = {"view": name, "one_vs_two": error(one_pass, two_pass), "two_vs_release": error(two_pass, release),
                   "one_vs_release": error(one_pass, release),
                   "visible_share_one_vs_two": round(float((np.abs(one_pass.astype(int) - two_pass).mean(2) > 16).mean()), 5)}
            original = baseline / f"installed-{name}.png" if baseline else None
            if original is not None and original.is_file():
                row["two_vs_original_materials"] = error(two_pass, np.asarray(Image.open(original).convert("RGB")))
            rows.append(row)
            Image.fromarray(two_pass).save(out / f"two-pass-{name}.png")
            Image.fromarray(one_pass).save(out / f"one-pass-{name}.png")
            print("PAPER_FADE", json.dumps(row), flush=True)

        def timed(label, each_frame, frames=60):
            times = []
            for i in range(frames):
                each_frame(i)
                start = time.perf_counter()
                app.update()
                times.append((time.perf_counter() - start) * 1000)
            return {"label": label, "median_ms": round(statistics.median(times), 2), "max_ms": round(max(times), 2)}

        from pxr import Gf
        translate = scene.game.camera_transform
        base = translate.Get()

        def move(i):
            # Walk the camera 2 cm a frame, as play does, and give every material the new camera.
            translate.Set(Gf.Matrix4d(base).SetTranslateOnly(base.ExtractTranslation() + Gf.Vec3d(0.02 * i, 0, 0)))
            materials.follow(scene.camera, SIZE)

        timing = [timed("camera still, materials parked", lambda i: None),
                  timed("camera moving, all converted materials follow it", move)]
        # The cut-paper edges march in their cutout on every hit: switch them off to see what that costs.
        from pxr import Sdf
        edges = [layer.GetAttributeAtPath(path.AppendProperty("inputs:fake_depth")) for layer, path in materials.shaders]
        edges = [attr for attr in edges if attr is not None and attr.default]
        with Sdf.ChangeBlock():
            for attr in edges:
                attr.default = False
        for _ in range(120):   # the switched materials recompile
            app.update()
        timing.append(timed(f"camera moving, cut-paper edges off ({len(edges)} materials)", move))
        keys = ("one_vs_two", "two_vs_release", "one_vs_release", "two_vs_original_materials")
        summary = {k: round(float(np.median([r[k] for r in rows if k in r])), 3) for k in keys if any(k in r for r in rows)}
        (out / "paper-fade.json").write_text(json.dumps({"converted": len(materials.shaders), "median": summary,
                                                         "gpu_memory_mb_after_load": memory,
                                                         "views": rows, "timing": timing}, indent=2))
        print("PAPER_FADE_SUMMARY", json.dumps(summary), json.dumps(timing), flush=True)
        scene.close()
        status = 0
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
    finally:
        app.close(exit_code=status)
    return status


if __name__ == "__main__":
    if len(sys.argv) not in (5, 6):
        raise SystemExit(__doc__)
    sys.exit(main(*(Path(a) for a in sys.argv[1:])))
