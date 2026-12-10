"""Verify the two controlled fall and recovery fixtures in the native gameplay scene."""
from collections import Counter
import json
from pathlib import Path
import sys

import numpy as np
from pxr import Usd, UsdGeom

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from isaac_objects import Z_UP,z_up_transform
from simulation.native_gameplay import NativeGameplay


def inspect(d):
    rows=[json.loads(x) for x in (d/"recovery.jsonl").open()]
    phases=[(v["tick"],v["state"],v["stamina"],v["terrain"]) for i,v in enumerate(rows) if not i or rows[i-1]["state"]!=v["state"]]
    down=next(x for x in phases if x[1]=="STUCK")
    up=next(x for x in phases if x[1]=="GETTING_UP")
    resumes=next(x for x in phases if x[1]=="CATCHING_UP" and x[0]>up[0])
    assert down[0]<up[0]<resumes[0] and down[2]==0 and up[2]==10
    stage_dir=ROOT/"build/native-scene"
    stage=Usd.Stage.Open(str(stage_dir/"pond-preview/DOGWALK-World.usda"))
    game=None
    actor_error=rope_error=particle_origin_error=0.
    count=Counter()
    emitted={}
    max_push_distance=0.
    min_push_distance=float("inf")
    with (d/"recovery-poses.jsonl").open() as poses,(d/"pose-times.jsonl").open() as meta:
        for a,b in zip(poses,meta,strict=True):
            frame,note=json.loads(a),json.loads(b)
            assert frame["tick"]==note["tick"]
            if game is None:game=NativeGameplay(stage,stage_dir,ROOT/"build/native-gameplay-resources",frame)
            else:game.update(frame)
            cache=UsdGeom.XformCache()
            for key,root in game.actor_roots.items():
                actual=np.asarray(cache.GetLocalToWorldTransform(root)).T
                actor_error=max(actor_error,float(np.max(np.abs(actual-z_up_transform(frame["actors"][key]["m"])))))
                count["actor_poses"]+=1
            line=np.asarray(frame["characters"]["leash"])
            if len(line)>1 and np.linalg.norm(np.diff(line,axis=0),axis=1).sum()>1e-6:
                mesh=UsdGeom.Mesh.Get(stage,"/World/Characters/LeashMesh")
                ends=np.asarray(mesh.GetPointsAttr().Get()).reshape(64,6,3)[[0,-1]].mean(1)
                rope_error=max(rope_error,float(np.abs(ends-line[[0,-1]]@Z_UP.T).max()))
            if note["pushing"]:
                count["original_push_pose_samples"]+=1
                max_push_distance=max(max_push_distance,float(note["dog_to_child_m"]))
                min_push_distance=min(min_push_distance,float(note["dog_to_child_m"]))
                if note["child_motion"]=="Pushed":count["child_pushed_pose_samples"]+=1
            if note["dog_motion"]=="Digging":
                count["digging_pose_samples"]+=1
                count["digging_with_authored_interaction_allowed"]+=int(note["interaction_allowed"])
                for key,source in frame["effects"]["spray"].items():
                    if not key.startswith("Dog_") or source["rate"]<.99:continue
                    origin=np.asarray(source["m"]).reshape(3,4)[:,3]
                    samples=game.effects.particles.get(key,[])
                    # Newly spawned native paper particles retain the source emitter's initial world position.
                    known=emitted.setdefault(key,set())
                    for birth,lifetime,start,_,_ in samples:
                        if birth in known: continue
                        known.add(birth)
                        particle_origin_error=max(particle_origin_error,float(np.linalg.norm(start-origin)))
                        count["dig_spray_origins_compared"]+=1
                    meshes=game.effects.spray_meshes.get(key)
                    if meshes and meshes[0].ComputeVisibility()!="invisible":count["visible_dig_spray_meshes"]+=1
            else:
                # Remember already-live particles before a digging interval.
                for key,particles in game.effects.particles.items():
                    emitted.setdefault(key,set()).update(p[0] for p in particles)
    assert actor_error<1e-4 and rope_error<1e-4 and particle_origin_error<1e-4
    dig=max(v["dig_signals"] for v in rows)
    if d.name=="snow":
        assert dig>0 and count["digging_with_authored_interaction_allowed"]>0 and count["dig_spray_origins_compared"]>0 and count["visible_dig_spray_meshes"]>0
        assert {"BUTTON_PROMPT","BUTTON_PRESS"}.issubset({r["prompt"] for r in rows})
        assert min(x["music_hz"] for x in rows)==250 and any(v["stamina"]>0 for v in rows if v["dog_motion"]=="Digging")
    else:
        assert dig==0
    walk=json.loads((d/"walking.json").read_text())
    assert walk["success"] and walk["credit_slides_seen"]==25
    return {"controlled_initial_condition":"Initial stamina set to zero on the actual terrain during an ordinary controller walk. Released logic determined each transition and all subsequent recovery.",
            "transitions":phases,"counts":dict(count),"dig_signals":dig,"down_tick":down[0],"get_up_tick":up[0],"following_tick":resumes[0],
            "max_actor_matrix_error":actor_error,"max_rope_endpoint_error_m":rope_error,"max_new_native_spray_origin_error_m":particle_origin_error,
            "minimum_observed_music_filter_hz":min(v["music_hz"] for v in rows),"digital_vibration_commands":sorted({tuple(v["vibration"]) for v in rows}),
            "push_distance_m_range":[min_push_distance,max_push_distance] if max_push_distance else [],
            "observed_prompts":sorted({v["prompt"] for v in rows}),"end_credits":walk["credit_slides_seen"],"second_game":walk["next_new_game_started"]}


def main():
    root=Path(sys.argv[1])
    out={"candidate":json.loads((ROOT/"build/native-gameplay-check/candidate.json").read_text())["build_id"],
         "method":"Release runs with scripted controls and one stamina change in each scenario. The recorded animated world is independently composed in the delivered USD. Digital rumble requests were observed without physical hardware.",
         "scenarios":{name:inspect(root/name) for name in ("ice","snow")}}
    (root/"comparison.json").write_text(json.dumps(out,indent=2)+"\n")
    print([(k,v["counts"]) for k,v in out["scenarios"].items()])


if __name__=="__main__":main()
