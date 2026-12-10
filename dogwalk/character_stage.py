"""Animate the original dog, child and leash in the robotics viewport."""
import json
from pathlib import Path
import shutil

import numpy as np
from pxr import Gf, Sdf, Tf, Usd, UsdGeom, UsdShade, Vt

from isaac_objects import prepare_mesh, usd_matrix, vec3_array, z_up_transform, Z_UP


ROOT = "/World/Characters"


def check_character_parts(parts, source):
    """Every mesh node in the two released character models needs a USD counterpart."""
    for actor, model in (("Child","Pinda"),("Dog","Chocomel")):
        filename = source/"assets"/"char"/model.lower()/(model+".gltf")
        nodes = json.loads(filename.read_text())["nodes"]
        expected = {actor+"/"+n["name"].replace("-","_").replace(".","_") for n in nodes if "mesh" in n}
        actual = {key for key in parts if key.startswith(actor+"/")}
        if actual != expected:
            raise ValueError(f"{model} geometry differs from the source. Missing {expected-actual}, extra {actual-expected}")


def make_material(stage, name, texture):
    path = ROOT + "/Materials/" + name
    material = UsdShade.Material.Define(stage, path)
    shader = UsdShade.Shader.Define(stage, path + "/Paper")
    shader.CreateIdAttr("UsdPreviewSurface")
    shader.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(.94)
    shader.CreateInput("opacityThreshold", Sdf.ValueTypeNames.Float).Set(.38)
    material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
    tex = UsdShade.Shader.Define(stage, path + "/Albedo")
    tex.CreateIdAttr("UsdUVTexture")
    tex.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath("./characters/" + texture))
    tex.CreateInput("sourceColorSpace", Sdf.ValueTypeNames.Token).Set("sRGB")
    uv = UsdShade.Shader.Define(stage, path + "/UV")
    uv.CreateIdAttr("UsdPrimvarReader_float2")
    uv.CreateInput("varname", Sdf.ValueTypeNames.Token).Set("st")
    tex.CreateInput("st", Sdf.ValueTypeNames.Float2).ConnectToSource(uv.ConnectableAPI(), "result")
    shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).ConnectToSource(tex.ConnectableAPI(), "rgb")
    shader.CreateInput("opacity", Sdf.ValueTypeNames.Float).ConnectToSource(tex.ConnectableAPI(), "a")
    return material


def affine(values):
    rows = np.array(values, dtype=np.float32).reshape(-1, 3, 4)
    matrices = np.zeros((len(rows), 4, 4), dtype=np.float32)
    matrices[:, :3, :] = rows
    matrices[:, 3, 3] = 1
    return matrices


def set_points(mesh, positions, normals, time):
    mesh.GetPointsAttr().Set(vec3_array(positions), time)
    mesh.GetNormalsAttr().Set(vec3_array(normals), time)
    mesh.GetExtentAttr().Set(vec3_array([positions.min(0),positions.max(0)]), time)


