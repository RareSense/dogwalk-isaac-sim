"""The robot in the native world: the game keeps owning what it owns.

The native player copies the release's poses onto the stage every tick: the characters, the story props and
the gate are kinematic bodies the game drives. Before this, NativeGameplay always parked the scene's robot
(`park_robot`: hidden, joints, bodies and colliders off) so the two kinds of bodies never met. With
NativeGameplay(..., robot=True) the robot stays a live PhysX vehicle in that same world. It drives on the
scene's colliders, and the game's kinematic bodies push it. Isaac renders the robot's own camera (`RobotCamera`)
instead of Godot rendering it.

With the physical gate as well (run_native_gameplay --physical-gate) the story only
latches or unlocks the leaf and PhysX swings it, so the robot can hold it. The player measures the gate as Pinda sees
it (robot_runtime.gate_report) and sends that to the game, which holds her at the gate while it is BLOCKED
(pond_replay.gd host_gate). `GateBlocker` is the co-sim's blocking check as a robot policy.

    driver = RobotDriver(stage)                 # robots.on_stage: the rover or the Jackal
    route = Route.load(path)                    # [{"seconds": 3, "forward_m_s": 0.5, "turn_rad_s": 0}, ...]
    driver.drive(*route.command_at(seconds))    # every tick, from the game's clock
    camera = RobotCamera(driver.robot)          # Isaac RGB and depth from the robot's camera
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import robots

CAMERA_SIZE = (640, 360)


def park_robot(stage) -> None:
    """Take the scene's robot out of a player session: hidden, its joints, bodies and colliders off (it keeps
    its camera prim). Edits go to the stage's current edit target."""
    from pxr import Usd, UsdGeom, UsdPhysics
    root = stage.GetPrimAtPath(robots.ROOT)
    UsdGeom.Imageable(root).GetVisibilityAttr().Set("invisible")
    for prim in Usd.PrimRange(root):
        if prim.IsA(UsdPhysics.Joint):
            UsdPhysics.Joint(prim).CreateJointEnabledAttr(False)
        if prim.HasAPI(UsdPhysics.RigidBodyAPI):
            UsdPhysics.RigidBodyAPI(prim).CreateRigidBodyEnabledAttr(False)
        if prim.HasAPI(UsdPhysics.CollisionAPI):
            UsdPhysics.CollisionAPI(prim).CreateCollisionEnabledAttr(False)


# The PhysX solver while a robot drives (turn-trial-2 and -3, 12-09, the Jackal alone on snow at friction 0.65).
# With the TGS solver its wheel scrub was resisted far beyond Coulomb friction: commanded as a plain differential drive
# it turned at 40% of the command on the spot and 8.5% in an arc, where Coulomb's law gives 67% for both
# (W^2 / (W^2 + L^2)). With PGS: 65% and 81%. With Clearpath's own controller (x1.5): 97% on the spot (TGS 69%).
# The wheel shape, chassis contact and PhysX's friction anchor distance made no difference; "patch" is PhysX's only
# friction type.
ROBOT_SOLVER = "PGS"


def use_solver(stage, solver: str = ROBOT_SOLVER) -> dict:
    """Set the PhysX solver (physxScene:solverType, read when the simulation starts) of every active physics scene on
    the stage. Returns {scene path: the solver it had, None when unauthored (PhysX's default, TGS)}.

    The native scene simulates in /PhysicsScene and deactivates the level's /World/Physics (build_scene.py); the rover
    layer alone, as turn_trial.py opens it, has only /World/Physics. Setting the inactive one changed nothing
    (film-turn-after-1 to -5, 12-09: "added to a TGS scene")."""
    from pxr import Sdf, UsdPhysics
    if solver not in ("PGS", "TGS"):
        raise ValueError(f"Unknown PhysX solver {solver!r}")
    scenes = [prim for prim in stage.Traverse() if prim.IsA(UsdPhysics.Scene)]
    if not scenes:
        raise LookupError("The stage has no active physics scene")
    before = {}
    for scene in scenes:
        attribute = scene.GetAttribute("physxScene:solverType")
        before[str(scene.GetPath())] = attribute.Get() if attribute and attribute.HasAuthoredValue() else None
        scene.CreateAttribute("physxScene:solverType", Sdf.ValueTypeNames.Token, custom=False).Set(solver)
    return before


