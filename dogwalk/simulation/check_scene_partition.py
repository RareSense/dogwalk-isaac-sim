"""Which RTX scene-partition values keep a prim visible to every camera, and does changing them stall?

The player's cut-away pass (player_camera_fade.py) moves nearby fade-enabled art out of the cut-away
camera's partition and back as the player walks. Creating or clearing `primvars:omni:scenePartition`
on a prim is a structural USD change (a resync): the renderer rebuilds that prim and its materials,
about 0.8 s per change on the RTX laptop (profile run d, 4 Dec 2026). Changing the value of an
attribute that already exists is not structural. This check finds which authored value means "no
partition" (seen by both cameras) so the attribute can be authored once at load and only toggled.

Run with the Isaac Sim Python (headless):  python simulation/check_scene_partition.py <output.json>
"""
import json
import sys
import time
import traceback
from pathlib import Path

SIZE = 320  # render products below about 300 px make DLSS change the input size


def main(output: Path) -> int:
    sys.argv = sys.argv[:1]  # Kit would take the remaining arguments as its own
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": True, "extra_args": ["--/renderer/scenePartitioning/enabled=true"]})
    try:
        import numpy as np
        import omni.replicator.core as rep
        import omni.usd
        from pxr import Gf, Sdf, UsdGeom, UsdLux

        ctx = omni.usd.get_context()
        ctx.new_stage()
        stage = ctx.get_stage()
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
        UsdLux.DistantLight.Define(stage, "/World/Sun")
        cube = UsdGeom.Cube.Define(stage, "/World/Cube")
        cube.CreateSizeAttr(1.0)
        cameras = {}
        for name in ("dogwalkPhysical", "dogwalkCutaway"):
            camera = UsdGeom.Camera.Define(stage, f"/World/{name}")
            camera.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(0, -5, 0), Gf.Vec3d(0, 0, 0), Gf.Vec3d(0, 0, 1)).GetInverse())
            camera.GetPrim().CreateAttribute("omni:scenePartition", Sdf.ValueTypeNames.Token).Set(name)
            product = rep.create.render_product(str(camera.GetPath()), (SIZE, SIZE))
            depth = rep.AnnotatorRegistry.get_annotator("distance_to_image_plane")
            depth.attach(product)
            cameras[name] = depth

        # Replicator captures annotator data while the timeline plays, as it does in the native player.
        import omni.timeline
        omni.timeline.get_timeline_interface().play()

        def depth_image(annotator):
            data = np.asarray(annotator.get_data()).squeeze()
            return data if data.shape == (SIZE, SIZE) else None

        def sees():
            """Whether each camera sees something at its picture centre, after the change has rendered."""
            for _ in range(4):
                app.update()
            for _ in range(600):  # the first frames of a new stage arrive only after shaders compile
                if all(depth_image(a) is not None for a in cameras.values()):
                    break
                app.update()
            else:
                raise RuntimeError("The depth cameras produced no pictures")
            centre = SIZE // 2
            return {name: bool(np.isfinite(depth_image(a)[centre, centre])) for name, a in cameras.items()}

        def timed(change):
            start = time.perf_counter()
            change()
            app.update()
            return round((time.perf_counter() - start) * 1000, 2)

        prim = cube.GetPrim()
        name = "primvars:omni:scenePartition"
        results = {"no attribute": sees()}
        attr = prim.CreateAttribute(name, Sdf.ValueTypeNames.Token)
        for label, value in (("'dogwalkPhysical'", "dogwalkPhysical"), ("empty token ''", ""),
                             ("'dogwalkCutaway'", "dogwalkCutaway")):
            attr.Set(value)
            results[label] = sees()
        attr.Set("dogwalkPhysical")
        sees()
        attr.Block()
        results["blocked value"] = sees()
        results["update_ms_after"] = {"value change": timed(lambda: attr.Set("dogwalkPhysical")),
                                      "back to empty": timed(lambda: attr.Set(""))}

        # Most fade-enabled art is inside instanced trees, where prims cannot be edited. The value can
        # instead live on the instance root and be inherited by the instanced geometry.
        prim.SetActive(False)
        stage.CreateClassPrim("/_Tree")
        UsdGeom.Cube.Define(stage, "/_Tree/Leaf").CreateSizeAttr(1.0)
        tree = UsdGeom.Xform.Define(stage, "/World/Tree").GetPrim()
        tree.GetReferences().AddInternalReference("/_Tree")
        tree.SetInstanceable(True)
        results["instance, no attribute"] = sees()
        root_attr = tree.CreateAttribute(name, Sdf.ValueTypeNames.Token)
        for label, value in (("instance root 'dogwalkPhysical'", "dogwalkPhysical"), ("instance root ''", "")):
            root_attr.Set(value)
            results[label] = sees()
        results["instance is still instanced"] = tree.IsInstance()

        def toggles(label, attr):
            """Value changes after the attribute exists: does each one take effect without a resync?"""
            for value in ("", "dogwalkPhysical", ""):
                attr.Set(value)
                results[f"{label} -> {value!r}"] = sees()

        # A fade group is usually an Xform above its meshes: the value is inherited by the children.
        tree.SetActive(False)
        group = UsdGeom.Xform.Define(stage, "/World/Group").GetPrim()
        UsdGeom.Cube.Define(stage, "/World/Group/Mesh").CreateSizeAttr(1.0)
        toggles("group parent", group.CreateAttribute(name, Sdf.ValueTypeNames.Token))
        # The same on an instance root, declared as a proper constant primvar.
        group.SetActive(False)
        tree2 = UsdGeom.Xform.Define(stage, "/World/Tree2").GetPrim()
        tree2.GetReferences().AddInternalReference("/_Tree")
        tree2.SetInstanceable(True)
        primvar = UsdGeom.PrimvarsAPI(tree2).CreatePrimvar("omni:scenePartition", Sdf.ValueTypeNames.Token,
                                                         UsdGeom.Tokens.constant)
        toggles("instance root constant primvar", primvar.GetAttr())
        output.write_text(json.dumps(results, indent=2))
        print(json.dumps(results, indent=2), flush=True)
        return 0
    except Exception:
        traceback.print_exc()  # app.close() ends the process before Python would print it
        sys.stdout.flush()
        return 1
    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
