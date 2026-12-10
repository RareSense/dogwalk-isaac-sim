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
    if __package__:
        from .build_camera_fade_index import build as build_fade_index
    else:
        from build_camera_fade_index import build as build_fade_index
    build_fade_index(scene_folder/"pond-preview/DOGWALK-World.usda",ROOT/".source/assets",DATA/"camera-fade.json")
    if __package__:
        from .build_collision_roles import build as build_collision_roles
    else:
        from build_collision_roles import build as build_collision_roles
    # MAP-03: colliders whose role differs from the release, applied at load (run_native_gameplay --collision-roles release).
    (DATA/"collision-roles.json").write_text(json.dumps(build_collision_roles(scene_folder,ROOT/".source"),indent=1)+"\n")
    if __package__:
        from .build_paper_materials import write as write_paper_materials
    else:
        from build_paper_materials import write as write_paper_materials
    # LOOK-02 and M7: the release's paper materials, their vertex colours and extra textures
    # (run_native_gameplay --paper-materials release, --cutaway material).
    write_paper_materials(ROOT/".source/assets",DATA)
    if __package__:
        from .release_sky import ReleaseSky
    else:
        from release_sky import ReleaseSky
    # LOOK-02: the release's sky values (run_native_gameplay --sky release). check_release_sky.py turns them into
    # data/release-sky.hdr on the RTX, with RTX's measured dome mapping and units (release-sky-check.json).
    ReleaseSky.load().save(DATA/"release-sky.json")
    # --water: where the support surface opens over the creek's bed, baked here because it needs shapely.
    if __package__:
        from .water_physics import bake as bake_creek_floor
    else:
        from water_physics import bake as bake_creek_floor
    bake_creek_floor(scene_folder,DATA/"creek-floor.npz")
    for png in ("snow_particles.png","snow_particles_inner_trail.png","snow_particles_outer_trail.png"):
        sprite_atlas(png)
    if __package__:
        from .native_effects import LOGO_TEXTURES
    else:
        from native_effects import LOGO_TEXTURES
    for png,res in LOGO_TEXTURES.items():
        shutil.copyfile(ROOT/".source"/res.removeprefix("res://"),DATA/png)
    # run_native_gameplay --grade release: the release's colour-correction texture and the fitted grade.
    shutil.copyfile(ROOT/".source/assets/textures/lut_world_01.png",DATA/"lut_world_01.png")
    shutil.copyfile(ROOT/"simulation/release-grade.json",DATA/"release-grade.json")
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

FLAT=("pond_replay.gd","world_objects.gd","character_visuals.gd","release_boot.gd","isaac_objects.py","character_stage.py",
      "robots.py",
      # The robot in the native world (--robot-start, --physical-gate) uses the co-sim's placement and gate.
      "robot_runtime.py","gate_scenario.py","gate_rule.py")
SCRIPTS=("native_gameplay.py","native_gameplay.gd","native_effects.py","native_effects.gd","paper_marks.py",
         "walking_test.gd","run_native_gameplay.py","player_camera_fade.py","leash_surface.py","creek_flow.py",
         "frame_profile.py","stage_changes.py","picture_compose.py","gpu_present.py","camera_follow.py",
         "world_follow.py","contact_grid.py","trigger_areas.py","native_robot.py","water_physics.py",
         "gate_mechanism.py","contact_materials.py","collision_roles.py","paper_materials.py","mdl/paper.mdl",
         "mdl/release_darkening.mdl","release_darkening.py","release_sky.py","godot_noise.py","release_dof.py",
         "release_fxaa.py","render_settings.py","robot_film.py","robot_vegetation.py",
         "live_wildlife/native_animal.py","live_wildlife/wildlife_runtime.gd","robot_teleop.py","robot_control.py",
         "gate_encounter.py","gate-checkpoint.save")
HOST=("engine.py","panel.py")
CONTROLLERS=("gate_blocker.py",)

