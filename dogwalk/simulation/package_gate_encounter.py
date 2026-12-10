"""Assemble the gate encounter's download (release/gate-encounter) for Windows.

    python package_gate_encounter.py <code> <assets> <archive.zip>

<code> is a source tree laid out as this one (the public repository's dogwalk folder); package_native_gameplay.
code_sources() lists the player's scripts in it. <assets> is a tested player's runtime, data and DOGWALK-Simulation
folders (run_native_gameplay --encounter ran from them). Two things are left out because they are not ours to share:
the released game's DOGWALK.pck (the launcher copies in each person's own) and its logo art
(native_effects.LOGO_TEXTURES: the player writes it from that game file). candidate.json holds every member's SHA-256.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "simulation")]
from package_native_gameplay import code_sources  # noqa: E402
from simulation.native_effects import LOGO_TEXTURES  # noqa: E402

TOP = "DOGWALK-Gate-Encounter/"
LAUNCHER = ("Play the gate encounter.cmd", "launch.py", "README.md")
# The scene folder's own viewer and notes (log 01's scene download) stay out; its licence note goes in licences/.
SCENE_EXTRAS = ("Open DOGWALK Simulation.cmd", "README.txt", "run_scene.py", "verify_world.py", "upstream-license.md")
# Data the player package copies from the source tree (package_native_gameplay.prepare): the code's copy is the one.
FROM_CODE = {"data/release-grade.json": "simulation/release-grade.json"}
# A home folder on the machine that built something (Windows or macOS) has no place in a shared file.
MACHINE_PATH = re.compile(rb"(?:[A-Za-z]:\\|/)Users[\\/][^\\/\s\"']+[\\/]")
TEXT = {".py", ".gd", ".usda", ".json", ".md", ".txt", ".cmd", ".mdl", ".csv"}


def members(code: Path, assets: Path) -> dict:
    """{name inside the archive: source file}."""
    files = {name: path for path, name in code_sources(code)}
    files.update({name: code / "release" / "gate-encounter" / name for name in LAUNCHER})
    files.update({"licences/LICENSE.txt": code.parent / "LICENSE", "licences/NOTICE.md": code.parent / "NOTICE.md",
                  "licences/DOGWALK.md": assets / "DOGWALK-Simulation" / "upstream-license.md"})
    left_out_of_data = tuple(LOGO_TEXTURES) + tuple(name.removeprefix("data/") for name in FROM_CODE)
    for folder, left_out in (("runtime", ()), ("data", left_out_of_data), ("DOGWALK-Simulation", SCENE_EXTRAS)):
        base = assets / folder
        for path in sorted(base.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.relative_to(base).as_posix() not in left_out:
                files[path.relative_to(assets).as_posix()] = path
    files.update({name: code / source for name, source in FROM_CODE.items()})
    missing = sorted(name for name, path in files.items() if not path.is_file())
    if missing:
        raise FileNotFoundError(f"Missing from the code or the assets: {missing}")
    return files


def machine_paths(files: dict) -> list[str]:
    """Members that name a path on the machine that made them."""
    return [name for name, path in files.items()
            if (path.suffix in TEXT or path.suffix == ".usdc") and MACHINE_PATH.search(path.read_bytes())]


def package(code: Path, assets: Path, archive: Path) -> dict:
    files = members(code, assets)
    if found := machine_paths(files):
        raise ValueError(f"Machine paths in {found}")
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in sorted(files.items())}
    record = {"build_id": hashlib.sha256(json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
              "release": "DOGWALK v1.0.4 gate encounter", "sha256": hashes}
    partial = archive.with_suffix(".partial")
    with ZipFile(partial, "w", ZIP_DEFLATED, compresslevel=6, allowZip64=True) as out:
        for name, path in sorted(files.items()):
            out.write(path, TOP + name, compress_type=ZIP_STORED if path.suffix in (".png", ".jpg", ".zip") else ZIP_DEFLATED)
        out.writestr(TOP + "candidate.json", json.dumps(record, indent=2) + "\n")
    partial.replace(archive)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_name(archive.name + ".sha256").write_text(f"{digest}  {archive.name}\n")
    return {"archive": str(archive), "bytes": archive.stat().st_size, "sha256": digest, "members": len(files) + 1,
            "build_id": record["build_id"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("code", type=Path)
    parser.add_argument("assets", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    print(json.dumps(package(args.code.resolve(), args.assets.resolve(), args.archive.resolve()), indent=2))
