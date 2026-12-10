"""Compose and show the player's picture on the GPU (run_native_gameplay.py with the game panel).

The CPU path copies the player camera's RTX colour and depth, and the cut-away pass's colour and depth,
to host memory, blends them with numpy (`PlayerCameraFade.compose`), lays the released 2D interface
over the result (`run_native_gameplay.composite`) and uploads it again for the panel. On the RTX laptop
that took about 50 ms of every frame. Here the same arithmetic runs in one Warp kernel on the
annotators' device buffers, and the panel's image provider reads the result straight from GPU memory
(`omni.ui.ByteImageProvider.set_bytes_data_from_gpu`).

The kernel reproduces the CPU path bit for bit: the cut-away uses the same float32 depth test, and
the interface (its colour already multiplied by alpha, the colour it was drawn over taken out as in
`picture_compose.clean_interface`) is laid over with the same integer rounding as
`picture_compose.interface_over` (DIV255). Check runs
compare both paths on their logged frames (`matches_cpu`); test_gpu_present.py does the same offline.
The panel shows the result with `GamePanel.present_gpu`.

With the release grade (run_native_gameplay --grade release, a picture_compose.ReleaseGrade) the
kernels take RTX's linear colour (HdrColor annotators) and apply the release's exposure, optionally
its fog, AgX, optionally its glow, and its colour-correction texture before the interface:
`compose_graded` in one pass, or with glow `store_scene`, three levels of `glow_half`,
`glow_blur_rows` and `glow_blur_columns`, then `compose_glowed`. They agree with the CPU reference
(picture_compose.release_post) to within one level per channel.
"""
from __future__ import annotations

import numpy as np
import warp as wp

# Each presented frame gets its own output buffer: the panel may read a buffer after the next frame
# has been composed, so three are kept in rotation (the CPU path keeps three byte strings likewise).
RING = 3


@wp.kernel
def clean_ui(ui: wp.array3d(dtype=wp.uint8), background: wp.vec3i):
    """picture_compose.clean_interface: take out the colour the interface was drawn over, in place."""
    y, x = wp.tid()
    alpha = wp.int32(ui[y, x, 3])
    for c in range(3):
        t = background[c] * (255 - alpha) + 128
        ui[y, x, c] = wp.uint8(wp.max(wp.int32(ui[y, x, c]) - (((t >> 8) + t) >> 8), 0))


@wp.kernel
def compose(fg: wp.array3d(dtype=wp.uint8), fg_depth: wp.array2d(dtype=wp.float32),
            bg: wp.array3d(dtype=wp.uint8), bg_depth: wp.array2d(dtype=wp.float32),
            threshold: wp.array2d(dtype=wp.float32), ui: wp.array3d(dtype=wp.uint8),
            use_fade: wp.int32, out: wp.array3d(dtype=wp.uint8)):
    y, x = wp.tid()
    cut = False
    if use_fade != 0:
        # PlayerCameraFade.compose: the released paper shader discards near fragments of fade-enabled
        # art, so where the player camera sees such art nearer than the dithered threshold and the
        # cut-away pass sees something farther (or nothing), show the cut-away pass.
        d = fg_depth[y, x]
        far = bg_depth[y, x]
        cut = d > 0.0 and d < threshold[y, x] and (far > d + 0.02 or not wp.isfinite(far))
    alpha = wp.int32(ui[y, x, 3])
    for c in range(3):
        v = wp.int32(fg[y, x, c])
        if cut:
            v = wp.int32(bg[y, x, c])
        # picture_compose.interface_over: the interface's colour arrives multiplied by its alpha, so
        # ui + DIV255(world*(255-a)), rounded, kept within 8 bits.
        t = v * (255 - alpha) + 128
        out[y, x, c] = wp.uint8(wp.min((((t >> 8) + t) >> 8) + wp.int32(ui[y, x, c]), 255))
    out[y, x, 3] = wp.uint8(255)


@wp.func
def agx_curve(x: float) -> float:
    # picture_compose.tonemap_agx: Godot 4.4's polynomial for the AgX sigmoid.
    x2 = x * x
    x4 = x2 * x2
    return 0.021 * x + 4.0111 * x2 - 25.682 * x2 * x + 70.359 * x4 - 74.778 * x4 * x + 27.069 * x4 * x2


@wp.func
def agx_channel(c: float) -> float:
    lo = -12.4739311883324
    hi = 4.02606881166759
    return wp.pow(agx_curve((wp.clamp(wp.log2(c), lo, hi) - lo) / (hi - lo)), 2.4)


@wp.func
def srgb(c: float) -> float:
    c = wp.clamp(c, 0.0, 1.0)
    if c < 0.0031308:
        return 12.92 * c
    return 1.055 * wp.pow(c, 1.0 / 2.4) - 0.055


