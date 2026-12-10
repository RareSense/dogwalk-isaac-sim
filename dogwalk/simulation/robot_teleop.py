"""Drive the robot by hand in the native player and save each attempt ("take") as a robot-learning episode.

With
`run_native_gameplay.py --robot --robot-keys` the player's panel keeps these keys for the robot. The released game
never sees them, and it binds none of them itself (its keys are Space, 1-3, A, D, E, Q, S, W, the arrows,
Escape, Tab, Backspace, Enter and Shift):

    I / K   forward / back              J / L   turn left / right
    V       the view follows the robot, or the game's own camera again
    R       the robot back where it started
    N       start a take                M       end it: success
    B       end it: failure (kept)      X       throw it away

While a take records, the game advances a fixed number of ticks per picture (`--take-ticks`), so every step is the
same length of game time. If rendering cannot keep up, the world runs in slow motion; the saved steps are unaffected.

A take is a folder under the takes directory:
    rgb.mp4      the robot's camera, one frame per step
    depth.npz    depth (steps x H/4 x W/4, float16 metres, inf where nothing was hit): the nearest value of each
                 4x4 block, so thin near obstacles survive the shrink
    lidar.npz    the PhysX lidar's azimuths and ranges per step, when the robot has one
    steps.jsonl  one line per step: game tick and time, the command sent to the wheels, the keys held, the robot's
                 pose, the characters' positions, the story phase and the gate
    take.json    the task, the outcome, the robot, the frame rate, the camera, the key map and the command limits
"""
from __future__ import annotations

import json
import math
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

DRIVE_KEYS = {"I": (1, 0), "K": (-1, 0), "J": (0, 1), "L": (0, -1)}        # (forward sign, turn sign); +turn = left
ACTION_KEYS = {"V": "view", "R": "reset", "N": "start", "M": "success", "B": "failure", "X": "discard"}
KEYS = {"I": "forward", "K": "back", "J": "turn left", "L": "turn right"} | ACTION_KEYS
OUTCOMES = ("success", "failure", "interrupted")
DEPTH_BLOCK = 4


def approach(value: float, target: float, step: float) -> float:
    """`value` moved towards `target` by at most `step`."""
    return target if abs(target - value) <= step else value + math.copysign(step, target - value)


@dataclass
class HandDrive:
    """Held keys to a smooth (forward m/s, turn rad/s) command: the command ramps to the keys' target at the
    acceleration limits, and slows down twice as fast as it speeds up. The Jackal can do 2.0 m/s; the default top
    speed is half that, for the game's narrow paths."""

    top_forward_m_s: float = 1.0
    top_turn_rad_s: float = 1.0
    accel_m_s2: float = 1.0
    turn_accel_rad_s2: float = 4.0
    held: set = field(default_factory=set)
    forward: float = 0.0
    turn: float = 0.0

    def key(self, name: str, pressed: bool) -> None:
        (self.held.add if pressed else self.held.discard)(name)

    def release_all(self) -> None:
        self.held.clear()

    def target(self) -> tuple[float, float]:
        forward = sum(DRIVE_KEYS[k][0] for k in self.held if k in DRIVE_KEYS)
        turn = sum(DRIVE_KEYS[k][1] for k in self.held if k in DRIVE_KEYS)
        return forward * self.top_forward_m_s, turn * self.top_turn_rad_s

    def command(self, dt: float) -> tuple[float, float]:
        """The command after `dt` game seconds."""
        want_forward, want_turn = self.target()
        slowing = abs(want_forward) < abs(self.forward) or want_forward * self.forward < 0
        self.forward = approach(self.forward, want_forward, self.accel_m_s2 * dt * (2.0 if slowing else 1.0))
        self.turn = approach(self.turn, want_turn, self.turn_accel_rad_s2 * dt)
        return round(self.forward, 4), round(self.turn, 4)

    def stop(self) -> None:
        self.held.clear()
        self.forward = self.turn = 0.0


