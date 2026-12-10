"""Compare the installed player material, motion and solid contacts to released creek captures."""
import argparse
import gzip
import json
import math
from pathlib import Path
import sys
import traceback

import numpy as np
from PIL import Image


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def authored_flow(stage, attribute_path, reference):
    attribute = stage.GetAttributeAtPath(attribute_path)
    changes = dict(reference["uv_changes"])
    expected = np.array([changes[max(t for t in changes if t <= i)] for i in range(reference["frames"] + 1)])
    scale = stage.GetTimeCodesPerSecond() / reference["ticks_hz"]
    sampled = np.array([-attribute.Get(i * scale)[1] for i in range(len(expected))])
    held = np.array([-attribute.Get((i + .5) * scale)[1] for i in range(len(expected) - 1)])
    epsilon = min(np.diff(expected)[np.diff(expected) > 0]) / 100
    steps = np.flatnonzero(np.abs(np.diff(sampled)) > epsilon)
    assert np.array_equal(steps, np.flatnonzero(np.diff(expected)))
    assert np.max(np.abs(expected - sampled)) < 1e-7 and np.max(np.abs(expected[:-1] - held)) < 1e-7
    return dict(samples=len(expected), steps=len(steps), max_error=float(np.max(np.abs(expected - sampled))))


def query_contacts(query, references, rotation):
    rows = []
    for record in references:
        if record["kind"] not in ("solid", "game-solid"):
            continue
        height = record.get("from_height", 3.)
        origin = rotation @ np.asarray(record["origin"]) + [0., 0., height]
        hits = []

        def collect(hit):
            hits.append(dict(path=str(hit.collision), z=float(hit.position[2]), distance=float(hit.distance)))
            return True

        query.raycast_all(tuple(float(v) for v in origin), (0., 0., -1.), height + 5., collect, True)
        rows.append(dict(site=record["site"], probe=record["probe"], from_height=height,
                         hits=sorted(hits, key=lambda h: h["distance"])))
    return rows


def query_bank_clearance(stage, query, reference, rotation):
    """Compare the actual character shapes and the rover envelope on the reported south-bank approach."""
    result = []
    for sample in reference["samples"]:
        hits = set()
        position = rotation @ np.asarray(sample["center"])

        def collect(hit):
            hits.add(str(hit.collision))
            return True

        if sample["actor"] == "Chocomel":
            query.overlap_sphere(.7, tuple(position), collect, False)
        elif sample["actor"] == "Pinda":
            # A capsule is the union of spheres along its centre segment.
            lower = tuple(position - [0., 0., .25])
            query.overlap_sphere(.35, lower, collect, False)
            query.sweep_sphere_all(.35, lower, (0., 0., 1.), .5, collect, False)
        else:
            assert sample["actor"] == "Rover"
            query.overlap_box((.199, .275, .1175), tuple(position), (0., 0., 0., 1.), collect, False)
        obstacles = []
        for path in sorted(hits):
            prim = stage.GetPrimAtPath(path)
            trigger = any("TriggerAPI" in schema for schema in prim.GetAppliedSchemas()) if prim else False
            obstacles.append(dict(path=path, trigger=trigger))
        result.append(dict(index=sample["index"], actor=sample["actor"], source_hits=sample["hits"], hits=obstacles))
    rays = []
    for row in reference["vertical"]:
        if row["hit_from_inside"]:
            continue
        hits = []
        def ray_hit(hit):
            hits.append(dict(path=str(hit.collision), height=float(hit.position[2]), normal=list(hit.normal)))
            return True
        origin = tuple(rotation @ np.asarray(row["origin"]))
        query.raycast_all(origin, (0., 0., -1.), row["height"] + 5., ray_hit, True)
        rays.append(dict(start=row["height"], source=row, hits=sorted(hits, key=lambda h: -h["height"])))
    return dict(samples=result, vertical=rays)


