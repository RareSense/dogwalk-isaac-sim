"""Identify the same gameplay objects in simultaneous RTX sensors during ordinary control."""
import argparse
import json
from pathlib import Path
import sys
import traceback


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    root,out=args.build.resolve(),args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sys.path[:0]=[str(root),str(root/'host')]
    sys.argv=sys.argv[:1]
    import numpy as np
    from engine import Game
    from isaacsim import SimulationApp
    app=SimulationApp({'headless':True,'multi_gpu':False,'create_new_stage':False,
                       'extra_args':['--/app/settings/persistent=false','--/renderer/scenePartitioning/enabled=true']})
    game=None
    code=2
    try:
        import omni.replicator.core as rep
        import omni.timeline
        import omni.usd
        from pxr import Gf,UsdGeom,UsdPhysics
        from PIL import Image
        from isaac_objects import Z_UP
        from simulation.native_gameplay import NativeGameplay
        from simulation.player_camera_fade import FadeArt, PlayerCameraFade
        ctx=omni.usd.get_context()
        ctx.disable_save_to_recent_files()
        scene=root/'DOGWALK-Simulation'
        assert ctx.open_stage(str(scene/'pond-preview/DOGWALK-World.usda'))
        stage=ctx.get_stage()
        stage.SetEditTarget(stage.GetSessionLayer())
        # Before the first render: building it later makes RTX rebuild the expanded art in one long GPU job.
        fade_art=FadeArt(stage,root/'data/camera-fade.json')
        witness=UsdGeom.Camera.Define(stage,'/World/Cameras/IndependentObjectView')
        witness.CreateHorizontalApertureAttr(36.)
        witness.CreateVerticalApertureAttr(20.25)
        witness.CreateFocalLengthAttr(30.)
        witness_xf=witness.AddTransformOp()
        size=(640,360)
        sensors=[]
        for path in ('/World/SceneCamera',str(witness.GetPath())):
            product=rep.create.render_product(path,size)
            channels = {}
            for name in ('instance_id_segmentation_fast','distance_to_image_plane','rgb'):
                channels[name]=rep.AnnotatorRegistry.get_annotator(name)
                channels[name].attach(product)
            sensors.append((product,channels))
        timeline=omni.timeline.get_timeline_interface()
        game=Game(root,out,check='alternate',resolution=size,native=True)
        game.started.result()
        world=None
        fade=None
        records=[]
        wins=set()
        attempts={}
        last={}
        ticks=0
        keys=('Dog','Child','gate-closed','gate-open','carried-shovel','bird-visible','bird-hidden')
        def read_sensor(channels, prefixes):
            seg=channels['instance_id_segmentation_fast'].get_data()
            ids=np.asarray(seg['data']).squeeze()
            depth=np.asarray(channels['distance_to_image_plane'].get_data()).squeeze()
            assert depth.shape==ids.shape==size[::-1]
            index={int(k):str(v) for k,v in seg['info']['idToLabels'].items()}
            accepted=[k for k,path in index.items() if any(prefix in path for prefix in prefixes)]
            mask=np.isin(ids,accepted)
            valid=mask & np.isfinite(depth) & (depth>0)
            return {'pixels':int(mask.sum()),'valid_depth_pixels':int(valid.sum()),
                    'median_depth_m':float(np.median(depth[valid])) if valid.any() else None,
                    'observed_paths':[path for k,path in index.items() if k in accepted and np.any(ids==k)]}
        while ticks<32000 and set(keys)!=wins:
            stride=24
            packet=game.advance(ticks,stride,[],None,False,False).result()
            if 'exit' in packet:break
            ticks+=stride
            f=packet['command']
            if not f:continue
            if world is None:
                world=NativeGameplay(stage,scene,root/'data',f)
                fade=PlayerCameraFade(stage,world.camera,fade_art)
                timeline.play()
                timeline.commit()
                for _ in range(60):app.update()
            else:world.update(f)
            dog=np.array(world.actor_roots['Dog'].GetAttribute('xformOp:translate').Get())
            if f['world']['phase'] not in ('GAMEPLAY','INTRO'):continue
            options=[]
            for label in ('Dog','Child'):
                pos=np.asarray(world.actor_roots[label].GetAttribute('xformOp:translate').Get())
                true_pos=Z_UP@np.asarray(f['actors'][label]['m']).reshape(3,4)[:,3]
                assert np.linalg.norm(pos-true_pos)<.002
                options.append((label,pos+[0,0,.3],['/Characters/'+label+'/PaperModel/'],True,None))
            gate=world.props.parts['gate/GEO_fence_gate']
            gate_pos=np.asarray(gate.world_center)
            if np.linalg.norm(dog-gate_pos)<7:
                enabled=world.props.gate_colliders['CLOSED'].Get()
                assert bool(enabled)==bool(f['world']['gate'][0])
                options.append(('gate-closed' if enabled else 'gate-open',gate_pos,['/LiveObjects/gate/'],True,{'closed_shape':bool(enabled),'open_shape':bool(world.props.gate_colliders['OPEN'].Get())}))
            blade=world.props.parts['shovel/GEO_shovel_blade']
            if f['world']['items']['shovel']==1 and np.linalg.norm(np.array(blade.world_center)-dog)<6 and blade.root.ComputeVisibility()!='invisible':
                options.append(('carried-shovel',np.asarray(blade.world_center),['/LiveObjects/shovel/'],True,{'item_state':1}))
            for animal in sorted(k for k in f['wildlife'] if k.startswith('bird')):
                obj=world.wildlife[animal]
                visible=f['wildlife'][animal]['visible']
                assert visible==bool(obj.collision.Get()) and visible==(obj.visibility.Get()!='invisible')
                pos=np.array(obj.translate.Get())
                if visible:last[animal]=pos
                if not visible and animal not in last:continue
                if not visible:pos=last[animal]
                if np.linalg.norm(pos-dog)<9:
                    options.append(('bird-visible' if visible else 'bird-hidden',pos,[str(obj.root.GetPath())+'/'],visible,{'actor':animal,'state':f['wildlife'][animal]['state'],'collider_enabled':bool(obj.collision.Get())}))
            for label,pos,prefixes,visible,detail in options:
                if label in wins or ticks-attempts.get(label,-1000)<120:continue
                if len([r for r in records if r['label']==label])>=18:continue
                attempts[label]=ticks
                eye=pos+np.array([1.5,-2.4,1.2])
                witness_xf.Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(*eye),Gf.Vec3d(*pos),Gf.Vec3d.ZAxis()).GetInverse())
                fade.prepare(size)
                for _ in range(6):rep.orchestrator.step(rt_subframes=2,delta_time=0.,pause_timeline=False)
                readings=[read_sensor(channel,prefixes) for _,channel in sensors]
                if visible:
                    good=all(r['pixels']>=3 and r['valid_depth_pixels']>=3 for r in readings)
                else:
                    # For a hidden bird the independent camera deliberately looks at its last
                    # known location, and the actual released visibility and collision are false.
                    good=all(r['pixels']==0 for r in readings)
                record={'label':label,'tick':f['tick'],'anchor_m':pos.tolist(),'source_visible':bool(visible),'detail':detail,
                        'player_physical_sensor':readings[0],'independent_sensor':readings[1],'observed_in_expected_state':bool(good)}
                records.append(record)
                if good:
                    wins.add(label)
                    for i,(_,channels) in enumerate(sensors):
                        rgb=np.asarray(channels['rgb'].get_data())
                        Image.fromarray(rgb[:,:,:3].copy()).save(out/(label+('-player' if i==0 else '-independent')+'.png'))
                    print('OBJECT',label,f['tick'],[r['pixels'] for r in readings],flush=True)
            if ticks % 1200 == 0:print('TICK',ticks,sorted(wins),flush=True)
        rover=stage.GetPrimAtPath('/World/Rover')
        bodies=[p for p in stage.Traverse() if p.GetPath().HasPrefix(rover.GetPath()) and p.HasAPI(UsdPhysics.RigidBodyAPI)]
        report={'candidate':json.loads((root/'candidate.json').read_text())['build_id'],'required':list(keys),
                'verified':sorted(wins),'rover_parked':bool(bodies) and all(not UsdPhysics.RigidBodyAPI(p).GetRigidBodyEnabledAttr().Get() for p in bodies),
                'method':'Live ordinary controller inputs in the embedded release while the native world was rebuilt on each sample. Both RTX cameras captured the same frozen instant. The player physical camera supplies depth and instance IDs before its display-only foliage fade. The independent camera is aimed at the measured object. Hidden birds keep their last visible anchor. The rover stays parked.',
                'records':records}
        (out/'sensors.json').write_text(json.dumps(report,indent=2)+'\n')
        code=0
    except Exception:
        traceback.print_exc()
    finally:
        if game:game.close()
        app.close(exit_code=code)


if __name__=='__main__':main()
