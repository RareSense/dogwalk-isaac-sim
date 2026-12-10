"""MAP-03: where the released characters are blocked, compared with Isaac's PhysX, map-wide.

walking_test.gd (route "contacts") writes contacts-release.jsonl: a header with each character's collider
as spheres (radius, centre heights above its origin, collision mask), then one line per grid cell with,
per character, where the origin stands (on the first surface below the cell, lifted a little) and which
solid bodies and pass-through areas the release's physics reports for those spheres. Here PhysX is asked
the same about the same spheres in the native stage, and every cell where the two disagree is listed with
the colliders involved, so missing colliders, solid plants and triggers that changed role can be found.

Only the static world takes part on the Isaac side: the characters, story props, animals and the parked
robot are left out (IGNORED_PREFIXES), and PhysX trigger volumes count as areas, not as solid contacts.
A solid collider stops a character only if its release collision layer is in that character's mask, as in
Godot: run_native_gameplay --collision-roles release marks each collider with the release's layer bits
(collision_roles.LAYERS; bushes and rocks stop Pinda, and the dog passes them). Unmarked colliders stop
every character. That filter is applied here, in the scoring: PhysX itself does not read those layers, so
a body PhysX moves (a robot) meets every solid. `agreement_without_layers` scores that case.

Blocked or clear alone cannot tell a wrong collider from the right one, nor see a missing trigger (both
stay "agree"), so each actor also gets:
- identity_agreement: of the cells both sides find blocked, the share where the same assets block
  (asset_key: the placed asset, numbers dropped, '-' as '_');
- area_agreement: of the cells where either side reports a pass-through area, the share with the same areas.
  PhysX's scene queries never report triggers, so the stage's trigger shapes are tested geometrically
  (trigger_areas.py) and named by the release Area3D each reproduces, which compares path by path. The release
  reports only areas whose layer is in the character's mask; walking_test.gd writes every area's layer
  ("area_layers") so the same mask applies here.
Solid triangle meshes (the release's ConcavePolygonShape3D) stop a body only from their front side in Godot,
while a PhysX overlap is two-sided. So a PhysX hit on such a mesh counts only if the sphere touches one of its
faces from the front (OneSidedMeshes), and the hits dropped that way are reported ("one_sided"). They are spheres
behind a wall or inside a closed shell, where no character or robot stands.
Where a release query returned as many hits as it asked for, its list may be cut short, and that cell only
needs every release entry on the Isaac side (`*_cut_short` counts them; walking_test.gd now asks for 32).
This is still a query of shapes at rest, not bodies moving into each other; what touching does is for a
dynamic test.
"""
from __future__ import annotations

from collections import Counter
import re
import json
from pathlib import Path

import numpy as np

IGNORED_PREFIXES = ("/World/GameCharacters", "/World/Gameplay", "/World/Wildlife", "/World/Accessories",
                    "/World/Rover", "/World/InteractionBodies",
                    # The characters' fitted contact shapes, which follow the dog and Pinda (contacts-2 counted them).
                    "/World/CharacterContacts")
MISMATCHES_KEPT = 400   # per kind, so one kind cannot crowd out the others
EVERY_LAYER = 0xFFFFFFFF
LEGACY_MAX_HITS = 4   # contacts files without "max_hits" asked Godot for at most 4 hits per sphere


