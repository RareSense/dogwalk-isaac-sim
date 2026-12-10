"""Unit tests for the CPU picture path. Run from dogwalk-robotics: python -m unittest simulation/test_picture_compose.py"""
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.picture_compose import (InterfaceBackground, clean_interface, composite, cut_mask,  # noqa: E402
                                        depth_threshold, fade_compose, interface_background)

H, W = 4, 6


def overlay(alpha):
    """A uniform interface of colour 200 at `alpha`, as Godot delivers it: colour multiplied by alpha."""
    rgba = np.zeros((H, W, 4), np.uint8)
    rgba[:, :, :3] = round(200 * alpha / 255)
    rgba[:, :, 3] = alpha
    return W, H, rgba.tobytes()


class CompositeTest(unittest.TestCase):
    def setUp(self):
        self.world = np.full((H, W, 4), 10, np.uint8)

    def pixels(self, result):
        w, h, data = result
        return np.frombuffer(data, np.uint8).reshape(h, w, 4)

    def test_transparent_interface_shows_the_world_opaque(self):
        out = self.pixels(composite(self.world, overlay(0)))
        self.assertTrue((out[:, :, :3] == 10).all() and (out[:, :, 3] == 255).all())

    def test_opaque_interface_replaces_the_world(self):
        out = self.pixels(composite(self.world, overlay(255)))
        self.assertTrue((out[:, :, :3] == 200).all())

    def test_partial_alpha_adds_the_colour_godot_already_multiplied(self):
        # The pause screen's veil: (199, 191, 179) at alpha 150 arrives as (117, 112, 105). Over 10 it gives
        # 117 + DIV255(10 * 105) = 121, as the release blends the veil straight over its own picture
        # (199 * 150/255 + 10 * 105/255 = 121.2); multiplying by alpha again gave 73.
        rgba = np.zeros((H, W, 4), np.uint8)
        rgba[:, :, :3] = (117, 112, 105)
        rgba[:, :, 3] = 150
        out = self.pixels(composite(self.world, (W, H, rgba.tobytes())))
        self.assertEqual(out[0, 0].tolist(), [121, 116, 109, 255])

    def test_colour_stays_within_eight_bits(self):
        rgba = np.full((H, W, 4), 250, np.uint8)
        rgba[:, :, 3] = 20
        out = self.pixels(composite(np.full((H, W, 4), 255, np.uint8), (W, H, rgba.tobytes())))
        self.assertTrue((out[:, :, :3] == 255).all())

    def test_the_colour_the_interface_was_drawn_over_comes_out(self):
        # Godot draws a straight-alpha interface over its 3D pass, which leaves the grade's black b where nothing
        # is drawn: buffer = ui * a + b * (1 - a). The composite must equal the interface over the world.
        rng = np.random.default_rng(3)
        h, w = 16, 32
        world = rng.integers(0, 256, (h, w, 3), dtype=np.uint8)
        colour = rng.integers(0, 256, (h, w, 3)).astype(np.float64)
        a = rng.integers(0, 256, (h, w, 1)).astype(np.float64)
        a[:8] = 0                                                           # half of it empty
        b = np.array([38.0, 6.0, 12.0])
        buffer = np.concatenate([np.round(colour * a / 255 + b * (255 - a) / 255), a], axis=2).astype(np.uint8)
        self.assertEqual(interface_background(buffer, sample=1).tolist(), [38, 6, 12])
        out = np.frombuffer(composite(world, (w, h, buffer.tobytes()), b.astype(np.uint8))[2], np.uint8).reshape(h, w, 4)
        expected = np.round(colour * a / 255 + world * (255 - a) / 255)
        self.assertLessEqual(int(np.abs(out[..., :3].astype(int) - expected).max()), 1)      # two roundings
        np.testing.assert_array_equal(out[:8, :, :3], world[:8])            # empty pixels show the world exactly
        np.testing.assert_array_equal(clean_interface(buffer, None), buffer)

    def test_the_background_is_kept_while_a_full_screen_menu_hides_it(self):
        tracker = InterfaceBackground()
        empty = np.zeros((32, 32, 4), np.uint8)
        empty[..., :3] = (38, 6, 12)
        menu = np.full((32, 32, 4), 255, np.uint8)
        self.assertIsNone(tracker.update(menu))                              # nothing measured yet
        self.assertEqual(tracker.update(empty).tolist(), [38, 6, 12])
        self.assertEqual(tracker.update(menu).tolist(), [38, 6, 12])         # kept

    def test_mismatched_sizes_are_rejected(self):
        with self.assertRaises(ValueError):
            composite(np.zeros((H + 1, W, 4), np.uint8), overlay(0))


