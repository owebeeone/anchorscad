"""Portable assembly and logical view tests using real reader, Glial and YIDL."""
import asyncio
from copy import deepcopy
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
import numpy as np
import pytest

pytest.importorskip("glial")
pytest.importorskip("yidl_undoable")
pytest.importorskip("gryth_pyrolyze")
from gryth_pyrolyze import Desktop
from anchorscad_lib.threemf import Region, write_3mf

from anchorscad_desktop.scene import load_scene, load_stl
from anchorscad_desktop.view_state import AssemblyView, fit, restore

SAMPLE = Path(__file__).parents[1] / "dev-docs/viewer-samples/Spindle.3mf"


@pytest.fixture
def desk():
    host = Desktop(backend="qt6")
    yield host
    asyncio.run(host.shutdown())


def fixture(tmp_path, edit):
    path = tmp_path / "assembly.3mf"
    v = np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1]], float)
    f = np.array([[0,2,1],[0,1,3],[1,2,3],[2,0,3]])
    write_3mf([Region(v, f, "A"), Region(v+3, f, "B"),
               Region(v+6, f, "Guide", printable=False)], path, slicer_references=True)
    with ZipFile(path) as archive:
        root = etree.fromstring(archive.read("3D/3dmodel.model"))
    edit(root)
    with ZipFile(path, "w") as archive:
        archive.writestr("3D/3dmodel.model", etree.tostring(root))
    return load_scene(path)


def test_stl_stored_facet_normal_and_zero_fallback(tmp_path):
    path = tmp_path / "plate.stl"

    def read(normal):
        path.write_text(f"solid plate\nfacet normal {normal}\nouter loop\n"
                        "vertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\n"
                        "endloop\nendfacet\nendsolid plate\n")
        return load_stl(path).parts[0].mesh.normals

    # The stored direction is deliberately different from the geometric +Z.
    np.testing.assert_array_equal(read("0 2 0"), [[0, 1, 0]] * 3)
    assert read("0 0 0") is None


def test_units_placement_repeated_instances_and_helpers(tmp_path):
    def edit(root):
        root.set("unit", "inch")
        root.find(".//{*}item").set("transform", "0 1 0 -1 0 0 0 0 1 2 3 4")
        node = root.find(".//{*}component")
        node.getparent().append(deepcopy(node))
        bases = root.findall(".//{*}base")
        bases[1].set("name", bases[0].get("name"))

    scene = fixture(tmp_path, edit)
    a, b, copy, guide = scene.parts
    assert a.mesh is copy.mesh and a.path != copy.path
    assert a.material.name == b.material.name and a.material != b.material
    assert scene.groups(True)[(a.material,)] == {a.path, copy.path}
    assert scene.groups()[a.path[:-1]] == {a.path, copy.path, b.path}
    np.testing.assert_allclose(a.mesh.vertices[1], np.array([2,4,4])*25.4)
    assert restore(scene, None).visibility.hidden == {guide.path}


@pytest.mark.parametrize("attribute,value,message", [
    ("transform", "1 0 0 0 1 0 0 0 1 10 0 0", "component transform"),
    ("objectid", "999", "missing"),
    ("objectid", "4", "Cyclic"),
])
def test_invalid_references(tmp_path, attribute, value, message):
    def edit(root):
        node = root.find(".//{*}component")
        duplicate = deepcopy(node)
        duplicate.set(attribute, value)
        node.getparent().append(duplicate)

    with pytest.raises(ValueError, match=message):
        fixture(tmp_path, edit)


def test_visibility_queue_rollback_and_disposal(tmp_path, desk):
    scene = load_scene(SAMPLE)
    a = AssemblyView(scene, desk, tmp_path, "A")
    b = AssemblyView(scene, desk, tmp_path, "B")
    initial = b.projection()
    part = scene.parts[0]
    a.command("select", [part.path])
    a.command("isolate")
    assert a.projection().visibility == initial.visibility
    desk.delivery.drain()
    isolated = a.projection()
    assert isolated.visibility.hidden == a.paths - {part.path}
    assert isolated.selected == {part.path} and a.history.can_undo()
    a.command("undo")
    desk.delivery.drain()
    assert a.projection().visibility == initial.visibility and a.history.can_redo()
    a.command("redo")
    desk.delivery.drain()
    assert a.projection() == isolated
    assert a.projection().scene is scene and a.projection().camera == initial.camera
    assert b.projection() == initial
    assert not a.history.redo() and not desk.delivery.pending

    with pytest.raises(RuntimeError):
        with a.history.begin():
            a.record.hidden = ()
            raise RuntimeError("cancel preview")
    assert a.record.hidden == tuple(sorted(isolated.visibility.hidden))
    desk.delivery.drain()
    assert a.projection() == isolated
    a.command("restore")
    a.close()
    desk.delivery.drain()
    assert a.projection() == isolated
    a.history.undo()
    assert not desk.delivery.pending
    b.close()


