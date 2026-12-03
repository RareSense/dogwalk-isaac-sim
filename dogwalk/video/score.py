"""Build the soundtrack from the game's own music and attach it to the final cut.
usage: python score.py            (run after post2.py; reads post2/dogwalk-opener-v7-silent.mp4)

Music: DOGWALK original soundtrack, composed by Max de Kroon. (CC) Blender Foundation | studio.blender.org/dogwalk, CC BY 4.0.
The arrangement follows the game's own music system (source/audio/music): an intro clip, a set of synchronised
gameplay layers at 114 bpm that are switched on and off by state, and an outro clip, crossfaded on the beat grid.
Set DOGWALK_MUSIC to the game's assets/music folder to use a local copy; otherwise the tracks are fetched from the
published source at the pinned revision and checked against their SHA-256."""
import hashlib, json, os, re, shutil, subprocess, urllib.request
from pathlib import Path
import numpy as np

here = Path(__file__).resolve().parent
OUT = here / "post2"; MUSIC = here / "music"; MUSIC.mkdir(exist_ok=True)
FFMPEG = shutil.which("ffmpeg") or r"C:\ffmpeg-8.1.1-full_build\bin\ffmpeg.exe"
FFPROBE = str(Path(FFMPEG).with_name("ffprobe" + Path(FFMPEG).suffix)) if Path(FFMPEG).parent != Path(".") else "ffprobe"
REV = "34c527e59939fd40d315144aabe5127a571d8e71"
BASE = f"https://raw.githubusercontent.com/nikitalita/DOGWALK/{REV}/assets/music/"
TRACKS = {
    "INTRO": "cb798c5ddcd26c85249353d427b9034f8411cdd0731e95bae67c670c9e8f6278",
    "OUTRO": "1718b929fcb688cd9b806b6e6b0d8139b37dd1a48dd49bdb78901570a02ababf",
    "IDLE_WALK_RUN_SPRINT": "958666bc39d948f1de490ab9e5934fb3bf105ef52efd0066686fe6c7264d7ed4",
    "IDLE_WALK_RUN": "71262af4286adfac6f693bf4cfbb6201bea8fba00c7600255cbe052d6211f8b5",
    "WALK": "d3be29797d38307071a50511c5dcfefc19639f095aa18d45fef581f9b1114cc2",
    "WALK_RUN_SPRINT": "ae45ba6cc9acf7a61aa33486c727d2347316f9ee61b5b79f277932c701a3f0fd",
    "RUN_SPRINT": "24d03f58ce6f21194aa6cd166f18cc51d343ea4304918ab43c7184b5a4f7190c",
    "FOREST": "6eb494f71c8a9d731af60d61b4293babaac5da2f4117e74f45a92c9eb458a5bb",
    "FENCE": "c1664d2b76e04705e512e473627b9718d621483c6df6f9c7accb3ee44114785e",
}
ORDER = ["title", "ab", "establish", "source", "table", "pond", "faces", "creek", "labels", "fence", "gate", "latch", "plank", "shovel", "friction", "drops",
         "push", "sensors", "reeds", "wildlife", "native", "co_gate", "co_cam", "co_push", "co_pond", "co_story", "status", "credit"]
SR = 44100; BEAT = 60.0 / 114.0
TARGET_LUFS = -16.0; PEAK = 0.84                      # integrated loudness target; limiter ceiling (about -1.5 dBFS)
INTRO_GAIN = 10 ** (4.0 / 20.0)                       # the menu clip sits about 7 dB below the gameplay layers; raised 4 dB for the opening

def run(*a, **k): return subprocess.run([str(x) for x in a], check=True, **k)
def seconds(p): return float(run(FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p, capture_output=True).stdout.decode().strip())

def track(name):
    p = MUSIC / f"{name}.ogg"
    local = os.environ.get("DOGWALK_MUSIC")
    if not p.exists() and local: shutil.copy(Path(local) / p.name, p)
    if not p.exists():
        req = urllib.request.Request(BASE + p.name, headers={"User-Agent": "python-urllib"})
        with urllib.request.urlopen(req, timeout=120) as r: p.write_bytes(r.read())
    got = hashlib.sha256(p.read_bytes()).hexdigest()
    if got != TRACKS[name]: p.unlink(); raise SystemExit(f"SCORE checksum mismatch for {name}: {got}")
    raw = run(FFMPEG, "-v", "error", "-i", p, "-f", "f32le", "-ac", "2", "-ar", SR, "-", capture_output=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2)