class RobotKeys:
    """Sorts the panel's input events: the robot's keys drive `drive` or queue a request ("view", "reset",
    "start", "success", "failure", "discard"); everything else is the game's."""

    def __init__(self, drive: HandDrive | None = None):
        self.drive = drive or HandDrive()
        self.requests: list[str] = []

    def take(self, event: dict) -> bool:
        """True when `event` belongs to the robot (the game must not see it)."""
        if event.get("kind") == "release":                # the panel lost focus: let go of everything
            self.drive.release_all()
            return False                                  # the game lets go of its own keys too
        if event.get("kind") != "key":
            return False
        name = str(event.get("name", "")).upper()
        if name in DRIVE_KEYS:
            self.drive.key(name, bool(event.get("pressed")))
            return True
        if name in ACTION_KEYS:
            if event.get("pressed") and not event.get("repeat"):
                self.requests.append(ACTION_KEYS[name])
            return True
        return False

    def pop_requests(self) -> list[str]:
        requests, self.requests = self.requests, []
        return requests


class ScriptedKeys:
    """Key events at given game times, played as if typed: [{"t": seconds, "key": "I", "pressed": true}, ...]
    (tests and repeatable takes without a keyboard)."""

    def __init__(self, events: list[dict]):
        self.events = sorted(events, key=lambda e: float(e["t"]))
        self.next = 0

    @classmethod
    def load(cls, path: Path) -> "ScriptedKeys":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    def due(self, seconds: float) -> list[dict]:
        """The events at or before `seconds` not handed out yet, as panel key events."""
        out = []
        while self.next < len(self.events) and float(self.events[self.next]["t"]) <= seconds:
            e = self.events[self.next]
            out.append({"kind": "key", "name": str(e["key"]), "pressed": bool(e.get("pressed", True))})
            self.next += 1
        return out


