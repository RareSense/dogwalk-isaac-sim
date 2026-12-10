"""The gate experiment, described once for every simulator.

Three cases test whether a robot can physically change the gate and whether the gate rule
(gate_rule.py) reads the same situation the same way in Isaac Sim and in MuJoCo:

    locked      the story has not unlocked the gate; the robot drives into it.
    unlocked    the story unlocks it; the leaf swings open; the robot waits for PASSABLE, then drives through.
    blocked     the story unlocks it while the robot stands in the leaf's swing; the leaf stops against it.

Geometry comes from the native Isaac stage (build/native-scene, /World/GateHinge and the leaf
/World/LiveObjects/gate/GEO_fence_gate). The gate frame used below has its origin at the hinge, +x along
the closed leaf and +y the direction the leaf swings open (the far side). Simulators place bodies
with `to_world()` and report back through `GateReading` and the robot's planar pose.
Pass criteria are fixed here, before any run.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from gate_rule import GateReading, gate_state

# Hinge and leaf, measured from the stage (4 Dec 2026).
HINGE_XYZ = (39.89088, -28.636898, 0.67001593)
HINGE_YAW_DEG = -50.0                  # joint frame rotation about Z: quat (0.9063, 0, 0, -0.4226)
LEAF_START_M, LEAF_END_M = 0.044, 1.747  # leaf collider extent along +x from the hinge
LEAF_THICKNESS_M = 0.171
LEAF_HEIGHT_M = 1.19                   # collider from 0.61 m below to 0.58 m above the hinge
LEAF_BOTTOM_BELOW_HINGE_M = 0.61
LEAF_MASS_KG = 7.0
OPEN_TARGET_DEG = 90.0                 # the stage's drive opens to -90 degrees about Z, i.e. towards +y
LIMIT_DEG = 94.0
# A child pushing the leaf open: about 65 N at mid-leaf (0.6 m). Far below what would shove a 17 kg
# robot standing on snow (friction about 0.65 x 17 kg x 9.81 = 108 N).
OPENING_TORQUE_NM = 40.0
LOCK_SLACK_DEG = 1.0                   # a latched gate still rattles about a degree

# The doorway: the strip the closed leaf occupies, extended half a metre to each side.
DOORWAY_HALF_DEPTH_M = 0.5


# Gate-frame axes in the world plane. ALONG points from the hinge along the closed leaf. SWING is that
# direction turned by the stage's -90 degree open target, i.e. where the leaf goes when it opens; it is
# also the stage's /World/GateProbe direction, the way through the doorway from the near side.
_YAW = math.radians(HINGE_YAW_DEG)
ALONG = (math.cos(_YAW), math.sin(_YAW))
SWING = (ALONG[1], -ALONG[0])


@dataclass(frozen=True)
class Case:
    name: str
    unlocked: bool
    robot_start: tuple[float, float]   # gate frame: metres along the leaf, metres towards the swing side
    heading: str                       # "through" (facing SWING) or "along" (facing ALONG)
    drive: str                         # "into_gate", "wait_then_through" or "none"
    seconds: float


# Where the released story stands Pinda at the gate (gate frame, from the release's own story trace,
# test-tools/contacts-story.jsonl.gz ticks 5101-6541): she inspects the closed gate from the swing side,
# then walks round through the fence and unlocks and pushes it from the near side. Her collision capsule
# has a 0.35 m radius (pinda.tscn). In the live story she is kinematic: a robot standing where she walks
# gets shoved aside, so the blocked case keeps clear of these spots.
PINDA_INSPECTS_AT = (0.90, 0.69)
PINDA_UNLOCKS_AT = (0.70, -0.80)
PINDA_RADIUS_M = 0.35

CASES = (
    Case("locked", False, (0.9, -1.2), "through", "into_gate", 6.0),
    Case("unlocked", True, (0.9, -1.2), "through", "wait_then_through", 12.0),
    # Near the leaf's free end, beside the latch post: the leaf stops against the robot after about 4
    # degrees, and Pinda's inspection spot stays half a metre away.
    Case("blocked", True, (1.65, 0.42), "along", "none", 6.0),
)
DRIVE_SPEED_M_S = 0.6
ROBOT_HALF_LENGTH_M, ROBOT_HALF_WIDTH_M = 0.254, 0.215   # Clearpath Jackal footprint


def to_world(along: float, swing: float) -> tuple[float, float]:
    """Gate frame -> world (x, y)."""
    return (HINGE_XYZ[0] + along * ALONG[0] + swing * SWING[0],
            HINGE_XYZ[1] + along * ALONG[1] + swing * SWING[1])


def to_gate(x: float, y: float) -> tuple[float, float]:
    """World (x, y) -> gate frame (along, swing)."""
    dx, dy = x - HINGE_XYZ[0], y - HINGE_XYZ[1]
    return dx * ALONG[0] + dy * ALONG[1], dx * SWING[0] + dy * SWING[1]


def start_pose_world(case: Case) -> tuple[float, float, float]:
    """World (x, y, yaw in degrees) for the robot at the start of a case."""
    x, y = to_world(*case.robot_start)
    direction = SWING if case.heading == "through" else ALONG
    return x, y, math.degrees(math.atan2(direction[1], direction[0]))


def robot_footprint(x: float, y: float, yaw_deg: float) -> list[tuple[float, float]]:
    """The robot's footprint corners (world) at a planar pose, in order around the rectangle."""
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    return [(x + c * fx * ROBOT_HALF_LENGTH_M - s * fy * ROBOT_HALF_WIDTH_M,
             y + s * fx * ROBOT_HALF_LENGTH_M + c * fy * ROBOT_HALF_WIDTH_M)
            for fx, fy in ((1, 1), (1, -1), (-1, -1), (-1, 1))]


