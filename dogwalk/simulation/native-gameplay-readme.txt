DOGWALK native gameplay candidate

Extract the whole archive on the Windows RTX machine. Open "Open DOGWALK Native Gameplay.cmd". The launcher reads the supplied Isaac 6.2 installation or ISAAC_PYTHON. Use the original mouse or gamepad controls in the DOGWALK window. Game saves and settings use a player profile under LocalAppData/dogwalk-isaac-sim/DOGWALK. The native scene can be inspected from a second Isaac camera.

Isaac renders the world, characters and live contact geometry. The released DOGWALK pack runs its controllers, audio, camera decisions, HUD, menus and credits. The base scene remains independently usable in the DOGWALK-Simulation directory.

To run an input-only walking check, pass --check east, --check west, --check mouse, --check story-route or --check alternate to the launcher. The mouse route uses relative pointer movement, left click, Enter and Escape. The two story routes follow the credits through the next New Game. --headless runs the check without the Isaac player window. --output accepts an empty evidence folder. Checks use a separate profile and log the input events, native camera frames, depth and gameplay state. Candidate hashes are in candidate.json.

This package is under evaluation for game parity. The current evidence and sign-off state are in the project checklist. Original DOGWALK artwork (CC) Blender Foundation. See upstream-license.md and runtime for the publisher and engine notices.

Add --record to a walking check to capture the presented native view with the original game mix. FFmpeg must be on PATH for recording. Native-gameplay.mp4 uses presentation time. Presentation.csv records the source tick shown in every frame. The source, native, and player PNGs with the same stem capture the two renderers at the same controller tick.

For a moving side-by-side comparison, add --compare-seconds 45 53. Original-and-isaac.mp4 shows both renderers at game speed, with one frame for each three physics ticks. Comparison.json lists every captured tick.


Open DOGWALK-Simulation/pond-preview/DOGWALK-World.usda directly in Isaac for the editable robotics scene with the painted pond and all three moving creeks. The standalone scene steps the creek material on the release’s 60 Hz schedule. In play, the three reaches follow the live game clock, including pauses. The normal player opens this same scene for gameplay.
