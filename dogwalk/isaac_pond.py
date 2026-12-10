"""Run a native PhysX contact test on the exported DOGWALK map inside Isaac Sim."""

import importlib.metadata
import json
import math
from pathlib import Path
import sys
import traceback

folder = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent
run_dir = folder / "isaac-run"
run_dir.mkdir(exist_ok=True)
# Kit launch flags are local to this invocation, including the log and settings.
sys.argv = sys.argv[:1]
from isaacsim import SimulationApp

app = SimulationApp({"headless": True, "hide_ui": True, "width": 320, "height": 200,
                     "multi_gpu": False, "disable_viewport_updates": True,
                     "create_new_stage": False, "sync_loads": False,
                     "extra_args": ["--/app/enableStdoutOutput=false",
                                    "--/app/settings/persistent=false",
                                    "--/log/file=" + str(run_dir / "kit.log")]})

import carb.settings
from omni.physx import get_physx_interface, get_physx_scene_query_interface, get_physx_simulation_interface
from omni.physx.bindings._physx import SETTING_UPDATE_TO_USD
from pxr import Gf, PhysxSchema, Usd, UsdGeom, UsdPhysics, UsdShade, UsdUtils

import robots


def check():
    stage = Usd.Stage.Open(str(folder / "DOGWALK.usdc"))
    if not stage or not stage.GetPrimAtPath("/World/Environment"):
        raise RuntimeError("Could not open the DOGWALK environment")
    stage.SetEditTarget(stage.GetSessionLayer())
    cache = UsdUtils.StageCache.Get()
    stage_id = cache.Insert(stage).ToLongInt()
    carb.settings.get_settings().set(SETTING_UPDATE_TO_USD, True)
    scene = PhysxSchema.PhysxSceneAPI.Apply(stage.GetPrimAtPath("/World/Physics"))
    scene.CreateEnableGPUDynamicsAttr(False)
    scene.CreateBroadphaseTypeAttr("MBP")
    scene.CreateEnableSceneQuerySupportAttr(True)
    shoe = UsdShade.Material.Define(stage, "/World/ProbeMaterial")
    rubber = UsdPhysics.MaterialAPI.Apply(shoe.GetPrim())
    rubber.CreateStaticFrictionAttr(1.)
    rubber.CreateDynamicFrictionAttr(1.)
    rubber.CreateRestitutionAttr(0.)
    PhysxSchema.PhysxMaterialAPI.Apply(shoe.GetPrim()).CreateFrictionCombineModeAttr("min")
    recorded = json.loads((folder / "pond-trials.json").read_text())
    cone_x, cone_y, _ = recorded["cone_xyz"]
    solver = get_physx_simulation_interface()
    solver.attach_stage(stage_id)
    def ground_at(x, y):
        hit = get_physx_scene_query_interface().raycast_closest((x, y, .75), (0., 0., -1.), 1.0)
        return str(hit.get("collision", "")) if hit.get("hit") else ""
    # Check wheel clearance against the full level, including bushes and boulders.
    # Keep the first clear straight run starting on snow and finishing on the ice.
    lane = None
    try:
        solver.simulate(1/120., 0.)
        solver.fetch_results()
        for start_offset in (19.4, 18.4, 17.4, 16.4):
            for dx in (0., -.6, .6, -1.2, 1.2, -1.8, 1.8, -2.4, 2.4, -3.2, 3.2, -4., 4.):
                x, y = cone_x + dx, cone_y + start_offset
                if ground_at(x, y) != "/World/Ground/snow" or ground_at(x, cone_y+8.) != "/World/Ground/ice":
                    continue
                length = start_offset - 4.5
                clear = all(ground_at(x+w, y-length*i/64.) in ("/World/Ground/ice", "/World/Ground/snow")
                            for i in range(65) for w in (-.26, 0., .26))
                if clear:
                    lane = (x, y)
                    break
            if lane:
                break
        if not lane:
            raise RuntimeError("Could not find a clear bank-to-pond lane around the authored cone")
    finally:
        solver.detach_stage()
    trial_x, snow_y = lane
    trials = {}
    for surface, start_y in (("snow", snow_y), ("ice", cone_y+8.)):
        ground = stage.GetPrimAtPath("/World/Ground/" + surface)
        bound, _ = UsdShade.MaterialBindingAPI(ground).ComputeBoundMaterial("physics")
        if not ground.HasAPI(UsdPhysics.CollisionAPI) or not bound:
            raise RuntimeError(f"Missing physical surface {surface}")
        PhysxSchema.PhysxMaterialAPI.Apply(bound.GetPrim()).CreateFrictionCombineModeAttr("min")
        path = "/World/Probe_" + surface
        cube = UsdGeom.Cube.Define(stage, path)
        cube.CreateSizeAttr(1.)
        cube.AddTranslateOp().Set(Gf.Vec3d(trial_x, start_y, .071))
        cube.AddScaleOp().Set(Gf.Vec3f(.25, .30, .11))
        UsdPhysics.CollisionAPI.Apply(cube.GetPrim())
        UsdPhysics.MassAPI.Apply(cube.GetPrim()).CreateMassAttr(1.)
        body = UsdPhysics.RigidBodyAPI.Apply(cube.GetPrim())
        body.CreateVelocityAttr(Gf.Vec3f(0, -2., 0))
        PhysxSchema.PhysxRigidBodyAPI.Apply(cube.GetPrim()).CreateLinearDampingAttr(0.)
        UsdShade.MaterialBindingAPI.Apply(cube.GetPrim()).Bind(shoe, materialPurpose="physics")
        trials[surface] = {"body": path, "surface": str(ground.GetPath()), "x": trial_x,
                           "start_y": start_y, "mu": UsdPhysics.MaterialAPI(bound.GetPrim()).GetDynamicFrictionAttr().Get(),
                           "trace": []}
    solver.attach_stage(stage_id)
    try:
        dt = 1. / 120
        for i in range(480):
            solver.simulate(dt, i*dt)
            solver.fetch_results()
            if i == 0:
                for trial in trials.values():
                    hit = get_physx_scene_query_interface().raycast_closest(
                        (trial["x"]+.24, trial["start_y"], .7), (0., 0., -1.), 1.)
                    trial["hit"] = str(hit.get("collision", ""))
                    if not hit.get("hit") or trial["hit"] != trial["surface"]:
                        raise RuntimeError(f"Unexpected contact surface: {trial}")
            if i % 12 == 0 or i == 479:
                for trial in trials.values():
                    pose = get_physx_interface().get_rigidbody_transformation(trial["body"])
                    if not pose["ret_val"]:
                        raise RuntimeError(f"No native PhysX body {trial['body']}")
                    xyz = [float(v) for v in pose["position"]]
                    trial["trace"].append([round((i+1)*dt, 4), *[round(v, 5) for v in xyz]])
        for name, trial in trials.items():
            end = trial["trace"][-1]
            trial["distance_m"] = round(trial["start_y"] - end[2], 4)
            if not .045 < end[3] < .11 or abs(end[2] - trial["trace"][-4][2]) > .01:
                raise RuntimeError(f"{name} probe did not settle on the level: {end}")
        if not trials["ice"]["distance_m"] > trials["snow"]["distance_m"] > .05:
            raise RuntimeError("Surface grip comparison failed")
    finally:
        solver.detach_stage()
        cache.Erase(stage)
    return {"isaac_sim": importlib.metadata.version("isaacsim"), "source_revision": recorded["source_revision"],
            "physics": "Native CPU PhysX in Isaac Sim", "step_s": dt, "initial_speed_m_s": 2.0,
            "test_body": "Two identical 1 kg sliding blocks", "surfaces": trials,
            "clear_rover_lane": {"x": trial_x, "start_y": snow_y, "brake_y": cone_y+8.,
                                 "clearance_width_m": .52, "checked_stations": 65}}


