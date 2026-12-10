"""The release's paper materials on the native stage (LOOK-02), with its foreground cut-away inside them (M7).

PaperMaterials switches the surface shader of every release paper material from RTX's UsdPreviewSurface to
mdl/paper.mdl. Which release material a native material stands for comes from build_paper_materials.py's
paper-materials.json, keyed the way the release links them: by the asset's glTF (the asset layer's
gameSource) and the glTF material's name, which the native material prim carries plus _<n>. paper.mdl wraps
the same UsdPreviewSurface, and the shader keeps its inputs and texture connections, so the print stays as
built. On top come the release's paper details: plain paper colour on back faces, its specular (as ior), and
for the depth_blend materials the foreground cut-away; with `details`, also the release's linear albedo tint,
roughness, normal and roughness textures, torn edges, emission, cut-paper edges (fake_depth, which read the
player camera from the camera texture too), and vertex colours (paper wear and vertex alpha, as
primvars:releaseVertexColor on the meshes). The edits are made in memory on the asset layers, like
collision_roles.py, before the first render, so every placed instance follows them and the files stay as built.

The cut-away: the two-pass version (player_camera_fade.py) moves near art between RTX scene partitions, and
every membership change stalls the renderer about 0.8 s, which the smoothness limit (M7: no stall over
250 ms) does not allow. Here the materials cut themselves. `follow(camera, size)` gives them the player
camera each frame through CameraTexture: one shared dynamic texture, because changing every material's
inputs cost about 47 ms per material per frame on the native scene (check_paper_fade.py, paper-fade-1).
RTX's cutout also stops shadow rays, while the release's shadow pass keeps the discarded parts. With
`shadow_copies`, every mesh of a cut-away material gets a sibling copy in its asset layer that camera rays
miss (`primvars:hideForCamera`, check_material_cutout.py) and that never cuts (`primvars:fadeShadowCopy`),
with no physics. Placed instances get both, and instancing stays intact.
"""
from __future__ import annotations

import ctypes
import json
from pathlib import Path

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, Vt

MDL = Path(__file__).resolve().parent / "mdl/paper.mdl"
# What build_paper_materials.py writes into the player's data folder.
INDEX, VERTEX_COLOURS, TEXTURES = "paper-materials.json", "paper-vertex-colours.npz", "paper-textures"
# The release mesh's COLOR_0 (RGBA, per vertex), which paper.mdl reads for wear and vertex alpha.
VERTEX_COLOUR_PRIMVAR = "primvars:releaseVertexColor"
# The shared camera texture's name; materials read it as the asset dynamic://<name>.
CAMERA_TEXTURE = "dogwalk_fade_camera"
CAMERA_INPUTS = ("camera_right", "camera_up", "camera_view", "camera_lens")
PARKED = (Gf.Vec4f(0.0),) * 4


def camera_inputs(camera: UsdGeom.Camera, size, time=Usd.TimeCode.Default()):
    """The four paper.mdl camera inputs for a USD camera rendering a picture of `size` (width, height)."""
    width, height = size
    xform = camera.ComputeLocalToWorldTransform(time)
    eye = np.array(xform.ExtractTranslation())
    # USD cameras look down their local -Z with +Y up; rows of the 4x4 are the transformed axes.
    right = np.array(xform.TransformDir(Gf.Vec3d(1, 0, 0)).GetNormalized())
    up = np.array(xform.TransformDir(Gf.Vec3d(0, 1, 0)).GetNormalized())
    view = np.array(xform.TransformDir(Gf.Vec3d(0, 0, -1)).GetNormalized())
    focal = camera.GetFocalLengthAttr().Get(time)
    horizontal = camera.GetHorizontalApertureAttr().Get(time)
    vertical = camera.GetVerticalApertureAttr().Get(time)
    # x/depth of 1 is focal/aperture of the picture's width: pixels per unit of x/depth.
    lens = Gf.Vec4f(focal / horizontal * width, focal / vertical * height, width, height)
    axis = lambda a: Gf.Vec4f(*a.tolist(), float(-a @ eye))
    return axis(right), axis(up), axis(view), lens


