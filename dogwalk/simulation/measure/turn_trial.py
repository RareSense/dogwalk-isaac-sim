"""Turning trial (robot dynamics): the scene's own Jackal (DOGWALK-rover.usda, configured as the native player loads
it) alone on a flat floor, commanded to turn in place, to drive an arc and to drive straight.

robot-turn-1 (12-08, on the level's snow) turned at 37% of its command. Coulomb friction with equal wheel loads
predicts W^2 / (W^2 + L^2) = 67% for the Jackal's track W and wheelbase L, and Clearpath's own controller scales
the commanded wheel speed difference (wheel_separation_multiplier 1.5 in jackal_control) to make up the rest. Each
variant runs in its own Isaac process, so settings read when physics loads take effect.

The rover layer sublayers the whole level, so everything under /World but the robot and the physics scene is
deactivated: the robot is alone on the trial floor. Physics steps through Kit's own updates, as in the player
(turn-trial on 12-09 stepped PhysX directly and the robot never moved).

    python turn_trial.py <robot scene folder> <out.json> [--variant baseline] [--friction 0.65] [--controller-multiplier 1]

Variants:
  baseline          the robot as the player loads it
  convex-cylinders  Kit's /physics/collisionApproximateCylinders on: the wheel cylinders collide as convex meshes
  exact-cylinders   the same setting off: exact (custom geometry) cylinders
  sphere-wheels     each wheel collides as a sphere of its radius: one contact point, as Coulomb's model assumes
  no-chassis        the chassis box does not collide (rules out scraping)
--controller-multiplier replaces the robot's wheel separation multiplier (robots.Robot.wheel_separation_multiplier:
the Jackal's is Clearpath's 1.5 from 12-09); 1 measures the physics alone, as robot-turn-1 did.
--solver (TGS, the scene's, or PGS) and --friction-correlation (metres; PhysX merges contacts closer than this into
one friction anchor, 0.025 by default) change the PhysX scene: "patch" is PhysX's only friction type now.
--friction is the floor's (snow 0.65, ice 0.10 in surfaces.json); the wheels' rubber combines by minimum.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import math
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DT = 1.0 / 240.0                     # the scene's physics rate (DOGWALK-rover.usda timeStepsPerSecond)
UPDATE_S = 1.0 / 60.0                # Kit's timeline step in the player (4 substeps); samples use the timeline's own time
KEEP = {"Rover", "Physics", "TurnTrial"}   # under /World: the level (DOGWALK.usdc, sublayered) is switched off
LEGS = (("settle", 0.0, 0.0, 1.0), ("turn", 0.0, 0.8, 6.0), ("stop", 0.0, 0.0, 1.0),
        ("arc", 0.5, 0.5, 6.0), ("stop", 0.0, 0.0, 1.0), ("straight", 0.5, 0.0, 6.0))
STEADY_FROM_S = 2.0                  # each leg's start-up is left out
JACKAL_WHEELBASE_M = 0.262           # robots.py: the library model's wheelbase


def steady_rates(samples: list[tuple[float, list[float], float]]) -> tuple[float, float]:
    """(yaw rate rad/s, ground speed m/s) averaged over a leg's samples from STEADY_FROM_S on."""
    t = np.array([s[0] for s in samples])
    xy = np.array([s[1][:2] for s in samples])
    yaw = np.unwrap(np.radians([s[2] for s in samples]))
    keep = t >= STEADY_FROM_S
    if keep.sum() < 2:
        return float("nan"), float("nan")
    span = t[keep][-1] - t[keep][0]
    distance = np.linalg.norm(np.diff(xy[keep], axis=0), axis=1).sum()
    return float((yaw[keep][-1] - yaw[keep][0]) / span), float(distance / span)


def quat_mul(a, b) -> np.ndarray:
    """Hamilton product of quaternions stored (x, y, z, w), as PhysX returns them."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz])


def quat_conj(q) -> np.ndarray:
    return np.array([-q[0], -q[1], -q[2], q[3]], float)


def rotation_vector(q) -> np.ndarray:
    """Axis times angle (radians, at most pi) of a unit quaternion (x, y, z, w)."""
    q = np.asarray(q, float)
    q = q if q[3] >= 0 else -q
    s = float(np.linalg.norm(q[:3]))
    return np.zeros(3) if s < 1e-12 else q[:3] / s * 2.0 * math.atan2(s, q[3])


def spin_rate(times, base_rotations, wheel_rotations, axis) -> float:
    """A wheel's mean spin (rad/s) relative to the base about `axis` (a unit vector in the base frame), from
    STEADY_FROM_S on: the relative rotation's increments between samples (each well under half a turn)."""
    keep = [i for i, t in enumerate(times) if t >= STEADY_FROM_S]
    if len(keep) < 2:
        return float("nan")
    relative = [quat_mul(quat_conj(base_rotations[i]), wheel_rotations[i]) for i in keep]
    turned = sum(float(np.dot(rotation_vector(quat_mul(b, quat_conj(a))), axis)) for a, b in zip(relative, relative[1:]))
    return turned / (times[keep[-1]] - times[keep[0]])


