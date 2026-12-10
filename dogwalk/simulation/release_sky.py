"""The release's sky for the native stage's dome light (checklist LOOK-02, WORLD-03, WORLD-04).

    python simulation/release_sky.py [--out release-sky.hdr] [--width 1024] [--axes dome-axes.json]
                                     [--sky release-sky.json | --save release-sky.json]

The release lights its world with Godot's ProceduralSkyMaterial (source/levels/world.tscn). Its ambient light
and its reflections both come from that sky (ambient_light_source and reflected_light_source = sky), and the
material's energy_multiplier is 5: the zenith is (0.136, 0.217, 0.716) in linear light, times 5, a bright and
saturated blue that lights every shadow blue and fills the pond's and the creek's reflections. The native
stage's dome is one flat, paler colour (0.64, 0.79, 1) with nothing below the horizon.

ReleaseSky evaluates Godot 4.4's ProceduralSkyMaterial shader (scene/resources/3d/sky_material.cpp) with the
release's values, for directions in the native stage (Z up):
- the horizon-to-zenith gradient (sky_curve) and the ground below the horizon (ground_curve), all times the
  material's energy_multiplier (the shader's `exposure`);
- each directional light's halo within sun_angle_max of it (servers/.../sky.cpp: the light's +Z axis, its
  linear colour times its energy, negative for negative lights; the release's lights have no angular size);
- the cloud cover (sky_cover): a seamless NoiseTexture2D of FastNoiseLite noise through a colour ramp
  (godot_noise.py), sRGB-decoded and sampled bilinearly at Godot's panorama coordinates, added above the horizon
  (white clouds over about a fifth of the sky);
- the environment's background_energy_multiplier (0.5), which Godot applies to the sky it lights and
  reflects with too (render_forward_clustered.cpp, sky_brightness_multiplier).
So the clear zenith the release lights with is (0.34, 0.54, 1.78), and its clouds add 2.5 to every channel.

Units: Godot multiplies a directional light's energy by pi against its BRDF's 1/pi (light_storage.cpp), so a
white surface facing a light of energy E shows E, and one under a uniform sky of radiance L shows L. The native
lights are the release's energies x 650 (native_effects, build_scene); with RTX's distant and dome lights in
the same physical units, the dome's intensity per unit of release radiance is 650/pi (dome_intensity).
check_release_sky.py measures RTX's two units and the dome's mapping on the laptop.

`latlong(width)` renders it as a latitude-longitude texture for the dome, in the dome's own frame as RTX maps
it (`dome_direction`; check_release_sky.py verifies the mapping on the RTX with an axis-coded texture), and
`write_hdr` saves it as Radiance RGBE (.hdr), which RTX's dome light reads.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from simulation.godot_noise import colour_ramp, noise_image, seamless_image  # noqa: E402
WORLD = ROOT / ".source/source/levels/world.tscn"
# Godot's Y-up frame to the native stage's Z-up frame (game_world.Z_UP): (x, y, z) -> (x, -z, y).
GODOT_TO_NATIVE = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])
# ProceduralSkyMaterial's own defaults (sky_material.cpp) for what the release leaves unset.
DEFAULTS = {"sky_top_color": "Color(0.385, 0.454, 0.55, 1)", "sky_horizon_color": "Color(0.6463, 0.6558, 0.6708, 1)",
            "sky_curve": "0.15", "sky_energy_multiplier": "1.0", "ground_bottom_color": "Color(0.2, 0.169, 0.133, 1)",
            "ground_horizon_color": "Color(0.6463, 0.6558, 0.6708, 1)", "ground_curve": "0.02",
            "ground_energy_multiplier": "1.0", "sun_angle_max": "30.0", "sun_curve": "0.15", "energy_multiplier": "1.0"}


def srgb_to_linear(c):
    c = np.asarray(c, float)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _numbers(value: str) -> list[float]:
    """The numbers of a Godot value such as Color(...), Transform3D(...) or PackedFloat32Array(...)."""
    inner = value[value.index("(") + 1:value.rindex(")")] if "(" in value else value
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?", inner)]


def _block(text: str, header: str) -> dict:
    """The `key = value` lines of the .tscn section whose header line starts with `header`."""
    start = text.index(header)
    body = text[text.index("\n", start) + 1:]
    end = re.search(r"^\[", body, re.M)
    return dict(re.findall(r"^(\w+) = (.+)$", body[:end.start()] if end else body, re.M))


@dataclass(frozen=True)
class SkyLight:
    """A directional light as Godot hands it to the sky shader."""
    direction: np.ndarray   # unit vector towards the light, native frame
    radiance: np.ndarray    # linear colour times energy (negative for a negative light)
    size: float = 0.0       # tan of the angular diameter (0: no disc)


@dataclass(frozen=True)
class SkyCover:
    """The sky material's sky_cover: a NoiseTexture2D (FastNoiseLite noise through a colour ramp) and its modulate."""
    frequency: float
    invert: bool = False
    seamless: bool = False
    skirt: float = 0.1
    size: tuple = (512, 512)
    offsets: tuple = (0.0, 1.0)
    colours: tuple = ((0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0))
    modulate: tuple = (1.0, 1.0, 1.0, 1.0)

    def texture(self) -> np.ndarray:
        """The cover as the sky shader reads it: linear RGBA float32 (rgb decoded from sRGB, alpha as stored)."""
        width, height = self.size
        grey = (seamless_image(width, height, self.frequency, self.invert, self.skirt) if self.seamless
                else noise_image(width, height, self.frequency, self.invert))
        rgba = colour_ramp(grey, self.offsets, self.colours).astype(np.float32) / 255.0
        rgba[..., :3] = srgb_to_linear(rgba[..., :3])
        return rgba

    def sample(self, texture: np.ndarray, directions_godot: np.ndarray) -> np.ndarray:
        """sky_cover.rgb * modulate.rgb * sky_cover.a * modulate.a at Godot's panorama coordinates
        (atan(x, -z) / 2pi, acos(y) / pi), bilinear and repeating."""
        d = directions_godot
        u = np.arctan2(d[..., 0], -d[..., 2])
        u = np.where(u < 0, u + 2 * np.pi, u) / (2 * np.pi)
        v = np.arccos(np.clip(d[..., 1], -1.0, 1.0)) / np.pi
        height, width = texture.shape[:2]
        x, y = u * width - 0.5, v * height - 0.5
        x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
        fx, fy = (x - x0)[..., None], (y - y0)[..., None]
        at = lambda xi, yi: texture[yi % height, xi % width]
        texel = (at(x0, y0) * (1 - fx) * (1 - fy) + at(x0 + 1, y0) * fx * (1 - fy)
                 + at(x0, y0 + 1) * (1 - fx) * fy + at(x0 + 1, y0 + 1) * fx * fy)
        modulate = np.asarray(self.modulate, float)
        return texel[..., :3] * modulate[:3] * (texel[..., 3:4] * modulate[3])

    @classmethod
    def load(cls, text: str, material: dict) -> "SkyCover | None":
        """The cover a ProceduralSkyMaterial names (sky_cover = SubResource("...")), from the .tscn text."""
        found = re.fullmatch(r'SubResource\("([^"]+)"\)', material.get("sky_cover", ""))
        if not found:
            return None
        texture = _block(text, f'[sub_resource type="NoiseTexture2D" id="{found[1]}"')
        resource = lambda key: re.fullmatch(r'SubResource\("([^"]+)"\)', texture.get(key, ""))
        noise = _block(text, f'[sub_resource type="FastNoiseLite" id="{resource("noise")[1]}"')
        unsupported = set(noise) - {"frequency"}
        if unsupported or texture.get("normalize", "true") != "false" or texture.get("in_3d_space") == "true":
            raise ValueError(f"cloud cover settings godot_noise.py does not reproduce: {sorted(unsupported)}")
        offsets, colours = (0.0, 1.0), ((0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0))
        if ramp := resource("color_ramp"):
            gradient = _block(text, f'[sub_resource type="Gradient" id="{ramp[1]}"')
            offsets = tuple(_numbers(gradient["offsets"]))
            flat = _numbers(gradient["colors"])
            colours = tuple(tuple(flat[i:i + 4]) for i in range(0, len(flat), 4))
        modulate = tuple(_numbers(material["sky_cover_modulate"])) if "sky_cover_modulate" in material else (1, 1, 1, 1)
        return cls(frequency=float(noise.get("frequency", "0.01")), invert=texture.get("invert") == "true",
                   seamless=texture.get("seamless") == "true", skirt=float(texture.get("seamless_blend_skirt", "0.1")),
                   size=(int(texture.get("width", "512")), int(texture.get("height", "512"))),
                   offsets=offsets, colours=colours, modulate=modulate)


