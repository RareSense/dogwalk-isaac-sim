"""The release paper materials: conversion, paper details, vertex colours, the cut-away's camera and shadow
copies, and build_paper_materials' reading of a release material.
Run from dogwalk-robotics: python -m unittest simulation/test_paper_materials.py"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.build_paper_materials import material_entry  # noqa: E402
from simulation.paper_materials import (PaperMaterials, camera_inputs, load_vertex_colours, pixel_of,  # noqa: E402
                                        release_material)


def game_camera(stage):
    camera = UsdGeom.Camera.Define(stage, "/World/Camera")
    camera.CreateFocalLengthAttr(30.0)
    camera.CreateHorizontalApertureAttr(36.0)
    camera.CreateVerticalApertureAttr(20.25)
    eye, target = Gf.Vec3d(3, -9, 7), Gf.Vec3d(0, 0, 0.5)
    camera.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(eye, target, Gf.Vec3d(0, 0, 1)).GetInverse())
    return camera


class CameraInputsTest(unittest.TestCase):
    def test_points_land_on_the_pixels_usd_projects_them_to(self):
        stage = Usd.Stage.CreateInMemory()
        camera = game_camera(stage)
        size = (1280, 720)
        inputs = camera_inputs(camera, size)
        frustum = camera.GetCamera(Usd.TimeCode.Default()).frustum
        view = frustum.ComputeViewMatrix()
        projection = frustum.ComputeProjectionMatrix()
        rng = np.random.default_rng(2)
        for point in rng.uniform([-4, -4, 0], [4, 4, 3], (20, 3)):
            ndc = projection.Transform(view.Transform(Gf.Vec3d(*point)))
            expected = ((ndc[0] + 1) / 2 * size[0], (1 - ndc[1]) / 2 * size[1])
            x, y, depth = pixel_of(point, inputs)
            self.assertAlmostEqual(x, expected[0], places=3)
            self.assertAlmostEqual(y, expected[1], places=3)
            self.assertAlmostEqual(depth, -view.Transform(Gf.Vec3d(*point))[2], places=6)


SOURCE = "assets/sets/pine_tree/LI-pine_tree.gltf"


def write_asset(path: Path):
    """An asset layer with one paper material in the native scene's network, plus an unrelated material, and a
    colliding paper mesh and a rock mesh bound to them."""
    stage = Usd.Stage.CreateNew(str(path))
    for name in ("pine_tree_3", "rock_1"):
        material = UsdShade.Material.Define(stage, f"/Asset/Looks/{name}")
        surface = UsdShade.Shader.Define(stage, f"/Asset/Looks/{name}/Surface")
        surface.CreateIdAttr("UsdPreviewSurface")
        albedo = UsdShade.Shader.Define(stage, f"/Asset/Looks/{name}/Albedo")
        albedo.CreateIdAttr("UsdUVTexture")
        albedo.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath("../textures/pine.png"))
        rgb = albedo.CreateOutput("rgb", Sdf.ValueTypeNames.Float3)
        surface.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).ConnectToSource(rgb)
        surface.CreateInput("opacityThreshold", Sdf.ValueTypeNames.Float).Set(0.3)
        material.CreateSurfaceOutput().ConnectToSource(surface.CreateOutput("surface", Sdf.ValueTypeNames.Token))
    for mesh_name, material_name in (("GEO_tree_0", "pine_tree_3"), ("GEO_rock_1", "rock_1")):
        mesh = UsdGeom.Mesh.Define(stage, f"/Asset/{mesh_name}/Mesh_0")
        mesh.CreatePointsAttr([(0, 0, 0), (1, 0, 0), (0, 1, 0)])
        mesh = mesh.GetPrim()
        UsdShade.MaterialBindingAPI.Apply(mesh).Bind(UsdShade.Material.Get(stage, f"/Asset/Looks/{material_name}"))
        UsdPhysics.CollisionAPI.Apply(mesh).CreateCollisionEnabledAttr(True)
    stage.SetDefaultPrim(stage.GetPrimAtPath("/Asset"))
    stage.GetPrimAtPath("/Asset").SetCustomDataByKey("gameSource", SOURCE)
    stage.Save()


ENTRY = {"albedo_color": [0.5, 0.25, 1.0, 1.0], "roughness": 0.8, "metallic": 0.0, "paper_color": [0.4, 0.43, 0.29],
         "paper_back": True, "specular": 0.0, "ior": 1.0, "depth_blend": True,
         "wear": {"strength": 0.5, "start": 0.0, "end": 0.8, "distortion_scale": 17.0, "distortion_strength": 0.3},
         "normal": {"texture": "assets/textures/pine-normal.png", "strength": -0.5, "uv2": False},
         "edge": {"texture": "assets/textures/paper_tear.png", "channel": "a"},
         "roughness_texture": "assets/textures/pine-roughness.png",
         "emission": {"radiance": [0.2, 0.4, 0.8], "texture": "assets/textures/pine-glow.png"},
         "fake_depth": {"heightmap_scale": 0.5, "min_layers": 4, "max_layers": 16}}


def write_data(folder: Path, colours=None) -> Path:
    """The data folder build_paper_materials.write makes for that asset: its glTF material pine_tree is a cut-away
    paper material with every detail; `colours` ({mesh path: RGBA}) become the vertex colour file."""
    folder.mkdir(exist_ok=True)
    (folder / "release-grade.json").write_text(json.dumps({"exposure_stops": 1.0}))   # emission at half
    index = {"materials": {"assets/sets/pine_tree/pine_tree": ENTRY}, "assets": {SOURCE: {"pine_tree": "assets/sets/pine_tree/pine_tree"}},
             "vertex_color": {SOURCE: ["pine_tree"]}}
    (folder / "paper-materials.json").write_text(json.dumps(index))
    if colours is not None:
        keys = sorted(colours)
        np.savez_compressed(folder / "paper-vertex-colours.npz", *[colours[k] for k in keys],
                            keys=np.array([f"{SOURCE}|{k}" for k in keys]))
    return folder


class PaperMaterialsTest(unittest.TestCase):
    def test_only_release_paper_materials_switch_to_paper_and_keep_their_connections(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "assets").mkdir()
            write_asset(root / "assets/LI-pine_tree_abc.usdc")
            index = write_data(root / "data")
            stage = Usd.Stage.CreateInMemory()
            stage.DefinePrim("/World/Tree").GetReferences().AddReference(str(root / "assets/LI-pine_tree_abc.usdc"))
            fade = PaperMaterials(stage, index)
            self.assertEqual(len(fade.shaders), 1)
            surface = UsdShade.Shader(stage.GetPrimAtPath("/World/Tree/Looks/pine_tree_3/Surface"))
            self.assertEqual(surface.GetImplementationSource(), "sourceAsset")
            self.assertEqual(surface.GetSourceAssetSubIdentifier("mdl"), "paper")
            self.assertEqual(surface.GetInput("ior").Get(), 1.0)                          # specular 0: no sheen
            self.assertTrue(surface.GetInput("paper_back").Get())
            self.assertTrue(surface.GetInput("fade").Get())
            self.assertTrue(surface.GetInput("diffuseColor").HasConnectedSource())
            material = UsdShade.Material(stage.GetPrimAtPath("/World/Tree/Looks/pine_tree_3"))
            self.assertEqual(material.GetSurfaceOutput("mdl").GetConnectedSources()[0][0].source.GetPath(), surface.GetPath())
            rock = UsdShade.Shader(stage.GetPrimAtPath("/World/Tree/Looks/rock_1/Surface"))
            self.assertEqual(rock.GetIdAttr().Get(), "UsdPreviewSurface")
            self.assertEqual(rock.GetImplementationSource(), "id")
            self.assertEqual(surface.GetInput("camera_lens").Get(), Gf.Vec4f(0.0))       # parked
            fade.follow(game_camera(stage), (1280, 720))
            self.assertEqual(surface.GetInput("camera_lens").Get()[2:], Gf.Vec2f(1280, 720))
            self.assertFalse(fade.parked)
            fade.park()
            self.assertEqual(surface.GetInput("camera_view").Get(), Gf.Vec4f(0.0))

    def test_shadow_copies_sit_beside_paper_meshes_without_physics(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "assets").mkdir()
            write_asset(root / "assets/LI-pine_tree_abc.usdc")
            index = write_data(root / "data")
            stage = Usd.Stage.CreateInMemory()
            stage.DefinePrim("/World/Tree").GetReferences().AddReference(str(root / "assets/LI-pine_tree_abc.usdc"))
            fade = PaperMaterials(stage, index, shadow_copies=True)
            self.assertEqual(fade.shadow_copies, 1)
            copy = stage.GetPrimAtPath("/World/Tree/GEO_tree_0/Mesh_0_fadeShadow")
            self.assertTrue(copy)
            primvars = UsdGeom.PrimvarsAPI(copy)
            self.assertTrue(primvars.GetPrimvar("hideForCamera").Get())
            self.assertEqual(primvars.GetPrimvar("fadeShadowCopy").Get(), 1)
            self.assertFalse(copy.HasAPI(UsdPhysics.CollisionAPI))
            self.assertTrue(copy.HasAPI(UsdShade.MaterialBindingAPI))                      # other schemas kept
            self.assertTrue(stage.GetPrimAtPath("/World/Tree/GEO_tree_0/Mesh_0").HasAPI(UsdPhysics.CollisionAPI))
            self.assertFalse(stage.GetPrimAtPath("/World/Tree/GEO_rock_1/Mesh_0_fadeShadow"))   # not paper art
            self.assertEqual(UsdShade.MaterialBindingAPI(copy).ComputeBoundMaterial()[0].GetPath(),
                             stage.GetPrimAtPath("/World/Tree/Looks/pine_tree_3").GetPath())

    def test_a_camera_texture_takes_the_camera_instead_of_every_material(self):
        class Texture:
            def __init__(self):
                self.uploads = []

            def upload(self, values):
                self.uploads.append([tuple(v) for v in values])

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "assets").mkdir()
            write_asset(root / "assets/LI-pine_tree_abc.usdc")
            index = write_data(root / "data")
            stage = Usd.Stage.CreateInMemory()
            stage.DefinePrim("/World/Tree").GetReferences().AddReference(str(root / "assets/LI-pine_tree_abc.usdc"))
            texture = Texture()
            fade = PaperMaterials(stage, index, camera_texture=texture)
            surface = UsdShade.Shader(stage.GetPrimAtPath("/World/Tree/Looks/pine_tree_3/Surface"))
            self.assertEqual(surface.GetInput("camera").Get().path, "dynamic://dogwalk_fade_camera")
            self.assertEqual(fade.follow(game_camera(stage), (1280, 720)), 0)            # no material edited
            self.assertEqual(texture.uploads[-1][3][2:], (1280.0, 720.0))
            self.assertEqual(surface.GetInput("camera_lens").Get(), Gf.Vec4f(0.0))
            fade.park()
            self.assertEqual(texture.uploads[-1], [(0.0,) * 4] * 4)

    def test_material_fade_follows_the_camera_and_composes_nothing(self):
        from simulation.paper_materials import MaterialFade

        class Materials:
            def __init__(self):
                self.calls = []

            def follow(self, camera, size):
                self.calls.append(("follow", tuple(size)))

            def park(self):
                self.calls.append(("park",))

        materials = Materials()
        fade = MaterialFade(materials, camera=object())
        self.assertEqual(sum(fade.prepare((64, 36))), 0)                       # no scene changes
        self.assertEqual(fade.threshold.shape, (36, 64))
        picture, depth = object(), object()
        self.assertEqual(fade.compose(picture, depth), (picture, depth))
        self.assertEqual(fade.cutaway_buffers(), (None, None))
        fade.close()
        self.assertEqual(materials.calls, [("follow", (64, 36)), ("park",)])


def _prim_paths(layer):
    paths = []
    layer.Traverse(Sdf.Path.absoluteRootPath, lambda path: paths.append(path) if path.IsPrimPath() else None)
    return paths


class ReleaseDetailsTest(unittest.TestCase):
    def convert(self, details=True, colours=None, shadow_copies=False, negative_lights=False):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        (root / "assets").mkdir()
        write_asset(root / "assets/LI-pine_tree_abc.usdc")
        stage = Usd.Stage.CreateInMemory()
        stage.DefinePrim("/World/Tree").GetReferences().AddReference(str(root / "assets/LI-pine_tree_abc.usdc"))
        self.data = write_data(root / "data", colours)
        return stage, PaperMaterials(stage, self.data, details=details, shadow_copies=shadow_copies,
                                     negative_lights=negative_lights)

    def test_the_negative_light_pools_are_off_unless_asked_for(self):
        surface = "/World/Tree/Looks/pine_tree_3/Surface"
        stage, _ = self.convert()
        self.assertFalse(UsdShade.Shader(stage.GetPrimAtPath(surface)).GetInput("negative_lights").Get())
        self.tearDown()
        stage, _ = self.convert(negative_lights=True)
        self.assertTrue(UsdShade.Shader(stage.GetPrimAtPath(surface)).GetInput("negative_lights").Get())

    def tearDown(self):
        self.folder.cleanup()

    def test_the_release_surface_details_reach_paper_mdl(self):
        stage, _ = self.convert()
        looks = "/World/Tree/Looks/pine_tree_3"
        surface = UsdShade.Shader(stage.GetPrimAtPath(looks + "/Surface"))
        albedo = UsdShade.Shader(stage.GetPrimAtPath(looks + "/Albedo"))
        self.assertEqual(albedo.GetInput("scale").Get(), Gf.Vec4f(0.5, 0.25, 1.0, 1.0))        # the linear tint
        self.assertAlmostEqual(surface.GetInput("roughness").Get(), 0.8, places=6)
        self.assertAlmostEqual(surface.GetInput("wear_distortion_scale").Get(), 17.0, places=6)
        self.assertTrue(surface.GetInput("vertex_color").Get())

        def image(name):   # paper.mdl samples the release's textures itself: an asset input and its colour space
            attribute = surface.GetInput(name).GetAttr()
            return attribute.Get().path, attribute.GetColorSpace()

        normal = image("normal_texture")
        self.assertTrue(normal[0].endswith("data/paper-textures/assets/textures/pine-normal.png"))
        self.assertEqual(normal[1], "raw")
        self.assertFalse(surface.GetInput("normal_uv2").Get())                                     # the release's UV
        self.assertTrue(surface.GetInput("release_normal").Get())
        self.assertAlmostEqual(surface.GetInput("normal_strength").Get(), -0.5, places=6)        # invert_normal
        self.assertEqual(image("edge_texture")[1], "sRGB")
        self.assertEqual(surface.GetInput("edge_channel").Get(), 3)                                # alpha, at UV2
        self.assertEqual(image("roughness_texture")[1], "raw")
        self.assertEqual(image("emission_texture")[1], "sRGB")
        self.assertEqual(surface.GetInput("emission").Get(), Gf.Vec3f(0.1, 0.2, 0.4))          # 2^-1 of the release's
        self.assertTrue(surface.GetInput("fake_depth").Get())
        self.assertEqual(surface.GetInput("albedo_texture").Get().path, "../textures/pine.png")    # the print's own file
        self.assertEqual(surface.GetInput("albedo_tint").Get(), Gf.Vec4f(0.5, 0.25, 1.0, 1.0))
        self.assertEqual(surface.GetInput("heightmap_max_layers").Get(), 16)

    def test_converting_adds_no_prims_to_the_assets(self):
        """New prims inside instanced assets after the stage loads lose their instances in Fabric (look study c,
        2026-12-08), so every release detail must be an attribute of an existing prim."""
        self.folder = tempfile.TemporaryDirectory()                      # tearDown removes it
        root = Path(self.folder.name)
        (root / "assets").mkdir()
        write_asset(root / "assets/LI-pine_tree_abc.usdc")
        layer = Sdf.Layer.FindOrOpen(str(root / "assets/LI-pine_tree_abc.usdc"))
        prims = lambda: sorted(str(path) for path in _prim_paths(layer))
        before = prims()
        stage = Usd.Stage.CreateInMemory()
        stage.DefinePrim("/World/Tree").GetReferences().AddReference(str(root / "assets/LI-pine_tree_abc.usdc"))
        PaperMaterials(stage, write_data(root / "data", None), details=True, negative_lights=True)
        self.assertEqual(prims(), before)

    def test_plain_paper_keeps_the_built_surface(self):
        stage, materials = self.convert(details=False)
        surface = UsdShade.Shader(stage.GetPrimAtPath("/World/Tree/Looks/pine_tree_3/Surface"))
        self.assertEqual(len(materials.shaders), 1)
        self.assertFalse(surface.GetInput("normal_map"))                                       # no such input
        self.assertFalse(UsdShade.Shader(stage.GetPrimAtPath("/World/Tree/Looks/pine_tree_3/Albedo")).GetInput("scale"))

    def test_vertex_colours_land_on_their_meshes_and_shadow_copies(self):
        colours = {"/Asset/GEO_tree_0/Mesh_0": np.array([[1, 0.2, 1, 1], [1, 0.9, 1, 0.5], [1, 0, 1, 1]], np.float32),
                   "/Asset/GEO_rock_1/Mesh_0": np.zeros((5, 4), np.float32),                     # wrong vertex count
                   "/Asset/Missing_7/Mesh_0": np.zeros((3, 4), np.float32)}
        stage, materials = self.convert(colours=colours, shadow_copies=True)
        self.assertEqual((materials.vertex_colours, materials.vertex_colour_mismatches), (1, 2))
        self.assertEqual(set(load_vertex_colours(self.data / "paper-vertex-colours.npz")[SOURCE]), set(colours))
        for mesh in ("Mesh_0", "Mesh_0_fadeShadow"):
            primvar = UsdGeom.PrimvarsAPI(stage.GetPrimAtPath("/World/Tree/GEO_tree_0/" + mesh)).GetPrimvar("releaseVertexColor")
            self.assertEqual(primvar.GetInterpolation(), "vertex")
            self.assertAlmostEqual(primvar.Get()[1][1], 0.9, places=6)
        self.assertFalse(UsdGeom.PrimvarsAPI(stage.GetPrimAtPath("/World/Tree/GEO_rock_1/Mesh_0")).HasPrimvar("releaseVertexColor"))


class MaterialEntryTest(unittest.TestCase):
    def test_a_release_material_reads_as_godot_renders_it(self):
        params = {"albedo_color": "Color(0.92, 0.970999, 1, 0.5)", "specular": "0.0", "invert_normal": "true",
                  "normal_strength": "0.1", "normal_texture": 'ExtResource("4_a")', "edge_texture": 'ExtResource("3_a")',
                  "edge_use_alpha": "false", "backface_color": "true", "wear_strength": "0.5"}
        entry = material_entry(params, {"4_a": "assets/x-normal.png", "3_a": "assets/tear.png"})
        self.assertAlmostEqual(entry["albedo_color"][0], 0.8277, places=3)                       # sRGB to linear
        self.assertEqual(entry["albedo_color"][3], 0.5)                                          # alpha as stored
        self.assertEqual(entry["ior"], 1.0)
        self.assertFalse(entry["paper_back"])
        self.assertEqual(entry["normal"], {"texture": "assets/x-normal.png", "strength": -0.1, "uv2": False})
        self.assertEqual(entry["edge"], {"texture": "assets/tear.png", "channel": "r"})
        self.assertEqual((entry["roughness"], entry["wear"]["strength"], entry["wear"]["distortion_strength"]), (0.5, 0.5, 1.0))
        self.assertNotIn("roughness_texture", entry)
        self.assertNotIn("emission", entry)                                                       # strength 0
        basic = material_entry({"backface_color": "true", "depth_blend": "true"}, {}, "basic")    # the creek bed's shader
        self.assertEqual((basic["paper_back"], basic["depth_blend"], basic["alpha_scissor"]), (True, False, 0.2))
        glowing = material_entry({"emission_strength": "2.0", "emission_color": "Color(0.329403, 0.460552, 0.654897, 1)"}, {})
        linear = [((c + 0.055) / 1.055) ** 2.4 for c in (0.329403, 0.460552, 0.654897)]       # sRGB to linear
        for got, want in zip(glowing["emission"]["radiance"], linear):
            self.assertAlmostEqual(got, 2 * want, places=5)                                       # times strength 2


class ReleaseMaterialTest(unittest.TestCase):
    def test_materials_resolve_by_the_assets_gltf_and_material_name(self):
        hotel, board = "assets/props/bug_hotel/PR-bug_hotel.gltf", "assets/props/sign_board/PR-sign_board.gltf"
        index = {"materials": {"hotel": {"x": 1}, "poles": {"x": 2}},
                 "assets": {hotel: {"bug_hotel": "hotel", "DUMMY_sign_board_poles": "poles"}, board: {"poles": "poles"}},
                 "vertex_color": {hotel: ["bug_hotel"]}}
        self.assertEqual(release_material(index, hotel, "bug_hotel_0"), {"x": 1, "vertex_color": True})
        self.assertEqual(release_material(index, hotel, "DUMMY_sign_board_poles_2"), {"x": 2, "vertex_color": False})  # borrowed
        self.assertEqual(release_material(index, board, "poles_0"), {"x": 2, "vertex_color": False})
        self.assertIsNone(release_material(index, hotel, "creek_water_surface_0"))
        self.assertIsNone(release_material(index, "assets/elsewhere.gltf", "bug_hotel_0"))


if __name__ == "__main__":
    unittest.main()
