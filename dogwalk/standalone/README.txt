DOGWALK in Isaac Sim

Unzip the whole folder. Double-click "Play DOGWALK in Isaac.cmd" on the RTX laptop.
For a different Windows Isaac Sim 6.2 installation, set ISAAC_PYTHON to its Python
executable. Select New Game or Continue in the DOGWALK panel. The original game
uses the mouse or a controller for the dog. I and K drive the rover, J and L steer,
and V opens its front camera. The Isaac viewport lets you inspect the USD stage.
Saves for this copy live in dogwalk-session/saves.

In the Isaac Python console, run

    import nova_dogwalk
    session = nova_dogwalk.get_session()
    session.set_wheel_speeds(8, 8)

This drives both sides at eight radians per second. session.set_wheel_speeds() restores keyboard
control. session.last_sync contains the measured pose, speed, contact surface,
character contacts and five forward range beams. session.get_rgb() returns the
640 by 360 rover camera as an RGB array. Pass another perspective USD camera
path to render the released game from that location.

For an existing Kit session, add the included exts folder in the Extension Manager,
enable DOGWALK and open DOGWALK-standalone.usda. Keep the extension and the game
pack with the stage. The game library runs its original Vulkan graphics, scripts,
animations and sound inside Kit. PhysX steps the four-wheel rover and tracks the
game's character colliders, animated collectibles and gate. The native USD meshes
use preview materials with colour maps sized for an 8 GB GPU. The original
gameplay and robot RGB renderer loads its full assets. Snow and ice coefficients are estimates.

The launcher accepts --check smoke, --check controls, --check opening and --check story. Add
--no-panel to test on a remote GPU. Each check uses a fresh save folder, captures
game images and records the native robot actions and observations. The story
check uses travel checkpoints. Full manual play uses the original traversal.

DOGWALK by Blender Studio. Original scene and textures (CC) Blender Foundation.
https://studio.blender.org/projects/dogwalk/
https://blenderstudio.itch.io/dogwalk
See upstream-license.md for attribution and exclusions.
The Godot runtime is built from the 4.4-stable release. The engine license
and third-party notices are in runtime/.
The original release pack has SHA-256
080dc628cf641d7ec12fdd6fc9e20a1a11add647a0a0afdcf3b442365fb79af9.
