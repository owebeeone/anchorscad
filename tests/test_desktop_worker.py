"""Use fresh venv launchers and a fixture-only dependency path. No package installs."""
import importlib.util
import os
from pathlib import Path
import sys
import sysconfig
import venv

import pytest

from anchorscad_desktop.worker import PythonWorker, interpreter


def test_interpreter_isolation(tmp_path):
    pytest.importorskip("pythonopenscad")
    env = tmp_path / "model env"
    venv.EnvBuilder(with_pip=False).create(env)
    python = interpreter(env)
    assert python == interpreter(python)
    root = (env / "Lib" if os.name == "nt" else env / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}")
    site = root / "site-packages"
    path = tmp_path / "model.py"
    path.write_text("""from pythonopenscad import Cube
import only_in_model_venv as local
import sys
print("This is ordinary model output.")
assert sys.prefix == local.ENV
MODEL = Cube(local.LENGTH)
""")
    with pytest.raises(PermissionError):
        PythonWorker(path, env)
    with pytest.raises(ValueError, match="not found"):
        PythonWorker(path, tmp_path / "gone", trust_python=True)
    with pytest.raises(ValueError, match="pythonopenscad"):
        PythonWorker(path, env, trust_python=True)

    # Expose the development stack only in this disposable test environment.
    (site / "fixture.pth").write_text(
        f"import site; site.addsitedir({sysconfig.get_path('purelib')!r})\n")
    (site / "only_in_model_venv.py").write_text(f"ENV = {str(env)!r}\nLENGTH = 14\n")
    assert importlib.util.find_spec("only_in_model_venv") is None
    with pytest.raises(ValueError, match="only_in_model_venv"):
        PythonWorker(path, trust_python=True)
    worker = PythonWorker(path, env, trust_python=True)
    try:
        assert worker.process.pid != os.getpid()
        scene = worker.scene(0, None)
        assert scene.name == "MODEL"
        assert scene.parts[0].mesh.vertices.max() == 14
        assert "only_in_model_venv" not in sys.modules
    finally:
        worker.close()
    assert worker.process.poll() is not None

    # Swap interpreters on one live desk. A failed switch must leave the old
    # geometry and interpreter available. A good switch creates a fresh view.
    import asyncio
    import pyrolyze
    from anchorscad_desktop.workspace import ViewerDesk

    desk = ViewerDesk(tmp_path / "state")
    try:
        desk.load(path, trusted=True, python=env)
        first = desk.files[path]
        old_view, _ = first.loaded[first.selected]
        previous = first.worker
        original = path.read_text()
        path.write_text("bad python!")
        with pytest.raises(ValueError, match="SyntaxError"):
            desk.reload_python(path)
        assert first.worker is previous and previous.process.poll() is None
        path.write_text(original.replace("local.LENGTH", "local.LENGTH + 5"))
        desk.choose_python = lambda *_: pytest.fail("Reload prompted for Python")
        desk.manage("reload", path)
        assert first.worker.python == python and previous.process.poll() is not None
        assert first.loaded[first.selected][0] is old_view
        desk.delivery.drain()
        assert old_view.scene.parts[0].mesh.vertices.max() == 19
        assert desk.timeline.manager.undo()
        desk.delivery.drain()
        assert old_view.scene.parts[0].mesh.vertices.max() == 14
        assert desk.timeline.manager.redo()
        desk.delivery.drain()
        assert old_view.scene.parts[0].mesh.vertices.max() == 19
        with pytest.raises(ValueError, match="only_in_model_venv"):
            desk.load(path, trusted=True, python=sys.executable)
        assert desk.files[path] is first and not old_view.closed
        path.write_text("from pythonopenscad import Cube\nMODEL = Cube(3)")
        desk.load(path, trusted=True, python=sys.executable)
        current = desk.files[path]
        new_view, _ = current.loaded[current.selected]
        assert old_view.closed and first.worker.process.poll() is not None
        assert new_view.projection().scene.parts[0].mesh.vertices.max() == 3
        assert new_view.address != old_view.address
        assert desk.remembered(path)["python"] == sys.executable
    finally:
        desk.finish()
        asyncio.run(desk.shutdown())


