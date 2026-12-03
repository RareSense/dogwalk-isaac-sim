"""Build the editable, game-independent DOGWALK stage and its portable package."""
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import sys
from zipfile import ZipFile, ZIP_DEFLATED

import numpy as np
from PIL import Image
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdPhysics, UsdSemantics, UsdShade, UsdUtils

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from character_stage import CharacterModels, check_character_parts
from simulation.character_animation import write_pose_animation
from export_world import Exporter, T
from game_world import BUILD, UPSTREAM, GameWorld, Z_UP
from isaac_objects import ITEMS, usd_matrix, vec3_array, z_up_transform

OUT = BUILD / "native-scene"
STAGE = "DOGWALK-Simulation.usda"
GATE = "/World/Environment/SE_fence_4/SL_fence_props_7/PR_fence_gate_1"
LIVE = "/World/LiveObjects/"
# Effective coefficients for these simulated surfaces, not physical measurements.
CONTACT = {"wood":(.60,.45,.10), "stone":(.75,.60,.05), "plastic":(.52,.40,.12),
           "metal":(.48,.32,.10), "felt":(.65,.50,.60)}
ASSET_CLASSES = {
    "bird_houses":("birdhouse","wood"), "boulders":("rock","stone"), "bushes":("bush",None),
    "fence_parts":("fence","wood"), "pine_tree_alpha":("tree","wood"), "roots":("root","wood"),
    "shrubs_and_grass":("vegetation",None), "signs":("sign","wood"), "stone_plateaus":("rock","stone"),
    "stone_walls":("wall","stone"), "tree_shrooms":("mushroom",None), "trees":("tree","wood"),
    "bug_hotel":("insect_house","wood"), "camping_table":("table","wood"),
    "creek_bridge":("bridge","wood"), "fence_gate":("gate","wood"), "shed":("shed","wood"),
    "sign_board":("sign","wood"), "willow_tree":("tree","wood"), "snow_piles":("snow",None)}


def texture_copy(source, target, limit):
    with Image.open(source) as img:
        if img.mode == "P":
            img = img.convert("RGBA")
        img.thumbnail((limit, limit), Image.Resampling.LANCZOS)
        img.save(target)


def resource(tres, parameter):
    ref = re.search(r'^shader_parameter/' + parameter + r' = ExtResource\("([^"]+)"\)', tres, re.M)
    if ref:
        entry = re.search(r'path="res://([^"]+)" id="' + re.escape(ref[1]) + '"', tres)
        if entry:
            return UPSTREAM / entry[1]
    return None