LIDAR_DRAWING = ("drawLines", "drawPoints")


def lidar_drawing(stage, shown: bool) -> list[str]:
    """Show or hide the robot's lidar rays. Returns the paths of the lidars that were changed.

    The Jackal from the Isaac library carries a PhysX lidar (its SICK LMS1xx) whose `drawLines` debug drawing
    renders every ray as a coloured fan in each camera (robot-block-4). The real sensor's infrared beam
    cannot be seen, so filmed shots hide the drawing. The sensor itself keeps scanning."""
    from pxr import Usd
    changed = []
    for prim in Usd.PrimRange(stage.GetPrimAtPath(robots.ROOT)):
        attributes = [prim.GetAttribute(name) for name in LIDAR_DRAWING if prim.HasAttribute(name)]
        if attributes:
            for attribute in attributes:
                attribute.Set(bool(shown))
            changed.append(str(prim.GetPath()))
    return changed


@dataclass(frozen=True)
class Leg:
    seconds: float
    forward_m_s: float
    turn_rad_s: float


class Route:
    """Timed wheel commands: each leg holds a body speed and yaw rate for its seconds; after the last, stop."""

    def __init__(self, legs: list[Leg]):
        if any(leg.seconds <= 0 for leg in legs):
            raise ValueError("every leg needs a positive duration")
        self.legs = list(legs)

    @classmethod
    def load(cls, path: Path) -> "Route":
        legs = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls([Leg(float(leg["seconds"]), float(leg.get("forward_m_s", 0.0)), float(leg.get("turn_rad_s", 0.0)))
                    for leg in legs])

    @classmethod
    def standing(cls) -> "Route":
        return cls([])

    def command_at(self, seconds: float) -> tuple[float, float]:
        """(forward m/s, turn rad/s) at `seconds` after the route started."""
        start = 0.0
        for leg in self.legs:
            if seconds < start + leg.seconds:
                return leg.forward_m_s, leg.turn_rad_s
            start += leg.seconds
        return 0.0, 0.0


class GateBlocker:
    """The co-sim's story-blocking check (quest_check.gd block_gate) as a robot policy for the native player: stand
    in the gate leaf's swing (`--robot-start gate-swing`, robot_runtime.place_in_gate_swing: facing along the fence)
    while the story opens the gate. Once the release has held Pinda for HOLD_S:
    1. turn in place back to `heading_deg` (within ALIGNED_DEG, for at most ALIGN_S): when the story unlocks the
       gate, the leaf and the characters push the parked robot (one-way coupling) and turn it, by -25 deg in
       robot-block-2 and +18 deg in robot-block-3, where it then faced the fence 0.41 m away;
    2. drive for DRIVE_S, ahead if the front beam is clear, else back if the rear beam is (chosen once), stopping
       short of anything within CLEARANCE_M on the way (the fence bends about 2 m past the post);
    3. if the release still holds Pinda (the leaf caught the robot again: robot-block-4 backed straight off and
       stayed inside the sweep), start again, up to ATTEMPTS times."""
    HOLD_S = 4.0            # quest_check.gd BLOCK_SECONDS
    DRIVE_S = 2.5           # quest_check.gd DRIVE_AWAY_SECONDS
    CLEARANCE_M = 0.6       # quest_check.gd DRIVE_AWAY_CLEARANCE_M
    SPEED_M_S = 0.99        # quest_check's throttle 0.48 x 21 rad/s (pond_replay.gd) on the Jackal's 0.098 m wheels
    TURN_RAD_S = 1.0        # commanded; the Jackal achieves about 37% of a turn command on snow (robot-turn-1)
    ALIGNED_DEG = 5.0
    ALIGN_S = 4.0
    ATTEMPTS = 3

    def __init__(self, heading_deg: float | None = None):
        self.heading_deg = heading_deg   # along the fence; None: drive off as it stands
        self.held_since = None
        self.phase = "wait"              # wait, align, drive
        self.phase_start = None
        self.direction = None            # +1 ahead, -1 back, 0 neither, chosen when a drive starts
        self.attempts = 0

    def clear(self, distance_m: float | None) -> bool:
        return distance_m is None or distance_m > self.CLEARANCE_M

    def command_at(self, seconds: float, held: bool, clearance_m: float | None = None,
                   behind_m: float | None = 0.0, yaw_deg: float | None = None) -> tuple[float, float]:
        """(forward m/s, turn rad/s) at game time `seconds`, given whether the game holds Pinda at the gate, the free
        distances ahead and behind (None: nothing within range; without a reading behind, 0.0 by default, the robot
        never backs off) and its heading (degrees about +z)."""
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


