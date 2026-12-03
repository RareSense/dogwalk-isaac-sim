"""Edit the filmed shots into the series opener, written as a short technical report.
usage: python post2.py [--stills] [step ...]     (no steps = all, then the final cut)"""
import json, os, shutil, subprocess, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

here = Path(__file__).resolve().parent
OUT = here / "post2"; OUT.mkdir(exist_ok=True)
STILLS = "--stills" in sys.argv
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
FFMPEG = shutil.which("ffmpeg") or r"C:\ffmpeg-8.1.1-full_build\bin\ffmpeg.exe"
SBS = here / "sbs" if (here / "sbs").exists() else here.parent / "side-by-side"
W, H, TOP, BOT, FPS = 1920, 1080, 92, 136, 30
BG = (11, 12, 15); INK = (16, 18, 22); WHITE = (244, 244, 246); GREY = (168, 172, 182); DIM = (112, 116, 126); RULE = (58, 61, 70)
SRC = (245, 121, 42); SIM = (118, 185, 0)          # source game / simulation
CREDIT = "DOGWALK (CC) Blender Foundation | studio.blender.org/dogwalk"
_cache = {}
def sans(size, wght=400):
    k = ("s", size, wght)
    if k not in _cache:
        f = ImageFont.truetype(str(here / "fonts" / "Inter-var.ttf"), size); f.set_variation_by_axes([min(32, max(14, size)), wght]); _cache[k] = f
    return _cache[k]
def mono(size, medium=False):
    k = ("m", size, medium)
    if k not in _cache: _cache[k] = ImageFont.truetype(str(here / "fonts" / ("PlexMono-Medium.ttf" if medium else "PlexMono-Regular.ttf")), size)
    return _cache[k]
def fit(d, text, size, wght, width):
    while size > 14 and d.textlength(text, font=sans(size, wght)) > width: size -= 1
    return sans(size, wght)

TAGS = {"sim": (SIM, "SIMULATION", "NVIDIA Isaac Sim 6.2  ·  PhysX  ·  RTX renderer"),
        "src": (SRC, "SOURCE GAME", "DOGWALK v1.0.4, Blender Studio  ·  Godot 4.4 renderer"),
        "both": (None, "Converting a released game into a robot-simulation scene", "Log 01  ·  4 December 2026"),
        "hyb": ("both", "GAME + SIMULATION", "game renderer and story logic  ·  rover physics in Isaac Sim (PhysX)"),
        "emb": ("both", "GAME INSIDE ISAAC SIM", "Godot 4.4 library loaded in the Isaac Sim process"),
        "cmp": (None, "", "")}

def frame_bars(d, section, l1, l2=None, tag="sim"):
    d.rectangle([0, 0, W, TOP], fill=BG); d.rectangle([0, H - BOT, W, H], fill=BG)
    d.line([0, TOP, W, TOP], fill=RULE, width=2); d.line([0, H - BOT, W, H - BOT], fill=RULE, width=2)
    col, name, detail = TAGS[tag]
    x = 40
    if col == "both":
        d.rectangle([40, 34, 62, 56], fill=SRC); d.rectangle([68, 34, 90, 56], fill=SIM); x = 104
    elif col:
        d.rectangle([40, 34, 62, 56], fill=col); x = 76
    if name:
        d.text((x, 30), name, font=sans(25, 700), fill=WHITE)
        d.text((x + d.textlength(name, font=sans(25, 700)) + 18, 33), detail, font=sans(22, 400), fill=GREY)
    f = sans(24, 500); d.text((W - 40 - d.textlength(section, font=f), 31), section, font=f, fill=WHITE)
    d.text((40, H - BOT + 22), l1, font=fit(d, l1, 30, 500, W - 80), fill=WHITE)
    if l2: d.text((40, H - BOT + 66), l2, font=fit(d, l2, 24, 400, W - 80), fill=GREY)
    f = sans(15, 400); d.text((W - 40 - d.textlength(CREDIT, font=f), H - 26), CREDIT, font=f, fill=DIM)

GREEK = "θμ"
def vruns(text):
    text = text.replace("-", "−"); runs = []
    for ch in text:
        kind = ch in GREEK
        if runs and runs[-1][0] == kind: runs[-1][1] += ch
        else: runs.append([kind, ch])
    return runs
def vwidth(d, text, size):
    return sum(d.textlength(t, font=(sans(size, 600) if g else mono(size, True))) for g, t in vruns(text))
def vtext(d, x, y, text, size, fill=WHITE):
    for g, t in vruns(text):
        f = sans(size, 600) if g else mono(size, True)
        d.text((x, y + (1 if g else 0)), t, font=f, fill=fill); x += d.textlength(t, font=f)

def callout(d, anchor, title, value, note=None, dx=70, dy=-130):
    if not anchor: return
    ax, ay = anchor
    if not (-200 <= ax <= W + 200 and -300 <= ay <= H + 300): return
    ax = min(max(ax, 30), W - 30); ay = min(max(ay, TOP + 30), H - BOT - 30)
    ft, fv, fn = sans(15, 600), mono(32, True), mono(17)
    title = "".join(c if c in GREEK else c.upper() for c in title); note = note.replace("-", "−") if note else note
    w = int(max(d.textlength(title, font=ft), vwidth(d, value, 32), d.textlength(note, font=fn) if note else 0) + 36)
    h = 82 + (26 if note else 0)
    x = int(min(max(ax + dx, 20), W - w - 20)); y = int(min(max(ay + dy, TOP + 14), H - BOT - h - 14))
    px = x if ax < x else (x + w if ax > x + w else ax); py = y + h if ay > y + h else (y if ay < y else ay)
    d.line([ax, ay, px, py], fill=INK, width=5); d.line([ax, ay, px, py], fill=WHITE, width=2)
    d.ellipse([ax - 7, ay - 7, ax + 7, ay + 7], fill=INK, outline=WHITE, width=3)
    d.rectangle([x, y, x + w, y + h], fill=INK, outline=(214, 216, 222), width=2)
    d.text((x + 18, y + 12), title, font=ft, fill=GREY)
    vtext(d, x + 18, y + 33, value, 32)
    if note: d.text((x + 18, y + 76), note, font=fn, fill=GREY)