def pixel_of(point, inputs):
    """Where paper.mdl puts a world point: (column, row, depth), as keep_fragment computes it."""
    right, up, view, lens = (np.array(v, float) for v in inputs)
    p = np.append(np.asarray(point, float), 1.0)
    depth = view @ p
    return 0.5 * lens[2] + (right @ p) / depth * lens[0], 0.5 * lens[3] - (up @ p) / depth * lens[1], depth


class CameraTexture:
    """The player camera for paper.mdl as one 4 x 1 float texture that every converted material reads (a Kit
    dynamic texture, omni.ui.DynamicTextureProvider). Each frame is one small upload and no material edit:
    changing material inputs instead cost about 47 ms per material per frame on the native scene
    (check_paper_fade.py, paper-fade-1). Kit only (run_native_gameplay, the RTX checks)."""

    def __init__(self, name: str = CAMERA_TEXTURE):
        import omni.ui as ui
        from omni.gpu_foundation_factory import TextureFormat
        self.provider = ui.DynamicTextureProvider(name)
        self.format = TextureFormat.RGBA32_SFLOAT
        self.texels = np.zeros((1, 4, 4), np.float32)   # kept alive: the provider copies from this buffer
        capsule = ctypes.pythonapi.PyCapsule_New
        capsule.restype = ctypes.py_object
        capsule.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
        self._capsule = capsule
        self.upload(PARKED)

    def upload(self, values) -> None:
        self.texels[0] = np.array([list(v) for v in values], np.float32)
        self.provider.set_raw_bytes_data(self._capsule(self.texels.ctypes.data, None, None), [4, 1], format=self.format)


class PaperMaterials:
    def __init__(self, stage, data: Path, mdl: Path = MDL, shadow_copies: bool = False, camera_texture=None,
                 cut_away: bool = True, details: bool = True, negative_lights: bool = False):
        """`data`: the folder build_paper_materials.py wrote (paper-materials.json, the vertex colours and the
        textures). `details`: add the release's tint, roughness, textures, emission, cut-paper edges and vertex
        colours (False keeps the built surface and adds only back faces, specular and the cut-away).
        `cut_away`: give the depth_blend materials the foreground cut-away (they cut nothing until `follow`).
        `camera_texture`: a CameraTexture (or anything with upload(values)) that the cut-away and the cut-paper
        edges read the camera from; without one, `follow` writes each cut-away material's camera inputs (slow
        on the native scene) and the edges stay parked. `shadow_copies`: copy every mesh of a cut-away
        material. `negative_lights`: scale the diffuse colour by the share of light the release's always-on
        negative spot lights leave (release_darkening.mdl), which RTX cannot render as lights."""
        data = Path(data)
        index = json.loads((data / INDEX).read_text(encoding="utf-8"))
        colours = load_vertex_colours(data / VERTEX_COLOURS) if details else {}
        textures = (data / TEXTURES).resolve() if details else None
        scale = emission_scale(data)
        self.camera_texture = camera_texture
        self.shaders: list[tuple[Sdf.Layer, Sdf.Path]] = []        # every converted material's surface shader
        self.fade_shaders: list[tuple[Sdf.Layer, Sdf.Path]] = []   # those with the cut-away
        self.shadow_copies = 0
        self.vertex_colours = self.vertex_colour_mismatches = 0
        asset = Sdf.AssetPath(str(Path(mdl).resolve()))
        with Sdf.ChangeBlock():
            for layer in stage.GetUsedLayers():
                source = _game_source(layer)
                if source not in index["assets"]:
                    continue
                if source in colours:
                    added, mismatched = _add_vertex_colours(layer, colours[source])
                    self.vertex_colours += added
                    self.vertex_colour_mismatches += mismatched
                cut = set()
                for material in _material_specs(layer):
                    entry = release_material(index, source, material.name)
                    shader = material.nameChildren.get("Surface")
                    if entry is None or shader is None or not _is_preview_surface(shader):
                        continue
                    fade = cut_away and entry["depth_blend"]
                    # Only the cut-away and the cut-paper edges read the camera. Every entry has a "fake_depth" key
                    # (None when the material has no edges), so test its value, not the key (look-study c, 12-08).
                    sees_camera = fade or (details and bool(entry.get("fake_depth")))
                    _to_paper(material, shader, asset, entry, fade, sees_camera and camera_texture is not None,
                              negative_lights)
                    if textures is not None:
                        _release_details(material, shader, entry, textures, scale)
                    self.shaders.append((layer, shader.path))
                    if fade:
                        self.fade_shaders.append((layer, shader.path))
                        cut.add(material.path)
                # After the vertex colours, so a shadow copy carries them too (vertex alpha shapes its shadow).
                if shadow_copies and cut:
                    self.shadow_copies += _add_shadow_copies(layer, cut)
        self.parked = True

    def follow(self, camera: UsdGeom.Camera, size) -> int:
        """Give the cut-away and the cut-paper edges the player camera. Returns how many materials were edited
        (0 with the texture)."""
        return self._set(camera_inputs(camera, size))

    def park(self) -> int:
        """Stop all cutting and edge marching (for example while the player camera is not the one rendering)."""
        return self._set(PARKED)

    def _set(self, values) -> int:
        self.parked = values is PARKED
        if self.camera_texture is not None:
            self.camera_texture.upload(values)
            return 0
        with Sdf.ChangeBlock():
            for layer, path in self.fade_shaders:
                for name, value in zip(CAMERA_INPUTS, values):
                    layer.GetAttributeAtPath(path.AppendProperty("inputs:" + name)).default = value
        return len(self.fade_shaders)