class FadeTest(unittest.TestCase):
    def test_threshold_is_about_seven_metres_in_the_middle_and_nearer_at_the_sides(self):
        t = depth_threshold(64, 36)
        self.assertEqual(t.shape, (36, 64))
        # 7 + 1.5*(dither -0.5..0.44 + noise -0.1..0.1 - edge 0..2.25)
        self.assertTrue(2.7 < t.min() and t.max() < 7.85)
        self.assertAlmostEqual(float(np.median(t[:, 30:34])), 7.0, delta=0.6)
        self.assertLess(float(t[:, 0].mean()), float(t[:, 32].mean()) - 3.0)

    def test_near_art_is_cut_only_where_the_cutaway_sees_farther(self):
        threshold = np.full((1, 5), 7.0, np.float32)
        raw = np.array([[3.0, 3.0, 3.0, 9.0, 0.0]], np.float32)
        far = np.array([[6.0, 3.01, np.inf, 12.0, 5.0]], np.float32)
        # farther: cut; same surface (1 cm): keep; nothing behind: cut; beyond threshold: keep; no depth: keep
        self.assertEqual(cut_mask(raw, far, threshold).tolist(), [[True, False, True, False, False]])

    def test_fade_compose_takes_colour_and_depth_from_the_cutaway(self):
        threshold = np.full((1, 2), 7.0, np.float32)
        fg = np.zeros((1, 2, 4), np.uint8)
        bg = np.full((1, 2, 4), 255, np.uint8)
        raw = np.array([[3.0, 9.0]], np.float32)
        far = np.array([[6.0, 12.0]], np.float32)
        image, depth = fade_compose(fg, raw, bg, far, threshold)
        self.assertEqual(image[0, :, 0].tolist(), [255, 0])
        self.assertEqual(depth[0].tolist(), [6.0, 9.0])
        self.assertEqual(fg[0, 0, 0], 0)  # the input picture is not modified



class ReleasePostTest(unittest.TestCase):
    """The release's AgX and colour grade (Godot 4.4 tonemap.glsl, world.tscn)."""

    @staticmethod
    def glsl_agx(rgb):
        # Scalar transcription of tonemap_agx with GLSL's column-major mat3: result[i] = sum_j col_j[i] * v[j].
        inset = [[0.54490813676363087053, 0.14044005884001287035, 0.088827411851915368603],
                 [0.37377945959812267119, 0.75410959864013760045, 0.17887712465043811023],
                 [0.081384976686407536266, 0.10543358536857773485, 0.73224999956948382528]]
        outset = [[1.9645509602733325934, -0.29932243390911083839, -0.16436833806080403409],
                  [-0.85585845117807513559, 1.3264510741502356555, -0.23822464068860595117],
                  [-0.10886710826831608324, -0.027084020983874825605, 1.402665347143271889]]
        import math
        v = [max(c, 2e-10) for c in rgb]
        v = [sum(inset[j][i] * v[j] for j in range(3)) for i in range(3)]
        lo, hi = -12.4739311883324, 4.02606881166759
        v = [(min(max(math.log2(c), lo), hi) - lo) / (hi - lo) for c in v]
        v = [0.021 * x + 4.0111 * x**2 - 25.682 * x**3 + 70.359 * x**4 - 74.778 * x**5 + 27.069 * x**6 for x in v]
        v = [x ** 2.4 for x in v]
        return [sum(outset[j][i] * v[j] for j in range(3)) for i in range(3)]

    def test_agx_matches_the_shader_including_matrix_order(self):
        from simulation.picture_compose import tonemap_agx
        for rgb in ([0.18, 0.18, 0.18], [1.0, 0.2, 0.05], [0.02, 0.4, 3.0]):
            got = tonemap_agx(np.array(rgb)[None])[0]
            np.testing.assert_allclose(got, self.glsl_agx(rgb), rtol=1e-9, atol=1e-12)

    def test_lut_sampling_follows_godot_texel_centres(self):
        from simulation.picture_compose import sample_lut
        n = 5
        axis = np.linspace(0, 1, n)
        b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
        identity = np.stack([r, g, b], -1)                                  # [blue, green, red, channel]
        centres = (np.arange(n) + .5) / n
        np.testing.assert_allclose(sample_lut(np.stack([centres] * 3, -1), identity), np.stack([axis] * 3, -1), atol=1e-12)
        np.testing.assert_allclose(sample_lut(np.array([[0.0, 1.0, 0.5]]), identity), [[0.0, 1.0, 0.5]], atol=1e-12)
        self.assertAlmostEqual(float(sample_lut(np.array([[0.25, 0, 0]]), identity)[0, 0]), (0.25 * n - .5) / (n - 1))

    def test_the_release_grade_is_read_with_red_across_and_blue_by_slice(self):
        from simulation.picture_compose import load_color_lut
        path = Path(__file__).resolve().parents[1] / ".source/assets/textures/lut_world_01.png"
        if not path.is_file():
            self.skipTest("the game's source is not checked out")
        cube = load_color_lut(path)
        self.assertEqual(cube.shape, (33, 33, 33, 3))
        np.testing.assert_allclose(cube[0, 0, 0], [38 / 255, 6 / 255, 12 / 255], atol=1 / 255)   # black is lifted warm
        self.assertGreater(cube[0, 0, 32, 0], .9)    # full red stays red
        self.assertGreater(cube[32, 0, 0, 2], .9)    # full blue stays blue


