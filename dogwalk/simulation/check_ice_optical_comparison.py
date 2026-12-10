"""Measure the trail's isolated effect on the original and Isaac camera images."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pxr import Usd, UsdShade


def read_image(folder, name):
    return np.array(Image.open(folder / (name + ".png")).convert("RGB"), dtype=np.float32)


def trail_mask(profile, width, height):
    camera = np.array(profile["camera"]["m"]).reshape(3, 4)
    focal = height / (2 * np.tan(np.deg2rad(profile["camera"]["fov_y"] / 2)))
    mask = Image.new("1", (width, height))
    draw = ImageDraw.Draw(mask)
    for line in profile["lines"]:
        pts = np.array([v["point"] for v in line["points"]])
        eye = (pts - camera[:, 3]) @ camera[:, :3]
        assert (eye[:, 2] < 0).all()
        px = width / 2 + focal * eye[:, 0] / -eye[:, 2]
        py = height / 2 - focal * eye[:, 1] / -eye[:, 2]
        # Use the original maximum width throughout. This keeps a constant
        # native line from getting a free pass where the release tapers out.
        diameter = max(v["width_m"] for v in line["points"])
        stroke = int(np.ceil(focal * diameter / min(-eye[:, 2]))) + 4
        draw.line(list(zip(px, py)), fill=1, width=stroke)
    return mask


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path)
    parser.add_argument("native", type=Path)
    args = parser.parse_args()
    src, sim = args.game, args.native
    profile = json.loads((src / "line-material.json").read_text())
    native = json.loads((sim / "native-profile.json").read_text())
    height, width = read_image(src, "with").shape[:2]
    mask=trail_mask(profile,width,height)
    roi = np.asarray(mask)
    x0, y0, x1, y1 = mask.getbbox()
    box = (max(0,x0-18), max(0,y0-18), min(width,x1+18), min(height,y1+18))
    cases = [
        ("Released DOGWALK", src, "with", "repeat"),
        ("Installed Isaac scene", sim, "native", "native-repeat"),
        ("Tapered native curves", sim, "profile-curves", "profile-curves-repeat"),
        ("Camera-facing ribbon", sim, "profile-ribbon", "profile-ribbon-repeat"),
    ]
    font = ImageFont.load_default(size=16)
    board = Image.new("RGB", (box[2]-box[0], 54 + len(cases)*(box[3]-box[1]+28)), "#172028")
    pen = ImageDraw.Draw(board)
    pen.text((7,5),"DOGWALK  /  Frozen skating trail",font=font,fill="white")
    pen.text((7,28),"Same 24 points and camera, cropped to trail",font=ImageFont.load_default(size=13),fill="#d6dce3")
    metrics = {}
    reference_effect = None
    for i, (name, folder, on, repeated) in enumerate(cases):
        first, second = read_image(folder,on), read_image(folder,repeated)
        off, off2 = read_image(folder,"without"), read_image(folder,"without-repeat")
        effect = ((first + second) - (off + off2)) / 2
        if reference_effect is None:
            reference_effect = effect
        mean = lambda array: round(float(np.mean(array[roi])), 5)
        pixel_strength = np.max(np.abs(effect),axis=2)
        metrics[name] = {
            "trail_mean_abs_rgb_counts":mean(np.abs(effect)),
            "unchanged_on_mean_abs_rgb_counts":mean(np.abs(first-second)),
            "unchanged_off_mean_abs_rgb_counts":mean(np.abs(off-off2)),
            "difference_from_release_trail_mean_abs_rgb_counts":mean(np.abs(effect-reference_effect)),
            "pixels_at_least_one_count":int(np.count_nonzero((pixel_strength>=1)&roi)),
            "pixels_at_least_four_counts":int(np.count_nonzero((pixel_strength>=4)&roi)),
            "max_rgb_count_in_trail":float(pixel_strength[roi].max()),
        }
        y = 54+i*(box[3]-box[1]+28)
        pen.text((7,y+2),name,font=font,fill="white")
        board.paste(Image.fromarray(first.astype(np.uint8)).crop(box),(0,y+26))
    usd = Usd.Stage.Open(str(sim/"ice-ribbon.usda"))
    prim = usd.GetPrimAtPath("/World/IceProfileStudy/Ribbon")
    material, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
    assert material and str(material.GetPath()) == "/World/IceProfileStudy/Material"
    board.save(sim.parent/"ice-profile-comparison.jpg",quality=96)
    result={"candidate":native["candidate"],"original_tick":profile["tick"],"camera":profile["camera"],
            "install_changed":False,"source_geometry":profile["optical_fixture"],"reference_points":native["release_points"],
            "region_pixels":int(roi.sum()),"rgb_range":[0,255],"cases":metrics,
            "method":"Mean of two frozen exposures with the trail minus mean of two without it. Same projected mask for each case. Whole-scene lighting differs. The ribbon is oriented for this camera only.",
            "material_binding_verified":str(material.GetPath())}
    (sim.parent/"ice-profile-comparison.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(metrics,indent=2))


if __name__ == "__main__":
    main()