def release_material(index: dict, source: str, prim_name: str):
    """What paper.mdl needs for native material prim `prim_name` (<glTF material>_<n>) of the asset exported
    from glTF `source`: its release material's entry, with "vertex_color" when its meshes carry the release's
    vertex colours. None when it is not a paper material (such as the water)."""
    name = prim_name.rsplit("_", 1)[0]
    release = index["assets"].get(source, {}).get(name)
    if release is None:
        return None
    return dict(index["materials"][release], vertex_color=name in index.get("vertex_color", {}).get(source, ()))


def _game_source(layer: Sdf.Layer) -> str | None:
    """The release glTF a native asset layer was exported from (its root's gameSource), if it is one."""
    root = layer.GetPrimAtPath("/" + layer.defaultPrim) if layer.defaultPrim else None
    source = root.customData.get("gameSource") if root else None
    return str(source).replace("\\", "/") if source else None


def emission_scale(data: Path) -> float:
    """paper.mdl's emission per unit of the release's: the release's scene radiance is RTX's HdrColor times
    2^exposure_stops (release-grade.json, fitted on matched views), and paper.mdl's emission is taken to land
    in HdrColor unchanged, as UsdPreviewSurface's emissiveColor does (check_paper_units.py measures both).
    1 without a fitted grade."""
    grade = Path(data) / "release-grade.json"
    if not grade.is_file():
        return 1.0
    return 2.0 ** -float(json.loads(grade.read_text(encoding="utf-8"))["exposure_stops"])


def load_vertex_colours(path: Path) -> dict[str, dict[str, np.ndarray]]:
    """paper-vertex-colours.npz as {asset glTF: {native mesh path: RGBA per vertex}} ({} without the file)."""
    if not Path(path).is_file():
        return {}
    found: dict[str, dict[str, np.ndarray]] = {}
    with np.load(path) as data:
        for n, key in enumerate(data["keys"]):
            source, mesh = str(key).split("|", 1)
            found.setdefault(source, {})[mesh] = data[f"arr_{n}"]
    return found


