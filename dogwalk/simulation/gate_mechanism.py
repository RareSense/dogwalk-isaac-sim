"""The fence gate as a physical mechanism: a hinged 7 kg leaf that a robot can push, block and pass.

`author()` turns the released gate into a rigid leaf on a revolute hinge. It is used by the scene build
(build_scene.py) and by the live story runtime (isaac_objects.WorldObjects with physical_gate=True),
so both share one definition. In the live story the game's gate state no longer swaps the released
"closed" and "open" colliders; it latches or unlocks the hinge (`set_unlocked`) and the physics decides
how far the leaf swings. `leaf_angle_deg()` reads that angle back for the shared gate rule.

Gate geometry and forces (hinge limits, the child's opening torque, the latch slack) are those of the
gate experiment, gate_scenario.py, which passes in both Isaac Sim and MuJoCo.
"""
from __future__ import annotations

import math

from pxr import Gf, Sdf, UsdGeom, UsdPhysics, UsdSemantics, UsdShade

import gate_scenario
from simulation.contact_materials import stage_material

GATE ="/World/Environment/SE_fence_4/SL_fence_props_7/PR_fence_gate_1"
LEAF = "/World/LiveObjects/gate/GEO_fence_gate"
HINGE = "/World/GateHinge"
PROBE = "/World/GateProbe"
LEAF_MASS_KG = 7.0
# Stage drive: 8 N m per degree towards the target, 1.4 N m s per degree of damping.
STIFFNESS, DAMPING = 8.0, 1.4
# Torque limit of the authored drive in the standalone scene (a person working the gate by hand).
HAND_TORQUE_NM = 220.0


def author(stage, move_latch: bool = True, leaf_path: str = LEAF):
    """Make the released gate leaf a rigid body on a revolute hinge, closed and latched. `leaf_path`: the leaf prim
    (the native player mirrors the game's objects under /World/Gameplay, so its leaf lives there)."""
    layer = stage.GetEditTarget().GetLayer()
    leaf = stage.GetPrimAtPath(leaf_path)
    leaf_matrix = UsdGeom.XformCache().GetLocalToWorldTransform(leaf)
    hinge = leaf_matrix.ExtractTranslation()
    UsdPhysics.RigidBodyAPI.Apply(leaf)
    UsdPhysics.MassAPI.Apply(leaf).CreateMassAttr(LEAF_MASS_KG)
    leaf.SetCustomDataByKey("massProvenance", "Assumed for this robotics scene, in kg")
    UsdSemantics.LabelsAPI.Apply(leaf, "class").CreateLabelsAttr(["gate"])
    # The leaf collides as the released "closed" collision box, carried along by the leaf.
    original = stage.GetPrimAtPath(GATE + "/COL_collision_primitive_CLOSED_1/Shape")
    source_matrix = UsdGeom.XformCache().GetLocalToWorldTransform(original)
    proxy = UsdGeom.Cube.Define(stage, leaf_path + "/Collision")
    proxy.CreateSizeAttr(UsdGeom.Cube(original).GetSizeAttr().Get())
    proxy.AddTransformOp().Set(source_matrix * leaf_matrix.GetInverse())
    proxy.CreateVisibilityAttr("invisible")
    UsdPhysics.CollisionAPI.Apply(proxy.GetPrim())
    UsdShade.MaterialBindingAPI.Apply(proxy.GetPrim()).Bind(stage_material(stage, "wood"), materialPurpose="physics")
    for name in ("COL_collision_primitive_CLOSED_1", "COL_collision_primitive_OPEN_2"):
        stage.GetPrimAtPath(GATE + "/" + name).SetActive(False)
    if move_latch:
        lock = stage.GetPrimAtPath("/World/LiveObjects/gate/GEO_gate_lock")
        target = leaf.GetPath().AppendChild("Latch")
        spec = next(s for s in lock.GetPrimStack() if s.specifier == Sdf.SpecifierDef)
        Sdf.CopySpec(spec.layer, spec.path, layer, target)
        lock_xform = UsdGeom.XformCache().GetLocalToWorldTransform(lock)
        UsdGeom.Xformable(stage.GetPrimAtPath(target)).GetOrderedXformOps()[0].Set(lock_xform * leaf_matrix.GetInverse())
        lock.SetActive(False)
    joint = UsdPhysics.RevoluteJoint.Define(stage, HINGE)
    joint.CreateBody1Rel().SetTargets([leaf.GetPath()])
    joint.CreateLocalPos0Attr(Gf.Vec3f(hinge))
    joint.CreateLocalRot0Attr(Gf.Quatf(leaf_matrix.ExtractRotationQuat()))
    joint.CreateAxisAttr("Z")
    joint.CreateLowerLimitAttr(-gate_scenario.LIMIT_DEG)
    joint.CreateUpperLimitAttr(1.)
    drive = UsdPhysics.DriveAPI.Apply(joint.GetPrim(), "angular")
    drive.CreateTypeAttr("force")
    drive.CreateStiffnessAttr(STIFFNESS)
    drive.CreateDampingAttr(DAMPING)
    drive.CreateMaxForceAttr(HAND_TORQUE_NM)
    drive.CreateTargetPositionAttr(0.)
    joint.GetPrim().SetDocumentation("Target position 0 degrees closes the gate. -90 degrees opens it.")
    centre = source_matrix.ExtractTranslation()
    centre[2] = .34
    direction = leaf_matrix.TransformDir(Gf.Vec3d(0, -1, 0)).GetNormalized()
    probe = UsdGeom.Xform.Define(stage, PROBE)
    probe.ClearXformOpOrder()   # a scene built with the gate (build_scene.py) already places the probe
    probe.AddTranslateOp().Set(centre - .9 * direction)
    probe.GetPrim().CreateAttribute("dogwalk:direction", Sdf.ValueTypeNames.Double3).Set(direction)
    # Keep the leaf from colliding with its own hinge post at the pivot.
    UsdPhysics.FilteredPairsAPI.Apply(leaf).CreateFilteredPairsRel().SetTargets([
        GATE + "/LI_fence_pole_01_12/COL_collision_primitive_006_1/Shape"])