def test_camera_visibility_restart(tmp_path, desk):
    scene = load_scene(SAMPLE)
    a = AssemblyView(scene, desk, tmp_path)
    initial = a.projection()
    camera = initial.camera.move(20, 12, 400).move(12, 7, 400, pan=True).zoom(2)
    assert camera.target != initial.camera.target and camera.span < initial.camera.span
    a.command("camera", camera)
    assert a.history.can_undo()
    a.command("select", [scene.parts[0].path])
    a.command("hide")
    desk.delivery.drain()
    a.tools.set((120, 90, False))
    a.close()
    b = AssemblyView(load_scene(SAMPLE), desk, tmp_path)
    assert b.tools.get() == (120, 90, False)
    assert b.projection().visibility.hidden == {scene.parts[0].path}
    assert b.projection().camera == camera and not b.history.can_undo()
    b.command("select", [scene.parts[0].path])
    b.command("show")
    desk.delivery.drain()
    assert not b.projection().visibility.hidden
    assert fit(scene, b.paths, camera) == camera
    b.command("select", [scene.parts[0].path, scene.parts[-1].path])
    b.command("hide")
    b.close()
    changed = AssemblyView(replace(scene, revision="changed"), desk, tmp_path)
    assert changed.projection().visibility.hidden == {scene.parts[-1].path}
    changed.close()


def test_invalid_archive(tmp_path):
    path = tmp_path / "bad.3mf"
    path.write_bytes(b"not a zip")
    with pytest.raises(ValueError, match="Invalid portable 3MF"):
        load_scene(path)


def test_subtree_and_material_selection_have_different_members(tmp_path, desk):
    def group_two(root):
        parent = root.find(".//{*}components")
        nested = deepcopy(parent.getparent())
        nested.set("id", "50")
        nested.set("name", "Carriage")
        node = parent[0]
        parent.remove(node)
        parent[0].set("objectid", "50")
        parent.append(node)
        parent.getparent().getparent().append(nested)

    scene = fixture(tmp_path, group_two)
    a, b, other, helper = scene.parts
    subtree = scene.groups()[a.path[:-1]]
    assert subtree == {a.path, b.path}
    assert scene.groups(True)[(a.material,)] == {a.path, other.path}
    view = AssemblyView(scene, desk, tmp_path)
    view.command("select", subtree)
    view.command("hide")
    desk.delivery.drain()
    assert view.projection().visibility.hidden == {a.path, b.path, helper.path}
    view.command("restore")
    desk.delivery.drain()
    assert not view.projection().visibility.hidden
    view.close()


def test_screen_plane_rotation_and_legacy_camera():
    from anchorscad_desktop.view_state import legacy_orientation

    scene = load_scene(SAMPLE)
    saved = {"revision": scene.revision, "hidden": [], "camera": {
        "target": [1, 2, 3], "span": 80, "azimuth": .2, "elevation": .4}}
    start = restore(scene, saved).camera
    assert start.orientation == legacy_orientation(.2, .4)
    diagonal = start.rotate(30, 40)
    assert diagonal.target == start.target and diagonal.span == start.span
    # A point facing the eye moves in the drag direction, without local roll.
    np.testing.assert_allclose(diagonal.basis() @ start.basis()[2],
                               [.6*np.sin(.45), .8*np.sin(.45), np.cos(.45)], atol=1e-12)
    half_turn = np.pi / .009
    flipped = start.rotate(0, half_turn)
    np.testing.assert_allclose(flipped.basis(), start.basis()*np.array([[1], [-1], [-1]]), atol=1e-12)
    np.testing.assert_allclose(flipped.rotate(0, half_turn).basis(), start.basis(), atol=1e-12)
    path = [(51, -27), (-4, 200), (83, 1), (0, -320)]
    camera = start
    for dx, dy in path:
        camera = camera.rotate(dx, dy)
    shift = np.subtract(camera.move(15, 20, 400, pan=True).target, start.target)
    np.testing.assert_allclose(camera.basis() @ shift, [-3, 4, 0], atol=1e-12)
    for dx, dy in reversed(path):
        camera = camera.rotate(-dx, -dy)
    np.testing.assert_allclose(camera.basis(), start.basis(), atol=1e-12)


