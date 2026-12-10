# Third-party material

The MIT licence in `LICENSE` covers the code written for this project. It does not cover the material below.

## DOGWALK

Game, artwork, animation and music by Blender Studio.

**(CC) Blender Foundation | studio.blender.org/dogwalk**

- Assets: Creative Commons Attribution 4.0 International, https://creativecommons.org/licenses/by/4.0/
- Scripts: MIT
- Logos and trademarks, including the Blender and DOGWALK logos, are excluded from the Creative Commons licence.
- Source and downloads: https://blenderstudio.itch.io/dogwalk

Apart from the footage and music in the log videos (below), this repository contains no DOGWALK assets. The scripts read them from the released game (v1.0.4) and from its published source. A scene produced by these scripts is an adaptation of the game's assets. If you share one, keep the credit line above and state what was changed: conversion to OpenUSD, added collision, joints, physics materials, a robot and sensors.

Some scripts here run inside the game and call its GDScript classes. They are written for this project and do not copy the game's code.

## Log videos

`media/dogwalk-log01.mp4` and `media/dogwalk-log02.mp4` show footage of the game and of its world rebuilt in Isaac Sim, and use the game's soundtrack, composed by Max de Kroon. Both are used under CC BY 4.0 with the credit line above. Changes to the music: selection of layers, crossfades and level.

## Clearpath Jackal

The robot model in log 02 is the Clearpath Jackal from NVIDIA Isaac Sim's asset library, released by Clearpath Robotics under the BSD 3-Clause licence. `rover_world.py` downloads the model together with its licence file into the build folder. No robot files are included here; the log 02 video shows renders of the model.

## Godot Engine

The embedded game runtime in `dogwalk/standalone/engine` is built from the Godot Engine 4.4-stable source, which is distributed under the MIT licence by its contributors. Godot's licence and third-party notices apply to any binary built from it.

## NVIDIA Isaac Sim

Isaac Sim is NVIDIA's software and is used under NVIDIA's own licence terms. It is not included here.

## MuJoCo

`pond_trial.py` and `gate_trial_mujoco.py` use MuJoCo, which is distributed under the Apache License 2.0 and installed separately. It is not included here.

This is an independent project. It is not affiliated with or endorsed by Blender Studio, Clearpath or NVIDIA.
