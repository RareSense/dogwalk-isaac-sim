"""Step the native Isaac rover in response to wheel commands on standard input."""

import json
import sys
import traceback

wire_in, wire_out = sys.stdin, sys.stdout
from isaac_pond import app, folder, run_dir
import omni.timeline
import omni.usd
from robot_runtime import configure_scene, run_robot, TICKS


def send(kind, item):
    wire_out.write("DOGWALK_" + kind + " " + json.dumps(item, separators=(",", ":")) + "\n")
    wire_out.flush()

def serve():
    context = omni.usd.get_context()
    context.disable_save_to_recent_files()
    if not context.open_stage(str(folder / "DOGWALK-rover.usda")):
        raise RuntimeError("Could not open the native robotics stage")
    app.update()
    stage = context.get_stage()
    dt, motors = configure_scene(stage)
    send("READY", {"backend":"Isaac Sim", "step_s":dt, "ticks_per_command":TICKS, "physics_scene":"/World/Physics"})
    line = wire_in.readline()
    if not line:
        send("STATUS", "Solver input was closed before the first command.")
        return
    first = json.loads(line)
    if first.get("close"):
        return
    send("STATUS", {"start":first.get("start", "pond"), "character_colliders":list(first.get("actors", {}))})
    solver = run_robot(context, stage, folder, first, dt, motors)
    try:
        send("POSE", next(solver))
        for line in wire_in:
            command = json.loads(line)
            if command.get("close"):
                break
            send("POSE", solver.send(command))
    finally:
        solver.close()
        omni.timeline.get_timeline_interface().stop()
        app.update()
        context.close_stage()


try:
    serve()
except Exception:
    (run_dir / "live-failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
    traceback.print_exc(file=wire_out)
    wire_out.flush()
    raise
finally:
    app.close()
