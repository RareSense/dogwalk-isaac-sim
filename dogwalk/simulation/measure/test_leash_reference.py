"""Unit tests for the leash reference summary. Run: python -m unittest simulation/measure/test_leash_reference.py"""
import sys
from pathlib import Path
import unittest

# The measured modules sit next to this file; import them from any working folder.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from leash_reference import expected_pull_factor, summarise

DRAGGING = 6.0
HEADER = {"maximum_leash_length_m": 6.5, "leash_locking_threshold_m": 0.5, "dragging_distance_m": DRAGGING,
          "catching_up_distance_m": 2.5, "ground_pull_thresholds": {"snow": 0.9}, "engine": "test"}


def sample(tick, phase, length, dog_speed, pinda_speed, movement="WALK", previous_length=None, dog_state="MOVING"):
    # The release computes the pull from the previous tick's leash length.
    pull = expected_pull_factor(length if previous_length is None else previous_length, 0.9, DRAGGING)
    return {"tick": tick, "phase": phase, "phase_tick": 0,
            "dog": {"position": [0, 0, 0], "velocity": [dog_speed, 0, 0], "state": dog_state, "movement": "RUN"},
            "pinda": {"position": [0, 0, 0], "velocity": [pinda_speed, 0, 0], "state": "CATCHING_UP",
                      "movement": movement, "terrain": "SNOW", "stamina": 10},
            "leash": {"length_m": length, "change_m": 0, "pull_factor": pull, "pull_threshold": 0.9,
                      "limit_reached": length >= DRAGGING - 0.25, "held": True}}


def synthetic_trace(blocked=False):
    lengths = [2.0] * 10 + [2.0 + 4.2 * i / 239 for i in range(240)] + [max(6.2 - 0.05 * i, 3.0) for i in range(180)]
    samples = []
    for tick, length in enumerate(lengths):
        previous = lengths[tick - 1] if tick else length
        if tick < 10:
            samples.append(sample(tick, "settle", length, 0, 0, "IDLE", previous))
        elif tick < 250:  # leash grows from 2.0 m to 6.2 m while the dog runs
            i = tick - 10
            samples.append(sample(tick, "run away", length, 4.0, 1.0 + 2.0 * i / 239,
                                  "RUN_DRAGGED" if length > 5.5 else "RUN", previous,
                                  "PUSHING" if blocked and i > 200 else "MOVING"))
        else:  # dog stops; leash relaxes and Pinda slows
            i = tick - 250
            samples.append(sample(tick, "hold still", length, 0, max(3.0 - 0.1 * i, 0), "WALK", previous))
    return HEADER, samples


class SummaryTest(unittest.TestCase):
    def setUp(self):
        self.summary = summarise(*synthetic_trace())

    def test_pull_starts_at_threshold_of_dragging_distance(self):
        onset = self.summary["pull_onset"]
        self.assertAlmostEqual(onset["expected_length_m"], 5.4)
        growth_per_tick = 4.2 / 239
        # The triggering length is the first sample at or past the threshold.
        self.assertGreaterEqual(onset["trigger_length_m"], 5.4)
        self.assertLess(onset["trigger_length_m"] - 5.4, growth_per_tick)

    def test_limit_reached_at_dragging_distance_minus_quarter_metre(self):
        limit = self.summary["limit_reached"]
        self.assertGreaterEqual(limit["leash_length_m"], 5.75)
        self.assertEqual(limit["expected_length_m"], 5.75)

    def test_formula_matches_logged_pull(self):
        self.assertLess(self.summary["pull_factor_formula_max_error"], 1e-9)

    def test_release_after_stop(self):
        after = self.summary["after_dog_stops"]
        self.assertIsNotNone(after["pull_ends_s"])
        self.assertIsNotNone(after["pinda_half_speed_s"])

    def test_transitions_record_dragging(self):
        movements = [t["movement"] for t in self.summary["pinda_transitions"]]
        self.assertIn("RUN_DRAGGED", movements)

    def test_clear_run_is_not_blocked(self):
        self.assertEqual(self.summary["dog_blocked_ticks"], 0)

    def test_blocked_run_is_flagged(self):
        blocked = summarise(*synthetic_trace(blocked=True))
        self.assertGreater(blocked["dog_blocked_ticks"], 0)
        self.assertGreater(blocked["dog_blocked_during_pull_ticks"], 0)


if __name__ == "__main__":
    unittest.main()
