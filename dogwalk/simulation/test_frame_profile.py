"""Unit tests for frame_profile. Run from dogwalk-robotics: python -m unittest simulation/test_frame_profile.py"""
import csv
from pathlib import Path
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.frame_profile import FrameProfile  # noqa: E402


class FrameProfileTest(unittest.TestCase):
    def test_stages_accumulate_until_a_frame_is_presented(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.csv"
            profile = FrameProfile(path)
            for _ in range(2):  # two loop iterations feed one presented frame
                with profile.stage("work"):
                    time.sleep(0.01)
            profile.presented(3)
            with profile.stage("other"):
                pass
            profile.presented(6)
            profile.close()
            rows = list(csv.DictReader(path.open()))
        self.assertEqual([r["tick"] for r in rows], ["3", "6"])
        self.assertGreaterEqual(float(rows[0]["work"]), 19.0)
        self.assertLessEqual(float(rows[0]["work"]), float(rows[0]["frame_ms"]))
        self.assertEqual(float(rows[1]["work"]), 0.0)  # stages reset after each presented frame

    def test_counters_are_per_frame_totals_written_after_the_stages(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.csv"
            profile = FrameProfile(path)
            with profile.stage("work"):
                pass
            profile.count("changes", 2)
            profile.count("changes", 3)
            profile.presented(3)
            profile.presented(6)
            profile.close()
            with path.open() as f:
                header = next(csv.reader(f))
            rows = list(csv.DictReader(path.open()))
        self.assertEqual(header, ["tick", "frame_ms", "work", "n_changes"])
        self.assertEqual([r["n_changes"] for r in rows], ["5", "0"])

    def test_disabled_profile_does_nothing(self):
        profile = FrameProfile.disabled()
        with profile.stage("work"):
            pass
        profile.count("changes")
        profile.presented(1)
        profile.close()
        self.assertEqual(profile.rows, [])


if __name__ == "__main__":
    unittest.main()