def _add_vertex_colours(layer: Sdf.Layer, meshes: dict) -> tuple[int, int]:
    """Give each listed mesh its release vertex colours. Returns (added, skipped: missing or vertex count differs)."""
    added = skipped = 0
    for path, rgba in meshes.items():
        spec = layer.GetPrimAtPath(path)
        points = spec.attributes.get("points") if spec else None
        if points is None or points.default is None or len(points.default) != len(rgba):
            skipped += 1
            continue
        attr = spec.attributes.get(VERTEX_COLOUR_PRIMVAR) or \
            Sdf.AttributeSpec(spec, VERTEX_COLOUR_PRIMVAR, Sdf.ValueTypeNames.Float4Array)
        attr.default = Vt.Vec4fArray.FromNumpy(np.ascontiguousarray(rgba, np.float32))
        attr.SetInfo("interpolation", "vertex")
        added += 1
    return added, skipped


SHADOW_SUFFIX = "_fadeShadow"
# A shadow copy is only light: no collision, physics material or semantic labels (those stay on the original).
STRIPPED_SCHEMAS = ("PhysicsCollisionAPI", "PhysicsMeshCollisionAPI", "PhysxCollisionAPI", "PhysxTriggerAPI",
                    "PhysicsMaterialAPI", "SemanticsLabelsAPI")


def _prim_specs(layer: Sdf.Layer):
    found = []

    def visit(spec):
        found.append(spec)
        for child in spec.nameChildren:
            visit(child)

    for root in layer.rootPrims:
        visit(root)
    return found


def _without(schemas: Sdf.TokenListOp, prefixes) -> Sdf.TokenListOp:
    """The list op without schemas starting with `prefixes`. Only the fields in use are rewritten: assigning
    explicitItems, even an empty list, turns a prepend list into an explicit one and drops everything else."""
    keep = lambda items: [item for item in items if not item.startswith(prefixes)]
    if schemas.isExplicit:
        schemas.explicitItems = keep(schemas.explicitItems)
    else:
        schemas.prependedItems = keep(schemas.prependedItems)
        schemas.appendedItems = keep(schemas.appendedItems)
    return schemas


def _add_shadow_copies(layer: Sdf.Layer, materials: set) -> int:
    """A camera-invisible, never-cut, physics-free copy beside every mesh bound to one of `materials`."""
    added = 0
    def bound(spec):
        binding = spec.relationships.get("material:binding")
        return binding is not None and any(t in materials for t in binding.targetPathList.GetAddedOrExplicitItems())

    for spec in _prim_specs(layer):
        if spec.typeName != "Mesh" or spec.name.endswith(SHADOW_SUFFIX):
            continue
        # The mesh's own binding, or its GeomSubsets' (one mesh, several materials).
        if not (bound(spec) or any(child.typeName == "GeomSubset" and bound(child) for child in spec.nameChildren)):
            continue
        copy_path = spec.path.GetParentPath().AppendChild(spec.name + SHADOW_SUFFIX)
        if layer.GetPrimAtPath(copy_path):
            continue
        Sdf.CopySpec(layer, spec.path, layer, copy_path)
        copy = layer.GetPrimAtPath(copy_path)
        copy.SetInfo("apiSchemas", _without(copy.GetInfo("apiSchemas"), STRIPPED_SCHEMAS))
        for name in [name for name in copy.attributes.keys() if name.startswith(("physics:", "physxCollision:"))]:
            copy.RemoveProperty(copy.attributes[name])
        for name, kind, value in (("primvars:hideForCamera", Sdf.ValueTypeNames.Bool, True),
                                  ("primvars:fadeShadowCopy", Sdf.ValueTypeNames.Int, 1)):
            attr = Sdf.AttributeSpec(copy, name, kind)
            attr.default = value
            attr.SetInfo("interpolation", "constant")
        added += 1
    return added


class MaterialFade:
    """The player's cut-away through PaperMaterials (run_native_gameplay --cutaway material): no second render
    pass and no scene changes; prepare() hands the materials this frame's camera. Same interface as
    player_camera_fade.NoFade and PlayerCameraFade, so the player's picture path does not change."""

    hidden = frozenset()

    def __init__(self, materials: PaperMaterials, camera):
        from simulation.player_camera_fade import Batches
        self.materials, self.camera = materials, camera
        self.threshold = None
        self.batches = Batches()

    def prepare(self, size):
        from simulation.picture_compose import depth_threshold
        from simulation.player_camera_fade import FadeChanges
        if self.threshold is None or self.threshold.shape != tuple(size[::-1]):
            self.threshold = depth_threshold(*size)
        self.materials.follow(self.camera, size)
        return FadeChanges()

    def compose(self, foreground, raw_depth):
        return foreground, raw_depth

    def cutaway_buffers(self):
        return None, None

    def close(self):
        self.materials.park()


