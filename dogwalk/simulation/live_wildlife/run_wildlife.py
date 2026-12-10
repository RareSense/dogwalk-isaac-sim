"""Drive released wildlife logic from an Isaac body and move the USD geometry and PhysX contacts together."""
import argparse
import base64
import ctypes
import json
import os
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from isaacsim import SimulationApp

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("game_root",type=Path,help="RTX project folder containing the released pack, runtime DLL and deployed DOGWALK-Simulation folder")
parser.add_argument("--view",action="store_true",help="Open the live scene with keyboard rover controls")
parser.add_argument("--visitor",choices=("dog","rover"),default="dog",help="Body which supplies proximity to the released bird controller in the live view")
parser.add_argument("--smoke",action="store_true",help="Exercise the view's live timeline driver for two simulation seconds without a window")
args=parser.parse_args()
root=args.game_root.resolve()
native_folder=root/'DOGWALK-Simulation'
creek_scene=native_folder/'creek-preview'/'DOGWALK-Creek.usda'
scene=creek_scene if creek_scene.is_file() else native_folder/'DOGWALK-Simulation.usda'
here=Path(__file__).resolve().parent
sys.argv=sys.argv[:1]
app=SimulationApp({"headless":not args.view,"multi_gpu":False,"create_new_stage":False,"sync_loads":False,
                   "extra_args":["--/app/settings/persistent=false"]})


class OriginalGame:
    def __init__(self):
        self.worker=ThreadPoolExecutor(max_workers=1)
        self.worker.submit(self.start).result()

    def start(self):
        save_dir=here/'wildlife-test-data'
        save_dir.mkdir(exist_ok=True)
        os.environ['DOGWALK_USER_DIR']=str(save_dir)
        dll=root/'runtime'/'dogwalk_runtime.dll'
        self.lib=ctypes.CDLL(str(dll))
        self.lib.dw_create.argtypes=[ctypes.c_int,ctypes.POINTER(ctypes.c_char_p)]
        self.lib.dw_call.argtypes=[ctypes.c_char_p,ctypes.c_char_p]
        self.lib.dw_call.restype=ctypes.c_char_p
        self.lib.dw_close.restype=None
        args=[str(dll),'--headless','--audio-driver','Dummy','--fixed-fps','60','--disable-crash-handler',
              '--main-pack',str(root/'DOGWALK.pck'),'--log-file',str(save_dir/'godot.log'),
              '--script',str(root/'release_boot.gd'),'res://game.tscn','--','--observer',str(here/'wildlife_runtime.gd')]
        argv=[a.replace('\\','/').encode() for a in args]
        code=self.lib.dw_create(len(argv),(ctypes.c_char_p*len(argv))(*argv))
        if code:raise RuntimeError(f'Could not start released behavior runtime ({code})')
        for _ in range(300):
            self.lib.dw_step()
            info=self.call('catalog',{})
            if info:
                self.placements=info
                break
        else:raise RuntimeError('Original wildlife did not initialize')

    def call(self,name,request):
        data=self.lib.dw_call(name.encode(),json.dumps(request).encode())
        return json.loads(data) if data else None

    def step(self,selected,position,frames):
        def advance():
            self.call('set_visitor',list(map(float,position)))
            for _ in range(frames):
                if self.lib.dw_step()!=0:raise RuntimeError('Released runtime exited early')
            return self.call('sample',selected)
        return self.worker.submit(advance).result()

    def reset(self):
        def reload():
            self.call("reset_wildlife",{})
            for _ in range(300):
                if self.lib.dw_step():raise RuntimeError("Original world ended during reload")
                result=self.call("catalog",{})
                if result:
                    self.placements=result
                    return
            raise RuntimeError("Original world did not reload")
        self.worker.submit(reload).result()

    def close(self):
        self.worker.submit(self.lib.dw_close).result()
        self.worker.shutdown()


from native_animal import NativeAnimal


