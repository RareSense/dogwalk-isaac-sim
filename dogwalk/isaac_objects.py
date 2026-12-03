"""Mirror released DOGWALK story objects in the active OpenUSD/PhysX session."""

import json
import math
from pathlib import Path

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, Vt


ITEMS = ("branch", "tennis_ball", "traffic_cone", "shovel")
Z_UP = np.array([[1., 0., 0.], [0., 0., -1.], [0., 1., 0.]])
BEAM_ANGLES = (-50, -25, 0, 25, 50)


def mount_camera(stage):
    sensor = UsdGeom.Camera.Define(stage, "/World/Rover/Base/FrontCamera")
    sensor.CreateHorizontalApertureAttr(36.)
    sensor.CreateVerticalApertureAttr(20.25)
    sensor.CreateFocalLengthAttr(20.25 / (2 * math.tan(math.radians(34.))))
    sensor.CreateClippingRangeAttr(Gf.Vec2f(.035, 160.))
    origin = Gf.Vec3d(.30, 0., .12)
    view = Gf.Matrix4d().SetLookAt(origin, origin + Gf.Vec3d(1, 0, 0), Gf.Vec3d(0, 0, 1))
    sensor.AddTransformOp().Set(view.GetInverse())
    sensor.GetPrim().CreateAttribute("dogwalk:resolution", Sdf.ValueTypeNames.Int2).Set(Gf.Vec2i(640, 360))
    sensor.GetPrim().CreateAttribute("dogwalk:rangeAnglesDegrees", Sdf.ValueTypeNames.IntArray).Set(BEAM_ANGLES)
    sensor.GetPrim().CreateAttribute("dogwalk:rangeLimitM", Sdf.ValueTypeNames.Float).Set(8.)


def place_in_clearing(stage):
    root = stage.GetPrimAtPath("/World/Rover")
    initial = stage.GetPrimAtPath("/World/Rover/Base").GetAttribute("xformOp:translate").Get()
    offset = Gf.Vec3d(-.65, -2.05, .13) - initial
    for prim in root.GetChildren():
        if prim.HasAPI(UsdPhysics.RigidBodyAPI):
            position = prim.GetAttribute("xformOp:translate")
            position.Set(position.Get() + offset)


def vec3_array(array):
    return Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(array, dtype=np.float32))


def usd_matrix(array):
    return Gf.Matrix4d(*array.T.ravel().tolist())


def z_up_transform(values):
    game = np.asarray(values, dtype=float).reshape(3, 4)
    result = np.eye(4)
    result[:3, :3] = Z_UP @ game[:, :3] @ Z_UP.T
    result[:3, 3] = Z_UP @ game[:, 3]
    return result


def rigid_pose(matrix):
    # Keep reflection and nonuniform scale in the shape. PhysX takes a proper rotation.
    u, _, v = np.linalg.svd(matrix[:3, :3])
    if np.linalg.det(u @ v) < 0:
        u[:, -1] *= -1
    rotation = u @ v
    quat = Gf.Matrix3d(*rotation.T.ravel().tolist()).ExtractRotation().GetQuat()
    pose = np.array([*matrix[:3, 3], *quat.GetImaginary(), quat.GetReal()], dtype=np.float32)
    return pose, rotation.T @ matrix[:3, :3]


def editable_root(stage, path):
    # Author only in the live session layer. Other references to these assets keep instancing.
    for ancestor in Sdf.Path(path).GetPrefixes():
        prim = stage.GetPrimAtPath(ancestor)
        if prim.IsInstance():
            prim.SetInstanceable(False)
    return stage.GetPrimAtPath(path)


def prepare_mesh(stage, path, data, material):
    mesh = UsdGeom.Mesh.Define(stage, path)
    points = np.array(data["points"])
    normals = np.array(data["normals"])
    indices = np.array(data["faces"], dtype=np.int32).reshape(-1, 3)
    triangles = points[indices]
    geometric = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    if np.sum(geometric * normals[indices].sum(axis=1)) < 0:
        indices = indices[:, [0, 2, 1]]
    mesh.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(np.ascontiguousarray(indices.ravel())))
    mesh.CreateFaceVertexCountsAttr(Vt.IntArray(len(indices), 3))
    mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
    mesh.CreateDoubleSidedAttr(True)
    mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    uv = np.array(data["uv"], dtype=np.float32)
    uv[:, 1] = 1 - uv[:, 1]
    UsdGeom.PrimvarsAPI(mesh).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray,
        UsdGeom.Tokens.vertex).Set(Vt.Vec2fArray.FromNumpy(np.ascontiguousarray(uv)))
    if material:
        UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(material)
    return mesh, points, normals, indices


