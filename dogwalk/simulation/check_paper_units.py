"""mdl/paper.mdl on a small synthetic stage: does it compile with every release detail, what are its emission
units, and does RTX blend fractional opacity or cut it? (checklist LOOK-02; RTX laptop, headless)

    python simulation/check_paper_units.py <output folder>

Four quads face the camera 6 m away, in front of a far white backdrop lit by a uniform dome (the only light):
- "preview": RTX's own UsdPreviewSurface with emissiveColor 1, a black print and no specular (ior 1);
- "paper": paper.mdl with emission 1, a black print and no specular. Its HdrColor is the emission's unit:
  paper_materials.emission_scale assumes HdrColor equals the emission (like the preview quad's), and divides
  by the grade's exposure (the release's radiance = HdrColor * 2^exposure_stops);
- "details": paper.mdl with every detail on (normal map, roughness map, torn edge, vertex colour, wear, back
  faces, emission, and the cut-paper edges marching an alpha disc with this camera's rows) and textures from
  its own folder; it must render, neither black nor the error colour;
- "half": paper.mdl, black, no specular, opacity 0.5 over the backdrop: blended (every pixel about half the
  backdrop) or cut (some pixels backdrop, some black).
Prints PAPER_UNITS with the numbers and RTX's opacity settings, and writes paper-units.json and the pictures.
"""
import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIZE = (640, 360)
QUADS = {"preview": -3.0, "paper": -1.0, "details": 1.0, "half": 3.0}   # x of each quad's centre
DISTANCE, FOCAL, APERTURE = 6.0, 18.0, 36.0   # the quads' depth, and the camera: it sees +-DISTANCE across
SETTINGS = ("/rtx/rendermode", "/rtx/raytracing/fractionalCutoutOpacity", "/rtx/translucency/enabled")


def write_textures(folder: Path) -> dict:
    """Small textures standing in for the release's: a bumpy normal map, a roughness ramp, a torn edge, and a
    print whose alpha is a soft-edged disc (for the cut-paper edges)."""
    import numpy as np
    from PIL import Image
    folder.mkdir(parents=True, exist_ok=True)
    y, x = np.mgrid[0:64, 0:64] / 63.0
    normal = np.stack([0.5 + 0.3 * np.sin(12 * x), 0.5 + 0.3 * np.cos(12 * y), np.ones_like(x)], -1)
    edge = np.dstack([np.ones((64, 64, 3)), (y > 0.15 + 0.1 * np.sin(20 * x)).astype(float)])
    disc = np.clip((0.4 - np.hypot(x - 0.5, y - 0.5)) * 20, 0, 1)
    print_ = np.dstack([0.6 + 0 * x, 0.3 + 0 * x, 0.2 + 0 * x, disc])
    files = {"normal": (normal, "normal.png"), "roughness": (np.dstack([x] * 3), "roughness.png"),
             "edge": (edge, "edge.png"), "albedo": (print_, "albedo.png")}
    for array, name in files.values():
        Image.fromarray(np.uint8(np.clip(array, 0, 1) * 255 + 0.5)).save(folder / name)
    return {key: folder / name for key, (_, name) in files.items()}


