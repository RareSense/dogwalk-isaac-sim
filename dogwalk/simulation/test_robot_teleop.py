"""Tests for robot_teleop (driving the robot by hand and saving takes).
Run from dogwalk-robotics: python -m unittest simulation/test_robot_teleop.py"""
import json
import sys
import tempfile
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.robot_teleop import (KEYS, HandDrive, RobotKeys, RobotView, ScriptedKeys, Session, Takes,  # noqa: E402
                                     approach, shrink_depth)


class HandDriveTest(unittest.TestCase):
    def run_for(self, drive, seconds, dt=0.05):
        command = (0.0, 0.0)
        for _ in range(round(seconds / dt)):
            command = drive.command(dt)
        return command

    def test_ramps_up_to_the_top_speed_and_slows_twice_as_fast(self):
        drive = HandDrive()
        drive.key("I", True)
        self.assertAlmostEqual(self.run_for(drive, 0.5)[0], 0.5)
        self.assertAlmostEqual(self.run_for(drive, 1.0)[0], 1.0)              # held at the top speed
        drive.key("I", False)
        self.assertAlmostEqual(self.run_for(drive, 0.25)[0], 0.5)
        self.assertEqual(self.run_for(drive, 0.25), (0.0, 0.0))

    def test_left_is_a_positive_turn_and_opposite_keys_cancel(self):
        drive = HandDrive()
        drive.key("J", True)
        self.assertAlmostEqual(self.run_for(drive, 1.0)[1], 1.0)
        drive.key("L", True)
        self.assertEqual(self.run_for(drive, 1.0)[1], 0.0)
        drive.key("I", True)
        drive.key("K", True)
        self.assertEqual(drive.target(), (0.0, 0.0))

    def test_approach(self):
        self.assertEqual(approach(0.0, 1.0, 0.3), 0.3)
        self.assertEqual(approach(0.9, 1.0, 0.3), 1.0)
        self.assertEqual(approach(0.0, -1.0, 0.3), -0.3)


class RobotKeysTest(unittest.TestCase):
    def test_the_robot_keeps_its_keys_and_the_game_gets_the_rest(self):
        keys = RobotKeys()
        self.assertTrue(keys.take({"kind": "key", "name": "I", "pressed": True}))
        self.assertTrue(keys.take({"kind": "key", "name": "n", "pressed": True}))
        self.assertTrue(keys.take({"kind": "key", "name": "N", "pressed": True, "repeat": True}))   # held: once
        self.assertTrue(keys.take({"kind": "key", "name": "N", "pressed": False}))
        self.assertFalse(keys.take({"kind": "key", "name": "W", "pressed": True}))                # the dog's
        self.assertFalse(keys.take({"kind": "key", "name": "Escape", "pressed": True}))
        self.assertFalse(keys.take({"kind": "button", "button": 1, "pressed": True}))
        self.assertEqual(keys.drive.held, {"I"})
        self.assertEqual(keys.pop_requests(), ["start"])
        self.assertEqual(keys.pop_requests(), [])

    def test_losing_focus_lets_go_of_the_drive_keys_and_still_reaches_the_game(self):
        keys = RobotKeys()
        keys.take({"kind": "key", "name": "J", "pressed": True})
        self.assertFalse(keys.take({"kind": "release"}))
        self.assertEqual(keys.drive.held, set())

    def test_no_key_is_one_the_release_binds(self):
        release = {"Space", "1", "2", "3", "A", "D", "E", "Q", "S", "W", "Up", "Down", "Left", "Right", "Escape",
                   "Tab", "Backspace", "Enter", "Shift"}
        self.assertFalse(set(KEYS) & {k.upper() for k in release})


class ScriptedKeysTest(unittest.TestCase):
    def test_events_come_out_once_in_time_order(self):
        script = ScriptedKeys([{"t": 2.0, "key": "I", "pressed": False}, {"t": 1.0, "key": "I"}])
        self.assertEqual(script.due(0.5), [])
        self.assertEqual(script.due(1.0), [{"kind": "key", "name": "I", "pressed": True}])
        self.assertEqual(script.due(5.0), [{"kind": "key", "name": "I", "pressed": False}])
        self.assertEqual(script.due(9.0), [])


class ShrinkDepthTest(unittest.TestCase):
    def test_the_nearest_hit_of_each_block_and_inf_for_misses(self):
        depth = np.full((8, 8), 5.0, np.float32)
        depth[1, 2] = 0.4                                     # a thin near obstacle survives
        depth[4:8, 4:8] = np.inf                              # nothing hit
        depth[4, 0], depth[5, 1] = np.nan, 0.0                # invalid values count as misses
        small = shrink_depth(depth)
        self.assertEqual((small.shape, small.dtype), ((2, 2), np.float16))
        self.assertAlmostEqual(float(small[0, 0]), 0.4, places=3)
        self.assertEqual(float(small[0, 1]), 5.0)
        self.assertEqual(float(small[1, 0]), 5.0)
        self.assertTrue(np.isinf(small[1, 1]))


