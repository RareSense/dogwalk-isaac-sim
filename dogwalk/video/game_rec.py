"""Record the released game on the RTX with scripted play. usage: python game_rec.py <job> [...]"""
import os, subprocess, sys, time
from pathlib import Path
here = Path(__file__).resolve().parent; root = here.parent
out = here / "game"; out.mkdir(exist_ok=True)
exe = root / "reference-only" / "official_reference.exe"
pck = Path(os.environ.get("DOGWALK_NATIVE", ".")) / "DOGWALK.pck"      # the released game pack
bridge = root / "bridge"
env = dict(os.environ); data = out / "appdata"; data.mkdir(exist_ok=True)
env["APPDATA"] = str(data); env["LOCALAPPDATA"] = str(data)
def base(name, size="1920x1080"):
    return [str(exe), "--main-pack", str(pck), "--windowed", "--resolution", size, "--write-movie", str(out / f"{name}.avi"), "--fixed-fps", "30",
            "--log-file", str(out / f"{name}.log"), "--script", str(bridge / "release_boot.gd"), "res://game.tscn", "--"]
JOBS = {
    "src-opening": lambda: base("src-opening") + ["--check-gameplay", str(bridge / "gameplay_check.gd"), "--gameplay-report", str(out / "src-opening.json"), "--opening-movie"],
    "src-quests": lambda: base("src-quests") + ["--check-gameplay", str(bridge / "gameplay_check.gd"), "--gameplay-report", str(out / "src-quests-opening.json"), "--opening-movie",
                                                 "--check-quests", str(bridge / "quest_check.gd"), "--quest-report", str(out / "src-quests.json")],
}
for name in sys.argv[1:]:
    t0 = time.time(); cmd = JOBS[name]()
    with open(out / f"{name}-console.log", "w") as log:
        try:
            code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, timeout=900).returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    avi = out / f"{name}.avi"
    print("GAMEREC", name, "exit", code, "sec", round(time.time() - t0), "avi_MB", round(avi.stat().st_size / 1e6) if avi.exists() else None, flush=True)
