"""Unit tests for the cut-away carriers in player_camera_fade. Needs OpenUSD (pxr), e.g. the project's
.venv: .venv/bin/python -m unittest simulation/test_player_camera_fade.py"""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from pxr import Tf, Usd, UsdGeom
except ImportError:  # the system Python on the Mac has no OpenUSD
    Usd = None


def forest():
    """/World/Cluster: an instanced cluster of two instanced trees 30 m apart, each with a trunk mesh
    and a knothole mesh (fade groups), plus /World/Stump, a plain (not instanced) group."""
    stage = Usd.Stage.CreateInMemory()
    stage.CreateClassPrim("/_Tree")
    UsdGeom.Mesh.Define(stage, "/_Tree/Trunk")
    UsdGeom.Mesh.Define(stage, "/_Tree/Knothole")
    stage.CreateClassPrim("/_Cluster")
    for name, x in (("TreeA", 0.0), ("TreeB", 30.0)):
        tree = UsdGeom.Xform.Define(stage, f"/_Cluster/{name}")
        tree.AddTranslateOp().Set((x, 0, 0))
        tree.GetPrim().GetReferences().AddInternalReference("/_Tree")
        tree.GetPrim().SetInstanceable(True)
    cluster = UsdGeom.Xform.Define(stage, "/World/Cluster").GetPrim()
    cluster.GetReferences().AddInternalReference("/_Cluster")
    cluster.SetInstanceable(True)
    UsdGeom.Mesh.Define(stage, "/World/Stump")
    groups = [[f"/World/Cluster/{name}/{part}", [x - 1, -1, 0], [x + 1, 1, 6]]
              for name, x in (("TreeA", 0.0), ("TreeB", 30.0)) for part in ("Trunk", "Knothole")]
    groups.append(["/World/Stump", [5, 5, 0], [6, 6, 1]])
    return stage, groups


