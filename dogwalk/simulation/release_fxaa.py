"""The release's FXAA for the native picture (checklist UI-06 and LOOK-02): Godot 4.4's screen-space antialiasing,
which DOGWALK turns on by default (settings.gd `ss_aa`: Viewport.SCREEN_SPACE_AA_FXAA) and the player can switch off.

Godot 4.4-stable (servers/rendering/renderer_rd/shaders/effects/tonemap.glsl, do_fxaa) runs it in the tonemap pass
on the scene in the release's units: after the fog and the depth of field, before glow and tone mapping (the glow
is built from the scene before FXAA). Per pixel:
- four taps half a pixel towards each corner (bilinear, so each is the mean of the 2 x 2 pixels there) and the
  centre give lumas (0.299, 0.587, 0.114 weights) and their range;
- a direction across the edge from the corner lumas, scaled by 1 / (its smaller component + a floor that grows with
  the lumas) and clamped to 8 pixels;
- A is the mean of two taps along it at -1/6 and +1/6 of the span; B is A / 2 plus a quarter of each of the two
  taps at the span's ends;
- B, unless its luma leaves the five taps' range, then A.
Taps are bilinear between texel centres with the edges clamped, as Godot's linear sampler reads the scene.
"""
from __future__ import annotations

import numpy as np

REDUCE_MIN = 1.0 / 128.0
REDUCE_MUL = 1.0 / 8.0
SPAN_MAX = 8.0
LUMA = np.array([0.299, 0.587, 0.114])


def sample(image: np.ndarray, y: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Bilinear taps of `image` (H, W, C) at pixel coordinates (texel centres at whole numbers), edges clamped."""
    h, w = image.shape[:2]
    y = np.clip(y, 0.0, h - 1.0)
    x = np.clip(x, 0.0, w - 1.0)
    y0 = np.floor(y).astype(np.int64)
    x0 = np.floor(x).astype(np.int64)
    y1 = np.minimum(y0 + 1, h - 1)
    x1 = np.minimum(x0 + 1, w - 1)
    fy = (y - y0)[..., None]
    fx = (x - x0)[..., None]
    top = image[y0, x0] * (1.0 - fx) + image[y0, x1] * fx
    bottom = image[y1, x0] * (1.0 - fx) + image[y1, x1] * fx
    return top * (1.0 - fy) + bottom * fy


def fxaa(scene: np.ndarray) -> np.ndarray:
    """The release's FXAA of a linear picture in its units (H, W, 3). Returns float64 (H, W, 3)."""
    scene = np.asarray(scene, np.float64)[..., :3]
    h, w = scene.shape[:2]
    y, x = np.mgrid[0:h, 0:w].astype(np.float64)
    nw, ne = sample(scene, y - 0.5, x - 0.5), sample(scene, y - 0.5, x + 0.5)
    sw, se = sample(scene, y + 0.5, x - 0.5), sample(scene, y + 0.5, x + 0.5)
    l_nw, l_ne, l_sw, l_se, l_m = (c @ LUMA for c in (nw, ne, sw, se, scene))
    l_min = np.minimum(l_m, np.minimum(np.minimum(l_nw, l_ne), np.minimum(l_sw, l_se)))
    l_max = np.maximum(l_m, np.maximum(np.maximum(l_nw, l_ne), np.maximum(l_sw, l_se)))
    dir_x = -((l_nw + l_ne) - (l_sw + l_se))
    dir_y = (l_nw + l_sw) - (l_ne + l_se)
    reduce = np.maximum((l_nw + l_ne + l_sw + l_se) * (0.25 * REDUCE_MUL), REDUCE_MIN)
    scale = 1.0 / (np.minimum(np.abs(dir_x), np.abs(dir_y)) + reduce)
    dir_x = np.clip(dir_x * scale, -SPAN_MAX, SPAN_MAX)     # pixels (the shader then multiplies by pixel size)
    dir_y = np.clip(dir_y * scale, -SPAN_MAX, SPAN_MAX)
    a = 0.5 * (sample(scene, y + dir_y * (1.0 / 3.0 - 0.5), x + dir_x * (1.0 / 3.0 - 0.5))
               + sample(scene, y + dir_y * (2.0 / 3.0 - 0.5), x + dir_x * (2.0 / 3.0 - 0.5)))
    b = a * 0.5 + 0.25 * (sample(scene, y - 0.5 * dir_y, x - 0.5 * dir_x) + sample(scene, y + 0.5 * dir_y, x + 0.5 * dir_x))
    l_b = b @ LUMA
    return np.where(((l_b < l_min) | (l_b > l_max))[..., None], a, b)
