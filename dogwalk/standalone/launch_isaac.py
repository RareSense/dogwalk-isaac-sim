"""Launch the playable DOGWALK USD with the installed Isaac Sim Python environment."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback


def verify_panel(out):
    from PIL import Image
    import numpy as np
    panel = json.loads((out / "panel.json").read_text(encoding="utf-8"))
    with Image.open(out / "panel-frame.png") as source, Image.open(out / "isaac-window.png") as screen:
        x,y,w,h = [v*panel.get("dpi", 1.) for v in panel["rect_points"]]
        sw,sh = source.size
        scale = min(w/sw, h/sh)
        x += (w-sw*scale)/2
        y += (h-sh*scale)/2
        box = tuple(round(v) for v in (x,y,x+sw*scale,y+sh*scale))
        a = np.asarray(source.convert("RGB").resize((256,144)), np.float32)
        b = np.asarray(screen.convert("RGB").crop(box).resize((256,144)), np.float32)
    correlation = float(np.corrcoef(a.ravel(), b.ravel())[0,1]) if b.std() > 1 else 0.
    result = {"correlation":correlation, "mean_abs_difference_0_255":float(np.abs(a-b).mean()), "screen_rect_px":box}
    (out / "panel-check.json").write_text(json.dumps(result,indent=2), encoding="utf-8")
    if correlation < .65:
        raise RuntimeError(f"The visible Isaac panel does not match its game framebuffer: {result}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", choices=("smoke", "controls", "restart", "opening", "story", "story-blocking"),
                        help="story-blocking: the story with the physical gate, the robot standing in the leaf's swing while Pinda opens it, then driving away")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--no-panel", action="store_true")
    parser.add_argument("--film", action="store_true", help="Capture short gameplay, gate and ending sequences from the Isaac window during the story check")
    parser.add_argument("--physical-gate", action="store_true",
                        help="Let Isaac swing the gate on its hinge (the story only unlocks it), so the robot can block it and Pinda waits")
    args = parser.parse_args()
    if args.film and (args.check != "story" or args.no_panel):
        parser.error("--film requires the desktop story check")
    folder = Path(__file__).resolve().parent
    stage = folder / "DOGWALK-standalone.usda"
    out = args.output
    if out is None:
        out = Path(tempfile.mkdtemp(prefix="check-" + args.check + "-", dir=folder)) if args.check else folder / "dogwalk-session"
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    print("DOGWALK session", out, flush=True)
    result = out / "result.json"
    if args.check and result.exists():
        raise FileExistsError(f"Choose a fresh check folder to preserve {result}")
    for path in (stage, folder / "DOGWALK.pck", folder / "runtime" / "dogwalk_runtime.dll"):
        if not path.is_file():
            raise FileNotFoundError(path)
    os.environ["DOGWALK_SESSION_DIR"] = str(out)
    os.environ["DOGWALK_CHECK"] = args.check or ""
    os.environ["DOGWALK_NO_PANEL"] = "1" if args.no_panel else "0"
    os.environ["DOGWALK_FILM"] = "1" if args.film else "0"
    os.environ["DOGWALK_PHYSICAL_GATE"] = "1" if args.physical_gate or args.check == "story-blocking" else "0"
    sys.argv = sys.argv[:1]
    from isaacsim import SimulationApp
    app = SimulationApp({"headless":args.no_panel, "hide_ui":args.no_panel, "multi_gpu":False,
                         "width":640, "height":360, "window_width":1440, "window_height":900,
                         "disable_viewport_updates":args.no_panel, "create_new_stage":False,
                         "sync_loads":False, "extra_args":["--/app/settings/persistent=false",
                         "--/log/file=" + str(out / "kit.log")]})
    exit_code = 1
    try:
        import omni.kit.app
        import omni.usd
        manager = omni.kit.app.get_app().get_extension_manager()
        manager.add_path(str(folder / "exts"))
        manager.set_extension_enabled_immediate("nova.dogwalk", True)
        if not manager.is_extension_enabled("nova.dogwalk"):
            raise RuntimeError("Isaac could not enable the DOGWALK extension")
        ctx = omni.usd.get_context()
        ctx.disable_save_to_recent_files()
        if not ctx.open_stage(str(stage)):
            raise RuntimeError(f"Isaac could not open {stage}")
        start = time.monotonic()
        restart = 0
        while app.is_running():
            app.update()
            if args.check == "restart" and not result.exists():
                import nova_dogwalk
                import omni.timeline
                ext = nova_dogwalk._extension
                timeline = omni.timeline.get_timeline_interface()
                if restart == 0 and ext.session and ext.session.solver and ext.session.frame >= 120:
                    timeline.stop()
                    timeline.commit()
                    restart = 1
                elif restart == 1 and ext.session is None:
                    timeline.play()
                    timeline.commit()
                    restart = 2
                elif restart == 2 and ext.session and ext.session.solver and ext.session.frame >= 720:
                    ext.session.control_events.append("Isaac Stop and Play restarted the game and physics in the same process")
                    ext.session.finish(0)
            if args.check and result.exists():
                report = json.loads(result.read_text(encoding="utf-8"))
                if report.get("exit") or report.get("game_library_pid") != os.getpid():
                    raise RuntimeError(report.get("error", "Game or in-process check failed"))
                expected = {"opening":["opening.json"], "story":["opening.json","story.json"],
                            "story-blocking":["opening.json","story.json"]}.get(args.check, [])
                for name in expected:
                    if not (out / name).is_file():
                        raise RuntimeError(f"The game exited before {name} was written")
                if not report.get("images") or not report.get("last_observation"):
                    raise RuntimeError("Missing original game pixels or a native robot observation")
                if not args.no_panel:
                    verify_panel(out)
                if args.check in ("story", "story-blocking"):
                    story = json.loads((out/"story.json").read_text(encoding="utf-8"))
                    robot_part = (story["gate_hold"]["released"] if args.check == "story-blocking" else story["rover_crossed"])
                    if not (story["credits_reached"] and story["credits_returned_to_title"] and robot_part):
                        raise RuntimeError("The story or the robot's part at the gate was incomplete")
                print("DOGWALK VERIFIED", args.check, "Kit and game PID", os.getpid(), flush=True)
                exit_code = 0
                return 0
            if not args.check and result.exists():
                report = json.loads(result.read_text(encoding="utf-8"))
                if report.get("kit_pid") == os.getpid():
                    if report.get("error"):
                        raise RuntimeError(report["error"])
                    exit_code = report.get("exit", 0)
                    return exit_code
            if args.check and time.monotonic() - start > 2700:
                raise TimeoutError(f"Verification did not finish. See {out}")
            if args.no_panel:
                time.sleep(.001)
        exit_code = 1 if args.check else 0
        return exit_code
    except Exception:
        traceback.print_exc()
        raise
    finally:
        app.close(exit_code=exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
