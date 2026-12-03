"""Check measured stage geometry against two independent walks of the stock game."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np
from PIL import Image
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdUtils

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from isaac_objects import Z_UP, z_up_transform
from simulation.native_gameplay import NativeGameplay

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def digest(path):
    with path.open("rb") as file:return hashlib.file_digest(file,"sha256").hexdigest()

def walk(stage_path,assets,run):
    stock=read(run/"walking.json")
    if not stock["success"] or stock["checkpoints"] or not stock["pause_held"]:raise ValueError(stock)
    scene_folder=stage_path.parents[1]
    stage=Usd.Stage.Open(Sdf.Layer.FindOrOpen(str(stage_path)),Sdf.Layer.CreateAnonymous("walk-check.usda"))
    max_actor=max_camera=max_leash=max_prop=max_clip_diff=0.
    samples=prints=visible_faces=0
    branches=[]
    states=set()
    actor_positions=[]
    camera_positions=[]
    max_fish=[0.,0.]
    fish_start=None
    contact_positions=[]
    speeds=[]
    footprint_counts=[]
    prior={}
    frame_ids=[]
    start=time.monotonic()
    for line in (run/"samples.jsonl").open():
        frame=json.loads(line)
        if samples==0:
            world=NativeGameplay(stage,scene_folder,assets,frame)
        else:
            t=time.monotonic()
            world.update(frame)
            speeds.append(1000*(time.monotonic()-t))
        samples+=1
        tick=int(frame["tick"])
        frame_ids.append(tick)
        stamp=Usd.TimeCode(tick*4)
        cache=UsdGeom.XformCache(stamp)
        actors={}
        for key,prim in world.actor_roots.items():
            target=z_up_transform(frame["actors"][key]["m"])[:3,3]
            position=np.asarray(cache.GetLocalToWorldTransform(prim).ExtractTranslation())
            max_actor=max(max_actor,float(np.linalg.norm(position-target)))
            actors[key]=position.tolist()
            assert not stage.GetPrimAtPath(str(prim.GetPath())+"/Poses").IsActive()
        actor_positions.append(actors)
        cam=np.asarray(cache.GetLocalToWorldTransform(world.camera.GetPrim())).T
        target_camera=Z_UP@np.asarray(frame["camera"]["m"]).reshape(3,4)
        max_camera=max(max_camera,float(np.max(np.abs(cam[:3,:]-target_camera))))
        camera_positions.append(cam[:3,3].tolist())
        max_clip_diff=max(max_clip_diff,float(np.max(np.abs(np.asarray(world.camera.GetClippingRangeAttr().Get(stamp))-[frame["camera"]["near"],frame["camera"]["far"]]))))
        curve=stage.GetPrimAtPath("/World/Characters/LeashMesh")
        line_points=np.asarray(frame["characters"]["leash"]).reshape(-1,3) @ Z_UP.T
        if len(line_points)>1 and np.linalg.norm(np.diff(line_points,axis=0),axis=1).sum()>.0001:
            rendered=np.asarray(curve.GetAttribute("points").Get(stamp)).reshape(64,6,3).mean(1)
            max_leash=max(max_leash,float(np.max(np.linalg.norm(rendered[[0,-1]]-line_points[[0,-1]],axis=1))))
        prior.update(frame["world"]["parts"])
        for key,part in world.props.parts.items():
            expected=z_up_transform(prior[key]["m"])
            actual=np.asarray(cache.GetLocalToWorldTransform(part.root.GetPrim())).T
            max_prop=max(max_prop,float(np.max(np.abs(actual-expected))))
        n=sum(len(v["marks"]) for k,v in frame["marks"].items() if k in ("Dog","Child"))
        actual_n=sum(len(mesh.GetFaceVertexCountsAttr().Get(stamp) or []) for mesh,_,_ in world.marks.meshes.values() if mesh.ComputeVisibility(stamp)!="invisible")
        assert n==actual_n
        footprint_counts.append(n)
        prints=max(prints,n)
        fish=np.array([cache.GetLocalToWorldTransform(world.wildlife[k].root).ExtractTranslation() for k in ("Carp","Carp2")])
        if fish_start is None:fish_start=fish
        max_fish=np.maximum(max_fish,np.linalg.norm(fish-fish_start,axis=1)).tolist()
        child=stage.GetPrimAtPath("/World/CharacterContacts/Child/Head")
        contact_positions.append(list(cache.GetLocalToWorldTransform(child).ExtractTranslation()))
        for owner,name in (("Child","GEO_pinda_nose"),("Dog","GEO_chocomel_nose")):
            prim=stage.GetPrimAtPath(f"/World/Characters/{owner}/PaperModel/{name}/Surface_0")
            assert prim and prim.GetAttribute("points").Get(stamp)
            if UsdGeom.Imageable(prim).ComputeVisibility(stamp)!="invisible":
                visible_faces+=1
        branch=world.props.items["branch"]
        if not branches or branches[-1]!=branch:branches.append(branch)
        states.add(frame["world"]["phase"])
    assert frame_ids==sorted(set(frame_ids))
    assert {"INTRO","GAMEPLAY","MAIN_MENU"}<=states and 0 in branches and branches[-1]==2 and 1 in branches
    assert len(world.wildlife)==43 and len(world.props.parts)==30
    assert max_actor<.0001 and max_camera<.0001 and max_prop<.0001 and max_leash<.0001 and max_clip_diff<.0001
    assert prints>0 and min(max_fish)>1 and visible_faces>=samples
    assert np.linalg.norm(np.ptp(contact_positions,axis=0))>1. and np.linalg.norm(np.ptp(camera_positions,axis=0))>1.
    assert all(UsdPhysics.RigidBodyAPI(p.body.GetPrim()).GetKinematicEnabledAttr().Get() for p in world.prop_bodies.values())
    return {"source_walk":stock,"stock_samples_sha256":digest(run/"samples.jsonl"),"samples":samples,"last_tick":frame_ids[-1],
            "source_branch_states_seen_in_usd":branches,"source_phases_seen_in_usd":sorted(states),
            "max_collider_center_error_m":max_actor,"max_camera_matrix_component_error":max_camera,
            "max_camera_clip_error_m":max_clip_diff,"max_prop_matrix_component_error":max_prop,"max_leash_endpoint_error_m":max_leash,
            "maximum_simultaneous_native_footprints":prints,"native_fish_displacement_m":max_fish,
            "live_wildlife":len(world.wildlife),"live_story_mesh_groups":len(world.props.parts),
            "native_character_contact_bodies":sum(len(t) for fit in world.body_parts.values() for _,t in fit.parts),
            "visible_nose_observations_in_usd":visible_faces,"native_final_positions_m":actor_positions[-1],
            "local_scene_update_ms_median_and_p95":np.percentile(speeds,[50,95]).round(2).tolist(),
            "elapsed_validation_s":round(time.monotonic()-start,2)}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--recordings",type=Path,help="Directory containing east, west and overlay recordings")
    args=parser.parse_args()
    evidence=ROOT/"build/native-gameplay-check"
    src=ROOT/"build/native-scene/pond-preview/DOGWALK-World.usda"
    if not src.is_file():src=ROOT/"build/native-scene/creek-preview/DOGWALK-Creek.usda"
    assets=ROOT/"build/native-gameplay-resources"
    recordings=args.recordings or evidence
    results={k:walk(src,assets,recordings/k) for k in ("east","west")}
    distance=float(np.linalg.norm(np.array(results["east"]["native_final_positions_m"]["Dog"])-results["west"]["native_final_positions_m"]["Dog"]))
    assert distance>2.
    overlay={}
    for img in sorted((recordings/"overlay").glob("overlay-*.png")):
        pixels=np.asarray(Image.open(img))
        assert pixels.shape[-1]==4
        alpha=pixels[:,:,3]
        overlay[img.stem]={"size":list(pixels.shape[:2][::-1]),"transparent_fraction":float((alpha<8).mean()),"visible_fraction":float((alpha>8).mean()),"sha256":digest(img)}
    assert overlay["overlay-title"]["transparent_fraction"]>.1 and overlay["overlay-walking"]["transparent_fraction"]>.9
    assert overlay["overlay-paused"]["visible_fraction"]>.1
    data={"candidate":read(evidence/"candidate.json")["build_id"],"test_runtime":"macOS, stock DOGWALK 1.0.4 and local OpenUSD session. Native RTX rendering, audio playback and PhysX measurements require the Windows target.",
          "walks":results,"opposite_walk_final_separation_m":distance,"released_ui_rgba_checks_on_metal":overlay}
    args.output.write_text(json.dumps(data,indent=2)+"\n")
    print(distance,"metres apart;",[(k,v["samples"]) for k,v in results.items()])

if __name__=="__main__":main()

