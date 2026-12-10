"""Drive the robot in the native player with your own controller (run_native_gameplay --robot --controller FILE).

A controller is a Python file with `make_controller()`, which returns an object with two methods:

    reset(observation)                              at the start of every attempt
    act(observation) -> (forward_m_s, turn_rad_s)   every step

and, if it wants the robot's camera picture in every observation, `wants_camera = True` (a GPU readback each step).
A `state()` method returning a dict is optional: what it returns is logged with the player's recorded frames.
A step is 3 game ticks, 20 a second; the command holds until the next step, and the wheels follow it within the
Jackal's limits (native_robot.RobotDriver). controllers/gate_blocker.py, the robot in the log 02 video, is an example.

The observation is a dict:

    time_s          game seconds since the attempt began
    robot           {"x", "y", "z": metres, "yaw_deg": heading about +z, 0 along +x}: the chassis
    command         [forward m/s, turn rad/s] sent at the previous step ([0, 0] before the first)
    range_ahead_m   the free distance along the robot's front beam; None when nothing is within RANGE_M
    range_behind_m  the same along its rear beam
    lidar           {"azimuth_rad": [...], "range_m": [...]}: the Jackal's 2-D lidar this step, or None
    camera          {"rgb": H x W x 3 uint8, "depth": H x W float32 metres} with wants_camera, else None
    gate            {"angle_deg": 0 shut to -94 open,
                     "unlocked": the story has unlocked it,
                     "story": the gate rule's reading as Pinda sees it (gate_rule.py: LOCKED, OPENING, BLOCKED or
                              PASSABLE),
                     "pinda_held": the release holds Pinda pushing the gate because it reads BLOCKED,
                     "beat": the released gate sequence's step (INSPECT_GATE ... FINISH), "" while it is not running}
    pinda, chocomel [x, y, z] metres
"""
from __future__ import annotations

import importlib.util
import math
from pathlib import Path

RANGE_M = 8.0   # native_robot.clearance_ahead's reach


def load(path: Path):
    """The controller made by `make_controller()` in the Python file at `path`."""
    path = Path(path).resolve()
    spec = importlib.util.spec_from_file_location("dogwalk_controller_" + path.stem, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Not a Python file: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "make_controller", None)):
        raise AttributeError(f"{path} has no make_controller()")
    controller = module.make_controller()
    for method in ("reset", "act"):
        if not callable(getattr(controller, method, None)):
            raise AttributeError(f"The controller from {path} has no {method}()")
    return controller


def wants_camera(controller) -> bool:
    return bool(getattr(controller, "wants_camera", False))


def command(answer) -> tuple[float, float]:
    """A controller's answer as (forward m/s, turn rad/s). Anything else is an error that shows the answer."""
    try:
        forward, turn = (float(v) for v in answer)
    except (TypeError, ValueError):
        raise ValueError(f"A controller must return (forward_m_s, turn_rad_s), not {answer!r}") from None
    if not (math.isfinite(forward) and math.isfinite(turn)):
        raise ValueError(f"A controller returned a command that is not finite: {answer!r}")
    return forward, turn


def observation(time_s: float, pose: dict, last_command, ahead: float | None, behind: float | None, lidar, camera,
                gate: dict | None, held: bool, beat: str, actors: dict) -> dict:
    """Assemble the observation (see above). `pose`: native_robot.robot_pose; `lidar`: (azimuth, ranges) arrays or
    None; `camera`: (rgb, depth) or None; `gate`: robot_runtime.gate_report; `actors`: {"pinda": xyz, "chocomel": xyz}."""
    x, y, z = pose["position"]
    return {
        "time_s": round(time_s, 4),
        "robot": {"x": x, "y": y, "z": z, "yaw_deg": pose["yaw_deg"]},
        "command": [0.0 if v is None else float(v) for v in last_command],   # RobotDriver: (None, None) until it drives
        "range_ahead_m": ahead,
        "range_behind_m": behind,
        "lidar": None if lidar is None else {"azimuth_rad": [float(a) for a in lidar[0]], "range_m": [float(r) for r in lidar[1]]},
        "camera": None if camera is None else {"rgb": camera[0], "depth": camera[1]},
        "gate": {"angle_deg": None if gate is None else gate["angle_deg"],
                 "unlocked": bool(gate and gate["unlocked"]),
                 "story": None if gate is None else gate["story"],
                 "pinda_held": bool(held),
                 "beat": beat},
        **actors,
    }