def identity_cube(n=5):
    axis = np.linspace(0, 1, n)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    return np.stack([r, g, b], -1)


class ReleaseFogAndGlowTest(unittest.TestCase):
    """The release's volumetric fog and glow (Godot 4.4 shaders with world.tscn's settings)."""

    def test_fog_keeps_colour_by_view_depth_and_adds_its_light_squared(self):
        from simulation.picture_compose import FOG_RADIANCE, apply_fog, fog_transmittance
        far = np.exp(-0.01 * 21.24)
        np.testing.assert_allclose(fog_transmittance(np.array([10.0, 21.24, 50.0, np.inf, np.nan, 0.0])),
                                   [np.exp(-0.1), far, far, far, far, far])
        t = np.exp(-0.1)
        np.testing.assert_allclose(apply_fog(np.ones((1, 1, 3)), np.array([[10.0]]))[0, 0], t + FOG_RADIANCE * (1 - t) ** 2)
        # Warm light: the emission is orange and outweighs the scattered blue sky.
        self.assertTrue(FOG_RADIANCE[0] > FOG_RADIANCE[1] > FOG_RADIANCE[2])

    def test_dim_pictures_glow_by_the_bloom_share_only(self):
        from simulation.picture_compose import release_glow
        glow = release_glow(np.full((64, 64, 3), 0.5))
        np.testing.assert_allclose(glow, 0.5 * 0.71 ** 3 * 0.09 * 0.8, rtol=2e-3)

    def test_light_above_three_glows_fully(self):
        from simulation.picture_compose import release_glow
        # 10 x strength 0.71 is past threshold + scale (1 + 2), so the first pass keeps all of it.
        np.testing.assert_allclose(release_glow(np.full((32, 32, 3), 10.0)), 10 * 0.71 ** 3 * 0.8, rtol=2e-3)

    def test_a_bright_point_spreads_into_a_soft_patch_around_it(self):
        from simulation.picture_compose import release_glow
        scene = np.zeros((64, 64, 3))
        scene[30:32, 40:42] = 50.0
        glow = release_glow(scene)[..., 0]
        peak = np.unravel_index(np.argmax(glow), glow.shape)
        self.assertLess(max(abs(peak[0] - 31), abs(peak[1] - 41)), 6)
        self.assertGreater(glow[31, 41 + 12], 0.05 * glow[peak])      # level 3 reaches well beyond the point
        self.assertTrue((glow >= 0).all())

    def test_soft_light_only_brightens(self):
        from simulation.picture_compose import soft_light
        color = np.linspace(0, 1, 41)
        np.testing.assert_allclose(soft_light(color, np.zeros_like(color)), color)
        for g in (0.2, 1.0):
            self.assertTrue((soft_light(color, np.full_like(color, g)) >= color - 1e-12).all())
        self.assertAlmostEqual(float(soft_light(np.array(0.5), np.array(1.0))), np.sqrt(0.5))

    def test_bicubic_upscaling_keeps_flat_and_straight_light(self):
        from simulation.picture_compose import _bicubic_resize
        np.testing.assert_allclose(_bicubic_resize(np.full((4, 5, 3), 2.0), 32, 40), 2.0)
        ramp = np.broadcast_to(np.arange(8.0)[None, :, None], (6, 8, 1))
        out = _bicubic_resize(ramp, 48, 64)[:, 16:48, 0]
        expected = ((np.arange(64) + 0.5) / 8 - 0.5)[16:48]
        np.testing.assert_allclose(out, np.broadcast_to(expected, out.shape), atol=1e-12)

    def test_fog_and_glow_change_the_graded_picture_as_expected(self):
        from simulation.picture_compose import release_post
        rng = np.random.default_rng(1)
        hdr = rng.uniform(0.05, 4.0, (32, 48, 3))
        cube = identity_cube()
        plain = release_post(hdr, cube).astype(int)
        self.assertTrue((release_post(hdr, cube, glow=True).astype(int) >= plain).all())
        near, far = np.full((32, 48), 1.0), np.full((32, 48), 40.0)
        self.assertLess(np.abs(release_post(hdr, cube, depth=near).astype(int) - plain).max(), 3)
        self.assertGreater(np.abs(release_post(hdr, cube, depth=far).astype(int) - plain).mean(), 3)


if __name__ == "__main__":
    unittest.main()
