"""Read Blender Studio's pinned glTF scene and its cross-asset instance references."""

from dataclasses import dataclass
from functools import cached_property, lru_cache
import json
from pathlib import Path
import re
from urllib.parse import unquote

import numpy as np


HERE = Path(__file__).resolve().parent
UPSTREAM = HERE / ".source" if (HERE / ".source").is_dir() else HERE / "upstream"
BUILD = HERE / "build"
REVISION = "34c527e59939fd40d315144aabe5127a571d8e71"
WORLD = "assets/sets/world/SE-world.gltf"
POND = "assets/sets/world/SL-world-pond.gltf"
ICE_ZONE = "assets/sets/world/SL-world-pond_ice_detection.gltf"
CONE = "assets/props/traffic_cone/PR-traffic_cone.gltf"
# glTF and Godot use the same right-handed Y-up basis. Isaac and MuJoCo use Z-up.
Z_UP = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=float)
IDENTITY = np.eye(4)
DTYPES = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
CHANNELS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def transform_points(points, matrix):
    return np.asarray(points) @ matrix[:3, :3].T + matrix[:3, 3]


def node_matrix(node):
    if "matrix" in node:
        return np.array(node["matrix"], dtype=float).reshape(4, 4).T
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    rotation = np.array([
        [1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
        [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
        [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)],
    ])
    matrix = np.eye(4)
    matrix[:3, :3] = rotation * node.get("scale", (1, 1, 1))
    matrix[:3, 3] = node.get("translation", (0, 0, 0))
    return matrix


@dataclass(eq=False)
class Asset:
    path: Path

    @cached_property
    def data(self):
        return json.loads(self.path.read_text())

    @lru_cache(maxsize=None)
    def buffer(self, index):
        return (self.path.parent / unquote(self.data["buffers"][index]["uri"])).read_bytes()

    @lru_cache(maxsize=None)
    def array(self, index):
        acc = self.data["accessors"][index]
        view = self.data["bufferViews"][acc["bufferView"]]
        dtype = np.dtype(DTYPES[acc["componentType"]])
        n = CHANNELS[acc["type"]]
        values = np.ndarray((acc["count"], n), dtype=dtype, buffer=self.buffer(view["buffer"]),
                            offset=view.get("byteOffset", 0) + acc.get("byteOffset", 0),
                            strides=(view.get("byteStride", n * dtype.itemsize), dtype.itemsize))
        if acc.get("normalized") and dtype.kind in "iu":
            values = np.maximum(-1.0, values.astype(float) / np.iinfo(dtype).max)
        return values

    def triangles(self, primitive):
        if primitive.get("mode", 4) != 4:
            raise ValueError(f"Unsupported primitive mode in {self.path}")
        if "indices" in primitive:
            return self.array(primitive["indices"]).reshape(-1, 3)
        count = self.array(primitive["attributes"]["POSITION"]).shape[0]
        return np.arange(count).reshape(-1, 3)

    def nodes(self):
        def walk(index, parent):
            node = self.data["nodes"][index]
            matrix = parent @ node_matrix(node)
            yield index, node, matrix
            for child in node.get("children", []):
                yield from walk(child, matrix)
        scene = self.data["scenes"][self.data.get("scene", 0)]
        for index in scene.get("nodes", []):
            yield from walk(index, IDENTITY)


class GameWorld:
    def __init__(self, source=UPSTREAM):
        self.root = Path(source)
        self.index = json.loads((self.root / "asset_index.json").read_text())["assets"]
        self.level = (self.root / "source/levels/world.tscn").read_text()

    @lru_cache(maxsize=None)
    def asset(self, path):
        return Asset(self.root / path)

    def placement(self, name, parent):
        header = rf'^\[node name="{re.escape(name)}"[^\n]* parent="{re.escape(parent)}"[^\n]*\]$'
        match = re.search(header + r'\ntransform = Transform3D\(([^)]+)\)', self.level, re.M)
        if not match:
            raise ValueError(f"Missing authored placement: {parent}/{name}")
        values = np.fromstring(match.group(1), sep=",")
        matrix = np.eye(4)
        matrix[:3, :3] = values[:9].reshape(3, 3)
        matrix[:3, 3] = values[9:]
        return matrix

    def reference(self, node):
        asset_id = node.get("extras", {}).get("instance_asset_id")
        return self.index.get(asset_id, {}).get("filepath")

    def placed_assets(self):
        def visit(path, matrix):
            yield path, matrix
            for _, node, local in self.asset(path).nodes():
                target = self.reference(node)
                if target:
                    yield from visit(target, matrix @ local)
        yield from visit(WORLD, Z_UP @ self.placement("SE-world", "."))

    def mesh_triangles(self, path, matrix, name):
        asset = self.asset(path)
        for _, node, local in asset.nodes():
            if node["name"] != name:
                continue
            mesh = asset.data["meshes"][node["mesh"]]
            result = []
            for primitive in mesh["primitives"]:
                points = transform_points(asset.array(primitive["attributes"]["POSITION"]), matrix @ local)
                result.append(points[asset.triangles(primitive)])
            return np.concatenate(result)
        raise KeyError(f"{path}: {name}")