def shrink_depth(depth, block: int = DEPTH_BLOCK) -> np.ndarray:
    """Depth (HxW metres) to (H/block x W/block) float16: the nearest hit of each block; inf where nothing was hit."""
    d = np.asarray(depth, np.float32)
    d = np.where(np.isfinite(d) & (d > 0), d, np.inf)
    h, w = (d.shape[0] // block) * block, (d.shape[1] // block) * block
    return d[:h, :w].reshape(h // block, block, w // block, block).min(axis=(1, 3)).astype(np.float16)


class Takes:
    """Takes saved under `root` (see the module notes). `writer(path, (w, h), fps)` encodes the camera (robot_film.
    FrameWriter in the player); `lidar()` makes a recorder with read() and save(path) for each take, or is None."""

    def __init__(self, root: Path, fps: float, meta: dict, writer=None, lidar=None):
        if writer is None:
            from simulation.robot_film import FrameWriter as writer
        self.root, self.fps, self.meta = Path(root), float(fps), dict(meta)
        self.writer, self.lidar_factory = writer, lidar
        self.folder: Path | None = None
        self.saved: list[dict] = []

    @property
    def active(self) -> bool:
        return self.folder is not None

    def start(self, tick: int) -> Path:
        if self.active:
            raise RuntimeError("A take is already recording")
        self.root.mkdir(parents=True, exist_ok=True)
        numbers = [int(p.name.split("-")[1]) for p in self.root.glob("take-*") if p.name.split("-")[1].isdigit()]
        self.folder = self.root / f"take-{max(numbers, default=0) + 1:04d}"
        self.folder.mkdir()
        self.start_tick, self.last_tick, self.video, self.depth = tick, tick, None, []
        self.lidar = self.lidar_factory() if self.lidar_factory else None
        self.log = (self.folder / "steps.jsonl").open("w", encoding="utf-8")
        return self.folder

    def step(self, tick: int, rgb, depth, record: dict) -> None:
        """One step: the robot camera's picture and depth, and this step's values (JSON types)."""
        if not self.active:
            raise RuntimeError("No take is recording")
        rgb = np.asarray(rgb, np.uint8)
        if self.video is None:
            self.video = self.writer(self.folder / "rgb.mp4", (rgb.shape[1], rgb.shape[0]), self.fps)
        self.video.write(rgb)
        self.depth.append(shrink_depth(depth))
        if self.lidar is not None:
            self.lidar.read()
        line = {"step": len(self.depth) - 1, "tick": tick, "t": round((tick - self.start_tick) / 60.0, 4)} | record
        self.log.write(json.dumps(line) + "\n")
        self.last_tick = tick

    def end(self, outcome: str) -> dict:
        """Close the take as `outcome` and return its take.json."""
        if outcome not in OUTCOMES:
            raise ValueError(f"outcome {outcome!r} is not one of {OUTCOMES}")
        if not self.active:
            raise RuntimeError("No take is recording")
        self.log.close()
        steps = len(self.depth)
        summary = self.meta | {"take": self.folder.name, "outcome": outcome, "steps": steps, "fps": self.fps,
                               "start_tick": self.start_tick, "end_tick": self.last_tick,
                               "seconds": round(steps / self.fps, 3)}
        if self.video is not None:
            summary["rgb"] = {"frames": self.video.frames, "exit": self.video.close()}
        if steps:
            np.savez_compressed(self.folder / "depth.npz", depth=np.stack(self.depth))
            summary["depth"] = {"shape": list(self.depth[0].shape), "block": DEPTH_BLOCK, "units": "m"}
        if self.lidar is not None:
            summary["lidar"] = self.lidar.save(self.folder / "lidar.npz")
        (self.folder / "take.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        self.saved.append(summary)
        self.folder = None
        return summary

    def discard(self) -> None:
        """Throw the take being recorded away (its folder goes)."""
        if not self.active:
            return
        self.log.close()
        if self.video is not None:
            self.video.close()
        shutil.rmtree(self.folder)
        self.folder = None


class Session:
    """The robot keys' requests, acted on once a frame: the view switch, the reset and the takes. `reset()` puts the
    robot back at rest where it started and returns None, or why it could not (native_robot.RobotReset.reset)."""

    def __init__(self, keys: RobotKeys, takes: Takes, reset=None, log=print):
        self.keys, self.takes, self.reset, self.log = keys, takes, reset, log
        self.behind = False                       # True: the player's view follows the robot (V)
        self.view = RobotView()

    def act(self, tick: int) -> None:
        for request in self.keys.pop_requests():
            if request == "view":
                self.behind = not self.behind
                self.view.forget()
            elif request == "reset":
                if self.takes.active:             # never lose a take to a stray key: end it first
                    self.log("DOGWALK robot keys: end the take (M, B or X) before R")
                    continue
                why = self.reset() if self.reset else "no reset available"
                self.keys.drive.stop()
                self.view.forget()
                self.log("DOGWALK robot reset" + ("" if why is None else f" failed: {why}"))
            elif request == "start" and not self.takes.active:
                self.log(f"DOGWALK take started: {self.takes.start(tick)}")
            elif request in ("success", "failure") and self.takes.active:
                saved = self.takes.end(request)
                self.log(f"DOGWALK take saved: {saved['take']} {saved['outcome']} {saved['steps']} steps")
            elif request == "discard" and self.takes.active:
                self.takes.discard()
                self.log("DOGWALK take thrown away")

    def close(self) -> list[dict]:
        """End a take still recording as interrupted; every take kept this run."""
        if self.takes.active:
            self.takes.end("interrupted")
        return self.takes.saved


class RobotView:
    """The player's camera behind the robot instead of where the game puts it: set after the game's camera each
    frame (NativeGameplay.camera_transform), eased so the view does not jitter with the body."""

    EASE = 0.25

    def __init__(self, back_m: float = 3.2, side_m: float = 0.0, up_m: float = 1.6):
        self.offset, self.eye, self.target = (back_m, side_m, up_m), None, None

    def pose(self, position, yaw_deg: float) -> tuple[np.ndarray, np.ndarray]:
        from simulation.robot_film import eased, follow_pose
        eye, target = follow_pose(position, yaw_deg, *self.offset)
        self.eye, self.target = eased(self.eye, eye, self.EASE), eased(self.target, target, self.EASE)
        return self.eye, self.target

    def apply(self, transform_op, position, yaw_deg: float) -> None:
        from pxr import Gf
        eye, target = self.pose(position, yaw_deg)
        view = Gf.Matrix4d().SetLookAt(Gf.Vec3d(*eye), Gf.Vec3d(*target), Gf.Vec3d(0.0, 0.0, 1.0))
        transform_op.Set(view.GetInverse())

    def forget(self) -> None:
        """Jump straight to the robot next time (after a reset or when switched on again)."""
        self.eye = self.target = None
