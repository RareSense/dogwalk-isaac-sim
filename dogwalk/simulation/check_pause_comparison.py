"""Compare paused and resumed release states and actual native actor and rope geometry."""
from collections import defaultdict
import json
from pathlib import Path
import sys

import numpy as np
from pxr import Usd, UsdGeom

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from isaac_objects import Z_UP, z_up_transform
from simulation.native_gameplay import NativeGameplay


def audit(folder):
    scene = ROOT / "build/native-scene"
    stage=Usd.Stage.Open(str(scene/"pond-preview/DOGWALK-World.usda"))
    game=None
    groups=defaultdict(dict)
    max_pose=max_rope=0.
    frames=0
    with (folder/"pause.jsonl").open() as notes, (folder/"pause-poses.jsonl").open() as poses:
        for line,frame in zip(notes,poses,strict=True):
            row,pose=json.loads(line),json.loads(frame)
            assert row["tick"]==pose["tick"]
            if game is None:game=NativeGameplay(stage,scene,ROOT/"build/native-gameplay-resources",pose)
            else:game.update(pose)
            cache=UsdGeom.XformCache()
            for actor,prim in game.actor_roots.items():
                transform=np.asarray(cache.GetLocalToWorldTransform(prim)).T
                max_pose=max(max_pose,float(np.abs(transform-z_up_transform(pose["actors"][actor]["m"])).max()))
            source=np.asarray(pose["characters"]["leash"])
            if len(source)>=2 and np.linalg.norm(np.diff(source,axis=0),axis=1).sum()>1e-6:
                mesh=UsdGeom.Mesh.Get(stage,"/World/Characters/LeashMesh")
                vertices=np.asarray(mesh.GetPointsAttr().Get()).reshape(64,6,3)
                max_rope=max(max_rope,float(np.abs(vertices[[0,-1]].mean(axis=1)-source[[0,-1]]@Z_UP.T).max()))
            frames+=1
            if row["context"]:groups[row["context"]][row["moment"]]=row
    assert set(groups)=={"opening","walking","ice","gate","pickup","decorating","ending","credits"}
    result={}
    frozen=("dog","child","rope","animation","animation_position","reward_clock","gate_step","items","slide")
    for key,group in groups.items():
        first=group["held12"];last=group.get("before_resume",group["held28"]);resume=group["resumed"]
        assert first["menu_open"] and first["tree_paused"] and last["menu_open"] and not resume["menu_open"],key
        assert all(first[k]==last[k] for k in frozen),(key,[k for k in frozen if first[k]!=last[k]])
        assert first["music_filter_on"] and last["music_filter_on"] and not resume["music_filter_on"], key
        assert abs(last["cutoff_hz"]-500)<1 and abs(resume["cutoff_hz"]-20000)<1
        result[key]={"opened_tick":group["open"]["tick"],"resumed_tick":resume["tick"],"compared_held_frames":[first["tick"],last["tick"]],
                     "frozen_fields":list(frozen),"paused_filter_hz":last["cutoff_hz"],"resumed_filter_hz":resume["cutoff_hz"],
                     "slide":first["slide"],"resume_same_items":last["items"]==resume["items"]}
    walk=json.loads((folder/"walking.json").read_text())
    assert all(v["resume_same_items"] for v in result.values()) and walk["checkpoints"]==0 and walk["success"] and walk["credit_slides_seen"]==25
    assert max_pose<.0001 and max_rope<.0001
    return {"contexts":result,"native_samples":frames,"max_actor_matrix_component_error":max_pose,"max_rope_endpoint_error_m":max_rope,
            "second_game":walk["next_new_game_started"],"all_credits":walk["credit_slides_seen"]}


def main():
    folder=Path(sys.argv[1])
    release=audit(ROOT/"build/native-gameplay-check/pause-sequences/stock")
    windows=audit(folder/"pause-sequences")
    profile=json.loads((folder/"saves-after/receipt.json").read_text())
    titles=[event for p in profile["phases"] for event in p["events"] if event[1]=="back to title"]
    assert titles
    out={"candidate":profile["candidate"],"method":"Independent stock macOS and packaged Windows gameplay, ordinary inputs. At 47 points on each route the observed state is applied to the current native USD player. Timed mixer filter readings measure the intended pause effect. Separate Windows Save/Continue test also used the pause menu to return to title.",
         "stock":release, "windows":windows, "separate_return_to_title":titles}
    (folder/"pause-comparison.json").write_text(json.dumps(out,indent=2)+"\n")
    print(len(windows["contexts"]),"pause contexts compared",windows["max_rope_endpoint_error_m"])


if __name__=="__main__":main()
