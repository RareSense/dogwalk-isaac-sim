"""Test save eligibility, Continue and settings across three fresh game processes."""
import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

def run_phase(candidate, output, phase, before_gate):
    profile=output/"profile"
    os.environ["DOGWALK_USER_DIR"]=profile.resolve().as_posix()
    driver=Path(__file__).with_name("check_native_menu.gd").resolve() if phase in ("menu","reopen") else Path(__file__).with_suffix(".gd").resolve()
    released=candidate/"DOGWALK.pck"
    dll=candidate/"runtime/dogwalk_runtime.dll"
    args=[dll,"--headless","--audio-driver","Dummy","--fixed-fps","60","--disable-crash-handler","--main-pack",released,
          "--log-file",output/(phase+".log"),"--script",candidate/"release_boot.gd","res://game.tscn","--",
          "--frame-check",driver,"--game-objects",candidate/"world_objects.gd","--profile-phase",phase,"--profile-reports",output]
    if before_gate:args.append("--profile-before-gate")
    if phase in ("write","finish"):
        args+=["--walking-test",candidate/"simulation/walking_test.gd","--walk-route","story","--walk-output",output]
    if phase=="finish":
        args+=["--character-visuals",candidate/"character_visuals.gd",
               "--wildlife-poses",candidate/"simulation/live_wildlife/wildlife_runtime.gd",
               "--native-effects",candidate/"simulation/native_effects.gd","--native-state",candidate/"simulation/native_gameplay.gd",
               "--capture-native",output/"samples.jsonl"]
    values=[(v.as_posix() if isinstance(v,Path) else v).encode("utf-8") for v in args]
    lib=C.CDLL(str(dll))
    lib.dw_create.argtypes=[C.c_int,C.POINTER(C.c_char_p)]
    if lib.dw_create(len(values),(C.c_char_p*len(values))(*values)):raise RuntimeError("Could not start the release")
    try:
        for _ in range(50000 if phase=="finish" else 16000):
            state=lib.dw_step()
            if state:break
        else:raise TimeoutError(phase)
        return state-1
    finally:lib.dw_close()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--phase",choices=["write","continue","relaunch","finish","menu","reopen"])
    parser.add_argument("--menu-only",action="store_true")
    parser.add_argument("--before-gate",action="store_true")
    parser.add_argument("--finish-after",action="store_true")
    args=parser.parse_args()
    candidate,output=args.candidate.resolve(),args.output.resolve()
    if args.phase:sys.exit(run_phase(candidate,output,args.phase,args.before_gate))
    output.mkdir(parents=True,exist_ok=True)
    if any(output.iterdir()):raise ValueError("Choose a new empty profile evidence directory")
    (output/"profile").mkdir()
    manifest=json.loads((candidate/"candidate.json").read_text())
    phases=[]
    sequence=["menu","reopen"] if args.menu_only else ["write","continue","relaunch"]+(["finish"] if args.finish_after else [])
    for phase in sequence:
        with (output/(phase+"-console.log")).open("wb") as log:
            command=[sys.executable,__file__,str(candidate),str(output),"--phase",phase]
            if args.before_gate:command.append("--before-gate")
            run=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT)
        proof=output/(phase+".json")
        if run.returncode or not proof.is_file():raise RuntimeError(f"{phase} failed. See {log.name}")
        receipt=json.loads(proof.read_text())
        assert receipt["success"] and Path(receipt["profile"]).resolve()==(output/"profile").resolve(),receipt
        save=output/"profile/savegame_0.save"
        if not args.menu_only:shutil.copyfile(save,output/(phase+".save"))
        if phase=="relaunch":assert hashlib.sha256(save.read_bytes()).hexdigest()==receipt["initial_hash"]
        if phase=="finish":
            walk=json.loads((output/"walking.json").read_text())
            assert walk["success"] and walk["checkpoints"]==0 and walk["credit_slides_seen"]==25,walk
            receipt["end_of_continued_walk"]={k:walk[k] for k in ("success","checkpoints","reason","credit_slides_seen","elapsed_game_s")}
        phases.append(receipt)
    (output/"receipt.json").write_text(json.dumps({"candidate":manifest["build_id"],"platform":"Windows embedded game, headless, isolated profile","phases":phases},indent=2))
    print("Verified "+", ".join(sequence))

if __name__=="__main__":main()
