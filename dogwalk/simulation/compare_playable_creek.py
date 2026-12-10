"""Measure and illustrate a single creek material change against the frozen release views."""
import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("previous", type=Path, help="Installed build directory with native-creek or optics captures")
parser.add_argument("candidate", type=Path, help="Build directory with native-creek, crossing-original and fixed-original.json")
parser.add_argument("reference", type=Path, help="Build directory holding the frozen release optics and water masks")
parser.add_argument("--crossing-masks", type=Path, help="Frozen released-game water masks for the moving cameras")
args = parser.parse_args()
old, out, release = (p.resolve() for p in (args.previous, args.candidate, args.reference))
new = out / "native-creek"
original = out / "crossing-original"

def previous_image(name):
    captured = old / "native-creek" / name
    return captured if captured.is_file() else old / "optics" / ("player-" + name)

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def rgb(path):
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"), dtype=np.int16)

def mask_for(stem):
    folder = release / "water-masks"
    delta = (rgb(folder / (stem + "-light.png")) - rgb(folder / (stem + "-dark.png"))).mean(axis=2) > 100
    return np.asarray(Image.fromarray((delta * 255).astype("uint8")).filter(ImageFilter.MinFilter(9))) > 0

def compare_water(target, source):
    return dict(mean_absolute_rgb=float(abs(target-source).mean()),
                p05=np.percentile(target, 5, axis=0).tolist(), median=np.median(target, axis=0).tolist(),
                p95=np.percentile(target, 95, axis=0).tolist())

fixed = load(out / "fixed-original.json")
moving = load(original / "original.json")
nat = load(new / "native.json")
install = load(out / "installation.json")
assert nat["candidate"] == install["build"] == load(out/"candidate.json")["build_id"]
assert len(fixed["views"]) == 18 and len(moving["views"]) == 72
static_optics = []
for v in fixed["views"]:
    stem = Path(v["file"]).stem
    mask = mask_for(stem)
    source = rgb(release / "optics" / ("original-" + v["file"]))
    previous = rgb(previous_image(v["file"]))
    current = rgb(new / v["file"])
    row = dict(file=v["file"], site=v["site"], view=v["view"], ticks=v["ticks"], water_pixels=int(mask.sum()),
               previous_full_frame_error=float(abs(previous-source).mean()), current_full_frame_error=float(abs(current-source).mean()))
    if mask.sum() >= 1000:
        row.update(previous=compare_water(previous[mask],source[mask]), current=compare_water(current[mask],source[mask]),
                   original=compare_water(source[mask],source[mask]))
    else:
        row["exclusion"] = "Fewer than 1,000 unoccluded water pixels after erosion. Image retained for scene comparison."
    static_optics.append(row)

def score(rows):
    valid = [x for x in rows if "current" in x]
    if not valid:
        return dict(scorable=0,total=len(rows))
    before = np.array([x["previous"]["mean_absolute_rgb"] for x in valid])
    after = np.array([x["current"]["mean_absolute_rgb"] for x in valid])
    return dict(scorable=len(valid), total=len(rows), improved=int((after<before).sum()), previous=float(before.mean()),
                current=float(after.mean()), reduction_percent=float(100*(1-after.mean()/before.mean())))

scores = {loc:score([r for r in static_optics if r["view"]!="bridge" and r["site"]==loc]) for loc in ("east","south","west")}
banks = score([r for r in static_optics if r["view"]!="bridge"])
bridges = score([r for r in static_optics if r["view"]=="bridge"])
def compare_contacts(native, game):
    lookup = {(r["site"],r["probe"],r.get("from_height",3.),r["kind"]):r for r in game}
    rows = []
    for p in native:
        key = (p["site"],p["probe"],p["from_height"])
        ref = lookup.get((*key,"solid")) or lookup[(*key,"game-solid")]
        original_height = ref.get("point",[None,None,None])[1]
        contact = p["hits"][0] if p["hits"] else {}
        height = contact.get("z")
        row = dict(site=key[0], probe=key[1], from_height=key[2], original_height=original_height,
                   original_collider=ref.get("collider"), isaac_height=height, isaac_collider=contact.get("path"))
        if original_height is not None and height is not None:
            row["error_m"] = abs(original_height - height)
        environment_hit = next((hit for hit in p["hits"] if hit["path"].startswith(("/World/Environment/", "/World/Ground/"))), None)
        if environment_hit and original_height is not None:
            row["first_environment_height_error_m"] = abs(environment_hit["z"] - original_height)
        row["matches_1mm"] = row.get("error_m", float("inf")) <= .001 or (original_height is None and height is None)
        rows.append(row)
    return rows
