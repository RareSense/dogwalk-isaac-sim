# DOGWALK in Isaac Sim

This project converts the world of Blender Studio’s DOGWALK into an OpenUSD scene and places a wheeled robot in it. In the game-coupled system, the original Godot scripts control the child, dog and quests. NVIDIA Isaac Sim renders the scene and computes contact between the robot and the environment. At the gate, the game reads the simulated hinge angle. If the robot obstructs the gate, the child waits.

## Videos

| Log 01 · From DOGWALK to Isaac Sim | Log 02 · Jackal blocks the gate |
| --- | --- |
| [![Watch Log 01. The released game and Isaac scene at the same camera pose.](docs/figures/01-source-vs-simulation.jpg)](https://www.youtube.com/watch?v=8sbeOPTa7UY) | [![Watch Log 02. The child waits while Jackal obstructs the gate.](docs/figures/10-log02-gate-rule.jpg)](https://www.youtube.com/watch?v=igtO6iUwnVw) |
| Map conversion, collision, joint travel, friction, wildlife and rover sensing. | Jackal contact, braking and sensing, and how a blocked gate changes the story. |
| 4 Dec 2026 · [Watch Log 01 on YouTube](https://www.youtube.com/watch?v=8sbeOPTa7UY) · [MP4](media/dogwalk-log01.mp4) | 10 Dec 2026 · [Watch Log 02 on YouTube](https://www.youtube.com/watch?v=igtO6iUwnVw) · [MP4](media/dogwalk-log02.mp4) |

## Run the gate scene

1. Download **DOGWALK-Log02-Gate.zip** from the release assets and extract the entire folder. [Log 02 gate release](https://github.com/RareSense/dogwalk-isaac-sim/releases/tag/log02-gate)
2. In **Isaac Sim 6.2**, choose **File > Open**, select `Gate-blocked.usda` and press **Play**. The parked Clearpath Jackal stops the gate. For a close view, select `/World/GateCamera` in the viewport.
3. Open `Gate-clear.usda` and press **Play**. The same gate can now swing open. Reopen either file to reset it.

The ZIP contains the converted map, robot and both gate configurations. In a fresh download tested on a Windows RTX 4070 laptop, the gate reached **3.74° with Jackal in its path** and **90.00° with Jackal clear**, after five simulated seconds. These previews run without the game. The sequence in which the child waits and Jackal drives away requires the game bridge. The `log02-gate` tag pins the experiment code used in the video. [Reproduce the gate tests or build the game bridge](docs/reproduction.md)

## Recorded experiments

The Log 01 scene matched **30,648 of 30,661** environment mesh placements, and all **3,448** static collision shapes returned a PhysX ray hit. In Log 02, Isaac and MuJoCo classified all three gate conditions the same way. MuJoCo uses a reduced gate and robot model. The animated dog can push Jackal. Robot contact does not alter the dog’s motion. Snow and ice are rigid surfaces with estimated friction. The published experiments use scripted controllers and do not measure policy transfer. [Methods, measurements and limitations](docs/experiments.md)

## Documentation

| For | Read |
| --- | --- |
| Running the downloadable scene, repeating each gate trial, or rebuilding from game assets | [Reproduction guide](docs/reproduction.md) |
| Checking what matched the original game and how passes were counted | [Acceptance criteria](dogwalk/simulation/acceptance/README.md) · [Checklist workbook](docs/DOGWALK-native-gameplay-checklist.xlsx) |
| Measuring the original game’s motion and rendering | [Reference measurements](dogwalk/simulation/measure/README.md) |
| Interpreting the native scene, wildlife preview, story player or Godot-rendered player | [Scene](dogwalk/simulation/README.txt) · [Wildlife](dogwalk/simulation/live_wildlife/README.txt) · [Native story player](dogwalk/simulation/native-gameplay-readme.txt) · [Godot-rendered player](dogwalk/standalone/README.txt) |

The next release target is the game-coupled gate sequence as a task users can reset and try with their own controller. Planned work includes character responses to robot contact, scored tasks with Gymnasium and Isaac Lab interfaces, and demonstrations recorded with simulator state. Transfer experiments would test a trained policy on held-out routes, in a second game or on a physical robot.

For a reproduction report, include the release tag, simulator version, robot and test condition. [Issue tracker](https://github.com/RareSense/dogwalk-isaac-sim/issues) · [Contact Nimra Noor](https://www.linkedin.com/in/nimra-noor-7b7a53251/)

## Credits and citation

DOGWALK (CC) Blender Foundation | studio.blender.org/dogwalk. The Jackal model is by Clearpath Robotics. Nimra Noor authored the conversion and experiments. The project code is available under MIT. The adapted game assets and robot model retain their respective terms. [Attribution and licences](NOTICE.md) · [Software citation](CITATION.cff)