def check(app, root, fixed, crossing, reference, sample, output, bank=None):
    import omni.replicator.core as rep
    import omni.timeline
    import omni.usd
    from omni.physx import get_physx_scene_query_interface
    from pxr import Gf, UsdShade
    from isaac_objects import Z_UP, usd_matrix
    from simulation.creek_flow import FLOW, MATERIAL, TEXTURES, WATER_MESHES
    from simulation.native_gameplay import NativeGameplay
    from simulation.player_camera_fade import FadeArt, PlayerCameraFade

    ctx = omni.usd.get_context()
    ctx.disable_save_to_recent_files()
    scene = root / "DOGWALK-Simulation"
    assert ctx.open_stage(str(scene / "pond-preview/DOGWALK-World.usda"))
    stage = ctx.get_stage()
    stage.SetEditTarget(stage.GetSessionLayer())
    # Before the first render: building it later makes RTX rebuild the expanded art in one long GPU job.
    fade_art = FadeArt(stage, root / "data/camera-fade.json")
    shader = UsdShade.Shader.Get(stage, MATERIAL + "/ReflectedSky")
    inputs = {}
    for name in ("scale", "bias"):
        attr = shader.GetInput(name).GetAttr()
        layer = attr.GetPropertyStack()[0].layer
        assert Path(layer.realPath).name == "DOGWALK-Creek.usda"
        inputs[name] = list(attr.Get())
    for name in TEXTURES:
        uv = UsdShade.Shader.Get(stage, MATERIAL + "/" + name).GetInput("st").GetConnectedSource()
        assert str(uv[0].GetPrim().GetPath()) == FLOW
    for mesh in WATER_MESHES:
        binding = UsdShade.MaterialBindingAPI(stage.GetPrimAtPath(mesh)).ComputeBoundMaterial()[0]
        assert str(binding.GetPath()) == MATERIAL
    translation = FLOW + ".inputs:translation"
    cadence = authored_flow(stage, translation, reference)
    game = NativeGameplay(stage, scene, root / "data", sample)
    timeline = omni.timeline.get_timeline_interface()
    timeline.play()
    timeline.commit()
    for _ in range(95):
        app.update()
    query = get_physx_scene_query_interface()
    static_contacts = query_contacts(query, fixed["contacts"], Z_UP)
    moving_contacts = query_contacts(query, crossing["contacts"], Z_UP)
    if bank is not None:
        clearance = query_bank_clearance(stage, query, bank, Z_UP)
        (output / "bank-clearance.json").write_text(json.dumps(clearance, indent=2), encoding="utf-8")
    timeline.pause()
    timeline.commit()
    camera = game.camera
    size = (640, 360)
    product = rep.create.render_product(str(camera.GetPath()), size)
    rgb = rep.AnnotatorRegistry.get_annotator("rgb")
    depth = rep.AnnotatorRegistry.get_annotator("distance_to_image_plane")
    rgb.attach(product)
    depth.attach(product)
    fade = PlayerCameraFade(stage, camera, fade_art)
    shift = stage.GetAttributeAtPath(translation)
    results = []
    for view in fixed["views"] + crossing["views"]:
        sample["creek_v"] = view["creek_v"]
        game.update(sample)
        observed = float(-shift.Get()[1])
        assert abs(observed - view["creek_v"]) < 1e-7
        matrix = np.eye(4)
        matrix[:3] = Z_UP @ np.asarray(view["m"]).reshape(3, 4)
        game.camera_transform.Set(usd_matrix(matrix))
        camera.GetHorizontalApertureAttr().Set(36.)
        camera.GetVerticalApertureAttr().Set(20.25)
        camera.GetFocalLengthAttr().Set(20.25 / (2 * math.tan(math.radians(view["fov_y"]) / 2)))
        camera.GetClippingRangeAttr().Set(Gf.Vec2f(.05, 160.))
        fade.prepare(size)
        for _ in range(5):
            rep.orchestrator.step(rt_subframes=4, delta_time=0., pause_timeline=False)
        raw = np.asarray(rgb.get_data())
        distances = np.asarray(depth.get_data()).squeeze()
        player, _ = fade.compose(raw, distances)
        pixels = player[:, :, :3]
        assert pixels.shape == (360, 640, 3) and pixels.std() > 3
        Image.fromarray(pixels).save(output / view["file"])
        results.append(dict(file=view["file"], site=view["site"], ticks=view["ticks"], creek_v=observed))
        if len(results) % 6 == 0:
            print("CREEK", len(results), view["file"], flush=True)
    fade.close()
    assert len(results) == 90 and len(moving_contacts) == 90 and len(static_contacts) == 18
    return dict(candidate=read_json(root / "candidate.json")["build_id"], inputs=inputs, flow=cadence,
                contacts=static_contacts, crossing_contacts=moving_contacts, views=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "fixed", "crossing", "flow", "trace", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--bank-reference", type=Path)
    args = parser.parse_args()
    root = args.build.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    with gzip.open(args.trace, "rt", encoding="utf-8") as stream:
        sample = json.loads(next(stream))
    fixed, crossing, flow = (read_json(p) for p in (args.fixed, args.crossing, args.flow))
    sys.path.insert(0, str(root))
    sys.argv = sys.argv[:1]
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": True, "multi_gpu": False, "create_new_stage": False, "sync_loads": True,
                         "extra_args": ["--/app/settings/persistent=false", "--/renderer/scenePartitioning/enabled=true"]})
    status = 2
    try:
        bank = read_json(args.bank_reference) if args.bank_reference else None
        result = check(app, root, fixed, crossing, flow, sample, args.output, bank)
        (args.output / "native.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        status = 0
    except Exception:
        traceback.print_exc()
        sys.stderr.flush()
    finally:
        app.close(exit_code=status)


if __name__ == "__main__":
    main()