# The original trial drove the rover's 0.105 m wheels at 21 rad/s. Slower robots drive at their own top speed.
TRIAL_SPEED_M_S = 21.0 * 0.105


def drive_rover():
    """Drive the stage's robot over snow onto the pond, cut the drives at the brake line and measure the slide."""
    stage = Usd.Stage.Open(str(folder / "DOGWALK-rover.usda"))
    stage.SetEditTarget(stage.GetSessionLayer())
    cache = UsdUtils.StageCache.Get()
    sid = cache.Insert(stage).ToLongInt()
    scene = PhysxSchema.PhysxSceneAPI.Apply(stage.GetPrimAtPath("/World/Physics"))
    scene.CreateEnableGPUDynamicsAttr(False)
    scene.CreateBroadphaseTypeAttr("MBP")
    scene.CreateEnableSceneQuerySupportAttr(True)
    config = json.loads((folder / "pond-trials.json").read_text())
    robot = robots.on_stage(stage)
    motors = [UsdPhysics.DriveAPI(stage.GetPrimAtPath(joint), "angular").GetTargetVelocityAttr()
              for joint in robot.wheel_joints]
    if len(motors) != 4 or not all(motors):
        raise RuntimeError(f"Expected four driven wheels on the {robot.title}")
    approach_speed = min(TRIAL_SPEED_M_S, robot.max_wheel_speed * robot.wheel_radius_m)
    start_height = None
    solver = get_physx_simulation_interface()
    solver.attach_stage(sid)
    previous = None
    approach, coast, seen = [], [], set()
    brake = None
    still = 0
    dt = 1 / 240.
    try:
        for i in range(6000):
            if i == 120:
                for motor in motors:
                    motor.Set(math.degrees(approach_speed / robot.wheel_radius_m))
            solver.simulate(dt, i*dt)
            solver.fetch_results()
            pose = get_physx_interface().get_rigidbody_transformation(robot.base)
            if not pose["ret_val"]:
                raise RuntimeError(f"{robot.title} chassis missing in native solver")
            x, y, z = map(float, pose["position"])
            qx, qy, qz, qw = map(float, pose["rotation"])
            speed = math.hypot(x-previous[0], y-previous[1]) / dt if previous else 0.
            previous = (x, y)
            if i == 119:  # settled on its wheels, just before the drives start
                start_height = z
            if start_height is not None and abs(z - start_height) > .08:
                raise RuntimeError(f"{robot.title} left the floor at {(x,y,z)}")
            at_line = brake is None and y <= config["cone_xyz"][1]+8.
            if i % 4 == 0 or at_line:
                ahead, left, up = robot.ground_probe
                probe = Gf.Vec3d(x, y, z) + Gf.Rotation(Gf.Quatd(qw, qx, qy, qz)).TransformDir(Gf.Vec3d(ahead, left, up))
                hit = get_physx_scene_query_interface().raycast_closest(tuple(probe),(0.,0.,-1.),.65)
                surface_path = str(hit.get("collision", ""))
                label = surface_path.rsplit("/", 1)[-1] if surface_path.startswith("/World/Ground/") else ""
                if label:
                    seen.add(label)
                point = {"t": round((i+1)*dt, 5), "xyz": [round(v, 6) for v in (x,y,z)],
                         "wxyz": [round(v, 6) for v in (qw,qx,qy,qz)], "speed": round(speed, 5),
                         "contact": [label] if label else []}
                (coast if brake else approach).append(point)
                if at_line:
                    brake = point
                    for motor in motors:
                        motor.Set(0.)
            if brake:
                still = still+1 if speed < .05 else 0
            if still >= 48:
                break
        else:
            raise RuntimeError(f"Rover did not complete the drive and stop, last xy={previous}, brake={brake}")
        if not {"snow","ice"}.issubset(seen) or not 1.4 < brake["speed"] < 2.8 or not coast:
            raise RuntimeError(f"Unexpected surface or brake speed: {seen}, {brake}")
        dist = math.hypot(x-brake["xyz"][0], y-brake["xyz"][1])
        return {"source_revision": config["source_revision"], "simulator": "NVIDIA Isaac Sim " + importlib.metadata.version("isaacsim"),
                "cone_xyz": config["cone_xyz"], "start_xyz": config["start_xyz"], "brake": brake, "approach": approach,
                "surface_label_source": "PhysX ray just ahead of the robot along its heading",
                "robot": robot.title, "approach_speed_m_s": approach_speed,
                "runs": {"ice": {"trajectory": coast, "end": coast[-1], "braking_distance_m": round(dist,4),
                                 "stop_time_s": round(coast[-1]["t"]-brake["t"],3)}}}
    finally:
        solver.detach_stage()
        cache.Erase(stage)


if __name__ == "__main__":
    status = 0
    try:
        observations = check()
        (folder / "isaac-results.json").write_text(json.dumps(observations, indent=2) + "\n")
        print("DOGWALK_ISAAC_PASS", {k: v["distance_m"] for k, v in observations["surfaces"].items()}, flush=True)
        if (folder / "DOGWALK-rover.usda").is_file():
            rover_result = drive_rover()
            (folder / "isaac-rover.json").write_text(json.dumps(rover_result, indent=2) + "\n")
            print("DOGWALK_ISAAC_ROVER_PASS", rover_result["runs"]["ice"]["braking_distance_m"], flush=True)
    except Exception:
        (run_dir / "failure.txt").write_text(traceback.format_exc())
        traceback.print_exc()
        status = 1
    app.close()
    sys.exit(status)
