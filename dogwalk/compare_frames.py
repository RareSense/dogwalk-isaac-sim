"""Compare two native gameplay draws from the same simulation step."""

import argparse
import json
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def font(size):
    for filename in ("/System/Library/Fonts/Supplemental/Arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(filename, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def compare(visible_path, camera_path):
    folder = visible_path.parent
    visible = Image.open(visible_path).convert("RGB")
    stock = Image.open(visible_path.with_name(visible_path.stem + "-game.png")).convert("RGB")
    camera = json.loads(camera_path.read_text())
    if stock.size != visible.size or not all(camera[name] for name in ("dog_in_view","child_in_view","rover_in_view")):
        raise ValueError("The visual check requires the same viewport and all three subjects in frame.")
    delta = np.abs(np.array(visible, dtype=np.int16) - np.array(stock, dtype=np.int16))
    x, y = camera["rover_screen_xy"]
    xx = np.arange(visible.width)[None, :]
    yy = np.arange(visible.height)[:, None]
    # A fixed window around the projected rover includes the shadow beneath it.
    in_window = (np.abs(xx-x) <= 95) & (np.abs(yy-y) <= 90)
    outside = delta[~in_window]
    if delta[in_window].max() < 10:
        raise ValueError("The two views do not show a visible rover difference.")
    metrics = {"version": camera["project_version"], "solver": camera.get("solver",""),
               "camera": camera["camera"], "image_size": list(visible.size),
               "rover_exclusion_half_size_px": [95,90], "outside_pixels": len(outside),
               "outside_identical_rgb_percent": round(100*np.all(outside == 0, axis=1).mean(), 5),
               "outside_max_channel_difference_8bit": int(outside.max()),
               "outside_mean_absolute_channel_difference_8bit": round(float(outside.mean()), 7)}
    (folder / "visual-check.json").write_text(json.dumps(metrics, indent=2) + "\n")
    width = 900
    height = round(width * visible.height / visible.width)
    sheet = Image.new("RGB", (2*width + 6, height + 83), "#f5f2e9")
    draw = ImageDraw.Draw(sheet)
    for i, (view, name) in enumerate(((stock, "DOGWALK"), (visible, "DOGWALK with the rover"))):
        left = i*(width+6)
        draw.text((left+18, 10), name, font=font(24), fill="#242b31")
        sheet.paste(view.resize((width,height), Image.Resampling.LANCZOS), (left,44))
    draw.text((18,height+54), "Gameplay camera, same simulation step     (CC) Blender Foundation | studio.blender.org/dogwalk",
              font=font(17), fill="#414852")
    sheet.save(folder / "gameplay-comparison.jpg", quality=95)
    print(json.dumps(metrics))


def compare_gate(report):
    captures = json.loads(report.read_text())["rover_camera"]
    folder = report.parent
    panels = [("closed", "Gate closed"), ("open", "Gate open")]
    sheet = Image.new("RGB", (1304, 466), "#f5f2e9")
    draw = ImageDraw.Draw(sheet)
    offsets = [captures[phase]["rover_gate_offset_m"] for phase, _ in panels]
    if abs(offsets[0] - offsets[1]) > .05:
        raise ValueError("The rover moved between the two gate exposures.")
    for index, (phase, title) in enumerate(panels):
        left = 8 + index * 648
        sample = captures[phase]
        source = Image.open(folder / sample["file"]).convert("RGB")
        if source.size != (640, 360):
            raise ValueError("Expected native rover camera resolution.")
        draw.text((left + 4, 8), title, font=font(25), fill="#202a31")
        sheet.paste(source, (left, 44))
        distance, _ = sample["five_range_beams"][2]
        reading = "No return within 8 m" if distance is None else f"{distance:.3f} m"
        draw.text((left + 4, 413), "Forward range   " + reading, font=font(20), fill="#202a31")
    draw.text((12, 445), "Rover camera in DOGWALK   ·   (CC) Blender Foundation | studio.blender.org/dogwalk",
              font=font(14), fill="#414852")
    sheet.save(folder / "DOGWALK-rover-gate.jpg", quality=95)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("visible", type=Path, nargs="?")
    parser.add_argument("camera", type=Path, nargs="?")
    parser.add_argument("--gate", type=Path, metavar="QUEST_REPORT")
    opts = parser.parse_args()
    if opts.gate:
        compare_gate(opts.gate)
    elif opts.visible and opts.camera:
        compare(opts.visible, opts.camera)
    else:
        parser.error("Supply the visible image and camera report, or --gate and its quest report.")