def test_recover_from_failed_builder(tmp_path):
    path = tmp_path / "models.py"
    path.write_text("""from pythonopenscad import Cube
calls = 0
def flaky():
    global calls
    calls += 1
    if calls == 1:
        raise ValueError("bad dimensions")
    return Cube(8)
PYTHONOPENSCAD_MODELS = [flaky]
""")
    worker = PythonWorker(path, trust_python=True)
    try:
        with pytest.raises(ValueError, match="bad dimensions"):
            worker.scene(0, None)
        assert worker.scene(0, None).parts[0].mesh.vertices.max() == 8
    finally:
        worker.close()
    path.write_text("answer = 42")
    with pytest.raises(ValueError, match="No AnchorSCAD shapes"):
        PythonWorker(path, trust_python=True)


def test_reload_error_tab(tmp_path):
    import subprocess
    script = """
import sys
from pathlib import Path
from anchorscad_desktop.desktop import desktop
from PySide6.QtWidgets import QApplication, QPushButton
from PySide6.QtCore import QTimer
base = Path(sys.argv[1])
path = base / 'demo.py'
path.write_text('from pythonopenscad import Cube; MODEL = Cube(12)')
with desktop(path, directory=base/'state', trust_python=True) as (desk, root):
    def steps():
        while path not in desk.files:
            yield
        yield
        yield
        source = desk.files[path]
        view = source.loaded[source.selected][0]
        scene = view.scene
        def canvas_toast():
            return next(w.spec.toast for w in QApplication.allWidgets()
                        if w.isVisible() and hasattr(w, 'renderer') and hasattr(w, 'spec'))
        for size, expected in [(12, 'geometry unchanged'), (8, 'geometry updated')]:
            path.write_text(f'from pythonopenscad import Cube; MODEL = Cube({size})')
            next(w for w in QApplication.allWidgets()
                 if isinstance(w, QPushButton) and w.text() == 'Reload').click()
            assert desk.reload_status.get()[path][0]
            yield
            while desk.reload_status.get()[path][0]:
                yield
            yield
            assert expected in canvas_toast(), canvas_toast()
            assert canvas_toast().startswith("Reloaded in ") and " seconds" in canvas_toast()
        for _ in range(19):
            yield
        assert not canvas_toast()
        scene = view.scene
        path.write_text('x = 1\\nMODEL = (')
        next(w for w in QApplication.allWidgets()
             if isinstance(w, QPushButton) and w.text() == 'Reload').click()
        yield
        yield
        def report():
            box, = [w for w in QApplication.allWidgets()
                    if w.objectName() == 'anchorscad.reload-report' and w.isVisible()]
            assert box.isReadOnly()
            return box
        text = report().toPlainText()
        assert 'demo.py' in text and 'line 2' in text and 'MODEL = (' in text and 'SyntaxError' in text, text
        path.write_text("print('diagnostic'*2000)\\nraise RuntimeError('builder failed')")
        desk.manage('reload', path)
        yield
        yield
        text = report().toPlainText()
        assert 'RuntimeError: builder failed' in text and 'diagnostic'*2000 in text
        assert 'SyntaxError' not in text and report().verticalScrollBar().maximum() > 0
        assert view.scene is scene and not view.closed and not desk.errors
    sequence = steps()
    results = []
    def tick():
        try:
            next(sequence)
        except BaseException as exc:
            results.append(exc)
            root.host.app.quit()
    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(300)
    desk.host.module.run(root, desk.host, 20)
    timer.stop()
    if not isinstance(results[0], StopIteration):
        raise results[0]
"""
    subprocess.run([sys.executable, "-c", script, str(tmp_path)], timeout=45, check=True,
                   env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})


