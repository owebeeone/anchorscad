"""Portable 3MF assembly adapter. Coordinates are in millimetres."""
from collections import Counter
from dataclasses import dataclass, replace
from hashlib import sha256
from io import BytesIO
from zipfile import BadZipFile, ZipFile
from pathlib import Path
import re

import numpy as np


@dataclass(frozen=True)
class Material:
    resource: int
    index: int
    name: str
    colour: str


@dataclass(frozen=True, eq=False)
class Mesh:
    vertices: np.ndarray
    faces: np.ndarray
    colours: np.ndarray | None = None  # Packed RGB bytes per vertex, when nonuniform.
    normals: np.ndarray | None = None  # World-frame vertex normals. Zero marks missing data.


@dataclass(frozen=True)
class Part:
    path: tuple[str, ...]
    labels: tuple[str, ...]
    material: Material
    mesh: Mesh
    printable: bool
    component: str | None = None


@dataclass(frozen=True)
class Scene:
    file: Path
    name: str
    parts: tuple[Part, ...]
    revision: str
    annotations: dict | None = None

    def groups(self, materials=False):
        """Map tree paths to all descendant instance paths."""
        groups = {}
        for part in self.parts:
            if materials:
                keys = [(part.material,), (part.material, part.path)]
            else:
                keys = [part.path[:i] for i in range(1, len(part.path) + 1)]
            for key in keys:
                groups.setdefault(key, set()).add(part.path)
        return groups


UNITS = dict(micron=.001, millimeter=1., centimeter=10., inch=25.4,
             foot=304.8, meter=1000.)


def placement(text):
    if text is None:
        return np.eye(4, 3)
    matrix = np.array([float(x) for x in text.split()])
    if matrix.size != 12 or not np.isfinite(matrix).all():
        raise ValueError("Expected a finite 3MF build transform with 12 coefficients")
    return matrix.reshape(4, 3)


def load_scene(filename):
    from anchorscad_lib.threemf import parse_xml, schema

    path = Path(filename).resolve()
    data = path.read_bytes()
    try:
        # Use the same safe parser and schema as read_model, allowing multiple roots.
        with ZipFile(BytesIO(data)) as archive:
            root = parse_xml(archive.read("3D/3dmodel.model"))
        if root.tag != f"{{{schema.ns.xml}}}model" or root.get("requiredextensions"):
            raise ValueError("Expected a portable 3MF core model without required extensions")
        for item in root.findall("{*}build/{*}item"):
            value = item.get("printable", "1")
            if value not in ("true", "false", "0", "1"):
                raise ValueError("Invalid 3MF printable attribute")
            item.set("printable", "0" if value in ("false", "0") else "1")
        model = schema.SPEC.deserialize(root)[0]
    except (BadZipFile, KeyError, SyntaxError, AttributeError, TypeError) as exc:
        raise ValueError(f"Invalid portable 3MF package: {exc}") from exc
    if model.unit not in UNITS:
        raise ValueError(f"Unsupported length unit: {model.unit}")
    resources = model.resources
    objects = {o.id: o for o in resources.objects}
    if len(objects) != len(resources.objects):
        raise ValueError("Duplicate object ID")
    for obj in objects.values():
        if obj.components:
            for component in obj.components.entries:
                # Newer 3MF schemas expose transform as a declared attribute.
                if (getattr(component, "transform", None) is not None
                        or "transform" in dict(component.xdatatree_unused_xml_attributes or ())):
                    raise ValueError(f"Unsupported component transform in object {obj.id}")

    def material(obj):
        if obj.pid is None and obj.pindex is None:
            return Material(-1, -1, "Unassigned", "#95A4B7")
        palette = resources.materials
        if (not palette or obj.pid != palette.id or obj.pindex is None
                or not 0 <= obj.pindex < len(palette.entries)):
            raise ValueError(f"Invalid material reference on object {obj.id}")
        entry = palette.entries[obj.pindex]
        if not re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", entry.displaycolor):
            raise ValueError(f"Invalid material colour on object {obj.id}")
        return Material(obj.pid, obj.pindex, entry.name, entry.displaycolor[:7])

    parts = []
    meshes = {}

    def walk(items, prefix, labels, ancestors, transform, printable, inherited=None):
        counts = Counter()
        for item in items:
            oid = item.objectid
            if oid in ancestors or oid not in objects:
                raise ValueError(f"Cyclic or missing object reference: {oid}")
            obj = objects[oid]
            component = getattr(obj, "component", None) or inherited
            counts[oid] += 1
            key = prefix + (f"{oid}.{counts[oid]}",)
            names = labels + (obj.name or f"Object {oid}",)
            if obj.components:
                walk(obj.components.entries, key, names, ancestors | {oid}, transform, printable, component)
                continue
            if obj.mesh is None:
                raise ValueError(f"Object {oid} has no mesh or components")
            cache_key = (oid, transform.tobytes())
            if cache_key not in meshes:
                vertices = obj.mesh.vertices.vertices
                faces = obj.mesh.triangles.triangles
                if (not vertices.size or not faces.size or faces.min() < 0
                        or faces.max() >= len(vertices)):
                    raise ValueError(f"Invalid mesh on object {oid}")
                # 3MF uses row vectors, with translation in the fourth row.
                points = (vertices @ transform[:3] + transform[3]) * UNITS[model.unit]
                if not np.isfinite(points).all():
                    raise ValueError(f"Non-finite coordinates on object {oid}")
                points.flags.writeable = faces.flags.writeable = False
                meshes[cache_key] = Mesh(points, faces)
            parts.append(Part(key, names, material(obj), meshes[cache_key], printable, component))

    for index, item in enumerate(model.build.items):
        label = "Assembly" if item.printable != 0 else f"Helper {index}"
        walk([item], (f"build-{index}",), (label,),
             set(), placement(item.transform), item.printable != 0)
    if not any(p.printable for p in parts):
        raise ValueError("No printable geometry")
    root = objects[next(item.objectid for item in model.build.items if item.printable != 0)]
    annotations = None
    if getattr(resources, "annotations", None):
        from anchorscad_lib.threemf import read_annotations
        annotations = read_annotations(model)
    return Scene(path, root.name or path.stem, tuple(parts), sha256(data).hexdigest(), annotations)