def wheel_axes(stage, robot) -> dict:
    """{wheel link path: (is_left, spin axis in the base frame, sign)} from each driven joint: the drive turns body1
    relative to body0 about the joint axis, so a wheel on body0 spins the other way."""
    from pxr import Gf, UsdPhysics
    axes = {}
    for joint_path in robot.wheel_joints:
        joint = UsdPhysics.RevoluteJoint(stage.GetPrimAtPath(joint_path))
        body0, body1 = (str(joint.GetBody0Rel().GetTargets()[0]), str(joint.GetBody1Rel().GetTargets()[0]))
        base_is_body0 = body0 == robot.base
        rotation = (joint.GetLocalRot0Attr() if base_is_body0 else joint.GetLocalRot1Attr()).Get() or Gf.Quatf(1.0)
        unit = Gf.Vec3d(*{"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}[joint.GetAxisAttr().Get()])
        axis = Gf.Rotation(Gf.Quatd(rotation)).TransformDir(unit)
        axes[body1 if base_is_body0 else body0] = (joint_path in robot.left_wheel_joints, np.array(axis, float),
                                                   1.0 if base_is_body0 else -1.0)
    return axes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scene", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--variant", default="baseline",
                        choices=["baseline", "convex-cylinders", "exact-cylinders", "sphere-wheels", "no-chassis"])
    parser.add_argument("--friction", type=float, default=0.65)
    parser.add_argument("--controller-multiplier", type=float,
                        help="The wheel separation multiplier to drive with (default: the robot's own)")
    parser.add_argument("--solver", choices=["TGS", "PGS"], help="The PhysX scene's solver (default: the scene's)")
    parser.add_argument("--friction-correlation", type=float, metavar="METRES",
                        help="physxScene:frictionCorrelationDistance (default: the scene's)")
    args = parser.parse_args()
    sys.argv = sys.argv[:1]
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": True, "multi_gpu": False, "sync_loads": True})
    status = 2
    try:
        import carb
        import omni.timeline
        import omni.usd
        from omni.physx import get_physx_interface
        from pxr import Gf, Sdf, UsdGeom, UsdPhysics, UsdShade
        settings = carb.settings.get_settings()
        cylinders_key = "/physics/collisionApproximateCylinders"
        cylinders_default = settings.get(cylinders_key)
        if args.variant in ("convex-cylinders", "exact-cylinders"):
            settings.set(cylinders_key, args.variant == "convex-cylinders")
        sys.path[:0] = [str(ROOT), str(ROOT / "simulation")]
        import robots
        from isaacsim.core.simulation_manager import SimulationManager
        from robot_runtime import pose_robot
        from simulation.native_robot import RobotDriver, robot_pose

        context = omni.usd.get_context()
        context.open_stage(str(args.scene / "DOGWALK-rover.usda"))
        for _ in range(10):
            app.update()
        stage = context.get_stage()
        stage.SetEditTarget(stage.GetSessionLayer())
        switched_off = [str(prim.GetPath()) for prim in stage.GetPrimAtPath("/World").GetChildren()
                        if prim.GetName() not in KEEP]
        for path in switched_off:
            stage.GetPrimAtPath(path).SetActive(False)
        floor = UsdGeom.Cube.Define(stage, "/World/TurnTrial/Floor")
        floor.CreateSizeAttr(1.0)
        UsdGeom.Xformable(floor).AddTranslateOp().Set(Gf.Vec3d(0.0, 0.0, -0.5))
        UsdGeom.Xformable(floor).AddScaleOp().Set(Gf.Vec3f(60.0, 60.0, 1.0))
        UsdPhysics.CollisionAPI.Apply(floor.GetPrim())
        material = UsdShade.Material.Define(stage, "/World/TurnTrial/FloorMaterial")
        surface = UsdPhysics.MaterialAPI.Apply(material.GetPrim())
        surface.CreateStaticFrictionAttr(args.friction)
        surface.CreateDynamicFrictionAttr(args.friction)
        surface.CreateRestitutionAttr(0.0)
        UsdShade.MaterialBindingAPI.Apply(floor.GetPrim()).Bind(material, UsdShade.Tokens.weakerThanDescendants, "physics")

        scene = stage.GetPrimAtPath("/World/Physics")
        if args.solver:
            scene.CreateAttribute("physxScene:solverType", Sdf.ValueTypeNames.Token).Set(args.solver)
        if args.friction_correlation is not None:
            scene.CreateAttribute("physxScene:frictionCorrelationDistance", Sdf.ValueTypeNames.Float).Set(
                args.friction_correlation)
        scene_settings = {name: scene.GetAttribute(name).Get() if scene.HasAttribute(name) else None
                          for name in ("physxScene:solverType", "physxScene:frictionCorrelationDistance")}
        robot = robots.on_stage(stage)
        if args.variant == "no-chassis":
            UsdPhysics.CollisionAPI(stage.GetPrimAtPath(robot.chassis_collider)).CreateCollisionEnabledAttr(False)
        if args.variant == "sphere-wheels":
            for path in robot.wheel_colliders:
                cylinder = stage.GetPrimAtPath(path)
                rubber = UsdShade.MaterialBindingAPI(cylinder).ComputeBoundMaterial("physics")[0]
                UsdPhysics.CollisionAPI(cylinder).CreateCollisionEnabledAttr(False)
                sphere = UsdGeom.Sphere.Define(stage, cylinder.GetPath().GetParentPath().AppendChild("TrialSphere"))
                sphere.CreateRadiusAttr(robot.wheel_radius_m)
                sphere.CreatePurposeAttr(UsdGeom.Tokens.guide)
                UsdPhysics.CollisionAPI.Apply(sphere.GetPrim())
                if rubber:
                    UsdShade.MaterialBindingAPI.Apply(sphere.GetPrim()).Bind(rubber, UsdShade.Tokens.weakerThanDescendants, "physics")
        pose_robot(stage, Gf.Vec3d(0.0, 0.0, robot.wheel_radius_m + 0.005), (1.0, 0.0, 0.0))

        SimulationManager.set_default_physics_scene("/World/Physics")
        SimulationManager.setup_simulation(dt=DT, device="cpu")
        timeline = omni.timeline.get_timeline_interface()
        timeline.play()
        timeline.commit()
        app.update()
        SimulationManager.initialize_physics()
        driver = RobotDriver(stage)
        if args.controller_multiplier is not None:
            driver.robot = dataclasses.replace(driver.robot, wheel_separation_multiplier=args.controller_multiplier)
        axes = wheel_axes(stage, robot)
        first_drive = UsdPhysics.DriveAPI(stage.GetPrimAtPath(robot.wheel_joints[0]), "angular")
        drive_settings = {name: getattr(first_drive, f"Get{name}Attr")().Get()
                          for name in ("Type", "Stiffness", "Damping", "MaxForce")}
        physx = get_physx_interface()

        legs = {}
        for name, forward, turn, seconds in LEGS:
            driver.drive(forward, turn)
            samples, rotations = [], {path: [] for path in [robot.base, *axes]}
            start = timeline.get_current_time()     # simulated time, whatever each update advanced it by
            for _ in range(int(round(20 * seconds / UPDATE_S))):
                app.update()
                elapsed = timeline.get_current_time() - start
                pose = robot_pose(driver.robot)
                if pose["position"] is None:
                    raise RuntimeError("PhysX has no pose for the robot's base")
                samples.append((elapsed, pose["position"], pose["yaw_deg"]))
                for path, stored in rotations.items():
                    stored.append(np.array(physx.get_rigidbody_transformation(path)["rotation"], float))
                if elapsed >= seconds - 1e-6:
                    break
            else:
                raise RuntimeError(f"Simulated time did not reach {seconds} s in the {name} leg")
            if name != "stop" and name != "settle":
                yaw_rate, speed = steady_rates(samples)
                times = [sample[0] for sample in samples]
                spins = {"left": [], "right": []}
                for path, (is_left, axis, sign) in axes.items():
                    spins["left" if is_left else "right"].append(sign * spin_rate(times, rotations[robot.base], rotations[path], axis))
                target = dict(zip(("left", "right"), robots.wheel_speeds(driver.robot, forward, turn)))
                legs[name] = {"forward_m_s": forward, "turn_rad_s": turn, "yaw_rate": round(yaw_rate, 4),
                              "speed_m_s": round(speed, 4),
                              "turn_ratio": round(yaw_rate / turn, 3) if turn else None,
                              "speed_ratio": round(speed / forward, 3) if forward else None,
                              # Whether the wheels turn as commanded: if they do, the shortfall is the ground's.
                              "wheel_rad_s": {side: round(float(np.mean(v)), 3) for side, v in spins.items()},
                              "wheel_target_rad_s": {side: round(v, 3) for side, v in target.items()}}
        result = {"variant": args.variant, "friction": args.friction,
                  "controller_multiplier": driver.robot.wheel_separation_multiplier,
                  "switched_off": len(switched_off), "end_pose": robot_pose(driver.robot), "wheel_drive": drive_settings,
                  "scene": scene_settings,
                  "cylinders_setting_default": cylinders_default, "cylinders_setting": settings.get(cylinders_key),
                  "coulomb_ratio": round(robot.track_m ** 2 / (robot.track_m ** 2 + JACKAL_WHEELBASE_M ** 2), 3), "legs": legs}
        args.out.write_text(json.dumps(result, indent=1))
        print("TURN_TRIAL", json.dumps(result), flush=True)
        status = 0
    except Exception:
        import traceback
        traceback.print_exc()
        sys.stdout.flush()
    finally:
        app.close(exit_code=status)


if __name__ == "__main__":
    main()
