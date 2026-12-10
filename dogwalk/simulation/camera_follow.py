"""Does Isaac's player camera follow the released game's camera exactly? (checklist LOOK-03)

Every presented frame the native player copies the release's camera (pose, field of view, clipping) to
/World/SceneCamera (native_gameplay.NativeGameplay.update). This compares the camera as Isaac renders
it, its composed world transform and lens, with the release's camera for the same frame. Pans,
reversals and camera-zone changes are then checked on every frame instead of in a few stills: any lag,
offset, unit or axis mistake, or lens mismatch shows up as an error.
"""
from __future__ import annotations

import math

import numpy as np

from isaac_objects import Z_UP


def expected_pose(camera: dict) -> np.ndarray:
    """The release camera's world matrix in the USD stage (Z up, column vectors)."""
    pose = np.eye(4)
    pose[:3, :] = Z_UP @ np.asarray(camera["m"], float).reshape(3, 4)
    return pose


def lens_fov_deg(focal: float, horizontal: float, vertical: float, keep_width: bool) -> float:
    """The field of view (degrees) a USD camera lens gives along the axis Godot keeps fixed."""
    aperture = horizontal if keep_width else vertical
    return math.degrees(2 * math.atan(aperture / (2 * focal)))


def follow_error(camera: dict, world_matrix_rows, focal: float, horizontal: float, vertical: float) -> dict:
    """Position (m), orientation (deg) and field-of-view (deg) differences between Isaac's camera
    (`world_matrix_rows`: its local-to-world matrix as USD stores it, row vectors) and the release's."""
    expected = expected_pose(camera)
    actual = np.asarray(world_matrix_rows, float).reshape(4, 4).T
    rotation = [m[:3, :3] / np.linalg.norm(m[:3, :3], axis=0) for m in (actual, expected)]
    cosine = (np.trace(rotation[0].T @ rotation[1]) - 1) / 2
    return {"position_m": float(np.linalg.norm(actual[:3, 3] - expected[:3, 3])),
            "angle_deg": math.degrees(math.acos(max(-1.0, min(1.0, cosine)))),
            "fov_deg": abs(lens_fov_deg(focal, horizontal, vertical, bool(camera.get("keep_width"))) - camera["fov"])}


class FollowRecord:
    """The largest differences over a run, and how many frames were compared."""

    def __init__(self):
        self.frames = 0
        self.worst = {"position_m": 0.0, "angle_deg": 0.0, "fov_deg": 0.0}

    def add(self, error: dict) -> None:
        self.frames += 1
        for key, value in error.items():
            self.worst[key] = max(self.worst[key], value)

    def summary(self) -> dict:
        return {"frames": self.frames, **{f"max_{key}": round(value, 6) for key, value in self.worst.items()}}
