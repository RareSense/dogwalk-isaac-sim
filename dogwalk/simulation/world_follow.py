"""Do Isaac's characters, story props and animals follow the released game on the same frame? (REF-06)

Each presented frame, NativeGameplay.update applies one released-game frame to the stage. This compares
the stage as Isaac then renders and simulates it, the composed world poses and visibility, with the
game: the dog's and Pinda's roots with this frame, and every story prop part (pose, and whether it is
shown) and every animal (shown or hidden, and where its root is) with the latest state the game sent
for it (frames carry only the props and animals that changed). Any skipped or late update, stray
parent transform or visibility mix-up shows up as an error on the frame where it happens.
"""
from __future__ import annotations

import math

import numpy as np
from pxr import Usd, UsdGeom

from isaac_objects import rigid_pose, z_up_transform


def world_matrix(prim) -> np.ndarray:
    """A prim's local-to-world matrix as column vectors."""
    return np.asarray(UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default())).T


def shown(prim) -> bool:
    return UsdGeom.Imageable(prim).ComputeVisibility(Usd.TimeCode.Default()) != UsdGeom.Tokens.invisible


def rotation_deg(a: np.ndarray, b: np.ndarray) -> float:
    """Angle between the rotations of two 4x4 matrices (columns normalised, so scale is ignored)."""
    ra, rb = (m[:3, :3] / np.linalg.norm(m[:3, :3], axis=0) for m in (a, b))
    return math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(ra.T @ rb) - 1) / 2))))


def frame_errors(world, frame, latest: dict | None = None) -> dict:
    """The largest differences on this frame between the stage and the game state it was built from.
    `latest` keeps the newest prop and animal entries across frames ({"parts": {}, "wildlife": {}})."""
    latest = latest if latest is not None else {"parts": {}, "wildlife": {}}
    latest["parts"].update(frame["world"]["parts"])
    latest["wildlife"].update(frame["wildlife"])
    errors = {"actor_position_m": 0.0, "actor_angle_deg": 0.0, "prop_position_m": 0.0, "prop_matrix": 0.0,
              "prop_shown_mismatches": 0, "animal_position_m": 0.0, "animal_shown_mismatches": 0}
    for actor, root in world.actor_roots.items():
        expected, actual = z_up_transform(frame["actors"][actor]["m"]), world_matrix(root)
        errors["actor_position_m"] = max(errors["actor_position_m"], float(np.linalg.norm(actual[:3, 3] - expected[:3, 3])))
        errors["actor_angle_deg"] = max(errors["actor_angle_deg"], rotation_deg(actual, expected))
    for key, part in world.props.parts.items():
        entry = latest["parts"].get(key)
        if entry is None:
            continue
        expected, actual = z_up_transform(entry["m"]), world_matrix(part.root.GetPrim())
        errors["prop_position_m"] = max(errors["prop_position_m"], float(np.linalg.norm(actual[:3, 3] - expected[:3, 3])))
        errors["prop_matrix"] = max(errors["prop_matrix"], float(np.abs(actual - expected).max()))
        _, stretch = rigid_pose(expected)
        should_show = bool(entry["visible"] and np.linalg.norm(stretch) > .001)
        errors["prop_shown_mismatches"] += should_show != shown(part.root.GetPrim())
    for key, animal in world.wildlife.items():
        data = latest["wildlife"].get(key)
        if data is None:
            continue
        errors["animal_shown_mismatches"] += bool(data["visible"]) != shown(animal.root)
        if data["visible"]:
            position = world_matrix(animal.root)[:3, 3]
            errors["animal_position_m"] = max(errors["animal_position_m"], float(np.linalg.norm(position - animal.center_of(data))))
    return errors


def objects_in_view(segmentation, roots: dict) -> dict:
    """Pixels each named stage object covers in an instance segmentation (the second camera's).

    `segmentation` is the instance_id_segmentation annotator output, {"data": ids (H, W), "info":
    {"idToLabels": {id: prim path}}}; `roots` maps a name to the object's root prim path. A pixel counts
    for an object when the prim drawn there is the root or lies under it."""
    ids = np.asarray(segmentation["data"])
    labels = segmentation["info"]["idToLabels"]
    counts = dict(zip(*np.unique(ids, return_counts=True)))
    seen = {name: 0 for name in roots}
    for key, path in labels.items():
        pixels = int(counts.get(int(key), 0))
        if not pixels:
            continue
        for name, root in roots.items():
            if path == root or path.startswith(root + "/"):
                seen[name] += pixels
    return seen


class WorldFollowRecord:
    """The worst differences over a run (mismatch counts are summed over frames)."""

    def __init__(self):
        self.frames = 0
        self.worst: dict = {}
        self.latest = {"parts": {}, "wildlife": {}}  # newest game entry per prop part and animal

    def check(self, world, frame) -> dict:
        """Compare this frame's stage with the game and keep the result."""
        errors = frame_errors(world, frame, self.latest)
        self.add(errors)
        return errors

    def add(self, errors: dict) -> None:
        self.frames += 1
        for key, value in errors.items():
            self.worst[key] = self.worst.get(key, 0) + value if key.endswith("mismatches") else max(self.worst.get(key, 0.0), value)

    def summary(self) -> dict:
        return {"frames": self.frames, **{key: round(value, 6) for key, value in self.worst.items()}}