@wp.func
def lut_coordinate(c: float, size: int) -> float:
    return wp.clamp(c * float(size) - 0.5, 0.0, float(size - 1))


@wp.func
def pixel(image: wp.array3d(dtype=wp.float32), y: int, x: int):
    return wp.vec3(image[y, x, 0], image[y, x, 1], image[y, x, 2])


@wp.func
def scene_colour(fg: wp.array3d(dtype=wp.float32), fg_depth: wp.array2d(dtype=wp.float32),
                 bg: wp.array3d(dtype=wp.float32), bg_depth: wp.array2d(dtype=wp.float32),
                 threshold: wp.array2d(dtype=wp.float32), use_fade: wp.int32, exposure: float,
                 use_fog: wp.int32, fog: wp.vec3, fog_density: float, fog_length: float, y: int, x: int):
    """The cut-away composition of linear colour, scaled into the release's units, with the release's
    fog (the scene colour of picture_compose.release_post)."""
    cut = False
    d = fg_depth[y, x]
    if use_fade != 0:
        far = bg_depth[y, x]
        cut = d > 0.0 and d < threshold[y, x] and (far > d + 0.02 or not wp.isfinite(far))
    c = wp.vec3(fg[y, x, 0], fg[y, x, 1], fg[y, x, 2])
    if cut:
        c = wp.vec3(bg[y, x, 0], bg[y, x, 1], bg[y, x, 2])
        d = bg_depth[y, x]
    c = c * exposure
    if use_fog != 0:
        # picture_compose.apply_fog: keep T of the surface, add the fog's light times (1 - T)^2.
        reach = fog_length
        if wp.isfinite(d) and d > 0.0:
            reach = wp.min(d, fog_length)
        t = wp.exp(-fog_density * reach)
        c = c * t + fog * ((1.0 - t) * (1.0 - t))
    return c


@wp.func
def display(c: wp.vec3, inset: wp.mat33, outset: wp.mat33):
    """AgX, then sRGB encoding (picture_compose.tonemap_agx and linear_to_srgb)."""
    c = inset * wp.vec3(wp.max(c[0], 2e-10), wp.max(c[1], 2e-10), wp.max(c[2], 2e-10))
    c = outset * wp.vec3(agx_channel(c[0]), agx_channel(c[1]), agx_channel(c[2]))
    return wp.vec3(srgb(c[0]), srgb(c[1]), srgb(c[2]))


@wp.func
def finish(c: wp.vec3, lut: wp.array4d(dtype=wp.float32), ui: wp.array3d(dtype=wp.uint8),
           out: wp.array3d(dtype=wp.uint8), y: int, x: int):
    """Write one pixel: the colour-correction texture (Godot's texel centres, trilinear), rounding to 8
    bits, and the interface laid over it as in compose()."""
    size = lut.shape[0]
    tr = lut_coordinate(c[0], size)
    tg = lut_coordinate(c[1], size)
    tb = lut_coordinate(c[2], size)
    r0 = int(wp.floor(tr))
    g0 = int(wp.floor(tg))
    b0 = int(wp.floor(tb))
    r1 = wp.min(r0 + 1, size - 1)
    g1 = wp.min(g0 + 1, size - 1)
    b1 = wp.min(b0 + 1, size - 1)
    fr = tr - float(r0)
    fg_ = tg - float(g0)
    fb = tb - float(b0)
    alpha = wp.int32(ui[y, x, 3])
    for k in range(3):
        lower = (lut[b0, g0, r0, k] * (1.0 - fr) + lut[b0, g0, r1, k] * fr) * (1.0 - fg_) \
            + (lut[b0, g1, r0, k] * (1.0 - fr) + lut[b0, g1, r1, k] * fr) * fg_
        upper = (lut[b1, g0, r0, k] * (1.0 - fr) + lut[b1, g0, r1, k] * fr) * (1.0 - fg_) \
            + (lut[b1, g1, r0, k] * (1.0 - fr) + lut[b1, g1, r1, k] * fr) * fg_
        v = wp.clamp(int(wp.floor((lower * (1.0 - fb) + upper * fb) * 255.0 + 0.5)), 0, 255)
        t = v * (255 - alpha) + 128
        out[y, x, k] = wp.uint8(wp.min((((t >> 8) + t) >> 8) + wp.int32(ui[y, x, k]), 255))
    out[y, x, 3] = wp.uint8(255)


