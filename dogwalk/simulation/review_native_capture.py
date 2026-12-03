"""Verify a captured native DOGWALK walk and present the same-tick comparison."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def distribution(values):
    values=np.asarray(values,dtype=float)
    return {label:float(q) for label,q in zip(("median","p95","max"),np.percentile(values,[50,95,100]))}

def label_font(size):
    for family in ("Arial.ttf","segoeui.ttf","DejaVuSans.ttf"):
        try:return ImageFont.truetype(family,size)
        except OSError:pass
    return ImageFont.load_default()

def review(run, output):
    rows=[json.loads(line) for line in (run/"native.jsonl").open(encoding="utf-8-sig") if line.strip()]
    assert rows and len({row["build"] for row in rows})==1
    assert all(b["tick"]>a["tick"] for a,b in zip(rows,rows[1:]))
    assert all(row["tick"]==row["game_tick"] for row in rows)
    complete=(run/"native-result.json").is_file()
    walk=read(run/"walking.json") if (run/"walking.json").exists() else {}
    native=read(run/"native-result.json") if complete else {}
    if native:assert native["build"]==rows[0]["build"]
    report={"candidate":rows[0]["build"],"complete":complete,"native_exit":native.get("exit"),
            "walk":{k:walk[k] for k in ("route","success","reason","checkpoints","elapsed_game_s","credit_slides_seen","credit_slides_in_release","credit_slide_order","returned_to_title","next_new_game_started","last_video_position_s","pause_held") if k in walk},
            "recorded_ticks":[rows[0]["tick"],rows[-1]["tick"]],"samples":len(rows),
            "phases":list(dict.fromkeys(row["phase"] for row in rows)),
            "native_camera_depth":distribution([r["valid_depth_fraction"] for r in rows]),
            "independent_camera_depth":distribution([r["review_camera_depth_fraction"] for r in rows]),
            "animal_count_range":[min(r["connected_animals"] for r in rows),max(r["connected_animals"] for r in rows)]}
    for key in ("valid_depth_fraction","review_camera_depth_fraction"):
        report[key+"_positive_samples"]=sum(r[key]>0 for r in rows)
    report["item_histories"]={}
    for k in rows[0]["items"]:
        changes=[]
        for r in rows:
            value=r["items"][k]
            if not changes or value!=changes[-1]:changes.append(value)
        report["item_histories"][k]=changes
    candidates=[]
    for r in rows:
        name=r.get("images")
        if not name:continue
        source=run/(name+"-source.png")
        player=run/(name+"-player.png")
        if source.is_file() and player.is_file() and source.stat().st_size and player.stat().st_size:
            candidates.append((r,source,player))
    targets=[("Title",lambda r:r["phase"]=="INTRO" and r["tick"]<650),
             ("Opening",lambda r:r["phase"]=="INTRO" and r["items"]["branch"]==1 and not r["paused"]),
             ("Walking",lambda r:r["phase"]=="GAMEPLAY" and r["items"]["branch"]==2 and r["items"]["tennis_ball"]==0),
             ("Pond or collection",lambda r:r["phase"]=="GAMEPLAY" and r["items"]["traffic_cone"]==1),
             ("Ending",lambda r:r["phase"]=="ENDING")]
    chosen=[]
    for label,condition in targets:
        found=next((row for row in candidates if condition(row[0])),None)
        if found:chosen.append((label,*found))
    pairs=[]
    if chosen:
        width,height=720,405
        canvas=Image.new("RGB",(width*2+36,55+len(chosen)*(height+33)),"#20292c")
        draw=ImageDraw.Draw(canvas)
        for x,title in [(10,"DOGWALK v1.0.4"),(width+25,"Isaac Sim  |  Native scene")]:
            draw.text((x,12),title,fill="white",font=label_font(25))
        for i,(label,row,a,b) in enumerate(chosen):
            y=55+i*(height+33)
            left=np.asarray(Image.open(a).convert("RGB"),dtype=np.float32)
            right=np.asarray(Image.open(b).convert("RGB"),dtype=np.float32)
            assert left.shape==right.shape
            for x,im in [(10,left),(width+25,right)]:
                canvas.paste(Image.fromarray(im.astype(np.uint8)).resize((width,height),Image.Resampling.LANCZOS),(x,y))
            draw.text((10,y+height+3),f'{label}   ·   source tick {row["tick"]}   ·   {row["tick"]/60:.2f} game seconds',fill="#e3eeeb",font=label_font(16))
            pairs.append({"phase":row["phase"],"tick":row["tick"],"source":a.name,"native_player":b.name,
                          "size":list(left.shape[1::-1]),"mean_absolute_rgb_error_0_255":float(np.abs(left-right).mean())})
        canvas.save(output.with_suffix(".jpg"),quality=94)
    report["matched_images"]=pairs
    if (run/"recording.json").exists():report["recording"]=read(run/"recording.json")
    if (run/"presentation.csv").exists():
        with (run/"presentation.csv").open() as f:stamp=[float(r["wall_seconds"]) for r in csv.DictReader(f)]
        if len(stamp)>1:report["presentation_intervals_ms"]=distribution(np.diff(stamp)*1000)
    if (run/"gpu.csv").is_file():
        with (run/"gpu.csv").open(encoding="utf-8-sig") as f:stats=list(csv.DictReader(f,skipinitialspace=True))
        if stats:
            report["gpu"]={k:distribution([float(x[k]) for x in stats]) for k in ("utilization_percent","vram_MiB","gpu_watts") if k in stats[0]}
    if (run/"comparison.json").exists():
        cmp=read(run/"comparison.json")
        report["moving_comparison"]={"exit":cmp["exit"],"frames":len(cmp["ticks"]),"tick_range":cmp["ticks"][::max(1,len(cmp["ticks"])-1)],"consecutive_three_tick_samples":bool(cmp["ticks"]) and all(b-a==3 for a,b in zip(cmp["ticks"],cmp["ticks"][1:]))}
    report["raw_tick_log_sha256"]=hashlib.sha256((run/"native.jsonl").read_bytes()).hexdigest()
    output.write_text(json.dumps(report,indent=2)+"\n")
    print(output,"ticks",report["recorded_ticks"],"pairs",len(pairs),"complete",complete)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    review(args.run,args.output)
