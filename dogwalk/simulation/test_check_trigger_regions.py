"""Unit tests for check_trigger_regions. Run from dogwalk-robotics: python -m unittest simulation/test_check_trigger_regions.py"""
import copy
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.check_trigger_regions import check, expected  # noqa: E402

BOX = {"owner_type": "Area3D", "path": "/root/Game/World/Bush/BushArea/CollisionShape3D", "shape": "BoxShape3D",
       "disabled": False, "size": [2.0, 1.0, 4.0], "m": [0, 0, 1, 5.0, 0, 1, 0, 1.0, -1, 0, 0, -3.0]}   # turned 90 degrees
TRIANGLES = {"owner_type": "Area3D", "path": "/root/Game/World/Creek/Water/CollisionShape3D",
             "shape": "ConcavePolygonShape3D", "disabled": False, "m": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0],
             "points": [[0, 0, 0], [1, 0, 0], [0, 0, 1], [0, 0, 0], [0, 0, 0], [0, 0, 0]]}        # one real, one degenerate


def author(rows, skip=()):
    """A regions stage authored the way game_regions.py does it."""
    from pxr import Gf, Usd, UsdGeom, UsdPhysics
    stage = Usd.Stage.CreateInMemory()
    for n, row in enumerate(rows):
        if row["path"] in skip:
            continue
        anchor = UsdGeom.Xform.Define(stage, f"/World/GameRegions/kind/Region_{n}").GetPrim()
        anchor.SetCustomDataByKey("releaseRegionPath", row["path"])
        for name, points in expected(row).items():
            centre = (points.min(0) + points.max(0)) / 2
            mesh = UsdGeom.Mesh.Define(stage, f"{anchor.GetPath()}/{name}")
            mesh.AddTranslateOp().Set(Gf.Vec3d(*centre))
            mesh.CreatePointsAttr([Gf.Vec3f(*p) for p in points - centre])
            UsdPhysics.CollisionAPI.Apply(mesh.GetPrim()).CreateCollisionEnabledAttr(not row["disabled"])
    return stage


class CheckTest(unittest.TestCase):
    def test_a_faithful_stage_matches_and_degenerate_triangles_are_not_expected(self):
        self.assertEqual(list(expected(TRIANGLES)), ["Face_0"])
        # Godot's front for (0,0,0), (1,0,0), (0,0,1) is (v0-v2) x (v0-v1) = +Y, the stage's +Z: the slab lies above.
        np.testing.assert_allclose(expected(TRIANGLES)["Face_0"][3:, 2] - expected(TRIANGLES)["Face_0"][:3, 2], 0.03)
        result = check([BOX, TRIANGLES], author([BOX, TRIANGLES]))
        self.assertEqual((result["checked"], result.get("match")), (2, 2))
        self.assertLess(result["largest_error_m"], 1e-5)

    def test_wrong_size_wrong_switch_and_missing_triggers_are_each_caught(self):
        stage = author([BOX, TRIANGLES])
        bigger = copy.deepcopy(BOX)
        bigger["size"] = [2.0, 1.0, 4.01]                                 # 1 cm longer in the release
        off = copy.deepcopy(TRIANGLES)
        off["disabled"] = True                                            # disabled in the release, enabled here
        result = check([bigger, off], stage)
        self.assertEqual((result.get("geometry off"), result.get("enabled differs"), result.get("match", 0)), (1, 1, 0))
        missing = check([BOX, TRIANGLES], author([BOX, TRIANGLES], skip={TRIANGLES["path"]}))
        self.assertEqual((missing.get("missing"), missing["problems"][0]["problem"]), (1, "no trigger"))

    def test_areas_on_moving_objects_are_left_to_the_contact_grid(self):
        pickup = {**BOX, "path": "/root/Game/World/Items/PR-ball/Area/CollisionShape3D"}
        result = check([pickup], author([]))
        self.assertEqual((result["checked"], result["moving, left to the contact grid"]), (0, 1))


if __name__ == "__main__":
    unittest.main()
