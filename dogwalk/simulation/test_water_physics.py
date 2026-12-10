"""Unit tests for water_physics. Run from dogwalk-robotics: python -m unittest simulation/test_water_physics.py"""
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.water_physics import (CREEK, DEPTH_M, G, RHO, SUPPORT, FlowClock, WaterSurface, buoyancy_and_drag,  # noqa: E402
                                      creek_floor, cut_support, quaternion_matrix, sample_box, submerged_share,
                                      world_triangles)


def pool(level=1.0):
    """Two triangles of water 10 m x 10 m at `level`, texture V running along +x (one unit per 10 m)."""
    tris = np.array([[[0, 0, level], [10, 0, level], [10, 10, level]], [[0, 0, level], [10, 10, level], [0, 10, level]]], float)
    uv = np.array([[[0, 0], [0, 1], [1, 1]], [[0, 0], [1, 1], [1, 0]]], float)                 # v = x / 10, u = y / 10
    return WaterSurface(tris, uv)


class WaterTest(unittest.TestCase):
    def test_a_fully_submerged_cube_is_pushed_up_by_the_water_it_displaces(self):
        points, shares = sample_box(np.array([0.1, 0.1, 0.1]))
        volumes = shares * 0.2 ** 3
        force, at = buoyancy_and_drag(pool(), points + [5, 5, 0.8], volumes, 0.2 / 3, np.zeros(3))
        np.testing.assert_allclose(force, [0, 0, RHO * G * 0.008], rtol=1e-9)           # 78.5 N for 8 litres
        np.testing.assert_allclose(at, [5, 5, 0.8])

    def test_half_in_the_water_half_the_lift_and_nothing_on_dry_land(self):
        z = np.array([[5, 5, 1.0]])
        self.assertAlmostEqual(float(submerged_share(np.array([1.0]), z, 0.2)[0]), 0.5)   # slice centred on the surface
        self.assertAlmostEqual(float(submerged_share(np.array([1.0]), z - [0, 0, DEPTH_M + 0.2], 0.2)[0]), 0.0)  # under the bed
        force, at = buoyancy_and_drag(pool(), np.array([[20.0, 5, 0.8]]), np.array([0.01]), 0.1, np.zeros(3))
        self.assertIsNone(at)
        np.testing.assert_allclose(force, 0.0)

    def test_the_current_is_the_speed_the_release_paints_and_drags_a_still_body_along(self):
        surface = pool()
        surface.set_flow(0.05)                                     # the texture moves 0.05 V a second: 0.5 m/s along x
        _, _, flow = surface.at(np.array([[5.0, 2.0, 1.0]]))
        np.testing.assert_allclose(flow[0], [0.5, 0, 0], atol=1e-12)
        points, shares = sample_box(np.array([0.1, 0.1, 0.1]))
        force, _ = buoyancy_and_drag(surface, points + [5, 5, 0.8], shares * 0.008, 0.2 / 3, np.zeros(3))
        self.assertGreater(force[0], 0.0)                         # pushed downstream
        moving, _ = buoyancy_and_drag(surface, points + [5, 5, 0.8], shares * 0.008, 0.2 / 3, np.array([0.5, 0, 0]))
        self.assertAlmostEqual(moving[0], 0.0, places=9)          # moving with the water: no drag

    def test_the_surface_under_scattered_points_matches_testing_every_triangle(self):
        # A sloping 6 x 6 m sheet of 72 triangles: the fast lookup must find the same water and height.
        rng = np.random.default_rng(3)
        grid = np.array([[x, y, 0.1 * x - 0.05 * y] for y in range(7) for x in range(7)], float)
        tris, uv = [], []
        for y in range(6):
            for x in range(6):
                a, b, c, d = y * 7 + x, y * 7 + x + 1, (y + 1) * 7 + x + 1, (y + 1) * 7 + x
                tris += [grid[[a, b, c]], grid[[a, c, d]]]
                uv += [grid[[a, b, c], :2] / 6, grid[[a, c, d], :2] / 6]
        surface = WaterSurface(np.array(tris), np.array(uv))
        points = np.column_stack([rng.uniform(-1, 7, 500), rng.uniform(-1, 7, 500), np.zeros(500)])
        index, height, _ = surface.at(points)
        inside = (points[:, :2] >= 0).all(1) & (points[:, :2] <= 6).all(1)
        np.testing.assert_array_equal(index >= 0, inside)
        np.testing.assert_allclose(height[inside], 0.1 * points[inside, 0] - 0.05 * points[inside, 1], atol=1e-12)

    def test_rotations_turn_the_body_frame_into_the_world(self):
        half_turn = quaternion_matrix(0, 0, np.sin(np.pi / 4), np.cos(np.pi / 4))         # 90 degrees about z
        np.testing.assert_allclose(half_turn @ [1, 0, 0], [0, 1, 0], atol=1e-12)


