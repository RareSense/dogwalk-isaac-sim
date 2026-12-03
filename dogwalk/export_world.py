"""Build a relocatable OpenUSD world from DOGWALK's published environment and props."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
from urllib.parse import unquote

import numpy as np
from pxr import Gf, Sdf, Tf, Usd, UsdGeom, UsdLux, UsdPhysics, UsdShade, UsdUtils, Vt

from game_world import BUILD, CONE, ICE_ZONE, REVISION, UPSTREAM, WORLD, Z_UP, GameWorld
from terrain import FLOORS, SURFACES, surface_meshes


CREDIT = "(CC) Blender Foundation | studio.blender.org/dogwalk"
ITEMS = ("branch", "tennis_ball", "traffic_cone", "shovel")
T = Sdf.ValueTypeNames


def set_matrix(xform, matrix):
    xform.AddTransformOp().Set(Gf.Matrix4d(*matrix.T.ravel().tolist()))


def array3(points):
    return Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(points, dtype=np.float32))


def mesh_from_arrays(stage, path, points, triangles):
    mesh = UsdGeom.Mesh.Define(stage, path)
    mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
    mesh.CreatePointsAttr(array3(points))
    mesh.CreateFaceVertexCountsAttr(Vt.IntArray(len(triangles), 3))
    mesh.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(np.ascontiguousarray(triangles.ravel(), dtype=np.int32)))
    mesh.CreateExtentAttr(array3([points.min(axis=0), points.max(axis=0)]))
    return mesh


def collider(geom, approximation=None):
    prim = geom.GetPrim()
    UsdGeom.Imageable(prim).CreateVisibilityAttr(UsdGeom.Tokens.invisible)
    UsdPhysics.CollisionAPI.Apply(prim)
    if approximation is not None:
        UsdPhysics.MeshCollisionAPI.Apply(prim).CreateApproximationAttr(approximation)


def primitive_collider(stage, path, info):
    shape = info["shape"]
    if shape == 1:
        geom = UsdGeom.Cube.Define(stage, path)
        geom.CreateSizeAttr(1)
        x, z, y = info["size"]
        geom.AddScaleOp().Set(Gf.Vec3f(x, y, z))
    elif shape == 0:
        geom = UsdGeom.Sphere.Define(stage, path)
        geom.CreateRadiusAttr(info["radius"])
    else:
        geom = (UsdGeom.Capsule if shape == 2 else UsdGeom.Cylinder).Define(stage, path)
        geom.CreateRadiusAttr(info["radius"])
        # Godot capsules include both caps in their height. USD measures between cap centres.
        height = info["height"] - 2 * info["radius"] if shape == 2 else info["height"]
        geom.CreateHeightAttr(max(0., height))
        geom.CreateAxisAttr(UsdGeom.Tokens.y)
    collider(geom)


class Exporter:
    def __init__(self, world, output):
        self.world = world
        self.output = output
        self.assets = output / "assets"
        self.textures = output / "textures"
        self.assets.mkdir(parents=True, exist_ok=True)
        self.textures.mkdir(parents=True, exist_ok=True)
        self.material_index = json.loads((world.root / "material_index.json").read_text())["assets"]
        self.written = {}
        self.copied = {}
        self.counts = Counter()
        self.unknown = Counter()

    def texture(self, path):
        path = path.resolve()
        if path not in self.copied:
            relative = path.relative_to(self.world.root.resolve()).as_posix()
            filename = sha256(relative.encode()).hexdigest()[:10] + "_" + path.name
            shutil.copyfile(path, self.textures / filename)
            self.copied[path] = "../textures/" + filename
        return self.copied[path]

    def game_material(self, original):
        key = original.get("extras", {}).get("asset_id")
        if key not in self.material_index:
            return ""
        path = self.world.root / (self.material_index[key]["filepath"] + ".tres")
        return path.read_text() if path.is_file() else ""

    def material(self, stage, asset, index):
        original = asset.data["materials"][index]
        name = original.get("name", str(index))
        path = "/Asset/Looks/" + Tf.MakeValidIdentifier(name) + "_" + str(index)
        existing = UsdShade.Material.Get(stage, path)
        if existing:
            return existing
        material = UsdShade.Material.Define(stage, path)
        shader = UsdShade.Shader.Define(stage, path + "/Surface")
        shader.CreateIdAttr("UsdPreviewSurface")
        material.CreateSurfaceOutput().ConnectToSource(shader.CreateOutput("surface", T.Token))
        pbr = original.get("pbrMetallicRoughness", {})
        settings = original.get("extras", {}).get("material_info", {})
        tint = list(pbr.get("baseColorFactor", (1., 1., 1., 1.)))
        tres = self.game_material(original)
        col = re.search(r'shader_parameter/albedo_color = Color\(([^)]+)\)', tres)
        if col:
            tint = [float(v) for v in col[1].split(",")]
        elif "albedo_color" in settings:
            tint[:3] = settings["albedo_color"][:3]
        color = shader.CreateInput("diffuseColor", T.Color3f)
        color.Set(Gf.Vec3f(*tint[:3]))
        shader.CreateInput("roughness", T.Float).Set(float(settings.get("roughness", pbr.get("roughnessFactor", .65))))
        shader.CreateInput("metallic", T.Float).Set(float(settings.get("metallic", pbr.get("metallicFactor", 0.))))
        image = None
        ref = re.search(r'shader_parameter/albedo_texture = ExtResource\("([^"]+)"\)', tres)
        if ref:
            loc = re.search(r'path="res://([^"]+)" id="' + re.escape(ref[1]) + r'"', tres)
            if loc:
                image = self.world.root / loc[1]
        if image is None and "baseColorTexture" in pbr:
            texture = asset.data["textures"][pbr["baseColorTexture"]["index"]]
            image = asset.path.parent / unquote(asset.data["images"][texture["source"]]["uri"])
        if image:
            uv = UsdShade.Shader.Define(stage, path + "/UV")
            uv.CreateIdAttr("UsdPrimvarReader_float2")
            uv.CreateInput("varname", T.String).Set("st")
            tex = UsdShade.Shader.Define(stage, path + "/Albedo")
            tex.CreateIdAttr("UsdUVTexture")
            tex.CreateInput("file", T.Asset).Set(Sdf.AssetPath(self.texture(image)))
            tex.CreateInput("sourceColorSpace", T.Token).Set("sRGB")
            tex.CreateInput("wrapS", T.Token).Set("repeat")
            tex.CreateInput("wrapT", T.Token).Set("repeat")
            tex.CreateInput("scale", T.Float4).Set(Gf.Vec4f(*tint))
            tex.CreateInput("st", T.Float2).ConnectToSource(uv.CreateOutput("result", T.Float2))
            color.ConnectToSource(tex.CreateOutput("rgb", T.Float3))
            if original.get("alphaMode", "OPAQUE") != "OPAQUE" or name.startswith("DUMMY-"):
                shader.CreateInput("opacity", T.Float).ConnectToSource(tex.CreateOutput("a", T.Float))
                # Many original paper cards use blending for their cut-out silhouettes.
                if original.get("alphaMode") == "MASK":
                    shader.CreateInput("opacityThreshold", T.Float).Set(original.get("alphaCutoff", .5))
        elif tint[3] < 1:
            shader.CreateInput("opacity", T.Float).Set(tint[3])
        self.counts["material_definitions"] += 1
        return material

    def asset(self, relative):
        if relative in self.written:
            return self.written[relative]
        source = self.world.asset(relative)
        short = sha256(relative.encode()).hexdigest()[:9]
        filename = source.path.stem + "_" + short + ".usdc"
        # Finish referenced layers before composing each instance.
        nodes = list(source.nodes())
        for _, node, _ in nodes:
            key = node.get("extras", {}).get("instance_asset_id")
            if key and key not in self.world.index:
                self.unknown[key] += 1
        refs = {i: self.asset(target) for i, node, _ in nodes if (target := self.world.reference(node))}
        stage = Usd.Stage.CreateNew(str(self.assets / filename))
        root = UsdGeom.Xform.Define(stage, "/Asset")
        stage.SetDefaultPrim(root.GetPrim())
        UsdGeom.SetStageMetersPerUnit(stage, 1.)
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
        root.GetPrim().SetCustomDataByKey("gameSource", relative)
        UsdGeom.Scope.Define(stage, "/Asset/Looks")
        wrapper = source.path.with_suffix(".tscn")
        scene = wrapper.read_text() if wrapper.is_file() else ""
        import_config = source.path.with_suffix(".gltf.import").read_text()
        trigger = relative == ICE_ZONE or 'nodes/root_type="Area3D"' in import_config or bool(
            re.search(r'groups=\[[^\]]*"Terrain(?:Snow|Ice)"', scene))
        for i, node, matrix in nodes:
            name = node.get("name", "Node")
            info = node.get("extras", {}).get("collision_info")
            if info and trigger:
                self.counts["game_trigger_shapes_excluded_from_solid_contacts"] += 1
            if name.startswith("HLP-") or (info and (trigger or (relative, name) in FLOORS)):
                continue
            if "mesh" not in node and i not in refs and not info:
                continue
            path = "/Asset/" + Tf.MakeValidIdentifier(name) + "_" + str(i)
            parent = UsdGeom.Xform.Define(stage, path)
            set_matrix(parent, matrix)
            if i in refs:
                parent.GetPrim().GetReferences().AddReference("./" + refs[i])
                parent.GetPrim().SetInstanceable(True)
                self.counts["authored_instance_references"] += 1
            if info and info["type"] == "PRIMITIVE":
                primitive_collider(stage, path + "/Shape", info)
                self.counts["collider_definitions"] += 1
                continue
            if "mesh" not in node:
                continue
            for j, prim in enumerate(source.data["meshes"][node["mesh"]]["primitives"]):
                if prim.get("mode", 4) != 4:
                    self.counts["nontriangle_helpers_omitted"] += 1
                    continue
                attr = prim["attributes"]
                mesh = mesh_from_arrays(stage, path + "/Mesh_" + str(j), source.array(attr["POSITION"]), source.triangles(prim))
                if info:
                    collider(mesh, "none" if info["concave"] else "convexHull")
                    if relative == "assets/props/fence_gate/PR-fence_gate.gltf" and name.endswith("-OPEN"):
                        # The shipped gate sequence initially enables only the closed leaf.
                        UsdPhysics.CollisionAPI(mesh.GetPrim()).CreateCollisionEnabledAttr(False)
                    self.counts["collider_definitions"] += 1
                    continue
                if "NORMAL" in attr:
                    mesh.CreateNormalsAttr(array3(source.array(attr["NORMAL"])))
                    mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
                for accessor, channel in (("TEXCOORD_0", "st"), ("TEXCOORD_1", "st1")):
                    if accessor in attr:
                        uv = np.array(source.array(attr[accessor]), dtype=np.float32)
                        uv[:, 1] = 1-uv[:, 1]
                        UsdGeom.PrimvarsAPI(mesh).CreatePrimvar(channel, T.TexCoord2fArray, UsdGeom.Tokens.vertex).Set(Vt.Vec2fArray.FromNumpy(uv))
                if "material" in prim:
                    appearance = self.material(stage, source, prim["material"])
                    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(appearance)
                    mesh.CreateDoubleSidedAttr(bool(source.data["materials"][prim["material"]].get("doubleSided")))
                self.counts["visual_mesh_definitions"] += 1
        stage.GetRootLayer().Save()
        self.written[relative] = filename
        return filename

    def export(self):
        scene = self.output / "DOGWALK.usdc"
        stage = Usd.Stage.CreateNew(str(scene))
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
        UsdGeom.SetStageMetersPerUnit(stage, 1.)
        root = UsdGeom.Xform.Define(stage, "/World")
        stage.SetDefaultPrim(root.GetPrim())
        root.GetPrim().SetCustomDataByKey("credit", CREDIT)
        root.GetPrim().SetCustomDataByKey("sourceRevision", REVISION)
        def place(name, relative, matrix):
            layer = self.asset(relative)
            obj = UsdGeom.Xform.Define(stage, "/World/" + name)
            set_matrix(obj, Z_UP @ matrix)
            obj.GetPrim().GetReferences().AddReference("./assets/" + layer)
            obj.GetPrim().SetInstanceable(True)
        place("Environment", WORLD, self.world.placement("SE-world", "."))
        for item in ITEMS:
            name = "PR-" + item
            place(item, f"assets/props/{item}/{name}.gltf", self.world.placement(name, "Items"))
        UsdGeom.Scope.Define(stage, "/World/Ground")
        UsdGeom.Scope.Define(stage, "/World/Materials")
        floor = surface_meshes(self.world)
        for key, triangles in floor.items():
            mat = UsdShade.Material.Define(stage, "/World/Materials/" + key)
            physics = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
            mu = SURFACES[key]["sliding_friction"]
            physics.CreateStaticFrictionAttr(mu)
            physics.CreateDynamicFrictionAttr(mu)
            physics.CreateRestitutionAttr(0.)
            mat.GetPrim().SetCustomDataByKey("provenance", SURFACES[key]["provenance"])
            vertices, inverse = np.unique(triangles.reshape(-1, 3), axis=0, return_inverse=True)
            mesh = mesh_from_arrays(stage, "/World/Ground/" + key, vertices, inverse.reshape(-1, 3))
            collider(mesh, "none")
            UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mat, materialPurpose="physics")
        physics = UsdPhysics.Scene.Define(stage, "/World/Physics")
        physics.CreateGravityDirectionAttr(Gf.Vec3f(0, 0, -1))
        physics.CreateGravityMagnitudeAttr(9.81)
        sun = UsdLux.DistantLight.Define(stage, "/World/Sun")
        sun.CreateIntensityAttr(1500.)
        sun.AddRotateXYZOp().Set(Gf.Vec3f(28, -24, -15))
        dome = UsdLux.DomeLight.Define(stage, "/World/Sky")
        dome.CreateIntensityAttr(220.)
        cone = (Z_UP @ self.world.placement("PR-traffic_cone", "Items"))[:3, 3]
        cam = UsdGeom.Camera.Define(stage, "/World/PondCamera")
        target = Gf.Vec3d(cone[0], cone[1]+7.8, .4)
        eye = target + Gf.Vec3d(14, 12, 8)
        cam.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(eye, target, Gf.Vec3d.ZAxis()).GetInverse())
        cam.CreateFocalLengthAttr(20.)
        stage.GetRootLayer().Save()
        layers, assets, unresolved = UsdUtils.ComputeAllDependencies(str(scene))
        if unresolved:
            raise RuntimeError(f"Unresolved stage assets: {unresolved}")
        check = Usd.Stage.Open(str(scene))
        for key in SURFACES:
            ground = check.GetPrimAtPath("/World/Ground/" + key)
            material, _ = UsdShade.MaterialBindingAPI(ground).ComputeBoundMaterial("physics")
            mu = UsdPhysics.MaterialAPI(material.GetPrim()).GetDynamicFrictionAttr().Get()
            if not ground.HasAPI(UsdPhysics.CollisionAPI) or not np.isclose(mu, SURFACES[key]["sliding_friction"]):
                raise RuntimeError(f"Lost physics at {ground.GetPath()}")
        stats = dict(self.counts, source_revision=REVISION, source_gltf_layers=len(self.written), original_albedo_textures=len(self.copied),
                     floor_triangles={k: len(v) for k, v in floor.items()}, resolved_usd_layers=len(layers),
                     resolved_nonlayer_files=len(assets), unresolved_dependencies=len(unresolved),
                     missing_instances_in_upstream_asset_index=dict(self.unknown), credit=CREDIT)
        (self.output / "world-summary.json").write_text(json.dumps(stats, indent=2) + "\n")
        print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=UPSTREAM)
    parser.add_argument("--output", type=Path, default=BUILD)
    args = parser.parse_args()
    Exporter(GameWorld(args.source), args.output.resolve()).export()
