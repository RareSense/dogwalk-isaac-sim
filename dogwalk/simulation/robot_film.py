"""Filming the robot in the native player (for the update videos): a camera that follows the robot, and
the video streams the player writes with `run_native_gameplay --film-robot`.

The player renders slower than real time, so the streams are not timed by the wall clock: when filming, a check
steps the game a fixed `--film-ticks` game ticks per picture (2: 30 pictures a game second), and every stream is
encoded at 60 / ticks frames a second, one frame per picture. A second of game time is a second of video, however
long it took to render.

film.jsonl has one record per frame: its game tick (so the streams line up with each other and with native.jsonl),
the follow camera's eye and target (with the lens in the run's result, FollowCamera.lens, an edit can place labels
on what the picture shows), the depth the robot's camera measures straight ahead (centre_depth), and whatever the
player measured for that frame (the robot's pose and wheel command, the gate, the water's force). native.jsonl
logs once a game second; the film needs every frame.

Streams (each its own file, cut together afterwards):
- film-robot.mp4: the follow camera, behind, beside and above the robot, eased so the shot does not shake with
  the wheels, and pulled in front of anything between it and the robot (run_native_gameplay.clear_eye). With
  view "fixed" it stays where it first stood, so a turn on the spot shows the robot turning, not the world; with a
  CameraPath (--film-path) it makes a scripted move (a crane, a dolly, an orbit) on the game's clock;
- robot-camera.mp4: the robot's own camera (native_robot.RobotCamera), for an inset;
- robot-depth.mp4: that camera's depth on a fixed scale (depth_colours: light near, dark at DEPTH_FAR_M and
  beyond), so a legend in metres holds for every frame;
- robot-semantic.mp4: that camera's semantic labels as colours, when the camera records them (the class of each
  colour in the run's result);
- lidar.npz: the robot's lidar (the Jackal's SICK LMS1xx, PhysX rays), every ray's range at every frame (LidarRecorder);
- game-view.mp4: the player's picture, as the panel shows it.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import subprocess

import numpy as np

FILM_SIZE = (1280, 720)
# The part 1 video's depth colours (video-log/rtx/post2.py depth_rgb, magma reversed), near to far.
DEPTH_STOPS = np.array([[252, 253, 191], [254, 176, 120], [241, 96, 93], [183, 55, 121], [114, 31, 129],
                        [44, 17, 95], [8, 8, 30]], float)
DEPTH_FAR_M = 10.0


def follow_pose(position, yaw_deg: float, back_m: float = 2.6, side_m: float = 0.8, up_m: float = 1.4,
                look_up_m: float = 0.2) -> tuple[np.ndarray, np.ndarray]:
    """(eye, target) for a robot at `position` facing `yaw_deg` (about +z, 0 along +x): `back_m` behind it,
    `side_m` to its left and `up_m` above it, looking at a point `look_up_m` above it."""
    p = np.asarray(position, float)
    forward = np.array([math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg)), 0.0])
    left = np.array([-forward[1], forward[0], 0.0])
    up = np.array([0.0, 0.0, 1.0])
    return p - back_m * forward + side_m * left + up_m * up, p + look_up_m * up


def rendered(data) -> np.ndarray | None:
    """An RGB(A) annotator's data as HxWx3, or None while it has no picture yet (Replicator hands back an empty
    1-D array until a new render product has rendered)."""
    picture = np.asarray(data)
    return picture[:, :, :3] if picture.ndim == 3 and picture.size else None


def eased(previous: np.ndarray | None, wanted: np.ndarray, share: float) -> np.ndarray:
    """Move `share` of the way from `previous` to `wanted` (all the way on the first frame)."""
    return np.asarray(wanted, float) if previous is None else previous + share * (np.asarray(wanted, float) - previous)


def depth_colours(depth, far_m: float = DEPTH_FAR_M) -> np.ndarray:
    """Depth in metres (HxW) as RGB (HxWx3 uint8) on a fixed scale from 0 to `far_m`: anything farther, and
    pixels where nothing was hit (inf, NaN or 0), take the far colour."""
    d = np.asarray(depth, np.float32)
    hit = np.isfinite(d) & (d > 0)
    t = np.where(hit, np.clip(np.where(hit, d, 0.0) / far_m, 0.0, 1.0), 1.0)
    x = t * (len(DEPTH_STOPS) - 1)
    j = np.clip(x.astype(int), 0, len(DEPTH_STOPS) - 2)
    f = (x - j)[..., None]
    return np.round(DEPTH_STOPS[j] * (1 - f) + DEPTH_STOPS[j + 1] * f).astype(np.uint8)


class CameraPath:
    """A scripted camera move: keys {"t": game seconds, "eye": [x, y, z] or "eye_robot": [dx, dy, dz] (world axes,
    from the robot), "target": [x, y, z] or "robot"}, followed on a Catmull-Rom curve through the eyes (smooth, no stop
    at each key) with the targets eased between keys. Before the first key and after the last the camera holds."""

    def __init__(self, keys: list[dict], look_up_m: float = 0.3):
        if len(keys) < 2:
            raise ValueError("A camera path needs at least two keys")
        self.keys = sorted(keys, key=lambda key: float(key["t"]))
        times = [float(key["t"]) for key in self.keys]
        if len(set(times)) != len(times):
            raise ValueError("Camera path keys need distinct times")
        self.times, self.look_up_m = times, look_up_m

    @classmethod
    def load(cls, path: Path) -> "CameraPath":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(data["keys"], data.get("look_up_m", 0.3))

    def _point(self, key: dict, name: str, robot) -> np.ndarray:
        value = key[name] if name in key else None
        if name == "eye" and value is None:
            return np.asarray(robot, float) + np.asarray(key["eye_robot"], float)
        if value == "robot":
            return np.asarray(robot, float) + np.array([0.0, 0.0, self.look_up_m])
        return np.asarray(value, float)

    def at(self, seconds: float, robot) -> tuple[np.ndarray, np.ndarray]:
        """(eye, target) at game time `seconds` with the robot at `robot`."""
        t = min(max(seconds, self.times[0]), self.times[-1])
        k = max(0, min(len(self.times) - 2, int(np.searchsorted(self.times, t, side="right")) - 1))
        u = (t - self.times[k]) / (self.times[k + 1] - self.times[k])
        eyes = [self._point(key, "eye", robot) for key in self.keys]
        p0, p1, p2, p3 = eyes[max(k - 1, 0)], eyes[k], eyes[k + 1], eyes[min(k + 2, len(eyes) - 1)]
        eye = 0.5 * (2 * p1 + (p2 - p0) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u ** 2 + (3 * p1 - p0 - 3 * p2 + p3) * u ** 3)
        ease = u * u * (3 - 2 * u)
        target = (1 - ease) * self._point(self.keys[k], "target", robot) + ease * self._point(self.keys[k + 1], "target", robot)
        return eye, target


def centre_depth(depth, share: float = 0.1) -> float | None:
    """The median depth (metres) over the middle `share` of the picture's width and height, where something was hit;
    None when nothing was."""
    d = np.asarray(depth, np.float32)
    h, w = d.shape[:2]
    rows = slice(int(h * (1 - share) / 2), max(int(h * (1 + share) / 2), int(h * (1 - share) / 2) + 1))
    cols = slice(int(w * (1 - share) / 2), max(int(w * (1 + share) / 2), int(w * (1 - share) / 2) + 1))
    patch = d[rows, cols]
    hit = patch[np.isfinite(patch) & (patch > 0)]
    return float(np.median(hit)) if hit.size else None


class FollowCamera:
    """A USD camera with its own render product (Kit only) that follows the robot (follow_pose, eased), or with
    `fixed`, stays at its first pose."""
    PATH = "/World/Gameplay/FilmCamera"
    EASE = 0.12                 # share of the way to the wanted eye per picture: about half a second to settle
    APERTURE_MM = 36.0

    OFFSET = (2.6, 0.8, 1.4)     # metres behind, to the left of and above the robot (follow_pose)

    def __init__(self, stage, size=FILM_SIZE, focal_mm: float = 24.0, fixed: bool = False, offset=None,
                 path: CameraPath | None = None):
        import omni.replicator.core as rep
        from pxr import Gf, UsdGeom
        self.fixed, self.path = fixed, path
        self.offset = tuple(float(v) for v in (offset or self.OFFSET))
        self.lens = {"size": list(size), "focal_mm": focal_mm, "horizontal_aperture_mm": self.APERTURE_MM,
                     "vertical_aperture_mm": self.APERTURE_MM * size[1] / size[0]}
        camera = UsdGeom.Camera.Define(stage, self.PATH)
        camera.CreateHorizontalApertureAttr(self.lens["horizontal_aperture_mm"])
        camera.CreateVerticalApertureAttr(self.lens["vertical_aperture_mm"])
        camera.CreateFocalLengthAttr(focal_mm)
        camera.CreateClippingRangeAttr(Gf.Vec2f(0.05, 200.0))
        self.transform = camera.AddTransformOp()
        self.product = rep.create.render_product(self.PATH, size)
        self.rgb = rep.AnnotatorRegistry.get_annotator("rgb")
        self.rgb.attach(self.product)
        self.eye = self.target = None

    def update(self, position, yaw_deg: float, clear=None, seconds: float | None = None) -> None:
        """Aim for this frame. `clear(target, eye)`: the eye in front of anything between it and the target;
        `seconds`: the game clock, for a scripted path."""
        from pxr import Gf
        if self.path is not None:
            self.eye, self.target = self.path.at(seconds or 0.0, position)
            view = Gf.Matrix4d().SetLookAt(Gf.Vec3d(*self.eye), Gf.Vec3d(*self.target), Gf.Vec3d(0.0, 0.0, 1.0))
            self.transform.Set(view.GetInverse())
            return
        if self.fixed and self.eye is not None:
            return
        eye, target = follow_pose(position, yaw_deg, *self.offset)
        if clear is not None:
            eye = np.asarray(clear(Gf.Vec3d(*target), Gf.Vec3d(*eye)), float)
        self.eye, self.target = eased(self.eye, eye, self.EASE), eased(self.target, target, self.EASE)
        view = Gf.Matrix4d().SetLookAt(Gf.Vec3d(*self.eye), Gf.Vec3d(*self.target), Gf.Vec3d(0.0, 0.0, 1.0))
        self.transform.Set(view.GetInverse())

    def read(self) -> np.ndarray | None:
        """The last render's RGB, or None until the first has arrived: a camera made mid-run (--film-from) delivers
        its first picture a frame or two later (film-gate-5 stopped on the empty array)."""
        return rendered(self.rgb.get_data())

    def close(self) -> None:
        self.rgb.detach(self.product)
        self.product.destroy()


class LidarRecorder:
    """The robot's PhysX lidar at every frame: the range of each ray, through Isaac's range sensor interface (Kit with
    the timeline playing). save() writes azimuth (radians) and ranges (frames x rays, metres; NaN for frames it gave
    none). A sensor that fails is recorded as such and the film goes on without it."""

    def __init__(self, prim_path: str):
        self.path, self.azimuth, self.ranges, self.error = prim_path, None, [], None
        try:
            from isaacsim.sensors.physx import _range_sensor
        except ImportError:
            try:
                from omni.isaac.range_sensor import _range_sensor
            except ImportError as error:
                self.interface, self.error = None, repr(error)[:200]
                return
        self.interface = _range_sensor.acquire_lidar_sensor_interface()

    def scan(self):
        """This frame's ranges (metres, one per ray in `azimuth` order), or None when the sensor gave none."""
        if self.interface is None:
            return None
        try:
            ranges = np.asarray(self.interface.get_linear_depth_data(self.path), np.float32).reshape(-1)
            if self.azimuth is None and ranges.size:
                self.azimuth = np.asarray(self.interface.get_azimuth_data(self.path), np.float32).reshape(-1)
        except Exception as error:             # noqa: BLE001 - a sensor that fails must not stop the film
            self.error, ranges = repr(error)[:200], None
        return ranges if ranges is not None and ranges.size else None

    def read(self) -> None:
        if self.error and self.azimuth is None and len(self.ranges) > 30:
            self.ranges.append(None)           # it never gave a reading: stop asking
            return
        self.ranges.append(self.scan())

    def save(self, path: Path) -> dict:
        rays = 0 if self.azimuth is None else self.azimuth.size
        if rays:
            table = np.full((len(self.ranges), rays), np.nan, np.float16)
            for k, ranges in enumerate(self.ranges):
                if ranges is not None and ranges.size == rays:
                    table[k] = ranges
            np.savez_compressed(path, azimuth=self.azimuth, ranges=table)
        return {"path": self.path, "frames": len(self.ranges), "rays": rays, "error": self.error}


