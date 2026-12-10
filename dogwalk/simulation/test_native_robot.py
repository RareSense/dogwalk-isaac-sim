"""Unit tests for native_robot. Run from dogwalk-robotics: python -m unittest simulation/test_native_robot.py"""
import json
import math
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import robots  # noqa: E402
from simulation.native_robot import (Leg, Route, RobotDriver, lidar_drawing, park_robot, use_solver,  # noqa: E402
                                     yaw_deg)


def rover_stage():
    """A stage carrying the rover's prims: its body, collider and four driven wheel joints."""
    from pxr import Usd, UsdGeom, UsdPhysics
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.Xform.Define(stage, robots.ROOT)
    base = UsdGeom.Xform.Define(stage, robots.ROVER.base).GetPrim()
    UsdPhysics.RigidBodyAPI.Apply(base)
    UsdPhysics.CollisionAPI.Apply(UsdGeom.Cube.Define(stage, robots.ROVER.chassis_collider).GetPrim())
    for joint in robots.ROVER.wheel_joints:
        UsdPhysics.DriveAPI.Apply(UsdPhysics.RevoluteJoint.Define(stage, joint).GetPrim(), "angular")
    return stage


class RouteTest(unittest.TestCase):
    def test_each_leg_holds_its_command_then_the_robot_stops(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "route.json"
            path.write_text(json.dumps([{"seconds": 2, "forward_m_s": 0.5}, {"seconds": 1, "turn_rad_s": 0.4}]))
            route = Route.load(path)
        self.assertEqual([route.command_at(t) for t in (0.0, 1.99, 2.0, 2.99, 3.0)],
                         [(0.5, 0.0), (0.5, 0.0), (0.0, 0.4), (0.0, 0.4), (0.0, 0.0)])
        self.assertEqual(Route.standing().command_at(5.0), (0.0, 0.0))
        with self.assertRaises(ValueError):                         # a leg must last
            Route([Leg(0.0, 0.5, 0.0)])


class YawTest(unittest.TestCase):
    def test_heading_about_z(self):
        half = math.sqrt(0.5)
        self.assertAlmostEqual(yaw_deg(0, 0, 0, 1), 0.0)
        self.assertAlmostEqual(yaw_deg(0, 0, half, half), 90.0)          # a quarter turn left
        self.assertAlmostEqual(yaw_deg(0, 0, -half, half), -90.0)


class DriverTest(unittest.TestCase):
    def test_wheel_targets_are_degrees_per_second_within_the_robots_limit(self):
        from pxr import UsdPhysics
        stage = rover_stage()
        driver = RobotDriver(stage)
        target = lambda joint: UsdPhysics.DriveAPI(stage.GetPrimAtPath(joint), "angular").GetTargetVelocityAttr().Get()
        driver.drive(0.5, 0.0)
        straight = math.degrees(0.5 / robots.ROVER.wheel_radius_m)
        self.assertAlmostEqual(target(robots.ROVER.left_wheel_joints[0]), straight, places=3)
        self.assertAlmostEqual(target(robots.ROVER.right_wheel_joints[1]), straight, places=3)
        driver.drive(0.0, 1.0)                                        # turning left: left wheels back, right forward
        self.assertLess(target(robots.ROVER.left_wheel_joints[0]), 0)
        self.assertGreater(target(robots.ROVER.right_wheel_joints[0]), 0)
        driver.drive(100.0, 0.0)                                      # far past the top speed: clamped
        self.assertAlmostEqual(target(robots.ROVER.left_wheel_joints[0]), math.degrees(robots.ROVER.max_wheel_speed), places=3)

    def test_parking_hides_the_robot_and_switches_its_physics_off(self):
        from pxr import UsdGeom, UsdPhysics
        stage = rover_stage()
        park_robot(stage)
        self.assertEqual(UsdGeom.Imageable(stage.GetPrimAtPath(robots.ROOT)).GetVisibilityAttr().Get(), "invisible")
        self.assertFalse(UsdPhysics.RigidBodyAPI(stage.GetPrimAtPath(robots.ROVER.base)).GetRigidBodyEnabledAttr().Get())
        self.assertFalse(UsdPhysics.CollisionAPI(stage.GetPrimAtPath(robots.ROVER.chassis_collider)).GetCollisionEnabledAttr().Get())
        self.assertFalse(UsdPhysics.Joint(stage.GetPrimAtPath(robots.ROVER.wheel_joints[0])).GetJointEnabledAttr().Get())

    def test_lidar_drawing_switches_only_the_robots_lidars(self):
        from pxr import Sdf
        stage = rover_stage()
        lidar = stage.DefinePrim(robots.ROOT + "/Base/Lidar")
        for name in ("drawLines", "drawPoints"):
            lidar.CreateAttribute(name, Sdf.ValueTypeNames.Bool).Set(True)
        elsewhere = stage.DefinePrim("/World/OtherLidar")
        elsewhere.CreateAttribute("drawLines", Sdf.ValueTypeNames.Bool).Set(True)
        self.assertEqual(lidar_drawing(stage, False), [robots.ROOT + "/Base/Lidar"])
        self.assertEqual([lidar.GetAttribute(n).Get() for n in ("drawLines", "drawPoints")], [False, False])
        self.assertTrue(elsewhere.GetAttribute("drawLines").Get())   # not the robot's
        lidar_drawing(stage, True)
        self.assertTrue(lidar.GetAttribute("drawLines").Get())


class SolverTest(unittest.TestCase):
    def test_every_active_physics_scene_gets_the_solver(self):
        from pxr import UsdPhysics
        stage = rover_stage()
        UsdPhysics.Scene.Define(stage, "/World/Physics").GetPrim().SetActive(False)      # as in the native scene
        UsdPhysics.Scene.Define(stage, "/PhysicsScene")
        self.assertEqual(use_solver(stage), {"/PhysicsScene": None})                      # unauthored: PhysX's TGS
        self.assertEqual(stage.GetPrimAtPath("/PhysicsScene").GetAttribute("physxScene:solverType").Get(), "PGS")
        self.assertFalse(stage.GetPrimAtPath("/World/Physics").HasAttribute("physxScene:solverType"))
        self.assertEqual(use_solver(stage, "TGS"), {"/PhysicsScene": "PGS"})
        with self.assertRaises(ValueError):
            use_solver(stage, "Jacobi")

    def test_a_stage_without_a_physics_scene_is_refused(self):
        with self.assertRaises(LookupError):
            use_solver(rover_stage())


class RearBeamTest(unittest.TestCase):
    def test_the_jackal_has_a_rear_beam_point_behind_its_body(self):
        self.assertLess(robots.JACKAL.rear_mount[0], -0.254)   # Clearpath: 508 mm long


if __name__ == "__main__":
    unittest.main()