def stage_point(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Godot (Y up) to the stage (Z up)."""
    return x, -z, y


def triangle_distances(point: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    """Distance from `point` (3,) to each triangle (T, 3, 3)."""
    a, b, c = triangles[:, 0], triangles[:, 1], triangles[:, 2]
    normal = np.cross(b - a, c - a)
    length2 = (normal * normal).sum(1)
    safe = np.maximum(length2, 1e-18)
    height = ((point - a) * normal).sum(1) / safe
    foot = point - height[:, None] * normal                               # the point projected onto each plane
    inside = (length2 > 1e-18) & np.all([((np.cross(q - p, foot - p)) * normal).sum(1) >= 0
                                          for p, q in ((a, b), (b, c), (c, a))], axis=0)

    def to_segment(start, end):
        edge = end - start
        t = np.clip(((point - start) * edge).sum(1) / np.maximum((edge * edge).sum(1), 1e-18), 0.0, 1.0)
        return np.linalg.norm(point - (start + t[:, None] * edge), axis=1)

    edges = np.minimum(np.minimum(to_segment(a, b), to_segment(b, c)), to_segment(c, a))
    return np.where(inside, np.abs(height) * np.sqrt(safe), edges)


class OneSidedMeshes:
    """The stage's solid triangle-mesh colliders, which Godot (ConcavePolygonShape3D, backface_collision off)
    lets a body touch only from their front side.

    The converted meshes keep the release's winding: USD's front face (right-handed unless the mesh says
    leftHanded) is Godot's. Checked on the level boundary in map-03-contacts-9: of the probe spheres touching it,
    the release blocked 226 of 228 on its front side, and Isaac alone blocked 249 of 249 behind it."""

    def __init__(self, stage):
        from pxr import Usd, UsdGeom
        self.stage, self.UsdGeom = stage, UsdGeom
        self.xforms = UsdGeom.XformCache(Usd.TimeCode.Default())
        self.faces: dict[str, tuple | None] = {}

    def _faces(self, path: str):
        if path not in self.faces:
            UsdGeom = self.UsdGeom
            prim = self.stage.GetPrimAtPath(path)
            approximation = prim.GetAttribute("physics:approximation").Get() if prim else None
            self.faces[path] = None
            if prim and prim.IsA(UsdGeom.Mesh) and approximation in (None, "none"):
                mesh = UsdGeom.Mesh(prim)
                matrix = np.array(self.xforms.GetLocalToWorldTransform(prim), float)
                points = np.asarray(mesh.GetPointsAttr().Get(), float) @ matrix[:3, :3] + matrix[3, :3]
                indices = np.asarray(mesh.GetFaceVertexIndicesAttr().Get())
                triangles, at = [], 0
                for count in mesh.GetFaceVertexCountsAttr().Get():
                    triangles += [points[[indices[at], indices[at + k], indices[at + k + 1]]] for k in range(1, count - 1)]
                    at += count
                if triangles:
                    triangles = np.array(triangles)
                    front = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
                    if mesh.GetOrientationAttr().Get() == UsdGeom.Tokens.leftHanded:
                        front = -front
                    self.faces[path] = (triangles, front, triangles.min(1), triangles.max(1))
        return self.faces[path]

    def touches(self, path: str, centre, radius: float):
        """None when `path` is not a one-sided mesh. Otherwise whether a sphere PhysX found overlapping it touches one
        of its faces from the front. If no face lies within the radius (PhysX's own tolerance), PhysX's hit stands."""
        faces = self._faces(path)
        if faces is None:
            return None
        triangles, front, lo, hi = faces
        centre = np.asarray(centre, float)
        near = np.flatnonzero(((lo - radius - 1e-3) <= centre).all(1) & (centre <= (hi + radius + 1e-3)).all(1))
        touching = near[triangle_distances(centre, triangles[near]) <= radius + 1e-6]
        if not len(touching):
            return True
        return bool((((centre - triangles[touching, 0]) * front[touching]).sum(1) >= 0.0).any())


def read_release(path: Path) -> tuple[dict, list[dict]]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return json.loads(lines[0]), [json.loads(line) for line in lines[1:] if line.strip()]


def classify(paths, is_trigger) -> tuple[set, set]:
    """Split PhysX hit paths into (solid, trigger) sets, leaving out everything that is not static world."""
    solid, triggers = set(), set()
    for path in paths:
        if path.startswith(IGNORED_PREFIXES):
            continue
        (triggers if is_trigger(path) else solid).add(path)
    return solid, triggers


def sphere_queries(header: dict, cells: list[dict]) -> tuple[list[tuple], dict]:
    """Every sphere the release placed, as (stage x, y, z, radius), and per (cell index, actor) its rows."""
    spheres, rows = [], {}
    for index, cell in enumerate(cells):
        for label, actor in header["actors"].items():
            if label in cell:
                for height in actor["heights"]:
                    rows.setdefault((index, label), []).append(len(spheres))
                    spheres.append((*stage_point(cell["x"], cell[label]["origin_y"] + height, cell["z"]), actor["radius"]))
    return spheres, rows


def cut_short(header: dict, release: dict, kind: str) -> bool:
    """Whether the release's list of `kind` ("solid" or "areas") may be missing hits: its query returned as many
    as it asked for. Files with `max_hits` flag that per query; older ones asked for 4, so 4 or more may be cut."""
    if "max_hits" in header:
        return bool(release.get("capped_" + kind))
    return len(release[kind]) >= LEGACY_MAX_HITS


def same(release: set, isaac: set, short: bool) -> bool:
    """Equal sets, or, where the release's list may be cut short, every release entry also on the Isaac side."""
    return release <= isaac if short else release == isaac


def compare(header: dict, cells: list[dict], overlap, is_trigger, layers_of=lambda path: EVERY_LAYER, areas=None) -> dict:
    """Agreement per character between the release's blocked or clear and PhysX's, cell by cell.

    overlap(radius, centre) returns the collider paths PhysX reports for a sphere at a stage point;
    is_trigger(path) says whether a collider is a trigger volume; layers_of(path) gives its release
    collision layer bits (a solid stops a character whose mask shares a bit).
    areas(spheres), given an (N, 4) array of stage x, y, z and radius, returns per sphere the release Area3D
    paths of the stage's triggers it touches (trigger_areas.TriggerAreas.query). Those compare with the
    release's areas path by path, after the character's mask is applied to the release's own area layers
    (header "area_layers"), as Godot's query applies it. Without `areas`, trigger hits from `overlap` are
    compared by asset name (PhysX itself never reports triggers)."""
    tally = {label: Counter() for label in header["actors"]}
    checks = {label: Counter() for label in header["actors"]}
    mismatches, culprits, kept = [], Counter(), Counter()
    only_release_areas, only_isaac_areas = Counter(), Counter()
    area_layers = header.get("area_layers")
    found = rows = None
    if areas is not None:
        spheres, rows = sphere_queries(header, cells)
        found = areas(np.array(spheres, dtype=float).reshape(-1, 4))

    def keep(entry):
        if kept[entry["kind"]] < MISMATCHES_KEPT:
            kept[entry["kind"]] += 1
            mismatches.append(entry)

    for index, cell in enumerate(cells):
        for label, actor in header["actors"].items():
            if label not in cell:
                continue
            release = cell[label]
            hits = set()
            for height in actor["heights"]:
                hits |= set(overlap(actor["radius"], stage_point(cell["x"], release["origin_y"] + height, cell["z"])))
            every_solid, triggers = classify(hits, is_trigger)
            solid = {path for path in every_solid if layers_of(path) & actor["mask"]}
            release_blocked, isaac_blocked = bool(release["solid"]), bool(solid)
            kind = ("both_blocked" if release_blocked and isaac_blocked else "both_clear" if not (release_blocked or isaac_blocked)
                    else "release_only_blocked" if release_blocked else "isaac_only_blocked")
            tally[label][kind] += 1
            checks[label]["agree_without_layers"] += release_blocked == bool(every_solid)
            if found is not None:
                touched = set().union(*(found[row] for row in rows[(index, label)]))
                isaac_areas = {area for area in touched
                               if area_layers is None or area_layers.get(area, EVERY_LAYER) & actor["mask"]}
                release_areas = set(release["areas"])
            else:
                isaac_areas, release_areas = assets("isaac", triggers), assets("release", release["areas"])
            details = {"x": cell["x"], "z": cell["z"], "actor": label, "release_solid": release["solid"],
                       "release_areas": release["areas"], "isaac_solid": sorted(solid),
                       "isaac_areas": sorted(isaac_areas) if found is not None else sorted(triggers)}
            if release_blocked != isaac_blocked:
                for path in (release["solid"] if release_blocked else sorted(solid)):
                    culprits[("release " if release_blocked else "isaac ") + path] += 1
                keep({**details, "kind": kind})
            elif release_blocked:
                checks[label]["identity_checked"] += 1
                short = cut_short(header, release, "solid")
                checks[label]["identity_cut_short"] += short
                if same(assets("release", release["solid"]), assets("isaac", solid), short):
                    checks[label]["identity_matched"] += 1
                else:
                    keep({**details, "kind": "different_solid"})
            if release_areas or isaac_areas:
                checks[label]["area_checked"] += 1
                short = cut_short(header, release, "areas")
                checks[label]["area_cut_short"] += short
                if same(release_areas, isaac_areas, short):
                    checks[label]["area_matched"] += 1
                else:
                    keep({**details, "kind": "different_areas"})
                    for area in release_areas - isaac_areas:
                        only_release_areas[f"{label} {area}"] += 1
                    if not short:
                        for area in isaac_areas - release_areas:
                            only_isaac_areas[f"{label} {area}"] += 1
    share = lambda part, whole: round(part / whole, 5) if whole else None
    summary = {}
    for label, counts in tally.items():
        total = sum(counts.values())
        agree = counts["both_blocked"] + counts["both_clear"]
        c = checks[label]
        summary[label] = {"cells": total, "agreement": share(agree, total), **dict(counts),
                          "agreement_without_layers": share(c["agree_without_layers"], total),
                          "identity_agreement": share(c["identity_matched"], c["identity_checked"]),
                          "identity_checked": c["identity_checked"], "identity_cut_short": c["identity_cut_short"],
                          "area_agreement": share(c["area_matched"], c["area_checked"]), "area_checked": c["area_checked"],
                          "area_cut_short": c["area_cut_short"]}
    by_asset = Counter()
    for culprit, count in culprits.items():
        by_asset[asset_key(culprit)] += count
    return {"actors": summary, "most_frequent_disagreeing_colliders": culprits.most_common(40),
            "areas_only_in_release": only_release_areas.most_common(60),
            "areas_only_in_isaac": only_isaac_areas.most_common(60),
            "disagreeing_assets": by_asset.most_common(), "mismatches": mismatches}


def assets(side: str, paths) -> set[str]:
    """The placed assets behind collider paths of one side ("release" or "isaac"), as comparable names."""
    return {asset_key(side + " " + path).partition(" ")[2].replace("-", "_") for path in paths}


def asset_key(culprit: str) -> str:
    """'release <node path>' or 'isaac <prim path>' as the placed asset it belongs to, without instance
    numbers, so disagreements can be totalled per asset over the whole map."""
    side, _, path = culprit.partition(" ")
    parts = [part for part in path.split("/") if part]
    # Placed library assets, props and sets; otherwise the object under its stage group (/World/<group>/<object>).
    asset = next((part for part in reversed(parts) if part[:3] in ("LI_", "LI-", "PR_", "PR-", "SL_", "SL-")),
                 parts[2] if len(parts) > 2 else (parts[-1] if parts else path))
    return side + " " + re.sub(r"(?:[_.-]\d+)+$", "", asset.removesuffix("-IMPORT"))


def compare_on_stage(stage, release_file: Path, output: Path) -> dict:
    """Run the comparison with the open stage's PhysX scene (Isaac running) and write it to `output`."""
    from omni.physx import get_physx_scene_query_interface
    from pxr import PhysxSchema
    from simulation.collision_roles import LAYERS
    query = get_physx_scene_query_interface()
    trigger_cache: dict[str, bool] = {}

    meshes = OneSidedMeshes(stage)
    behind = Counter()

    def overlap(radius, centre):
        found = []
        query.overlap_sphere(radius, centre, lambda hit: found.append(str(hit.collision)) or True, False)
        kept = []
        for path in found:
            if not path.startswith(IGNORED_PREFIXES) and not is_trigger(path) and meshes.touches(path, centre, radius) is False:
                behind[path] += 1        # Godot's one-sided face: this sphere is behind it
                continue
            kept.append(path)
        return kept

    def is_trigger(path):
        if path not in trigger_cache:
            prim = stage.GetPrimAtPath(path)
            trigger_cache[path] = bool(prim) and prim.HasAPI(PhysxSchema.PhysxTriggerAPI)
        return trigger_cache[path]

    layer_cache: dict[str, int] = {}

    def layers_of(path):
        if path not in layer_cache:
            attr = stage.GetPrimAtPath(path).GetAttribute(LAYERS)
            value = attr.Get() if attr else None
            layer_cache[path] = EVERY_LAYER if value is None else int(value)
        return layer_cache[path]

    from simulation.trigger_areas import TriggerAreas
    triggers = TriggerAreas.from_stage(stage, ignored=IGNORED_PREFIXES)
    header, cells = read_release(release_file)
    result = {"release_file": release_file.name, "cell_m": header["cell_m"], "lift_m": header["lift_m"],
              "colliders": header["actors"], "triggers": dict(triggers.counts),
              "area_layers_known": "area_layers" in header, "max_hits": header.get("max_hits", LEGACY_MAX_HITS),
              **compare(header, cells, overlap, is_trigger, layers_of, areas=triggers.query)}
    result["one_sided"] = {"meshes": sum(1 for faces in meshes.faces.values() if faces is not None),
                           "sphere_hits_behind": sum(behind.values()), "by_collider": behind.most_common(20)}
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
