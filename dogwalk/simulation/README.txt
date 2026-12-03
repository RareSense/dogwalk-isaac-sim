DOGWALK simulation scene

Extract the entire folder. In Isaac Sim, use File > Open, select DOGWALK-Simulation.usda
and press Play on the timeline. All physical bodies, joints, the camera, materials and
character motion are in the USD layers. You can place your own robot in the map.

On the project RTX laptop, Open DOGWALK Simulation.cmd also adds keyboard controls.
Press Play, then hold I or K to drive the rover and J or L to turn. Press G to open or
close the gate and V to switch between the clearing and the rover's front camera.
With a different installation, set ISAAC_PYTHON to its Isaac Python executable.

The original forest, pond and props use metre-scale Z-up coordinates. Snow and ice
have separate colliders and friction materials. The branch, tennis ball, cone and
shovel are dynamic bodies. The gate is a driven revolute joint. Its target position
on /World/GateHinge is 0 degrees closed and -90 degrees open. The four rover wheels
are driven by the angular drives under /World/Rover/Axles, in degrees per second.
The USD camera at /World/Rover/Base/FrontCamera supports Isaac RGB and metric depth.
The opening has eight seconds of original dog, child and leash animation. The dog
and child have matching kinematic colliders. Their last pose holds after the clip.
Select ChildFace or DogFace in the viewport camera menu for an animated close-up.

The native materials adapt the original paper colour maps, cutouts and normal maps to
USD lighting. The game's quests, dog controls, audio, dynamic footprints and Godot
screen effects are available in the separate playable edition. Mass, friction and gate
motor settings in this scene are estimates for simulation.

To check native dynamics and write RGB plus depth arrays on a compatible Isaac 6.2
installation, run Open DOGWALK Simulation.cmd --verify result-folder.

Original game and artwork (CC) Blender Foundation | studio.blender.org/dogwalk
Source and licence details are in upstream-license.md. The conversion adds USD layers,
physical behaviours and robotics sensors.

World physics and source inventory

Open physics/coverage.json for the counts and assumptions for this exact release.
Unpack physics/objects.csv.gz for an object-by-object register with original game
paths, physical assignments, material profiles, positions, and native USD paths.
The colliders, bodies and joints, original game regions, source placements and
unused source library assets have companion registers in the same directory.

The birdhouses, rocks, mushrooms, signs and wooden structures have solid contacts.
Leaves, undergrowth and creek water have pass-through detection regions. The
original light, music and interaction regions are addressable as native triggers.
The creek surface does not apply buoyancy. Snow and ice are rigid surfaces.
Fallen logs, burned wood and charcoal are individual movable bodies. The plank
uses the game's animated nail pivot and travel; the gate pin and shovel slide.
The dog's collar and handle are joined with the game's 6.5 m leash limit. The
displayed cord uses the opening animation. Birds and fish have moving physical
proxies. Facial details, clothing and paws share the corresponding body contacts.
Enable /World/StoryProps and select an individual template for the ending camera
or treats. Place a chosen template at the desired pose before pressing Play.

For the native world checks, run verify_world.py with Isaac's Python executable.
It probes static contact shapes in the solver, moves through grass, drops loose
wood and charcoal, measures mechanism travel and tests the leash under load.
Its JSON output lists the shape paths and measured results.