def test_independent_build_items(tmp_path):
    from anchorscad_desktop.scene import split_build

    def edit(root):
        item = root.find(".//{*}item")
        duplicate = deepcopy(item)
        duplicate.set("transform", "1 0 0 0 1 0 0 0 1 8 0 0")
        item.getparent().append(duplicate)

    models = split_build(fixture(tmp_path, edit))
    assert len(models) == 2
    first, second = models.values()
    assert [p.printable for p in first.parts] == [True, True, False]
    assert sum(p.printable for p in second.parts) == 2
    assert first.parts[0].path != second.parts[1].path
    np.testing.assert_allclose(second.parts[1].mesh.vertices[0] - first.parts[0].mesh.vertices[0],
                               [8, 0, 0])


@pytest.fixture
def workspace(tmp_path):
    import pyrolyze  # Enable the plugin import hook.
    from anchorscad_desktop.workspace import ViewerDesk

    host = ViewerDesk(tmp_path / "store")
    host.load(SAMPLE)
    host.delivery.drain()  # Complete Gryth tab-title initialization before measuring batches.
    try:
        yield host
    finally:
        host.finish()
        asyncio.run(host.shutdown())


def test_global_grips_keep_desk_values_independent(workspace, tmp_path):
    from anchorscad_desktop.grips import CATALOG, PALETTE
    from anchorscad_desktop.workspace import ViewerDesk

    other = ViewerDesk(tmp_path / "another-store")
    try:
        assert workspace.grok is not other.grok
        assert workspace.keys.PALETTE is other.keys.PALETTE is PALETTE
        assert workspace.grok.query(CATALOG, workspace.main).get()
        assert other.grok.query(CATALOG, other.main).get() == ()
    finally:
        other.finish()
        asyncio.run(other.shutdown())
    assert workspace.grok.query(CATALOG, workspace.main).get()


def test_domain_edits_are_selective_and_queued(workspace, tmp_path):
    from contextlib import ExitStack
    from unittest.mock import patch
    from yidl_undoable import subscribe

    d = workspace
    t = d.timeline
    h = t.manager
    src = d.files[SAMPLE]
    a = src.loaded["main"][0]
    second = tmp_path / "second.3mf"
    second.write_bytes(SAMPLE.read_bytes())
    d.load(second)
    d.delivery.drain()
    b = d.files[second].loaded["main"][0]
    assert a.history is b.history is h
    assert len(t.root.documents) == 2
    assert not hasattr(t, "frames")
    initial = a.projection()
    changes = []
    with ExitStack() as stack:
        stack.callback(subscribe(a.camera, changes.append))
        untouched = [a.scene_tap, a.visibility_tap, a.selection_tap, *b.taps, d.catalog]
        spies = [stack.enter_context(patch.object(tap, "set", wraps=tap.set)) for tap in untouched]
        with h.begin():
            a.camera.span *= 2
        assert a.record.camera.span == initial.camera.span * 2
        assert len(d.delivery.pending) == 1 and a.projection() == initial
        d.delivery.drain()
        assert changes[0].node_id == a.camera.node_id
        assert changes[0].changed_fields == {"span"}
        assert a.projection().camera.span == initial.camera.span * 2
        assert h.undo() and a.camera.span == initial.camera.span
        d.delivery.drain()
        assert a.projection() == initial
        assert t.availability.get() == (True, True)
        assert h.redo()
        d.delivery.drain()
        assert all(spy.call_count == 0 for spy in spies)

    target = next(iter(b.paths))
    with h.begin():
        b.record.hidden = (target,)
        b.record.selected = (target,)
    d.delivery.drain()
    assert b.projection().visibility.hidden == b.projection().selected == {target}
    assert h.undo()
    d.delivery.drain()
    assert not b.projection().selected and not b.projection().visibility.hidden
    assert a.projection().camera.span == initial.camera.span * 2
    assert h.undo()
    d.delivery.drain()
    assert a.projection() == initial


