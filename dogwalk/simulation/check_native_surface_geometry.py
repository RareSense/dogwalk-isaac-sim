"""Compare a released-game footprint and ice trace with editable USD geometry."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from pxr import Usd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from isaac_objects import Z_UP
from simulation.native_gameplay import GroundMarks


def compare(run, candidate, assets):
    source = json.loads((run / "surface-observations.json").read_text())
    walking_result = run / "walking.json"
    walk = json.loads(walking_result.read_text()) if walking_result.is_file() else {}
    trace = run / "native-marks.jsonl"
    stage = Usd.Stage.CreateInMemory()
    native = GroundMarks(stage, assets)
    observations = {"Dog": 0, "Child": 0}
    measured_phases = set()
    max_error = 0.0
    max_alpha_error = 0.0
    ice_error = 0.0
    ice_vertices = 0
    samples = 0
    offsets = np.array([[-.5, -.5], [.5, -.5], [.5, .5], [-.5, .5]])
    for line in trace.open():
        frame = json.loads(line)
        marks = frame["marks"]
        native.update(marks)
        measured_phases.add(frame["phase"])
        samples += 1
        for actor, (mesh, uv, _) in native.meshes.items():
            entries = marks[actor]["marks"]
            visible = mesh.GetVisibilityAttr().Get() != "invisible"
            assert visible == bool(entries)
            if not entries:
                continue
            observations[actor] += len(entries)
            coordinates = offsets * np.array(marks[actor]["size"])
            corners = np.column_stack((coordinates[:, 0], np.zeros(4), coordinates[:, 1], np.ones(4)))
            poses = np.array([entry[0] for entry in entries]).reshape(-1, 3, 4)
            expected = (poses @ corners.T).transpose(0, 2, 1) @ Z_UP.T
            actual = np.array(mesh.GetPointsAttr().Get()).reshape(-1, 4, 3)
            assert actual.shape == expected.shape
            max_error = max(max_error, float(np.linalg.norm(actual - expected, axis=2).max()))
            # The printed atlas uses eight opacity bands on a four-by-two grid.
            centres = np.array(uv.Get()).reshape(-1, 4, 2).mean(axis=1)
            columns = np.floor(centres[:, 0] * 4)
            rows = np.floor((1 - centres[:, 1]) * 2)
            mirrored_opacity = (columns + rows * 4) / 7
            reference = np.array([m[2] for m in entries])
            max_alpha_error = max(max_alpha_error, float(np.abs(mirrored_opacity - reference).max()))
        lines = [points for points in marks["ice"] if len(points) >= 2]
        assert (native.ice.GetVisibilityAttr().Get() != "invisible") == bool(lines)
        if lines:
            expected_points = np.concatenate(lines) @ Z_UP.T
            actual_points = np.array(native.ice.GetPointsAttr().Get())
            assert list(native.ice.GetCurveVertexCountsAttr().Get()) == list(map(len, lines))
            ice_vertices += len(actual_points)
            ice_error = max(ice_error, float(np.linalg.norm(actual_points - expected_points, axis=1).max()))
    assert min(observations.values()) > 0 and ice_vertices > 0 and max_error < .0001 and ice_error < .0001
    completed = source["footprints_completed"]
    lifetimes = {}
    for actor, events in completed.items():
        values = np.asarray(events)
        lifetimes[actor] = {"completed": len(events), "min_lifetime_ticks": int(values[:, 0].min()),
                            "max_lifetime_ticks": int(values[:, 0].max()),
                            "median_first_fade_ticks": float(np.median(values[:, 2]))}
    assert all(set(terrain) >= {"NONE", "SNOW", "ICE"} for terrain in source["time_in_terrain_ticks"].values())
    return {"candidate": candidate, "source": "DOGWALK v1.0.4 with Metal Forward+ and ordinary controller input",
            "full_source_playthrough_recorded": bool(walk.get("success")),
            "source_phase_ticks": source["tick"], "trace_samples": samples, "phases": sorted(measured_phases),
            "trace_sha256": hashlib.sha256(trace.read_bytes()).hexdigest(), "visible_print_observations": observations,
            "max_print_corner_error_m": max_error, "max_native_atlas_opacity_difference": max_alpha_error,
            "source_footsteps_created": source["footprints_created"], "footprint_lifetime": lifetimes,
            "original_terrain_exposure_ticks": source["time_in_terrain_ticks"],
            "marks_created_on_ice_or_deep_snow": source["unexpected_terrain_at_creation"],
            "ice_vertices_checked": ice_vertices, "max_ice_position_error_m": ice_error,
            "maximum_observed_source_ice_line_age_ms": source["maximum_ice_line_age_ms"],
            "early_branch_bark": source["early_bark"], "renderer": source["renderer"],
            "source_actor_states": source["actor_states_in_ticks"],
            "audio_player_starts": source["audio_player_starts_by_path"],
            "source_engine_audio_driver": "Dummy. Player starts identify game events. Recorded waveform is in the Windows media evidence."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build = json.loads((ROOT / "build/native-gameplay-check/candidate.json").read_text())["build_id"]
    result = compare(args.run, build, ROOT / "build/native-gameplay-resources")
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(args.output, result["visible_print_observations"], result["footprint_lifetime"])
