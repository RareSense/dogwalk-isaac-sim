"""Tests for turn_trial's wheel spin measurement. Run from dogwalk-robotics:
python -m unittest simulation/measure/test_turn_trial.py"""
import math
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import robots  # noqa: E402
from turn_trial import quat_mul, rotation_vector, spin_rate, steady_rates, wheel_axes  # noqa: E402


def about(axis, angle):
    """Quaternion (x, y, z, w) turning `angle` radians about the unit vector `axis`."""
    return np.array([*(np.asarray(axis, float) * math.sin(angle / 2)), math.cos(angle / 2)])


class SpinTest(unittest.TestCase):
    def test_rotation_vector_of_a_quarter_turn(self):
        np.testing.assert_allclose(rotation_vector(about((0, 0, 1), math.pi / 2)), (0, 0, math.pi / 2), atol=1e-12)

    def test_a_wheel_spinning_on_a_yawing_base(self):
        # The base yaws at 0.5 rad/s; the wheel turns at 3 rad/s about the base's y axis (its axle).
        times = [i / 60 for i in range(361)]
        base = [about((0, 0, 1), 0.5 * t) for t in times]
        wheel = [quat_mul(b, about((0, 1, 0), 3.0 * t)) for b, t in zip(base, times)]
        self.assertAlmostEqual(spin_rate(times, base, wheel, np.array([0.0, 1.0, 0.0])), 3.0, places=6)
        self.assertAlmostEqual(spin_rate(times, base, wheel, np.array([0.0, -1.0, 0.0])), -3.0, places=6)

    def test_steady_rates_skip_the_start(self):
        samples = [(t / 60, [0.5 * t / 60, 0.0, 0.0], math.degrees(0.2 * t / 60)) for t in range(361)]
        yaw_rate, speed = steady_rates(samples)
        self.assertAlmostEqual(yaw_rate, 0.2, places=6)
        self.assertAlmostEqual(speed, 0.5, places=6)


class WheelAxesTest(unittest.TestCase):
    def test_axes_come_from_the_joints_and_sides_from_the_robot(self):
        from pxr import Gf, Usd, UsdGeom, UsdPhysics
        stage = Usd.Stage.CreateInMemory()
        robot = robots.JACKAL
        UsdGeom.Xform.Define(stage, robot.base)
        for joint_path in robot.wheel_joints:
            link = joint_path.replace("_joint", "_link")
            UsdGeom.Xform.Define(stage, link)
            joint = UsdPhysics.RevoluteJoint.Define(stage, joint_path)
            joint.CreateAxisAttr("Z")
            joint.CreateLocalRot0Attr(Gf.Quatf(Gf.Rotation(Gf.Vec3d(1, 0, 0), -90).GetQuat()))  # z onto y
            if "rear" in joint_path:            # body order swapped: the wheel is body0
                joint.CreateBody0Rel().SetTargets([link])
                joint.CreateBody1Rel().SetTargets([robot.base])
                joint.CreateLocalRot1Attr(Gf.Quatf(Gf.Rotation(Gf.Vec3d(1, 0, 0), -90).GetQuat()))
            else:
                joint.CreateBody0Rel().SetTargets([robot.base])
                joint.CreateBody1Rel().SetTargets([link])
        axes = wheel_axes(stage, robot)
        self.assertEqual(sorted(axes), sorted(j.replace("_joint", "_link") for j in robot.wheel_joints))
        left, axis, sign = axes[robots.ROOT + "/front_left_wheel_link"]
        self.assertTrue(left)
        np.testing.assert_allclose(axis, (0, 1, 0), atol=1e-6)
        self.assertEqual(sign, 1.0)
        left, axis, sign = axes[robots.ROOT + "/rear_right_wheel_link"]
        self.assertFalse(left)
        self.assertEqual(sign, -1.0)


if __name__ == "__main__":
    unittest.main()