@wp.kernel
def compose_graded(fg: wp.array3d(dtype=wp.float32), fg_depth: wp.array2d(dtype=wp.float32),
                   bg: wp.array3d(dtype=wp.float32), bg_depth: wp.array2d(dtype=wp.float32),
                   threshold: wp.array2d(dtype=wp.float32), ui: wp.array3d(dtype=wp.uint8),
                   use_fade: wp.int32, exposure: float, use_fog: wp.int32, fog: wp.vec3,
                   fog_density: float, fog_length: float, inset: wp.mat33, outset: wp.mat33,
                   lut: wp.array4d(dtype=wp.float32), out: wp.array3d(dtype=wp.uint8)):
    """compose() on linear colour followed by the release's fog and grade (picture_compose.release_post)."""
    y, x = wp.tid()
    c = scene_colour(fg, fg_depth, bg, bg_depth, threshold, use_fade, exposure, use_fog, fog, fog_density, fog_length, y, x)
    finish(display(c, inset, outset), lut, ui, out, y, x)


# The release's depth of field (release_dof.py: Godot 4.4's LOW-quality hexagon bokeh), step for step as the
# numpy reference: the scene with each pixel's signed blur size, two half-resolution gathers, the composite.
@wp.func
def sample4(image: wp.array3d(dtype=wp.float32), y: float, x: float):
    """Bilinear lookup at texel coordinates, clamped to the edge (release_dof._sample)."""
    h = image.shape[0]
    w = image.shape[1]
    y = wp.clamp(y, 0.0, float(h - 1))
    x = wp.clamp(x, 0.0, float(w - 1))
    y0 = int(wp.floor(y))
    x0 = int(wp.floor(x))
    y1 = wp.min(y0 + 1, h - 1)
    x1 = wp.min(x0 + 1, w - 1)
    fy = y - float(y0)
    fx = x - float(x0)
    a = wp.vec4(image[y0, x0, 0], image[y0, x0, 1], image[y0, x0, 2], image[y0, x0, 3])
    b = wp.vec4(image[y0, x1, 0], image[y0, x1, 1], image[y0, x1, 2], image[y0, x1, 3])
    c = wp.vec4(image[y1, x0, 0], image[y1, x0, 1], image[y1, x0, 2], image[y1, x0, 3])
    d = wp.vec4(image[y1, x1, 0], image[y1, x1, 1], image[y1, x1, 2], image[y1, x1, 3])
    top = a * (1.0 - fx) + b * fx
    bottom = c * (1.0 - fx) + d * fx
    return top * (1.0 - fy) + bottom * fy


