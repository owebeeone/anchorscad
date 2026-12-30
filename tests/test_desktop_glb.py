"""Opening GLB files, from AnchorSCAD and from other programs."""
import json
import struct

import numpy as np
import pytest

from anchorscad_desktop.glb import load_glb

CORNERS = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype="<f4")
FACES = np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3], [2, 0, 3]])


class Glb:
    """A small file. Its shape is a metre-sized corner, which is 1/6 cubic metre."""

    def __init__(self, **document):
        self.body = b""
        self.document = {"asset": {"version": "2.0"}, "bufferViews": [], "accessors": [], **document}

    def add(self, array, kind, **extra):
        code = {"f4": 5126, "u1": 5121, "u2": 5123, "u4": 5125}[array.dtype.str[1:]]
        self.document["bufferViews"].append(
            {"buffer": 0, "byteOffset": len(self.body), "byteLength": array.nbytes})
        self.document["accessors"].append({"bufferView": len(self.document["bufferViews"]) - 1,
                                           "componentType": code, "count": len(array), "type": kind, **extra})
        self.body += array.tobytes() + b"\0" * (-array.nbytes % 4)
        return len(self.document["accessors"]) - 1

    def corner(self, **extra):
        return {"attributes": {"POSITION": self.add(CORNERS, "VEC3")},
                "indices": self.add(FACES.ravel().astype("<u2"), "SCALAR"), **extra}

    def write(self, path):
        self.document["buffers"] = [{"byteLength": len(self.body)}]
        text = json.dumps(self.document).encode()
        text += b" " * (-len(text) % 4)
        path.write_bytes(b"".join((
            struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(self.body)),
            struct.pack("<I4s", len(text), b"JSON"), text,
            struct.pack("<I4s", len(self.body), b"BIN\0"), self.body)))
        return path


def volume(mesh):
    """In cubic metres. Negative when the faces point inwards."""
    a, b, c = (mesh.vertices[mesh.faces[:, i]] / 1000 for i in range(3))
    return np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6


def test_our_own_file(tmp_path):
    p = pytest.importorskip("pythonopenscad")
    from pythonopenscad.materials import Material, export_regions

    r1 = p.Component("power/R1", "R1")
    model = p.LazyUnion()(
        p.Color(c="red")(p.Cube([1, 2, 3])).setDescriptor(Material("body", component=r1)),
        p.Cube(1).translate([5, 0, 0]).setDescriptor(Material("lead", component=r1)),
        p.Cube(1).translate([9, 0, 7]).setDescriptor(Material("guide", False))).setMetadataName("Board")
    path = tmp_path / "board.glb"
    p.generate_resources(model, glb=path)
    scene = load_glb(path)
    assert scene.name == "Board"
    assert [(part.labels, part.material.name, part.printable) for part in scene.parts] == [
        (("Board", "R1", "body"), "body", True), (("Board", "R1", "lead"), "lead", True),
        (("Board", "guide"), "guide", False)]
    assert scene.parts[0].material.colour == "#ff0000"
    for part, region in zip(scene.parts, export_regions(model)):
        low, high = part.mesh.vertices.min(axis=0), part.mesh.vertices.max(axis=0)
        np.testing.assert_allclose([*low, *high], region[2].bounding_box(), atol=1e-5)
        assert volume(part.mesh) * 1e9 == pytest.approx(region[2].volume(), rel=1e-5)


def test_open_as_a_source(tmp_path):
    from anchorscad_desktop.sources import read_source

    glb = Glb(nodes=[{"mesh": 0, "name": "corner"}])
    glb.document["meshes"] = [{"primitives": [glb.corner()]}]
    source = read_source(glb.write(tmp_path / "corner.GLB"))
    (choice,) = source.choices.values()
    assert choice.mesh.parts[0].labels == ("corner",)


