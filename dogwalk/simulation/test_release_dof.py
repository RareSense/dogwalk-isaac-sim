"""Unit tests for release_dof. Run from dogwalk-robotics: python -m unittest simulation/test_release_dof.py"""
import math
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation import release_dof  # noqa: E402
from simulation.release_dof import blur_sizes, bokeh, near_distance, size_px  # noqa: E402


def glsl_smoothstep(e0, e1, x):
    t = min(max((x - e0) / (e1 - e0), 0.0), 1.0)
    return t * t * (3.0 - 2.0 * t)


def texture(image, u, v):
    """GLSL texture() with a linear, clamped sampler at UV (u, v) of an (H, W, 4) image."""
    h, w = image.shape[:2]
    x = min(max(u * w - 0.5, 0.0), w - 1.0)
    y = min(max(v * h - 0.5, 0.0), h - 1.0)
    x0, y0 = int(math.floor(x)), int(math.floor(y))
    x1, y1 = min(x0 + 1, w - 1), min(y0 + 1, h - 1)
    fx, fy = x - x0, y - y0
    top = image[y0, x0] * (1 - fx) + image[y0, x1] * fx
    bottom = image[y1, x0] * (1 - fx) + image[y1, x1] * fx
    return top * (1 - fy) + bottom * fy


def weighted_filter_dir(image, direction, u, v, pixel, blur, steps):
    """bokeh_dof.glsl weighted_filter_dir, line by line (no jitter, DEPTH_GAP 0)."""
    dx, dy = direction[0] * pixel[0], direction[1] * pixel[1]
    colour = texture(image, u, v)
    accum = colour.copy()
    total = 1.0
    blur_scale = blur / steps
    for i in range(-steps, steps + 1):
        if i == 0:
            continue
        radius = i * blur_scale
        sample = texture(image, u + dx * radius, v + dy * radius)
        radius = abs(radius)
        limit = abs(sample[3]) if sample[3] < colour[3] else abs(colour[3])
        m = glsl_smoothstep(radius - 0.5, radius + 0.5, limit)
        accum += colour * (1 - m) + sample * m
        total += 1.0
    return accum / total


def godot_low_hexagon(scene, sizes):
    """Godot 4.4's LOW-quality hexagon depth of field, pass by pass as bokeh_dof.glsl runs it."""
    rows, cols = sizes.shape
    full = np.concatenate([scene, sizes[..., None]], axis=2).astype(np.float64)
    h, w = rows >> 1, cols >> 1
    blur = release_dof.AMOUNT * release_dof.BASE_RADIUS_PX * rows / release_dof.RELEASE_ROWS * 0.5
    first = np.zeros((h, w, 4))
    second = np.zeros((h, w, 4))
    pixel = (1.0 / w, 1.0 / h)
    for y in range(h):
        for x in range(w):
            u, v = x / w + pixel[0] * 0.25, y / h + pixel[1] * 0.25          # half size, first pass
            first[y, x] = weighted_filter_dir(full, (0.0, 1.0), u, v, pixel, blur, release_dof.STEPS)
    for y in range(h):
        for x in range(w):
            u, v = x / w + pixel[0] * 0.5, y / h + pixel[1] * 0.5           # second pass
            a = weighted_filter_dir(first, (0.8660254037844386, 0.5), u, v, pixel, blur, release_dof.STEPS)
            b = weighted_filter_dir(first, (-0.8660254037844386, 0.5), u, v, pixel, blur, release_dof.STEPS)
            second[y, x, :3] = np.minimum(a[:3], b[:3])
            second[y, x, 3] = (a[3] + b[3]) * 0.5
    out = np.zeros((rows, cols, 3))
    for y in range(rows):
        for x in range(cols):
            colour = full[y, x]
            blurred = texture(second, (x + 0.5) / cols, (y + 0.5) / rows)
            if blurred[3] < colour[3]:
                amount = min(1.0, max(0.0, max(abs(colour[3]), abs(blurred[3]))))
            else:
                amount = min(1.0, max(0.0, abs(colour[3])))
            out[y, x] = colour[:3] * (1 - amount) + blurred[:3] * amount
    return out


