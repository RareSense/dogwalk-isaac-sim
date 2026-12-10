"""Unit tests for native_animal. Run from dogwalk-robotics: python -m unittest simulation/live_wildlife/test_native_animal.py"""
import base64
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def pose(shift=0.0, visible=True):
    bones = np.zeros((2, 3, 4), "<f4")
    bones[:, 0, 0] = bones[:, 1, 1] = bones[:, 2, 2] = 1.0
    bones[:, 0, 3] = [1.0 + shift, 2.0]
    return {"visible": visible, "bones": base64.b64encode(bones.tobytes()).decode()}


class NativeAnimalTest(unittest.TestCase):
    def setUp(self):
        from pxr import Gf, Tf, Usd, UsdGeom, UsdPhysics
        from simulation.live_wildlife.native_animal import NativeAnimal
        self.stage = Usd.Stage.CreateInMemory()
        root = UsdGeom.Xform.Define(self.stage, "/World/Wildlife/Bird")
        root.AddTranslateOp().Set(Gf.Vec3d(0.0))
        UsdPhysics.CollisionAPI.Apply(UsdGeom.Cube.Define(self.stage, "/World/Wildlife/Bird/Collision").GetPrim())
        for bone in (0, 1):
            mesh = UsdGeom.Mesh.Define(self.stage, f"/World/Wildlife/Bird/GEO_body_Bone_{bone}")
            mesh.AddTransformOp().Set(Gf.Matrix4d(1.0))
        self.animal = NativeAnimal(self.stage, "Bird")
        self.changes = 0
        self.listener = Tf.Notice.Register(Usd.Notice.ObjectsChanged, self.count, self.stage)

    def count(self, notice, sender):
        self.changes += len(notice.GetChangedInfoOnlyPaths()) + len(notice.GetResyncedPaths())

    def tearDown(self):
        self.listener.Revoke()

    def test_an_unchanged_pose_writes_nothing_and_a_new_one_writes_the_animal(self):
        self.animal.update(pose())
        first = self.changes
        self.assertGreater(first, 0)
        centre = self.animal.update(pose())                  # the game sent the same pose again
        self.assertEqual(self.changes, first)
        self.assertIsNotNone(centre)
        self.animal.update(pose(shift=0.5))                  # it moved
        self.assertGreater(self.changes, first)

    def test_showing_again_with_the_same_pose_shows_it_where_it_was(self):
        from pxr import UsdGeom
        self.animal.update(pose())
        self.animal.update(pose(visible=False))
        self.animal.update(pose())
        self.assertEqual(UsdGeom.Imageable(self.stage.GetPrimAtPath("/World/Wildlife/Bird")).GetVisibilityAttr().Get(),
                         "inherited")


if __name__ == "__main__":
    unittest.main()
