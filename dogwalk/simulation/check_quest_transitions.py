"""Compare released quest transitions to composed native meshes, rope and attachments."""
import base64
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

import numpy as np
from pxr import Usd, UsdGeom

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from isaac_objects import Z_UP, z_up_transform
from simulation.native_gameplay import NativeGameplay


def check(run):
    scene = ROOT / "build/native-scene"
    stage = Usd.Stage.Open(str(scene / "pond-preview/DOGWALK-World.usda"))
    game = None
    recorded = []
    error = defaultdict(float)
    count = Counter()
    first_cues = {}
    expected_parts = {}
    observations = []
    with (run / "events.jsonl").open() as events, (run / "transition-poses.jsonl").open() as poses:
        for event, frame in zip(events, poses, strict=True):
            row, pose = json.loads(event), json.loads(frame)
            assert row["tick"] == pose["tick"]
            if game is None:
                game = NativeGameplay(stage, scene, ROOT / "build/native-gameplay-resources", pose)
            else:
                game.update(pose)
            cache = UsdGeom.XformCache()
            def measure(key, actual, expected):
                error[key] = max(error[key], float(np.abs(np.asarray(actual) - expected).max()))
                count[key] += 1
            for actor, root in game.actor_roots.items():
                measure("actor_root_matrix", np.asarray(cache.GetLocalToWorldTransform(root)).T,
                        z_up_transform(pose["actors"][actor]["m"]))
            ball = game.props.parts["tennis_ball/GEO_tennis_ball"].root
            assert (ball.ComputeVisibility() != "invisible") == row["ball_visible"]
            assert list(game.props.last_gate) == pose["world"]["gate"][:2]
            for k, part in pose["world"]["parts"].items():
                actual = np.asarray(cache.GetLocalToWorldTransform(game.props.parts[k].root.GetPrim())).T
                measure("prop_world_transform", actual, z_up_transform(part["m"]))
                expected_parts[k] = bool(part["visible"] and np.linalg.norm(np.asarray(part["m"]).reshape(3, 4)[:, :3]) > .001)
            if "shovel_tip" in row:
                target = row["shovel_tip"]
                mesh = game.props.parts["shovel/GEO_shovel_blade"].surfaces[target["surface"]][0]
                vertex = np.asarray(mesh.GetPointsAttr().Get()[target["vertex"]])
                transform = np.asarray(cache.GetLocalToWorldTransform(mesh.GetPrim())).T
                measure("shovel_blade_tip", transform[:3, :3] @ vertex + transform[:3, 3], Z_UP @ target["point"])
            for k, expected in expected_parts.items():
                assert (game.props.parts[k].root.ComputeVisibility() != "invisible") == expected, (k, row["tick"])
                count["decoration_and_prop_visibility"] += 1
            for k, part in pose["effects"]["ending"].items():
                if "leash" in k.lower() and k in game.effects.end_parts and game.effects.end_parts[k].last_visibility:
                    actual = np.asarray(cache.GetLocalToWorldTransform(game.effects.end_parts[k].root.GetPrim())).T
                    measure("ending_leash_prop", actual, z_up_transform(part["m"]))
            handle = game.handle
            assert (UsdGeom.Imageable(handle.root).ComputeVisibility() != "invisible") == pose["handle"]["visible"]
            if pose["handle"]["visible"]:
                bones = np.frombuffer(base64.b64decode(pose["handle"]["bones"]), dtype="<f4").reshape(-1, 3, 4)
                for path, index, attr in handle.surfaces:
                    matrix = np.asarray(cache.GetLocalToWorldTransform(stage.GetPrimAtPath(path))).T
                    measure("handle_bones_" + row["handle"].lower(), matrix[:3], Z_UP @ bones[index])
            line = np.asarray(pose["characters"]["leash"])
            mesh = UsdGeom.Mesh.Get(stage, "/World/Characters/LeashMesh")
            if len(line) >= 2 and np.linalg.norm(np.diff(line, axis=0), axis=1).sum() > 1e-6:
                vertices = np.array(mesh.GetPointsAttr().Get()).reshape(64, 6, 3)
                endpoints = vertices[[0, -1]].mean(axis=1)
                measure("rope_endpoints_" + row["handle"].lower(), endpoints, line[[0, -1]] @ Z_UP.T)
            for k, cue in pose["effects"]["emotes"].items():
                if cue.get("visible", True) and cue.get("m"):
                    first_cues.setdefault(k.split("/")[-1], row["tick"])
            visible = pose["effects"]["emotes"]
            for k, (transform, visibility, binding, image) in game.effects.emote_nodes.items():
                assert (visibility.Get() != "invisible") == (k in visible), (k, row["tick"])
                count["cue_visibility"] += 1
                if k in visible:
                    assert image == visible[k]["texture"]
                    measure("cue_matrix", np.asarray(transform.Get()).T, z_up_transform(visible[k]["m"]))
            if not recorded or any(recorded[-1][k] != row[k] for k in ("items", "queued_reward", "prompt", "phase")):
                observations.append({k:row[k] for k in ("tick", "items", "phase", "queued_reward", "reward_time_left_s", "interaction", "idle_type", "prompt", "animation")})
            recorded.append(row)
    def transitions(name):
        return [[r["tick"], r[name]] for i, r in enumerate(recorded) if not i or recorded[i-1][name] != r[name]]
    result = {"candidate":json.loads((ROOT / "build/native-gameplay-check/candidate.json").read_text())["build_id"],
              "source":"Official DOGWALK v1.0.4, ordinary controller inputs on macOS, same native stage and player code composed locally.",
              "sample_count":len(recorded), "observations":dict(count), "max_component_error":dict(error),
              "visible_cues_first_tick":first_cues, "ownership_reward_and_prompt_changes":observations,
              "transitions":{k:transitions(k) for k in ("phase", "intro", "handle", "gate_step", "items", "ball_visible", "queued_reward")},
              "intro_barks":[[r["tick"], r["branch_distance_m"],r["animation"]] for r in recorded if r["phase"]=="INTRO" and r["bark_ticks"]],
              "early_bark":[[r["early_input_tick"],r["tick"],r["branch_distance_m"],r["items"][0]] for r in recorded
                  if r["early_input_tick"] >= 0 and r["tick"] == r["early_input_tick"] + 24],
              "ball_discovery_and_reward":[{k:r[k] for k in ("tick", "animation", "state", "interaction", "idle_type", "prompt", "reward_time_left_s", "ball_visible")}
                  for i,r in enumerate(recorded) if 8150 < r["tick"] < 9250 and (i == 0 or any(
                      recorded[i-1][k] != r[k] for k in ("animation", "prompt", "ball_visible", "items")))],
              "full_route":json.loads((run / "walking.json").read_text())}
    assert result["full_route"]["success"] and result["full_route"]["checkpoints"] == 0
    assert all(v < .0001 for v in error.values()), dict(error)
    return result


if __name__ == "__main__":
    run = Path(sys.argv[1])
    result = check(run)
    (run / "verification.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result["sample_count"], result["observations"], result["max_component_error"])
