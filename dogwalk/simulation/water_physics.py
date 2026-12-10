"""Water that behaves like water.

The release's creek is a painted surface whose texture flows (its material's V offset, `creek_v`); the characters
wade through it as the game animates them. For bodies the simulation moves (the robot, a physical gate leaf) the
native world adds the physics of water:
- buoyancy: Archimedes, RHO x G x the volume below the surface, upward at the centre of that volume;
- drag: quadratic, 0.5 x RHO x DRAG_COEFFICIENT x area x |v| v, against the body's velocity relative to the water;
- current: the water moves the way the release shows it moving. The texture's V offset per second, taken through
  the creek mesh's texture coordinates, gives each surface triangle a velocity in metres per second.

The water lies between the creek's surface and its visible bed (the release paints the bed about 0.7 m under the
surface mid-creek); without a bed under a point it is DEPTH_M deep, as world_physics.py extrudes the creek's
triggers. A body is sampled by points, each standing for a share of its collision shapes' volume (boxes from their
extents; a cylinder fills pi/4 of its box, a sphere pi/6). A point counts as submerged by the part of its slice
(`thickness`) that lies between the local surface and the bed.

In the release nothing ever enters the water: its characters walk on a flat support surface that runs over part of
the creek at ground level, and an invisible box (COL_creek_*) keeps them out. `creek_floor` gives Isaac bodies the
creek the release only paints: the bed and banks collide, and the support surface no longer covers the bed.

    creek_floor(stage)                                  # the bed and banks collide, the support surface opens
    surface = creek_surface(stage, WATER_MESHES, beds=creek_parts(stage)[0])
    surface.set_flow(v_per_second)                     # from the release's creek_v
    force, at = buoyancy_and_drag(surface, points, volumes, thickness, velocity)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

RHO = 1000.0                 # kg/m^3, the 'water' profile in world_physics.py
G = 9.81
DEPTH_M = 0.35               # world_physics.py extrudes the creek surface this far down
DRAG_COEFFICIENT = 1.0       # a bluff body
ANGULAR_DAMPING = 2.0        # N m s per rad/s per m^3 submerged: water resists spinning
FILL = {"Cube": 1.0, "Cylinder": np.pi / 4, "Capsule": np.pi / 4, "Sphere": np.pi / 6, "Mesh": 0.6}
CREEK = "/World/Environment/SL_world_creek_0"
SUPPORT = "/World/Ground/snow"          # the release's flat walking surface (role support_surface)
CUT_BELOW_M = 0.05                      # the support surface opens where the bed lies deeper than this below it


@dataclass
class WaterSurface:
    """The creek's surface triangles (N, 3, 3), their texture coordinates (N, 3, 2), the flow, and optionally the
    bed's triangles (M, 3, 3), which set the water's depth where they lie under it."""
    triangles: np.ndarray
    uv: np.ndarray
    flow_per_triangle: np.ndarray = None      # (N, 3) m/s, after set_flow
    bed: np.ndarray | None = field(default=None, repr=False)

    def __post_init__(self):
        self._bed = None if self.bed is None else WaterSurface(np.asarray(self.bed, float), np.zeros(np.shape(self.bed)[:2] + (2,)))
        self.triangles = np.asarray(self.triangles, float)
        self.uv = np.asarray(self.uv, float)
        self.flow_per_triangle = np.zeros((len(self.triangles), 3))
        self._uv_to_world = np.array([uv_jacobian_inverse(t, c) for t, c in zip(self.triangles, self.uv)])
        self._lo = self.triangles[:, :, :2].min(1)       # (N, 2) plan-view bounds of each triangle
        self._hi = self.triangles[:, :, :2].max(1)
        self._bounds = (self._lo.min(0), self._hi.max(0)) if len(self.triangles) else None

    def floor(self, points: np.ndarray, height: np.ndarray) -> np.ndarray:
        """The water's floor under each point: the bed where there is one, else DEPTH_M under the surface."""
        floor = height - DEPTH_M
        if self._bed is not None:
            index, bed_height, _ = self._bed.at(points)
            floor = np.where(index >= 0, bed_height, floor)
        return floor

    def set_flow(self, v_per_second: float) -> None:
        """The release's creek texture moves by `v_per_second` in V; each triangle's water moves with it."""
        self.flow_per_triangle = self._uv_to_world @ np.array([0.0, v_per_second])

    def at(self, points: np.ndarray):
        """For points (M, 3): index of the triangle above or below each (-1 if none), surface height, flow.

        Called for every body at every physics step, so the triangles under each point are found from their
        plan-view bounds all at once (robot-water-2 tested every triangle in a Python loop and ran at 1/6 speed)."""
        points = np.asarray(points, float)
        index = np.full(len(points), -1)
        height = np.full(len(points), np.nan)
        flow = np.zeros((len(points), 3))
        if self._bounds is None:
            return index, height, flow
        xy = points[:, :2]
        over = np.flatnonzero(((xy >= self._bounds[0]) & (xy <= self._bounds[1])).all(1))
        if not len(over):                                # dry land
            return index, height, flow
        # A body's points lie close together: the triangles under their common box, then every point against
        # every one of those at once (barycentric weights, P x K x 3).
        near = np.flatnonzero(((self._lo <= xy[over].max(0)) & (self._hi >= xy[over].min(0))).all(1))
        if not len(near):
            return index, height, flow
        tri = self.triangles[near]
        a = tri[:, 0, :2]
        edges = np.stack([tri[:, 1, :2] - a, tri[:, 2, :2] - a], axis=2)          # (K, 2, 2) columns b-a, c-a
        det = np.linalg.det(edges)
        usable = np.abs(det) > 1e-12
        inverse = np.zeros_like(edges)
        inverse[usable] = np.linalg.inv(edges[usable])
        st = np.einsum("kij,pkj->pki", inverse, xy[over][:, None, :] - a[None])   # (P, K, 2)
        w = np.concatenate([1.0 - st.sum(2, keepdims=True), st], axis=2)         # (P, K, 3)
        inside = (w >= -1e-9).all(2) & usable[None]
        has = inside.any(1)
        first = inside.argmax(1)                                                  # the first triangle under each point
        rows = over[has]
        index[rows] = near[first[has]]
        height[rows] = (w[has, first[has]] * tri[first[has], :, 2]).sum(1)
        flow[index >= 0] = self.flow_per_triangle[index[index >= 0]]
        return index, height, flow