fixed_physics=compare_contacts(nat["contacts"],fixed["contacts"])
walk_physics=compare_contacts(nat["crossing_contacts"],moving["contacts"])
def contact_summary(rows):
    return dict(queries=len(rows), matched_first_hits=sum(x["matches_1mm"] for x in rows),
                largest_error_m=max((x.get("error_m",0) for x in rows),default=0),
                differences=[x for x in rows if not x["matches_1mm"]])
bridge_rows = [r for r in walk_physics if r["probe"].startswith("cross-")]
bridge_phys = {str(h):contact_summary([r for r in bridge_rows if r["from_height"]==h]) for h in (1.,3.)}
walk_banks = {str(h):contact_summary([r for r in walk_physics if r["probe"].startswith("bank-") and r["from_height"]==h]) for h in (1.,3.)}
motion_by_name = {r["file"]:r for r in nat["views"]}
for v in moving["views"]:
    assert abs(motion_by_name[v["file"]]["creek_v"]-v["creek_v"])<1e-7
all_bodies=[r for r in moving["contacts"] if r["probe"]=="bank-a" and r["site"]=="south" and r["kind"]=="all-bodies"]
result=dict(candidate=nat["candidate"], previous=old.name, reused_package_members=install["reused_files"],
            comparison="Released DOGWALK 1.0.4 and the installed Isaac player camera, both on the Windows RTX 4070 Laptop. Fixed source masks use the two-colour released geometry, eroded four pixels; scores average per-view RGB absolute errors on 0–255.",
            criteria="world-04-criteria.json", material_inputs=nat["inputs"], cadence=nat["flow"],
            bank_water=banks, by_reach=scores, bridge_water=bridges, static_views=static_optics,
            static_ground=contact_summary(fixed_physics), crossing_ground=bridge_phys, bank_ground=walk_banks,
            first_environment_hit_on_crossing=dict(queries=len(bridge_rows),
                matched_1mm=sum(r.get("first_environment_height_error_m", float("inf")) <= .001 for r in bridge_rows)),
            released_south_bank_all_bodies=all_bodies, fixed_contacts=fixed_physics, crossing_contacts=walk_physics,
            sampling=dict(fixed_poses=9,fixed_images=18,moving_frames=len(moving["views"]),frames_per_second=10,
                          moving_paths=3,moving_water_clock_matches=len(moving["views"]), moving_source="crossing-original/original.json",
                          native_measurements="native-creek/native.json", fixed_source="fixed-original.json", frozen_masks=f"../{release.name}/water-masks", previous_capture_build=old.name))
(out/"world-04.json").write_text(json.dumps(result,indent=2)+"\n")

if args.crossing_masks:
    moving_scores = []
    for view in moving["views"]:
        name = view["file"]
        with Image.open(args.crossing_masks / name) as mask_image:
            mask = np.array(mask_image, dtype=bool)
        count = int(mask.sum())
        row = dict(file=name, site=view["site"], ticks=view["ticks"], water_pixels=count)
        if count >= 1000:
            source = rgb(original / name)[mask]
            row["previous"] = compare_water(rgb(previous_image(name))[mask], source)
            row["current"] = compare_water(rgb(new / name)[mask], source)
        else:
            row["exclusion"] = "Fewer than 1,000 directly visible water pixels."
        moving_scores.append(row)
    compared = dict(summary=score(moving_scores), views=moving_scores,
                    by_reach={site:score([v for v in moving_scores if v["site"] == site]) for site in scores},
                    target=next(v for v in moving_scores if v["file"] == "south-walk-08.png"))
    (out/"moving-water.json").write_text(json.dumps(compared, indent=2)+"\n")

