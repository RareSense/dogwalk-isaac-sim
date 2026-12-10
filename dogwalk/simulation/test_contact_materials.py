"""Unit tests for the shared contact materials. Needs OpenUSD (pxr), e.g. the project's .venv:
.venv/bin/python -m unittest simulation/test_contact_materials.py"""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from pxr import Usd, UsdPhysics
except ImportError:  # the system Python on the Mac has no OpenUSD
    Usd = None


@unittest.skipIf(Usd is None, "OpenUSD (pxr) is not installed")
class StageMaterialTest(unittest.TestCase):
    def setUp(self):
        from simulation.contact_materials import CONTACT, stage_material
        self.contact, self.stage_material = CONTACT, stage_material
        self.stage = Usd.Stage.CreateInMemory()

    def test_a_missing_material_is_defined_with_the_shared_coefficients(self):
        material = self.stage_material(self.stage, "wood")
        api = UsdPhysics.MaterialAPI(material.GetPrim())
        values = (api.GetStaticFrictionAttr().Get(), api.GetDynamicFrictionAttr().Get(),
                  api.GetRestitutionAttr().Get())
        self.assertEqual(str(material.GetPath()), "/World/Materials/wood")
        for got, expected in zip(values, self.contact["wood"]):
            self.assertAlmostEqual(got, expected, places=6)

    def test_an_existing_stage_material_is_reused_unchanged(self):
        from simulation.contact_materials import contact_material
        existing = contact_material(self.stage, "/World/Materials/wood", "wood")
        UsdPhysics.MaterialAPI(existing.GetPrim()).GetDynamicFrictionAttr().Set(0.3)
        again = self.stage_material(self.stage, "wood")
        self.assertEqual(again.GetPath(), existing.GetPath())
        self.assertAlmostEqual(UsdPhysics.MaterialAPI(again.GetPrim()).GetDynamicFrictionAttr().Get(), 0.3, places=6)


if __name__ == "__main__":
    unittest.main()