def verify():
    import omni.timeline,omni.usd
    from omni.physx import get_physx_interface,get_physx_scene_query_interface
    from pxr import Gf,Sdf,UsdGeom,UsdPhysics
    ctx=omni.usd.get_context();ctx.disable_save_to_recent_files()
    if not ctx.open_stage(str(scene)):raise RuntimeError('Could not open installed stage')
    stage=ctx.get_stage();stage.SetEditTarget(stage.GetSessionLayer())
    game=OriginalGame()
    try:
        keys=sorted(game.placements)
        models={key:NativeAnimal(stage,key) for key in keys}
        assert len(game.placements)==43
        origin=np.asarray(game.placements['bird_03'],float)
        path='/NativeBehaviorCheck/Visitor'
        probe=UsdGeom.Xform.Define(stage,path)
        move=probe.AddTranslateOp();move.Set(Gf.Vec3d(*(origin+[19,0,0])))
        sphere=UsdGeom.Sphere.Define(stage,path+'/Shape');sphere.CreateRadiusAttr(.10)
        UsdPhysics.CollisionAPI.Apply(sphere.GetPrim())
        UsdPhysics.RigidBodyAPI.Apply(probe.GetPrim()).CreateKinematicEnabledAttr(True)
        phys=get_physx_interface();query=get_physx_scene_query_interface()
        timeline=omni.timeline.get_timeline_interface();timeline.play();timeline.commit()
        def step():
            end=timeline.get_current_time()+.12
            for _ in range(250):
                if timeline.get_current_time()>=end:break
                app.update()
            else:raise TimeoutError('Isaac clock stopped')
        def position(key):
            data=phys.get_rigidbody_transformation(key)
            if not data['ret_val']:raise RuntimeError('Body missing '+key)
            return np.asarray(data['position'])
        def ray(spec,center):
            found=[]
            def collect(hit):
                found.append(str(hit.collision));return True
            query.raycast_all(tuple(center+[0,0,.6]),(0.,0.,-1.),1.2,collect,True)
            return spec.shape in found
        probes=[];clock=0;last={}
        bird='bird_03'
        cases=[('idle',19.,90),('approached',3.,24),('flight_continues',3.,26),('out_of_sight',10.,360),
               ('linger',10.,32*60),('clear_early',20.,29*60),('returns',20.,75)]
        for label,dist,frames in cases:
            move.Set(Gf.Vec3d(*(origin+[dist,0,0])))
            step()
            measured=position(path)
            if np.linalg.norm(measured-(origin+[dist,0,0]))>.05:raise RuntimeError(('Visitor position mismatch',measured,dist,origin))
            poses=game.step(keys,measured,frames);clock+=frames
            if poses is None:raise RuntimeError('No game pose')
            with Sdf.ChangeBlock():
                for key in keys:
                    target=models[key].update(poses[key])
                    if target is not None:last[key]=target
            step()
            live_errors=[float(np.linalg.norm(position('/World/Wildlife/'+key)-last[key])) for key in keys if poses[key]['visible']]
            native=position('/World/Wildlife/'+bird)
            f=position('/World/Wildlife/Carp');f2=position('/World/Wildlife/Carp2')
            expected=last[bird];proxy_error=float(np.linalg.norm(native-expected))
            probes.append({'phase':label,'original_simulation_seconds':clock/60.,'native_visitor_distance_m':round(float(np.linalg.norm(measured-origin)),4),
                  'visible_native_actors':len(live_errors),'max_visible_actor_collider_error_m':round(max(live_errors),5),
                  'original_bird_state':poses[bird]['state'],'original_visible':poses[bird]['visible'],'native_contact_ray_hit':ray(models[bird],expected),
                  'bird_collider_error_m':round(proxy_error,4) if poses[bird]['visible'] else None,
                  'bird_center_m':native.round(3).tolist(),'carp_centers_m':[f.round(3).tolist(),f2.round(3).tolist()],
                  'carp_max_collider_error_m':round(max(float(np.linalg.norm(f-last['Carp'])),float(np.linalg.norm(f2-last['Carp2']))),4)})
        timeline.stop();timeline.commit()
        by={p['phase']:p for p in probes}
        checks={'idle_and_flies':by['idle']['original_bird_state']=='IDLE' and by['approached']['original_bird_state']=='FLYING',
                'hidden_while_visitor_lingers':all(by[k]['original_bird_state']=='WAITING' for k in ['out_of_sight','linger','clear_early']),
                'returns':by['returns']['original_bird_state']=='IDLE',
                'solid_while_visible':all(p['native_contact_ray_hit']==p['original_visible'] for p in probes),
                'fish_keep_swimming':all(np.linalg.norm(np.asarray(by['returns']['carp_centers_m'][i])-by['linger']['carp_centers_m'][i])>1. for i in range(2)),
                'native_bodies_follow_original':len(models)==43 and all(p['max_visible_actor_collider_error_m']<.06 for p in probes)}
        return {'runtime':'Released game controllers running headlessly in Isaac; physical test visitor supplies the dog proximity input.',
                'stage':scene.name,'original_actors_discovered':len(game.placements),'native_actors_linked':keys,'samples':probes,'checks':checks}
    finally:game.close()