class CharacterModels:
    def __init__(self, stage, specs, author=False, model_group=""):
        self.roots = {}
        self.meshes = {}
        self.attachments = {}
        self.leash = UsdGeom.BasisCurves.Define(stage, ROOT + "/Leash") if author else UsdGeom.BasisCurves.Get(stage, ROOT + "/Leash")
        if author:
            self.leash.CreateTypeAttr("linear")
            self.leash.CreateWidthsAttr([.018])
            self.leash.SetWidthsInterpolation(UsdGeom.Tokens.constant)
            self.leash.CreateDisplayColorAttr([(.26,.17,.10)])
        materials = {}
        for key, spec in specs.items():
            actor, label = key.split("/")
            model_path = ROOT + "/" + actor + ("/" + model_group if model_group else "")
            if actor not in self.roots:
                root = UsdGeom.Xform.Define(stage, model_path) if author else UsdGeom.Xform.Get(stage, model_path)
                self.roots[actor] = root.AddTransformOp() if author else root.GetOrderedXformOps()[0]
            parent = model_path + "/" + label
            attached = "attachment" in spec
            if attached:
                part = UsdGeom.Xform.Define(stage,parent) if author else UsdGeom.Xform.Get(stage,parent)
                self.attachments[key] = (part.GetVisibilityAttr(), [])
            surfaces = []
            for i, surface in enumerate(spec["surfaces"]):
                path = parent + f"/Surface_{i}"
                if author:
                    tex = Path(surface["texture"]).name
                    if tex not in materials:
                        name = actor if tex in ("pinda-albedo.png","chocomel-albedo.png") else actor+"_"+Tf.MakeValidIdentifier(Path(tex).stem)
                        materials[tex] = make_material(stage, name, tex)
                    mesh, points, normals, _ = prepare_mesh(stage, path, surface, materials[tex])
                else:
                    mesh = UsdGeom.Mesh.Get(stage, path)
                    points, normals = np.array(surface["points"]), np.array(surface["normals"])
                if attached:
                    self.attachments[key][1].append((mesh, points @ Z_UP.T, normals @ Z_UP.T))
                    continue
                joints = np.array(surface["joints"], dtype=np.intp).reshape(len(points), -1)
                weights = np.array(surface["weights"], dtype=np.float32).reshape(joints.shape)
                morphs = [np.array(m, dtype=np.float32).reshape(-1, 4) for m in surface["morphs"]]
                surfaces.append((mesh, points.astype(np.float32), normals.astype(np.float32), joints, weights, morphs))
            if not attached:
                self.meshes[key] = (actor, np.array(spec["indices"]), affine(spec["inverse_bind"]), surfaces)
        self.states = {}

    def update(self, packet, time=Usd.TimeCode.Default(), actor_frames=None):
        self.states.update(packet["meshes"])
        skeletons = {}
        spaces = {}
        for actor, pose in packet["skeletons"].items():
            world = z_up_transform(pose["m"])
            spaces[actor] = np.eye(4)
            if actor_frames is None:
                self.roots[actor].Set(usd_matrix(world), time)
            else:
                # PhysX drives the visible actor root. Store every piece in that
                # body's local coordinates, including the face and the skinned hood.
                spaces[actor] = np.linalg.solve(z_up_transform(actor_frames[actor]["m"]),world)
                if time.IsDefault():
                    self.roots[actor].Set(Gf.Matrix4d(1))
            skeletons[actor] = affine(pose["bones"])
        for key, (visibility, surfaces) in self.attachments.items():
            if actor_frames is None and time.IsDefault() and key not in packet["meshes"]:
                continue
            state = self.states[key]
            visibility.Set(UsdGeom.Tokens.inherited if state["visible"] else UsdGeom.Tokens.invisible, time)
            if not state["visible"] and time.IsDefault():
                # Hidden (most of Pinda's 24 mouth shapes, her tears, the treat): its points are written again the
                # frame it shows. Each skipped piece saves three USD changes a frame (profile 12-08: Kit's render
                # call grows with the changes it syncs). Time-sampled exports still write every frame.
                continue
            transform = spaces[key.split("/")[0]] @ z_up_transform(state["transform"])
            linear = transform[:3,:3]
            normal_map = np.linalg.pinv(linear)
            for mesh, base, normals in surfaces:
                positions = base @ linear.T + transform[:3,3]
                normal = normals @ normal_map
                normal /= np.maximum(1.e-12,np.linalg.norm(normal,axis=1,keepdims=True))
                set_points(mesh,positions,normal,time)
        for key, (actor, indices, binding, surfaces) in self.meshes.items():
            state = self.states[key]
            transforms = (skeletons[actor][indices] @ binding)[:, :3, :]
            for mesh, base, normals, joints, weights, morphs in surfaces:
                if key in packet["meshes"]:
                    mesh.GetVisibilityAttr().Set(UsdGeom.Tokens.inherited if state["visible"] else UsdGeom.Tokens.invisible, time)
                if not state["visible"]:
                    continue
                points = base
                if any(state["blends"]):
                    points = base.copy()
                    for strength, changes in zip(state["blends"], morphs):
                        if strength and changes.size:
                            points[changes[:,0].astype(np.intp)] += strength * changes[:,1:]
                skin = np.einsum("vk,vkij->vij", weights, transforms[joints])
                positions = (np.einsum("vij,vj->vi", skin[:,:,:3], points) + skin[:,:,3]) @ Z_UP.T
                frame = spaces[actor]
                positions = positions @ frame[:3,:3].T + frame[:3,3]
                normal = (np.einsum("vij,vj->vi", skin[:,:,:3], normals) @ Z_UP.T) @ frame[:3,:3].T
                normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1.e-12)
                set_points(mesh,positions,normal,time)
        line = np.array(packet["leash"], dtype=np.float32).reshape(-1,3) @ Z_UP.T
        self.leash.GetPointsAttr().Set(vec3_array(line), time)
        self.leash.GetCurveVertexCountsAttr().Set(Vt.IntArray([len(line)] if len(line) >= 2 else []), time)
        if len(line):
            self.leash.GetExtentAttr().Set(vec3_array([line.min(0)-.009,line.max(0)+.009]), time)


def bake(folder, source):
    data = json.loads((folder/"DOGWALK-characters.json").read_text())
    check_character_parts(data["parts"], source)
    textures = folder / "characters"
    textures.mkdir(exist_ok=True)
    for res in {s["texture"] for entry in data["parts"].values() for s in entry["surfaces"]}:
        path = source / res.removeprefix("res://")
        shutil.copyfile(path, textures / path.name)
    stage = Usd.Stage.CreateNew(str(folder / "DOGWALK-characters.usdc"))
    UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(stage.GetPrimAtPath("/World"))
    UsdGeom.SetStageMetersPerUnit(stage, 1.)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    models = CharacterModels(stage, data["parts"], author=True)
    models.update(data["initial"])
    stage.GetRootLayer().Save()
    print("Character meshes", len(data["parts"]), "vertices",
          sum(len(s["points"]) for part in data["parts"].values() for s in part["surfaces"]))


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    bake(here / "build", here / ".source")
