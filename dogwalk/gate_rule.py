"""When the DOGWALK gate lets someone through: one rule, shared by every simulator.

The story decides whether the gate is unlocked (Pinda unlatches it in the gate sequence); the physics
decides how far the leaf actually swings. This module turns those facts into a single state that the
game's characters and the robot tasks both read, so Isaac Sim, MuJoCo or any other simulator only has
to report the leaf angle, how long ago it was unlocked, and whether the doorway is clear.

The doorway is judged from the point of view of whoever wants to pass: a body never blocks itself.
For the robot, the doorway is clear unless a character stands in it; for Pinda, the robot standing in
the doorway blocks it.

States:
    LOCKED    the story has not unlocked the gate; the leaf is held shut.
    OPENING   unlocked and not yet wide enough to pass, still moving or only just unlocked.
    BLOCKED   unlocked, but the opening stalled short of the passable angle (something holds the leaf),
              or the leaf is open while someone else stands in the doorway.
    PASSABLE  unlocked, open past PASSABLE_ANGLE_DEG, and nobody else stands in the doorway.
"""
from __future__ import annotations

from dataclasses import dataclass

# The released gate swings to 90 degrees. The doorway is wide enough for the dog, the child and the
# robot well before that; 60 degrees leaves the full width of the opening clear of the leaf.
PASSABLE_ANGLE_DEG = 60.0
# A leaf moving slower than this is considered to have stopped.
STOPPED_DEG_PER_S = 2.0
# Time an unlocked gate gets to start moving before a still leaf counts as stalled. The released
# gate takes about a second to swing fully open.
STALL_GRACE_S = 0.5


@dataclass(frozen=True)
class GateReading:
    unlocked: bool                 # from the story
    angle_deg: float               # from the simulator: 0 = shut, 90 = fully open (magnitude)
    speed_deg_per_s: float         # from the simulator
    doorway_clear: bool            # from the simulator: nobody other than the observer in the gate opening
    seconds_since_unlock: float    # from the story clock


def gate_state(reading: GateReading) -> str:
    if not reading.unlocked:
        return "LOCKED"
    open_enough = abs(reading.angle_deg) >= PASSABLE_ANGLE_DEG
    if open_enough:
        return "PASSABLE" if reading.doorway_clear else "BLOCKED"
    stalled = (abs(reading.speed_deg_per_s) < STOPPED_DEG_PER_S
               and reading.seconds_since_unlock >= STALL_GRACE_S)
    return "BLOCKED" if stalled else "OPENING"
