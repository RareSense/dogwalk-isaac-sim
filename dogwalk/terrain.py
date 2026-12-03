"""Build nonoverlapping contacts from the game's ground, pond and TerrainIce detector."""

from collections import defaultdict
import json

import numpy as np
from shapely import Polygon, box, constrained_delaunay_triangles, get_parts, union_all

from game_world import HERE, ICE_ZONE, POND, WORLD, Z_UP


SURFACES = json.loads((HERE / "surfaces.json").read_text())
FLOORS = (
    ("assets/sets/hub/SL-hub-ground.gltf", "COL-ground-hub"),
    ("assets/sets/fence/SL-fence-ground.gltf", "COL-ground-fence"),
    (POND, "COL-pond_surface"),
)


def authored_transform(world, target):
    """Resolve only the set branch containing the requested ground layer."""
    if "/sets/hub/" in target:
        chain = [WORLD, "assets/sets/hub/SE-hub.gltf", target]
    elif "/sets/fence/" in target:
        chain = [WORLD, "assets/sets/fence/SE-fence.gltf", target]
    else:
        chain = [WORLD, target]
    matrix = Z_UP @ world.placement("SE-world", ".")
    for parent, child in zip(chain, chain[1:]):
        local = next(m for _, n, m in world.asset(parent).nodes() if world.reference(n) == child)
        matrix = matrix @ local
    return matrix


def ice_footprint(world):
    triangles = world.mesh_triangles(ICE_ZONE, authored_transform(world, ICE_ZONE), "COL-pond_ice_detection")
    faces = [Polygon(t[:, :2]) for t in triangles]
    return union_all([p for p in faces if p.area > 1e-8], grid_size=1e-6)


def surface_meshes(world, bounds=None):
    """Preserve source heights. The bank and ice collider overlap near the shore.

    Prefer the continuous bank where both solids exist. Partition that surface
    using the original ice detection volume's footprint. The volume itself is
    solely a gameplay sensor and is never used as a raised physical floor.
    """
    ice = ice_footprint(world)
    crop = box(*bounds) if bounds else None
    result = {"snow": [], "ice": []}
    covered = Polygon()
    for path, name in FLOORS:
        triangles = world.mesh_triangles(path, authored_transform(world, path), name)
        planes = defaultdict(list)
        for tri in triangles:
            shape = Polygon(tri[:, :2])
            if shape.area < 1e-7 or (crop is not None and not shape.intersects(crop)):
                continue
            # z = ax + by + c. Meshes use duplicated vertices at material seams.
            if np.ptp(tri[:, 2]) < 1e-5:
                plane = (0., 0., round(float(np.mean(tri[:, 2])), 5))
            else:
                plane = tuple(np.linalg.solve(np.column_stack((tri[:, :2], np.ones(3))), tri[:, 2]).round(7))
            planes[plane].append(shape)
        for plane, source in planes.items():
            # Precision snapping can also produce zero-area line remnants.
            footprint = union_all(source, grid_size=1e-6).buffer(0)
            if crop is not None:
                footprint = footprint.intersection(crop)
            available = footprint.difference(covered, grid_size=1e-6)
            covered = covered.union(footprint, grid_size=1e-6).buffer(0)
            for material, region in (("snow", available.difference(ice)), ("ice", available.intersection(ice))):
                for piece in get_parts(region):
                    if piece.geom_type != "Polygon" or piece.area < 1e-7:
                        continue
                    for face in get_parts(constrained_delaunay_triangles(piece)):
                        xy = np.array(face.exterior.coords)[:3]
                        if face.area < 1e-7:
                            continue
                        z = xy @ plane[:2] + plane[2]
                        points = np.column_stack((xy, z))
                        if np.cross(points[1]-points[0], points[2]-points[0])[2] < 0:
                            points = points[[0, 2, 1]]
                        result[material].append(points)
    return {name: np.array(faces, dtype=float).reshape(-1, 3, 3) for name, faces in result.items()}
