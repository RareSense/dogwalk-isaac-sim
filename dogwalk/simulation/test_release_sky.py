"""The release's sky as a dome texture: Godot's procedural sky values, halos, the HDR file and the mapping.
Run from dogwalk-robotics: python -m unittest simulation/test_release_sky.py"""
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.release_sky import (CHECK, TEXTURE, ReleaseSky, SkyLight, dome_direction, dome_intensity,  # noqa: E402
                                    latlong, put_on_dome, read_hdr, write_hdr)


def sky(lights=()) -> ReleaseSky:
    return ReleaseSky(top=np.array([0.1, 0.2, 0.7]), horizon=np.array([0.3, 0.7, 1.0]), curve=0.166, sky_energy=1.0,
                      ground_bottom=np.array([0.033, 0.024, 0.016]), ground_horizon=np.array([0.38, 0.39, 0.41]),
                      ground_curve=0.02, ground_energy=1.0, sun_angle_max=np.radians(5.91), sun_curve=0.3446,
                      exposure=5.0, background_energy=0.5, lights=tuple(lights))


class RadianceTest(unittest.TestCase):
    def test_zenith_horizon_and_ground_follow_godots_shader(self):
        s = sky()
        np.testing.assert_allclose(s.radiance(np.array([0.0, 0.0, 1.0])), [0.25, 0.5, 1.75])      # top * 5 * 0.5
        near_horizon = s.radiance(np.array([1.0, 0.0, 0.001]))
        np.testing.assert_allclose(near_horizon, [0.75, 1.75, 2.5], atol=0.01)                     # the horizon colour
        below = s.radiance(np.array([np.cos(0.3), 0.0, -np.sin(0.3)]))
        np.testing.assert_allclose(below, np.array([0.033, 0.024, 0.016]) * 2.5, atol=1e-3)       # ground_curve 0.02

    def test_a_lights_halo_is_its_colour_at_its_centre_and_gone_past_sun_angle_max(self):
        towards = np.array([0.0, 0.6, 0.8])
        s = sky([SkyLight(towards, np.array([1.2, 1.0, 0.0]))])
        np.testing.assert_allclose(s.radiance(towards), [3.0, 2.5, 0.0], atol=1e-6)                # 1.2, 1, 0 x 2.5
        rotate = lambda a: np.array([0.0, np.sin(np.arcsin(0.6) + a), np.cos(np.arcsin(0.6) + a)])
        outside = rotate(np.radians(6.5))
        np.testing.assert_allclose(s.radiance(outside), sky().radiance(outside))
        inside = s.radiance(rotate(np.radians(2.0)))
        self.assertTrue(np.all(inside != sky().radiance(rotate(np.radians(2.0)))))

    def test_a_light_below_the_horizon_paints_nothing(self):
        below = np.array([0.0, 0.17, -0.98])
        np.testing.assert_allclose(sky([SkyLight(below, np.array([5.0, 5.0, 5.0]))]).radiance(below), sky().radiance(below))


class TextureTest(unittest.TestCase):
    def test_the_dome_mapping_puts_the_zenith_on_top(self):
        np.testing.assert_allclose(dome_direction(np.array(0.3), np.array(0.0)), [0.0, 0.0, 1.0], atol=1e-12)
        np.testing.assert_allclose(dome_direction(np.array(0.5), np.array(0.5)), [-1.0, 0.0, 0.0], atol=1e-12)
        image = latlong(sky(), 64)
        self.assertEqual(image.shape, (32, 64, 3))
        self.assertGreater(image[0, :, 2].mean(), image[-1, :, 2].mean())                          # sky over ground
        flipped = latlong(sky(), 64, axes=np.diag([1.0, 1.0, -1.0]))                                # a dome Z down
        np.testing.assert_allclose(flipped[0], image[-1], atol=1e-6)

    def test_hdr_files_keep_the_radiance(self):
        image = latlong(sky([SkyLight(np.array([0.0, 0.6, 0.8]), np.array([1.2, 1.0, 0.0]))]), 128)
        with tempfile.TemporaryDirectory() as folder:
            back = read_hdr(write_hdr(Path(folder) / "sky.hdr", image))
        step = image.max(-1, keepdims=True) / 128                                                   # RGBE: 8-bit mantissa
        self.assertTrue(np.all(np.abs(back - image) <= step))

    def test_the_dome_intensity_follows_the_native_light_scale(self):
        self.assertAlmostEqual(dome_intensity(), 650 / np.pi)
        self.assertAlmostEqual(dome_intensity(distant_unit=2.0, dome_unit=4.0), 650 / np.pi / 2)


