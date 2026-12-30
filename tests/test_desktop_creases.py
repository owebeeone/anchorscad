"""Continuity across shared edges, including split GLB vertices."""
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from anchorscad_desktop.normals import crease_edges
from anchorscad_desktop.scene import Material, Scene, mesh_part


def panels():
    # The two endpoints have different normals along the edge but agree across it.
    return mesh_part("panels", "panels", Material(1, 0, "grey", "#aaaaaa"),
                     [[-1, 0, 0], [1, 0, 0], [0, 1, .1],
                      [1, 0, 0], [-1, 0, 0], [0, -1, .1]],
                     [[0, 1, 2], [3, 4, 5]],
                     normals=[[0, 0, 1], [0, .6, .8], [0, 0, 1],
                              [0, .6, .8], [0, 0, 1], [0, 0, 1]])


def test_shared_endpoints_and_normal_sources():
    mesh = panels().mesh
    smooth = [[True, True, False]] * 2
    np.testing.assert_array_equal(crease_edges(mesh, "provided"), smooth)
    np.testing.assert_array_equal(crease_edges(mesh, "computed"), smooth)
    assert crease_edges(mesh, "face").all()
    assert crease_edges(replace(mesh, normals=None), "provided").all()
    for corner in (3, 4):
        changed = mesh.normals.copy()
        changed[corner] = [0, 1, 0]
        assert crease_edges(replace(mesh, normals=changed), "provided").all()
    nonmanifold = replace(mesh, faces=mesh.faces[[0, 1, 0]])
    assert crease_edges(nonmanifold, "provided").all()


@pytest.mark.parametrize("tilt, sharp", [(0., False), (5e-10, False), (1e-8, True)])
def test_shallow_face_normal_break(tilt, sharp):
    mesh = panels().mesh
    vertices = mesh.vertices.copy()
    vertices[:, 2] = 0.
    vertices[-1, 2] = tilt
    edges = crease_edges(replace(mesh, vertices=vertices), "face")
    assert np.all(edges[:, 2] == sharp)


def test_wireframe_opacity_and_picking():
    for module in ("moderngl", "glial", "yidl_undoable"):
        pytest.importorskip(module)
    from anchorscad_desktop.render import Renderer
    from anchorscad_desktop.view_state import CameraState, Display, ViewState, VisibilityState

    part = panels()
    scene = Scene(Path("panels.glb"), "panels", (part,), "test")
    camera = CameraState((0, 0, 0), 3, tuple(map(tuple, np.eye(3))))
    state = ViewState(scene, camera, VisibilityState(frozenset()))
    renderer = Renderer(scene)

    def draw(mode):
        display = Display(wireframe="creases", normals=mode)
        assert Display.decode(display.encode()) == display
        pixels, (w, h) = renderer.render(replace(state, display=display), 120, 120)
        return np.frombuffer(pixels, dtype=np.uint8).reshape(h, w, 4)[:, :, 3]

    try:
        smooth = draw("provided")
        assert 0 < smooth[120, 120] < 100
        assert smooth.max() == 255
        assert renderer.pick(60, 60) == (part.path,)
        assert not renderer.pick(60, 40)
        assert draw("face")[120, 120] == 255
        np.testing.assert_array_equal(draw("computed"), smooth)
        np.testing.assert_array_equal(draw("provided"), smooth)
    finally:
        renderer.close()


@pytest.mark.parametrize("mode", ["provided", "computed", "face"])
def test_overlay_preserves_lighting_and_occludes_rear_edges(mode):
    for module in ("moderngl", "glial", "yidl_undoable"):
        pytest.importorskip(module)
    from anchorscad_desktop.render import Renderer
    from anchorscad_desktop.view_state import CameraState, Display, ViewState, VisibilityState

    front = panels()
    colours = np.array([[230, 70, 90], [20, 220, 120], [80, 120, 240]] * 2, dtype="u1")
    front = replace(front, mesh=replace(front.mesh, colours=colours))
    rear = mesh_part("rear", "rear", front.material,
                     [[-.3, .5, -1], [.3, .5, -1], [0, .6, -1]], [[0, 1, 2]])
    scene = Scene(Path("panels.glb"), "panels", (front, rear), "test")
    camera = CameraState((0, 0, 0), 3, tuple(map(tuple, np.eye(3))))
    state = ViewState(scene, camera, VisibilityState(frozenset()))
    renderer = Renderer(scene)

    def draw(wireframe, hidden=frozenset()):
        display = Display(wireframe=wireframe, normals=mode)
        assert Display.decode(display.encode()) == display
        view = replace(state, display=display, visibility=VisibilityState(hidden))
        pixels, (w, h) = renderer.render(view, 120, 120)
        return np.frombuffer(pixels, dtype=np.uint8).reshape(h, w, 4)

    try:
        shaded = draw(False)
        overlay = draw("overlay")
        assert renderer.pick(60, 40) == (front.path,)
        np.testing.assert_array_equal(overlay[150:166, 105:135], shaded[150:166, 105:135])
        np.testing.assert_array_equal(overlay[:, :, 3], shaded[:, :, 3])
        assert np.any(overlay[120, 120, :3] != shaded[120, 120, :3])
        np.testing.assert_array_equal(overlay, draw("overlay", frozenset([rear.path])))
    finally:
        renderer.close()
