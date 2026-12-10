"""Run the gate experiment (gate_scenario.CASES) in MuJoCo, with the same rule as Isaac Sim.

    python gate_trial_mujoco.py <output.json>

The model is built from gate_scenario: the leaf (size, mass, hinge, +-94 degree limit), the stage's
drive gains converted to MuJoCo units, the opening torque limit, and a Clearpath Jackal with the
library model's wheel layout and Clearpath's mass on snow-friction ground (0.65; the ground's friction
wins, as with Isaac's "min" combining). Only the gate and robot are modelled: the comparison is about
what the rule reads from each simulator, not about the rest of the map.
"""
import json
import math
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import mujoco

import gate_scenario as g
from gate_rule import PASSABLE_ANGLE_DEG
from robots import JACKAL

SNOW_FRICTION = 0.65
CHASSIS = (0.21, 0.155)              # half length, half width of the chassis between the wheels
CHASSIS_Z = (0.065, 0.25)            # ground clearance and height (Clearpath)
WHEEL_MASS, TOTAL_MASS = 0.477, 17.0
WHEELBASE_HALF, TRACK_HALF = 0.131, JACKAL.track_m / 2
WHEEL_WIDTH = 0.04
DT = 0.002
CONTROL_EVERY = 12                   # 41.7 Hz control and sampling
# Stage gains are per degree (8 N m/deg, 1.4 N m s/deg); MuJoCo works per radian.
KP = 8.0 * 180 / math.pi
KV = 1.4 * 180 / math.pi


def numbers(values):
    return " ".join(f"{v:.8g}" for v in values)


def add(parent, tag, **attributes):
    return ET.SubElement(parent, tag, {k: str(v) for k, v in attributes.items()})


def build(case):
    root = ET.Element("mujoco", model=f"DOGWALK gate trial: {case.name}")
    add(root, "compiler", angle="degree", autolimits="true")
    add(root, "option", timestep=str(DT), integrator="implicitfast", gravity="0 0 -9.81", cone="elliptic")
    world = add(root, "worldbody")
    ground_z = g.HINGE_XYZ[2] - g.LEAF_BOTTOM_BELOW_HINGE_M
    add(world, "geom", name="snow", type="plane", size="20 20 0.1", pos=numbers((g.HINGE_XYZ[0], g.HINGE_XYZ[1], ground_z)),
        friction=f"{SNOW_FRICTION} 0.005 0.0001", priority="1")
    # Gate leaf on its hinge. The hinge frame is turned like the stage's joint frame.
    leaf_body = add(world, "body", name="leaf", pos=numbers(g.HINGE_XYZ), euler=f"0 0 {g.HINGE_YAW_DEG}")
    limit = (-g.LIMIT_DEG, 1.0) if case.unlocked else (-g.LOCK_SLACK_DEG, g.LOCK_SLACK_DEG)
    add(leaf_body, "joint", name="hinge", type="hinge", axis="0 0 1", range=numbers(limit), damping="0")
    centre = ((g.LEAF_START_M + g.LEAF_END_M) / 2, 0, (g.LEAF_HEIGHT_M / 2) - g.LEAF_BOTTOM_BELOW_HINGE_M)
    add(leaf_body, "geom", name="leaf", type="box", mass=str(g.LEAF_MASS_KG), pos=numbers(centre),
        size=numbers(((g.LEAF_END_M - g.LEAF_START_M) / 2, g.LEAF_THICKNESS_M / 2, g.LEAF_HEIGHT_M / 2)))
    x, y, yaw = g.start_pose_world(case)
    actuators = add_jackal(root, world, x, y, ground_z, yaw)
    add(actuators, "position", name="gate", joint="hinge", kp=f"{KP:.6g}", kv=f"{KV:.6g}",
        forcerange=numbers((-g.OPENING_TORQUE_NM, g.OPENING_TORQUE_NM)) if case.unlocked else "-1000 1000")
    return mujoco.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))


