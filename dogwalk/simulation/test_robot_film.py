"""Tests for robot_film (the update video's streams). Run from dogwalk-robotics: python -m unittest simulation/test_robot_film.py"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation import robot_film  # noqa: E402
from simulation.robot_film import (DEPTH_FAR_M, DEPTH_STOPS, CameraPath, FrameWriter, centre_depth,  # noqa: E402
                                   depth_colours, eased, follow_pose)


class FollowPoseTest(unittest.TestCase):
    def test_behind_beside_and_above_looking_at_the_robot(self):
        eye, target = follow_pose((10.0, 5.0, 0.1), 90.0, back_m=2.0, side_m=1.0, up_m=1.5, look_up_m=0.2)
        np.testing.assert_allclose(eye, (9.0, 3.0, 1.6), atol=1e-9)     # facing +y: behind is -y, left is -x
        np.testing.assert_allclose(target, (10.0, 5.0, 0.3), atol=1e-9)

    def test_easing_starts_on_target_then_closes_a_share_each_frame(self):
        first = eased(None, (1.0, 2.0, 3.0), 0.25)
        np.testing.assert_allclose(first, (1.0, 2.0, 3.0))
        np.testing.assert_allclose(eased(first, (5.0, 2.0, 3.0), 0.25), (2.0, 2.0, 3.0))


class DepthColoursTest(unittest.TestCase):
    def test_a_fixed_scale_from_near_to_far_with_misses_far(self):
        depth = np.array([[0.0001, DEPTH_FAR_M / 2, DEPTH_FAR_M, 3 * DEPTH_FAR_M, np.inf, np.nan, 0.0]], np.float32)
        colours = depth_colours(depth)
        self.assertEqual(colours.shape, (1, 7, 3))
        np.testing.assert_array_equal(colours[0, 0], DEPTH_STOPS[0])           # nearest: the first stop
        np.testing.assert_array_equal(colours[0, 1], DEPTH_STOPS[3])           # half way: the middle stop
        for far in colours[0, 2:]:                                             # the far end, beyond it and misses
            np.testing.assert_array_equal(far, DEPTH_STOPS[-1])


class CameraPathTest(unittest.TestCase):
    def test_through_every_key_holding_outside_them(self):
        path = CameraPath([{"t": 10.0, "eye": [0, 0, 8], "target": "robot"},
                           {"t": 12.0, "eye_robot": [4, 0, 2], "target": "robot"},
                           {"t": 14.0, "eye": [0, 4, 1], "target": [1, 1, 0]}], look_up_m=0.5)
        robot = (1.0, 2.0, 0.1)
        for t, eye in ((10.0, (0, 0, 8)), (12.0, (5, 2, 2.1)), (14.0, (0, 4, 1)), (3.0, (0, 0, 8)), (20.0, (0, 4, 1))):
            np.testing.assert_allclose(path.at(t, robot)[0], eye, atol=1e-9)
        np.testing.assert_allclose(path.at(10.0, robot)[1], (1.0, 2.0, 0.6))      # "robot": its position, looked a bit above
        np.testing.assert_allclose(path.at(14.0, robot)[1], (1, 1, 0))
        mid = path.at(11.0, robot)[0]
        self.assertTrue(0 < mid[0] < 5 and 2.1 < mid[2] < 8)                       # on the way between the first two

    def test_a_path_needs_two_distinct_times(self):
        with self.assertRaises(ValueError):
            CameraPath([{"t": 1.0, "eye": [0, 0, 1], "target": "robot"}])
        with self.assertRaises(ValueError):
            CameraPath([{"t": 1.0, "eye": [0, 0, 1], "target": "robot"}, {"t": 1.0, "eye": [1, 0, 1], "target": "robot"}])


class LidarRecorderTest(unittest.TestCase):
    class Interface:
        def __init__(self):
            self.calls = 0

        def get_linear_depth_data(self, path):
            self.calls += 1
            return [] if self.calls == 1 else [[1.0], [2.0], [3.0]]          # nothing before the first scan

        def get_azimuth_data(self, path):
            return [-0.5, 0.0, 0.5]

    def test_every_frame_kept_with_nan_where_the_sensor_gave_nothing(self):
        recorder = robot_film.LidarRecorder.__new__(robot_film.LidarRecorder)
        recorder.path, recorder.azimuth, recorder.ranges, recorder.error = "/Lidar", None, [], None
        recorder.interface = self.Interface()
        for _ in range(3):
            recorder.read()
        with tempfile.TemporaryDirectory() as folder:
            summary = recorder.save(Path(folder) / "lidar.npz")
            data = np.load(Path(folder) / "lidar.npz")
            self.assertEqual((summary["frames"], summary["rays"]), (3, 3))
            self.assertTrue(np.isnan(data["ranges"][0]).all())
            np.testing.assert_allclose(data["ranges"][2], [1, 2, 3])
            np.testing.assert_allclose(data["azimuth"], [-0.5, 0.0, 0.5])


class CentreDepthTest(unittest.TestCase):
    def test_median_of_the_middle_where_something_was_hit(self):
        depth = np.full((100, 200), 9.0, np.float32)
        depth[45:55, 90:110] = 2.0
        depth[50, 100] = np.inf                                                # a miss in the middle is left out
        self.assertAlmostEqual(centre_depth(depth), 2.0)
        self.assertIsNone(centre_depth(np.full((10, 10), np.inf, np.float32)))


class RobotFilmTest(unittest.TestCase):
    """RobotFilm with the Kit camera and the encoder replaced: which streams it writes and what film.jsonl says."""

    class Camera:
        lens = {"size": [8, 4], "focal_mm": 24.0}

        def __init__(self, stage, fixed=False, offset=None, path=None):
            self.eye = self.target = None
            self.offset = offset or (2.6, 0.8, 1.4)

        def update(self, position, yaw_deg, clear=None, seconds=None):
            self.eye, self.target = follow_pose(position, yaw_deg)

        def read(self):
            return np.zeros((4, 8, 3), np.uint8)

        def close(self):
            pass

    class Writer:
        def __init__(self, path, size, fps):
            self.path, self.size, self.fps, self.frames = path, size, fps, 0

        def write(self, rgb):
            self.frames += 1

        def close(self):
            return 0

    class RobotCamera:
        def read(self):
            return np.zeros((2, 4, 3), np.uint8), np.full((2, 4), 3.0, np.float32)

    def test_every_stream_and_the_camera_pose_per_frame(self):
        saved = robot_film.FollowCamera, robot_film.FrameWriter
        robot_film.FollowCamera, robot_film.FrameWriter = self.Camera, self.Writer
        try:
            with tempfile.TemporaryDirectory() as folder:
                film = robot_film.RobotFilm(None, Path(folder), 2, self.RobotCamera())
                for tick in (10, 12):
                    film.aim((1.0, 2.0, 0.1), 0.0)
                    film.write((6, 3, bytes(6 * 3 * 4)), tick, {"robot": {"command": [0.5, 0.0]}})
                result = film.close()
                rows = [json.loads(line) for line in (Path(folder) / "film.jsonl").read_text().splitlines()]
        finally:
            robot_film.FollowCamera, robot_film.FrameWriter = saved
        self.assertEqual(sorted(k for k, v in result.items() if isinstance(v, dict) and "frames" in v),
                         ["film-robot", "game-view", "robot-camera", "robot-depth"])
        self.assertEqual({v["frames"] for v in result.values() if isinstance(v, dict) and "frames" in v}, {2})
        self.assertEqual((result["fps"], result["lens"]["focal_mm"], result["view"]), (30.0, 24.0, "follow"))
        with self.assertRaises(ValueError):
            robot_film.RobotFilm(None, Path("."), 2, view="orbit")
        with self.assertRaises(ValueError):
            robot_film.RobotFilm(None, Path("."), 2, view="path")                 # a path view needs a path
        self.assertEqual([(r["frame"], r["tick"]) for r in rows], [(0, 10), (1, 12)])
        self.assertEqual((rows[1]["robot_centre_depth_m"], rows[1]["robot"]["command"]), (3.0, [0.5, 0.0]))
        np.testing.assert_allclose(rows[1]["eye"] + rows[1]["target"], [-1.6, 2.8, 1.5, 1.0, 2.0, 0.3], atol=1e-4)

    def test_nothing_is_written_until_every_camera_has_a_picture(self):
        """film-gate-5: a film started mid-run (--film-from) met its new camera's empty first frame."""
        class LateCamera(self.Camera):
            calls = 0

            def read(self):
                LateCamera.calls += 1
                return None if LateCamera.calls == 1 else super().read()

        class LateRobotCamera:
            calls = 0

            def read(self):
                LateRobotCamera.calls += 1
                if LateRobotCamera.calls <= 2:
                    return None, None
                return np.zeros((2, 4, 3), np.uint8), np.full((2, 4), 3.0, np.float32)

        saved = robot_film.FollowCamera, robot_film.FrameWriter
        robot_film.FollowCamera, robot_film.FrameWriter = LateCamera, self.Writer
        try:
            with tempfile.TemporaryDirectory() as folder:
                film = robot_film.RobotFilm(None, Path(folder), 2, LateRobotCamera())
                written = [film.write((6, 3, bytes(6 * 3 * 4)), tick, {}) for tick in (10, 12, 14, 16)]
                result = film.close()
                rows = [json.loads(line) for line in (Path(folder) / "film.jsonl").read_text().splitlines()]
        finally:
            robot_film.FollowCamera, robot_film.FrameWriter = saved
        self.assertEqual(written, [False, False, True, True])
        self.assertEqual(result["frames_before_first_picture"], 2)
        self.assertEqual([(r["frame"], r["tick"]) for r in rows], [(0, 14), (1, 16)])
        self.assertEqual({v["frames"] for v in result.values() if isinstance(v, dict) and "frames" in v}, {2})

    def test_rendered_waits_for_a_picture(self):
        self.assertIsNone(robot_film.rendered(np.zeros(0, np.uint8)))
        self.assertEqual(robot_film.rendered(np.zeros((2, 3, 4), np.uint8)).shape, (2, 3, 3))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs FFmpeg")
class FrameWriterTest(unittest.TestCase):
    def test_frames_at_a_fixed_rate(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "film.mp4"
            writer = FrameWriter(path, (64, 36), 30.0)
            for i in range(15):
                writer.write(np.full((36, 64, 3), i * 10, np.uint8))
            self.assertEqual(writer.close(), 0)
            probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                                               "-show_entries", "stream=nb_read_frames,r_frame_rate", "-of", "json",
                                               str(path)], capture_output=True, text=True).stdout)["streams"][0]
            self.assertEqual((int(probe["nb_read_frames"]), probe["r_frame_rate"]), (15, "30/1"))

    def test_a_frame_of_another_size_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            writer = FrameWriter(Path(folder) / "film.mp4", (64, 36), 30.0)
            with self.assertRaises(ValueError):
                writer.write(np.zeros((36, 60, 3), np.uint8))
            writer.close()


if __name__ == "__main__":
    unittest.main()