class FlowClockTest(unittest.TestCase):
    def test_a_texture_stepping_every_7_ticks_seen_every_3_gives_its_mean_speed(self):
        clock, speeds = FlowClock(), []
        for tick in range(0, 600, 3):
            v = (-0.01 * ((tick - 6) // 7 + 1) if tick >= 6 else 0.0) % 1.0     # steps of -0.01, wrapping at 1
            speed = clock.add(tick, v)
            if speed is not None:
                speeds.append(speed)
        expected = -0.01 / (7 / 60)
        self.assertTrue(speeds)
        np.testing.assert_allclose(speeds[-50:], expected, rtol=0.08)        # steady, never 0 or a whole step

class BedTest(unittest.TestCase):
    def test_the_visible_bed_sets_the_depth(self):
        level = pool()
        deep = WaterSurface(level.triangles, level.uv, bed=level.triangles - [0, 0, 1.0])     # a bed 1 m under
        point = np.array([[5.0, 5.0, 0.4]])                                                   # 0.6 m under the surface
        for surface, wet in ((level, 0.0), (deep, 1.0)):                                     # DEPTH_M alone: under the bed
            _, height, _ = surface.at(point)
            share = submerged_share(height, point, 0.1, surface.floor(point, height))
            self.assertAlmostEqual(float(share[0]), wet)


class CreekFloorTest(unittest.TestCase):
    """The release walks on a flat support surface over the creek; Isaac bodies get the bed instead."""

    def setUp(self):
        from pxr import Gf, Usd, UsdGeom, UsdPhysics, UsdShade
        self.stage = stage = Usd.Stage.CreateInMemory()
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)

        def mesh(path, corners, z):
            m = UsdGeom.Mesh.Define(stage, path)
            (x0, y0), (x1, y1) = corners
            m.CreatePointsAttr([Gf.Vec3f(x0, y0, z), Gf.Vec3f(x1, y0, z), Gf.Vec3f(x1, y1, z), Gf.Vec3f(x0, y1, z)])
            m.CreateFaceVertexCountsAttr([4])
            m.CreateFaceVertexIndicesAttr([0, 1, 2, 3])
            return m.GetPrim()

        def material(path):
            m = UsdShade.Material.Define(stage, path)
            UsdPhysics.MaterialAPI.Apply(m.GetPrim())
            return m
        snow = material("/World/SimMaterials/snow")
        for name in ("stone", "snow"):
            material(f"{CREEK}/SimMaterials/{name}")
        support = mesh(SUPPORT, ((0, 0), (10, 10)), 0.0)
        UsdPhysics.CollisionAPI.Apply(support)
        UsdShade.MaterialBindingAPI.Apply(support).Bind(snow, materialPurpose="physics")
        support.SetCustomDataByKey("dogwalkPhysics", {"class": "snow", "role": "support_surface"})
        self.bed = mesh(f"{CREEK}/GEO_creek_test_bed_1/Mesh_0", ((3, -1), (7, 11)), -0.8)
        self.bank = mesh(f"{CREEK}/GEO_creek_test_snow_edge_2/Mesh_0", ((2, -1), (3, 11)), 0.1)

    def test_the_bed_and_banks_collide_and_the_support_surface_opens_over_the_bed(self):
        from pxr import Usd, UsdGeom, UsdPhysics
        result = creek_floor(self.stage)
        self.assertEqual((result["beds"], result["banks"], result["opened_m2"]), (1, 1, 48.0))
        for prim in (self.bed, self.bank):
            self.assertTrue(prim.HasAPI(UsdPhysics.CollisionAPI))
            self.assertEqual(prim.GetAttribute("physics:approximation").Get(), "none")
        self.assertFalse(UsdPhysics.CollisionAPI(self.stage.GetPrimAtPath(SUPPORT)).GetCollisionEnabledAttr().Get())
        cut = self.stage.GetPrimAtPath(SUPPORT + "Cut")
        triangles = world_triangles(cut, UsdGeom.XformCache(Usd.TimeCode.Default()))
        area = 0.5 * np.linalg.norm(np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]), axis=1)
        self.assertAlmostEqual(float(area.sum()), 60.0, places=6)                   # 100 m2 less the 4 m x 10 m creek
        ground = WaterSurface(triangles, np.zeros(triangles.shape[:2] + (2,)))
        index, height, _ = ground.at(np.array([[1.0, 5.0, 0.0], [5.0, 5.0, 0.0], [8.0, 2.0, 0.0]]))
        self.assertEqual(index[1], -1)                                               # open over the bed
        np.testing.assert_allclose(height[[0, 2]], 0.0)
        self.assertTrue((np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])[:, 2] > 0).all())
        self.assertEqual(cut.GetCustomDataByKey("dogwalkPhysics")["role"], "support_surface")


    def test_a_baked_cut_rebuilds_the_same_floor_without_shapely(self):
        from pxr import Usd, UsdGeom
        cut, opened = cut_support(self.stage)
        self.assertAlmostEqual(opened, 48.0)
        result = creek_floor(self.stage, cut=cut)
        self.assertTrue(result["baked"])
        built = world_triangles(self.stage.GetPrimAtPath(SUPPORT + "Cut"), UsdGeom.XformCache(Usd.TimeCode.Default()))
        np.testing.assert_allclose(built, cut, atol=1e-6)

if __name__ == "__main__":
    unittest.main()
