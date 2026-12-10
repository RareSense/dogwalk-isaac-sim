"""Compare repeatable retail stick inputs to the packaged runtime and native geometry."""
from collections import Counter
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from pxr import Usd, UsdGeom

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from isaac_objects import Z_UP, z_up_transform
from simulation.native_gameplay import NativeGameplay


def rows(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream]


def max_norm(values):
    return float(np.linalg.norm(values, axis=1).max())


def describe(trace):
    result = {}
    for phase in dict.fromkeys(row["phase"] for row in trace):
        group = [row for row in trace if row["phase"] == phase]
        positions = np.array([row["position"] for row in group])
        velocities = np.array([row["velocity"] for row in group])
        headings = np.unwrap(np.arctan2([r["direction"][2] for r in group], [r["direction"][0] for r in group]))
        distance = float(np.linalg.norm(np.diff(positions[:,[0,2]],axis=0),axis=1).sum())
        angular_travel = float(np.abs(np.diff(headings)).sum())
        result[phase] = {
            "frames": len(group),
            "distance_m":distance, "total_heading_change_rad":angular_travel,
            "effective_turn_radius_m":distance/angular_travel if phase in ("left turn","reverse") and angular_travel else None,
            "peak_horizontal_mps":max_norm(velocities[:,[0,2]]),
            "gait_frames":dict(Counter(row["gait"] for row in group)),
            "state_frames":dict(Counter(row["state"] for row in group)),
            "new_footsteps":sum(a["foot_counter"]!=b["foot_counter"] for a,b in zip(group,group[1:])),
        }
    return result


def geometry(folder):
    scene = ROOT / "build/native-scene"
    stage = Usd.Stage.Open(str(scene/"pond-preview/DOGWALK-World.usda"))
    game = None
    frames = marks = 0
    matrix_error = foot_error = 0.
    for row in rows(folder/"gait-poses.jsonl"):
        frame = row["frame"]
        if game is None:
            game = NativeGameplay(stage,scene,ROOT/"build/native-gameplay-resources",frame)
        else:
            game.update(frame)
        root = game.actor_roots["Dog"]
        transform = np.asarray(UsdGeom.XformCache().GetLocalToWorldTransform(root)).T
        matrix_error = max(matrix_error,float(np.abs(transform-z_up_transform(frame["actors"]["Dog"]["m"])).max()))
        tracks = frame["marks"]["Dog"]["marks"]
        if tracks:
            mesh = game.marks.meshes["Dog"][0]
            actual = np.asarray(mesh.GetPointsAttr().Get()).reshape(-1,4,3).mean(axis=1)
            target = np.array([mark[0] for mark in tracks]).reshape(-1,3,4)[:,:,3] @ Z_UP.T
            foot_error = max(foot_error,max_norm(actual-target))
            marks += len(tracks)
        frames += 1
    return {"native_poses":frames,"footprint_centres":marks,"max_dog_transform_component_error":matrix_error,
            "max_footprint_centre_error_m":foot_error}


def difference(ref, other):
    assert [(v["phase"],v["step"]) for v in ref] == [(v["phase"],v["step"]) for v in other]
    def array(side, key):
        return np.array([row[key] for row in side])
    v0, v1 = array(ref,"velocity"), array(other,"velocity")
    delta_v = (v0-v1)[:,[0,2]]
    return {
        "max_horizontal_position_difference_m":max_norm((array(ref,"position")-array(other,"position"))[:,[0,2]]),
        "max_horizontal_velocity_difference_mps":max_norm(delta_v),
        "max_horizontal_acceleration_difference_mps2":max_norm(np.diff(delta_v,axis=0)*60),
        "max_facing_vector_difference":max_norm(array(ref,"direction")-array(other,"direction")),
        "gait_disagreement_ticks":sum(a["gait"]!=b["gait"] for a,b in zip(ref,other)),
        "animation_disagreement_ticks":sum(a["animation"]!=b["animation"] for a,b in zip(ref,other)),
        "footstep_disagreement_ticks":sum(a["foot_counter"]!=b["foot_counter"] for a,b in zip(ref,other)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("references",type=Path)
    parser.add_argument("windows",type=Path)
    parser.add_argument("--candidate-manifest",type=Path,default=ROOT/"build/native-gameplay-check/candidate.json")
    args = parser.parse_args()
    dirs = [args.references/p for p in ("stock-straight","stock-repeat-2","stock-repeat-3")] + [args.windows]
    traces = [rows(p/"gaits.jsonl") for p in dirs]
    assert all(len(trace)==544 and trace[-1]["state"]=="IDLE" for trace in traces)
    assert all({r["gait"] for r in trace if r["state"]=="MOVING"}=={"WALK","TROT","RUN"} for trace in traces)
    full_inputs=[hashlib.sha256((p/"inputs.jsonl").read_bytes().replace(b"\r\n",b"\n")).hexdigest() for p in dirs]
    inputs=[]
    for folder,trace in zip(dirs,traces):
        start=trace[0]["tick"]
        # The retail intro ends with its own steering event in the neutral
        # handoff tick. Keep the last value applied to each physical axis.
        applied={}
        for tick,event in rows(folder/"inputs.jsonl"):
            if tick>=start and event[0]=="axis":
                applied[tick-start,event[1]]=event[2]
        serialized=json.dumps(sorted((tick,axis,v) for (tick,axis),v in applied.items()),separators=(",",":"))
        inputs.append(hashlib.sha256(serialized.encode()).hexdigest())
    diffs=[difference(traces[0],other) for other in traces[1:]]
    reference_range = {key:max(d[key] for d in diffs[:2]) for key in diffs[0]}
    # Account for floating-point differences in different compiled game
    # binaries. Discrete gait, footstep and animation changes remain exact.
    precision={"max_horizontal_position_difference_m":.0001,"max_horizontal_velocity_difference_mps":.0001,
               "max_horizontal_acceleration_difference_mps2":.015,"max_facing_vector_difference":.0001}
    within={k:diffs[2][k]<=reference_range[k]+precision.get(k,0) for k in diffs[2]}
    evidence=geometry(args.windows)
    manifest=json.loads(args.candidate_manifest.read_text())
    assert hashlib.sha256((ROOT/"simulation/native_gameplay.py").read_bytes()).hexdigest()==manifest["sha256"]["simulation/native_gameplay.py"]
    result={"candidate":manifest["build_id"],
            "method":"Three stock Mac runs and one packaged Windows run. Same stick values, after an ordinary intro. 60 fixed controller ticks/s. The actual Windows pose and footprint samples were then applied to the installed build's matching editable USD in a separate replay.",
            "ticks":len(traces[0]),"gait_sequence_input_sha256":inputs,"entire_route_input_sha256":full_inputs,
            "source_phases":describe(traces[0]),"phases":describe(traces[3]),"reference_repeat_differences":diffs[:2],
            "comparison_to_windows":diffs[2],"numerical_resolution":precision,"windows_within_release_repeat_range":within,
            "gaits_compared":["WALK","TROT","RUN"],"ended_in":traces[-1][-1]["state"],"geometry":evidence,
            "all_measured_checks_pass":bool(len(set(inputs))==1 and all(within.values()) and evidence["max_dog_transform_component_error"]<.0001 and evidence["max_footprint_centre_error_m"]<.0001)}
    (args.windows.parent/"gait-comparison.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps([result["all_measured_checks_pass"],diffs[2],evidence]))


if __name__ == "__main__":
    main()
