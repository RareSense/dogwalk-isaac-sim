"""The robot's behaviour in the log 02 video, as a controller for the gate encounter.

    run_native_gameplay.py --encounter --controller controllers/gate_blocker.py

The Jackal starts in the gate leaf's swing, where the leaf stops against it when Pinda pushes the gate open. It
stands still until the release has held Pinda at the gate for HOLD_S, then turns back to the heading it started
with (along the fence) and drives off for DRIVE_S, ahead if its front beam is clear, else back, stopping short of
anything nearer than CLEARANCE_M. If Pinda is still held after that (the leaf caught the robot again), it tries
again, up to ATTEMPTS times.

It is also the template for your own controller: a file with `make_controller()`, returning an object with
`reset(observation)` and `act(observation) -> (forward m/s, turn rad/s)`. The observation is described in
simulation/robot_control.py.
"""
from __future__ import annotations

import math


class GateBlocker:
    """Stand in the swing until Pinda has been held HOLD_S, then clear the way. `command_at` takes the game time, whether
    the release holds Pinda, the free distances ahead and behind (None: nothing within range; without a reading
    behind, 0.0 by default, it never backs off) and the heading (degrees about +z)."""
    HOLD_S = 4.0            # how long Pinda pushes against the robot before it gives way
    DRIVE_S = 2.5
    CLEARANCE_M = 0.6       # the fence bends about 2 m past the gate post
    SPEED_M_S = 0.99        # the co-simulation's throttle, 0.48 x 21 rad/s, on the Jackal's 0.098 m wheels
    TURN_RAD_S = 1.0        # commanded; on snow the Jackal turns at about 37% of a plain differential command
    ALIGNED_DEG = 5.0
    ALIGN_S = 4.0
    ATTEMPTS = 3

    def __init__(self, heading_deg: float | None = None):
        # The leaf and Pinda push the parked robot round when the gate opens against it (by up to 25 degrees in the
        # trials), so it first turns back to the heading it started with; None: drive off as it stands.
        self.heading_deg = heading_deg
        self.held_since = None
        self.phase = "wait"              # wait, align, drive
        self.phase_start = None
        self.direction = None            # +1 ahead, -1 back, 0 neither, chosen when a drive starts
        self.attempts = 0

    def clear(self, distance_m: float | None) -> bool:
        return distance_m is None or distance_m > self.CLEARANCE_M

    def command_at(self, seconds: float, held: bool, clearance_m: float | None = None,
                   behind_m: float | None = 0.0, yaw_deg: float | None = None) -> tuple[float, float]:
        """(forward m/s, turn rad/s) at game time `seconds`."""
        if not held:
            self.held_since = None
        elif self.held_since is None:
            self.held_since = seconds
        if self.phase == "drive" and seconds - self.phase_start >= self.DRIVE_S:
            self.phase = "wait"        # and straight into another attempt below if Pinda is still held
        if self.phase == "wait":
            if self.held_since is None or seconds - self.held_since < self.HOLD_S or self.attempts >= self.ATTEMPTS:
                return 0.0, 0.0
            self.attempts += 1
            self.phase, self.phase_start, self.direction = "align", seconds, None
        if self.phase == "align":
            error = None if self.heading_deg is None or yaw_deg is None else (self.heading_deg - yaw_deg + 180.0) % 360.0 - 180.0
            if error is not None and abs(error) > self.ALIGNED_DEG and seconds - self.phase_start < self.ALIGN_S:
                return 0.0, math.copysign(self.TURN_RAD_S, error)
            self.phase, self.phase_start = "drive", seconds
        if self.direction is None:
            self.direction = 1 if self.clear(clearance_m) else -1 if self.clear(behind_m) else 0
        if self.direction and self.clear(clearance_m if self.direction > 0 else behind_m):
            return self.direction * self.SPEED_M_S, 0.0
        return 0.0, 0.0


class Controller:
    """GateBlocker behind the native player's controller interface (simulation/robot_control.py)."""

    def reset(self, observation: dict) -> None:
        self.blocker = GateBlocker(heading_deg=observation["robot"]["yaw_deg"])

    def act(self, observation: dict) -> tuple[float, float]:
        return self.blocker.command_at(observation["time_s"], observation["gate"]["pinda_held"],
                                       observation["range_ahead_m"], observation["range_behind_m"],
                                       observation["robot"]["yaw_deg"])

    def state(self) -> dict:
        """Logged with the player's recorded frames (the video's captions read drive_phase)."""
        return {"drive_phase": self.blocker.phase, "drive_attempts": self.blocker.attempts,
                "drive_direction": self.blocker.direction}


def make_controller() -> Controller:
    return Controller()
