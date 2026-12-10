# DOGWALK gate encounter

The gate scene from the [log 02 video](https://www.youtube.com/watch?v=igtO6iUwnVw), to play and to program.
Blender Studio's open game DOGWALK runs its own story, characters, sound and controls; NVIDIA Isaac Sim simulates and
renders the world, the garden gate and a Clearpath Jackal. Pinda, the child, opens the gate as she does in the released
game. If the Jackal stands where the gate swings, the gate stops against it, and Pinda waits, pushing, until the way is
clear. Then the walk goes on.

## What you need

- Windows 10 or 11 and an NVIDIA RTX GPU with 8 GB or more
- NVIDIA Isaac Sim 6.2. It asks you to accept NVIDIA's licence the first time it starts.
- DOGWALK v1.0.4 for Windows, free from [Blender Studio's page](https://blenderstudio.itch.io/dogwalk)

## Play

1. Unzip the whole folder.
2. Double-click `Play the gate encounter.cmd`. If Isaac Sim is not in `C:\isaacsim`, set `ISAAC_PYTHON` to its Python
   first; the window tells you how.
3. The first time, it asks for your DOGWALK download: drag the zip, the folder you unpacked it into, or its
   `dogwalk.pck` into the window and press Enter. It checks that the file is v1.0.4's.

The game opens at its title and continues from a save it made a few metres before the gate. Chocomel and Pinda walk on
to the gate. The Jackal stands where it stood in the video: in the gate's swing, facing along the fence. Leave it there
and the gate stops against it when Pinda pushes it open, and she waits. Drive it on along the fence (I) and the gate
opens; back it into the swing (K) before she pushes, and she waits again.

| Key | |
| --- | --- |
| I / K | forward / back |
| J / L | turn left / right |
| V | follow the Jackal, or back to the game's camera |
| R | back to the gate: the save, the Jackal where it started, the gate shut |
| N, then M, B or X | record a take of the Jackal's camera, depth, lidar and commands; keep it as a success (M) or a failure (B), or throw it away (X) |

The window's title says how the attempt is going. Leave Chocomel to the game: it walks him on with the gamepad inputs
a player would give. To walk him yourself with the game's own controls, add `--dog player`; you then press Continue
at the title too.

## Your own controller

A controller is a Python file with `make_controller()`, which returns an object with `reset(observation)`, called at
the start of every attempt, and `act(observation) -> (forward_m_s, turn_rad_s)`, called every step. A step is three
game ticks, 20 a second. `controllers/gate_blocker.py` is the Jackal in the video: it stands in the gate's swing until
Pinda has been held for four seconds, then clears the way. Start from it.

```
"Play the gate encounter.cmd" --controller controllers\gate_blocker.py --attempts 5
```

A controller starts in the gate's swing too. After each attempt the scene goes back to the gate by itself, and after the
last one the player stops. The observation is a dict:

| Key | |
| --- | --- |
| `time_s` | game seconds since the attempt began |
| `robot` | `x`, `y`, `z` in metres and `yaw_deg`, the chassis' heading about +z |
| `command` | the `[forward m/s, turn rad/s]` sent at the previous step |
| `range_ahead_m`, `range_behind_m` | free distance along the front and rear beams, `None` beyond 8 m |
| `lidar` | the Jackal's 2-D lidar: `azimuth_rad` and `range_m` lists |
| `camera` | `rgb` (H x W x 3) and `depth` (metres) images, if the controller sets `wants_camera = True` |
| `gate` | `angle_deg` (0 shut, -94 open), `unlocked`, `story` (LOCKED, OPENING, BLOCKED or PASSABLE: the gate as Pinda sees it), `pinda_held` and `beat` (the released gate sequence's step) |
| `pinda`, `chocomel` | their positions |

An optional `state()` returning a dict is written to the logs with each recorded frame.

## Results

Every attempt is a line in `encounter.jsonl`, in `%LOCALAPPDATA%\RareSense\DOGWALK\player` unless you pass
`--output FOLDER`:

| Field | |
| --- | --- |
| `outcome` | `through` (the released game finished its gate sequence and the walk went on), `time limit` (120 game seconds; `--attempt-seconds` changes it) or `reset` |
| `seconds` | how long the attempt took |
| `pinda_at_gate_s` | when Pinda started the gate sequence |
| `held_s`, `holds` | how long, and how many times, the game held Pinda because the Jackal was in the way |
| `widest_deg` | how far the gate opened |
| `contacts` | how many times the Jackal touched Pinda or Chocomel |

## What it is not, yet

- Windows only, and slow. On a laptop RTX 4070 (8 GB) it shows about 8 pictures a second, and the game runs at about
  70% of real time. Isaac Sim and the game share that GPU, and its driver has now and then dropped it during a long
  session; if the window closes, start it again.
- The characters move as the released game moves them. They push the Jackal; it cannot push them.
- The gate rule that decides when the gate is blocked, and when it is wide enough to pass, is this project's
  (`gate_rule.py`), not the game's.
- Masses and friction are estimates.

## Credits and licences

DOGWALK (CC) Blender Foundation | studio.blender.org/dogwalk. Blender Studio publishes the game's art under CC BY 4.0
and its code under MIT, logos excluded (`licences/DOGWALK.md`); this download carries the art adapted to Isaac Sim and
none of the logos, which the player reads from your copy of the game. The Clearpath Jackal model comes from NVIDIA Isaac
Sim's asset library under BSD-3-Clause (`DOGWALK-Simulation/robots/jackal/LICENSE`). The game engine in `runtime/` is
Godot 4.4 (MIT). This project's code is MIT (`licences/LICENSE.txt`). An independent project, not affiliated with
Blender Studio, Clearpath or NVIDIA. Source: https://github.com/RareSense/dogwalk-isaac-sim