def _material_specs(layer: Sdf.Layer):
    found = []

    def visit(spec):
        if spec.typeName == "Material":
            found.append(spec)
        for child in spec.nameChildren:
            visit(child)

    for root in layer.rootPrims:
        visit(root)
    return found


def _is_preview_surface(shader: Sdf.PrimSpec) -> bool:
    attr = shader.attributes.get("info:id")
    return attr is not None and attr.default == "UsdPreviewSurface"


T = Sdf.ValueTypeNames


def _set(spec: Sdf.PrimSpec, name: str, kind, value, uniform: bool = False) -> Sdf.AttributeSpec:
    """Author `name` on `spec` (an existing attribute keeps its type)."""
    attr = spec.attributes.get(name) or \
        Sdf.AttributeSpec(spec, name, kind, Sdf.VariabilityUniform if uniform else Sdf.VariabilityVarying)
    attr.default = value
    return attr


def _connected(spec: Sdf.PrimSpec, name: str) -> bool:
    attr = spec.attributes.get(name)
    return attr is not None and bool(attr.connectionPathList.GetAddedOrExplicitItems())


def _connect(spec: Sdf.PrimSpec, name: str, kind, source: Sdf.Path) -> None:
    attr = spec.attributes.get(name) or Sdf.AttributeSpec(spec, name, kind)
    attr.connectionPathList.explicitItems = [source]


def _output(spec: Sdf.PrimSpec, name: str, kind) -> Sdf.Path:
    """The path of output `name` of shader `spec`, authoring it if needed."""
    attr = spec.attributes.get("outputs:" + name) or Sdf.AttributeSpec(spec, "outputs:" + name, kind)
    return attr.path


def _to_paper(material: Sdf.PrimSpec, shader: Sdf.PrimSpec, asset: Sdf.AssetPath, entry: dict, fade: bool,
              camera_texture: bool, negative_lights: bool = False) -> None:
    """Point the Surface shader at paper.mdl (same inputs and connections, plus the release material's back
    faces and specular) and the material's MDL outputs at it; with `fade`, the cut-away, which reads the shared
    camera texture with `camera_texture`; with `negative_lights`, the release's darkening pools."""
    _set(shader, "info:implementationSource", T.Token, "sourceAsset", uniform=True)
    _set(shader, "info:mdl:sourceAsset", T.Asset, asset, uniform=True)
    _set(shader, "info:mdl:sourceAsset:subIdentifier", T.Token, "paper", uniform=True)
    _set(shader, "inputs:ior", T.Float, float(entry["ior"]), uniform=True)
    _set(shader, "inputs:paper_color", T.Float3, Gf.Vec3f(*entry["paper_color"]))
    _set(shader, "inputs:paper_back", T.Bool, bool(entry["paper_back"]), uniform=True)
    _set(shader, "inputs:fade", T.Bool, fade, uniform=True)
    _set(shader, "inputs:negative_lights", T.Bool, negative_lights, uniform=True)
    if fade:
        for name, value in zip(CAMERA_INPUTS, PARKED):
            _set(shader, "inputs:" + name, T.Float4, value)
    if camera_texture:
        texture = _set(shader, "inputs:camera", T.Asset, Sdf.AssetPath("dynamic://" + CAMERA_TEXTURE))
        texture.SetInfo("colorSpace", "raw")
    out = _output(shader, "out", T.Token)
    for name in ("surface", "displacement", "volume"):
        _connect(material, "outputs:mdl:" + name, T.Token, out)


