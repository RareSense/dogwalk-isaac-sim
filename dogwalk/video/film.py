"""Film the native DOGWALK scene in Isaac Sim: one shot per physical property.
usage: python film.py <shot> [<shot> ...]      (session layer only; the scene files are not changed)
Each shot writes film/<shot>/f_####.jpg, telemetry.json and sheet.jpg."""
import json, math, os, sys, time, traceback
from pathlib import Path
import numpy as np
from isaacsim import SimulationApp

here = Path(__file__).resolve().parent
scene = here.parent / "DOGWALK-Simulation" / "DOGWALK-Simulation.usda"
SHOTS = [a for a in sys.argv[1:] if not a.startswith("--")]
MODE = "step" if "--step" in sys.argv else "update"
W, H, FPS = 1920, 1080, 30
sys.argv = sys.argv[:1]
app = SimulationApp({"headless": True, "hide_ui": True, "multi_gpu": False, "width": W, "height": H,
                     "create_new_stage": False, "sync_loads": False, "extra_args": ["--/app/settings/persistent=false"]})

from PIL import Image
import omni.replicator.core as rep, omni.timeline, omni.usd
from omni.physx import get_physx_interface
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, PhysxSchema

UP = np.array([0, 0, 1.0])
smooth = lambda a, b, x: (lambda u: u * u * (3 - 2 * u))(min(1.0, max(0.0, (x - a) / (b - a))))
lerp = lambda a, b, u: np.asarray(a, float) * (1 - u) + np.asarray(b, float) * u
r3 = lambda v: [round(float(x), 4) for x in v]


CREEK = scene.parent / "creek-preview" / "DOGWALK-Creek.usda"
NATIVE = Path(os.environ.get("DOGWALK_NATIVE", "."))          # unpacked native-gameplay package: DOGWALK.pck and simulation/
PACK = NATIVE / "DOGWALK.pck"
WILD = NATIVE / "simulation" / "live_wildlife"


