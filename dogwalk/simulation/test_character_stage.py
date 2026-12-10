"""Unit tests for character_stage.CharacterModels with the release's own character data.
Run from dogwalk-robotics: python -m unittest simulation/test_character_stage.py"""
import copy
import json
import sys
from pathlib import Path
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATA = ROOT / "build/native-gameplay-resources/DOGWALK-characters.json"


@unittest.skipUnless(DATA.is_file(), "needs the packaged character data (package_native_gameplay.py)")
class AttachmentTest(unittest.TestCase):
    def setUp(self):
        from pxr import Usd, UsdGeom
        import character_stage
        self.data = json.loads(DATA.read_text())
        self.stage = Usd.Stage.CreateInMemory()
        UsdGeom.SetStageUpAxis(self.stage, UsdGeom.Tokens.z)
        UsdGeom.Xform.Define(self.stage, "/World")
        self.models = character_stage.CharacterModels(self.stage, self.data["parts"], author=True)
        self.models.update(self.data["initial"])
        self.key = next(k for k in self.models.attachments if "mouth" in k)

    def points(self):
        mesh = self.models.attachments[self.key][1][0][0]
        return np.asarray(mesh.GetPointsAttr().Get())

    def test_a_hidden_attachment_is_not_rewritten_and_is_placed_again_when_it_shows(self):
        before = self.points()
        packet = copy.deepcopy(self.data["initial"])
        state = packet["meshes"][self.key]
        state["visible"], state["transform"] = False, shifted(state["transform"])   # the mouth moves on the face
        self.models.update(packet)
        np.testing.assert_array_equal(self.points(), before)                 # hidden: untouched
        packet["meshes"][self.key]["visible"] = True
        self.models.update(packet)
        self.assertGreater(np.abs(self.points() - before).max(), 0.1)        # shown: placed where it now is


def shifted(m):
    """A release transform (3 x 4 rows or 12 numbers, translation last in each row) moved 0.5 m along x."""
    flat = np.asarray(m, float).reshape(-1)
    flat = flat.copy()
    flat[3] += 0.5
    return flat.reshape(np.shape(m)).tolist()


if __name__ == "__main__":
    unittest.main()
