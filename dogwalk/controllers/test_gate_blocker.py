"""Unit tests for the video's gate controller. Run from dogwalk-robotics: python -m unittest controllers/test_gate_blocker.py"""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import robots  # noqa: E402
from controllers.gate_blocker import GateBlocker, make_controller  # noqa: E402


class GateBlockerTest(unittest.TestCase):
    def test_it_stands_until_pinda_has_been_held_four_seconds_then_drives_off_for_two_and_a_half(self):
        blocker = GateBlocker()
        self.assertEqual(blocker.command_at(10.0, held=False), (0.0, 0.0))     # the story has not reached the gate
        self.assertEqual(blocker.command_at(40.0, held=True), (0.0, 0.0))      # the hold starts
        self.assertEqual(blocker.command_at(43.9, held=True), (0.0, 0.0))
        self.assertEqual(blocker.command_at(44.0, held=True), (GateBlocker.SPEED_M_S, 0.0))
        self.assertEqual(blocker.command_at(46.4, held=False), (GateBlocker.SPEED_M_S, 0.0))   # the gate has cleared
        self.assertEqual(blocker.command_at(46.5, held=False), (0.0, 0.0))     # DRIVE_S is over
        self.assertEqual(blocker.command_at(60.0, held=True), (0.0, 0.0))      # a new hold waits its 4 s again

    def test_it_stops_short_of_anything_ahead(self):
        blocker = GateBlocker()
        blocker.command_at(0.0, held=True)
        self.assertEqual(blocker.command_at(4.0, held=True, clearance_m=1.5), (GateBlocker.SPEED_M_S, 0.0))
        self.assertEqual(blocker.command_at(4.5, held=True, clearance_m=0.55), (0.0, 0.0))   # the fence bends here
        self.assertEqual(blocker.command_at(4.6, held=True, clearance_m=None), (GateBlocker.SPEED_M_S, 0.0))

    def test_facing_an_obstacle_it_backs_off_and_keeps_that_way(self):
        blocker = GateBlocker()
        blocker.command_at(0.0, held=True)
        # Pushed round to face the fence 0.41 m away, clear behind.
        self.assertEqual(blocker.command_at(4.0, held=True, clearance_m=0.41, behind_m=None), (-GateBlocker.SPEED_M_S, 0.0))
        self.assertEqual(blocker.command_at(4.5, held=True, clearance_m=1.2, behind_m=3.0), (-GateBlocker.SPEED_M_S, 0.0))
        self.assertEqual(blocker.command_at(5.0, held=True, clearance_m=1.5, behind_m=0.5), (0.0, 0.0))   # stops short
        self.assertEqual(blocker.command_at(6.6, held=False, clearance_m=2.0, behind_m=None), (0.0, 0.0))  # DRIVE_S over

    def test_boxed_in_or_without_a_rear_beam_it_stays(self):
        boxed, unknown = GateBlocker(), GateBlocker()
        for blocker in (boxed, unknown):
            blocker.command_at(0.0, held=True)
        self.assertEqual(boxed.command_at(4.0, held=True, clearance_m=0.3, behind_m=0.2), (0.0, 0.0))
        self.assertEqual(unknown.command_at(4.0, held=True, clearance_m=0.3), (0.0, 0.0))

    def test_it_first_turns_back_along_the_fence(self):
        blocker = GateBlocker(heading_deg=-50.0)
        blocker.command_at(0.0, held=True, yaw_deg=-32.0)
        # Pushed round to -32 deg; turning clockwise (negative) back to -50 comes first.
        self.assertEqual(blocker.command_at(4.0, held=True, clearance_m=0.41, yaw_deg=-32.0), (0.0, -GateBlocker.TURN_RAD_S))
        self.assertEqual(blocker.command_at(5.0, held=True, clearance_m=0.9, yaw_deg=-41.0), (0.0, -GateBlocker.TURN_RAD_S))
        self.assertEqual(blocker.command_at(6.0, held=True, clearance_m=7.9, yaw_deg=-47.0), (GateBlocker.SPEED_M_S, 0.0))
        self.assertEqual(blocker.command_at(8.4, held=False, clearance_m=7.0, yaw_deg=-48.0), (GateBlocker.SPEED_M_S, 0.0))
        self.assertEqual(blocker.command_at(8.5, held=False, clearance_m=7.0, yaw_deg=-48.0), (0.0, 0.0))

    def test_headings_wrap_around(self):
        blocker = GateBlocker(heading_deg=175.0)
        blocker.command_at(0.0, held=True)
        self.assertEqual(blocker.command_at(4.0, held=True, yaw_deg=-170.0), (0.0, -GateBlocker.TURN_RAD_S))   # 15 deg clockwise

    def test_turning_gives_up_after_align_s(self):
        blocker = GateBlocker(heading_deg=-50.0)
        blocker.command_at(0.0, held=True)
        self.assertEqual(blocker.command_at(4.0, held=True, clearance_m=3.0, yaw_deg=-20.0), (0.0, -GateBlocker.TURN_RAD_S))
        self.assertEqual(blocker.command_at(8.0, held=True, clearance_m=3.0, yaw_deg=-25.0), (GateBlocker.SPEED_M_S, 0.0))

    def test_still_held_after_a_drive_it_tries_again_up_to_three_times(self):
        blocker = GateBlocker()
        blocker.command_at(0.0, held=True)
        for attempt in range(GateBlocker.ATTEMPTS):
            start = 4.0 + attempt * GateBlocker.DRIVE_S
            self.assertEqual(blocker.command_at(start, held=True, clearance_m=2.0), (GateBlocker.SPEED_M_S, 0.0))
            self.assertEqual(blocker.command_at(start + GateBlocker.DRIVE_S, held=True, clearance_m=2.0)[0],
                             GateBlocker.SPEED_M_S if attempt + 1 < GateBlocker.ATTEMPTS else 0.0)
        self.assertEqual(blocker.attempts, GateBlocker.ATTEMPTS)
        self.assertEqual(blocker.command_at(30.0, held=True, clearance_m=2.0), (0.0, 0.0))

    def test_its_speed_is_the_cosims_throttle_on_the_jackal(self):
        self.assertAlmostEqual(GateBlocker.SPEED_M_S, 0.48 * 21.0 * robots.JACKAL.wheel_radius_m, places=2)


