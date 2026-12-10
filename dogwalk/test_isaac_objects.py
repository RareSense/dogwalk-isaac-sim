"""Tests for isaac_objects' vertex colours on mirrored surfaces (needs pxr)."""
import unittest

import numpy as np

try:
    from pxr import Sdf, Usd, UsdGeom, Vt
except ImportError:  # system Python without USD
    Usd = None

if Usd is not None:
    from isaac_objects import VERTEX_COLOUR_PRIMVAR, copy_vertex_colours, prepare_mesh, vertex_match


def quad(seam=False):
    """Two triangles; with `seam`, a fifth vertex shares vertex 1's position with another texture coordinate."""
    points = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    uv = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float)
    faces = [0, 1, 2, 0, 2, 3]
    if seam:
        points = np.vstack([points, points[1]])
        uv = np.vstack([uv, [0.5, 0.25]])
        faces += [4, 2, 3]
    return points, uv, faces


@unittest.skipIf(Usd is None, "needs pxr")
class VertexMatchTest(unittest.TestCase):
    def test_finds_reordered_vertices(self):
        points, uv, _ = quad(seam=True)
        order = np.array([3, 4, 0, 2, 1])
        self.assertEqual(vertex_match(points, uv, points[order], uv[order]).tolist(), order.tolist())

    def test_texture_coordinate_tells_seam_vertices_apart(self):
        points, uv, _ = quad(seam=True)
        self.assertEqual(vertex_match(points, uv, points[[4, 1]], uv[[4, 1]]).tolist(), [4, 1])

    def test_normal_tells_apart_vertices_that_share_position_and_texture_coordinate(self):
        points, uv, _ = quad()
        points, uv = np.vstack([points, points[2]]), np.vstack([uv, uv[2]])
        normals = np.array([[0, 0, 1]] * 4 + [[0, 1, 0]], float)
        self.assertEqual(vertex_match(points, uv, points[[4, 2]], uv[[4, 2]], normals, normals[[4, 2]]).tolist(), [4, 2])

    def test_no_match_gives_none(self):
        points, uv, _ = quad()
        self.assertIsNone(vertex_match(points, uv, points + [0, 0, 0.01], uv))


@unittest.skipIf(Usd is None, "needs pxr")
class CopyVertexColoursTest(unittest.TestCase):
    def setUp(self):
        self.stage = Usd.Stage.CreateInMemory()
        points, uv, faces = quad(seam=True)
        self.colours = np.arange(len(points) * 4, dtype=np.float32).reshape(-1, 4) / 20
        self.source = UsdGeom.Mesh.Define(self.stage, "/Scene/Mesh_0")
        self.source.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(points.astype(np.float32)))
        st = np.c_[uv[:, 0], 1 - uv[:, 1]].astype(np.float32)   # the scene's texture coordinates, V flipped as USD's
        api = UsdGeom.PrimvarsAPI(self.source)
        api.CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex).Set(Vt.Vec2fArray.FromNumpy(st))
        api.CreatePrimvar(VERTEX_COLOUR_PRIMVAR, Sdf.ValueTypeNames.Float4Array,
                          UsdGeom.Tokens.vertex).Set(Vt.Vec4fArray.FromNumpy(self.colours))
        # The game's arrays: the same surface with its vertices in another order (prepare_mesh flips V itself).
        self.order = np.array([2, 4, 0, 3, 1])
        inverse = np.argsort(self.order)
        self.data = {"points": points[self.order].tolist(), "normals": [[0, 0, 1]] * len(points),
                     "uv": uv[self.order].tolist(), "faces": inverse[faces].tolist()}

    def test_mirrored_surface_takes_each_vertex_colour(self):
        mesh, points, _, _ = prepare_mesh(self.stage, "/Mirror/Surface_0", self.data, None)
        self.assertTrue(copy_vertex_colours(self.source.GetPrim(), mesh, points))
        copied = np.asarray(UsdGeom.PrimvarsAPI(mesh).GetPrimvar(VERTEX_COLOUR_PRIMVAR).Get())
        np.testing.assert_allclose(copied, self.colours[self.order])

    def test_source_without_colours_writes_nothing(self):
        UsdGeom.PrimvarsAPI(self.source).RemovePrimvar(VERTEX_COLOUR_PRIMVAR)
        mesh, points, _, _ = prepare_mesh(self.stage, "/Mirror/Surface_0", self.data, None)
        self.assertFalse(copy_vertex_colours(self.source.GetPrim(), mesh, points))
        self.assertFalse(UsdGeom.PrimvarsAPI(mesh).HasPrimvar(VERTEX_COLOUR_PRIMVAR))


if __name__ == "__main__":
    unittest.main()


class FollowDeltaTest(unittest.TestCase):
    """Parts the release carries on its gate leaf ride on the simulated leaf (the floating lock lever, 12-10)."""

    @staticmethod
    def leaf(angle_deg, at=(1.0, 2.0, 0.0), stretch=(2.0, 1.0, 1.0)):
        c, s = np.cos(np.radians(angle_deg)), np.sin(np.radians(angle_deg))
        m = np.eye(4)
        m[:3, :3] = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]) @ np.diag(stretch)
        m[:3, 3] = at
        return m

    @staticmethod
    def quat_z(angle_deg):
        h = np.radians(angle_deg) / 2
        return (0.0, 0.0, np.sin(h), np.cos(h))                     # x, y, z, w as PhysX reports it

    def test_identity_when_the_simulated_leaf_is_where_the_release_put_it(self):
        from isaac_objects import follow_delta, rigid_matrix
        release = self.leaf(30.0)
        np.testing.assert_allclose(rigid_matrix(release)[:3, :3] @ np.diag([2.0, 1.0, 1.0]), release[:3, :3], atol=1e-9)
        delta = follow_delta(release, (1.0, 2.0, 0.0), self.quat_z(30.0))
        np.testing.assert_allclose(delta, np.eye(4), atol=1e-9)

    def test_a_part_on_the_leaf_follows_the_simulated_swing(self):
        from isaac_objects import follow_delta
        release = self.leaf(-90.0)                              # the release swung its leaf open
        delta = follow_delta(release, (1.0, 2.0, 0.0), self.quat_z(0.0))   # the robot held the real leaf shut
        lock_on_release = release @ np.array([0.5, 0.0, 0.3, 1.0])         # a point 1 m out on the leaf (stretch 2)
        np.testing.assert_allclose((delta @ lock_on_release)[:3], [2.0, 2.0, 0.3], atol=1e-9)