@unittest.skipIf(Usd is None, "OpenUSD (pxr) is not installed")
class CutawayGroupsTest(unittest.TestCase):
    def test_fade_groups_become_ordinary_prims(self):
        from simulation.player_camera_fade import expand_instances
        stage, groups = forest()
        self.assertTrue(stage.GetPrimAtPath(groups[0][0]).IsInstanceProxy())
        expanded = expand_instances(stage, [path for path, *_ in groups])
        self.assertEqual(expanded, 3)  # the cluster, then its two trees
        for path, *_ in groups:
            prim = stage.GetPrimAtPath(path)
            self.assertFalse(prim.IsInstanceProxy() or prim.IsInstance(), path)
        self.assertEqual(expand_instances(stage, [path for path, *_ in groups]), 0)  # nothing left to do

    def test_instances_inside_a_group_are_expanded_too(self):
        from simulation.player_camera_fade import expand_instances
        stage, _ = forest()
        self.assertEqual(expand_instances(stage, ["/World/Cluster"]), 3)
        self.assertFalse(stage.GetPrimAtPath("/World/Cluster/TreeB/Trunk").IsInstanceProxy())

    def test_static_mode_marks_whole_instances_that_hold_only_fade_art(self):
        from simulation.player_camera_fade import FadeArt, PHYSICAL
        stage, groups = forest()
        art = self.art(stage, groups, "static")
        self.assertEqual(sorted(art.paths), ["/World/Cluster", "/World/Stump"])
        self.assertTrue(stage.GetPrimAtPath("/World/Cluster").IsInstance())  # nothing was expanded
        self.assertEqual({a.Get() for a in art.partitions}, {PHYSICAL})
        self.assertIsInstance(art, FadeArt)

    def test_static_mode_splits_an_instance_that_also_holds_other_art(self):
        stage, groups = forest()
        UsdGeom.Mesh.Define(stage, "/_Tree/Bark")  # not fade-enabled: must stay in the cut-away pass
        art = self.art(stage, groups, "static")
        self.assertEqual(sorted(art.paths), sorted(path for path, *_ in groups))
        self.assertFalse(stage.GetPrimAtPath("/World/Cluster/TreeA/Bark").HasAttribute("primvars:omni:scenePartition"))

    def art(self, stage, groups, mode):
        import json
        import tempfile
        from simulation.player_camera_fade import FadeArt
        with tempfile.TemporaryDirectory() as tmp:
            index = Path(tmp) / "camera-fade.json"
            index.write_text(json.dumps({"groups": groups}))
            return FadeArt(stage, index, mode)

    def test_batches_change_nothing_while_the_near_art_is_already_out(self):
        import numpy as np
        from simulation.player_camera_fade import Batches
        squared = np.array([1.0, 4.0, 400.0]) ** 2
        self.assertEqual(Batches().plan(squared, 5.0, {0, 1}), (set(), set()))

    def test_a_batch_takes_all_newly_near_art_then_the_margin_nearest_first_and_returns_far_art(self):
        import numpy as np
        from simulation.player_camera_fade import Batches
        batches = Batches()
        batches.size = 6
        # reach 5 m, margin 12 m: near < 5, margin ring 5-17, far beyond 29
        distances = np.array([1.0, 2.0, 6.0, 8.0, 10.0, 30.0, 40.0, 50.0])
        enter, leave = batches.plan(distances ** 2, 5.0, hidden={5, 6, 7})
        self.assertEqual(enter, {0, 1, 2, 3})      # both near groups, then the two nearest in the margin
        self.assertEqual(leave, {7, 6})            # half the optional budget: the farthest first
        self.assertTrue(batches.pending)

    def test_newly_near_art_always_leaves_the_pass_even_past_the_batch_size(self):
        import numpy as np
        from simulation.player_camera_fade import Batches
        batches = Batches()
        batches.size = 2
        enter, _ = batches.plan(np.arange(5, dtype=float) ** 2, 10.0, set())
        self.assertEqual(enter, {0, 1, 2, 3, 4})

    def test_batches_grow_after_a_short_stall_and_halve_after_a_long_one(self):
        import numpy as np
        from simulation.player_camera_fade import Batches
        batches = Batches()
        batches.stalled(0.1)                      # no change was pending: no effect
        self.assertEqual(batches.size, Batches.START)
        batches.plan(np.array([1.0]), 5.0, set())
        batches.stalled(0.8)
        self.assertEqual(batches.size, int(Batches.START * Batches.GROWTH))
        batches.plan(np.array([1.0, 2.0]) ** 2, 5.0, {0})
        batches.stalled(1.3)
        self.assertEqual(batches.size, int(Batches.START * Batches.GROWTH) // 2)

    def test_nested_groups_fold_into_the_outer_one(self):
        import numpy as np
        from simulation.player_camera_fade import merge_nested
        merged = merge_nested({"/A": (np.zeros(3), np.ones(3)), "/A/B": (-np.ones(3), np.zeros(3)),
                               "/AB": (np.zeros(3), np.ones(3))})
        self.assertEqual(sorted(merged), ["/A", "/AB"])
        self.assertEqual(merged["/A"][0].tolist(), [-1, -1, -1])

    def test_moving_art_in_and_out_of_the_cutaway_is_not_structural(self):
        from simulation.player_camera_fade import PlayerCameraFade
        stage, groups = forest()
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            index = Path(tmp) / "camera-fade.json"
            index.write_text(json.dumps({"groups": groups}))
            camera = UsdGeom.Camera.Define(stage, "/World/Player")
            fade = PlayerCameraFade(stage, camera, index)
        self.assertEqual(sorted(fade.art.paths), sorted(path for path, *_ in groups))
        resynced = []
        listener = Tf.Notice.Register(Usd.Notice.ObjectsChanged, lambda n, s: resynced.extend(n.GetResyncedPaths()), stage)
        for value in ("dogwalkPhysical", ""):
            for attr in fade.partitions:
                attr.Set(value)
        listener.Revoke()
        self.assertEqual(resynced, [])
        self.assertEqual({a.Get() for a in fade.partitions}, {""})


if __name__ == "__main__":
    unittest.main()