def test_nested_transforms(tmp_path):
    turn = np.sqrt(.5)
    glb = Glb(nodes=[
        {"name": "top", "translation": [0, 0, 2], "children": [1, 2]},
        {"name": "turned", "rotation": [0, turn, 0, turn], "scale": [2, 2, 2], "mesh": 0},
        {"name": "mirrored", "matrix": [-1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 5, 0, 0, 1], "mesh": 0}])
    glb.document["meshes"] = [{"primitives": [glb.corner()]}]
    turned, mirrored = load_glb(glb.write(tmp_path / "a.glb")).parts
    assert turned.path[0] == mirrored.path[0] and turned.path != mirrored.path
    # A quarter turn about Y takes X to -Z and Z to X. Then Y is up, and Z faces the viewer.
    np.testing.assert_allclose(turned.mesh.vertices, 1000 * np.array(
        [[0, -2, 0], [0, 0, 0], [0, -2, 2], [2, -2, 0]]), atol=1e-3)
    assert volume(turned.mesh) == pytest.approx(8 / 6)
    assert volume(mirrored.mesh) == pytest.approx(1 / 6)
    assert mirrored.mesh.vertices[:, 0].min() == 4000


def test_supplied_normals_with_mirrored_nonuniform_transform_and_missing_primitive(tmp_path):
    glb = Glb(nodes=[{"mesh": 0, "scale": [-2, 3, 4], "translation": [7, 8, 9]}])
    supplied, missing = glb.corner(), glb.corner()
    normal = np.array([[1, 1, 1]] * 4, dtype="<f4") / np.sqrt(np.float32(3))
    supplied["attributes"]["NORMAL"] = glb.add(normal, "VEC3")
    glb.document["meshes"] = [{"primitives": [supplied, missing]}]
    path = glb.write(tmp_path / "mixed.glb")
    (part,) = load_glb(path).parts
    normals = part.mesh.normals
    assert not normals.flags.writeable
    expected = np.array([-.5, -.25, 1 / 3])
    expected /= np.linalg.norm(expected)
    np.testing.assert_allclose(normals[:4], np.tile(expected, (4, 1)), atol=1e-6)
    assert not normals[4:].any()
    np.testing.assert_array_equal(part.mesh.faces[:4], FACES[:, ::-1])
    assert volume(part.mesh) > 0

    glb.document["nodes"][0]["scale"] = [0, 3, 4]
    (part,) = load_glb(glb.write(path)).parts
    assert part.mesh.normals is None


def test_kicad_style_file(tmp_path):
    """One primitive per face, internal node numbers, lines, and names on the meshes."""
    glb = Glb(nodes=[{"children": [1]}, {"mesh": 0, "name": "=>[0:1:1:2]"}], scenes=[{"nodes": [0]}], scene=0,
              materials=[{"name": "mat_0", "pbrMetallicRoughness": {"baseColorFactor": [.5, 1, 0, 1]}}, {}])
    points = glb.add(CORNERS, "VEC3")
    primitives = [{"attributes": {"POSITION": points}, "material": int(i == 3),
                   "indices": glb.add(face.astype("<u4"), "SCALAR")} for i, face in enumerate(FACES)]
    primitives.append({"attributes": {"POSITION": points}, "mode": 1})
    glb.document["meshes"] = [{"name": "board_copper", "primitives": primitives}]
    scene = load_glb(glb.write(tmp_path / "board.glb"))
    assert scene.name == "board"
    assert [(part.labels, len(part.mesh.faces), part.material.colour) for part in scene.parts] == [
        (("board_copper", "mat_0"), 3, "#bcff00"), (("board_copper", "Material 1"), 1, "#ffffff")]


