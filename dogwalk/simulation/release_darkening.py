"""LOOK-02: the release's negative (darkening) lights, which RTX cannot render, as a per-vertex colour factor.

    python simulation/release_darkening.py [--json <out>]     # the inventory, from the release source

The released world (.source/source/levels/world.tscn) darkens pools of ground with negative SpotLight3Ds: 6.3 m
up, pointing down, energy 3, range 10 m, 27 degrees. Most hang in plain groups (LightsClearingDarken,
LightsHubDarken, LightsPondDarken) and are always on. The rest are children of LightArea nodes (light_area.gd),
which fade them over FADE_TIME as the player enters or leaves. RTX has no subtractive light, so the converter
(native_effects.light) gives them zero intensity and the native stage is brighter there than the game.

Godot shades the paper with diffuse_burley and these lights have light_specular 0, so a negative light takes
colour x energy x attenuation x N.L out of a surface's diffuse light. The units are Godot's: a directional light
of energy 1 at normal incidence gives 1, because Godot multiplies light energy by pi and its diffuse BRDF by
1/pi. The attenuation is Godot's own (scene_forward_lights_inc.glsl): distance (1 - (d/range)^4)^2 / d^decay,
and for spots the cone 1 - rim^angle_attenuation. Burley's view-dependent terms are left out.

A path tracer cannot subtract light, but it can scale the albedo the light falls on. The release shows
albedo x (E - D) where RTX shows albedo x E, so the paper colour times (E - D) / E matches wherever E, the
positive diffuse light, is known. `positive_light` estimates E from the release's sky and directional lights
without shadows, so in shadow this darkens less than the game does. The release also fades these lights out
with camera distance (distance_fade_enabled, from about 40 m); a per-vertex factor is always on.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from simulation.release_sky import GODOT_TO_NATIVE, WORLD, _numbers, srgb_to_linear  # noqa: E402

LIGHT_TYPES = ("SpotLight3D", "OmniLight3D")
LIGHT_AREA_SCRIPT = "light_area.gd"
# Godot 4.4 property defaults (light_3d.cpp) for what the release leaves unset.
DEFAULTS = {"light_energy": "1.0", "light_color": "Color(1, 1, 1, 1)", "spot_range": "5.0", "spot_angle": "45.0",
            "spot_attenuation": "1.0", "spot_angle_attenuation": "1.0", "omni_range": "5.0", "omni_attenuation": "1.0"}
# A node header; instanced nodes have no type, and groups=[...] puts brackets inside the header.
NODE = re.compile(r'^\[node name="([^"]+)"(?: type="([^"]+)")?(?: parent="([^"]*)")?.*\]$', re.M)


@dataclass(frozen=True)
class NegativeLight:
    path: str                  # node path under the level root
    group: str                 # its parent node
    dynamic: bool              # under a LightArea, which fades it with the player
    spot: bool
    position: np.ndarray       # stage (Z up), metres
    axis: np.ndarray           # the direction a spot shines, stage
    range_m: float
    decay: float               # spot_attenuation / omni_attenuation
    cos_angle: float           # cos(spot_angle); -1 for an omni light
    angle_attenuation: float
    darkening: np.ndarray      # linear colour x energy, taken away


def _nodes(text: str):
    """(path, type, properties) of every node in a .tscn, paths relative to the scene root."""
    marks = list(NODE.finditer(text))
    for i, mark in enumerate(marks):
        name, kind, parent = mark.group(1), mark.group(2), mark.group(3)
        body = text[mark.end():marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        body = body[:m.start()] if (m := re.search(r"^\[", body, re.M)) else body
        path = name if parent in (None, "") else (name if parent == "." else f"{parent}/{name}")
        if parent is None:
            path = ""                                                   # the scene root itself
        yield path, kind, dict(re.findall(r"^(\w+) = (.+)$", body, re.M))


def _matrix(properties: dict) -> np.ndarray:
    m = np.eye(4)
    if "transform" in properties:
        values = _numbers(properties["transform"])
        m[:3, :3] = np.array(values[:9]).reshape(3, 3)                  # Godot writes the basis by rows
        m[:3, 3] = values[9:12]
    return m


def negative_lights(world: Path = WORLD) -> list[NegativeLight]:
    text = Path(world).read_text(encoding="utf-8")
    scripts = {sid for path, sid in re.findall(r'\[ext_resource type="Script"[^\]]*path="([^"]+)"[^\]]*id="([^"]+)"', text)
               if path.endswith(LIGHT_AREA_SCRIPT)}
    nodes = {path: (kind, props) for path, kind, props in _nodes(text)}
    light_area = {path for path, (_, props) in nodes.items()
                  if any(f'ExtResource("{sid}")' in props.get("script", "") for sid in scripts)}

    def world_matrix(path: str) -> np.ndarray:
        m = np.eye(4)
        parts = path.split("/") if path else []
        for depth in range(1, len(parts) + 1):                          # root first, the node last
            m = m @ _matrix(nodes.get("/".join(parts[:depth]), ("", {}))[1])
        return m

    lights = []
    for path, (kind, props) in nodes.items():
        if kind not in LIGHT_TYPES or props.get("light_negative") != "true":
            continue
        p = DEFAULTS | props
        m = world_matrix(path)
        spot = kind == "SpotLight3D"
        ancestors = {"/".join(path.split("/")[:i]) for i in range(1, path.count("/") + 1)}
        lights.append(NegativeLight(
            path=path, group=path.rsplit("/", 1)[0], dynamic=bool(ancestors & light_area), spot=spot,
            position=GODOT_TO_NATIVE @ m[:3, 3], axis=GODOT_TO_NATIVE @ (-m[:3, 2] / np.linalg.norm(m[:3, 2])),
            range_m=float(p["spot_range" if spot else "omni_range"]),
            decay=float(p["spot_attenuation" if spot else "omni_attenuation"]),
            cos_angle=math.cos(math.radians(float(p["spot_angle"]))) if spot else -1.0,
            angle_attenuation=float(p["spot_angle_attenuation"]),
            darkening=srgb_to_linear(_numbers(p["light_color"])[:3]) * float(p["light_energy"])))
    return lights


def attenuation(points: np.ndarray, light: NegativeLight) -> tuple[np.ndarray, np.ndarray]:
    """Godot's attenuation of `light` at each point (N, 3) and the unit direction from the point to the light."""
    rel = light.position - points
    d = np.linalg.norm(rel, axis=1)
    to_light = rel / np.maximum(d, 1e-9)[:, None]
    falloff = np.maximum(1.0 - (d / light.range_m) ** 4, 0.0) ** 2 * np.maximum(d, 1e-4) ** -light.decay
    if light.spot:
        scos = np.maximum(-to_light @ light.axis, light.cos_angle)
        rim = np.maximum(1e-4, (1.0 - scos) / (1.0 - light.cos_angle))
        falloff = falloff * (1.0 - rim ** light.angle_attenuation)
    return falloff, to_light


