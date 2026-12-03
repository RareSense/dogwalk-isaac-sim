"""Record the game and Isaac Sim running together, on the RTX. usage: python cosim_rec.py <job> [...]"""
import os, subprocess, sys, time
from pathlib import Path
here = Path(__file__).resolve().parent; root = here.parent; bridge = root / "bridge"
out = here / "game"; out.mkdir(exist_ok=True)
exe = root / "reference-only" / "official_reference.exe"
pck = Path(os.environ.get("DOGWALK_NATIVE", ".")) / "DOGWALK.pck"      # the released game pack
py = Path(os.environ["ISAAC_PYTHON"])                                  # Isaac Sim's Python executable
data = out / "appdata"; data.mkdir(exist_ok=True)

# patched copy of the live bridge: 1080p, explicit pack, private save folder for the game
src = (bridge / "live_view.py").read_text()
edits = [('HERE = Path(__file__).resolve().parent', f'HERE = Path(r"{bridge}")'),
         ('"--resolution", "1280x720"', '"--resolution", "1920x1080"'),
         ('scene = [release, *flags,', f'scene = [release, "--main-pack", r"{pck}", *flags,'),
         ('viewer = subprocess.Popen(scene, stdout=game_log, stderr=subprocess.STDOUT)',
          f'viewer = subprocess.Popen(scene, stdout=game_log, stderr=subprocess.STDOUT, env=dict(os.environ, APPDATA=r"{data}", LOCALAPPDATA=r"{data}"))')]
for a, b in edits:
    assert a in src, a
    src = src.replace(a, b)
(here / "live_hd.py").write_text(src)

env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1", DOGWALK_BIN=str(exe), DOGWALK_ISAAC_PYTHON=str(py))
env["TEMP"] = env["TMP"] = str(root / "isaac-run")
game_env = dict(os.environ, APPDATA=str(data), LOCALAPPDATA=str(data))
JOBS = {
    "co-opening": ([str(py), "-u", str(here / "live_hd.py"), "--film-opening", str(out / "co-opening.avi")], env, 600),
    "co-quests": ([str(py), "-u", str(here / "live_hd.py"), "--film-quests", str(out / "co-quests.avi")], env, 1200),
    "co-pond": ([str(exe), "--main-pack", str(pck), "--windowed", "--resolution", "1920x1080", "--write-movie", str(out / "co-pond.avi"), "--fixed-fps", "30", "--quit-after", "330",
                 "--log-file", str(out / "co-pond.log"), "--script", str(bridge / "release_boot.gd"), "res://game.tscn", "--",
                 "--observer", str(bridge / "pond_replay.gd"), "--trace", str(root / "isaac-rover.json")], game_env, 300),
}
for name in sys.argv[1:]:
    cmd, e, limit = JOBS[name]; t0 = time.time()
    with open(out / f"{name}-console.log", "w") as log:
        try: code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=e, timeout=limit, cwd=str(bridge)).returncode
        except subprocess.TimeoutExpired: code = "timeout"
    avi = out / f"{name}.avi"
    print("COSIM", name, "exit", code, "sec", round(time.time() - t0), "avi_MB", round(avi.stat().st_size / 1e6) if avi.exists() else None, flush=True)
