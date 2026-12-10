"""Switch off one rendered component at a time at the photographed pond passage."""
import argparse
import json
from pathlib import Path
import sys
import traceback
import numpy as np


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root",type=Path);ap.add_argument("output",type=Path)
    args=ap.parse_args();root=args.root.resolve();out=args.output.resolve()
    sys.path.insert(0,str(root));sys.argv=sys.argv[:1]
    pose=json.loads((out/"pond-pose.json").read_text())
    from isaacsim import SimulationApp
    app=SimulationApp({"headless":True,"multi_gpu":False,"sync_loads":True,"create_new_stage":False,
                       "extra_args":["--/app/settings/persistent=false"]})
    success=False
    try:
        import omni.replicator.core as rep,omni.usd,omni.timeline
        from pxr import Usd,UsdGeom
        from PIL import Image
        from simulation.native_gameplay import NativeGameplay
        ctx=omni.usd.get_context();ctx.disable_save_to_recent_files()
        scene=root/"DOGWALK-Simulation"
        assert ctx.open_stage(str(scene/"pond-preview/DOGWALK-World.usda"))
        stage=ctx.get_stage();stage.SetEditTarget(stage.GetSessionLayer())
        player=NativeGameplay(stage,scene,root/"data",pose)
        clock=omni.timeline.get_timeline_interface();clock.play();clock.commit()
        for _ in range(100):app.update()
        clock.pause();clock.commit()
        render=rep.create.render_product("/World/SceneCamera",(960,540))
        rgb=rep.AnnotatorRegistry.get_annotator("rgb");rgb.attach(render)
        depth=rep.AnnotatorRegistry.get_annotator("distance_to_image_plane");depth.attach(render)
        def shot(label):
            for i in range(80):
                rep.orchestrator.step(rt_subframes=4,delta_time=0.,pause_timeline=False)
                if i<15:continue
                picture=np.asarray(rgb.get_data())
                z=np.asarray(depth.get_data()).squeeze()
                if picture.shape[:2]==(540,960) and z.shape==(540,960):break
            else:raise RuntimeError(label)
            Image.fromarray(picture[:,:,:3].copy()).save(out/(label+".png"))
            np.savez_compressed(out/(label+".npz"),depth=z.astype(np.float32))
        shot("complete");shot("repeat")
        variants={"without-streaks":["/World/Gameplay/IceLines"],
                  "without-snow":["/World/Gameplay/SnowTrails","/World/Gameplay/SnowSpray","/World/Gameplay/Footprints"],
                  "without-contacts":["/World/CharacterContacts","/World/Gameplay/LeashContacts","/World/Characters/Child/Collision","/World/Characters/Dog/Collision"],
                  "without-child-art":["/World/Characters/Child/PaperModel"],
                  "without-leash":["/World/Characters/LeashMesh","/World/Accessories/LeashHandle"],
                  "without-local-lights":["/World/Gameplay/Lighting"]}
        for label,paths in variants.items():
            restore=[]
            for path in paths:
                prim=stage.GetPrimAtPath(path)
                if not prim:continue
                targets=[prim] if prim.IsA(UsdGeom.Imageable) else [p for p in Usd.PrimRange(prim) if p.IsA(UsdGeom.Imageable)]
                for target in targets:
                    attr=UsdGeom.Imageable(target).GetVisibilityAttr()
                    restore.append((attr,attr.Get()))
                    attr.Set(UsdGeom.Tokens.invisible)
            shot(label)
            for attr,original in restore:attr.Set(original)
        shot("restored")
        report={"candidate":json.loads((root/"candidate.json").read_text())["build_id"],"tick":pose["tick"],
                "variants":variants,"ice_points":[len(x) for x in pose["marks"]["ice"]],"physically_paused":True,
                "original_camera":pose["camera"],"source_child":pose["actors"]["Child"],"source_dog":pose["actors"]["Dog"]}
        (out/"isolation.json").write_text(json.dumps(report,indent=2)+"\n")
        success=True
    except Exception:
        traceback.print_exc();sys.stderr.flush()
    finally:app.close(exit_code=0 if success else 2)


if __name__=="__main__":main()
