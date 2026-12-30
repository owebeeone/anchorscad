"""Labelled components seen through different desktop input routes."""
import json
from dataclasses import replace

import pytest

from anchorscad_desktop.glb import load_glb
from anchorscad_desktop.ontology import component_details, groups
from anchorscad_desktop.scene import load_scene
from anchorscad_desktop.worker import decode, encode


@pytest.fixture
def board(tmp_path):
    p = pytest.importorskip("pythonopenscad")
    if not hasattr(p, "Ontology"):
        pytest.skip("needs a component-aware exporter")
    from pythonopenscad.materials import Material
    refs = ('J10', 'J2', 'SW1')
    shapes = []
    for i, ref in enumerate(refs):
        component = p.Component(ref, ref + ' label', {'pins': [{'pin': 1, 'net': 'GND'}]})
        shapes.append(p.Cube(1).translate([2*i, 0, 0]).setDescriptor(Material('default', component=component)))
    model = p.LazyUnion()(*shapes)
    model.setDescriptor(p.Ontology((('J10', 'headers'), ('J2', 'headers'), ('headers', 'connectors'),
                                    ('J2', 'net/GND'), ('SW1', 'net/GND'))))
    p.generate_resources(model, glb=tmp_path/'test.glb', three_mf=tmp_path/'test.3mf')
    return tmp_path


@pytest.mark.parametrize('suffix,read', [('glb', load_glb), ('3mf', load_scene)])
def test_membership_and_worker(board, suffix, read):
    scene = read(board / ('test.' + suffix))
    scene = decode(scene.file, json.loads(json.dumps(encode(scene))))
    paths = {p.component: p.path for p in scene.parts}
    rows = list(groups(scene))
    lookup = {label: members for _, _, label, members, _ in rows}
    assert lookup['headers'] == lookup['connectors'] == {paths['J2'], paths['J10']}
    assert lookup['GND'] == {paths['SW1'], paths['J2']}
    assert 'Pin 1   GND' in component_details(scene, {paths['J2']})
    assert [r[2] for r in rows][:4] == ['connectors', 'headers', 'J2 label', 'J10 label']
    cyclic = replace(scene, annotations={'ontology': {'edges': [['J2', 'a'], ['a', 'b'], ['b', 'a']]}})
    assert set().union(*(r[3] for r in groups(cyclic))) == set(paths.values())


def test_outline(board):
    pytest.importorskip('pyrolyze_qt6')
    from anchorscad_desktop.widgets import parts
    from anchorscad_desktop.view_state import PartsState, VisibilityState
    scene = load_glb(board/'test.glb')
    state = PartsState(scene, VisibilityState(frozenset()), frozenset())
    commands = []
    def panel(grouping):
        return parts(state, grouping, lambda *args: commands.append(args), commands.append, commands.append)
    spec = panel(None)
    assert spec.modes[spec.mode] == 'Ontology'
    header = next(row for row in spec.rows if row.label == 'headers')
    spec.on_check(header.value, False)
    assert commands == [('hide', header.value)]
    state = replace(state, visibility=VisibilityState(header.value))
    assert next(row for row in panel(None).rows if row.label == 'GND').checked is None
    assert not any(row.label.startswith('default') for row in panel(0).rows)
    state = replace(state, scene=replace(scene, annotations=None))
    assert panel(None).mode == 0


def test_python_example_ontology(tmp_path):
    ad = pytest.importorskip("anchorscad")
    if not hasattr(ad, "Ontology"):
        pytest.skip("needs component-aware AnchorSCAD")
    from pythonopenscad.session import RenderSession
    from anchorscad_desktop.discovery import discover
    from anchorscad_desktop.scene import python_scene

    source = tmp_path / 'board.py'
    source.write_text("""import anchorscad as ad

@ad.shape
@ad.datatree
class Switch(ad.CompositeShape):
    EXAMPLE_ONTOLOGY = ad.Ontology((('SW1', 'switch'),))

    def build(self):
        return ad.Box([1, 1, 1]).solid('button').component('SW1').at()
""")
    doc = discover(source, trust_python=True)
    scene = python_scene(doc, 0, 'default', RenderSession())
    assert [row[2] for row in groups(scene)] == ['switch', 'SW1']


def test_visible_ontology_alias_keeps_scroll_position(board, monkeypatch):
    pytest.importorskip('pyrolyze_qt6')
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication, QWidget
    from anchorscad_desktop._assembly import PartsBinding
    from anchorscad_desktop.widgets import parts
    from anchorscad_desktop.view_state import PartsState, VisibilityState

    app = QApplication.instance() or QApplication([])
    state = PartsState(load_glb(board/'test.glb'), VisibilityState(frozenset()), frozenset())
    spec = parts(state, 2, print, print, print)
    template = next(row for row in spec.rows if row.label == 'J2 label')
    rows = tuple(replace(template, key=i, parent=None, label=str(i), value=frozenset([i]))
                 for i in range(60))
    spec = replace(spec, rows=rows)
    binding = PartsBinding()
    binding.update(spec)
    host = QWidget()
    host.resize(360, 240)
    binding.attach(host)
    try:
        host.show()
        app.processEvents()
        widget = binding.widget
        tree = widget.tree
        bar = tree.verticalScrollBar()
        bar.setValue(29)
        app.processEvents()
        before = bar.value()
        assert before > 0 and tree.visualItemRect(widget.rows[31]).intersects(tree.viewport().rect())
        selected = replace(spec, rows=tuple(
            replace(row, selected=row.key in (1, 31, 59)) for row in rows))
        binding.update(selected)
        app.processEvents()
        assert bar.value() == before
        assert all(widget.rows[k].isSelected() for k in (1, 31, 59))
        binding.update(replace(spec, rows=tuple(replace(r, selected=r.key == 1) for r in rows)))
        app.processEvents()
        assert tree.visualItemRect(widget.rows[1]).intersects(tree.viewport().rect())
    finally:
        host.close()
