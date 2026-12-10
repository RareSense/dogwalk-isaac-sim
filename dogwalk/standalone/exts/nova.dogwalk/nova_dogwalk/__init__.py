"""Kit extension for the tagged DOGWALK USD stage."""
from collections import deque
import gzip
import json
import os
from pathlib import Path
import struct
import sys
import time
import traceback
import zlib

import carb
import numpy as np
import omni.ext
import omni.kit.app
import omni.timeline
import omni.usd
from pxr import Gf, Sdf, Usd, UsdGeom

from .engine import Game, separate_game_processes
from .panel import GamePanel

_extension = None


def get_session():
    """Return the current scene's game, robot action and sensor interface on Kit's main thread."""
    if _extension is None or _extension.session is None or _extension.session.done:
        raise RuntimeError("Open the playable DOGWALK scene first")
    return _extension.session


def save_frame(path, image):
    width, height, pixels = image
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    rows = memoryview(pixels).cast("B")
    stride = width * 4
    scanlines = b"".join(b"\0" + rows[y:y+stride].tobytes() for y in range(0, len(rows), stride))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(scanlines, 2)) + chunk(b"IEND", b""))


class Session:
    def __init__(self, context, stage, folder, parked=None):
        self.context, self.stage, self.folder = context, stage, folder
        self.check = os.environ.get("DOGWALK_CHECK", "")
        self.output = Path(os.environ.get("DOGWALK_SESSION_DIR", folder / "dogwalk-session"))
        self.output.mkdir(parents=True, exist_ok=True)
        self.headless = os.environ.get("DOGWALK_NO_PANEL", "") == "1"
        self.physical_gate = os.environ.get("DOGWALK_PHYSICAL_GATE", "") == "1"
        self.inputs = deque()
        self.panel = None if self.headless else GamePanel(self.inputs.append, capture_pointer=not self.check)
        self.timeline = omni.timeline.get_timeline_interface()
        self.auto_update = self.timeline.is_auto_updating()
        if self.timeline.is_playing():
            self.timeline.stop()
            self.timeline.commit()
        self.timeline.set_auto_update(False)
        self.timeline.commit()
        if str(folder) not in sys.path:
            sys.path.insert(0, str(folder))
        from robot_runtime import configure_scene, run_robot
        from character_stage import CharacterModels
        self.run_robot = run_robot
        self.previous_target = stage.GetEditTarget()
        self.layer = Sdf.Layer.CreateAnonymous("dogwalk-live.usda")
        stage.GetSessionLayer().subLayerPaths.insert(0, self.layer.identifier)
        self.dt, self.motors = configure_scene(stage, self.layer)
        geometry = json.loads((folder / "DOGWALK-characters.json").read_text(encoding="utf-8"))
        self.characters = CharacterModels(stage, geometry["parts"])
        self.characters.update(geometry["initial"])
        self.camera = UsdGeom.Camera.Define(stage, "/World/GameplayCamera")
        self.camera.CreateHorizontalApertureAttr(36.)
        self.camera.CreateVerticalApertureAttr(20.25)
        self.camera_matrix = self.camera.AddTransformOp()
        self.solver = None
        self.future = None
        self.native = None
        self.frame = 0
        self.phases = []
        self.images = {}
        self.game_info = {}
        self.last_sync = None
        self.start_time = time.monotonic()
        self.done = False
        self.pid = None
        self.deadline = 0.
        self.panel_capture = False
        self.film = os.environ.get("DOGWALK_FILM") == "1"
        if self.film:
            (self.output / "film").mkdir(exist_ok=True)
        self.phase_start = {}
        self.gate_frame = None
        self.wheel_override = None
        self.next_picture = self.next_probe = 0
        self.control_events = []
        self.clicked = None
        self.pause_frame = 0
        self.record = gzip.open(self.output / "sensors.jsonl.gz", "wt", encoding="utf-8") if self.check else None
        self.game = parked or Game(folder, self.output, self.check)
        if parked:
            self.game.restart(self.output)

    def camera_pose(self, camera):
        basis = np.array([[1.,0.,0.], [0.,0.,-1.], [0.,1.,0.]])
        matrix = np.eye(4)
        matrix[:3, :] = basis @ np.array(camera["transform"]).reshape(3, 4)
        self.camera_matrix.Set(Gf.Matrix4d(*matrix.T.ravel().tolist()))
        self.camera.GetFocalLengthAttr().Set(float(20.25 / (2 * np.tan(np.deg2rad(camera["fov"] / 2)))))
        self.camera.GetClippingRangeAttr().Set(Gf.Vec2f(camera["near"], camera["far"]))

    def consume(self, packet):
        if "exit" in packet:
            if packet.get("info"):
                self.game_info = packet["info"]
                if not self.phases or self.phases[-1] != self.game_info["phase"]:
                    self.phases.append(self.game_info["phase"])
            self.finish(packet["exit"])
            return
        info, image, command = (packet[k] for k in ("info", "image", "command"))
        if info:
            self.game_info = info
            if self.panel:
                self.panel.wants_relative = info.get("mouse_captured", False) and not info["paused"]
            phase = info["phase"]
            if not self.phases or phase != self.phases[-1]:
                self.phases.append(phase)
                self.phase_start[phase] = self.frame
            if self.check == "controls":
                self.test_controls(info)
        if image:
            if self.panel:
                self.panel.present(image)
                if self.film:
                    self.capture_highlight()
                if self.check and self.frame >= (240 if self.check == "smoke" else 680) and not self.panel_capture:
                    import omni.kit.renderer.capture
                    import omni.ui
                    capture = omni.kit.renderer.capture.acquire_renderer_capture_interface()
                    capture.capture_next_frame_swapchain_to_file(str(self.output / "isaac-window.png"))
                    save_frame(self.output / "panel-frame.png", image)
                    panel_rect = [self.panel.image.screen_position_x, self.panel.image.screen_position_y,
                                  self.panel.image.computed_width, self.panel.image.computed_height]
                    (self.output / "panel.json").write_text(json.dumps({"rect_points":panel_rect,
                        "dpi":omni.ui.Workspace.get_dpi_scale(), "frame":self.frame,"source_size":list(image[:2])}), encoding="utf-8")
                    self.panel_capture = True
            phase = self.game_info.get("phase", "startup")
            if self.check and (phase not in self.images or (phase == "INTRO" and self.frame % 600 < 3)):
                path = self.output / (f"{phase.lower()}-{self.frame:05}.png")
                save_frame(path, image)
                self.images[phase] = path.name
            if self.check == "smoke" and self.frame >= 360 and self.game_info and self.solver:
                self.finish(0)
                return
        if not command:
            return
        if command.get("camera"):
            self.camera_pose(command["camera"])
        if "world" not in command:
            return
        if "characters" in command:
            with Sdf.ChangeBlock():
                self.characters.update(command["characters"])
        if self.wheel_override is not None:
            command["left"], command["right"] = self.wheel_override
        if self.solver is None:
            self.solver = self.run_robot(self.context, self.stage, self.folder, command, self.dt, self.motors,
                                         physical_gate=self.physical_gate)
            native = next(self.solver)
        else:
            native = self.solver.send(command)
        self.native = native
        if self.last_sync and self.gate_frame is None and self.last_sync["world"]["gate_blocked"] and not native["world"]["gate_blocked"]:
            self.gate_frame = self.frame
        self.last_sync = native
        if self.record:
            self.record.write(json.dumps({"frame": self.frame, "action":[command["left"], command["right"]],
                                        "observation":native}, separators=(",", ":")) + "\n")

    def capture_highlight(self):
        import omni.kit.renderer.capture
        starts = (("01-walk", self.phase_start.get("INTRO"), 390, 680),
                  ("02-gate", self.gate_frame, 0, 300),
                  ("03-ending", self.phase_start.get("ENDING"), 120, 420))
        for name,start,begin,end in starts:
            if start is not None and begin <= self.frame - start < end:
                path = self.output / "film" / f"{name}-{self.frame:06}.jpg"
                omni.kit.renderer.capture.acquire_renderer_capture_interface().capture_next_frame_swapchain_to_file(str(path))

    def test_controls(self, info):
        def click(pressed):
            if self.panel:
                self.panel.click_at_uv(*self.clicked, pressed)
            else:
                x,y = self.clicked
                self.inputs.append({"kind":"button","button":1,"pressed":pressed,"x":x,"y":y})
        if self.frame > 2400:
            raise RuntimeError("Timed out exercising the panel controls: " + str(self.control_events))
        if "new_game_button" in info and not self.control_events and self.frame >= 570:
            self.clicked = info["new_game_button"]
            click(True)
            self.control_events.append("mouse down on New Game")
        elif self.control_events == ["mouse down on New Game"]:
            click(False)
            self.control_events.append("mouse up")
        elif info["phase"] == "INTRO" and self.control_events[-1:] == ["mouse up"]:
            self.control_events.append("original intro opened")
            self.pause_frame = self.frame + 180
        elif self.control_events[-1:] == ["original intro opened"] and self.frame >= self.pause_frame:
            self.inputs.extend([{"kind":"key","name":"Escape","pressed":True},{"kind":"key","name":"Escape","pressed":False}])
            self.control_events.append("Escape")
        elif info["paused"] and self.control_events[-1:] == ["Escape"]:
            self.control_events.append("original pause opened")
            self.inputs.extend([{"kind":"key","name":"Escape","pressed":True},{"kind":"key","name":"Escape","pressed":False}])
        elif not info["paused"] and self.control_events[-1:] == ["original pause opened"]:
            rgb = self.get_rgb()
            if rgb.shape != (360, 640, 3) or rgb.std() < 8:
                raise RuntimeError("The independent robot RGB sensor returned an empty or flat image")
            rgba = np.dstack((rgb, np.full(rgb.shape[:2],255,dtype=np.uint8)))
            save_frame(self.output / "robot-camera.png", (640,360,rgba.tobytes()))
            self.control_events.append("original play resumed")
            self.finish(0)

    def update(self):
        if self.done:
            return
        if not self.game.started.done():
            return
        if self.pid is None:
            self.pid = self.game.started.result()
            if self.pid != os.getpid():
                raise RuntimeError("Game and Isaac returned different process IDs")
            if self.check:
                witness = {"isaac_pid":os.getpid(), "game_library_pid":self.pid,
                           "separate_game_processes":separate_game_processes()}
                (self.output/"processes.json").write_text(json.dumps(witness,indent=2),encoding="utf-8")
        if self.panel:
            self.panel.poll_mouse()
        if self.future:
            if not self.future.done():
                return
            self.consume(self.future.result())
            self.future = None
        if self.done or (self.solver and not self.timeline.is_playing()):
            return
        now = time.monotonic()
        if not self.check and now < self.deadline:
            return
        # At 60 game FPS, three frames correspond to twelve 240 Hz PhysX steps.
        if not self.deadline:
            self.deadline = now
        count = 3 if self.check else max(1, min(3, int((now-self.deadline) * 60) + 1))
        self.deadline = max(now - .1, self.deadline) + count / 60.
        picture = self.frame >= self.next_picture
        probe = self.frame >= self.next_probe
        if picture:
            self.next_picture = self.frame + (3 if self.film else 30 if self.check else 2)
        if probe:
            self.next_probe = self.frame + (15 if self.check else 30)
        self.future = self.game.advance(self.frame, count, list(self.inputs), self.native, picture, probe)
        self.inputs.clear()
        self.native = None
        self.frame += count

    def set_wheel_speeds(self, left=None, right=None):
        """Set radians per second. Calling with no arguments returns control to I/J/K/L."""
        if left is None and right is None:
            self.wheel_override = None
        else:
            self.wheel_override = (float(left), float(right))

    def get_rgb(self, camera_path=None, width=640, height=360):
        """Render the released game at a perspective USD camera pose (default: the robot's forward
        camera). Return an HxWx3 RGB array."""
        import robots
        robot_camera = robots.on_stage(self.stage).camera
        camera_path = camera_path or robot_camera
        if not (16 <= width <= 4096 and 16 <= height <= 4096):
            raise ValueError("Choose a camera resolution between 16 and 4096 pixels on each axis")
        camera = UsdGeom.Camera.Get(self.stage, camera_path)
        if not camera or camera.GetProjectionAttr().Get() != UsdGeom.Tokens.perspective:
            raise ValueError(f"Expected a perspective camera at {camera_path}")
        t = UsdGeom.XformCache(Usd.TimeCode.Default()).GetLocalToWorldTransform(camera.GetPrim())
        # PhysX may publish transforms to Fabric. Use its measured rigid-body pose for the mounted camera.
        if camera_path == robot_camera and self.last_sync:
            pose = self.last_sync
            qw,qx,qy,qz = pose["wxyz"]
            body = Gf.Matrix4d(1.).SetRotate(Gf.Quatd(qw,qx,qy,qz))
            body.SetTranslateOnly(Gf.Vec3d(*pose["xyz"]))
            t = camera.GetLocalTransformation() * body
        clip = camera.GetClippingRangeAttr().Get()
        fov = np.rad2deg(2 * np.arctan(float(camera.GetVerticalApertureAttr().Get()) / (2 * camera.GetFocalLengthAttr().Get())))
        spec = {"eye":list(t.ExtractTranslation()), "forward":list(t.TransformDir(Gf.Vec3d(0,0,-1)).GetNormalized()),
                "up":list(t.TransformDir(Gf.Vec3d(0,1,0)).GetNormalized()), "fov":float(fov),
                "near":clip[0],"far":clip[1],"width":width,"height":height}
        result = self.game.camera_image(spec)
        if not result:
            raise RuntimeError("The game renderer did not return sensor pixels")
        w,h,data = result
        return np.frombuffer(data, dtype=np.uint8).reshape(h,w,4)[:,:,:3].copy()

    def finish(self, status, error=None):
        self.done = True
        result = {"exit":status, "kit_pid":os.getpid(), "game_library_pid":self.pid, "game":self.game_info,
                  "stage":self.stage.GetRootLayer().realPath, "game_frames":self.frame, "phases":self.phases,
                  "images":self.images, "physics_step_s":self.dt, "last_observation":self.last_sync,
                  "control_events":self.control_events,
                  "wall_seconds":round(time.monotonic()-self.start_time, 2)}
        if error:
            result["error"] = error
        if self.record:
            self.record.close()
            self.record = None
        (self.output / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    def close(self, park=False):
        if self.future:
            self.future.cancel()
        if self.solver:
            self.solver.close()
        if park:
            self.game.park()
        else:
            self.game.close()
        if self.panel:
            self.panel.close()
        if self.record:
            self.record.close()
        self.stage.SetEditTarget(self.previous_target)
        layers = self.stage.GetSessionLayer().subLayerPaths
        if self.layer.identifier in layers:
            layers.remove(self.layer.identifier)
        self.timeline.set_auto_update(self.auto_update)
        self.timeline.commit()


class Extension(omni.ext.IExt):
    def on_startup(self, ext_id):
        global _extension
        _extension = self
        self.session = None
        self.stage_id = None
        self.waiting_for_play = False
        self.parked = None
        self.context = omni.usd.get_context()
        self.events = omni.kit.app.get_app().get_update_event_stream().create_subscription_to_pop(self.on_update)

    def on_update(self, event):
        stage = self.context.get_stage()
        stage_id = self.context.get_stage_id() if stage else None
        reopening = self.waiting_for_play and omni.timeline.get_timeline_interface().is_playing()
        if stage_id != self.stage_id or reopening:
            self.waiting_for_play = False
            if self.session:
                self.session.close(park=True)
                self.parked = self.session.game
                self.session = None
            self.stage_id = stage_id
            if stage and stage.GetRootLayer().customLayerData.get("dogwalkRuntime"):
                folder = Path(stage.GetRootLayer().realPath).parent
                try:
                    self.session = Session(self.context, stage, folder, self.parked)
                    self.parked = None
                except Exception:
                    error = traceback.format_exc()
                    out = Path(os.environ.get("DOGWALK_SESSION_DIR", folder / "dogwalk-session"))
                    out.mkdir(parents=True, exist_ok=True)
                    (out/"result.json").write_text(json.dumps({"exit":1, "error":error}), encoding="utf-8")
                    carb.log_error(error)
        if self.session and not self.session.done:
            if self.session.solver and self.session.check in ("","restart") and self.session.timeline.is_stopped():
                self.session.close(park=True)
                self.parked = self.session.game
                self.session = None
                self.waiting_for_play = True
                return
            try:
                self.session.update()
            except Exception:
                error = traceback.format_exc()
                self.session.finish(1, error)
                carb.log_error(error)

    def on_shutdown(self):
        global _extension
        _extension = None
        self.events = None
        if self.session:
            self.session.close()
            self.session = None
        if self.parked:
            self.parked.close()
            self.parked = None