class PaperExporter(Exporter):
    """Use the artwork's second UV set, paper normals and alpha cutouts in the RTX viewport."""
    def texture(self, path):
        path = path.resolve()
        if path not in self.copied:
            name = hashlib.sha256(path.relative_to(UPSTREAM).as_posix().encode()).hexdigest()[:10] + "_" + path.name
            texture_copy(path, self.textures / name, 1024)
            self.copied[path] = "../textures/" + name
        return self.copied[path]

    def material(self, stage, asset, index):
        mat = super().material(stage, asset, index)
        path = str(mat.GetPath())
        shader = UsdShade.Shader.Get(stage, path + "/Surface")
        original = asset.data["materials"][index]
        settings = self.game_material(original)
        if not settings or not shader:
            return mat
        uv = UsdShade.Shader.Get(stage, path + "/UV")
        if not uv:
            return mat

        def sampler(label, texture, secondary):
            reader = uv
            if secondary:
                reader = UsdShade.Shader.Define(stage, path + "/UV2")
                reader.CreateIdAttr("UsdPrimvarReader_float2")
                reader.CreateInput("varname", T.Token).Set("st1")
            tex = UsdShade.Shader.Define(stage, path + "/" + label)
            tex.CreateIdAttr("UsdUVTexture")
            tex.CreateInput("sourceColorSpace", T.Token).Set("raw")
            tex.CreateInput("file", T.Asset).Set(Sdf.AssetPath(self.texture(texture)))
            tex.CreateInput("st", T.Float2).ConnectToSource(reader.CreateOutput("result", T.Float2))
            return tex

        normal = resource(settings, "normal_texture")
        match = re.search(r'shader_parameter/normal_strength = ([\d.eE+-]+)', settings)
        strength = float(match[1]) if match else 1.
        if normal and strength > 0:
            tex = sampler("PaperNormal", normal, "normal_use_uv2 = true" in settings)
            y = -strength if "invert_normal = true" in settings else strength
            tex.CreateInput("scale", T.Float4).Set(Gf.Vec4f(2*strength, 2*y, 2, 1))
            tex.CreateInput("bias", T.Float4).Set(Gf.Vec4f(-strength, -y, -1, 0))
            shader.CreateInput("normal", T.Normal3f).ConnectToSource(tex.CreateOutput("rgb", T.Float3))
        edge = resource(settings, "edge_texture")
        albedo = UsdShade.Shader.Get(stage, path + "/Albedo")
        if edge:
            alpha = sampler("PaperEdge", edge, True)
            channel = "r" if "edge_use_alpha = false" in settings else "a"
            shader.CreateInput("opacity", T.Float).ConnectToSource(alpha.CreateOutput(channel, T.Float))
            shader.CreateInput("opacityThreshold", T.Float).Set(.35)
        elif albedo:
            shader.CreateInput("opacity", T.Float).ConnectToSource(albedo.CreateOutput("a", T.Float))
            # RTX interprets a partially opaque Preview Surface as transmissive.
            # A cutout retains the snow beneath the edges of the painted path.
            shader.CreateInput("opacityThreshold", T.Float).Set(.3)
        return mat


def label(prim, name):
    UsdSemantics.LabelsAPI.Apply(prim, "class").CreateLabelsAttr([name])


def contact_material(stage, path, kind):
    mat = UsdShade.Material.Define(stage, path)
    material = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
    static, dynamic, bounce = CONTACT[kind]
    material.CreateStaticFrictionAttr(static)
    material.CreateDynamicFrictionAttr(dynamic)
    material.CreateRestitutionAttr(bounce)
    mat.GetPrim().SetCustomDataByKey("provenance", "Assumed effective " + kind + " contact parameters")
    return mat


def asset_properties():
    for path in (OUT/"assets").glob("*.usdc"):
        stage = Usd.Stage.Open(str(path))
        root = stage.GetDefaultPrim()
        source = Path(root.GetCustomDataByKey("gameSource"))
        name = source.parts[2]
        if name not in ASSET_CLASSES:
            continue
        semantic, kind = ASSET_CLASSES[name]
        label(root, semantic)
        own_shapes = [p for p in stage.Traverse() if p.HasAPI(UsdPhysics.CollisionAPI)]
        if kind and own_shapes:
            mat = contact_material(stage, "/Asset/Looks/Physics_" + kind, kind)
            for prim in own_shapes:
                UsdShade.MaterialBindingAPI.Apply(prim).Bind(mat, materialPurpose="physics")
        stage.GetRootLayer().Save()


def body(prim, mass):
    UsdPhysics.RigidBodyAPI.Apply(prim)
    UsdPhysics.MassAPI.Apply(prim).CreateMassAttr(mass)
    prim.SetCustomDataByKey("massProvenance", "Assumed for this robotics scene, in kg")