def clearance_ahead(robot: robots.Robot, reach_m: float = 8.0, backwards: bool = False) -> float | None:
    """Free distance straight ahead as the co-sim's front beam measures it (isaac_objects.WorldObjects.observe,
    rover_scan[2]: the 0-degree beam from the robot's camera mount); None when nothing is within `reach_m`. Kit only.
    robot-block-1 cast it from the ground probe point instead (0.30 m ahead, 0.25 m up), which in the gate's swing
    starts inside a fence plank's reach: it read 0 and the robot never drove off.
    `backwards`: the same beam straight back from the robot's rear mount; 0.0 (blocked) for a robot without one."""
    from omni.physx import get_physx_interface, get_physx_scene_query_interface
    from pxr import Gf
    if backwards and robot.rear_mount is None:
        return 0.0
    pose = get_physx_interface().get_rigidbody_transformation(robot.base)
    if not pose or not pose.get("ret_val"):
        return None
    qx, qy, qz, qw = (float(v) for v in pose["rotation"])
    turn = Gf.Rotation(Gf.Quatd(qw, qx, qy, qz))
    origin = Gf.Vec3d(*pose["position"]) + turn.TransformDir(Gf.Vec3d(*(robot.rear_mount if backwards else robot.camera_mount)))
    heading = turn.TransformDir(Gf.Vec3d(-1.0 if backwards else 1.0, 0.0, 0.0))
    hit = get_physx_scene_query_interface().raycast_closest(tuple(origin), tuple(heading), reach_m)
    return float(hit["distance"]) if hit and hit.get("hit") else None


class RobotDriver:
    """The stage robot's wheel drives. USD angular drives take degrees per second (robot_runtime does the same)."""

    def __init__(self, stage):
        from pxr import UsdPhysics
        self.robot = robots.on_stage(stage)
        self.motors = []
        for joint in self.robot.wheel_joints:
            prim = stage.GetPrimAtPath(joint)
            if not prim or not prim.HasAPI(UsdPhysics.DriveAPI):
                raise RuntimeError(f"The {self.robot.title} has no driven wheel at {joint}")
            self.motors.append((joint in self.robot.left_wheel_joints,
                                UsdPhysics.DriveAPI(prim, "angular").GetTargetVelocityAttr()))
        self.command = (None, None)

    def drive(self, forward_m_s: float, turn_rad_s: float) -> None:
        if (forward_m_s, turn_rad_s) == self.command:
            return                                                     # unchanged: no stage edit
        self.command = (forward_m_s, turn_rad_s)
        left, right = robots.wheel_speeds(self.robot, forward_m_s, turn_rad_s)
        for is_left, target in self.motors:
            target.Set(math.degrees(left if is_left else right))


