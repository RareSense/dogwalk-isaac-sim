"""Render released-game snapshots on the RTX with the candidate's native camera and depth sensor."""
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
    parser.add_argument("--ticks",type=int,nargs="+",required=True)
    parser.add_argument("--width",type=int,default=960)
    parser.add_argument("--height",type=int,default=540)
    args=parser.parse_args()
    folder=args.candidate.resolve()
    args.output.mkdir(parents=True,exist_ok=True)
    sys.path.insert(0,str(folder))
    sys.argv=sys.argv[:1]
    from isaacsim import SimulationApp
    app=SimulationApp({"headless":True,"create_new_stage":False,"multi_gpu":False,"sync_loads":True,
                       "width":args.width,"height":args.height,"extra_args":["--/app/settings/persistent=false"]})
    code=1
    try:
        import numpy as np
        import omni.replicator.core as rep
        import omni.usd
        from PIL import Image
        from simulation.native_gameplay import NativeGameplay
        ctx=omni.usd.get_context()
        scene_dir=folder/"DOGWALK-Simulation"
        if not ctx.open_stage(str(scene_dir/"creek-preview/DOGWALK-Creek.usda")):raise RuntimeError("Stage open failed")
        stage=ctx.get_stage()
        stage.SetEditTarget(stage.GetSessionLayer())
        product=rep.create.render_product("/World/SceneCamera",(args.width,args.height))
        rgb=rep.AnnotatorRegistry.get_annotator("rgb")
        depth=rep.AnnotatorRegistry.get_annotator("distance_to_image_plane")
        rgb.attach(product)
        depth.attach(product)
        rows=[]
        world=None
        opener=gzip.open if args.trace.suffix==".gz" else open
        with opener(args.trace,"rt",encoding="utf-8") as stream:
            for line in stream:
                frame=json.loads(line)
                if not world:world=NativeGameplay(stage,scene_dir,folder/"data",frame)
                else:world.update(frame)
                tick=frame["tick"]
                if tick not in args.ticks:continue
                for _ in range(20):
                    rep.orchestrator.step(rt_subframes=2)
                    color=np.asarray(rgb.get_data())
                    d=np.asarray(depth.get_data()).squeeze()
                    if color.shape[:2]==(args.height,args.width) and d.shape==(args.height,args.width):
                        if (np.isfinite(d)&(d>0)&(d<160)).mean()>.002 and color[:,:,:3].std()>1:break
                else:raise RuntimeError(f"No usable RGB and depth at {tick}, shapes {color.shape} and {d.shape}")
                Image.fromarray(color[:,:,:3]).save(args.output/f"{tick}-native.png")
                np.savez_compressed(args.output/f"{tick}-depth.npz",depth_metres=d)
                valid=np.isfinite(d)&(d>0)&(d<160)
                entry={"tick":tick,"phase":frame["world"]["phase"],"pixels":[args.width,args.height],
                       "valid_depth_fraction":float(valid.mean()),"depth_range_m":[float(d[valid].min()),float(d[valid].max())]}
                rows.append(entry)
                print("DOGWALK_RTX_CAPTURE",json.dumps(entry),flush=True)
                if len(rows)==len(args.ticks):break
        if len(rows)!=len(args.ticks):raise ValueError("Some requested physics ticks were missing")
        receipt={"candidate":json.loads((folder/"candidate.json").read_text())["build_id"],
                 "renderer":"Isaac Sim RTX, native RGB and optical-axis distance in metres","input":"Recorded release state",
                 "camera":"/World/SceneCamera","frames":rows}
        (args.output/"receipt.json").write_text(json.dumps(receipt,indent=2))
        code=0
    finally:
        app.close(exit_code=code)

if __name__=="__main__":main()
