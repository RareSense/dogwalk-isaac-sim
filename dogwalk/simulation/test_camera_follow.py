"""Unit tests for camera_follow. Needs OpenUSD (pxr) for isaac_objects, e.g. the project's .venv:
.venv/bin/python -m unittest simulation/test_camera_follow.py"""
import math
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
try:
    import pxr  # noqa: F401
except ImportError:
    pxr = None


def godot_camera(x, y, z, yaw_deg, fov=25.0):
    """A release camera dict: 3x4 row-major basis and origin in Godot's Y-up frame."""
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    basis = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return {"m": np.hstack([basis, [[x], [y], [z]]]).ravel().tolist(), "fov": fov, "keep_width": False}


@unittest.skipIf(pxr is None, "OpenUSD (pxr) is not installed")
class FollowTest(unittest.TestCase):
    def setUp(self):
        from simulation import camera_follow
        self.follow = camera_follow

    def lens_for(self, fov, vertical=20.25, horizontal=36.0):
        return vertical / (2 * math.tan(math.radians(fov) / 2)), horizontal, vertical

    def test_an_exact_copy_has_no_error(self):
        camera = godot_camera(1.0, 12.0, -3.0, 30.0)
        rows = self.follow.expected_pose(camera).T
        error = self.follow.follow_error(camera, rows, *self.lens_for(25.0))
        self.assertLess(max(error.values()), 1e-9)

    def test_a_lagging_camera_is_measured(self):
        now, before = godot_camera(1.0, 12.0, -3.0, 30.0), godot_camera(1.2, 12.0, -3.0, 28.0)
        rows = self.follow.expected_pose(before).T
        error = self.follow.follow_error(now, rows, *self.lens_for(24.0))
        self.assertAlmostEqual(error["position_m"], 0.2, places=6)
        self.assertAlmostEqual(error["angle_deg"], 2.0, places=4)
        self.assertAlmostEqual(error["fov_deg"], 1.0, places=6)

    def test_godot_up_becomes_usd_z(self):
        pose = self.follow.expected_pose(godot_camera(0.0, 5.0, 0.0, 0.0))
        self.assertEqual(pose[:3, 3].tolist(), [0.0, 0.0, 5.0])

    def test_the_record_keeps_the_worst_frame(self):
        record = self.follow.FollowRecord()
        record.add({"position_m": 0.1, "angle_deg": 0.0, "fov_deg": 0.0})
        record.add({"position_m": 0.0, "angle_deg": 2.0, "fov_deg": 0.0})
        self.assertEqual(record.summary(), {"frames": 2, "max_position_m": 0.1, "max_angle_deg": 2.0, "max_fov_deg": 0.0})


if __name__ == "__main__":
    unittest.main()
