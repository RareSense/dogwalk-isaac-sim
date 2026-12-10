# DOGWALK experiments and measurements

These results describe two recorded experiments using DOGWALK v1.0.4, source revision `34c527e`, NVIDIA Isaac Sim 6.2 and a GeForce RTX 4070 Laptop GPU with 8 GB of memory. Log 01 used an 8.9 kg experimental rover. Log 02 used a 17.0 kg Clearpath Jackal. The tables report individual simulator trials. Numerical precision reflects the stored measurements. Physical parameters for snow, ice and props were estimated. [Log 01 video](../media/dogwalk-log01.mp4) · [Log 02 video](../media/dogwalk-log02.mp4) · [Reproduction guide](reproduction.md)

## Gate obstruction and character response

In the Log 02 story run, the game controlled Pinda (the child) and Chocomel (the dog). The bridge held Pinda at the gate while the parked Jackal obstructed the leaf. After 4.1 s, Jackal drove 2.42 m out of the way, the gate opened to 94°, and the characters continued. In a separate contact trial, the dog approached at 1.6 m/s and displaced Jackal by 0.69 m. Jackal reached 1.64 m/s with a 2.0 m/s speed limit. Character bodies follow game poses and can displace the robot. Contact forces do not change the characters’ trajectories. [Gate sequence](figures/10-log02-gate-rule.jpg) · [Dog contact](figures/11-log02-dog-push.jpg)

The controlled gate trial used a 40 N·m opening torque limit and the same decision rule in both engines. An unlocked gate is passable when the leaf opens at least 60° and the doorway is clear. Below 60°, a leaf moving at less than 2°/s after a 0.5 s grace period counts as blocked. Isaac used the scene’s Jackal and CPU PhysX at 240 Hz. MuJoCo 3.12.0 used a four-wheel chassis with the model’s wheel layout and mass at 500 Hz. [Scenario](../dogwalk/gate_scenario.py) · [Decision rule](../dogwalk/gate_rule.py) · [Recorded comparison](figures/12-log02-two-engines.jpg)

| Condition | Final opening in Isaac | Final opening in MuJoCo | Rule output |
| --- | ---: | ---: | --- |
| Gate latched, robot drives into leaf | 1.00° | 1.01° | Locked |
| Gate unlocked, robot waits and drives through | 90.00° | 90.00° | Passable |
| Gate unlocked, robot parked in swing | 3.74° | 4.34° | Blocked |