def darkening(points: np.ndarray, normals: np.ndarray, lights) -> np.ndarray:
    """The diffuse light (N, 3, Godot units) the negative lights take away at each point."""
    points, normals = np.asarray(points, float), np.asarray(normals, float)
    total = np.zeros((len(points), 3))
    for light in lights:
        near = np.linalg.norm(points - light.position, axis=1) < light.range_m
        if not near.any():
            continue
        falloff, to_light = attenuation(points[near], light)
        total[near] += (falloff * np.maximum((normals[near] * to_light).sum(1), 0.0))[:, None] * light.darkening
    return total


def hemisphere(samples: int = 512) -> np.ndarray:
    """Directions spread evenly over the sphere (a Fibonacci lattice), for averaging sky light."""
    i = np.arange(samples) + 0.5
    z = 1.0 - 2.0 * i / samples
    phi = math.pi * (3.0 - math.sqrt(5.0)) * i
    r = np.sqrt(1.0 - z * z)
    return np.column_stack([r * np.cos(phi), r * np.sin(phi), z])


def ambient(normals: np.ndarray, sky, samples: int = 512) -> np.ndarray:
    """The sky's cosine-weighted mean radiance on surfaces facing `normals` (N, 3): Godot's ambient light from the
    radiance map, which carries the environment's background energy."""
    normals = np.asarray(normals, float)
    directions = hemisphere(samples)
    radiance = np.asarray(sky.radiance(directions), float) * sky.background_energy      # (S, 3)
    cosine = np.maximum(normals @ directions.T, 0.0)                                   # (N, S)
    return cosine @ radiance / np.maximum(cosine.sum(1, keepdims=True), 1e-9)


def direct(normals: np.ndarray, sky) -> np.ndarray:
    """Each directional light's colour x energy x N.L, summed (N, 3); no shadows."""
    normals = np.asarray(normals, float)
    return sum(np.maximum(normals @ np.asarray(light.direction), 0.0)[:, None] * np.asarray(light.radiance)
               for light in sky.lights)


