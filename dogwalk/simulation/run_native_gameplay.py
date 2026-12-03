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

from PIL import Image, ImageDraw, ImageFont
import numpy as np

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

def composite(native, overlay):
    """Place the released 2D interface over the native 3D camera."""
    w,h,pixels=overlay
    rgba=np.frombuffer(pixels,dtype=np.uint8).reshape(h,w,4)
    world=np.asarray(native)[:,:,:3]
    if world.shape[:2]!=(h,w):
        raise ValueError("Native and overlay cameras must have the same pixel dimensions")
    alpha=rgba[:,:,3]
    if not alpha.any():
        result=np.empty((h,w,4),dtype=np.uint8)
        result[:,:,:3]=world
        result[:,:,3]=255
        return w,h,result.tobytes()
    if alpha.min()==255:
        return w,h,pixels
    ui=Image.frombytes("RGBA",(w,h),pixels)
    result=Image.composite(ui.convert("RGB"),Image.fromarray(world),ui.getchannel("A"))
    return w,h,result.convert("RGBA").tobytes()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",choices=["east","west","mouse","story-route","alternate"])
    parser.add_argument("--output",type=Path)
    parser.add_argument("--headless",action="store_true")
    parser.add_argument("--record",action="store_true",help="Record presented video, game mix and frame timing during a check")
    parser.add_argument("--compare-seconds",type=float,nargs=2,metavar=("START","END"),
                        help="Capture both renderers at every matching tick in this game-time interval")
    args=parser.parse_args()
    if args.headless and not args.check:parser.error("--headless requires a walking check")
    if args.record and not args.check:parser.error("--record requires a walking check")
    if args.compare_seconds and (not args.check or not 0<=args.compare_seconds[0]<args.compare_seconds[1]):
        parser.error("--compare-seconds needs a walking check and an increasing time interval")
    folder=Path(__file__).resolve().parents[1]
    scene_folder=folder/"DOGWALK-Simulation"
    scene=scene_folder/"pond-preview/DOGWALK-World.usda"
    manifest=json.loads((folder/"candidate.json").read_text(encoding="utf-8"))
    data_dir=Path(os.environ.get("LOCALAPPDATA",str(Path.home())))/"dogwalk-isaac-sim"/"DOGWALK"
    data_dir.mkdir(parents=True,exist_ok=True)
    output=args.output or (Path(tempfile.mkdtemp(prefix="walk-",dir=data_dir)) if args.check else data_dir/"player")
    output=output.resolve()
    output.mkdir(parents=True,exist_ok=True)
    if args.check and any(output.iterdir()):
        raise FileExistsError(f"Choose an empty output folder for the new test: {output}")
    sys.path.insert(0,str(folder))
    sys.path.insert(0,str(folder/"host"))
    from engine import Game
    sys.argv=sys.argv[:1]
    from isaacsim import SimulationApp
    app=SimulationApp({"headless":args.headless,"create_new_stage":False,"sync_loads":False,"multi_gpu":False,
                       "width":960,"height":540,"window_width":1440,"window_height":900,
                       "extra_args":["--/app/settings/persistent=false"]})
    game=panel=product=world=rgb=depth=log=recorder=clip=None
    clip_complete=False
    observer_product=observer_rgb=observer_depth=None
    code=1
    try:
        import omni.usd
        import omni.timeline
        import omni.replicator.core as rep
        from pxr import Gf, UsdGeom
        from omni.kit.viewport.utility import get_active_viewport
        from simulation.native_gameplay import NativeGameplay
        ctx=omni.usd.get_context()
        ctx.disable_save_to_recent_files()
        if not ctx.open_stage(str(scene)): raise RuntimeError(f"Unable to open {scene}")
        stage=ctx.get_stage()
        stage.SetEditTarget(stage.GetSessionLayer())
        timeline=omni.timeline.get_timeline_interface()
        inputs=deque()
        if args.check:
            observer=UsdGeom.Camera.Define(stage,"/World/Gameplay/ReviewCamera")
            observer.CreateHorizontalApertureAttr(36.)
            observer.CreateVerticalApertureAttr(20.25)
            observer.CreateFocalLengthAttr(30.)
            observer.CreateClippingRangeAttr(Gf.Vec2f(.05,160.))
            observer_pose=observer.AddTransformOp()
            observer_product=rep.create.render_product(str(observer.GetPath()),(640,360))
            observer_rgb=rep.AnnotatorRegistry.get_annotator("rgb")
            observer_depth=rep.AnnotatorRegistry.get_annotator("distance_to_image_plane")
            observer_rgb.attach(observer_product)
            observer_depth.attach(observer_product)
        if not args.headless:
            from panel import GamePanel
            panel=GamePanel(inputs.append,capture_pointer=True)
            viewport=get_active_viewport()
            if viewport: viewport.camera_path="/World/SceneCamera"
        rgb=rep.AnnotatorRegistry.get_annotator("rgb")
        depth=rep.AnnotatorRegistry.get_annotator("distance_to_image_plane")
        render_size=None
        game=Game(folder,output,check=args.check or "",native=True)
        pid=game.started.result()
        if pid!=os.getpid(): raise RuntimeError("The native game host is outside the Isaac process")
        if args.check: log=(output/"native.jsonl").open("w",encoding="utf-8")
        tick=0
        last_write=-60
        from_game_pause=False
        measured_depth=False
        observed_depth=False
        deadline=time.monotonic()
        previous=None
        while app.is_running():
            if ctx.get_stage_id() and ctx.get_stage()!=stage:break
            if not args.headless or world is None:app.update()
            if panel: panel.poll_mouse()
            if world and not from_game_pause and not timeline.is_playing():
                deadline=time.monotonic()
                continue
            now=time.monotonic()
            if not args.check and now<deadline:continue
            frames=3 if args.check else min(3,max(1,int((now-deadline)*60)+1))
            deadline=max(now-.1,deadline)+frames/60.
            packet=game.advance(tick,frames,list(inputs),None,True,tick%15<frames).result()
            inputs.clear()
            tick+=frames
            if "exit" in packet:
                code=int(packet["exit"])
                break
            frame=packet["command"]
            if not frame:continue
            if world is None:
                world=NativeGameplay(stage,scene_folder,folder/"data",frame)
                timeline.play()
                timeline.commit()
            else:
                world.update(frame)
            if args.check:
                target=world.actor_roots["Dog"].GetAttribute("xformOp:translate").Get()+Gf.Vec3d(0,0,.45)
                observer_pose.Set(Gf.Matrix4d().SetLookAt(target+Gf.Vec3d(3,-4,2.5),target,Gf.Vec3d.ZAxis()).GetInverse())
            if frame["paused"]!=from_game_pause:
                from_game_pause=frame["paused"]
                if from_game_pause:timeline.pause()
                else:timeline.play()
                timeline.commit()
            if panel and packet["info"]:
                info=packet["info"]
                panel.wants_relative=info["mouse_captured"] and not info["paused"]
            overlay=packet["image"]
            if not overlay:continue
            size=overlay[:2]
            if size!=render_size:
                if product is not None:
                    rgb.detach(product)
                    depth.detach(product)
                    product.destroy()
                product=rep.create.render_product("/World/SceneCamera",size)
                rgb.attach(product)
                depth.attach(product)
                render_size=size
            # Request a fresh native frame after the corresponding state was applied.
            app.update()
            color=np.asarray(rgb.get_data())
            if color.shape[:2]!=size[::-1]:continue
            displayed=composite(color,overlay)
            if args.record:
                if recorder is None:recorder=PlayRecording(output,size,game)
                recorder.frame(displayed,frame["tick"])
            if args.compare_seconds and args.compare_seconds[0]<=frame["tick"]/60.<args.compare_seconds[1]:
                if clip is None:clip=ComparisonClip(output)
                reference_tick,reference=game.reference_image().result()
                if reference_tick!=frame["tick"] or reference[:2]!=size:raise ValueError("Paired cameras lost their shared tick or dimensions")
                clip.frame(reference_tick,reference,displayed)
            elif clip is not None:
                clip_complete=clip.close()
                clip=None
            if panel:panel.present(displayed)
            label=(frame["world"]["phase"],tuple(frame["world"]["items"].values()),bool(frame["paused"]))
            if log and (last_write+60<=tick or label!=previous):
                d=np.asarray(depth.get_data()).squeeze()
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
                       "original_ui_transparent_fraction":float((alpha<8).mean()),"connected_animals":len(world.wildlife)}
                if label!=previous or tick%600<frames:
                    stem=f"{tick:06}-{label[0].lower()}"
                    Image.fromarray(color[:,:,:3]).save(output/(stem+"-native.png"))
                    Image.frombytes("RGBA",displayed[:2],displayed[2]).save(output/(stem+"-player.png"))
                    reference=game.save_reference(output/(stem+"-source.png")).result()
                    if not reference or not reference["saved"] or reference["tick"]!=frame["tick"]:
                        raise RuntimeError(f"Could not capture the released game at source tick {frame['tick']}")
                    np.save(output/(stem+"-depth.npy"),d)
                    second=np.asarray(observer_rgb.get_data())
                    if second.shape[:2]==(360,640):
                        Image.fromarray(second[:,:,:3]).save(output/(stem+"-second-view.png"))
                        np.save(output/(stem+"-second-depth.npy"),witness)
                    entry["images"]=stem
                log.write(json.dumps(entry)+"\n")
                log.flush()
                previous=label
                last_write=tick
        else:
            code=0 if not args.check else 2
        if args.check:
            result=output/"walking.json"
            if (not result.is_file() or not json.loads(result.read_text())["success"]
                    or not world or last_write<0 or not measured_depth or not observed_depth):
                code=2
        if recorder:
            recorded=recorder.close()
            recorder=None
            if not recorded["muxed"]:code=2
        if args.compare_seconds and not clip_complete:code=2
        (output/"native-result.json").write_text(json.dumps({"build":manifest["build_id"],"ticks":tick,
            "isaac_process":pid,"renderer":"Native RTX RGB plus released RGBA UI","exit":code},indent=2))
    finally:
        if clip:clip.close()
        if recorder:recorder.close()
        if log:log.close()
        if game:game.close()
        if panel:panel.close()
        if rgb is not None and product is not None:rgb.detach(product)
        if depth is not None and product is not None:depth.detach(product)
        if product is not None:product.destroy()
        if observer_rgb is not None:observer_rgb.detach(observer_product)
        if observer_depth is not None:observer_depth.detach(observer_product)
        if observer_product is not None:observer_product.destroy()
        app.close(exit_code=code)

if __name__=="__main__":
    main()