@wp.func
def dof_smoothstep(e0: float, e1: float, x: float):
    t = wp.clamp((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


@wp.func
def dof_gather(image: wp.array3d(dtype=wp.float32), centre: wp.vec4, cy: float, cx: float, dy: float, dx: float,
               blur: float, steps: int):
    """bokeh_dof.glsl weighted_filter_dir (release_dof._gather)."""
    accum = centre
    scale = blur / float(steps)
    for i in range(-steps, steps + 1):
        if i != 0:
            radius = float(i) * scale
            s = sample4(image, cy + dy * radius, cx + dx * radius)
            limit = wp.abs(centre[3])
            if s[3] < centre[3]:
                limit = wp.abs(s[3])
            m = dof_smoothstep(wp.abs(radius) - 0.5, wp.abs(radius) + 0.5, limit)
            accum = accum + centre + (s - centre) * m
    return accum / float(2 * steps + 1)


@wp.kernel
def dof_store(fg: wp.array3d(dtype=wp.float32), fg_depth: wp.array2d(dtype=wp.float32),
              bg: wp.array3d(dtype=wp.float32), bg_depth: wp.array2d(dtype=wp.float32),
              threshold: wp.array2d(dtype=wp.float32), use_fade: wp.int32, exposure: float, use_fog: wp.int32,
              fog: wp.vec3, fog_density: float, fog_length: float, near: float, transition: float, size: float,
              scene: wp.array3d(dtype=wp.float32)):
    """The scene colour (as store_scene) and the visible surface's signed blur size (release_dof.blur_sizes)."""
    y, x = wp.tid()
    c = scene_colour(fg, fg_depth, bg, bg_depth, threshold, use_fade, exposure, use_fog, fog, fog_density, fog_length, y, x)
    d = fg_depth[y, x]
    if use_fade != 0:
        far = bg_depth[y, x]
        if d > 0.0 and d < threshold[y, x] and (far > d + 0.02 or not wp.isfinite(far)):
            d = far
    blur = 0.0
    if wp.isfinite(d) and d > 0.0 and d < near:
        blur = -(1.0 - dof_smoothstep(near - transition, near, d)) * size
    scene[y, x, 0] = c[0]
    scene[y, x, 1] = c[1]
    scene[y, x, 2] = c[2]
    scene[y, x, 3] = blur


@wp.kernel
def dof_first(full: wp.array3d(dtype=wp.float32), first: wp.array3d(dtype=wp.float32), blur: float, steps: int):
    """Half resolution, reading full-resolution centres: the gather along (0, 1)."""
    py, px = wp.tid()
    rows = float(full.shape[0])
    cols = float(full.shape[1])
    h = float(first.shape[0])
    w = float(first.shape[1])
    cy = (float(py) + 0.25) * rows / h - 0.5
    cx = (float(px) + 0.25) * cols / w - 0.5
    r = dof_gather(full, sample4(full, cy, cx), cy, cx, rows / h, 0.0, blur, steps)
    for k in range(4):
        first[py, px, k] = r[k]


@wp.kernel
def dof_second(first: wp.array3d(dtype=wp.float32), second: wp.array3d(dtype=wp.float32), blur: float, steps: int):
    """The two other hexagon directions: the minimum of the colours, the mean of the sizes."""
    py, px = wp.tid()
    centre = wp.vec4(first[py, px, 0], first[py, px, 1], first[py, px, 2], first[py, px, 3])
    a = dof_gather(first, centre, float(py), float(px), 0.5, 0.8660254037844386, blur, steps)
    b = dof_gather(first, centre, float(py), float(px), 0.5, -0.8660254037844386, blur, steps)
    for k in range(3):
        second[py, px, k] = wp.min(a[k], b[k])
    second[py, px, 3] = (a[3] + b[3]) * 0.5


@wp.kernel
def dof_composite(full: wp.array3d(dtype=wp.float32), second: wp.array3d(dtype=wp.float32),
                  scene: wp.array3d(dtype=wp.float32)):
    """Full resolution: near blur spreads over sharp pixels, nothing else changes them."""
    y, x = wp.tid()
    rows = float(full.shape[0])
    cols = float(full.shape[1])
    blurred = sample4(second, (float(y) + 0.5) * float(second.shape[0]) / rows - 0.5,
                      (float(x) + 0.5) * float(second.shape[1]) / cols - 0.5)
    own = full[y, x, 3]
    amount = wp.clamp(wp.abs(own), 0.0, 1.0)
    if blurred[3] < own:
        amount = wp.clamp(wp.max(wp.abs(own), wp.abs(blurred[3])), 0.0, 1.0)
    for k in range(3):
        scene[y, x, k] = full[y, x, k] + amount * (blurred[k] - full[y, x, k])


@wp.kernel
def compose_scene(scene: wp.array3d(dtype=wp.float32), inset: wp.mat33, outset: wp.mat33,
                  lut: wp.array4d(dtype=wp.float32), ui: wp.array3d(dtype=wp.uint8), out: wp.array3d(dtype=wp.uint8)):
    """Grade a stored scene and lay the interface over it (compose_graded after the scene colour)."""
    y, x = wp.tid()
    finish(display(pixel(scene, y, x), inset, outset), lut, ui, out, y, x)


# The release's glow (picture_compose.release_glow), as three levels of halving and blurring, then a
# full-size pass that grades the scene with the glow laid over it.

@wp.func
def sample3(image: wp.array3d(dtype=wp.float32), y: float, x: float):
    """Bilinear lookup of the first three channels at texel coordinates, clamped to the edge (release_fxaa.sample)."""
    h = image.shape[0]
    w = image.shape[1]
    y = wp.clamp(y, 0.0, float(h - 1))
    x = wp.clamp(x, 0.0, float(w - 1))
    y0 = int(wp.floor(y))
    x0 = int(wp.floor(x))
    y1 = wp.min(y0 + 1, h - 1)
    x1 = wp.min(x0 + 1, w - 1)
    fy = y - float(y0)
    fx = x - float(x0)
    top = pixel(image, y0, x0) * (1.0 - fx) + pixel(image, y0, x1) * fx
    bottom = pixel(image, y1, x0) * (1.0 - fx) + pixel(image, y1, x1) * fx
    return top * (1.0 - fy) + bottom * fy


@wp.func
def fxaa_luma(c: wp.vec3):
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


@wp.kernel
def fxaa_pass(scene: wp.array3d(dtype=wp.float32), out: wp.array3d(dtype=wp.float32)):
    """release_fxaa.fxaa: the release's FXAA (tonemap.glsl do_fxaa) on a stored scene in the release's units."""
    y, x = wp.tid()
    fy = float(y)
    fx = float(x)
    nw = sample3(scene, fy - 0.5, fx - 0.5)
    ne = sample3(scene, fy - 0.5, fx + 0.5)
    sw = sample3(scene, fy + 0.5, fx - 0.5)
    se = sample3(scene, fy + 0.5, fx + 0.5)
    l_nw = fxaa_luma(nw)
    l_ne = fxaa_luma(ne)
    l_sw = fxaa_luma(sw)
    l_se = fxaa_luma(se)
    l_m = fxaa_luma(pixel(scene, y, x))
    l_min = wp.min(l_m, wp.min(wp.min(l_nw, l_ne), wp.min(l_sw, l_se)))
    l_max = wp.max(l_m, wp.max(wp.max(l_nw, l_ne), wp.max(l_sw, l_se)))
    dx = -((l_nw + l_ne) - (l_sw + l_se))
    dy = (l_nw + l_sw) - (l_ne + l_se)
    reduce = wp.max((l_nw + l_ne + l_sw + l_se) * (0.25 / 8.0), 1.0 / 128.0)   # REDUCE_MUL, REDUCE_MIN
    scale = 1.0 / (wp.min(wp.abs(dx), wp.abs(dy)) + reduce)
    dx = wp.clamp(dx * scale, -8.0, 8.0)                                         # SPAN_MAX pixels
    dy = wp.clamp(dy * scale, -8.0, 8.0)
    a = 0.5 * (sample3(scene, fy + dy * (1.0 / 3.0 - 0.5), fx + dx * (1.0 / 3.0 - 0.5))
               + sample3(scene, fy + dy * (2.0 / 3.0 - 0.5), fx + dx * (2.0 / 3.0 - 0.5)))
    b = a * 0.5 + 0.25 * (sample3(scene, fy - 0.5 * dy, fx - 0.5 * dx) + sample3(scene, fy + 0.5 * dy, fx + 0.5 * dx))
    l_b = fxaa_luma(b)
    c = b
    if l_b < l_min or l_b > l_max:
        c = a
    for k in range(3):
        out[y, x, k] = c[k]


@wp.kernel
def store_scene(fg: wp.array3d(dtype=wp.float32), fg_depth: wp.array2d(dtype=wp.float32),
                bg: wp.array3d(dtype=wp.float32), bg_depth: wp.array2d(dtype=wp.float32),
                threshold: wp.array2d(dtype=wp.float32), use_fade: wp.int32, exposure: float, use_fog: wp.int32,
                fog: wp.vec3, fog_density: float, fog_length: float, scene: wp.array3d(dtype=wp.float32)):
    y, x = wp.tid()
    c = scene_colour(fg, fg_depth, bg, bg_depth, threshold, use_fade, exposure, use_fog, fog, fog_density, fog_length, y, x)
    for k in range(3):
        scene[y, x, k] = c[k]


@wp.func
def tile_index(q: int, size: int):
    # picture_compose._tile_index: past an edge, copy.glsl's tiles read the last two pixels alternately.
    odd = q & 1
    return wp.clamp(q - odd, 0, size - 2) + odd


@wp.func
def glow_weight(k: int):
    # picture_compose.GLOW_KERNEL: copy.glsl's 9-tap Gaussian, centred on k = 4.
    d = wp.abs(k - 4)
    w = 0.0285
    if d == 0:
        w = 0.2024
    elif d == 1:
        w = 0.1790
    elif d == 2:
        w = 0.1240
    elif d == 3:
        w = 0.0672
    return w


@wp.kernel
def glow_half(source: wp.array3d(dtype=wp.float32), target: wp.array3d(dtype=wp.float32),
              first: wp.int32, firefly: wp.vec3):
    """2 x 2 means; the first level also divides out fireflies (picture_compose.GLOW_FIREFLY)."""
    y, x = wp.tid()
    c = 0.25 * (pixel(source, 2 * y, 2 * x) + pixel(source, 2 * y, 2 * x + 1) + pixel(source, 2 * y + 1, 2 * x)
                + pixel(source, 2 * y + 1, 2 * x + 1))
    if first != 0:
        c = c / (1.0 + wp.dot(c, firefly))
    for k in range(3):
        target[y, x, k] = c[k]


@wp.kernel
def glow_blur_rows(source: wp.array3d(dtype=wp.float32), target: wp.array3d(dtype=wp.float32)):
    y, x = wp.tid()
    width = source.shape[1]
    c = wp.vec3()
    for k in range(9):
        j = tile_index(x + k - 4, width)
        c += glow_weight(k) * pixel(source, y, j)
    for k in range(3):
        target[y, x, k] = c[k]


@wp.kernel
def glow_blur_columns(source: wp.array3d(dtype=wp.float32), target: wp.array3d(dtype=wp.float32),
                      first: wp.int32, firefly: wp.vec3, strength: float, hdr_threshold: float,
                      hdr_scale: float, bloom: float, luminance_cap: float):
    """The vertical blur, the strength, and on the first level the fireflies multiplied back in and only
    the light over the HDR threshold kept (with the bloom share as a floor), as copy.glsl does."""
    y, x = wp.tid()
    height = source.shape[0]
    c = wp.vec3()
    for k in range(9):
        i = tile_index(y + k - 4, height)
        c += glow_weight(k) * pixel(source, i, x)
    if first != 0:
        c = c / (1.0 - wp.dot(c, firefly)) * strength
        t = wp.clamp((wp.max(c[0], wp.max(c[1], c[2])) - hdr_threshold) / hdr_scale, 0.0, 1.0)
        feedback = wp.max(t * t * (3.0 - 2.0 * t), bloom)
        c = wp.vec3(wp.min(c[0] * feedback, luminance_cap), wp.min(c[1] * feedback, luminance_cap),
                    wp.min(c[2] * feedback, luminance_cap))
    else:
        c = c * strength
    for k in range(3):
        target[y, x, k] = c[k]


@wp.func
def bspline(f: float, k: int):
    # tonemap.glsl w0..w3: the cubic B-spline weights Godot upscales the glow with.
    w = f * f * f / 6.0
    if k == 0:
        w = (f * (f * (-f + 3.0) - 3.0) + 1.0) / 6.0
    elif k == 1:
        w = (f * f * (3.0 * f - 6.0) + 4.0) / 6.0
    elif k == 2:
        w = (f * (f * (-3.0 * f + 3.0) + 3.0) + 1.0) / 6.0
    return w


@wp.func
def soft_light_channel(c: float, g: float):
    # picture_compose.soft_light (tonemap.glsl apply_glow, soft light).
    g = wp.clamp(g, 0.0, 1.0)
    if c <= 0.25:
        return c + g * (4.0 * c * (4.0 * c + 1.0) * (c - 1.0) + 7.0 * c)
    return c + g * (wp.sqrt(wp.max(c, 0.0)) - c)


@wp.kernel
def compose_glowed(scene: wp.array3d(dtype=wp.float32), glow: wp.array3d(dtype=wp.float32), intensity: float,
                   inset: wp.mat33, outset: wp.mat33, lut: wp.array4d(dtype=wp.float32),
                   ui: wp.array3d(dtype=wp.uint8), out: wp.array3d(dtype=wp.uint8)):
    y, x = wp.tid()
    h = glow.shape[0]
    w = glow.shape[1]
    gy = (float(y) + 0.5) * float(h) / float(scene.shape[0]) - 0.5
    gx = (float(x) + 0.5) * float(w) / float(scene.shape[1]) - 0.5
    iy = int(wp.floor(gy))
    ix = int(wp.floor(gx))
    fy = gy - float(iy)
    fx = gx - float(ix)
    g = wp.vec3()
    for a in range(4):
        row = wp.clamp(iy - 1 + a, 0, h - 1)
        for b in range(4):
            col = wp.clamp(ix - 1 + b, 0, w - 1)
            g += (bspline(fy, a) * bspline(fx, b)) * pixel(glow, row, col)
    g = display(g * intensity, inset, outset)
    c = display(pixel(scene, y, x), inset, outset)
    finish(wp.vec3(soft_light_channel(c[0], g[0]), soft_light_channel(c[1], g[1]), soft_light_channel(c[2], g[2])),
           lut, ui, out, y, x)


@wp.kernel
def to_float32(source: wp.array3d(dtype=wp.float16), target: wp.array3d(dtype=wp.float32)):
    y, x, k = wp.tid()
    target[y, x, k] = wp.float32(source[y, x, k])


def as_image(array, height, width):
    """View an annotator's device buffer as (height, width, 4) uint8 colour or (height, width) depth."""
    if array.dtype == wp.uint8:
        return array.reshape((height, width, 4))
    return array.reshape((height, width))


class GpuPresenter:
    """`grade`: None to show RTX's own colour (rgb annotators), or a picture_compose.ReleaseGrade to grade
    linear colour (HdrColor annotators) as the release does."""

    def __init__(self, size, threshold: np.ndarray, device: str = "cuda:0", grade=None):
        width, height = size
        self.size, self.device = (width, height), device
        self.grade = None
        if grade is not None:
            from simulation import picture_compose as pc
            self.grade = {"lut": wp.array(np.ascontiguousarray(grade.cube, np.float32), dtype=wp.float32, device=device),
                          "exposure": float(grade.exposure), "use_fog": int(grade.fog),
                          "fog": wp.vec3(*pc.FOG_RADIANCE.tolist()), "fog_density": pc.FOG_DENSITY, "fog_length": pc.FOG_LENGTH_M,
                          "inset": wp.mat33(*pc.AGX_INSET.ravel().tolist()), "outset": wp.mat33(*pc.AGX_OUTSET.ravel().tolist())}
            self.linear = {}
            self.dof = None
            if getattr(grade, "dof", False):
                # The scene with each pixel's blur size, two half-resolution gathers, the blurred scene.
                from simulation import release_dof
                self.dof = {"full": wp.empty((height, width, 4), dtype=wp.float32, device=device),
                            "first": wp.empty((height >> 1, width >> 1, 4), dtype=wp.float32, device=device),
                            "second": wp.empty((height >> 1, width >> 1, 4), dtype=wp.float32, device=device),
                            "scene": wp.empty((height, width, 3), dtype=wp.float32, device=device),
                            "size": release_dof.size_px(height), "transition": release_dof.NEAR_TRANSITION_M,
                            "steps": release_dof.STEPS}
            self.glow = None
            if grade.glow:
                # The scene in the release's units, then (halved, blurred) pairs for each glow level.
                self.glow = {"scene": wp.empty((height, width, 3), dtype=wp.float32, device=device),
                             "levels": [tuple(wp.empty((height >> n, width >> n, 3), dtype=wp.float32, device=device)
                                              for _ in range(2)) for n in range(1, pc.GLOW_LEVEL + 1)],
                             "firefly": wp.vec3(*pc.GLOW_FIREFLY.tolist()),
                             "first_pass": [pc.GLOW_STRENGTH, pc.GLOW_HDR_THRESHOLD, pc.GLOW_HDR_SCALE, pc.GLOW_BLOOM,
                                            pc.GLOW_LUMINANCE_CAP], "intensity": pc.GLOW_INTENSITY}
            self.fxaa = None
            if getattr(grade, "fxaa", False):
                # The scene in the release's units (when no depth of field or glow stores one) and its FXAA.
                self.fxaa = {"scene": wp.empty((height, width, 3), dtype=wp.float32, device=device),
                             "out": wp.empty((height, width, 3), dtype=wp.float32, device=device)}
        self.threshold = wp.array(threshold.astype(np.float32), dtype=wp.float32, device=device)
        # Page-locked host memory lets the interface upload run as a direct copy.
        self.ui_host = wp.empty((height, width, 4), dtype=wp.uint8, device="cpu",
                                pinned=wp.get_device(device).is_cuda)
        self.ui = wp.empty((height, width, 4), dtype=wp.uint8, device=device)
        self.outputs = [wp.empty((height, width, 4), dtype=wp.uint8, device=device) for _ in range(RING)]
        self.next = 0
        # Stand-ins for the cut-away pass while it is not used (no fade groups near the camera).
        self.no_bg = wp.zeros((height, width, 4), dtype=wp.uint8, device=device)
        self.no_bg_depth = wp.zeros((height, width), dtype=wp.float32, device=device)

    def compose(self, fg, fg_depth, overlay_pixels: bytes, bg=None, bg_depth=None, near: float | None = None,
                aa: bool = True, background=None):
        """Blend one frame. `fg`, `fg_depth`, `bg`, `bg_depth` are annotator device arrays; `bg` and
        `bg_depth` are None when the cut-away pass is not in use. `near`: the release camera's near-blur distance
        this frame (release_dof.frame_near_distance), for a grade with the release's depth of field. `aa`: whether
        the game has its FXAA on this frame (settings.gd ss_aa), for a grade with the release's FXAA. `background`:
        the colour the interface was drawn over (picture_compose.interface_background), taken out first. Returns
        the device output array."""
        width, height = self.size
        np.copyto(self.ui_host.numpy(), np.frombuffer(overlay_pixels, np.uint8).reshape(height, width, 4))
        wp.copy(self.ui, self.ui_host)
        if background is not None and np.any(background):
            wp.launch(clean_ui, dim=(height, width), device=self.device,
                      inputs=[self.ui, wp.vec3i(*(int(v) for v in background))])
        use_fade = bg is not None and bg_depth is not None
        out = self.outputs[self.next]
        self.next = (self.next + 1) % RING
        if self.grade is not None:
            g = self.grade
            scene = [self.float_colour("fg", fg), as_image(fg_depth, height, width),
                     self.float_colour("bg", bg) if use_fade else self.float_colour("none", None),
                     as_image(bg_depth, height, width) if use_fade else self.no_bg_depth, self.threshold]
            light = [g["exposure"], g["use_fog"], g["fog"], g["fog_density"], g["fog_length"]]
            # The scene stored in the release's units: blurred by its depth of field, or stored for FXAA below.
            stored = self.depth_of_field(scene, int(use_fade), light, near) if self.dof and near is not None else None
            colour = None
            if aa and self.fxaa is not None:
                # FXAA reads a stored scene and changes only the colour; the glow is built from the scene before it.
                if stored is None:
                    stored = self.glow["scene"] if self.glow is not None else self.fxaa["scene"]
                    wp.launch(store_scene, dim=(height, width), device=self.device,
                              inputs=[*scene, int(use_fade), *light, stored])
                colour = self.fxaa["out"]
                wp.launch(fxaa_pass, dim=(height, width), device=self.device, inputs=[stored, colour])
            if self.glow is not None:
                self.compose_glow(scene, int(use_fade), light, out, stored=stored, colour=colour)
            elif stored is not None:
                wp.launch(compose_scene, dim=(height, width), device=self.device,
                          inputs=[colour if colour is not None else stored, g["inset"], g["outset"], g["lut"], self.ui, out])
            else:
                wp.launch(compose_graded, dim=(height, width), device=self.device, inputs=[
                    *scene, self.ui, int(use_fade), *light, g["inset"], g["outset"], g["lut"], out])
            wp.synchronize_device(self.device)
            return out
        wp.launch(compose, dim=(height, width), device=self.device, inputs=[
            as_image(fg, height, width), as_image(fg_depth, height, width),
            as_image(bg, height, width) if use_fade else self.no_bg,
            as_image(bg_depth, height, width) if use_fade else self.no_bg_depth,
            self.threshold, self.ui, int(use_fade), out])
        # The panel copies from this pointer on its own stream, so the kernel must have finished.
        wp.synchronize_device(self.device)
        return out

    def depth_of_field(self, scene_inputs, use_fade, light, near: float):
        """The scene in the release's units with its depth of field (release_dof.py). Returns (H, W, 3)."""
        d = self.dof
        width, height = self.size
        half = (height >> 1, width >> 1)
        wp.launch(dof_store, dim=(height, width), device=self.device,
                  inputs=[*scene_inputs, use_fade, *light, float(near), d["transition"], d["size"], d["full"]])
        blur = d["size"] * 0.5                              # LOW quality: half size at half resolution
        wp.launch(dof_first, dim=half, device=self.device, inputs=[d["full"], d["first"], blur, d["steps"]])
        wp.launch(dof_second, dim=half, device=self.device, inputs=[d["first"], d["second"], blur, d["steps"]])
        wp.launch(dof_composite, dim=(height, width), device=self.device, inputs=[d["full"], d["second"], d["scene"]])
        return d["scene"]

    def compose_glow(self, scene_inputs, use_fade, light, out, stored=None, colour=None):
        """The graded picture with the release's glow: store the scene (or take the one depth of field left),
        build the glow levels from it, grade `colour` (FXAA's result) or the scene."""
        g, glow = self.grade, self.glow
        width, height = self.size
        scene = stored if stored is not None else glow["scene"]
        if stored is None:
            wp.launch(store_scene, dim=(height, width), device=self.device,
                      inputs=[*scene_inputs, use_fade, *light, scene])
        source = scene
        for index, (level, blurred) in enumerate(glow["levels"]):
            first = int(index == 0)
            shape = level.shape[:2]
            wp.launch(glow_half, dim=shape, device=self.device, inputs=[source, level, first, glow["firefly"]])
            wp.launch(glow_blur_rows, dim=shape, device=self.device, inputs=[level, blurred])
            wp.launch(glow_blur_columns, dim=shape, device=self.device,
                      inputs=[blurred, level, first, glow["firefly"], *glow["first_pass"]])
            source = level
        wp.launch(compose_glowed, dim=(height, width), device=self.device, inputs=[
            colour if colour is not None else scene, source, glow["intensity"], g["inset"], g["outset"], g["lut"],
            self.ui, out])

    def float_colour(self, key, array):
        """A linear colour buffer as (H, W, 4) float32 on the device (HdrColor may arrive as half floats)."""
        width, height = self.size
        if array is None:
            if key not in self.linear:
                self.linear[key] = wp.zeros((height, width, 4), dtype=wp.float32, device=self.device)
            return self.linear[key]
        array = array.reshape((height, width, 4))
        if array.dtype == wp.float32:
            return array
        if key not in self.linear:
            self.linear[key] = wp.empty((height, width, 4), dtype=wp.float32, device=self.device)
        wp.launch(to_float32, dim=(height, width, 4), device=self.device, inputs=[array, self.linear[key]])
        return self.linear[key]

    @staticmethod
    def to_host(out) -> bytes:
        return out.numpy().tobytes()


def matches_cpu(gpu_bytes: bytes, cpu_bytes: bytes, tolerance: int = 0) -> dict:
    """Compare the GPU picture with the CPU path's picture for the same frame (both RGBA bytes).

    They agree when no channel differs by more than `tolerance` levels: 0 for RTX's own colour (the
    kernel is bit exact), 1 with the release grade (float32 here against the CPU reference's float64)."""
    a = np.frombuffer(gpu_bytes, np.uint8).astype(np.int16)
    b = np.frombuffer(cpu_bytes, np.uint8).astype(np.int16)
    if a.shape != b.shape:
        return {"equal": False, "agree": False, "reason": f"sizes differ: {a.shape} vs {b.shape}"}
    diff = np.abs(a - b)
    return {"equal": bool(not diff.any()), "agree": bool(diff.max() <= tolerance), "tolerance": tolerance,
            "max_abs": int(diff.max()), "pixels_differing": int((diff.reshape(-1, 4).any(1)).sum())}
