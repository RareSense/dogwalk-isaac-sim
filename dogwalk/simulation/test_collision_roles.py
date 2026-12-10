"""Collision roles: the index builder's rules and the load-time edit of asset layers.
Run from dogwalk-robotics: python -m unittest simulation/test_collision_roles.py"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from pxr import Sdf, Usd, UsdGeom, UsdPhysics

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.build_collision_roles import build, hull_faces  # noqa: E402
from simulation.collision_roles import LAYERS, _set_hull, apply  # noqa: E402

GLTF = "assets/lib/stone_walls/LI-wall.gltf"
AREA_GLTF = "assets/sets/world/SL-utility.gltf"


def write_source(source: Path):
    """A release source tree with a solid wall (visual mesh plus a convex COL node) and a boundary mesh."""
    for gltf, nodes, scene_type in ((GLTF, [{"name": "GEO-wall", "mesh": 0},
                                            {"name": "COL-wall", "mesh": 1, "extras": {"collision_info": {"type": "MESH", "concave": False}}}], None),
                                    (AREA_GLTF, [{"name": "COL-level_boundary", "mesh": 0,
                                                  "extras": {"collision_info": {"type": "MESH", "concave": True}}}], "Area3D")):
        path = source / gltf
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"nodes": nodes}))
        Path(str(path) + ".import").write_text('[params]\nnodes/root_type="StaticBody3D"\n')
        typed = f' type="{scene_type}"' if scene_type else ""
        script = '[ext_resource type="Script" path="res://source/obstacles/stone_wall.gd" id="2_s"]\n' if gltf == GLTF else ""
        path.with_suffix(".tscn").write_text(
            f'[ext_resource type="PackedScene" path="res://{gltf}" id="1_x"]\n{script}'
            f'[node name="Root" type="Node3D"]\n[node name="Root-IMPORT"{typed} parent="." instance=ExtResource("1_x")]\n')
    obstacle = source / "source/obstacles/stone_wall.gd"
    obstacle.parent.mkdir(parents=True, exist_ok=True)
    obstacle.write_text("func _ready():\n\tvar target_collision_layers : PackedInt32Array = [7]\n")


def mesh(stage, path, approximation, role, enabled=True):
    prim = UsdGeom.Mesh.Define(stage, path).GetPrim()
    UsdPhysics.CollisionAPI.Apply(prim).CreateCollisionEnabledAttr(enabled)
    UsdPhysics.MeshCollisionAPI.Apply(prim).CreateApproximationAttr(approximation)
    prim.SetCustomDataByKey("dogwalkPhysics", {"role": role})
    return prim


def write_scene(scene: Path):
    """The native build's asset layers for the two assets, as world_physics.author_asset leaves them."""
    (scene / "assets").mkdir(parents=True)
    wall = Usd.Stage.CreateNew(str(scene / "assets/LI-wall_abc.usdc"))
    root = UsdGeom.Xform.Define(wall, "/Asset").GetPrim()
    wall.SetDefaultPrim(root)
    root.SetCustomDataByKey("gameSource", GLTF)
    mesh(wall, "/Asset/GEO_wall_0/Mesh_0", "none", "mesh_contact")
    mesh(wall, "/Asset/COL_wall_1/Mesh_0", "convexHull", "mesh_contact")
    wall.Save()
    area = Usd.Stage.CreateNew(str(scene / "assets/SL-utility_def.usdc"))
    root = UsdGeom.Xform.Define(area, "/Asset").GetPrim()
    area.SetDefaultPrim(root)
    root.SetCustomDataByKey("gameSource", AREA_GLTF)
    mesh(area, "/Asset/COL_level_boundary_0/Mesh_0", "none", "boundary")
    area.Save()


class CollisionRolesTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        self.source, self.scene = root / "source", root / "scene"
        write_source(self.source)
        write_scene(self.scene)

    def tearDown(self):
        self.folder.cleanup()

    def test_index_turns_off_visual_contact_and_keeps_release_shapes(self):
        index = build(self.scene, self.source)
        self.assertEqual(index["assets"]["LI-wall_abc.usdc"], {"no_collision": ["/Asset/GEO_wall_0/Mesh_0"], "layers": 1 << 6})
        # The boundary is a release collision shape (solid in the release's own contact grid): only its layer
        # (no obstacle script: Godot's default, layer 1) is recorded.
        self.assertEqual(index["assets"]["SL-utility_def.usdc"], {"layers": 1})

    def test_apply_edits_the_referenced_layers_once(self):
        index_file = Path(self.folder.name) / "roles.json"
        index = build(self.scene, self.source)
        index["assets"]["LI-absent_xyz.usdc"] = {"no_collision": ["/Asset/GEO_absent_0/Mesh_0"]}
        index_file.write_text(json.dumps(index))
        stage = Usd.Stage.CreateInMemory()
        placed = stage.DefinePrim("/World/Wall")
        placed.GetReferences().AddReference(str(self.scene / "assets/LI-wall_abc.usdc"))
        placed.SetInstanceable(True)
        counts = apply(stage, index_file)
        self.assertEqual((counts["no_collision"], counts["missing"]), (1, 1))   # that asset is not on this stage
        prototype = placed.GetPrototype()
        self.assertFalse(prototype.GetChild("GEO_wall_0").GetChild("Mesh_0").GetAttribute("physics:collisionEnabled").Get())
        self.assertTrue(prototype.GetChild("COL_wall_1").GetChild("Mesh_0").GetAttribute("physics:collisionEnabled").Get())
        self.assertEqual(apply(stage, index_file)["no_collision"], 0)        # nothing left to change
        self.assertEqual(prototype.GetChild("COL_wall_1").GetChild("Mesh_0").GetAttribute(LAYERS).Get(), 1 << 6)
        self.assertTrue(Sdf.Layer.Find(str(self.scene / "assets/LI-wall_abc.usdc")).dirty)   # in memory only

    def test_apply_makes_a_trigger_bush_solid(self):
        layer_file = self.scene / "assets/LI-wall_abc.usdc"
        wall = Usd.Stage.Open(str(layer_file))
        wall.GetPrimAtPath("/Asset/COL_wall_1/Mesh_0").AddAppliedSchema("PhysxTriggerAPI")
        wall.Save()
        index_file = Path(self.folder.name) / "roles.json"
        index_file.write_text(json.dumps({"assets": {"LI-wall_abc.usdc": {"solid": ["/Asset/COL_wall_1/Mesh_0"]}}}))
        stage = Usd.Stage.CreateInMemory()
        stage.DefinePrim("/World/Wall").GetReferences().AddReference(str(layer_file))
        self.assertEqual(apply(stage, index_file)["solid"], 1)
        schemas = stage.GetPrimAtPath("/World/Wall/COL_wall_1/Mesh_0").GetMetadata("apiSchemas").ApplyOperations([])
        self.assertNotIn("PhysxTriggerAPI", schemas)
        self.assertEqual(apply(stage, index_file)["solid"], 0)


class ReleaseHullTest(unittest.TestCase):
    def test_hull_triangles_cover_the_hull_and_face_outwards(self):
        import numpy as np
        rng = np.random.default_rng(4)
        points = rng.normal(size=(20, 3))
        points /= np.linalg.norm(points, axis=1, keepdims=True)          # all on a sphere: all on the hull
        faces = hull_faces(points)
        self.assertEqual(len(faces), 2 * len(points) - 4)                 # a simplicial polytope (Euler)
        centre = points.mean(0)
        for i, j, k in faces:
            normal = np.cross(points[j] - points[i], points[k] - points[i])
            self.assertGreater(float((points[i] - centre) @ normal), 0.0)
            self.assertTrue((((points - points[i]) @ normal) <= 1e-9).all())

    def test_a_collider_gets_the_hull_once(self):
        layer = Sdf.Layer.CreateAnonymous()
        stage = Usd.Stage.Open(layer)
        mesh = UsdGeom.Mesh.Define(stage, "/Asset/COL_wall_2/Mesh_0")
        mesh.CreatePointsAttr([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (5, 5, 5)])
        mesh.CreateFaceVertexCountsAttr([3])
        mesh.CreateFaceVertexIndicesAttr([0, 1, 2])
        hull = {"points": [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], "faces": [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]}
        spec = layer.GetPrimAtPath("/Asset/COL_wall_2/Mesh_0")
        self.assertTrue(_set_hull(spec, hull))
        self.assertFalse(_set_hull(spec, hull))                          # already the release's hull
        self.assertEqual(len(mesh.GetPointsAttr().Get()), 4)
        self.assertEqual(list(mesh.GetFaceVertexIndicesAttr().Get()), [0, 2, 1, 0, 1, 3, 0, 3, 2, 1, 2, 3])
        self.assertEqual([tuple(v) for v in mesh.GetExtentAttr().Get()], [(0, 0, 0), (1, 1, 1)])

if __name__ == "__main__":
    unittest.main()
