# DOGWALK in Isaac Sim

**A released game's world as a robot-simulation scene, co-simulated with the running game.** Blender Studio's open game DOGWALK and NVIDIA Isaac Sim · Log 02 · 10 December 2026

DOGWALK is a small, complete, open game made by Blender Studio with the Godot engine. This repository holds the code that rebuilds its world as an OpenUSD physics scene for NVIDIA Isaac Sim and runs that scene together with the released game: the game supplies the story, the characters' motion and the controls, and Isaac Sim simulates and renders the world and a robot in it. Each result below was measured in the simulator and appears with its measurement in the log videos.

| Log | Date | What it shows | Video |
| --- | --- | --- | --- |
| 01 | 4 December 2026 | The game's world rebuilt as a physics scene, and the game and the simulator running together | [YouTube](https://www.youtube.com/watch?v=8sbeOPTa7UY) (2 min 50 s), [media/dogwalk-log01.mp4](media/dogwalk-log01.mp4) |
| 02 | 10 December 2026 | A Clearpath Jackal in the game's world: sensing, contact, traction, water, and how the game's characters and story react to it | [YouTube](https://www.youtube.com/watch?v=igtO6iUwnVw), [media/dogwalk-log02.mp4](media/dogwalk-log02.mp4) (3 min) |

The work is at an early stage. All masses and friction coefficients are estimates, the robot changes the story in one place so far (the gate), and no robot policy has been trained in the scene. The project is developed in the open.

[![The released game and its rebuilt world, side by side](docs/figures/01-source-vs-simulation.jpg)](https://www.youtube.com/watch?v=8sbeOPTa7UY)

*Video 1, log 01 (2 min 50 s). Left: the released game. Right: its world rebuilt in Isaac Sim, with identical camera pose and animation time. The image links to the video on YouTube. A copy is at [media/dogwalk-log01.mp4](media/dogwalk-log01.mp4).*

[![The robot holds the gate and the story waits for it](docs/figures/10-log02-gate-rule.jpg)](https://www.youtube.com/watch?v=igtO6iUwnVw)

*Video 2, log 02. The robot stands in the gate's swing. A gate rule reads the leaf angle from PhysX, and the story holds the child until the robot drives off. The image links to the video on YouTube. A copy is at [media/dogwalk-log02.mp4](media/dogwalk-log02.mp4).*

## 1. Motivation

Games are the largest existing stock of authored, interactive worlds. A growing line of work uses them as training data for embodied agents in the form of recorded play: video paired with the player's actions [1, 2, 3]. Two of these studies report that pretraining on such recordings improves results on robot benchmarks [2, 3]. In that work the game is a source of recordings, and the robot never has a body in the game world.

This project studies the other thing a game offers, which is the world itself. A finished game already contains a complete environment, characters with behaviour, and a story with goals. If that world is given physics and a robot body while its own logic keeps running, it becomes a place where a robot can act among agents and events that a game studio authored and that nobody had to script for the simulator. We did not find an existing project that does this with a finished game. The closest work we know of is Unreal Robotics Lab [4], which integrates MuJoCo physics with Unreal Engine scenes for robotics simulation.

**Why this game.** The game has to be open for its world to be rebuilt at all. Large commercial open-world games would be the obvious targets, but their assets and code are closed. DOGWALK [5] is a complete game with one map and a story that runs from title screen to credits. Its assets are published under CC BY 4.0, its scripts under MIT, and it runs on the open-source Godot engine. If the approach holds up on an open game, that is an argument for trying it on larger and more realistic ones.

**The question behind the project.** Does practice in a world like this make a robot better somewhere else? Nothing in this repository answers that yet. The work so far builds the scene and the instruments needed to ask it.

## 2. Log 02: a robot in the game's world

Log 02 places a standard robot model in the rebuilt world while the released game runs alongside. It measures what the robot senses, what stops it, how it turns and brakes, how water moves it, and how the game's characters and story react to it. Every value below comes from the runs in the log 02 video, where it is shown with its reference if one exists: a formula, the released game, or a second physics engine. None is calibrated against a real robot. Software and machine are those of log 01 (section 3).

### 2.1 Robot model

| Quantity | Value |
| --- | --- |
| Model | Clearpath Jackal from the Isaac Sim 6.2 asset library, downloaded with its licence by `rover_world.py` |
| Mass | 17.0 kg: wheels 4 × 0.48 kg from the library model; the body's mass, which the library leaves unset, brings the total to Clearpath's published 17 kg |
| Wheels | radius 0.098 m, track width 0.376 m, four speed-controlled drives (the library model's) |
| Top speed | 2.0 m/s |
| Controller | Clearpath's diff_drive settings (wheel separation × 1.5) |
| Physics | PhysX, PGS solver, 240 steps per second |
| Friction | rubber 1.00, snow 0.65, ice 0.10; the lower value of a pair applies. The snow and ice values are log 01's estimates |
| Sensors | colour and depth camera at 640 × 360, object labels, PhysX lidar |

### 2.2 The game acts on the robot, and the robot on the story

In the native player (`simulation/run_native_gameplay.py --robot`) the released game runs the story and moves the characters, and Isaac Sim simulates and renders the world and the robot.

| | |
| --- | --- |
| ![The dog pushes the robot](docs/figures/11-log02-dog-push.jpg) | ![The gate rule in two physics engines](docs/figures/12-log02-two-engines.jpg) |
| *Fig. 2a. The dog walks into the robot and pushes it 0.69 m.* | *Fig. 2c. The gate experiment in Isaac Sim and in MuJoCo: the same three outcomes.* |

- **A character pushes the robot.** The robot stands still on the dog's path. The released game's animation moves the characters, so in PhysX they are kinematic bodies that physics cannot move. The dog, walking at 1.6 m/s, pushes the robot 0.69 m at up to 1.64 m/s. The robot's speed is capped at its real top speed, 2.0 m/s, so that such a contact stays a shove the robot could physically take (`simulation/native_robot.py`). The robot cannot push back.
- **The story waits for the robot.** With `--physical-gate` the gate leaf is a hinged rigid body: the story only latches or unlocks it, and PhysX decides how far it swings (`simulation/gate_mechanism.py`). A gate rule, translated from the game and shared by every simulator (`gate_rule.py`), reads the leaf angle each frame. Below 60° the gate is not passable. With the robot standing in the leaf's swing the gate stalls, the rule reports it blocked, and our bridge script in the game (`pond_replay.gd`) holds the child at the gate for 4.1 s. The robot then drives 2.42 m off, the gate opens to 94°, and the child and the dog walk through.
- **The same rule in a second physics engine.** The gate alone (`gate_scenario.py`), pushed open with a 40 N·m torque, in Isaac Sim (CPU PhysX at 240 Hz, `simulation/check_gate_physics.py`) and in MuJoCo 3.12 at 500 Hz (`gate_trial_mujoco.py`, the Jackal as a box chassis with four driven wheels, the library model's wheel layout and Clearpath's mass). Final leaf angle, Isaac Sim / MuJoCo: locked 1.00° / 1.01°; unlocked with the way clear 90.0° / 90.0°; unlocked with the robot in the way 3.74° / 4.34°. The rule gives the same state in both engines in all three cases: locked, passable, blocked.

### 2.3 Sensing

![What the robot senses](docs/figures/13-log02-sensors.jpg)

*Fig. 3. Recorded at 30 Hz (2,459 frames) while the robot waits for the child and the dog to pass and then follows them onto the pond's ice: colour and depth images at 640 × 360 from the front camera, object labels (29 classes seen), and the library Jackal's PhysX lidar, 75 rays over 30°.*

### 2.4 Contact, traction and water

| | |
| --- | --- |
| ![A bush stops the robot](docs/figures/14-log02-bush.jpg) | ![Braking on snow and ice](docs/figures/15-log02-braking.jpg) |
| *Fig. 4a. A bush stops the robot where its leaves begin.* | *Fig. 5b. Braking on snow and on the pond's ice, against the friction formula.* |
| ![Water](docs/figures/16-log02-water.jpg) | |
| *Fig. 6. The creek's water carries most of the robot's weight, and its current moves it.* | |

| Test | Setup | Measured | Reference |
| --- | --- | --- | --- |
| Bush | drive at 0.50 m/s from 4.12 m, centre to centre | stops 1.37 m from the centre; pushed on for 2.0 s, moves 0.000 m | with only the game's collider, made to stop the child: drives on to 0.77 m, inside the leaves |
| Rock | drive at 0.50 m/s from 3.00 m | the game's own rock collider stops it 0.77 m from the centre, camera 0.06 m from the face; pushed on for 4.3 s, moves 0.034 m | |
| Turning on snow | turn on the spot, commanded 0.80 rad/s for 8.0 s | 0.80 rad/s with Clearpath's wheel-separation factor 1.5 and the PGS solver; 0.31 rad/s with a plain differential drive and the TGS solver | the command |
| Braking, snow | from 1.50 m/s, wheel drives set to zero | stops in 0.13 m | 0.18 m from v₀²/(2μg) with μ = 0.65; the stop implies μ = 0.91 |
| Braking, ice | same | stops in 0.94 m | 1.15 m with μ = 0.10; the stop implies μ = 0.12 |
| Water | robot placed in the creek, wheels idle | upward water force while drifting 160 N; carried 0.87 m in 2.9 s to rest against the bank | its weight, 167 N |

Every plant of the level, 1,916 bushes, reeds and grass clumps, now has an extra static collider: the convex footprint of its art seen from above, as an upright prism (`simulation/robot_vegetation.py`). It stops the robot. The game's characters are kinematic and still walk through reeds and grass as in the release. With `--water` each part of the robot gets buoyancy and drag from its volume under water, and the current flows at the speed at which the game scrolls the creek's texture (`simulation/water_physics.py`).

### 2.5 Fidelity of the playthrough

The checklist compares the story played in Isaac Sim with the released game in 64 checks over 11 areas. 27 pass on the sign-off build (`15fb0def7eb6`) and 3 more on a newer build (`d6f38afe982e`); 28 pass in part, 4 are blocked and 2 fail. At log 01, 12 passed. The workbook is [docs/DOGWALK-native-gameplay-checklist.xlsx](docs/DOGWALK-native-gameplay-checklist.xlsx), and `simulation/acceptance/workbook.py summary` recounts it with its own rule: a pass needs a build ID and evidence.

## 3. Log 01: the game's world as a physics scene

All numbers in logs 01 and 02 are from game release v1.0.4 (source revision `34c527e`), NVIDIA Isaac Sim 6.2, and one machine with a GeForce RTX 4070 Laptop GPU (8 GB).

### 3.1 The rebuilt scene

| Quantity | Count | How it was checked |
| --- | --- | --- |
| Environment meshes | 30,648 of 30,661 | placement identical to the release; 13 meshes of one shrub are absent from the release |
| Static collision shapes | 3,448 | every shape returns a hit to a PhysX ray query |
| Rigid bodies | 107 | 44 dynamic, 63 kinematic; all registered by the solver |
| Joints | 9 | gate hinge, latch, loose plank, shovel, leash limit, four rover axles |
| Physics materials | 21 | friction, restitution and density; values are assumed, not calibrated |
| Semantic classes | 122 | assigned during the rebuild from the game's asset families and material names |

Log 01's robot was a home-made four-wheel rover of 8.9 kg with a front camera that returns RGB, metric depth and semantic segmentation at 960 × 540. It is still available as `rover_world.py --robot rover`.

### 3.2 Physical behaviour

| | |
| --- | --- |
| ![Gate joint](docs/figures/02-gate-joint.jpg) | ![Sliding test](docs/figures/03-friction.jpg) |
| *Revolute joint. Closed, the gate leaf stops the rover. Open, the same wheel command takes it through.* | *Sliding test on ice and on a strip given the snow material.* |
| ![Free fall](docs/figures/04-free-fall.jpg) | ![Push test](docs/figures/05-push-test.jpg) |
| *Free fall of three objects from the game under two values of g.* | *The same rover and wheel command against three loose objects.* |

| Test | Setup | Measured | Reference |
| --- | --- | --- | --- |
| Sliding, ice | 1 kg block released at 2 m/s, μ = 0.10 | stops in 2.07 m | 2.04 m from v²/(2μg) |
| Sliding, snow | same block, μ = 0.65 | stops in 0.31 m | 0.31 m |
| Free fall, g = 9.81 m/s² | ball released from 1.2 m | contact at 0.48 s | 0.49 s from √(2h/g) |
| Free fall, g = 1.62 m/s² | same | contact at 1.20 s | 1.22 s |
| Push, traffic cone (1.2 kg) | rover at a fixed wheel command | cone moves 1.07 m | |
| Push, burnt log (27 kg) | same | log moves 0.01 m | |
| Push, fallen log (156 kg) | same | log moves 0.02 m | |
| Gate hinge | joint limits | −94° to +1° | |
| Gate latch | travel | 59.8 mm | |
| Loose fence plank | swing about its nail | 23.7° | 24.5° target |
| Shovel | slide | 149 mm | 180 mm limit |

The friction coefficients and masses are assumptions. These tests show that the solver applies them as specified. They say nothing about how real snow or ice behaves.

### 3.3 Sensors and regions

| | |
| --- | --- |
| ![Rover camera](docs/figures/06-rover-camera.jpg) | ![Wildlife](docs/figures/07-wildlife.jpg) |
| *Rover camera: RGB, depth and semantic segmentation, rendered by the simulator while the rover drives.* | *A bird driven by the game's own controller code takes off as the rover approaches.* |

Reeds and the game's own trigger zones are overlap volumes, not obstacles. Entry and exit are reported as PhysX trigger events on the rover's bodies, and the surface under the rover is read by a downward ray.

### 3.4 Game logic inside the simulator

The game's own bird controllers run headless inside the Isaac Sim process through an embedded build of the Godot 4.4 runtime. The rover's position is passed in place of the dog's. In the recorded approach one bird takes off with the rover 4.00 m away, and 3 of the 41 birds leave. Their colliders are removed while they are away.

The whole story has also been played inside Isaac Sim from title to credits. The game's scripts drive the dog, the child, the leash and the quests, and Isaac Sim draws the scene. The run takes 18.5 minutes at about 9 frames per second. At log 01, 12 of the 64 fidelity checks against the original game passed; section 2.5 gives the current count.

| | |
| --- | --- |
| ![Native playthrough](docs/figures/08-native-playthrough.jpg) | ![Co-simulation](docs/figures/09-co-simulation.jpg) |
| *The story played inside Isaac Sim, driven by the game's scripts.* | *Game and simulator running together: the child opens the gate, then the rover drives through.* |

### 3.5 Game and simulator running together

In the second mode the game renders the picture and runs the story, Isaac Sim simulates the rover, and the two exchange poses at every step.

- **Gate sequence.** The rover follows one rule: drive once the forward range reading has been clear for 3 s. With the gate closed the reading is 1.07 m. After the child opens the gate there is no return within the 8 m range, and the rover's centre ends 0.83 m beyond the gate plane.
- **Contact from the game to the simulator.** The dog's collider is mirrored in Isaac Sim as a kinematic body and pushes the rover. The reverse direction is not implemented.
- **Full story with the simulator attached.** All four items reach the snowman and the credits begin. The run logs 2,939 pairs of rover command and observation. Checkpoints shorten the walks between story locations.
- **Braking on the pond.** From 2.20 m/s on the ice surface (μ = 0.10) the rover stops in 2.27 m.

## 4. Limitations

- Every mass, friction coefficient and joint drive value is an estimate, apart from the Jackal's published mass and the library model's own values. Nothing has been calibrated against the real world. Braking on snow implies more grip than was set (μ 0.91 against 0.65).
- Contact with the characters is one way: the game's animation moves them, so they push the robot but it cannot push them. The robot changes the story in one place, the gate.
- Water acts on the robot only with `--water`. The game's invisible creek box still keeps bodies from driving in from the banks, so the robot was placed in the creek for the water test. Without `--water` the ground collider spans the creek, as in log 01.
- Snow and ice are rigid surfaces.
- The native player renders slower than real time while filming; the videos show it at game speed.
- 27 of the 64 fidelity checks pass on the sign-off build.
- No policy has been trained or evaluated in the scene.
- Everything was developed and tested on a single machine. The rebuild from the game is not yet a one-command process (section 7).

## 5. Roadmap

Done:

- [x] Full map as an OpenUSD scene with collision, joints, physics materials and rigid bodies
- [x] Rover with camera, depth, segmentation and range sensing
- [x] The game's own controller code running inside the simulator process
- [x] Game and simulator in lockstep, with per-step pose exchange and episode logging
- [x] Story playable from title to credits inside Isaac Sim
- [x] A standard robot model, the Clearpath Jackal, with camera, depth, object labels and lidar (log 02)
- [x] A story event that depends on the robot: the child waits while the robot blocks the gate (log 02)
- [x] The gate rule checked in a second physics engine, MuJoCo (log 02)
- [x] Water that acts on the robot: buoyancy, drag and the creek's current (log 02)

Next, letting the robot change the story:

- [ ] Robot-to-character contact: the dog and the child react when the robot touches or pulls them
- [ ] More story events that depend on what the robot does
- [ ] Let the robot drive into the creek from its banks
- [ ] Close the remaining fidelity checks and bring the native playthrough to real time

Then, a place a robot can train in:

- [ ] Reset, scoring and a first set of tasks taken from the game's own goals
- [ ] A standard environment interface (Gymnasium and Isaac Lab)
- [ ] Measured or bounded physical parameters in place of estimates
- [ ] Export of the whole scene to a second simulator for cross-checks
- [ ] Recording human play in the rebuilt world with full simulator state
- [ ] A one-command rebuild from the released game, and prebuilt scene packages

After that, evidence:

- [ ] A transfer experiment: does training here improve a robot's performance in a different environment?
- [ ] A second game
- [ ] A check on a real robot

## 6. Repository layout

| Path | Contents |
| --- | --- |
| `dogwalk/export_world.py`, `rover_world.py`, `terrain.py`, `game_world.py` | Static map and robot as OpenUSD, from the game's published source |
| `dogwalk/robots.py` | The robots a scene can carry, described once: the Clearpath Jackal (default) and log 01's rover |
| `dogwalk/isaac_objects.py`, `world_objects.gd`, `character_stage.py` | Story objects and characters mirrored into the simulator |
| `dogwalk/isaac_pond.py`, `pond_trial.py` | Contact tests on the pond in Isaac Sim, and the same strip in MuJoCo |
| `dogwalk/gate_rule.py`, `gate_scenario.py`, `gate_trial_mujoco.py`, `simulation/check_gate_physics.py`, `simulation/gate_mechanism.py` | The gate rule shared by every simulator, the gate experiment, and its runs in Isaac Sim and MuJoCo |
| `dogwalk/live_view.py`, `isaac_live.py`, `robot_runtime.py`, `pond_replay.gd`, `play` | Game and simulator running together |
| `dogwalk/gameplay_check.gd`, `quest_check.gd`, `release_boot.gd` | Scripted play and story checks run inside the released game |
| `dogwalk/simulation/` | The native scene: builder, physics inventory, solver checks, wildlife, playthrough inside Isaac Sim |
| `dogwalk/simulation/native_robot.py`, `robot_vegetation.py`, `water_physics.py`, `robot_film.py` | The robot in the native player: contact limits, plant footprints, water, filming |
| `dogwalk/simulation/acceptance/`, `simulation/measure/` | Acceptance limits, checklist tools, and reference measurements of the release |
| `dogwalk/standalone/` | Isaac Sim extension and the embedded Godot runtime that run the game in the simulator process |
| `dogwalk/video/` | Scripts that filmed and measured each shot of the log 01 video |
| `docs/` | Figures and the fidelity checklist |
| `media/` | Log videos |

Apart from the game footage and music in the log videos (see [NOTICE.md](NOTICE.md)), no game assets are stored here, and no robot files. The scripts read the game's assets from the released game and its published source, and download the robot model from NVIDIA's asset library.

## 7. Usage

This is research code. The steps below are the ones used during development. They have not been tested on a second machine, and the capture stage in step 3 is not yet documented as a single command.

### Requirements

- Windows with an NVIDIA RTX GPU and NVIDIA Isaac Sim 6.2
- DOGWALK v1.0.4, free from [Blender Studio's page](https://blenderstudio.itch.io/dogwalk). The resource pack used here has SHA-256 `080dc628cf641d7ec12fdd6fc9e20a1a11add647a0a0afdcf3b442365fb79af9`.
- The game's published source at revision `34c527e59939fd40d315144aabe5127a571d8e71`
- Python 3.12 for the scene tools

| Variable | Meaning |
| --- | --- |
| `ISAAC_PYTHON` | Isaac Sim's Python executable, used by the `.cmd` launchers |
| `DOGWALK_ISAAC_PYTHON` | The same executable, used by the game-and-simulator bridge |
| `DOGWALK_BIN` | The released game executable for your platform |
| `DOGWALK_SOLVER` | Optional launcher for a simulator on another machine, carrying its standard input and output |

Isaac Sim asks each user to accept NVIDIA's licence terms. The scripts do not accept them for you.

### 1. Static map and robot

```sh
cd dogwalk
git clone https://github.com/nikitalita/DOGWALK upstream
git -C upstream worktree add --detach ../.source 34c527e59939fd40d315144aabe5127a571d8e71
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python export_world.py     # build/DOGWALK.usdc, metres, Z-up
.venv/bin/python rover_world.py      # build/DOGWALK-rover.usda: the map with the Jackal (--robot rover: log 01's rover)
.venv/bin/python pond_trial.py       # the pond strip and braking comparison in MuJoCo
```

### 2. Story objects and a contact test in Isaac Sim

```sh
"$DOGWALK_BIN" --headless --script "$PWD/release_boot.gd" res://game.tscn -- \
    --game-objects "$PWD/world_objects.gd" --export-object-geometry "$PWD/build/DOGWALK-interactions.json"
.venv/bin/python isaac_objects.py
.venv/bin/python pack_laptop.py      # build/DOGWALK-RTX.tar.gz, a portable copy for the Isaac machine
```

On the Isaac machine, extract the package and run `python isaac_pond.py .` with Isaac Sim's Python. It loads the whole map into PhysX, checks a 0.52 m wide route against obstacles, slides identical bodies on both surfaces and drives the robot across the shore.

### 3. The native scene

```sh
.venv/bin/python simulation/build_scene.py
```

This builds `DOGWALK-Simulation.usda` and a portable archive. It reads captures of the released game from `build/world-physics`, which are produced by `simulation/inspect_game.gd`, `capture_regions.gd` and `recover_meshes.gd` running inside the game through `release_boot.gd`. Open the scene in Isaac Sim with File > Open and press Play, or start `simulation/Open DOGWALK Simulation.cmd` for keyboard control: I and K drive, J and L turn, G moves the gate, V switches to the robot camera. Adding `--verify <folder>` runs the solver checks and writes RGB and depth arrays. `simulation/verify_world.py` runs the whole-world checks behind section 3.1.

### 4. Game logic in the simulator

- `standalone/engine/build_runtime.py <godot-4.4-stable source> <llvm-mingw>` builds the embedded game runtime.
- `standalone/package.py` assembles the playable scene. `standalone/launch_isaac.py` starts it and accepts `--check smoke|controls|restart|opening|story` and `--no-panel`.
- `simulation/live_wildlife/run_wildlife.py <game root> --view --visitor rover` runs the bird controllers against the robot.
- `simulation/run_native_gameplay.py` plays the story inside Isaac Sim. `--check story-route --record` records a run.

With the extension loaded, the robot is available from Isaac Sim's Python console:

```python
import nova_dogwalk
session = nova_dogwalk.get_session()
session.set_wheel_speeds(8, 8)   # rad/s, left and right
session.last_sync                # pose, speed, contact surface, character contacts, five range beams
session.get_rgb()                # 640 x 360 robot camera image
```

### 5. Game and simulator together

```sh
python live_view.py                    # play as the dog; I and K drive the robot, J and L steer, V shows its camera
python live_view.py --check-quests     # gate, collections, ending and robot sensors at story checkpoints
python live_view.py --record-episode build/my-drive.jsonl.gz
```

Each line of a recorded episode pairs one wheel command with the game's physics frame, the actor poses and changed story meshes, and the robot's pose, simulator time, contacts and range readings. The simulator advances 0.05 s per command in twelve physics steps.

### 6. The robot in the native player (log 02)

`simulation/run_native_gameplay.py --robot` keeps the scene's robot live in the game's world: PhysX drives it, the game's characters push it, and Isaac Sim renders its camera. The options used in log 02:

| Option | Effect |
| --- | --- |
| `--physical-gate` | The gate leaf becomes a hinged rigid body that the game only latches or unlocks |
| `--robot-start gate-swing` | Places the robot in the leaf's swing, the gate experiment's blocked case; `--robot-start=X,Y,Z,YAW` places it anywhere |
| `--robot-route gate-blocking` | The robot stands until the game has held the child at the gate for 4 s, then drives off; a JSON file of legs drives any route |
| `--water` | The creek's water acts on the robot |
| `--bush-outlines` | On by default: plants stop the robot where their art begins |
| `--film-robot`, with a `--check` | Films the run: a camera following the robot, the robot's camera and depth, the player's picture, and each frame's measurements in `film.jsonl` |

### 7. The gate experiment in two engines

```sh
python simulation/check_gate_physics.py <folder with DOGWALK-Simulation.usda> gate-isaac.json   # with Isaac Sim's Python
python gate_trial_mujoco.py gate-mujoco.json                                                     # with MuJoCo
```

Both run the three cases of `gate_scenario.py` (locked; unlocked with the way clear; unlocked with the robot in the way) and judge them with `gate_rule.py`. The log 02 trials used MuJoCo 3.12.0; `requirements.txt` pins 3.3.7, the version used for the log 01 pond trial.

### 8. Reproducing the log 01 measurements

`dogwalk/video/film.py <shot> ...` runs with Isaac Sim's Python next to the packaged scene (`../DOGWALK-Simulation/DOGWALK-Simulation.usda`). Each shot, for example `gate`, `friction`, `drops`, `push_light` or `sensors`, writes its frames and a `telemetry.json`. The values in section 3.2 are read from those files. `post2.py` assembles the video and `score.py` builds its soundtrack from the game's music.

## 8. Collaboration

Ideas, criticism and collaboration are welcome, including from people who think this will not work. Useful places to start:

- Physical parameters for snow, ice and the loose objects, or a method to bound them
- A Gymnasium or Isaac Lab wrapper and a first task definition
- Other open games that would make a good second case
- The experiment that would convince you a game world is, or is not, a useful place to train a robot

Open an issue, or write to [Nimra Noor on LinkedIn](https://www.linkedin.com/in/nimra-noor-7b7a53251/).

## 9. Licence and credits

The code in this repository is released under the MIT licence ([LICENSE](LICENSE)). Third-party terms are listed in [NOTICE.md](NOTICE.md).

DOGWALK, its artwork and its music: **(CC) Blender Foundation | studio.blender.org/dogwalk**. Blender Studio publishes the game's assets under CC BY 4.0 and its scripts under MIT. Logos and trademarks are excluded from that licence. Scenes built with this code are adaptations of those assets and must carry the same credit. The music in the log videos is the game's soundtrack, composed by Max de Kroon.

The robot model is the Clearpath Jackal from NVIDIA Isaac Sim's asset library (BSD-3-Clause, Clearpath Robotics). `rover_world.py` downloads it together with its licence.

This is an independent project. It is not affiliated with or endorsed by Blender Studio, Clearpath or NVIDIA.

## 10. Citation

```bibtex
@misc{noor2026dogwalk,
  author = {Noor, Nimra},
  title  = {DOGWALK in Isaac Sim: a released game's world as a robot-simulation scene},
  year   = {2026},
  note   = {Log 02, 10 December 2026}
}
```

## References

1. L. Magne et al. "NitroGen: An Open Foundation Model for Generalist Gaming Agents." arXiv:[2601.02427](https://arxiv.org/abs/2601.02427), 2026.
2. S. Choi et al. "D2E: Scaling Vision-Action Pretraining on Desktop Data for Transfer to Embodied AI." ICLR 2026. arXiv:[2510.05684](https://arxiv.org/abs/2510.05684).
3. L. Zhou et al. "Game-Enhanced Embodied Learning with Event and Foresight Pretraining." arXiv:[2611.13819](https://arxiv.org/abs/2611.13819), 2026.
4. J. Embley-Riches, J. Liu, S. Julier, D. Kanoulas. "Unreal Robotics Lab: A High-Fidelity Robotics Simulator with Advanced Physics and Rendering." arXiv:[2504.14135](https://arxiv.org/abs/2504.14135), 2025. Code: [URLab-Sim/UnrealRoboticsLab](https://github.com/URLab-Sim/UnrealRoboticsLab).
5. Blender Studio. "DOGWALK." 2025. [blenderstudio.itch.io/dogwalk](https://blenderstudio.itch.io/dogwalk).