class TakesTest(unittest.TestCase):
    class Writer:
        def __init__(self, path, size, fps):
            self.path, self.size, self.fps, self.frames = path, size, fps, 0
            Path(path).write_bytes(b"")

        def write(self, rgb):
            self.frames += 1

        def close(self):
            return 0

    class Lidar:
        def __init__(self):
            self.reads = 0

        def read(self):
            self.reads += 1

        def save(self, path):
            return {"frames": self.reads, "rays": 75}

    def test_a_kept_take_and_a_thrown_away_one(self):
        with tempfile.TemporaryDirectory() as folder:
            takes = Takes(Path(folder) / "takes", 20.0, {"task": "drive to the gate", "robot": "jackal"},
                          writer=self.Writer, lidar=self.Lidar)
            first = takes.start(600)
            for k in range(3):
                takes.step(600 + 3 * k, np.zeros((8, 12, 3), np.uint8), np.full((8, 12), 2.0, np.float32),
                           {"action": [0.5, 0.0], "robot": {"position": [1.0, 2.0, 0.1]}})
            summary = takes.end("success")
            second = takes.start(900)
            takes.discard()
            third = takes.start(1200)
            takes.end("failure")
            rows = [json.loads(line) for line in (first / "steps.jsonl").read_text().splitlines()]
            depth = np.load(first / "depth.npz")["depth"]
            saved = json.loads((first / "take.json").read_text())
            names = sorted(p.name for p in (Path(folder) / "takes").iterdir())
        self.assertEqual((first.name, second.name, third.name), ("take-0001", "take-0002", "take-0002"))
        self.assertEqual(names, ["take-0001", "take-0002"])                  # the thrown-away take left nothing
        self.assertEqual([(r["step"], r["tick"], r["t"]) for r in rows], [(0, 600, 0.0), (1, 603, 0.05), (2, 606, 0.1)])
        self.assertEqual(rows[2]["action"], [0.5, 0.0])
        self.assertEqual(depth.shape, (3, 2, 3))
        self.assertEqual((saved["outcome"], saved["steps"], saved["task"], saved["seconds"]), ("success", 3, "drive to the gate", 0.15))
        self.assertEqual((saved["rgb"]["frames"], saved["lidar"]["frames"]), (3, 3))
        self.assertEqual(summary, saved)
        self.assertEqual(len(takes.saved), 2)

    def test_misuse_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            takes = Takes(Path(folder), 20.0, {}, writer=self.Writer)
            with self.assertRaises(RuntimeError):
                takes.step(0, np.zeros((4, 4, 3), np.uint8), np.ones((4, 4)), {})
            takes.start(0)
            with self.assertRaises(RuntimeError):
                takes.start(1)
            with self.assertRaises(ValueError):
                takes.end("great")
            takes.discard()
            takes.discard()                                                   # nothing recording: no-op


class SessionTest(unittest.TestCase):
    def press(self, session, *names):
        for name in names:
            session.keys.take({"kind": "key", "name": name, "pressed": True})
            session.keys.take({"kind": "key", "name": name, "pressed": False})

    def test_view_reset_and_takes(self):
        resets, lines = [], []
        with tempfile.TemporaryDirectory() as folder:
            takes = Takes(Path(folder), 20.0, {"task": "t"}, writer=TakesTest.Writer)
            session = Session(RobotKeys(), takes, reset=lambda: resets.append(1), log=lines.append)
            self.press(session, "V")
            session.act(0)
            self.assertTrue(session.behind)
            self.press(session, "N", "R")                     # R while recording is refused
            session.act(60)
            self.assertTrue(takes.active)
            self.assertEqual(resets, [])
            takes.step(63, np.zeros((4, 4, 3), np.uint8), np.ones((4, 4)), {})
            self.press(session, "B", "R", "N", "X", "V")
            session.act(66)
            self.assertEqual((takes.active, len(takes.saved), takes.saved[0]["outcome"]), (False, 1, "failure"))
            self.assertEqual(resets, [1])
            self.assertFalse(session.behind)
            self.press(session, "N")
            session.act(90)
            saved = session.close()                           # still recording at the end: interrupted
        self.assertEqual([s["outcome"] for s in saved], ["failure", "interrupted"])
        self.assertIn("DOGWALK take thrown away", lines)
        self.assertTrue(any("before R" in line for line in lines))

    def test_a_failed_reset_is_reported(self):
        lines = []
        with tempfile.TemporaryDirectory() as folder:
            session = Session(RobotKeys(), Takes(Path(folder), 20.0, {}, writer=TakesTest.Writer),
                              reset=lambda: "no articulation", log=lines.append)
            session.keys.drive.key("I", True)
            self.press(session, "R")
            session.act(0)
        self.assertEqual(lines, ["DOGWALK robot reset failed: no articulation"])
        self.assertEqual(session.keys.drive.held, set())      # the reset also stops the robot


class RobotViewTest(unittest.TestCase):
    def test_behind_the_robot_and_eased(self):
        view = RobotView(back_m=3.0, side_m=0.0, up_m=1.5)
        eye, target = view.pose((0.0, 0.0, 0.0), 0.0)
        np.testing.assert_allclose(eye, [-3.0, 0.0, 1.5])
        eye, _ = view.pose((4.0, 0.0, 0.0), 0.0)                              # a quarter of the way to (1, 0, 1.5)
        np.testing.assert_allclose(eye, [-2.0, 0.0, 1.5])
        view.forget()
        eye, _ = view.pose((4.0, 0.0, 0.0), 0.0)
        np.testing.assert_allclose(eye, [1.0, 0.0, 1.5])


if __name__ == "__main__":
    unittest.main()
