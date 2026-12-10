"""Robots that can drive in the DOGWALK scene, described once.

Every stage carries one robot under ROOT. The rest of the code asks this module where that robot's
body, wheels and camera are instead of hard-coding one vehicle's prim paths, so a new robot is one
new entry here plus its builder.

The robot on a stage is recorded in the `dogwalk:robot` attribute on ROOT. Stages built before this
attribute existed carry the original experimental rover.
"""
from __future__ import annotations

from dataclasses import dataclass

ROOT = "/World/Rover"
ROBOT_ATTRIBUTE = "dogwalk:robot"


@dataclass(frozen=True)
class Robot:
    name: str
    title: str
    base: str                       # rigid body whose pose is the robot's pose
    camera: str                     # forward RGB and depth camera
    left_wheel_joints: tuple[str, ...]
    right_wheel_joints: tuple[str, ...]
    wheel_radius_m: float
    track_m: float                  # distance between left and right wheel centres
    max_wheel_speed: float          # rad/s, the vehicle's own top speed divided by the wheel radius
    camera_mount: tuple[float, float, float]    # camera position in the base frame (x forward, z up)
    ground_probe: tuple[float, float, float]    # (forward, left, up) in the base frame: a downward ray from
                                                # here labels the surface, so it must clear the robot's own body
    rear_mount: tuple[float, float, float] | None = None   # (forward, left, up): just behind the body, for a
                                                # backward beam; None where the robot has none
    wheel_separation_multiplier: float = 1.0    # the controller's: its wheel speeds use track x this, so a skid-steer
                                                # robot turns as commanded despite its wheels' scrub
    chassis_collider: str = ""      # the body's collision shape
    wheel_colliders: tuple[str, ...] = ()
    axle_above_base_m: float = 0.0  # wheel axle height in the base frame; placement is by axle point
    asset: str = ""                 # source model, for robots referenced from a library

    @property
    def wheel_joints(self) -> tuple[str, ...]:
        return self.left_wheel_joints + self.right_wheel_joints


# The home-made four-wheel test vehicle used until December 2026 (rover_world.build_rover).
ROVER = Robot(
    name="rover", title="experimental four-wheel rover",
    base=ROOT + "/Base", camera=ROOT + "/Base/FrontCamera",
    left_wheel_joints=(ROOT + "/Axles/FrontLeft", ROOT + "/Axles/RearLeft"),
    right_wheel_joints=(ROOT + "/Axles/FrontRight", ROOT + "/Axles/RearRight"),
    wheel_radius_m=0.105, track_m=0.332, max_wheel_speed=30.0,
    camera_mount=(0.30, 0.0, 0.12), ground_probe=(0.0, 0.24, 0.25),  # beside the body, as originally
    chassis_collider=ROOT + "/Base/Chassis",
    wheel_colliders=tuple(f"{ROOT}/{n}/Tire" for n in ("FrontLeft", "FrontRight", "RearLeft", "RearRight")),
)

# Clearpath Jackal from NVIDIA's Isaac Sim 6.2 robot library (BSD-3, Clearpath Robotics). Geometry is
# the library model's: wheel radius 0.098 m, wheelbase 0.262 m, track 0.376 m. Clearpath gives a top
# speed of 2.0 m/s, so the wheels are limited to 2.0 / 0.098 rad/s.
JACKAL = Robot(
    name="jackal", title="Clearpath Jackal",
    base=ROOT + "/base_link", camera=ROOT + "/base_link/FrontCamera",
    left_wheel_joints=(ROOT + "/front_left_wheel_joint", ROOT + "/rear_left_wheel_joint"),
    right_wheel_joints=(ROOT + "/front_right_wheel_joint", ROOT + "/rear_right_wheel_joint"),
    wheel_radius_m=0.098, track_m=0.3756, max_wheel_speed=2.0 / 0.098,
    camera_mount=(0.26, 0.0, 0.20),
    ground_probe=(0.30, 0.0, 0.25),  # just ahead of the bumper
    rear_mount=(-0.30, 0.0, 0.20),   # just behind the 0.51 m body, mirroring the camera
    # Clearpath's own controller (jackal_control config/control.yaml, diff_drive_controller): wheel_separation_multiplier
    # 1.5, the compensation for its four wheels' scrub on a turn.
    wheel_separation_multiplier=1.5,
    axle_above_base_m=0.0345,
    chassis_collider=ROOT + "/base_link/collisions/chassis",
    wheel_colliders=tuple(f"{ROOT}/{n}_wheel_link/collisions" for n in ("front_left", "front_right", "rear_left", "rear_right")),
    asset="Isaac/Robots/Clearpath/Jackal/jackal.usd",
)

ROBOTS = {robot.name: robot for robot in (ROVER, JACKAL)}


def on_stage(stage) -> Robot:
    """The robot carried by `stage` (the original rover when the stage predates the attribute)."""
    root = stage.GetPrimAtPath(ROOT)
    if not root:
        raise LookupError(f"The stage has no robot at {ROOT}")
    attribute = root.GetAttribute(ROBOT_ATTRIBUTE)
    name = attribute.Get() if attribute and attribute.HasAuthoredValue() else ROVER.name
    if name not in ROBOTS:
        raise LookupError(f"Unknown robot '{name}' on the stage")
    return ROBOTS[name]


def wheel_speeds(robot: Robot, forward_m_s: float, turn_rad_s: float) -> tuple[float, float]:
    """Left and right wheel speeds (rad/s) for a body speed and yaw rate, as the robot's own controller sets them
    (its wheel separation multiplier included), clamped to the robot's limit. Both sides keep their ratio when
    clamped, so the turn radius is preserved."""
    separation = robot.track_m * robot.wheel_separation_multiplier
    left = (forward_m_s - turn_rad_s * separation / 2) / robot.wheel_radius_m
    right = (forward_m_s + turn_rad_s * separation / 2) / robot.wheel_radius_m
    peak = max(abs(left), abs(right))
    if peak > robot.max_wheel_speed:
        scale = robot.max_wheel_speed / peak
        left, right = left * scale, right * scale
    return left, right
