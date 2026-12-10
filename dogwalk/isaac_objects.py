"""Mirror released DOGWALK story objects in the active OpenUSD/PhysX session."""

import json
import math
from pathlib import Path

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, Vt

import robots

ITEMS = ("branch", "tennis_ball", "traffic_cone", "shovel")
Z_UP = np.array([[1., 0., 0.], [0., 0., -1.], [0., 1., 0.]])
BEAM_ANGLES = (-50, -25, 0, 25, 50)
# Where the robot's wheel axles start in the opening clearing (the original rover's base position).
CLEARING_AXLE_POINT = Gf.Vec3d(-.65, -2.05, .13)


def mount_camera(stage):
    """Forward RGB and depth camera with a five-beam range sensor, on whichever robot the stage carries."""
    robot = robots.on_stage(stage)
    sensor = UsdGeom.Camera.Define(stage, robot.camera)
    sensor.CreateHorizontalApertureAttr(36.)
    sensor.CreateVerticalApertureAttr(20.25)
    sensor.CreateFocalLengthAttr(20.25 / (2 * math.tan(math.radians(34.))))
    sensor.CreateClippingRangeAttr(Gf.Vec2f(.035, 160.))
    origin = Gf.Vec3d(*robot.camera_mount)
    view = Gf.Matrix4d().SetLookAt(origin, origin + Gf.Vec3d(1, 0, 0), Gf.Vec3d(0, 0, 1))
    sensor.AddTransformOp().Set(view.GetInverse())
    sensor.GetPrim().CreateAttribute("dogwalk:resolution", Sdf.ValueTypeNames.Int2).Set(Gf.Vec2i(640, 360))
    sensor.GetPrim().CreateAttribute("dogwalk:rangeAnglesDegrees", Sdf.ValueTypeNames.IntArray).Set(BEAM_ANGLES)
    sensor.GetPrim().CreateAttribute("dogwalk:rangeLimitM", Sdf.ValueTypeNames.Float).Set(8.)


def set_orientation(attribute, quat):
    """Set an orient xformOp attribute in its own precision (library robots use quatd, the rover quatf)."""
    value = Gf.Quatd(quat.GetReal(), Gf.Vec3d(quat.GetImaginary()))
    attribute.Set(value if attribute.GetTypeName() == Sdf.ValueTypeNames.Quatd else Gf.Quatf(value))


def move_robot(stage, offset):
    """Translate the robot before simulation starts. A robot referenced from a library moves through
    its root transform; the original rover's bodies each carry their own transform."""
    root = stage.GetPrimAtPath(robots.ROOT)
    translate = root.GetAttribute("xformOp:translate")
    if translate and translate.HasAuthoredValue():
        translate.Set(translate.Get() + offset)
        return
    for prim in root.GetChildren():
        if prim.HasAPI(UsdPhysics.RigidBodyAPI):
            position = prim.GetAttribute("xformOp:translate")
            position.Set(position.Get() + offset)


def place_in_clearing(stage):
    robot = robots.on_stage(stage)
    base = UsdGeom.Xformable(stage.GetPrimAtPath(robot.base)).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
    axle = base.Transform(Gf.Vec3d(0, 0, robot.axle_above_base_m))
    move_robot(stage, CLEARING_AXLE_POINT - axle)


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


def rigid_matrix(matrix):
    """The rotation and translation of a 4x4 (column-vector) matrix, without its stretch."""
    u, _, v = np.linalg.svd(matrix[:3, :3])
    if np.linalg.det(u @ v) < 0:
        u[:, -1] *= -1
    rigid = np.eye(4)
    rigid[:3, :3], rigid[:3, 3] = u @ v, matrix[:3, 3]
    return rigid


def follow_delta(release_leaf, sim_position, sim_quat_xyzw):
    """The transform carrying anything attached to the released leaf (its pose `release_leaf`, a 4x4) onto the
    simulated leaf (PhysX's position and x, y, z, w rotation): simulated rigid pose times the released one inverted."""
    x, y, z, w = (float(v) for v in sim_quat_xyzw)
    sim = np.eye(4)
    sim[:3, :3] = np.array(Gf.Matrix3d(Gf.Rotation(Gf.Quatd(w, x, y, z)))).T     # Gf is row-vector: transpose
    sim[:3, 3] = np.asarray(sim_position, float)
    return sim @ np.linalg.inv(rigid_matrix(release_leaf))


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


