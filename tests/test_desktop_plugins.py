"""Exercise the running Gryth desk in separate, isolated Qt processes."""
import os
from pathlib import Path
import subprocess
import sys


def test_explorer_and_settings(tmp_path):
    import pytest

    for module in ("gryth_pyrolyze", "pyrolyze_qt6", "glial", "moderngl", "yidl_undoable"):
        pytest.importorskip(module)
    for mode in ("exercise", "restart"):
        subprocess.run([sys.executable, __file__, str(tmp_path), mode],
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
                       check=True, timeout=110)


def smoke(directory, mode):
    from unittest.mock import patch
    import numpy as np
    from stl import Mode, mesh
    from PySide6.QtCore import Qt, QTimer, QMimeData, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QFileDialog, QInputDialog, QMessageBox,
                                   QPushButton, QMenu, QScrollArea)
    from anchorscad_desktop.desktop import desktop
    from gryth_pyrolyze.appearance import THEMES
    from pyrolyze_qt6.extensions.controls import panel_colors
    from pyrolyze_qt6.extensions.inspection import Canvas, CheckTree as Parts

    samples = Path(__file__).resolve().parents[1] / "dev-docs/viewer-samples"
    spindle = samples / "Spindle.3mf"
    shapes = samples / "Shapes.py"
    models = directory / "models.py"
    marker = directory / "calls"
    models.write_text("""from pathlib import Path
from pythonopenscad import Cube, Sphere
def log(msg):
    with Path(__file__).with_name("calls").open("a") as f:
        f.write(msg)
log("M")
def box():
    log("A")
    return Cube(4)
def ball():
    log("B")
    return Sphere(3)
PYTHONOPENSCAD_MODELS = [box, ball]
""")
    stls = []
    for fmt in (Mode.ASCII, Mode.BINARY):
        tetra = mesh.Mesh(np.zeros(4, dtype=mesh.Mesh.dtype))
        tetra.vectors[:] = np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1]])[
            [[0,2,1],[0,1,3],[1,2,3],[2,0,3]]]
        file = directory / f"{fmt.name}.stl"
        tetra.save(str(file), mode=fmt)
        stls.append(file)

    with desktop(spindle, directory=directory) as (desk, root):
        def widgets(cls):
            return [w for w in QApplication.allWidgets() if w.isVisible() and isinstance(w, cls)]

        def canvas(path):
            matches = [c for c in widgets(Canvas) if c.state.scene.file == path]
            assert matches, (path, desk.errors, list(desk.files), [w.state.scene.file for w in widgets(Canvas)])
            c = matches[0]
            c.grab()  # Force a pending paint after a tab switch.
            assert c.image and c.renderer and not c.image.isNull()
            assert any(c.image.pixelColor(x, y).alpha() for x in range(0, c.width(), 8)
                       for y in range(0, c.height(), 8))
            return c

        def compare(first_id):
            desk.compare(desk.sessions[first_id].tool_id)
            # A split can take several event turns to mount and paint both views.
            for _ in range(10):
                yield
                if {spindle, models} <= {c.state.scene.file for c in widgets(Canvas)}:
                    return
            raise AssertionError((desk.workbench.presentation, desk.errors))

        def click(c, key):
            c.parentWidget().findChild(QPushButton, "assembly." + key).click()

        def panel(key):
            buttons = {w.objectName(): w for w in widgets(QAbstractButton)}
            assert "desktop." + key in buttons, (list(buttons), desk.errors, desk.catalog.get())
            buttons["desktop." + key].click()

        def open_file(c, path, answer=QMessageBox.Yes):
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")), \
                 patch.object(QInputDialog, "getText", return_value=(sys.prefix, True)), \
                 patch.object(QMessageBox, "exec", return_value=QMessageBox.Open if answer == QMessageBox.Yes else QMessageBox.Cancel), \
                 patch.object(QMessageBox, "warning") as warning:
                click(c, "open")
                assert not warning.called, warning.call_args

        def drop(target, *paths):
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
            assert target.window().acceptDrops()
            for cls in (QDragEnterEvent, QDropEvent):
                event = cls(target.rect().center(), Qt.CopyAction | Qt.MoveAction,
                            mime, Qt.LeftButton, Qt.NoModifier)
                QApplication.sendEvent(target, event)
                assert event.isAccepted() and event.dropAction() == Qt.CopyAction

        def steps():
            a = canvas(spindle)
            a.window().resize(1650, 850)
            yield
            small = a.window().windowIcon().pixmap(16, 16).toImage()
            hues = {small.pixelColor(x, y).hue() // 60 for x in range(16) for y in range(16)
                    if small.pixelColor(x, y).alpha() > 200 and small.pixelColor(x, y).saturation() > 100}
            assert len(hues) >= 3, hues  # The red, green and blue anchor.
            initial = a.state
            first_id = desk.workbench.presentation.active
            if mode == "restart":
                try:
                    desk.load(models)
                except PermissionError:
                    pass
                else:
                    raise AssertionError("Saved path must not imply trust")
                assert marker.read_text() == "MBA"
                desk.load(models, trusted=True)
                yield
                b = canvas(models)
                assert b.state.scene.name == "box"
                assert b.state.camera.span < 7 and marker.read_text() == "MBAMA"
                assert not any(c.state.scene.file == spindle for c in widgets(Canvas))
                return
            click(a, "viewer-settings")
            yield
            settings = desk.workbench.presentation.active
            before = a.size()
            click(a, "new-view")
            yield
            assert len(widgets(Canvas)) == 2, (desk.errors, list(desk.sessions))
            second = next(c for c in widgets(Canvas) if c is not a)
            regions = {t.id: r.id for r in desk.workbench.presentation.regions for t in r.tabs}
            assert regions[settings] != regions[desk.workbench.presentation.active]
            halves = (a.width() < before.width(), a.height() < before.height())
            assert halves == (before.width() >= before.height(), before.width() < before.height()), (before, a.size())
            active = desk.workbench.presentation.active
            desk.close(settings)
            desk.workbench.select(active)
            yield
            assert second.state.scene is a.state.scene and second.state.camera == initial.camera
            second_id = desk.workbench.presentation.active
            second.command("zoom", 1.5)
            yield
            assert second.state.camera != initial.camera == a.state.camera
            second.command("select", [a.state.scene.parts[0].path])
            yield
            assert second.state.selected and not a.state.selected
            click(a, "parts")
            yield
            first_parts = desk.workbench.presentation.active
            click(second, "parts")
            yield
            other_parts = desk.workbench.presentation.active
            assert first_parts != other_parts
            assert desk.sessions[other_parts].tool_id == desk.sessions[second_id].tool_id.replace(
                ".viewport", ".parts")
            path = a.state.scene.parts[0].path
            widgets(Parts)[0].rows[path].setCheckState(1, Qt.Unchecked)
            yield
            assert second.state.visibility.hidden == second.state.selected
            assert not a.state.visibility.hidden
            def menu_button():
                return next(w for w in widgets(QPushButton) if w.objectName() == "assembly.sharing")

            def sharing(key):
                return next(w for w in menu_button().actions() if w.objectName() == "assembly.share-" + key)

            scroll = next(w for w in widgets(QScrollArea) if w.objectName() == "assembly.parts-scroll")
            assert scroll.verticalScrollBar().maximum() == 0
            original_theme = desk.appearance.get().theme
            for theme in (*THEMES, original_theme):
                desk.update_appearance(theme=theme)
                yield
                yield
                scroll = next(w for w in widgets(QScrollArea) if w.objectName() == "assembly.parts-scroll")
                expected = panel_colors(desk.appearance.get())[0].lower()
                for surface in (scroll.viewport(), scroll.widget().findChild(Parts)):
                    color = surface.grab().toImage().pixelColor(0, 0).name()
                    assert color == expected, (theme, surface)
            scroll.setFixedSize(140, 105)
            yield
            bar = scroll.verticalScrollBar()
            assert bar.maximum() > 0
            bar.setValue(bar.maximum())
            assert scroll.widget().y() < 0
            bar.setValue(0)
            scroll.setMinimumSize(0, 0)
            scroll.setMaximumSize(16777215, 16777215)
            yield
            assert bar.maximum() == 0
            menu_button().click()
            yield
            menu = widgets(QMenu)[0]
            QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(sharing("selection")).center())
            yield
            assert a.state.selected == second.state.selected and not a.state.visibility.hidden
            assert a.state.camera != second.state.camera
            assert menu.isVisible() and sharing("selection").isChecked()
            menu.setActiveAction(sharing("visibility"))
            QTest.keyClick(menu, Qt.Key_Space)
            yield
            assert a.state.visibility.hidden == second.state.visibility.hidden == {path}
            assert menu.isVisible() and sharing("visibility").isChecked()
            QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(sharing("camera")).center())
            yield
            assert a.state.camera == second.state.camera != initial.camera
            assert menu.isVisible() and sharing("camera").isChecked()
            QTest.keyClick(menu, Qt.Key_Escape)
            yield
            assert not widgets(QMenu)
            before = desk.timeline.manager.undo_count
            second.command("begin-drag")
            second.command("move", (15, 7, 400))
            second.command("move", (10, 10, 400))
            yield
            assert a.state.camera == second.state.camera
            second.command("end-drag")
            yield
            assert desk.timeline.manager.undo_count == before + 1
            desk.focus(first_parts)
            yield
            assert all(sharing(k).isChecked() for k in ("selection", "visibility", "camera"))
            for key in ("selection", "visibility", "camera"):
                sharing(key).trigger()
                yield
            assert a.state.camera == second.state.camera
            second.command("fit")
            second.command("restore")
            second.command("select", [])
            yield
            assert a.state.camera != second.state.camera
            assert a.state.selected and not second.state.selected
            assert a.state.visibility.hidden and not second.state.visibility.hidden
            for _ in range(10):
                desk.timeline.navigate("undo")
                yield
            assert not a.state.selected and not a.state.visibility.hidden
            assert a.state.camera == initial.camera != second.state.camera
            assert widgets(Parts)[0].rows[path].checkState(1) == Qt.Checked
            desk.close(first_parts)
            yield
            for _ in range(4):
                desk.timeline.navigate("undo")
                yield
            assert len(widgets(Canvas)) == 1 and not a.state.selected
            desk.timeline.navigate("redo")
            yield
            assert len(widgets(Canvas)) == 2
            desk.close(next(t.id for t in desk.sessions.values() if t.id != first_id
                            and t.tool_id.endswith(".viewport") and desk.live(t.id)))
            yield
            assert len(widgets(Canvas)) == 1 and not desk.errors
            desk.timeline.navigate("undo")
            yield
            assert len(widgets(Canvas)) == 2
            desk.timeline.navigate("redo")
            yield
            assert len(widgets(Canvas)) == 1
            with patch.object(QMessageBox, "exec", return_value=QMessageBox.Cancel) as prompt:
                drop(a, models)
                yield
                prompt.assert_called_once()
            assert models not in desk.files
            open_file(a, models, QMessageBox.No)
            assert not marker.exists()
            open_file(a, models)
            yield
            b = canvas(models)
            assert marker.read_text() == "MB"
            assert b.state.scene.name == "ball"
            assert not any(c.state.scene.file == spindle for c in widgets(Canvas))
            yield from compare(first_id)
            a = canvas(spindle)
            b = canvas(models)
            assert a.isVisible() and b.isVisible()
            open_file(a, models)
            yield
            assert len(desk.sessions) == 2 and marker.read_text() == "MB"
            active = desk.workbench.presentation.active
            desk.workbench.detach(active)
            yield
            a = canvas(spindle)
            assert canvas(models).window() is not a.window()
            drop(canvas(models), models)
            yield
            drop(a, models)
            yield
            assert desk.workbench.presentation.active == active
            assert len(desk.sessions) == 2 and len(desk.workbench.presentation.floating) == 1
            desk.dock(active)
            yield
            yield from compare(first_id)
            a = canvas(spindle)
            b = canvas(models)
            click(b, "parts")
            yield
            tree = widgets(Parts)[0].tree
            assert tree.topLevelItemCount() == 1
            QTest.mouseClick(b, Qt.LeftButton, pos=b.rect().center())
            yield
            assert b.state.selected and not a.state.selected
            tree.topLevelItem(0).setCheckState(1, Qt.Unchecked)
            yield
            assert b.state.visibility.hidden and desk.timeline.availability.get()[0] and a.state.camera == initial.camera and a.state.visibility == initial.visibility
            tree.setFocus()
            QTest.keyClick(tree, Qt.Key_Z, Qt.ControlModifier)
            yield
            assert not b.state.visibility.hidden
            QTest.keyClick(tree, Qt.Key_Y, Qt.ControlModifier)
            yield
            assert b.state.visibility.hidden
            click(b, "undo")
            yield
            assert not b.state.visibility.hidden and a.state.camera == initial.camera and a.state.visibility == initial.visibility
            a = canvas(spindle)
            click(a, "parts")
            yield
            assert len(widgets(Parts)[0].rows) > 10
            click(a, "models")
            yield
            click(a, "models")
            yield
            assert sum(s.tool_id == "anchorscad.explorer" for s in desk.sessions.values()) == 1
            panel("file-1-model-0")
            yield
            box = canvas(models)
            assert box.state.scene.name == "box"
            box.command("zoom", 2)
            yield
            zoomed = box.state.camera
            panel("file-1-model-1")
            yield
            assert canvas(models).state.scene.name == "ball"
            panel("file-1-model-0")
            yield
            assert canvas(models).state.camera == zoomed
            assert marker.read_text() == "MBA" and a.state.camera == initial.camera and a.state.visibility == initial.visibility
            for key, value in (("path", models), ("venv", desk.files[models].worker.python)):
                button = next(w for w in widgets(QAbstractButton) if w.objectName() == f"desktop.file-1-{key}-copy")
                assert button.parentWidget().text() == str(value)
                assert button.parentWidget().textInteractionFlags() & Qt.TextSelectableByMouse
                with patch.object(QApplication, "clipboard") as clipboard:
                    button.click()
                clipboard().setText.assert_called_once_with(str(value))
            mark = next(w for w in widgets(QAbstractButton) if w.objectName() == "desktop.file-1-model-1-unload")
            assert mark.parentWidget().objectName() == "desktop.file-1-model-1"
            panel("file-1-model-1-unload")
            yield
            assert len(desk.files[models].loaded) == 1
            panel("undo")
            yield
            assert len(desk.files[models].loaded) == 2 and marker.read_text() == "MBA"
            panel("redo")
            yield
            assert len(desk.files[models].loaded) == 1
            drop(a.window(), spindle, *stls, stls[0])
            yield
            assert len(desk.files) == 4
            assert len(canvas(stls[-1]).state.scene.parts[0].mesh.faces) == 4
            for path in stls:
                open_file(a, path)
                yield
                assert len(canvas(path).state.scene.parts[0].mesh.faces) == 4
            a.setFocus()
            with patch.object(QMessageBox, "exec", return_value=QMessageBox.Open):
                drop(a, shapes)
                yield
                yield
            assert canvas(shapes).hasFocus(), QApplication.focusWidget()
            assert canvas(shapes).state.scene.name == "Spacer / default"
            panel("file-4-model-1")
            yield
            assert canvas(shapes).state.scene.name == "Enclosure / one_face"
            assert any(not part.printable for part in canvas(shapes).state.scene.parts)
            panel("file-4-close")
            yield
            assert shapes not in desk.files
            # Patch only this worker. Linux GL discovery uses subprocess for ldconfig.
            with patch("anchorscad_desktop.worker.subprocess") as worker_process:
                panel("undo")
                yield
                assert canvas(shapes).state.scene.name == "Enclosure / one_face"
                panel("redo")
                yield
                assert shapes not in desk.files
                worker_process.Popen.assert_not_called()
            assert canvas(spindle).state.camera == initial.camera
            panel("settings")
            yield
            desk.settings()
            yield
            assert sum(s.tool_id == "gryth.settings" for s in desk.sessions.values()) == 1
            assert any("theme" in view.controls for view in desk.host.views.values())

        QMessageBox.warning = lambda *args: result.append(AssertionError(args))
        progress = steps()
        result = []

        def tick():
            try:
                next(progress)
                timer.start(300)
            except StopIteration:
                result.append(True)
                root.host.app.quit()
            except BaseException as exc:
                result.append(exc)
                root.host.app.quit()

        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(tick)
        timer.start(280)
        desk.host.module.run(root, desk.host, 85)
        timer.stop()
        assert result, "Qt event loop timed out"
        if result[0] is not True:
            raise result[0]
        assert not desk.errors


if __name__ == "__main__":
    smoke(Path(sys.argv[1]), sys.argv[2])