def movable_items(stage):
    stage.GetPrimAtPath("/World/InteractionBodies").SetActive(False)
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ["default"])
    mats = {kind:contact_material(stage,"/World/Materials/"+kind,kind) for kind in CONTACT}
    for name, mass in zip(ITEMS, (.12, .22, 1.2, .55)):
        group = UsdGeom.Xform.Define(stage, LIVE + name)
        origin = cache.ComputeWorldBound(group.GetPrim()).ComputeAlignedRange().GetMidpoint()
        group.AddTranslateOp().Set(origin)
        body(group.GetPrim(), mass)
        label(group.GetPrim(), name)
        kind = {"branch":"wood","tennis_ball":"felt","traffic_cone":"plastic","shovel":"metal"}[name]
        UsdShade.MaterialBindingAPI.Apply(group.GetPrim()).Bind(mats[kind],materialPurpose="physics")
        for part in group.GetPrim().GetChildren():
            xf = UsdGeom.Xformable(part).GetOrderedXformOps()[0]
            matrix = xf.Get()
            matrix.SetTranslateOnly(matrix.ExtractTranslation() - origin)
            xf.Set(matrix)
            if name != "tennis_ball":
                for mesh in part.GetChildren():
                    UsdPhysics.CollisionAPI.Apply(mesh)
                    UsdPhysics.MeshCollisionAPI.Apply(mesh).CreateApproximationAttr("convexHull")
        if name == "tennis_ball":
            shape = UsdGeom.Sphere.Define(stage, group.GetPath().AppendChild("Collision"))
            size = cache.ComputeWorldBound(group.GetPrim()).ComputeAlignedRange().GetSize()
            shape.CreateRadiusAttr(.5 * sum(size) / 3.)
            shape.CreateVisibilityAttr("invisible")
            UsdPhysics.CollisionAPI.Apply(shape.GetPrim())


def gate(stage):
    root = stage.GetRootLayer()
    leaf_path = LIVE + "gate/GEO_fence_gate"
    leaf = stage.GetPrimAtPath(leaf_path)
    leaf_matrix = UsdGeom.XformCache().GetLocalToWorldTransform(leaf)
    hinge = leaf_matrix.ExtractTranslation()
    body(leaf, 7.)
    label(leaf, "gate")
    original = stage.GetPrimAtPath(GATE + "/COL_collision_primitive_CLOSED_1/Shape")
    source_matrix = UsdGeom.XformCache().GetLocalToWorldTransform(original)
    proxy = UsdGeom.Cube.Define(stage, leaf_path + "/Collision")
    proxy.CreateSizeAttr(UsdGeom.Cube(original).GetSizeAttr().Get())
    proxy.AddTransformOp().Set(source_matrix * leaf_matrix.GetInverse())
    proxy.CreateVisibilityAttr("invisible")
    UsdPhysics.CollisionAPI.Apply(proxy.GetPrim())
    UsdShade.MaterialBindingAPI.Apply(proxy.GetPrim()).Bind(
        UsdShade.Material.Get(stage, "/World/Materials/wood"), materialPurpose="physics")
    for name in ("COL_collision_primitive_CLOSED_1", "COL_collision_primitive_OPEN_2"):
        stage.GetPrimAtPath(GATE + "/" + name).SetActive(False)
    lock = stage.GetPrimAtPath(LIVE + "gate/GEO_gate_lock")
    target = leaf.GetPath().AppendChild("Latch")
    spec = next(s for s in lock.GetPrimStack() if s.specifier == Sdf.SpecifierDef)
    Sdf.CopySpec(spec.layer, spec.path, root, target)
    lock_xform = UsdGeom.XformCache().GetLocalToWorldTransform(lock)
    UsdGeom.Xformable(stage.GetPrimAtPath(target)).GetOrderedXformOps()[0].Set(lock_xform * leaf_matrix.GetInverse())
    lock.SetActive(False)
    joint = UsdPhysics.RevoluteJoint.Define(stage, "/World/GateHinge")
    joint.CreateBody1Rel().SetTargets([leaf.GetPath()])
    joint.CreateLocalPos0Attr(Gf.Vec3f(hinge))
    joint.CreateLocalRot0Attr(Gf.Quatf(leaf_matrix.ExtractRotationQuat()))
    joint.CreateAxisAttr("Z")
    joint.CreateLowerLimitAttr(-94.)
    joint.CreateUpperLimitAttr(1.)
    drive = UsdPhysics.DriveAPI.Apply(joint.GetPrim(), "angular")
    drive.CreateTypeAttr("force")
    drive.CreateStiffnessAttr(8.)
    drive.CreateDampingAttr(1.4)
    drive.CreateMaxForceAttr(220.)
    drive.CreateTargetPositionAttr(0.)
    joint.GetPrim().SetDocumentation("Target position 0 degrees closes the gate. -90 degrees opens it.")
    centre = source_matrix.ExtractTranslation()
    centre[2] = .34
    direction = leaf_matrix.TransformDir(Gf.Vec3d(0,-1,0)).GetNormalized()
    probe = UsdGeom.Xform.Define(stage, "/World/GateProbe")
    probe.AddTranslateOp().Set(centre - .9 * direction)
    probe.GetPrim().CreateAttribute("dogwalk:direction", T.Double3).Set(direction)
    # Keep the leaf from colliding with its own hinge post at the pivot.
    UsdPhysics.FilteredPairsAPI.Apply(leaf).CreateFilteredPairsRel().SetTargets([
        GATE + "/LI_fence_pole_01_12/COL_collision_primitive_006_1/Shape"])