def loudness(p):
    err = subprocess.run([FFMPEG, "-nostats", "-i", str(p), "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True).stderr.decode("utf-8", "replace")
    tail = err[err.rfind("Summary:"):]
    return float(re.search(r"I:\s+(-?[\d.]+) LUFS", tail).group(1)), float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", tail).group(1))

picture = OUT / "dogwalk-opener-v7-silent.mp4"
dur = seconds(picture); n = int(round(dur * SR)); t = np.arange(n, dtype=np.float64) / SR
S, at = {}, 0.0                                        # section start times, read from the edited segments
for name in ORDER:
    S[name] = at; at += seconds(OUT / f"{name}.mp4")
print("SCORE picture", round(dur, 2), "segments", round(at, 2), flush=True)

def place(x, start, loop=False):
    out = np.zeros((n, 2), np.float32); s = int(round(start * SR))
    if loop: x = np.tile(x, (-(-(n - s) // len(x)), 1))
    m = min(len(x), n - s); out[s:s + m] = x[:m]; return out
def smooth(u): u = np.clip(u, 0.0, 1.0); return u * u * (3.0 - 2.0 * u)
def layer(spans, fin=2.0, fout=4.0):                   # a layer is switched on at a and off at b, as the game's state machine does
    e = np.zeros(n)
    for a, b in spans: e = np.maximum(e, smooth((t - a) / fin) * smooth((b + fout - t) / fout))
    return e
def rise(start, length): return np.sin(0.5 * np.pi * np.clip((t - start) / length, 0.0, 1.0))      # equal-power crossfade halves
def fall(start, length): return np.cos(0.5 * np.pi * np.clip((t - start) / length, 0.0, 1.0))

G0, G1, XF = 72 * BEAT, 280 * BEAT, 8 * BEAT           # gameplay enters at beat 72 and hands over to the outro at beat 280, 8-beat crossfades
END = G1 + XF
always = [(0.0, dur)]
plan = {                                               # which gameplay layers sound in which part of the report
    "IDLE_WALK_RUN_SPRINT": always,
    "IDLE_WALK_RUN": always,
    "WALK": [(S["labels"], S["friction"]), (S["reeds"], END)],
    "WALK_RUN_SPRINT": [(S["labels"], END)],
    "RUN_SPRINT": [(S["friction"], S["reeds"])],          # measurements: friction, free fall, push test, sensors
    "FENCE": [(S["fence"], S["friction"]), (S["co_gate"], S["co_cam"])],   # the game's fence-zone layer, over the gate and fence shots
    "FOREST": [(S["reeds"], S["native"])],                # the game's forest-zone layer, over the reeds and the birds
}
game = np.zeros((n, 2), np.float64)
for name, spans in plan.items():
    game += place(track(name), G0, loop=True) * (np.ones(n) if spans is always else layer(spans))[:, None]
mix = place(track("INTRO"), 0.0) * (INTRO_GAIN * smooth(t / 0.25) * fall(G0, XF))[:, None]
mix = mix + game * (rise(G0, XF) * fall(G1, XF))[:, None]
mix = mix + place(track("OUTRO"), G1) * rise(G1, XF)[:, None]
mix = mix * smooth((dur - t) / 3.0)[:, None]             # three-second fade at the end

raw, wav = OUT / "score-raw.wav", OUT / "score.wav"
run(FFMPEG, "-v", "error", "-y", "-f", "f32le", "-ar", SR, "-ac", "2", "-i", "-", "-c:a", "pcm_f32le", raw, input=mix.astype(np.float32).tobytes())
i0, p0 = loudness(raw); gain = TARGET_LUFS - i0
run(FFMPEG, "-v", "error", "-y", "-i", raw, "-af", f"volume={gain:.2f}dB,alimiter=limit={PEAK}:level=false:attack=5:release=80", "-c:a", "pcm_s16le", wav)
i1, p1 = loudness(wav)
mono = np.abs(mix).mean(axis=1) * 10 ** (gain / 20.0)
levels = [round(float(20 * np.log10(max(1e-6, np.sqrt(np.mean(mono[k * SR * 5:(k + 1) * SR * 5] ** 2))))), 1) for k in range(int(dur // 5) + 1) if len(mono[k * SR * 5:(k + 1) * SR * 5])]
print("SCORE loudness before", i0, p0, "gain", round(gain, 2), "after", i1, p1, flush=True)
print("SCORE rms dB per 5 s", levels, flush=True)

tags = ["-pix_fmt", "yuv420p", "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
master = OUT / "dogwalk-opener-v7.mp4"
run(FFMPEG, "-v", "error", "-y", "-i", picture, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
    "-t", f"{dur:.3f}", "-movflags", "+faststart", master)
print("SCORE master", master.name, master.stat().st_size, flush=True)

def two_pass(name, video_kbps, audio_kbps, limit, height=None):
    """Size-limited copy: two-pass H.264 at a fixed bitrate, optionally scaled down."""
    dst, log = OUT / name, OUT / ("pass-" + Path(name).stem)
    vf = ["-vf", f"scale=-2:{height}:flags=lanczos"] if height else []
    common = ["-c:v", "libx264", "-preset", "slow", "-b:v", f"{video_kbps}k", "-passlogfile", log, *vf, *tags]
    run(FFMPEG, "-v", "error", "-y", "-i", picture, *common, "-pass", "1", "-an", "-f", "null", os.devnull)
    run(FFMPEG, "-v", "error", "-y", "-i", picture, "-i", wav, "-map", "0:v", "-map", "1:a", *common, "-pass", "2",
        "-c:a", "aac", "-b:a", f"{audio_kbps}k", "-ar", "48000", "-t", f"{dur:.3f}", "-movflags", "+faststart", dst)
    size = dst.stat().st_size
    print("SCORE small", name, size, "OK" if size < limit else "TOO LARGE", flush=True)
two_pass("dogwalk-opener-v7-20mb.mp4", 795, 112, 20_000_000)                 # upload limit used for the post
two_pass("dogwalk-opener-v7-10mb-720p.mp4", 362, 80, 10_000_000, height=720)  # small enough to embed in a README
print("SCORE done", json.dumps({"duration": round(dur, 2), "lufs": i1, "peak_dbfs": p1, "sections": {k: round(v, 2) for k, v in S.items()}}), flush=True)
