"""Tests for release_fxaa: the release's FXAA (Godot 4.4 tonemap.glsl do_fxaa).
Run from dogwalk-robotics: python -m unittest simulation/test_release_fxaa.py"""
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.release_fxaa import REDUCE_MIN, REDUCE_MUL, SPAN_MAX, fxaa  # noqa: E402


def texture(image, u, v):
    """GLSL textureLod with a linear, clamp-to-edge sampler at normalised (u, v), v downwards."""
    h, w = image.shape[:2]
    x = min(max(u * w - 0.5, 0.0), w - 1.0)
    y = min(max(v * h - 0.5, 0.0), h - 1.0)
    x0, y0 = int(np.floor(x)), int(np.floor(y))
    x1, y1 = min(x0 + 1, w - 1), min(y0 + 1, h - 1)
    fx, fy = x - x0, y - y0
    return (image[y0, x0] * (1 - fx) + image[y0, x1] * fx) * (1 - fy) + (image[y1, x0] * (1 - fx) + image[y1, x1] * fx) * fy


def do_fxaa(image, px, py):
    """tonemap.glsl's do_fxaa, transcribed line by line for one pixel (exposure already applied)."""
    h, w = image.shape[:2]
    size = np.array([1.0 / w, 1.0 / h])
    uv = np.array([(px + 0.5) / w, (py + 0.5) / h])
    tap = lambda offset: texture(image, *(uv + offset * size))
    rgb_nw, rgb_ne = tap(np.array([-0.5, -0.5])), tap(np.array([0.5, -0.5]))
    rgb_sw, rgb_se = tap(np.array([-0.5, 0.5])), tap(np.array([0.5, 0.5]))
    rgb_m = image[py, px]
    luma = np.array([0.299, 0.587, 0.114])
    l_nw, l_ne, l_sw, l_se, l_m = (float(np.dot(c, luma)) for c in (rgb_nw, rgb_ne, rgb_sw, rgb_se, rgb_m))
    l_min = min(l_m, min(min(l_nw, l_ne), min(l_sw, l_se)))
    l_max = max(l_m, max(max(l_nw, l_ne), max(l_sw, l_se)))
    direction = np.array([-((l_nw + l_ne) - (l_sw + l_se)), (l_nw + l_sw) - (l_ne + l_se)])
    reduce = max((l_nw + l_ne + l_sw + l_se) * (0.25 * REDUCE_MUL), REDUCE_MIN)
    rcp = 1.0 / (min(abs(direction[0]), abs(direction[1])) + reduce)
    direction = np.minimum(SPAN_MAX, np.maximum(-SPAN_MAX, direction * rcp)) * size
    rgb_a = 0.5 * (texture(image, *(uv + direction * (1.0 / 3.0 - 0.5))) + texture(image, *(uv + direction * (2.0 / 3.0 - 0.5))))
    rgb_b = rgb_a * 0.5 + 0.25 * (texture(image, *(uv + direction * -0.5)) + texture(image, *(uv + direction * 0.5)))
    l_b = float(np.dot(rgb_b, luma))
    return rgb_a if (l_b < l_min or l_b > l_max) else rgb_b


class FxaaTest(unittest.TestCase):
    def test_the_vectorised_port_matches_the_shader_line_by_line(self):
        rng = np.random.default_rng(7)
        image = rng.random((9, 13, 3)) * 3.0
        image[:, 6:] += 4.0                                  # a strong edge, so long spans occur
        ours = fxaa(image)
        for py in range(image.shape[0]):
            for px in range(image.shape[1]):
                np.testing.assert_allclose(ours[py, px], do_fxaa(image, px, py), rtol=0, atol=1e-12)

    def test_flat_colour_is_unchanged(self):
        image = np.full((6, 8, 3), 0.7)
        np.testing.assert_allclose(fxaa(image), image, atol=1e-12)

    def test_a_hard_diagonal_edge_gets_intermediate_values(self):
        y, x = np.mgrid[0:16, 0:16]
        image = np.repeat(((x - 0.37 * y) > 5)[..., None].astype(float), 3, axis=2)
        out = fxaa(image)
        edge = (out[..., 0] > 0.05) & (out[..., 0] < 0.95)
        self.assertGreater(edge.sum(), 10)
        self.assertTrue(((out >= -1e-12) & (out <= 1 + 1e-12)).all())


if __name__ == "__main__":
    unittest.main()
