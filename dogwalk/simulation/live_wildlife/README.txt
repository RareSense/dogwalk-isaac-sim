DOGWALK live wildlife preview for the project RTX installation

Place this directory beside the installed DOGWALK-Simulation folder in the directory
that also contains the original DOGWALK.pck, release_boot.gd and runtime/dogwalk_runtime.dll.
Open “Open live wildlife.cmd”. The main viewport displays the native Isaac scene.

I and K drive the rover, J and L turn, G operates the gate, and V changes camera.
In this preview the rover supplies the proximity input that the released birds read
from the dog. To use the native dog's position instead, run the same Python command
with --visitor dog. Bird reactions run in the original Godot code, and both carp
use their original swim paths. Native geometry and collision proxies update at 15 Hz.
Pause the timeline to pause the wildlife clock. A timeline rewind or a large seek
restarts wildlife decisions at the current position.

The preview uses the released Windows game pack to run wildlife decisions and
animations headlessly. It writes live poses to the native stage's session layer.
Dog and child gameplay, quests, snow and water use the base native scene behavior.
If DOGWALK-Simulation/creek-preview/DOGWALK-Creek.usda is installed, the launcher
opens that stage with the same wildlife and rover controls. It adds a transparent
creek surface and the released ripple and roughness textures. A sky-colour
approximation supplies blue reflections. The physical creek uses the base stage.
Original artwork (CC) Blender Foundation | studio.blender.org/dogwalk
