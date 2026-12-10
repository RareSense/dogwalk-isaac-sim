"""MAP-03: which of the stage's trigger volumes (the release's pass-through areas) a sphere touches.

PhysX scene queries never report trigger shapes, so the Isaac side of the contact grid (contact_grid.py) answers
this from the trigger shapes as they stand on the stage. game_regions.py authors every release Area3D shape as a
trigger below a region anchor whose customData `releaseRegionPath` names the release CollisionShape3D it
reproduces: a convex mesh (a box, a 16-sided cylinder, or one 3 cm thick triangle of a concave area) or a sphere.
A sphere touches a convex shape when its centre lies within its radius of the shape, which is the test PhysX
applies to a trigger's convex hull. Hits are reported as the release's Area3D path (the parent of that
CollisionShape3D), so they compare one to one with what the release's physics reports.

The test follows Godot's rules rather than PhysX's where they differ, because PhysX triggers cannot: a concave
area's triangle (game_regions authors it as a 3 cm slab on its front side) counts only when the sphere's centre is
in front of it, as Godot's concave shapes collide from their front faces only (map-03-contacts-8: 2,994 cells where
Pinda stood inside a snow mound and the slab still touched); a cylinder is the exact cylinder whose circle the
authored 32-gon's vertices lie on. So the native world judges area membership the release's way.

Triggers without that anchor are sensors the simulation adds (the creek's water volumes, the understorey touch
box); they have no release area to match and are only counted (`unanchored`). Shapes under `ignored` prefixes
(characters, moving props) and shapes with collision disabled are left out, as in the solid comparison.

    areas = TriggerAreas.from_stage(stage, ignored=contact_grid.IGNORED_PREFIXES)
    hits = areas.query(spheres)     # spheres: (N, 4) array of stage x, y, z and radius -> N sets of Area3D paths
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

TRIGGER_SCHEMA = "PhysxTriggerAPI"
ANCHOR_KEY = "releaseRegionPath"
CONVEX_TOLERANCE_M = 1e-4     # a vertex this far outside a face plane still counts as convex (float noise)
TOUCH_TOLERANCE_M = 1e-6
BUCKET_M = 2.0                # horizontal grid the query spheres are bucketed on


@dataclass
class ConvexShape:
    """A convex polytope in stage coordinates: its faces as polygons, with outward unit normals."""
    area: str
    polygons: list[np.ndarray]          # each (k, 3), vertices in the authored order
    normals: np.ndarray                 # (F, 3) unit normal of each polygon along its vertex order
    outward: np.ndarray                 # (F, 3) unit outward normal
    offsets: np.ndarray                 # (F,) outward plane offset: outward . x <= offset inside
    lo: np.ndarray
    hi: np.ndarray

    def distance(self, points: np.ndarray) -> np.ndarray:
        """Distance from each point (M, 3) to the solid shape: 0 inside, else to the nearest face."""
        out = np.zeros(len(points))
        beyond = points @ self.outward.T - self.offsets > TOUCH_TOLERANCE_M
        outside = beyond.any(1)
        if outside.any():
            q = points[outside]
            nearest = np.full(len(q), np.inf)
            for polygon, normal in zip(self.polygons, self.normals):
                nearest = np.minimum(nearest, polygon_distance(q, polygon, normal))
            out[outside] = nearest
        return out


@dataclass
class FaceShape:
    """One triangle of a release ConcavePolygonShape3D: touched only from its front side (Godot's one-sided faces)."""
    area: str
    triangle: np.ndarray        # (3, 3)
    front: np.ndarray           # unit normal of Godot's front face
    lo: np.ndarray = field(init=False)
    hi: np.ndarray = field(init=False)

    def __post_init__(self):
        self.lo, self.hi = self.triangle.min(0), self.triangle.max(0)
        order = np.cross(self.triangle, np.roll(self.triangle, -1, axis=0)).sum(0)
        self.order_normal = order / max(np.linalg.norm(order), 1e-12)

    def distance(self, points: np.ndarray) -> np.ndarray:
        distance = polygon_distance(points, self.triangle, self.order_normal)
        in_front = (points - self.triangle[0]) @ self.front >= 0.0
        return np.where(in_front, distance, np.inf)


@dataclass
class CylinderShape:
    """A release CylinderShape3D: the solid cylinder between two cap centres."""
    area: str
    bottom: np.ndarray
    top: np.ndarray
    radius: float
    lo: np.ndarray = field(init=False)
    hi: np.ndarray = field(init=False)

    def __post_init__(self):
        self.lo = np.minimum(self.bottom, self.top) - self.radius
        self.hi = np.maximum(self.bottom, self.top) + self.radius

    def distance(self, points: np.ndarray) -> np.ndarray:
        axis = self.top - self.bottom
        length = np.linalg.norm(axis)
        axis = axis / max(length, 1e-12)
        along = (points - self.bottom) @ axis
        radial = np.linalg.norm(points - self.bottom - along[:, None] * axis, axis=1)
        outside_radius = np.maximum(radial - self.radius, 0.0)
        outside_caps = np.maximum(np.maximum(-along, along - length), 0.0)
        return np.hypot(outside_radius, outside_caps)


@dataclass
class SphereShape:
    area: str
    centre: np.ndarray
    radius: float
    lo: np.ndarray = field(init=False)
    hi: np.ndarray = field(init=False)

    def __post_init__(self):
        self.lo, self.hi = self.centre - self.radius, self.centre + self.radius

    def distance(self, points: np.ndarray) -> np.ndarray:
        return np.maximum(np.linalg.norm(points - self.centre, axis=1) - self.radius, 0.0)


def polygon_distance(points: np.ndarray, polygon: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """Distance from each point (M, 3) to a convex planar polygon (k, 3) whose vertex order runs
    counter-clockwise around `normal`."""
    start = polygon
    edge = np.roll(polygon, -1, axis=0) - polygon                         # (k, 3)
    rel = points[:, None, :] - start[None, :, :]                          # (M, k, 3)
    inward = np.cross(normal, edge)                                       # points into the polygon from each edge
    inside = (np.einsum("mkj,kj->mk", rel, inward) >= -TOUCH_TOLERANCE_M).all(1)
    plane = np.abs(rel[:, 0, :] @ normal)
    length2 = np.maximum((edge * edge).sum(1), 1e-18)
    t = np.clip(np.einsum("mkj,kj->mk", rel, edge) / length2, 0.0, 1.0)  # (M, k)
    closest = start[None] + t[..., None] * edge[None]
    to_edges = np.linalg.norm(points[:, None, :] - closest, axis=2).min(1)
    return np.where(inside, plane, to_edges)


def convex_shape(area: str, points: np.ndarray, faces: list[list[int]]) -> ConvexShape | None:
    """A ConvexShape from stage-space vertices and faces, or None when the faces do not bound a convex solid."""
    centroid = points.mean(0)
    polygons, normals, outward, offsets = [], [], [], []
    for face in faces:
        polygon = points[face]
        normal = np.cross(polygon, np.roll(polygon, -1, axis=0)).sum(0)  # Newell: along the vertex order
        size = np.linalg.norm(normal)
        if size < 1e-12:
            continue                                                       # a degenerate face bounds nothing
        normal = normal / size
        out = normal if normal @ (polygon[0] - centroid) > 0 else -normal
        polygons.append(polygon)
        normals.append(normal)
        outward.append(out)
        offsets.append(out @ polygon[0])
    if len(polygons) < 4:
        return None
    outward, offsets = np.array(outward), np.array(offsets)
    if (points @ outward.T - offsets > CONVEX_TOLERANCE_M).any():
        return None                                                        # a vertex outside a face plane
    return ConvexShape(area, polygons, np.array(normals), outward, offsets, points.min(0), points.max(0))


def applied_schemas(prim) -> list[str]:
    """The prim's applied API schema names as authored (GetAppliedSchemas() leaves out PhysX's outside Isaac)."""
    schemas = prim.GetMetadata("apiSchemas")
    return list(schemas.ApplyOperations([])) if schemas else []


def release_area(prim) -> str | None:
    """The release Area3D a trigger reproduces: its region anchor's CollisionShape3D path, minus the shape node."""
    return release_anchor(prim)[0]


def release_anchor(prim) -> tuple[str | None, str | None]:
    """(release Area3D path, release shape class) from the trigger's region anchor, or (None, None)."""
    while prim and prim.GetPath().pathString != "/":
        shape_path = prim.GetCustomDataByKey(ANCHOR_KEY)
        if shape_path:
            return str(shape_path).rsplit("/", 1)[0], prim.GetCustomDataByKey("sourceShape")
        prim = prim.GetParent()
    return None, None


def _world_points(matrix, points) -> np.ndarray:
    m = np.array(matrix, dtype=float)                                     # USD: row vectors, p_world = p @ m
    return np.asarray(points, dtype=float) @ m[:3, :3] + m[3, :3]


class TriggerAreas:
    def __init__(self, shapes, counts: Counter | None = None):
        self.shapes = list(shapes)
        self.counts = counts or Counter(shapes=len(self.shapes))

    @classmethod
    def from_stage(cls, stage, ignored=()) -> "TriggerAreas":
        from pxr import Usd, UsdGeom, UsdPhysics
        cache = UsdGeom.XformCache(Usd.TimeCode.Default())
        shapes, counts = [], Counter()
        for prim in stage.Traverse():
            if TRIGGER_SCHEMA not in applied_schemas(prim):
                continue
            path = prim.GetPath().pathString
            if path.startswith(tuple(ignored)):
                counts["ignored"] += 1
                continue
            enabled = UsdPhysics.CollisionAPI(prim).GetCollisionEnabledAttr().Get()
            if enabled is False:
                counts["disabled"] += 1
                continue
            area, source = release_anchor(prim)
            if area is None:
                counts["unanchored"] += 1
                counts["unanchored " + "/".join(path.split("/")[:3])] += 1
                continue
            matrix = cache.GetLocalToWorldTransform(prim)
            shape = None
            if prim.IsA(UsdGeom.Mesh):
                mesh = UsdGeom.Mesh(prim)
                vertices = _world_points(matrix, mesh.GetPointsAttr().Get())
                face_sizes, indices = mesh.GetFaceVertexCountsAttr().Get(), list(mesh.GetFaceVertexIndicesAttr().Get())
                faces, at = [], 0
                for n in face_sizes:
                    faces.append(indices[at:at + n])
                    at += n
                if source == "ConcavePolygonShape3D" and len(vertices) == 6:
                    # game_regions: the triangle, then the same triangle moved 3 cm along Godot's front normal.
                    front = vertices[3] - vertices[0]
                    shape = FaceShape(area, vertices[:3].copy(), front / max(np.linalg.norm(front), 1e-12))
                    counts["one-sided faces"] += 1
                elif source == "CylinderShape3D" and len(vertices) % 2 == 0 and len(vertices) >= 16:
                    # game_regions: two rings of the circle's points, the bottom ring first.
                    ring = len(vertices) // 2
                    bottom, top = vertices[:ring].mean(0), vertices[ring:].mean(0)
                    radius = float(np.linalg.norm(vertices[:ring] - bottom, axis=1).mean())
                    shape = CylinderShape(area, bottom, top, radius)
                    counts["exact cylinders"] += 1
                else:
                    shape = convex_shape(area, vertices, faces)
                if shape is None:
                    counts["not convex"] += 1
                    continue
            elif prim.IsA(UsdGeom.Sphere):
                m = np.array(matrix, dtype=float)
                scale = np.linalg.norm(m[:3, :3], axis=1)
                if np.ptp(scale) > 1e-6 * scale.max():
                    counts["sphere scaled unevenly (largest axis used)"] += 1
                shape = SphereShape(area, m[3, :3].copy(), float(UsdGeom.Sphere(prim).GetRadiusAttr().Get()) * scale.max())
            elif prim.IsA(UsdGeom.Cube):
                half = float(UsdGeom.Cube(prim).GetSizeAttr().Get()) / 2.0
                corners = np.array([[x, y, z] for x in (-half, half) for y in (-half, half) for z in (-half, half)])
                faces = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [1, 5, 7, 3], [0, 2, 6, 4]]
                shape = convex_shape(area, _world_points(matrix, corners), faces)
            else:
                counts["unsupported " + prim.GetTypeName()] += 1
                continue
            shapes.append(shape)
        counts["shapes"] = len(shapes)
        counts["areas"] = len({s.area for s in shapes})
        return cls(shapes, counts)

    def query(self, spheres: np.ndarray) -> list[set[str]]:
        """For each sphere (N, 4: stage x, y, z, radius), the release Area3D paths whose triggers it touches.
        The spheres are bucketed on a horizontal grid, so each shape only tests the spheres around it."""
        spheres = np.asarray(spheres, dtype=float).reshape(-1, 4)
        found = [set() for _ in range(len(spheres))]
        if not len(spheres):
            return found
        keys = np.floor(spheres[:, :2] / BUCKET_M).astype(np.int64)
        order = np.lexsort((keys[:, 1], keys[:, 0]))
        cells, starts, sizes = np.unique(keys[order], axis=0, return_index=True, return_counts=True)
        buckets = {(int(kx), int(ky)): order[s:s + n] for (kx, ky), s, n in zip(cells, starts, sizes)}
        reach = spheres[:, 3].max()
        for shape in self.shapes:
            (x0, y0), (x1, y1) = (np.floor((shape.lo[:2] - reach) / BUCKET_M).astype(int),
                                  np.floor((shape.hi[:2] + reach) / BUCKET_M).astype(int))
            parts = [buckets[(kx, ky)] for kx in range(x0, x1 + 1) for ky in range(y0, y1 + 1) if (kx, ky) in buckets]
            if not parts:
                continue
            candidates = np.concatenate(parts)
            centres, radii = spheres[candidates, :3], spheres[candidates, 3]
            near = ((centres >= shape.lo - radii[:, None]) & (centres <= shape.hi + radii[:, None])).all(1)
            if not near.any():
                continue
            candidates, centres, radii = candidates[near], centres[near], radii[near]
            for index in candidates[shape.distance(centres) <= radii + TOUCH_TOLERANCE_M]:
                found[index].add(shape.area)
        return found
