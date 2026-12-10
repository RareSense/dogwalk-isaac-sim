"""Unit tests for gate_mechanism. Run from dogwalk-robotics: python -m unittest simulation/test_gate_mechanism.py"""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pxr import Gf, Usd, UsdGeom, UsdPhysics  # noqa: E402

from simulation import gate_mechanism  # noqa: E402
from simulation.gate_mechanism import GATE, HINGE, LEAF, PROBE  # noqa: E402

MIRRORED_LEAF = "/World/Gameplay/LiveObjects/gate/GEO_fence_gate"


def gate_stage():
    """The prims author() reads: the released gate's colliders and pole, and the leaf where the scene and the
    native player keep it (2 m along x from the origin, turned 90 degrees)."""
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    for name in ("COL_collision_primitive_CLOSED_1", "COL_collision_primitive_OPEN_2",
                 "LI_fence_pole_01_12/COL_collision_primitive_006_1"):
        box = UsdGeom.Cube.Define(stage, f"{GATE}/{name}/Shape")
        box.CreateSizeAttr(1.0)
        box.AddTranslateOp().Set(Gf.Vec3d(2.0, 0.6, 0.5))
    for path in (LEAF, MIRRORED_LEAF):
        leaf = UsdGeom.Xform.Define(stage, path)
        leaf.AddTranslateOp().Set(Gf.Vec3d(2.0, 0.0, 0.0))
        leaf.AddRotateZOp().Set(90.0)
    return stage


class AuthorTest(unittest.TestCase):
    def test_the_native_player_rebinds_a_scene_that_already_has_the_gate(self):
        stage = gate_stage()
        gate_mechanism.author(stage, move_latch=False)                    # as build_scene.py did offline
        stage.SetEditTarget(stage.GetSessionLayer())                      # then NativeGameplay, in its session:
        for name in ("COL_collision_primitive_CLOSED_1", "COL_collision_primitive_OPEN_2"):
            stage.GetPrimAtPath(f"{GATE}/{name}").SetActive(True)          # the released colliders come back
        gate_mechanism.author(stage, move_latch=False, leaf_path=MIRRORED_LEAF)   # the live story's leaf
        probe = UsdGeom.Xformable(stage.GetPrimAtPath(PROBE))
        self.assertEqual([op.GetOpName() for op in probe.GetOrderedXformOps()], ["xformOp:translate"])
        joint = UsdPhysics.RevoluteJoint(stage.GetPrimAtPath(HINGE))
        self.assertEqual(joint.GetBody1Rel().GetTargets(), [MIRRORED_LEAF])
        self.assertTrue(stage.GetPrimAtPath(MIRRORED_LEAF).HasAPI(UsdPhysics.RigidBodyAPI))

    def test_the_probe_stands_in_front_of_the_closed_leaf(self):
        stage = gate_stage()
        gate_mechanism.author(stage, move_latch=False)
        probe = UsdGeom.Xformable(stage.GetPrimAtPath(PROBE))
        position = probe.ComputeLocalToWorldTransform(Usd.TimeCode.Default()).ExtractTranslation()
        direction = stage.GetPrimAtPath(PROBE).GetAttribute("dogwalk:direction").Get()
        # 0.9 m from the closed collider's centre (at 0.34 m height), against the leaf's -y axis
        self.assertTrue(Gf.IsClose(position, Gf.Vec3d(2.0, 0.6, 0.34) - 0.9 * direction, 1e-6))
        self.assertTrue(Gf.IsClose(direction, Gf.Vec3d(1.0, 0.0, 0.0), 1e-6))   # the leaf's -y after 90 degrees


if __name__ == "__main__":
    unittest.main()
