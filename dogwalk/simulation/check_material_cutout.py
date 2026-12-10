"""Can the release's foreground cut-away live in the material instead of a second RTX pass?

The release discards fragments of fade-enabled paper art near the camera in its paper shader. The
native player reproduces that with a second render pass whose scene partition leaves near art out
(player_camera_fade.py), but every partition change stalls RTX about 0.8 s, which M7 does not allow.
A material can cut itself instead: an MDL material whose cutout opacity drops to zero near a point
given as a parameter, updated every frame. This check answers, on a small synthetic stage:

1. Does a distance cutout render as a hole in RTX (camera "view" sees the target through the tree)?
2. Do cut parts still cast shadows? Godot's shadow pass keeps them; RTX may apply cutout to shadow
   rays too (camera "shadow" looks at the ground where the tree's top casts its shadow).
3. What does changing the parameter every frame cost, for 300 separate materials and for one shared
   material on 300 boxes, against frames with no change?
4. Does a shadow-only copy keep the shadow? The same box with RTX's `primvars:hideForCamera` ("Invisible
   to Primary Ray" in Kit's geometry properties): camera rays miss it, shadow rays still hit it, so the
   cut tree should keep its whole shadow. (Run 2 used a plain `visibleInPrimaryRay` attribute, which
   RTX ignores on geometry: the copy stayed visible.)
Run 2 also showed that RTX does not follow a connection from a material's input to a shader node
outside that material, so each fade material needs its own camera input, at about 0.09 ms per changed
material per frame (300 materials: 47 ms against 20 ms with no change).
5. The same with instancing, as the scene places its trees: two instances of one tree asset, the copy
   with primvars:hideForCamera and primvars:fadeShadowCopy on its instance root (inherited by the
   prototype's mesh), which the material reads to skip the cut. One material serves both instances.

Run with the Isaac Sim Python (headless):  python simulation/check_material_cutout.py <output folder>
Writes material-cutout.json and the pictures it measured.
"""
import json
import statistics
import sys
import time
import traceback
from pathlib import Path

SIZE = (640, 360)
MDL = """mdl 1.6;

import ::df::*;
import ::state::*;
import ::math::*;
import ::scene::*;

// Paper art that removes itself within `radius` of `eye` (world units), as the release's paper shader
// discards fade art near the camera.
export material fade_probe(
    color tint = color(0.8, 0.55, 0.3),
    float3 eye = float3(1000.0, 1000.0, 1000.0),
    float radius = 2.0
) = let {
    float3 p = state::transform_point(state::coordinate_internal, state::coordinate_world, state::position());
    float keep = math::length(p - eye) < radius ? 0.0 : 1.0;
} in material(
    surface: material_surface(scattering: df::diffuse_reflection_bsdf(tint: tint)),
    geometry: material_geometry(cutout_opacity: keep)
);

// The same, except on a shadow copy: an instance whose root carries primvars:fadeShadowCopy = 1 never cuts.
export material fade_probe_copyable(
    color tint = color(0.8, 0.55, 0.3),
    float3 eye = float3(1000.0, 1000.0, 1000.0),
    float radius = 2.0
) = let {
    float3 p = state::transform_point(state::coordinate_internal, state::coordinate_world, state::position());
    bool copy = ::scene::data_lookup_int("fadeShadowCopy", 0) != 0;
    float keep = (!copy && math::length(p - eye) < radius) ? 0.0 : 1.0;
} in material(
    surface: material_surface(scattering: df::diffuse_reflection_bsdf(tint: tint)),
    geometry: material_geometry(cutout_opacity: keep)
);
"""
FAR = (1000.0, 1000.0, 1000.0)
TREE_TOP = (0.0, 0.0, 4.0)   # cutting within 2 m of it removes the tree's upper half


