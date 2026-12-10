"""Export and run a paired, deterministic braking experiment on DOGWALK's pond."""

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from game_world import BUILD, REVISION, UPSTREAM, Z_UP, GameWorld
from terrain import SURFACES, surface_meshes


def numbers(values):
    return " ".join(f"{v:.8g}" for v in np.asarray(values).ravel())


def add(parent, tag, **attributes):
    return ET.SubElement(parent, tag, {k: str(v) for k, v in attributes.items()})


def add_ground(assets, bodies, faces):
    for surface, triangles in faces.items():
        for i, tri in enumerate(triangles):
            # One convex prism per triangle preserves the concave shoreline in MuJoCo.
            centre = tri.mean(axis=0)
            upper = tri-centre
            verts = np.vstack((upper, upper-[0, 0, 0.09]))
            name = f"{surface}_{i}"
            add(assets, "mesh", name=name, vertex=numbers(verts),
                face="0 1 2 5 4 3 0 3 4 0 4 1 1 4 5 1 5 2 2 5 3 2 3 0")
            mu = SURFACES[surface]["sliding_friction"]
            rgba = "0.51 0.79 0.9 1" if surface == "ice" else "0.89 0.91 0.96 1"
            add(bodies, "geom", type="mesh", mesh=name, name=name, pos=numbers(centre),
                priority="1", friction=f"{mu} 0.005 0.0001", condim="3", rgba=rgba)


def make_model(world, output):
    cone = (Z_UP @ world.placement("PR-traffic_cone", "Items"))[:3, 3]
    x = cone[0] - 1.2  # Clear approach around the shoreline bush, verified on the full map in PhysX.
    y = cone[1]
    bounds = (x-2.5, y-2.8, x+2.5, y+20.5)
    faces = surface_meshes(world, bounds)
    root = ET.Element("mujoco", model="DOGWALK frozen pond brake trial")
    add(root, "compiler", angle="radian", autolimits="true")
    add(root, "option", timestep="0.002", integrator="implicitfast", gravity="0 0 -9.81",
        cone="elliptic", iterations="80")
    visual = add(root, "visual")
    add(visual, "global", azimuth="155", elevation="-28")
    add(root, "statistic", center=numbers([x, y+10, 0]), extent="10")
    assets = add(root, "asset")
    bodies = add(root, "worldbody")
    add(bodies, "light", pos=numbers([x, y+6, 14]), dir="0.25 0.1 -1", directional="true")
    camera = [x-5, y+13, 4]
    add(bodies, "camera", name="pond", pos=numbers(camera), xyaxes="0 -1 0 0.55 0 0.835", fovy="63")
    add_ground(assets, bodies, faces)

    # The authored traffic cone is the destination marker; the trial stops short of it.
    add(bodies, "site", name="authored_cone_location", type="cylinder",
        pos=numbers([cone[0], y, 0.23]), size="0.22 0.22", rgba="0.98 0.28 0.07 1")
    start = np.array([x, y+19.4, 0.150])
    rover = add(bodies, "body", name="rover", pos=numbers(start), quat="0.70710678 0 0 -0.70710678")
    add(rover, "freejoint", name="base")
    add(rover, "geom", name="chassis", type="box", size="0.245 0.143 0.055",
        pos="0 0 0.075", mass="7.5", rgba="0.11 0.34 0.29 1")
    add(rover, "camera", name="front", pos="0.20 0 0.24", xyaxes="0 -1 0 0.15 0 0.989")
    actuators = add(root, "actuator")
    for axle, dx in (("front", .17), ("rear", -.17)):
        for side, dy in (("left", .166), ("right", -.166)):
            name = f"{axle}_{side}"
            wheel = add(rover, "body", name=name, pos=numbers([dx, dy, 0]))
            add(wheel, "joint", name=name, type="hinge", axis="0 1 0", damping=".02")
            add(wheel, "geom", name=name, type="cylinder", quat=".70710678 .70710678 0 0",
                size=".105 .033", mass=".36", condim="3", friction="1 .005 .0001", rgba=".15 .16 .2 1")
            add(actuators, "velocity", name=name, joint=name, kv="1.5", ctrlrange="-35 35", forcerange="-9 9")
    ET.indent(root)
    filename = output / "pond.xml"
    ET.ElementTree(root).write(filename, encoding="utf-8", xml_declaration=True)
    return filename, cone, start


