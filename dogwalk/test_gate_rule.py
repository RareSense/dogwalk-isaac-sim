"""Unit tests for gate_rule. Run from dogwalk-robotics: python -m unittest test_gate_rule.py"""
import unittest

from gate_rule import PASSABLE_ANGLE_DEG, STALL_GRACE_S, GateReading, gate_state

LATER = STALL_GRACE_S + 1.0


class GateRuleTest(unittest.TestCase):
    def test_locked_gate_is_locked_however_it_is_pushed(self):
        self.assertEqual(gate_state(GateReading(False, 3.0, 10.0, True, LATER)), "LOCKED")

    def test_just_unlocked_still_leaf_is_opening_not_blocked(self):
        self.assertEqual(gate_state(GateReading(True, 0.0, 0.0, True, 0.0)), "OPENING")

    def test_unlocked_gate_swinging_is_opening(self):
        self.assertEqual(gate_state(GateReading(True, 30.0, 45.0, True, LATER)), "OPENING")

    def test_unlocked_open_and_clear_is_passable(self):
        self.assertEqual(gate_state(GateReading(True, 88.0, 0.0, True, LATER)), "PASSABLE")
        self.assertEqual(gate_state(GateReading(True, -88.0, 0.0, True, LATER)), "PASSABLE")  # swing direction does not matter

    def test_opening_that_stalled_short_is_blocked(self):
        self.assertEqual(gate_state(GateReading(True, 35.0, 0.5, True, LATER)), "BLOCKED")

    def test_open_but_someone_else_in_the_doorway_is_blocked(self):
        self.assertEqual(gate_state(GateReading(True, 90.0, 0.0, False, LATER)), "BLOCKED")

    def test_threshold_is_inclusive(self):
        self.assertEqual(gate_state(GateReading(True, PASSABLE_ANGLE_DEG, 0.0, True, LATER)), "PASSABLE")


if __name__ == "__main__":
    unittest.main()