# The release mesh's COLOR_0 (paper wear in green, vertex alpha), which simulation/paper_materials.py gives the scene's
# own meshes and mdl/paper.mdl reads, as white where it is missing (Godot's default). A mirrored surface is built from
# the game's arrays, whose vertex order Godot's import changed, so it takes each vertex's colour from the scene mesh's
# vertex at the same local position and texture coordinate. Without them the gate wore to plain white paper (12-09).
VERTEX_COLOUR_PRIMVAR = "releaseVertexColor"


def vertex_match(source_points, source_st, points, st, source_normals=None, normals=None, tolerance=1e-4):
    """For each (point, st), the index of the source vertex with the same position and texture coordinate (within
    `tolerance` in each). Where several qualify, the one whose normal is closest, when both normals are given. None
    when any vertex has no such source vertex.
    Release meshes also have vertices that differ only in what the game's arrays leave out (a second texture
    coordinate): on the gate, 49 of its 2,932 coloured vertices then match several sources of different colour."""
    source = np.hstack([np.asarray(source_points, float), np.asarray(source_st, float)])
    wanted = np.hstack([np.asarray(points, float), np.asarray(st, float)])
    if len(source) == 0 or len(wanted) == 0:
        return None
    rank_by_normal = source_normals is not None and normals is not None
    if rank_by_normal:
        source_normals, normals = np.asarray(source_normals, float), np.asarray(normals, float)
    found = np.empty(len(wanted), dtype=np.int64)
    for start in range(0, len(wanted), 256):
        stop = start + 256
        error = np.abs(wanted[start:stop, None, :] - source[None, :, :]).max(axis=2)
        if (error.min(axis=1) > tolerance).any():
            return None
        score = error
        if rank_by_normal:
            score = np.abs(normals[start:stop, None, :] - source_normals[None, :, :]).max(axis=2)
            score[error > tolerance] = np.inf
        found[start:stop] = score.argmin(axis=1)
    return found