def code_sources(root=ROOT):
    """The player's own scripts and data, (source path, packaged name), from a source tree laid out as this one (the
    public repository's dogwalk folder is: package_gate_encounter.py builds the shared download from it)."""
    yield from ((root/f,f) for f in FLAT)
    yield from ((root/"simulation"/f,"simulation/"+f) for f in SCRIPTS)
    yield from ((root/"standalone/exts/nova.dogwalk/nova_dogwalk"/f,"host/"+f) for f in HOST)
    yield from ((root/"controllers"/f,"controllers/"+f) for f in CONTROLLERS)

def sources():
    yield from code_sources()
    yield ROOT/"simulation/Open DOGWALK Native Gameplay.cmd","Open DOGWALK Native Gameplay.cmd"
    yield ROOT/"simulation/native-gameplay-readme.txt","README.txt"
    yield ROOT/".source/LISCENCE.md","upstream-license.md"
    for folder,base in ((DATA,"data/"),(BUILD/"runtime","runtime/"),(BUILD/"native-scene","DOGWALK-Simulation/")):
        for path in sorted(folder.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                yield path,base+path.relative_to(folder).as_posix()
    yield ROOT/".tools/DogWalk-1.0.4.app/Contents/Resources/DOGWALK.pck","DOGWALK.pck"

def manifest():
    """The candidate's members {packaged name: source path} and its manifest (build ID and member hashes)."""
    members=dict((key,path) for path,key in sources())
    hashes={key:checksum(path) for key,path in sorted(members.items())}
    if hashes["DOGWALK.pck"]!=REFERENCE_SHA:
        raise ValueError("Unexpected release pack")
    ident=hashlib.sha256(json.dumps(hashes,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return members,{"build_id":ident,"release":"DOGWALK v1.0.4","sha256":hashes}

def changes_since(previous_manifest):
    """Members whose content differs from (or is missing in) an earlier candidate.json, and members
    that candidate had but this one does not: what to copy over an installed earlier build."""
    members,current=manifest()
    before=json.loads(Path(previous_manifest).read_text())["sha256"]
    changed=sorted(key for key,digest in current["sha256"].items() if before.get(key)!=digest)
    removed=sorted(set(before)-set(current["sha256"]))
    return current,{key:members[key] for key in changed},removed

def package(archive_path=PACKAGE, manifest_path=None):
    if manifest_path is None:
        manifest_path=BUILD/"native-gameplay-check"/"candidate.json"
    members,record=manifest()
    ident=record["build_id"]
    manifest_text=json.dumps(record,indent=2)
    temporary=archive_path.with_suffix(".partial")
    with ZipFile(temporary,"w",ZIP_DEFLATED,compresslevel=2,allowZip64=True) as archive:
        for key,path in sorted(members.items()):
            method=ZIP_STORED if path.suffix.lower() in (".png",".gz",".zip") else ZIP_DEFLATED
            archive.write(path,key,compress_type=method)
        archive.writestr("candidate.json",manifest_text)
    temporary.replace(archive_path)
    manifest_path.write_text(manifest_text+"\n")
    print("Candidate",ident,archive_path.stat().st_size,"bytes",len(members),"members")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resources-only",action="store_true")
    parser.add_argument("--changes-since",type=Path,metavar="CANDIDATE_JSON",
                        help="Only list the members that differ from an earlier candidate (no resources, no archive)")
    parser.add_argument("--manifest-only",type=Path,metavar="CANDIDATE_JSON",
                        help="Only write the manifest, to install the candidate from builds already on the RTX "
                             "(install_candidate.py; no resources, no archive)")
    args=parser.parse_args()
    if args.changes_since:
        record,changed,removed=changes_since(args.changes_since)
        print(json.dumps({"build_id":record["build_id"],"changed":sorted(changed),"removed":removed},indent=2))
    elif args.manifest_only:
        _,record=manifest()
        args.manifest_only.write_text(json.dumps(record,indent=2)+"\n")
        print("Candidate",record["build_id"],len(record["sha256"]),"members")
    else:
        prepare()
        if not args.resources_only: package()

