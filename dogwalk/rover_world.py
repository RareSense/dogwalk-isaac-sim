"""An articulated USD rover on the same DOGWALK world, sized to the MuJoCo probe."""

import json
import math
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade
from game_world import BUILD


def build():
    trace = json.loads((BUILD / "pond-trials.json").read_text())
    x, y, z = trace["start_xyz"]
    stage = Usd.Stage.CreateNew(str(BUILD / "DOGWALK-rover.usda"))
    stage.GetRootLayer().subLayerPaths.append("./DOGWALK.usdc")
    stage.SetDefaultPrim(stage.GetPrimAtPath("/World"))
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.)
    stage.SetTimeCodesPerSecond(240)
    stage.SetFramesPerSecond(60)
    stage.SetStartTimeCode(0)
    stage.SetEndTimeCode(24 * 3600 * 240)
    scene = stage.GetPrimAtPath("/World/Physics")
    scene.AddAppliedSchema("PhysxSceneAPI")
    scene.CreateAttribute("physxScene:timeStepsPerSecond", Sdf.ValueTypeNames.UInt, custom=False).Set(240)
    root = "/World/Rover"
    UsdPhysics.ArticulationRootAPI.Apply(UsdGeom.Xform.Define(stage, root).GetPrim())
    rubber = UsdShade.Material.Define(stage, root + "/Rubber")
    contact = UsdPhysics.MaterialAPI.Apply(rubber.GetPrim())
    contact.CreateStaticFrictionAttr(1.)
    contact.CreateDynamicFrictionAttr(1.)
    contact.CreateRestitutionAttr(0.)
    for p in [rubber.GetPrim(), *(stage.GetPrimAtPath("/World/Materials/" + n) for n in ("snow", "ice"))]:
        p.AddAppliedSchema("PhysxMaterialAPI")
        p.CreateAttribute("physxMaterial:frictionCombineMode", Sdf.ValueTypeNames.Token, custom=False).Set("min")
    def rigid(path, position, mass):
        node = UsdGeom.Xform.Define(stage, path)
        node.AddTranslateOp().Set(Gf.Vec3d(*position))
        node.AddOrientOp().Set(Gf.Quatf(math.sqrt(.5), 0, 0, -math.sqrt(.5)))
        UsdPhysics.RigidBodyAPI.Apply(node.GetPrim())
        UsdPhysics.MassAPI.Apply(node.GetPrim()).CreateMassAttr(mass)
        return node
    base = rigid(root + "/Base", (x, y, z), 7.5)
    body = UsdGeom.Cube.Define(stage, root + "/Base/Chassis")
    body.CreateSizeAttr(1.)
    body.AddTranslateOp().Set(Gf.Vec3d(0, 0, .075))
    body.AddScaleOp().Set(Gf.Vec3f(.49, .286, .11))
    body.CreateDisplayColorAttr([Gf.Vec3f(.75, .32, .11)])
    UsdPhysics.CollisionAPI.Apply(body.GetPrim())
    for axle, dx in (("Front", .17), ("Rear", -.17)):
        for side, dy in (("Left", .166), ("Right", -.166)):
            name = axle + side
            wheel = rigid(root + "/" + name, (x+dy, y-dx, z), .36)
            tire = UsdGeom.Cylinder.Define(stage, root + "/" + name + "/Tire")
            tire.CreateAxisAttr(UsdGeom.Tokens.y)
            tire.CreateRadiusAttr(.105)
            tire.CreateHeightAttr(.066)
            tire.CreateDisplayColorAttr([Gf.Vec3f(.09, .08, .11)])
            UsdPhysics.CollisionAPI.Apply(tire.GetPrim())
            UsdShade.MaterialBindingAPI.Apply(tire.GetPrim()).Bind(rubber, materialPurpose="physics")
            joint = UsdPhysics.RevoluteJoint.Define(stage, root + "/Axles/" + name)
            joint.CreateBody0Rel().SetTargets([base.GetPath()])
            joint.CreateBody1Rel().SetTargets([wheel.GetPath()])
            joint.CreateLocalPos0Attr(Gf.Vec3f(dx, dy, 0))
            joint.CreateLocalPos1Attr(Gf.Vec3f(0.))
            joint.CreateAxisAttr("Y")
            drive = UsdPhysics.DriveAPI.Apply(joint.GetPrim(), "angular")
            drive.CreateTypeAttr("force")
            drive.CreateStiffnessAttr(0.)
            drive.CreateDampingAttr(1.5 * math.pi / 180.)
            drive.CreateMaxForceAttr(9.)
            drive.CreateTargetVelocityAttr(0.)
    stage.GetRootLayer().Save()


if __name__ == "__main__":
    build()