def test_scenes_of_one_file_share_shapes(tmp_path):
    pytest.importorskip("pythonopenscad")
    path = tmp_path / "model.py"
    path.write_text("""import sys
from pythonopenscad import Cube, M3dRenderer, Union
original = M3dRenderer._cube
def cube(*args):
    print("BUILT", file=sys.stderr)
    return original(*args)
M3dRenderer._cube = cube
PYTHONOPENSCAD_MODELS = [Union()(Cube(3)),
    Union()(Cube(3).translate([5, 0, 0]))]
""")
    worker = PythonWorker(path, trust_python=True)
    try:
        first, second = (worker.scene(i, None) for i in range(2))
        assert first.parts[0].mesh.vertices[:, 0].max() == 3
        assert second.parts[0].mesh.vertices[:, 0].min() == 5
        assert worker.output().count("BUILT") == 1
    finally:
        worker.close()


def test_components_group_their_materials(tmp_path):
    p = pytest.importorskip("pythonopenscad")
    from anchorscad_desktop.scene import load_scene

    path = tmp_path / "model.py"
    path.write_text("""from pythonopenscad import Component, Cube, LazyUnion
from pythonopenscad.materials import Material
r1 = Component("power/R1", "R1")
MODEL = LazyUnion()(
    Cube(1).setDescriptor(Material("body", component=r1)),
    Cube(1).translate([2, 0, 0]).setDescriptor(Material("lead", component=r1)),
    Cube(1).translate([4, 0, 0]).setDescriptor(Material("board")))
""")
    worker = PythonWorker(path, trust_python=True)
    try:
        scene = worker.scene(0, None)
    finally:
        worker.close()
    assert [part.labels for part in scene.parts] == [("R1", "body"), ("R1", "lead"), ("board",)]
    assert {len(paths) for paths in scene.groups().values()} == {1, 2}

    # Hidden parts are remembered by path, so another id must count as a change.
    path.write_text(path.read_text().replace("power/R1", "input/R1"))
    worker = PythonWorker(path, trust_python=True)
    try:
        changed = worker.scene(0, None)
    finally:
        worker.close()
    assert changed.parts[0].labels == scene.parts[0].labels
    assert changed.parts[0].path != scene.parts[0].path and changed.revision != scene.revision

    from pythonopenscad.materials import Material
    r1 = p.Component("power/R1", "R1")
    model = p.LazyUnion()(*[p.Cube(1).translate([2 * i, 0, 0]).setDescriptor(Material(name, component=r1))
                            for i, name in enumerate(("body", "lead"))])
    p.generate_resources(model, three_mf=tmp_path / "model.3mf")
    saved = load_scene(tmp_path / "model.3mf")
    assert [part.labels[-2:] for part in saved.parts] == [("R1", "body"), ("R1", "lead")]


def test_worker_preserves_flagged_world_normals_and_split_vertices(tmp_path):
    import numpy as np

    pytest.importorskip("pythonopenscad")
    path = tmp_path / "mixed_normals.py"
    path.write_text("""from manifold3d import Manifold
from pythonopenscad import Cube, RenderSession

supplied = Manifold.cube().calculate_normals().rotate((12, 24, 36)).scale((-2, 1, 3))
missing = Manifold.cube().translate((7, 0, 0))
RenderSession.export_regions = lambda self, model: [(None, True, supplied + missing)]
MODEL = Cube(1)
""")
    worker = PythonWorker(path, trust_python=True)
    try:
        (part,) = worker.scene(0, None).parts
    finally:
        worker.close()
    mesh = part.mesh
    assert not mesh.normals.flags.writeable
    supplied = mesh.vertices[:, 0] < 6
    assert supplied.any() and not supplied.all()
    assert not mesh.normals[~supplied].any()
    assert len(np.unique(mesh.vertices[supplied], axis=0)) == 8
    assert supplied.sum() == 24  # Split property vertices at the hard cube edges.
    faces = mesh.faces[np.all(supplied[mesh.faces], axis=1)]
    assert len(faces) == 12
    a, b, c = (mesh.vertices[faces[:, corner]] for corner in range(3))
    geometric = np.cross(b - a, c - a)
    geometric /= np.linalg.norm(geometric, axis=1, keepdims=True)
    np.testing.assert_allclose(mesh.normals[faces], np.repeat(geometric[:, None], 3, axis=1),
                               atol=1e-6)