The 94° observation belongs to the moving story sequence. The 90° result belongs to the controlled clear trial. Agreement here concerns three gate decisions. The MuJoCo test contains the gate, ground and robot. The two downloadable USD previews keep the robot parked for the duration of each trial. [Gate download](https://github.com/RareSense/dogwalk-isaac-sim/releases/tag/log02-gate)

## Jackal sensing and dynamics

The Jackal model has four driven wheels of radius 0.098 m and track width 0.376 m. Each wheel has a library mass of 0.477 kg. The assigned chassis mass brings the assembly to 17.0 kg. The controller multiplies the track width by 1.5 for skid steering. The Log 02 player used the PhysX projected Gauss–Seidel solver. The tyre material has a friction coefficient of 1.00. The smaller coefficient in each tyre–ground pair governs contact. [Model configuration](../dogwalk/robots.py) · [Mass and materials](../dogwalk/rover_world.py)

During the gate-to-pond route, the system recorded 2,459 frames at 30 Hz, with 640 × 360 colour and depth images, 29 observed semantic classes and 75 lidar rays across 30°. The 29 classes occurred in this recording. The world inventory uses a larger set of labels. [Sensor recording](figures/13-log02-sensors.jpg)

| Test | Conditions | Observation |
| --- | --- | --- |
| Bush | Command 0.50 m/s from 4.12 m centre to centre | Stopped 1.37 m from the plant centre and moved 0.000 m over the next 2.0 s at the reported precision. With the game collider alone, the robot reached 0.77 m from the centre. |
| Rock | Command 0.50 m/s from 3.00 m | Stopped 0.77 m from the centre, with the front camera 0.06 m from the rock. Moved 0.034 m during a further 4.3 s of drive input. |
| Turning on snow | Command 0.80 rad/s for 8.0 s | Reached 0.80 rad/s with the 1.5 track multiplier and PGS. The unscaled controller with TGS reached 0.31 rad/s. Both the controller and solver changed between runs. |
| Braking on snow | Set wheel drives to zero at 1.50 m/s, friction coefficient 0.65 | Stopped in 0.13 m. The ideal sliding-block reference gives 0.18 m. |
| Braking on ice | Same speed, friction coefficient 0.10 | Stopped in 0.94 m. The sliding-block reference gives 1.15 m. |
| Creek | Place the robot in the creek with wheels idle and buoyancy, drag and current enabled | Upward water force was 160 N against a weight of 167 N. The body drifted 0.87 m in 2.9 s before reaching the bank. |

The Log 02 player adds static prisms around the convex footprints of 1,916 bushes, reeds and grass clumps. The characters retain their original movement through foliage. The water model estimates buoyancy and drag from submerged volume and takes current speed from the game’s scrolling texture. Entry from the bank is obstructed by the game’s creek boundary, so the water trial began in the creek. [Vegetation contact](figures/14-log02-bush.jpg) · [Braking](figures/15-log02-braking.jpg) · [Water trial](figures/16-log02-water.jpg)

## Map conversion and physical checks

Log 01 compared the converted scene with the released level. Thirteen source meshes belonging to one shrub were absent from the released level. A ray hit verifies that a shape participates in collision queries. It does not measure how closely the shape matches a physical object. [Matched camera views](figures/01-source-vs-simulation.jpg) · [World inventory](../dogwalk/simulation/world_inventory.py) · [PhysX checks](../dogwalk/simulation/verify_world.py)

| Inventory | Result |
| --- | --- |
| Environment mesh placements | 30,648 matched out of 30,661 |
| Static collision shapes | 3,448 of 3,448 returned a PhysX ray hit |
| Rigid bodies | 107 registered, of which 44 were dynamic and 63 kinematic |
| Joints | Gate hinge, latch, fence plank, shovel, leash limit and four wheel axles |
| Materials and labels | 21 physics materials and 122 semantic classes |

| Test | Setup | Measured | Reference |
| --- | --- | ---: | ---: |
| Sliding block, ice | 1 kg, initial speed 2 m/s, μ = 0.10 | 2.07 m | 2.04 m |
| Sliding block, snow | Same block and speed, μ = 0.65 | 0.31 m | 0.31 m |
| Free fall | Drop from 1.2 m at 9.81 m/s² | 0.48 s | 0.49 s |
| Free fall | Same height at 1.62 m/s² | 1.20 s | 1.22 s |
| Push test | Same rover command against a 1.2 kg cone, 27 kg burnt log and 156 kg fallen log | 1.07 m, 0.01 m and 0.02 m of displacement, respectively | — |
| Gate | Hinge limits and latch travel | −94° to +1° and 59.8 mm | — |
| Loose fence plank | Rotation about the nail | 23.7° | 24.5° target |
| Shovel | Slide travel | 149 mm | 180 mm limit |

Sliding references use `v²/(2μg)` and fall times use `√(2h/g)`. Snow and ice are rigid contact surfaces with estimated coefficients. The agreement tests the implementation of those parameters. In particular, Jackal’s measured braking on snow corresponds to an effective coefficient of 0.91 under the sliding-block formula. Real snow, ice, deformation and tyre behaviour were not measured. [Gate hinge](figures/02-gate-joint.jpg) · [Sliding block](figures/03-friction.jpg) · [Free fall](figures/04-free-fall.jpg) · [Push test](figures/05-push-test.jpg)

## Game behaviour and fidelity

- **Rover and wildlife.** The Log 01 rover produced RGB, metric depth and segmentation at 960 × 540. A downward ray identified the surface and PhysX reported entry into and exit from trigger volumes. In the wildlife experiment the game’s bird controller used the rover’s position as its proximity input. One bird took off at 4.00 m. Three of the 41 birds left during the approach. [Rover camera](figures/06-rover-camera.jpg) · [Wildlife](figures/07-wildlife.jpg)
- **Isaac-rendered story.** The game’s scripts drove the characters, leash, quests and audio while Isaac rendered the scene. The recorded title-to-credits run took 18.5 minutes at approximately 9 frames/s. The edited videos use game time. A completed story route does not establish visual or mechanical fidelity for every scene. [Playthrough](figures/08-native-playthrough.jpg)
- **Game-rendered bridge.** The experimental rover waited for three seconds of forward clearance. Its reading changed from 1.07 m at the closed gate to no return within 8 m after the child opened it. The rover centre finished 0.83 m past the gate. The filmed checkpoint-assisted run delivered all four items. Its Log 01 caption reports 2,939 command–observation pairs. In a separate pond trial, the rover stopped in 2.27 m from 2.20 m/s on ice. [Bridge sequence](figures/09-co-simulation.jpg) · [Log 01, 2:32](https://www.youtube.com/watch?v=8sbeOPTa7UY&t=152s)
- **Acceptance.** The Log 02 workbook contains 64 checks in 11 areas. Of these, 27 passed with evidence for candidate `15fb0def7eb6`. Three further passes were recorded on `d6f38afe982e`. The other outcomes were 28 partial, four blocked and two failed. Log 01 had reported 12 passes. Build identifiers in the workbook identify player packages. [Workbook](DOGWALK-native-gameplay-checklist.xlsx) · [Counting method](../dogwalk/simulation/acceptance/README.md)

## Research context

NitroGen learns game control from gameplay video and inferred player actions. D2E and the work by Zhou et al. investigate how pretraining on desktop or gameplay data affects embodied policies. Unreal Robotics Lab combines Unreal Engine rendering with MuJoCo physics. The question in DOGWALK is whether a physically simulated robot can affect an event while the released game’s character logic runs. The gate provides one measured example. Transfer to other tasks, simulators and physical robots requires separate evaluation.

1. L. Magne et al. (2026). *NitroGen: An Open Foundation Model for Generalist Gaming Agents*. [arXiv:2601.02427](https://arxiv.org/abs/2601.02427)
2. S. Choi et al. (2026). *D2E: Scaling Vision-Action Pretraining on Desktop Data for Transfer to Embodied AI*. ICLR 2026. [arXiv:2510.05684](https://arxiv.org/abs/2510.05684)
3. L. Zhou et al. (2026). *Game-Enhanced Embodied Learning with Event and Foresight Pretraining*. [arXiv:2611.13819](https://arxiv.org/abs/2611.13819)
4. J. Embley-Riches, J. Liu, S. Julier and D. Kanoulas (2025). *Unreal Robotics Lab: A High-Fidelity Robotics Simulator with Advanced Physics and Rendering*. [arXiv:2504.14135](https://arxiv.org/abs/2504.14135)
5. Blender Studio (2025). *DOGWALK*. [Game, assets and licences](https://blenderstudio.itch.io/dogwalk)