if (new/"bank-clearance.json").is_file():
    observed = load(new/"bank-clearance.json")
    reference = load(out/"bank-reference.json")
    bodies = []
    for row in observed["samples"]:
        solid_hits = [h["path"] for h in row["hits"] if not h["trigger"]]
        original_rock = any("stone_plateau_001_007" in path for path in row["source_hits"])
        native_rock = any("stone_plateau_001_007" in path for path in solid_hits)
        bodies.append(dict(actor=row["actor"], index=row["index"], original_blocked=bool(row["source_hits"]),
                           isaac_blocked=bool(solid_hits), original_rock=original_rock, isaac_rock=native_rock,
                           agrees=original_rock == native_rock and bool(row["source_hits"]) == bool(solid_hits)))
    modes = {(r["height"],r["hit_from_inside"]):r for r in reference["vertical"]}
    rays = []
    for row in observed["vertical"]:
        origin = row["source"]["origin"][1]
        # PhysX includes zero-distance initial overlaps. The Godot reference records
        # both settings explicitly, including the name of the containing body.
        for inside in (False, True):
            original_hit = modes[row["start"],inside]
            hits = [hit for hit in row["hits"] if inside or abs(origin-hit["height"]) > 1e-5]
            height = hits[0]["height"] if hits else None
            original_height = original_hit.get("height_hit")
            error = abs(height-original_height) if height is not None and original_height is not None else None
            rays.append(dict(start_height=row["start"], include_initial_overlap=inside, original=original_height,
                             isaac=height, error_m=error, agrees_1mm=error <= .001 if error is not None else height == original_height))
    actors = {actor:dict(total=sum(r["actor"]==actor for r in bodies),
                         matched=sum(r["actor"]==actor and r["agrees"] for r in bodies),
                         first_original_block=next((r["index"] for r in bodies if r["actor"]==actor and r["original_blocked"]),None),
                         first_isaac_block=next((r["index"] for r in bodies if r["actor"]==actor and r["isaac_blocked"]),None))
              for actor in ("Chocomel","Pinda","Rover")}
    clearance = dict(build=nat["candidate"], actors=actors, matched=sum(r["agrees"] for r in bodies),
                     body_samples=len(bodies), vertical_matches=sum(r["agrees_1mm"] for r in rays), vertical_samples=len(rays),
                     max_vertical_error_m=max(r["error_m"] for r in rays if r["error_m"] is not None), rays=rays, placements=bodies,
                     scope="Overlaps on the 21-point south-bank approach, using the released dog sphere and child capsule and the rover wheel-and-body envelope. No controller or policy was driven.",
                     raw_physx="native-creek/bank-clearance.json", released="bank-reference.json")
    previous_contacts = out / "previous-bank-clearance.json"
    if previous_contacts.is_file():
        before = load(previous_contacts)
        prior_by_pose = {(r["actor"],r["index"]):r for r in before["samples"]}
        for entry in bodies:
            old_pose = prior_by_pose[entry["actor"],entry["index"]]
            old_hits = [hit["path"] for hit in old_pose["hits"] if not hit["trigger"]]
            entry["previous_blocked"] = bool(old_hits)
            entry["previous_agreed"] = (bool(old_hits) == entry["original_blocked"] and
                any("stone_plateau_001_007" in path for path in old_hits) == entry["original_rock"])
        for actor, info in actors.items():
            info["previous_matched"] = sum(r["previous_agreed"] for r in bodies if r["actor"] == actor)
        clearance["previous_build"] = before["build"]
        clearance["previous_matched"] = sum(r["previous_agreed"] for r in bodies)
    (out/"south-bank-clearance.json").write_text(json.dumps(clearance, indent=2)+"\n")
def label_font(size):
    for face in ("Helvetica Neue.ttc", "/System/Library/Fonts/HelveticaNeue.ttc", "DejaVuSans.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(face, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)

font, small = label_font(23), label_font(17)
ink="#eef2f1"; background="#192128"
canvas=Image.new("RGB",(1296,880),background); draw=ImageDraw.Draw(canvas)
draw.text((12,10),"DOGWALK creek  |  Same camera and water phase",fill=ink,font=font)
for i,label in enumerate(("Released game","Previous Isaac build","Updated Isaac build")):
    draw.text((12+432*i,47),label,fill="#aadad9",font=font)
for j,(site,view) in enumerate((("east","bank-b"),("south","bank-b"),("west","bank-a"))):
    filename=f"{site}-{view}-480.png"; y=85+j*262
    draw.text((12,y),site.title()+" creek",fill=ink,font=small)
    for i,path in enumerate((release/"optics"/("original-"+filename),previous_image(filename),new/filename)):
        im=Image.open(path).convert("RGB").resize((424,238),Image.Resampling.LANCZOS)
        canvas.paste(im,(4+i*432,y+22))
canvas.save(out/"creek-before-after.jpg",quality=94)

movie=out/"creek-crossings.mp4"
process=subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s","1280x422","-r","10",
                          "-i","pipe:0","-an","-c:v","libx264","-preset","fast","-crf","17","-pix_fmt","yuv420p",
                          "-movflags","+faststart",str(movie)],stdin=subprocess.PIPE)
for v in moving["views"]:
    frame=Image.new("RGB",(1280,422),background);d=ImageDraw.Draw(frame)
    d.text((10,6),"Released DOGWALK",font=font,fill=ink)
    d.text((650,6),"Isaac Sim   ·   "+out.name,font=font,fill="#aadad9")
    frame.paste(Image.open(original/v["file"]).convert("RGB"),(0,34))
    frame.paste(Image.open(new/v["file"]).convert("RGB"),(640,34))
    d.text((10,397),f"{v['site'].title()} creek bridge     |     Same camera and release tick {v['ticks']}     |     RTX 4070 Laptop",font=small,fill=ink)
    process.stdin.write(frame.tobytes())
process.stdin.close()
if process.wait():
    raise RuntimeError("ffmpeg did not finish writing the crossing comparison")
print("water",banks,bridges,scores)
print("Ground matches per starting height", {k:(v["matched_first_hits"],v["queries"]) for k,v in bridge_phys.items()})
