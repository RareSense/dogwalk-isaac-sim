DOGWALK wildlife preview

This preview runs the released bird controllers and carp animation alongside
the Isaac scene. The animals receive positions from the simulation. Game logic
advances at 60 Hz and publishes wildlife poses and collision proxies at 15 Hz.

Use an assembled Windows installation with DOGWALK.pck, release_boot.gd,
runtime/dogwalk_runtime.dll and the DOGWALK-Simulation directory. Place the
live_wildlife directory beside DOGWALK-Simulation. Set ISAAC_PYTHON to the
Python executable for Isaac Sim 6.2. The public gate ZIP runs separately and
does not contain the embedded wildlife runtime.

Run "Open live wildlife.cmd" and start the timeline. I/K drive the rover, J/L
steer, G toggles the gate and V switches cameras. This launcher uses the rover
as the proximity input for the game's bird controllers. To use the dog, run
the following in Windows PowerShell from the live_wildlife directory.

    & $env:ISAAC_PYTHON .\run_wildlife.py .. --view --visitor dog

Pausing the timeline stops the wildlife clock. Rewinding or seeking over a
large interval restarts the wildlife decisions. Changes are written to the
USD session layer. The wildlife preview does not advance the story quests.

The launcher opens DOGWALK-Simulation/creek-preview/DOGWALK-Creek.usda when
that layer is installed. Otherwise it opens DOGWALK-Simulation.usda in the
scene directory. The creek preview adds ripple and roughness textures and
approximate sky reflections. Its physical creek uses the base scene.

DOGWALK (CC) Blender Foundation | studio.blender.org/dogwalk.
