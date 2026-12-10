"""Give the native stage's colliders the release's collision roles, at load (checklist MAP-03, limit M2).

build_collision_roles.py lists, per asset layer of the native scene, the collider prims whose role
differs from the release: visual meshes the release never collides with, release collision shapes the
native build switched off or made triggers, and the release collision layer bits of each asset's body. `apply` edits those asset layers in memory, before physics or rendering
starts. Every placed instance of an asset follows its layer, the files on disk stay as built, and a
later scene build that already has the release's roles leaves nothing to change (`apply` is idempotent).
"""
from __future__ import annotations

import json
from pathlib import Path

from pxr import Sdf


def _set_collision(spec: Sdf.PrimSpec, enabled: bool) -> bool:
    attr = spec.attributes.get("physics:collisionEnabled")
    if attr is None:
        attr = Sdf.AttributeSpec(spec, "physics:collisionEnabled", Sdf.ValueTypeNames.Bool)
    if attr.default == enabled:
        return False
    attr.default = enabled
    return True


def _set_hull(spec: Sdf.PrimSpec, hull: dict) -> bool:
    """Give a convex collider the release's own hull: its points (the collider's frame) and triangles over them."""
    from pxr import Gf, Vt
    points = Vt.Vec3fArray([Gf.Vec3f(*p) for p in hull["points"]])
    current = spec.attributes.get("points")
    if current is not None and current.default == points:
        return False
    values = {"points": (Sdf.ValueTypeNames.Point3fArray, points),
              "faceVertexCounts": (Sdf.ValueTypeNames.IntArray, Vt.IntArray([3] * len(hull["faces"]))),
              "faceVertexIndices": (Sdf.ValueTypeNames.IntArray, Vt.IntArray([i for f in hull["faces"] for i in f]))}
    lo = [min(p[k] for p in hull["points"]) for k in range(3)]
    hi = [max(p[k] for p in hull["points"]) for k in range(3)]
    values["extent"] = (Sdf.ValueTypeNames.Float3Array, Vt.Vec3fArray([Gf.Vec3f(*lo), Gf.Vec3f(*hi)]))
    for name, (kind, value) in values.items():
        attr = spec.attributes.get(name) or Sdf.AttributeSpec(spec, name, kind)
        attr.default = value
    return True


LAYERS = "dogwalk:releaseCollisionLayers"
TRIGGER = "PhysxTriggerAPI"


def _remove_trigger(spec: Sdf.PrimSpec) -> bool:
    schemas = spec.GetInfo("apiSchemas")
    if TRIGGER not in schemas.GetAddedOrExplicitItems():
        return False
    for field in ("explicitItems", "prependedItems", "appendedItems", "addedItems"):
        items = list(getattr(schemas, field))
        if TRIGGER in items:
            items.remove(TRIGGER)
            setattr(schemas, field, items)
    spec.SetInfo("apiSchemas", schemas)
    return True


def _set_layers(layer: Sdf.Layer, bits: int) -> int:
    """Mark every collider of an asset layer with the release's collision layer bits."""
    marked = 0

    def visit(spec):
        nonlocal marked
        if "PhysicsCollisionAPI" in spec.GetInfo("apiSchemas").GetAddedOrExplicitItems():
            attr = spec.attributes.get(LAYERS) or Sdf.AttributeSpec(spec, LAYERS, Sdf.ValueTypeNames.Int, Sdf.VariabilityUniform)
            if attr.default != bits:
                attr.default = bits
                marked += 1
        for child in spec.nameChildren:
            visit(child)

    for root in layer.rootPrims:
        visit(root)
    return marked


def apply(stage, index_file: Path) -> dict:
    """Edit the stage's asset layers so their colliders have the release's roles. Returns counts of the
    prims changed per kind, plus the index entries this stage does not have ("missing")."""
    index = json.loads(Path(index_file).read_text(encoding="utf-8"))
    layers = {Path(layer.realPath).name: layer for layer in stage.GetUsedLayers() if layer.realPath}
    counts = {"no_collision": 0, "collide": 0, "solid": 0, "layers": 0, "hull": 0, "missing": 0}
    with Sdf.ChangeBlock():
        for asset, changes in index["assets"].items():
            layer = layers.get(asset)
            if layer is not None and "layers" in changes:
                counts["layers"] += _set_layers(layer, changes["layers"])
            for path, hull in changes.get("hull", {}).items():
                spec = layer.GetPrimAtPath(path) if layer else None
                if spec is None:
                    counts["missing"] += 1
                else:
                    counts["hull"] += _set_hull(spec, hull)
            for kind, paths in changes.items():
                if kind in ("layers", "hull"):
                    continue
                for path in paths:
                    spec = layer.GetPrimAtPath(path) if layer else None
                    if spec is None:
                        counts["missing"] += 1
                    elif kind == "solid":
                        counts[kind] += _remove_trigger(spec)
                    else:
                        counts[kind] += _set_collision(spec, kind == "collide")
    return counts
