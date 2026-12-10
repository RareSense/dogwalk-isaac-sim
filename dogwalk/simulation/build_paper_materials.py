"""Index the release's paper materials: what each one needs from mdl/paper.mdl (checklist LOOK-02).

    python simulation/build_paper_materials.py [--source .source] [--out data folder]

Writes into the native player's data folder (simulation/paper_materials.py reads it at load):
- paper-materials.json: what paper.mdl needs from each release paper material, and per asset glTF which one
  stands behind each of its glTF materials;
- paper-vertex-colours.npz: the glTF vertex colours (COLOR_0) of the meshes whose paper material reads them;
- paper-textures/: the release textures paper.mdl samples beyond the native build's albedo (normal, torn edge,
  roughness), at their paths in the game folder.

Every release material on source/shaders/paper-default.gdshader (164 of them; 126 used by the assets) and the
creek bed's paper-basic.gdshader lights with Godot's standard model (diffuse_burley, specular_schlick_ggx) plus
paper details the native build's UsdPreviewSurface materials lack:
- back faces show plain `paper_color` instead of the print (unless `backface_color` is set);
- `specular` sets the dielectric reflectance, F0 = 0.16 * specular^2 (0.5 is the usual 0.04; 0 is no sheen);
- `albedo_color` tints the print in linear light: Godot converts `source_color` uniforms from sRGB, while the
  native export used the stored values as they are (tree stumps 2.3 times too bright, snow patches less blue);
- a normal texture (95 used materials; Godot rebuilds z from x and y), a roughness texture (18), and for the
  snow patches a torn-edge texture on the second UV set that multiplies alpha;
- vertex colour: green lays paper colour over the print (`wear_*`, 29 materials; Godot keeps glTF COLOR_0 as
  stored, and white where a mesh has none) and alpha multiplies opacity (41 primitives);
- emission: `emission_color` times `emission_strength` times an optional emission texture (4 used materials,
  among them the pond's blue underwater layer at strength 2);
- `fake_depth` (44 used materials, the characters among them): a cut-paper edge marched in the print's alpha,
  a paper-coloured fringe and nearly opaque alpha; not its screen-space rim;
- `depth_blend` marks the foreground cut-away (14 used materials, player_camera_fade.py and paper_materials.py).
Not yet carried over: wind displacement (11).

Which release material a native material stands for follows the release's own import: each glTF material
carries extras.asset_id, which material_index.json resolves to a .tres path
(addons/blender_studio_gltf_import, mark_materials_export; the glTF's .import file names the same .tres for all
510 linked materials, and DUMMY- materials are another asset's material, borrowed). Native material prims are
named after the glTF material (USD identifier rules: '-' becomes '_') plus _<n> (export_world.Exporter.material),
so the index is keyed by asset and that name.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from simulation.paper_materials import INDEX, TEXTURES, VERTEX_COLOURS  # noqa: E402  (the reader owns the format)
# The release's paper shaders. paper-basic (only the creek bed) is paper-default without the cut-away and the
# rim: its back faces always show paper colour, and it alpha-tests at 0.2 instead of blending.
SHADERS = {"res://source/shaders/paper-default.gdshader": "default",
           "res://source/shaders/paper-basic.gdshader": "basic"}
BASIC_ALPHA_SCISSOR = 0.2
# paper.mdl reads UV sets as the native export wrote them; the release could rescale them per material.
UV_DEFAULTS = {"uv1_scale": "Vector3(1, 1, 1)", "uv1_offset": "Vector3(0, 0, 0)",
               "uv2_scale": "Vector3(1, 1, 1)", "uv2_offset": "Vector3(0, 0, 0)"}


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def ior_for_specular(specular: float) -> float:
    """UsdPreviewSurface's ior that gives Godot's dielectric F0 = 0.16 * specular^2 ((ior - 1) / (ior + 1))^2."""
    root_f0 = 0.4 * specular
    return (1 + root_f0) / (1 - root_f0)


def parameters(text: str) -> dict:
    """shader_parameter/<name> = <value> lines of a Godot material."""
    return dict(re.findall(r"^shader_parameter/(\w+) = (.+)$", text, re.M))


def resources(text: str) -> dict:
    """A Godot resource file's ExtResource ids -> their paths in the game folder."""
    return {rid: path for path, rid in re.findall(r'\[ext_resource [^\]]*path="res://([^"]+)" id="([^"]+)"', text)}


