"""Open the native simulation in Isaac. The USD also works through File > Open."""
import argparse
import ctypes
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent
# robots.py sits next to this file in the packaged scene and one folder up in the repository.
sys.path[:0] = [str(ROOT), str(ROOT.parent)]
import robots  # noqa: E402

STAGE = ROOT / "DOGWALK-Simulation.usda"
LEAF = "/World/LiveObjects/gate/GEO_fence_gate"
BALL = "/World/LiveObjects/tennis_ball"
# Keyboard driving in body units, so every robot drives alike whatever its wheel size.
KEY_SPEED_M_S = 1.25
KEY_TURN_RAD_S = 1.5


class Controls:
    def __init__(self, stage):
        from pxr import UsdPhysics
        self.robot = robots.on_stage(stage)
        self.wheels = [(joint in self.robot.left_wheel_joints,
                        UsdPhysics.DriveAPI(stage.GetPrimAtPath(joint), "angular").GetTargetVelocityAttr())
                       for joint in self.robot.wheel_joints]
        self.hinge = UsdPhysics.DriveAPI(stage.GetPrimAtPath("/World/GateHinge"), "angular").GetTargetPositionAttr()
        self.cameras = ("/World/SceneCamera", self.robot.camera)
        self.down = set()
        self.camera = 0

    def drive(self, forward_m_s, turn_rad_s):
        """Drive at a body speed and yaw rate; the robot's description converts them to wheel speeds."""
        left, right = robots.wheel_speeds(self.robot, forward_m_s, turn_rad_s)
        for on_left, velocity in self.wheels:
            velocity.Set(math.degrees(left if on_left else right))

    def show_camera(self):
        from omni.kit.viewport.utility import get_active_viewport
        viewport = get_active_viewport()
        if viewport:
            viewport.camera_path = self.cameras[self.camera]

    def key(self, event, *_):
        import carb.input
        name = event.input.name
        if name not in ("I","J","K","L","G","V"):
            return True
        if event.type == carb.input.KeyboardEventType.KEY_PRESS:
            self.down.add(name)
            if name == "G":
                self.hinge.Set(-90. if self.hinge.Get() > -45 else 0.)
            if name == "V":
                self.camera = 1 - self.camera
                self.show_camera()
        elif event.type == carb.input.KeyboardEventType.KEY_RELEASE:
            self.down.discard(name)
        forward = int("I" in self.down) - int("K" in self.down)
        turn = int("J" in self.down) - int("L" in self.down)
        self.drive(KEY_SPEED_M_S * forward, KEY_TURN_RAD_S * turn)
        return True


def capture(app, camera, output, stem, size):
    import numpy as np
    from PIL import Image
    import omni.replicator.core as rep
    product = rep.create.render_product(camera, size)
    rgb = rep.AnnotatorRegistry.get_annotator("rgb")
    depth = rep.AnnotatorRegistry.get_annotator("distance_to_image_plane")
    annotators = (rgb, depth)
    try:
        for annotator in annotators:
            annotator.attach(product)
        for _ in range(12):
            rep.orchestrator.step(rt_subframes=4, delta_time=0, pause_timeline=False)
            color = np.asarray(rgb.get_data())
            metres = np.asarray(depth.get_data()).squeeze()
            if color.shape[:2] != size[::-1] or metres.shape != size[::-1]:
                continue
            valid = np.isfinite(metres) & (metres > 0) & (metres < 160)
            if valid.mean() > .03 and color[...,:3].std() > 5:
                break
        else:
            raise RuntimeError("Native RGB or depth was empty for " + camera)
        Image.fromarray(color[...,:3].astype(np.uint8)).save(output/(stem+"-rgb.png"))
        np.save(output/(stem+"-depth-metres.npy"), metres)
        return {"camera":camera,"resolution":size,"valid_depth_fraction":round(float(valid.mean()),4),
                "depth_range_m":np.round(np.quantile(metres[valid], [.01,.99]),3).tolist()}
    finally:
        for annotator in annotators:
            annotator.detach(product)
        product.destroy()
        app.update()


