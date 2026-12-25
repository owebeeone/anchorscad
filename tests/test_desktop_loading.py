"""The desktop opens while a Python model is still building."""
import os
import subprocess
import sys

import pytest

pytest.importorskip("glial")
pytest.importorskip("pythonopenscad")
pytest.importorskip("gryth_pyrolyze")

SETUP = """
import sys, time
from pathlib import Path
from anchorscad_desktop.desktop import desktop
from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit, QPushButton
base = Path(sys.argv[1])
path = base / "demo.py"
gate = base / "go"
SLOW = f'''from pathlib import Path
import time
from pythonopenscad import Cube
def slow():
    while not Path({str(gate)!r}).exists():
        time.sleep(.02)
    return Cube(12)
def other():
    return Cube(5)
PYTHONOPENSCAD_MODELS = [other, slow]
'''
def spin(root, desk, until, seconds=25):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "timed out"
        root.host.app.processEvents()
        desk.host.tick()
        time.sleep(.01)
def shown(kind, name):
    return [w for w in QApplication.allWidgets()
            if isinstance(w, kind) and w.objectName() == name and w.isVisible()]
def titles(desk):
    return [s.title for s in desk.sessions.values() if desk.live(s.id)]
"""


def run(tmp_path, body):
    result = subprocess.run([sys.executable, "-c", SETUP + body, str(tmp_path)], timeout=60,
                            capture_output=True, text=True,
                            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.returncode == 0, result.stderr
    return result


def test_window_opens_before_the_model_is_built(tmp_path):
    run(tmp_path, """
path.write_text(SLOW)
with desktop(path, directory=base / "state", trust_python=True) as (desk, root):
    root.host.show()
    spin(root, desk, lambda: shown(QLabel, "anchorscad.loading"))
    assert "demo.py" in shown(QLabel, "anchorscad.loading")[0].text()
    assert not desk.files and desk.loading and not titles(desk)
    assert not any("loading" in name for name in desk.tools)
    gate.touch()
    spin(root, desk, lambda: path in desk.files)
    source = desk.files[path]
    assert source.choices[source.selected].label == "slow"
    assert source.loaded[source.selected][0].scene.parts[0].mesh.vertices.max() == 12
    spin(root, desk, lambda: not shown(QLabel, "anchorscad.loading"))
    assert len(titles(desk)) == 1 and not desk.loading and not desk.errors
# The next start builds the remembered model, which needs no gate.
gate.unlink()
with desktop(path, 0, base / "state", trust_python=True) as (desk, root):
    root.host.show()
    spin(root, desk, lambda: path in desk.files)
with desktop(path, directory=base / "state", trust_python=True) as (desk, root):
    root.host.show()
    spin(root, desk, lambda: path in desk.files)
    assert desk.files[path].choices[desk.files[path].selected].label == "other"
""")


def test_a_broken_model_reports_its_error_and_can_be_retried(tmp_path):
    result = run(tmp_path, """
path.write_text("x = 1\\nMODEL = (")
with desktop(path, directory=base / "state", trust_python=True) as (desk, root):
    root.host.show()
    spin(root, desk, lambda: shown(QPlainTextEdit, "anchorscad.loading-error"))
    text = shown(QPlainTextEdit, "anchorscad.loading-error")[0].toPlainText()
    assert "SyntaxError" in text and "line 2" in text, text
    assert not desk.files and not desk.loading
    path.write_text("from pythonopenscad import Cube; MODEL = Cube(7)")
    shown(QPushButton, "anchorscad.loading-retry")[0].click()
    spin(root, desk, lambda: path in desk.files)
    spin(root, desk, lambda: not shown(QLabel, "anchorscad.loading"))
    assert not desk.errors
""")
    assert "SyntaxError" in result.stderr


def test_removing_loading_plugin_clears_its_status_without_a_tab(tmp_path):
    run(tmp_path, """
import asyncio
path.write_text("MODEL = (")
with desktop(path, directory=base / "state", trust_python=True) as (desk, root):
    root.host.show()
    spin(root, desk, lambda: shown(QPushButton, "anchorscad.loading-retry"))
    registration = desk.plugins[desk.keys.plugin("anchorscad.loading")]
    assert asyncio.run(desk.remove(registration))
    spin(root, desk, lambda: not shown(QLabel, "anchorscad.loading"))
    assert not shown(QPushButton, "anchorscad.loading-retry")
    assert not desk.errors
""")


def test_opening_another_file_clears_a_failed_start(tmp_path):
    run(tmp_path, """
path.write_text("MODEL = (")
with desktop(path, directory=base / "state", trust_python=True) as (desk, root):
    root.host.show()
    spin(root, desk, lambda: shown(QPlainTextEdit, "anchorscad.loading-error"))
    other = base / "other.py"
    other.write_text("from pythonopenscad import Cube; MODEL = Cube(7)")
    desk.load(other, trusted=True)
    spin(root, desk, lambda: not shown(QLabel, "anchorscad.loading"), 5)
""")


def test_closing_stops_an_unfinished_build(tmp_path):
    run(tmp_path, """
path.write_text(SLOW)
with desktop(path, directory=base / "state", trust_python=True) as (desk, root):
    root.host.show()
    spin(root, desk, lambda: shown(QLabel, "anchorscad.loading"))
    process = desk.loading.worker.process
    assert process.poll() is None
    started = time.monotonic()
assert process.poll() is not None
assert time.monotonic() - started < 1.5
""")


def test_an_untrusted_file_still_fails_before_the_window(tmp_path):
    from anchorscad_desktop.desktop import desktop

    path = tmp_path / "demo.py"
    path.write_text("raise SystemExit('ran')")
    with pytest.raises(PermissionError):
        with desktop(path, directory=tmp_path / "state"):
            pytest.fail("Opened an untrusted file")


RELOAD = """
def open_model(root, desk):
    root.host.show()
    spin(root, desk, lambda: path in desk.files)
    path.write_text(SLOW.replace("Cube(12)", "Cube(9)").replace("other, slow", "slow"))
def busy(desk):
    return desk.reload_status.get().get(path, (False, ""))[0]
"""


def test_window_stays_usable_during_a_reload(tmp_path):
    run(tmp_path, RELOAD + """
path.write_text("from pythonopenscad import Cube\\ndef slow():\\n    return Cube(12)\\nPYTHONOPENSCAD_MODELS = [slow]")
with desktop(path, directory=base / "state", trust_python=True) as (desk, root):
    open_model(root, desk)
    view = desk.files[path].loaded[desk.files[path].selected][0]
    before = view.scene
    started = time.monotonic()
    desk.manage("request-reload", path)
    assert time.monotonic() - started < 1 and busy(desk)
    assert desk.reload_status.get()[path][1] == "Reloading demo.py..."
    end = time.monotonic() + 1.5
    spin(root, desk, lambda: time.monotonic() > end)
    assert busy(desk) and view.scene is before
    gate.touch()
    spin(root, desk, lambda: not busy(desk))
    assert "geometry updated" in desk.reload_status.get()[path][1]
    assert view.scene is not before and not desk.reloads
    path.write_text("MODEL = (")
    desk.manage("request-reload", path)
    spin(root, desk, lambda: not busy(desk))
    assert "Reload failed" in desk.reload_status.get()[path][1]
    assert "SyntaxError" in desk.reload_report.get() and path in desk.files
""")


def test_closing_a_file_stops_its_reload(tmp_path):
    run(tmp_path, RELOAD + """
path.write_text("from pythonopenscad import Cube\\nMODEL = Cube(12)")
with desktop(path, directory=base / "state", trust_python=True) as (desk, root):
    open_model(root, desk)
    desk.manage("request-reload", path)
    worker = desk.reloads[path].worker
    started = time.monotonic()
    desk.manage("close", path)
    assert time.monotonic() - started < 1.5
    assert worker.process.poll() is not None
    assert not desk.reloads and path not in desk.files and path not in desk.reload_status.get()
""")


def test_reload_recovers_from_missing_file_and_rebuilds_renamed_model_off_thread(tmp_path):
    run(tmp_path, RELOAD + """
from threading import current_thread, main_thread
from anchorscad_desktop.worker import PythonWorker

path.write_text("from pythonopenscad import Cube\\ndef old(): return Cube(12)\\nPYTHONOPENSCAD_MODELS = [old]")
with desktop(path, directory=base / "state", trust_python=True) as (desk, root):
    open_model(root, desk)
    original = desk.files[path]
    path.unlink()
    desk.manage("request-reload", path)
    assert not busy(desk) and not desk.reloads
    assert "Reload failed" in desk.reload_status.get()[path][1]
    assert desk.files[path] is original

    scene = PythonWorker.scene
    def checked_scene(*args):
        assert current_thread() is not main_thread()
        return scene(*args)
    PythonWorker.scene = checked_scene
    path.write_text("from pythonopenscad import Cube\\ndef renamed(): return Cube(8)\\nPYTHONOPENSCAD_MODELS = [renamed]")
    desk.manage("request-reload", path)
    spin(root, desk, lambda: not busy(desk))
    assert "Reloaded in" in desk.reload_status.get()[path][1], desk.reload_report.get()
    source = desk.files[path]
    assert source.choices[source.selected].label == "renamed"
""")