def test_preview_rollback_and_detached_values(workspace):
    d = workspace
    t = d.timeline
    h = t.manager
    src = d.files[SAMPLE]
    view = src.loaded["main"][0]
    baseline = view.projection()
    view.command("begin-drag")
    view.command("move", (23, 45, 300, False))
    assert view.projection().camera != baseline.camera
    with pytest.raises(RuntimeError):
        with h.begin():
            view.camera.span *= 2
            raise RuntimeError("abandon")
    d.delivery.drain()
    assert view.projection() == baseline and t.gesture is None
    assert not h.can_undo()
    view.command("wheel", 1)
    view.command("wheel", 1)
    d.unload(SAMPLE, "main")
    assert view.closed and not view.record.present and h.cursor == 2
    d.delivery.drain()
    assert h.undo()
    d.delivery.drain()
    restored = src.loaded["main"][0]
    assert restored is not view and restored.record.node_id == view.record.node_id
    assert restored.projection().camera == baseline.camera.zoom(1).zoom(1)
    assert h.undo()
    d.delivery.drain()
    assert restored.projection() == baseline
    assert view.projection().camera != baseline.camera
    assert h.redo()
    restored.close()
    d.delivery.drain()
    assert restored.projection() == baseline


def test_navigation_before_delivery_and_disposal(workspace):
    d = workspace
    t = d.timeline
    view = d.files[SAMPLE].loaded["main"][0]
    before = view.projection()
    view.command("zoom", 2)
    assert t.manager.undo() and t.manager.redo()
    assert len(d.delivery.pending) == 3
    assert view.projection() == before
    d.delivery.drain()
    assert view.projection().camera == before.camera.zoom(2)
    assert not d.delivery.pending
    assert not t.manager.redo() and not d.delivery.pending
    assert t.manager.undo()
    d.finish()
    d.delivery.drain()
    assert view.projection().camera == before.camera.zoom(2)
    assert t.availability.get() == (True, False)
    assert not t.geometry and not t.sources and not t.documents


def test_rolling_history_delivers_new_frames_at_same_cursor(workspace):
    from unittest.mock import patch

    timeline = workspace.timeline
    manager = timeline.manager
    assert manager.max_undo_steps == 500
    manager.max_undo_steps = 2
    view = workspace.files[SAMPLE].loaded["main"][0]
    cameras = [view.projection().camera]
    with patch.object(view.visibility_tap, "set") as visibility, \
            patch.object(view.selection_tap, "set") as selection:
        for step in range(1, 5):
            previous_id = manager.frame_id
            view.command("zoom", 1)
            assert manager.frame_id > previous_id
            assert manager.cursor == manager.undo_count == min(step, 2)
            assert manager.redo_count == 0
            assert view.projection().camera == cameras[-1]
            workspace.delivery.drain()
            cameras.append(cameras[-1].zoom(1))
            assert view.projection().camera == cameras[-1]

        for direction, indices in (("undo", (3, 2)), ("redo", (3, 4))):
            for index in indices:
                view.command(direction)
                workspace.delivery.drain()
                assert view.projection().camera == cameras[index]
                assert (manager.undo_count, manager.redo_count) == (index - 2, 4 - index)
                assert timeline.availability.get() == (index > 2, index < 4)
            assert not getattr(manager, direction)()
            assert not workspace.delivery.pending
        visibility.assert_not_called()
        selection.assert_not_called()