def colour(value: str, alpha: bool = False) -> list[float]:
    """A Godot source_color in linear light (alpha, when asked for, stays as it is)."""
    numbers = [float(x) for x in re.findall(r"[-\d.e]+", value)]
    rgb = [round(srgb_to_linear(c), 6) for c in numbers[:3]]
    return rgb + [numbers[3] if len(numbers) > 3 else 1.0] if alpha else rgb


def material_entry(params: dict, files: dict, shader: str = "default") -> dict:
    """What paper.mdl needs from one release material on paper shader `shader` (SHADERS). Defaults are the
    shader's own uniform defaults (params.gdshaderinc); `files` resolves its ExtResource textures."""
    basic = shader == "basic"
    def texture(name):
        found = re.fullmatch(r'ExtResource\("([^"]+)"\)', params.get(name, ""))
        return files.get(found[1]) if found else None

    specular = float(params.get("specular", "0.5"))
    entry = {"albedo_color": colour(params.get("albedo_color", "Color(1, 1, 1, 1)"), alpha=True),
             "roughness": float(params.get("roughness", "0.5")), "metallic": float(params.get("metallic", "0")),
             "paper_color": colour(params.get("paper_color", "Color(1, 1, 1, 1)")),
             "paper_back": basic or params.get("backface_color", "false") != "true",
             "specular": specular, "ior": round(ior_for_specular(specular), 6),
             "depth_blend": not basic and params.get("depth_blend", "false") == "true",
             "wear": {key: float(params.get("wear_" + key, default)) for key, default in
                      (("strength", "0"), ("start", "0"), ("end", "1"), ("distortion_scale", "100"),
                       ("distortion_strength", "1"))}}
    if normal := texture("normal_texture"):
        strength = float(params.get("normal_strength", "1"))
        inverted = params.get("invert_normal") == "true"
        entry["normal"] = {"texture": normal, "strength": -strength if inverted else strength,
                           "uv2": params.get("normal_use_uv2") == "true"}
    if edge := texture("edge_texture"):
        entry["edge"] = {"texture": edge, "channel": "a" if params.get("edge_use_alpha", "true") == "true" else "r"}
    if roughness := texture("roughness_texture"):
        entry["roughness_texture"] = roughness
    if basic:
        entry["alpha_scissor"] = BASIC_ALPHA_SCISSOR
    if params.get("fake_depth") == "true":
        entry["fake_depth"] = {"heightmap_scale": float(params.get("heightmap_scale", "0.5")),
                               "min_layers": int(params.get("heightmap_min_layers", "4")),
                               "max_layers": int(params.get("heightmap_max_layers", "16"))}
    strength = float(params.get("emission_strength", "0"))
    radiance = [round(c * strength, 6) for c in colour(params.get("emission_color", "Color(0, 0, 0, 1)"))]
    if max(radiance) > 0:   # Godot's EMISSION, in the release's linear radiance
        entry["emission"] = {"radiance": radiance} | ({"texture": t} if (t := texture("emission_texture")) else {})
    return entry