def contacts(model, data):
    surfaces = set()
    for c in data.contact:
        for gid in c.geom:
            name = model.geom(int(gid)).name
            if name.startswith(("ice_", "snow_")):
                surfaces.add(name.split("_")[0])
    return sorted(surfaces)


def sample(model, data):
    return {"t": round(data.time, 5), "xyz": data.qpos[:3].round(6).tolist(),
            "wxyz": data.qpos[3:7].round(6).tolist(), "speed": round(float(np.linalg.norm(data.qvel[:2])), 6),
            "contact": contacts(model, data)}


def run_pair(path, cone, start):
    model = mujoco.MjModel.from_xml_path(str(path))
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    while data.time < .4:
        mujoco.mj_step(model, data)
    trace = []
    brake_y = cone[1]+8.0
    for step in range(5500):
        data.ctrl[:] = 21
        mujoco.mj_step(model, data)
        if step % 10 == 0:
            trace.append(sample(model, data))
        if data.qpos[1] <= brake_y:
            break
    else:
        raise RuntimeError("Rover did not reach the brake line")
    if not {"snow", "ice"}.issubset({c for f in trace for c in f["contact"]}):
        raise RuntimeError("The approach must make wheel contact with both surfaces")
    mode = mujoco.mjtState.mjSTATE_INTEGRATION
    snapshot = np.zeros(mujoco.mj_stateSize(model, mode))
    mujoco.mj_getState(model, data, snapshot, mode)
    brake = sample(model, data)
    if brake["contact"] != ["ice"] or not 1.7 < brake["speed"] < 2.4:
        raise RuntimeError(f"Unexpected initial brake state: {brake}")
    results = {}
    for label, coefficient in (("ice", SURFACES["ice"]["sliding_friction"]),
                               ("snow_grip_control", SURFACES["snow"]["sliding_friction"])):
        sim = mujoco.MjModel.from_xml_path(str(path))
        for i in range(sim.ngeom):
            if sim.geom(i).name.startswith("ice_"):
                sim.geom_friction[i, 0] = coefficient
        state = mujoco.MjData(sim)
        mujoco.mj_setState(sim, state, snapshot, mode)
        mujoco.mj_forward(sim, state)
        state.ctrl[:] = 0
        still_time = 0.
        recording = []
        for step in range(4500):
            mujoco.mj_step(sim, state)
            speed = np.linalg.norm(state.qvel[:2])
            still_time = still_time + sim.opt.timestep if speed < .05 else 0.
            if step % 10 == 0:
                recording.append(sample(sim, state))
            if still_time >= .20:
                break
        else:
            raise RuntimeError(f"Rover did not stop in {label}")
        end = sample(sim, state)
        if end["contact"] != ["ice"] or state.qpos[2] < .05:
            raise RuntimeError(f"Rover left the trial surface in {label}")
        results[label] = {"sliding_friction": coefficient, "braking_distance_m":
                          round(float(np.linalg.norm(state.qpos[:2]-np.asarray(brake["xyz"][:2]))), 4),
                          "stop_time_s": round(state.time-brake["t"], 3), "end": end, "trajectory": recording}
    if results["ice"]["braking_distance_m"] <= results["snow_grip_control"]["braking_distance_m"]:
        raise RuntimeError("Lower grip did not yield a longer stopping distance")
    return {"source_revision": REVISION, "simulator": f"MuJoCo {mujoco.__version__}",
            "source_axes_to_simulation": "(x, y, z) -> (x, -z, y)",
            "robot": "Four-wheel experimental rover, 0.105 m wheel radius",
            "conditions": SURFACES, "cone_xyz": cone.tolist(), "start_xyz": start.tolist(),
            "brake": brake, "approach": trace, "runs": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=UPSTREAM)
    parser.add_argument("--output", type=Path, default=BUILD)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    xml, cone, start = make_model(GameWorld(args.source), args.output)
    result = run_pair(xml, cone, start)
    (args.output / "pond-trials.json").write_text(json.dumps(result, indent=2)+"\n")
    print("Brake speed:", result["brake"]["speed"], "m/s")
    for name, run in result["runs"].items():
        print(name, run["braking_distance_m"], "m")


if __name__ == "__main__":
    main()
