"""Check the composed creek against the original fixed-rate trace and live player."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from pxr import Usd, UsdGeom, UsdShade

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from simulation.creek_flow import FLOW, MATERIAL, TEXTURES, WATER_MESHES
from simulation.native_gameplay import NativeGameplay


def verify(scene, reference, pose_file):
    stage = Usd.Stage.Open(str(scene))
    trace = json.loads(reference.read_text())
    changes = dict(trace["uv_changes"])
    expected = np.array([changes[max(t for t in changes if t <= i)] for i in range(trace["frames"] + 1)])
    codes_per_tick = stage.GetTimeCodesPerSecond() / trace["ticks_hz"]
    shift = stage.GetAttributeAtPath(FLOW + ".inputs:translation")
    observed = np.array([-shift.Get(t * codes_per_tick)[1] for t in range(len(expected))])
    max_error = float(np.abs(observed - expected).max())
    # USD's single-precision lerp can move identical endpoints by one ULP.
    # One hundredth of the smallest released step distinguishes motion from that roundoff.
    motion_threshold = float(np.diff(expected)[np.diff(expected) > 0].min()) / 100
    observed_steps = np.flatnonzero(np.abs(np.diff(observed)) > motion_threshold)
    assert np.array_equal(observed_steps, np.flatnonzero(np.diff(expected)))
    assert max_error < 1e-7
    within_step = [abs(shift.Get((t - .5) * codes_per_tick)[1] + expected[t-1]) for t in range(1, len(expected))]
    assert max(within_step) < 1e-7
    for name in TEXTURES:
        channel = UsdShade.Shader.Get(stage, MATERIAL + "/" + name).GetInput("st")
        assert str(channel.GetConnectedSource()[0].GetPrim().GetPath()) == FLOW
    meshes = {}
    for path in WATER_MESHES:
        mesh = stage.GetPrimAtPath(path)
        st = UsdGeom.PrimvarsAPI(mesh).GetPrimvar("st")
        assert st.GetAttr().GetNumTimeSamples() == 0
        assert str(UsdShade.MaterialBindingAPI(mesh).ComputeBoundMaterial()[0].GetPath()) == MATERIAL
        meshes[path] = len(st.Get())

    # Use the normal player method and an actual released character/world sample.
    with pose_file.open() as stream:
        pose = json.loads(stream.readline())
    game = NativeGameplay(stage, scene.parent.parent, ROOT / "build/native-gameplay-resources", pose)
    phases = []
    for tick, paused, value in [(6, False, expected[6]), (7, True, expected[6]),
                                (120, True, expected[6]), (121, False, expected[13]), (240, False, .31415)]:
        pose.update(tick=tick, paused=paused, creek_v=float(value))
        game.update(pose)
        sampled = -shift.Get(tick * codes_per_tick)[1]
        assert abs(sampled - value) < 1e-7 and shift.GetNumTimeSamples() == 0
        phases.append(dict(tick=tick, paused=paused, source=float(value), scene=sampled))
    return dict(scene_sha256=hashlib.sha256(scene.read_bytes()).hexdigest(), original=str(reference.relative_to(ROOT)),
                reference_samples=len(expected), changes=len(observed_steps), motion_threshold=motion_threshold,
                max_uv_error=max_error, max_half_tick_hold_error=float(max(within_step)),
                reaches=meshes, texture_inputs=list(TEXTURES), live_clock_regression=phases)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    checks = ROOT / "build/native-gameplay-check"
    result = verify(ROOT / "build/native-scene/pond-preview/DOGWALK-World.usda",
                    checks / "water-reference/water-reference.json", checks / "continued-cue-route/samples.jsonl")
    cameras = json.loads((checks / "creek-sites/original.json").read_text())["views"]
    assert len(cameras) == 18
    for row in cameras:
        actual = row["material"]
        assert actual["bound"] == actual["lookup"] == actual["script"] == actual["native_state"]
    live_values = sorted({row["material"]["native_state"] for row in cameras})
    assert len(live_values) == 2 and live_values[1] > live_values[0] > 0
    result["original_player_camera_observations"] = len(cameras)
    result["original_and_live_player_offsets"] = live_values
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(result["reference_samples"], "samples,", result["changes"], "changes, max error", result["max_uv_error"])