def test_limit_preference_is_private_and_requires_idle_history(workspace, tmp_path):
    from anchorscad_desktop.workspace import ViewerDesk
    from yidl_undoable import UndoRedoManager

    t = workspace.timeline
    h = t.manager
    view = workspace.files[SAMPLE].loaded["main"][0]
    with pytest.raises(RuntimeError, match="Finish"):
        with h.begin():
            t.resize(0)
    workspace.delivery.drain()
    assert h.max_undo_steps == 500
    view.command("zoom", 1)
    view.command("zoom", 1)
    h.undo()
    workspace.delivery.drain()
    assert t.availability.get() == (True, True)
    t.resize(0)
    assert t.availability.get() == (False, False)
    assert not workspace.delivery.pending
    view.command("zoom", 1)
    workspace.delivery.drain()
    assert not h.can_undo()
    assert UndoRedoManager().max_undo_steps == 500
    for directory, expected in ((tmp_path / "other", 500), (workspace.directory, 0)):
        other = ViewerDesk(directory)
        try:
            assert other.timeline.manager.max_undo_steps == expected
        finally:
            other.finish()
            asyncio.run(other.shutdown())


def test_destination_parameter_routes_shared_grips(workspace, tmp_path):
    from time import monotonic, sleep
    from unittest.mock import patch
    from grip_core import create_atom_value_tap

    desk = workspace
    from anchorscad_desktop import grips as g
    assert desk.grok.get_registry().get("anchorscad", "Scene") is g.SCENE
    assert desk.view_tap.destination_param_grips == (g.VIEW,)
    from anchorscad_desktop.view_state import CameraState
    assert g.GROUP.data_type is int and g.CAMERA.data_type is CameraState
    other = tmp_path / "other.3mf"
    other.write_bytes(SAMPLE.read_bytes())
    desk.load(other)
    desk.delivery.drain()
    first, second = (desk.files[path].loaded["main"][0] for path in (SAMPLE, other))
    contexts = [desk.main.get_or_create_matching_context(f"probe-{i}") for i in range(3)]
    params = []
    for context, view in zip(contexts, (first, second, first)):
        param = create_atom_value_tap(g.VIEW, initial=view.channel)
        context.get_grip_home_context().register_tap(param)
        params.append(param)
    left, right, parts = [ctx.get_grip_consumer_context() for ctx in contexts]
    try:
        left_camera = desk.grok.query(g.CAMERA, left)
        right_camera = desk.grok.query(g.CAMERA, right)
        selected = desk.grok.query(g.SELECTION, parts)
        assert desk.grok.query(g.SCENE, left).get().file == SAMPLE
        assert desk.grok.query(g.SCENE, right).get().file == other
        with patch.object(desk.view_tap, "publish", wraps=desk.view_tap.publish) as published:
            first.command("zoom", 2)
            desk.delivery.drain()
            assert left_camera.get() != right_camera.get()
            assert published.call_count == 1
            assert published.call_args.kwargs["dest_context"] is left
        target = next(iter(second.paths))
        second.command("select", [target])
        desk.delivery.drain()
        assert not selected.get()
        params[2].set(second.channel)
        deadline = monotonic() + 2
        while not selected.get() and monotonic() < deadline:
            sleep(.01)
        assert selected.get() == {target}
    finally:
        for context, param in zip(contexts, params):
            context.get_grip_home_context().unregister_tap(param)

def test_pick_removes_only_the_clicked_part(tmp_path, desk):
    view = AssemblyView(load_scene(SAMPLE), desk, tmp_path)
    first, second = (p.path for p in view.scene.parts[:2])
    view.command("select", (first, second))
    view.command("pick", (second,))
    desk.delivery.drain()
    assert view.projection().selected == {first}
    view.command("select", (first,))
    desk.delivery.drain()
    assert view.projection().selected == {first}
    view.command("pick", ())
    desk.delivery.drain()
    assert not view.projection().selected
    view.close()