def copy_vertex_colours(source, mesh, points, normals=None) -> bool:
    """Give a mirrored `mesh` (prepare_mesh's, with local `points` and `normals`) the release vertex colours of
    `source`, the scene's mesh of the same surface. False, writing nothing, when the source has none or a vertex finds
    no match."""
    source_api = UsdGeom.PrimvarsAPI(source)
    colours = source_api.GetPrimvar(VERTEX_COLOUR_PRIMVAR)
    source_st = source_api.GetPrimvar("st")
    st = UsdGeom.PrimvarsAPI(mesh).GetPrimvar("st")
    if not (colours and colours.HasValue() and source_st and source_st.HasValue() and st and st.HasValue()):
        return False
    source_mesh = UsdGeom.Mesh(source)
    source_points = source_mesh.GetPointsAttr().Get()
    source_normals = source_mesh.GetNormalsAttr().Get()
    if source_normals is None or len(source_normals) != len(source_points) or normals is None:
        source_normals = normals = None
    match = vertex_match(source_points, source_st.ComputeFlattened(), points, st.ComputeFlattened(),
                         source_normals, normals)
    if match is None:
        return False
    values = np.asarray(colours.ComputeFlattened(), np.float32)[match]
    UsdGeom.PrimvarsAPI(mesh).CreatePrimvar(VERTEX_COLOUR_PRIMVAR, Sdf.ValueTypeNames.Float4Array,
                                            UsdGeom.Tokens.vertex).Set(Vt.Vec4fArray.FromNumpy(values))
    return True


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
        self.coloured_surfaces = 0   # surfaces given the release vertex colours (copy_vertex_colours)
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
            self.coloured_surfaces += copy_vertex_colours(source, mesh, points, normals)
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

    def update(self, entry, matrix=None):
        """Apply a released-game frame's entry; `matrix` (4x4, z up) overrides its transform."""
        matrix = z_up_transform(entry["m"]) if matrix is None else matrix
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
    """Mirror the released story objects. With physical_gate=True the gate leaf becomes a hinged rigid
    body (simulation/gate_mechanism.py): the game's gate state only latches or unlocks the hinge, and
    the physics decides how far the leaf swings, so a robot can block it. Under any root: the co-sim's
    /World, or the native player's /World/Gameplay."""

    GATE_LEAF = "gate/GEO_fence_gate"
    # Parts the release carries on its leaf. With a physical gate they ride on the simulated leaf instead: the lock
    # lever posed by the release's own (invisible) leaf floated beside the gate the robot held shut.
    ON_LEAF = ("gate/GEO_gate_lock",)

    def __init__(self, stage, geometry_file, first, root="/World", physical_gate=False):
        self.stage = stage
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
        self.physical_gate = physical_gate
        self.gate_leaf_path = root + "/LiveObjects/" + self.GATE_LEAF   # the leaf Part mirrors (or is, at /World)
        self.unlocked = None
        self.unlocked_at = None
        self.on_leaf = {}            # the latest release entry of each ON_LEAF part
        self.release_leaf = None
        if self.physical_gate:
            from simulation import gate_mechanism
            self.gate_mechanism = gate_mechanism
            # The latch stays a mirrored part; the leaf collides only as the released box, as in the gate trials.
            gate_mechanism.author(stage, move_latch=False, leaf_path=self.gate_leaf_path)
            for _, hull, *_ in self.parts[self.GATE_LEAF].surfaces:
                if hull:
                    UsdPhysics.CollisionAPI(hull.GetPrim()).CreateCollisionEnabledAttr(False)
        self.update(first)

    def update(self, frame, t=0.0):
        """Apply one released-game frame. `t` (simulated seconds) times the physical gate's unlocking."""
        delta = self.leaf_delta(frame) if self.physical_gate else None
        for key, entry in frame["parts"].items():
            if self.physical_gate and key == self.GATE_LEAF:
                continue  # the simulation owns the leaf's pose
            if self.physical_gate and key in self.ON_LEAF:
                self.on_leaf[key] = entry    # placed below, every frame
                continue
            self.parts[key].update(entry)
        if self.physical_gate:
            # Every frame, not only when the release sends the part (it sends what changed): the simulated leaf keeps
            # moving after the lever's own animation ends (film-gate-7b: the lever hung where the shut leaf had been).
            for key, entry in self.on_leaf.items():
                self.parts[key].update(entry, None if delta is None else delta @ z_up_transform(entry["m"]))
        if self.physical_gate:
            # The released game enables its "open" collider the moment Pinda starts opening the gate.
            unlocked = bool(frame["gate"][1])
            if unlocked != self.unlocked:
                self.gate_mechanism.set_unlocked(self.stage, unlocked)
                self.unlocked, self.unlocked_at = unlocked, (t if unlocked else None)
            self.last_gate = frame["gate"][:2]
        elif self.last_gate != frame["gate"][:2]:
            for leaf, enabled in zip(("CLOSED", "OPEN"), frame["gate"]):
                self.gate_colliders[leaf].Set(bool(enabled))
            self.last_gate = frame["gate"][:2]
        self.items = frame["items"]
        self.phase = frame["phase"]

    def leaf_delta(self, frame):
        """follow_delta for this frame from PhysX's leaf pose, or None before the leaf is simulated. The release sends
        only the parts that changed, so its leaf pose is the latest one it sent (film-gate-8 stopped on a frame
        without it)."""
        if self.GATE_LEAF in frame["parts"]:
            self.release_leaf = z_up_transform(frame["parts"][self.GATE_LEAF]["m"])
        if self.release_leaf is None:
            return None
        try:
            import omni.timeline
            from omni.physx import get_physx_interface
        except ImportError:
            return None
        if not omni.timeline.get_timeline_interface().is_playing():
            return None                                  # PhysX has no leaf body to report yet
        pose = get_physx_interface().get_rigidbody_transformation(self.gate_leaf_path)
        if not pose or not pose.get("ret_val"):
            return None
        return follow_delta(self.release_leaf, pose["position"], pose["rotation"])

    @property
    def coloured_surfaces(self):
        """How many mirrored surfaces carry the release vertex colours (copy_vertex_colours)."""
        return sum(part.coloured_surfaces for part in self.parts.values())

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
        scan_origin = np.asarray(base) + attitude.Transform(Gf.Vec3d(*robots.on_stage(self.stage).camera_mount))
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