class Take:
    def __init__(self, name, stage_path=None):
        self.name = name; self.sem = None; self._sub = None
        self.out = here / name; self.out.mkdir(exist_ok=True)
        for old in self.out.glob("f_*.jpg"): old.unlink()
        self.ctx = omni.usd.get_context(); self.ctx.disable_save_to_recent_files()
        assert self.ctx.open_stage(str(stage_path or scene)), "open failed"
        self.stage = self.ctx.get_stage(); self.stage.SetEditTarget(self.stage.GetSessionLayer())
        self.P = self.stage.GetPrimAtPath
        self.phys = get_physx_interface()
        self.timeline = omni.timeline.get_timeline_interface()
        cam = UsdGeom.Camera.Define(self.stage, "/World/Cameras/FilmCamera")
        self.cam_xf = cam.AddTransformOp(); cam.CreateHorizontalApertureAttr(36.0); cam.CreateVerticalApertureAttr(20.25)
        self.focal = cam.CreateFocalLengthAttr(32.0); cam.CreateClippingRangeAttr(Gf.Vec2f(0.05, 500.0))
        self.cam_path = str(cam.GetPath()); self.m = np.eye(4); self.f = 32.0
        self.product = None; self.extra = {}

    # ---- camera
    def look(self, eye, target, focal=32.0):
        eye = np.array(eye, float); fw = np.array(target, float) - eye; fw /= np.linalg.norm(fw)
        r = np.cross(fw, UP); r /= np.linalg.norm(r); u = np.cross(r, fw)
        m = np.eye(4); m[0, :3] = r; m[1, :3] = u; m[2, :3] = -fw; m[3, :3] = eye
        self.cam_xf.Set(Gf.Matrix4d(m.tolist())); self.focal.Set(float(focal)); self.m = m; self.f = float(focal)

    def set_matrix(self, m, focal):
        self.cam_xf.Set(Gf.Matrix4d(np.asarray(m).tolist())); self.focal.Set(float(focal)); self.m = np.asarray(m, float); self.f = float(focal)

    def is_trigger(self, path):
        prim = self.P(path)
        return bool(prim) and "PhysxTriggerAPI" in prim.GetAppliedSchemas()

    def blocked(self, a, b, shorten=0.35):
        """True if a solid (non-trigger) shape lies on the segment a -> b. Needs the timeline playing."""
        from omni.physx import get_physx_scene_query_interface
        a = np.asarray(a, float); d = np.asarray(b, float) - a; L = float(np.linalg.norm(d)); hits = []
        def add(h):
            hits.append(str(h.collision)); return True
        get_physx_scene_query_interface().raycast_all(tuple(map(float, a)), tuple(map(float, d / L)), max(0.05, L - shorten), add, True)
        return any(not self.is_trigger(h) and not h.startswith("/World/Rover") for h in hits)

    def ground(self, x, y, z_from=6.0):
        """(height, path) of the first solid surface below a point. Needs the timeline playing."""
        from omni.physx import get_physx_scene_query_interface
        hits = []
        def add(h):
            hits.append((float(h.distance), str(h.collision))); return True
        get_physx_scene_query_interface().raycast_all((float(x), float(y), float(z_from)), (0.0, 0.0, -1.0), z_from + 4.0, add, True)
        solid = sorted(h for h in hits if not self.is_trigger(h[1]) and not h[1].startswith("/World/Rover"))
        return (z_from - solid[0][0], solid[0][1]) if solid else (None, "")

    def prepass(self, fn):
        """Run fn with physics available for queries, then rewind."""
        self.timeline.play(); self.timeline.commit()
        for _ in range(4): app.update()
        try: return fn()
        finally:
            self.timeline.stop(); self.timeline.commit(); app.update()

    def watch_triggers(self, prefix):
        """Live count of trigger regions overlapped by bodies under a prim path."""
        from omni.physx import get_physx_simulation_interface
        from pxr import PhysicsSchemaTools
        inside = {}
        def on_trigger(e):
            other = str(PhysicsSchemaTools.intToSdfPath(e.other_body_prim_id))
            if not other.startswith(prefix): return
            trig = str(PhysicsSchemaTools.intToSdfPath(e.trigger_collider_prim_id))
            inside[trig] = inside.get(trig, 0) + (1 if "ENTER" in str(e.event_type) else -1)
        self._sub = get_physx_simulation_interface().subscribe_physics_trigger_report_events(on_trigger)
        return inside

    def region_name(self, path):
        prim = self.P(path); tag = {}
        while prim and prim.GetPath().pathString != "/" and not tag:
            tag = prim.GetCustomDataByKey("dogwalkPhysics") or {}; prim = prim.GetParent()
        kind = "game region" if path.startswith("/World/GameRegions") else ("water" if "WaterVolumes" in path or tag.get("class") == "creek_water" else "vegetation")
        parts = [x for x in path.split("/") if x]
        return kind, (tag.get("class") or parts[-2] if len(parts) > 1 else parts[-1])

    def project(self, point):
        d = np.array(point, float) - self.m[3, :3]
        x, y, z = d @ self.m[0, :3], d @ self.m[1, :3], d @ self.m[2, :3]
        if z >= -1e-6: return None
        return [round(W / 2 + (x / -z) * (self.f / 36.0) * W, 1), round(H / 2 - (y / -z) * (self.f / 20.25) * H, 1)]

    # ---- scene helpers
    def body(self, path):
        d = self.phys.get_rigidbody_transformation(path)
        if not d["ret_val"]: raise ValueError("no body " + path)
        return np.array(d["position"]), np.array(d["rotation"])

    def world_pos(self, path):
        return np.array(UsdGeom.XformCache(0).GetLocalToWorldTransform(self.P(path)).ExtractTranslation())

    def box(self, path):
        b = UsdGeom.BBoxCache(0, ["default", "render", "proxy"]).ComputeWorldBound(self.P(path)).ComputeAlignedRange()
        return np.array(b.GetMin()), np.array(b.GetMax())

    @staticmethod
    def angle_between(q0, q1):
        d = abs(float(np.dot(q0, q1))); return math.degrees(2 * math.acos(min(1.0, d)))

    @staticmethod
    def yaw(q0, q1):
        def prod(a, b): return np.r_[a[3] * b[:3] + b[3] * a[:3] + np.cross(a[:3], b[:3]), a[3] * b[3] - a[:3] @ b[:3]]
        def inv(a): return np.r_[-a[:3], a[3]] / (a @ a)
        q = prod(q1, inv(q0)); q = q if q[3] >= 0 else -q
        return math.degrees(2 * math.atan2(q[2], q[3]))

    def gate_frame(self):
        probe = self.P("/World/GateProbe")
        fwd = np.array(probe.GetAttribute("dogwalk:direction").Get(), float); fwd[2] = 0; fwd /= np.linalg.norm(fwd)
        plane = np.array(probe.GetAttribute("xformOp:translate").Get(), float) + 0.9 * fwd
        return plane, fwd, np.array([fwd[1], -fwd[0], 0.0])

    def place_rover(self, start, forward):
        # This tool films the original experimental rover (rover_world.py --robot rover).
        if not self.P("/World/Rover/Axles"):
            raise RuntimeError("film.py films the original rover: build the stage with rover_world.py --robot rover")
        root = "/World/Rover"; base = root + "/Base"
        old = self.P(base).GetAttribute("xformOp:translate").Get()
        face = self.P(base).GetAttribute("xformOp:orient").Get().Transform(Gf.Vec3f(1, 0, 0))
        delta = math.atan2(forward[1], forward[0]) - math.atan2(face[1], face[0])
        rot = Gf.Rotation(Gf.Vec3d.ZAxis(), math.degrees(delta))
        for p in self.P(root).GetChildren():
            if p.HasAPI(UsdPhysics.RigidBodyAPI):
                xyz = p.GetAttribute("xformOp:translate"); ori = p.GetAttribute("xformOp:orient")
                xyz.Set(Gf.Vec3d(*start) + rot.TransformDir(xyz.Get() - old))
                ori.Set(Gf.Quatf(rot.GetQuat() * Gf.Quatd(ori.Get())))

    def wheels(self, rad_s, right=None):
        right = rad_s if right is None else right
        for p in self.P("/World/Rover/Axles").GetChildren():
            v = rad_s if p.GetName().endswith("Left") else right
            UsdPhysics.DriveAPI(p, "angular").GetTargetVelocityAttr().Set(math.degrees(v))

    def move_center(self, path, center, lift=0.0):
        lo, hi = self.box(path); a = self.P(path).GetAttribute("xformOp:translate")
        c = (lo + hi) / 2; target = np.array(center, float)
        a.Set(a.Get() + Gf.Vec3d(float(target[0] - c[0]), float(target[1] - c[1]), float(target[2] - lo[2] + lift)))

    # ---- rendering
    def start_render(self, extra_cams=None, main_sem=False):
        self.product = rep.create.render_product(self.cam_path, (W, H))
        self.rgb = rep.AnnotatorRegistry.get_annotator("rgb"); self.rgb.attach(self.product)
        if main_sem:
            self.sem = rep.AnnotatorRegistry.get_annotator("semantic_segmentation", init_params={"colorize": True}); self.sem.attach(self.product)
        for key, (path, size, kinds) in (extra_cams or {}).items():
            prod = rep.create.render_product(path, size); ann = {}
            for kind in kinds:
                a = rep.AnnotatorRegistry.get_annotator(kind, init_params={"colorize": True} if kind == "semantic_segmentation" else None)
                a.attach(prod); ann[kind] = a
            self.extra[key] = (prod, ann, size)
        for i in range(160):
            app.update()
            color = np.asarray(self.rgb.get_data())
            if i > 45 and color.shape[:2] == (H, W) and color[..., :3].std() > 6: break
        print("FILM warm", self.name, i, color.shape, flush=True)

    def grab(self):
        for _ in range(8):
            color = np.asarray(self.rgb.get_data())
            if color.shape[:2] == (H, W): return color[..., :3].astype(np.uint8)
            app.update()
        raise RuntimeError("no frame")

    def record(self, seconds, control=None, measure=None, static=None, slow=1):
        t = self.timeline; t.play(); t.commit()
        t0 = t.get_current_time(); rows = []; started = time.time(); n = int(round(seconds * FPS * slow)); updates = 0
        for i in range(n):
            ts = i / (FPS * slow)
            if control: control(ts)
            guard = 0
            while t.get_current_time() < t0 + ts - 1e-6 and guard < 400:
                app.update(); guard += 1
            if guard == 0: app.update(); guard = 1
            updates += guard
            if MODE == "step":
                t.pause(); t.commit()
                rep.orchestrator.step(rt_subframes=3, delta_time=0.0, pause_timeline=False)
            Image.fromarray(self.grab()).save(self.out / f"f_{i:04d}.jpg", quality=93)
            if self.sem is not None:
                data = self.sem.get_data(); arr = np.asarray(data["data"] if isinstance(data, dict) else data)
                if arr.ndim == 2: arr = arr.view(np.uint8).reshape(*arr.shape, 4)
                if arr.shape[:2] == (H, W): Image.fromarray(arr[..., :3].astype(np.uint8)).save(self.out / f"sem_{i:04d}.png")
                if i == 0 and isinstance(data, dict): (self.out / "sem_labels.json").write_text(json.dumps(data.get("info", {}), default=str))
            for key, (prod, ann, size) in self.extra.items():
                for kind, a in ann.items():
                    data = a.get_data(); arr = np.asarray(data["data"] if isinstance(data, dict) else data)
                    if kind == "rgb": Image.fromarray(arr[..., :3].astype(np.uint8)).save(self.out / f"{key}_rgb_{i:04d}.jpg", quality=92)
                    elif kind == "semantic_segmentation":
                        if arr.ndim == 2: arr = arr.view(np.uint8).reshape(*arr.shape, 4)
                        Image.fromarray(arr[..., :3].astype(np.uint8)).save(self.out / f"{key}_sem_{i:04d}.png")
                        if i == 0 and isinstance(data, dict): (self.out / f"{key}_sem_labels.json").write_text(json.dumps(data.get("info", {}), default=str))
                    else:
                        np.save(self.out / f"{key}_depth_{i:04d}.npy", arr.squeeze().astype(np.float16))
            if MODE == "step":
                t.play(); t.commit()
            row = {"i": i, "t": round(t.get_current_time() - t0, 4)}
            if measure: row.update(measure(ts) or {})
            rows.append(row)
        took = time.time() - started
        tele = {"shot": self.name, "fps": FPS, "frames": n, "seconds_to_film": round(took, 1), "updates_per_frame": round(updates / n, 2),
                "mode": MODE, "slow": slow, "static": static or {}, "rows": rows}
        (self.out / "telemetry.json").write_text(json.dumps(tele))
        picks = [int(k) for k in np.linspace(0, n - 1, 8)]
        sheet = Image.new("RGB", (4 * 640, 2 * 360))
        for j, k in enumerate(picks):
            sheet.paste(Image.open(self.out / f"f_{k:04d}.jpg").resize((640, 360)), ((j % 4) * 640, (j // 4) * 360))
        sheet.save(self.out / "sheet.jpg", quality=85)
        print("FILM done", self.name, "frames", n, "sec", round(took, 1), "updates/frame", round(updates / n, 2), flush=True)

    def close(self):
        self._sub = None
        self.timeline.stop(); self.timeline.commit()
        try:
            self.rgb.detach(self.product); self.product.destroy()
            for prod, ann, size in self.extra.values():
                for a in ann.values(): a.detach(prod)
                prod.destroy()
        except Exception: pass
        app.update(); self.ctx.close_stage()
        for _ in range(3): app.update()


# ------------------------------------------------------------------ shots
def establish(T):
    """Slow push in over the clearing while the recorded opening plays."""
    a_eye, b_eye = [-7.65, -9.05, 6.63], [-4.9, -6.3, 3.7]
    a_tgt, b_tgt = [0.35, -1.05, 0.13], [-0.5, -1.0, 0.45]
    T.look(a_eye, a_tgt, 28); T.start_render()
    def control(ts):
        u = smooth(0, 6.0, ts); T.look(lerp(a_eye, b_eye, u), lerp(a_tgt, b_tgt, u), 28 + 4 * u)
    T.record(6.0, control)


def gate(T):
    """Rover is stopped by the closed gate, backs off, the hinge opens, the rover drives through."""
    plane, fwd, right = T.gate_frame()
    start = plane - 1.45 * fwd; start[2] = 0.215
    T.place_rover(start, fwd)
    hinge = UsdPhysics.DriveAPI(T.P("/World/GateHinge"), "angular").GetTargetPositionAttr(); hinge.Set(0.0)
    leaf = "/World/LiveObjects/gate/GEO_fence_gate"; base = "/World/Rover/Base"
    e0 = plane - 3.3 * fwd + 2.6 * right + 1.95 * UP; e1 = plane - 2.2 * fwd + 3.3 * right + 1.7 * UP
    g0 = plane - 0.35 * fwd + 0.45 * UP; g1 = plane + 0.35 * fwd + 0.4 * UP
    T.look(e0, g0, 30); T.start_render()
    state = {"q0": None}
    def control(ts):
        if ts < 0.5: T.wheels(0)
        elif ts < 2.3: T.wheels(8)
        elif ts < 3.1: T.wheels(-6)
        elif ts < 5.2: T.wheels(0); hinge.Set(-90.0)
        elif ts < 8.6: T.wheels(8)
        else: T.wheels(0)
        u = smooth(0.5, 9.0, ts); T.look(lerp(e0, e1, u), lerp(g0, g1, u), 30)
    def measure(ts):
        gp, gq = T.body(leaf); rp, rq = T.body(base)
        if state["q0"] is None: state["q0"] = gq
        return {"gate_deg": round(T.yaw(state["q0"], gq), 2), "rover_offset_m": round(float((rp[:2] - plane[:2]) @ fwd[:2]), 4),
                "rover_px": T.project(rp + 0.35 * UP), "hinge_px": T.project(np.array([39.891, -28.637, 1.45]))}
    T.record(9.6, control, measure, static={"authored_limits_deg": [-94, 1], "plane": r3(plane), "forward": r3(fwd)})


def latch(T):
    """Close on the gate latch sliding on its prismatic joint."""
    plane, fwd, right = T.gate_frame()
    anchor = np.array([40.912, -29.504, 0.963])
    drive = UsdPhysics.DriveAPI(T.P("/World/Joints/LatchSlide"), "linear").GetTargetPositionAttr()
    e0 = anchor - 1.6 * fwd - 0.9 * right + 0.9 * UP; e1 = anchor - 1.25 * fwd - 0.75 * right + 0.65 * UP
    T.look(e0, anchor, 50); T.start_render()
    state = {"p0": None}
    def control(ts):
        drive.Set(0.06 if 0.8 <= ts < 2.6 else 0.0)
        T.look(lerp(e0, e1, smooth(0, 4.0, ts)), anchor, 50)
    def measure(ts):
        p, q = T.body("/World/Mechanisms/Latch")
        if state["p0"] is None: state["p0"] = p
        return {"slide_m": round(float(np.linalg.norm(p - state["p0"])), 4), "latch_px": T.project(p + 0.12 * UP)}
    T.record(4.0, control, measure, static={"target_m": 0.06})


def plank(T):
    """The loose fence plank lifting on its hinge."""
    plane, fwd, right = T.gate_frame()
    lo, hi = T.box("/World/Mechanisms/LoosePlank"); c = (lo + hi) / 2
    drive = UsdPhysics.DriveAPI(T.P("/World/Joints/PlankHinge"), "angular").GetTargetPositionAttr()
    e0 = c - 2.5 * fwd + 0.5 * right + 1.0 * UP; e1 = c - 2.0 * fwd + 0.9 * right + 0.8 * UP
    T.look(e0, c, 40); T.start_render()
    state = {"q0": None}
    def control(ts):
        drive.Set(24.5 if 0.7 <= ts < 2.6 else 0.0)
        T.look(lerp(e0, e1, smooth(0, 4.0, ts)), c, 40)
    def measure(ts):
        p, q = T.body("/World/Mechanisms/LoosePlank")
        if state["q0"] is None: state["q0"] = q
        return {"angle_deg": round(T.angle_between(state["q0"], q), 2), "plank_px": T.project(p + 0.35 * UP)}
    T.record(4.0, control, measure, static={"target_deg": 24.5})


def drops(T, gravity=9.81):
    """Three story props released above the ice, filmed at half speed. Same take can run with another gravity."""
    live = "/World/LiveObjects/"; ice_z = 0.0134
    UsdPhysics.Scene(T.P("/PhysicsScene")).CreateGravityMagnitudeAttr(float(gravity))
    spots = {"branch": [3.5, -44.95], "tennis_ball": [4.2, -44.8], "traffic_cone": [5.0, -45.15]}
    for name, (x, y) in spots.items():
        T.move_center(live + name, [x, y, ice_z], lift=1.2)
    eye = np.array([4.3, -39.9, 0.9]); tgt = np.array([4.3, -44.95, 0.85])
    T.look(eye, tgt, 32); T.start_render()
    def measure(ts):
        row = {"sim_t": round(ts, 4)}
        for name in spots:
            p, q = T.body(live + name); row[name] = r3(p); row[name + "_px"] = T.project(p + 0.05 * UP)
        return row
    T.record(2.4, None, measure, static={"mass_kg": {"branch": 0.12, "tennis_ball": 0.22, "traffic_cone": 1.2}, "release_height_m": 1.2, "gravity_m_s2": gravity}, slow=2)


def drops_moon(T):
    drops(T, gravity=1.62)


def friction(T):
    """Two identical blocks at 2 m/s. One on bare ice, one on a strip with snow grip laid on the ice."""
    ice_z = 0.0134; y0 = -43.3314; lanes = {"ice": 3.9, "snow": 5.05}
    snow_mat = UsdShade.MaterialBindingAPI(T.P("/World/Ground/snow")).GetDirectBinding(materialPurpose="physics").GetMaterialPath()
    rubber = UsdShade.Material.Get(T.stage, "/World/Rover/Rubber")
    strip = UsdGeom.Cube.Define(T.stage, "/Film/SnowStrip"); strip.CreateSizeAttr(1.0)
    strip.AddTranslateOp().Set(Gf.Vec3d(lanes["snow"], y0 - 1.35, ice_z + 0.011)); strip.AddScaleOp().Set(Gf.Vec3f(0.85, 3.6, 0.022))
    strip.CreateDisplayColorAttr([Gf.Vec3f(0.93, 0.95, 0.98)])
    UsdPhysics.CollisionAPI.Apply(strip.GetPrim())
    if snow_mat: UsdShade.MaterialBindingAPI.Apply(strip.GetPrim()).Bind(UsdShade.Material(T.P(str(snow_mat))), materialPurpose="physics")
    for label, x in lanes.items():
        cube = UsdGeom.Cube.Define(T.stage, "/Film/Block_" + label); cube.CreateSizeAttr(1.0)
        z = ice_z + 0.058 + (0.022 if label == "snow" else 0.0)
        cube.AddTranslateOp().Set(Gf.Vec3d(x, y0, z)); cube.AddScaleOp().Set(Gf.Vec3f(0.25, 0.30, 0.11))
        cube.CreateDisplayColorAttr([Gf.Vec3f(0.78, 0.44, 0.24)])
        pr = cube.GetPrim(); UsdPhysics.CollisionAPI.Apply(pr); UsdPhysics.MassAPI.Apply(pr).CreateMassAttr(1.0)
        UsdPhysics.RigidBodyAPI.Apply(pr).CreateVelocityAttr(Gf.Vec3f(0, -2, 0))
        PhysxSchema.PhysxRigidBodyAPI.Apply(pr).CreateLinearDampingAttr(0.0)
        UsdShade.MaterialBindingAPI.Apply(pr).Bind(rubber, materialPurpose="physics")
    eye = np.array([7.25, -42.35, 1.75]); tgt = np.array([4.55, -44.45, 0.0])
    T.look(eye, tgt, 36); T.start_render()
    ruler = [{"m": k * 0.5, "a": T.project([lanes["ice"] - 0.55, y0 - k * 0.5, ice_z]), "b": T.project([lanes["snow"] + 0.55, y0 - k * 0.5, ice_z])} for k in range(0, 6)]
    def measure(ts):
        row = {}
        for label in lanes:
            p, q = T.body("/Film/Block_" + label); row[label + "_m"] = round(float(y0 - p[1]), 4); row[label + "_px"] = T.project(p + 0.22 * UP)
        return row
    T.record(4.6, None, measure, static={"ruler": ruler, "snow_material": str(snow_mat), "block_mass_kg": 1.0, "start_speed_m_s": 2.0})


def sensors(T):
    """The rover drives across the clearing; its own camera gives colour, depth and labels."""
    base = "/World/Rover/Base"
    T.look([-3.4, -5.4, 1.5], [-0.65, -2.6, 0.2], 30)
    T.start_render({"robot": ("/World/Rover/Base/FrontCamera", (960, 540), ["rgb", "distance_to_image_plane", "semantic_segmentation"])})
    def control(ts):
        T.wheels(6 if 0.4 <= ts < 5.2 else 0)
        try: p, q = T.body(base)
        except Exception: p = np.array([-0.65, -2.05, 0.13])
        T.look(p + np.array([-2.7, -2.5, 1.45]), p + np.array([0.0, -0.3, 0.15]), 30)
    def measure(ts):
        p, q = T.body(base); return {"rover": r3(p)}
    T.record(5.6, control, measure)



def push(T):
    """The rover drives into the firepit: light charcoal scatters, a burnt log resists."""
    import omni.physics.tensors
    start = np.array([6.15, -3.15, 0.215]); T.place_rover(start, [1.0, 0.0, 0.0])
    T.P("/World/Wildlife").SetActive(False)
    names = [c.GetName() for c in T.P("/World/LooseProps").GetChildren() if "fireplace" in c.GetName() or c.GetName() in ("FallenLog_18", "FallenLog_19", "FallenLog_20", "FallenLog_21")]
    e0 = np.array([4.7, -1.2, 1.75]); e1 = np.array([5.9, -0.9, 1.95]); tgt = np.array([8.05, -3.15, 0.1])
    T.look(e0, tgt, 32); T.start_render()
    state = {"p0": {}, "mass": {}}
    def control(ts):
        T.wheels(8 if 0.5 <= ts < 4.3 else 0)
        T.look(lerp(e0, e1, smooth(0, 5.4, ts)), tgt, 32)
    def measure(ts):
        row = {"rover_x": round(float(T.body("/World/Rover/Base")[0][0]), 4)}
        if not state["mass"]:
            view = omni.physics.tensors.create_simulation_view("numpy", stage_id=T.ctx.get_stage_id(), backend="physx"); view.set_subspace_roots("/")
            for n in names:
                state["mass"][n] = round(float(view.create_rigid_body_view("/World/LooseProps/" + n).get_masses().flatten()[0]), 3)
        for n in names:
            p, q = T.body("/World/LooseProps/" + n)
            if n not in state["p0"]: state["p0"][n] = p
            row[n] = round(float(np.linalg.norm(p - state["p0"][n])), 4); row[n + "_px"] = T.project(p + 0.25 * UP)
        row["mass"] = state["mass"] if ts == 0 else None
        return row
    T.record(5.4, control, measure, static={"rover_mass_kg": 8.94})


def fence(T):
    """Low glide along the fence toward the gate."""
    plane, fwd, right = T.gate_frame()
    e0 = plane - 6.5 * fwd + 5.2 * right + 1.15 * UP; e1 = plane - 3.6 * fwd + 2.9 * right + 1.8 * UP
    g0 = plane - 1.5 * fwd + 0.7 * UP; g1 = plane - 0.35 * fwd + 0.45 * UP
    T.look(e0, g0, 30); T.start_render()
    def control(ts):
        u = smooth(0, 4.5, ts); T.look(lerp(e0, e1, u), lerp(g0, g1, u), 30)
    T.record(4.5, control)


def pond(T):
    """Glide out over the frozen pond toward the traffic cone."""
    e0 = np.array([4.9, -37.6, 1.9]); e1 = np.array([5.1, -41.6, 1.15]); g0 = np.array([5.6, -49.0, 0.6]); g1 = np.array([5.8, -51.0, 0.45])
    T.look(e0, g0, 32); T.start_render()
    def control(ts):
        u = smooth(0, 4.5, ts); T.look(lerp(e0, e1, u), lerp(g0, g1, u), 32)
    T.record(4.5, control)


def _lane_push(T, obstacle):
    """Same rover, same start, same wheel command. One loose object from the scene is placed in its lane."""
    import omni.physics.tensors
    T.P("/World/Wildlife").SetActive(False)
    start = np.array([4.41, -32.6, 0.215]); T.place_rover(start, [0.0, -1.0, 0.0])
    path = obstacle if obstacle.startswith("/") else "/World/LooseProps/" + obstacle
    lo, hi = T.box(path); size = hi - lo
    T.move_center(path, [4.41, start[1] - 1.15 - size[1] / 2, 0.0], lift=0.05)
    T.look([6.0, -31.9, 2.5], [4.41, -34.5, 0.1], 32); T.start_render()
    state = {}
    def control(ts): T.wheels(8 if 0.8 <= ts < 4.8 else 0)
    def measure(ts):
        pos, _ = T.body(path); rov, _ = T.body("/World/Rover/Base")
        if "mass" not in state:
            view = omni.physics.tensors.create_simulation_view("numpy", stage_id=T.ctx.get_stage_id(), backend="physx"); view.set_subspace_roots("/")
            state["mass"] = round(float(view.create_rigid_body_view(path).get_masses().flatten()[0]), 3)
        if "p0" not in state and ts >= 0.6: state["p0"] = pos; state["r0"] = rov
        d = float(np.linalg.norm((pos - state["p0"])[:2])) if "p0" in state else 0.0
        r = float(np.linalg.norm((rov - state["r0"])[:2])) if "r0" in state else 0.0
        return {"obstacle_m": round(d, 4), "rover_m": round(r, 4), "obstacle_px": T.project(pos + 0.3 * UP), "rover_px": T.project(rov + 0.3 * UP), "mass": state["mass"]}
    T.record(5.6, control, measure, static={"obstacle": obstacle, "wheel_rad_s": 8, "rover_mass_kg": 8.94})

def push_light(T): _lane_push(T, "/World/LiveObjects/traffic_cone")
def push_mid(T): _lane_push(T, "GEO_fireplace_burnt_log_01_15")
def push_heavy(T): _lane_push(T, "FallenLog_21")


def reeds(T):
    """The rover drives from snow through the shoreline reeds onto the ice. Trigger regions report entry and exit."""
    from omni.physx import get_physx_scene_query_interface
    T.P("/World/Wildlife").SetActive(False)
    cache = UsdGeom.BBoxCache(0, ["default", "render", "proxy"]); regs = []
    for prim in T.stage.Traverse(Usd.TraverseInstanceProxies()):
        if prim.GetName() != "PlantTouchRegion": continue
        b = cache.ComputeWorldBound(prim).ComputeAlignedRange(); lo, hi = np.array(b.GetMin()), np.array(b.GetMax())
        if hi[1] > -44.5 and lo[1] < -35.0 and hi[0] > 1.0 and lo[0] < 8.5: regs.append((lo, hi))
    def count(x): return sum(1 for lo, hi in regs if lo[0] - 0.25 <= x <= hi[0] + 0.25)
    def pick():
        best = None
        for x in sorted(np.arange(2.0, 7.51, 0.25), key=lambda v: abs(v - 4.41)):
            if T.blocked([x, -35.4, 0.25], [x, -44.0, 0.25], 0.0): continue
            c = count(x)
            if best is None or c > best[1]: best = (float(x), c)
            if c >= 2 and abs(x - 4.41) <= 1.0: break
        return best or (4.41, count(4.41))
    x, n = T.prepass(pick)
    print("FILM reeds lane x", x, "regions on lane", n, "candidates near shore", len(regs), flush=True)
    T.place_rover([x, -35.4, 0.215], [0.0, -1.0, 0.0])
    inside = T.watch_triggers("/World/Rover")
    T.look([x + 2.2, -32.0, 1.9], [x, -37.0, 0.2], 30); T.start_render()
    def control(ts):
        T.wheels(8 if 0.5 <= ts < 9.6 else 0)
        try: pos = T.body("/World/Rover/Base")[0]
        except Exception: pos = np.array([x, -35.4, 0.2])
        T.look(pos + np.array([2.2, 3.4, 1.9]), pos + np.array([0.0, -1.6, 0.2]), 30)
    def measure(ts):
        pos, _ = T.body("/World/Rover/Base"); gz, gpath = T.ground(pos[0], pos[1], float(pos[2]) + 0.6)
        now = sorted(k for k, v in inside.items() if v > 0); kinds = [T.region_name(k) for k in now]
        return {"rover": r3(pos), "surface": gpath.rsplit("/", 1)[-1], "veg_n": sum(1 for kd, _ in kinds if kd == "vegetation"),
                "game_n": sum(1 for kd, _ in kinds if kd == "game region"), "veg_names": sorted(set(n for kd, n in kinds if kd == "vegetation"))[:3],
                "game_names": sorted(set(n for kd, n in kinds if kd == "game region"))[:3], "rover_px": T.project(pos + 0.35 * UP)}
    T.record(10.0, control, measure, static={"lane_x": x})


def water(T):
    """A ball dropped into the creek. The water is a trigger volume: entry is reported, no buoyancy force is applied."""
    views = json.loads((here.parent / "side-by-side" / "game" / "views.json").read_text())["frames"][-1]
    src = np.eye(4); src[:3] = np.asarray(views["m"]).reshape(3, 4)
    basis = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1.0]])
    T.set_matrix((basis @ src).T, 20.25 / (2 * math.tan(math.radians(views["fov_y"]) / 2)))
    ball = "/World/LiveObjects/tennis_ball"
    # aim at the water seen through the middle of the frame: ray through a pixel, intersected with the water plane
    px, py, wz = 960.0, 610.0, -0.2418
    d = (px - W / 2) / W * 36.0 / T.f * T.m[0, :3] - (py - H / 2) / H * 20.25 / T.f * T.m[1, :3] - T.m[2, :3]
    hit = T.m[3, :3] + d * ((wz - T.m[3, 2]) / d[2])
    print("FILM water target", r3(hit), flush=True)
    T.move_center(ball, [hit[0], hit[1], wz], lift=1.1)
    inside = T.watch_triggers(ball)
    T.start_render()
    def measure(ts):
        pos, _ = T.body(ball); now = sorted(k for k, v in inside.items() if v > 0)
        wet = [k for k in now if T.region_name(k)[0] == "water"]
        return {"ball": r3(pos), "in_water": bool(wet), "regions": [list(T.region_name(k)) for k in now][:6], "ball_px": T.project(pos + 0.05 * UP)}
    T.record(2.6, None, measure, static={"release_above_water_m": 1.1}, slow=2)


