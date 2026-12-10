"""The native scene set up for headless look studies on the RTX laptop (look_study.py, creek_look_study.py).

Opens a native player folder's stage in Isaac Sim without a window, builds the cut-away art before the first
render, poses the released game from the first frame of a recorded trace, and renders the player camera at
released camera views with RTX's displayed colour, its linear colour (HdrColor) and view-axis depth, with the
release's foreground cut-away applied as the player does.
"""
from __future__ import annotations

import gzip
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np

SIZE = (640, 360)


def gpu_memory_used_mb() -> int | None:
    """The GPU's memory in use now (nvidia-smi, first GPU), or None where it cannot be read. The laptop's 8 GB
    were already 6.4 GB full with 2.1 GB spilled, so a look change that adds textures records it."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=20).stdout
        return int(out.split()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def camera_of(view: dict) -> dict:
    """A view entry as camera-acceptance original.json ({"camera": {...}}) or the creek study's views.json has it."""
    return view.get("camera", view)


def view_name(view: dict) -> str:
    return camera_of(view)["file"][:-4]


class StudyScene:
    """Call `start` inside a running SimulationApp (imports Isaac modules), then `render(view)` per view."""

    def __init__(self, app, build: Path, trace: Path):
        self.app, self.root = app, build.resolve()
        self.posed_from = "trace start"
        with gzip.open(trace, "rt", encoding="utf-8") as stream:
            self.sample = json.loads(next(stream))
        sys.path[:0] = [str(self.root)]

    def start(self, before_render=None):
        """Open the stage and render-ready the scene. `before_render(stage)` runs before anything renders
        (material changes that RTX should load once, like the cut-away art)."""
        import omni.replicator.core as rep
        import omni.timeline
        import omni.usd
        from simulation.native_gameplay import NativeGameplay
        from simulation.player_camera_fade import FadeArt, PlayerCameraFade
        ctx = omni.usd.get_context()
        ctx.disable_save_to_recent_files()
        scene = self.root / "DOGWALK-Simulation"
        if not ctx.open_stage(str(scene / "pond-preview/DOGWALK-World.usda")):
            raise RuntimeError("Could not open the native scene")
        self.stage = ctx.get_stage()
        self.stage.SetEditTarget(self.stage.GetSessionLayer())
        # Before the first render: building it later makes RTX rebuild the expanded art in one long GPU job.
        fade_art = FadeArt(self.stage, self.root / "data/camera-fade.json")
        if before_render:
            before_render(self.stage)
        self.game = NativeGameplay(self.stage, scene, self.root / "data", self.sample)
        timeline = omni.timeline.get_timeline_interface()
        timeline.play()
        timeline.commit()
        for _ in range(60):
            self.app.update()
        timeline.pause()
        timeline.commit()
        self.camera = self.game.camera
        product = rep.create.render_product(str(self.camera.GetPath()), SIZE)
        self.annotators = {name: rep.AnnotatorRegistry.get_annotator(name)
                           for name in ("rgb", "HdrColor", "distance_to_image_plane")}
        for annotator in self.annotators.values():
            annotator.attach(product)
        self.fade = PlayerCameraFade(self.stage, self.camera, fade_art)
        self.hdr_fade = PlayerCameraFade(self.stage, self.camera, fade_art, color="HdrColor")
        return self

    def place(self, view: dict):
        """Pose the game and the player camera as the release had them for this view: the characters from the
        game frame captured with the view (check_creek_sites.gd stores it since 2026-12-04), else from the
        trace's first frame, which puts them where the release did not have them (`posed_from` says which)."""
        from pxr import Gf
        from isaac_objects import Z_UP, usd_matrix
        camera = camera_of(view)
        self.sample["creek_v"] = float(camera["creek_v"])
        frame = view.get("frame") or camera_of(view).get("frame")
        self.posed_from = "view" if frame else "trace start"
        self.game.update(frame or self.sample)
        matrix = np.eye(4)
        matrix[:3] = Z_UP @ np.asarray(camera["m"], float).reshape(3, 4)
        self.game.camera_transform.Set(usd_matrix(matrix))
        self.camera.GetHorizontalApertureAttr().Set(36.)
        self.camera.GetVerticalApertureAttr().Set(20.25)
        self.camera.GetFocalLengthAttr().Set(20.25 / (2 * math.tan(math.radians(float(camera["fov_y"])) / 2)))
        self.camera.GetClippingRangeAttr().Set(Gf.Vec2f(.05, 160.))

    def render(self, steps: int = 8):
        """RTX's picture (uint8 RGB), linear colour (float32 RGB) and view-axis depth, cut-away applied."""
        import omni.replicator.core as rep
        self.fade.prepare(SIZE)
        self.hdr_fade.prepare(SIZE)
        for _ in range(steps):
            rep.orchestrator.step(rt_subframes=4, delta_time=0., pause_timeline=False)
        depth = np.asarray(self.annotators["distance_to_image_plane"].get_data()).squeeze()
        picture, _ = self.fade.compose(np.asarray(self.annotators["rgb"].get_data()), depth)
        linear, linear_depth = self.hdr_fade.compose(np.asarray(self.annotators["HdrColor"].get_data()), depth)
        return np.asarray(picture)[:, :, :3], np.asarray(linear)[:, :, :3].astype(np.float32), np.asarray(linear_depth)

    def render_raw(self, steps: int = 8):
        """The player camera's own picture (uint8 RGB) and depth, without the two-pass cut-away."""
        import omni.replicator.core as rep
        for _ in range(steps):
            rep.orchestrator.step(rt_subframes=4, delta_time=0., pause_timeline=False)
        depth = np.asarray(self.annotators["distance_to_image_plane"].get_data()).squeeze()
        return np.asarray(self.annotators["rgb"].get_data())[:, :, :3].copy(), depth

    def close(self):
        # The two cut-away passes share one camera; closing the second can raise "Accessed invalid null prim".
        for fade in (self.fade, self.hdr_fade):
            try:
                fade.close()
            except Exception as error:
                print("STUDY cleanup:", error, flush=True)
