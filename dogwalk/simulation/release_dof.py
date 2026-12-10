"""The release's depth of field for the native picture (checklist LOOK-02): Godot 4.4's bokeh blur, as DOGWALK's
camera sets it.

The release blurs everything near its camera: the foreground pines, rocks and bushes between the camera and
the characters (look comparison 12-09: the two worst story views, 13668 and 17886, are where it does). Measured
on the untouched release (simulation/measure/dof_reference.gd, 2026-12-09):
- the camera's own CameraAttributesPractical: blur amount 0.15, near blur on with a 1.0 m transition, far blur
  off; the project's defaults: hexagon bokeh at LOW quality, no jitter, 3D render scale 1;
- camera.gd sets the near distance every frame from the camera's distance d to the midpoint of Pinda and the dog:
  lerp(5.25, 8.5, (d - 6) / 6), clamped at 8.5 (to the millimetre over 719 ticks; `near_distance`).

Godot 4.4-stable (servers/rendering/renderer_rd/shaders/effects/bokeh_dof.glsl and effects/bokeh_dof.cpp):
- each pixel's signed blur size, from its view-axis depth z: -(1 - smoothstep(near - 1, near, z)) x 0.15 x 64
  pixels in front of `near`, 0 behind it (negative means near; `blur_sizes`);
- LOW quality gathers at half resolution with 12 steps and half the size, as a hexagon: a first pass along
  (0, 1), a second along normalize(1, 0.577) and normalize(-1, 0.577) taking the per-channel minimum of the two
  colours and the mean of their sizes. Each sample at radius r replaces the centre by its share
  smoothstep(r - 0.5, r + 0.5, limit), limit being the nearer of the two sizes (`_gather`);
- the composite mixes the blurred picture back in by clamp(max(|size|, |blurred size|)) where the blurred
  picture is nearer, else by clamp(|size|): near blur spreads over sharp pixels, nothing else does.
It runs on linear colour before tone mapping. Sizes are pixels of the release's 720-row picture (the
comparisons' resolution); `bokeh` scales them to the picture it is given.
"""
from __future__ import annotations

import numpy as np

AMOUNT = 0.15                 # camera.tscn dof_blur_amount
NEAR_TRANSITION_M = 1.0       # CameraAttributesPractical's default; camera.tscn sets none
BASE_RADIUS_PX = 64.0         # bokeh_dof.cpp: blur amount x 64, "base 64 pixel radius"
STEPS = 12                    # quality LOW: quality_samples[1]
RELEASE_ROWS = 720            # the release's picture in the comparisons (1280 x 720)
HEX_DIRECTIONS = ((0.8660254037844386, 0.5), (-0.8660254037844386, 0.5))   # normalize(+-1, 0.577...) as (x, y)


def near_distance(camera: np.ndarray, pinda: np.ndarray, dog: np.ndarray) -> float:
    """camera.gd set_dof_blur: where the near blur starts, from the camera's and the characters' positions."""
    d = float(np.linalg.norm(np.asarray(camera, float) - (np.asarray(pinda, float) + np.asarray(dog, float)) * 0.5))
    return 5.25 + (8.5 - 5.25) * min(max((d - 6.0) / 6.0, 0.0), 1.0)


def frame_near_distance(frame: dict) -> float | None:
    """Where a game frame's near blur starts, or None when the release camera has it off (the player turned focus
    blur off in the settings, UI-06). From the camera's own attributes when the frame carries them (native_gameplay.gd
    optics "dof"); otherwise, in recordings made before they did, from camera.gd's rule (near_distance)."""
    dof = frame["camera"].get("dof")
    if dof is not None:
        return float(dof["near_distance"]) if dof["near_enabled"] else None
    position = lambda m: np.asarray(m, float).reshape(3, 4)[:, 3]
    return near_distance(position(frame["camera"]["m"]), position(frame["actors"]["Child"]["m"]),
                         position(frame["actors"]["Dog"]["m"]))


