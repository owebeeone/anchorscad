"""Read GLB files, the binary form of glTF 2.0, into millimetres with +Z up."""
from hashlib import sha256
import json
from pathlib import Path
import struct

import numpy as np

from .scene import Material, Scene, mesh_part, unit_normals

_TYPES = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
_WIDTHS = dict(SCALAR=1, VEC2=2, VEC3=3, VEC4=4)
# glTF is in metres with +Y up.
_TO_VIEWER = np.array([[1000., 0, 0, 0], [0, 0, -1000, 0], [0, 1000, 0, 0], [0, 0, 0, 1]])
_NO_COLOUR = np.array([1., 1, 1, 1])


def load_glb(filename):
    """Show triangles with their names, materials and colours. Textures are left out."""
    path = Path(filename).resolve()
    data = path.read_bytes()
    try:
        document, body = _unpack(data)
        reader = _Reader(document, body)
        name, parts = reader.parts()
    except (AttributeError, IndexError, KeyError, RecursionError, TypeError, ValueError, struct.error) as exc:
        raise ValueError(f"Invalid or unsupported GLB: {exc}") from exc
    if not any(part.printable for part in parts):
        raise ValueError("The GLB file has no solid geometry to show")
    return Scene(path, name or path.stem, parts, sha256(data).hexdigest(), reader.annotations or None)


def _unpack(data):
    magic, version, length = struct.unpack_from("<4sII", data)
    if magic != b"glTF" or version != 2:
        raise ValueError("expected binary glTF 2.0")
    if length > len(data):
        raise ValueError("the file is cut short")
    chunks, offset = {}, 12
    while offset < length:
        size, kind = struct.unpack_from("<I4s", data, offset)
        chunks.setdefault(kind, memoryview(data)[offset + 8:offset + 8 + size])
        offset += 8 + size
    document = json.loads(bytes(chunks[b"JSON"]))
    # Compressed meshes need a decoder. Extensions that only affect looks don't matter.
    needed = [name for name in document.get("extensionsRequired", ())
              if not name.startswith("KHR_materials_")
              and name not in ("KHR_mesh_quantization", "KHR_texture_transform", "KHR_lights_punctual")]
    if needed:
        raise ValueError(f"it needs {', '.join(needed)}")
    return document, chunks.get(b"BIN\0", b"")


def _matrix(node):
    if "matrix" in node:
        return np.array(node["matrix"], dtype=float).reshape(4, 4).T
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    result = np.eye(4)
    result[:3, :3] = np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]) * node.get("scale", (1, 1, 1))
    result[:3, 3] = node.get("translation", (0, 0, 0))
    return result


def _srgb(colour):
    """glTF stores colours as linear light. The viewer uses screen colours."""
    linear = np.clip(colour[..., :3], 0, 1)
    values = np.where(linear <= .0031308, linear * 12.92, 1.055 * linear ** (1 / 2.4) - .055)
    return np.rint(255 * values).astype(np.uint8)


