"""Compare independent official game captures against the playable Isaac scene."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("official", type=Path)
    parser.add_argument("isaac", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    width, height = 584, 328
    canvas = Image.new("RGB", (width*2+44, (height+40)*3+66), "#202327")
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default(size=21)
    small = ImageFont.load_default(size=16)
    draw.text((14,12), "Original DOGWALK on official Godot 4.4", font=font, fill="white")
    draw.text((width+28,12), "DOGWALK inside Isaac Sim", font=font, fill="white")
    metrics = {}
    for row, (label, title) in enumerate((("menu","Title screen"),("wake","Waking up"),("walk","Walking with the child"))):
        images, poses = [], []
        for col, folder in enumerate((args.official,args.isaac)):
            file = folder / ("compare-" + label)
            im = Image.open(file.with_suffix(".png")).convert("RGB")
            images.append(np.array(im, dtype=np.float32))
            poses.append(json.loads(file.with_suffix(".json").read_text()))
            canvas.paste(im.resize((width,height),Image.Resampling.LANCZOS), (14+col*(width+14), 46+row*(height+40)))
        if images[0].shape != images[1].shape:
            raise ValueError("Different raster resolutions at " + label)
        a,b = images
        delta = np.abs(a-b)
        metrics[label] = {"size":[a.shape[1],a.shape[0]], "camera":poses[0]["camera"],
            "same_camera":poses[0]["camera"]==poses[1]["camera"], "same_phase":poses[0]["phase"]==poses[1]["phase"],
            "sample_time_s":[x["game_time"] for x in poses],"eye_offset_m":float(np.linalg.norm(np.subtract(poses[0]["eye"],poses[1]["eye"]))),
            "mean_abs_rgb_difference_0_255":float(delta.mean()), "rgb_correlation":float(np.corrcoef(a.ravel(),b.ravel())[0,1]),
            "percent_pixels_within_3_levels_per_channel":round(float(100*(delta.max(axis=2)<=3).mean()),3)}
        draw.text((14,51+height+row*(height+40)), title, font=small, fill="#d4d9db")
    canvas.save(args.output.with_suffix(".jpg"), quality=92)
    args.output.with_suffix(".json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(json.dumps(metrics,indent=2))


if __name__ == "__main__":
    main()