def add_jackal(root, world, x, y, ground_z, yaw):
    """Add the four physical wheels and drive actuators. The MJCF compiler uses degrees."""
    base_height = JACKAL.wheel_radius_m - JACKAL.axle_above_base_m
    robot = add(world, "body", name="robot", pos=numbers((x, y, ground_z + base_height + .01)), euler=f"0 0 {yaw}")
    add(robot, "freejoint", name="robot")
    chassis_mass = TOTAL_MASS - 4 * WHEEL_MASS
    bottom, top = CHASSIS_Z[0] - base_height, CHASSIS_Z[1] - base_height
    add(robot, "geom", name="chassis", type="box", mass=str(chassis_mass), pos=numbers((0, 0, (bottom + top) / 2)),
        size=numbers((CHASSIS[0], CHASSIS[1], (top - bottom) / 2)))
    actuators = add(root, "actuator")
    for fx, side in ((1, "front"), (-1, "rear")):
        for fy, lr in ((1, "left"), (-1, "right")):
            name = f"{side}_{lr}"
            wheel = add(robot, "body", name=name, pos=numbers((fx * WHEELBASE_HALF, fy * TRACK_HALF, JACKAL.axle_above_base_m)))
            add(wheel, "joint", name=name, type="hinge", axis="0 1 0")
            add(wheel, "geom", type="cylinder", mass=str(WHEEL_MASS), size=numbers((JACKAL.wheel_radius_m, WHEEL_WIDTH / 2)),
                euler="90 0 0", friction="1 0.005 0.0001")
            add(actuators, "velocity", name=name, joint=name, kv="200", forcerange="-60 60")
    return actuators


def run_case(case):
    model = build(case)
    data = mujoco.MjData(model)
    hinge = model.joint("hinge").qposadr[0]
    robot = model.joint("robot").qposadr[0]
    wheels = [model.actuator(f"{s}_{lr}").id for s in ("front", "rear") for lr in ("left", "right")]
    data.ctrl[model.actuator("gate").id] = math.radians(-g.OPEN_TARGET_DEG) if case.unlocked else 0.0
    trace, previous = [], None
    for step in range(int(case.seconds / DT)):
        mujoco.mj_step(model, data)
        if step % CONTROL_EVERY:
            continue
        angle = math.degrees(data.qpos[hinge])
        speed = 0.0 if previous is None else (angle - previous) / (CONTROL_EVERY * DT)
        previous = angle
        qw, qx, qy, qz = data.qpos[robot + 3:robot + 7]
        yaw = math.degrees(math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz)))
        pose = (float(data.qpos[robot]), float(data.qpos[robot + 1]), yaw)
        t = step * DT
        state, story_state = g.step_states(case, angle, speed, pose, t)
        forward = g.drive_command(case, state, pose) if t > 0.5 else 0.0   # settle on the wheels first
        for actuator in wheels:
            data.ctrl[actuator] = forward / JACKAL.wheel_radius_m
        trace.append({"t": round(t, 4), "angle_deg": round(angle, 3), "state": state, "story_state": story_state,
                      "robot": [round(v, 4) for v in pose]})
    return {**g.judge(case, trace), "robot": "Clearpath Jackal (box chassis, four driven wheels)", "trace": trace[::4]}


def main():
    output = Path(sys.argv[1]).resolve()
    results = [run_case(case) for case in g.CASES]
    report = {"simulator": f"MuJoCo {mujoco.__version__} ({1 / DT:.0f} Hz)", "opening_torque_nm": g.OPENING_TORQUE_NM,
              "passable_angle_deg": PASSABLE_ANGLE_DEG, "all_passed": all(r["passed"] for r in results), "cases": results}
    output.write_text(json.dumps(report, indent=2))
    print("GATE_MUJOCO", "PASS" if report["all_passed"] else "FAIL",
          {r["case"]: (r["final_state"], r["final_angle_deg"], r["checks"]) for r in results}, flush=True)
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
