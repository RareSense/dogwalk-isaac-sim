"""Unit tests for world_follow. Needs OpenUSD (pxr), e.g. the project's .venv:
.venv/bin/python -m unittest simulation/test_world_follow.py"""
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
try:
    from pxr import Gf, Usd, UsdGeom
except ImportError:
    Usd = None


def game_matrix(x, y, z):
    """A released-game 3x4 row-major pose (Y up) at (x, y, z) with no rotation."""
    return [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z]


@unittest.skipIf(Usd is None, "OpenUSD (pxr) is not installed")
class FrameErrorsTest(unittest.TestCase):
    def world(self, actor_xyz, prop_visible=True):
        from isaac_objects import usd_matrix, z_up_transform
        stage = Usd.Stage.CreateInMemory()
        dog = UsdGeom.Xform.Define(stage, "/World/GameCharacters/Dog")
        dog.AddTranslateOp().Set(Gf.Vec3d(*actor_xyz))
        dog.AddOrientOp().Set(Gf.Quatf(1, 0, 0, 0))
        ball = UsdGeom.Xform.Define(stage, "/World/Gameplay/LiveObjects/tennis_ball/GEO_ball")
        ball.AddTransformOp().Set(usd_matrix(z_up_transform(game_matrix(1, 0, -2))))
        if not prop_visible:
            ball.CreateVisibilityAttr("invisible")
        return SimpleNamespace(stage=stage, actor_roots={"Dog": dog.GetPrim()},  # the stage must stay alive
                               props=SimpleNamespace(parts={"tennis_ball/GEO_ball": SimpleNamespace(root=ball)}),
                               wildlife={})

    def frame(self, prop_visible=True):
        return {"actors": {"Dog": {"m": game_matrix(4, 0, -3)}},
                "world": {"parts": {"tennis_ball/GEO_ball": {"m": game_matrix(1, 0, -2), "visible": prop_visible}}},
                "wildlife": {}}

    def test_a_stage_built_from_the_frame_has_no_error(self):
        from simulation.world_follow import frame_errors
        errors = frame_errors(self.world((4, 3, 0)), self.frame())  # game (4, 0, -3) is stage (4, 3, 0)
        self.assertLess(errors["actor_position_m"], 1e-9)
        self.assertLess(errors["prop_matrix"], 1e-9)
        self.assertEqual(errors["prop_shown_mismatches"], 0)

    def test_a_stale_actor_and_a_hidden_prop_are_caught(self):
        from simulation.world_follow import frame_errors
        errors = frame_errors(self.world((4, 2.5, 0), prop_visible=False), self.frame(prop_visible=True))
        self.assertAlmostEqual(errors["actor_position_m"], 0.5, places=6)
        self.assertEqual(errors["prop_shown_mismatches"], 1)

    def test_props_absent_from_a_frame_are_held_to_their_latest_state(self):
        from simulation.world_follow import WorldFollowRecord
        world, record = self.world((4, 3, 0)), WorldFollowRecord()
        record.check(world, self.frame())                       # the frame that brought the ball's pose
        quiet = {"actors": self.frame()["actors"], "world": {"parts": {}}, "wildlife": {}}
        errors = record.check(world, quiet)                     # the ball did not change: no entry, no error
        self.assertLess(errors["prop_matrix"], 1e-9)
        world.props.parts["tennis_ball/GEO_ball"].root.GetPrim().GetAttribute("xformOp:transform").Set(Gf.Matrix4d(1))
        self.assertGreater(record.check(world, quiet)["prop_position_m"], 1.0)  # the stage drifted from it

    def test_objects_in_view_counts_pixels_under_each_root(self):
        import numpy as np
        from simulation.world_follow import objects_in_view
        ids = np.array([[0, 1, 1], [2, 2, 3]], np.uint32)
        labels = {"0": "BACKGROUND", "1": "/World/GameCharacters/Dog/Body/Mesh", "2": "/World/GameCharacters/Dogwood",
                  "3": "/World/Gameplay/LiveObjects/tennis_ball/GEO_ball"}
        seen = objects_in_view({"data": ids, "info": {"idToLabels": labels}},
                               {"Dog": "/World/GameCharacters/Dog", "tennis_ball": "/World/Gameplay/LiveObjects/tennis_ball",
                                "Child": "/World/GameCharacters/Child"})
        self.assertEqual(seen, {"Dog": 2, "tennis_ball": 1, "Child": 0})  # "Dogwood" is not under Dog

    def test_the_record_keeps_maxima_and_sums_mismatches(self):
        from simulation.world_follow import WorldFollowRecord
        record = WorldFollowRecord()
        record.add({"actor_position_m": 0.1, "prop_shown_mismatches": 1})
        record.add({"actor_position_m": 0.0, "prop_shown_mismatches": 2})
        self.assertEqual(record.summary(), {"frames": 2, "actor_position_m": 0.1, "prop_shown_mismatches": 3})


if __name__ == "__main__":
    unittest.main()
