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
            "DOGWALK interactive scene and game bridge\n\n"
            "Extract the archive and open DOGWALK-interactive.usdc in Isaac Sim 6.2. The front camera is "
            "/World/Rover/base_link/FrontCamera on the default Jackal and /World/Rover/Base/FrontCamera "
            "on the Log 01 rover. The USD scene uses preview materials and estimated snow and ice friction.\n\n"
            "To run the story, install DOGWALK v1.0.4. Set DOGWALK_BIN to its executable and "
            "DOGWALK_ISAAC_PYTHON to the Isaac Python executable. From the extracted directory run "
            "python bridge/live_view.py. For a remote solver, unset DOGWALK_ISAAC_PYTHON and set "
            "DOGWALK_SOLVER to the launcher that carries the solver's standard input and output.\n\n"
            "Select New Game or Continue. The game controls the dog, renders the view and plays the audio. "
            "I/K drive the robot, J/L steer and V toggles its colour camera. Add --record-episode "
            "my-drive.jsonl.gz to save actions and observations, or --check-quests to run the story "
            "checkpoint test through the beginning of the credits.\n\n"
            "DOGWALK (CC) Blender Foundation | studio.blender.org/dogwalk. See upstream-license.md. "
            "Jackal builds include Clearpath Robotics' BSD-3-Clause notice in robots/jackal/LICENSE.\n"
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
