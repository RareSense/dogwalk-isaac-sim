"""Run the gate experiment (gate_scenario.CASES) in Isaac Sim on the native stage with its robot.

    python check_gate_physics.py <scene folder with DOGWALK-Simulation.usda> <output.json>

For each case the stage is reloaded, the hinge is set up as the case requires (latched: limits of
+-LOCK_SLACK_DEG and target 0; unlocked: the stage's limits and drive, opening torque limited to a
child's push), the robot is placed, and native CPU PhysX steps at 240 Hz while the shared gate rule reads
the leaf angle and the robot's pose. Wildlife is deactivated so birds cannot nudge the bodies.
"""
import json
import math
from pathlib import Path
import sys
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

from isaacsim import SimulationApp  # noqa: E402

app = SimulationApp({"headless": True, "multi_gpu": False, "extra_args": ["--/app/settings/persistent=false"]})

from omni.physx import get_physx_interface, get_physx_simulation_interface  # noqa: E402
from pxr import Gf, PhysxSchema, Usd, UsdPhysics, UsdUtils  # noqa: E402

import gate_scenario as g  # noqa: E402
from gate_rule import PASSABLE_ANGLE_DEG  # noqa: E402
import robots  # noqa: E402
from isaac_objects import set_orientation  # noqa: E402

HINGE = "/World/GateHinge"
LEAF = "/World/LiveObjects/gate/GEO_fence_gate"
DT = 1 / 240.
CONTROL_EVERY = 6          # 40 Hz control and sampling
# Stage drive gains (build_scene.py): 8 N m per degree, 1.4 N m s per degree.
STIFFNESS, DAMPING = 8.0, 1.4


def yaw_of(rotation_xyzw) -> float:
    qx, qy, qz, qw = rotation_xyzw
    return math.degrees(math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz)))


def prepare(stage, case, robot):
    """Gate set-up and robot placement for one case, authored before the simulation starts."""
    for path in ("/World/Wildlife",):
        prim = stage.GetPrimAtPath(path)
        if prim:
            prim.SetActive(False)
    hinge = UsdPhysics.RevoluteJoint(stage.GetPrimAtPath(HINGE))
    drive = UsdPhysics.DriveAPI(hinge.GetPrim(), "angular")
    drive.GetStiffnessAttr().Set(STIFFNESS)
    drive.GetDampingAttr().Set(DAMPING)
    if case.unlocked:
        hinge.GetLowerLimitAttr().Set(-g.LIMIT_DEG)
        hinge.GetUpperLimitAttr().Set(1.0)
        drive.GetMaxForceAttr().Set(g.OPENING_TORQUE_NM)
        drive.GetTargetPositionAttr().Set(-g.OPEN_TARGET_DEG)
    else:
        hinge.GetLowerLimitAttr().Set(-g.LOCK_SLACK_DEG)
        hinge.GetUpperLimitAttr().Set(g.LOCK_SLACK_DEG)
        drive.GetTargetPositionAttr().Set(0.0)
    x, y, yaw = g.start_pose_world(case)
    ground = g.HINGE_XYZ[2] - g.LEAF_BOTTOM_BELOW_HINGE_M
    base_height = robot.wheel_radius_m - robot.axle_above_base_m
    root = stage.GetPrimAtPath(robots.ROOT)
    root.GetAttribute("xformOp:translate").Set(Gf.Vec3d(x, y, ground + base_height + .05))
    set_orientation(root.GetAttribute("xformOp:orient"), Gf.Rotation(Gf.Vec3d(0, 0, 1), yaw).GetQuat())


def run_case(scene, case):
    stage = Usd.Stage.Open(str(scene / "DOGWALK-Simulation.usda"))
    stage.SetEditTarget(stage.GetSessionLayer())
    robot = robots.on_stage(stage)
    prepare(stage, case, robot)
    PhysxSchema.PhysxSceneAPI.Apply(stage.GetPrimAtPath("/World/Physics")).CreateEnableGPUDynamicsAttr(False)
    motors = [(joint in robot.left_wheel_joints, UsdPhysics.DriveAPI(stage.GetPrimAtPath(joint), "angular").GetTargetVelocityAttr())
              for joint in robot.wheel_joints]
    hinge_yaw = g.HINGE_YAW_DEG
    cache = UsdUtils.StageCache.Get()
    stage_id = cache.Insert(stage).ToLongInt()
    solver = get_physx_simulation_interface()
    solver.attach_stage(stage_id)
    physx = get_physx_interface()
    trace, previous_angle = [], None
    try:
        for step in range(int(case.seconds / DT)):
            solver.simulate(DT, step * DT)
            solver.fetch_results()
            if step % CONTROL_EVERY:
                continue
            leaf = physx.get_rigidbody_transformation(LEAF)
            body = physx.get_rigidbody_transformation(robot.base)
            if not (leaf["ret_val"] and body["ret_val"]):
                raise RuntimeError("The gate leaf or the robot is missing from the solver")
            angle = (yaw_of(leaf["rotation"]) - hinge_yaw + 180) % 360 - 180
            speed = 0.0 if previous_angle is None else (angle - previous_angle) / (CONTROL_EVERY * DT)
            previous_angle = angle
            pose = (float(body["position"][0]), float(body["position"][1]), yaw_of(body["rotation"]))
            t = step * DT
            state, story_state = g.step_states(case, angle, speed, pose, t)
            forward = g.drive_command(case, state, pose) if t > 0.5 else 0.0   # settle on the wheels first
            for _, velocity in motors:
                velocity.Set(math.degrees(forward / robot.wheel_radius_m))
            trace.append({"t": round(t, 4), "angle_deg": round(angle, 3), "state": state, "story_state": story_state,
                          "robot": [round(v, 4) for v in pose]})
    finally:
        solver.detach_stage()
        cache.Erase(stage)
    return {**g.judge(case, trace), "robot": robot.title, "trace": trace[::4]}


def main():
    scene, output = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    results = [run_case(scene, case) for case in g.CASES]
    report = {"simulator": "NVIDIA Isaac Sim (native CPU PhysX, 240 Hz)", "opening_torque_nm": g.OPENING_TORQUE_NM,
              "passable_angle_deg": PASSABLE_ANGLE_DEG, "all_passed": all(r["passed"] for r in results), "cases": results}
    output.write_text(json.dumps(report, indent=2))
    print("GATE_PHYSICS", "PASS" if report["all_passed"] else "FAIL",
          {r["case"]: (r["final_state"], r["final_angle_deg"], r["checks"]) for r in results}, flush=True)
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    status = 1
    try:
        status = main()
    except Exception:
        traceback.print_exc()
    app.close()
    sys.exit(status)