def test_vertex_colours_strips_and_strides(tmp_path):
    glb = Glb(nodes=[{"mesh": 0}], materials=[{"pbrMetallicRoughness": {"baseColorFactor": [1, 1, 0, 1]}}])
    # Position and colour of each vertex side by side.
    rows = np.zeros(4, dtype=[("point", "<f4", 3), ("colour", "u1", 4)])
    rows["point"] = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]]
    rows["colour"] = [[255, 0, 0, 255]] * 3 + [[0, 255, 255, 255]]
    glb.body = rows.tobytes()
    glb.document["bufferViews"] = [{"buffer": 0, "byteLength": rows.nbytes, "byteStride": 16}]
    glb.document["accessors"] = [
        {"bufferView": 0, "componentType": 5126, "count": 4, "type": "VEC3"},
        {"bufferView": 0, "byteOffset": 12, "componentType": 5121, "normalized": True, "count": 4, "type": "VEC4"}]
    attributes = {"POSITION": 0, "COLOR_0": 1}
    glb.document["meshes"] = [{"primitives": [{"attributes": attributes, "material": 0, "mode": 5}]}]
    (part,) = load_glb(glb.write(tmp_path / "strip.glb")).parts
    assert part.mesh.colours.tolist() == [[255, 0, 0]] * 3 + [[0, 255, 0]]
    assert part.material.colour == "#ff0000"
    a, b, c = (part.mesh.vertices[part.mesh.faces[:, i]] for i in range(3))
    normals = np.cross(b - a, c - a)
    assert len(normals) == 2 and (normals[:, 1] < 0).all()  # Both face the same way.


@pytest.mark.parametrize("change, message", [
    (lambda d: d.update(extensionsRequired=["KHR_draco_mesh_compression"]), "KHR_draco_mesh_compression"),
    (lambda d: d.update(scenes=[{"nodes": [0, 0]}]), "used twice"),
    (lambda d: d["nodes"][0].update(mesh=5), "Invalid"),
    (lambda d: d["accessors"][0].update(count=500), "Invalid"),
    (lambda d: d["accessors"][0].update(sparse={}), "accessor 0"),
    (lambda d: d["accessors"][1].update(count=2), "no solid"),
    (lambda d: d["accessors"][0].update(count=2), "triangles"),
    (lambda d: d["nodes"].clear(), "no solid"),
])
def test_bad_files(tmp_path, change, message):
    glb = Glb(nodes=[{"mesh": 0, "name": "corner"}])
    glb.document["meshes"] = [{"primitives": [glb.corner()]}]
    change(glb.document)
    with pytest.raises(ValueError, match=message):
        load_glb(glb.write(tmp_path / "bad.glb"))


@pytest.mark.parametrize("data", [b"", b"glTF", b"solid part", struct.pack("<4sII", b"glTF", 1, 12),
                                  struct.pack("<4sII", b"glTF", 2, 999), struct.pack("<4sII", b"glTF", 2, 12)])
def test_not_a_glb(tmp_path, data):
    path = tmp_path / "bad.glb"
    path.write_bytes(data)
    with pytest.raises(ValueError, match="GLB"):
        load_glb(path)


def test_computed_normals_join_split_edges_and_preserve_sharp_creases():
    from anchorscad_desktop.normals import computed_normals

    # Two triangles share positions but use separate indices, as in a flat STL
    # or a GLB primitive with split shading attributes.
    verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                      [1, 0, 0], [0, 0, 0], [0, -1, .1]], dtype=float)
    faces = np.arange(6).reshape(2, 3)
    shallow = computed_normals(verts, faces)
    np.testing.assert_allclose(shallow[[0, 1]], shallow[[4, 3]], atol=1e-6)
    assert (shallow[[0, 1], 1] > 0).all()
    np.testing.assert_allclose(shallow[2], [0, 0, 1], atol=1e-6)

    verts[-1] = [0, 0, 1]
    sharp = computed_normals(verts, faces)
    np.testing.assert_allclose(sharp[:3], [[0, 0, 1]] * 3, atol=1e-6)
    np.testing.assert_allclose(sharp[3:], [[0, 1, 0]] * 3, atol=1e-6)