class NearDistanceTest(unittest.TestCase):
    def test_camera_gd_and_the_measured_clamp(self):
        pinda, dog = np.array([0.0, 0, 0]), np.array([2.0, 0, 0])
        self.assertAlmostEqual(near_distance(np.array([1.0, 9.0, 0]), pinda, dog), 6.875)     # d = 9: halfway
        self.assertAlmostEqual(near_distance(np.array([1.0, 20.0, 0]), pinda, dog), 8.5)      # clamped (measured)
        self.assertAlmostEqual(near_distance(np.array([1.0, 3.0, 0]), pinda, dog), 5.25)


class FrameNearDistanceTest(unittest.TestCase):
    """The near blur follows the release camera's own attributes, including the settings' focus blur (UI-06)."""

    @staticmethod
    def frame(dof=None):
        placed = lambda x: [1, 0, 0, x, 0, 1, 0, 0, 0, 0, 1, 0]
        frame = {"camera": {"m": placed(20.0)}, "actors": {"Child": {"m": placed(0.0)}, "Dog": {"m": placed(0.0)}}}
        if dof is not None:
            frame["camera"]["dof"] = dof
        return frame

    def test_the_cameras_own_distance(self):
        from simulation.release_dof import frame_near_distance
        dof = {"near_enabled": True, "near_distance": 6.4, "near_transition": 1.0, "amount": 0.15}
        self.assertEqual(frame_near_distance(self.frame(dof)), 6.4)

    def test_focus_blur_off_in_the_settings_means_none(self):
        from simulation.release_dof import frame_near_distance
        dof = {"near_enabled": False, "near_distance": 6.4, "near_transition": 1.0, "amount": 0.15}
        self.assertIsNone(frame_near_distance(self.frame(dof)))

    def test_older_recordings_use_camera_gds_rule(self):
        from simulation.release_dof import frame_near_distance
        self.assertEqual(frame_near_distance(self.frame()), 8.5)   # 20 m away: the far end of the lerp


class BlurSizeTest(unittest.TestCase):
    def test_full_blur_a_metre_in_front_of_the_near_distance_and_none_behind_it(self):
        sizes = blur_sizes(np.array([[2.0, 6.5, 7.0, 9.0, np.inf]]), near=7.0, rows=720)
        self.assertAlmostEqual(float(sizes[0, 0]), -9.6, places=5)             # 0.15 x 64 pixels at 720 rows
        self.assertAlmostEqual(float(sizes[0, 1]), -9.6 * 0.5, places=5)       # halfway through the transition
        np.testing.assert_array_equal(sizes[0, 2:], 0.0)
        self.assertAlmostEqual(size_px(540), 7.2)


class BokehTest(unittest.TestCase):
    def test_the_vectorised_port_matches_the_shader_line_by_line(self):
        rng = np.random.default_rng(7)
        scene = rng.uniform(0.0, 2.0, (12, 16, 3)).astype(np.float32)
        depth = rng.uniform(4.0, 12.0, (12, 16)).astype(np.float32)
        sizes = blur_sizes(depth, near=7.5, rows=60)      # a large blur for this small picture
        np.testing.assert_allclose(bokeh(scene, sizes), godot_low_hexagon(scene, sizes), rtol=0, atol=2e-5)

    def test_a_near_object_loses_its_detail_and_spills_onto_the_sharp_background(self):
        scene = np.zeros((40, 40, 3), np.float32)
        scene[:, :20] = 1.0
        scene[::2, :20] = 0.2                               # near the camera: bright, finely striped (left half)
        depth = np.full((40, 40), 20.0, np.float32)         # the right half is far and dark, in focus
        depth[:, :20] = 2.0
        out = bokeh(scene, blur_sizes(depth, near=7.0, rows=200))
        before = float(np.ptp(scene[10:30, 5:15, 0]))
        self.assertLess(float(np.ptp(out[10:30, 5:15, 0])), before * 0.5)               # the stripes are blurred
        self.assertGreater(float(out[20, 20, 0]), 0.05)                                 # light spills over the edge
        np.testing.assert_array_equal(out[:, 30:], 0.0)                                 # far from it: untouched

    def test_nothing_near_means_no_change(self):
        rng = np.random.default_rng(3)
        scene = rng.uniform(0.0, 1.0, (20, 30, 3)).astype(np.float32)
        np.testing.assert_array_equal(bokeh(scene, blur_sizes(np.full((20, 30), 20.0, np.float32), near=7.0)), scene)


if __name__ == "__main__":
    unittest.main()
