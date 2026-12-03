"""Check all source threshold events against native anatomy, visibility and contact switches."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

def inspect(root,scene,source,out,hardware):
    from pxr import Gf,Sdf,Usd,UsdGeom,UsdPhysics
    from simulation.live_wildlife.native_animal import NativeAnimal
    from isaac_objects import Z_UP
    app=timeline=query=None
    if hardware:
        import omni.usd
        import omni.timeline
        from omni.physx import get_physx_scene_query_interface
        app=hardware
        ctx=omni.usd.get_context()
        assert ctx.open_stage(str(scene));stage=ctx.get_stage()
        timeline=omni.timeline.get_timeline_interface();query=get_physx_scene_query_interface()
    else:
        stage=Usd.Stage.Open(str(scene))
    stage.SetEditTarget(stage.GetSessionLayer())
    loaded=json.loads((source/"wildlife.json").read_text())
    assert loaded["success"] and loaded["birds"]==41 and len(loaded["events"])==246
    samples=[json.loads(line) for line in (source/"wildlife-samples.jsonl").open()]
    keys=sorted({r["actor"] for r in samples})
    animals={k:NativeAnimal(stage,k) for k in keys}
    birds=[k for k in keys if k not in loaded["fish"]]
    assert len(birds)==41 and len(keys)==43
    delay={}
    for k in birds:
        ev={r["event"]:r for r in loaded["events"] if r["actor"]==k}
        assert len(ev)==6 and ev["outside flight"]["state"]=="IDLE" and ev["inside flight"]["state"]=="FLYING"
        assert abs(ev["outside flight"]["distance_m"]-4.05)<.002 and abs(ev["inside flight"]["distance_m"]-3.95)<.002
        assert ev["near after 31 seconds"]["state"]=="WAITING" and abs(ev["near after 31 seconds"]["distance_m"]-14.95)<.002
        assert ev["before 30 seconds"]["state"]=="WAITING" and ev["return"]["state"]=="IDLE" and abs(ev["return"]["distance_m"]-15.05)<.002
        delay[k]=(ev["return"]["tick"]-ev["near after 31 seconds"]["tick"])/60.
        assert abs(delay[k]-30.)<=2/60.
    maximum=0.;visible=0;hidden=0;fish_centers={k:[] for k in loaded["fish"]}
    for r in samples:
        k=r["actor"];v=r["pose"];actor=animals[k];center=actor.update(v)
        assert (actor.visibility.Get()!="invisible")==v["visible"]==actor.collision.Get()
        if center is None:hidden+=1;continue
        visible+=1
        bones=np.frombuffer(base64.b64decode(v["bones"]),dtype="<f4").reshape(-1,3,4)
        cache=UsdGeom.XformCache()
        for path,index,op in actor.surfaces:
            raw=Z_UP@bones[index]
            got=np.asarray(cache.GetLocalToWorldTransform(stage.GetPrimAtPath(path))).T[:3,:]
            maximum=max(maximum,float(np.abs(raw-got).max()))
        if k in fish_centers:fish_centers[k].append(center.tolist())
    assert maximum<.0002,maximum
    report={"candidate":json.loads((root/"candidate.json").read_text()).get("build_id"),
        "reference":"Controlled original-dog approaches after the ordinary-input opening. The diagnostic does reposition the dog.",
        "all_birds":len(birds),"events_checked":len(loaded["events"]),"minimum_and_maximum_return_s":[min(delay.values()),max(delay.values())],
        "native_visible_observations":visible,"native_hidden_observations":hidden,"max_native_bone_world_component_error":maximum,
        "source_sha256":hashlib.sha256((source/"wildlife-samples.jsonl").read_bytes()).hexdigest(),
        "fish":{k:{**v,"native_center_range_m":np.ptp(fish_centers[k],axis=0).tolist()} for k,v in loaded["fish"].items()}}
    if hardware:
        timeline.play();timeline.commit()
        def ray(actor):
            center=actor.translate.Get()
            start=tuple(np.asarray(center)+[0,0,1])
            hits=[]
            def each(hit):hits.append(str(hit.collision));return True
            query.raycast_all(start,(0.,0.,-1.),2.,each,True)
            return actor.shape in hits
        counts={}
        for phase in ("outside flight","inside flight","near after 31 seconds","return"):
            batch={r["actor"]:r["pose"] for r in samples if r["event"]==phase}
            for k in birds:animals[k].update(batch[k])
            for _ in range(8):app.update()
            failed=[k for k in birds if ray(animals[k])!=batch[k]["visible"]]
            counts[phase]={"tested":len(birds),"unexpected":failed}
        report["physx_visibility_rays"]=counts
    out.write_text(json.dumps(report,indent=2))
    print(f"{len(birds)} birds, {len(loaded['fish'])} carp, maximum transform error {maximum:.3g}",flush=True)
    if hardware:assert all(not x["unexpected"] for x in counts.values()),counts

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('root',type=Path);ap.add_argument('source',type=Path);ap.add_argument('out',type=Path)
    ap.add_argument('--scene',type=Path);ap.add_argument('--code-root',type=Path);ap.add_argument('--physx',action='store_true')
    a=ap.parse_args()
    root=a.root.resolve();sys.path.insert(0,str((a.code_root or root).resolve()))
    scene=(a.scene or root/'DOGWALK-Simulation/creek-preview/DOGWALK-Creek.usda').resolve()
    app=None;code=1
    if a.physx:
        sys.argv=sys.argv[:1]
        from isaacsim import SimulationApp
        app=SimulationApp({'headless':True,'multi_gpu':False,'sync_loads':False,'create_new_stage':False,'extra_args':['--/app/settings/persistent=false']})
    try:
        inspect(root,scene,a.source.resolve(),a.out.resolve(),app);code=0
    finally:
        if app:app.close(exit_code=code)
if __name__=='__main__':main()
