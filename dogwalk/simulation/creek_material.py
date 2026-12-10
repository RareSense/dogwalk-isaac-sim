"""Translate the released creek surface into a portable overlay for the native stage."""
import argparse
from pathlib import Path
import shutil

import numpy as np
from PIL import Image
from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, Vt


def reflected_sky(textures):
    # Portable fill for Godot's reflected procedural sky. Original ripple normals
    # and roughness modulate its blue colour in the texture's own coordinates.
    with Image.open(textures / "creek_water_surface-normal.png") as image:
        n = np.asarray(image.convert("RGB"), dtype=np.float32) / 127.5 - 1
    with Image.open(textures / "creek_water_surface-roughness.png") as image:
        gloss = 1 - np.asarray(image.getchannel("G"), dtype=np.float32) / 255
    sky_top = np.array([0.4042, 0.502957, 0.86])
    sky_horizon = np.array([0.605372, 0.847798, 1.0])
    slope = np.clip(0.7 * n[..., 0] - 0.7 * n[..., 1], -1, 1)
    glint = np.clip(3 * slope, 0, 1) ** 2 * gloss
    # An art-directed approximation for the game's twilight reflections.
    fill = (0.028 * sky_top**2 + glint[..., None] * 0.65 * sky_horizon**2)
    srgb = np.where(fill < 0.0031308, 12.92 * fill, 1.055 * fill ** (1 / 2.4) - 0.055)
    Image.fromarray(np.uint8(np.clip(srgb, 0, 1) * 255 + 0.5)).save(textures / "water-sky.png")


