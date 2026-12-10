"""Verify saved-game continuation against an independently launched retail game."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from pxr import Usd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from simulation.native_gameplay import NativeGameplay


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("evidence", type=Path)
    folder = args.parse_args().evidence.resolve()
    candidate = json.loads((folder / "package.json").read_text())["candidate"]
    result = {"candidate": candidate, "method": "Official macOS game and packaged Windows gameplay process loaded identical save bytes using the Continue button. Compared the restored state with editable meshes and gate colliders in this candidate.", "scenarios": {}}
    for side in ("before", "after"):
        windows = folder / ("saves-" + side)
        original = json.loads((folder / ("stock-continue-" + side) / "original-continue.json").read_text())
        records = json.loads((windows / "receipt.json").read_text())
        assert candidate == records["candidate"]
        phases = {row["mode"]: row for row in records["phases"]}
        saved = (windows / "write.save").read_bytes()
        assert original["save_sha256"] == hashlib.sha256(saved).hexdigest()
        loaded = phases["continue"]
        obs = loaded["restored_details"]
        world = original["world"]
        event = next(v for v in loaded["events"] if v[1] == "restored items")
        named = dict(zip(("branch", "tennis_ball", "shovel", "traffic_cone"), (event[2][str(i)] for i in range(11, 15))))
        assert named == world["items"] and event[4] == world["gate"][2]
        stage = Usd.Stage.Open(str(ROOT / "build/native-scene/pond-preview/DOGWALK-World.usda"))
        stage.SetEditTarget(stage.GetSessionLayer())
        with (ROOT / "build/native-gameplay-check/quest-transitions-confirmed/transition-poses.jsonl").open() as poses:
            first = json.loads(poses.readline())
        native = NativeGameplay(stage, ROOT / "build/native-scene", ROOT / "build/native-gameplay-resources", first).props
        native.update(world)
        for key, source in world["parts"].items():
            expected = source["visible"] and np.linalg.norm(np.asarray(source["m"]).reshape(3, 4)[:, :3]) > .001
            assert (native.parts[key].root.ComputeVisibility() != "invisible") == expected, key
        for key, visible in obs["decorations"].items():
            assert world["parts"][key]["visible"] == visible, key
        assert [native.gate_colliders[k].Get() for k in ("CLOSED", "OPEN")] == world["gate"][:2]
        for field in ("leash_points", "leash_snaps", "leash_relations", "child_offset_m"):
            assert obs[field] == original[field], field
        assert original["dog_offset_m"] == next(x[-1] for x in loaded["events"] if x[1].startswith("first loaded dog"))
        assert obs["observed_child"] == original["child"]
        ending = phases["finish"]["end_of_continued_walk"]
        assert ending["success"] and ending["checkpoints"] == 0 and ending["credit_slides_seen"] == 25
        ball = "tennis_ball/GEO_tennis_ball"
        result["scenarios"][side] = {"save_sha256": original["save_sha256"], "ownership": named,
            "gate": world["gate"], "decorations": len(obs["decorations"]), "native_meshes": len(native.parts),
            "dog_spawn_error_m": original["dog_offset_m"], "child_spawn_error_m": obs["child_offset_m"],
            "child_fields": original["child"], "leash_points": obs["leash_points"], "leash_snaps": obs["leash_snaps"],
            "leash_relations": obs["leash_relations"], "ball_visible_at_save": phases["write"]["restored_details"]["decorations"][ball],
            "ball_visible_after_continue": obs["decorations"][ball], "ending": ending}
    (folder / "save-comparison.json").write_text(json.dumps(result, indent=2) + "\n")
    print("Checked two independent retail saves and both completed endings")


if __name__ == "__main__":
    main()