def main(out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    module = out / "fade_probe.mdl"
    module.write_text(MDL)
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
        from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdShade

        ctx = omni.usd.get_context()
        ctx.new_stage()
        stage = ctx.get_stage()
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
        UsdGeom.SetStageMetersPerUnit(stage, 1.0)
        sun = UsdLux.DistantLight.Define(stage, "/World/Sun")
        sun.CreateIntensityAttr(3000.0)
        sun.CreateAngleAttr(0.5)
        # Light travels down and towards +x at 45 degrees: the tree's top (4 m) shades the ground near x = 4.
        sun.AddRotateYOp().Set(-45.0)
        UsdLux.DomeLight.Define(stage, "/World/Sky").CreateIntensityAttr(300.0)
        ground = UsdGeom.Mesh.Define(stage, "/World/Ground")
        ground.CreatePointsAttr([(-20, -20, 0), (20, -20, 0), (20, 20, 0), (-20, 20, 0)])
        ground.CreateFaceVertexCountsAttr([4])
        ground.CreateFaceVertexIndicesAttr([0, 1, 2, 3])
        target = UsdGeom.Sphere.Define(stage, "/World/Target")
        target.CreateRadiusAttr(1.0)
        target.AddTranslateOp().Set(Gf.Vec3d(0, 4, 3))
        target.CreateDisplayColorAttr([(0.1, 0.3, 0.9)])

        def fade_material(path):
            material = UsdShade.Material.Define(stage, path)
            shader = UsdShade.Shader.Define(stage, path + "/Shader")
            shader.SetSourceAsset(Sdf.AssetPath(str(module)), "mdl")
            shader.SetSourceAssetSubIdentifier("fade_probe", "mdl")
            shader.CreateInput("eye", Sdf.ValueTypeNames.Float3).Set(Gf.Vec3f(*FAR))
            shader.CreateInput("radius", Sdf.ValueTypeNames.Float).Set(2.0)
            for name in ("surface", "displacement", "volume"):
                material.CreateOutput(f"mdl:{name}", Sdf.ValueTypeNames.Token).ConnectToSource(shader.ConnectableAPI(), "out")
            return material, shader

        tree = UsdGeom.Cube.Define(stage, "/World/Tree")
        tree.CreateSizeAttr(1.0)
        tree.AddTranslateOp().Set(Gf.Vec3d(0, 0, 2))
        tree.AddScaleOp().Set(Gf.Vec3f(0.6, 0.6, 4.0))
        tree_material, tree_shader = fade_material("/World/Looks/TreeFade")
        UsdShade.MaterialBindingAPI.Apply(tree.GetPrim()).Bind(tree_material)

        # 300 boxes with a material each, and 300 boxes sharing one, far from the cameras' views.
        separate, shared_boxes = [], []
        shared_material, shared_shader = fade_material("/World/Looks/Shared")
        for i in range(300):
            for group, x0 in (("Separate", -60.0), ("Shared", 60.0)):
                box = UsdGeom.Cube.Define(stage, f"/World/{group}/Box{i}")
                box.CreateSizeAttr(0.5)
                box.AddTranslateOp().Set(Gf.Vec3d(x0 + (i % 20), 40 + i // 20, 0.25))
                if group == "Separate":
                    material, shader = fade_material(f"/World/Looks/Separate{i}")
                    separate.append(shader)
                else:
                    material = shared_material
                    shared_boxes.append(box)
                UsdShade.MaterialBindingAPI.Apply(box.GetPrim()).Bind(material)

        annotators = {}
        for name, eye, look in (("view", (0, -7, 3), (0, 0, 3)), ("shadow", (4, -6, 7), (4, 0, 0))):
            camera = UsdGeom.Camera.Define(stage, f"/World/Camera_{name}")
            camera.CreateFocalLengthAttr(24.0 if name == "view" else 35.0)
            camera.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(*eye), Gf.Vec3d(*look), Gf.Vec3d(0, 0, 1)).GetInverse())
            product = rep.create.render_product(str(camera.GetPath()), SIZE)
            rgb = rep.AnnotatorRegistry.get_annotator("rgb")
            rgb.attach(product)
            annotators[name] = rgb
        omni.timeline.get_timeline_interface().play()

        def settle(frames=8):
            for _ in range(frames):
                app.update()

        def pictures(tag):
            settle(30)  # generously, in case a parameter change recompiles the material
            result = {}
            for name, rgb in annotators.items():
                data = np.asarray(rgb.get_data())
                if data.shape[:2] != SIZE[::-1]:
                    raise RuntimeError(f"{name} picture not ready: {data.shape}")
                Image.fromarray(data[:, :, :3]).save(out / f"{tag}-{name}.png")
                result[name] = data[:, :, :3].astype(np.float32)
            return result

        # Shaders compile on first use; wait for real pictures.
        for _ in range(900):
            app.update()
            data = np.asarray(annotators["view"].get_data())
            if data.shape[:2] == SIZE[::-1] and data[:, :, :3].any():
                break
        settle(30)
        whole = pictures("whole")
        tree_shader.GetInput("eye").Set(Gf.Vec3f(*TREE_TOP))
        cut = pictures("cut")
        tree_shader.GetInput("eye").Set(Gf.Vec3f(*FAR))
        restored = pictures("restored")

        h, w = SIZE[1], SIZE[0]
        # The tree's upper half fills the view picture's centre column above the middle.
        hole = (slice(h // 5, h // 2), slice(w // 2 - 12, w // 2 + 12))
        view = {k: [round(float(v), 2) for v in pics["view"][hole].mean((0, 1))] for k, pics in
                (("whole", whole), ("cut", cut), ("restored", restored))}
        shadow_change = np.abs(cut["shadow"] - whole["shadow"]).mean(2)
        result = {"view_centre_rgb": view,
                  "hole_opened": bool(np.abs(cut["view"][hole] - whole["view"][hole]).mean() > 20),
                  "restored_matches": bool(np.abs(restored["view"] - whole["view"]).mean() < 2),
                  "shadow_picture_mean_change": round(float(shadow_change.mean()), 3),
                  "shadow_pixels_changed_over_16": round(float((shadow_change > 16).mean()), 5),
                  "shadow_brightness": {"whole": round(float(whole["shadow"].mean()), 2), "cut": round(float(cut["shadow"].mean()), 2)}}

        def timed(label, change, frames=60):
            times = []
            for i in range(frames):
                change(i)
                start = time.perf_counter()
                app.update()
                times.append((time.perf_counter() - start) * 1000)
            return {"label": label, "median_ms": round(statistics.median(times), 2), "max_ms": round(max(times), 2),
                    "p95_ms": round(sorted(times)[int(0.95 * len(times)) - 1], 2)}

        def eye(i):
            return Gf.Vec3f(1000.0 + i, 1000.0, 1000.0)

        def set_separate(i):
            with Sdf.ChangeBlock():
                for shader in separate:
                    shader.GetInput("eye").Set(eye(i))

        settle(30)
        result["timing"] = [timed("no change", lambda i: None),
                            timed("300 materials changed each frame", set_separate),
                            timed("1 shared material changed each frame", lambda i: shared_shader.GetInput("eye").Set(eye(i))),
                            timed("no change again", lambda i: None)]

        def hole_and_shadow(before, after):
            change = np.abs(after["shadow"] - before["shadow"]).mean(2)
            return {"hole_opened": bool(np.abs(after["view"][hole] - before["view"][hole]).mean() > 20),
                    "shadow_mean_change": round(float(change.mean()), 3),
                    "shadow_pixels_changed_over_16": round(float((change > 16).mean()), 5)}

        # 4. A shadow-only copy of the tree: hidden from camera rays, still hit by shadow rays.
        proxy = UsdGeom.Cube.Define(stage, "/World/TreeShadow")
        proxy.CreateSizeAttr(1.0)
        proxy.AddTranslateOp().Set(Gf.Vec3d(0, 0, 2))
        proxy.AddScaleOp().Set(Gf.Vec3f(0.6, 0.6, 4.0))
        UsdGeom.PrimvarsAPI(proxy.GetPrim()).CreatePrimvar("hideForCamera", Sdf.ValueTypeNames.Bool).Set(True)
        proxy_whole = pictures("proxy-whole")
        tree_shader.GetInput("eye").Set(Gf.Vec3f(*TREE_TOP))
        proxy_cut = pictures("proxy-cut")
        tree_shader.GetInput("eye").Set(Gf.Vec3f(*FAR))
        result["shadow_proxy"] = {**hole_and_shadow(proxy_whole, proxy_cut),
                                  "view_change_from_adding_proxy": round(float(np.abs(proxy_whole["view"] - whole["view"]).mean()), 3),
                                  "shadow_change_from_adding_proxy": round(float(np.abs(proxy_whole["shadow"] - whole["shadow"]).mean()), 3)}

        proxy.GetPrim().SetActive(False)

        # 5. Instanced: one tree asset placed twice, the copy marked on its instance root.
        asset_file = out / "tree_asset.usda"
        asset = Usd.Stage.CreateNew(str(asset_file))
        root = UsdGeom.Xform.Define(asset, "/Asset").GetPrim()
        asset.SetDefaultPrim(root)
        trunk = UsdGeom.Cube.Define(asset, "/Asset/Tree")
        trunk.CreateSizeAttr(1.0)
        trunk.AddTranslateOp().Set(Gf.Vec3d(0, 0, 2))
        trunk.AddScaleOp().Set(Gf.Vec3f(0.6, 0.6, 4.0))
        look = UsdShade.Material.Define(asset, "/Asset/Looks/Fade")
        probe = UsdShade.Shader.Define(asset, "/Asset/Looks/Fade/Shader")
        probe.SetSourceAsset(Sdf.AssetPath(str(module)), "mdl")
        probe.SetSourceAssetSubIdentifier("fade_probe_copyable", "mdl")
        probe.CreateInput("eye", Sdf.ValueTypeNames.Float3).Set(Gf.Vec3f(*FAR))
        probe.CreateInput("radius", Sdf.ValueTypeNames.Float).Set(2.0)
        for name in ("surface", "displacement", "volume"):
            look.CreateOutput(f"mdl:{name}", Sdf.ValueTypeNames.Token).ConnectToSource(probe.ConnectableAPI(), "out")
        UsdShade.MaterialBindingAPI.Apply(trunk.GetPrim()).Bind(look)
        asset.Save()
        stage.GetPrimAtPath("/World/Tree").SetActive(False)
        placed = {}
        for name in ("TreeA", "TreeCopy"):
            prim = stage.DefinePrim(f"/World/{name}", "Xform")
            prim.GetReferences().AddReference(str(asset_file))
            prim.SetInstanceable(True)
            placed[name] = prim
        primvars = UsdGeom.PrimvarsAPI(placed["TreeCopy"])
        primvars.CreatePrimvar("hideForCamera", Sdf.ValueTypeNames.Bool).Set(True)
        primvars.CreatePrimvar("fadeShadowCopy", Sdf.ValueTypeNames.Int).Set(1)
        eye_input = Sdf.Layer.FindOrOpen(str(asset_file)).GetAttributeAtPath("/Asset/Looks/Fade/Shader.inputs:eye")

        def cut(on):
            eye_input.default = Gf.Vec3f(*(TREE_TOP if on else FAR))

        instanced_whole = pictures("instanced-whole")
        cut(True)
        instanced_cut = pictures("instanced-cut")
        placed["TreeCopy"].SetActive(False)
        no_copy_cut = pictures("instanced-no-copy-cut")
        placed["TreeCopy"].SetActive(True)
        cut(False)
        control = np.abs(no_copy_cut["shadow"] - instanced_whole["shadow"]).mean(2)
        result["instanced_shadow_copy"] = {
            **hole_and_shadow(instanced_whole, instanced_cut),
            "without_copy_shadow_pixels_changed_over_16": round(float((control > 16).mean()), 5),
            "view_change_from_copy_whole": round(float(np.abs(instanced_whole["view"] - whole["view"]).mean()), 3)}

        (out / "material-cutout.json").write_text(json.dumps(result, indent=2))
        print("MATERIAL_CUTOUT", json.dumps(result), flush=True)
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
