# Reproducing the DOGWALK experiments

## Run the published gate experiment

Download `DOGWALK-Log02-Gate.zip` and extract it with its directory structure intact. The ZIP includes the converted scene, Jackal, two entry-point USD files, the test scripts and asset licences. The GitHub source archive contains the experiment code. The public gate package can run without a DOGWALK installation or separate game-asset download. [Release assets](https://github.com/RareSense/dogwalk-isaac-sim/releases/tag/log02-gate)

In Isaac Sim 6.2, open `Gate-blocked.usda` and press **Play**. Choose `/World/GateCamera` for the gate view. Repeat with `Gate-clear.usda`. Jackal stays parked in both previews. Reopen a file to restore its starting state. The SHA-256 digest of the published ZIP is `b3218489ed11e15afdc13dda94f7630323af5d536f2bdee94a61f3acdf6f714b`. The adjacent `.sha256` download provides the same digest.

### Automated gate trials

Run the following from the extracted `DOGWALK-Log02-Gate` folder. In Windows PowerShell, set `ISAAC_PYTHON` to the Python executable of an installed Isaac Sim 6.2 environment. For the reduced MuJoCo model, use a separate Python 3.12 environment. [NVIDIA Isaac Sim](https://developer.nvidia.com/isaac/sim)

```powershell
& $env:ISAAC_PYTHON dogwalk/simulation/check_gate_physics.py scene gate-isaac.json

py -3.12 -m venv .venv-gate
.\.venv-gate\Scripts\python.exe -m pip install mujoco==3.12.0
.\.venv-gate\Scripts\python.exe dogwalk/gate_trial_mujoco.py gate-mujoco.json
```

Each test writes a JSON report with `all_passed`, case results and traces, and returns a nonzero exit code if a case fails. The locked case drives Jackal against the latch. The clear case waits for the gate and drives through. The blocked case parks Jackal in the swing. Compare final opening angles and rule states across engines. The Isaac and MuJoCo robot geometries differ. [Isaac test](../dogwalk/simulation/check_gate_physics.py) · [MuJoCo test](../dogwalk/gate_trial_mujoco.py) · [Recorded results](experiments.md#gate-obstruction-and-character-response)

The source for the filmed measurements is commit `66611274f917ce581c6b010d0ee16b843e8771ed`. The two preview layers apply that experiment’s placements and hinge settings to the packaged December scene. Verification used a fresh public download on one Windows RTX 4070 laptop. [Tagged source](https://github.com/RareSense/dogwalk-isaac-sim/tree/log02-gate)

## Rebuild from the game source

The following is the development workflow. The static export and analysis tools use Python 3.12. Running the recorded story requires additional captures, the released game pack and an embedded Godot runtime. There is no verified clean-checkout build of the full player. The package guides below specify which steps require an assembled player or scene.

### 1. Export the static map and robot

Start from the root of this repository. These commands use a POSIX shell.

```sh
cd dogwalk
git clone https://github.com/nikitalita/DOGWALK upstream
git -C upstream worktree add --detach ../.source 34c527e59939fd40d315144aabe5127a571d8e71
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python export_world.py
python rover_world.py
python pond_trial.py
```

The source checkout supplies mesh data, textures and placement metadata. `export_world.py` writes `build/DOGWALK.usdc` in metres with Z up. `rover_world.py` adds the Clearpath Jackal to `build/DOGWALK-rover.usda` and downloads the library model and licence. Use `python rover_world.py --robot rover` for the Log 01 experimental rover. `pond_trial.py` generates the pond test data. The requirements file pins MuJoCo **3.3.7** for this earlier experiment. The Log 02 gate trial used **3.12.0**. [Scene dependencies](../dogwalk/requirements.txt) · [Game publisher](https://blenderstudio.itch.io/dogwalk)

### 2. Capture story geometry and build the interactive scene

Use DOGWALK v1.0.4. The SHA-256 of its `DOGWALK.pck` is `080dc628cf641d7ec12fdd6fc9e20a1a11add647a0a0afdcf3b442365fb79af9`. Set `DOGWALK_BIN` to the released executable. Continue from `dogwalk/` using the active scene-tools environment.

```sh
"$DOGWALK_BIN" --headless --script "$PWD/release_boot.gd" res://game.tscn -- \
  --game-objects "$PWD/world_objects.gd" --export-object-geometry "$PWD/build/DOGWALK-interactions.json"
python isaac_objects.py
python pack_laptop.py
```

The last command creates `build/DOGWALK-RTX.tar.gz`, including the Log 01 pond test and its dependencies. Extract that archive on the Isaac machine and run `isaac_pond.py .` with Isaac Sim’s Python from the extraction folder. It tests the route against obstacles, compares sliding on snow and ice, and drives the rover across the shore.

The complete native scene requires additional release captures. The table lists the inputs used by `simulation/build_scene.py`.

| Input under `build/` | Producer or contents |
| --- | --- |
| `DOGWALK-characters.json` and `characters/` | Character geometry and textures from `character_visuals.gd` using `--export-characters` |
| `native-motion.jsonl` | Opening poses from `simulation/sample_motion.gd` with the character and object observers attached |
| `world-physics/release-nodes.jsonl`, `release-poses.jsonl` and `release-extra-meshes.json` | Original scene census, wildlife poses and geometry from `simulation/inspect_game.gd` |
| `world-physics/release-regions.jsonl` | Original collision and detection shapes from `simulation/capture_regions.gd` |
| Recovered geometry and its source paths | `simulation/recover_meshes.gd` reads a prepared `recover-paths.json` and writes `release-recovered.json` |

With the capture set present, run `python simulation/build_scene.py` from `dogwalk/`. It writes `build/native-scene/DOGWALK-Simulation.usda` and `build/DOGWALK-Simulation.zip`. The inventory is in the generated `physics/` directory. The public gate ZIP contains the layers and textures needed to open its scenes. Capturing the complete story and regenerating all development inputs is a separate workflow. [Native scene guide](../dogwalk/simulation/README.txt) · [Capture observer](../dogwalk/release_boot.gd)

### 3. Run the game-coupled systems

| System | Inputs and commands |
| --- | --- |
| Native story player (Isaac renders) | Assemble the native scene, extracted game pack, player resources and Windows runtime with `simulation/package_native_gameplay.py`. Use the packaged `Open DOGWALK Native Gameplay.cmd`. For the gate encounter add `--check story-route --robot --physical-gate --robot-start gate-swing --robot-route gate-blocking`. [Player controls and recording](../dogwalk/simulation/native-gameplay-readme.txt) |
| Standalone Kit extension (Godot renders the gameplay panel) | `standalone/package.py` uses the static scene, character export, portable texture archive, original pack and runtime. In its extracted package use `Play DOGWALK in Isaac.cmd`. The extension exposes wheel commands, observations and a colour camera to Python. [Extension guide](../dogwalk/standalone/README.txt) |
| Live wildlife | With the game pack, runtime and native scene installed, run `run_wildlife.py` with the package root and `--view --visitor rover`. [Wildlife guide](../dogwalk/simulation/live_wildlife/README.txt) |
| Game-rendered bridge | From `dogwalk/`, run `python live_view.py`. Set `DOGWALK_BIN` and `DOGWALK_ISAAC_PYTHON` to the game and Isaac Python executables. An external solver launcher that exchanges commands and observations over standard input and output can be set with `DOGWALK_SOLVER`. [Bridge source](../dogwalk/live_view.py) |

For the Windows runtime, `standalone/engine/build_runtime.py` patches a dedicated checkout of Godot `4.4-stable` and builds a DLL using SCons and LLVM-MinGW. It takes the Godot source and toolchain directories as positional arguments. The player packaging scripts expect the release pack at `.tools/DogWalk-1.0.4.app/Contents/Resources/DOGWALK.pck` under `dogwalk/`. The native player also reads generated resources from `build/native-gameplay-resources/`. Set `ISAAC_PYTHON` for the packaged Windows launchers. [Runtime builder](../dogwalk/standalone/engine/build_runtime.py) · [Native packager](../dogwalk/simulation/package_native_gameplay.py)

For the native player, generate the creek overlay before packaging with `python simulation/creek_material.py build/native-scene/DOGWALK-Simulation.usda .source`. The packager uses it to generate `pond-preview/DOGWALK-World.usda`, which the player requires at startup. For the default sky, set `DOGWALK_SOURCE` to the `dogwalk` directory of the source checkout on the RTX. From the **extracted player folder**, generate the calibration files with Isaac’s Python in PowerShell. [Creek overlay](../dogwalk/simulation/creek_material.py) · [Sky calibration](../dogwalk/simulation/check_release_sky.py)

```powershell
& $env:ISAAC_PYTHON "$env:DOGWALK_SOURCE/simulation/check_release_sky.py" sky-check data/release-sky.json
Copy-Item sky-check/release-sky-check.json, sky-check/release-sky.hdr -Destination data
```

### 4. Inspect recordings and assess fidelity

- `python live_view.py --check-quests` exercises the gate, item collections and ending using travel checkpoints. `python live_view.py --record-episode build/my-drive.jsonl.gz` records pairs of wheel commands and observations, including game frame, actor poses, rover pose, contacts and forward ranges. The bridge advances the simulator 0.05 s per command in 12 physics steps.
- The native player’s `--record` and `--compare-seconds` options produce timed captures of the game and the Isaac view. The Log 01 physical test shots are defined in `dogwalk/video/film.py`. It looks for the scene at `../DOGWALK-Simulation/DOGWALK-Simulation.usda` relative to the script directory. Individual shots write frames and telemetry. [Filming script](../dogwalk/video/film.py)
- The fidelity workbook scores each candidate against the released game. Build IDs in that workbook identify packaged players. The recorded routes and build-specific measurements are indexed in the workbook, and some entries point to development captures outside the public repository. [Acceptance guide](../dogwalk/simulation/acceptance/README.md) · [Reference measurements](../dogwalk/simulation/measure/README.md)