@pytest.mark.parametrize("size, vertical", (((900, 500), False), ((400, 700), True)))
def test_new_view_splits_its_viewer_and_not_the_active_panel(workspace, size, vertical):
    from types import SimpleNamespace
    from gryth_pyrolyze import ToolLink
    from pyrolyze.magic_tabs import PaneGroup

    d = workspace
    bench = d.workbench
    a = d.files[SAMPLE].loaded["main"][0]

    def region(tab):
        return next(r.id for r in bench.presentation.regions if any(t.id == tab for t in r.tabs))

    def group(layout, name):
        if isinstance(layout, PaneGroup):
            if name in layout.children:
                return layout
            return next(filter(None, (group(c, name) for c in layout.children)), None)

    def sized(view, width, height):
        view.surface.widget = SimpleNamespace(width=lambda: width, height=lambda: height)

    settings = d.open(ToolLink("anchorscad.explorer")).tab_id
    d.delivery.drain()
    assert bench.presentation.active == settings
    panel, viewer = region(settings), region(d.viewer_tab(a))
    assert panel != viewer
    sized(a, *size)
    a.new_view()
    d.delivery.drain()
    first = next(iter(a.children.values()))[0]
    pane = region(first.tab_id)
    split = group(bench.presentation.docking_layout, pane)
    assert region(settings) == panel and region(d.viewer_tab(a)) == viewer
    assert split is group(bench.presentation.docking_layout, viewer) and split.vertical == vertical

    # A view of a view splits the one it was opened from, in that viewer's own shape.
    sized(first, *size[::-1])
    bench.select(settings)
    first.new_view()
    d.delivery.drain()
    second = next(v for v, _ in a.children.values() if v is not first)
    split = group(bench.presentation.docking_layout, region(second.tab_id))
    assert split is group(bench.presentation.docking_layout, pane) and split.vertical != vertical
    for view in (a, first):
        view.surface.widget = None


def test_workspace_display_groups(workspace, tmp_path):
    d = workspace
    a = d.files[SAMPLE].loaded["main"][0]
    def load(name):
        path = tmp_path / name
        path.write_bytes(SAMPLE.read_bytes())
        d.load(path)
        d.delivery.drain()
        return d.files[path].loaded["main"][0]

    b = load("second.3mf")
    a.new_view()
    d.delivery.drain()
    child = next(iter(a.children.values()))[0]
    a.command("display", "wireframe")
    a.command("display", "normals")
    b.command("display", "axes")
    b.command("zoom", 1)
    a.command("share-display", "mesh")
    d.delivery.drain()
    assert all(v.projection().display.wireframe for v in (a, b, child))
    assert all(v.projection().display.normals == "computed" for v in (a, b, child))
    assert b.projection().display.axes and not a.projection().display.axes
    b.command("undo")
    d.delivery.drain()
    assert not d.timeline.display_sharing.get()
    assert not b.projection().display.wireframe and a.projection().display.wireframe
    assert b.projection().display.normals == "provided" and a.projection().display.normals == "computed"
    b.command("redo")
    child.command("display", "box")
    child.command("display", "perspective")
    d.delivery.drain()
    assert b.projection().display.box == 1 and not b.projection().display.perspective
    child.command("share-display", "projection")
    b.command("share-display", "axes")
    a.command("display", "larger")
    d.delivery.drain()
    assert b.projection().camera != a.projection().camera
    assert a.projection().display == b.projection().display == child.projection().display
    assert a.projection().display.perspective and b.projection().display.label_size == 10
    c = load("third.3mf")
    assert c.projection().display == a.projection().display
    c.command("share-display", "mesh")
    c.command("display", "cull")
    c.command("display", "ticks")
    d.delivery.drain()
    assert c.projection().display.cull and not a.projection().display.cull
    assert not a.projection().display.ticks


def test_shared_settings_restore_on_different_file(tmp_path):
    import pyrolyze
    from anchorscad_desktop.workspace import ViewerDesk
    other = tmp_path / "other.3mf"
    other.write_bytes(SAMPLE.read_bytes())
    for path in (SAMPLE, other):
        desk = ViewerDesk(tmp_path / "restore")
        try:
            desk.load(path)
            desk.delivery.drain()
            view = desk.files[path].loaded["main"][0]
            if path == SAMPLE:
                view.command("display", "wireframe")
                view.command("display", "axes")
                view.command("share-display", "axes")
                view.command("display", "larger")
                view.command("share-display", "projection")
                view.command("display", "perspective")
            else:
                display = view.projection().display
                assert display.axes and display.perspective and display.label_size == 10
                assert display.wireframe  # Inherited once, even with mesh sharing off.
                assert set(desk.timeline.display_sharing.get()) == {"axes", "projection"}
                assert not desk.timeline.manager.can_undo()
        finally:
            desk.finish()
            asyncio.run(desk.shutdown())


