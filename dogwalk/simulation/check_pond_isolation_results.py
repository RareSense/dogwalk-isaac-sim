"""Identify which rendered components change the dark patch visible in the paired run."""
import argparse
import json
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def clip_image(path,tick,reference=False):
    frame=(tick-3960)//3
    x=0 if reference else 960
    filters=f"select=eq(n\\,{frame}),crop=960:540:{x}:40"
    cmd=["ffmpeg","-v","error","-i",str(path),"-vf",filters,"-frames:v","1","-f","rawvideo","-pix_fmt","rgb24","-"]
    pixels=subprocess.check_output(cmd)
    assert len(pixels)==960*540*3
    return np.frombuffer(pixels,dtype=np.uint8).reshape(540,960,3)


def reference_sequence(path):
    pixels=subprocess.check_output(["ffmpeg","-v","error","-i",str(path),"-vf","crop=960:540:0:40,scale=192:108",
                                    "-f","rawvideo","-pix_fmt","rgb24","-"])
    return np.frombuffer(pixels,dtype=np.uint8).reshape(-1,108,192,3).astype(np.float32)


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("folder",type=Path)
    args=ap.parse_args();d=args.folder;study=d/"pond-isolation";fact=json.loads((study/"isolation.json").read_text())
    tick=int(fact["tick"]);assert tick==4164
    region=(263,421,326,469);crop=(211,364,452,503);x0,y0,x1,y1=region
    roi=np.s_[y0:y1,x0:x1]
    def rgb(a):return a.astype(np.float32)
    def delta(a,b):return round(float(np.abs(rgb(a)-rgb(b)).mean()),4)
    def level(a):return round(float(a.mean()),4)
    def still(name):return np.asarray(Image.open(study/(name+".png")).convert("RGB"))
    baseline=still("complete");z=np.load(study/"complete.npz")["depth"][roi]
    variants={}
    for name in ["repeat",*fact["variants"],"restored"]:
        frozen=still(name);depth=np.load(study/(name+".npz"))["depth"][roi]
        valid=np.isfinite(z)&np.isfinite(depth)
        variants[name]={"patch_rgb_change":delta(baseline[roi],frozen[roi]),"patch_mean_rgb":level(frozen[roi]),
                        "fraction_of_depth_pixels_changing_over_1cm":round(float((np.abs(depth[valid]-z[valid])>.01).mean()),5)}
    files={"installed":d/"comparison.mp4","previous":d/"pond-prior.mp4","without_streak":d/"pond-no-streak.mp4"}
    if (d/"pond-seeded.json").exists():files["seeded"]=d/"pond-seeded.mp4"
    if (d/"pond-ribbon.json").exists():files["ribbon"]=d/"pond-ribbon.mp4"
    sequences={key:reference_sequence(f) for key,f in files.items()}
    baseline_id=(tick-3960)//3
    # The stock opening sometimes lasts 87 more ticks in a separate run.
    # Pair runs with the closest released-game image, independently of all RTX pixels.
    times={key:3960+3*int(np.argmin(np.abs(frames-sequences["installed"][baseline_id]).mean((1,2,3)))) for key,frames in sequences.items()}
    pictures={k:clip_image(f,times[k]) for k,f in files.items()}
    references={k:clip_image(f,times[k],True) for k,f in files.items()}
    comparisons={}
    for key,img in pictures.items():
        comparisons[key]={"source_tick":times[key],"patch_mean_rgb":level(img[roi]),"patch_difference_from_released_game":delta(img[roi],references[key][roi]),
                          "patch_change_from_installed":delta(img[roi],pictures["installed"][roi]),
                          "original_image_difference_from_installed_run":delta(references[key],references["installed"])}
    views=[("Released game",references["installed"]),("New build in motion",pictures["installed"]),
           ("Previous build in motion",pictures["previous"]),("Mark hidden in motion",pictures["without_streak"]),
           ("Seeded curve in motion",pictures["seeded"]) if "seeded" in pictures else ("Original at matched hide trial",references["without_streak"]),
           ("Mesh ribbon in motion",pictures["ribbon"]) if "ribbon" in pictures else ("Original at matched earlier trial",references["previous"])]
    w,h=crop[2]-crop[0],crop[3]-crop[1]
    board=Image.new("RGB",(w*3,2*(h+30)+40),"#172028");draw=ImageDraw.Draw(board)
    font=ImageFont.load_default(size=15);draw.text((6,6),"DOGWALK  /  Pond comparison at source tick 4,164",font=font,fill="white")
    for i,(name,img) in enumerate(views):
        x=(i%3)*w;y=38+(i//3)*(h+30)
        draw.text((x+4,y+2),name,font=font,fill="white")
        board.paste(Image.fromarray(img).crop(crop),(x,y+25))
    board.save(d/"pond-isolation.jpg",quality=96)
    result={"candidate":fact["candidate"],"tick":tick,"full_frame_size":[960,540],"measured_patch":region,"frozen":variants,
            "in_motion":comparisons,"source_ice_points_in_fixed_fixture":fact["ice_points"],
            "frozen_mean_rgb":level(baseline[roi]),"frozen_vs_live_rgb_difference":delta(baseline[roi],pictures["installed"][roi]),
            "controls":"All moving trials used the original controls. Independently match the released image in each run before inspecting the native half. The offline headless fixture reported aspect ratio 1.0 and framed the child differently from the widescreen player. Its frozen deltas cannot identify the live patch. The active native camera is measured separately."}
    (d/"pond-isolation.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))


if __name__=="__main__":main()