def build(scene, source):
    scene = scene.resolve()
    base = Usd.Stage.Open(str(scene))
    output = scene.parent / "creek-preview"
    output.mkdir(exist_ok=True)
    textures = output / "textures"
    textures.mkdir(exist_ok=True)
    for kind in ("normal", "roughness"):
        name = "creek_water_surface-" + kind + ".png"
        shutil.copyfile(source / "assets" / "textures" / name, textures / name)
    reflected_sky(textures)

    layer = Sdf.Layer.CreateAnonymous("creek.usda")
    layer.subLayerPaths = [str(scene)]
    stage = Usd.Stage.Open(layer)
    stage.SetDefaultPrim(stage.GetPrimAtPath("/World"))
    stage.SetTimeCodesPerSecond(base.GetTimeCodesPerSecond())
    stage.SetFramesPerSecond(base.GetFramesPerSecond())
    stage.SetStartTimeCode(base.GetStartTimeCode())
    stage.SetEndTimeCode(base.GetEndTimeCode())
    UsdGeom.SetStageUpAxis(stage, UsdGeom.GetStageUpAxis(base))
    UsdGeom.SetStageMetersPerUnit(stage, UsdGeom.GetStageMetersPerUnit(base))
    layer.customLayerData = base.GetRootLayer().customLayerData
    if __package__:
        from .world_physics import author_south_bank_rock
    else:
        from world_physics import author_south_bank_rock
    author_south_bank_rock(stage)

    creek = stage.GetPrimAtPath("/World/Environment/SL_world_creek_0")
    creek.SetInstanceable(False)
    path = str(creek.GetPath()) + "/Looks/creek_water_surface_1"
    surface = UsdShade.Shader.Get(stage, path + "/Surface")
    uv = UsdShade.Shader.Get(stage, path + "/UV")
    albedo = UsdShade.Shader.Get(stage, path + "/Albedo")
    if not all((surface, uv, albedo)):
        raise RuntimeError("The installed creek material does not match the released asset")
    types = Sdf.ValueTypeNames
    # The original script increments Godot V by 0.7/60 every seven 60 Hz ticks.
    # The USD uses flipped V. Animate mesh UVs so RTX sees geometry updates.
    seconds = stage.GetEndTimeCode() / stage.GetTimeCodesPerSecond()
    for direction, index in (("east", 28), ("south", 29), ("west", 30)):
        mesh = stage.GetPrimAtPath(str(creek.GetPath()) + f"/GEO_creek_{direction}_water_{index}/Mesh_0")
        texcoord = UsdGeom.PrimvarsAPI(mesh).GetPrimvar("st")
        initial = texcoord.Get()
        texcoord.Set(initial, 0)
        final = np.array(initial, dtype=np.float32)
        final[:, 1] -= 0.1 * seconds
        texcoord.Set(Vt.Vec2fArray.FromNumpy(final), stage.GetEndTimeCode())
    moving_uv = uv.GetOutput("result")
    albedo.GetInput("st").ConnectToSource(moving_uv)
    albedo.GetInput("scale").Set(Gf.Vec4f(1.0))

    def sample(name, kind):
        tex = UsdShade.Shader.Define(stage, path + "/" + name)
        tex.CreateIdAttr("UsdUVTexture")
        tex.CreateInput("file", types.Asset).Set(Sdf.AssetPath("./textures/creek_water_surface-" + kind + ".png"))
        tex.CreateInput("sourceColorSpace", types.Token).Set("raw")
        for axis in ("S", "T"):
            tex.CreateInput("wrap" + axis, types.Token).Set("repeat")
        tex.CreateInput("st", types.Float2).ConnectToSource(moving_uv)
        return tex

    normal = sample("RippleNormal", "normal")
    normal.CreateInput("scale", types.Float4).Set(Gf.Vec4f(2, 2, 2, 1))
    normal.CreateInput("bias", types.Float4).Set(Gf.Vec4f(-1, -1, -1, 0))
    surface.CreateInput("normal", types.Normal3f).ConnectToSource(normal.CreateOutput("rgb", types.Float3))
    roughness = sample("RippleRoughness", "roughness")
    surface.GetInput("roughness").ConnectToSource(roughness.CreateOutput("g", types.Float))
    reflection = UsdShade.Shader.Define(stage, path + "/ReflectedSky")
    reflection.CreateIdAttr("UsdUVTexture")
    reflection.CreateInput("file", types.Asset).Set(Sdf.AssetPath("./textures/water-sky.png"))
    reflection.CreateInput("sourceColorSpace", types.Token).Set("sRGB")
    # Match the brightness of the reflected sky measured in the released creek.
    reflection.CreateInput("scale", types.Float4).Set(Gf.Vec4f(0.32, 0.25, 0.30, 1.0))
    reflection.CreateInput("bias", types.Float4).Set(Gf.Vec4f(0.021, 0.020, 0.045, 0.0))
    reflection.CreateInput("wrapS", types.Token).Set("repeat")
    reflection.CreateInput("wrapT", types.Token).Set("repeat")
    reflection.CreateInput("st", types.Float2).ConnectToSource(moving_uv)
    surface.CreateInput("emissiveColor", types.Color3f).ConnectToSource(reflection.CreateOutput("rgb", types.Float3))
    # Godot combines metallic reflections with screen-space refraction. In the
    # portable shader use a transmitting dielectric so the painted bed shows through.
    surface.GetInput("metallic").Set(0.0)
    surface.CreateInput("ior", types.Float).Set(1.333)
    surface.GetInput("opacityThreshold").Set(0.0)
    opacity = surface.GetInput("opacity")
    opacity.DisconnectSource()
    opacity.Set(0.4)
    portable = Sdf.Layer.CreateAnonymous("portable.usda")
    portable.TransferContent(layer)
    portable.subLayerPaths = ["../" + scene.name]
    info = portable.customLayerData
    info["creekArtwork"] = "(CC) Blender Foundation | studio.blender.org/dogwalk"
    portable.customLayerData = info
    destination = output / "DOGWALK-Creek.usda"
    if not portable.Export(str(destination)):
        raise OSError("Could not export " + str(destination))
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path)
    parser.add_argument("source", type=Path)
    arguments = parser.parse_args()
    print(build(arguments.scene, arguments.source))