class FlowClock:
    """The release's creek speed from its texture offset (`creek_v`, V units, wrapping at 1). The release steps
    that offset every 7 ticks (creek_flow.py) and the player sees it every few ticks, so frame-to-frame changes
    are zero or a whole step (robot-water-4: the current's push alternated between 0 and about 38 N). The speed
    is the slope of the unwrapped offset over the last WINDOW_TICKS instead."""
    WINDOW_TICKS = 120
    MIN_SPAN_TICKS = 21           # three of the release's steps before the first estimate

    def __init__(self):
        self.samples: list[tuple[int, float]] = []    # (tick, unwrapped offset)
        self.last_v = None

    def add(self, tick: int, v: float) -> float | None:
        """Record the offset seen at `tick`; return the speed in V units per second, or None until known."""
        if self.last_v is None:
            unwrapped = float(v)
        else:
            unwrapped = self.samples[-1][1] + ((v - self.last_v + 0.5) % 1.0 - 0.5)
        self.last_v = v
        if self.samples and tick <= self.samples[-1][0]:
            return None
        self.samples.append((tick, unwrapped))
        while self.samples[-1][0] - self.samples[0][0] > self.WINDOW_TICKS:
            self.samples.pop(0)
        span = self.samples[-1][0] - self.samples[0][0]
        if span < self.MIN_SPAN_TICKS:
            return None
        return (self.samples[-1][1] - self.samples[0][1]) / (span / 60.0)