def build(source: Path) -> dict:
    """{"materials": {release material: entry}, "assets": {asset glTF (relative to the game folder): {native
    material name: release material}}, "textures": [...]} for every glTF material that the release imports as a
    paper material."""
    from pxr import Tf
    game = source.parent
    index = json.loads((game / "material_index.json").read_text(encoding="utf-8"))["assets"]
    entries: dict[str, dict] = {}

    def entry_for(asset_id: str):
        if asset_id not in entries:
            info = index.get(asset_id)
            path = game / (info["filepath"] + ".tres") if info else None
            text = path.read_text(encoding="utf-8", errors="ignore") if path and path.is_file() else ""
            entry = None
            shader = next((kind for shader_path, kind in SHADERS.items() if shader_path in text), None)
            if shader:
                params = parameters(text)
                unsupported = {k: params[k] for k, default in UV_DEFAULTS.items() if params.get(k, default) != default}
                if unsupported:
                    raise ValueError(f"{info['filepath']}: paper.mdl does not rescale UVs {unsupported}")
                entry = material_entry(params, resources(text), shader)
            entries[asset_id] = (info["filepath"], entry) if entry else None
        return entries[asset_id]

    assets, used = {}, {}
    for gltf in sorted(source.rglob("*.gltf")):
        names = {}
        for i, material in enumerate(json.loads(gltf.read_text(encoding="utf-8")).get("materials", [])):
            asset_id = material.get("extras", {}).get("asset_id")
            found = entry_for(asset_id) if asset_id else None
            if found is not None:
                names[Tf.MakeValidIdentifier(material.get("name", str(i)))] = found[0]
                used[found[0]] = found[1]
        if names:
            assets[gltf.relative_to(game).as_posix()] = names
    entries_used = list(used.values())
    textures = {e["normal"]["texture"] for e in entries_used if "normal" in e} \
        | {e["edge"]["texture"] for e in entries_used if "edge" in e} \
        | {e["roughness_texture"] for e in entries_used if "roughness_texture" in e} \
        | {e["emission"]["texture"] for e in entries_used if "texture" in e.get("emission", {})}
    return {"about": "Release paper materials (paper-default and paper-basic shaders) and the assets using them, "
                     "for simulation/paper_materials.py",
            "release_materials": len(used), "textures": sorted(textures),
            "materials": dict(sorted(used.items())), "assets": assets}


def vertex_colours(game: Path, index: dict) -> dict[str, np.ndarray]:
    """{"<asset glTF>|<native mesh path>": RGBA} for the meshes whose paper material reads COLOR_0: wear (green)
    or vertex alpha below 1. Mesh paths follow export_world.Exporter.asset, which keeps the glTF's vertex order.
    Lists those meshes' materials per asset in index["vertex_color"]."""
    from pxr import Tf
    from game_world import GameWorld
    world = GameWorld(game)
    found, readers = {}, {}
    for source, materials in index["assets"].items():
        asset = world.asset(source)
        names = [Tf.MakeValidIdentifier(m.get("name", str(i))) for i, m in enumerate(asset.data.get("materials", []))]
        for i, node, _ in asset.nodes():
            if "mesh" not in node or node.get("extras", {}).get("collision_info"):
                continue
            for j, primitive in enumerate(asset.data["meshes"][node["mesh"]]["primitives"]):
                name = names[primitive["material"]] if "material" in primitive else None
                if name not in materials or primitive.get("mode", 4) != 4 or "COLOR_0" not in primitive["attributes"]:
                    continue
                entry = index["materials"][materials[name]]
                rgba = np.asarray(asset.array(primitive["attributes"]["COLOR_0"]), np.float32)
                if rgba.shape[1] == 3:   # Godot gives a VEC3 colour alpha 1
                    rgba = np.hstack([rgba, np.ones((len(rgba), 1), np.float32)])
                if entry["wear"]["strength"] > 0 or rgba[:, 3].min() < 1:
                    found[f"{source}|/Asset/{Tf.MakeValidIdentifier(node.get('name', 'Node'))}_{i}/Mesh_{j}"] = rgba
                    readers.setdefault(source, set()).add(name)
    index["vertex_color"] = {source: sorted(names) for source, names in sorted(readers.items())}
    return found


def write(source: Path, data: Path) -> dict:
    """Write the index, the vertex colours and the textures into `data`; returns the index."""
    index = build(source)
    colours = vertex_colours(source.parent, index)
    data.mkdir(parents=True, exist_ok=True)
    (data / INDEX).write_text(json.dumps(index, indent=1) + "\n")   # with index["vertex_color"]
    keys = sorted(colours)
    np.savez_compressed(data / VERTEX_COLOURS, *[colours[k] for k in keys], keys=np.array(keys))
    for relative in index["textures"]:
        target = data / TEXTURES / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source.parent / relative, target)
    index["vertex_colour_meshes"] = len(keys)
    return index


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=ROOT / ".source")
    parser.add_argument("--out", type=Path, default=ROOT / "build/native-gameplay-resources")
    args = parser.parse_args()
    index = write(args.source / "assets", args.out)
    print(index["release_materials"], "release paper materials in", len(index["assets"]), "assets;",
          len(index["textures"]), "textures;", index["vertex_colour_meshes"], "meshes with vertex colours ->", args.out)


if __name__ == "__main__":
    main()