def shovel(T):
    """Telescoping shovel: prismatic joint, 18 cm travel. The blade is held fixed so the handle travel is visible."""
    blade = "/World/LiveObjects/shovel"; handle = "/World/Mechanisms/ShovelHandle"
    UsdPhysics.RigidBodyAPI(T.P(blade)).CreateKinematicEnabledAttr(True)
    drive = UsdPhysics.DriveAPI(T.P("/World/Joints/ShovelSlide"), "linear").GetTargetPositionAttr()
    lo, hi = T.box(handle); c = (lo + hi) / 2
    offs = [np.array(o, float) for o in ([1.5, 1.2, 0.9], [-1.5, 1.2, 0.9], [1.5, -1.2, 0.9], [-1.5, -1.2, 0.9], [0.2, 1.6, 1.6])]
    eye = T.prepass(lambda: next((c + o for o in offs if not T.blocked(c + o, c, 0.3)), c + offs[-1]))
    T.look(eye, c, 45); T.start_render()
    state = {}
    def control(ts): drive.Set(0.18 if 0.7 <= ts < 3.9 else 0.0)
    def measure(ts):
        pos, _ = T.body(handle)
        if "p0" not in state: state["p0"] = pos
        return {"slide_m": round(float(np.linalg.norm(pos - state["p0"])), 4), "handle_px": T.project(pos + 0.1 * UP)}
    T.record(5.4, control, measure, static={"target_m": 0.18})


