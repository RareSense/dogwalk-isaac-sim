"""MAP-03, static part: every pass-through area of the release is a trigger on the stage, with the same shape.

    python simulation/check_trigger_regions.py [<release-regions.jsonl> <DOGWALK-game-regions.usdc>] [--json <out>]

capture_regions.gd exports every CollisionShape3D under the release's world (release-regions.jsonl), and
game_regions.py authors each Area3D shape as a trigger below an anchor whose customData `releaseRegionPath` names
it. This reads both files (no game or Isaac) and checks every release Area3D shape: a trigger exists, its collision
is enabled exactly when the release shape is, and its geometry matches the release's within TOLERANCE_M (box and
cylinder vertices, the sphere's centre and radius, each non-degenerate triangle of a concave area as a 3 cm
slab on its front side). Areas on moving objects (pickups, the child) are authored in their parent's frame, so this leaves them to
the contact grid (contact_grid.py), which also covers what a file check cannot: the release's collision layers.
Defaults are the build's own files (build/world-physics/release-regions.jsonl, build/native-scene).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
REGIONS = ROOT / "build" / "world-physics" / "release-regions.jsonl"
STAGE = ROOT / "build" / "native-scene" / "DOGWALK-game-regions.usdc"
TOLERANCE_M = 1e-3
SLAB_M = .03                             # game_regions.py: each concave triangle becomes a 3 cm slab on its front
Z_UP = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=float)   # as game_world.Z_UP
CUBE = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)])
SIDES = 32
RINGS = np.array([[math.cos(2 * math.pi * i / SIDES), y, math.sin(2 * math.pi * i / SIDES)]
                  for y in (-.5, .5) for i in range(SIDES)])


def moving(path: str) -> bool:
    """Areas game_regions.py places on a moving prim (pickup items, the child) rather than in world space."""
    return "/Items/" in path or "/Player/" in path


def matrix(row: dict) -> np.ndarray:
    """The release shape's world transform on the stage (Z up), as game_regions.py builds it."""
    m = np.eye(4)
    m[:3, :] = np.asarray(row["m"], dtype=float).reshape(3, 4)
    return Z_UP @ m


def expected(row: dict) -> dict:
    """What game_regions.py should have authored for one release shape: child name -> world vertices (convex) or
    ("sphere", centre, radius)."""
    m = matrix(row)
    to_world = lambda points: points @ m[:3, :3].T + m[:3, 3]
    shape = row["shape"]
    if shape == "BoxShape3D":
        return {"Shape": to_world(CUBE * row["size"])}
    if shape == "CylinderShape3D":
        return {"Shape": to_world(RINGS * [row["radius"], row["height"], row["radius"]])}
    if shape == "SphereShape3D":
        scale = np.linalg.norm(m[:3, :3], axis=0).max()
        return {"Shape": ("sphere", m[:3, 3], row["radius"] * scale)}
    if shape == "ConcavePolygonShape3D":
        faces = {}
        for i, tri in enumerate(to_world(np.array(row["points"], dtype=float)).reshape(-1, 3, 3)):
            front = np.cross(tri[0] - tri[2], tri[0] - tri[1])      # Godot's front face (Face3 plane)
            length = np.linalg.norm(front)
            if length >= 1e-8:
                faces[f"Face_{i}"] = np.vstack([tri, tri + SLAB_M * front / length])
        return faces
    raise ValueError(f"unknown shape {shape}")


def authored(anchor, cache) -> dict:
    """The anchor's trigger shapes as they stand: child name -> (world vertices or sphere, collision enabled)."""
    from pxr import UsdGeom, UsdPhysics
    shapes = {}
    for child in anchor.GetChildren():
        m = np.array(cache.GetLocalToWorldTransform(child), dtype=float)   # row vectors: p_world = p @ m
        if child.IsA(UsdGeom.Mesh):
            geometry = np.asarray(UsdGeom.Mesh(child).GetPointsAttr().Get(), dtype=float) @ m[:3, :3] + m[3, :3]
        elif child.IsA(UsdGeom.Sphere):
            scale = np.linalg.norm(m[:3, :3], axis=1).max()
            geometry = ("sphere", m[3, :3], float(UsdGeom.Sphere(child).GetRadiusAttr().Get()) * scale)
        else:
            continue
        enabled = UsdPhysics.CollisionAPI(child).GetCollisionEnabledAttr().Get()
        shapes[child.GetName()] = (geometry, enabled is not False)
    return shapes


def error(want, have) -> float:
    """Largest distance between matching vertices, or between sphere centres plus the radius difference."""
    if isinstance(want, tuple) != isinstance(have, tuple):
        return math.inf
    if isinstance(want, tuple):
        return float(np.linalg.norm(want[1] - have[1]) + abs(want[2] - have[2]))
    if want.shape != have.shape:
        return math.inf
    return float(np.abs(want - have).max())


def check(rows: list[dict], stage) -> dict:
    from pxr import Usd, UsdGeom
    cache = UsdGeom.XformCache(Usd.TimeCode.Default())
    anchors = {}
    for prim in stage.Traverse():
        shape_path = prim.GetCustomDataByKey("releaseRegionPath")
        if shape_path:
            anchors[str(shape_path)] = prim
    tally, problems, worst = Counter(), [], []
    areas = [row for row in rows if row["owner_type"] == "Area3D"]
    for row in areas:
        path = row["path"]
        if moving(path):
            tally["moving, left to the contact grid"] += 1
            continue
        tally["checked"] += 1
        anchor = anchors.get(path)
        if anchor is None:
            tally["missing"] += 1
            problems.append({"path": path, "problem": "no trigger"})
            continue
        want, have = expected(row), authored(anchor, cache)
        if set(want) != set(have):
            tally["different shape count"] += 1
            problems.append({"path": path, "problem": "shapes", "expected": len(want), "authored": len(have)})
            continue
        largest = max((error(want[name], have[name][0]) for name in want), default=0.0)
        worst.append((largest, path))
        enabled = {have[name][1] for name in have}
        if largest > TOLERANCE_M:
            tally["geometry off"] += 1
            problems.append({"path": path, "problem": "geometry", "error_m": round(largest, 6)})
        elif enabled != {not row["disabled"]}:
            tally["enabled differs"] += 1
            problems.append({"path": path, "problem": "enabled", "release_disabled": row["disabled"]})
        else:
            tally["match"] += 1
    exported = {row["path"] for row in areas}
    extra = sorted(path for path in anchors if path not in exported)
    worst.sort(reverse=True)
    return {"area_shapes": len(areas), "checked": tally.pop("checked", 0), "match": tally.pop("match", 0),
            **dict(tally), "triggers_without_a_release_shape": len(extra),
            "largest_error_m": round(worst[0][0], 6) if worst else None,
            "largest_errors": [{"path": p, "error_m": round(e, 6)} for e, p in worst[:10]],
            "problems": problems[:400], "extra": extra[:100]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", type=Path, help="release-regions.jsonl and DOGWALK-game-regions.usdc")
    parser.add_argument("--json", type=Path, help="write the full result here")
    args = parser.parse_args()
    if len(args.files) not in (0, 2):
        parser.error("give both files or neither")
    regions, stage_file = args.files or (REGIONS, STAGE)
    from pxr import Usd
    rows = [json.loads(line) for line in regions.read_text(encoding="utf-8").splitlines() if line.strip()]
    result = check(rows, Usd.Stage.Open(str(stage_file)))
    if args.json:
        args.json.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in ("problems", "extra", "largest_errors")}, indent=1))
    return 0 if result.get("match", 0) == result.get("checked", 0) else 1


if __name__ == "__main__":
    sys.exit(main())
