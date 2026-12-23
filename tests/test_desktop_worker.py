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
