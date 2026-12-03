"""Measure independent repeats of a pinned stock walk using the Windows gameplay runtime."""
import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np

def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def run(root,out):
    profile=out/"profile"
    profile.mkdir(parents=True)
    os.environ["DOGWALK_USER_DIR"]=profile.as_posix()
    dll=root/"runtime/dogwalk_runtime.dll"
    args=[dll,"--headless","--audio-driver","Dummy","--main-pack",root/"DOGWALK.pck","--disable-crash-handler",
          "--fixed-fps","60","--resolution","1280x720","--log-file",out/"engine.log","--script",root/"release_boot.gd",
          "res://game.tscn","--","--walking-test",root/"simulation/walking_test.gd","--walk-route","east","--walk-output",out,
          "--game-objects",root/"world_objects.gd","--character-visuals",root/"character_visuals.gd",
          "--wildlife-poses",root/"simulation/live_wildlife/wildlife_runtime.gd","--native-effects",root/"simulation/native_effects.gd",
          "--native-state",root/"simulation/native_gameplay.gd","--capture-native",out/"poses.jsonl"]
    values=[(v.as_posix() if isinstance(v,Path) else v).encode("utf8") for v in args]
    lib=C.CDLL(str(dll))
    lib.dw_create.argtypes=[C.c_int,C.POINTER(C.c_char_p)]
    assert lib.dw_create(len(values),(C.c_char_p*len(values))(*values))==0
    try:
        for _ in range(5500):
            status=lib.dw_step()
            if status:return status-1
        return 2
    finally:lib.dw_close()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--worker",action="store_true")
    args=p.parse_args()
    root,out=args.root.resolve(),args.out.resolve()
    if args.worker:sys.exit(run(root,out))
    out.mkdir(parents=True,exist_ok=False)
    manifest=json.loads((root/"candidate.json").read_text())
    repeats=[]
    for n in range(3):
        folder=out/f"east-{n+1}"
        folder.mkdir()
        with (folder/"console.log").open("wb") as log:
            subprocess.run([sys.executable,__file__,str(root),str(folder),"--worker"],stdout=log,stderr=subprocess.STDOUT,check=True)
        walk=json.loads((folder/"walking.json").read_text())
        assert walk["success"] and walk["checkpoints"]==0
        moments={}; last=None
        with (folder/"poses.jsonl").open() as f:
            for line in f:
                frame=json.loads(line)
                key=(frame["world"]["phase"],frame["world"]["items"]["branch"])
                if key!=last:moments["/".join(map(str,key))]=frame["tick"];last=key
        events={v[1]:v[0] for v in walk["events"] if len(v)>2}
        position={a:np.asarray(x["m"]).reshape(3,4)[:,3].tolist() for a,x in frame["actors"].items()}
        repeats.append({"name":folder.name,"phase_first_game_s":events,"branch_change_ticks":moments,"last_positions":position,
                        "walking_time_s":walk["elapsed_game_s"],"distance_from_origin_m":walk["max_distance_from_free_start_m"],
                        "barks":walk["branch_barks"],"pause_froze_dog":walk["pause_held"],"source_trace_sha256":digest(folder/"poses.jsonl"),
                        "input_sha256":digest(folder/"inputs.jsonl")})
    report={"candidate":manifest["build_id"],"release":manifest["release"],"pack_sha256":manifest["sha256"]["DOGWALK.pck"],
            "profile":"Three separate Windows game processes. Fresh save directory each time, original controller at 60 Hz, headless, audio dummy. Pose and game-time measurements only.",
            "repeats":repeats,"branch_change_tick_range":{k:[min(x["branch_change_ticks"][k] for x in repeats),max(x["branch_change_ticks"][k] for x in repeats)] for k in repeats[0]["branch_change_ticks"]}}
    (out/"baseline.json").write_text(json.dumps(report,indent=2))
    print(report["branch_change_tick_range"])
if __name__=="__main__":main()
