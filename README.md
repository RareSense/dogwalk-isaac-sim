# DOGWALK in Isaac Sim

**Converting a released game into a robot-simulation scene.** Blender Studio's open game DOGWALK as a physics scene for NVIDIA Isaac Sim · Log 01 · 4 December 2026

DOGWALK is a small, complete, open game made by Blender Studio with the Godot engine. This repository holds the code that converts its world into an OpenUSD physics scene for NVIDIA Isaac Sim, places a simulated four-wheel rover in it, and connects the simulator back to the running game. Each result below was measured in the simulator and appears with its measurement in the overview video.

The work is at an early stage. All masses and friction coefficients are estimates, the robot cannot yet influence the game's characters, and no robot policy has been trained in the scene. The project is developed in the open and this is its first public log.

[![The released game and the converted scene, side by side](docs/figures/01-source-vs-simulation.jpg)](https://www.youtube.com/watch?v=8sbeOPTa7UY)

*Left: the released game. Right: the same scene after conversion, in Isaac Sim, with identical camera pose and animation time. The image links to the overview video on YouTube (2 min 50 s, [watch on YouTube](https://www.youtube.com/watch?v=8sbeOPTa7UY)). A copy is in this repository at [media/dogwalk-log01.mp4](media/dogwalk-log01.mp4).*

## 1. Motivation

Games are the largest existing stock of authored, interactive worlds. A growing line of work uses them as training data for embodied agents in the form of recorded play: video paired with the player's actions [1, 2, 3]. Two of these studies report that pretraining on such recordings improves results on robot benchmarks [2, 3]. In that work the game is a source of recordings, and the robot never has a body in the game world.

This project studies the other thing a game offers, which is the world itself. A finished game already contains a complete environment, characters with behaviour, and a story with goals. If that world is given physics and a robot body while its own logic keeps running, it becomes a place where a robot can act among agents and events that a game studio authored and that nobody had to script for the simulator. We did not find an existing project that does this with a finished game. The closest work we know of is Unreal Robotics Lab [4], which integrates MuJoCo physics with Unreal Engine scenes for robotics simulation.

**Why this game.** The game has to be open for the conversion to be possible at all. Large commercial open-world games would be the obvious targets, but their assets and code are closed. DOGWALK [5] is a complete game with one map and a story that runs from title screen to credits. Its assets are published under CC BY 4.0, its scripts under MIT, and it runs on the open-source Godot engine. If the approach holds up on an open game, that is an argument for trying it on larger and more realistic ones.

**The question behind the project.** Does practice in a world like this make a robot better somewhere else? Nothing in this repository answers that yet. The work so far builds the scene and the instruments needed to ask it.

## 2. What exists so far

All numbers are from game release v1.0.4 (source revision `34c527e`), NVIDIA Isaac Sim 6.2, and one machine with a GeForce RTX 4070 Laptop GPU (8 GB).

### 2.1 The converted scene

| Quantity | Count | How it was checked |
| --- | --- | --- |
| Environment meshes | 30,648 of 30,661 | placement identical to the release; 13 meshes of one shrub are absent from the release |
| Static collision shapes | 3,448 | every shape returns a hit to a PhysX ray query |
| Rigid bodies | 107 | 44 dynamic, 63 kinematic; all registered by the solver |
| Joints | 9 | gate hinge, latch, loose plank, shovel, leash limit, four rover axles |
| Physics materials | 21 | friction, restitution and density; values are assumed, not calibrated |
| Semantic classes | 122 | assigned during conversion from the game's asset families and material names |

The rover is a four-wheel articulation of 8.9 kg with a front camera that returns RGB, metric depth and semantic segmentation at 960 × 540.

### 2.2 Physical behaviour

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

### 2.3 Sensors and regions

| | |
| --- | --- |
| ![Rover camera](docs/figures/06-rover-camera.jpg) | ![Wildlife](docs/figures/07-wildlife.jpg) |
| *Rover camera: RGB, depth and semantic segmentation, rendered by the simulator while the rover drives.* | *A bird driven by the game's own controller code takes off as the rover approaches.* |

Reeds and the game's own trigger zones are overlap volumes, not obstacles. Entry and exit are reported as PhysX trigger events on the rover's bodies, and the surface under the rover is read by a downward ray.

### 2.4 Game logic inside the simulator

The game's own bird controllers run headless inside the Isaac Sim process through an embedded build of the Godot 4.4 runtime. The rover's position is passed in place of the dog's. In the recorded approach one bird takes off with the rover 4.00 m away, and 3 of the 41 birds leave. Their colliders are removed while they are away.

The whole story has also been played inside Isaac Sim from title to credits. The game's scripts drive the dog, the child, the leash and the quests, and Isaac Sim draws the scene. The run takes 18.5 minutes at about 9 frames per second. Of 64 fidelity checks against the original game, 12 pass so far. The checklist is in [docs/DOGWALK-native-gameplay-checklist.xlsx](docs/DOGWALK-native-gameplay-checklist.xlsx).

| | |
| --- | --- |
| ![Native playthrough](docs/figures/08-native-playthrough.jpg) | ![Co-simulation](docs/figures/09-co-simulation.jpg) |
| *The story played inside Isaac Sim, driven by the game's scripts.* | *Game and simulator running together: the child opens the gate, then the rover drives through.* |

### 2.5 Game and simulator running together

In the second mode the game renders the picture and runs the story, Isaac Sim simulates the rover, and the two exchange poses at every step.

- **Gate sequence.** The rover follows one rule: drive once the forward range reading has been clear for 3 s. With the gate closed the reading is 1.07 m. After the child opens the gate there is no return within the 8 m range, and the rover's centre ends 0.83 m beyond the gate plane.
- **Contact from the game to the simulator.** The dog's collider is mirrored in Isaac Sim as a kinematic body and pushes the rover. The reverse direction is not implemented.
- **Full story with the simulator attached.** All four items reach the snowman and the credits begin. The run logs 2,939 pairs of rover command and observation. Checkpoints shorten the walks between story locations.
- **Braking on the pond.** From 2.20 m/s on the ice surface (μ = 0.10) the rover stops in 2.27 m.

## 3. Limitations

- Every mass, friction coefficient and joint drive value is an estimate. Nothing has been calibrated against the real world.
- The characters follow the game's scripts. A robot cannot yet push, pull or otherwise change what they do.
- The ground collider spans the creek, so a dropped object rests above the water. This was found while filming and is not fixed.
- Snow and ice are rigid surfaces. Water is a trigger volume with no buoyancy.
- Only 12 of 64 fidelity checks pass for the playthrough inside Isaac Sim, and it runs at about 9 frames per second.
- No policy has been trained or evaluated in the scene.
- Everything was developed and tested on a single machine. The rebuild from the game is not yet a one-command process (section 6).

## 4. Roadmap

Done:

- [x] Full map as an OpenUSD scene with collision, joints, physics materials and rigid bodies
- [x] Rover with camera, depth, segmentation and range sensing
- [x] The game's own controller code running inside the simulator process
- [x] Game and simulator in lockstep, with per-step pose exchange and episode logging
- [x] Story playable from title to credits inside Isaac Sim

Next, letting the robot change the story:

- [ ] Robot-to-character contact: the dog and the child react when the rover touches, blocks or pulls them
- [ ] Story events that depend on what the robot does
- [ ] Fix the creek collision
- [ ] Close the remaining fidelity checks and bring the native playthrough to real time

Then, a place a robot can train in:

- [ ] Reset, scoring and a first set of tasks taken from the game's own goals
- [ ] A standard environment interface (Gymnasium and Isaac Lab)
- [ ] Measured or bounded physical parameters in place of estimates
- [ ] Export of the same scene to a second simulator for cross-checks
- [ ] Recording human play in the converted world with full simulator state
- [ ] A one-command rebuild from the released game, and prebuilt scene packages

After that, evidence:

- [ ] A transfer experiment: does training here improve a robot's performance in a different environment?
- [ ] A second game
- [ ] A check on a real robot

## 5. Repository layout

| Path | Contents |
| --- | --- |
| `dogwalk/export_world.py`, `rover_world.py`, `terrain.py`, `game_world.py` | Static map and rover as OpenUSD, from the game's published source |
| `dogwalk/isaac_objects.py`, `world_objects.gd`, `character_stage.py` | Story objects and characters mirrored into the simulator |
| `dogwalk/isaac_pond.py`, `pond_trial.py` | Contact tests on the pond in Isaac Sim, and the same strip in MuJoCo |
| `dogwalk/live_view.py`, `isaac_live.py`, `robot_runtime.py`, `pond_replay.gd`, `play` | Game and simulator running together |
| `dogwalk/gameplay_check.gd`, `quest_check.gd`, `release_boot.gd` | Scripted play and story checks run inside the released game |
| `dogwalk/simulation/` | The native scene: builder, physics inventory, solver checks, wildlife, playthrough inside Isaac Sim |
| `dogwalk/standalone/` | Isaac Sim extension and the embedded Godot runtime that run the game in the simulator process |
| `dogwalk/video/` | Scripts that filmed and measured each shot of the overview video |
| `docs/` | Figures and the fidelity checklist |
| `media/` | Overview video |

No game assets are stored here. The scripts read them from the released game and its published source.

## 6. Usage

This is research code. The steps below are the ones used during development. They have not been tested on a second machine, and the capture stage in step 3 is not yet documented as a single command.

### Requirements

- Windows with an NVIDIA RTX GPU and NVIDIA Isaac Sim 6.2
- DOGWALK v1.0.4, free from [Blender Studio's page](https://blenderstudio.itch.io/dogwalk). The resource pack used here has SHA-256 `080dc628cf641d7ec12fdd6fc9e20a1a11add647a0a0afdcf3b442365fb79af9`.
- The game's published source at revision `34c527e59939fd40d315144aabe5127a571d8e71`
- Python 3.12 for the conversion tools

| Variable | Meaning |
| --- | --- |
| `ISAAC_PYTHON` | Isaac Sim's Python executable, used by the `.cmd` launchers |
| `DOGWALK_ISAAC_PYTHON` | The same executable, used by the game-and-simulator bridge |
| `DOGWALK_BIN` | The released game executable for your platform |
| `DOGWALK_SOLVER` | Optional launcher for a simulator on another machine, carrying its standard input and output |

Isaac Sim asks each user to accept NVIDIA's licence terms. The scripts do not accept them for you.

### 1. Static map and rover

```sh
cd dogwalk
git clone https://github.com/nikitalita/DOGWALK upstream
git -C upstream worktree add --detach ../.source 34c527e59939fd40d315144aabe5127a571d8e71
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python export_world.py     # build/DOGWALK.usdc, metres, Z-up
.venv/bin/python rover_world.py      # build/DOGWALK-rover.usda, the map with a four-wheel articulation
.venv/bin/python pond_trial.py       # the pond strip and braking comparison in MuJoCo
```

### 2. Story objects and a contact test in Isaac Sim

```sh
"$DOGWALK_BIN" --headless --script "$PWD/release_boot.gd" res://game.tscn -- \
    --game-objects "$PWD/world_objects.gd" --export-object-geometry "$PWD/build/DOGWALK-interactions.json"
.venv/bin/python isaac_objects.py
.venv/bin/python pack_laptop.py      # build/DOGWALK-RTX.tar.gz, a portable copy for the Isaac machine
```

On the Isaac machine, extract the package and run `python isaac_pond.py .` with Isaac Sim's Python. It loads the whole map into PhysX, checks a 0.52 m wide route against obstacles, slides identical bodies on both surfaces and drives the rover across the shore.

### 3. The native scene

```sh
.venv/bin/python simulation/build_scene.py
```

This builds `DOGWALK-Simulation.usda` and a portable archive. It reads captures of the released game from `build/world-physics`, which are produced by `simulation/inspect_game.gd`, `capture_regions.gd` and `recover_meshes.gd` running inside the game through `release_boot.gd`. Open the scene in Isaac Sim with File > Open and press Play, or start `simulation/Open DOGWALK Simulation.cmd` for keyboard control: I and K drive, J and L turn, G moves the gate, V switches to the rover camera. Adding `--verify <folder>` runs the solver checks and writes RGB and depth arrays. `simulation/verify_world.py` runs the whole-world checks behind section 2.1.

### 4. Game logic in the simulator

- `standalone/engine/build_runtime.py <godot-4.4-stable source> <llvm-mingw>` builds the embedded game runtime.
- `standalone/package.py` assembles the playable scene. `standalone/launch_isaac.py` starts it and accepts `--check smoke|controls|restart|opening|story` and `--no-panel`.
- `simulation/live_wildlife/run_wildlife.py <game root> --view --visitor rover` runs the bird controllers against the rover.
- `simulation/run_native_gameplay.py` plays the story inside Isaac Sim. `--check story-route --record` records a run.

With the extension loaded, the rover is available from Isaac Sim's Python console:

```python
import nova_dogwalk
session = nova_dogwalk.get_session()
session.set_wheel_speeds(8, 8)   # rad/s, left and right
session.last_sync                # pose, speed, contact surface, character contacts, five range beams
session.get_rgb()                # 640 x 360 rover camera image
```

### 5. Game and simulator together

```sh
python live_view.py                    # play as the dog; I and K drive the rover, J and L steer, V shows its camera
python live_view.py --check-quests     # gate, collections, ending and rover sensors at story checkpoints
python live_view.py --record-episode build/my-drive.jsonl.gz
```

Each line of a recorded episode pairs one wheel command with the game's physics frame, the actor poses and changed story meshes, and the rover's pose, simulator time, contacts and range readings. The simulator advances 0.05 s per command in twelve physics steps.

### 6. Reproducing the measurements

`dogwalk/video/film.py <shot> ...` runs with Isaac Sim's Python next to the packaged scene (`../DOGWALK-Simulation/DOGWALK-Simulation.usda`). Each shot, for example `gate`, `friction`, `drops`, `push_light` or `sensors`, writes its frames and a `telemetry.json`. The values in section 2.2 are read from those files. `post2.py` assembles the video and `score.py` builds its soundtrack from the game's music.

## 7. Collaboration

Ideas, criticism and collaboration are welcome, including from people who think this will not work. Useful places to start:

- Physical parameters for snow, ice and the loose objects, or a method to bound them
- A Gymnasium or Isaac Lab wrapper and a first task definition
- Other open games that would make a good second case
- The experiment that would convince you a game world is, or is not, a useful place to train a robot

Open an issue, or write to [Nimra Noor on LinkedIn](https://www.linkedin.com/in/nimra-noor-7b7a53251/).

## 8. Licence and credits

The code in this repository is released under the MIT licence ([LICENSE](LICENSE)). Third-party terms are listed in [NOTICE.md](NOTICE.md).

DOGWALK, its artwork and its music: **(CC) Blender Foundation | studio.blender.org/dogwalk**. Blender Studio publishes the game's assets under CC BY 4.0 and its scripts under MIT. Logos and trademarks are excluded from that licence. Scenes converted with this code are adaptations of those assets and must carry the same credit. The music in the overview video is the game's soundtrack, composed by Max de Kroon.

This is an independent project. It is not affiliated with or endorsed by Blender Studio or NVIDIA.

## 9. Citation

```bibtex
@misc{noor2026dogwalk,
  author = {Noor, Nimra},
  title  = {DOGWALK in Isaac Sim: converting a released game into a robot-simulation scene},
  year   = {2026},
  note   = {Log 01, 4 December 2026}
}
```

## References

1. L. Magne et al. "NitroGen: An Open Foundation Model for Generalist Gaming Agents." arXiv:[2601.02427](https://arxiv.org/abs/2601.02427), 2026.
2. S. Choi et al. "D2E: Scaling Vision-Action Pretraining on Desktop Data for Transfer to Embodied AI." ICLR 2026. arXiv:[2510.05684](https://arxiv.org/abs/2510.05684).
3. L. Zhou et al. "Game-Enhanced Embodied Learning with Event and Foresight Pretraining." arXiv:[2611.13819](https://arxiv.org/abs/2611.13819), 2026.
4. J. Embley-Riches, J. Liu, S. Julier, D. Kanoulas. "Unreal Robotics Lab: A High-Fidelity Robotics Simulator with Advanced Physics and Rendering." arXiv:[2504.14135](https://arxiv.org/abs/2504.14135), 2025. Code: [URLab-Sim/UnrealRoboticsLab](https://github.com/URLab-Sim/UnrealRoboticsLab).
5. Blender Studio. "DOGWALK." 2025. [blenderstudio.itch.io/dogwalk](https://blenderstudio.itch.io/dogwalk).