class ReleaseValuesTest(unittest.TestCase):
    def test_the_release_world_sky(self):
        from simulation.release_sky import WORLD
        if not WORLD.is_file():
            self.skipTest("no release source here")
        s = ReleaseSky.load(WORLD)
        np.testing.assert_allclose(s.radiance(np.array([0.0, 0.0, 1.0]), clouds=False), [0.340, 0.542, 1.776], atol=2e-3)
        self.assertEqual((s.exposure, s.background_energy, len(s.lights)), (5.0, 0.5, 4))
        self.assertEqual((s.cover.frequency, s.cover.invert, s.cover.seamless, s.cover.skirt), (0.0047, True, True, 0.073))
        with tempfile.TemporaryDirectory() as folder:
            again = ReleaseSky.read(s.save(Path(folder) / "sky.json"))
        d = np.random.default_rng(3).normal(size=(200, 3))
        d /= np.linalg.norm(d, axis=1, keepdims=True)
        np.testing.assert_allclose(again.radiance(d), s.radiance(d))


class CapturedSkyTest(unittest.TestCase):
    def test_the_model_reproduces_the_release_sky_godot_baked(self):
        """Against the release's own environment radiance (Godot's environment_bake_panorama at tick 372, captured on
        the RTX laptop). The bake copies the radiance cubemap, which already carries background_energy_multiplier
        0.5, and multiplies by it again (sky.cpp bake_panorama): the sky that lights and reflects is twice the file."""
        from simulation.release_sky import GODOT_TO_NATIVE, WORLD, read_exr
        capture = Path(__file__).resolve().parents[1] / "build/native-gameplay-check/creek-sites/rtx-water-components/released-sky.exr"
        if not (capture.is_file() and WORLD.is_file()):
            self.skipTest("no captured release sky or release source here")
        baked = read_exr(capture)[..., ::-1] * 2.0                                                    # B, G, R -> R, G, B
        height, width = baked.shape[:2]
        u, v = np.meshgrid((np.arange(width) + 0.5) / width, (np.arange(height) + 0.5) / height)
        theta, phi = v * np.pi, u * 2 * np.pi
        # The bake's panorama: x mirrored against the sky shader's own SKY_COORDS (the sun's halo lands at column 95).
        godot = np.stack([-np.sin(theta) * np.sin(phi), np.cos(theta), -np.sin(theta) * np.cos(phi)], -1)
        model = ReleaseSky.load(WORLD).radiance(godot @ GODOT_TO_NATIVE.T)
        sky = slice(0, height // 2 - 2)
        self.assertLess(np.abs(model[sky] - baked[sky]).mean(), 0.1)
        np.testing.assert_allclose(model[sky].mean((0, 1)), baked[sky].mean((0, 1)), rtol=0.03)
        rows = slice(4, height // 2 - 6)
        a = baked[rows].mean(-1) - baked[rows].mean(-1).mean(1, keepdims=True)
        b = model[rows].mean(-1) - model[rows].mean(-1).mean(1, keepdims=True)
        self.assertGreater((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum()), 0.9)               # the clouds line up


class CloudTest(unittest.TestCase):
    def test_the_noise_tile_is_seamless_and_ramped_as_godot_does(self):
        from simulation.godot_noise import PRIME_Y, colour_ramp, fbm_noise, seamless_image
        self.assertEqual(int(PRIME_Y << 1), -2021106534)                                           # wraps like C++ int
        y, x = np.mgrid[0:64, 0:64]
        value = fbm_noise(x * 8, y * 8, 0.0047)
        self.assertTrue(-1.0 <= value.min() and value.max() <= 1.0)
        tile = seamless_image(128, 128, 0.02, invert=True, skirt=0.073).astype(int)
        inner = np.abs(np.diff(tile, axis=1)).mean()
        self.assertLess(np.abs(tile[:, 0] - tile[:, -1]).mean(), 2 * inner)                         # wraps smoothly
        self.assertLess(np.abs(tile[0] - tile[-1]).mean(), 2 * inner)
        ramp = colour_ramp(np.array([[0, 100, 156, 200]], np.uint8), [0.34773, 0.602436, 0.614618],
                           [[0, 0, 0, 1], [0.0765307] * 3 + [1], [1, 1, 1, 1]])
        self.assertEqual(ramp[0, :, 0].tolist(), [0, 3, 199, 255])           # below, in the two segments, above

    def test_the_port_matches_godots_own_clouds(self):
        """Against godot_cloud_reference.gd's pictures from the release's Godot 4.4 (RTX laptop), once downloaded."""
        from PIL import Image
        from simulation.godot_noise import colour_ramp, seamless_image
        reference = Path(__file__).resolve().parents[1] / "build/native-gameplay-check/godot-clouds"
        if not (reference / "clouds-grey.png").is_file():
            self.skipTest("no Godot reference pictures here")
        grey = seamless_image(512, 512, 0.0047, invert=True, skirt=0.073)
        godot_grey = np.asarray(Image.open(reference / "clouds-grey.png").convert("L"))
        self.assertLessEqual(np.abs(grey.astype(int) - godot_grey).max(), 1)                        # float32 rounding
        clouds = colour_ramp(grey, [0.34773, 0.602436, 0.614618], [[0, 0, 0, 1], [0.0765307] * 3 + [1], [1, 1, 1, 1]])
        godot_clouds = np.asarray(Image.open(reference / "clouds.png").convert("RGBA"))
        self.assertLess(np.mean(clouds != godot_clouds), 0.01)

    def test_clouds_are_added_above_the_horizon_only(self):
        from simulation.release_sky import SkyCover
        cover = SkyCover(frequency=0.02, offsets=(0.0, 1.0), colours=((1, 1, 1, 1), (1, 1, 1, 1)), size=(32, 32))
        cloudy = ReleaseSky(**{**sky().__dict__, "cover": cover})
        up, down = np.array([0.0, 0.6, 0.8]), np.array([0.0, 0.6, -0.8])
        np.testing.assert_allclose(cloudy.radiance(up) - sky().radiance(up), [2.5, 2.5, 2.5], atol=1e-5)   # white * 5 * 0.5
        np.testing.assert_allclose(cloudy.radiance(down), sky().radiance(down))


class DomeTest(unittest.TestCase):
    def setUp(self):
        from pxr import Gf, Usd, UsdLux
        self.folder = tempfile.TemporaryDirectory()
        folder = Path(self.folder.name)
        (folder / CHECK).write_text('{"dome_intensity_per_release_radiance": 123.0, "axes": "measured"}')
        (folder / TEXTURE).write_bytes(b"#?RADIANCE")
        self.stage = Usd.Stage.CreateInMemory()
        dome = UsdLux.DomeLight.Define(self.stage, "/World/Sky")
        dome.AddRotateXYZOp().Set(Gf.Vec3f(90.0, 0.0, 30.0))
        dome.CreateColorAttr(Gf.Vec3f(0.64, 0.79, 1.0))
        dome.CreateIntensityAttr(900.0)

    def tearDown(self):
        self.folder.cleanup()

    def test_the_release_sky_replaces_the_dome(self):
        from pxr import UsdLux
        info = put_on_dome(self.stage, Path(self.folder.name))
        dome = UsdLux.DomeLight(self.stage.GetPrimAtPath("/World/Sky"))
        self.assertEqual((dome.GetIntensityAttr().Get(), info["dome"]), (123.0, "/World/Sky"))
        self.assertTrue(dome.GetTextureFileAttr().Get().path.endswith(TEXTURE))

    def test_reflections_only_keeps_the_built_dome_lighting_and_mirrors_the_release_sky(self):
        from pxr import Gf, UsdGeom, UsdLux
        info = put_on_dome(self.stage, Path(self.folder.name), reflections_only=True)
        built = UsdLux.DomeLight(self.stage.GetPrimAtPath("/World/Sky"))
        mirror = UsdLux.DomeLight(self.stage.GetPrimAtPath(info["dome"]))
        self.assertEqual((built.GetIntensityAttr().Get(), built.GetSpecularAttr().Get()), (900.0, 0.0))
        self.assertFalse(built.GetTextureFileAttr().HasAuthoredValue())
        self.assertEqual((mirror.GetDiffuseAttr().Get(), mirror.GetSpecularAttr().Get(), mirror.GetIntensityAttr().Get()),
                         (0.0, 1.0, 123.0))
        same = UsdGeom.Xformable(built.GetPrim()).GetLocalTransformation()
        self.assertTrue(Gf.IsClose(UsdGeom.Xformable(mirror.GetPrim()).GetLocalTransformation(), same, 1e-9))

    def test_unshadowed_sky_stops_both_domes_casting_shadows(self):
        from simulation.release_sky import unshadow_sky
        info = put_on_dome(self.stage, Path(self.folder.name), reflections_only=True)
        self.assertEqual(unshadow_sky(self.stage), ["/World/Sky", info["dome"]])
        for path in ("/World/Sky", info["dome"]):
            self.assertIs(self.stage.GetPrimAtPath(path).GetAttribute("inputs:shadow:enable").Get(), False)

    def test_unshadowed_sky_without_a_reflections_dome(self):
        from simulation.release_sky import unshadow_sky
        self.assertEqual(unshadow_sky(self.stage), ["/World/Sky"])


if __name__ == "__main__":
    unittest.main()
