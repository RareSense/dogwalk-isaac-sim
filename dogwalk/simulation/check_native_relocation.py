"""Start the installed player in a second directory and record exactly which assets resolved."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("destination",type=Path)
    parser.add_argument("evidence",type=Path)
    args=parser.parse_args()
    source=args.source.resolve()
    destination=args.destination.resolve()
    destination.mkdir(parents=True,exist_ok=False)
    manifest=json.loads((source/"candidate.json").read_text())
    for name,expected in manifest["sha256"].items():
        copy=destination/name
        copy.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(source/name,copy)
        with copy.open("rb") as stream:
            if hashlib.file_digest(stream,"sha256").hexdigest()!=expected:raise ValueError(name)
    shutil.copyfile(source/"candidate.json",destination/"candidate.json")
    run=args.evidence.resolve()
    run.mkdir(parents=True,exist_ok=True)
    with (run/"relocated-run.log").open("wb") as log:
        result=subprocess.run(["cmd.exe","/d","/c","call","Open DOGWALK Native Gameplay.cmd","--headless","--check","east","--record","--output",str(run/"walk")],
                              cwd=destination,stdout=log,stderr=subprocess.STDOUT)
    if result.returncode:raise RuntimeError(f"The standard launcher exited with {result.returncode}")
    sys.argv=sys.argv[:1]
    from isaacsim import SimulationApp
    app=SimulationApp({"headless":True,"multi_gpu":False,"create_new_stage":False,"extra_args":["--/app/settings/persistent=false"]})
    from pxr import UsdUtils
    stage=destination/"DOGWALK-Simulation/creek-preview/DOGWALK-Creek.usda"
    layers,assets,missing=UsdUtils.ComputeAllDependencies(str(stage))
    outside=[str(path) for path in [*(Path(layer.realPath) for layer in layers),*(Path(str(asset)) for asset in assets)]
             if not path.resolve().is_relative_to(destination)]
    walk=json.loads((run/"walk/walking.json").read_text())
    native=json.loads((run/"walk/native-result.json").read_text())
    audio=json.loads((run/"walk/recording.json").read_text())
    passed=bool(walk["success"] and walk["checkpoints"]==0 and native["exit"]==0 and audio["muxed"] and audio["audio"]["saved"] and not missing and not outside)
    record={"candidate":manifest["build_id"],"passed":passed,"original_folder":str(source),"relocated_folder":str(destination),
            "sha256_verified_files":len(manifest["sha256"]),"resolved_layers":len(layers),"resolved_other_assets":len(assets),
            "outside_relocated_folder":outside,"unresolved_paths":list(map(str,missing)),"input_route":walk["route"],
            "max_player_distance_m":walk["max_distance_from_free_start_m"],"audio":audio["mixer"],"captured_audio_seconds":audio["audio"]["seconds"]}
    (run/"receipt.json").write_text(json.dumps(record,indent=2))
    app.close(exit_code=0 if passed else 2)

if __name__=="__main__":main()
