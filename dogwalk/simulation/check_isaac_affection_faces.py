"""Photograph the installed paper models at the optical poses recorded in the game."""
import argparse
import json
import math
from pathlib import Path
import sys
import traceback

import numpy as np


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('build',type=Path);ap.add_argument('fixtures',type=Path)
    args=ap.parse_args();root=args.build.resolve();folder=args.fixtures.resolve()
    info_files=sorted(folder.glob('*/*-views.json'))
    if not info_files:raise ValueError('No recorded game viewpoints')
    sys.path.insert(0,str(root));sys.argv=sys.argv[:1]
    from isaacsim import SimulationApp
    app=SimulationApp({'headless':True,'multi_gpu':False,'sync_loads':True,'create_new_stage':False,
                       'extra_args':['--/app/settings/persistent=false']})
    ok=False
    try:
        import omni.replicator.core as rep,omni.usd,omni.timeline
        from PIL import Image
        from pxr import Gf,UsdGeom
        from isaac_objects import Z_UP,usd_matrix
        from simulation.native_gameplay import NativeGameplay
        ctx=omni.usd.get_context();ctx.disable_save_to_recent_files()
        scene=root/'DOGWALK-Simulation';assert ctx.open_stage(str(scene/'pond-preview/DOGWALK-World.usda'))
        stage=ctx.get_stage();stage.SetEditTarget(stage.GetSessionLayer())
        cam=UsdGeom.Camera.Define(stage,'/World/Cameras/CharacterAudit');cam_xf=cam.AddTransformOp()
        product=rep.create.render_product(str(cam.GetPath()),(512,384))
        rgb=rep.AnnotatorRegistry.get_annotator('rgb');rgb.attach(product)
        ids=rep.AnnotatorRegistry.get_annotator('instance_id_segmentation_fast');ids.attach(product)
        clock=omni.timeline.get_timeline_interface()
        world=None;entries=[]
        for source in info_files:
            name=source.name.removesuffix('-views.json');setting=json.loads(source.read_text())
            frame=json.loads((source.parent/(name+'-pose.json')).read_text());assert int(frame['tick'])==setting['tick']
            if world is None:
                world=NativeGameplay(stage,scene,root/'data',frame)
                clock.play();clock.commit()
                for _ in range(90):app.update()
                clock.pause();clock.commit()
            else: world.update(frame)
            for angle,data in setting['cameras'].items():
                transform=np.eye(4);transform[:3]=Z_UP@np.asarray(data['m']).reshape(3,4)
                cam_xf.Set(usd_matrix(transform));cam.CreateVerticalApertureAttr(24.);cam.CreateHorizontalApertureAttr(32.)
                cam.CreateFocalLengthAttr(24./(2.*math.tan(math.radians(data['fov_y'])/2)))
                cam.CreateClippingRangeAttr(Gf.Vec2f(data['near'],data['far']))
                for _ in range(18):rep.orchestrator.step(rt_subframes=4,delta_time=0.,pause_timeline=False)
                raw=np.asarray(rgb.get_data());assert raw.shape[:2]==(384,512)
                dest=source.parent/(name+'-'+angle+'-native.png');Image.fromarray(raw[:,:,:3].copy()).save(dest)
                seg=ids.get_data();values,counts=np.unique(np.asarray(seg['data']).squeeze(),return_counts=True)
                labels={int(k):str(v) for k,v in seg['info']['idToLabels'].items()}
                parts={labels[int(k)]:int(n) for k,n in zip(values,counts) if '/PaperModel/' in labels.get(int(k),'')}
                entries.append({'case':source.parent.name,'animation':name,'angle':angle,'tick':setting['tick'],
                                'file':dest.relative_to(folder).as_posix(),'visible_paper_surfaces_and_pixels':parts})
        report={'candidate':json.loads((root/'candidate.json').read_text())['build_id'],'views':entries,
                'method':'Same original skeleton, mesh state, camera transform, field of view, clip range and native sensor resolution as the released photographs. Pixel counts are renderer instance IDs on visible paper model surfaces. Background objects can occlude an actor in an individual view.'}
        (folder/'hardware.json').write_text(json.dumps(report,indent=2)+'\n');ok=True
    except Exception:
        traceback.print_exc();sys.stderr.flush()
    finally:app.close(exit_code=0 if ok else 2)


if __name__=='__main__':main()