def camera_matrix(values):
    matrix = np.eye(4)
    matrix[:3, :] = np.asarray(values).reshape(3, 4)
    # USD and Godot cameras both look along local -Z with +Y up.
    return usd_matrix(Z_UP @ matrix)


def leash_mesh(stage):
    from simulation.leash_surface import leash_mesh as make_mesh
    sample = make_mesh(stage)
    label(stage.GetPrimAtPath("/World/Characters/LeashMesh"), "leash")
    return sample


def motion():
    path = OUT / "DOGWALK-motion.usdc"
    stage = Usd.Stage.CreateNew(str(path))
    UsdGeom.Xform.Define(stage, "/World")
    stage.SetTimeCodesPerSecond(240)
    stage.SetFramesPerSecond(60)
    stage.SetDefaultPrim(stage.GetPrimAtPath("/World"))
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1.)
    parts = json.loads((BUILD/"DOGWALK-characters.json").read_text())["parts"]
    check_character_parts(parts, UPSTREAM)
    models = CharacterModels(stage, parts, author=True, model_group="PaperModel")
    update_leash = leash_mesh(stage)
    camera = UsdGeom.Camera.Define(stage, "/World/SceneCamera")
    camera.CreateHorizontalApertureAttr(36.)
    camera.CreateVerticalApertureAttr(20.25)
    camera.CreateClippingRangeAttr(Gf.Vec2f(.05, 160))
    view = camera.AddTransformOp()
    optics = camera.CreateFocalLengthAttr()
    portraits = {}
    for actor in ("Child","Dog"):
        portrait = UsdGeom.Camera.Define(stage, "/World/Cameras/"+actor+"Face")
        portrait.CreateHorizontalApertureAttr(20.25)
        portrait.CreateVerticalApertureAttr(20.25)
        portrait.CreateFocalLengthAttr(20.25/(2*math.tan(math.radians(20.))))
        portrait.CreateClippingRangeAttr(Gf.Vec2f(.025,160.))
        portraits[actor] = portrait.AddTransformOp()
    actors = {}
    with (BUILD / "native-motion.jsonl").open() as frames:
        for index, line in enumerate(frames):
            frame = json.loads(line)
            for name, item in frame["actors"].items():
                if index:
                    continue
                # Isaac's renderer skips time updates on invisible body roots. Keep
                # the visible model under its physical actor and hide only its shape.
                actor = UsdGeom.Xform.Define(stage, "/World/Characters/" + name)
                actor_path = actor.GetPath().AppendChild("Collision")
                if "height" in item:
                    shape = UsdGeom.Capsule.Define(stage, actor_path)
                    shape.CreateAxisAttr("Z")
                    shape.CreateHeightAttr(max(0., item["height"] - 2*item["radius"]))
                else:
                    shape = UsdGeom.Sphere.Define(stage, actor_path)
                shape.CreateRadiusAttr(item["radius"])
                shape.CreateVisibilityAttr("invisible")
                UsdPhysics.RigidBodyAPI.Apply(actor.GetPrim()).CreateKinematicEnabledAttr(True)
                UsdPhysics.CollisionAPI.Apply(shape.GetPrim())
                actors[name] = (actor.AddTranslateOp(), actor.AddOrientOp())
                label(actor.GetPrim(), name.lower())
            times = [Usd.TimeCode(frame["tick"])]
            if index == 0:
                times.insert(0, Usd.TimeCode.Default())
            for t in times:
                models.update(frame, t, actor_frames=frame["actors"])
                update_leash(frame["leash"], t)
                view.Set(camera_matrix(frame["camera"]["m"]), t)
                optics.Set(20.25 / (2*math.tan(math.radians(frame["camera"]["fov_y"])/2)), t)
                for name, op in portraits.items():
                    op.Set(camera_matrix(frame["face_cameras"][name]),t)
                for name, (translation, orientation) in actors.items():
                    transform = usd_matrix(z_up_transform(frame["actors"][name]["m"]))
                    translation.Set(transform.ExtractTranslation(), t)
                    orientation.Set(Gf.Quatf(transform.ExtractRotationQuat()), t)
    if index != 120 or frame["tick"] != 1920:
        raise RuntimeError("Expected the full eight-second opening movement")
    models.leash.GetPrim().SetActive(False)
    write_pose_animation(stage, list(range(0,1921,16)))
    stage.SetEndTimeCode(frame["tick"])
    stage.GetRootLayer().Save()


