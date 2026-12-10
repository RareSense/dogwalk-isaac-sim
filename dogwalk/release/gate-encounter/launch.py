"""Start the DOGWALK gate encounter in NVIDIA Isaac Sim (run by "Play the gate encounter.cmd").

    Play the gate encounter.cmd [--controller FILE] [--attempts N] [other simulation/run_native_gameplay.py options]

The first time, it asks where your copy of DOGWALK v1.0.4 is: the zip from Blender Studio's page, the folder you
unpacked it into, or its game file, dogwalk.pck. It checks that the game file is that release's and copies it in
beside the player. Then it starts the player in the gate encounter (run_native_gameplay.py --encounter) with your
options.
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACK = HERE / "DOGWALK.pck"
GAME_PAGE = "https://blenderstudio.itch.io/dogwalk"
# SHA-256 of DOGWALK v1.0.4's game file: dogwalk.pck in Blender Studio's Windows download, DOGWALK.pck in its macOS app.
RELEASES = {"630be9d356ec736a05a5918340efee93c5a5cc74a6aef37cf733475e854091e3",
            "080dc628cf641d7ec12fdd6fc9e20a1a11add647a0a0afdcf3b442365fb79af9"}


class NotTheRelease(ValueError):
    pass


def is_game_file(name: str) -> bool:
    return name.lower() == "dogwalk.pck"


def copy_checked(source, target: Path) -> None:
    """Copy the open binary `source` to `target`, keeping it only if it is DOGWALK v1.0.4's game file."""
    digest = hashlib.sha256()
    partial = target.with_suffix(".partial")
    with partial.open("wb") as out:
        while block := source.read(1 << 22):
            digest.update(block)
            out.write(block)
    if digest.hexdigest() not in RELEASES:
        partial.unlink()
        raise NotTheRelease("That game file is not the one in DOGWALK v1.0.4.")
    partial.replace(target)


def install_pack(given: Path, target: Path = PACK) -> None:
    """Find the game file in `given` (the downloaded zip, the folder it was unpacked into, or the file itself) and
    copy it to `target` if it is DOGWALK v1.0.4's. Raises FileNotFoundError or NotTheRelease."""
    if given.is_file() and zipfile.is_zipfile(given):
        with zipfile.ZipFile(given) as archive:
            names = [n for n in archive.namelist() if is_game_file(n.rsplit("/", 1)[-1])]
            if not names:
                raise FileNotFoundError(f"{given.name} has no dogwalk.pck in it.")
            with archive.open(names[0]) as source:
                copy_checked(source, target)
        return
    if given.is_dir():
        found = sorted((p for p in given.rglob("*") if is_game_file(p.name)), key=lambda p: len(p.parts))
        if not found:
            raise FileNotFoundError(f"There is no dogwalk.pck in {given}.")
        given = found[0]
    if not given.is_file():
        raise FileNotFoundError(f"{given} does not exist.")
    with given.open("rb") as source:
        copy_checked(source, target)


def ask_for_pack() -> None:
    print("The gate encounter runs Blender Studio's own game. Download DOGWALK v1.0.4 for Windows (free) from")
    print(f"  {GAME_PAGE}")
    while not PACK.is_file():
        answer = input("Then drag the downloaded zip (or its folder, or dogwalk.pck) here and press Enter: ").strip()
        if not answer:
            continue
        try:
            install_pack(Path(answer.strip('"')))
            print("DOGWALK v1.0.4 found and copied in. It will not be asked for again.")
        except (FileNotFoundError, NotTheRelease, zipfile.BadZipFile) as problem:
            print(problem)


def main() -> int:
    if not PACK.is_file():
        ask_for_pack()
    player = HERE / "simulation" / "run_native_gameplay.py"
    return subprocess.call([sys.executable, "-u", str(player), "--encounter", *sys.argv[1:]], cwd=HERE)


if __name__ == "__main__":
    raise SystemExit(main())
