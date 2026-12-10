"""Render the released foreground cutaway without hiding geometry from robot cameras.

A second render product (the cut-away pass) follows the player camera and leaves out the nearby
fade-enabled art; picture_compose.fade_compose (CPU) or gpu_present (GPU) then shows that pass
wherever the released paper shader would discard the art. Robot and review cameras keep seeing it.

Art leaves the cut-away pass through RTX scene partitions: cameras carry `omni:scenePartition`, and
art marked PHYSICAL is drawn only by the physical cameras (player, robot, review), not by the
cut-away camera; art marked UNASSIGNED is drawn by every camera.

What RTX does with partitions (check_scene_partition.py and profile runs on the RTX laptop, 4 Dec 2026):
- Creating or clearing the attribute is a structural USD change: RTX rebuilds the object and its
  materials. Changing the value of an existing attribute on an ordinary prim takes effect next frame
  without a rebuild, also when inherited from a parent Xform; on instanced art it does not take effect
  (the value seems bound to the shared prototype when the instance is first drawn).
- In the full forest, any change of which art is in which partition stalls the renderer for about
  0.76 s, however it is made: created attributes (run d) and value changes on expanded art (run f3),
  in both directions. Moving art in and out of the cut-away pass as the camera walks therefore made
  half of a walk stalls.

Two modes (FadeArt):
- "static" (no changes during play): all fade art is left out of the cut-away pass for good, marked
  once at load on its outermost instance (or the group itself). Where near cut-away art hides farther
  fade art, the cut-away pass shows what lies behind both instead of that farther art.
- "dynamic" (the original behaviour, exact but stalling): only the art near the camera leaves the
  cut-away pass. Every fade group is made an ordinary prim at load (the instances holding it, and any
  inside it, are expanded) with an attribute whose value is switched as the camera moves.
"""
import json
from typing import NamedTuple

import numpy as np
from pxr import Sdf, Tf, Usd, UsdGeom

from simulation.picture_compose import depth_threshold, fade_compose

PARTITION = "primvars:omni:scenePartition"
PHYSICAL, CUTAWAY = "dogwalkPhysical", "dogwalkCutaway"
# The authored value that puts art in no partition, so every camera draws it (check_scene_partition.py).
UNASSIGNED = ""


class FadeChanges(NamedTuple):
    """Fade groups one prepare() moved out of (entered) or back into (left) the cut-away pass."""
    entered: int = 0
    left: int = 0


