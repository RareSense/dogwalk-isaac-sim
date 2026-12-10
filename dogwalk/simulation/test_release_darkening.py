"""Unit tests for release_darkening. Run from dogwalk-robotics: python -m unittest simulation/test_release_darkening.py"""
import math
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.release_darkening import darkening, factor, negative_lights, positive_light  # noqa: E402

DOWN = "Transform3D(1, 0, 0, 0, -4.37114e-08, 1, 0, -1, -4.37114e-08, {x}, {y}, {z})"   # as the release writes it
SCENE = f"""[gd_scene format=3]

[ext_resource type="Script" uid="uid://x" path="res://source/utility/light_area.gd" id="3_rfv24"]

[node name="World" type="Node3D"]

[node name="WorldEnvironment" type="WorldEnvironment" parent="."]

[node name="LightsHubDarken" type="Node3D" parent="WorldEnvironment"]

[node name="HubDarken" type="SpotLight3D" parent="WorldEnvironment/LightsHubDarken"]
transform = {DOWN.format(x=1.0, y=5.0, z=2.0)}
light_energy = 3.0
light_negative = true
spot_range = 10.0
spot_angle = 27.15

[node name="Lamp" type="SpotLight3D" parent="WorldEnvironment/LightsHubDarken"]
transform = {DOWN.format(x=0.0, y=5.0, z=0.0)}

[node name="LightAreaShowel" type="Area3D" parent="WorldEnvironment" groups=["LightAreas"]]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, -50, 0, 40)
script = ExtResource("3_rfv24")

[node name="ShowelDarken" type="SpotLight3D" parent="WorldEnvironment/LightAreaShowel"]
transform = {DOWN.format(x=2.0, y=3.0, z=1.0)}
light_negative = true
"""


class InventoryTest(unittest.TestCase):
    def setUp(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "world.tscn"
            path.write_text(SCENE, encoding="utf-8")
            self.lights = {light.path.rsplit("/", 1)[1]: light for light in negative_lights(path)}

    def test_only_negative_lights_with_their_groups_and_who_switches_them(self):
        self.assertEqual(sorted(self.lights), ["HubDarken", "ShowelDarken"])          # the positive lamp is not one
        self.assertFalse(self.lights["HubDarken"].dynamic)
        self.assertTrue(self.lights["ShowelDarken"].dynamic)                         # under a LightArea, groups=[...]

    def test_positions_include_the_parents_and_spots_point_down_on_the_stage(self):
        hub, showel = self.lights["HubDarken"], self.lights["ShowelDarken"]
        np.testing.assert_allclose(hub.position, [1.0, -2.0, 5.0], atol=1e-6)        # Godot (x, y, z) -> (x, -z, y)
        np.testing.assert_allclose(showel.position, [-48.0, -41.0, 3.0], atol=1e-6)  # plus the area's offset
        np.testing.assert_allclose(hub.axis, [0.0, 0.0, -1.0], atol=1e-6)
        self.assertEqual((hub.range_m, round(math.degrees(math.acos(hub.cos_angle)), 2)), (10.0, 27.15))
        self.assertEqual((showel.range_m, showel.decay), (5.0, 1.0))                  # Godot's defaults
        np.testing.assert_allclose(hub.darkening, [3.0, 3.0, 3.0])


class ShadingTest(unittest.TestCase):
    def setUp(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "world.tscn"
            path.write_text(SCENE, encoding="utf-8")
            self.hub = [light for light in negative_lights(path) if not light.dynamic]

    def test_godot_falloff_under_the_spot_outside_its_cone_and_past_its_range(self):
        up = np.array([[0.0, 0.0, 1.0]] * 3)
        points = np.array([[1.0, -2.0, 0.0],        # 5 m straight below
                           [4.0, -2.0, 0.0],        # 31 degrees off the axis: outside the 27 degree cone
                           [1.0, -2.0, -6.0]])      # 11 m below: past the 10 m range
        d = darkening(points, up, self.hub)
        np.testing.assert_allclose(d[0], 3.0 * (1 - 0.5 ** 4) ** 2 / 5.0 * (1 - 1e-4), rtol=1e-6)
        np.testing.assert_allclose(d[1:], 0.0)

    def test_the_factor_is_the_share_of_light_left(self):
        sky = SimpleNamespace(background_energy=1.0, lights=(SimpleNamespace(direction=[0, 0, 1], radiance=[1, 1, 1]),),
                              radiance=lambda directions: np.full((len(directions), 3), 0.5))
        up = np.array([[0.0, 0.0, 1.0]])
        light = positive_light(up, sky)
        np.testing.assert_allclose(light, [[1.5, 1.5, 1.5]])                          # ambient 0.5 + the sun at 1
        below = np.array([[1.0, -2.0, 0.0]])
        expected = (1.5 - 3.0 * (1 - 0.5 ** 4) ** 2 / 5.0 * (1 - 1e-4)) / 1.5
        np.testing.assert_allclose(factor(below, up, self.hub, sky), [[expected] * 3], rtol=1e-6)


class GeneratedModuleTest(unittest.TestCase):
    @unittest.skipUnless((Path(__file__).resolve().parents[1] / ".source/source/levels/world.tscn").is_file(),
                         "needs the release source")
    def test_the_shipped_material_module_is_what_the_release_generates(self):
        from simulation.release_darkening import mdl_module
        from simulation.release_sky import ReleaseSky
        shipped = Path(__file__).resolve().parent / "mdl" / "release_darkening.mdl"
        self.assertEqual(shipped.read_text(encoding="utf-8"), mdl_module(negative_lights(), ReleaseSky.load()),
                         "regenerate: python simulation/release_darkening.py --mdl simulation/mdl/release_darkening.mdl")


if __name__ == "__main__":
    unittest.main()
