"""Connect the original game viewport to Isaac through a local solver or SSH command."""

import argparse
from contextlib import nullcontext
import gzip
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import threading
import time


HERE = Path(__file__).resolve().parent


def run(args):
    release = os.environ.get("DOGWALK_BIN", str(HERE / ".tools/DogWalk-1.0.4.app/Contents/MacOS/DOGWALK"))
    if not Path(release).is_file():
        raise SystemExit("Set DOGWALK_BIN to the released game executable.")
    isaac_python = os.environ.get("DOGWALK_ISAAC_PYTHON")
    if isaac_python:
        worker = HERE / "isaac_live.py"
        scene_dir = HERE / "build"
        if not worker.is_file():
            worker = HERE.parent / "isaac_live.py"
            scene_dir = HERE.parent
        solver_command = [isaac_python, "-u", str(worker), str(scene_dir)]
    else:
        solver_command = [os.environ.get("DOGWALK_SOLVER", str(HERE / ".tools/isaac-ssh"))]
    if not Path(solver_command[0]).is_file():
        raise SystemExit("Set DOGWALK_ISAAC_PYTHON to the installed Isaac Python executable or DOGWALK_SOLVER to the remote launcher.")
    ready = threading.Event()
    stopped = threading.Event()
    viewer = None
    peer = None
    counts = {"commands":0,"poses":0}
    last = {}
    result = 1
    passed_check = False
    log_dir = HERE / "build"
    quests = args.check_quests or args.film_quests is not None
    movie = args.film_quests or args.film_opening
    opening = quests or args.check_opening or args.film_opening is not None
    checking = args.check or opening
    quest_name = "quest" if movie else "quest-check"
    run_name = "opening" if opening else "check" if args.check else "game"
    if quests:
        run_name = "quests" if movie else "quest-check"
    engine_log = log_dir / f"live-{run_name}.log"
    episode_path = args.record_episode
    if episode_path is None and quests:
        episode_path = log_dir / f"DOGWALK-{quest_name}-episode.jsonl.gz"
    opener = gzip.open if episode_path and episode_path.suffix == ".gz" else open
    episode_file = opener(episode_path, "wt", encoding="utf-8") if episode_path else nullcontext()
    commands_by_sequence = {}
    episode_lock = threading.Lock()
    if episode_path is not None:
        counts["recorded"] = 0
    with socket.socket() as listener, (log_dir/"live-solver.log").open("w") as log, episode_file as episode:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        solver = subprocess.Popen(solver_command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=log, bufsize=0)
        def receive():
            nonlocal last
            try:
                for line in solver.stdout:
                    if line.startswith(b"DOGWALK_READY "):
                        ready.set()
                    elif line.startswith(b"DOGWALK_POSE ") and peer:
                        pose = line[len(b"DOGWALK_POSE "):]
                        last = json.loads(pose)
                        if episode is not None:
                            with episode_lock:
                                command = commands_by_sequence.pop(last["world"]["sequence"])
                            episode.write(json.dumps({"command":command, "observation":last}, separators=(",",":")) + "\n")
                            counts["recorded"] += 1
                        peer.sendall(pose)
                        counts["poses"] += 1
                    else:
                        log.write(line.decode(errors="replace"))
                        log.flush()
            except (OSError, ValueError) as exc:
                log.write(f"Relay closed: {exc}\n")
            finally:
                stopped.set()
        reader = threading.Thread(target=receive, daemon=True)
        reader.start()
        try:
            deadline = time.monotonic()+150
            while not ready.wait(.2):
                if stopped.is_set() or time.monotonic()>deadline:
                    raise RuntimeError("Isaac did not start. See build/live-solver.log")
            port = listener.getsockname()[1]
            flags = []
            if movie is not None:
                flags = ["--windowed", "--resolution", "1280x720", "--write-movie", str(movie.resolve()),
                         "--fixed-fps", "30"]
            elif quests:
                flags = ["--headless", "--fixed-fps", "30"]
            elif checking:
                flags = ["--headless", "--max-fps", "60"]
            scene = [release, *flags, "--log-file", str(engine_log), "--script", str(HERE/"release_boot.gd"),
                     "res://game.tscn", "--", "--game-objects", str(HERE/"world_objects.gd"),
                     "--observer", str(HERE/"pond_replay.gd"),
                     "--trace", str(log_dir/"pond-trials.json"), "--live-port", str(port)]
            if args.check:
                scene.append("--live-check")
            elif not args.pond:
                scene.append("--alongside")
            if opening:
                scene.extend(["--check-gameplay", str(HERE/"gameplay_check.gd"),
                              "--gameplay-report", str(log_dir/(f"{quest_name}-opening.json" if quests else "live-opening.json"))])
                if movie:
                    scene.append("--opening-movie")
            if quests:
                scene.extend(["--check-quests", str(HERE/"quest_check.gd"),
                              "--quest-report", str(log_dir/f"{quest_name}-results.json")])
                if movie:
                    scene.extend(["--sensor-dir", str(log_dir)])
                else:
                    scene.append("--pace-to-clock")
            with (log_dir/"live-game-console.log").open("w") as game_log:
                viewer = subprocess.Popen(scene, stdout=game_log, stderr=subprocess.STDOUT)
                listener.settimeout(.35)
                deadline = time.monotonic()+100
                while peer is None and viewer.poll() is None and time.monotonic()<deadline:
                    try:
                        peer, _ = listener.accept()
                    except socket.timeout:
                        pass
                if peer is None:
                    raise RuntimeError("The game did not connect to the solver.")
                peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                pending = b""
                deadline = time.monotonic()+(650 if quests else 100)
                while viewer.poll() is None and not stopped.is_set():
                    if checking and time.monotonic()>deadline and not movie:
                        raise RuntimeError("Live rover test timed out.")
                    if not select.select([peer], [], [], .2)[0]:
                        continue
                    try:
                        chunk = peer.recv(4096)
                    except ConnectionResetError:
                        break
                    if not chunk:
                        break
                    pending += chunk
                    while b"\n" in pending:
                        packet, pending = pending.split(b"\n",1)
                        try:
                            if episode is not None:
                                command = json.loads(packet)
                                with episode_lock:
                                    commands_by_sequence[command["sequence"]] = command
                            solver.stdin.write(packet+b"\n")
                            solver.stdin.flush()
                        except BrokenPipeError:
                            stopped.set()
                            break
                        counts["commands"] += 1
                if stopped.is_set() and not checking and not args.pond and viewer.poll() is None:
                    peer.close()
                    print("Isaac disconnected. You can keep playing DOGWALK.", flush=True)
                    result = viewer.wait()
                elif stopped.is_set() and solver.poll() is not None and viewer.poll() is None:
                    try:
                        result = viewer.wait(timeout=2)
                    except subprocess.TimeoutExpired as exc:
                        raise RuntimeError(f"Isaac exited with {solver.poll()} during the live run ({counts}).") from exc
                else:
                    result = viewer.wait(timeout=15)
                if checking:
                    tag = "DOGWALK_QUEST_PASS" if quests else "DOGWALK_OPENING_PASS" if opening else "DOGWALK_LIVE_PASS"
                    if result or counts["poses"]<40 or tag not in engine_log.read_text():
                        raise RuntimeError(f"Live check incomplete: {counts}")
                    passed_check = True
        finally:
            if peer:
                peer.close()
            if solver.poll() is None:
                try:
                    solver.stdin.write(b'{"close":true}\n')
                    solver.stdin.close()
                    solver.wait(timeout=25)
                except (OSError,subprocess.TimeoutExpired):
                    solver.terminate()
            if viewer and viewer.poll() is None:
                viewer.terminate()
            reader.join(timeout=3)
    if passed_check:
        name = f"{quest_name}-physics.json" if quests else "live-opening-physics.json" if opening else "live-results.json"
        (log_dir/name).write_text(json.dumps(dict(counts,last_pose=last),indent=2)+"\n")
        print("Verified live wheel commands and returned poses", counts)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pond", action="store_true", help="Start the live rover exercise at the pond.")
    mode.add_argument("--check", action="store_true", help="Check native braking on the pond.")
    mode.add_argument("--check-opening", action="store_true", help="Play the opening with controller inputs and the live solver.")
    mode.add_argument("--film-opening", type=Path, metavar="AVI", help="Record the same original gameplay check.")
    mode.add_argument("--check-quests", action="store_true", help="Check the gate, collections, ending and robot sensors at story checkpoints.")
    mode.add_argument("--film-quests", type=Path, metavar="AVI", help="Record the interactive quest check from the title through the credits.")
    parser.add_argument("--record-episode", type=Path, metavar="JSONL", help="Save each wheel command with its matching native observations. A .gz suffix enables compression.")
    raise SystemExit(run(parser.parse_args()))
