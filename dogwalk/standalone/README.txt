DOGWALK gameplay panel for Isaac Sim

This guide applies to the Windows package built by standalone/package.py.
The embedded Godot 4.4 runtime renders the game and runs its scripts, input,
animation and audio inside Kit. Isaac Sim steps the robot and the physical
scene. The game panel and robot RGB camera use Godot's renderer. The Isaac
viewport displays the USD scene with preview materials.

Launch

Extract the entire package. Set ISAAC_PYTHON to your Isaac Sim 6.2 Python
executable and run "Play DOGWALK in Isaac.cmd". Select New Game or Continue
in the DOGWALK panel. Use the mouse or a gamepad for the dog. I/K drive the
rover, J/L steer and V toggles its camera. Normal play saves progress in
dogwalk-session/saves under the package directory.

To use an existing Kit session, add the package's exts directory in Extension
Manager, enable DOGWALK and open DOGWALK-standalone.usda. Keep the extension,
game pack and runtime beside the stage. The public Log 02 gate preview has a
separate launch procedure.

Robot interface

With the extension running, enter these commands in the Isaac Python console.

    import nova_dogwalk
    session = nova_dogwalk.get_session()
    session.set_wheel_speeds(8, 8)
    rgb = session.get_rgb()
    observation = session.last_sync
    session.set_wheel_speeds()

Wheel commands use radians per second for the left and right sides. Calling
set_wheel_speeds() with no arguments restores keyboard control. get_rgb()
returns a 640 by 360 RGB array by default and accepts a perspective USD camera
path. last_sync contains the most recent pose, speed, surface, character
contacts and five forward range readings.

Test runs

The launcher accepts --check smoke, controls, restart, opening, story or
story-blocking. Use --no-panel for an automated run without the panel.
Each check uses a separate save folder and records its commands and
observations. The story checks use travel checkpoints. Manual play uses the
game's original traversal.

SHA-256 of the original DOGWALK v1.0.4 pack
080dc628cf641d7ec12fdd6fc9e20a1a11add647a0a0afdcf3b442365fb79af9

DOGWALK (CC) Blender Foundation | studio.blender.org/dogwalk.
The game is available at https://blenderstudio.itch.io/dogwalk.
See upstream-license.md and the notices in runtime/ for the applicable terms.