def set_unlocked(stage, unlocked: bool):
    """Latch the gate (it rattles within LOCK_SLACK_DEG) or unlock it so a child's push swings it open.
    Takes effect immediately when changed during simulation."""
    joint = UsdPhysics.RevoluteJoint(stage.GetPrimAtPath(HINGE))
    drive = UsdPhysics.DriveAPI(joint.GetPrim(), "angular")
    if unlocked:
        joint.GetLowerLimitAttr().Set(-gate_scenario.LIMIT_DEG)
        joint.GetUpperLimitAttr().Set(1.0)
        drive.GetMaxForceAttr().Set(gate_scenario.OPENING_TORQUE_NM)
        drive.GetTargetPositionAttr().Set(-gate_scenario.OPEN_TARGET_DEG)
    else:
        joint.GetLowerLimitAttr().Set(-gate_scenario.LOCK_SLACK_DEG)
        joint.GetUpperLimitAttr().Set(gate_scenario.LOCK_SLACK_DEG)
        drive.GetTargetPositionAttr().Set(0.0)


def leaf_angle_deg(stage, physx_interface, leaf_path: str = LEAF) -> float:
    """Measured hinge angle in degrees (0 shut, -90 open) from the leaf's simulated pose."""
    pose = physx_interface.get_rigidbody_transformation(leaf_path)
    if not pose["ret_val"]:
        raise RuntimeError("The gate leaf is not in the simulation")
    qx, qy, qz, qw = pose["rotation"]
    leaf_yaw = math.degrees(math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz)))
    frame = UsdPhysics.RevoluteJoint(stage.GetPrimAtPath(HINGE)).GetLocalRot0Attr().Get()
    hinge_yaw = math.degrees(2 * math.atan2(frame.GetImaginary()[2], frame.GetReal()))
    return (leaf_yaw - hinge_yaw + 180) % 360 - 180