@dataclass(frozen=True)
class ReleaseSky:
    top: np.ndarray
    horizon: np.ndarray
    curve: float
    sky_energy: float
    ground_bottom: np.ndarray
    ground_horizon: np.ndarray
    ground_curve: float
    ground_energy: float
    sun_angle_max: float    # radians
    sun_curve: float
    exposure: float         # the material's energy_multiplier
    background_energy: float = 1.0   # the environment's background_energy_multiplier
    lights: tuple = field(default_factory=tuple)
    cover: SkyCover | None = None

    @classmethod
    def load(cls, world: Path = WORLD) -> "ReleaseSky":
        text = Path(world).read_text(encoding="utf-8")
        sky = DEFAULTS | _block(text, '[sub_resource type="ProceduralSkyMaterial"')
        environment = _block(text, '[sub_resource type="Environment"')
        lights = []
        for name in ("Sun", "SunSoft", "EnvironmentLights", "EnvironmentLights2"):
            node = _block(text, f'[node name="{name}" type="DirectionalLight3D"')
            if node.get("sky_mode") == "1":   # DirectionalLight3D.SKY_MODE_LIGHT_ONLY
                continue
            basis = np.array(_numbers(node["transform"])[:9]).reshape(3, 3)   # Godot writes the basis by rows
            towards = basis[:, 2] / np.linalg.norm(basis[:, 2])
            sign = -1.0 if node.get("light_negative") == "true" else 1.0
            colour = srgb_to_linear(_numbers(node.get("light_color", "Color(1, 1, 1, 1)"))[:3])
            angle = float(node.get("light_angular_distance", "0"))
            lights.append(SkyLight(GODOT_TO_NATIVE @ towards, sign * float(node.get("light_energy", "1")) * colour,
                                   float(np.tan(np.radians(angle))) if angle > 0 else 0.0))
        colour = lambda key: srgb_to_linear(_numbers(sky[key])[:3])
        return cls(top=colour("sky_top_color"), horizon=colour("sky_horizon_color"), curve=float(sky["sky_curve"]),
                   sky_energy=float(sky["sky_energy_multiplier"]), ground_bottom=colour("ground_bottom_color"),
                   ground_horizon=colour("ground_horizon_color"), ground_curve=float(sky["ground_curve"]),
                   ground_energy=float(sky["ground_energy_multiplier"]),
                   sun_angle_max=float(np.radians(float(sky["sun_angle_max"]))), sun_curve=float(sky["sun_curve"]),
                   exposure=float(sky["energy_multiplier"]),
                   background_energy=float(environment.get("background_energy_multiplier", "1.0")), lights=tuple(lights),
                   cover=SkyCover.load(text, sky))

    def save(self, path: Path) -> Path:
        """The sky's values as JSON, so the laptop can make the texture without the release source."""
        plain = lambda v: v.tolist() if isinstance(v, np.ndarray) else v
        data = {k: plain(v) for k, v in self.__dict__.items() if k not in ("lights", "cover") and not k.startswith("_")}
        data["lights"] = [{k: plain(v) for k, v in light.__dict__.items()} for light in self.lights]
        data["cover"] = dict(self.cover.__dict__) if self.cover else None
        Path(path).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        return Path(path)

    @classmethod
    def read(cls, path: Path) -> "ReleaseSky":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        lights = tuple(SkyLight(np.array(l["direction"]), np.array(l["radiance"]), l["size"]) for l in data.pop("lights"))
        cover = data.pop("cover", None)
        cover = SkyCover(**{k: tuple(map(tuple, v)) if k == "colours" else tuple(v) if isinstance(v, list) else v
                            for k, v in cover.items()}) if cover else None
        arrays = {k: np.array(v) if isinstance(v, list) else v for k, v in data.items()}
        return cls(**arrays, lights=lights, cover=cover)

    def cover_texture(self) -> np.ndarray | None:
        """The cloud texture (made once; it takes a few seconds)."""
        if self.cover is None:
            return None
        if "_cover_texture" not in self.__dict__:
            object.__setattr__(self, "_cover_texture", self.cover.texture())
        return self.__dict__["_cover_texture"]

    def radiance(self, directions: np.ndarray, clouds: bool = True) -> np.ndarray:
        """Linear radiance of the sky seen along unit `directions` (..., 3) of the native frame (Z up), as the
        release's sky shader computes it."""
        d = np.asarray(directions, float)
        up = np.clip(d[..., 2], -1.0, 1.0)
        v_angle = np.arccos(up)
        c = 1.0 - v_angle / (np.pi * 0.5)
        blend = np.clip(1.0 - np.power(np.clip(1.0 - c, 0.0, None), 1.0 / self.curve), 0.0, 1.0)[..., None]
        sky = (self.horizon + (self.top - self.horizon) * blend) * self.sky_energy
        for light in self.lights:
            angle = np.arccos(np.clip(d @ light.direction, -1.0, 1.0))[..., None]
            if light.size > 0:
                sky = np.where(angle < light.size, light.radiance, sky)
            c2 = (angle - light.size) / (self.sun_angle_max - light.size)
            mix = np.clip(1.0 - np.power(np.clip(1.0 - c2, 0.0, None), 1.0 / self.sun_curve), 0.0, 1.0)
            halo = light.radiance + (sky - light.radiance) * mix
            sky = np.where((angle >= light.size) & (angle < self.sun_angle_max), halo, sky)
        if clouds and self.cover is not None:
            godot = d @ GODOT_TO_NATIVE   # native to Godot: the transpose of GODOT_TO_NATIVE
            sky = sky + self.cover.sample(self.cover_texture(), godot) * self.sky_energy
        g = (v_angle - np.pi * 0.5) / (np.pi * 0.5)
        g_blend = np.clip(1.0 - np.power(np.clip(1.0 - g, 0.0, None), 1.0 / self.ground_curve), 0.0, 1.0)[..., None]
        ground = (self.ground_horizon + (self.ground_bottom - self.ground_horizon) * g_blend) * self.ground_energy
        return np.where((up >= 0.0)[..., None], sky, ground) * (self.exposure * self.background_energy)


