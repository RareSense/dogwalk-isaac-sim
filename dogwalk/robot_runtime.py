"""Shared solver for a native Isaac stage, driven in fixed wheel-command intervals."""
import math

import numpy as np
import omni.physics.tensors
import omni.timeline
from isaacsim.core.simulation_manager import SimulationManager
from omni.physx import get_physx_interface, get_physx_scene_query_interface, get_physx_simulation_interface
from pxr import Gf, PhysicsSchemaTools, PhysxSchema, UsdGeom, UsdPhysics

from isaac_objects import WorldObjects, place_in_clearing, set_orientation
import robots


ACTORS = "/World/GameCharacters/"
TICKS = 12


def create_character(stage, name, spec):
    path = ACTORS + name
    if spec["kind"] == "sphere":
        shape = UsdGeom.Sphere.Define(stage, path)
    else:
        shape = UsdGeom.Capsule.Define(stage, path)
        shape.CreateAxisAttr("Z")
        # USD capsule height is the cylinder length. Godot includes both caps.
        shape.CreateHeightAttr(max(0., spec["height"] - 2 * spec["radius"]))
    shape.CreateRadiusAttr(spec["radius"])
    x, y, z, qx, qy, qz, qw = spec["pose"]
    shape.AddTranslateOp().Set(Gf.Vec3d(x, y, z))
    shape.AddOrientOp().Set(Gf.Quatf(qw, qx, qy, qz))
    shape.CreateVisibilityAttr(UsdGeom.Tokens.invisible)
    UsdPhysics.CollisionAPI.Apply(shape.GetPrim())
    UsdPhysics.RigidBodyAPI.Apply(shape.GetPrim()).CreateKinematicEnabledAttr(True)
    PhysxSchema.PhysxContactReportAPI.Apply(shape.GetPrim()).CreateThresholdAttr(0.)


def pose_robot(stage, axle_point, forward):
    """Before simulation starts, turn and move the robot so its wheel axle is at `axle_point` and it
    faces `forward` (a world direction). Library robots move through their root transform; the original
    rover's bodies each carry their own."""
    robot = robots.on_stage(stage)
    base = UsdGeom.Xformable(stage.GetPrimAtPath(robot.base)).ComputeLocalToWorldTransform(0)
    old_axle = base.Transform(Gf.Vec3d(0, 0, robot.axle_above_base_m))
    old_forward = base.TransformDir(Gf.Vec3d(1, 0, 0))
    delta = math.atan2(forward[1], forward[0]) - math.atan2(old_forward[1], old_forward[0])
    rotation = Gf.Rotation(Gf.Vec3d(0,0,1), math.degrees(delta))
    root = stage.GetPrimAtPath(robots.ROOT)
    translate = root.GetAttribute("xformOp:translate")
    if translate and translate.HasAuthoredValue():
        orient = root.GetAttribute("xformOp:orient")
        translate.Set(axle_point + rotation.TransformDir(translate.Get() - old_axle))
        set_orientation(orient, rotation.GetQuat() * Gf.Quatd(orient.Get()))
        return
    for prim in root.GetChildren():
        if prim.HasAPI(UsdPhysics.RigidBodyAPI):
            pos = prim.GetAttribute("xformOp:translate")
            orient = prim.GetAttribute("xformOp:orient")
            pos.Set(axle_point + rotation.TransformDir(pos.Get() - old_axle))
            set_orientation(orient, rotation.GetQuat() * Gf.Quatd(orient.Get()))


def place_at_gate(stage, world):
    """Face the robot towards the gate, its axle 1.45 m before the probe centre and 8 cm below it."""
    origin, forward = world.rays[1]
    center = origin + .45 * forward
    axle = Gf.Vec3d(*(center - 1.45 * forward))
    axle[2] = center[2] - .08
    pose_robot(stage, axle, forward)


def place_in_gate_swing(stage, world):
    """The gate experiment's blocked case (gate_scenario.py): inside the leaf's swing on the far side,
    facing along the fence, at the same axle height as the gate start."""
    import gate_scenario
    case = next(c for c in gate_scenario.CASES if c.name == "blocked")
    x, y, yaw = gate_scenario.start_pose_world(case)
    origin, forward = world.rays[1]
    height = (origin + .45 * forward)[2] - .08
    pose_robot(stage, Gf.Vec3d(x, y, height), (math.cos(math.radians(yaw)), math.sin(math.radians(yaw)), 0.))


