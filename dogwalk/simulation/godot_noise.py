"""Godot 4.4's NoiseTexture2D with FastNoiseLite noise, reproduced in numpy (for release_sky.py's cloud cover).

The release's sky material takes its clouds from a NoiseTexture2D (source/levels/world.tscn). To put the same
clouds on the native stage's dome, this reproduces, step by step:
- FastNoiseLite's OpenSimplex2S 2D noise with FBm fractal (thirdparty/misc/FastNoiseLite.h, MIT, Jordan Peck):
  the skewed coordinates, int32 hashing with its primes, the 2D gradient table, and the fractal bounding;
- Godot's 8-bit noise image (modules/noise/noise.cpp `_get_image`, normalize off: value * 127.5 + 127.5,
  truncated, optionally inverted);
- its seamless image (modules/noise/noise.h `_generate_seamless_image`): a larger image with a skirt, the
  quadrants swapped so the edges match, and the skirt blended over the middle seams with 8-bit alpha blending;
- the colour ramp (noise_texture_2d.cpp `_modulate_with_gradient`, a linear Gradient on the pixel's value).
Arithmetic follows the C++ types: float32 coordinates and int32 hashes that wrap.
"""
from __future__ import annotations

import numpy as np

F32 = np.float32
SQRT3 = F32(1.7320508075688772935274463415059)
F2 = F32(0.5) * (SQRT3 - F32(1))
G2 = (F32(3) - SQRT3) / F32(6)
PRIME_X, PRIME_Y = np.int32(501125321), np.int32(1136930381)
HASH_MULTIPLIER = np.int32(0x27D4EB2D)


def _gradients_2d() -> np.ndarray:
    """FastNoiseLite's Gradients2D: 24 unit vectors (82.5 - 15 k degrees) five times over, then 8 more."""
    angles = [82.5 - 15.0 * k for k in range(24)] * 5 + [67.5, 22.5, -22.5, -67.5, -112.5, -157.5, 157.5, 112.5]
    radians = np.radians(np.array(angles))
    return np.stack([np.cos(radians), np.sin(radians)], -1).ravel().astype(F32)


GRADIENTS_2D = _gradients_2d()


def _fast_floor(f: np.ndarray) -> np.ndarray:
    """FastNoiseLite's FastFloor: (int)f for f >= 0, else (int)f - 1 (even for whole negative numbers)."""
    truncated = f.astype(np.int32)
    return np.where(f >= 0, truncated, truncated - 1)


def _gradient(seed: np.int32, x_primed: np.ndarray, y_primed: np.ndarray, xd: np.ndarray, yd: np.ndarray) -> np.ndarray:
    h = (np.int32(seed) ^ x_primed ^ y_primed) * HASH_MULTIPLIER
    h ^= h >> 15
    h &= 127 << 1
    return xd * GRADIENTS_2D[h] + yd * GRADIENTS_2D[h | 1]