def _release_details(material: Sdf.PrimSpec, shader: Sdf.PrimSpec, entry: dict, textures: Path,
                     emission_scale: float = 1.0) -> None:
    """The release material's surface beyond the print (paper-default.gdshader): its linear albedo tint,
    roughness and metallic, paper wear, vertex colours, emission (times `emission_scale`), and its normal,
    torn-edge, roughness and emission textures (`textures`: the folder holding them at their game paths)."""
    tint = entry["albedo_color"]
    albedo = material.nameChildren.get("Albedo")
    if albedo is not None and _connected(shader, "inputs:diffuseColor"):
        _set(albedo, "inputs:scale", T.Float4, Gf.Vec4f(*tint))           # the print times the tint
    else:
        _set(shader, "inputs:diffuseColor", T.Color3f, Gf.Vec3f(*tint[:3]))
        if not _connected(shader, "inputs:opacity") and (tint[3] < 1 or shader.attributes.get("inputs:opacity")):
            _set(shader, "inputs:opacity", T.Float, float(tint[3]))
    for name in ("roughness", "metallic"):
        if not _connected(shader, "inputs:" + name):
            _set(shader, "inputs:" + name, T.Float, float(entry[name]))
    if (edges := entry.get("fake_depth")) and albedo is not None and albedo.attributes.get("inputs:file"):
        # The march reads the print's own texture; its rows are the network's albedo texture.
        file = _set(shader, "inputs:albedo_texture", T.Asset, albedo.attributes["inputs:file"].default, uniform=True)
        file.SetInfo("colorSpace", "sRGB")
        _set(shader, "inputs:albedo_tint", T.Float4, Gf.Vec4f(*tint), uniform=True)
        _set(shader, "inputs:fake_depth", T.Bool, True, uniform=True)
        _set(shader, "inputs:heightmap_scale", T.Float, float(edges["heightmap_scale"]), uniform=True)
        _set(shader, "inputs:heightmap_min_layers", T.Int, int(edges["min_layers"]), uniform=True)
        _set(shader, "inputs:heightmap_max_layers", T.Int, int(edges["max_layers"]), uniform=True)
    if "alpha_scissor" in entry:   # paper-basic tests alpha instead of blending it
        _set(shader, "inputs:opacityThreshold", T.Float, float(entry["alpha_scissor"]), uniform=True)
    for key, value in entry["wear"].items():
        _set(shader, "inputs:wear_" + key, T.Float, float(value), uniform=True)
    _set(shader, "inputs:vertex_color", T.Bool, bool(entry.get("vertex_color")), uniform=True)

    # paper.mdl samples these textures itself (UV for the release's UV, UV2 for its UV2: the native mesh's st and
    # st1), so converting adds only attributes. Adding shader nodes inside the instanced assets after the stage has
    # loaded loses their instances (look study c, 2026-12-08: 48 "cannot find protoPath", objects gone).
    def image(name: str, path: str, colour_space: str) -> None:
        attribute = _set(shader, "inputs:" + name, T.Asset, Sdf.AssetPath((textures / path).as_posix()), uniform=True)
        attribute.SetInfo("colorSpace", colour_space)

    if normal := entry.get("normal"):
        image("normal_texture", normal["texture"], "raw")
        _set(shader, "inputs:normal_uv2", T.Bool, bool(normal["uv2"]), uniform=True)
        _set(shader, "inputs:normal_strength", T.Float, float(normal["strength"]), uniform=True)
        _set(shader, "inputs:release_normal", T.Bool, True, uniform=True)
    if edge := entry.get("edge"):
        image("edge_texture", edge["texture"], "sRGB")
        _set(shader, "inputs:edge_channel", T.Int, "rgba".index(edge["channel"]), uniform=True)
    if roughness := entry.get("roughness_texture"):
        image("roughness_texture", roughness, "raw")
    if emission := entry.get("emission"):
        _set(shader, "inputs:emission", T.Float3, Gf.Vec3f(*(c * emission_scale for c in emission["radiance"])))
        if "texture" in emission:
            image("emission_texture", emission["texture"], "sRGB")