def configure_scene(stage, layer=None):
    stage.SetEditTarget(stage.GetSessionLayer() if layer is None else layer)
    scene = PhysxSchema.PhysxSceneAPI.Apply(stage.GetPrimAtPath("/World/Physics"))
    scene.CreateEnableGPUDynamicsAttr(False)
    scene.CreateBroadphaseTypeAttr("MBP")
    scene.CreateEnableSceneQuerySupportAttr(True)
    robot = robots.on_stage(stage)
    motors = []
    for joint in robot.wheel_joints:
        prim = stage.GetPrimAtPath(joint)
        if not prim or not prim.HasAPI(UsdPhysics.DriveAPI):
            raise RuntimeError(f"The {robot.title} has no driven wheel at {joint}")
        motors.append((joint in robot.left_wheel_joints, UsdPhysics.DriveAPI(prim, "angular").GetTargetVelocityAttr()))
    dt = 1 / 240.
    # Isaac 6.2 tracks newly created scenes. Register the one loaded from USD
    # before setup, which otherwise creates a second scene at /PhysicsScene.
    SimulationManager.set_default_physics_scene("/World/Physics")
    SimulationManager.setup_simulation(dt=dt, device="cpu")
    physics_scenes = [p for p in stage.Traverse() if p.IsA(UsdPhysics.Scene)]
    if len(physics_scenes) != 1:
        raise RuntimeError(f"Expected one simulation scene, found {[str(p.GetPath()) for p in physics_scenes]}")
    return dt, motors


def gate_report(stage, world, robot_pose, t, previous_angle, interval, leaf_path=None):
    """The physical gate as the shared rule reads it, for the robot and for Pinda (gate_rule.py). `robot_pose` is
    (x, y, yaw in degrees); `leaf_path`, the leaf's prim (the native player mirrors it under /World/Gameplay)."""
    from gate_rule import GateReading, gate_state
    from gate_scenario import doorway_clear
    from simulation.gate_mechanism import LEAF, leaf_angle_deg
    angle = leaf_angle_deg(stage, get_physx_interface(), leaf_path or LEAF)
    speed = 0. if previous_angle is None else (angle - previous_angle) / interval
    since = t - world.unlocked_at if world.unlocked else 0.
    views = {observer: gate_state(GateReading(bool(world.unlocked), abs(angle), speed, clear, since))
             for observer, clear in (("robot", True), ("story", doorway_clear(*robot_pose)))}
    return {"angle_deg": round(angle, 3), "unlocked": bool(world.unlocked), **views}