def verify(app, stage, controls, out, desktop):
    import numpy as np
    import omni.timeline
    from omni.physx import get_physx_interface, get_physx_scene_query_interface
    from pxr import Gf, Usd, UsdGeom, UsdPhysics
    out.mkdir(parents=True, exist_ok=True)
    def position(path):
        pose = get_physx_interface().get_rigidbody_transformation(path)
        if not pose["ret_val"]:
            raise RuntimeError("PhysX did not register " + path)
        return np.array(pose["position"])

    timeline = omni.timeline.get_timeline_interface()
    def advance(seconds):
        start = timeline.get_current_time()
        deadline = time.monotonic() + 120
        while timeline.get_current_time() < start + seconds:
            app.update()
            if time.monotonic() > deadline:
                raise TimeoutError("The Isaac timeline did not advance")

    gate_origin = np.array(stage.GetPrimAtPath("/World/GateProbe").GetAttribute("xformOp:translate").Get())
    direction = tuple(stage.GetPrimAtPath("/World/GateProbe").GetAttribute("dogwalk:direction").Get())
    def probe():
        hit = get_physx_scene_query_interface().raycast_closest(tuple(gate_origin),direction,1.8)
        return {"path":str(hit.get("collision","")), "distance_m":float(hit["distance"]) if hit.get("hit") else None}

    ball = stage.GetPrimAtPath(BALL).GetAttribute("xformOp:translate")
    drop = ball.Get() + Gf.Vec3d(0,0,.75)
    ball.Set(drop)  # Session-only physical disturbance, separate from the distributed start position.
    timeline.play()
    timeline.commit()
    advance(.6)
    scenes = [str(p.GetPath()) for p in stage.Traverse() if p.IsA(UsdPhysics.Scene)]
    if scenes != ["/PhysicsScene"]:
        raise RuntimeError(f"Expected the authored physics scene, got {scenes}")
    closed = probe()
    if not closed["path"].startswith(LEAF + "/"):
        raise RuntimeError(f"Closed gate probe hit {closed}")
    settled = position(BALL)
    start = position(controls.robot.base)
    dog_start = position("/World/Characters/Dog")
    controls.hinge.Set(-90.)
    controls.drive(.95, 0.)   # the original self-test's 9 rad/s on the 0.105 m rover wheels
    advance(2.)
    controls.drive(0., 0.)
    advance(.8)
    opened = probe()
    finish = position(controls.robot.base)
    advance(max(0., 3.5 - timeline.get_current_time()))
    timeline.pause()
    timeline.commit()
    sensors = {"overview":capture(app,controls.cameras[0],out,"clearing",(960,540))}
    timeline.play()
    timeline.commit()
    advance(1.6)
    dog = position("/World/Characters/Dog")
    now = timeline.get_current_time()
    sample = Usd.TimeCode(now*stage.GetTimeCodesPerSecond())
    authored = UsdGeom.XformCache(sample).GetLocalToWorldTransform(stage.GetPrimAtPath("/World/Characters/Dog")).ExtractTranslation()
    observed = {"gate_closed":closed,"gate_open":opened, "ball_fell_m":round(float(drop[2]-settled[2]),3),
                "rover_travel_m":round(float(np.linalg.norm(finish[:2]-start[:2])),3),
                "dog_collider_travel_m":round(float(np.linalg.norm(dog-dog_start)),3),
                "dog_pose_error_m":round(float(np.linalg.norm(dog - np.array(authored))),3), "sim_time_s":round(now,3)}
    if (opened["path"] or observed["ball_fell_m"] < .25 or observed["rover_travel_m"] < .15
            or observed["dog_collider_travel_m"] < .1 or observed["dog_pose_error_m"] > .18):
        raise RuntimeError(f"Unexpected native physics result {observed}")
    controls.hinge.Set(0.)
    advance(2.)
    reclosed = probe()
    if not reclosed["path"].startswith(LEAF + "/"):
        raise RuntimeError(f"Reclosed gate probe hit {reclosed}")
    sensors["rover"] = capture(app,controls.cameras[1],out,"rover",(640,360))
    if not timeline.is_playing():
        timeline.play()
        timeline.commit()
    advance(max(0.,8.05-timeline.get_current_time()))
    for actor in ("Child","Dog"):
        sensors[actor.lower()+"_face"] = capture(
            app, "/World/Cameras/"+actor+"Face", out, actor.lower()+"-face", (512,512))
    if desktop:
        import omni.kit.renderer.capture
        import omni.ui
        import omni.usd
        tree = omni.ui.Workspace.get_window("Stage")
        if tree:
            tree.visible = True
        omni.usd.get_context().get_selection().set_selected_prim_paths([controls.robot.base], False)
        controls.show_camera()
        for _ in range(10):
            app.update()
        screen = out/"isaac-editor.png"
        omni.kit.renderer.capture.acquire_renderer_capture_interface().capture_next_frame_swapchain_to_file(str(screen))
        for _ in range(60):
            app.update()
            if screen.is_file() and screen.stat().st_size > 0:
                break
        else:
            raise RuntimeError("Native Isaac editor screenshot did not arrive")
    game_loaded = bool(ctypes.windll.kernel32.GetModuleHandleW("dogwalk_runtime.dll")) if sys.platform == "win32" else False
    if game_loaded:
        raise RuntimeError("The game DLL is loaded in the native simulation")
    report = {**observed, "gate_reclosed":reclosed, "sensors":sensors,"game_library_loaded":game_loaded,
              "stage":STAGE.name, "authored_character_samples":len(UsdGeom.Xformable(
                stage.GetPrimAtPath("/World/Characters/Dog")).GetOrderedXformOps()[0].GetTimeSamples())}
    (out/"verified.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("NATIVE DOGWALK VERIFIED", json.dumps(report), flush=True)
    timeline.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path, metavar="OUTPUT")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()
    if args.headless and not args.verify:
        parser.error("--headless requires --verify OUTPUT")
    sys.argv = sys.argv[:1]
    from isaacsim import SimulationApp
    app = SimulationApp({"headless":args.headless, "hide_ui":args.headless, "multi_gpu":False,
                         "width":960,"height":540,"window_width":1440,"window_height":900,
                         "create_new_stage":False, "sync_loads":False,
                         "extra_args":["--/app/settings/persistent=false"]})
    status = 1
    try:
        import omni.usd
        ctx = omni.usd.get_context()
        ctx.disable_save_to_recent_files()
        if not ctx.open_stage(str(STAGE)):
            raise RuntimeError("Could not open "+str(STAGE))
        stage = ctx.get_stage()
        stage.SetEditTarget(stage.GetSessionLayer())
        controls = Controls(stage)
        controls.show_camera()
        if args.verify:
            verify(app, stage, controls, args.verify.resolve(), not args.headless)
        else:
            import carb.input
            import omni.appwindow
            keyboard = omni.appwindow.get_default_app_window().get_keyboard()
            inputs = carb.input.acquire_input_interface()
            subscription = inputs.subscribe_to_keyboard_events(keyboard,controls.key)
            try:
                while app.is_running():
                    app.update()
            finally:
                inputs.unsubscribe_to_keyboard_events(keyboard,subscription)
        status = 0
    finally:
        if status:
            import traceback
            traceback.print_exc()
        app.close(exit_code=status)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
