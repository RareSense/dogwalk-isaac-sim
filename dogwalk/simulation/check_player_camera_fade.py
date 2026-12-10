"""Compare the playable cutaway and physical sensor against nine released cameras on the RTX."""
import argparse
import gzip
import json
import math
from pathlib import Path
import sys
import traceback

import numpy as np
from PIL import Image


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build',type=Path)
    parser.add_argument('stock',type=Path)
    parser.add_argument('trace',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    root,stock,out=(p.resolve() for p in (args.build,args.stock,args.output))
    out.mkdir(exist_ok=True,parents=True)
    with gzip.open(args.trace,'rt',encoding='utf-8') as stream:
        pose=json.loads(next(stream))
    sys.path.insert(0,str(root));sys.argv=sys.argv[:1]
    from isaacsim import SimulationApp
    app=SimulationApp({'headless':True,'multi_gpu':False,'create_new_stage':False,'sync_loads':True,
                       'extra_args':['--/app/settings/persistent=false','--/renderer/scenePartitioning/enabled=true']})
    ok=False
    try:
        import omni.usd, omni.timeline, omni.replicator.core as rep
        from pxr import Gf
        from isaac_objects import Z_UP,usd_matrix
        from simulation.native_gameplay import NativeGameplay
        from simulation.player_camera_fade import FadeArt, PlayerCameraFade
        ctx=omni.usd.get_context();ctx.disable_save_to_recent_files()
        scene=root/'DOGWALK-Simulation'
        assert ctx.open_stage(str(scene/'pond-preview/DOGWALK-World.usda'))
        stage=ctx.get_stage();stage.SetEditTarget(stage.GetSessionLayer())
        # Before the first render: building it later makes RTX rebuild the expanded art in one long GPU job.
        fade_art=FadeArt(stage,root/'data/camera-fade.json')
        world=NativeGameplay(stage,scene,root/'data',pose)
        timeline=omni.timeline.get_timeline_interface();timeline.play();timeline.commit()
        for _ in range(75):app.update()
        timeline.pause();timeline.commit()
        cam=world.camera
        product=rep.create.render_product(str(cam.GetPath()),(640,360))
        rgb=rep.AnnotatorRegistry.get_annotator('rgb');dep=rep.AnnotatorRegistry.get_annotator('distance_to_image_plane')
        rgb.attach(product);dep.attach(product)
        def step(n):
            for _ in range(n):rep.orchestrator.step(rt_subframes=4,delta_time=0.,pause_timeline=False)
        def photo():
            return np.asarray(rgb.get_data()).copy(),np.asarray(dep.get_data()).squeeze().copy()
        refs=json.loads((stock/'original.json').read_text())['views']
        assert len(refs)==18
        baseline={}
        result=[]
        for cutaway in (False,True):
            fade=PlayerCameraFade(stage,cam,fade_art) if cutaway else None
            # Visit sites in reverse order on the second pass to test clearing old exclusions.
            for source in (refs[::-1] if cutaway else refs):
                name=source['file']
                pose['creek_v']=source['creek_v'];world.update(pose)
                m=np.eye(4);m[:3]=Z_UP@np.array(source['m']).reshape(3,4)
                world.camera_transform.Set(usd_matrix(m))
                cam.GetHorizontalApertureAttr().Set(36.);cam.GetVerticalApertureAttr().Set(20.25)
                cam.GetFocalLengthAttr().Set(20.25/(2*math.tan(math.radians(source['fov_y'])/2)))
                cam.GetClippingRangeAttr().Set(Gf.Vec2f(.05,160.))
                if fade:fade.prepare((640,360))
                step(8)
                raw,depth=photo()
                if not fade:
                    baseline[name]=(raw[:,:,:3],depth);continue
                rendered,pdepth=fade.compose(raw,depth)
                base,base_depth=baseline[name]
                ref=np.asarray(Image.open(stock/name).convert('RGB'))
                physical=raw[:,:,:3];player=rendered[:,:,:3]
                def err(a,b):return round(float(np.abs(a.astype(float)-b).mean()),3)
                valid=np.isfinite(depth)&np.isfinite(base_depth)
                moved=np.abs(depth[valid]-base_depth[valid])>.04
                use=(player!=physical).any(axis=2)
                row={'file':name,'original_to_prior':err(ref,base),'original_to_player':err(ref,player),
                     'original_to_physical':err(ref,physical),'physical_render_repeat':err(base,physical),
                     'physical_depth_fraction_changed_4cm':round(float(moved.mean()),5),
                     'physical_depth_finite_mismatch':round(float((np.isfinite(depth)!=np.isfinite(base_depth)).mean()),5),
                     'fraction_of_pixels_corrected':round(float(use.mean()),5),'tagged_groups_near_camera':len(fade.hidden),
                     'centre_depth_physical':float(depth[180,320]),'centre_depth_player':float(pdepth[180,320])}
                result.append(row)
                for label,pic in [('original',ref),('physical',physical),('player',player)]:
                    Image.fromarray(pic).save(out/(label+'-'+name))
                print(name,row['original_to_prior'],row['original_to_player'],row['fraction_of_pixels_corrected'],flush=True)
        fade.close()
        (out/'views.json').write_text(json.dumps(result,indent=2))
        ok=True
    except Exception:
        traceback.print_exc();sys.stderr.flush()
    finally:app.close(exit_code=0 if ok else 2)


if __name__=='__main__':main()