def _triangles(indices, mode):
    if mode == 4:
        return indices[:len(indices) // 3 * 3].reshape(-1, 3)
    if mode == 5:  # Every other triangle of a strip is the other way round.
        faces = np.column_stack((indices[:-2], indices[1:-1], indices[2:]))
        faces[1::2] = faces[1::2, [1, 0, 2]]
        return faces
    return np.column_stack((np.full(len(indices) - 2, indices[0]), indices[1:-1], indices[2:]))


class _Reader:
    def __init__(self, document, body):
        self.document = document
        self.body = body
        self.found = []
        self.visited = set()
        self.annotations = {}

    def parts(self):
        scenes = self.document.get("scenes")
        nodes = self.document.get("nodes", [])
        if scenes:
            scene = scenes[self.document.get("scene", 0)]
            roots = scene.get("nodes", ())
        else:
            scene = {}
            children = {child for node in nodes for child in node.get("children", ())}
            roots = [i for i in range(len(nodes)) if i not in children]
        extras = scene.get("extras")
        info = extras.get("anchorscad") if isinstance(extras, dict) else None
        if isinstance(info, dict) and isinstance(info.get("ontology"), dict):
            self.annotations["ontology"] = info["ontology"]
        for root in roots:
            self.walk(root, (), (), _TO_VIEWER, True)
        return scene.get("name"), tuple(self.found)

    def walk(self, index, path, labels, transform, printable, component=None):
        if index in self.visited:
            raise ValueError(f"node {index} is used twice")
        self.visited.add(index)
        node = self.document["nodes"][index]
        transform = transform @ _matrix(node)
        extras = node.get("extras")
        if isinstance(extras, dict) and extras.get("printable") is False:
            printable = False
        ref = extras.get("component") if isinstance(extras, dict) else None
        if isinstance(ref, str) and ref:
            component = ref
            self.annotations.setdefault("components", {})[ref] = dict(
                label=extras.get("label") or node.get("name") or ref, data=extras.get("data"))
        mesh = self.document["meshes"][node["mesh"]] if "mesh" in node else {}
        name = node.get("name")
        # KiCad gives nodes internal numbers, and the names to their meshes.
        if (not name or name.startswith("=>[")) and mesh:
            name = mesh.get("name") or name or f"Mesh {node['mesh']}"
        if name:
            path, labels = path + (f"node-{index}",), labels + (str(name),)
        if mesh:
            self.mesh(mesh, path, labels, transform, printable, component)
        for child in node.get("children", ()):
            self.walk(child, path, labels, transform, printable, component)

    def mesh(self, mesh, path, labels, transform, printable, component):
        """Make one part of each material. CAD programs write every face separately."""
        groups = {}
        for primitive in mesh["primitives"]:
            mode = primitive.get("mode", 4)
            if mode not in (4, 5, 6):
                continue  # Points and lines.
            attributes = primitive["attributes"]
            points = self.array(attributes["POSITION"], 3).astype(float)
            indices = (self.array(primitive["indices"], 1).ravel().astype(np.int64)
                       if "indices" in primitive else np.arange(len(points)))
            if len(indices) < 3:
                continue
            colours = self.array(attributes["COLOR_0"]) if "COLOR_0" in attributes else None
            normals = self.array(attributes["NORMAL"], 3) if "NORMAL" in attributes else None
            if normals is not None and (normals.shape != points.shape or not np.isfinite(normals).all()):
                raise ValueError("invalid NORMAL accessor")
            # Primitive-local indices must stay within their own attribute arrays.
            if indices.min() < 0 or indices.max() >= len(points):
                raise ValueError("invalid triangles: vertex index outside its primitive")
            positions, triangles, pigments, directions, offset = groups.setdefault(
                primitive.get("material"), ([], [], [], [], [0]))
            positions.append(points)
            triangles.append(_triangles(indices, mode) + offset[0])
            pigments.append(colours if colours is not None else np.ones((len(points), 3)))
            directions.append(normals)
            offset[0] += len(points)
        linear = transform[:3, :3]
        mirrored = np.linalg.det(linear) < 0
        normal_matrix = None
        if any(n is not None for group in groups.values() for n in group[3]):
            try:
                # Normals are row vectors here, so this is inverse transpose
                # in glTF's column-vector convention.
                normal_matrix = np.linalg.inv(linear)
            except np.linalg.LinAlgError:
                pass  # A singular placement has no normal matrix.
        for index, (points, faces, colours, normals, _) in groups.items():
            material, factor = self.material(index)
            supplied = None
            if normal_matrix is not None and any(n is not None for n in normals):
                vectors = [n if n is not None else np.zeros_like(p) for p, n in zip(points, normals)]
                supplied = unit_normals(np.concatenate(vectors) @ normal_matrix)
                if not supplied.any():
                    supplied = None
            points = np.concatenate(points) @ linear.T + transform[:3, 3]
            faces = np.concatenate(faces)
            if mirrored:
                faces = faces[:, ::-1]  # A mirrored shape is inside out.
            rgb = _srgb(np.concatenate([c[:, :3] for c in colours]) * factor)
            colour, varying = "#" + rgb[0].tobytes().hex(), None
            if (rgb != rgb[0]).any():
                varying = rgb
                unique, counts = np.unique(rgb.view("V3").ravel(), return_counts=True)
                colour = "#" + unique[counts.argmax()].tobytes().hex()
            part = mesh_part("", labels[-1], Material(0, material[0], material[1], colour),
                             points, faces, printable, varying, supplied)
            extra = len(groups) > 1
            self.found.append(_place(
                part, path + ((f"material-{material[0]}",) if extra else ()),
                labels + ((material[1],) if extra else ()), component))

    def material(self, index):
        if index is None:
            return (-1, "Unassigned"), _NO_COLOUR[:3]
        material = self.document["materials"][index]
        factor = material.get("pbrMetallicRoughness", {}).get("baseColorFactor", _NO_COLOUR)
        return (index, material.get("name") or f"Material {index}"), np.asarray(factor, dtype=float)[:3]

    def array(self, index, width=None):
        accessor = self.document["accessors"][index]
        columns = _WIDTHS[accessor["type"]]
        if "sparse" in accessor or "bufferView" not in accessor or (width and columns != width):
            raise ValueError(f"unsupported data in accessor {index}")
        view = self.document["bufferViews"][accessor["bufferView"]]
        if view["buffer"] != 0 or "uri" in self.document["buffers"][0]:
            raise ValueError("its data is in another file")
        dtype = np.dtype(_TYPES[accessor["componentType"]])
        offset, start = accessor.get("byteOffset", 0), view.get("byteOffset", 0)
        body = self.body[start:start + view["byteLength"]]
        stride = view.get("byteStride", columns * dtype.itemsize)
        if min(offset, start, accessor["count"]) < 0 or stride < columns * dtype.itemsize:
            raise ValueError(f"invalid accessor {index}")
        values = np.ndarray((accessor["count"], columns), dtype, body, offset, (stride, dtype.itemsize))
        if accessor.get("normalized"):
            values = np.maximum(values / np.iinfo(dtype).max, -1)
        return values


def _place(part, path, labels, component):
    from dataclasses import replace

    return replace(part, path=path, labels=labels, component=component)
