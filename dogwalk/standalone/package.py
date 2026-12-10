"""Assemble the playable Windows scene or update the code in an existing scene folder."""
import argparse
from pathlib import Path
import shutil
import tarfile
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
BUILD = PROJECT / "build"
PACK = PROJECT / ".tools/DogWalk-1.0.4.app/Contents/Resources/DOGWALK.pck"


def code_files():
    for name in ("launch_isaac.py", "Play DOGWALK in Isaac.cmd", "DOGWALK-standalone.usda", "README.txt"):
        yield HERE / name, name
    for path in sorted((HERE/"exts").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            yield path, path.relative_to(HERE)
    for name in ("isaac_objects.py","robot_runtime.py","robots.py","gate_rule.py","gate_scenario.py",
                 "character_stage.py","character_visuals.gd","release_boot.gd","world_objects.gd","pond_replay.gd",
                 "gameplay_check.gd","quest_check.gd","frame_check.gd"):
        yield PROJECT / name, name
    # The physical gate (launch_isaac.py --physical-gate) lives in the simulation package.
    for name in ("gate_mechanism.py", "contact_materials.py"):
        yield PROJECT / "simulation" / name, Path("simulation") / name
    for name in ("DOGWALK-characters.usdc", "DOGWALK-characters.json"):
        yield BUILD / name, name
    for path in sorted((BUILD / "characters").glob("*.png")):
        yield path, path.relative_to(BUILD)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--overlay", action="store_true")
    args = p.parse_args()
    if args.overlay:
        target = BUILD / "standalone-files.tar.gz"
        with tarfile.open(target, "w:gz") as out:
            for path, name in code_files():
                out.add(path, arcname=str(name))
    else:
        target = BUILD / "DOGWALK-in-Isaac-Windows.zip"
        shutil.copy2(HERE / "DOGWALK-standalone.usda", BUILD / "DOGWALK-standalone.usda")
        with ZipFile(target.with_suffix(".partial"), "w", ZIP_DEFLATED, compresslevel=1, allowZip64=True) as out:
            for path, name in code_files():
                out.write(path, str(name))
            for name in ("DOGWALK.usdc","DOGWALK-rover.usda","DOGWALK-interactions.json","world-summary.json"):
                out.write(BUILD/name, name)
            for directory in ("assets","runtime","robots"):
                for path in sorted((BUILD / directory).rglob("*")):
                    if path.is_file():
                        out.write(path, str(path.relative_to(BUILD)))
            # Match the native RTX inspection meshes on the verified 8 GB laptop.
            # The original renderer, including robot RGB, reads full game textures from the PCK.
            with tarfile.open(BUILD / "DOGWALK-RTX.tar.gz", "r:gz") as base:
                for entry in base:
                    if entry.isfile() and entry.name.startswith("textures/"):
                        with base.extractfile(entry) as texture:
                            out.writestr(entry.name, texture.read())
            out.write(PROJECT / ".source/LISCENCE.md", "upstream-license.md")
            for name in ("dogwalk_runtime.cpp","build_runtime.py"):
                out.write(HERE / "engine" / name, "engine/" + name)
            out.write(PACK, "DOGWALK.pck")
        target.with_suffix(".partial").replace(target)
    print(target)


if __name__ == "__main__":
    main()
