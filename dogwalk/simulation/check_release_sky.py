"""RTX's dome light against the release's sky (checklist LOOK-02, WORLD-03, WORLD-04; RTX laptop, headless).

    python simulation/check_release_sky.py <output folder> [<release-sky.json>]

1. Mapping. A dome whose texture colours each pixel with the direction release_sky.dome_direction assumes for
   it ((d + 1) / 2) is seen straight along +-X, +-Y and +-Z by a narrow camera at the origin. Each colour decodes
   to the assumed direction of what RTX shows that way; the six fit `axes`, the native directions RTX really
   shows for dome_direction's x, y and z (columns), rounded to the nearest signed permutation.
2. Units. A white dome at intensity 1 seen directly gives HdrColor per unit of dome intensity. With the dome
   off, a white plane without specular facing a distant light of intensity 1 head-on gives HdrColor per unit
   of distant intensity; physically that is 1/pi of the dome's. release_sky.dome_intensity turns both into the
   dome's intensity per unit of the release's radiance, beside the native lights (the release's energies x 650).
3. With <release-sky.json> (release_sky.py --save on the Mac, where the release source is), writes the release's
   sky texture with the measured mapping, release-sky.hdr, for look_study.py --sky release.
Prints RELEASE_SKY with the results and writes release-sky-check.json.
"""
import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIZE = (64, 64)
VIEWS = {"+X": (1, 0, 0), "-X": (-1, 0, 0), "+Y": (0, 1, 0), "-Y": (0, -1, 0), "+Z": (0, 0, 1), "-Z": (0, 0, -1)}