class Batches:
    """When and how much to change the cut-away pass in dynamic mode.

    Moving art in or out of the pass stalls the renderer about 0.8 s per change, measured flat from 1 to
    14 groups (profile runs f3, g, h). So changes come in rare batches: when art now within the fade
    reach is still in the pass, that art leaves it, and so does art up to MARGIN_M beyond the reach
    (nearest first), so the camera can move about that far before the next change; art farther than
    2 x MARGIN_M beyond returns in the same change. The optional part of a batch starts at the measured
    size and grows by GROWTH only after a change that stalled less than SAFE_STALL_S; a slower one halves
    it. Even if the stall grew with batch size, one step could not take a change past about 1.5 s,
    inside the Windows GPU timeout of 2 s."""

    MARGIN_M = 12.0
    START, GROWTH, SAFE_STALL_S, MOST = 14, 1.5, 1.0, 600

    def __init__(self):
        self.size = self.START
        self.pending = False  # a change was made and its stall is not yet measured

    def plan(self, squared_distance: np.ndarray, reach: float, hidden: set) -> tuple[set, set]:
        """(enter, leave) index sets for one change, or two empty sets when the pass needs no change."""
        needed = set(np.flatnonzero(squared_distance < reach ** 2).tolist())
        missing = needed - hidden
        if not missing:
            return set(), set()
        budget = max(0, self.size - len(missing))
        far = sorted((i for i in hidden if squared_distance[i] >= (reach + 2 * self.MARGIN_M) ** 2),
                     key=lambda i: -squared_distance[i])
        leave = set(far[:budget // 2])
        order = np.argsort(squared_distance, kind="stable")
        ahead = [int(i) for i in order[:np.searchsorted(squared_distance[order], (reach + self.MARGIN_M) ** 2)]
                 if int(i) not in hidden and int(i) not in missing][:budget - len(leave)]
        self.pending = True
        return missing | set(ahead), leave

    def stalled(self, seconds: float) -> None:
        """The render time of the frame that carried the last change: grow or shrink the next batch."""
        if not self.pending:
            return
        self.pending = False
        self.size = (min(self.MOST, int(self.size * self.GROWTH)) if seconds < self.SAFE_STALL_S
                     else max(1, self.size // 2))


def expand_instances(stage, roots) -> int:
    """Make each root and everything under it ordinary prims: expand the instances holding a root and
    the instances inside it, one nesting level per batch of layer edits. Returns how many instances
    were expanded."""
    target = stage.GetEditTarget()
    expanded = 0
    while True:
        found = set()
        for root in roots:
            holder = next((p for p in Sdf.Path(root).GetPrefixes() if stage.GetPrimAtPath(p).IsInstance()), None)
            if holder is not None:
                found.add(holder)  # the outermost first; the ones inside it surface in the next round
            else:
                found.update(p.GetPath() for p in Usd.PrimRange(stage.GetPrimAtPath(root)) if p.IsInstance())
        if not found:
            return expanded
        with Sdf.ChangeBlock():
            for path in found:
                Sdf.CreatePrimInLayer(target.GetLayer(), target.MapToSpecPath(path)).instanceable = False
        expanded += len(found)


def outermost_instance(stage, group_path) -> str:
    """The outermost instance holding the group, or the group itself when it is not instanced."""
    return str(next((p for p in Sdf.Path(group_path).GetPrefixes()[:-1] if stage.GetPrimAtPath(p).IsInstance()),
                    group_path))


def fade_only_carriers(stage, group_paths) -> set:
    """The objects to mark so that exactly the fade groups leave the cut-away pass: each group's
    outermost instance, except that an instance also holding other art (a fence cluster with one
    fade-enabled plank, say) is expanded, one level per round, until its fade groups can be marked
    on their own."""
    groups = set(map(str, group_paths))

    def holds_other_art(root):
        return any(p.IsA(UsdGeom.Mesh) and not any(str(q) in groups for q in p.GetPath().GetPrefixes())
                   for p in Usd.PrimRange(stage.GetPrimAtPath(root), Usd.TraverseInstanceProxies()))

    target = stage.GetEditTarget()
    while True:
        carriers = {outermost_instance(stage, path) for path in groups}
        mixed = [path for path in carriers if path not in groups and holds_other_art(path)]
        if not mixed:
            return carriers
        with Sdf.ChangeBlock():
            for path in mixed:
                Sdf.CreatePrimInLayer(target.GetLayer(), target.MapToSpecPath(Sdf.Path(path))).instanceable = False


def merge_nested(bounds: dict) -> dict:
    """Fold groups lying under another group into it, with the union of their bounds: a value on the
    inner one would override the outer one's for its subtree."""
    merged = {}
    for path in sorted(bounds, key=lambda p: p.count("/")):
        owner = next((a for a in merged if path.startswith(a + "/")), None)
        if owner is None:
            merged[path] = bounds[path]
        else:
            low, high = merged[owner]
            merged[owner] = (np.minimum(low, bounds[path][0]), np.maximum(high, bounds[path][1]))
    return merged


MODES = ("static", "dynamic")


class FadeArt:
    """The fade-enabled art (data/camera-fade.json) marked for the cut-away pass (see the module notes).

    Build it straight after opening the stage, before the first render, so RTX draws the marked (and, in
    dynamic mode, expanded) art from the start. Built later, the change makes RTX rebuild thousands of
    meshes in one frame: seconds of GPU work, which can trip the Windows GPU timeout."""

    def __init__(self, stage, index_file, mode="dynamic"):
        if mode not in MODES:
            raise ValueError(f"Unknown cut-away mode {mode!r}")
        self.mode = mode
        self.groups = json.loads(index_file.read_text())['groups']
        if mode == "dynamic":
            self.expanded = expand_instances(stage, [path for path, *_ in self.groups])
            paths = [path for path, *_ in self.groups]
        else:
            carriers = fade_only_carriers(stage, [path for path, *_ in self.groups])
            self.expanded = 0  # only clusters mixing in other art were expanded, a handful
            paths = [next(c for c in Sdf.Path(path).GetPrefixes() if str(c) in carriers).pathString
                     for path, *_ in self.groups]
        bounds = {}
        for path, (_, low, high) in zip(paths, self.groups):
            seen = bounds.get(path)
            bounds[path] = ((np.asarray(low, float), np.asarray(high, float)) if seen is None else
                            (np.minimum(seen[0], low), np.maximum(seen[1], high)))
        bounds = merge_nested(bounds)
        self.paths = list(bounds)
        self.low = np.array([bounds[path][0] for path in self.paths])
        self.high = np.array([bounds[path][1] for path in self.paths])
        # One batch of layer edits (Usd-level Create+Set cannot resolve types inside a change block).
        value = PHYSICAL if mode == "static" else UNASSIGNED
        target = stage.GetEditTarget()
        with Sdf.ChangeBlock():
            for path in self.paths:
                spec = Sdf.CreatePrimInLayer(target.GetLayer(), target.MapToSpecPath(Sdf.Path(path)))
                attr = spec.attributes.get(PARTITION) or Sdf.AttributeSpec(spec, PARTITION, Sdf.ValueTypeNames.Token)
                attr.default = value
        self.partitions = [stage.GetPrimAtPath(path).GetAttribute(PARTITION) for path in self.paths]


class PlayerCameraFade:
    """A second aligned RTX render product excludes only nearby fade-enabled artwork.

    `art` is a FadeArt (preferred: built before the first render), or the camera-fade.json path, in
    which case it is built here. `device` is where the annotators deliver data: "cpu" for compose(),
    "cuda:0" for cutaway_buffers(). `color` is the colour annotator of the cut-away pass: "rgb" (RTX's
    displayed colour) or "HdrColor" (linear scene colour, for applying the release's own grade)."""

    def __init__(self, stage, camera, art, device="cpu", color="rgb"):
        self.stage = stage
        self.device = device
        self.color = color
        self.camera = camera
        self.art = art if isinstance(art, FadeArt) else FadeArt(stage, art)
        self.low, self.high, self.partitions = self.art.low, self.art.high, self.art.partitions
        # Indices of the marked art currently left out of the cut-away pass: all of it in static mode.
        self.hidden = set(range(len(self.partitions))) if self.art.mode == "static" else set()
        self.batches = Batches()
        self.eye = None
        self.product = self.rgb = self.depth = self.threshold = None
        self.lens = None
        self.back = UsdGeom.Camera.Define(stage, camera.GetPath().AppendChild('PaperBackground'))
        self.back.GetPrim().CreateAttribute('omni:scenePartition', Sdf.ValueTypeNames.Token).Set(CUTAWAY)
        self.new_roots = set()
        for prim in stage.Traverse():
            if prim.IsA(UsdGeom.Camera):
                self.physical_camera(prim)
        self.notice = Tf.Notice.Register(Usd.Notice.ObjectsChanged, self.changed, stage)

    def changed(self, notice, sender):
        for path in notice.GetResyncedPaths():
            if path.IsPrimPath():
                self.new_roots.add(path)

    def physical_camera(self, prim):
        if prim == self.back.GetPrim():
            return
        attr = prim.GetAttribute('omni:scenePartition')
        if not attr or not attr.Get():
            prim.CreateAttribute('omni:scenePartition', Sdf.ValueTypeNames.Token).Set(PHYSICAL)

    def prepare(self, size):
        """Follow the player camera: update the cut-away pass's lens and its nearby fade groups.
        Returns the FadeChanges it made to the stage this frame."""
        import omni.replicator.core as rep
        changes = FadeChanges()
        # Camera and geometry changes stay in the player's session layer.
        roots, self.new_roots = self.new_roots, set()
        for path in roots:
            prim = self.stage.GetPrimAtPath(path)
            if prim and prim.IsA(UsdGeom.Camera):
                self.physical_camera(prim)
            elif prim and not path.HasPrefix('/World/Environment'):
                for child in Usd.PrimRange(prim):
                    if child.IsA(UsdGeom.Camera):
                        self.physical_camera(child)
        lens_names = ('projection', 'focalLength', 'horizontalAperture', 'verticalAperture',
                      'horizontalApertureOffset', 'verticalApertureOffset', 'clippingRange')
        lens = tuple(self.camera.GetPrim().GetAttribute(name).Get() for name in lens_names)
        if self.lens != lens:
            for name, value in zip(lens_names, lens):
                self.back.GetPrim().GetAttribute(name).Set(value)
            self.lens = lens
        eye = np.array(self.camera.ComputeLocalToWorldTransform(Usd.TimeCode.Default()).ExtractTranslation())
        if self.art.mode == "dynamic" and (self.eye is None or np.linalg.norm(eye-self.eye) > .25):
            # At the maximum fade depth an oblique corner ray is longer than its Z depth.
            # Include an extra metre so a moving camera stays inside the previous query.
            focal, horizontal, vertical = map(float, lens[1:4])
            reach = 8 * np.sqrt(1+(horizontal/(2*focal))**2+(vertical/(2*focal))**2)+1
            distance = np.maximum(np.maximum(self.low-eye, eye-self.high), 0.)
            entering, leaving = self.batches.plan(np.einsum('ij,ij->i', distance, distance), reach, self.hidden)
            if entering or leaving:
                with Sdf.ChangeBlock():
                    for idx in entering:
                        self.partitions[idx].Set(PHYSICAL)
                    for idx in leaving:
                        self.partitions[idx].Set(UNASSIGNED)
                self.hidden = (self.hidden | entering) - leaving
            changes = FadeChanges(len(entering), len(leaving))
            self.eye = eye
        if self.product is None or self.threshold.shape != size[::-1]:
            self.close_product()
            self.product = rep.create.render_product(str(self.back.GetPath()), size)
            self.rgb = rep.AnnotatorRegistry.get_annotator(self.color, device=self.device)
            self.depth = rep.AnnotatorRegistry.get_annotator('distance_to_image_plane', device=self.device)
            self.rgb.attach(self.product)
            self.depth.attach(self.product)
            self.threshold = depth_threshold(*size)
        return changes

    def compose(self, foreground, raw_depth):
        """CPU path: the player camera's picture and depth with the cut-away applied."""
        if not self.hidden:
            return foreground, raw_depth
        background = np.asarray(self.rgb.get_data(device="cpu"))
        far = np.asarray(self.depth.get_data(device="cpu")).squeeze()
        if foreground.shape != background.shape or raw_depth.shape != far.shape or far.shape != self.threshold.shape:
            return foreground, raw_depth
        # If the ray encounters the same surface in both passes it must keep its
        # original colour, even when a child, dog or prop is very close to the lens.
        return fade_compose(foreground, raw_depth, background, far, self.threshold)

    def cutaway_buffers(self):
        """GPU path: the cut-away pass's colour and depth device arrays, or (None, None) while no fade
        group is near the camera (the pass is not needed then)."""
        if not self.hidden or self.product is None:
            return None, None
        return self.rgb.get_data(), self.depth.get_data()

    def close_product(self):
        if self.product is not None:
            self.rgb.detach(self.product)
            self.depth.detach(self.product)
            self.product.destroy()
            self.product = None

    def close(self):
        self.notice.Revoke()
        self.close_product()


class NoFade:
    """The player view without the released foreground cut-away (run_native_gameplay --cutaway off):
    no second render pass and no renderer stalls, but near trees stay solid in front of the camera."""

    hidden = frozenset()

    def __init__(self):
        self.threshold = None
        self.batches = Batches()

    def prepare(self, size):
        if self.threshold is None or self.threshold.shape != tuple(size[::-1]):
            self.threshold = depth_threshold(*size)
        return FadeChanges()

    def compose(self, foreground, raw_depth):
        return foreground, raw_depth

    def cutaway_buffers(self):
        return None, None

    def close(self):
        pass