class OriginalGame:
    """The released game's wildlife controllers, run headless inside this process (embedded Godot runtime)."""
    def __init__(self):
        import ctypes
        from concurrent.futures import ThreadPoolExecutor
        self.ctypes = ctypes; self.worker = ThreadPoolExecutor(max_workers=1); self.worker.submit(self.start).result()
    def start(self):
        ctypes = self.ctypes; root = here.parent; save = here / "wildlife-data"; save.mkdir(exist_ok=True)
        os.environ["DOGWALK_USER_DIR"] = str(save)
        dll = root / "runtime" / "dogwalk_runtime.dll"; self.lib = ctypes.CDLL(str(dll))
        self.lib.dw_create.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_char_p)]
        self.lib.dw_call.argtypes = [ctypes.c_char_p, ctypes.c_char_p]; self.lib.dw_call.restype = ctypes.c_char_p; self.lib.dw_close.restype = None
        args = [str(dll), "--headless", "--audio-driver", "Dummy", "--fixed-fps", "60", "--disable-crash-handler", "--main-pack", str(PACK),
                "--log-file", str(save / "godot.log"), "--script", str(root / "release_boot.gd"), "res://game.tscn", "--", "--observer", str(root / "live_wildlife" / "wildlife_runtime.gd")]
        argv = [a.replace("\\", "/").encode() for a in args]
        code = self.lib.dw_create(len(argv), (ctypes.c_char_p * len(argv))(*argv))
        if code: raise RuntimeError(f"game runtime did not start ({code})")
        for _ in range(600):
            self.lib.dw_step(); info = self.call("catalog", {})
            if info: self.placements = info; return
        raise RuntimeError("wildlife did not initialise")
    def call(self, name, request):
        data = self.lib.dw_call(name.encode(), json.dumps(request).encode()); return json.loads(data) if data else None
    def step(self, selected, position, frames):
        def advance():
            self.call("set_visitor", list(map(float, position)))
            for _ in range(frames):
                if self.lib.dw_step() != 0: raise RuntimeError("game runtime exited")
            return self.call("sample", selected)
        return self.worker.submit(advance).result()
    def close(self):
        self.worker.submit(self.lib.dw_close).result(); self.worker.shutdown()