def main(out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    textures = write_textures(out / "textures")
    sys.argv = sys.argv[:1]  # Kit would take the remaining arguments as its own
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": True})
    status = 1
    try:
        import carb
        import numpy as np
        from PIL import Image
        import omni.replicator.core as rep
        import omni.timeline
        import omni.usd
        from pxr import Gf, Sdf, UsdGeom, UsdLux, UsdShade, Vt
        sys.path.insert(0, str(ROOT))
        from simulation.paper_materials import CAMERA_INPUTS, MDL, VERTEX_COLOUR_PRIMVAR, camera_inputs

        ctx = omni.usd.get_context()
        ctx.new_stage()
        stage = ctx.get_stage()
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
        UsdGeom.SetStageMetersPerUnit(stage, 1.0)
        T = Sdf.ValueTypeNames

        def quad(path, centre, size=1.6, y=0.0):
            mesh = UsdGeom.Mesh.Define(stage, path)
            h = size / 2
            mesh.CreatePointsAttr([(centre - h, y, -h + 1.5), (centre + h, y, -h + 1.5), (centre + h, y, h + 1.5),
                                   (centre - h, y, h + 1.5)])
            mesh.CreateFaceVertexCountsAttr([4])
            mesh.CreateFaceVertexIndicesAttr([0, 1, 2, 3])
            primvars = UsdGeom.PrimvarsAPI(mesh)
            for name in ("st", "st1"):
                primvars.CreatePrimvar(name, T.TexCoord2fArray, UsdGeom.Tokens.vertex).Set([(0, 0), (1, 0), (1, 1), (0, 1)])
            return mesh

        def material(path, mdl: bool, inputs: dict):
            look = UsdShade.Material.Define(stage, path)
            shader = UsdShade.Shader.Define(stage, path + "/Surface")
            if mdl:
                shader.SetSourceAsset(Sdf.AssetPath(MDL.as_posix()), "mdl")
                shader.SetSourceAssetSubIdentifier("paper", "mdl")
                for name in ("surface", "displacement", "volume"):
                    look.CreateOutput(f"mdl:{name}", T.Token).ConnectToSource(shader.ConnectableAPI(), "out")
            else:
                shader.CreateIdAttr("UsdPreviewSurface")
                look.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
            for name, (kind, value) in inputs.items():
                shader.CreateInput(name, kind).Set(value)
            return look, shader

        black, white, no_specular = Gf.Vec3f(0.0), Gf.Vec3f(1.0), (T.Float, 1.0)
        looks = {
            "preview": material("/World/Looks/Preview", False, {"diffuseColor": (T.Color3f, black), "ior": no_specular,
                                                                "emissiveColor": (T.Color3f, white)}),
            "paper": material("/World/Looks/Paper", True, {"diffuseColor": (T.Float3, black), "ior": no_specular,
                                                           "emission": (T.Float3, white)}),
            "details": material("/World/Looks/Details", True, {
                "diffuseColor": (T.Float3, Gf.Vec3f(0.6, 0.3, 0.2)), "paper_color": (T.Float3, Gf.Vec3f(0.27, 0.41, 0.67)),
                "paper_back": (T.Bool, True), "release_normal": (T.Bool, True), "normal_strength": (T.Float, 0.66),
                "vertex_color": (T.Bool, True), "wear_strength": (T.Float, 0.5), "wear_end": (T.Float, 0.8),
                "wear_distortion_scale": (T.Float, 17.0), "wear_distortion_strength": (T.Float, 0.3),
                "emission": (T.Float3, Gf.Vec3f(0.05, 0.1, 0.2)), "ior": (T.Float, 1.0),
                "fake_depth": (T.Bool, True), "albedo_texture": (T.Asset, Sdf.AssetPath(textures["albedo"].as_posix())),
                "albedo_tint": (T.Float4, Gf.Vec4f(1.0)), "heightmap_scale": (T.Float, 6.0)}),
            "half": material("/World/Looks/Half", True, {"diffuseColor": (T.Float3, black), "ior": no_specular,
                                                         "opacity": (T.Float, 0.5)}),
        }
        details = looks["details"][1]
        # The release's textures as paper.mdl reads them itself (paper_materials adds no shader nodes, 2026-12-08).
        for name, file, colour_space in (("normal_texture", textures["normal"], "raw"),
                                         ("roughness_texture", textures["roughness"], "raw"),
                                         ("edge_texture", textures["edge"], "sRGB")):
            attribute = details.CreateInput(name, T.Asset).GetAttr()
            attribute.Set(Sdf.AssetPath(file.as_posix()))
            attribute.SetColorSpace(colour_space)
        details.CreateInput("normal_uv2", T.Bool).Set(False)
        details.CreateInput("edge_channel", T.Int).Set(3)                     # alpha, read at the second UV set
        for name, x in QUADS.items():
            mesh = quad(f"/World/{name.title()}", x)
            if name == "details":
                colours = Vt.Vec4fArray([(1, 0, 1, 1), (1, 1, 1, 1), (1, 1, 1, 0.5), (1, 0, 1, 1)])
                attr = mesh.GetPrim().CreateAttribute(VERTEX_COLOUR_PRIMVAR, T.Float4Array)
                attr.Set(colours)
                attr.SetMetadata("interpolation", "vertex")
            UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(looks[name][0])
        # A white backdrop filling the view far behind the quads (their shadows on it are negligible), lit by a
        # uniform dome, the stage's only light.
        backdrop = quad("/World/Backdrop", 0.0, size=80.0, y=30.0)
        UsdShade.MaterialBindingAPI.Apply(backdrop.GetPrim()).Bind(
            material("/World/Looks/Backdrop", False, {"diffuseColor": (T.Color3f, Gf.Vec3f(0.8))})[0])
        UsdLux.DomeLight.Define(stage, "/World/Sky").CreateIntensityAttr(1000.0)
        camera = UsdGeom.Camera.Define(stage, "/World/Camera")
        camera.CreateFocalLengthAttr(FOCAL)
        camera.CreateHorizontalApertureAttr(APERTURE)
        camera.CreateVerticalApertureAttr(APERTURE * SIZE[1] / SIZE[0])
        camera.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(0, -DISTANCE, 1.5), Gf.Vec3d(0, 0, 1.5),
                                                            Gf.Vec3d(0, 0, 1)).GetInverse())
        # The cut-paper edges march away from this camera (its rows as material inputs: no camera texture here).
        for name, value in zip(CAMERA_INPUTS, camera_inputs(camera, SIZE)):
            details.CreateInput(name, T.Float4).Set(value)
        product = rep.create.render_product(str(camera.GetPath()), SIZE)
        annotators = {name: rep.AnnotatorRegistry.get_annotator(name) for name in ("rgb", "HdrColor")}
        for annotator in annotators.values():
            annotator.attach(product)
        omni.timeline.get_timeline_interface().play()
        for _ in range(900):   # shaders compile on first use
            app.update()
            data = np.asarray(annotators["rgb"].get_data())
            if data.shape[:2] == SIZE[::-1] and data[:, :, :3].any():
                break
        for _ in range(60):
            app.update()
        rgb = np.asarray(annotators["rgb"].get_data())[:, :, :3]
        hdr = np.asarray(annotators["HdrColor"].get_data())[:, :, :3].astype(np.float32)
        Image.fromarray(rgb).save(out / "paper-units.png")
        np.save(out / "paper-units-hdr.npy", hdr.astype(np.float16))

        half_width = DISTANCE * (APERTURE / 2) / FOCAL   # metres seen either side of the centre at the quads

        def window(x):
            """A 40 x 40 pixel window in the middle of the quad centred at x."""
            column = int((x / half_width + 1) / 2 * SIZE[0])
            return hdr[SIZE[1] // 2 - 20:SIZE[1] // 2 + 20, column - 20:column + 20]

        backdrop_hdr = hdr[20:60, SIZE[0] // 2 - 20:SIZE[0] // 2 + 20]
        result = {"settings": {key: carb.settings.get_settings().get(key) for key in SETTINGS},
                  "hdr_mean": {name: [round(float(v), 4) for v in window(x).mean((0, 1))] for name, x in QUADS.items()},
                  "backdrop_hdr_mean": [round(float(v), 4) for v in backdrop_hdr.mean((0, 1))]}
        preview, paper = window(QUADS["preview"]).mean(), window(QUADS["paper"]).mean()
        result["paper_over_preview_emission"] = round(float(paper / preview), 4) if preview > 0 else None
        # A black quad at half opacity: blended, every pixel shows about half the backdrop; cut, some pixels
        # show all of it and some none.
        half = window(QUADS["half"]).mean(2)
        mean, spread = float(half.mean()), float(np.percentile(half, 95) - np.percentile(half, 5))
        result["half_opacity"] = {"over_backdrop": round(mean / max(float(backdrop_hdr.mean()), 1e-6), 4),
                                  "p5_to_p95_spread": round(spread, 4),
                                  "reads_as": "blended" if spread < 0.25 * max(mean, 1e-6) else "cut or dithered"}
        details_rgb = window(QUADS["details"]).mean((0, 1))
        # The error material: magenta, or red when an MDL module does not compile (seen 2026-12-08).
        error_colour = details_rgb[0] > 0.5 and details_rgb[1] < 0.15 and (details_rgb[2] > 0.5 or details_rgb[2] < 0.15)
        result["details_renders"] = bool(details_rgb.max() > 0.01 and not error_colour)
        (out / "paper-units.json").write_text(json.dumps(result, indent=2))
        print("PAPER_UNITS", json.dumps(result), flush=True)
        status = 0
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
    finally:
        app.close(exit_code=status)
    return status


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.exit(main(Path(sys.argv[1]).resolve()))
