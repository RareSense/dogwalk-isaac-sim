"""Measure world-space paper prompts and the pixels they produce in a native camera."""
import argparse
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image


def check(args, app):
    from pxr import Usd, UsdGeom
    from isaac_objects import Z_UP, z_up_transform
    from simulation.native_gameplay import NativeGameplay
    import omni.replicator.core as rep
    import omni.usd

    base=args.candidate/"DOGWALK-Simulation"
    stage_context=omni.usd.get_context()
    assert stage_context.open_stage(str(base/"creek-preview/DOGWALK-Creek.usda"))
    stage=stage_context.get_stage()
    stage.SetEditTarget(stage.GetSessionLayer())
    product=rep.create.render_product("/World/SceneCamera",(1280,720))
    rgb=rep.AnnotatorRegistry.get_annotator("rgb")
    rgb.attach(product)
    function=None
    if args.overlay:
        spec=importlib.util.spec_from_file_location("tested_cue_translation",args.overlay/"native_effects.py")
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        function=module.NativeEffects.emotes
    world=None
    with gzip.open(args.trace,"rt",encoding="utf-8") as stream:
        for line in stream:
            frame=json.loads(line)
            frame["camera"]["aspect"]=1280/720
            if world is None:
                world=NativeGameplay(stage,base,args.candidate/"data",frame)
                if function:
                    world.effects.assets=args.overlay
                    world.effects.emote_nodes={}
                    world.effects.emote_materials={}
            else:
                world.update(frame)
            cues=frame["effects"]["emotes"]
            if function:function(world.effects,cues)
            if frame["tick"]>=2690 and cues:break
        else:raise ValueError("No visible release prompt at the requested tick")
    def capture(name):
        for _ in range(6):rep.orchestrator.step(rt_subframes=3)
        array=np.asarray(rgb.get_data())[:,:,:3].copy()
        assert array.shape==(720,1280,3)
        Image.fromarray(array).save(args.output/(name+".png"))
        return array
    visible=capture("with-prompt")
    matrices={key:np.asarray(UsdGeom.XformCache().GetLocalToWorldTransform(data[0].GetAttr().GetPrim())).T.copy()
              for key,data in world.effects.emote_nodes.items() if key in cues}
    stage.GetPrimAtPath("/World/Gameplay/Cues").SetActive(False)
    hidden=capture("without-prompt")
    stage.GetPrimAtPath("/World/Gameplay/Cues").SetActive(True)
    change=np.max(abs(visible.astype(float)-hidden),axis=2)
    measurements=[]
    camera=np.eye(4)
    camera[:3]=np.asarray(frame["camera"]["m"]).reshape(3,4)
    scale=(1280 if frame["camera"].get("keep_width") else 720)/(2*np.tan(np.deg2rad(frame["camera"]["fov"])/2))
    for key,entry in cues.items():
        material=world.effects.emote_nodes[key][3]
        reference=z_up_transform(entry["m"])
        actual=matrices[key]
        residual=float(np.max(abs(actual-reference)))
        surface=np.array(entry["surface"]["points"])
        local_points=surface@Z_UP.T
        world_points=local_points@actual[:3,:3].T+actual[:3,3]
        positions=world_points@Z_UP
        eye=(positions-camera[:3,3])@np.linalg.inv(camera[:3,:3]).T
        pixels=np.column_stack((640+scale*eye[:,0]/-eye[:,2],360-scale*eye[:,1]/-eye[:,2]))
        x0,y0=np.maximum(np.floor(pixels.min(0)).astype(int),0)
        x1,y1=np.minimum(np.ceil(pixels.max(0)).astype(int),(1280,720))
        count=int((change[y0:y1,x0:x1]>18).sum())
        measurements.append({"source_node":key,"original_texture":entry["texture"],"bound_texture":material,
            "max_world_transform_error":residual,"projected_rectangle":[int(x0),int(y0),int(x1),int(y1)],"changed_pixels_over_18":count})
    passed=all(row["original_texture"]==row["bound_texture"] and row["max_world_transform_error"]<1e-5 and row["changed_pixels_over_18"]>100 for row in measurements)
    report={"installed_base":json.loads((args.candidate/"candidate.json").read_text())["build_id"],
        "tick":frame["tick"],"passed":passed,"measurements":measurements,"mode":"Native camera, frozen released pose, visible versus disabled cue layer"}
    if args.overlay:report["tested_overlay_sha256"]=hashlib.sha256((args.overlay/"native_effects.py").read_bytes()).hexdigest()
    (args.output/"receipt.json").write_text(json.dumps(report,indent=2))
    return passed

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("trace",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--overlay",type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    sys.path.insert(0,str(args.candidate.resolve()))
    sys.argv=sys.argv[:1]
    from isaacsim import SimulationApp
    app=SimulationApp({"headless":True,"multi_gpu":False,"create_new_stage":False,"sync_loads":True,"extra_args":["--/app/settings/persistent=false"]})
    code=1
    try:code=0 if check(args,app) else 2
    finally:app.close(exit_code=code)