def open_simplex2s(seed: int, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """FastNoiseLite SingleOpenSimplex2S for 2D, on coordinates already scaled and skewed."""
    with np.errstate(over="ignore"):
        i, j = _fast_floor(x), _fast_floor(y)
        xi, yi = (x - i.astype(F32)).astype(F32), (y - j.astype(F32)).astype(F32)
        i, j = i * PRIME_X, j * PRIME_Y
        i1, j1 = i + PRIME_X, j + PRIME_Y
        seed = np.int32(seed)
        t = (xi + yi) * G2
        x0, y0 = xi - t, yi - t
        third = F32(2.0 / 3.0)
        a0 = third - x0 * x0 - y0 * y0
        value = (a0 * a0) * (a0 * a0) * _gradient(seed, i, j, x0, y0)
        a1 = F32(2 * (1 - 2 * G2) * (1 / G2 - 2)) * t + (F32(-2 * (1 - 2 * G2) * (1 - 2 * G2)) + a0)
        x1, y1 = x0 - F32(1 - 2 * G2), y0 - F32(1 - 2 * G2)
        value = value + (a1 * a1) * (a1 * a1) * _gradient(seed, i1, j1, x1, y1)

        def corner(dx, dy, ip, jp, where):
            xc, yc = x0 + F32(dx), y0 + F32(dy)
            a = third - xc * xc - yc * yc
            return np.where(where & (a > 0), (a * a) * (a * a) * _gradient(seed, ip, jp, xc, yc), F32(0))

        xmyi = xi - yi
        upper = t > G2
        far_x, far_y = xi + xmyi > 1, yi - xmyi > 1
        value = value + corner(3 * G2 - 2, 3 * G2 - 1, i + (PRIME_X << 1), j + PRIME_Y, upper & far_x)
        value = value + corner(G2, G2 - 1, i, j + PRIME_Y, upper & ~far_x)
        value = value + corner(3 * G2 - 1, 3 * G2 - 2, i + PRIME_X, j + (PRIME_Y << 1), upper & far_y)
        value = value + corner(G2 - 1, G2, i + PRIME_X, j, upper & ~far_y)
        low_x, low_y = xi + xmyi < 0, yi < xmyi
        value = value + corner(1 - G2, -G2, i - PRIME_X, j, ~upper & low_x)
        value = value + corner(G2 - 1, G2, i + PRIME_X, j, ~upper & ~low_x)
        value = value + corner(-G2, -(G2 - 1), i, j - PRIME_Y, ~upper & low_y)
        value = value + corner(G2, G2 - 1, i, j + PRIME_Y, ~upper & ~low_y)
        return (value * F32(18.24196194486065)).astype(F32)


def fbm_noise(x: np.ndarray, y: np.ndarray, frequency: float, seed: int = 0, octaves: int = 5,
              lacunarity: float = 2.0, gain: float = 0.5) -> np.ndarray:
    """FastNoiseLite GetNoise(x, y) with OpenSimplex2S and FBm (weighted strength 0), as Godot's defaults."""
    x = np.asarray(x, F32) * F32(frequency)
    y = np.asarray(y, F32) * F32(frequency)
    skew = (x + y) * F2
    x, y = x + skew, y + skew
    amp_total, amp = F32(1), F32(abs(gain))
    for _ in range(1, octaves):
        amp_total += amp
        amp *= F32(abs(gain))
    amp = F32(1) / amp_total
    total = np.zeros(np.broadcast(x, y).shape, F32)
    for octave in range(octaves):
        total += open_simplex2s(seed + octave, x, y) * amp
        x, y = x * F32(lacunarity), y * F32(lacunarity)
        amp *= F32(gain)
    return total


def noise_image(width: int, height: int, frequency: float, invert: bool = False, **noise) -> np.ndarray:
    """Godot's Noise._get_image without normalising: uint8 rows of value * 127.5 + 127.5, truncated."""
    y, x = np.mgrid[0:height, 0:width]
    value = fbm_noise(x, y, frequency, **noise)
    image = np.clip(value * F32(127.5) + F32(127.5), 0, 255).astype(np.uint8)
    return (255 - image).astype(np.uint8) if invert else image


def _smoothstep(edge0: float, edge1: float, s) -> np.ndarray:
    s = np.clip((F32(s) - F32(edge0)) / (F32(edge1) - F32(edge0)), F32(0), F32(1))
    return s * s * (F32(3) - F32(2) * s)


def _blend(background, foreground, alpha):
    """Godot's 8-bit grayscale alpha blend."""
    alpha = np.asarray(alpha, np.int32)
    return (((alpha + 1) * np.asarray(foreground, np.int32) + (256 - alpha) * np.asarray(background, np.int32)) >> 8
            ).astype(np.uint8)


def seamless_image(width: int, height: int, frequency: float, invert: bool = False, skirt: float = 0.1,
                   **noise) -> np.ndarray:
    """Godot's Noise.get_seamless_image (2D, grayscale): noise of a larger image, quadrants swapped, the skirt
    blended over the middle seams."""
    skirt_w, skirt_h = max(1, int(width * skirt)), max(1, int(height * skirt))
    source = noise_image(width + skirt_w, height + skirt_h, frequency, invert, **noise)
    src_h, src_w = source.shape
    half_w, half_h = int(width * 0.5), int(height * 0.5)
    edge_x, edge_y = half_w + skirt_w, half_h + skirt_h

    def read(x, y, alt_x: bool, alt_y: bool):
        """img_buff's indexer with the half offset: the alternate modulo is the output size."""
        return source[(np.asarray(y) + half_h) % (height if alt_y else src_h),
                      (np.asarray(x) + half_w) % (width if alt_x else src_w)]

    ys, xs = np.mgrid[0:height, 0:width]
    out = read(xs, ys, True, True).copy()
    rows = np.array([y for y in range(height) if not half_h <= y < edge_y])
    columns = np.array([x for x in range(width) if not half_w <= x < edge_x])
    for x in range(half_w, edge_x):
        alpha = int(F32(255) * (F32(1) - _smoothstep(0.1, 0.9, F32(x - half_w) / F32(skirt_w))))
        out[rows, x] = _blend(out[rows, x], read(x, rows, False, True), alpha)
    for y in range(half_h, edge_y):
        alpha = int(F32(255) * (F32(1) - _smoothstep(0.1, 0.9, F32(y - half_h) / F32(skirt_h))))
        out[y, columns] = _blend(out[y, columns], read(columns, y, True, False), alpha)
    for y in range(half_h, edge_y):
        y_alpha = int(F32(255) * (F32(1) - _smoothstep(0.1, 0.9, F32(y - half_h) / F32(skirt_h))))
        for x in range(half_w, edge_x):
            x_alpha = int(F32(255) * (F32(1) - _smoothstep(0.1, 0.9, F32(x - half_w) / F32(skirt_w))))
            top = _blend(read(x, y, True, False), read(x, y, False, False), x_alpha)
            bottom = _blend(read(x, y, True, True), read(x, y, False, True), x_alpha)
            out[y, x] = _blend(bottom, top, y_alpha)
    return out


def colour_ramp(image: np.ndarray, offsets, colours) -> np.ndarray:
    """NoiseTexture2D's colour ramp: a linear Gradient read at each pixel's value, as RGBA8 (truncated)."""
    value = np.asarray(image, np.float64) / 255.0
    offsets = np.asarray(offsets, float)
    colours = np.asarray(colours, float)
    rgba = np.stack([np.interp(value, offsets, colours[:, c]) for c in range(4)], -1)
    return np.clip(rgba * 255.0, 0, 255).astype(np.uint8)