def wildlife(T):
    """Birds are driven by the game's own controller code; the rover's position is passed in as the visitor."""
    sys.path.insert(0, str(WILD)); from native_animal import NativeAnimal
    game = OriginalGame()
    try:
        names = sorted(game.placements); models = {k: NativeAnimal(T.stage, k) for k in names}
        birds = {k: np.array(v, float) for k, v in game.placements.items() if k.lower().startswith("bird")}
        def pick():
            found = []
            for k, b in birds.items():
                gz, _ = T.ground(b[0], b[1], float(b[2]) + 0.4)
                if gz is None or b[2] - gz > 2.0: continue
                for ang in np.arange(0, 360, 30):
                    dvec = np.array([math.cos(math.radians(ang)), math.sin(math.radians(ang)), 0.0]); st = b + 6.5 * dvec
                    sz, _ = T.ground(st[0], st[1], float(b[2]) + 4.0)
                    if sz is None or abs(sz - gz) > 0.3: continue
                    a0 = np.array([st[0], st[1], sz + 0.25]); a1 = np.array([b[0], b[1], gz + 0.25]) + 1.4 * dvec
                    if T.blocked(a0, a1, 0.0): continue
                    mid = b + 2.0 * dvec; perp = np.array([-dvec[1], dvec[0], 0.0])
                    for sgn in (1, -1):
                        eye = mid + sgn * 4.2 * perp + np.array([0, 0, 1.7 + gz - mid[2]])
                        if not T.blocked(eye, b + 0.2 * UP, 0.3) and not T.blocked(eye, b + 5.0 * dvec + 0.3 * UP, 0.3):
                            found.append((float(b[2] - gz) + 0.02 * float(np.linalg.norm(b[:2])), k, st, sz, gz, eye, dvec)); break
            return min(found, key=lambda f: f[0]) if found else None
        choice = T.prepass(pick)
        if choice is None: raise RuntimeError("no bird with a clear approach was found")
        _, bird, st, sz, gz, eye, dvec = choice; b = birds[bird]
        print("FILM wildlife bird", bird, r3(b), "start", r3(st), "perch_height", round(float(b[2] - gz), 2), flush=True)
        T.place_rover([st[0], st[1], sz + 0.215], -dvec)
        mid = b + 2.0 * dvec
        T.look(eye, [mid[0], mid[1], gz + 0.35], 24); T.start_render()
        state = {"dist": 9.0}
        def control(ts):
            T.wheels(8 if (ts >= 0.6 and state["dist"] > 1.2) else 0)
        def measure(ts):
            pos, _ = T.body("/World/Rover/Base"); state["dist"] = float(np.linalg.norm((pos - b)[:2]))
            snap = game.step(names, pos, 2)
            with Sdf.ChangeBlock():
                for k, data in snap.items(): models[k].update(data)
            cur = T.world_pos("/World/Wildlife/" + bird) if snap[bird]["visible"] else b
            return {"dist_m": round(state["dist"], 3), "state": snap[bird]["state"], "visible": bool(snap[bird]["visible"]), "bird_px": T.project(cur + 0.25 * UP),
                    "perch_px": T.project(b + 0.25 * UP), "rover_px": T.project(pos + 0.35 * UP), "visible_birds": int(sum(1 for k in names if snap[k]["visible"]))}
        T.record(10.0, control, measure, static={"bird": bird, "actors_linked": len(names)})
    finally:
        game.close()


