# Reference measurements for DOGWALK v1.0.4

The motion and image reference scripts run the released `DOGWALK.pck` in the official Godot 4.4 runner. A fresh profile and scripted player inputs define each route. An observer records state from the game. Separate scripts in this directory analyse captures and run comparisons in Isaac Sim. [Acceptance limits](../acceptance/limits.json)

| Measurement | Method and output |
| --- | --- |
| Leash pull | `leash_reference.gd` logs per-tick leash length, pull variables and actor motion. `leash_reference.py` identifies pull onset, tautness, steady speeds and release in `leash-summary.json`. |
| Rendering variation | At the same game tick, `render_variation.gd` captures the default settings, low shadows, depth of field off, anti-aliasing off, and default again. `render_variation.py` writes per-view option effects and the repeated-default difference to `variation.json`. |
| Pixel metrics | `image_metrics.py` reports mean absolute RGB error, the 95th percentile of per-pixel error and the fraction above its visibility threshold, on an 8-bit colour scale. |
| Additional observations | `collision_reference.gd` records game collision settings. `dof_reference.gd` and `godot_cloud_reference.gd` inspect rendering. `turn_trial.py` measures wheel spin and chassis yaw in Isaac. |

## Run a reference measurement

From the `dogwalk` source directory, set `DOGWALK_RUNNER` to the Windows Godot 4.4 executable and `DOGWALK_PACK` to the released game pack. Its SHA-256 is `080dc628cf641d7ec12fdd6fc9e20a1a11add647a0a0afdcf3b442365fb79af9`. Run these commands in PowerShell with a new output directory for each measurement.

```powershell
python simulation/measure/leash_reference.py run --runner "$env:DOGWALK_RUNNER" --pack "$env:DOGWALK_PACK" --scripts . --axes=-1,-0.25 --out leash-run
python simulation/measure/render_variation.py run --runner "$env:DOGWALK_RUNNER" --pack "$env:DOGWALK_PACK" --scripts . --out picture-run
```

`--scripts .` identifies the directory containing `release_boot.gd` and `simulation/`. Keep the equals sign for negative axes so the argument parser reads both coordinates as a value. Use the saved traces to recompute the summaries.

```sh
python simulation/measure/leash_reference.py summarise leash-run/leash.jsonl
python simulation/measure/render_variation.py compare picture-run
```

The analysis tests run from the same directory with `python -m unittest discover -s simulation/measure`. Use the scene-tools environment with NumPy, Pillow and the USD Python bindings. [Scene tool requirements](../../requirements.txt)

## Recorded reference results

The shipped scene sets the maximum leash length to **6.0 m**. Pinda’s dragging distance is 5.5 m. Pull begins when the previous tick’s leash length exceeds a surface-dependent fraction of that distance. The fractions are 0.7 on road, 0.8 on ground or ice and 0.9 on snow. The pull factor is `max((L / 5.5 − threshold) / (1 − threshold), 0)`. The game marks the leash taut at 5.25 m.

Two headless reference runs with dummy audio registered pull onset on ground at 4.419 m and 4.416 m and tautness at 5.264 m in both runs. Independent windowed runs with live audio drifted in time. Image comparisons therefore use paired views at the same tick in one run. The reference camera renders at 1280 × 720 independently of the remote desktop resolution. Limits and retained holdout measurements are recorded by check ID. [Motion and image thresholds](../acceptance/limits.json)
