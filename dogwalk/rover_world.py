"""Put a robot on the DOGWALK world: build/DOGWALK-rover.usda.

    python rover_world.py [--robot jackal|rover]

The default robot is the Clearpath Jackal from NVIDIA's Isaac Sim 6.2 robot library, copied into
build/robots/jackal so the scene works offline and carries the model's BSD-3 licence. The original
home-made four-wheel rover (sized to the MuJoCo probe) is still available as --robot rover.
Robot paths, wheel joints and sensor mounts come from robots.py. The output file keeps its historical
name because many tools open DOGWALK-rover.usda.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import urllib.request

from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade

from game_world import BUILD
from isaac_objects import set_orientation
import robots

ISAAC_ASSETS = "https://omniverse-content-production.s3-us-west-2.amazonaws.com/Assets/Isaac/6.2/"
JACKAL_FILES = ("jackal.usd", "configuration/jackal_robot_schema.usd", "LICENSE")
# Clearpath's published Jackal: 17 kg in total, 0.508 x 0.430 x 0.250 m, 65 mm ground clearance.
JACKAL_TOTAL_MASS_KG = 17.0
JACKAL_WHEEL_MASS_KG = 0.477          # the library model's wheel links
JACKAL_GROUND_CLEARANCE_M = 0.065
JACKAL_HEIGHT_M = 0.25
# Facing of the robot at the start, as for the original rover (-90 degrees about Z).
START_YAW = Gf.Quatf(math.sqrt(.5), 0, 0, -math.sqrt(.5))


def new_stage():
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
    return stage


def tyre_material(stage):
    """Rubber tyres. 'min' combining makes the ground's friction (snow 0.65, ice 0.10) decide grip."""
    rubber = UsdShade.Material.Define(stage, robots.ROOT + "/Rubber")
    contact = UsdPhysics.MaterialAPI.Apply(rubber.GetPrim())
    contact.CreateStaticFrictionAttr(1.)
    contact.CreateDynamicFrictionAttr(1.)
    contact.CreateRestitutionAttr(0.)
    for p in [rubber.GetPrim(), *(stage.GetPrimAtPath("/World/Materials/" + n) for n in ("snow", "ice"))]:
        p.AddAppliedSchema("PhysxMaterialAPI")
        p.CreateAttribute("physxMaterial:frictionCombineMode", Sdf.ValueTypeNames.Token, custom=False).Set("min")
    return rubber


def build_rover(stage, start):
    """The original experimental rover: a 7.5 kg box on four 0.36 kg wheels, 0.105 m radius."""
    x, y, z = start
    root = robots.ROOT
    UsdPhysics.ArticulationRootAPI.Apply(UsdGeom.Xform.Define(stage, root).GetPrim())
    rubber = tyre_material(stage)

    def rigid(path, position, mass):
        node = UsdGeom.Xform.Define(stage, path)
        node.AddTranslateOp().Set(Gf.Vec3d(*position))
        node.AddOrientOp().Set(START_YAW)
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


def fetch_jackal(target: Path) -> Path:
    """Copy the Jackal model and its licence from NVIDIA's library into the build, once."""
    for name in JACKAL_FILES:
        path = target / name
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            source = ISAAC_ASSETS + "Isaac/Robots/Clearpath/Jackal/" + name
            with urllib.request.urlopen(source, timeout=120) as response, path.open("wb") as out:
                shutil.copyfileobj(response, out)
    return target / "jackal.usd"


def build_jackal(stage, start):
    """The Clearpath Jackal, referenced from the library model and completed for this scene."""
    robot = robots.JACKAL
    model = fetch_jackal(BUILD / "robots" / "jackal")
    root = UsdGeom.Xform.Define(stage, robots.ROOT)
    root.GetPrim().GetReferences().AddReference("./" + model.relative_to(BUILD).as_posix(), "/jackal")
    # The original rover's start places its axle at `start`; the Jackal's base sits lower in its frame.
    # The library model already carries translate, orient (quatd) and scale ops: set those.
    x, y, z = start
    axle_height = robots.ROVER.wheel_radius_m
    base_height = robot.wheel_radius_m - robot.axle_above_base_m
    root.GetPrim().GetAttribute("xformOp:translate").Set(Gf.Vec3d(x, y, z - axle_height + base_height + .01))
    set_orientation(root.GetPrim().GetAttribute("xformOp:orient"), START_YAW)

    # The library model leaves the chassis mass unset, which PhysX would derive from its small
    # collider (well under 1 kg). Use Clearpath's 17 kg vehicle.
    base = stage.GetPrimAtPath(robot.base)
    UsdPhysics.MassAPI.Apply(base).CreateMassAttr(JACKAL_TOTAL_MASS_KG - 4 * JACKAL_WHEEL_MASS_KG)
    # Its collider is an 18 x 10 x 3 cm box above the wheels, so characters and the gate would pass
    # through most of the vehicle. Add the chassis volume between the wheels, from the ground clearance
    # to the published height.
    bottom = JACKAL_GROUND_CLEARANCE_M - base_height
    top = JACKAL_HEIGHT_M - base_height
    chassis = UsdGeom.Cube.Define(stage, robot.chassis_collider)
    chassis.CreateSizeAttr(1.)
    chassis.AddTranslateOp().Set(Gf.Vec3d(0, 0, (bottom + top) / 2))
    chassis.AddScaleOp().Set(Gf.Vec3f(0.42, 0.31, top - bottom))
    chassis.CreatePurposeAttr(UsdGeom.Tokens.guide)
    UsdPhysics.CollisionAPI.Apply(chassis.GetPrim())

    rubber = tyre_material(stage)
    for path in robot.wheel_colliders:
        UsdShade.MaterialBindingAPI.Apply(stage.GetPrimAtPath(path)).Bind(rubber, materialPurpose="physics")


BUILDERS = {"rover": build_rover, "jackal": build_jackal}


def build(robot_name: str = robots.JACKAL.name):
    trace = json.loads((BUILD / "pond-trials.json").read_text())
    stage = new_stage()
    BUILDERS[robot_name](stage, trace["start_xyz"])
    root = stage.GetPrimAtPath(robots.ROOT)
    root.CreateAttribute(robots.ROBOT_ATTRIBUTE, Sdf.ValueTypeNames.String).Set(robot_name)
    stage.GetRootLayer().Save()
    return BUILD / "DOGWALK-rover.usda"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--robot", choices=sorted(BUILDERS), default=robots.JACKAL.name)
    print(build(parser.parse_args().robot))
