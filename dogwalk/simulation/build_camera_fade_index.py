"""Index static pieces that use DOGWALK's camera-dependent paper shader."""
from pathlib import Path
import json

from pxr import Usd, UsdGeom, UsdShade


def build(scene, material_dir, output):
    names = {path.stem for path in material_dir.rglob('*.tres')
             if 'shader_parameter/depth_blend = true' in path.read_text(errors='ignore')}
    if not names:
        raise ValueError('No source materials declare the foreground fade')
    stage = Usd.Stage.Open(str(scene))
    root = stage.GetPrimAtPath('/World/Environment')
    bounds = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render'])
    groups = []

    def visit(prim):
        # Group intact tree instances only if every mesh below them uses the fade.
        # Mixed-material trees are split at the first unshared material.
        if prim.IsA(UsdGeom.Mesh):
            bound, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
            eligible = bool(bound and bound.GetPrim().GetName().rsplit('_', 1)[0] in names)
            return (1, 1, [prim]) if eligible else (1, 0, [])
        total = tagged = 0
        roots = []
        for child in prim.GetFilteredChildren(Usd.TraverseInstanceProxies()):
            n, yes, parts = visit(child)
            total += n
            tagged += yes
            roots.extend(parts)
        return total, tagged, [prim] if tagged and tagged == total else roots

    _, tagged, roots = visit(root)
    for prim in roots:
        box = bounds.ComputeWorldBound(prim).ComputeAlignedRange()
        if not box.IsEmpty():
            groups.append([str(prim.GetPath()), list(box.GetMin()), list(box.GetMax())])
    if not groups:
        raise ValueError('Stage contains no matching foreground geometry')
    output.write_text(json.dumps({'materials': sorted(names), 'mesh_count': tagged, 'groups': groups},
                                 separators=(',', ':')))
    return len(groups)


if __name__ == '__main__':
    base = Path(__file__).resolve().parents[1]
    print(build(base/'build/native-scene/pond-preview/DOGWALK-World.usda', base/'.source/assets',
                base/'build/native-gameplay-resources/camera-fade.json'))
