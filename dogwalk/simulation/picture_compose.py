"""The player's picture, CPU reference: the released foreground cut-away and the 2D interface overlay.

Pure numpy and Pillow, so it runs and is tested without Isaac. The native player uses these on the CPU
path (headless checks, recordings, comparisons); gpu_present.py runs the same arithmetic on the GPU
for the game panel, and is tested against these functions.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

import numpy as np
from PIL import Image

# PlayerCameraFade.compose: the cut-away pass must see a surface at least this much farther than the
# player camera does, so a ray that meets the same surface in both passes keeps its original colour.
SAME_SURFACE_M = .02


def depth_threshold(width, height):
    """Per-pixel view depth (m) below which the released paper shader discards fade-enabled art.

    Inverts the shader's discard equation: a 4x4 Bayer dither plus hashed noise around 7 m, pulled in
    towards the left and right edges of the picture."""
    y, x = np.indices((height, width), dtype=np.int32)
    bayer = np.array([[-.5, 0, -.375, .125], [.25, -.25, .375, -.125],
                      [-.3125, .1875, -.4375, .0625], [.4375, -.0625, .3125, -.1875]], np.float32)
    dot = x.astype(np.float32)*np.float32(127.1) + y.astype(np.float32)*np.float32(311.7)
    noise = ((np.sin(dot)*np.float32(43758.5453123)) % 1)*2 - 1
    edge = ((x[0]+.5)/width - .5)**2 * 9
    return (7 + 1.5*(bayer[y%4, (x-y)%4] + noise*.1 - edge)).astype(np.float32)


def cut_mask(raw_depth, far, threshold):
    """Pixels where the player camera sees fade-enabled art nearer than the threshold and the cut-away
    pass sees something farther away (or nothing)."""
    return (raw_depth > 0) & (raw_depth < threshold) & ((far > raw_depth + SAME_SURFACE_M) | ~np.isfinite(far))


def fade_compose(foreground, raw_depth, background, far, threshold):
    """Replace the cut-away pixels of the player camera's picture and depth with the cut-away pass's."""
    use = cut_mask(raw_depth, far, threshold)
    if not use.any():
        return foreground, raw_depth
    image = foreground.copy()
    image[use] = background[use]
    return image, np.where(use, far, raw_depth)


def interface_background(rgba: np.ndarray, sample: int = 16, min_share: float = 0.05) -> np.ndarray | None:
    """The colour under the released interface where nothing is drawn: in native play the game still runs its 3D
    pass (culled to the interface layer) through its colour grade, so the transparent background is the grade's
    black, not zero (story-fixes-1, 12-09: (38, 6, 12) at every alpha-0 pixel of every logged moment). The median of
    the alpha-0 pixels on a sparse grid; None when fewer than `min_share` of them are empty (a full-screen menu)."""
    grid = rgba[::sample, ::sample]
    empty = grid[..., 3] == 0
    if empty.mean() < min_share:
        return None
    return np.median(grid[empty][:, :3], axis=0).round().astype(np.uint8)


class InterfaceBackground:
    """interface_background, kept from the last frame that showed enough of it (it does not change during play)."""

    def __init__(self):
        self.value = None

    def update(self, rgba: np.ndarray) -> np.ndarray | None:
        measured = interface_background(rgba)
        if measured is not None:
            self.value = measured
        return self.value


def clean_interface(rgba: np.ndarray, background) -> np.ndarray:
    """Take the background back out of the interface buffer. Godot blended the interface over it, so each pixel holds
    ui + background * (255 - a) / 255; this returns ui (colour still multiplied by alpha), rounded as DIV255.
    Colour that remains where alpha is 0 is light the interface adds (an additive piece)."""
    if background is None or not np.any(background):
        return rgba
    a = rgba[..., 3:4].astype(np.int32)
    t = np.asarray(background, np.int32) * (255 - a) + 128
    clean = rgba.copy()
    clean[..., :3] = np.maximum(0, rgba[..., :3].astype(np.int32) - (((t >> 8) + t) >> 8)).astype(np.uint8)
    return clean


def interface_over(world: np.ndarray, rgba: np.ndarray) -> np.ndarray:
    """The released interface laid over a picture (both 8-bit, same size; returns RGB). Godot draws the interface over
    a transparent background, and its "mix" blending multiplies colour by alpha there, so the colour arrives already
    multiplied: the result is ui + world * (255 - a) / 255, rounded as DIV255 and kept within 8 bits. This equals the
    release blending the same interface straight over its own 3D picture. Until 12-09 the colour was multiplied by
    alpha a second time, which darkened every partly transparent piece (the pause screen's veil by 40 levels)."""
    a = rgba[..., 3:4].astype(np.int32)
    t = np.asarray(world, np.int32) * (255 - a) + 128
    return np.minimum(255, (((t >> 8) + t) >> 8) + rgba[..., :3].astype(np.int32)).astype(np.uint8)


def composite(native, overlay, background=None):
    """Place the released 2D interface (width, height, RGBA bytes, colour multiplied by alpha) over the native 3D
    picture (interface_over), after taking out the colour it was drawn over (`background`, interface_background).
    Returns (width, height, RGBA bytes)."""
    w, h, pixels = overlay
    rgba = clean_interface(np.frombuffer(pixels, dtype=np.uint8).reshape(h, w, 4), background)
    world = np.asarray(native)[:, :, :3]
    if world.shape[:2] != (h, w):
        raise ValueError("Native and overlay cameras must have the same pixel dimensions")
    alpha = rgba[:, :, 3]
    if alpha.min() == 255:
        return w, h, pixels
    result = np.empty((h, w, 4), dtype=np.uint8)
    # Colour with no alpha (an additive piece) still adds light, so only an empty interface is skipped.
    result[:, :, :3] = world if not rgba.any() else interface_over(world, rgba)
    result[:, :, 3] = 255
    return w, h, result.tobytes()


# The release's post-processing (Godot 4.4 tonemap.glsl with the world environment of world.tscn): the
# linear scene colour is scaled by the exposure, tone mapped with AgX, encoded as sRGB, glow is laid over
# it as soft light, then it is graded with the colour-correction 3D texture lut_world_01.png (33 slices of
# 33 x 33: x red, y green, slice blue). The volumetric fog is part of the scene colour before all that.
# FXAA (project setting screen_space_aa) is not reproduced.
AGX_INSET = np.array([[0.54490813676363087053, 0.14044005884001287035, 0.088827411851915368603],
                      [0.37377945959812267119, 0.75410959864013760045, 0.17887712465043811023],
                      [0.081384976686407536266, 0.10543358536857773485, 0.73224999956948382528]]).T
AGX_OUTSET = np.array([[1.9645509602733325934, -0.29932243390911083839, -0.16436833806080403409],
                       [-0.85585845117807513559, 1.3264510741502356555, -0.23822464068860595117],
                       [-0.10886710826831608324, -0.027084020983874825605, 1.402665347143271889]]).T
AGX_MIN_EV, AGX_MAX_EV = -12.4739311883324, 4.02606881166759


def tonemap_agx(color: np.ndarray) -> np.ndarray:
    """Godot 4.4's AgX (tonemap_agx in tonemap.glsl), linear sRGB in and out. GLSL mat3 constants are
    column-major, hence the transposes above: color @ AGX_INSET.T == mat3 * color."""
    color = np.maximum(color, 2e-10) @ AGX_INSET.T
    color = (np.clip(np.log2(color), AGX_MIN_EV, AGX_MAX_EV) - AGX_MIN_EV) / (AGX_MAX_EV - AGX_MIN_EV)
    x2 = color * color
    x4 = x2 * x2
    color = 0.021 * color + 4.0111 * x2 - 25.682 * x2 * color + 70.359 * x4 - 74.778 * x4 * color + 27.069 * x4 * x2
    return np.power(color, 2.4) @ AGX_OUTSET.T


def linear_to_srgb(color: np.ndarray) -> np.ndarray:
    color = np.clip(color, 0.0, 1.0)
    return np.where(color < 0.0031308, 12.92 * color, 1.055 * np.power(color, 1 / 2.4) - 0.055)


def load_color_lut(path) -> np.ndarray:
    """The release's colour-correction texture as a [blue, green, red, channel] cube in 0..1."""
    image = np.asarray(Image.open(path).convert("RGB"), np.float32) / 255
    size = image.shape[0]
    return np.stack([image[:, s * size:(s + 1) * size] for s in range(image.shape[1] // size)])


def sample_lut(color: np.ndarray, cube: np.ndarray) -> np.ndarray:
    """textureLod(sampler3D, color) as Godot samples it: texel centres, clamp to edge, trilinear."""
    size = cube.shape[0]
    t = np.clip(np.asarray(color, np.float64) * size - 0.5, 0.0, size - 1.0)
    i0 = np.floor(t).astype(int)
    i1 = np.minimum(i0 + 1, size - 1)
    f = t - i0
    r0, g0, b0 = i0[..., 0], i0[..., 1], i0[..., 2]
    r1, g1, b1 = i1[..., 0], i1[..., 1], i1[..., 2]
    fr, fg, fb = (f[..., k][..., None] for k in range(3))
    c = lambda b, g, r: cube[b, g, r]
    return ((c(b0, g0, r0) * (1 - fr) + c(b0, g0, r1) * fr) * (1 - fg) + (c(b0, g1, r0) * (1 - fr) + c(b0, g1, r1) * fr) * fg) * (1 - fb) \
        + ((c(b1, g0, r0) * (1 - fr) + c(b1, g0, r1) * fr) * (1 - fg) + (c(b1, g1, r0) * (1 - fr) + c(b1, g1, r1) * fr) * fg) * fb


def srgb_to_linear(color) -> np.ndarray:
    color = np.asarray(color, np.float64)
    return np.where(color <= 0.04045, color / 12.92, ((color + 0.055) / 1.055) ** 2.4)


# The release's volumetric fog (world.tscn; Godot 4.4 fog.cpp, volumetric_fog_process.glsl and the
# scene shader). The fog is uniform: density 0.01 per metre, integrated along the view axis out to
# 21.24 m. Farther surfaces and the sky get the value at 21.24 m. Its light per unit density is its
# emission (colour converted to linear, times energy 2) plus the sky light its albedo scatters. That
# sky light is ambient inject 1.08 times the sky's radiance map: 80% from straight up, and 20% (the
# anisotropy 0.2) along the view ray. The view ray points below the horizon for the game camera. The
# sky values are the release's own sky, released-sky.exr: cosine-weighted means above 50 degrees and
# below -30 degrees.
# The scene shader blends mix(colour, in-scattered, 1 - T), and the in-scattered light is itself
# F (1 - T). A surface therefore keeps T of its colour and gains F (1 - T)^2.
FOG_DENSITY = 0.01
FOG_LENGTH_M = 21.24
FOG_EMISSION = srgb_to_linear([0.89, 0.653408, 0.4005]) * 2.0
FOG_ALBEDO = srgb_to_linear([0.909804, 0.639216, 0.541176])
FOG_SKY_LIGHT = 1.08 * (0.8 * np.array([0.191, 0.292, 0.908]) + 0.2 * np.array([0.041, 0.030, 0.020]))
FOG_RADIANCE = FOG_EMISSION + FOG_ALBEDO * FOG_SKY_LIGHT


def fog_transmittance(depth: np.ndarray) -> np.ndarray:
    """Share of a surface's colour the release's fog keeps, from the view-axis depth (m). No depth (sky,
    inf, NaN or 0) counts as the end of the fog volume."""
    depth = np.asarray(depth, np.float64)
    reach = np.where(np.isfinite(depth) & (depth > 0), np.minimum(depth, FOG_LENGTH_M), FOG_LENGTH_M)
    return np.exp(-FOG_DENSITY * reach)


def apply_fog(scene: np.ndarray, depth: np.ndarray, radiance=FOG_RADIANCE) -> np.ndarray:
    t = fog_transmittance(depth)[..., None]
    return scene * t + np.asarray(radiance) * (1 - t) ** 2


# The release's glow (Godot 4.4 copy.glsl MODE_GLOW and tonemap.glsl). world.tscn turns on glow level 3
# alone (normalised to weight 1), with strength 0.71 and bloom 0.09, blended as soft light. The rest are
# Godot's defaults: intensity 0.8, HDR threshold 1, HDR scale 2, luminance cap 12, bicubic upscaling.
# Level n is n successive passes, each halving the size, then a 9-tap Gaussian and the strength. The
# first pass also keeps only the light above the threshold, with the bloom share as a floor.
GLOW_LEVEL = 3
GLOW_STRENGTH = 0.71
GLOW_BLOOM = 0.09
GLOW_INTENSITY = 0.8
GLOW_HDR_THRESHOLD, GLOW_HDR_SCALE, GLOW_LUMINANCE_CAP = 1.0, 2.0, 12.0
GLOW_KERNEL = np.array([0.0285, 0.0672, 0.1240, 0.1790, 0.2024, 0.1790, 0.1240, 0.0672, 0.0285])
# First pass: samples are divided by 1 + luma / cap before blurring, and the blur result is multiplied
# back (graphicrants' tone-mapped averaging), so single bright pixels do not dominate.
GLOW_FIREFLY = np.array([0.299, 0.587, 0.114]) / max(GLOW_LUMINANCE_CAP, 6.0)


def _tile_index(size: int, reach: int = 4) -> np.ndarray:
    """The pixel copy.glsl's blur reads for each position from -reach to size + reach - 1. Tiles fetch
    pixel pairs whose first member is clamped to [0, size - 2], so past an edge the last two alternate."""
    q = np.arange(-reach, size + reach)
    odd = q & 1
    return np.clip(q - odd, 0, size - 2) + odd


def _glow_blur(image: np.ndarray) -> np.ndarray:
    h, w = image.shape[:2]
    rows = image[:, _tile_index(w)]
    image = sum(GLOW_KERNEL[k] * rows[:, k:k + w] for k in range(9))
    columns = image[_tile_index(h)]
    return sum(GLOW_KERNEL[k] * columns[k:k + h] for k in range(9))


def _half(image: np.ndarray) -> np.ndarray:
    """Bilinear samples at the pixel centres of a grid half the size: means of 2 x 2 pixels."""
    h, w = image.shape[0] // 2, image.shape[1] // 2
    return image[:2 * h, :2 * w].reshape(h, 2, w, 2, image.shape[2]).mean(axis=(1, 3))


def _bspline_axis(size_out: int, size_in: int):
    """Texels and cubic B-spline weights (tonemap.glsl texture2D_bicubic) for each output pixel centre."""
    x = (np.arange(size_out) + 0.5) * size_in / size_out - 0.5
    i = np.floor(x).astype(int)
    f = (x - i)[:, None]
    weights = np.hstack([(f * (f * (-f + 3) - 3) + 1), (f * f * (3 * f - 6) + 4), (f * (f * (-3 * f + 3) + 3) + 1), f ** 3]) / 6
    return np.clip(i[:, None] + np.arange(-1, 3), 0, size_in - 1), weights


def _bicubic_resize(image: np.ndarray, height: int, width: int) -> np.ndarray:
    rows, row_weights = _bspline_axis(height, image.shape[0])
    columns, column_weights = _bspline_axis(width, image.shape[1])
    image = np.einsum("ok,okwc->owc", row_weights, image[rows])
    return np.einsum("ok,hokc->hoc", column_weights, image[:, columns])


def release_glow(scene: np.ndarray) -> np.ndarray:
    """The release's glow at full size, in linear colour before its tone mapping, for a linear scene
    picture (H, W, 3) already in the release's units (exposure applied). H and W must divide by 8."""
    scene = np.asarray(scene, np.float64)[..., :3]
    level = _half(scene)
    level = level / (1 + level @ GLOW_FIREFLY)[..., None]
    level = _glow_blur(level)
    level = level / (1 - level @ GLOW_FIREFLY)[..., None] * GLOW_STRENGTH
    t = np.clip((level.max(axis=-1) - GLOW_HDR_THRESHOLD) / GLOW_HDR_SCALE, 0, 1)
    level = np.minimum(level * np.maximum(t * t * (3 - 2 * t), GLOW_BLOOM)[..., None], GLOW_LUMINANCE_CAP)
    for _ in range(GLOW_LEVEL - 1):
        level = _glow_blur(_half(level)) * GLOW_STRENGTH
    return _bicubic_resize(level, *scene.shape[:2]) * GLOW_INTENSITY


def soft_light(color: np.ndarray, glow: np.ndarray) -> np.ndarray:
    """tonemap.glsl apply_glow in soft-light mode, both in display sRGB 0..1. The glow, mapped to 0.5..1,
    only ever brightens."""
    g = np.clip(glow, 0.0, 1.0)
    dark = color + g * (4 * color * (4 * color + 1) * (color - 1) + 7 * color)
    light = color + g * (np.sqrt(np.maximum(color, 0.0)) - color)
    return np.where(color <= 0.25, dark, light)


def release_post(hdr: np.ndarray, cube: np.ndarray, exposure: float = 1.0, *, depth: np.ndarray | None = None,
                 glow: bool = False, dof: tuple[np.ndarray, float] | None = None, fxaa: bool = False) -> np.ndarray:
    """Linear scene colour (H, W, 3) to the release's displayed 8-bit sRGB.

    `exposure` scales Isaac's linear colour into the release's units. With `depth` (view-axis metres,
    same size) the release's volumetric fog is added first. With `dof` (view-axis depth, near-blur distance)
    the release's depth of field follows, on linear colour as Godot runs it (release_dof.py). With `fxaa` the
    release's FXAA then smooths the colour (release_fxaa.py); the glow is built from the scene before it, as
    Godot's is. With `glow` the glow is laid over the tone-mapped picture."""
    scene = np.asarray(hdr, np.float64)[..., :3] * exposure
    if depth is not None:
        scene = apply_fog(scene, depth)
    if dof is not None:
        from simulation import release_dof
        scene = release_dof.apply(scene.astype(np.float32), dof[0], dof[1]).astype(np.float64)
    shown = scene
    if fxaa:
        from simulation.release_fxaa import fxaa as release_fxaa
        shown = release_fxaa(scene)
    color = linear_to_srgb(tonemap_agx(shown))
    if glow:
        color = soft_light(color, linear_to_srgb(tonemap_agx(release_glow(scene))))
    graded = sample_lut(color, cube)
    # Halves round up, as the GPU kernel does (gpu_present.compose_graded).
    return np.clip(np.floor(graded * 255 + 0.5), 0, 255).astype(np.uint8)


@dataclass(frozen=True)
class ReleaseGrade:
    """How the native player grades RTX's linear colour as the release does (run_native_gameplay --grade
    release): the release's colour-correction cube, the exposure fitted between the two renderers, and
    whether the release's fog, glow, depth of field and FXAA are reproduced."""
    cube: np.ndarray
    exposure: float
    fog: bool = False
    glow: bool = False
    dof: bool = False          # the release's depth of field (release_dof.py), with the frame's near distance
    fxaa: bool = False         # the release's FXAA (release_fxaa.py), where the game has it on (settings.gd ss_aa)

    def apply(self, hdr: np.ndarray, depth: np.ndarray | None = None, near: float | None = None,
              aa: bool = True) -> np.ndarray:
        """`near`: this frame's near-blur distance (None: no blur); `aa`: whether the game has its FXAA on."""
        if (self.fog or (self.dof and near is not None)) and depth is None:
            raise ValueError("The release's fog and depth of field need the view depth")
        dof = (depth, near) if self.dof and near is not None else None
        return release_post(hdr, self.cube, self.exposure, depth=depth if self.fog else None, glow=self.glow, dof=dof,
                            fxaa=self.fxaa and aa)

    @classmethod
    def load(cls, data: Path) -> "ReleaseGrade":
        """From <data>/release-grade.json: {"lut": file in <data>, "exposure_stops", "fog", "glow", "dof", "fxaa"}."""
        settings = json.loads((data / "release-grade.json").read_text(encoding="utf-8"))
        return cls(load_color_lut(data / settings["lut"]), 2.0 ** settings["exposure_stops"],
                   bool(settings.get("fog", False)), bool(settings.get("glow", False)), bool(settings.get("dof", False)),
                   bool(settings.get("fxaa", False)))