# The native lights' intensity per unit of the release's light energy (native_effects, build_scene).
NATIVE_LIGHT_SCALE = 650.0


def dome_intensity(distant_unit: float = 1.0, dome_unit: float = 1.0) -> float:
    """The dome light's intensity for a texture in the release's radiance: NATIVE_LIGHT_SCALE / pi when RTX's
    distant light lights a white surface with intensity / pi and its dome shows intensity (physical units).
    `distant_unit` and `dome_unit` are RTX's measured HdrColor per unit of each (check_release_sky.py), relative
    to those expectations."""
    return NATIVE_LIGHT_SCALE / np.pi * distant_unit / dome_unit


# What check_release_sky.py leaves for the player (copied into its data folder) and look_study.py --sky.
CHECK, TEXTURE = "release-sky-check.json", "release-sky.hdr"


def missing_sky_files(folder: Path) -> str | None:
    """Why `folder` cannot give the dome the release's sky, or None when it can. The texture is made on the
    RTX laptop by check_release_sky.py, because RTX's dome mapping and units are measured there; a package
    built on the Mac only carries the sky's values (release-sky.json)."""
    missing = [name for name in (CHECK, TEXTURE) if not (Path(folder) / name).is_file()]
    if not missing:
        return None
    return (f"{', '.join(missing)} missing in {folder}: run simulation/check_release_sky.py <out> data/release-sky.json "
            f"on the RTX and copy its {CHECK} and {TEXTURE} into {folder}")


