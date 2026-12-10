"""Unit tests for native_effects' light translation (needs pxr).
Run from dogwalk-robotics: python -m unittest simulation/test_native_effects.py"""
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    from pxr import Usd, UsdLux
except ImportError:  # system Python without USD
    Usd = None


@unittest.skipIf(Usd is None, "needs pxr")
class LightShadowsTest(unittest.TestCase):
    def setUp(self):
        from simulation.native_effects import light_shadows
        self.light_shadows = light_shadows
        self.stage = Usd.Stage.CreateInMemory()
        self.light = UsdLux.DistantLight.Define(self.stage, "/World/Lighting/EnvironmentLights")

    def shadow(self):
        attribute = self.light.GetPrim().GetAttribute("inputs:shadow:enable")
        return attribute.Get() if attribute and attribute.HasAuthoredValue() else None

    def test_a_light_without_godot_shadows_casts_none(self):
        self.light_shadows(self.light, {"name": "EnvironmentLights", "shadow": False})
        self.assertIs(self.shadow(), False)

    def test_a_shadowed_light_keeps_its_shadows(self):
        self.light_shadows(self.light, {"name": "Sun", "shadow": True})
        self.assertIs(self.shadow(), True)

    def test_a_row_without_the_flag_changes_nothing(self):
        self.light_shadows(self.light, {"name": "Sun"})
        self.assertIsNone(self.shadow())


if __name__ == "__main__":
    unittest.main()
