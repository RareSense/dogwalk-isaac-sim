"""Use the installed player stage, real depth sensor and PhysX at the released creek cameras."""
import argparse
import gzip
import json
import math
from pathlib import Path
import sys

import numpy as np
from PIL import Image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("pose_trace", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fade-study", type=Path)
    args = parser.parse_args()
    root = args.candidate.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    ref = json.loads(args.reference.read_text())
    assert len(ref["views"]) == 18
    study = json.loads(args.fade_study.read_text()) if args.fade_study else None
    near_meshes = {v["camera"]["file"]:v["near_meshes"] for v in study["views"]} if study else {}
    sys.path.insert(0, str(root))
    sys.argv = sys.argv[:1]
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": True, "multi_gpu": False, "sync_loads": True, "create_new_stage": False,
                         "extra_args": ["--/app/settings/persistent=false"]})
    success = False
    try:
        import omni.replicator.core as rep
        import omni.timeline
        import omni.usd
        from omni.physx import get_physx_scene_query_interface
        from pxr import Gf, Sdf, UsdGeom
        from isaac_objects import Z_UP, usd_matrix
        from simulation.creek_flow import FLOW
        from simulation.native_gameplay import NativeGameplay

        ctx = omni.usd.get_context()
        ctx.disable_save_to_recent_files()
        folder = root / "DOGWALK-Simulation"
        assert ctx.open_stage(str(folder / "pond-preview/DOGWALK-World.usda"))
        stage = ctx.get_stage()
        stage.SetEditTarget(stage.GetSessionLayer())
        with gzip.open(args.pose_trace, "rt", encoding="utf-8") as stream:
            frame = json.loads(next(stream))
        game = NativeGameplay(stage, folder, root / "data", frame)
        shift = stage.GetAttributeAtPath(FLOW + ".inputs:translation")
        cam = UsdGeom.Camera.Define(stage, "/World/Cameras/CreekCheck")
        op = cam.AddTransformOp()
        cam.CreateHorizontalApertureAttr(36.)
        cam.CreateVerticalApertureAttr(20.25)
        cam.CreateClippingRangeAttr(Gf.Vec2f(.05, 160.))
        timeline = omni.timeline.get_timeline_interface()
        timeline.play()
        timeline.commit()
        for _ in range(100):
            app.update()
        query = get_physx_scene_query_interface()
        contacts = []
        for location in ref["contacts"]:
            if location["kind"] != "solid":
                continue
            start = Z_UP @ np.array(location["origin"]) + [0., 0., 3.]
            hits = []
            def collect(hit):
                hits.append(dict(path=str(hit.collision), z=float(hit.position[2]), distance=float(hit.distance)))
                return True
            query.raycast_all(tuple(float(x) for x in start), (0., 0., -1.), 8., collect, True)
            contacts.append(dict(site=location["site"], probe=location["probe"],
                                 hits=sorted(hits, key=lambda h: h["distance"])))
        timeline.pause()
        timeline.commit()
        product = rep.create.render_product(str(cam.GetPath()), (640, 360))
        rgb = rep.AnnotatorRegistry.get_annotator("rgb")
        depth = rep.AnnotatorRegistry.get_annotator("distance_to_image_plane")
        rgb.attach(product)
        depth.attach(product)
        rows = []
        for source in ref["views"]:
            if study and source["file"] not in near_meshes:
                continue
            matrix = np.eye(4)
            matrix[:3, :] = Z_UP @ np.array(source["m"]).reshape(3, 4)
            op.Set(usd_matrix(matrix))
            cam.CreateFocalLengthAttr(20.25 / (2 * math.tan(math.radians(source["fov_y"]) / 2)))
            frame["creek_v"] = source["creek_v"]
            game.update(frame)
            assert abs(shift.Get()[1] + source["creek_v"]) < 1e-6
            for _ in range(8):
                rep.orchestrator.step(rt_subframes=4, delta_time=0., pause_timeline=False)
            pixels = np.asarray(rgb.get_data())[:, :, :3].copy()
            dist = np.asarray(depth.get_data()).squeeze()
            valid = np.isfinite(dist) & (dist > 0) & (dist < 160)
            assert pixels.shape == (360, 640, 3) and pixels.std() > 3 and valid.mean() > .25, source["file"]
            Image.fromarray(pixels).save(output / source["file"])
            rows.append(dict(file=source["file"], creek_v=float(-shift.Get()[1]), depth_fraction=float(valid.mean()),
                             median_depth_m=float(np.median(dist[valid])), rgb_sd=float(pixels.std())))
            if study:
                original_depth = dist.copy()
                originals = {}
                for path in near_meshes[source["file"]]:
                    for prefix in Sdf.Path(path).GetPrefixes():
                        parent = stage.GetPrimAtPath(prefix)
                        if parent.IsInstance():
                            parent.SetInstanceable(False)
                    prim = stage.GetPrimAtPath(path)
                    attr = UsdGeom.Imageable(prim).GetVisibilityAttr()
                    originals[path] = attr.Get()
                    attr.Set(UsdGeom.Tokens.invisible)
                for _ in range(16):
                    rep.orchestrator.step(rt_subframes=4, delta_time=0., pause_timeline=False)
                background = np.asarray(rgb.get_data())[:, :, :3].copy()
                background_depth = np.asarray(depth.get_data()).squeeze().copy()
                Image.fromarray(background).save(output / ("background-" + source["file"]))
                np.savez_compressed(output / (source["file"] + ".npz"), full=original_depth, background=background_depth)
                for path, original in originals.items():
                    UsdGeom.Imageable(stage.GetPrimAtPath(path)).GetVisibilityAttr().Set(original)
                for _ in range(6):
                    rep.orchestrator.step(rt_subframes=4, delta_time=0., pause_timeline=False)
                rows[-1]["near_meshes_in_background_pass"] = len(originals)
            if source["ticks"] == 480:
                for _ in range(4):
                    rep.orchestrator.step(rt_subframes=4, delta_time=0., pause_timeline=False)
                repeat = np.asarray(rgb.get_data())[:, :, :3].copy()
                Image.fromarray(repeat).save(output / ("repeat-" + source["file"]))
            print("CREEK_FRAME", source["file"], flush=True)
        result = dict(candidate=json.loads((root / "candidate.json").read_text())["build_id"],
                      lighting_pose_tick=frame["tick"], contacts=contacts, views=rows)
        (output / "native.json").write_text(json.dumps(result, indent=2))
        success = True
    finally:
        app.close(exit_code=0 if success else 2)


if __name__ == "__main__":
    main()
