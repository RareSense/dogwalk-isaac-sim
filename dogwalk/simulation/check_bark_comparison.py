"""Compare button presses, bark recovery and actual native face attachments."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
from pxr import Usd,UsdGeom

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from isaac_objects import Z_UP
from simulation.native_gameplay import NativeGameplay


def records(path):
    with path.open() as f:return [json.loads(line) for line in f]


def cues(folder):
    rows=records(folder/"bark.jsonl")
    free=[row for row in rows if row["free_step"]>=0]
    emitted=[row for row in rows if row["emitted"]]
    attempts=[row["free_step"] for row in free if row["request"]]
    sounds=[]
    for row in emitted:
        start=next((r for r in rows if row["tick"]<r["tick"]<=row["tick"]+6 and r["sound_playing"] and 0<=r["sound_position_s"]<.09),None)
        sounds.append({"emitted_tick":row["tick"],"start_delay_ticks":start["tick"]-row["tick"] if start else None,
                       "assigned_stream":row["sound_stream"],"bus":row["sound_bus"]})
    early=next(r for r in rows if r["request"]=="before branch")
    after=next(r for r in rows if r["tick"]==early["tick"]+24)
    assert early["branch"]==after["branch"]==0 and min(early["branch_m"],after["branch_m"])>5.
    assert free[0]["branch"]==free[-1]["branch"]==2 and min(r["branch_m"] for r in free[170:])>5
    assert "React Bark Branch" in {r["pinda_animation"] for r in rows if r["phase"]=="INTRO"}
    assert "Bark React" not in {r["pinda_animation"] for r in free[170:]}
    assert max(r["bark_pose_blend"] for r in free[180:])>.99 and free[-1]["bark_pose_blend"]==0
    assert all(r["start_delay_ticks"] is not None and r["bus"]=="SFX" and r["assigned_stream"].endswith("chocomel-bark-sfx.tres") for r in sounds)
    return {"free_attempt_ticks":attempts,"free_success_ticks":[r["free_step"] for r in free if r["emitted"]],
            "free_recovery_end_s":free[-1]["refractory_s"],"intro_branch_states":list(dict.fromkeys(r["branch"] for r in rows)),
            "rejected_early_m":early["branch_m"],"free_bark_distance_m":free[180]["branch_m"],"sound_events":sounds}


def faces(folder):
    scene=ROOT/"build/native-scene"
    stage=Usd.Stage.Open(str(scene/"pond-preview/DOGWALK-World.usda"))
    specs=json.loads((ROOT/"build/native-gameplay-resources/DOGWALK-characters.json").read_text())["parts"]
    keys=["Dog/GEO_chocomel_nose"]+[k for k in specs if k.startswith("Child/GEO_mouth_")]
    states={};game=None;vertices=0;frames=0;maximum=0.
    for pose in records(folder/"bark-poses.jsonl"):
        if game is None:game=NativeGameplay(stage,scene,ROOT/"build/native-gameplay-resources",pose)
        else:game.update(pose)
        states.update(pose["characters"]["meshes"])
        cache=UsdGeom.XformCache()
        for key in keys:
            actor,name=key.split("/")
            state=states[key]
            root="/World/Characters/"+actor+"/PaperModel/"+name
            original=np.asarray(state["transform"]).reshape(3,4)
            skeleton=np.asarray(pose["characters"]["skeletons"][actor]["m"]).reshape(3,4)
            for index,surface in enumerate(specs[key]["surfaces"]):
                mesh=UsdGeom.Mesh.Get(stage,root+"/Surface_"+str(index))
                assert (mesh.ComputeVisibility()!="invisible")==state["visible"]
                pos=np.asarray(surface["points"])@original[:,:3].T+original[:,3]
                target=(pos@skeleton[:,:3].T+skeleton[:,3])@Z_UP.T
                matrix=np.asarray(cache.GetLocalToWorldTransform(mesh.GetPrim())).T
                actual=np.asarray(mesh.GetPointsAttr().Get())@matrix[:3,:3].T+matrix[:3,3]
                maximum=max(maximum,float(np.max(np.linalg.norm(actual-target,axis=1))))
                vertices+=len(actual)
        frames+=1
    assert maximum<.0001
    return {"poses":frames,"face_meshes_per_pose":len(keys),"vertices":vertices,"maximum_world_error_m":maximum}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("stock",type=Path);ap.add_argument("windows",type=Path);ap.add_argument("candidate",type=Path)
    a=ap.parse_args()
    src,win=cues(a.stock),cues(a.windows)
    for key in ("free_attempt_ticks","free_success_ticks","free_recovery_end_s","intro_branch_states"):
        assert src[key]==win[key]
    assert len(src["free_attempt_ticks"])==5 and len(src["free_success_ticks"])==3
    geometry=faces(a.windows)
    result={"candidate":json.loads((a.candidate/"candidate.json").read_text())["build_id"],"original":src,"windows":win,"native_geometry":geometry,
            "method":"Matched button inputs through both game runtimes, played opening and free exploration. Bark blend, refractory timer, SFX player start, Pinda's branch reaction and free-roam behavior observed directly. The original's generic free-roam bark reaction is disabled. Native attachment positions checked against independent source geometry. Audio waveform variation is a separate checklist item."}
    (a.candidate/"bark-comparison.json").write_text(json.dumps(result,indent=2)+"\n")
    print(src["free_success_ticks"],geometry)


if __name__=="__main__":main()
