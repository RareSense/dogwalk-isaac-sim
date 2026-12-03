"""Validate native story state and geometry against a recorded released-game session."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from pxr import Sdf, Usd, UsdGeom, UsdPhysics

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from isaac_objects import Z_UP, z_up_transform
from simulation.native_gameplay import NativeGameplay


def check(run):
    base=ROOT/"build/native-scene"
    scene=base/"pond-preview/DOGWALK-World.usda"
    if not scene.is_file():scene=base/"creek-preview/DOGWALK-Creek.usda"
    stage=Usd.Stage.Open(Sdf.Layer.FindOrOpen(str(scene)),Sdf.Layer.CreateAnonymous())
    world=None
    history={}
    phases=[]
    gates=[]
    end_visible=set()
    maximum_error=0.
    reactions=set()
    moving_reactions=set()
    trail_peak=0
    spray_peak=0
    lights={}
    epoch=None
    ends=0
    frames=0
    with (run/"samples.jsonl").open() as stream:
        for source in stream:
            frame=json.loads(source)
            if world is None:
                world=NativeGameplay(stage,base,ROOT/"build/native-gameplay-resources",frame)
            else:world.update(frame)
            frames+=1
            phase=frame["world"]["phase"]
            if not phases or phases[-1]!=phase:phases.append(phase)
            if epoch!=frame["epoch"]:epoch=frame["epoch"]
            gate=[bool(world.props.gate_colliders[x].Get()) for x in ("CLOSED","OPEN")]
            assert gate==frame["world"]["gate"][:2]
            if not gates or gate!=gates[-1]:gates.append(gate)
            for key,value in world.props.items.items():
                states=history.setdefault(key,[])
                if not states or value!=states[-1]:states.append(value)
            for key,entry in frame["world"]["parts"].items():
                matrix=np.asarray(UsdGeom.XformCache().GetLocalToWorldTransform(world.props.parts[key].root.GetPrim())).T
                maximum_error=max(maximum_error,float(np.max(abs(matrix-z_up_transform(entry["m"])))))
            for key,entry in frame["effects"]["ending"].items():
                part=world.effects.end_parts[key]
                if not part.last_visibility:continue
                assert part.root.ComputeVisibility()!="invisible"
                assert all(UsdPhysics.CollisionAPI(s[1]).GetCollisionEnabledAttr().Get() for s in part.surfaces)
                expected=z_up_transform(entry["m"])
                actual=np.asarray(UsdGeom.XformCache().GetLocalToWorldTransform(part.root.GetPrim())).T
                maximum_error=max(maximum_error,float(np.max(abs(actual-expected))))
                end_visible.add(key)
                ends+=1
            for key,entry in frame["effects"]["reactions"].items():
                if world.effects.reactions.get(key):
                    reactions.add(key)
                    delta=z_up_transform(entry["m"])
                    for op,base_transform,_ in world.effects.reactions[key]:
                        actual=np.asarray(UsdGeom.XformCache().GetLocalToWorldTransform(op.GetAttr().GetPrim())).T
                        maximum_error=max(maximum_error,float(np.max(abs(actual-delta@base_transform))))
                    if not np.allclose(delta,np.eye(4)):moving_reactions.add(key)
            for row in frame["effects"]["lights"]:
                prim=world.effects.lights[row["key"]].GetPrim()
                assert abs(prim.GetAttribute("dogwalk:gameEnergy").Get()-row["energy"])<1e-4
                lights[row["key"]]=row["negative"]
            trail_peak=max(trail_peak,sum(len(chunk) for marks in world.effects.trail_marks.values() for chunk in marks.values()))
            spray_peak=max(spray_peak,sum(len(particles) for particles in world.effects.particles.values()))
    assert maximum_error<.0001,maximum_error
    assert gates[:2]==[[True,False],[False,True]],gates
    assisted=(run/"opening.json").is_file()
    if assisted:
        assert all(states[:3]==[0,1,2] for states in history.values()),history
        assert {"ENDING","CREDITS"}<=set(phases) and end_visible and moving_reactions,(phases,end_visible,moving_reactions)
    with (run/"samples.jsonl").open("rb") as file: digest=hashlib.file_digest(file,"sha256").hexdigest()
    return {"candidate":json.loads((ROOT/"build/native-gameplay-check/candidate.json").read_text())["build_id"],
            "runtime":"Stock macOS DOGWALK v1.0.4 and OpenUSD. Native image and PhysX checks require Windows.",
            "travel":"Six location checkpoints" if assisted else "Only controller and pause events",
            "source_directory":run.name,"source_sha256":digest,"snapshots":frames,"phases":phases,
            "gate_closed_open_contacts":gates,"item_states":history,"visible_ending_mesh_groups":sorted(end_visible),
            "visible_ending_observations":ends,"scenery_reactions_mapped":len(reactions),
            "scenery_with_measured_motion":len(moving_reactions),"lights":len(lights),
            "source_subtractive_lights_pending_render_equivalence":sum(lights.values()),
            "peak_snow_trail_quads":trail_peak,"peak_spray_particles":spray_peak,
            "max_mesh_world_matrix_component_error":maximum_error}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    report=check(args.run)
    args.output.write_text(json.dumps(report,indent=2)+"\n")
    print(report)