def smoothstep(edge0, edge1, x):
    t = np.clip((np.asarray(x, np.float32) - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def size_px(rows: int) -> float:
    """The full blur size in pixels of a picture `rows` tall."""
    return AMOUNT * BASE_RADIUS_PX * rows / RELEASE_ROWS


def blur_sizes(depth: np.ndarray, near: float, rows: int | None = None) -> np.ndarray:
    """Signed blur size of each pixel (negative: near blur) from its view-axis depth (metres; inf, nan or 0: no
    surface, such as the sky)."""
    depth = np.asarray(depth, np.float32)
    rows = depth.shape[0] if rows is None else rows
    surface = np.isfinite(depth) & (depth > 0)
    z = np.where(surface, depth, np.float32(1e9))
    size = -(1.0 - smoothstep(near - NEAR_TRANSITION_M, near, z)) * np.float32(size_px(rows))
    return np.where(surface & (z < near), size, 0.0).astype(np.float32)


def _sample(image: np.ndarray, y: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Bilinear lookup at texel coordinates (texel centres at integers), clamped to the edge, as Godot's linear
    clamped sampler reads a texture."""
    h, w = image.shape[:2]
    y = np.clip(y, 0.0, h - 1.0)
    x = np.clip(x, 0.0, w - 1.0)
    y0 = np.floor(y).astype(np.intp)
    x0 = np.floor(x).astype(np.intp)
    y1 = np.minimum(y0 + 1, h - 1)
    x1 = np.minimum(x0 + 1, w - 1)
    fy = (y - y0)[..., None].astype(np.float32)
    fx = (x - x0)[..., None].astype(np.float32)
    top = image[y0, x0] * (1.0 - fx) + image[y0, x1] * fx
    bottom = image[y1, x0] * (1.0 - fx) + image[y1, x1] * fx
    return top * (1.0 - fy) + bottom * fy


def _gather(image: np.ndarray, centre: np.ndarray, cy: np.ndarray, cx: np.ndarray, dy: float, dx: float,
            blur: float) -> np.ndarray:
    """bokeh_dof.glsl weighted_filter_dir: the centre once, then 2 x STEPS samples along (dx, dy) texels per pixel
    of radius, each replacing the centre by its accepted share."""
    accum = centre.copy()
    scale = blur / STEPS
    for i in range(-STEPS, STEPS + 1):
        if i == 0:
            continue
        radius = i * scale
        sample = _sample(image, cy + dy * radius, cx + dx * radius)
        limit = np.where(sample[..., 3] < centre[..., 3], np.abs(sample[..., 3]), np.abs(centre[..., 3]))
        share = smoothstep(abs(radius) - 0.5, abs(radius) + 0.5, limit)[..., None]
        accum += centre + share * (sample - centre)
    return accum / np.float32(2 * STEPS + 1)


def bokeh(scene: np.ndarray, sizes: np.ndarray) -> np.ndarray:
    """Godot's LOW-quality hexagon depth of field on linear colour (H, W, 3) with each pixel's signed blur size
    (`blur_sizes`). Returns the blurred colour (H, W, 3), float32."""
    rows, cols = sizes.shape
    full = np.concatenate([np.asarray(scene, np.float32)[..., :3], sizes[..., None].astype(np.float32)], axis=2)
    if not (sizes < 0).any():
        return full[..., :3].copy()
    h, w = rows >> 1, cols >> 1
    blur = size_px(rows) * 0.5                                   # LOW: half size, in half-resolution pixels
    py, px = np.mgrid[0:h, 0:w].astype(np.float32)
    # Pass 1 (half resolution, reading full-resolution centres): along (0, 1).
    cy = (py + 0.25) * rows / h - 0.5
    cx = (px + 0.25) * cols / w - 0.5
    centre = _sample(full, cy, cx)
    first = _gather(full, centre, cy, cx, rows / h, 0.0, blur)
    # Pass 2 (half resolution): the two other hexagon directions, min of the colours, mean of the sizes.
    (ax, ay), (bx, by) = HEX_DIRECTIONS
    one = _gather(first, first, py, px, ay, ax, blur)
    two = _gather(first, first, py, px, by, bx, blur)
    second = np.concatenate([np.minimum(one[..., :3], two[..., :3]), (one[..., 3:] + two[..., 3:]) * 0.5], axis=2)
    # Composite at full resolution.
    fy, fx = np.mgrid[0:rows, 0:cols].astype(np.float32)
    blurred = _sample(second, (fy + 0.5) * h / rows - 0.5, (fx + 0.5) * w / cols - 0.5)
    own, theirs = full[..., 3], blurred[..., 3]
    amount = np.where(theirs < own, np.clip(np.maximum(np.abs(own), np.abs(theirs)), 0.0, 1.0),
                      np.clip(np.abs(own), 0.0, 1.0))[..., None]
    return full[..., :3] + amount * (blurred[..., :3] - full[..., :3])


def apply(scene: np.ndarray, depth: np.ndarray, near: float) -> np.ndarray:
    """The release's depth of field on linear colour (H, W, 3) with its view-axis depth (H, W)."""
    return bokeh(scene, blur_sizes(depth, near))