def run_robot(context, stage, folder, first, dt, motors, physical_gate=False):
    """Receive commands via send(). Yield the measured state after 12 PhysX substeps.

    With physical_gate the story only latches or unlocks the gate; Isaac swings it, and every result
    carries world["gate_physical"]: the measured angle and the gate as the robot and as Pinda see it."""
    robot = robots.on_stage(stage)
    world = (WorldObjects(stage, folder/"DOGWALK-interactions.json", first["world"], physical_gate=physical_gate)
             if "world" in first else None)
    gate_angle = None
    if first.get("start") == "clearing":
        place_in_clearing(stage)
    elif first.get("start") == "gate":
        place_at_gate(stage, world)
    elif first.get("start") == "gate_blocking":
        place_in_gate_swing(stage, world)
    specs = first.get("actors", {})
    for name, spec in specs.items():
        create_character(stage, name, spec)
    contacts = set()

    def on_contacts(headers, _data):
        for header in headers:
            if not header.num_contact_data:
                continue
            a, b = (str(PhysicsSchemaTools.intToSdfPath(path)) for path in (header.actor0, header.actor1))
            if a.startswith("/World/Rover/") and b.startswith(ACTORS):
                contacts.add(b[len(ACTORS):])
            elif b.startswith("/World/Rover/") and a.startswith(ACTORS):
                contacts.add(a[len(ACTORS):])

    contact_subscription = get_physx_simulation_interface().subscribe_contact_report_events(on_contacts)
    timeline = omni.timeline.get_timeline_interface()
    timeline.play()
    timeline.commit()
    SimulationManager.initialize_physics()
    tensors = omni.physics.tensors.create_simulation_view("numpy", stage_id=context.get_stage_id(), backend="physx")
    tensors.set_subspace_roots("/")
    views = {name:tensors.create_rigid_body_view(ACTORS + name) for name in specs}
    parts = world.physics_parts() if world else {}
    for key, part in parts.items():
        views[key] = tensors.create_rigid_body_view(str(part.body.GetPath()))
    if any(view.count != 1 for view in views.values()):
        raise RuntimeError("A character collider did not load in PhysX")
    last_targets = {name:np.array(spec["pose"], dtype=np.float32) for name, spec in specs.items()}
    last_targets.update({key:part.pose.copy() for key, part in parts.items()})
    body_index = np.array([0], dtype=np.uint32)
    tick = 0
    previous = None
    command = first
    try:
        while True:
            limit = robot.max_wheel_speed
            left, right = (max(-limit, min(limit, float(command[k]))) for k in ("left","right"))
            for is_left, drive in motors:
                drive.Set(math.degrees(left if is_left else right))
            targets = {name:np.array(item["pose"], dtype=np.float32) for name, item in command.get("actors", {}).items()}
            if world:
                world.update(command["world"], t=tick*dt)
                for key, part in parts.items():
                    if not np.allclose(part.pose, last_targets[key], atol=1e-6, rtol=0.):
                        targets[key] = part.pose.copy()
            for name, target in targets.items():
                if np.dot(target[3:], last_targets[name][3:]) < 0:
                    target[3:] *= -1
                # A scene reload or save restore can place an actor across the map.
                # Move that collider directly instead of sweeping it through the rover.
                if np.linalg.norm(target[:3] - last_targets[name][:3]) > 1.25:
                    views[name].set_transforms(target.reshape(1, 7), body_index)
                    last_targets[name] = target

            def set_targets(fraction):
                for name, target in targets.items():
                    pose = last_targets[name] + fraction * (target - last_targets[name])
                    pose[3:] /= np.linalg.norm(pose[3:])
                    views[name].set_kinematic_targets(pose.reshape(1, 7), body_index)

            def next_target(step, total):
                if step < total:
                    set_targets((step + 1) / total)

            contacts.clear()
            set_targets(1 / TICKS)
            SimulationManager.step(steps=TICKS, callback=next_target if targets else None)
            last_targets.update(targets)
            errors = {n:float(np.linalg.norm(views[n].get_transforms()[0, :3] - target[:3]))
                      for n, target in targets.items()}
            actor_error = max((errors.get(n, 0.) for n in specs), default=0.)
            tick += TICKS
            pose = get_physx_interface().get_rigidbody_transformation(robot.base)
            if not pose["ret_val"]:
                raise RuntimeError("No pose from PhysX")
            x,y,z = map(float,pose["position"])
            qx,qy,qz,qw = map(float,pose["rotation"])
            speed = math.hypot(x-previous[0],y-previous[1])/(TICKS*dt) if previous else 0.
            previous = x,y
            # Probe the surface just ahead of the robot along its own heading.
            ahead, left, up = robot.ground_probe
            probe = Gf.Vec3d(x, y, z) + Gf.Rotation(Gf.Quatd(qw, qx, qy, qz)).TransformDir(Gf.Vec3d(ahead, left, up))
            hit = get_physx_scene_query_interface().raycast_closest(tuple(probe),(0.,0.,-1.),.65)
            result = {"t":round(tick*dt,4), "xyz":[x,y,z], "wxyz":[qw,qx,qy,qz], "speed":speed,
                          "surface":str(hit.get("collision","")).rsplit("/",1)[-1],
                          "actor_contacts":sorted(contacts), "actor_error_m":actor_error}
            if world:
                result["world"] = world.observe(get_physx_scene_query_interface(), [x,y,z], Gf.Quatd(qw,qx,qy,qz))
                result["world"]["object_error_m"] = max((errors.get(n, 0.) for n in parts), default=0.)
                result["world"]["sequence"] = command["sequence"]
                if world.physical_gate:
                    yaw = math.degrees(math.atan2(2*(qw*qz+qx*qy), 1-2*(qy*qy+qz*qz)))
                    report = gate_report(stage, world, (x, y, yaw), tick*dt, gate_angle, TICKS*dt)
                    gate_angle = report["angle_deg"]
                    result["world"]["gate_physical"] = report
            command = yield result
    finally:
        del contact_subscription
