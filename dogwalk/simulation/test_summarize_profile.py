"""Unit tests for summarize_profile. Run from dogwalk-robotics: python -m unittest simulation/test_summarize_profile.py"""
import sys
from pathlib import Path
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.frame_profile import FrameProfile  # noqa: E402
from simulation.summarize_profile import is_counter, load, summary  # noqa: E402


class SummaryTest(unittest.TestCase):
    def test_stalls_are_matched_with_the_counters_active_in_them(self):
        rows = [{"tick": 3 * i, "frame_ms": 100.0, "kit_render": 40.0, "fade_prepare": 0.5, "n_usd_resyncs": 0}
                for i in range(8)]
        rows += [{"tick": 30, "frame_ms": 800.0, "kit_render": 750.0, "fade_prepare": 0.5, "n_usd_resyncs": 4},
                 {"tick": 33, "frame_ms": 800.0, "kit_render": 750.0, "fade_prepare": 0.5, "n_usd_resyncs": 2}]
        s = summary(rows, stall_ms=300)
        self.assertEqual((s["stalls"], s["stall_ticks"]), (2, [30, 33]))
        self.assertAlmostEqual(s["stall_time_share"], 1600 / 2400)
        self.assertEqual(s["counter_active"], {"n_usd_resyncs": (1.0, 0.0)})  # stage times are not counters

    def test_reads_what_frame_profile_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.csv"
            profile = FrameProfile(path)
            with profile.stage("kit_render"):
                pass
            profile.count("usd_resyncs", 3)
            profile.presented(3)
            profile.close()
            rows = load(path)
        self.assertEqual(rows[0]["n_usd_resyncs"], 3.0)
        self.assertTrue(is_counter("n_usd_resyncs") and is_counter("fade_near") and not is_counter("fade_prepare"))


if __name__ == "__main__":
    unittest.main()
