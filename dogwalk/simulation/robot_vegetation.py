"""Bushes stop a robot before their leaves.

The release gives each bush a small collider inside its paper foliage (COL-bush_small_001 and the like). The child's
capsule stops at it, and from the game's high camera her overlap with the leaves does not show. A robot filmed at its
own height drove 2.2 m into a bush and stopped 0.81 m from its centre, deep inside the leaves (film-bush-1). A cylinder
at 80% of the art's smaller half-width (film-bush-7) still left the robot's front under the leaf tips, which reads as
driving through the bush.

`add_bush_outlines` gives every bush of the level an extra static collider: the convex footprint of all of the bush's
geometry seen from above, as an upright prism from the art's lowest to its highest point. No part of the art reaches
outside it, so a robot stops before the outermost leaf (the paper cards' transparent corners can leave a small gap).
The release hides loose props inside bushes (FallenLog_03, _06, _07 among others): each footprint has a filtered pair
with every loose dynamic body in or next to it, so it never shoves them (film-bush-9 stalled while it did). A robot-only
collision group (an inverted group filter) was tried first and let the robot through (film-bush-10). The game's
characters are kinematic and meet no static collider. The prisms are guides: never rendered.
"""
from __future__ import annotations

import re

import numpy as np

ROOT = "/World/Gameplay/BushOutlines"
# The release's plant art: bushes (LI_bush_small_001, LI_bushlet_branched_001), reeds and grass clumps, as
# a robot among the pond's reeds showed. The game's characters walk
# through reeds and grass; footprints are static, so they still do, and only dynamic bodies (the robot) meet them.
PLANT_NAME = re.compile(r"^LI[_-](bush|reed|grass)", re.IGNORECASE)
BUSH_NAME = PLANT_NAME                                    # the name used before reeds and grass were included
REACH_M = (0.15, 3.0)          # a footprint whose farthest point from its centre is outside this is not one plant


def hull_2d(points) -> np.ndarray:
    """Convex hull of 2-D points (N x 2), counter-clockwise, without repeating the first point (Andrew's monotone
    chain). Points on an edge are dropped."""
    pts = np.unique(np.asarray(points, float).reshape(-1, 2), axis=0)
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    def chain(sequence):
        kept = []
        for p in sequence:
            while len(kept) >= 2 and cross(kept[-2], kept[-1], p) <= 0:
                kept.pop()
            kept.append(p)
        return kept

    lower, upper = chain(pts), chain(pts[::-1])
    return np.array(lower[:-1] + upper[:-1])


def prism(hull, z0: float, z1: float) -> tuple[list, list, list]:
    """A closed upright prism over a counter-clockwise polygon: (points, face vertex counts, face vertex indices),
    every face wound to face outwards."""
    n = len(hull)
    points = [(float(x), float(y), z0) for x, y in hull] + [(float(x), float(y), z1) for x, y in hull]
    counts = [n, n] + [4] * n
    indices = list(range(n - 1, -1, -1)) + list(range(n, 2 * n))          # bottom faces down, top faces up
    for k in range(n):
        j = (k + 1) % n
        indices += [k, j, n + j, n + k]
    return points, counts, indices


def footprint(hull) -> tuple[tuple[float, float], float]:
    """(centre, reach): the mean of the hull's corners and the distance to its farthest corner."""
    hull = np.asarray(hull, float)
    centre = hull.mean(axis=0)
    return (float(centre[0]), float(centre[1])), float(np.linalg.norm(hull - centre, axis=1).max())


def art_points(prim, cache=None) -> np.ndarray:
    """World positions (N x 3) of the art under `prim`, inside instances too: every mesh's points, and the bounding
    box corners of any other shape (cubes, spheres, cards made of primitives)."""
    from pxr import Usd, UsdGeom
    cache = cache or UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    found = []
    for part in Usd.PrimRange(prim, Usd.TraverseInstanceProxies()):
        if part.IsA(UsdGeom.Mesh):
            local = UsdGeom.Mesh(part).GetPointsAttr().Get()
            if local:
                m = np.array(UsdGeom.Xformable(part).ComputeLocalToWorldTransform(Usd.TimeCode.Default()), float)
                found.append(np.asarray(local, float) @ m[:3, :3] + m[3, :3])   # USD matrices act on row vectors
        elif part.IsA(UsdGeom.Gprim):
            box = cache.ComputeWorldBound(part).ComputeAlignedRange()
            if not box.IsEmpty():
                lo, hi = np.array(box.GetMin()), np.array(box.GetMax())
                found.append(np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]))
    return np.concatenate(found) if found else np.zeros((0, 3))


