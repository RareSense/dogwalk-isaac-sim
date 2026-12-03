"""Compose the painted pond and the released creek flow over the robotics scene."""
import argparse
import os
from pathlib import Path

from pxr import Sdf, Usd, UsdGeom, UsdShade

if __package__:
    from .creek_flow import author_creek_flow
else:
    from creek_flow import author_creek_flow


def write_layer(scene, output):
    scene = scene.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    source = Usd.Stage.Open(str(scene))
    layer = Sdf.Layer.CreateAnonymous("pond.usda")
    layer.subLayerPaths = [str(scene)]
    stage = Usd.Stage.Open(layer)
    stage.SetDefaultPrim(stage.GetPrimAtPath("/World"))
    stage.SetTimeCodesPerSecond(source.GetTimeCodesPerSecond())
    stage.SetFramesPerSecond(source.GetFramesPerSecond())
    stage.SetStartTimeCode(source.GetStartTimeCode())
    stage.SetEndTimeCode(source.GetEndTimeCode())
    UsdGeom.SetStageUpAxis(stage, UsdGeom.GetStageUpAxis(source))
    UsdGeom.SetStageMetersPerUnit(stage, UsdGeom.GetStageMetersPerUnit(source))
    layer.customLayerData = source.GetRootLayer().customLayerData

    pond = stage.GetPrimAtPath("/World/Environment/SL_world_pond_1")
    pond.SetInstanceable(False)
    surface = UsdShade.Shader.Get(stage, str(pond.GetPath()) + "/Looks/pond_water_surface_1/Surface")
    if not surface or not surface.GetInput("opacity").HasConnectedSource():
        raise ValueError("The source pond lacks its textured transparent surface.")
    # Its texture carries at most twenty percent opacity. The generic 0.3
    # cutout discarded every texel, including the painted scratches.
    surface.GetInput("opacityThreshold").Set(0.)
    author_creek_flow(stage)

    portable = Sdf.Layer.CreateAnonymous("world.usda")
    portable.TransferContent(layer)
    portable.subLayerPaths = [Path(os.path.relpath(scene, output.parent.resolve())).as_posix()]
    if not portable.Export(str(output)):
        raise OSError(output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(write_layer(args.scene, args.output))