def lights(stage, world):
    stage.GetPrimAtPath("/World/Sun").SetActive(False)
    dome = UsdLux.DomeLight.Get(stage, "/World/Sky")
    dome.CreateColorAttr((.64, .79, 1.))
    dome.CreateIntensityAttr(310.)
    for name in ("Sun", "SunSoft", "EnvironmentLights", "EnvironmentLights2"):
        block = world.level.split('[node name="' + name + '" type="DirectionalLight3D"', 1)[1].split('\n[node', 1)[0]
        col = np.fromstring(re.search(r'light_color = Color\(([^)]+)\)', block)[1], sep=",")
        # Godot tone-maps its saturated direct yellow into pale sunlight.
        # Mix towards a warm white for the native RTX colour response.
        if name in ("Sun","SunSoft"):
            col[:3] = .30*col[:3] + .70*np.array([1.,.82,.83])
        energy = float(re.search(r'light_energy = ([\d.]+)', block)[1])
        light = UsdLux.DistantLight.Define(stage, "/World/Lighting/" + name)
        light.AddTransformOp().Set(usd_matrix(Z_UP @ world.placement(name, "WorldEnvironment/LightAreaEnvironment")))
        light.CreateColorAttr(Gf.Vec3f(*col[:3]))
        light.CreateIntensityAttr(energy * 650.)
        light.CreateAngleAttr(2. if name == "Sun" else 7.)


