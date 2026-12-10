"""Make a portable copy with original map geometry and a smaller texture budget."""

from io import BytesIO
import tarfile
from PIL import Image

from game_world import BUILD, HERE


def add_bytes(archive, name, content):
    item = tarfile.TarInfo(name)
    item.size = len(content)
    item.mode = 0o644
    archive.addfile(item, BytesIO(content))


def main():
    target = BUILD / "DOGWALK-RTX.tar.gz"
    with tarfile.open(target, "w:gz", compresslevel=4) as archive:
        for item in ("DOGWALK.usdc", "DOGWALK-rover.usda", "DOGWALK-interactive.usdc", "DOGWALK-interactions.json",
                     "world-summary.json", "pond-trials.json"):
            archive.add(BUILD / item, arcname=item)
        archive.add(BUILD / "assets", arcname="assets")
        if (BUILD / "robots").is_dir():  # library robots referenced by DOGWALK-rover.usda
            archive.add(BUILD / "robots", arcname="robots")
        archive.add(HERE / "isaac_pond.py", arcname="isaac_pond.py")
        archive.add(HERE / "isaac_live.py", arcname="isaac_live.py")
        archive.add(HERE / "robot_runtime.py", arcname="robot_runtime.py")
        archive.add(HERE / "isaac_objects.py", arcname="isaac_objects.py")
        archive.add(HERE / "robots.py", arcname="robots.py")
        archive.add(HERE / "upstream" / "LISCENCE.md", arcname="upstream-license.md")
        for script in ("live_view.py", "release_boot.gd", "pond_replay.gd", "world_objects.gd",
                       "gameplay_check.gd", "quest_check.gd"):
            archive.add(HERE / script, arcname="bridge/" + script)
        archive.add(BUILD / "pond-trials.json", arcname="bridge/build/pond-trials.json")
        add_bytes(archive, "README.txt", (
            "DOGWALK for robotics\n\n"
            "Extract the entire folder. Open DOGWALK-interactive.usdc in Isaac Sim for the starting scene. "
            "The robot is a Clearpath Jackal (NVIDIA Isaac Sim robot library, BSD-3, see robots/jackal/LICENSE). "
            "Its camera is /World/Rover/base_link/FrontCamera.\n\n"
            "To play the original game with the live robot on the same machine, install Blender Studio's "
            "released DOGWALK v1.0.4 for your platform and Isaac Sim. The reference solver uses Isaac Sim 6.2. "
            "Set DOGWALK_BIN to the full path of the game executable. Set DOGWALK_ISAAC_PYTHON to the full "
            "path of the Python executable in the working Isaac environment. Launch from this directory with "
            "python bridge/live_view.py. A separate solver machine can be used by setting DOGWALK_SOLVER to a "
            "launcher that transports its standard streams and leaving DOGWALK_ISAAC_PYTHON unset.\n\n"
            "Select New Game or Continue. Use the original dog controls, I/K for the rover's wheels, J/L to turn "
            "and V for its colour camera. Add --record-episode my-drive.jsonl.gz to save actions and sensors. "
            "Use --check-quests to run the checkpoint test through the start of the credits.\n\n"
            "The released game draws the paper artwork and runs the story and audio. The standalone USD scene "
            "uses preview materials. Moving story objects follow the game. Snow and ice friction are estimates.\n\n"
            "Original game and attribution: https://blenderstudio.itch.io/dogwalk\n"
        ).encode("utf-8"))
        for texture in sorted((BUILD / "textures").glob("*")):
            with Image.open(texture) as image:
                image.thumbnail((768, 768), Image.Resampling.LANCZOS)
                data = BytesIO()
                image.save(data, format=image.format)
                add_bytes(archive, "textures/" + texture.name, data.getvalue())
        add_bytes(archive, "CREDIT.txt", b"Original scene and textures: (CC) Blender Foundation | studio.blender.org/dogwalk\nArt: CC BY 4.0 subject to the exclusions in upstream-license.md. Adaptations: OpenUSD, collisions, test, resized textures (maximum 768 pixels per side).\n")
    print(target, round(target.stat().st_size / 1e6, 1), "MB")


if __name__ == "__main__":
    main()
