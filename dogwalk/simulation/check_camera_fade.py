"""Compare the release's foreground fade with paired RTX colour and depth passes."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def discard(depth, flip_y=False):
    height, width = depth.shape
    y, x = np.indices((height, width))
    py = height - 1 - y if flip_y else y
    matrix = np.array([[-.5, 0, -.375, .125], [.25, -.25, .375, -.125],
                       [-.3125, .1875, -.4375, .0625], [.4375, -.0625, .3125, -.1875]])
    dot = x.astype(np.float32) * np.float32(127.1) + py.astype(np.float32) * np.float32(311.7)
    noise = ((np.sin(dot) * np.float32(43758.5453123)) % 1) * 2 - 1
    threshold = matrix[py % 4, (x - py) % 4] + noise * .1
    blend = (depth - 7) / 1.5 + (abs((x + .5) / width - .5) * 3) ** 2
    return np.isfinite(depth) & (depth > 0) & (blend < threshold)


def read_image(path):
    return np.array(Image.open(path).convert("RGB"))


def error(first, second):
    return round(float(np.abs(first.astype(float) - second).mean()), 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    folder = args.build / "fade-study"
    study = json.loads((folder / "native.json").read_text())
    receipt = {"candidate": study["candidate"], "method":
               "Paired RTX renders from the same camera. For pixels with a farther background after hiding nearby source-tagged meshes, apply the original screen-space distance and dither equation to the first surface. This two-pass diagnostic does not resolve additional overlapping faded layers or restore their shadows. The second-pass estimate is separate from the delivered player and its sensor.",
               "views": {}}
    sheet = Image.new("RGB", (1416, 36 + 3 * 218), "#17232b")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("Arial.ttf", 17)
    except OSError:
        font = ImageFont.load_default(size=17)
    for i, heading in enumerate(["Released DOGWALK", "Installed Isaac scene", "Camera fade experiment"]):
        draw.text((10 + i * 472, 6), heading, fill="white", font=font)
    for idx, view in enumerate(study["views"]):
        name = view["file"]
        game = read_image(args.release / name)
        player = read_image(folder / name)
        background = read_image(folder / ("background-" + name))
        repeat = read_image(folder / ("repeat-" + name))
        with np.load(folder / (name + ".npz")) as data:
            depth, far = data["full"], data["background"]
        changed = (far > depth + .02) | ~np.isfinite(far)
        use = changed & discard(depth)
        restored = np.where(use[..., None], background, player)
        center = np.s_[148:212, 264:376]
        flipped = changed & discard(depth, flip_y=True)
        receipt["views"][name] = {
            "tagged_mesh_count": view["near_meshes_in_background_pass"],
            "selected_pixel_fraction": round(float(use.mean()), 5),
            "full_screen_rgb_mae_before_after": [error(game, player), error(game, restored)],
            "water_target_rgb_mae_before_after": [error(game[center], player[center]), error(game[center], restored[center])],
            "repeat_unchanged_camera_mae": error(player, repeat),
            "changed_fraction_if_dither_y_flipped": round(float((flipped != use).mean()), 5),
        }
        for i, pixels in enumerate([game, player, restored]):
            sheet.paste(Image.fromarray(pixels).resize((360, 202), Image.Resampling.LANCZOS), (i * 472 + 4, idx * 218 + 34))
        draw.text((3 * 472 - 107, 45 + idx * 218), name.replace("-480.png", "").replace("-", "\n"),
                  fill="#bfebe6", font=font)
    sheet.save(args.build / "camera-fade-proof.jpg", quality=94)
    (args.build / "camera-fade-proof.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt["views"], indent=2))


if __name__ == "__main__":
    main()
