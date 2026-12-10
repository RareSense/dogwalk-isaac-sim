"""Play the released story against the full native USD scene in Isaac Sim 6.2."""
import argparse
from collections import deque
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

from PIL import Image, ImageDraw, ImageFont
import numpy as np

# The most released-game ticks (1/60 s each) one presented picture may cover while playing.
MAX_TICKS_PLAY=8
# REF-06: within this distance of the gate (metres from the dog) the review camera watches the gate.
GATE_WATCH_M=12.

class ComparisonClip:
    def __init__(self,output):
        self.output=output
        self.ticks=[]
        self.canvas=Image.new("RGB",(1920,580),"#182025")
        draw=ImageDraw.Draw(self.canvas)
        try:font=ImageFont.truetype("segoeui.ttf",23)
        except OSError:font=ImageFont.load_default()
        for x,title in [(14,"DOGWALK v1.0.4"),(974,"Isaac Sim   |   Native scene")]:
            draw.text((x,5),title,font=font,fill="white")
        self.encoder=subprocess.Popen([shutil.which("ffmpeg") or "ffmpeg","-hide_banner","-loglevel","error","-y",
            "-f","rawvideo","-pixel_format","rgb24","-video_size","1920x580","-framerate","20","-i","pipe:0",
            "-an","-c:v","libx264","-crf","19","-preset","veryfast","-pix_fmt","yuv420p","-movflags","+faststart",
            str(output/"original-and-isaac.mp4")],stdin=subprocess.PIPE)

    def frame(self,tick,original,presented):
        for x,view in [(0,original),(960,presented)]:
            picture=Image.frombytes("RGBA",view[:2],view[2]).convert("RGB")
            picture.thumbnail((960,540),Image.Resampling.LANCZOS)
            self.canvas.paste(picture,(x+(960-picture.width)//2,40+(540-picture.height)//2))
        self.encoder.stdin.write(self.canvas.tobytes())
        self.ticks.append(tick)

    def close(self):
        self.encoder.stdin.close()
        status=self.encoder.wait()
        receipt={"exit":status,"ticks":self.ticks,"fps":20,"clock":"three original 60 Hz physics ticks per image",
                 "audio":"silent side-by-side comparison"}
        (self.output/"comparison.json").write_text(json.dumps(receipt,indent=2))
        return status==0 and len(self.ticks)>1 and all(b-a==3 for a,b in zip(self.ticks,self.ticks[1:]))

class PlayRecording:
    """Record the presented camera and the released game's actual master bus on one wall clock."""
    def __init__(self, output, size, game):
        ffmpeg=shutil.which("ffmpeg")
        if not ffmpeg:raise FileNotFoundError("FFmpeg is required for --record")
        self.ffmpeg,self.output,self.game=ffmpeg,output,game
        self.size=size
        self.video=output/"native-video.mp4"
        self.audio=output/"source-mix.wav"
        self.timing=(output/"presentation.csv").open("w",encoding="ascii")
        self.timing.write("source_tick,wall_seconds\n")
        self.log=(output/"recording.log").open("wb")
        self.encoder=subprocess.Popen([ffmpeg,"-hide_banner","-loglevel","warning","-y",
            "-use_wallclock_as_timestamps","1","-f","rawvideo","-pixel_format","rgba",
            "-video_size",f"{size[0]}x{size[1]}","-framerate","60","-i","pipe:0",
            "-vf","setpts=PTS-STARTPTS","-fps_mode","vfr","-c:v","libx264","-preset","veryfast",
            "-crf","22","-pix_fmt","yuv420p",str(self.video)],stdin=subprocess.PIPE,stderr=self.log)
        self.started=time.monotonic()
        self.mixer=game.record_mix().result()
        self.frames=0

    def frame(self, image, tick):
        if image[:2]!=self.size:raise ValueError("Recording dimensions changed during the walking check")
        self.timing.write(f"{tick},{time.monotonic()-self.started:.6f}\n")
        self.encoder.stdin.write(image[2])
        self.frames+=1

    def close(self):
        audio=self.game.record_mix(self.audio).result()
        seconds=time.monotonic()-self.started
        self.encoder.stdin.close()
        status=self.encoder.wait()
        self.timing.close()
        self.log.close()
        result={"frames":self.frames,"wall_seconds":seconds,"size":self.size,"mixer":self.mixer,
                "audio":audio,"video_exit":status,"muxed":False}
        if status==0 and audio and audio.get("saved") and audio.get("seconds",0)>0:
            result["muxed"]=subprocess.run([self.ffmpeg,"-hide_banner","-loglevel","error","-y",
                "-i",str(self.video),"-i",str(self.audio),"-map","0:v","-map","1:a",
                "-c:v","copy","-c:a","aac","-movflags","+faststart",str(self.output/"native-gameplay.mp4")]).returncode==0
        (self.output/"recording.json").write_text(json.dumps(result,indent=2))
        return result

def clear_eye(target,eye,margin=.3,skip=1.2):
    """The review camera's eye pulled in front of the first collider between it and its target, as a game camera
    does (ref06-story-4, tick 13578: the fixed offset put the eye inside scenery and the second view saw black).
    The ray starts `skip` metres out, past the characters' own colliders around the target."""
    from omni.physx import get_physx_scene_query_interface
    offset=eye-target
    length=offset.GetLength()
    if length<=skip:return eye
    direction=offset/length
    hit=get_physx_scene_query_interface().raycast_closest(tuple(target+direction*skip),tuple(direction),length-skip)
    if not hit or not hit.get("hit"):return eye
    return target+direction*max(skip,skip+hit["distance"]-margin)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",choices=["east","west","mouse","story-route","alternate","camera","mouse-curve","contacts"],
                        help="camera: pan with the released keys, reverse and cross a camera magnet zone (LOOK-03); "
                             "mouse-curve: steering response to panel mouse moves of every size (UI-03); "
                             "contacts: where the characters are blocked, release versus PhysX, map-wide (MAP-03)")
    parser.add_argument("--output",type=Path)
    parser.add_argument("--headless",action="store_true")
    parser.add_argument("--record",action="store_true",help="Record presented video, game mix and frame timing during a check")
    parser.add_argument("--film-robot",action="store_true",
                        help="With --robot and a check: film the robot for the update video (robot_film.py): a camera "
                             "following it (film-robot.mp4), its own camera and depth (robot-camera.mp4, robot-depth.mp4) and "
                             "the player's picture (game-view.mp4), one frame per picture at game speed, with each frame's "
                             "game tick and measurements in film.jsonl")
    parser.add_argument("--stop-after",type=float,metavar="SECONDS",
                        help="End the run once the game clock passes SECONDS (a filmed shot that needs only part of a "
                             "route); the walking test then counts as unfinished")
    parser.add_argument("--film-view",choices=["follow","fixed"],default="follow",
                        help="With --film-robot: the filming camera follows the robot, or stays where it first stood "
                             "(for turns on the spot)")
    parser.add_argument("--film-from",type=float,default=0.0,metavar="SECONDS",
                        help="With --film-robot: play the check as usual (3 ticks a picture, no filming camera) until the "
                             "game clock reaches SECONDS, then film; a shot late in the story renders about half as long")
    parser.add_argument("--film-path",type=Path,metavar="FILE",
                        help="With --film-robot: the filming camera makes a scripted move instead of following "
                             "(robot_film.CameraPath: JSON keys of game time, eye and target)")
    parser.add_argument("--film-offset",metavar="BACK,SIDE,UP",
                        help="With --film-robot: where the filming camera sits, in metres behind, to the left of and "
                             "above the robot (default 2.6,0.8,1.4; robot_film.FollowCamera.OFFSET)")
    parser.add_argument("--film-ticks",type=int,default=2,
                        help="With --film-robot: game ticks per picture, so the films run at 60 / ticks frames a second")
    parser.add_argument("--compare-seconds",type=float,nargs=2,metavar=("START","END"),
                        help="Capture both renderers at every matching tick in this game-time interval")
    parser.add_argument("--profile",action="store_true",help="Write per-frame stage timings to profile.csv in the output folder")
    parser.add_argument("--present",choices=["gpu","cpu"],default="gpu",
                        help="How the game panel gets its picture: composed on the GPU and shown from GPU memory "
                             "(default), or read back and composed on the CPU. Headless checks always use the CPU.")
    parser.add_argument("--pipeline",action="store_true",
                        help="Run the released game's next step while Isaac updates and renders the current one "
                             "(one frame more input delay; frames that need a same-tick release picture are not overlapped). "
                             "Always on when playing; checks use it only when asked")
    parser.add_argument("--no-pipeline",action="store_true",help="Play without overlapping the game step")
    parser.add_argument("--second-view-ids",action="store_true",
                        help="Checks: also segment the second (review) camera's picture by object, to record which "
                             "characters, props and the gate it shows at each story transition (REF-06). Costs GPU "
                             "time on every frame, so profiles leave it off")
    parser.add_argument("--collision-roles",choices=["built","release"],default="release",
                        help="Static colliders corrected at load to the release's collision roles (default; "
                             "collision_roles.py with data/collision-roles.json: visual meshes stop colliding, rock "
                             "primitives come back, bushes are solid, every collider carries its release layer; "
                             "contacts-4 agreement 98.8%% Pinda, 98.1%% dog), or as the scene was built")
    parser.add_argument("--realtime",action="store_true",
                        help="Checks: keep the released game at real-time speed as in play (up to MAX_TICKS_PLAY ticks "
                             "per picture, with --pipeline implied) instead of exactly 3 ticks per picture. For "
                             "recordings that show how play feels; not with --compare-seconds")
    parser.add_argument("--cutaway",choices=["dynamic","static","off","material"],default="dynamic",
                        help="The released foreground cut-away: dynamic (player_camera_fade.py, a second render pass "
                             "with near art changed in batches; each change stalls the renderer about 0.8 s), static (all "
                             "fade art for good; tripped the Windows GPU timeout once, not for use), off (near trees stay "
                             "solid, no stalls) or material (paper_materials.py: the paper materials cut themselves from a "
                             "shared camera texture, with shadow copies; one render pass and no scene changes; implies "
                             "--paper-materials release)")
    parser.add_argument("--setting",action="append",default=[],metavar="KEY=VALUE",
                        help="A Kit setting to change before the stage loads, for example /rtx/rendermode=RaytracedLighting "
                             "(value read as JSON when it parses, else as text); repeat for more. Recorded in the result")
    parser.add_argument("--scene",type=Path,
                        help="Another native scene folder in place of DOGWALK-Simulation, for example one built with "
                             "the Jackal (rover_world.py --robot jackal); robots.on_stage reads which robot it carries")
    parser.add_argument("--physical-gate",action="store_true",
                        help="The gate leaf becomes a hinged rigid body the game only latches or unlocks, so a robot can "
                             "block it (gate_mechanism.py); its angle is logged")
    parser.add_argument("--robot",action="store_true",
                        help="Keep the scene's robot live in the game's world (native_robot.py): PhysX drives it, the "
                             "game's bodies push it, and Isaac renders its own camera (saved with the check frames)")
    parser.add_argument("--robot-start",metavar="X,Y,Z,YAW",
                        help="With --robot: put the robot's wheel axle at stage X, Y, Z (metres; a little high is safe, "
                             "it drops) facing YAW degrees (0 = +x), before physics starts. Write --robot-start=X,Y,Z,YAW "
                             "when X is negative, or the value reads as an option. `gate-swing`: inside the gate leaf's "
                             "swing, as the gate experiment's blocked case (robot_runtime.place_in_gate_swing)")
    parser.add_argument("--bush-outlines",action=argparse.BooleanOptionalAction,default=True,
                        help="With --robot: every plant (bushes, reeds, grass clumps) also stops the robot where its art "
                             "begins (robot_vegetation.py: a static upright prism over the art's convex footprint, seen "
                             "from above). The release's own bush collider is a small "
                             "shape inside the foliage, so a robot drove 2 m into the leaves; the characters are kinematic "
                             "and keep the release's colliders")
    parser.add_argument("--physx-solver",choices=["PGS","TGS"],
                        help="With --robot: the PhysX scene's solver (default PGS, native_robot.ROBOT_SOLVER: with TGS the "
                             "robot's skid steering turned at 40%% of its command where Coulomb friction gives 67%%)")
    parser.add_argument("--controller-multiplier",type=float,metavar="M",
                        help="With --robot: drive with this wheel separation multiplier instead of the robot's own "
                             "(robots.Robot: the Jackal's is Clearpath's 1.5; 1 drives the wheels as a plain "
                             "differential drive, as before 12-09)")
    parser.add_argument("--lidar-lines",action=argparse.BooleanOptionalAction,default=False,
                        help="With --robot: draw the lidar's rays (the Isaac library Jackal's PhysX lidar drawing, a "
                             "coloured fan in every camera). Off by default, as the real sensor's infrared beam is "
                             "invisible; the lidar scans either way (native_robot.lidar_drawing)")
    parser.add_argument("--water",action="store_true",
                        help="With --robot: the creek's water acts on the robot (water_physics.py: buoyancy, drag and the "
                             "current the release's creek texture shows). The creek's visible bed and banks "
                             "collide and the support surface opens over it (creek_floor), so a body in the creek is in the "
                             "water; the game's invisible creek box still keeps bodies from driving in from the banks")
    parser.add_argument("--robot-route",type=Path,
                        help="With --robot: JSON legs [{seconds, forward_m_s, turn_rad_s}] driven on the game's clock "
                             "(default: standing still). `gate-blocking`, with --physical-gate: the robot in the log 02 "
                             "video, the same as --controller controllers/gate_blocker.py")
    parser.add_argument("--controller",type=Path,metavar="FILE",
                        help="With --robot: drive the robot with your own controller, a Python file with make_controller() "
                             "(robot_control.py describes what it is given each step and what it answers; "
                             "controllers/gate_blocker.py is the robot in the log 02 video)")
    parser.add_argument("--encounter",action="store_true",
                        help="Play the gate scene of the log 02 video (gate_encounter.py): Continue loads a checkpoint "
                             "the release saved just before the gate, Chocomel walks on, Pinda opens the gate, and the "
                             "Jackal, starting in the gate's swing as in the video, can hold it. Sets --robot, "
                             "--physical-gate and --robot-start gate-swing. Drive with the robot keys (--robot-keys, the "
                             "default; R goes back to the checkpoint) or with a --controller. Every attempt is a line "
                             "of OUTPUT/encounter.jsonl")
    parser.add_argument("--dog",choices=["walk","player"],default="walk",
                        help="With --encounter: the walking test walks Chocomel (walk), or you play him with the game's "
                             "own controls and press Continue yourself (player)")
    parser.add_argument("--attempts",type=int,metavar="N",
                        help="With --encounter and a --controller: stop after N attempts, back at the checkpoint after each")
    parser.add_argument("--attempt-seconds",type=float,default=None,metavar="S",
                        help="With --encounter: an attempt ends after S game seconds if the walk has not gone on through "
                             "the gate by then (default: gate_encounter.TIME_LIMIT_S)")
    parser.add_argument("--save-gate-checkpoint",type=int,metavar="N",
                        help="With --check story-route: once the dog reaches gate trail point N, save the game as the "
                             "release does and stop. OUTPUT/saves/savegame_0.save is the encounter's checkpoint "
                             "(simulation/gate-checkpoint.save was made with N=6)")
    parser.add_argument("--robot-keys",action="store_true",
                        help="With --robot: drive the robot by hand in the player's panel and save takes for robot "
                             "learning (robot_teleop.py: I/K forward and back, J/L turn, V view behind the robot, R back "
                             "to the start, N start a take, M end it as a success, B as a failure, X throw it away). "
                             "The released game never sees those keys")
    parser.add_argument("--robot-keys-script",type=Path,metavar="FILE",
                        help="With --robot-keys: JSON key events [{t: game seconds, key, pressed}] played as if typed "
                             "(robot_teleop.ScriptedKeys; tests without a keyboard, and the only keys when --headless)")
    parser.add_argument("--takes",type=Path,metavar="DIR",
                        help="With --robot-keys: the folder takes are saved in (default: OUTPUT/takes)")
    parser.add_argument("--task",default="drive freely",
                        help="With --robot-keys: the task each take attempts, saved with it")
    parser.add_argument("--take-ticks",type=int,default=3,metavar="N",
                        help="With --robot-keys: game ticks per recorded step (default 3: 20 steps a second). While a "
                             "take records, every picture advances exactly N ticks, so all steps are the same length")
    # The default look is the release's (12-08): over the 18 camera-acceptance views, whole-frame error against the
    # release fell from 27.6 (built) to 23.1 with the release's paper and details and 22.9 with its darkening (look
    # studies b, j, k). In the player (look-east-release-1) it renders without errors, GPU and CPU pictures agree, and
    # it costs about 27 ms of GPU time per frame (123.6 against 96.4 ms median on the RTX laptop).
    parser.add_argument("--negative-lights",action=argparse.BooleanOptionalAction,default=True,
                        help="With --paper-materials release(-plain): scale the paper's diffuse colour by the share of "
                             "light the release's 87 always-on negative spot lights leave (mdl/release_darkening.mdl), "
                             "since RTX cannot render negative lights (default on)")
    parser.add_argument("--paper-materials",choices=["built","release","release-plain"],default="release",
                        help="The paper art's materials as built (RTX's UsdPreviewSurface), or the release's paper "
                             "material (paper_materials.py with mdl/paper.mdl: the print as built, with the release's "
                             "back faces, specular, linear tint, roughness, normal and roughness textures, torn edges, "
                             "emission, cut-paper edges, paper wear and vertex alpha). release-plain adds only the back "
                             "faces and the specular")
    parser.add_argument("--skip-updates",default="",metavar="GROUPS",
                        help="Profiling only: leave out the per-frame update of these groups (comma-separated: "
                             "characters, wildlife) to measure what each costs the render. The picture is then wrong")
    parser.add_argument("--fabric-wildlife",action="store_true",
                        help="Set the animals' part transforms in Fabric (usdrt) instead of USD (FINAL-03 trial: about 250 "
                             "of 530 USD changes a frame); their root positions stay in USD")
    parser.add_argument("--no-overlap",action="store_true",
                        help="Compose and present each picture right after Kit renders it, instead of after the next "
                             "frame's game step and stage update (which overlap the GPU's work on it by default)")
    parser.add_argument("--kit-viewport",choices=["render","still"],default="still",
                        help="Whether Kit's own viewport behind the game panel keeps rendering the player camera. "
                             "The panel's picture has its own render product, so by default the viewport stays still: "
                             "that saved about 12 ms of GPU time per frame on the RTX laptop (profile run g)")
    parser.add_argument("--grade",choices=["rtx","release"],default="release",
                        help="Tone mapping of the 3D picture: RTX's own (rtx), or the release's AgX and colour-correction "
                             "texture applied to RTX's linear colour (release; picture_compose.ReleaseGrade from "
                             "data/release-grade.json: the exposure fitted against the release, and whether its fog is added)")
    # The release's sky shows in reflections by default (12-09: look study o 22.93 -> 22.27 over 18 views; in the
    # player, look-east-sky-1, every shared moment closer to the release at no measurable cost).
    parser.add_argument("--sky",choices=["built","release","release-reflections"],default="release-reflections",
                        help="The dome light as built (one flat colour), or the release's own sky (release_sky.py: its "
                             "procedural sky with clouds and the lights' halos, from data/release-sky.hdr made with RTX's "
                             "measured dome mapping, at the measured intensity in data/release-sky-check.json). "
                             "release-reflections: the built dome still lights the scene and the release's sky shows only "
                             "in reflections (the creek and the pond)")
    parser.add_argument("--fxaa",action=argparse.BooleanOptionalAction,default=None,
                        help="With --grade release: the release's FXAA (release_fxaa.py) wherever the game has it on "
                             "(settings.gd ss_aa, on by default). Default: data/release-grade.json's \"fxaa\"")
    parser.add_argument("--sky-shadows",action=argparse.BooleanOptionalAction,default=True,
                        help="Whether the sky dome casts shadows. --no-sky-shadows lights with the sky as the release "
                             "does, as ambient that nothing occludes (world.tscn turns on neither SSAO nor SDFGI; "
                             "release_sky.unshadow_sky); a LOOK-02 trial until look studies decide")
    args=parser.parse_args()
    folder=Path(__file__).resolve().parents[1]
    if args.robot_route is not None and str(args.robot_route)=="gate-blocking":
        args.controller,args.robot_route=folder/"controllers"/"gate_blocker.py",None   # the robot in the log 02 video
    if args.encounter:
        if args.check:parser.error("--encounter is play, not a walking check")
        args.robot=args.physical_gate=True
        args.robot_keys=args.robot_keys or not args.controller
        args.robot_start=args.robot_start or "gate-swing"
        if args.task=="drive freely":args.task="gate encounter"
    elif args.attempts is not None or args.attempt_seconds is not None or args.dog!="walk":
        parser.error("--attempts, --attempt-seconds and --dog go with --encounter")
    if args.controller and not args.robot:parser.error("--controller requires --robot")
    if args.controller and (args.robot_keys or args.robot_route):
        parser.error("--controller, --robot-keys and --robot-route each drive the robot; choose one")
    if args.attempts is not None and (not args.controller or args.attempts<1):
        parser.error("--attempts takes a positive number and goes with a --controller")
    if args.save_gate_checkpoint is not None and args.check!="story-route":
        parser.error("--save-gate-checkpoint goes with --check story-route")
    if args.robot_keys and not args.robot:parser.error("--robot-keys requires --robot")
    if args.robot_keys and args.robot_route:parser.error("--robot-keys and --robot-route both drive the robot; choose one")
    if args.robot_keys and args.headless and not args.robot_keys_script:
        parser.error("--robot-keys with --headless needs --robot-keys-script (there is no panel to type in)")
    if (args.robot_keys_script or args.takes) and not args.robot_keys:
        parser.error("--robot-keys-script and --takes go with --robot-keys")
    if not 1<=args.take_ticks<=12:parser.error("--take-ticks must be 1 to 12")
    if args.headless and not (args.check or args.encounter):parser.error("--headless requires a walking check or --encounter")
    if args.record and not args.check:parser.error("--record requires a walking check")
    if args.film_robot and not (args.robot and args.check):parser.error("--film-robot requires --robot and a walking check")
    if args.film_offset:
        try:
            if len([float(v) for v in args.film_offset.split(",")])!=3:raise ValueError
        except ValueError:
            parser.error("--film-offset takes three numbers: BACK,SIDE,UP")
    if args.compare_seconds and (not args.check or not 0<=args.compare_seconds[0]<args.compare_seconds[1]):
        parser.error("--compare-seconds needs a walking check and an increasing time interval")
    if args.realtime and (not args.check or args.compare_seconds):
        parser.error("--realtime is for walking checks without --compare-seconds (the side-by-side clip needs 3 ticks per picture)")
    if args.sky!="built":
        # Before Kit starts: the release sky's texture and calibration come from the RTX (check_release_sky.py).
        sys.path.insert(0,str(folder))
        from simulation.release_sky import missing_sky_files
        if problem:=missing_sky_files(folder/"data"):parser.error(f"--sky {args.sky}: "+problem)
    scene_folder=args.scene.resolve() if args.scene else folder/"DOGWALK-Simulation"
    if not (scene_folder/"pond-preview/DOGWALK-World.usda").is_file():parser.error(f"no scene at {scene_folder}")
    scene=scene_folder/"pond-preview/DOGWALK-World.usda"
    manifest=json.loads((folder/"candidate.json").read_text(encoding="utf-8"))
    data_dir=Path(os.environ.get("LOCALAPPDATA",str(Path.home())))/"RareSense"/"DOGWALK"
    data_dir.mkdir(parents=True,exist_ok=True)
    output=args.output or (Path(tempfile.mkdtemp(prefix="walk-",dir=data_dir)) if args.check else data_dir/"player")
    output=output.resolve()
    output.mkdir(parents=True,exist_ok=True)
    if args.check and any(output.iterdir()):
        raise FileExistsError(f"Choose an empty output folder for the new test: {output}")
    sys.path.insert(0,str(folder))
    sys.path.insert(0,str(folder/"host"))
    from engine import Game
    from simulation.frame_profile import FrameProfile
    from simulation.picture_compose import InterfaceBackground, ReleaseGrade, composite
    from simulation.render_settings import current as render_settings
    profile=FrameProfile(output/"profile.csv") if args.profile else FrameProfile.disabled()
    # --grade release: the release's own grade (and fog) for the CPU picture and the GPU presenter.
    grade=ReleaseGrade.load(folder/"data") if args.grade=="release" else None
    if grade is not None and args.fxaa is not None:
        from dataclasses import replace
        grade=replace(grade,fxaa=args.fxaa)
    # The player camera's colour: RTX's tone-mapped picture, or its linear colour for the release's grade.
    color_name="HdrColor" if grade else "rgb"
    sys.argv=sys.argv[:1]
    from isaacsim import SimulationApp
    # The render mode is Isaac Sim's `renderer` option: set later, /rtx/rendermode reverted to RealTimePathTracing
    # once the stage had opened, with /rtx-defaults/rendermode set too (profile-east-n, -o and -p, 12-08).
    render_mode=next((item.split("=",1)[1] for item in args.setting if item.split("=",1)[0]=="/rtx/rendermode"),None)
    app=SimulationApp({"headless":args.headless,"create_new_stage":False,"sync_loads":False,"multi_gpu":False,
                       "width":960,"height":540,"window_width":1440,"window_height":900,
                       **({"renderer":render_mode} if render_mode else {}),
                       "extra_args":["--/app/settings/persistent=false","--/renderer/scenePartitioning/enabled=true"]})
    def apply_settings():
        # Opening a stage resets every /rtx/ setting to its /rtx-defaults/ value (Isaac Sim's default render mode
        # is RealTimePathTracing), and the stage finishes loading asynchronously: profile-east-n and -o asked for
        # RaytracedLighting and still rendered path traced. So an /rtx/ setting is also made the default.
        # native-result.json records the render mode once the world runs and at the end.
        import carb
        for item in args.setting:
            key,text=item.split("=",1)
            try:value=json.loads(text)
            except json.JSONDecodeError:value=text
            carb.settings.get_settings().set(key,value)
            if key.startswith("/rtx/"):carb.settings.get_settings().set("/rtx-defaults/"+key[len("/rtx/"):],value)
    if args.setting:apply_settings()

    def use_render_mode(product):
        """Kit gives every render product its own render mode, the `omni:rtx:rendermode` attribute on its prim, and
        that wins over /rtx/rendermode (omni.kit.capture.viewport saves both). profile-east-n to -q asked for
        RaytracedLighting through the setting, /rtx-defaults and SimulationApp's option, and still path traced."""
        if not render_mode:
            return
        from pxr import Sdf
        prim=omni.usd.get_context().get_stage().GetPrimAtPath(product.path)
        attribute=prim.GetAttribute("omni:rtx:rendermode")
        if not attribute.IsValid():
            attribute=prim.CreateAttribute("omni:rtx:rendermode",Sdf.ValueTypeNames.Token)
        attribute.Set(render_mode)

    game=panel=product=world=rgb=depth=log=recorder=clip=fade=changes_log=gpu=rtx_picture=film=None
    interface_background,ui_background=InterfaceBackground(),None
    physx_solver=bush_outlines=None
    use_gpu=args.present=="gpu" and not args.headless
    # Annotators deliver to the GPU for GPU presentation; CPU readback is then needed only for logged,
    # recorded or compared frames.
    device="cuda:0" if use_gpu else "cpu"
    gpu_checks=gpu_mismatches=0
    clip_complete=False
    observer_product=observer_rgb=observer_depth=observer_ids=None
    driver=robot_camera=route=game_clock=water=rendermode_at_start=None
    # --robot-keys (robot_teleop.py): the panel's robot keys, optional scripted keys, the takes, the session that acts
    # on the keys (view, reset, takes) and the reset (native_robot.RobotReset). The keys exist before the panel does.
    robot_keys=robot_script=takes=robot_session=robot_home=None
    if args.robot_keys:
        from simulation.robot_teleop import RobotKeys,ScriptedKeys
        robot_keys=RobotKeys()
        robot_script=ScriptedKeys.load(args.robot_keys_script) if args.robot_keys_script else None
    # Option (b): the gate as Isaac measures it (sent to the game each step) and the game's answer.
    gate_physical=gate_hold=gate_angle=None
    # --controller (robot_control.py): the controller, its lidar, the last observation it was given, and whether it
    # still waits for its first reset (without --encounter, at the first observation).
    controller=controller_lidar=observation=None
    controller_fresh=True
    # --encounter (gate_encounter.py): the attempts, the robot's contacts with the characters, the leaf's shut pose.
    encounter=character_contacts=leaf_home=None
    code=1
    try:
        import omni.usd
        import omni.timeline
        import omni.replicator.core as rep
        from pxr import Gf, Usd, UsdGeom, UsdPhysics
        from omni.kit.viewport.utility import get_active_viewport
        from simulation.native_gameplay import NativeGameplay
        from simulation.native_effects import LOGO_TEXTURES
        from simulation.camera_follow import FollowRecord, follow_error
        from simulation.world_follow import WorldFollowRecord, objects_in_view
        from isaac_objects import ITEMS
        from simulation.player_camera_fade import FadeArt, NoFade, PlayerCameraFade
        ctx=omni.usd.get_context()
        ctx.disable_save_to_recent_files()
        if not ctx.open_stage(str(scene)): raise RuntimeError(f"Unable to open {scene}")
        stage=ctx.get_stage()
        if args.setting:apply_settings()
        stage.SetEditTarget(stage.GetSessionLayer())
        if args.robot:
            # The robot's PhysX solver, first thing after opening, as turn_trial.py does: once anything has loaded
            # physics PhysX keeps the scene it built, and a solver set later never reaches it (film-turn-after-1 set
            # it before GameClock, film-water-2 before the world's set-up: both logged "added to a TGS scene").
            from simulation.native_robot import ROBOT_SOLVER,use_solver
            physx_solver=args.physx_solver or ROBOT_SOLVER
            print("DOGWALK physics solver",json.dumps({"solver":physx_solver,"scene_had":use_solver(stage,physx_solver)}),
                  flush=True)
            if args.bush_outlines:
                import robots as _robots
                from simulation.robot_vegetation import add_bush_outlines
                # The release hides loose props inside bushes (FallenLog_03, _06, _07 in footprints); footprints shoving
                # them stalled film-bush-9, so each footprint spares the props in it (filtered pairs), not the robot.
                bush_outlines=add_bush_outlines(stage,robot_root=_robots.ROOT)
                print("DOGWALK bush outlines",len(bush_outlines),"props spared",
                      sum(len(b["spared"]) for b in bush_outlines),flush=True)
        # Before the first render, so RTX loads the switchable cut-away art once (player_camera_fade.py).
        fade_art=None if args.cutaway in ("off","material") else FadeArt(stage,folder/"data/camera-fade.json",args.cutaway)
        paper=None
        if args.cutaway=="material" or args.paper_materials!="built":
            # Before the first render, so RTX compiles the converted materials once (paper_materials.py).
            from simulation.paper_materials import CameraTexture, MaterialFade, PaperMaterials
            cut_away=args.cutaway=="material"
            details=args.paper_materials!="release-plain"
            # The cut-away and the release's cut-paper edges (fake_depth) read the player camera from one texture.
            paper=PaperMaterials(stage,folder/"data",shadow_copies=cut_away,cut_away=cut_away,
                                 camera_texture=CameraTexture() if cut_away or details else None,details=details,
                                 negative_lights=args.negative_lights)
            print("DOGWALK paper materials",len(paper.shaders),"converted,",len(paper.fade_shaders),"with the cut-away,",
                  paper.shadow_copies,"shadow copies,",paper.vertex_colours,"meshes with vertex colours (",
                  paper.vertex_colour_mismatches,"skipped)",flush=True)
        sky=None
        if args.sky!="built":
            # LOOK-02: the release lights shadows and fills reflections with its sky (release_sky.py);
            # release-reflections keeps the built dome's light and shows the release's sky only in reflections.
            from simulation.release_sky import put_on_dome
            sky=put_on_dome(stage,folder/"data",reflections_only=args.sky=="release-reflections")
            print("DOGWALK release sky",json.dumps(sky),flush=True)
        if not args.sky_shadows:
            from simulation.release_sky import unshadow_sky
            print("DOGWALK sky domes without shadows",unshadow_sky(stage),flush=True)
        collision_roles=None
        if args.collision_roles=="release":
            # Before physics starts: the asset layers' colliders get the release's roles (MAP-03).
            from simulation.collision_roles import apply as apply_collision_roles
            collision_roles=apply_collision_roles(stage,folder/"data/collision-roles.json")
            print("DOGWALK collision roles",json.dumps(collision_roles),flush=True)
        if args.profile:
            from simulation.stage_changes import StageChanges
            changes_log=StageChanges(stage,profile,output/"resyncs.log")
        timeline=omni.timeline.get_timeline_interface()
        inputs=deque()
        if args.check:
            observer=UsdGeom.Camera.Define(stage,"/World/Gameplay/ReviewCamera")
            observer.CreateHorizontalApertureAttr(36.)
            observer.CreateVerticalApertureAttr(20.25)
            observer.CreateFocalLengthAttr(30.)
            observer.CreateClippingRangeAttr(Gf.Vec2f(.05,160.))
            observer_pose=observer.AddTransformOp()
            gate_centre=None
            observer_product=rep.create.render_product(str(observer.GetPath()),(640,360))
            use_render_mode(observer_product)
            observer_rgb=rep.AnnotatorRegistry.get_annotator("rgb")
            observer_depth=rep.AnnotatorRegistry.get_annotator("distance_to_image_plane")
            observer_rgb.attach(observer_product)
            observer_depth.attach(observer_product)
            if args.second_view_ids:
                # REF-06: which stage objects the second view shows at each story transition. Segmentation
                # renders every frame, so it is only attached when asked for (profiles stay comparable).
                observer_ids=rep.AnnotatorRegistry.get_annotator("instance_id_segmentation",init_params={"colorize":False})
                observer_ids.attach(observer_product)
        if not args.headless:
            from panel import GamePanel

            def route_input(event):
                """--robot-keys: the robot's keys go to robot_teleop.RobotKeys, everything else to the game."""
                if not robot_keys.take(event):inputs.append(event)

            panel=GamePanel(route_input if robot_keys else inputs.append,capture_pointer=True)
            viewport=get_active_viewport()
            if viewport:
                viewport.camera_path="/World/SceneCamera"
                viewport.updates_enabled=args.kit_viewport=="render"
        rgb=rep.AnnotatorRegistry.get_annotator(color_name,device=device)
        depth=rep.AnnotatorRegistry.get_annotator("distance_to_image_plane",device=device)
        if use_gpu:
            from simulation.gpu_present import GpuPresenter, matches_cpu
        render_size=None
        game=Game(folder,output,check=args.check or "",native=True,
                  walk="gate-encounter" if args.encounter and args.dog=="walk" else None,
                  walk_save_at=args.save_gate_checkpoint)
        if args.encounter:
            # Before the release reaches its title: Continue must find the checkpoint.
            from simulation.gate_encounter import TIME_LIMIT_S,Encounter
            encounter=Encounter(game,output,limit_s=args.attempt_seconds or TIME_LIMIT_S,attempts=args.attempts,
                                tags={"session":time.strftime("%Y-%m-%dT%H:%M:%S"),"start":args.robot_start,
                                      "driver":args.controller.name if args.controller else "keys","dog":args.dog},
                                log=lambda line:print(line,flush=True))
        pid=game.started.result()
        if pid!=os.getpid(): raise RuntimeError("The native game host is outside the Isaac process")
        if args.check: log=(output/"native.jsonl").open("w",encoding="utf-8")
        camera_follow=FollowRecord()
        world_follow=WorldFollowRecord()
        tick=0
        last_write=-60
        from_game_pause=False
        measured_depth=False
        observed_depth=False
        deadline=time.monotonic()
        previous=None
        # True when the previous iteration already ran app.update() after applying its state. That
        # render also pumped the UI, input and timeline, so the next iteration need not update again.
        app_pumped=False
        # Playing, the game's next step overlaps Isaac's render, and one picture may cover up to MAX_TICKS_PLAY
        # game ticks, so the game keeps real-time speed down to 7.5 pictures a second instead of slowing
        # down (at most 3 ticks a picture made it run at about 44% speed at 9 pictures a second). Without the
        # overlap, extra ticks would lengthen the very frames they catch up for. Checks advance exactly 3
        # ticks a picture (game time then runs slower than the wall clock), unless --realtime, and so does a
        # --controller: each of its steps is 3 game ticks however long the picture takes.
        paced=not (args.check or args.controller) or args.realtime
        pipeline=args.pipeline or args.realtime or (not args.check and not args.no_pipeline)
        max_ticks=MAX_TICKS_PLAY if pipeline else 3
        # A game step already running on the game thread (--pipeline): (future, ticks it advances).
        pending=None
        # A rendered picture still to compose and present (FINAL-03 overlap): the next frame's game step and stage
        # update run while the GPU renders it. Run it before Kit updates again or the render product changes.
        deferred=None

        def controller_observation(frame,start_tick):
            """What a --controller is given this step (robot_control.py); None until the robot's body exists."""
            pose=robot_pose(driver.robot)
            if not pose["position"]:return None
            camera=robot_camera.read() if wants_camera else None
            ranges=controller_lidar.scan() if controller_lidar else None
            actors={name:[round(float(v),4) for v in world.actor_roots[actor].GetAttribute("xformOp:translate").Get()]
                    for actor,name in (("Child","pinda"),("Dog","chocomel"))}
            return robot_control.observation((frame["tick"]-start_tick)/60.,pose,driver.command,clearance_ahead(driver.robot),
                                             clearance_ahead(driver.robot,backwards=True),
                                             None if ranges is None else (controller_lidar.azimuth,ranges),
                                             None if camera is None or camera[0] is None else camera,
                                             gate_physical,bool(gate_hold),frame["world"].get("gate_beat",""),actors)

        def start_step():
            """Start the released game's next step if it is due. Returns (future, ticks) or None."""
            nonlocal deadline
            now=time.monotonic()
            if paced and now<deadline:return None
            filming=args.film_robot and (film is not None or (args.film_from<=0 and world is None))
            if takes is not None and takes.active:ticks=args.take_ticks   # equal steps; slow motion if need be
            elif paced:ticks=min(max_ticks,max(1,int((now-deadline)*60)+1))
            else:ticks=args.film_ticks if filming else 3
            deadline=max(now-.1,deadline)+ticks/60.
            step=game.advance(tick,ticks,list(inputs),None,True,tick%15<ticks,gate=gate_physical,measure=args.profile)
            inputs.clear()
            return step,ticks

        while app.is_running():
            if args.stop_after is not None and tick/60.>args.stop_after:
                print(f"DOGWALK native player: game time passed --stop-after {args.stop_after:g} s; stopping",flush=True)
                break
            if encounter and encounter.done:
                print("DOGWALK encounter: all",len(encounter.finished),"attempts have ended; stopping",flush=True)
                code=0
                break
            if ctx.get_stage_id() and ctx.get_stage()!=stage:
                print("DOGWALK native player: the stage was replaced; stopping",flush=True)
                break
            with profile.stage("kit_update"):
                if (not args.headless or world is None) and not app_pumped:
                    if deferred:deferred();deferred=None
                    app.update()
            app_pumped=False
            with profile.stage("input"):
                if panel: panel.poll_mouse()
            if world and not from_game_pause and not timeline.is_playing():
                deadline=time.monotonic()
                continue
            if pending is None:
                pending=start_step()
                if pending is None:continue
            with profile.stage("game_step"):
                packet=pending[0].result()
                gate_hold=packet.get("gate_hold",gate_hold)
                if packet.get("render_time"):
                    # Godot's own frame (its last tick's draw) on the shared GPU and on its CPU.
                    profile.count("godot_gpu_ms",float(packet["render_time"]["gpu_ms"]))
                    profile.count("godot_cpu_ms",float(packet["render_time"]["cpu_ms"]))
            frames=pending[1]  # ticks the released game advanced in this step
            tick+=frames
            pending=None
            if changes_log:changes_log.tick=tick
            if "exit" in packet:
                code=int(packet["exit"])
                print(f"DOGWALK native player: the released game exited with code {code} at tick {tick}",flush=True)
                break
            frame=packet["command"]
            if not frame:continue
            # A transition is a change of phase, item states, pause or gate state (closed/open colliders):
            # each is logged with pictures and what the second view sees.
            label=(frame["world"]["phase"],tuple(frame["world"]["items"].values()),bool(frame["paused"]),
                   tuple(frame["world"].get("gate",())))
            logging=bool(log) and (last_write+60<=tick or label!=previous)
            comparing=bool(args.compare_seconds) and args.compare_seconds[0]<=frame["tick"]/60.<args.compare_seconds[1]
            if pipeline and not (logging or comparing):
                # The game computes the next tick while this one is applied and rendered. Frames that
                # capture the release's own picture keep the game on this tick until they have it.
                pending=start_step()
            with profile.stage("stage_update"):
                if world is None:
                    # The release's art licence leaves its logos out: a shared player has no logo art of its own, and
                    # writes it from the game it runs before the title needs it.
                    logos={str(folder/"data"/name):res for name,res in LOGO_TEXTURES.items() if not (folder/"data"/name).is_file()}
                    if logos:print("DOGWALK logo art from the game file",json.dumps(game.export_textures(logos).result()),flush=True)
                    world=NativeGameplay(stage,scene_folder,folder/"data",frame,robot=args.robot,
                                         physical_gate=args.physical_gate,fabric_wildlife=args.fabric_wildlife)
                    if args.robot or args.physical_gate:
                        from simulation.native_robot import GameClock
                        game_clock=GameClock()   # dynamic bodies need physics on the game's clock
                    if args.robot:
                        from simulation.native_robot import (RestPose,Route,RobotCamera,RobotDriver,RobotReset,
                                                             clearance_ahead,lidar_drawing,robot_pose)
                        from simulation.robot_film import LidarRecorder
                        driver=RobotDriver(stage)
                        if args.controller_multiplier is not None:
                            import dataclasses
                            driver.robot=dataclasses.replace(driver.robot,wheel_separation_multiplier=args.controller_multiplier)
                        print("DOGWALK robot controller",json.dumps({"wheel_separation_multiplier":
                              driver.robot.wheel_separation_multiplier}),flush=True)
                        lidars_drawn=lidar_drawing(stage,args.lidar_lines)
                        # The robot's physical limits, so a kinematic character's contact shoves it instead of
                        # throwing it (film-people-1: 7.0 m at 7.9 m/s).
                        from simulation.native_robot import cap_robot_speeds
                        print("DOGWALK robot speed caps",json.dumps(cap_robot_speeds(stage,driver.robot)),flush=True)
                        print("DOGWALK lidar drawing",json.dumps({"shown":args.lidar_lines,"lidars":lidars_drawn}),flush=True)
                        route=Route.load(args.robot_route) if args.robot_route else Route.standing()
                        if args.controller:
                            from simulation import robot_control
                            controller=robot_control.load(args.controller)
                            controller_lidar=LidarRecorder(lidars_drawn[0]) if lidars_drawn else None
                            print("DOGWALK robot controller file",json.dumps({"file":str(args.controller.resolve()),
                                  "camera":robot_control.wants_camera(controller),"lidar":bool(controller_lidar)}),flush=True)
                        wants_camera=bool(controller) and robot_control.wants_camera(controller)
                        # With the robot keys the camera starts with the first take: an idle render product is a
                        # second RTX render every frame on a GPU the player and the game already share.
                        robot_camera=RobotCamera(driver.robot,semantic=args.film_robot) if args.check or wants_camera else None
                        if robot_camera:use_render_mode(robot_camera.product)
                        def start_film():
                            from simulation.robot_film import CameraPath,RobotFilm
                            offset=tuple(float(v) for v in args.film_offset.split(",")) if args.film_offset else None
                            path=CameraPath.load(args.film_path) if args.film_path else None
                            started=RobotFilm(stage,output,args.film_ticks,robot_camera,view="path" if path else args.film_view,
                                              offset=offset,path=path,lidar=LidarRecorder(lidars_drawn[0]) if lidars_drawn else None)
                            use_render_mode(started.camera.product)
                            print("DOGWALK film started at game time",round(frame["tick"]/60.,2),flush=True)
                            return started
                        robot_start_tick=frame["tick"]
                        if args.robot_start=="gate-swing":
                            import robot_runtime
                            robot_runtime.place_in_gate_swing(stage,world.props)
                        elif args.robot_start:
                            import math as _math
                            import robot_runtime
                            x,y,z,yaw=(float(v) for v in args.robot_start.split(","))
                            robot_runtime.pose_robot(stage,Gf.Vec3d(x,y,z),(_math.cos(_math.radians(yaw)),_math.sin(_math.radians(yaw)),0.))
                        if robot_keys or encounter:
                            robot_home=RobotReset(stage)
                        if encounter:
                            from simulation.gate_encounter import CharacterContacts
                            import robots as _robots
                            character_contacts=CharacterContacts(stage,_robots.ROOT)   # before physics starts
                            leaf_home=RestPose(world.props.gate_leaf_path,articulation=False)
                        if robot_keys:
                            from simulation.native_robot import CAMERA_SIZE
                            from simulation.robot_film import FrameWriter
                            from simulation.robot_teleop import KEYS,Session,Takes
                            limits=robot_keys.drive
                            takes=Takes(args.takes or output/"takes",60./args.take_ticks,
                                        {"task":args.task,"robot":driver.robot.name,"build":manifest["build_id"],
                                         "ticks_per_step":args.take_ticks,"camera":{"prim":driver.robot.camera,
                                         "size":list(CAMERA_SIZE)},"keys":KEYS,
                                         "limits":{"top_forward_m_s":limits.top_forward_m_s,"top_turn_rad_s":limits.top_turn_rad_s,
                                                   "accel_m_s2":limits.accel_m_s2,"turn_accel_rad_s2":limits.turn_accel_rad_s2},
                                         "action":"[forward m/s, turn rad/s] sent to the wheels during this step"},
                                        writer=FrameWriter,lidar=(lambda:LidarRecorder(lidars_drawn[0])) if lidars_drawn else None)
                            robot_session=Session(robot_keys,takes,reset=encounter.reset if encounter else robot_home.reset,
                                                  log=lambda line:print(line,flush=True))
                            print("DOGWALK robot keys",json.dumps({"takes":str(takes.root),"task":args.task,
                                  "articulation":robot_home.path,"keys":KEYS}),flush=True)
                        if args.water:
                            from simulation.creek_flow import WATER_MESHES
                            from simulation.water_physics import WaterPhysics,creek_floor,creek_parts,creek_surface
                            # Before physics starts: the bed and banks collide and the support surface opens over the creek
                            # (the opening is baked into data/creek-floor.npz: the Isaac Python has no shapely).
                            baked=folder/"data"/"creek-floor.npz"
                            cut=np.load(baked)["support_cut"] if baked.is_file() else None
                            print("DOGWALK creek floor",json.dumps(creek_floor(stage,cut=cut)),flush=True)
                            import robots as _robots
                            bodies=[str(prim.GetPath()) for prim in Usd.PrimRange(stage.GetPrimAtPath(_robots.ROOT))
                                    if prim.HasAPI(UsdPhysics.RigidBodyAPI)]
                            water=WaterPhysics(stage,bodies,creek_surface(stage,WATER_MESHES,beds=creek_parts(stage)[0]))
                            from simulation.water_physics import FlowClock
                            water_clock=FlowClock()
                    world.profile=profile
                    world.skip_updates=frozenset(filter(None,args.skip_updates.split(",")))
                    if args.cutaway=="material":
                        fade=MaterialFade(paper,world.camera)
                    elif fade_art is None:
                        fade=NoFade()
                    else:
                        fade=PlayerCameraFade(stage,world.camera,fade_art,device=device,color=color_name)
                    timeline.play()
                    timeline.commit()
                    rendermode_at_start=__import__("carb").settings.get_settings().get("/rtx/rendermode")
                    if game_clock:game_clock.started()
                    if water:water.start()
                else:
                    world.update(frame)
                encounter_event=encounter.step(frame,frames,gate_physical,bool(gate_hold),character_contacts.take()) if encounter else None
                if encounter_event=="reloaded":
                    # The level a reset reloaded: the robot back where it started and the leaf shut, before the level
                    # latches the gate again (gate_encounter.py).
                    for body in (robot_home,leaf_home):
                        if (why:=body.reset()) is not None:
                            print("DOGWALK encounter: could not put",body.path,"back:",why,flush=True)
                elif encounter_event=="ended" and controller and not encounter.done:
                    encounter.reset()
                if encounter and panel:
                    panel.status("gate encounter: "+encounter.status()+("" if controller else
                                 "   |   I/K drive, J/L turn, V view, R back to the gate"))
                if controller:
                    attempt=encounter.current if encounter else None
                    observation=controller_observation(frame,attempt.start_tick if attempt else robot_start_tick)
                    acting=observation is not None and (encounter is None or (attempt is not None and attempt.outcome is None))
                    if acting and (controller_fresh or encounter_event=="started"):
                        controller.reset(observation)
                        controller_fresh=False
                    driver.drive(*(robot_control.command(controller.act(observation)) if acting else (0.0,0.0)))
                elif robot_session:
                    for event in robot_script.due(frame["tick"]/60.) if robot_script else ():robot_keys.take(event)
                    driver.drive(*robot_keys.drive.command(max(frames,1)/60.))
                    robot_session.act(frame["tick"])
                elif driver:driver.drive(*route.command_at((frame["tick"]-robot_start_tick)/60.))
                for body in (robot_home,leaf_home):
                    if body and body.home is None and body.error is None and frame["tick"]-robot_start_tick>=60:
                        body.remember()                           # a second in: the robot has settled, the gate is shut
                        print("DOGWALK rest pose",json.dumps({"body":body.path,"pose":None if body.home is None else
                              [[round(float(v),4) for v in part] for part in body.home],"error":body.error}),flush=True)
                if water and frame.get("creek_v") is not None:
                    # The release's creek texture offset per second is the water's speed (water_physics.FlowClock).
                    speed=water_clock.add(frame["tick"],frame["creek_v"])
                    if speed is not None:water.surface.set_flow(speed)
                if game_clock:game_clock.catch_up(frame["tick"],frame["paused"])
                if args.physical_gate and driver:
                    # Option (b): how Pinda sees the gate now (gate_rule.py), for the game's next step to act on.
                    from robot_runtime import gate_report
                    pose=robot_pose(driver.robot)
                    if pose["position"]:
                        gate_physical=gate_report(stage,world.props,(pose["position"][0],pose["position"][1],pose["yaw_deg"]),
                                                  frame["tick"]/60.,gate_angle,max(frames,1)/60.,world.props.gate_leaf_path)
                        gate_angle=gate_physical["angle_deg"]
            lens=world.camera
            if robot_session and robot_session.behind:
                # V: the player's view follows the robot instead of the game's camera (not a LOOK-03 frame).
                pose=robot_pose(driver.robot)
                if pose["position"]:robot_session.view.apply(world.camera_transform,pose["position"],pose["yaw_deg"])
            else:
                # LOOK-03: the camera Isaac renders must be the release's camera of this very frame.
                camera_follow.add(follow_error(frame["camera"],lens.ComputeLocalToWorldTransform(Usd.TimeCode.Default()),
                    lens.GetFocalLengthAttr().Get(),lens.GetHorizontalApertureAttr().Get(),lens.GetVerticalApertureAttr().Get()))
            # REF-06: the characters, story props and animals on the stage are this frame's.
            if args.check:world_follow.check(world,frame)
            if args.check:
                dog=world.actor_roots["Dog"].GetAttribute("xformOp:translate").Get()
                if gate_centre is None:
                    gate_prim=stage.GetPrimAtPath("/World/Gameplay/LiveObjects/gate")
                    gate_centre=(UsdGeom.BBoxCache(Usd.TimeCode.Default(),["default","render"]).ComputeWorldBound(gate_prim)
                                 .ComputeCentroid() if gate_prim else Gf.Vec3d(1e9,1e9,1e9))
                # REF-06: around the gate scene the review camera watches the gate, so the story transitions
                # that open it show it (following the dog, run ref06-story-2 saw it at 0 of 16 transitions).
                target=Gf.Vec3d(gate_centre) if (Gf.Vec3d(dog)-Gf.Vec3d(gate_centre)).GetLength()<GATE_WATCH_M else dog+Gf.Vec3d(0,0,.45)
                observer_pose.Set(Gf.Matrix4d().SetLookAt(clear_eye(target,target+Gf.Vec3d(3,-4,2.5)),target,
                                                          Gf.Vec3d.ZAxis()).GetInverse())
            if frame["paused"]!=from_game_pause:
                from_game_pause=frame["paused"]
                if from_game_pause:timeline.pause()
                else:timeline.play()
                timeline.commit()
            if panel and packet["info"]:
                info=packet["info"]
                panel.wants_relative=info["mouse_captured"] and not info["paused"]
            if deferred:
                # The previous picture: its GPU work overlapped this frame's game step and stage update.
                deferred();deferred=None
            overlay=packet["image"]
            if not overlay:continue
            size=overlay[:2]
            # The colour the game's interface was drawn over (its colour grade's black), taken out before blending.
            ui_background=interface_background.update(np.frombuffer(overlay[2],np.uint8).reshape(size[1],size[0],4))
            if size!=render_size:
                if product is not None:
                    rgb.detach(product)
                    depth.detach(product)
                    if rtx_picture is not None:rtx_picture.detach(product)
                    product.destroy()
                product=rep.create.render_product("/World/SceneCamera",size)
                use_render_mode(product)
                rgb.attach(product)
                depth.attach(product)
                if grade and args.check:
                    # RTX's own tone-mapped picture of the same frames, so logged pictures compare both looks.
                    rtx_picture=rep.AnnotatorRegistry.get_annotator("rgb",device=device)
                    rtx_picture.attach(product)
                render_size=size
            with profile.stage("fade_prepare"):
                changes=fade.prepare(size)
                if paper is not None and paper.camera_texture is not None and args.cutaway!="material":
                    paper.follow(world.camera,size)   # MaterialFade does this itself
            for name,amount in changes._asdict().items():
                profile.count("fade_"+name,amount)
            profile.count("fade_near",len(fade.hidden))
            if use_gpu and (gpu is None or gpu.size!=tuple(size)):
                gpu=GpuPresenter(size,fade.threshold,device,grade=grade)
            # The release camera's near blur this frame (its distance, or None when the settings turned focus blur off).
            dof_near=None
            if grade is not None and grade.dof:
                from simulation.release_dof import frame_near_distance
                dof_near=frame_near_distance(frame)
            # Whether the game has its FXAA on (settings.gd ss_aa; frames recorded before it was sent count as on).
            aa=bool(frame["camera"].get("fxaa",True))
            if args.film_robot and film is None and driver is not None and frame["tick"]/60.>=args.film_from:
                film=start_film()
            if film is not None:
                pose=robot_pose(driver.robot)
                if pose["position"]:film.aim(pose["position"],pose["yaw_deg"],clear=clear_eye,seconds=frame["tick"]/60.)
            # Request a fresh native frame after the corresponding state was applied.
            with profile.stage("kit_render"):
                render_start=time.perf_counter()
                app.update()
                # A cut-away change stalls this render; its length sizes the next batch of changes.
                fade.batches.stalled(time.perf_counter()-render_start)
            app_pumped=True
            if takes is not None and takes.active and not frame["paused"]:
                # --robot-keys: this step of the take, from the robot's own camera (before the overlap below may
                # defer the panel's picture: a take needs none of it).
                with profile.stage("take"):
                    if robot_camera is None:
                        robot_camera=RobotCamera(driver.robot)
                        use_render_mode(robot_camera.product)
                    take_rgb,take_depth=robot_camera.read()
                    if take_rgb is not None:
                        actors={name.lower():[round(float(v),4) for v in world.actor_roots[name].GetAttribute(
                                "xformOp:translate").Get()] for name in ("Dog","Child")}
                        takes.step(frame["tick"],take_rgb,take_depth,
                                   {"action":list(driver.command),"keys":sorted(robot_keys.drive.held),
                                    "robot":robot_pose(driver.robot),**actors,"phase":frame["world"]["phase"],
                                    "gate":gate_physical if args.physical_gate else None})
            shown=None
            if gpu and not (args.no_overlap or logging or comparing or args.record or clip is not None or film is not None):
                # FINAL-03: the CPU waited about 50 ms here for the GPU (profile 12-08). Compose and present this
                # picture after the next frame's game step and stage update instead. Logged, recorded and compared
                # frames keep the order, because they read the world's state with the picture.
                def deferred(size=size,overlay=overlay,shown_tick=frame["tick"],near=dof_near,aa=aa,background=ui_background):
                    with profile.stage("gpu_compose"):
                        foreground,foreground_depth=rgb.get_data(),depth.get_data()
                        if tuple(foreground.shape[:2])!=size[::-1]:return
                        shown=gpu.compose(foreground,foreground_depth,overlay[2],*fade.cutaway_buffers(),near=near,aa=aa,
                                          background=background)
                    with profile.stage("present"):
                        panel.present_gpu(shown.ptr,size)
                    profile.presented(shown_tick)
                continue
            if gpu:
                with profile.stage("gpu_compose"):
                    foreground,foreground_depth=rgb.get_data(),depth.get_data()
                    if tuple(foreground.shape[:2])!=size[::-1]:continue
                    shown=gpu.compose(foreground,foreground_depth,overlay[2],*fade.cutaway_buffers(),near=dof_near,aa=aa,
                                      background=ui_background)
                with profile.stage("present"):
                    panel.present_gpu(shown.ptr,size)
            # The CPU picture: on logged frames (to save it and, with the GPU path, to verify the shown
            # picture), and whenever the GPU path is off and the picture is shown, recorded or compared.
            if logging or (not gpu and (panel or args.record or comparing)):
                with profile.stage("readback"):
                    color=np.asarray(rgb.get_data(device="cpu"))
                    if color.shape[:2]!=size[::-1]:continue
                    physical_depth=np.asarray(depth.get_data(device="cpu")).squeeze()
                    if physical_depth.shape!=size[::-1]:continue
                with profile.stage("fade_compose"):
                    color,player_depth=fade.compose(color,physical_depth)
                if grade:
                    with profile.stage("grade"):
                        linear=color  # kept for the logged pictures: fitting the grade needs the linear colour
                        color=grade.apply(color,player_depth,near=dof_near,aa=aa)
                with profile.stage("composite"):
                    displayed=composite(color,overlay,ui_background)
                if shown is not None and logging:
                    # The panel showed the GPU picture; it must equal the CPU picture of the same frame
                    # (within one level with the release grade: float32 on the GPU, float64 here).
                    gpu_check=matches_cpu(GpuPresenter.to_host(shown),displayed[2],tolerance=1 if grade else 0)
                    gpu_checks+=1
                    gpu_mismatches+=not gpu_check["agree"]
            elif shown is not None and (args.record or comparing or film is not None):
                # Record or compare the picture the panel showed; logged frames verify it against the CPU path.
                with profile.stage("readback"):
                    displayed=(*size,GpuPresenter.to_host(shown))
            with profile.stage("record"):
                if args.record:
                    if recorder is None:recorder=PlayRecording(output,size,game)
                    recorder.frame(displayed,frame["tick"])
                if film is not None:
                    # Every frame's measurements for the edit (native.jsonl logs once a game second).
                    measured={"robot":{**robot_pose(driver.robot),"command":list(driver.command)}}
                    # The characters every frame too (native.jsonl has them once a game second): contact figures.
                    measured.update({name.lower():[round(float(v),4) for v in world.actor_roots[name].GetAttribute(
                        "xformOp:translate").Get()] for name in ("Dog","Child")})
                    if hasattr(controller,"state"):measured["robot"].update(controller.state())
                    if water:measured["water_force_n"]=[round(float(sum(f[k] for f in water.forces.values())),2)
                                                         for k in range(3)] if water.forces else None
                    if args.physical_gate:measured.update(gate=gate_physical,gate_hold=gate_hold)
                    film.write(displayed,frame["tick"],measured)
            if comparing:
                if clip is None:clip=ComparisonClip(output)
                reference_tick,reference=game.reference_image().result()
                if reference_tick!=frame["tick"] or reference[:2]!=size:raise ValueError("Paired cameras lost their shared tick or dimensions")
                clip.frame(reference_tick,reference,displayed)
            elif clip is not None:
                clip_complete=clip.close()
                clip=None
            if panel and not gpu:
                with profile.stage("present"):
                    panel.present(displayed)
            profile.presented(frame["tick"])
            if logging:
                d=player_depth
                valid=np.isfinite(d)&(d>0)&(d<160)
                witness=np.asarray(observer_depth.get_data()).squeeze()
                valid_witness=np.isfinite(witness)&(witness>0)&(witness<160)
                measured_depth|=bool(valid.any())
                observed_depth|=bool(valid_witness.any())
                alpha=np.frombuffer(overlay[2],np.uint8)[3::4]
                entry={"build":manifest["build_id"],"tick":tick,"game_tick":frame["tick"],"phase":label[0],
                       "items":frame["world"]["items"],"paused":label[2],
                       "dog":list(world.actor_roots["Dog"].GetAttribute("xformOp:translate").Get()),
                       "child":list(world.actor_roots["Child"].GetAttribute("xformOp:translate").Get()),
                       "valid_depth_fraction":float(valid.mean()) if valid.size else 0.,
                       "review_camera_depth_fraction":float(valid_witness.mean()) if valid_witness.size else 0.,
                       "original_ui_transparent_fraction":float((alpha<8).mean()),"connected_animals":len(world.wildlife),
                       # LOOK-05: the emote cards the game shows this frame (node path -> texture), drawn natively.
                       "emotes":{key:value["texture"] for key,value in frame.get("effects",{}).get("emotes",{}).items()}}
                if shown is not None:entry["gpu_matches_cpu"]=gpu_check
                if label!=previous and observer_ids is not None:
                    roots={name:str(prim.GetPath()) for name,prim in world.actor_roots.items()}
                    roots.update({name:"/World/Gameplay/LiveObjects/"+name for name in (*ITEMS,"gate")})
                    entry["second_view_objects"]=objects_in_view(observer_ids.get_data(),roots)
                if label!=previous or tick%600<frames:
                    stem=f"{tick:06}-{label[0].lower()}"
                    Image.fromarray(color[:,:,:3]).save(output/(stem+"-native.png"))
                    Image.frombytes("RGBA",displayed[:2],displayed[2]).save(output/(stem+"-player.png"))
                    reference=game.save_reference(output/(stem+"-source.png")).result()
                    if not reference or not reference["saved"] or reference["tick"]!=frame["tick"]:
                        raise RuntimeError(f"Could not capture the released game at source tick {frame['tick']}")
                    np.save(output/(stem+"-depth.npy"),d)
                    if grade:
                        # What fit_release_grade.py --run needs to refit exposure, fog and glow on these views:
                        # the linear colour and where the released interface covers the picture.
                        np.save(output/(stem+"-hdr.npy"),np.asarray(linear)[:,:,:3].astype(np.float16))
                        Image.fromarray(alpha.reshape(size[1],size[0])).save(output/(stem+"-ui-alpha.png"))
                        own=np.asarray(rtx_picture.get_data(device="cpu")) if rtx_picture is not None else None
                        if own is not None and own.shape[:2]==size[::-1]:
                            # RTX's picture has no cut-away; the mask marks the pixels the cut-away replaced.
                            Image.fromarray(own[:,:,:3]).save(output/(stem+"-rtx.png"))
                            cut=(player_depth!=physical_depth)&np.isfinite(physical_depth)
                            Image.fromarray(cut.astype(np.uint8)*255).save(output/(stem+"-cut.png"))
                    second=np.asarray(observer_rgb.get_data())
                    if second.shape[:2]==(360,640):
                        Image.fromarray(second[:,:,:3]).save(output/(stem+"-second-view.png"))
                        np.save(output/(stem+"-second-depth.npy"),witness)
                    robot_rgb,robot_depth=robot_camera.read() if robot_camera else (None,None)
                    if robot_rgb is not None:
                        Image.fromarray(robot_rgb).save(output/(stem+"-robot.png"))
                        np.save(output/(stem+"-robot-depth.npy"),robot_depth)
                    entry["images"]=stem
                if driver:entry["robot"]={"name":driver.robot.name,**robot_pose(driver.robot),
                                          "command":list(driver.command),"extra_physics_steps":game_clock.extra_steps}
                if observation:entry["robot"].update(range_ahead_m=observation["range_ahead_m"],
                                                     range_behind_m=observation["range_behind_m"])
                if hasattr(controller,"state"):entry["robot"].update(controller.state())
                if water:entry["water_force_n"]={path.rsplit("/",1)[-1]:[round(float(f),2) for f in force]
                                                 for path,force in water.forces.items() if any(force)}
                if args.physical_gate:
                    from omni.physx import get_physx_interface
                    from simulation import gate_mechanism
                    entry["gate_leaf_deg"]=round(gate_mechanism.leaf_angle_deg(stage,get_physx_interface(),
                                                                                world.props.gate_leaf_path),2)
                    entry["gate_game"]=list(world.props.last_gate or [])
                    if gate_physical:entry["gate_physical"]=gate_physical
                    if gate_hold is not None:entry["gate_hold"]=gate_hold
                log.write(json.dumps(entry)+"\n")
                log.flush()
                previous=label
                last_write=tick
        else:
            code=0 if not args.check else 2
        contacts=None
        if args.check=="contacts" and (output/"contacts-release.jsonl").is_file():
            # MAP-03: the release's physics wrote its grid; ask PhysX about the same spheres on this stage.
            from simulation.contact_grid import compare_on_stage
            contacts=compare_on_stage(stage,output/"contacts-release.jsonl",output/"contacts-compare.json")["actors"]
            print("DOGWALK contacts",json.dumps(contacts),flush=True)
        if args.check:
            result=output/"walking.json"
            if (not result.is_file() or not json.loads(result.read_text())["success"]
                    or not world or last_write<0 or not measured_depth or not observed_depth):
                code=2
        if recorder:
            recorded=recorder.close()
            recorder=None
            if not recorded["muxed"]:code=2
        filmed=None
        if film is not None:
            filmed=film.close()
            film=None
            if any(stream.get("exit") for stream in filmed.values() if isinstance(stream,dict)):code=2
        kept_takes=None
        if robot_session is not None:
            kept_takes=[{k:take[k] for k in ("take","outcome","steps","seconds")} for take in robot_session.close()]
            robot_session=None
            print("DOGWALK takes kept",json.dumps(kept_takes),flush=True)
        if args.compare_seconds and not clip_complete:code=2
        if args.check and gpu_mismatches:code=2
        (output/"native-result.json").write_text(json.dumps({"build":manifest["build_id"],"ticks":tick,
            "isaac_process":pid,"renderer":"Native RTX RGB plus released RGBA UI","settings":args.setting,
            "rtx_rendermode":__import__("carb").settings.get_settings().get("/rtx/rendermode"),
            "rtx_rendermode_at_start":rendermode_at_start,
            "rtx_render_settings":render_settings(),
            "render_product_mode":(lambda a:a.Get() if a and a.IsValid() else None)(
                stage.GetPrimAtPath(product.path).GetAttribute("omni:rtx:rendermode")) if product is not None else None,
            "exit":code,
            "presentation":"gpu" if use_gpu else "cpu","cutaway":args.cutaway,"grade":args.grade,
            "grade_settings":{"exposure":grade.exposure,"fog":grade.fog,"glow":grade.glow,"dof":grade.dof,"fxaa":grade.fxaa} if grade else None,
            "collision_roles":args.collision_roles,"collision_role_changes":collision_roles,"sky":sky,"sky_shadows":args.sky_shadows,
            "paper_materials":("release-plain" if args.paper_materials=="release-plain" else "release") if paper else "built",
            "paper_vertex_colours":[paper.vertex_colours,paper.vertex_colour_mismatches] if paper else None,
            "gpu_cpu_checks":gpu_checks,
            "gpu_cpu_mismatches":gpu_mismatches,"player_camera_follow":camera_follow.summary(),"world_follow":world_follow.summary(),
            "contacts":contacts,
            "mirrored_vertex_colours":world.props.coloured_surfaces if world is not None else None,"film":filmed,
            "interface_background":None if interface_background.value is None else interface_background.value.tolist(),
            "physx_solver":physx_solver,"bush_outlines":None if bush_outlines is None else len(bush_outlines),
            "takes":kept_takes,"encounter":encounter.finished if encounter else None},indent=2))
    except Exception:
        # app.close() below ends the process before Python would print the error.
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        raise
    finally:
        if changes_log:changes_log.close()
        profile.close()
        if clip:clip.close()
        if recorder:recorder.close()
        if film is not None:film.close()
        if robot_session is not None:
            try:robot_session.close()                 # a take still recording is kept as interrupted
            except Exception:traceback.print_exc()
        if log:log.close()
        if fade:fade.close()
        if game:game.close()
        if panel:panel.close()
        if rgb is not None and product is not None:rgb.detach(product)
        if rtx_picture is not None and product is not None:rtx_picture.detach(product)
        if depth is not None and product is not None:depth.detach(product)
        if product is not None:product.destroy()
        if observer_rgb is not None:observer_rgb.detach(observer_product)
        if observer_depth is not None:observer_depth.detach(observer_product)
        if observer_ids is not None:observer_ids.detach(observer_product)
        if observer_product is not None:observer_product.destroy()
        app.close(exit_code=code)

if __name__=="__main__":
    main()