class FrameWriter:
    """H.264 at a fixed frame rate from RGB frames (FFmpeg on PATH)."""

    def __init__(self, path: Path, size: tuple[int, int], fps: float):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise FileNotFoundError("FFmpeg is required for --film-robot")
        self.size, self.frames = tuple(size), 0
        self.encoder = subprocess.Popen([ffmpeg, "-hide_banner", "-loglevel", "warning", "-y", "-f", "rawvideo",
                                         "-pixel_format", "rgb24", "-video_size", f"{size[0]}x{size[1]}",
                                         "-framerate", f"{fps:g}", "-i", "pipe:0", "-c:v", "libx264", "-preset", "veryfast",
                                         "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)],
                                        stdin=subprocess.PIPE)

    def write(self, rgb: np.ndarray) -> None:
        if (rgb.shape[1], rgb.shape[0]) != self.size:
            raise ValueError(f"A {rgb.shape[1]}x{rgb.shape[0]} frame for a {self.size[0]}x{self.size[1]} stream")
        self.encoder.stdin.write(np.ascontiguousarray(rgb, np.uint8).tobytes())
        self.frames += 1

    def close(self) -> int:
        self.encoder.stdin.close()
        return self.encoder.wait()


class RobotFilm:
    """The streams of one filmed run: the follow camera, the robot's own camera and depth, and the player's picture."""

    VIEWS = ("follow", "fixed", "path")

    def __init__(self, stage, output: Path, ticks_per_frame: int, robot_camera=None, view: str = "follow",
                 offset=None, path: CameraPath | None = None, lidar: LidarRecorder | None = None):
        if view not in self.VIEWS or (view == "path") != (path is not None):
            raise ValueError(f"Film view {view!r} with{'' if path else 'out'} a camera path")
        self.output, self.fps, self.view = Path(output), 60.0 / ticks_per_frame, view
        self.camera = FollowCamera(stage, fixed=view == "fixed", offset=offset, path=path)
        self.robot_camera = robot_camera
        self.writers: dict[str, FrameWriter] = {}
        self.lidar, self.semantic_labels = lidar, {}
        self.warming = 0                     # frames skipped before every camera had a picture
        self.log = (self.output / "film.jsonl").open("w", encoding="utf-8")

    def aim(self, position, yaw_deg: float, clear=None, seconds: float | None = None) -> None:
        self.camera.update(position, yaw_deg, clear, seconds)

    def write(self, displayed, tick: int, measured: dict | None = None) -> bool:
        """One frame of every stream. `displayed`: the player's picture as (width, height, RGBA bytes); `measured`:
        this frame's values for film.jsonl (JSON types). Until every camera has delivered a picture nothing is
        written (all streams start on the same frame) and this returns False."""
        w, h, pixels = displayed
        film = self.camera.read()
        robot = self.robot_camera.read() if self.robot_camera is not None else None
        if film is None or (robot is not None and robot[0] is None):
            self.warming += 1
            return False
        frames = {"film-robot": film, "game-view": np.frombuffer(pixels, np.uint8).reshape(h, w, 4)[:, :, :3]}
        ahead = None
        if robot is not None:
            frames["robot-camera"], depth = robot
            frames["robot-depth"] = depth_colours(depth)
            ahead = centre_depth(depth)
            semantic = self.robot_camera.read_semantic() if hasattr(self.robot_camera, "read_semantic") else None
            if semantic is not None and semantic[0].shape[:2] == frames["robot-camera"].shape[:2]:
                frames["robot-semantic"] = semantic[0]
                self.semantic_labels.update(semantic[1])
        if self.lidar is not None:
            self.lidar.read()
        for name, rgb in frames.items():
            if name not in self.writers:
                self.writers[name] = FrameWriter(self.output / f"{name}.mp4", (rgb.shape[1], rgb.shape[0]), self.fps)
            self.writers[name].write(rgb)
        record = {"frame": next(iter(self.writers.values())).frames - 1, "tick": tick,
                  "eye": None if self.camera.eye is None else [round(float(v), 4) for v in self.camera.eye],
                  "target": None if self.camera.target is None else [round(float(v), 4) for v in self.camera.target],
                  "robot_centre_depth_m": None if ahead is None else round(ahead, 3)}
        self.log.write(json.dumps(record | (measured or {})) + "\n")
        return True

    def close(self) -> dict:
        self.log.close()
        self.camera.close()
        extra = {"fps": self.fps, "lens": self.camera.lens, "view": self.view, "offset": list(self.camera.offset),
                 "semantic_labels": self.semantic_labels, "frames_before_first_picture": self.warming}
        if self.lidar is not None:
            extra["lidar"] = self.lidar.save(self.output / "lidar.npz")
        return {name: {"frames": writer.frames, "exit": writer.close()} for name, writer in self.writers.items()} | extra
