"""Index the native stage's colliders whose collision role differs from the release (checklist MAP-03, limit M2).

    python simulation/build_collision_roles.py [--scene build/native-scene] [--source .source] [--out data file]

The release creates collision shapes only for glTF nodes tagged `collision_info`
(addons/blender_studio_gltf_import/gltf_import_script.gd); visual meshes never collide. The native
build (world_physics.author_asset) differs in two ways measured by contacts-1 on 4 Dec 2026 (Child
89.5%, Dog 92.2% agreement):
- it gives many visual meshes contact (role mesh_contact), such as the snowy stone-wall skins:
  about 1,900 cells where only Isaac blocks;
- it switched off the release's collision primitives of boulders and stone plateaus in favour of
  their visual skins: about 500 cells where only the release blocks.

This writes, per asset layer (assets/<file>.usdc), the prims to change, for collision_roles.apply:
- no_collision: visual meshes with native contact that the release never collides with;
- collide: release collision shapes the native build switched off;
- solid: release collision shapes the native build made triggers (bushes: solid StaticBody3D in the release);
- layers: the release's collision layer bits of the asset's body, set by its obstacle script
  (CollisionEntity.init_collision_layers: trees, stone walls and generic obstacles on 7, rocks, snow and
  tripping hazards on 5, bushes on 6), else Godot's default layer 1. Each character's mask (Pinda 631, the
  dog 587) decides what stops it: bushes and rocks stop Pinda, and the dog passes them. contact_grid.py
  compares per character with these bits.

- hull: the release's own convex hulls (`--release-collisions`, measured from the running game by
  simulation/measure/collision_reference.gd). Godot's importer simplifies a convex collision mesh to 32 points
  (create_convex_collision(true, true)); PhysX building its hull from the source mesh made a different shape, the
  stone walls' share of MAP-03's remaining differences. Per asset: the hull's points in the collider's own frame and
  triangles over them (PhysX cooks the hull from the points; the triangles keep the mesh valid).

Kept as built, because they are added simulation properties: logs, fireplace pieces, fence planks and
the gate (movable or jointed bodies), and the trigger regions the native build added (plant touch
regions, creek water volumes).

The level boundary (SL-world-utility, a concave mesh) stays solid. Its scene file names an Area3D, but
the release's own contact grid (contacts-2) reports it as a solid body. Godot's concave shapes collide
from their front faces only, while PhysX triangle meshes collide from both sides. So cells just behind
the boundary walls (outside the playable map) remain the one known difference there.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

import numpy as np
from pxr import Usd, UsdPhysics

ROOT = Path(__file__).resolve().parents[1]
# Families whose release collision primitives the native build replaced on purpose (movable or jointed
# bodies). Their primitives stay off, and their surfaces keep contact.
KEPT_FAMILIES = {"fireplace", "fence_gate"}
KEPT_NAMES = ("LI-log_", "LI-fence_plank")
# Families whose primitives were swapped for their visual skins only to follow the visible shape.
RESTORED_FAMILIES = {"boulders", "stone_plateaus"}
LAYER_SCRIPT = re.compile(r"target_collision_layers\s*:\s*PackedInt32Array\s*=\s*\[([^\]]*)\]")


def release_layers(source: Path, gltf: str) -> int:
    """The release's collision layer bits for this asset's body: its scene's obstacle script sets them
    (CollisionEntity.init_collision_layers), else Godot's default, layer 1."""
    scene = (source / gltf).with_suffix(".tscn")
    if scene.is_file():
        script = re.search(r'\[ext_resource type="Script"[^\]]*path="res://([^"]+\.gd)"', scene.read_text(encoding="utf-8"))
        if script and (source / script[1]).is_file():
            found = LAYER_SCRIPT.search((source / script[1]).read_text(encoding="utf-8"))
            if found:
                return sum(1 << (int(n) - 1) for n in found[1].split(",") if n.strip())
    return 1


def node_index(prim) -> int | None:
    """The glTF node a collider prim came from: export_world names node prims <name>_<index>, with the
    mesh or primitive shape as a child (Mesh_<k>, Shape)."""
    for name in (prim.GetName(), prim.GetParent().GetName()):
        match = re.search(r"_(\d+)$", name)
        if match and not name.startswith("Mesh_"):
            return int(match[1])
    return None



def asset_changes(layer_file: Path, source: Path) -> dict:
    stage = Usd.Stage.Open(str(layer_file))
    root = stage.GetDefaultPrim()
    gltf = root.GetCustomDataByKey("gameSource") if root else None
    if not gltf or not str(gltf).endswith(".gltf") or not (source / gltf).is_file():
        return {}
    nodes = json.loads((source / gltf).read_text(encoding="utf-8")).get("nodes", [])
    tagged = {i for i, node in enumerate(nodes) if node.get("extras", {}).get("collision_info")}
    family = Path(gltf).parts[2]
    kept = family in KEPT_FAMILIES or any(name in gltf for name in KEPT_NAMES)
    changes: dict[str, list[str]] = {"no_collision": [], "collide": [], "solid": []}
    colliders = 0
    for prim in Usd.PrimRange(root):
        if not prim.HasAPI(UsdPhysics.CollisionAPI):
            continue
        colliders += 1
        index = node_index(prim)
        enabled = prim.GetAttribute("physics:collisionEnabled").Get() is not False
        role = (prim.GetCustomDataByKey("dogwalkPhysics") or {}).get("role")
        path = str(prim.GetPath())
        if index in tagged:
            if not enabled and role == "replaced_proxy" and family in RESTORED_FAMILIES:
                changes["collide"].append(path)
            elif family == "bushes" and "PhysxTriggerAPI" in applied_schemas(prim):
                changes["solid"].append(path)
        elif enabled and role == "mesh_contact" and not kept:
            changes["no_collision"].append(path)
    result = {key: paths for key, paths in changes.items() if paths}
    if colliders:
        result["layers"] = release_layers(source, gltf)
    return result