def encode(folder, dst):
    subprocess.run([FFMPEG, "-v", "error", "-y", "-framerate", str(FPS), "-i", str(folder / "c_%04d.jpg"), "-c:v", "libx264", "-preset", "medium",
                    "-crf", "17", "-pix_fmt", "yuv420p", "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                    "-r", str(FPS), "-an", str(dst)], check=True)

def emit(name, frames):
    """frames: iterator of PIL images. Writes the segment, or a few stills."""
    comp = OUT / name; comp.mkdir(exist_ok=True)
    for old in comp.glob("c_*.jpg"): old.unlink()
    n = 0
    for img in frames:
        img.save(comp / f"c_{n:04d}.jpg", quality=94); n += 1
    if STILLS:
        for k, p in enumerate(sorted(comp.glob("c_*.jpg"))): shutil.copy(p, OUT / f"still_{name}_{k}.jpg")
    elif n:
        encode(comp, OUT / f"{name}.mp4")
    print("POST2", name, n, flush=True)

def pick(seq):
    """All items normally; two representative ones when only stills are wanted."""
    seq = list(seq)
    return seq if not STILLS or len(seq) < 3 else [seq[len(seq) // 3], seq[(2 * len(seq)) // 3]]

def hold(img, seconds):
    for _ in range(1 if STILLS else int(round(seconds * FPS))): yield img

GAME = here / "game"            # recordings of the released game (only present where the final cut is assembled)
def clip_frames(video, ss, dur, speed=1.0, y0=58, fit=False):
    """Frames from a recording: scaled to fill the frame (cropped from row y0) or fitted between the bars."""
    tmp = OUT / "_tmp"; tmp.mkdir(exist_ok=True)
    for old in tmp.glob("*.jpg"): old.unlink()
    if fit: vf = f"setpts=(PTS-STARTPTS)/{speed},fps={FPS},scale=-2:{H - TOP - BOT},pad={W}:{H}:(ow-iw)/2:{TOP}:color=0x0b0c0f"
    else: vf = f"setpts=(PTS-STARTPTS)/{speed},fps={FPS},scale={W}:-2,crop={W}:{H}:0:{y0}"
    cmd = [FFMPEG, "-v", "error", "-y", "-ss", str(ss + (dur * speed / 2 if STILLS else 0)), "-t", str(dur * speed), "-i", str(video), "-vf", vf]
    cmd += ["-frames:v", "1"] if STILLS else ["-t", str(dur)]
    subprocess.run(cmd + ["-q:v", "2", str(tmp / "%05d.jpg")], check=True)
    for p_ in sorted(tmp.glob("*.jpg")): yield Image.open(p_).convert("RGB")

def clips(name, section, parts, tag):
    """parts: (file, start, seconds_on_screen, speed, y0 or 'fit', (line1, line2))"""
    def gen():
        for file, ss, dur, speed, y0, cap in parts:
            for img in clip_frames(GAME / file, ss, dur, speed, 0 if y0 == "fit" else y0, y0 == "fit"):
                frame_bars(ImageDraw.Draw(img), section, cap[0], cap[1], tag); yield img
    emit(name, gen())

def panels(name, section, items, cap, seconds, pw, ph, tag="cmp"):
    """items: (PIL image, colour, heading, sub). One row of labelled stills."""
    img = Image.new("RGB", (W, H), BG); d = ImageDraw.Draw(img)
    gap = 14; x = (W - len(items) * pw - (len(items) - 1) * gap) // 2; y = TOP + (H - TOP - BOT - ph) // 2 + 24
    for im, col, head, sub in items:
        img.paste(im.convert("RGB").resize((pw, ph), Image.LANCZOS), (x, y))
        d.rectangle([x, y - 4, x + pw, y - 1], fill=col); d.rectangle([x, y - 50, x + 18, y - 32], fill=col)
        d.text((x + 30, y - 56), head, font=sans(22, 700), fill=WHITE)
        if sub: d.text((x + 30 + d.textlength(head, font=sans(22, 700)) + 12, y - 54), sub, font=fit(d, sub, 19, 400, pw - 60 - d.textlength(head, font=sans(22, 700))), fill=GREY)
        x += pw + gap
    frame_bars(d, section, cap[0], cap[1], tag)
    emit(name, hold(img, seconds))

def shot(name, section, caption, draw=None, first=0, last=None, src=None, hold_last=0.0, speed=1.0):
    src = src or name
    tele = json.loads((here / src / "telemetry.json").read_text()); rows = tele["rows"]
    last = len(rows) if last is None else last
    def gen():
        img = None
        for i in pick(sorted(set(int(first + k * speed) for k in range(int((last - first) / speed))))):
            p = here / src / f"f_{i:04d}.jpg"
            if not p.exists(): continue
            img = Image.open(p).convert("RGB"); d = ImageDraw.Draw(img)
            if draw: draw(d, img, rows[i], tele)
            l1, l2 = caption(rows[i]) if callable(caption) else caption
            frame_bars(d, section, l1, l2)
            yield img
        if img is not None and hold_last and not STILLS:
            for _ in range(int(round(hold_last * FPS))): yield img
    emit(name, gen())

def slide(section=None):
    img = Image.new("RGB", (W, H), BG); d = ImageDraw.Draw(img)
    if section:
        f = sans(24, 500); d.text((W - 40 - d.textlength(section, font=f), 31), section, font=f, fill=WHITE)
        d.line([0, TOP, W, TOP], fill=RULE, width=2)
    f = sans(15, 400); d.text((W - 40 - d.textlength(CREDIT, font=f), H - 26), CREDIT, font=f, fill=DIM)
    return img, d

def table(d, x, y, head, rows, widths, row_h=62):
    f_h, f_a, f_b = sans(20, 600), sans(28, 500), sans(25, 400)
    cx = x
    for h_, w_ in zip(head, widths): d.text((cx, y), h_.upper(), font=f_h, fill=GREY); cx += w_
    y += 38; d.line([x, y, x + sum(widths), y], fill=WHITE, width=2); y += 16
    for r in rows:
        cx = x
        for k, (cell, w_) in enumerate(zip(r, widths)):
            font = f_a if k == 0 else (mono(26, True) if k == 1 and len(r) == 3 else f_b)
            d.text((cx, y + (2 if font is not f_a else 0)), cell, font=fit(d, cell, 25, 400, w_ - 24) if font is f_b else font, fill=WHITE if k < 2 else GREY); cx += w_
        y += row_h; d.line([x, y - 14, x + sum(widths), y - 14], fill=RULE, width=1)
    return y

def depth_rgb(a):
    a = np.asarray(a, np.float32); ok = np.isfinite(a) & (a > 0)
    if not ok.any(): return np.zeros((*a.shape, 3), np.uint8)
    lo, hi = np.percentile(a[ok], [1, 97]); t = np.clip((a - lo) / max(1e-6, hi - lo), 0, 1); t[~ok] = 1
    stops = np.array([[252, 253, 191], [254, 176, 120], [241, 96, 93], [183, 55, 121], [114, 31, 129], [44, 17, 95], [8, 8, 30]], float)
    x = t * (len(stops) - 1); j = np.clip(x.astype(int), 0, len(stops) - 2); f = (x - j)[..., None]
    return (stops[j] * (1 - f) + stops[j + 1] * f).astype(np.uint8)


# ------------------------------------------------------------------ steps
def s_title():
    img, d = slide()
    x = 160
    d.text((x, 196), "LOG 01  ·  4 DECEMBER 2026", font=sans(22, 600), fill=GREY)
    d.text((x, 250), "Converting a released game into", font=sans(66, 600), fill=WHITE)
    d.text((x, 332), "a robot-simulation scene", font=sans(66, 600), fill=WHITE)
    d.line([x, 446, x + 1600, 446], fill=RULE, width=2)
    rows = [(SRC, "Source", "DOGWALK v1.0.4, an open game by Blender Studio. Godot 4.4. CC BY 4.0."),
            (SIM, "Target", "An OpenUSD scene in NVIDIA Isaac Sim 6.2, with PhysX rigid-body physics and RTX rendering."),
            (None, "Question", "Which parts of a finished game carry over to a physics simulator, and which have to be added?"),
            (None, "Hardware", "GeForce RTX 4070 Laptop GPU, 8 GB, for all Isaac Sim footage in this video.")]
    y = 492
    for col, k, v in rows:
        if col: d.rectangle([x, y + 8, x + 20, y + 28], fill=col)
        d.text((x + 40, y), k, font=sans(29, 600), fill=WHITE); d.text((x + 240, y + 2), v, font=sans(28, 400), fill=GREY); y += 74
    emit("title", hold(img, 1.0))

def s_ab():
    """Matched frames: released game (left) and converted scene in Isaac Sim (right), same camera pose and time."""
    names = sorted(p.name for p in (SBS / "game").glob("opening-*.jpg"))
    pw, ph = 936, 526; py = TOP + (H - TOP - BOT - ph) // 2 + 22
    def gen():
        for n in pick(names):
            t = int(n[8:11]) / 15.0
            img = Image.new("RGB", (W, H), BG); d = ImageDraw.Draw(img)
            for k, (side, col, head, sub) in enumerate((("game", SRC, "SOURCE GAME", "DOGWALK v1.0.4  ·  Godot 4.4 renderer"), ("isaac", SIM, "SIMULATION", "converted USD scene  ·  Isaac Sim RTX renderer"))):
                x = 16 + k * (pw + 16)
                img.paste(Image.open(SBS / side / n).convert("RGB").resize((pw, ph), Image.LANCZOS), (x, py))
                d.rectangle([x, py - 4, x + pw, py - 1], fill=col)
                d.rectangle([x, py - 58, x + 22, py - 36], fill=col)
                d.text((x + 36, py - 63), head, font=sans(26, 700), fill=WHITE)
                d.text((x + 36 + d.textlength(head, font=sans(26, 700)) + 16, py - 60), sub, font=sans(22, 400), fill=GREY)
            d.text((W / 2 - 60, py + ph + 18), "t = %.2f s" % t, font=mono(22), fill=GREY)
            frame_bars(d, "Overview",
                       "Left: the released game. Right: the same scene after conversion, in Isaac Sim. Identical camera pose and animation time in every frame.",
                       "30,648 of 30,661 environment meshes keep their released placement. Materials are re-authored for USD, so shading differs. The rover is added.", tag="both")
            yield img
            if not STILLS: yield img          # 15 fps source
    emit("ab", gen())

def s_table():
    img, d = slide("2  Conversion")
    x = 160
    d.text((x, 150), "Table 1.  Contents of the converted scene", font=sans(44, 600), fill=WHITE)
    d.text((x, 214), "Release v1.0.4, source revision 34c527e. Counts are from the build's own inventory and solver checks.", font=sans(25, 400), fill=GREY)
    table(d, x, 300, ["Quantity", "Count", "How it was checked"],
          [["Environment meshes", "30,648 / 30,661", "placement identical to the release; 13 meshes of one shrub are absent from the release"],
           ["Static collision shapes", "3,448", "every shape returns a hit to a PhysX ray query"],
           ["Rigid bodies", "107", "44 dynamic, 63 kinematic; all registered by the solver"],
           ["Joints", "9", "gate hinge, latch, loose plank, shovel, leash limit, four rover axles"],
           ["Physics materials", "21", "friction, restitution and density; values are assumed, not calibrated"]],
          [420, 330, 850], row_h=84)
    emit("table", hold(img, 5.0))

def s_establish():
    shot("establish", "Overview",
         ("Converted scene in Isaac Sim: the opening clearing, the two game characters and an added four-wheel rover (8.9 kg).",
          "In this build of the scene the characters replay 8 s of recorded motion. Section 7.2 shows them driven by the game's scripts."), first=14, last=164)

def s_fence():
    shot("fence", "3  Articulation",
         ("Fence line with the gate, its latch and a loose plank.",
          "In the game these move in a scripted sequence (animation with a collider swap). In the simulator each one is a joint driven by the solver."), first=6, last=110)

def s_gate():
    def cap(r):
        t = r["i"] / FPS
        if t < 3.2: return ("3.1  Revolute joint, gate. Closed (θ = 0°), the leaf is a collider: the rover, driven at 8 rad/s wheel speed, is stopped at it.", "Contact is between the two front wheels and the gate leaf.")
        if t < 5.4: return ("3.1  Revolute joint, gate. Position drive from 0° to −90°.", "Authored joint limits: −94° and +1°.")
        return ("3.1  Revolute joint, gate. With the gate open, the same wheel command takes the rover through.", "s is the rover's distance past the gate plane.")
    def draw(d, img, r, tele):
        hp = r.get("hinge_px")
        callout(d, [hp[0], hp[1] + 150] if hp else None, "gate hinge", "θ = %.0f°" % (round(r["gate_deg"]) + 0.0), "limits −94°, +1°", dx=70, dy=-230)
        callout(d, r.get("rover_px"), "rover, 8.9 kg", "s = %+.2f m" % r["rover_offset_m"], dx=-330, dy=-170)
    shot("gate", "3  Articulation", cap, draw, first=4)

def s_latch():
    def draw(d, img, r, tele):
        callout(d, r.get("latch_px"), "latch", "x = %.1f mm" % (r["slide_m"] * 1000), "target 60 mm", dx=120, dy=-190)
    shot("latch", "3  Articulation", ("3.2  Prismatic joint, gate latch. Position drive from 0 to 60 mm and back.", "Measured travel: 59.8 mm."), draw, first=4)

def s_plank():
    def draw(d, img, r, tele):
        pp = r.get("plank_px")
        callout(d, [pp[0], pp[1] + 110] if pp else None, "loose plank", "θ = %.1f°" % r["angle_deg"], "target 24.5°", dx=110, dy=-200)
    shot("plank", "3  Articulation", ("3.3  Revolute joint, loose fence plank. Position drive from 0° to 24.5° and back.",
                                      "Measured peak: 23.7°. In the game the child passes through this gap during the gate sequence."), draw, first=4)

def s_friction():
    def draw(d, img, r, tele):
        f = mono(19)
        for tick in tele["static"]["ruler"]:
            a, b = tick["a"], tick["b"]
            if not a or not b: continue
            d.line([a[0], a[1], b[0], b[1]], fill=INK, width=4); d.line([a[0], a[1], b[0], b[1]], fill=WHITE, width=2)
            lab = "%.1f m" % tick["m"]; end = a if a[0] < b[0] else b
            d.text((end[0] - d.textlength(lab, font=f) - 14, end[1] - 12), lab, font=f, fill=WHITE, stroke_width=3, stroke_fill=INK)
        callout(d, r.get("ice_px"), "ice surface, μ = 0.10", "d = %.2f m" % max(0.0, r["ice_m"]), dx=-320, dy=-170)
        callout(d, r.get("snow_px"), "snow material, μ = 0.65", "d = %.2f m" % max(0.0, r["snow_m"]), dx=90, dy=-190)
    shot("friction", "4  Friction",
         ("Sliding test. Two 1 kg blocks start at 2 m/s: one on the pond ice (μ = 0.10), one on a test strip given the snow material (μ = 0.65).",
          "Stopping distance: 2.07 m and 0.31 m. The Coulomb model, v²/2μg, gives 2.04 m and 0.31 m. Both coefficients are assumed, not measured."), draw, hold_last=1.6)

def s_drops():
    te = json.loads((here / "drops" / "telemetry.json").read_text()); tm = json.loads((here / "drops_moon" / "telemetry.json").read_text())
    n = min(len(te["rows"]), len(tm["rows"])); rest = te["rows"][-1]["tennis_ball"][2]
    def gen():
        landed = {}; img = None
        for i in range(n):
            if not (here / "drops" / f"f_{i:04d}.jpg").exists():
                for take, tele in (("drops", te), ("drops_moon", tm)):
                    r = tele["rows"][i]
                    if r["tennis_ball"][2] - rest < 0.02 and take not in landed: landed[take] = r["t"]
                continue
            img = Image.new("RGB", (W, H), BG); d = ImageDraw.Draw(img)
            for side, (take, tele, g) in enumerate((("drops", te, "g = 9.81 m/s²"), ("drops_moon", tm, "g = 1.62 m/s²"))):
                x0 = side * 960; r = tele["rows"][i]
                img.paste(Image.open(here / take / f"f_{i:04d}.jpg").convert("RGB").crop((480, 0, 1440, H)), (x0, 0))
                if r["tennis_ball"][2] - rest < 0.02 and take not in landed: landed[take] = r["t"]
                hx, hy, hw = x0 + 28, TOP + 24, 372
                d.rectangle([hx, hy, hx + hw, hy + 108], fill=INK, outline=(214, 216, 222), width=2)
                d.text((hx + 18, hy + 12), ("EARTH GRAVITY" if side == 0 else "MOON GRAVITY"), font=sans(15, 600), fill=GREY)
                d.text((hx + 18, hy + 33), g, font=mono(32, True), fill=WHITE)
                d.text((hx + 18, hy + 76), ("ball contact at t = %.2f s" % landed[take]) if take in landed else ("t = %.2f s" % r["t"]), font=mono(17), fill=GREY)
            d.rectangle([958, TOP, 961, H - BOT], fill=BG)
            frame_bars(d, "5  Rigid-body dynamics",
                       "Free fall. Three rigid bodies from the game (cone 1.2 kg, ball 0.22 kg, branch 0.12 kg) released from 1.2 m under two values of g. Playback at 0.5×.",
                       "Ball contact at 0.48 s and 1.20 s. √(2h/g) gives 0.49 s and 1.22 s. The masses are assumed from size and material.")
            yield img
        if img is not None and not STILLS:
            for _ in range(int(1.2 * FPS)): yield img
    emit("drops", gen())

def s_sensors():
    src = here / "sensors"
    def draw(d, img, r, tele):
        i = r["i"]; pw, ph = 420, 236; y = H - BOT - ph - 26; panels = []
        if (src / f"robot_rgb_{i:04d}.jpg").exists(): panels.append(("RGB", Image.open(src / f"robot_rgb_{i:04d}.jpg").convert("RGB")))
        if (src / f"robot_depth_{i:04d}.npy").exists(): panels.append(("DEPTH", Image.fromarray(depth_rgb(np.load(src / f"robot_depth_{i:04d}.npy").astype(np.float32)))))
        if (src / f"robot_sem_{i:04d}.png").exists(): panels.append(("SEGMENTATION", Image.open(src / f"robot_sem_{i:04d}.png").convert("RGB")))
        x = W - 26 - len(panels) * (pw + 14) + 14
        for label, im in panels:
            d.rectangle([x - 3, y - 34, x + pw + 3, y + ph + 3], fill=INK, outline=(214, 216, 222), width=2)
            img.paste(im.resize((pw, ph), Image.LANCZOS), (x, y))
            d.text((x + 8, y - 28), "ROVER CAMERA  ·  " + label, font=sans(15, 600), fill=GREY); x += pw + 14
    shot("sensors", "6  Sensors and regions",
         ("6.1  Rover-mounted camera, 960 × 540, rendered by the simulator while the rover drives: RGB, depth and semantic segmentation.",
          "Depth is distance to the image plane, in metres. Segmentation classes are the labels assigned to each object during conversion."), draw, first=4)

def s_status():
    img, d = slide("9  Status")
    x = 160
    d.text((x, 104), "Table 2.  State of the conversion, 4 December 2026", font=sans(40, 600), fill=WHITE)
    y = table(d, x, 170, ["Converted", "Evidence in this video"],
              [["Map geometry and placement", "section 2, Table 1"], ["Collision", "gate stops the rover (3.1)"], ["Joints", "gate, latch, plank, shovel (3.1 to 3.4)"],
               ["Surface friction, assumed values", "sliding test (4)"], ["Rigid bodies, assumed masses", "free fall and push test (5)"], ["Camera, depth, segmentation", "rover camera (6.1)"],
               ["Trigger regions from the game", "reeds and game zones (6.2)"], ["Game controller code in Isaac Sim", "birds (7.1)"],
               ["Story playable in Isaac Sim, driven by the game's scripts", "native playthrough (7.2); 12 of 64 fidelity checks pass"],
               ["Game-to-simulator pose and contact link", "gate sequence, dog pushing the rover (8)"]],
              [760, 880], row_h=44)
    y = table(d, x, y + 12, ["Not converted", "Current state"],
              [["Robot-to-character response", "characters follow the game's scripts; a robot cannot yet push or pull them"],
               ["Creek channel", "the ground collider spans the creek: a dropped ball rests above the water (found while filming)"],
               ["Deformable snow, fluid water", "snow and ice are rigid surfaces; water is a trigger volume"],
               ["Calibrated physical parameters", "all masses and coefficients are estimates"], ["Robot learning", "no policy has been trained or evaluated in this scene"]],
              [760, 880], row_h=44)
    emit("status", hold(img, 7.0))

def s_credit():
    img, d = slide()
    x = 160
    d.text((x, 330), "Source game", font=sans(22, 600), fill=GREY)
    d.text((x, 372), "DOGWALK, by Blender Studio", font=sans(60, 600), fill=WHITE)
    d.text((x, 470), "(CC) Blender Foundation | studio.blender.org/dogwalk", font=sans(30, 400), fill=WHITE)
    d.text((x, 530), "Game art, music and code used under CC BY 4.0. Music: the game's soundtrack, composed by Max de Kroon.", font=sans(26, 400), fill=GREY)
    d.text((x, 574), "Changes: conversion to OpenUSD, collision, joints, physics materials, a rover and sensors.", font=sans(26, 400), fill=GREY)
    d.text((x, 618), "This is an independent project. It is not affiliated with or endorsed by Blender Studio or NVIDIA.", font=sans(26, 400), fill=GREY)
    emit("credit", hold(img, 4.0))

def s_pond():
    shot("pond", "2  Conversion", ("The frozen pond in the converted scene, with the traffic cone from the game's last quest.",
                                   "Snow and ice are separate rigid surfaces, each bound to its own physics material."), first=6)

def s_source():
    f = "src-quests.avi"; sec = "1  Source game"
    c1 = ("1  Source game. DOGWALK is a short open game by Blender Studio: the player steers the dog, and the child follows on a leash.",
          "Released build v1.0.4, recorded on the RTX laptop with scripted controller input. Drawn by the game's own engine, Godot 4.4.")
    c3 = ("1  Source game. Gate sequence: the child inspects the fence, passes through the gap at a loose plank and unlocks the gate from inside.",
          "A scripted sequence of 13 states in the game's code. Playback at 4.5×.")
    c4 = ("1  Source game. On the frozen pond the dog slides; the last item, a traffic cone, is retrieved from the ice.", "Playback at 3.5×.")
    c5 = ("1  Source game. With all four items on the snowman, the story ends.", "This scripted run takes 2 min 35 s, using checkpoints between locations. Playback at 2×.")
    clips("source", sec, [(f, 14.0, 3.5, 1.0, 0, c1), (f, 72.5, 4.0, 4.5, 0, c3), (f, 105.5, 3.0, 3.5, 0, c4), (f, 133.5, 2.5, 2.0, 0, c5)], "src")

def s_faces():
    im = Image.open(GAME / "DOGWALK-faces-in-Isaac.jpg").convert("RGB")
    boxes = [(14, 56, 462, 503), (476, 56, 924, 503), (14, 518, 462, 966), (476, 518, 924, 966)]
    heads = [(SRC, "GAME", "child"), (SIM, "ISAAC SIM", "child"), (SRC, "GAME", "dog"), (SIM, "ISAAC SIM", "dog")]
    panels("faces", "2  Conversion", [(im.crop(b), c, h_, s_) for b, (c, h_, s_) in zip(boxes, heads)],
           ("Characters. The dog and child are exported as 60 meshes with their textures and skeleton bindings.",
            "Face parts attached directly to bones were dropped by the first export and then restored. Shading differs between the two renderers."), 3.6, 456, 456)

def s_creek():
    im = Image.open(here.parent / "side-by-side" / "DOGWALK-creek-before-and-after.jpg").convert("RGB")
    boxes = [(0, 55, 960, 592), (964, 55, 1924, 592), (1928, 55, 2888, 592)]
    heads = [(SRC, "GAME", "released build"), (SIM, "ISAAC SIM", "first conversion"), (SIM, "ISAAC SIM", "corrected material")]
    panels("creek", "2  Conversion", [(im.crop(b), c, h_, s_) for b, (c, h_, s_) in zip(boxes, heads)],
           ("Creek water material, from one camera: the game, the first conversion (water rendered black), and the corrected material.",
            "The correction restores transparency and the game's ripple textures. The creek is a trigger volume; buoyancy is not simulated there."), 3.6, 624, 349)

COSIM = json.loads((here / "cosim-times.json").read_text()) if (here / "cosim-times.json").exists() else {}
def s_cosim():
    sec = "8  Game and simulator together"; t = COSIM
    clips("co_gate", sec, [("co-quests.avi", t.get("gate_start", 78.0), 10.0, t.get("gate_speed", 1.8), 0,
           ("8.1  Co-simulation. The game runs its own gate sequence; Isaac Sim simulates the rover. Poses are exchanged at every step.",
            "Rover rule: drive once the forward range reading has been clear for 3 s. Gate closed: %s m. Gate open: no return within 8 m. Playback at %s×." % (t.get("closed_m", "1.07"), t.get("gate_speed", 1.8))))], "hyb")
    build = here.parent / "bridge" / "build"
    if all((build / f).exists() for f in ("DOGWALK-rover-closed.png", "DOGWALK-rover-open.png", "DOGWALK-rover-crossed.png")):
        cams = [(Image.open(build / f), SIM, h_, s_) for f, h_, s_ in (("DOGWALK-rover-closed.png", "GATE CLOSED", "range %s m" % t.get("closed_m", "1.07")),
                ("DOGWALK-rover-open.png", "GATE OPEN", "no return within 8 m"), ("DOGWALK-rover-crossed.png", "AFTER CROSSING", "%s m past the gate" % t.get("crossed_m", "0.83")))]
        panels("co_cam", sec, cams, ("8.1  The same sequence from the rover's camera mount. The image is drawn by the game; the range values are PhysX ray casts in Isaac Sim.",
                                     "Three moments of one run."), 3.6, 624, 351, tag="hyb")
    clips("co_push", sec, [("co-opening.avi", t.get("push_start", 18.0), 4.6, 1.0, 0,
           ("8.2  Contact from the game to the simulator. The dog's collider is mirrored in Isaac Sim as a kinematic body and pushes the rover.",
            "The reverse direction is not implemented: the rover cannot move the characters."))], "hyb")
    clips("co_pond", sec, [("co-pond.avi", t.get("pond_start", 3.0), 6.0, 1.0, 0,
           ("8.3  Rover braking on the pond, simulated in Isaac Sim and drawn in the game beside the player's characters.",
            "Replay of one recorded Isaac Sim run. Braking from 2.20 m/s on the ice surface (μ = 0.10): 2.27 m."))], "hyb")
    clips("co_story", sec, [("co-quests.avi", t.get("story_start", 10.0), 7.0, t.get("story_speed", 19.0), 0,
           ("8.4  The full story with the simulator attached, at %s×. Checkpoints shorten the walks between locations." % t.get("story_speed", 19),
            "All four items reach the snowman and the credits begin. %s command and observation pairs were logged for the rover." % t.get("pairs", "2,901")))], "hyb")

# ---- new simulator sections
def s_shovel():
    tele = json.loads((here / "shovel" / "telemetry.json").read_text()); peak = max(r["slide_m"] for r in tele["rows"]) * 1000
    def draw(d, img, r, tele):
        callout(d, r.get("handle_px"), "shovel handle", "x = %.0f mm" % (r["slide_m"] * 1000), "target 180 mm", dx=110, dy=-200)
    shot("shovel", "3  Articulation", ("3.4  Prismatic joint, telescoping shovel from the game's third quest. The blade is held fixed; position drive from 0 to 180 mm and back.",
                                       "Measured peak travel with the shovel lying in place: %.0f mm of 180 mm." % peak), draw, first=4)

def s_push():
    takes = [("push_light", "TRAFFIC CONE"), ("push_mid", "BURNT LOG"), ("push_heavy", "FALLEN LOG")]
    teles = [json.loads((here / t / "telemetry.json").read_text()) for t, _ in takes]
    n = min(len(t["rows"]) for t in teles); res = [(t["rows"][-1]["mass"], t["rows"][-1]["obstacle_m"], t["rows"][-1]["rover_m"]) for t in teles]
    xs = json.loads((here / "push-crop.json").read_text())["x0"] if (here / "push-crop.json").exists() else 640
    def gen():
        for i in pick(range(6, n)):
            if not (here / takes[0][0] / f"f_{i:04d}.jpg").exists(): continue
            img = Image.new("RGB", (W, H), BG); d = ImageDraw.Draw(img)
            for k, ((take, label), tele) in enumerate(zip(takes, teles)):
                r = tele["rows"][i]; x0 = k * 640
                img.paste(Image.open(here / take / f"f_{i:04d}.jpg").convert("RGB").crop((xs, 0, xs + 640, H)), (x0, 0))
                hx, hy, hw = x0 + 20, TOP + 20, 380
                d.rectangle([hx, hy, hx + hw, hy + 136], fill=INK, outline=(214, 216, 222), width=2)
                d.text((hx + 18, hy + 12), "%s  ·  %s kg" % (label, ("%.1f" % r["mass"]) if r["mass"] < 10 else ("%.0f" % r["mass"])), font=sans(15, 600), fill=GREY)
                vtext(d, hx + 18, hy + 33, "moved %.2f m" % r["obstacle_m"], 32)
                d.text((hx + 18, hy + 76), "rover travel %.2f m" % r["rover_m"], font=mono(17), fill=GREY)
                d.text((hx + 18, hy + 102), "rover 8.9 kg, wheels 8 rad/s", font=mono(17), fill=GREY)
                if k: d.rectangle([x0 - 2, TOP, x0 + 1, H - BOT], fill=BG)
            frame_bars(d, "5  Rigid-body dynamics",
                       "Push test. The same rover with the same wheel command meets three loose objects from the scene, placed in its lane on snow.",
                       "Object displacement: %.2f m (%.1f kg), %.2f m (%.0f kg), %.2f m (%.0f kg). Masses are assumed from size and material." % (res[0][1], res[0][0], res[1][1], res[1][0], res[2][1], res[2][0]))
            yield img
    emit("push", gen())

def s_reeds():
    def draw(d, img, r, tele):
        nv, ng = r["veg_n"], r["game_n"]; vn = ", ".join(r["veg_names"]).replace("_", " "); gn = ", ".join(r["game_names"]).replace("_", " ")
        hx, hy, hw = 28, TOP + 24, 640
        d.rectangle([hx, hy, hx + hw, hy + 150], fill=INK, outline=(214, 216, 222), width=2)
        d.text((hx + 18, hy + 12), "REPORTED BY THE SIMULATOR", font=sans(15, 600), fill=GREY)
        d.text((hx + 18, hy + 38), "surface under rover   %s" % r["surface"], font=mono(22, True), fill=WHITE)
        d.text((hx + 18, hy + 72), "vegetation regions    %d%s" % (nv, ("  (%s)" % vn) if nv else ""), font=mono(22, True), fill=WHITE)
        d.text((hx + 18, hy + 106), "game trigger regions  %d%s" % (ng, ("  (%s)" % gn) if ng else ""), font=mono(22, True), fill=WHITE)
    shot("reeds", "6  Sensors and regions", ("6.2  Regions. The rover drives from snow through the shoreline reeds onto the ice. Reeds and the game's own trigger zones are overlap volumes, not obstacles.",
                                             "Entry and exit are PhysX trigger events on the rover's bodies. The surface is read by a downward ray. Playback at 1.5×."), draw, first=12, speed=1.5)

def s_water():
    tele = json.loads((here / "water" / "telemetry.json").read_text()); rows = tele["rows"]
    wet = any(r["in_water"] for r in rows); rest = rows[-1]["ball"][2]
    def draw(d, img, r, tele):
        callout(d, r.get("ball_px"), "tennis ball, 0.22 kg", "z = %+.2f m" % r["ball"][2], "in water volume: %s" % ("yes" if r["in_water"] else "no"), dx=120, dy=-200)
    l2 = ("The water volume reports the ball's entry. No buoyancy force is applied: the ball comes to rest at z = %+.2f m. Playback at 0.5×." % rest) if wet else          ("The ball comes to rest at z = %+.2f m without entering the water volume. Playback at 0.5×." % rest)
    shot("water", "6  Sensors and regions", ("6.3  Creek. A ball from the game is released 1.1 m above the creek water.", l2), draw, first=2)
    print("POST2 water wet", wet, "rest", rest, flush=True)

def s_wildlife():
    tele = json.loads((here / "wildlife" / "telemetry.json").read_text()); rows = tele["rows"]
    fly = next((r for r in rows if r["state"] == "FLYING"), None); hid = next((r for r in rows if not r["visible"]), None)
    gone = rows[0]["visible_birds"] - min(r["visible_birds"] for r in rows)
    def draw(d, img, r, tele):
        callout(d, r.get("perch_px"), "bird on this spot, controller state", r["state"] if r["state"] != "NONE" else "IDLE", "visible: %s" % ("yes" if r["visible"] else "no"), dx=70, dy=-290)
        callout(d, r.get("rover_px"), "rover to that spot", "d = %.2f m" % r["dist_m"], dx=-340, dy=40)
    shot("wildlife", "7  Game logic in the simulator",
         ("7.1  Wildlife. The birds are driven by the game's own controller code, running headless inside the Isaac Sim process. The rover's position is passed in place of the dog's.",
          "This bird takes off with the rover %.2f m away and is hidden at %.2f m. %d of 41 birds left during the approach. Their colliders are removed while they are away."
          % (fly["dist_m"] if fly else 0, hid["dist_m"] if hid else 0, gone)), draw, first=10, last=270)
    print("POST2 wildlife fly", fly and fly["dist_m"], "hidden", hid and hid["dist_m"], "gone", gone, flush=True)

NATIVE = Path(os.environ.get("DOGWALK_NATIVE_RECORDING", "native-gameplay.mp4"))   # recording made by simulation/run_native_gameplay.py --record
def s_native():
    """Playthrough recorded inside Isaac Sim with the game's scripts driving the characters (build 20ea4dcc753f)."""
    sec = "7  Game logic in the simulator"
    l1 = "7.2  Native playthrough. The whole story played inside Isaac Sim: the game's scripts drive the dog, child, leash and quests; Isaac Sim draws the scene."
    def cap(what, speed): return (l1, "%s Recorded live at about 9 frames per second (18.5 min from title to credits); shown at %d×. 12 of 64 fidelity checks against the original pass so far." % (what, speed))
    parts = [(NATIVE, 26.0, 4.0, 9.0, 0, cap("Opening.", 9)), (NATIVE, 242.0, 4.2, 15.0, 0, cap("Gate sequence.", 15)),
             (NATIVE, 524.0, 4.0, 12.0, 0, cap("Frozen pond.", 12)), (NATIVE, 916.0, 4.0, 8.0, 0, cap("Snowman completed.", 8))]
    def gen():
        for file, ss, dur, speed, y0, c in parts:
            for img in clip_frames(file, ss, dur, speed, y0):
                frame_bars(ImageDraw.Draw(img), sec, c[0], c[1], "sim"); yield img
    emit("native", gen())

def s_labels():
    src = here / "labels"; n = len(list(src.glob("sem_*.png")))
    import ast
    info = json.loads((src / "sem_labels.json").read_text()) if (src / "sem_labels.json").exists() else {}
    idmap = info.get("idToLabels", {}); mid = np.asarray(Image.open(src / f"sem_{min(60, n - 1):04d}.png").convert("RGB"))
    cols, counts = np.unique(mid.reshape(-1, 3), axis=0, return_counts=True); legend = []
    for c, cnt in sorted(zip(cols.tolist(), counts.tolist()), key=lambda x: -x[1]):
        name = None
        for key, val in idmap.items():
            try: rgb = tuple(ast.literal_eval(key))[:3]
            except Exception: continue
            if rgb == tuple(c): name = val.get("class") if isinstance(val, dict) else str(val)
        if name and name not in ("BACKGROUND", "UNLABELLED") and cnt > 4000:
            parts = [x for x in name.split(",") if x != "terrain"] or ["terrain"]
            pretty = " / ".join(x.replace("_", " ") for x in parts)
            if pretty not in [l[1] for l in legend]: legend.append((tuple(c), pretty))
        if len(legend) >= 9: break
    def gen():
        for i in pick(range(4, min(n, 118))):
            rgb = Image.open(src / f"f_{i:04d}.jpg").convert("RGB"); sem = Image.open(src / f"sem_{i:04d}.png").convert("RGB")
            u = min(1.0, max(0.0, (i - 20) / 55.0)); x = int(W * u)
            img = rgb.copy()
            if x > 0: img.paste(sem.crop((0, 0, x, H)), (0, 0))
            d = ImageDraw.Draw(img)
            if 0 < x < W: d.rectangle([x - 2, TOP, x + 2, H - BOT], fill=WHITE)
            if u > 0.25 and legend:
                hx, hy = 28, TOP + 24; hh = 44 + 34 * len(legend)
                d.rectangle([hx, hy, hx + 300, hy + hh], fill=INK, outline=(214, 216, 222), width=2)
                d.text((hx + 18, hy + 12), "LARGEST CLASSES IN VIEW", font=sans(15, 600), fill=GREY)
                for k, (c, name) in enumerate(legend):
                    d.rectangle([hx + 18, hy + 42 + 34 * k, hx + 42, hy + 66 + 34 * k], fill=c, outline=WHITE, width=1)
                    d.text((hx + 56, hy + 40 + 34 * k), name, font=sans(22, 500), fill=WHITE)
            frame_bars(d, "2  Conversion", "Semantic labels. Every converted object carries a class label; the wipe shows the simulator's segmentation output for the same camera.",
                       "122 classes are assigned during conversion from the game's asset families and material names.")
            yield img
    emit("labels", gen())
    print("POST2 labels legend", [l[1] for l in legend], flush=True)

ORDER = ["title", "ab", "establish", "source", "table", "pond", "faces", "creek", "labels", "fence", "gate", "latch", "plank", "shovel", "friction", "drops", "push", "sensors", "reeds", "wildlife", "native", "co_gate", "co_cam", "co_push", "co_pond", "co_story", "status", "credit"]
STEPS = {"pond": s_pond, "source": s_source, "faces": s_faces, "creek": s_creek, "cosim": s_cosim, "shovel": s_shovel, "push": s_push, "reeds": s_reeds,
         "water": s_water, "wildlife": s_wildlife, "native": s_native, "labels": s_labels, "title": s_title, "ab": s_ab, "table": s_table, "establish": s_establish, "fence": s_fence, "gate": s_gate, "latch": s_latch, "plank": s_plank,
         "friction": s_friction, "drops": s_drops, "sensors": s_sensors, "status": s_status, "credit": s_credit}
for name in ([a for a in ARGS if a != "final"] if ARGS else [k for k in STEPS if GAME.exists() or k not in ("source", "faces", "creek", "cosim")]):
    try:
        STEPS[name]()
    except Exception as e:
        import traceback; traceback.print_exc(); print("POST2 FAILED", name, repr(e)[:200], flush=True)
if STILLS:
    files = sorted(OUT.glob("still_*.jpg")); cols = 2; w, h = 960, 540
    sheet = Image.new("RGB", (cols * w, ((len(files) + 1) // 2) * h))
    for i, p in enumerate(files): sheet.paste(Image.open(p).resize((w, h), Image.LANCZOS), ((i % cols) * w, (i // cols) * h))
    sheet.save(OUT / "stills-sheet.jpg", quality=86); print("POST2 stills", len(files), flush=True)
elif not ARGS or "final" in ARGS:
    have = [n for n in ORDER if (OUT / f"{n}.mp4").exists()]
    lst = OUT / "list.txt"; lst.write_text("".join(f"file '{(OUT / (n + '.mp4')).as_posix()}'\n" for n in have))
    final = OUT / "dogwalk-opener-v7-silent.mp4"          # score.py adds the soundtrack
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                    "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-r", str(FPS), "-an", "-movflags", "+faststart", str(final)], check=True)
    subprocess.run([FFMPEG, "-v", "error", "-y", "-i", str(final), "-vf", "scale=960:540", "-c:v", "libx264", "-preset", "fast", "-crf", "30", "-an", str(OUT / "review.mp4")], check=True)
    print("POST2 final", final, "segments", have, "missing", [n for n in ORDER if n not in have], flush=True)
