"""Shared solver for a native Isaac stage, driven in fixed wheel-command intervals."""
import math

import numpy as np
import omni.physics.tensors
import omni.timeline
from isaacsim.core.simulation_manager import SimulationManager
from omni.physx import get_physx_interface, get_physx_scene_query_interface, get_physx_simulation_interface
from pxr import Gf, PhysicsSchemaTools, PhysxSchema, UsdGeom, UsdPhysics

from isaac_objects import WorldObjects, place_in_clearing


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


def place_at_gate(stage, world):
    origin, forward = world.rays[1]
    center = origin + .45 * forward
    new_base = Gf.Vec3d(*(center - 1.45 * forward))
    new_base[2] = center[2] - .08
    base = stage.GetPrimAtPath("/World/Rover/Base")
    old_base = base.GetAttribute("xformOp:translate").Get()
    old_forward = base.GetAttribute("xformOp:orient").Get().Transform(Gf.Vec3f(1,0,0))
    delta = math.atan2(forward[1], forward[0]) - math.atan2(old_forward[1], old_forward[0])
    rotation = Gf.Rotation(Gf.Vec3d(0,0,1), math.degrees(delta))
    for prim in stage.GetPrimAtPath("/World/Rover").GetChildren():
        if prim.HasAPI(UsdPhysics.RigidBodyAPI):
            pos = prim.GetAttribute("xformOp:translate")
            orient = prim.GetAttribute("xformOp:orient")
            pos.Set(new_base + rotation.TransformDir(pos.Get() - old_base))
            orient.Set(Gf.Quatf(rotation.GetQuat() * Gf.Quatd(orient.Get())))


def configure_scene(stage, layer=None):
    stage.SetEditTarget(stage.GetSessionLayer() if layer is None else layer)
    scene = PhysxSchema.PhysxSceneAPI.Apply(stage.GetPrimAtPath("/World/Physics"))
    scene.CreateEnableGPUDynamicsAttr(False)
    scene.CreateBroadphaseTypeAttr("MBP")
    scene.CreateEnableSceneQuerySupportAttr(True)
    motors = [(p.GetName().endswith("Left"), UsdPhysics.DriveAPI(p, "angular").GetTargetVelocityAttr())
              for p in stage.GetPrimAtPath("/World/Rover/Axles").GetChildren()]
    if len(motors) != 4:
        raise RuntimeError("The native rover needs four connected wheels")
    dt = 1 / 240.
    # Isaac 6.2 tracks newly created scenes. Register the one loaded from USD
    # before setup, which otherwise creates a second scene at /PhysicsScene.
    SimulationManager.set_default_physics_scene("/World/Physics")
    SimulationManager.setup_simulation(dt=dt, device="cpu")
    physics_scenes = [p for p in stage.Traverse() if p.IsA(UsdPhysics.Scene)]
    if len(physics_scenes) != 1:
        raise RuntimeError(f"Expected one simulation scene, found {[str(p.GetPath()) for p in physics_scenes]}")
    return dt, motors


def run_robot(context, stage, folder, first, dt, motors):
    """Receive commands via send(). Yield the measured state after 12 PhysX substeps."""
    world = WorldObjects(stage, folder/"DOGWALK-interactions.json", first["world"]) if "world" in first else None
    if first.get("start") == "clearing":
        place_in_clearing(stage)
    elif first.get("start") == "gate":
        place_at_gate(stage, world)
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
            left, right = (max(-30., min(30., float(command[k]))) for k in ("left","right"))
            for is_left, drive in motors:
                drive.Set(math.degrees(left if is_left else right))
            targets = {name:np.array(item["pose"], dtype=np.float32) for name, item in command.get("actors", {}).items()}
            if world:
                world.update(command["world"])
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
            pose = get_physx_interface().get_rigidbody_transformation("/World/Rover/Base")
            if not pose["ret_val"]:
                raise RuntimeError("No pose from PhysX")
            x,y,z = map(float,pose["position"])
            qx,qy,qz,qw = map(float,pose["rotation"])
            speed = math.hypot(x-previous[0],y-previous[1])/(TICKS*dt) if previous else 0.
            previous = x,y
            hit = get_physx_scene_query_interface().raycast_closest((x+.24,y,z+.25),(0.,0.,-1.),.65)
            result = {"t":round(tick*dt,4), "xyz":[x,y,z], "wxyz":[qw,qx,qy,qz], "speed":speed,
                          "surface":str(hit.get("collision","")).rsplit("/",1)[-1],
                          "actor_contacts":sorted(contacts), "actor_error_m":actor_error}
            if world:
                result["world"] = world.observe(get_physx_scene_query_interface(), [x,y,z], Gf.Quatd(qw,qx,qy,qz))
                result["world"]["object_error_m"] = max((errors.get(n, 0.) for n in parts), default=0.)
                result["world"]["sequence"] = command["sequence"]
            command = yield result
    finally:
        del contact_subscription