def main(out: Path, sky_values: Path | None = None) -> int:
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    import numpy as np
    from simulation.release_sky import ReleaseSky, dome_direction, dome_intensity, latlong, write_hdr
    width = 512
    u, v = np.meshgrid((np.arange(width) + 0.5) / width, (np.arange(width // 2) + 0.5) / (width // 2))
    coded = write_hdr(out / "axis-coded.hdr", (dome_direction(u, v) + 1.0) / 2.0)
    white = write_hdr(out / "white.hdr", np.ones((width // 2, width, 3), np.float32))
    sys.argv = sys.argv[:1]  # Kit would take the remaining arguments as its own
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": True})
    status = 1
    try:
        import omni.replicator.core as rep
        import omni.timeline
        import omni.usd
        from pxr import Gf, Sdf, UsdGeom, UsdLux, UsdShade

        ctx = omni.usd.get_context()
        ctx.new_stage()
        stage = ctx.get_stage()
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
        UsdGeom.SetStageMetersPerUnit(stage, 1.0)
        dome = UsdLux.DomeLight.Define(stage, "/World/Dome")
        dome.CreateTextureFileAttr(Sdf.AssetPath(coded.as_posix()))
        dome.CreateTextureFormatAttr(UsdLux.Tokens.latlong)
        dome.CreateIntensityAttr(1.0)
        camera = UsdGeom.Camera.Define(stage, "/World/Camera")
        camera.CreateFocalLengthAttr(67.2)          # about 30 degrees across a 36 mm aperture
        camera.CreateHorizontalApertureAttr(36.0)
        camera.CreateVerticalApertureAttr(36.0)
        camera.CreateClippingRangeAttr(Gf.Vec2f(0.01, 1000.0))
        pose = camera.AddTransformOp()
        product = rep.create.render_product(str(camera.GetPath()), SIZE)
        hdr = rep.AnnotatorRegistry.get_annotator("HdrColor")
        hdr.attach(product)
        omni.timeline.get_timeline_interface().play()

        def look(direction, frames=40):
            d = Gf.Vec3d(*direction)
            up = Gf.Vec3d(0, 1, 0) if abs(direction[2]) > 0.5 else Gf.Vec3d(0, 0, 1)
            pose.Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(0, 0, 0), d, up).GetInverse())
            for _ in range(frames):
                app.update()
            data = np.asarray(hdr.get_data())[:, :, :3].astype(np.float32)
            return data[SIZE[1] // 2 - 4:SIZE[1] // 2 + 4, SIZE[0] // 2 - 4:SIZE[0] // 2 + 4].mean((0, 1))

        for _ in range(600):   # the renderer warms up and loads the texture
            app.update()
            data = np.asarray(hdr.get_data())
            if data.shape[:2] == SIZE[::-1] and data[:, :, :3].any():
                break
        seen = {name: look(direction) for name, direction in VIEWS.items()}

        # 2. Units: the white dome seen directly (it also scales the coded colours back to 0..1), then a white
        # plane under a distant light alone.
        dome.GetTextureFileAttr().Set(Sdf.AssetPath(white.as_posix()))
        dome_unit = float(look((1, 0, 0), frames=60).mean())
        assumed = np.array([seen[name] / dome_unit * 2.0 - 1.0 for name in VIEWS]).T   # 3 x 6
        true = np.array([VIEWS[name] for name in VIEWS], float).T                       # 3 x 6
        raw = true @ np.linalg.pinv(assumed)
        axes = np.zeros((3, 3))
        for column in range(3):   # nearest signed permutation
            row = int(np.argmax(np.abs(raw[:, column])))
            axes[row, column] = np.sign(raw[row, column])
        result = {"views_hdr": {k: [round(float(x), 6) for x in v] for k, v in seen.items()},
                  "axes_raw": raw.round(4).tolist(), "axes": axes.astype(int).tolist(),
                  "axes_is_permutation": bool(abs(abs(np.linalg.det(axes)) - 1) < 1e-6
                                              and np.allclose(np.abs(axes).sum(0), 1) and np.allclose(np.abs(axes).sum(1), 1)
                                              and np.allclose(raw, axes, atol=0.2))}
        dome.GetIntensityAttr().Set(0.0)
        plane = UsdGeom.Mesh.Define(stage, "/World/Plane")
        plane.CreatePointsAttr([(-50, -50, -5), (50, -50, -5), (50, 50, -5), (-50, 50, -5)])
        plane.CreateFaceVertexCountsAttr([4])
        plane.CreateFaceVertexIndicesAttr([0, 1, 2, 3])
        look_path = "/World/Looks/White"
        material = UsdShade.Material.Define(stage, look_path)
        shader = UsdShade.Shader.Define(stage, look_path + "/Surface")
        shader.CreateIdAttr("UsdPreviewSurface")
        shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(1.0))
        shader.CreateInput("ior", Sdf.ValueTypeNames.Float).Set(1.0)              # no specular
        material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
        UsdShade.MaterialBindingAPI.Apply(plane.GetPrim()).Bind(material)
        UsdLux.DistantLight.Define(stage, "/World/Sun").CreateIntensityAttr(1.0)  # shines down -Z, onto the plane
        distant_unit = float(look((0, 0, -1), frames=60).mean())
        result.update({"dome_hdr_per_intensity": round(dome_unit, 6), "distant_hdr_per_intensity": round(distant_unit, 6),
                       "distant_over_dome_times_pi": round(distant_unit * np.pi / dome_unit, 4) if dome_unit else None})
        if dome_unit > 0 and distant_unit > 0:
            result["dome_intensity_per_release_radiance"] = round(
                float(dome_intensity(distant_unit=distant_unit * np.pi, dome_unit=dome_unit)), 3)
        if sky_values is not None and result["axes_is_permutation"]:
            sky = ReleaseSky.read(sky_values)
            write_hdr(out / "release-sky.hdr", latlong(sky, 1024, axes))
            result["release_sky"] = "release-sky.hdr"   # written beside this file
        (out / "release-sky-check.json").write_text(json.dumps(result, indent=2))
        print("RELEASE_SKY", json.dumps(result), flush=True)
        status = 0
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
    finally:
        app.close(exit_code=status)
    return status


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    sys.exit(main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve() if len(sys.argv) == 3 else None))
