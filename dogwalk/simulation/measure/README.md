# Reference measurements of the released game

Scripts here measure the **original DOGWALK release** (v1.0.4, `DOGWALK.pck` sha256 `080dc628…`) so the
native simulator scene has numbers to match. Each measurement runs the untouched release with the
official Godot 4.4 runner, a fresh profile, and the input-only walking test
(`simulation/walking_test.gd`). A measurement script is attached with `release_boot.gd --measure <script>`.
It reads the game's own state and acts only through ordinary player input.

| Measurement | Files | What it produces |
| --- | --- | --- |
| Leash pull | `leash_reference.gd`, `leash_reference.py` | Per-tick leash length, the release's pull variables and both characters' motion. Summary: when the pull starts, when the leash is taut, steady pulling speeds, and how the pull ends. |
| Picture variation | `render_variation.gd`, `render_variation.py` | The same moments captured at the release's DEFAULT and LOW shadow settings (and DEFAULT again as a noise floor). This is the allowance for "looks like DOGWALK". |
| Shared | `image_metrics.py` | Colour error on the 0–255 scale: mean, 95th percentile, share of clearly different pixels. |

Unit tests: `python -m unittest discover simulation/measure` (they need numpy and Pillow).

## Running on a Windows machine with the game

Each measurement writes only into a new folder of its own (`--out`). It reads the pinned pack and walking
test from a build folder and never changes it. Example:

```
python leash_reference.py run --runner <official_reference.exe> --pack <build>\DOGWALK.pck ^
    --scripts <folder with release_boot.gd and simulation\> --axes=-1,-0.25 --out <new folder>
```

Use the `--axes=...` form: a value starting with a minus sign is otherwise read as an option.

## What the measurements established (2026-12-04)

- **Leash.**
  - The shipped scene sets the leash to **6.0 m**; the player script's default of 6.5 m is overridden.
  - Pinda's dragging distance is 5.5 m. She is pulled once the leash passes threshold × 5.5 m: road 0.7, ground and ice 0.8, snow 0.9.
  - The pull factor is `max((L/5.5 − threshold)/(1 − threshold), 0)`, uncapped above 1. It uses the **previous tick's** length L.
  - The leash counts as taut from 5.25 m.
  - Reference runs: the pull starts at 4.42 m on ground, and the leash is taut at 5.26 m. Two runs agree within 3 mm.
- **Repeatability.**
  - Headless runs with the dummy audio driver repeat almost exactly (within 3 mm).
  - Windowed runs with live audio drift apart within minutes.
  - So picture comparisons are always paired inside one run. Never compare across two runs.
- **Display.** A remote session reports a virtual 1024×768 screen, and the game sizes its window to the screen. Picture captures therefore use a fixed 1280×720 offscreen view through the game's own camera.

Evidence lives in `build/native-gameplay-check/leash-reference/` and `build/native-gameplay-check/render-variation/`.
The limits derived from these numbers are in `simulation/acceptance/limits.json`.
