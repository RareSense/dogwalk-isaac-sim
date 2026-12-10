DOGWALK native simulation scene

This guide applies to the scene produced by simulation/build_scene.py. The
published Log 02 gate ZIP has its own README and two entry files,
Gate-blocked.usda and Gate-clear.usda.

Opening the scene

Extract the generated scene archive. Keep the USD layers, textures and assets
together. In Isaac Sim 6.2, choose File > Open, select DOGWALK-Simulation.usda
and press Play. The scene uses metres and a Z-up coordinate system.

For keyboard control on Windows, set ISAAC_PYTHON to the Python executable for
your Isaac Sim installation. Run "Open DOGWALK Simulation.cmd", start the
timeline and focus the viewport. I/K drive forward and backward, J/L steer,
G toggles the gate and V switches between the scene and front cameras.

Bodies, sensors and animation

The gate hinge is /World/GateHinge. Its angular drive targets 0 degrees closed
and -90 degrees open. The vehicle is under /World/Rover. On Jackal the front
camera is /World/Rover/base_link/FrontCamera. On the Log 01 rover it is
/World/Rover/Base/FrontCamera. The camera supports colour and metric depth.
The four wheel joints accept angular drive targets in degrees per second.

The first eight seconds contain sampled poses of the child, dog and leash.
Kinematic colliders follow the characters, which then hold their last pose.
The distance joint between the collar and handle has a 6.0 m maximum length.
The drawn cord follows the sampled animation. The game-coupled player runs the
original controls, quests and audio.

Snow and ice are rigid contact surfaces with separate friction materials.
Loose props and logs have assigned masses. The latch and shovel slide, and
the loose fence plank pivots about its nail. Wildlife has moving collision
proxies. Vegetation and water detection regions report overlaps in the base
scene. The Log 02 player adds plant collisions and optional water forces.
Masses, friction and drive settings are simulation parameters.

Inventory and verification

In the generated scene folder, physics/coverage.json records the counts and
assumptions for that build. physics/objects.csv.gz maps game object paths to
USD geometry, materials and contact shapes. physics/game-regions.csv.gz lists
the game's collision and detection regions. The same folder contains the
body, joint and source-placement inventories.

Run the following from the extracted scene folder in Windows PowerShell.

    & ".\Open DOGWALK Simulation.cmd" --verify result-folder
    & $env:ISAAC_PYTHON verify_world.py DOGWALK-Simulation.usda

The first command writes sensor images, depth arrays and test results. The
second prints DOGWALK_WORLD_TESTS followed by JSON with collision hits,
registered bodies, mechanism travel and the leash extension test.

DOGWALK (CC) Blender Foundation | studio.blender.org/dogwalk.
See upstream-license.md in the generated package for asset attribution.