SPARE_MARGIN_M = 0.6            # loose props this close to a footprint are spared by it (filtered pairs)


def inside(hull, point, margin: float = 0.0) -> bool:
    """Whether a 2-D point lies inside a counter-clockwise convex polygon grown by `margin`."""
    hull = np.asarray(hull, float)
    x, y = point
    for (ax, ay), (bx, by) in zip(hull, np.roll(hull, -1, axis=0)):
        edge = np.hypot(bx - ax, by - ay)
        if edge > 0 and ((bx - ax) * (y - ay) - (by - ay) * (x - ax)) / edge < -margin:
            return False
    return True


def loose_bodies(stage, robot_root: str | None) -> list[tuple[str, tuple[float, float, float]]]:
    """Dynamic rigid bodies of the stage outside `robot_root`: (path, world position)."""
    from pxr import Usd, UsdGeom, UsdPhysics
    found = []
    for prim in stage.Traverse():
        if not prim.HasAPI(UsdPhysics.RigidBodyAPI):
            continue
        path = str(prim.GetPath())
        if robot_root and (path == robot_root or path.startswith(robot_root + "/")):
            continue
        if UsdPhysics.RigidBodyAPI(prim).GetKinematicEnabledAttr().Get():
            continue
        m = UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        found.append((path, tuple(m.ExtractTranslation())))
    return found


def add_bush_outlines(stage, robot_root: str | None = None) -> list[dict]:
    """Add the footprint colliders under ROOT (the stage's current edit target). Loose dynamic bodies lying in or
    within SPARE_MARGIN_M of a footprint (the release hides props and story items in bushes) get a filtered pair with
    it, so it never shoves them; the robot (under `robot_root`) and everything else meet it. One record per bush."""
    from pxr import Usd, UsdGeom, UsdPhysics, Vt
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    UsdGeom.Scope.Define(stage, ROOT)
    added, loose = [], loose_bodies(stage, robot_root)
    prims = iter(Usd.PrimRange.Stage(stage))
    for prim in prims:
        if not PLANT_NAME.match(prim.GetName()):
            continue
        prims.PruneChildren()                                   # one footprint per plant, not per part of it
        points = art_points(prim, cache)
        if len(points) < 3:
            continue
        hull = hull_2d(points[:, :2])
        if len(hull) < 3:
            continue
        centre, reach = footprint(hull)
        z0, z1 = float(points[:, 2].min()), float(points[:, 2].max())
        if not REACH_M[0] <= reach <= REACH_M[1] or z1 <= z0:
            continue
        vertices, counts, indices = prism(hull, z0, z1)
        mesh = UsdGeom.Mesh.Define(stage, f"{ROOT}/Footprint_{len(added):04d}")
        mesh.CreatePointsAttr(Vt.Vec3fArray(vertices))
        mesh.CreateFaceVertexCountsAttr(Vt.IntArray(counts))
        mesh.CreateFaceVertexIndicesAttr(Vt.IntArray(indices))
        mesh.CreatePurposeAttr(UsdGeom.Tokens.guide)
        UsdPhysics.CollisionAPI.Apply(mesh.GetPrim())
        UsdPhysics.MeshCollisionAPI.Apply(mesh.GetPrim()).CreateApproximationAttr(UsdPhysics.Tokens.convexHull)
        spared = [path for path, (x, y, z) in loose
                  if z0 - SPARE_MARGIN_M <= z <= z1 + SPARE_MARGIN_M and inside(hull, (x, y), SPARE_MARGIN_M)]
        if spared:
            UsdPhysics.FilteredPairsAPI.Apply(mesh.GetPrim()).CreateFilteredPairsRel().SetTargets(spared)
        added.append({"art": str(prim.GetPath()), "centre": [round(v, 3) for v in centre], "reach_m": round(reach, 3),
                      "height_m": round(z1 - z0, 3), "hull_points": len(hull), "spared": spared})
    return added