class RobotCamera:
    """Isaac's own RGB and depth from the robot's camera (Replicator; needs Kit running). With `semantic`, also the
    scene's semantic labels as colours (the classes assigned at conversion), for filming."""

    def __init__(self, robot: robots.Robot, size=CAMERA_SIZE, semantic: bool = False):
        import omni.replicator.core as rep
        self.product = rep.create.render_product(robot.camera, size)
        self.rgb = rep.AnnotatorRegistry.get_annotator("rgb")
        self.depth = rep.AnnotatorRegistry.get_annotator("distance_to_image_plane")
        self.rgb.attach(self.product)
        self.depth.attach(self.product)
        self.semantic = None
        if semantic:
            self.semantic = rep.AnnotatorRegistry.get_annotator("semantic_segmentation", init_params={"colorize": True})
            self.semantic.attach(self.product)

    def read(self):
        """(rgb uint8 HxWx3, depth float32 HxW in metres) of the last render; (None, None) until the camera's first
        render has arrived (a render product delivers a frame or two after it is made)."""
        import numpy as np
        rgb = np.asarray(self.rgb.get_data())
        if rgb.ndim != 3 or not rgb.size:
            return None, None
        return rgb[:, :, :3], np.asarray(self.depth.get_data(), dtype=np.float32).squeeze()

    def read_semantic(self):
        """(colours uint8 HxWx3, {colour "(r, g, b, a)": {"class": ...}}) of the last render, or None without labels."""
        import numpy as np
        if self.semantic is None:
            return None
        data = self.semantic.get_data()
        colours = np.asarray(data["data"] if isinstance(data, dict) else data)
        if colours.ndim == 3 and colours.shape[2] >= 3:
            labels = (data.get("info") or {}).get("idToLabels", {}) if isinstance(data, dict) else {}
            return colours[:, :, :3].astype(np.uint8), labels
        return None


class GameClock:
    """Keeps PhysX on the game's clock (robot-1, 2026-12-08: the robot drove at a third of its command).

    Kit's timeline steps physics a fixed 1/60 s per app.update, but the player presents one frame per several
    game ticks (3 at 20 fps), so simulated time fell behind the game. Each frame, `catch_up` runs the
    difference as extra PhysX substeps through Isaac's SimulationManager, as robot_runtime does in the co-sim:
    (game ticks since the last frame - 1) x SUBSTEPS_PER_TICK of the scene's 1/240 s. Paused frames step nothing
    (the player pauses the timeline with the game)."""

    SCENE = "/World/Physics"
    STEP_S = 1 / 240.            # the scene's physxScene:timeStepsPerSecond
    SUBSTEPS_PER_TICK = 4        # a 60 Hz game tick in 1/240 s substeps

    def __init__(self):
        from isaacsim.core.simulation_manager import SimulationManager
        self.manager = SimulationManager
        SimulationManager.set_default_physics_scene(self.SCENE)
        SimulationManager.setup_simulation(dt=self.STEP_S, device="cpu")
        self.last_tick = None
        self.extra_steps = 0

    def started(self) -> None:
        """Call once after the timeline first plays."""
        self.manager.initialize_physics()

    def catch_up(self, game_tick: int, paused: bool) -> int:
        """Run the substeps this frame's game ticks need beyond the timeline's own step; returns how many."""
        previous, self.last_tick = self.last_tick, game_tick
        if previous is None or paused:
            return 0
        steps = max(0, game_tick - previous - 1) * self.SUBSTEPS_PER_TICK
        if steps:
            self.manager.step(steps=steps)
            self.extra_steps += steps
        return steps


def robot_pose(robot: robots.Robot) -> dict:
    """The robot base's simulated position and heading (PhysX's, which lead the USD transform): {"position",
    "yaw_deg"}, both None before the body exists. Yaw is about +z, 0 along +x."""
    from omni.physx import get_physx_interface
    pose = get_physx_interface().get_rigidbody_transformation(robot.base)
    if not pose or not pose.get("ret_val"):
        return {"position": None, "yaw_deg": None}
    qx, qy, qz, qw = (float(v) for v in pose["rotation"])
    return {"position": [round(float(v), 4) for v in pose["position"]], "yaw_deg": round(yaw_deg(qx, qy, qz, qw), 2)}


def yaw_deg(qx: float, qy: float, qz: float, qw: float) -> float:
    """Heading about +z of a rotation quaternion, in degrees."""
    return math.degrees(math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz)))