def test_window_reopens_where_it_was_closed(tmp_path):
    script = """
import sys
from pathlib import Path
from anchorscad_desktop.desktop import desktop
source, state, phase = sys.argv[1:]
with desktop(source, directory=Path(state)) as (desk, root):
    root.host.show()
    def settle():
        for _ in range(5):
            root.host.app.processEvents()
            desk.host.tick()
    settle()
    window = root.windows[0]
    if phase == "save":
        window.resize(690, 510)
        window.move(41, 57)
        settle()
    print([window.x(), window.y(), window.width(), window.height()])
"""
    (tmp_path / "models").mkdir()
    for name in ("one.stl", "two.stl"):
        (tmp_path / "models" / name).write_text(
            "solid a\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 9 0 0\nvertex 0 9 0\n"
            "endloop\nendfacet\nendsolid a\n")
    for name, phase in (("one.stl", "save"), ("two.stl", "restore")):
        result = subprocess.run(
            [sys.executable, "-c", script, str(tmp_path / "models" / name), str(tmp_path / "state"), phase],
            env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), capture_output=True, text=True, timeout=40)
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "[41, 57, 690, 510]"


def test_unlinked_display_defaults_and_model_override(tmp_path):
    import pyrolyze
    from anchorscad_desktop.workspace import ViewerDesk
    from anchorscad_desktop.view_state import fit

    second, third = (tmp_path / name for name in ("second.3mf", "third.3mf"))
    for path in (second, third):
        path.write_bytes(SAMPLE.read_bytes())
    for restart in (False, True):
        desk = ViewerDesk(tmp_path / "defaults")

        def load(path):
            desk.load(path)
            desk.delivery.drain()
            return desk.files[path].loaded["main"][0]

        try:
            if not restart:
                a = load(SAMPLE)
                a.command("display", "axes")
                a.command("display", "larger")
                a.command("zoom", 2)
                b = load(second)
                assert b.projection().display == a.projection().display
                assert b.projection().camera == fit(b.scene, set())
                b.command("display", "axes")
                b.command("display", "box")
                b.command("undo")
                desk.delivery.drain()
                assert a.projection().display.axes and not b.projection().display.axes
            else:
                a = load(SAMPLE)
                assert a.projection().display.axes
                c = load(third)
                assert not c.projection().display.axes
                assert c.projection().display.label_size == 10 and c.projection().display.box == 0
                assert desk.timeline.display_sharing.get() == ()
        finally:
            desk.finish()
            asyncio.run(desk.shutdown())


@pytest.mark.parametrize("perspective", [False, True])
def test_cursor_zoom_and_orbit_after_pan(workspace, perspective):
    view = workspace.files[SAMPLE].loaded["main"][0]
    if view.projection().display.perspective != perspective:
        view.command("display", "perspective")
    view.command("move", (85, -31, 430, True))
    workspace.delivery.drain()
    state = view.projection()
    pivot = fit(state.scene, state.visibility.hidden).target
    before = state.camera
    assert before.target != pivot
    u, v = .33, -.19

    def project(camera, point):
        x, y, z = camera.basis() @ np.subtract(point, camera.target)
        return np.array([x, y]) / (camera.span - (.8*z if perspective else 0))

    view.command("wheel", (2, u, v))
    workspace.timeline.flush()
    workspace.delivery.drain()
    zoomed = view.projection().camera
    assert zoomed.span == before.span * .82**2
    for z in (-.2*before.span, .25*before.span):
        depth = before.span - (.8*z if perspective else 0)
        point = before.target + np.array([u*depth, v*depth, z]) @ before.basis()
        np.testing.assert_allclose(project(zoomed, point), (u, v), atol=1e-12)
    view.command("begin-drag")
    for delta in [(30, 21), (-75, 50), (8, -12)]:
        view.command("move", (*delta, 430, False))
        np.testing.assert_allclose(project(view.projection().camera, pivot),
                                   project(zoomed, pivot), atol=1e-12)
    view.command("end-drag")
    workspace.delivery.drain()
    rotated = view.projection().camera
    assert rotated.orientation != zoomed.orientation
    for command, expected in (("undo", zoomed), ("undo", before), ("redo", zoomed), ("redo", rotated)):
        view.command(command)
        workspace.delivery.drain()
        assert view.projection().camera == expected
