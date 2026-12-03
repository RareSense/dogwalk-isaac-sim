"""Drive all three creek reaches from the released material's shared V offset."""
import numpy as np
from pxr import Gf, Sdf, UsdGeom, UsdShade


CREEK = "/World/Environment/SL_world_creek_0"
MATERIAL = CREEK + "/Looks/creek_water_surface_1"
FLOW = MATERIAL + "/Flow"
WATER_MESHES = tuple(
    f"{CREEK}/GEO_creek_{reach}_water_{index}/Mesh_0"
    for reach, index in (("east", 28), ("south", 29), ("west", 30))
)
TEXTURES = ("Albedo", "RippleNormal", "RippleRoughness", "ReflectedSky")


def author_creek_flow(stage):
    # The previous layer animated the entire UV array with a linear ramp.
    # A stronger default retains the original painted UVs for every vertex.
    for path in WATER_MESHES:
        st = UsdGeom.PrimvarsAPI(stage.GetPrimAtPath(path)).GetPrimvar("st")
        st.Set(st.Get(0))
    flow = UsdShade.Shader.Define(stage, FLOW)
    flow.CreateIdAttr("UsdTransform2d")
    uv = UsdShade.Shader.Get(stage, MATERIAL + "/UV")
    flow.CreateInput("in", Sdf.ValueTypeNames.Float2).ConnectToSource(uv.GetOutput("result"))
    shifted = flow.CreateOutput("result", Sdf.ValueTypeNames.Float2)
    for name in TEXTURES:
        texture = UsdShade.Shader.Get(stage, MATERIAL + "/" + name)
        texture.GetInput("st").ConnectToSource(shifted)

    offset = flow.CreateInput("translation", Sdf.ValueTypeNames.Float2)
    offset.Set(Gf.Vec2f(0))
    path = offset.GetAttr().GetPath()
    layer = stage.GetEditTarget().GetLayer()
    codes_per_tick = stage.GetTimeCodesPerSecond() / 60
    first = stage.GetStartTimeCode()
    last_tick = int((stage.GetEndTimeCode() - first) / codes_per_tick)
    # The released 60 Hz run first changes at tick 6, then every 7 ticks.
    # USD interpolates linearly. Bracket each change within 0.0001 time code
    # so even motion-blur subframes hold the previous value between changes.
    value = 0.
    with Sdf.ChangeBlock():
        layer.SetTimeSample(path, first, Gf.Vec2f(0))
        for tick in range(6, last_tick + 1, 7):
            code = first + tick * codes_per_tick
            layer.SetTimeSample(path, code - 0.0001, Gf.Vec2f(0., -value))
            value = float(np.float32(value + 0.7 / 60))
            layer.SetTimeSample(path, code, Gf.Vec2f(0., -value))