def articulation_root(stage) -> str | None:
    """The robot's articulation root (the library Jackal carries it in its own file), or None."""
    from pxr import Usd, UsdPhysics
    root = stage.GetPrimAtPath(robots.ROOT)
    if not root:
        return None
    return next((str(prim.GetPath()) for prim in Usd.PrimRange(root) if prim.HasAPI(UsdPhysics.ArticulationRootAPI)),
                None)


class RobotReset:
    """Put the robot back where it was, at rest, while the simulation runs (R with --robot-keys). It goes through
    Isaac's articulation interface (isaacsim.core.prims.SingleArticulation), which moves the PhysX bodies
    themselves: writing the USD transform, as robot_runtime.pose_robot does before physics starts, would not move a
    simulating articulation. Every failure is returned as text, never raised: a session goes on without resets."""

    def __init__(self, stage):
        self.path = articulation_root(stage)
        self.view = self.home = self.error = None

    def remember(self) -> str | None:
        """Take the robot's present pose as home (once physics runs). None, or why not (also kept in `error`)."""
        self.error = self._remember()
        return self.error

    def _remember(self) -> str | None:
        if self.path is None:
            return "the robot has no articulation root"
        try:
            import numpy as np
            from isaacsim.core.prims import SingleArticulation
            if self.view is None:
                self.view = SingleArticulation(self.path)
                self.view.initialize()
            position, orientation = self.view.get_world_pose()
            self.home = (np.asarray(position, float), np.asarray(orientation, float))
            return None
        except Exception as error:                  # noqa: BLE001 - reported, the session goes on
            return repr(error)[:200]

    def reset(self) -> str | None:
        """Back to the remembered pose with every velocity zero. None, or why not."""
        if self.home is None:
            return "no home pose yet"
        try:
            import numpy as np
            self.view.set_world_pose(*self.home)
            self.view.set_linear_velocity(np.zeros(3))
            self.view.set_angular_velocity(np.zeros(3))
            self.view.set_joint_velocities(np.zeros(self.view.num_dof))
            return None
        except Exception as error:                  # noqa: BLE001 - reported, the session goes on
            return repr(error)[:200]


# The Jackal's own limits. The game's
# characters are kinematic bodies posed once a frame: PhysX moves each one to its new pose within a single step, so a
# dog walking at 1.7 m/s met the parked robot at several times that and threw it 7.0 m at 7.9 m/s (film-people-1).
# Capping every robot body at the robot's top speed, the chassis' spin, and the solver's push-out of an overlap keeps
# such a contact a shove the robot could physically take.
TOP_SPEED_M_S = 2.0          # Clearpath's published top speed (robots.JACKAL max_wheel_speed)
CHASSIS_SPIN_DEG_S = 180.0   # the chassis only: the wheels spin up to 2.0 m/s / 0.098 m, about 1170 deg/s
DEPENETRATION_M_S = 1.0


def cap_robot_speeds(stage, robot: robots.Robot) -> dict:
    """Set PhysX's speed limits on every rigid body of the robot (see above). Returns what was set."""
    from pxr import PhysxSchema, Usd, UsdPhysics
    capped = []
    for prim in Usd.PrimRange(stage.GetPrimAtPath(robots.ROOT)):
        if not prim.HasAPI(UsdPhysics.RigidBodyAPI):
            continue
        body = PhysxSchema.PhysxRigidBodyAPI.Apply(prim)
        body.CreateMaxLinearVelocityAttr(TOP_SPEED_M_S)
        body.CreateMaxDepenetrationVelocityAttr(DEPENETRATION_M_S)
        if str(prim.GetPath()) == robot.base:
            body.CreateMaxAngularVelocityAttr(CHASSIS_SPIN_DEG_S)
        capped.append(str(prim.GetPath()).rsplit("/", 1)[-1])
    return {"bodies": capped, "top_speed_m_s": TOP_SPEED_M_S, "chassis_spin_deg_s": CHASSIS_SPIN_DEG_S,
            "depenetration_m_s": DEPENETRATION_M_S}
