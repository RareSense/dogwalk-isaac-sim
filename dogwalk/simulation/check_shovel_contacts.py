"""Cast the recorded shovel blade's ground probes in the installed Isaac scene."""
import argparse
import json
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = args.candidate.resolve()
    ref = json.loads(args.fixture.read_text())
    identity = json.loads((root / "candidate.json").read_text())["build_id"]
    assert ref["candidate"] == identity
    sys.argv = sys.argv[:1]
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": True, "multi_gpu": False, "create_new_stage": False,
                         "extra_args": ["--/app/settings/persistent=false"]})
    success = False
    try:
        import omni.timeline
        import omni.usd
        from omni.physx import get_physx_scene_query_interface
        ctx = omni.usd.get_context()
        ctx.disable_save_to_recent_files()
        assert ctx.open_stage(str(root / "DOGWALK-Simulation/pond-preview/DOGWALK-World.usda"))
        stage = ctx.get_stage()
        stage.SetEditTarget(stage.GetSessionLayer())
        timeline = omni.timeline.get_timeline_interface()
        timeline.play()
        timeline.commit()
        for _ in range(90):
            app.update()
        query = get_physx_scene_query_interface()
        output = []
        for row in ref["samples"]:
            blade = row["shovel_tip"]
            x, y, z = blade["origin"]
            hits = []
            def collect(hit):
                path = str(hit.collision)
                if path.startswith(("/World/Environment/", "/World/Ground/")):
                    hits.append({"path":path, "height":float(hit.position[2]), "distance":float(hit.distance)})
                return True
            query.raycast_all((x, -z, y), (0., 0., -1.), 2.95, collect, True)
            hits.sort(key=lambda k: -k["height"])
            support = blade.get("support")
            nearest = min(hits, key=lambda h:abs(h["height"]-support[1])) if hits and support else None
            output.append({"tick":row["tick"], "original_y":support[1] if support else None,
                            "tip_y":blade["point"][1], "first_native":hits[0] if hits else None,
                            "matching_surface":nearest, "source_object":blade.get("object"),
                            "original_clearance_m":blade["point"][1]-support[1] if support else None,
                            "first_hit_error_m":abs(hits[0]["height"]-support[1]) if hits and support else None,
                            "nearest_hit_error_m":abs(nearest["height"]-support[1]) if nearest else None})
            if "first_solid" in blade:
                # The game's body rays use hit_from_inside=false. PhysX
                # reports a solid containing the origin at zero distance.
                positive = next((hit for hit in hits if hit["distance"] > 1e-5), None)
                output[-1]["original_unfiltered_object"] = blade["first_solid_object"]
                output[-1]["original_unfiltered_layers"] = blade["first_solid_layers"]
                output[-1]["first_all_solid_error_m"] = abs(hits[0]["height"]-blade["first_solid"][1]) if hits else None
                output[-1]["first_positive_distance_error_m"] = abs(positive["height"]-blade["first_solid"][1]) if positive else None
        errors = [r["first_hit_error_m"] for r in output if r["first_hit_error_m"] is not None]
        compatible = sum((r["nearest_hit_error_m"] is not None and r["nearest_hit_error_m"] < .001) or
                         (r["original_y"] is None and r["first_native"] is None) for r in output)
        result = {"candidate":identity, "samples":len(output), "original_solid_hits":sum(r["original_y"] is not None for r in output),
                  "first_solid_within_1mm":sum(e < .001 for e in errors),
                  "first_all_solid_within_1mm":sum(r.get("first_all_solid_error_m") is not None and r["first_all_solid_error_m"] < .001 for r in output),
                  "first_positive_distance_within_1mm":sum(r.get("first_positive_distance_error_m") is not None and r["first_positive_distance_error_m"] < .001 for r in output),
                  "any_native_support_or_matching_miss_within_1mm":compatible, "measurements":output,
                  "method":"Native PhysX stage raycasts use the same start and length as the original blade probe. Only environmental supports are reported. Additional robot collision surfaces retain their own paths."}
        args.output.write_text(json.dumps(result,indent=2)+"\n")
        success = True
    finally:
        app.close(exit_code=0 if success else 2)


if __name__ == "__main__":
    main()
