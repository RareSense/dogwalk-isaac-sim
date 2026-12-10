"""Run the same ordinary-input pause cases in the stock Mac and packaged Windows game."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--observer", type=Path, default=Path(__file__).with_suffix(".gd"))
    parser.add_argument("--game-args", nargs=argparse.REMAINDER, default=[])
    args = parser.parse_args()
    root, out = args.project.resolve(), args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if (out / "walking.json").exists():
        raise FileExistsError(out / "walking.json")
    if os.name == "nt":
        app = root / "runtime/dogwalk_runtime.dll"
        pack = root / "DOGWALK.pck"
        profile = out / "profile"
        profile.mkdir(exist_ok=True)
        os.environ["DOGWALK_USER_DIR"] = profile.as_posix()
    else:
        app = root / ".tools/DogWalk-1.0.4.app/Contents/MacOS/DOGWALK"
        pack = root / ".tools/DogWalk-1.0.4.app/Contents/Resources/DOGWALK.pck"
    command = [app, "--headless", "--fixed-fps", "60", "--audio-driver", "Dummy", "--disable-crash-handler", "--main-pack", pack,
               "--log-file", out / "engine.log", "--script", root / "release_boot.gd", "res://game.tscn", "--",
               "--game-objects", root / "world_objects.gd", "--character-visuals", root / "character_visuals.gd",
               "--native-effects", root / "simulation/native_effects.gd", "--wildlife-poses", root / "simulation/live_wildlife/wildlife_runtime.gd",
               "--native-state", root / "simulation/native_gameplay.gd", "--walking-test", root / "simulation/walking_test.gd",
               "--walk-route", "alternate", "--walk-output", out, "--frame-check", args.observer.resolve()]
    command.extend(args.game_args)
    if os.name == "nt":
        with os.add_dll_directory(str(app.parent)):
            dll = ctypes.CDLL(str(app))
            encoded = [(s.as_posix() if isinstance(s, Path) else s).encode("utf-8") for s in command]
            argv = (ctypes.c_char_p * len(encoded))(*encoded)
            dll.dw_create.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_char_p)]
            if dll.dw_create(len(encoded), argv):
                raise RuntimeError("Could not start the released runtime")
            try:
                for _ in range(55000):
                    state = dll.dw_step()
                    if state:
                        raise SystemExit(state - 1)
                raise TimeoutError("Pause route did not finish")
            finally:
                dll.dw_close()
    else:
        command += ["-ApplePersistenceIgnoreState", "YES", "-NSQuitAlwaysKeepsWindows", "NO"]
        with (out / "console.log").open("wb") as log:
            rc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode
        assert rc == 0 and json.loads((out / "walking.json").read_text())["success"]


if __name__ == "__main__":
    main()
