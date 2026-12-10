"""Tests for robot_vegetation. Run from dogwalk-robotics: python -m unittest simulation/test_robot_vegetation.py"""
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.robot_vegetation import ROOT, add_bush_outlines, footprint, hull_2d, inside, prism  # noqa: E402


def art(stage, path, centre, size):
    """A bush's art: a cube of `size` (x, y, z) at `centre`."""
    from pxr import Gf, UsdGeom
    UsdGeom.Xform.Define(stage, path)
    cube = UsdGeom.Cube.Define(stage, path + "/Leaves")
    cube.CreateSizeAttr(1.0)
    cube.AddTranslateOp().Set(Gf.Vec3d(*centre))
    cube.AddScaleOp().Set(Gf.Vec3f(*size))


def card(stage, path, corners):
    """A leaf card: a quad mesh through four world points."""
    from pxr import UsdGeom, Vt
    mesh = UsdGeom.Mesh.Define(stage, path)
    mesh.CreatePointsAttr(Vt.Vec3fArray(corners))
    mesh.CreateFaceVertexCountsAttr(Vt.IntArray([4]))
    mesh.CreateFaceVertexIndicesAttr(Vt.IntArray([0, 1, 2, 3]))


class HullTest(unittest.TestCase):
    def test_the_corners_counter_clockwise(self):
        points = [(0, 0), (2, 0), (2, 2), (0, 2), (1, 1), (1, 0), (0.5, 1.5)]   # inside and on-edge points go
        hull = hull_2d(points)
        self.assertEqual([tuple(p) for p in hull], [(0, 0), (2, 0), (2, 2), (0, 2)])
        x, y = hull[:, 0], hull[:, 1]
        self.assertGreater(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y), 0)    # positive area: counter-clockwise

    def test_footprint_and_prism(self):
        hull = hull_2d([(0, 0), (2, 0), (2, 2), (0, 2)])
        centre, reach = footprint(hull)
        self.assertEqual(centre, (1.0, 1.0))
        self.assertAlmostEqual(reach, 2 ** 0.5)
        points, counts, indices = prism(hull, -0.1, 1.0)
        self.assertEqual((len(points), counts, len(indices)), (8, [4, 4, 4, 4, 4, 4], 24))
        self.assertEqual(indices[:8], [3, 2, 1, 0, 4, 5, 6, 7])                       # bottom down, top up


class OutlineTest(unittest.TestCase):
    def test_every_bush_gets_one_static_footprint_and_nothing_else_does(self):
        from pxr import Usd, UsdGeom, UsdPhysics
        stage = Usd.Stage.CreateInMemory()
        art(stage, "/World/Environment/LI_bush_small_001", (-7.2, -3.05, 0.5), (1.6, 1.4, 1.0))
        art(stage, "/World/Environment/LI_bush_small_001/LI_bush_inner", (-7.2, -3.05, 0.5), (0.5, 0.5, 0.5))   # part of it
        UsdGeom.Xform.Define(stage, "/World/Environment/LI_bush_big_002")
        card(stage, "/World/Environment/LI_bush_big_002/Card", [(2, 3, 0), (4.5, 3, 0), (4.5, 5, 1.8), (2, 5, 1.8)])
        art(stage, "/World/Environment/LI_grass_009", (1.0, 1.0, 0.2), (1.0, 1.0, 0.4))                      # grass too
        art(stage, "/World/Environment/LI_reed_014_007", (-2.0, 1.0, 0.3), (0.7, 0.5, 0.6))                  # and reeds
        art(stage, "/World/Environment/LI_rock_003", (8.0, 1.0, 0.2), (1.0, 1.0, 0.4))                       # not a plant
        art(stage, "/World/Environment/LI_bush_twig", (5.0, 5.0, 0.1), (0.1, 0.1, 0.2))                       # too small
        added = add_bush_outlines(stage)
        self.assertEqual([a["art"] for a in added], ["/World/Environment/LI_bush_small_001", "/World/Environment/LI_bush_big_002",
                                                     "/World/Environment/LI_grass_009", "/World/Environment/LI_reed_014_007"])
        first = UsdGeom.Mesh(stage.GetPrimAtPath(ROOT + "/Footprint_0000"))
        xs = sorted({round(p[0], 3) for p in first.GetPointsAttr().Get()})
        ys = sorted({round(p[1], 3) for p in first.GetPointsAttr().Get()})
        self.assertEqual((xs, ys), ([-8.0, -6.4], [-3.75, -2.35]))                 # the art's whole footprint
        np.testing.assert_allclose(added[1]["centre"], [3.25, 4.0])
        self.assertAlmostEqual(added[1]["height_m"], 1.8)
        self.assertEqual(first.GetPurposeAttr().Get(), UsdGeom.Tokens.guide)        # never rendered
        self.assertTrue(first.GetPrim().HasAPI(UsdPhysics.CollisionAPI))
        self.assertEqual(UsdPhysics.MeshCollisionAPI(first.GetPrim()).GetApproximationAttr().Get(),
                         UsdPhysics.Tokens.convexHull)
        self.assertFalse(first.GetPrim().HasAPI(UsdPhysics.RigidBodyAPI))           # static
        self.assertFalse(stage.GetPrimAtPath(ROOT + "/FootprintGroup"))               # no robot given: no groups

    def test_loose_props_in_a_footprint_are_spared_and_the_robot_is_not(self):
        from pxr import Gf, Usd, UsdGeom, UsdPhysics
        stage = Usd.Stage.CreateInMemory()
        art(stage, "/World/Environment/LI_bush_small_001", (0.0, 0.0, 0.5), (1.6, 1.4, 1.0))
        for path, at, kinematic in (("/World/LooseProps/Log_inside", (0.2, 0.1, 0.3), False),
                                    ("/World/LooseProps/Log_beside", (1.2, 0.0, 0.3), False),      # within the margin
                                    ("/World/LooseProps/Log_far", (6.0, 0.0, 0.3), False),
                                    ("/World/Story/Item", (0.0, 0.0, 0.3), True),                 # kinematic: no contact
                                    ("/World/Rover/base_link", (0.3, 0.0, 0.2), False)):          # the robot
            body = UsdGeom.Xform.Define(stage, path)
            body.AddTranslateOp().Set(Gf.Vec3d(*at))
            UsdPhysics.RigidBodyAPI.Apply(body.GetPrim()).CreateKinematicEnabledAttr(kinematic)
        added = add_bush_outlines(stage, robot_root="/World/Rover")
        self.assertEqual(added[0]["spared"], ["/World/LooseProps/Log_inside", "/World/LooseProps/Log_beside"])
        pairs = UsdPhysics.FilteredPairsAPI(stage.GetPrimAtPath(ROOT + "/Footprint_0000")).GetFilteredPairsRel().GetTargets()
        self.assertEqual([str(p) for p in pairs], added[0]["spared"])

    def test_inside_with_a_margin(self):
        square = hull_2d([(0, 0), (2, 0), (2, 2), (0, 2)])
        self.assertTrue(inside(square, (1, 1)))
        self.assertFalse(inside(square, (2.5, 1)))
        self.assertTrue(inside(square, (2.5, 1), margin=0.6))


if __name__ == "__main__":
    unittest.main()