class ControllerTest(unittest.TestCase):
    @staticmethod
    def observation(time_s, held, yaw_deg=-50.0, ahead=2.0, behind=3.0):
        return {"time_s": time_s, "robot": {"x": 0.0, "y": 0.0, "z": 0.0, "yaw_deg": yaw_deg},
                "range_ahead_m": ahead, "range_behind_m": behind, "gate": {"pinda_held": held}}

    def test_it_drives_off_along_the_heading_it_started_with(self):
        controller = make_controller()
        controller.reset(self.observation(0.0, False, yaw_deg=-50.0))
        self.assertEqual(controller.act(self.observation(1.0, True, yaw_deg=-30.0)), (0.0, 0.0))
        self.assertEqual(controller.act(self.observation(5.0, True, yaw_deg=-30.0)), (0.0, -GateBlocker.TURN_RAD_S))
        self.assertEqual(controller.act(self.observation(6.0, True, yaw_deg=-49.0)), (GateBlocker.SPEED_M_S, 0.0))

    def test_reset_forgets_the_previous_attempt(self):
        controller = make_controller()
        controller.reset(self.observation(0.0, False))
        controller.act(self.observation(1.0, True))
        controller.reset(self.observation(0.0, False))
        self.assertEqual(controller.act(self.observation(4.5, True)), (0.0, 0.0))   # a new hold waits its 4 s again


if __name__ == "__main__":
    unittest.main()