def barycentric_xy(points: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """Barycentric weights (M, 3) of points (M, 2) in a triangle's plan view."""
    a, b, c = tri[:, :2]
    m = np.array([b - a, c - a]).T
    if abs(np.linalg.det(m)) < 1e-12:
        return np.full((len(points), 3), -1.0)
    st = np.linalg.solve(m, (points - a).T).T
    return np.column_stack([1.0 - st.sum(1), st])


def uv_jacobian_inverse(tri: np.ndarray, uv: np.ndarray) -> np.ndarray:
    """(3, 2): maps a velocity in texture space (du/dt, dv/dt) to the world velocity on the triangle's plane."""
    edges = np.array([tri[1] - tri[0], tri[2] - tri[0]]).T          # (3, 2) world edge vectors
    duv = np.array([uv[1] - uv[0], uv[2] - uv[0]]).T                # (2, 2) texture edge vectors
    if abs(np.linalg.det(duv)) < 1e-12:
        return np.zeros((3, 2))
    return edges @ np.linalg.inv(duv)                               # world per unit of texture


def submerged_share(height: np.ndarray, points: np.ndarray, thickness: float, floor: np.ndarray | None = None) -> np.ndarray:
    """Share (0..1) of each point's slice of `thickness` between the surface and the floor (default DEPTH_M below)."""
    z = points[:, 2]
    top = np.minimum(z + thickness / 2, height)
    bottom = np.maximum(z - thickness / 2, height - DEPTH_M if floor is None else floor)
    share = np.clip((top - bottom) / thickness, 0.0, 1.0)
    return np.where(np.isnan(height), 0.0, share)


def buoyancy_and_drag(surface: WaterSurface, points: np.ndarray, volumes: np.ndarray, thickness: float,
                      velocity: np.ndarray):
    """Force (3,) on a body sampled by `points` (M, 3) with `volumes` (M,), moving at `velocity` (3,), and the point
    to apply it at (the centre of the submerged volume); (zeros, None) when the body is dry."""
    index, height, flow = surface.at(points)
    share = submerged_share(height, points, thickness, surface.floor(points, height)) * (index >= 0)
    submerged = volumes * share
    total = float(submerged.sum())
    if total <= 0.0:
        return np.zeros(3), None
    centre = (points * submerged[:, None]).sum(0) / total
    current = (flow * submerged[:, None]).sum(0) / total
    relative = np.asarray(velocity, float) - current
    area = total ** (2.0 / 3.0)
    drag = -0.5 * RHO * DRAG_COEFFICIENT * area * np.linalg.norm(relative) * relative
    return np.array([0.0, 0.0, RHO * G * total]) + drag, centre


def sample_box(half: np.ndarray, per_axis: int = 3):
    """Points filling a box of half sizes `half` (3,), its centre at the origin, and each point's share of it."""
    steps = [(np.arange(per_axis) + 0.5) / per_axis * 2 - 1 for _ in range(3)]
    grid = np.stack(np.meshgrid(*steps, indexing="ij"), -1).reshape(-1, 3) * half
    return grid, np.full(len(grid), 1.0 / len(grid))


class WaterPhysics:
    """The water acting on the stage's simulated bodies, applied at every PhysX step (Kit only).

    bodies: rigid body prim paths. Their colliders are sampled once, in each body's own frame, from the stage as
    authored; each step the body's PhysX pose moves the samples, the velocity is the pose's change over the step."""

    PER_AXIS = 3

    def __init__(self, stage, bodies, surface: WaterSurface):
        from pxr import Usd, UsdGeom, UsdPhysics
        self.stage, self.surface = stage, surface
        cache = UsdGeom.XformCache(Usd.TimeCode.Default())
        self.samples = {}
        for path in bodies:
            body = stage.GetPrimAtPath(path)
            to_body = np.linalg.inv(np.array(cache.GetLocalToWorldTransform(body), float))
            points, volumes = [], []
            for prim in Usd.PrimRange(body):
                if not prim.HasAPI(UsdPhysics.CollisionAPI) or not prim.IsA(UsdGeom.Boundable):
                    continue
                extent = UsdGeom.Boundable(prim).ComputeExtent(Usd.TimeCode.Default())
                if not extent:
                    continue
                lo, hi = np.array(extent[0], float), np.array(extent[1], float)
                local, share = sample_box((hi - lo) / 2, self.PER_AXIS)
                local = local + (hi + lo) / 2
                m = np.array(cache.GetLocalToWorldTransform(prim), float) @ to_body   # collider -> body (row vectors)
                volume = np.prod(np.abs((hi - lo) * np.linalg.norm(m[:3, :3], axis=1))) * FILL.get(prim.GetTypeName(), 0.6)
                points.append(local @ m[:3, :3] + m[3, :3])
                volumes.append(share * volume)
            if points:
                self.samples[path] = (np.vstack(points), np.concatenate(volumes))
        self.previous = {}
        self.subscription = None
        self.forces = {}

    def start(self):
        from omni.physx import get_physx_interface
        self.subscription = get_physx_interface().subscribe_physics_step_events(self.step)

    def step(self, dt: float) -> None:
        from omni.physx import get_physx_interface, get_physx_simulation_interface
        from pxr import PhysicsSchemaTools, UsdUtils
        physx = get_physx_interface()
        stage_id = UsdUtils.StageCache.Get().GetId(self.stage).ToLongInt()
        for path, (local, volumes) in self.samples.items():
            pose = physx.get_rigidbody_transformation(path)
            if not pose or not pose.get("ret_val"):
                continue
            position = np.array(pose["position"], float)
            qx, qy, qz, qw = (float(v) for v in pose["rotation"])
            rotation = quaternion_matrix(qx, qy, qz, qw)
            points = local @ rotation.T + position
            previous = self.previous.get(path)
            velocity = (position - previous) / dt if previous is not None and dt > 0 else np.zeros(3)
            self.previous[path] = position
            thickness = 2 * np.abs(local[:, 2]).max() / self.PER_AXIS if len(local) else 0.1
            force, at = buoyancy_and_drag(self.surface, points, volumes, max(thickness, 1e-3), velocity)
            self.forces[path] = force
            if at is None:
                continue
            get_physx_simulation_interface().apply_force_at_pos(
                stage_id, PhysicsSchemaTools.sdfPathToInt(path), tuple(float(f) for f in force),
                tuple(float(a) for a in at), "Force")


def quaternion_matrix(x: float, y: float, z: float, w: float) -> np.ndarray:
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def world_triangles(prim, cache) -> np.ndarray:
    """A mesh prim's faces as world-space triangles (T, 3, 3), fan-triangulated."""
    from pxr import UsdGeom
    mesh = UsdGeom.Mesh(prim)
    m = np.array(cache.GetLocalToWorldTransform(prim), float)
    points = np.asarray(mesh.GetPointsAttr().Get(), float) @ m[:3, :3] + m[3, :3]
    indices = np.asarray(mesh.GetFaceVertexIndicesAttr().Get())
    triangles, at = [], 0
    for count in mesh.GetFaceVertexCountsAttr().Get():
        triangles += [points[[indices[at], indices[at + k], indices[at + k + 1]]] for k in range(1, count - 1)]
        at += count
    return np.array(triangles).reshape(-1, 3, 3)


def creek_parts(stage, creek: str = CREEK) -> tuple[list, list]:
    """The creek's visible bed and bank meshes (GEO_creek_<reach>_bed_*, GEO_creek_<reach>_snow_edge_*)."""
    from pxr import Usd, UsdGeom
    beds, banks = [], []
    root = stage.GetPrimAtPath(creek)
    for prim in (Usd.PrimRange(root) if root else []):
        name = prim.GetParent().GetName() if prim.GetParent() else ""
        if prim.IsA(UsdGeom.Mesh) and name.startswith("GEO_creek_"):
            if "_bed_" in name:
                beds.append(prim)
            elif "_snow_edge_" in name:
                banks.append(prim)
    return beds, banks


def cut_support(stage, creek: str = CREEK, support: str = SUPPORT, cut_below_m: float = CUT_BELOW_M):
    """The support surface's triangles (T, 3, 3) without the area over the creek's bed where the bed lies more than
    `cut_below_m` below it, and that area in square metres. Needs shapely: run on the Mac when the package is built
    (`bake`); the RTX's Isaac Python reads the result (robot-water-3: no shapely there)."""
    import shapely
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    from pxr import Usd, UsdGeom
    cache = UsdGeom.XformCache(Usd.TimeCode.Default())
    beds, _ = creek_parts(stage, creek)
    flat = world_triangles(stage.GetPrimAtPath(support), cache)
    ground = WaterSurface(flat, np.zeros(flat.shape[:2] + (2,)))
    bed = np.concatenate([world_triangles(b, cache) for b in beds]) if beds else np.zeros((0, 3, 3))
    centres = bed.mean(1) if len(bed) else np.zeros((0, 3))
    found, under, _ = ground.at(centres)
    deep = bed[(found >= 0) & (centres[:, 2] < under - cut_below_m)]
    hole = unary_union([Polygon(t[:, :2]) for t in deep if Polygon(t[:, :2]).area > 1e-9]).buffer(0)
    kept = []
    for tri in flat:
        piece = Polygon(tri[:, :2])
        if not piece.intersects(hole):
            kept.append(tri)
            continue
        normal = np.cross(tri[1] - tri[0], tri[2] - tri[0])
        if abs(normal[2]) < 1e-12:
            continue
        rest = piece.difference(hole)
        for part in getattr(rest, "geoms", [rest]):
            if part.geom_type != "Polygon" or part.area < 1e-6:
                continue
            for small in shapely.constrained_delaunay_triangles(part).geoms:
                xy = np.asarray(small.exterior.coords)[:3]
                z = tri[0, 2] - ((xy[:, 0] - tri[0, 0]) * normal[0] + (xy[:, 1] - tri[0, 1]) * normal[1]) / normal[2]
                kept.append(np.column_stack([xy, z]))
    kept = np.array(kept).reshape(-1, 3, 3)
    # Keep each triangle facing up, as the support surface does.
    flip = np.cross(kept[:, 1] - kept[:, 0], kept[:, 2] - kept[:, 0])[:, 2] < 0
    kept[flip] = kept[flip][:, [0, 2, 1]]
    return kept, float(hole.area)


def bake(scene: Path, out: Path) -> dict:
    """Write the cut support surface of a native scene (its pond-preview/DOGWALK-World.usda) to `out` (.npz)."""
    from pxr import Usd
    stage = Usd.Stage.Open(str(Path(scene) / "pond-preview/DOGWALK-World.usda"))
    triangles, opened = cut_support(stage)
    np.savez_compressed(out, support_cut=triangles.astype(np.float32), opened_m2=opened)
    return {"triangles": len(triangles), "opened_m2": round(opened, 1)}


def creek_floor(stage, creek: str = CREEK, support: str = SUPPORT, cut_below_m: float = CUT_BELOW_M,
                cut: np.ndarray | None = None) -> dict:
    """Let Isaac bodies into the creek the release only paints.
    In the stage's current edit target:
    - the visible bed and bank meshes become triangle-mesh colliders (the creek's stone and snow materials);
    - the support surface is replaced by a copy (`<support>Cut`) without the area over the bed where the bed lies more
      than `cut_below_m` below it, so a body in the creek rests on the bed, under the water. `cut`: those triangles
      as `bake` wrote them (data/creek-floor.npz); without it they are computed here (needs shapely).
    The invisible creek box stays: whether it should stop robots is still open. The release's characters are
    kinematic and never stand there, so the game is unaffected."""
    from pxr import Gf, UsdGeom, UsdPhysics, UsdShade
    beds, banks = creek_parts(stage, creek)
    for prim, material in [(b, "stone") for b in beds] + [(b, "snow") for b in banks]:
        UsdPhysics.CollisionAPI.Apply(prim)
        UsdPhysics.MeshCollisionAPI.Apply(prim).CreateApproximationAttr("none")
        found = stage.GetPrimAtPath(f"{creek}/SimMaterials/{material}")
        if found:
            UsdShade.MaterialBindingAPI.Apply(prim).Bind(UsdShade.Material(found), materialPurpose="physics")
    floor = stage.GetPrimAtPath(support)
    opened = None
    if cut is None:
        cut, opened = cut_support(stage, creek, support, cut_below_m)
    kept = np.asarray(cut, float).reshape(-1, 3, 3)
    mesh = UsdGeom.Mesh.Define(stage, support + "Cut")
    mesh.CreatePointsAttr([Gf.Vec3f(*v) for v in kept.reshape(-1, 3)])
    mesh.CreateFaceVertexCountsAttr([3] * len(kept))
    mesh.CreateFaceVertexIndicesAttr(list(range(3 * len(kept))))
    mesh.CreateVisibilityAttr(UsdGeom.Tokens.invisible)
    UsdPhysics.CollisionAPI.Apply(mesh.GetPrim())
    UsdPhysics.MeshCollisionAPI.Apply(mesh.GetPrim()).CreateApproximationAttr("none")
    binding = UsdShade.MaterialBindingAPI(floor).GetDirectBinding("physics").GetMaterial()
    if binding:
        UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(binding, materialPurpose="physics")
    mesh.GetPrim().SetCustomDataByKey("dogwalkPhysics", dict(floor.GetCustomDataByKey("dogwalkPhysics") or {}))
    UsdPhysics.CollisionAPI(floor).CreateCollisionEnabledAttr(False)
    return {"beds": len(beds), "banks": len(banks), "support_triangles": len(kept),
            "opened_m2": None if opened is None else round(opened, 1), "baked": opened is None}


def creek_surface(stage, meshes, beds=()) -> WaterSurface:
    """The creek's water surface triangles and texture coordinates from the stage (creek_flow.WATER_MESHES), with the
    visible bed under it (creek_parts) setting its depth."""
    from pxr import Usd, UsdGeom
    cache = UsdGeom.XformCache(Usd.TimeCode.Default())
    triangles, uvs = [], []
    for path in meshes:
        prim = stage.GetPrimAtPath(path)
        mesh = UsdGeom.Mesh(prim)
        m = np.array(cache.GetLocalToWorldTransform(prim), float)
        points = np.asarray(mesh.GetPointsAttr().Get(), float) @ m[:3, :3] + m[3, :3]
        counts, indices = mesh.GetFaceVertexCountsAttr().Get(), np.asarray(mesh.GetFaceVertexIndicesAttr().Get())
        st = UsdGeom.PrimvarsAPI(prim).GetPrimvar("st")
        values = np.asarray(st.Get(), float)
        st_indices = np.asarray(st.GetIndices()) if st.IsIndexed() else None
        face_varying = st.GetInterpolation() == UsdGeom.Tokens.faceVarying
        at = 0
        for count in counts:
            corners = list(range(at, at + count))
            for k in range(1, count - 1):                                # fan-triangulate
                fv = [corners[0], corners[k], corners[k + 1]]
                vertices = indices[fv]
                keys = fv if face_varying else vertices
                if st_indices is not None:
                    keys = st_indices[keys]
                triangles.append(points[vertices])
                uvs.append(values[keys])
            at += count
    bed = np.concatenate([world_triangles(prim, cache) for prim in beds]) if len(beds) else None
    return WaterSurface(np.array(triangles), np.array(uvs), bed=bed)