def applied_schemas(prim) -> list[str]:
    """The prim's applied API schema names as authored. GetAppliedSchemas() leaves out schemas this USD
    build does not know, such as PhysX's own (PhysxTriggerAPI) outside Isaac."""
    schemas = prim.GetMetadata("apiSchemas")
    return list(schemas.ApplyOperations([])) if schemas else []


Z_UP = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])   # Godot (x, y, z) -> the stage (x, -z, y)


def hull_faces(points: np.ndarray) -> list[list[int]]:
    """Triangles of the convex hull of a few points (PhysX only needs the points; these keep the mesh valid): every
    triangle with all other points on one side, wound outwards."""
    points = np.asarray(points, float)
    centre = points.mean(0)
    scale = max(float(np.ptp(points, 0).max()), 1e-9)
    faces = []
    n = len(points)
    for i in range(n):
        for j in range(i + 1, n):
            for k in range(j + 1, n):
                normal = np.cross(points[j] - points[i], points[k] - points[i])
                length = np.linalg.norm(normal)
                if length < 1e-12 * scale * scale:
                    continue
                side = (points - points[i]) @ (normal / length)
                if (side > 1e-7 * scale).any() and (side < -1e-7 * scale).any():
                    continue
                outward = (points[i] - centre) @ normal > 0
                faces.append([i, j, k] if outward else [i, k, j])
    return faces


def release_hulls(scene: Path, collisions: Path) -> dict:
    """{asset layer file: {collider prim path: {"points", "faces"}}} for the release's convex collision hulls, matched to
    the native stage's convex colliders by where they are, in each collider's own frame. Every placement of an asset
    must give the same hull."""
    import gzip
    from pxr import UsdGeom
    opener = gzip.open if str(collisions).endswith(".gz") else open
    rows = [json.loads(line) for line in opener(collisions, "rt")]
    hulls = [r for r in rows if r.get("shape") == "ConvexPolygonShape3D" and r.get("body_class") == "StaticBody3D"
             and not r.get("disabled")]
    stage = Usd.Stage.Open(str(scene / "DOGWALK-Simulation.usda"))
    cache = UsdGeom.XformCache(Usd.TimeCode.Default())
    colliders = []
    for prim in Usd.PrimRange(stage.GetPrimAtPath("/World/Environment"), Usd.TraverseInstanceProxies()):
        if prim.IsA(UsdGeom.Mesh) and prim.HasAPI(UsdPhysics.CollisionAPI) \
                and prim.GetAttribute("physics:approximation").Get() == "convexHull":
            matrix = np.array(cache.GetLocalToWorldTransform(prim), float)
            points = np.asarray(UsdGeom.Mesh(prim).GetPointsAttr().Get(), float)
            spec = prim.GetPrimStack()[0]
            colliders.append((matrix, (points @ matrix[:3, :3] + matrix[3, :3]).mean(0),
                              Path(spec.layer.realPath or spec.layer.identifier).name, str(spec.path)))
    centres = np.array([c[1] for c in colliders])
    found: dict = {}
    for row in hulls:
        m = np.array(row["transform"], float).reshape(3, 4)
        world = (np.array(row["points"], float) @ m[:, :3].T + m[:, 3]) @ Z_UP.T
        i = int(np.argmin(np.linalg.norm(centres - world.mean(0), axis=1)))
        matrix, _, layer, path = colliders[i]
        local = (np.c_[world, np.ones(len(world))] @ np.linalg.inv(matrix))[:, :3]
        known = found.setdefault(layer, {}).get(path)
        if known is not None:
            if np.abs(np.sort(known, 0) - np.sort(local, 0)).max() > 1e-3:
                raise ValueError(f"{layer} {path}: its placements disagree about the release's hull")
            continue
        found[layer][path] = local
    return {layer: {path: {"points": np.round(points, 6).tolist(), "faces": hull_faces(points)}
                    for path, points in paths.items()} for layer, paths in found.items()}


def build(scene: Path, source: Path, collisions: Path | None = None) -> dict:
    assets = {}
    for layer_file in sorted((scene / "assets").glob("*.usdc")):
        changes = asset_changes(layer_file, source)
        if changes:
            assets[layer_file.name] = changes
    if collisions is not None:
        for layer, hulls in release_hulls(scene, collisions).items():
            assets.setdefault(layer, {})["hull"] = hulls
    totals = {key: sum(len(c.get(key, [])) for c in assets.values()) for key in ("no_collision", "collide", "solid", "hull")}
    totals["layers"] = sum("layers" in c for c in assets.values())
    return {"about": "Colliders whose role differs from the release; applied at load by simulation/collision_roles.py",
            "totals": totals, "assets": assets}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scene", type=Path, default=ROOT / "build/native-scene")
    parser.add_argument("--source", type=Path, default=ROOT / ".source")
    parser.add_argument("--out", type=Path, default=ROOT / "build/native-gameplay-resources/collision-roles.json")
    parser.add_argument("--release-collisions", type=Path,
                        help="collisions.jsonl(.gz) from simulation/measure/collision_reference.gd: adds the release's hulls")
    args = parser.parse_args()
    index = build(args.scene, args.source, args.release_collisions)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(index, indent=1) + "\n")
    print(json.dumps(index["totals"]), "in", len(index["assets"]), "asset layers ->", args.out)


if __name__ == "__main__":
    main()
