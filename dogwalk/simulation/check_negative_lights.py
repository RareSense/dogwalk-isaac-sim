"""Does mdl/paper.mdl's negative-light darkening (release_darkening.mdl) render what release_darkening.py computes?
(checklist LOOK-02; RTX laptop, headless)

    python simulation/check_negative_lights.py <output folder> --point X Y Z --expect R G B

Two white paper quads (no specular) face up at stage point X Y Z, the "on" one there and the "off" one 3 m along
+x, under a uniform dome, the stage's only light. Only "on" has `negative_lights`. Each is filmed straight down
by its own camera, so the centre of each picture is the quad's centre. Equal light falls on both, so the ratio of
their centres' HdrColor is the material's factor at the point; it must equal R G B, which release_darkening.factor
gives on the Mac for the same point facing up (the release source is not on the laptop), within TOLERANCE.
Prints NEGATIVE_LIGHTS and writes negative-lights.json and the two pictures.
"""
import argparse
import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIZE = (256, 256)
TOLERANCE = 0.02            # the sky's ambient is a fit in the material (RMS 0.022 against about 1.5)
WINDOW = 8                  # pixels either side of the centre averaged
HEIGHT_M, QUAD_M, OFFSET_M = 2.0, 1.0, 3.0


def main(out: Path, point, expect) -> int:
    out.mkdir(parents=True, exist_ok=True)
    sys.argv = sys.argv[:1]  # Kit would take the remaining arguments as its own
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": True})
    status = 1
    try:
        import numpy as np
        from PIL import Image
        import omni.replicator.core as rep
        import omni.timeline
        import omni.usd
        from pxr import Gf, Sdf, UsdGeom, UsdLux, UsdShade
        sys.path.insert(0, str(ROOT))
        from simulation.paper_materials import MDL

        ctx = omni.usd.get_context()
        ctx.new_stage()
        stage = ctx.get_stage()
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
        UsdGeom.SetStageMetersPerUnit(stage, 1.0)
        T = Sdf.ValueTypeNames
        UsdLux.DomeLight.Define(stage, "/World/Sky").CreateIntensityAttr(1000.0)
        captures = {}
        for name, dx, on in (("on", 0.0, True), ("off", OFFSET_M, False)):
            x, y, z = point[0] + dx, point[1], point[2]
            h = QUAD_M / 2
            mesh = UsdGeom.Mesh.Define(stage, f"/World/{name.title()}")
            mesh.CreatePointsAttr([(x - h, y - h, z), (x + h, y - h, z), (x + h, y + h, z), (x - h, y + h, z)])
            mesh.CreateFaceVertexCountsAttr([4])
            mesh.CreateFaceVertexIndicesAttr([0, 1, 2, 3])
            look = UsdShade.Material.Define(stage, f"/World/Looks/{name.title()}")
            shader = UsdShade.Shader.Define(stage, f"/World/Looks/{name.title()}/Surface")
            shader.SetSourceAsset(Sdf.AssetPath(MDL.as_posix()), "mdl")
            shader.SetSourceAssetSubIdentifier("paper", "mdl")
            for output in ("surface", "displacement", "volume"):
                look.CreateOutput(f"mdl:{output}", T.Token).ConnectToSource(shader.ConnectableAPI(), "out")
            shader.CreateInput("diffuseColor", T.Float3).Set(Gf.Vec3f(0.8))
            shader.CreateInput("ior", T.Float).Set(1.0)                            # no specular
            shader.CreateInput("negative_lights", T.Bool).Set(on)
            UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(look)
            camera = UsdGeom.Camera.Define(stage, f"/World/Camera{name.title()}")
            camera.CreateFocalLengthAttr(24.0)
            camera.CreateHorizontalApertureAttr(20.0)
            camera.CreateVerticalApertureAttr(20.0)
            camera.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(x, y, z + HEIGHT_M), Gf.Vec3d(x, y, z),
                                                                Gf.Vec3d(0, 1, 0)).GetInverse())
            product = rep.create.render_product(str(camera.GetPath()), SIZE)
            annotators = {kind: rep.AnnotatorRegistry.get_annotator(kind) for kind in ("rgb", "HdrColor")}
            for annotator in annotators.values():
                annotator.attach(product)
            captures[name] = annotators
        omni.timeline.get_timeline_interface().play()
        for _ in range(900):   # shaders compile on first use
            app.update()
            if all(np.asarray(a["rgb"].get_data()).shape[:2] == SIZE[::-1] and np.asarray(a["rgb"].get_data())[:, :, :3].any()
                   for a in captures.values()):
                break
        for _ in range(60):
            app.update()
        centre = {}
        for name, annotators in captures.items():
            hdr = np.asarray(annotators["HdrColor"].get_data())[:, :, :3].astype(np.float32)
            Image.fromarray(np.asarray(annotators["rgb"].get_data())[:, :, :3]).save(out / f"{name}.png")
            cy, cx = SIZE[1] // 2, SIZE[0] // 2
            centre[name] = hdr[cy - WINDOW:cy + WINDOW, cx - WINDOW:cx + WINDOW].mean((0, 1))
        ratio = centre["on"] / np.maximum(centre["off"], 1e-9)
        result = {"point": list(point), "hdr_on": centre["on"].round(5).tolist(), "hdr_off": centre["off"].round(5).tolist(),
                  "factor_rendered": ratio.round(4).tolist(), "factor_expected": list(expect),
                  "largest_difference": round(float(np.abs(ratio - np.asarray(expect)).max()), 4),
                  # White paper under a white dome renders grey; the error material is red or magenta.
                  "compiles": bool(centre["off"].min() > 0.0 and centre["off"].max() / centre["off"].min() < 1.1)}
        result["pass"] = result["compiles"] and result["largest_difference"] <= TOLERANCE
        (out / "negative-lights.json").write_text(json.dumps(result, indent=2))
        print("NEGATIVE_LIGHTS", json.dumps(result), flush=True)
        status = 0 if result["pass"] else 2
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
    finally:
        app.close(exit_code=status)
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--point", type=float, nargs=3, required=True)
    parser.add_argument("--expect", type=float, nargs=3, required=True)
    args = parser.parse_args()
    sys.exit(main(args.out.resolve(), args.point, args.expect))