def play(smoke=False):
    import math
    import omni.timeline,omni.usd
    from omni.physx import get_physx_interface
    from pxr import Sdf
    sys.path.insert(0,str(native_folder))
    import robots
    from run_scene import Controls
    ctx=omni.usd.get_context()
    ctx.disable_save_to_recent_files()
    if not ctx.open_stage(str(scene)):raise RuntimeError("Could not open native scene")
    stage=ctx.get_stage();stage.SetEditTarget(stage.GetSessionLayer())
    timeline=omni.timeline.get_timeline_interface()
    controls=Controls(stage)
    keyboard=inputs=subscription=None
    game=OriginalGame()
    try:
        models={name:NativeAnimal(stage,name) for name in game.placements}
        names=sorted(models)
        if not smoke:
            import carb.input
            import omni.appwindow
            keyboard=omni.appwindow.get_default_app_window().get_keyboard()
            inputs=carb.input.acquire_input_interface()
            subscription=inputs.subscribe_to_keyboard_events(keyboard,controls.key)
            controls.show_camera()
        visitor_path=robots.on_stage(stage).base if args.visitor=='rover' else '/World/Characters/Dog'
        phys=get_physx_interface();last=0.;steps=updates=0;visibility={}
        timeline.play();timeline.commit()
        while app.is_running():
            app.update()
            if not timeline.is_playing():continue
            now=timeline.get_current_time()
            if now<last-1.e-5 or now-last>1.:
                game.reset();last=now
            # Step Godot at its 60 Hz rate. Publish poses at 15 Hz in the native stage.
            count=math.floor((now-last)*60+1.e-6)
            if count<4:continue
            body=phys.get_rigidbody_transformation(visitor_path)
            if not body['ret_val']:continue
            snapshot=game.step(names,body['position'],count)
            last+=count/60.
            with Sdf.ChangeBlock():
                for actor,data in snapshot.items():models[actor].update(data)
            visibility={name:r['visible'] for name,r in snapshot.items()}
            steps+=count;updates+=1
            if smoke and now>=2.:break
        return {'stage':scene.name,'linked':len(models),'visitor':visitor_path,'source_game_ticks':steps,'published_poses':updates,'visible_at_exit':sum(visibility.values())}
    finally:
        if subscription is not None:inputs.unsubscribe_to_keyboard_events(keyboard,subscription)
        game.close()


code=1
try:
    if args.view or args.smoke:
        result=play(args.smoke)
        print('DOGWALK_WILDLIFE_VIEW '+json.dumps(result),flush=True)
        code=0 if not args.smoke or (result['linked']==43 and result['source_game_ticks']>=115 and result['published_poses']>=20) else 2
    else:
        result=verify()
        print('DOGWALK_LIVE_WILDLIFE '+json.dumps(result),flush=True)
        code=0 if all(result['checks'].values()) else 2
except Exception:traceback.print_exc()
finally:app.close(exit_code=code)