def doorway_corners() -> list[tuple[float, float]]:
    """The doorway strip's corners (world), in order around the rectangle."""
    return [to_world(along, swing) for along, swing in ((LEAF_START_M, -DOORWAY_HALF_DEPTH_M),
            (LEAF_END_M, -DOORWAY_HALF_DEPTH_M), (LEAF_END_M, DOORWAY_HALF_DEPTH_M), (LEAF_START_M, DOORWAY_HALF_DEPTH_M))]


def rectangles_overlap(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> bool:
    """Whether two convex quadrilaterals (corners in order) overlap or touch: no edge normal of either one
    separates their projections (the separating axis test)."""
    for polygon in (a, b):
        for (x0, y0), (x1, y1) in zip(polygon, polygon[1:] + polygon[:1]):
            nx, ny = y0 - y1, x1 - x0
            pa = [nx * x + ny * y for x, y in a]
            pb = [nx * x + ny * y for x, y in b]
            if max(pa) < min(pb) or max(pb) < min(pa):
                return False
    return True


def doorway_clear(x: float, y: float, yaw_deg: float) -> bool:
    """True when the robot's footprint (world pose) does not overlap the doorway strip. A footprint can
    overlap with none of its corners inside, for example parked diagonally across the strip's corner, so
    this tests the two rectangles, not the robot's corners."""
    return not rectangles_overlap(robot_footprint(x, y, yaw_deg), doorway_corners())


def reading(case: Case, angle_deg: float, speed_deg_per_s: float, robot_world_pose, t: float,
            observer: str) -> GateReading:
    """The gate as seen by `observer`: "robot" (no other body in this experiment can stand in its
    doorway, and it never blocks itself) or "story" (Pinda, for whom the robot in the doorway blocks it).
    The story unlocks the gate at t = 0 in the unlocked cases."""
    if observer == "robot":
        clear = True
    elif observer == "story":
        clear = doorway_clear(*robot_world_pose)
    else:
        raise ValueError(f"Unknown observer {observer!r}")
    return GateReading(case.unlocked, abs(angle_deg), speed_deg_per_s, clear, t)


def drive_command(case: Case, state: str, robot_world_pose) -> float:
    """Forward speed (m/s) the robot should use now, from the robot's own view of the gate."""
    if case.drive == "into_gate":
        return DRIVE_SPEED_M_S
    if case.drive == "wait_then_through":
        return DRIVE_SPEED_M_S if state == "PASSABLE" else 0.0
    return 0.0


def judge(case: Case, trace: list[dict]) -> dict:
    """Apply the case's pass criteria to a trace of {t, angle_deg, state, story_state, robot: [x, y, yaw]}."""
    angles = [abs(r["angle_deg"]) for r in trace]
    states = [r["state"] for r in trace]
    start, end = trace[0]["robot"], trace[-1]["robot"]
    moved = math.hypot(end[0] - start[0], end[1] - start[1])
    end_gate = to_gate(end[0], end[1])
    if case.name == "locked":
        checks = {"leaf_held_shut": max(angles) <= 2.0, "always_locked": set(states) == {"LOCKED"},
                  "robot_kept_out": end_gate[1] < 0.0}
    elif case.name == "unlocked":
        # Pinda's view: blocked while the robot is in the doorway, passable again once it has gone through.
        in_doorway = [r["story_state"] for r in trace if not doorway_clear(*r["robot"]) and abs(r["angle_deg"]) >= 60.0]
        checks = {"leaf_opened": angles[-1] >= 85.0, "became_passable": "PASSABLE" in states,
                  "robot_went_through": end_gate[1] >= 0.8,
                  "story_waits_while_robot_in_doorway": bool(in_doorway) and set(in_doorway) == {"BLOCKED"},
                  "story_passable_after": trace[-1]["story_state"] == "PASSABLE"}
    else:
        checks = {"leaf_stopped_short": angles[-1] < 60.0, "ends_blocked": states[-1] == "BLOCKED",
                  "story_sees_blocked": trace[-1]["story_state"] == "BLOCKED",
                  "robot_held_its_ground": moved < 0.3}
    return {"case": case.name, "passed": all(checks.values()), "checks": checks,
            "final_angle_deg": round(angles[-1], 2), "max_angle_deg": round(max(angles), 2),
            "final_state": states[-1], "final_story_state": trace[-1]["story_state"], "robot_moved_m": round(moved, 3),
            "robot_end_gate_frame": [round(v, 3) for v in end_gate]}


def step_states(case: Case, angle_deg: float, speed_deg_per_s: float, robot_world_pose, t: float) -> tuple[str, str]:
    """(robot's view, Pinda's view) of the gate at time t."""
    return tuple(gate_state(reading(case, angle_deg, speed_deg_per_s, robot_world_pose, t, observer))
                 for observer in ("robot", "story"))
