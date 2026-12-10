"""Unit tests for robot_control. Run from dogwalk-robotics: python -m unittest simulation/test_robot_control.py"""
import math
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from simulation import robot_control  # noqa: E402


def controller_file(source: str) -> Path:
    path = Path(tempfile.mkdtemp()) / "mine.py"
    path.write_text(source)
    return path


class LoadTest(unittest.TestCase):
    def test_the_videos_controller_loads(self):
        controller = robot_control.load(ROOT / "controllers" / "gate_blocker.py")
        self.assertFalse(robot_control.wants_camera(controller))

    def test_a_file_without_make_controller_is_refused(self):
        with self.assertRaisesRegex(AttributeError, "make_controller"):
            robot_control.load(controller_file("x = 1\n"))

    def test_a_controller_without_act_is_refused(self):
        source = "class C:\n    def reset(self, o): pass\ndef make_controller(): return C()\n"
        with self.assertRaisesRegex(AttributeError, "act"):
            robot_control.load(controller_file(source))

    def test_wants_camera_is_read_from_the_controller(self):
        source = ("class C:\n    wants_camera = True\n    def reset(self, o): pass\n    def act(self, o): return 0, 0\n"
                  "def make_controller(): return C()\n")
        self.assertTrue(robot_control.wants_camera(robot_control.load(controller_file(source))))


class CommandTest(unittest.TestCase):
    def test_two_numbers_are_a_command(self):
        self.assertEqual(robot_control.command((0.5, -1)), (0.5, -1.0))

    def test_anything_else_is_an_error_that_shows_it(self):
        for answer in (None, 0.5, (1, 2, 3), ("fast", 0)):
            with self.assertRaisesRegex(ValueError, "forward_m_s"):
                robot_control.command(answer)
        with self.assertRaisesRegex(ValueError, "not finite"):
            robot_control.command((math.nan, 0))


class ObservationTest(unittest.TestCase):
    def test_it_carries_what_the_docstring_promises(self):
        gate = {"angle_deg": -3.74, "unlocked": True, "robot": "OPENING", "story": "BLOCKED"}
        o = robot_control.observation(12.5, {"position": [41.0, -28.0, 0.1], "yaw_deg": -50.0}, (0.0, 0.0), 1.2, None,
                                      ([0.0, 0.1], [2.0, 3.0]), None, gate, True, "OPEN_GATE",
                                      {"pinda": [40.0, -29.0, 0.6], "chocomel": [39.0, -31.0, 0.4]})
        self.assertEqual(o["robot"], {"x": 41.0, "y": -28.0, "z": 0.1, "yaw_deg": -50.0})
        self.assertEqual(o["gate"], {"angle_deg": -3.74, "unlocked": True, "story": "BLOCKED", "pinda_held": True,
                                     "beat": "OPEN_GATE"})
        self.assertEqual(o["lidar"], {"azimuth_rad": [0.0, 0.1], "range_m": [2.0, 3.0]})
        self.assertEqual((o["time_s"], o["range_ahead_m"], o["range_behind_m"], o["camera"]), (12.5, 1.2, None, None))
        self.assertEqual(o["pinda"], [40.0, -29.0, 0.6])
        for key in ("time_s", "robot", "command", "range_ahead_m", "range_behind_m", "lidar", "camera", "gate",
                    "pinda", "chocomel"):
            self.assertIn(key, robot_control.__doc__)

    def test_before_the_physical_gate_reports_the_gate_is_unknown(self):
        o = robot_control.observation(0.0, {"position": [0, 0, 0], "yaw_deg": 0.0}, (None, None), None, None, None,
                                      None, None, False, "", {})
        self.assertEqual(o["command"], [0.0, 0.0])   # nothing sent yet
        self.assertEqual(o["gate"], {"angle_deg": None, "unlocked": False, "story": None, "pinda_held": False,
                                     "beat": ""})


if __name__ == "__main__":
    unittest.main()
