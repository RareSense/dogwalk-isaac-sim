"""Unit tests for trigger_areas. Run from dogwalk-robotics: python -m unittest simulation/test_trigger_areas.py"""
import math
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.trigger_areas import CylinderShape, FaceShape, TriggerAreas, convex_shape, polygon_distance  # noqa: E402

BOX_FACES = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [1, 5, 7, 3], [0, 2, 6, 4]]


def box(size=1.0, at=(0.0, 0.0, 0.0)):
    h = size / 2.0
    return np.array([[x, y, z] for x in (-h, h) for y in (-h, h) for z in (-h, h)]) + np.array(at)


class GeometryTest(unittest.TestCase):
    def test_distance_to_a_square_inside_beside_and_past_a_corner(self):
        square = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [1.0, 1.0, 0.0], [0.0, 1.0, 0.0]])
        points = np.array([[0.5, 0.5, 2.0], [1.5, 0.5, 0.0], [2.0, 2.0, 0.0], [0.5, 0.5, -0.25]])
        np.testing.assert_allclose(polygon_distance(points, square, np.array([0.0, 0.0, 1.0])),
                                   [2.0, 0.5, math.sqrt(2.0), 0.25])

    def test_a_box_is_zero_inside_and_exact_at_faces_edges_and_corners(self):
        shape = convex_shape("/root/Box", box(2.0), BOX_FACES)
        points = np.array([[0.2, -0.3, 0.9], [3.0, 0.0, 0.0], [2.0, 2.0, 0.0], [2.0, 2.0, 2.0]])
        np.testing.assert_allclose(shape.distance(points), [0.0, 2.0, math.sqrt(2.0), math.sqrt(3.0)])

    def test_faces_that_do_not_bound_a_convex_solid_are_refused(self):
        dented = box(2.0)
        dented[7] = [0.2, 0.2, 0.2]          # one corner pushed inside: the faces through it bend inward
        self.assertIsNone(convex_shape("/root/Dent", dented, BOX_FACES))


class GodotRulesTest(unittest.TestCase):
    def test_a_concave_face_is_touched_from_its_front_only(self):
        face = FaceShape("/root/Snow", np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0]]), np.array([0.0, 0, 1]))
        d = face.distance(np.array([[0.2, 0.2, 0.1], [0.2, 0.2, -0.1]]))
        self.assertAlmostEqual(d[0], 0.1)
        self.assertEqual(d[1], np.inf)            # behind the face: Godot ignores it, as inside a snow mound

    def test_a_cylinder_is_exact_where_the_32_gon_falls_short(self):
        cylinder = CylinderShape("/root/Light", np.array([0.0, 0, 0]), np.array([0.0, 0, 2]), 3.0)
        np.testing.assert_allclose(cylinder.distance(np.array([[3.1, 0, 1], [0, 0, 3], [1, 1, 1]])), [0.1, 1.0, 0.0])
        rim = np.array([[2.99 * np.cos(np.pi / 32), 2.99 * np.sin(np.pi / 32), 1]])
        self.assertAlmostEqual(float(cylinder.distance(rim)[0]), 0.0)      # inside the circle, outside the 32-gon


class StageTest(unittest.TestCase):
    def setUp(self):
        from pxr import Gf, Usd, UsdGeom, UsdPhysics
        stage = Usd.Stage.CreateInMemory()
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)

        def trigger(prim, enabled=True):
            UsdPhysics.CollisionAPI.Apply(prim).CreateCollisionEnabledAttr(enabled)
            prim.AddAppliedSchema("PhysxTriggerAPI")

        def anchor(path, shape_path):
            xform = UsdGeom.Xform.Define(stage, path)
            xform.GetPrim().SetCustomDataByKey("releaseRegionPath", shape_path)
            return path

        def mesh(path, points, rotate_z=0.0):
            m = UsdGeom.Mesh.Define(stage, path)
            m.CreatePointsAttr([Gf.Vec3f(*p) for p in points])
            m.CreateFaceVertexCountsAttr([4] * 6)
            m.CreateFaceVertexIndicesAttr([v for f in BOX_FACES for v in f])
            if rotate_z:
                m.AddRotateZOp().Set(rotate_z)
            trigger(m.GetPrim())
            return m

        bush = anchor("/World/GameRegions/bush_zone/Region_0", "/root/Game/World/LI-bush-IMPORT/BushArea/CollisionShape3D")
        mesh(bush + "/Shape", box(2.0, at=(10.0, 0.0, 0.5)))
        light = anchor("/World/GameRegions/light_zone/Region_1", "/root/Game/World/Light/Zone/CollisionShape3D")
        sphere = UsdGeom.Sphere.Define(stage, light + "/Shape")
        sphere.CreateRadiusAttr(1.0)
        sphere.AddTranslateOp().Set(Gf.Vec3d(20.0, 0.0, 0.0))
        trigger(sphere.GetPrim())
        turned = anchor("/World/GameRegions/ice_zone/Region_2", "/root/Game/World/Ice/Detect/CollisionShape3D")
        mesh(turned + "/Shape", box(2.0), rotate_z=45.0)                  # a diamond around the origin
        water = UsdGeom.Cube.Define(stage, "/World/Environment/creek/WaterVolumes/v0")
        trigger(water.GetPrim())                                          # no release area behind it
        hidden = anchor("/World/GameRegions/game_proximity/Region_3", "/root/Game/World/Off/Area/CollisionShape3D")
        mesh(hidden + "/Shape", box(2.0, at=(30.0, 0.0, 0.0)))
        UsdPhysics.CollisionAPI(stage.GetPrimAtPath(hidden + "/Shape")).GetCollisionEnabledAttr().Set(False)
        held = anchor("/World/GameCharacters/Child/GameRegions/Region_4", "/root/Game/World/Player/Interest/CollisionShape3D")
        mesh(held + "/Shape", box(2.0, at=(40.0, 0.0, 0.0)))
        self.areas = TriggerAreas.from_stage(stage, ignored=("/World/GameCharacters",))

    def test_triggers_are_reported_as_the_release_area_they_reproduce(self):
        hits = self.areas.query(np.array([
            [11.5, 0.0, 0.5, 0.6],        # 0.5 m beside the bush box: touches
            [12.0, 0.0, 0.5, 0.6],        # 1.0 m away: no
            [21.5, 0.0, 0.0, 0.6],        # 0.5 m from the light sphere: touches
            [1.2, 1.2, 0.0, 0.3],         # inside the unturned square's corner, but outside the diamond
            [0.0, 1.6, 0.0, 0.3],         # 0.19 m past the diamond's tip (at 1.414 m): touches
            [30.0, 0.0, 0.0, 0.6],        # inside a disabled trigger
            [40.0, 0.0, 0.0, 0.6],        # inside a character's area: ignored, as the solids are
            [0.0, 0.0, 0.0, 0.5],         # inside the diamond (the water cube there has no release area)
        ]))
        self.assertEqual(hits, [{"/root/Game/World/LI-bush-IMPORT/BushArea"}, set(),
                                {"/root/Game/World/Light/Zone"}, set(), {"/root/Game/World/Ice/Detect"},
                                set(), set(), {"/root/Game/World/Ice/Detect"}])

    def test_what_is_left_out_is_counted(self):
        counts = self.areas.counts
        self.assertEqual((counts["shapes"], counts["areas"]), (3, 3))
        self.assertEqual((counts["unanchored"], counts["disabled"], counts["ignored"]), (1, 1, 1))


if __name__ == "__main__":
    unittest.main()
