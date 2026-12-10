"""Unit tests for robots.py. Run from dogwalk-robotics: python -m unittest test_robots.py"""
import unittest

from robots import JACKAL, ROVER, ROBOTS, on_stage, wheel_speeds


class FakeAttribute:
    def __init__(self, value):
        self.value = value

    def Get(self):
        return self.value

    def HasAuthoredValue(self):
        return self.value is not None

    def __bool__(self):
        return True


class FakePrim:
    def __init__(self, robot_name):
        self.robot_name = robot_name

    def GetAttribute(self, _name):
        return FakeAttribute(self.robot_name)

    def __bool__(self):
        return True


class FakeStage:
    def __init__(self, prim):
        self.prim = prim

    def GetPrimAtPath(self, _path):
        return self.prim


class RobotTest(unittest.TestCase):
    def test_stage_without_attribute_carries_the_original_rover(self):
        self.assertIs(on_stage(FakeStage(FakePrim(None))), ROVER)

    def test_stage_records_its_robot(self):
        self.assertIs(on_stage(FakeStage(FakePrim("jackal"))), JACKAL)

    def test_unknown_robot_is_an_error(self):
        with self.assertRaises(LookupError):
            on_stage(FakeStage(FakePrim("walker")))

    def test_straight_line_uses_equal_wheel_speeds(self):
        left, right = wheel_speeds(JACKAL, 1.0, 0.0)
        self.assertAlmostEqual(left, right)
        self.assertAlmostEqual(left * JACKAL.wheel_radius_m, 1.0)

    def test_jackal_top_speed_is_two_metres_per_second(self):
        left, right = wheel_speeds(JACKAL, 5.0, 0.0)
        self.assertAlmostEqual(left * JACKAL.wheel_radius_m, 2.0)

    def test_clamping_keeps_the_turn_radius(self):
        left, right = wheel_speeds(JACKAL, 3.0, 2.0)
        separation = JACKAL.track_m * JACKAL.wheel_separation_multiplier
        free_left, free_right = ((3.0 - 2.0 * separation / 2), (3.0 + 2.0 * separation / 2))
        self.assertAlmostEqual(left / right, free_left / free_right)
        self.assertLessEqual(max(abs(left), abs(right)), JACKAL.max_wheel_speed + 1e-9)

    def test_the_jackal_turns_with_clearpaths_controller(self):
        # jackal_control config/control.yaml: wheel_separation_multiplier 1.5, the compensation for wheel scrub.
        self.assertEqual(JACKAL.wheel_separation_multiplier, 1.5)
        left, right = wheel_speeds(JACKAL, 0.0, 1.0)
        self.assertAlmostEqual(right * JACKAL.wheel_radius_m, 1.0 * JACKAL.track_m * 1.5 / 2)
        self.assertAlmostEqual(left, -right)
        self.assertEqual(ROVER.wheel_separation_multiplier, 1.0)

    def test_placement_and_probe_geometry(self):
        self.assertAlmostEqual(JACKAL.axle_above_base_m, 0.0345)   # the library model's wheel joint height
        self.assertEqual(ROVER.axle_above_base_m, 0.0)
        for robot in ROBOTS.values():
            self.assertEqual(len(robot.ground_probe), 3)          # forward, left, up

    def test_each_robot_has_two_driven_wheels_per_side(self):
        for robot in ROBOTS.values():
            self.assertEqual(len(robot.left_wheel_joints), 2)
            self.assertEqual(len(robot.right_wheel_joints), 2)
            self.assertTrue(robot.camera.startswith(robot.base))


if __name__ == "__main__":
    unittest.main()
