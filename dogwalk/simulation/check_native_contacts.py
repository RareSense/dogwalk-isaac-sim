"""Intersect the live game-driven leash, actor colliders and gate using PhysX on the RTX."""
import argparse
import gzip
import json
from pathlib import Path
import sys

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("trace",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    root=args.candidate.resolve()
    sys.path.insert(0,str(root))
    sys.argv=sys.argv[:1]
    from isaacsim import SimulationApp
    app=SimulationApp({"headless":True,"create_new_stage":False,"multi_gpu":False,"sync_loads":False,
                       "extra_args":["--/app/settings/persistent=false"]})
    code=1
    try:
        import numpy as np
        import omni.timeline
        import omni.usd
        from omni.physx import get_physx_scene_query_interface
        from pxr import Gf,UsdGeom,UsdPhysics
        from simulation.native_gameplay import NativeGameplay
        ctx=omni.usd.get_context()
        folder=root/"DOGWALK-Simulation"
        assert ctx.open_stage(str(folder/"creek-preview/DOGWALK-Creek.usda"))
        stage=ctx.get_stage()
        stage.SetEditTarget(stage.GetSessionLayer())
        timeline=omni.timeline.get_timeline_interface()
        query=get_physx_scene_query_interface()
        def ray(start,direction,length):
            hits=[]
            def collect(hit):
                hits.append(str(hit.collision))
                return True
            query.raycast_all(tuple(float(x) for x in start),tuple(float(x) for x in direction),float(length),collect,True)
            return hits
        world=None
        rows=[]
        seen=set()
        with gzip.open(args.trace,"rt",encoding="utf-8") as f:
            for line in f:
                frame=json.loads(line)
                if world is None:
                    world=NativeGameplay(stage,folder,root/"data",frame)
                    timeline.play()
                    timeline.commit()
                else:world.update(frame)
                state=tuple(frame["world"]["gate"][:2])
                if state in seen or frame["world"]["phase"]!="GAMEPLAY" or not frame["characters"]["leash"]:continue
                for _ in range(12):app.update()
                spans=[]
                for position,rot,height,enabled in world.leash_contacts.segments:
                    if not enabled.Get():continue
                    center=np.asarray(position.Get())
                    axis=Gf.Rotation(Gf.Quatd(rot.Get())).TransformDir(Gf.Vec3d.ZAxis())
                    cross=np.cross(axis,(1.,0.,0.) if abs(axis[0])<.9 else (0.,1.,0.))
                    cross/=np.linalg.norm(cross)
                    path=str(position.GetAttr().GetPrim().GetPath())
                    spans.append(path in ray(center+cross*.04,-cross,.08))
                actors={}
                for actor in ("Dog","Child"):
                    group=stage.GetPrimAtPath("/World/CharacterContacts/"+actor)
                    cache=UsdGeom.XformCache()
                    observations=[]
                    for body in group.GetChildren():
                        shape=body.GetChild("Shape")
                        if not shape or not shape.HasAPI(UsdPhysics.CollisionAPI):continue
                        center=np.asarray(cache.GetLocalToWorldTransform(shape).ExtractTranslation())
                        path=str(shape.GetPath())
                        observations.append(path in ray(center+[0,0,.30],(0,0,-1),.60))
                    actors[actor]=[sum(observations),len(observations)]
                gate=[]
                for pos,direction in world.props.rays:
                    gate.append([hit for hit in ray(pos,direction,.9) if "/COL_collision_primitive_" in hit and "gate" in hit.lower()])
                rows.append({"tick":frame["tick"],"gate_enabled":state,"gate_rays":gate,
                             "leash_capsules_hit":sum(spans),"leash_capsules_enabled":len(spans),"actor_colliders":actors})
                print("PHYSX_GAME_CONTACT",json.dumps(rows[-1]),flush=True)
                seen.add(state)
                if len(seen)==2:break
        assert len(rows)==2
        ok=all(x["leash_capsules_hit"]==x["leash_capsules_enabled"]==24 and all(hit==total and total>0 for hit,total in x["actor_colliders"].values()) for x in rows)
        result={"candidate":json.loads((root/"candidate.json").read_text())["build_id"],"success":ok,"states":rows,
                "mode":"Original game poses replayed on the native stage. PhysX scene queries tested live collider positions."}
        args.output.write_text(json.dumps(result,indent=2))
        code=0 if ok else 2
    finally:app.close(exit_code=code)

if __name__=="__main__":main()