class Part:
    def __init__(self, stage, key, original, surfaces, entry, root="/World", movable=False):
        group, name = key.split("/")
        self.root = UsdGeom.Xform.Define(stage, root + "/LiveObjects/" + key)
        self.transform = self.root.AddTransformOp()
        self.root.GetPrim().SetCustomDataByKey("dogwalkObject", group)
        self.surfaces = []
        self.body = None
        self.stretch = None
        self.bones = None
        self.center = None
        self.pose = None
        self.last_visibility = None
        UsdGeom.Imageable(original).CreateVisibilityAttr(UsdGeom.Tokens.invisible)
        if group in ITEMS or movable:
            self.body = UsdGeom.Xform.Define(stage, root + "/InteractionBodies/" + group + "__" + name)
            self.body.CreateVisibilityAttr(UsdGeom.Tokens.invisible)
            self.body.GetPrim().SetCustomDataByKey("dogwalkObject", group)
            self.body.AddTranslateOp()
            self.body.AddOrientOp()
            UsdPhysics.RigidBodyAPI.Apply(self.body.GetPrim()).CreateKinematicEnabledAttr(True)
        for i, data in enumerate(surfaces):
            source = original.GetChild("Mesh_" + str(i))
            if not source:
                raise ValueError(f"No material source for {key}, surface {i}")
            material = UsdShade.MaterialBindingAPI(source).ComputeBoundMaterial()[0]
            mesh, points, normals, faces = prepare_mesh(stage, self.root.GetPath().AppendChild(f"Surface_{i}"), data, material)
            hull = None
            if self.body:
                hull = UsdGeom.Mesh.Define(stage, self.body.GetPath().AppendChild(f"Hull_{i}"))
                hull.CreateFaceVertexCountsAttr(mesh.GetFaceVertexCountsAttr().Get())
                hull.CreateFaceVertexIndicesAttr(mesh.GetFaceVertexIndicesAttr().Get())
                hull.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
                UsdPhysics.CollisionAPI.Apply(hull.GetPrim())
                UsdPhysics.MeshCollisionAPI.Apply(hull.GetPrim()).CreateApproximationAttr("convexHull")
            joints = np.asarray(data["joints"]).reshape(len(points), -1) if "joints" in data else None
            weights = np.asarray(data["weights"]).reshape(len(points), -1) if joints is not None else None
            self.surfaces.append((mesh, hull, points, normals, joints, weights))
        self.update(entry)
        if self.body:
            x, y, z, qx, qy, qz, qw = self.pose.tolist()
            self.body.GetPrim().GetAttribute("xformOp:translate").Set(Gf.Vec3d(x, y, z))
            self.body.GetPrim().GetAttribute("xformOp:orient").Set(Gf.Quatf(qw, qx, qy, qz))

    def update(self, entry):
        matrix = z_up_transform(entry["m"])
        self.transform.Set(usd_matrix(matrix))
        self.pose, stretch = rigid_pose(matrix)
        visible = bool(entry["visible"] and np.linalg.norm(stretch) > .001)
        became_visible = visible and self.last_visibility is not True
        if visible != self.last_visibility:
            self.root.CreateVisibilityAttr(UsdGeom.Tokens.inherited if visible else UsdGeom.Tokens.invisible)
            for _, hull, *_ in self.surfaces:
                if hull:
                    UsdPhysics.CollisionAPI(hull.GetPrim()).CreateCollisionEnabledAttr(visible)
            self.last_visibility = visible
        bones = np.asarray(entry.get("bones", []), dtype=float).reshape(-1, 3, 4)
        changed = self.bones is None or not np.allclose(self.bones, bones, atol=1e-5, rtol=0)
        stretched = self.stretch is None or not np.allclose(self.stretch, stretch, atol=1e-5, rtol=0)
        if changed or (self.body and (stretched or became_visible)):
            bounds = []
            for mesh, hull, points, normals, joints, weights in self.surfaces:
                p, n = points, normals
                if joints is not None:
                    skin = np.einsum("vk,vkij->vij", weights, bones[joints])
                    p = np.einsum("vij,vj->vi", skin[:, :, :3], points) + skin[:, :, 3]
                    n = np.einsum("vij,vj->vi", skin[:, :, :3], normals)
                    n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
                p = p @ Z_UP.T
                if changed:
                    mesh.CreatePointsAttr(vec3_array(p))
                    mesh.CreateNormalsAttr(vec3_array(n @ Z_UP.T))
                    mesh.CreateExtentAttr(vec3_array([p.min(0), p.max(0)]))
                if hull and visible:
                    fitted = p @ stretch.T
                    hull.CreatePointsAttr(vec3_array(fitted))
                    hull.CreateExtentAttr(vec3_array([fitted.min(0), fitted.max(0)]))
                bounds.extend((p.min(0), p.max(0)))
            self.center = (np.min(bounds, axis=0) + np.max(bounds, axis=0)) / 2
            self.bones, self.stretch = bones, stretch
        self.world_center = matrix[:3, :3] @ self.center + matrix[:3, 3]