REFLECTIONS = "Reflections"   # suffix of the reflection-only dome's prim, beside the built dome


def put_on_dome(stage, folder: Path, dome_path: str = "/World/Sky", reflections_only: bool = False) -> dict:
    """Give the stage's dome the release's sky: `folder`'s release-sky.hdr (made with RTX's measured mapping),
    white, at the measured intensity per unit of the release's radiance (dome_intensity without one).

    With `reflections_only` the built dome keeps lighting the scene and the release's sky only shows in reflections
    (the creek's and the pond's mirrors, WORLD-04): a second dome with the built dome's transform (so the measured
    mapping holds) lights specular only (UsdLux inputs:diffuse 0), and the built dome stops reflecting (specular 0).
    Lighting everything with the release's sky made every look-study view worse (12-08 studies l/m: 23.1 -> 24.1)
    against light weights fitted for the built dome."""
    from pxr import Gf, Sdf, UsdGeom, UsdLux
    folder = Path(folder)
    if problem := missing_sky_files(folder):
        raise FileNotFoundError(problem)
    check = json.loads((folder / CHECK).read_text(encoding="utf-8"))
    texture = (folder / TEXTURE).resolve()
    intensity = float(check.get("dome_intensity_per_release_radiance") or dome_intensity())
    built = UsdLux.DomeLight(stage.GetPrimAtPath(dome_path))
    if reflections_only:
        dome = UsdLux.DomeLight.Define(stage, dome_path + REFLECTIONS)
        dome.AddTransformOp().Set(UsdGeom.Xformable(built.GetPrim()).GetLocalTransformation())
        dome.CreateDiffuseAttr(0.0)
        dome.CreateSpecularAttr(1.0)
        built.CreateSpecularAttr(0.0)
        dome.CreateColorAttr(Gf.Vec3f(1.0))
        dome.CreateIntensityAttr(intensity)
    else:
        dome = built
        dome.GetColorAttr().Set(Gf.Vec3f(1.0))
        dome.GetIntensityAttr().Set(intensity)
    dome.CreateTextureFileAttr().Set(Sdf.AssetPath(texture.as_posix()))
    dome.CreateTextureFormatAttr().Set(UsdLux.Tokens.latlong)
    return {"texture": str(texture), "intensity": intensity, "axes": check.get("axes"),
            "dome": str(dome.GetPath()), "reflections_only": reflections_only}


