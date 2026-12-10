"""Unit tests for native_robot. Run from dogwalk-robotics: python -m unittest simulation/test_native_robot.py"""
import json
import math
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import robots  # noqa: E402
from simulation.native_robot import (GateBlocker, Leg, Route, RobotDriver, lidar_drawing, park_robot,  # noqa: E402
                                     use_solver, yaw_deg)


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


class GateBlockerTest(unittest.TestCase):
    """Option (b): the co-sim's story-blocking check (quest_check.gd block_gate) as a native robot policy."""

    def test_it_stands_until_pinda_has_been_held_four_seconds_then_drives_off_for_two_and_a_half(self):
        blocker = GateBlocker()
        self.assertEqual(blocker.command_at(10.0, held=False), (0.0, 0.0))     # the story has not reached the gate
        self.assertEqual(blocker.command_at(40.0, held=True), (0.0, 0.0))      # the hold starts
        self.assertEqual(blocker.command_at(43.9, held=True), (0.0, 0.0))
        self.assertEqual(blocker.command_at(44.0, held=True), (GateBlocker.SPEED_M_S, 0.0))
        self.assertEqual(blocker.command_at(46.4, held=False), (GateBlocker.SPEED_M_S, 0.0))   # the gate has cleared
        self.assertEqual(blocker.command_at(46.5, held=False), (0.0, 0.0))     # DRIVE_S is over
        self.assertEqual(blocker.command_at(60.0, held=True), (0.0, 0.0))      # a new hold waits its 4 s again

    def test_it_stops_short_of_anything_ahead(self):
        blocker = GateBlocker()
        blocker.command_at(0.0, held=True)
        self.assertEqual(blocker.command_at(4.0, held=True, clearance_m=1.5), (GateBlocker.SPEED_M_S, 0.0))
        self.assertEqual(blocker.command_at(4.5, held=True, clearance_m=0.55), (0.0, 0.0))   # the fence bends here
        self.assertEqual(blocker.command_at(4.6, held=True, clearance_m=None), (GateBlocker.SPEED_M_S, 0.0))

    def test_facing_an_obstacle_it_backs_off_and_keeps_that_way(self):
        blocker = GateBlocker()
        blocker.command_at(0.0, held=True)
        # robot-block-3: pushed round to face the fence 0.41 m away, clear behind.
        self.assertEqual(blocker.command_at(4.0, held=True, clearance_m=0.41, behind_m=None), (-GateBlocker.SPEED_M_S, 0.0))
        self.assertEqual(blocker.command_at(4.5, held=True, clearance_m=1.2, behind_m=3.0), (-GateBlocker.SPEED_M_S, 0.0))
        self.assertEqual(blocker.command_at(5.0, held=True, clearance_m=1.5, behind_m=0.5), (0.0, 0.0))   # stops short
        self.assertEqual(blocker.command_at(6.6, held=False, clearance_m=2.0, behind_m=None), (0.0, 0.0))  # DRIVE_S over

    def test_boxed_in_or_without_a_rear_beam_it_stays(self):
        boxed, unknown = GateBlocker(), GateBlocker()
        for blocker in (boxed, unknown):
            blocker.command_at(0.0, held=True)
        self.assertEqual(boxed.command_at(4.0, held=True, clearance_m=0.3, behind_m=0.2), (0.0, 0.0))
        self.assertEqual(unknown.command_at(4.0, held=True, clearance_m=0.3), (0.0, 0.0))

    def test_it_first_turns_back_along_the_fence(self):
        blocker = GateBlocker(heading_deg=-50.0)
        blocker.command_at(0.0, held=True, yaw_deg=-32.0)
        # robot-block-3/4: pushed round to -32 deg; turning clockwise (negative) back to -50 comes first.
        self.assertEqual(blocker.command_at(4.0, held=True, clearance_m=0.41, yaw_deg=-32.0), (0.0, -GateBlocker.TURN_RAD_S))
        self.assertEqual(blocker.command_at(5.0, held=True, clearance_m=0.9, yaw_deg=-41.0), (0.0, -GateBlocker.TURN_RAD_S))
        self.assertEqual(blocker.command_at(6.0, held=True, clearance_m=7.9, yaw_deg=-47.0), (GateBlocker.SPEED_M_S, 0.0))
        self.assertEqual(blocker.command_at(8.4, held=False, clearance_m=7.0, yaw_deg=-48.0), (GateBlocker.SPEED_M_S, 0.0))
        self.assertEqual(blocker.command_at(8.5, held=False, clearance_m=7.0, yaw_deg=-48.0), (0.0, 0.0))

    def test_headings_wrap_around(self):
        blocker = GateBlocker(heading_deg=175.0)
        blocker.command_at(0.0, held=True)
        self.assertEqual(blocker.command_at(4.0, held=True, yaw_deg=-170.0), (0.0, -GateBlocker.TURN_RAD_S))   # 15 deg clockwise

    def test_turning_gives_up_after_align_s(self):
        blocker = GateBlocker(heading_deg=-50.0)
        blocker.command_at(0.0, held=True)
        self.assertEqual(blocker.command_at(4.0, held=True, clearance_m=3.0, yaw_deg=-20.0), (0.0, -GateBlocker.TURN_RAD_S))
        self.assertEqual(blocker.command_at(8.0, held=True, clearance_m=3.0, yaw_deg=-25.0), (GateBlocker.SPEED_M_S, 0.0))

    def test_still_held_after_a_drive_it_tries_again_up_to_three_times(self):
        blocker = GateBlocker()
        blocker.command_at(0.0, held=True)
        for attempt in range(GateBlocker.ATTEMPTS):
            start = 4.0 + attempt * GateBlocker.DRIVE_S
            self.assertEqual(blocker.command_at(start, held=True, clearance_m=2.0), (GateBlocker.SPEED_M_S, 0.0))
            self.assertEqual(blocker.command_at(start + GateBlocker.DRIVE_S, held=True, clearance_m=2.0)[0],
                             GateBlocker.SPEED_M_S if attempt + 1 < GateBlocker.ATTEMPTS else 0.0)
        self.assertEqual(blocker.attempts, GateBlocker.ATTEMPTS)
        self.assertEqual(blocker.command_at(30.0, held=True, clearance_m=2.0), (0.0, 0.0))

    def test_the_jackal_has_a_rear_beam_point_behind_its_body(self):
        self.assertLess(robots.JACKAL.rear_mount[0], -0.254)   # Clearpath: 508 mm long

    def test_its_speed_is_the_cosims_throttle_on_the_jackal(self):
        self.assertAlmostEqual(GateBlocker.SPEED_M_S, 0.48 * 21.0 * robots.JACKAL.wheel_radius_m, places=2)


if __name__ == "__main__":
    unittest.main()
