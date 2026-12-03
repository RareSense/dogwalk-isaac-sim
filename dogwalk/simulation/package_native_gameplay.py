"""Assemble the native DOGWALK player with the pinned game, stage and live controllers."""
import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
BUILD=ROOT/"build"
DATA=BUILD/"native-gameplay-resources"
PACKAGE=BUILD/"DOGWALK-native-gameplay-Windows.zip"
REFERENCE_SHA="080dc628cf641d7ec12fdd6fc9e20a1a11add647a0a0afdcf3b442365fb79af9"

def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def sprite_atlas(name,multiply=False):
    original=np.array(Image.open(ROOT/".source/assets/textures/fx"/name).convert("RGBA"))
    if multiply:
        # The game's footprint shader multiplies the snow by the printed colour.
        # Factor out white so the painted edges never replace a patch of snow.
        rgb=original[:,:,:3].astype(np.float32)/255.
        linear=np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)
        mask=1.-linear.min(axis=2)
        ink=(linear-1.+mask[:,:,None])/np.maximum(mask[:,:,None],1e-6)
        ink=np.clip(ink,0,1)
        ink=np.where(ink<=.0031308,12.92*ink,1.055*ink**(1/2.4)-.055)
        original[:,:,:3]=np.rint(255*ink).astype(np.uint8)
        original[:,:,3]=np.rint(mask*original[:,:,3]).astype(np.uint8)
    h,w=original.shape[:2]
    atlas=Image.new("RGBA",(w*4,h*2))
    for level in range(8):
        tile=original.copy()
        tile[:,:,3]=np.rint(original[:,:,3].astype(np.float32)*(level/7)).astype(np.uint8)
        atlas.paste(Image.fromarray(tile),((level%4)*w,(level//4)*h))
    atlas.save(DATA/name)

def prepare():
    if __package__:
        from .pond_material import write_layer
    else:
        from pond_material import write_layer
    scene_folder=BUILD/"native-scene"
    write_layer(scene_folder/"creek-preview/DOGWALK-Creek.usda",scene_folder/"pond-preview/DOGWALK-World.usda")
    DATA.mkdir(exist_ok=True)
    for png in ("snow_particles.png","snow_particles_inner_trail.png","snow_particles_outer_trail.png"):
        sprite_atlas(png)
    for png in ("logo_letters.png","logo_cardboard_edge.png"):
        shutil.copyfile(ROOT/".source/assets/props/logo/textures"/png,DATA/png)
    props=ROOT/".source/assets/props"
    for group in ("emote_bubble","snowman_emotes"):
        for image in (props/group).rglob("*.png"):
            destination=DATA/"cues"/image.relative_to(props)
            destination.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(image,destination)
    for name in ("DOGWALK-characters.json","DOGWALK-interactions.json"):
        target=DATA/name
        if not target.exists():
            os.link(BUILD/name,target)
        elif checksum(target)!=checksum(BUILD/name):
            raise ValueError(f"Stale geometry in {target}")
    for actor in ("chocomel","pinda"):
        name="footsteps_"+actor+".png"
        sprite_atlas(name,multiply=True)

def sources():
    flat=("pond_replay.gd","world_objects.gd","character_visuals.gd","release_boot.gd","isaac_objects.py","character_stage.py")
    yield from ((ROOT/f,f) for f in flat)
    scripts=("native_gameplay.py","native_gameplay.gd","native_effects.py","native_effects.gd","paper_marks.py",
             "walking_test.gd","run_native_gameplay.py","leash_surface.py","creek_flow.py",
             "live_wildlife/native_animal.py","live_wildlife/wildlife_runtime.gd")
    yield from ((ROOT/"simulation"/f,"simulation/"+f) for f in scripts)
    for f in ("engine.py","panel.py"):
        yield ROOT/"standalone/exts/nova.dogwalk/nova_dogwalk"/f, "host/"+f
    yield ROOT/"simulation/Open DOGWALK Native Gameplay.cmd","Open DOGWALK Native Gameplay.cmd"
    yield ROOT/"simulation/native-gameplay-readme.txt","README.txt"
    yield ROOT/".source/LISCENCE.md","upstream-license.md"
    for folder,base in ((DATA,"data/"),(BUILD/"runtime","runtime/"),(BUILD/"native-scene","DOGWALK-Simulation/")):
        for path in sorted(folder.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                yield path,base+path.relative_to(folder).as_posix()
    yield ROOT/".tools/DogWalk-1.0.4.app/Contents/Resources/DOGWALK.pck","DOGWALK.pck"

def package():
    members=dict((key,path) for path,key in sources())
    hashes={key:checksum(path) for key,path in sorted(members.items())}
    if hashes["DOGWALK.pck"]!=REFERENCE_SHA:
        raise ValueError("Unexpected release pack")
    ident=hashlib.sha256(json.dumps(hashes,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    manifest=json.dumps({"build_id":ident,"release":"DOGWALK v1.0.4","sha256":hashes},indent=2)
    temporary=PACKAGE.with_suffix(".partial")
    with ZipFile(temporary,"w",ZIP_DEFLATED,compresslevel=2,allowZip64=True) as archive:
        for key,path in sorted(members.items()):
            method=ZIP_STORED if path.suffix.lower() in (".png",".gz",".zip") else ZIP_DEFLATED
            archive.write(path,key,compress_type=method)
        archive.writestr("candidate.json",manifest)
    temporary.replace(PACKAGE)
    (BUILD/"native-gameplay-check"/"candidate.json").write_text(manifest+"\n")
    print("Candidate",ident,PACKAGE.stat().st_size,"bytes",len(members),"members")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resources-only",action="store_true")
    args=parser.parse_args()
    prepare()
    if not args.resources_only: package()