def split_build(scene):
    """Separate printable roots only. Nonprintable references belong to the file."""
    roots = {}
    for part in scene.parts:
        if part.printable:
            roots.setdefault(part.path[0], []).append(part)
    if len(roots) == 1:
        return {"main": scene}
    seen = Counter()
    result = {}
    for parts in roots.values():
        oid = parts[0].path[1].split(".")[0]
        seen[oid] += 1
        key = f"object-{oid}-{seen[oid]}"
        # Preserve build order within each item and include hidden file helpers.
        group = tuple(p for p in scene.parts if not p.printable or p.path[0] == parts[0].path[0])
        result[key] = replace(scene, name=parts[0].labels[1], parts=group)
    return result


def unit_normals(vectors):
    vectors = np.asarray(vectors, dtype=float)
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return np.divide(vectors, lengths, out=np.zeros_like(vectors),
                     where=(lengths > 0) & np.isfinite(lengths))


def mesh_part(key, label, material, vertices, faces, printable=True, colours=None, normals=None):
    vertices = np.ascontiguousarray(vertices, dtype=float)
    faces = np.ascontiguousarray(faces, dtype=np.uint32)
    if not faces.size or not np.isfinite(vertices).all() or faces.max() >= len(vertices):
        raise ValueError(f"Invalid triangles in {label}")
    vertices.flags.writeable = faces.flags.writeable = False
    if colours is not None:
        if colours.shape != vertices.shape or colours.dtype != np.uint8:
            raise ValueError(f"Invalid vertex colours in {label}")
        colours = np.ascontiguousarray(colours)
        colours.flags.writeable = False
    if normals is not None:
        normals = np.ascontiguousarray(normals, dtype=np.float32)
        if normals.shape != vertices.shape or not np.isfinite(normals).all():
            raise ValueError(f"Invalid vertex normals in {label}")
        normals.flags.writeable = False
    return Part((key,), (label,), material, Mesh(vertices, faces, colours, normals), printable)


