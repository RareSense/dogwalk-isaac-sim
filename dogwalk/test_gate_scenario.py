"""Unit tests for gate_scenario. Run from dogwalk-robotics: python -m unittest test_gate_scenario.py"""
import math
import unittest

import gate_scenario as g

STAGE_PROBE_DIRECTION = (-0.7660444576809404, -0.6427875923322682)  # /World/GateProbe dogwalk:direction


class FrameTest(unittest.TestCase):
    def test_swing_side_is_the_stage_probe_direction(self):
        self.assertAlmostEqual(g.SWING[0], STAGE_PROBE_DIRECTION[0], places=6)
        self.assertAlmostEqual(g.SWING[1], STAGE_PROBE_DIRECTION[1], places=6)

    def test_frames_round_trip(self):
        for along, swing in ((0.0, 0.0), (1.3, -0.7), (-0.4, 2.2)):
            back = g.to_gate(*g.to_world(along, swing))
            self.assertAlmostEqual(back[0], along)
            self.assertAlmostEqual(back[1], swing)

    def test_cases_start_on_the_intended_sides(self):
        cases = {c.name: c for c in g.CASES}
        for name in ("locked", "unlocked"):
            x, y, yaw = g.start_pose_world(cases[name])
            self.assertLess(g.to_gate(x, y)[1], -1.0)                     # near side, outside the doorway
            self.assertTrue(g.doorway_clear(x, y, yaw))
            heading = (math.cos(math.radians(yaw)), math.sin(math.radians(yaw)))
            self.assertAlmostEqual(heading[0] * g.SWING[0] + heading[1] * g.SWING[1], 1.0)  # facing through
        x, y, yaw = g.start_pose_world(cases["blocked"])
        along, swing = g.to_gate(x, y)
        self.assertTrue(0 < swing < g.LEAF_END_M and g.LEAF_START_M < along < g.LEAF_END_M)  # inside the swing arc

    def test_a_robot_across_the_doorways_corner_is_not_clear(self):
        """Parked diagonally so that the strip's corner pokes into its side: no robot corner is in the strip,
        but the footprints overlap (reported clear before 2026-12-04)."""
        corner = g.to_world(g.LEAF_END_M, g.DOORWAY_HALF_DEPTH_M)
        for offset, expect_clear in ((0.14, False), (0.26, True)):   # the strip's corner 0.2 m in, then 0.37 m out
            centre = g.to_world(g.LEAF_END_M + offset, g.DOORWAY_HALF_DEPTH_M + offset)
            yaw = math.degrees(math.atan2(centre[1] - corner[1], centre[0] - corner[0]))  # back edge faces the corner
            footprint = g.robot_footprint(*centre, yaw)
            strip = [g.to_gate(*p) for p in footprint]
            self.assertFalse(any(g.LEAF_START_M <= a <= g.LEAF_END_M and abs(s) <= g.DOORWAY_HALF_DEPTH_M
                                 for a, s in strip))                                         # no corner inside
            self.assertEqual(g.doorway_clear(*centre, yaw), expect_clear)

    def test_blocked_robot_stays_clear_of_where_pinda_stands(self):
        # The robot's footprint (axis-aligned in the gate frame, heading "along") must keep a margin of
        # 10 cm from Pinda's capsule at the spots where the released story stops her at the gate.
        case = next(c for c in g.CASES if c.name == "blocked")
        self.assertEqual(case.heading, "along")
        (a, s), hl, hw = case.robot_start, g.ROBOT_HALF_LENGTH_M, g.ROBOT_HALF_WIDTH_M
        for spot in (g.PINDA_INSPECTS_AT, g.PINDA_UNLOCKS_AT):
            dx = max(a - hl - spot[0], 0.0, spot[0] - (a + hl))
            dy = max(s - hw - spot[1], 0.0, spot[1] - (s + hw))
            self.assertGreater(math.hypot(dx, dy), g.PINDA_RADIUS_M + 0.10, spot)

    def test_blocked_robot_is_reached_by_the_leaf_early(self):
        # The leaf's swing-side face meets the robot's inner side within ten degrees of opening.
        case = next(c for c in g.CASES if c.name == "blocked")
        inner = case.robot_start[1] - g.ROBOT_HALF_WIDTH_M
        reach = min(g.LEAF_END_M, case.robot_start[0] + g.ROBOT_HALF_LENGTH_M)
        angle = next(d for d in range(0, 91) if reach * math.sin(math.radians(d))
                     + g.LEAF_THICKNESS_M / 2 * math.cos(math.radians(d)) >= inner)
        self.assertLessEqual(angle, 10)


class ObserverTest(unittest.TestCase):
    def test_robot_never_blocks_itself_but_blocks_pinda(self):
        case = next(c for c in g.CASES if c.name == "unlocked")
        in_doorway = (*g.to_world(0.9, 0.0), g.start_pose_world(case)[2])
        robot_view, story_view = g.step_states(case, 90.0, 0.0, in_doorway, 3.0)
        self.assertEqual((robot_view, story_view), ("PASSABLE", "BLOCKED"))

    def test_robot_waits_until_passable(self):
        case = next(c for c in g.CASES if c.name == "unlocked")
        pose = g.start_pose_world(case)
        self.assertEqual(g.drive_command(case, "OPENING", pose), 0.0)
        self.assertEqual(g.drive_command(case, "PASSABLE", pose), g.DRIVE_SPEED_M_S)


class JudgeTest(unittest.TestCase):
    def trace(self, case, angles, poses):
        rows = []
        for t, (angle, pose) in enumerate(zip(angles, poses)):
            robot_view, story_view = g.step_states(case, angle, 0.0, pose, float(t))
            rows.append({"t": t, "angle_deg": angle, "state": robot_view, "story_state": story_view, "robot": list(pose)})
        return rows

    def test_unlocked_case_passes_when_the_robot_gets_through_and_pinda_waits(self):
        case = next(c for c in g.CASES if c.name == "unlocked")
        start = g.start_pose_world(case)
        yaw = start[2]
        poses = [start, start, (*g.to_world(0.9, 0.0), yaw), (*g.to_world(0.9, 1.0), yaw)]
        result = g.judge(case, self.trace(case, [0, 40, 89, 89], poses))
        self.assertTrue(result["passed"], result)

    def test_blocked_case_fails_if_the_leaf_opens(self):
        case = next(c for c in g.CASES if c.name == "blocked")
        start = g.start_pose_world(case)
        result = g.judge(case, self.trace(case, [0, 70], [start, start]))
        self.assertFalse(result["passed"])


if __name__ == "__main__":
    unittest.main()
