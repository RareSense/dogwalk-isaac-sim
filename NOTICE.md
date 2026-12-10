# Attribution and licences

The MIT licence covers the conversion software and experiment scripts written for this project. The source tree, recorded media and downloadable scene contain material with different terms. [Project licence](LICENSE)

| Material | Credit and terms |
| --- | --- |
| DOGWALK art, animation and music | Blender Studio, (CC) Blender Foundation \| studio.blender.org/dogwalk. The publisher distributes the game assets under CC BY 4.0 and its scripts under MIT. Logos, associated trademarks and identified third-party material are excluded from the CC grant. [Publisher’s terms](https://blenderstudio.itch.io/dogwalk) · [Source-bundle exclusions](https://github.com/nikitalita/DOGWALK/blob/34c527e59939fd40d315144aabe5127a571d8e71/LISCENCE.md) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Project videos and figures | The two logs and accompanying figures show original game footage and renders of the adapted scene. The videos use Max de Kroon’s DOGWALK soundtrack, with layer selection, crossfades and level adjustments. The underlying game material retains the attribution above. [Log 01](media/dogwalk-log01.mp4) · [Log 02](media/dogwalk-log02.mp4) |
| Clearpath Jackal | The Jackal model used in Log 02 is from NVIDIA’s Isaac Sim asset library. Clearpath Robotics distributes it under BSD-3-Clause. The source exporter retrieves it with its licence. The public gate ZIP includes the model and the notice at `scene/robots/jackal/LICENSE`. [Model retrieval code](dogwalk/rover_world.py) |
| Godot runtime | The player builder adapts Godot 4.4-stable. Built players must retain the Godot licence and applicable third-party notices. [Godot licence](https://github.com/godotengine/godot/blob/4.4-stable/LICENSE.txt) · [Third-party notices](https://github.com/godotengine/godot/blob/4.4-stable/COPYRIGHT.txt) |
| Simulator installations | Install NVIDIA Isaac Sim under NVIDIA’s terms. MuJoCo is distributed separately under Apache-2.0. [Isaac Sim](https://developer.nvidia.com/isaac/sim) · [MuJoCo licence](https://github.com/google-deepmind/mujoco/blob/main/LICENSE) |

## Downloadable scene

The Log 02 release contains an adaptation of DOGWALK art to OpenUSD with additional collision geometry, joint drives, physics materials, a robot and sensors. The ZIP includes the upstream DOGWALK notice in `licences/DOGWALK.md`, the Jackal licence and the MIT licence for the project scripts. Preserve applicable credits and notices and identify modifications when redistributing the scene. The original game pack and simulator runtimes are separate distributions. [Log 02 gate release](https://github.com/RareSense/dogwalk-isaac-sim/releases/tag/log02-gate) The Log 02 gate encounter download adds the story player: the project scripts, a save the released game wrote just before the gate, and the Godot 4.4 runtime with its licence and third-party notices in `runtime/`. It leaves out the DOGWALK game pack and the game's logos; its launcher uses the player's own copy of DOGWALK v1.0.4. [Log 02 gate encounter release](https://github.com/RareSense/dogwalk-isaac-sim/releases/tag/log02-gate-encounter)

DOGWALK (CC) Blender Foundation | studio.blender.org/dogwalk. This project is independent of Blender Studio, Clearpath Robotics and NVIDIA.
