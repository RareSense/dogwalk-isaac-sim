DOGWALK native story player

These instructions apply to the assembled Windows story player. Isaac Sim
renders the scene and simulates robot contact. The released DOGWALK pack runs
the character controllers, quests, camera decisions, audio, menus and credits.
The public Log 02 gate preview uses two USD files and runs independently.

Launch and inspect

Extract the player archive, set ISAAC_PYTHON to the Python executable from
Isaac Sim 6.2 and run "Open DOGWALK Native Gameplay.cmd". Use a mouse or
gamepad in the DOGWALK window. Normal play uses the RareSense/DOGWALK profile
under LocalAppData. Automated checks use a separate profile.

Open DOGWALK-Simulation/pond-preview/DOGWALK-World.usda to inspect the same
editable map. This player requires that layer. The base layer is
DOGWALK-Simulation/DOGWALK-Simulation.usda.
The pond preview animates three creek reaches. The story player follows the
game clock, including pauses.

Robot and gate

Pass --robot to enable the scene's Clearpath Jackal. The characters can push
the vehicle through their kinematic colliders. The hinged gate can respond to
robot contact when --physical-gate is active. From the extracted player folder
in Windows PowerShell, run the automated gate sequence.

    & ".\Open DOGWALK Native Gameplay.cmd" --check story-route --robot --physical-gate --robot-start gate-swing --robot-route gate-blocking

The robot starts in the gate's swing. When the child has waited for about four
seconds, the Log 02 controller (controllers/gate_blocker.py) drives the robot
clear. For another start pose
use --robot-start=X,Y,Z,YAW (metres and degrees). --robot-route also accepts a
JSON route file. Use --water to enable buoyancy, drag and current forces.
The Log 02 controller used a wheel-separation multiplier of 1.5 with the PhysX
PGS solver. --controller-multiplier and --physx-solver select these settings.
--lidar-lines draws the sensor rays.

Gate encounter

--encounter plays the gate sequence as something to drive and to score
(gate_encounter.py). Continue loads a save the release made just before the
gate, and the walking test walks the dog on (--dog player: you do). The Jackal
starts in the gate's swing, as in Log 02. With the robot keys, I drives it on
along the fence and out of the gate's way, K brings it back, and R returns
everyone to the save. --controller FILE drives it instead: a Python
file with make_controller() (robot_control.py describes what it is given and
must answer; controllers/gate_blocker.py is the Log 02 robot). --attempts N
returns to the save after each attempt. Each attempt is a line of
encounter.jsonl in the output folder. The release/gate-encounter download
packages this mode with a launcher.

Checks and recording

--check selects an input route, including east, west, mouse, story-route and
alternate. The two full story routes continue through the credits and into
the next New Game. --headless runs the check without the Isaac player window.
Give --output a new or empty folder. candidate.json identifies the package
used for a run. The fidelity workbook lists the evidence for each check.

Put FFmpeg on PATH for video recording. The walking checks accept the following options.

    --record                  Gameplay video with audio and presentation timing
    --compare-seconds 45 53   Paired game and Isaac views over a game-time window
    --robot --film-robot      Robot views, depth and per-frame measurements
    --stop-after SECONDS      End the run at a specified game time

Recording writes native-gameplay.mp4 and presentation.csv. Comparisons write
original-and-isaac.mp4 and comparison.json. Matching source, native and
player images share the same game tick. The robot recording includes
film.jsonl. --film-view, --film-offset and --film-ticks control its camera
and sampling interval.

The default appearance uses the release's paper materials, colour grade,
depth of field and sky reflections. For a comparison using the built-stage
materials and RTX tone mapping, pass
--paper-materials built --grade rtx --no-negative-lights --sky built.
--setting KEY=VALUE overrides a Kit setting.

DOGWALK (CC) Blender Foundation | studio.blender.org/dogwalk.
The assembled package includes upstream-license.md and the runtime notices.