class WorldObjects:
    def __init__(self, stage, geometry_file, first, root="/World"):
        if root == "/World":
            mount_camera(stage)
        assets = json.loads(geometry_file.read_text(encoding="utf-8"))["parts"]
        if assets.keys() != first["parts"].keys():
            raise ValueError("The released game and the object geometry package have different meshes")
        paths = {name:"/World/" + name for name in ITEMS}
        for prim in stage.Traverse(Usd.TraverseInstanceProxies()):
            name = prim.GetName()
            if name.startswith("PR_fence_gate_"):
                paths["gate"] = str(prim.GetPath())
            elif name.startswith("PR_snowman_") and prim.GetCustomDataByKey("gameSource") == "assets/props/snowman/PR-snowman.gltf":
                paths["snowman"] = str(prim.GetPath())
        roots = {group:editable_root(stage, path) for group, path in paths.items()}
        self.parts = {}
        for key, surfaces in assets.items():
            group, name = key.split("/")
            source = next(p for p in roots[group].GetChildren() if p.GetName().rsplit("_", 1)[0] == name)
            self.parts[key] = Part(stage, key, source, surfaces, first["parts"][key], root)
        self.gate_colliders = {}
        for prim in Usd.PrimRange(roots["gate"]):
            if not prim.HasAPI(UsdPhysics.CollisionAPI):
                continue
            parent = prim.GetParent().GetName()
            for leaf in ("CLOSED", "OPEN"):
                if parent.startswith("COL_collision_primitive_" + leaf + "_"):
                    self.gate_colliders[leaf] = UsdPhysics.CollisionAPI(prim).CreateCollisionEnabledAttr()
        if self.gate_colliders.keys() != {"CLOSED", "OPEN"}:
            raise ValueError("Both original physical gate leaves are required")
        self.rays = [(Z_UP @ pos, Z_UP @ direction) for pos, direction in first["gate_rays"]]
        self.last_gate = None
        self.update(first)

    def update(self, frame):
        for key, entry in frame["parts"].items():
            self.parts[key].update(entry)
        if self.last_gate != frame["gate"][:2]:
            for leaf, enabled in zip(("CLOSED", "OPEN"), frame["gate"]):
                self.gate_colliders[leaf].Set(bool(enabled))
            self.last_gate = frame["gate"][:2]
        self.items = frame["items"]
        self.phase = frame["phase"]

    def physics_parts(self):
        return {key:part for key, part in self.parts.items() if part.body}

    def observe(self, query, base, attitude):
        hits = []
        for pos, direction in self.rays:
            ray = query.raycast_closest(tuple(pos), tuple(direction), .9)
            hits.append(str(ray.get("collision", "")))
        start, direction = self.rays[1]
        center = start + .45 * direction
        distance = float(np.dot(np.asarray(base) - center, direction))
        scan_origin = np.asarray(base) + attitude.Transform(Gf.Vec3d(.30, 0, .12))
        scan = []
        for angle in BEAM_ANGLES:
            a = math.radians(angle)
            ray_dir = attitude.Transform(Gf.Vec3d(math.cos(a), math.sin(a), 0))
            hit = query.raycast_closest(tuple(scan_origin), tuple(ray_dir), 8.)
            scan.append([round(float(hit["distance"]), 3), str(hit["collision"])] if hit.get("hit") else [None, ""])
        return {"phase":self.phase, "items":self.items, "gate_enabled":self.last_gate,
                "gate_blocked":any(hits), "gate_rays":hits, "rover_gate_offset_m":round(distance, 4),
                "rover_scan":scan, "mesh_centers":{key:np.round(part.world_center, 4).tolist()
                    for key, part in self.parts.items() if part.body}}


def write_opening_stage(folder):
    geometry = folder / "DOGWALK-interactions.json"
    initial = json.loads(geometry.read_text())["initial"]
    target = folder / "DOGWALK-interactive.usdc"
    stage = Usd.Stage.CreateNew(str(target))
    stage.GetRootLayer().subLayerPaths.append("./DOGWALK-rover.usda")
    stage.SetDefaultPrim(stage.GetPrimAtPath("/World"))
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.)
    stage.SetTimeCodesPerSecond(240)
    stage.SetFramesPerSecond(60)
    world = WorldObjects(stage, geometry, initial)
    place_in_clearing(stage)
    stage.GetRootLayer().Save()
    print(f"{target}: {len(world.parts)} released meshes, {len(world.physics_parts())} movable collision bodies")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Build a portable Isaac starting scene with released story props.")
    parser.add_argument("folder", type=Path, nargs="?", default=Path(__file__).resolve().parent / "build")
    write_opening_stage(parser.parse_args().folder.resolve())