def unshadow_sky(stage, dome_path: str = "/World/Sky") -> list[str]:
    """Stop the sky dome, and the reflections dome beside it, casting shadows. The release lights with its sky as
    ambient that nothing occludes (world.tscn turns on neither SSAO nor SDFGI), while RTX shadows a dome like any
    light, so creases and the ground under raised paper rims go dark. Returns the domes changed."""
    from pxr import UsdLux
    changed = []
    for path in (dome_path, dome_path + REFLECTIONS):
        prim = stage.GetPrimAtPath(path)
        if prim and prim.IsA(UsdLux.DomeLight):
            UsdLux.ShadowAPI.Apply(prim).CreateShadowEnableAttr(False)
            changed.append(path)
    return changed


def dome_direction(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """The native direction a dome texture's (u, v) maps to (u: 0..1 left to right, v: 0..1 top to bottom).
    Assumed (UsdLux latlong with the stage's Z up): the top row is +Z, and u runs around Z starting at -X.
    check_release_sky.py measures the RTX's real mapping with an axis-coded texture."""
    theta = v * np.pi                    # from +Z down
    phi = (u - 0.5) * 2.0 * np.pi       # around +Z
    return np.stack([-np.cos(phi) * np.sin(theta), -np.sin(phi) * np.sin(theta), np.cos(theta)], -1)


def latlong(sky: ReleaseSky, width: int = 1024, axes: np.ndarray | None = None) -> np.ndarray:
    """The sky as a (width / 2) x width latitude-longitude texture, linear RGB float32. `axes`: RTX's measured
    mapping (check_release_sky.py), the native direction that dome_direction's (1,0,0), (0,1,0) and (0,0,1)
    really show, as columns; None takes dome_direction as it is."""
    height = width // 2
    u = (np.arange(width) + 0.5) / width
    v = (np.arange(height) + 0.5) / height
    uu, vv = np.meshgrid(u, v)
    directions = dome_direction(uu, vv)
    if axes is not None:
        directions = directions @ np.asarray(axes, float).T
    return sky.radiance(directions).astype(np.float32)


def write_hdr(path: Path, image: np.ndarray) -> Path:
    """Save linear RGB float as Radiance RGBE (uncompressed scanlines)."""
    rgb = np.maximum(np.asarray(image, np.float32), 0.0)
    brightest = rgb.max(-1)
    mantissa, exponent = np.frexp(brightest)
    scale = np.where(brightest > 1e-32, mantissa * 256.0 / np.maximum(brightest, 1e-32), 0.0)
    rgbe = np.zeros(rgb.shape[:2] + (4,), np.uint8)
    rgbe[..., :3] = np.clip(rgb * scale[..., None], 0, 255).astype(np.uint8)
    rgbe[..., 3] = np.where(brightest > 1e-32, exponent + 128, 0).astype(np.uint8)
    # Readers take a scanline starting (2, 2, b < 128) for run-length encoded: keep flat lines from looking so.
    first = rgbe[:, 0]
    first[(first[:, 0] == 2) & (first[:, 1] == 2) & (first[:, 2] < 128), 0] = 3
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    header = f"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y {rgb.shape[0]} +X {rgb.shape[1]}\n".encode("ascii")
    path.write_bytes(header + rgbe.tobytes())
    return path


def read_hdr(path: Path) -> np.ndarray:
    """Read what write_hdr wrote (uncompressed RGBE), with the Radiance reader's half-step rounding."""
    data = Path(path).read_bytes()
    header_end = data.index(b"\n\n") + 2
    size_end = data.index(b"\n", header_end)
    _, height, _, width = data[header_end:size_end].split()
    rgbe = np.frombuffer(data[size_end + 1:], np.uint8).reshape(int(height), int(width), 4).astype(np.float32)
    scale = np.where(rgbe[..., 3] > 0, np.ldexp(1.0, rgbe[..., 3].astype(int) - 136), 0.0)
    return (rgbe[..., :3] + 0.5) * scale[..., None]


def read_exr(path: Path) -> np.ndarray:
    """A scanline OpenEXR of float channels, uncompressed or ZIPS (one line per zlib block), as (height, width,
    channels) float32 in the file's channel order (alphabetical, e.g. B, G, R). Enough for the release sky that
    Godot's environment_bake_panorama wrote (build/native-gameplay-check/creek-sites/rtx-water-components)."""
    import struct
    import zlib
    data = Path(path).read_bytes()
    i, attrs = 8, {}
    while data[i] != 0:
        j = data.index(b"\0", i)
        name = data[i:j].decode()
        k = data.index(b"\0", j + 1)
        size = struct.unpack("<i", data[k + 1:k + 5])[0]
        attrs[name] = data[k + 5:k + 5 + size]
        i = k + 5 + size
    if attrs.get("compression", b"\0")[0] not in (0, 2):
        raise ValueError("only uncompressed and ZIPS EXR files are read here")
    x0, y0, x1, y1 = struct.unpack("<4i", attrs["dataWindow"])
    width, height = x1 - x0 + 1, y1 - y0 + 1
    channels, k, listing = [], 0, attrs["channels"]
    while listing[k] != 0:
        j = listing.index(b"\0", k)
        channels.append(listing[k:j].decode())
        if struct.unpack("<i", listing[j + 1:j + 5])[0] != 2:
            raise ValueError("only 32-bit float channels are read here")
        k = j + 1 + 16
    offsets = struct.unpack(f"<{height}Q", data[i + 1:i + 1 + 8 * height])
    image = np.zeros((height, width, len(channels)), np.float32)
    for offset in offsets:
        y, size = struct.unpack("<2i", data[offset:offset + 8])
        block = data[offset + 8:offset + 8 + size]
        if size < width * 4 * len(channels):
            t = np.frombuffer(zlib.decompress(block), np.uint8).astype(np.int32)
            t = (np.cumsum(np.concatenate([t[:1], t[1:] - 128])) & 0xFF).astype(np.uint8)   # undo the predictor
            half = (len(t) + 1) // 2
            raw = np.empty_like(t)
            raw[0::2], raw[1::2] = t[:half], t[half:]                                      # and the byte split
            block = raw.tobytes()
        image[y - y0] = np.frombuffer(block, "<f4").reshape(len(channels), width).T
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "build/native-gameplay-resources/release-sky.hdr")
    parser.add_argument("--width", type=int, default=1024)
    parser.add_argument("--sky", type=Path, help="the sky's values saved with --save, instead of the release source")
    parser.add_argument("--save", type=Path, help="also save the sky's values as JSON")
    parser.add_argument("--axes", type=Path, help="check_release_sky.py's measured dome mapping (JSON with 'axes')")
    args = parser.parse_args()
    sky = ReleaseSky.read(args.sky) if args.sky else ReleaseSky.load()
    if args.save:
        sky.save(args.save)
    axes = json.loads(args.axes.read_text(encoding="utf-8"))["axes"] if args.axes else None
    image = latlong(sky, args.width, axes)
    write_hdr(args.out, image)
    zenith = sky.radiance(np.array([0.0, 0.0, 1.0]))
    print("release sky ->", args.out, "zenith", zenith.round(3).tolist(), "lights", len(sky.lights),
          "dome intensity", round(dome_intensity(), 2))


if __name__ == "__main__":
    main()