def labels(T):
    """Semantic class labels across the map, from the main camera."""
    e0, e1 = [-7.65, -9.05, 6.63], [-12.5, -14.0, 11.5]; t0, t1 = [0.35, -1.05, 0.13], [1.5, 0.5, 0.0]
    T.look(e0, t0, 28); T.start_render(main_sem=True)
    def control(ts):
        u = smooth(0, 5.0, ts); T.look(lerp(e0, e1, u), lerp(t0, t1, u), 28)
    T.record(5.0, control)

def masses(T):
    """No filming: print mass and place of loose props near the firepit, and the update step."""
    import omni.physics.tensors
    T.timeline.play(); T.timeline.commit()
    t0 = T.timeline.get_current_time()
    for _ in range(30): app.update()
    print("FILM dt_per_update", round((T.timeline.get_current_time() - t0) / 30, 5), flush=True)
    view = omni.physics.tensors.create_simulation_view("numpy", stage_id=T.ctx.get_stage_id(), backend="physx"); view.set_subspace_roots("/")
    rows = []
    for c in T.P("/World/LooseProps").GetChildren():
        path = str(c.GetPath())
        try:
            p, q = T.body(path)
            if np.linalg.norm(p[:2] - np.array([7.96, -1.38])) > 9: continue
            lo, hi = T.box(path); m = float(view.create_rigid_body_view(path).get_masses().flatten()[0])
            rows.append({"name": c.GetName(), "pos": r3(p), "size": r3(hi - lo), "mass_kg": round(m, 3)})
        except Exception as e:
            rows.append({"name": c.GetName(), "error": str(e)[:80]})
    print("FILM masses " + json.dumps(rows), flush=True)
    print("FILM frontcam", bool(T.P("/World/Rover/Base/FrontCamera")), "snowmat",
          str(UsdShade.MaterialBindingAPI(T.P("/World/Ground/snow")).GetDirectBinding(materialPurpose="physics").GetMaterialPath()), flush=True)


REGISTRY = {f.__name__: f for f in (establish, gate, latch, plank, drops, drops_moon, friction, sensors, masses, push, fence, pond,
                                    push_light, push_mid, push_heavy, reeds, water, shovel, wildlife, labels)}
STAGES = {"water": CREEK}
status = 1
try:
    for name in SHOTS:
        take = None
        try:
            take = Take(name, STAGES.get(name))
            REGISTRY[name](take)
        except Exception:
            traceback.print_exc(); print("FILM FAILED", name, flush=True)
        finally:
            if take is not None:
                try: take.close()
                except Exception: traceback.print_exc()
    status = 0
except Exception:
    traceback.print_exc()
finally:
    app.close(exit_code=status)