def positive_light(normals: np.ndarray, sky, samples: int = 512) -> np.ndarray:
    """The release's positive diffuse light (N, 3, Godot units) on surfaces facing `normals`, without shadows."""
    return ambient(normals, sky, samples) + direct(normals, sky)


def ambient_basis(normals: np.ndarray) -> np.ndarray:
    """The terms the material fits the sky's ambient light with: 1, x, y, z, z^2 of the world normal."""
    n = np.asarray(normals, float)
    return np.column_stack([np.ones(len(n)), n[:, 0], n[:, 1], n[:, 2], n[:, 2] ** 2])


def ambient_fit(sky, samples: int = 512) -> tuple[np.ndarray, float]:
    """Least-squares coefficients (5, 3) of `ambient_basis` for the sky's ambient light, and the fit's RMS error."""
    normals = hemisphere(samples)
    target = ambient(normals, sky, samples)
    basis = ambient_basis(normals)
    coefficients = np.linalg.lstsq(basis, target, rcond=None)[0]
    return coefficients, float(np.sqrt(np.mean((basis @ coefficients - target) ** 2)))


def regions(lights, margin: float = 0.0) -> list[tuple[np.ndarray, np.ndarray]]:
    """Per group, the box its lights can reach (positions +- range), so far points skip the lights."""
    boxes = []
    for group in sorted({light.group for light in lights}):
        members = [light for light in lights if light.group == group]
        lo = np.min([light.position - light.range_m for light in members], axis=0) - margin
        hi = np.max([light.position + light.range_m for light in members], axis=0) + margin
        boxes.append((lo, hi))
    return boxes


def mdl_module(lights, sky) -> str:
    """MDL source for the material side: `light_left(world position, world normal)`, the colour factor of the
    always-on negative lights, with the sky's ambient as fitted by `ambient_fit`."""
    lights = [light for light in lights if not light.dynamic]
    if not all(light.spot for light in lights):
        raise ValueError("the material code only has Godot's spot falloff; add the omni form before using omni lights")
    coefficients, rms = ambient_fit(sky)
    f3 = lambda v: "float3({:.6g}, {:.6g}, {:.6g})".format(*np.asarray(v, float))
    array = lambda kind, values: f"{kind}[]({', '.join(values)})"
    sized = lambda kind, values: f"const {kind}[{len(values)}]"
    boxes = regions(lights)
    lines = [
        "mdl 1.8;",
        "import ::math::*;",
        "",
        "// Generated by simulation/release_darkening.py from the release's world.tscn; do not edit by hand.",
        f"// The release's {len(lights)} always-on negative SpotLight3Ds as a colour factor (that module explains it).",
        f"// Sky ambient fitted on 1, x, y, z, z^2 of the world normal; RMS error {rms:.4f} (Godot units).",
        "",
        f"{sized('float3', [f3(l.position) for l in lights])} POSITIONS = {array('float3', [f3(l.position) for l in lights])};",
        f"{sized('float3', [f3(l.axis) for l in lights])} AXES = {array('float3', [f3(l.axis) for l in lights])};",
        f"{sized('float3', [f3(l.darkening) for l in lights])} DARKENING = {array('float3', [f3(l.darkening) for l in lights])};",
        f"{sized('float', [f'{l.range_m:.6g}' for l in lights])} RANGES = {array('float', [f'{l.range_m:.6g}' for l in lights])};",
        f"{sized('float', [f'{l.decay:.6g}' for l in lights])} DECAYS = {array('float', [f'{l.decay:.6g}' for l in lights])};",
        f"{sized('float', [f'{l.cos_angle:.8g}' for l in lights])} COS_ANGLES = {array('float', [f'{l.cos_angle:.8g}' for l in lights])};",
        f"{sized('float', [f'{l.angle_attenuation:.6g}' for l in lights])} ANGLE_ATTENUATIONS = {array('float', [f'{l.angle_attenuation:.6g}' for l in lights])};",
        f"{sized('float3', [f3(lo) for lo, _ in boxes])} BOX_LOW = {array('float3', [f3(lo) for lo, _ in boxes])};",
        f"{sized('float3', [f3(hi) for _, hi in boxes])} BOX_HIGH = {array('float3', [f3(hi) for _, hi in boxes])};",
        f"{sized('float3', [f3(c) for c in coefficients])} AMBIENT = {array('float3', [f3(c) for c in coefficients])};",
        f"{sized('float3', [f3(l.direction) for l in sky.lights])} SUN_DIRECTIONS = {array('float3', [f3(l.direction) for l in sky.lights])};",
        f"{sized('float3', [f3(l.radiance) for l in sky.lights])} SUN_COLOURS = {array('float3', [f3(l.radiance) for l in sky.lights])};",
        "",
        "// The release's positive diffuse light on a surface facing n, without shadows.",
        "float3 positive_light(float3 n)",
        "{",
        "    float3 light = AMBIENT[0] + AMBIENT[1] * n.x + AMBIENT[2] * n.y + AMBIENT[3] * n.z + AMBIENT[4] * n.z * n.z;",
        f"    for (int i = 0; i < {len(sky.lights)}; ++i)",
        "        light += SUN_COLOURS[i] * math::max(math::dot(n, SUN_DIRECTIONS[i]), 0.0);",
        "    return light;",
        "}",
        "",
        "// Share of the diffuse light the negative lights leave at world point p on a surface facing n (Godot's",
        "// spot attenuation, scene_forward_lights_inc.glsl).",
        "export float3 light_left(float3 p, float3 n)",
        "{",
        "    bool inside = false;",
        f"    for (int b = 0; b < {len(boxes)}; ++b)",
        "        inside = inside || (p.x >= BOX_LOW[b].x && p.y >= BOX_LOW[b].y && p.z >= BOX_LOW[b].z &&",
        "                        p.x <= BOX_HIGH[b].x && p.y <= BOX_HIGH[b].y && p.z <= BOX_HIGH[b].z);",
        "    if (!inside)",
        "        return float3(1.0);",
        "    float3 taken = float3(0.0);",
        f"    for (int i = 0; i < {len(lights)}; ++i) {{",
        "        float3 rel = POSITIONS[i] - p;",
        "        float d = math::length(rel);",
        "        if (d >= RANGES[i])",
        "            continue;",
        "        float3 l = rel / math::max(d, 1.0e-9);",
        "        float nd = d / RANGES[i];",
        "        nd = nd * nd;",
        "        nd = nd * nd;",
        "        float falloff = math::pow(math::max(1.0 - nd, 0.0), 2.0) * math::pow(math::max(d, 1.0e-4), -DECAYS[i]);",
        "        float scos = math::max(math::dot(-l, AXES[i]), COS_ANGLES[i]);",
        "        float rim = math::max(1.0e-4, (1.0 - scos) / (1.0 - COS_ANGLES[i]));",
        "        falloff *= 1.0 - math::pow(rim, ANGLE_ATTENUATIONS[i]);",
        "        taken += DARKENING[i] * (falloff * math::max(math::dot(n, l), 0.0));",
        "    }",
        "    float3 light = math::max(positive_light(n), float3(1.0e-6));",
        "    return math::saturate((light - taken) / light);",
        "}",
        "",
    ]
    return "\n".join(lines)