def main():
    import argparse
    from simulation.enrich_world import enrich
    from simulation.world_inventory import inventory
    global OUT
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=OUT)
    parser.add_argument('--archive',type=Path,default=BUILD/'DOGWALK-Simulation.zip')
    parser.add_argument('--captures',type=Path,default=BUILD/'world-physics')
    args=parser.parse_args()
    OUT=args.output.resolve();OUT.mkdir(parents=True,exist_ok=True)
    world = GameWorld()
    exporter=PaperExporter(world, OUT)
    exporter.export()
    asset_properties()
    for name in ("DOGWALK-rover.usda", "DOGWALK-interactive.usdc"):
        shutil.copy2(BUILD / name, OUT / name)
    (OUT / "characters").mkdir(exist_ok=True)
    for texture in (BUILD / "characters").glob("*.png"):
        texture_copy(texture, OUT / "characters" / texture.name, 2048)
    motion()
    stage = Usd.Stage.CreateNew(str(OUT / STAGE))
    root = stage.GetRootLayer()
    root.subLayerPaths = ["./DOGWALK-motion.usdc", "./DOGWALK-interactive.usdc"]
    stage.SetDefaultPrim(stage.GetPrimAtPath("/World"))
    stage.SetTimeCodesPerSecond(240)
    stage.SetFramesPerSecond(60)
    stage.SetStartTimeCode(0)
    stage.SetEndTimeCode(864000)
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1.)
    home = UsdGeom.XformCache(Usd.TimeCode(0)).GetLocalToWorldTransform(stage.GetPrimAtPath("/World/SceneCamera"))
    eye = home.ExtractTranslation()
    root.customLayerData = {"cameraSettings":{"boundCamera":"/World/SceneCamera",
        "Perspective":{"position":eye, "target":eye+home.TransformDir(Gf.Vec3d(0,0,-1))*10}}}
    # Isaac 6.2 discovers this standard path when opening a USD directly.
    # Referencing /World into a different stage uses that stage's solver.
    inherited = UsdPhysics.Scene.Get(stage, "/World/Physics")
    physics = UsdPhysics.Scene.Define(stage, "/PhysicsScene")
    physics.CreateGravityDirectionAttr(inherited.GetGravityDirectionAttr().Get())
    physics.CreateGravityMagnitudeAttr(inherited.GetGravityMagnitudeAttr().Get())
    physics.GetPrim().AddAppliedSchema("PhysxSceneAPI")
    for key, dtype, value in (("timeStepsPerSecond",T.UInt,240),("enableGPUDynamics",T.Bool,False),
                              ("broadphaseType",T.Token,"MBP"),("enableSceneQuerySupport",T.Bool,True)):
        physics.GetPrim().CreateAttribute("physxScene:"+key,dtype,custom=False).Set(value)
    inherited.GetPrim().SetActive(False)
    lights(stage, world)
    movable_items(stage)
    gate(stage)
    for name in ("ice", "snow"):
        label(stage.GetPrimAtPath("/World/Ground/" + name), name)
    for path, semantic in (("/World/Rover","rover"),(LIVE+"snowman","snowman")):
        label(stage.GetPrimAtPath(path), semantic)
    root.Save()
    details=enrich(stage,exporter,args.captures)
    inventory(stage,world,OUT,args.captures,details)
    package(OUT,args.archive.resolve())


def package(directory,target):
    layers, assets, missing = UsdUtils.ComputeAllDependencies(str(directory / STAGE))
    if missing:
        raise RuntimeError(f"Unresolved dependencies: {missing}")
    names = {Path(a.realPath).relative_to(directory) for a in layers}
    names.update(Path(a).relative_to(directory) for a in assets)
    names.update(p.relative_to(directory) for p in (directory/'physics').glob('*') if p.is_file())
    for file, name in ((HERE/"run_scene.py","run_scene.py"),
                       (HERE/"verify_world.py","verify_world.py"),
                       (HERE/"Open DOGWALK Simulation.cmd","Open DOGWALK Simulation.cmd"),
                       (HERE/"README.txt","README.txt"),(UPSTREAM/"LISCENCE.md","upstream-license.md")):
        shutil.copy2(file, directory/name)
        names.add(Path(name))
    target.parent.mkdir(parents=True,exist_ok=True)
    with ZipFile(target.with_suffix(".partial"), "w", ZIP_DEFLATED, compresslevel=3) as archive:
        for name in sorted(names):
            archive.write(directory/name, name.as_posix())
    target.with_suffix(".partial").replace(target)
    print(f"{target}: {len(layers)} USD layers, {len(assets)} textures, {len(names)} files")


if __name__ == "__main__":
    main()