def load_stl(filename):
    from stl import mesh

    path = Path(filename).resolve()
    data = path.read_bytes()
    if len(data) >= 84 and not data.lstrip().lower().startswith(b"solid"):
        if len(data) < 84 + 50 * int.from_bytes(data[80:84], "little"):
            raise ValueError("Truncated binary STL")
    try:
        with path.open("rb") as stream:
            meshes = list(mesh.Mesh.from_multi_file(str(path), fh=stream, calculate_normals=False))
    except (AssertionError, RuntimeError, ValueError, TypeError, OSError) as exc:
        raise ValueError(f"Invalid STL geometry: {exc}") from exc
    parts = []
    for index, solid in enumerate(meshes):
        vertices = solid.vectors.reshape(-1, 3)
        faces = np.arange(len(vertices)).reshape(-1, 3)
        label = solid.name or path.stem
        if isinstance(label, bytes):
            label = label.decode("utf8", "replace").strip()
        normals = unit_normals(solid.normals)
        parts.append(mesh_part(f"solid-{index}", label[:100] or path.stem,
                               Material(-1, -1, "Unassigned", "#95A4B7"), vertices, faces,
                               normals=np.repeat(normals, 3, axis=0) if normals.any() else None))
    if not parts:
        raise ValueError("STL has no triangles")
    return Scene(path, path.stem, tuple(parts), sha256(data).hexdigest())


def _manifold_normals(mesh):
    if mesh.vert_properties.shape[1] < 6 or not hasattr(mesh, "has_normals"):
        return None
    normals = None
    for run, (start, end) in enumerate(zip(mesh.run_index[:-1], mesh.run_index[1:])):
        if start == end or not mesh.has_normals(run):
            continue
        if normals is None:
            normals = np.zeros((len(mesh.vert_properties), 3), dtype=np.float32)
        # Run offsets count corners. Flagged and unflagged runs use separate
        # property vertices. The normal slots are already in world coordinates.
        vertices = mesh.tri_verts[int(start) // 3:int(end) // 3]
        normals[vertices] = mesh.vert_properties[vertices, 3:6]
    return normals


def python_scene(doc, index, example, session):
    """Use the native Manifold region pipeline without starting a second viewer."""
    from .discovery import _imports

    model = doc.build(index, example)
    label = doc.models[index].name
    with _imports(doc.path, doc._module):
        if doc.kind == "AnchorSCAD":
            from anchorscad.renderer import render
            params = doc.models[index].target.get_example_params(example or "default")
            ontology = getattr(params, "ontology", None)
            model = render(model[0], **({"ontology": ontology} if ontology else {})).rendered_shape
            label += f" / {example}"
        regions = list(session.export_regions(model))
    digest = sha256()
    parts = []
    palette = {}
    annotations = {}
    descriptor = model.getDescriptor()
    if hasattr(descriptor, "edges") and hasattr(descriptor, "nodes"):
        annotations["ontology"] = dict(edges=descriptor.edges, nodes=descriptor.nodes)
    for i, region in enumerate(regions):
        name, printable, solid = region
        mesh = solid.to_mesh64()
        values = mesh.vert_properties
        colour = "#95A4B7"
        colours = None
        if values.shape[1] >= 10:
            rgb = np.rint(255 * np.clip(values[:, 6:9], 0, 1)).astype(np.uint8)
            if np.all(rgb == rgb[0]):
                colour = "#" + rgb[0].tobytes().hex()
            else:
                # The Parts panel needs one swatch even for a multicoloured mesh.
                colours = np.ascontiguousarray(rgb)
                codes = colours.view("V3").ravel()
                unique, counts = np.unique(codes, return_counts=True)
                colour = "#" + unique[counts.argmax()].tobytes().hex()
        title = name or model.getMetadataName() or label
        identity = name or "Unassigned", colour, printable
        mat = Material(0, palette.setdefault(identity, len(palette)), identity[0], colour)
        part = mesh_part(f"region-{i}", str(title), mat, values[:, :3], mesh.tri_verts,
                         printable, colours, _manifold_normals(mesh))
        component = getattr(region, "component", None)
        if component:
            # Group the materials of a component, as in a 3MF file.
            annotations.setdefault("components", {})[component.id] = dict(
                label=component.label, data=component.data)
            part = replace(part, component=component.id, path=(f"component-{component.id}",) + part.path,
                           labels=(component.label or component.id,) + part.labels)
            digest.update(component.id.encode())
        digest.update(repr((part.labels, mat, printable)).encode())
        digest.update(part.mesh.vertices)
        digest.update(part.mesh.faces)
        if colours is not None:
            digest.update(colours)
        if part.mesh.normals is not None:
            digest.update(part.mesh.normals)
        parts.append(part)
    if not any(p.printable for p in parts):
        raise ValueError(f"{label} produced no printable 3D solids")
    digest.update(repr(annotations).encode())
    return Scene(doc.path.resolve(), label, tuple(parts), digest.hexdigest(), annotations or None)