def factor(points: np.ndarray, normals: np.ndarray, lights, sky) -> np.ndarray:
    """Per-point colour factor in [0, 1] that stands in for the negative lights: (E - D) / E."""
    taken = darkening(points, normals, lights)
    light = np.maximum(positive_light(normals, sky), 1e-6)
    return np.clip((light - taken) / light, 0.0, 1.0)


def inventory(lights) -> dict:
    groups = Counter((light.group, light.dynamic) for light in lights)
    return {"negative_lights": len(lights), "static": sum(not light.dynamic for light in lights),
            "dynamic": sum(light.dynamic for light in lights),
            "groups": [{"group": group, "dynamic": dynamic, "lights": n} for (group, dynamic), n in sorted(groups.items())],
            "lights": [{"path": light.path, "dynamic": light.dynamic, "position": light.position.round(3).tolist(),
                        "axis": light.axis.round(4).tolist(), "range_m": light.range_m,
                        "angle_deg": round(math.degrees(math.acos(light.cos_angle)), 3) if light.spot else None,
                        "darkening": light.darkening.round(4).tolist()} for light in lights]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--world", type=Path, default=WORLD)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--mdl", type=Path, help="write the material module (simulation/mdl/release_darkening.mdl)")
    args = parser.parse_args()
    lights = negative_lights(args.world)
    report = inventory(lights)
    if args.json:
        args.json.write_text(json.dumps(report, indent=1), encoding="utf-8")
    if args.mdl:
        from simulation.release_sky import ReleaseSky
        sky = ReleaseSky.load(args.world)
        args.mdl.write_text(mdl_module(lights, sky), encoding="utf-8")
        report["ambient_fit_rms"] = round(ambient_fit(sky)[1], 5)
    print(json.dumps({k: v for k, v in report.items() if k != "lights"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
