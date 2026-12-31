"""Real Gryth, Qt and OpenGL integration with isolated, persistent state."""
import os
from pathlib import Path
import subprocess
import sys


def test_assembly_viewport(tmp_path):
    run_viewport(tmp_path, "exercise", "restore")


def test_lighting_panel(tmp_path):
    run_viewport(tmp_path, "lighting", "light-restore")


def test_camera_navigation(tmp_path):
    run_viewport(tmp_path, "navigation")


def test_viewer_settings_panel(tmp_path):
    run_viewport(tmp_path, "display")


def run_viewport(tmp_path, *modes):
    import pytest

    for module in ("glial", "gryth_pyrolyze", "pyrolyze_qt6", "moderngl", "yidl_undoable"):
        pytest.importorskip(module)
    for mode in modes:
        subprocess.run([sys.executable, __file__, str(tmp_path), mode],
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
                       check=True, timeout=60)


def smoke(directory, mode):
    from PySide6.QtCore import Qt, QPoint, QTimer
    import numpy as np
    from unittest.mock import patch
    from PySide6.QtGui import QContextMenuEvent, QImage, QWheelEvent
    from PySide6.QtWidgets import QFileDialog
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QPushButton
    from gryth_pyrolyze.appearance import THEMES
    from anchorscad_desktop.desktop import desktop
    from anchorscad_desktop.discovery import discover
    from anchorscad_desktop.view_state import fit
    from pyrolyze_qt6.extensions.inspection import Canvas, CheckTree as Parts

    sample = Path(__file__).parents[1] / "dev-docs/viewer-samples/Spindle.3mf"
    with desktop(discover(sample), None, directory) as (desk, root):
        def widget(kind, name=None):
            return next(w for w in QApplication.allWidgets() if isinstance(w, kind)
                        and w.isVisible() and (not name or w.objectName() == name))

        def click(name):
            button = widget(QPushButton, "assembly." + name)
            assert button.isEnabled()
            button.click()

        def steps():
            canvas = widget(Canvas)
            canvas.window().resize(1260, 780)
            yield
            from anchorscad_desktop._assembly import BACKGROUND

            def background(color, ink):
                assert canvas.grab().toImage().pixelColor(0, 0).name() == color
                assert canvas.ink.name() == ink

            tools = canvas.parentWidget().palette_widget
            assert canvas.size() == canvas.parentWidget().size()
            if mode == "restore":
                assert tools.body.isVisible() and tools.pos() == QPoint(61, 74)
                assert not canvas.show_title
            else:
                assert canvas.show_title
                click("tools")
            yield
            if mode == "lighting":
                from PySide6.QtWidgets import QSlider
                from anchorscad_desktop.lighting import Lighting
                click("lighting")
                yield
                if hasattr(desk.host.module.Surface, "supports_slider"):
                    slider = widget(QSlider, "desktop.light-0-brightness")
                    for v in (52, 60, 65):
                        slider.setValue(v)
                    yield
                    assert canvas.state.display.lighting.brightness == 75
                    desk.timeline.navigate("undo")
                    yield
                    assert canvas.state.display.lighting.brightness == 100
                    desk.timeline.navigate("redo")
                    yield
                    assert canvas.state.display.lighting.brightness == 75
                click("add-light")
                yield
                assert len(canvas.state.display.lighting.lamps) == 2
                with patch("anchorscad_desktop.light_panel.pick_color", return_value="#5522aa"):
                    click("light-2-colour:pick")
                    yield
                    click("light-0-background:pick")
                    yield
                assert canvas.state.display.lighting.lamps[1].colour == "#5522aa"
                assert canvas.background == "#5522aa"
                click("light-2-colour-solo")
                yield
                assert canvas.state.display.lighting.solo == 2
                click("remove-light-2")
                yield
                assert not canvas.state.display.lighting.solo
                click("reset-lights")
                yield
                assert canvas.state.display.lighting == Lighting(background="#5522aa")
                click("light-0-background-theme")
                yield
                assert canvas.state.display.lighting == Lighting()
                assert canvas.background != "#5522aa"
                canvas.command("lighting", ("background", 0, "#234567"))
                canvas.command("lighting", ("azimuth", 1, 60))
                yield
                path = str(directory / "lit.png")
                with patch.object(QFileDialog, "getSaveFileName", return_value=(path, "")):
                    canvas.save_png()
                assert QImage(path).pixelColor(0, 0).name() == "#234567"
                click("new-view")
                yield
                other = next(w for w in QApplication.allWidgets()
                             if isinstance(w, Canvas) and w.isVisible() and w is not canvas)
                assert other.state.display.lighting == canvas.state.display.lighting
                other.command("lighting", ("background", 0, "#ffffff"))
                yield
                assert other.background == "#ffffff" and canvas.background == "#234567"
                return
            if mode == "light-restore":
                assert canvas.state.display.lighting.lamps[0].azimuth == 60
                assert canvas.background == "#234567"
                return
            if mode == "navigation":
                yield from navigation_steps(canvas, canvas.rect().center())
                return
            if mode == "display":
                yield from viewer_settings_steps(canvas)
                return
            scene = canvas.state.scene
            assert len(scene.parts) == 11 and len(set(p.material for p in scene.parts)) == 6
            assert canvas.image and canvas.renderer and not canvas.image.isNull()
            assert canvas.image.pixelColor(canvas.rect().center()).alpha() == 255
            assert canvas.image.pixelColor(0, 0).alpha() == 0
            if mode == "restore":
                assert set(desk.timeline.display_sharing.get()) == {"mesh", "projection", "axes"}
                assert canvas.state.display.axes and canvas.state.display.label_size == 10
                assert canvas.state.display.normals == "face"
                assert len(canvas.state.visibility.hidden) == 6
                assert canvas.state.camera != fit(scene, set())
                assert not desk.timeline.availability.get()[0]
                assert desk.timeline.manager.max_undo_steps == 17

                assert desk.appearance.get().theme == "dark"
                background("#ffeedd", "#000000")
                desk.update_appearance(theme="light")
                yield
                background("#112233", "#ffffff")
                return


            from PySide6.QtWidgets import QWidget

            def check_edge():
                viewport = canvas.parentWidget()
                image = viewport.grab(tools.geometry()).toImage()
                x = image.width() // 2
                # Newer Qt providers leave an inset for the palette shadow.
                top = int(tools.outline.boundingRect().top() * image.devicePixelRatio())
                border = image.pixelColor(x, top).lightness()
                background = image.pixelColor(0, 0).lightness()
                assert abs(border - background) > 30
                assert (border > background) == (canvas.ink.lightness() > 128)
                from PySide6.QtGui import QColor
                theme = THEMES[desk.appearance.get().theme]
                panel = QColor(theme.panel)
                window = QColor(getattr(theme, "window", theme.panel))
                tint = tuple(round((3 * a + b) / 4) for a, b in zip(window.getRgb(), panel.getRgb()))
                fill = image.pixelColor(x, top + round(2 * image.devicePixelRatio()))
                assert fill.getRgb() in (panel.getRgb(), tint), fill.name()
                assert viewport.childAt(tools.pos() + QPoint(10, 21)) is tools
                assert viewport.childAt(tools.pos() + QPoint(tools.width() - 1, 0)) is canvas
                if tools.body.isVisible():
                    assert viewport.childAt(tools.pos() + QPoint(10, tools.height() - 15)) is canvas

            widths = []
            for width, theme, zoom, font in ((680, "light", .75, 7), (1250, "dark", 1.5, 15),
                                              (820, "solar", 1.1, 12), (1260, "light", 1., 10)):
                canvas.window().resize(width, 780)
                desk.update_appearance(theme=theme, zoom=zoom, font_scale=font, animations="off")
                yield
                yield
                menu = widget(QPushButton, "desktop.menu")
                assert menu.text().endswith("AnchorSCAD")
                assert menu.width() >= menu.fontMetrics().horizontalAdvance(menu.text()) + 22
                widths.append(menu.width())
                check_edge()
                bounds = canvas.geometry()
                origin = canvas.mapToGlobal(QPoint())
                menu.click()
                yield
                pane = widget(QWidget, "desktop.navigation-overlay")
                assert desk.host.overlay_open and pane.x() == 0
                assert not QApplication.activePopupWidget()
                assert canvas.geometry() == bounds and canvas.mapToGlobal(QPoint()) == origin
                menu.click()
                yield
                assert not desk.host.overlay_open and not pane.isVisible()
                assert canvas.geometry() == bounds and canvas.mapToGlobal(QPoint()) == origin
            assert widths[0] < widths[3] < widths[2] < widths[1]
            original_position = tools.pos()
            QTest.mousePress(tools, Qt.LeftButton, pos=QPoint(7, 15))
            QTest.mouseMove(tools, QPoint(58, 47))
            QTest.mouseRelease(tools, Qt.LeftButton, pos=QPoint(58, 47))
            yield
            assert tools.pos() != original_position
            click("tools")
            yield
            assert not tools.body.isVisible()
            check_edge()
            click("tools")
            yield
            assert tools.body.isVisible() and not canvas.state.selected

            background(THEMES["light"].canvas, "#000000")
            original = canvas.image
            desk.set_theme_color(BACKGROUND, "#112233")
            yield
            background("#112233", "#ffffff")
            check_edge()
            desk.update_appearance(theme="dark")
            yield
            background(THEMES["dark"].canvas, "#ffffff")
            desk.set_theme_color(BACKGROUND, "#ffeedd")
            yield
            background("#ffeedd", "#000000")
            check_edge()
            assert canvas.image is original
            assert len(desk.sessions) == 1
            click("parts")
            yield
            first = widget(Parts)
            before = canvas.state.camera
            with patch.object(first, "present", wraps=first.present) as refresh:
                canvas.command("zoom", 1)
                yield
                assert canvas.state.camera == before.zoom(1)
                canvas.command("camera", before)
                yield
                assert canvas.state.camera == before
                refresh.assert_not_called()
            point = canvas.rect().center()
            colour = canvas.image.pixelColor(point)
            QTest.mouseClick(canvas, Qt.LeftButton, pos=point)
            yield
            assert len(canvas.state.selected) == 1
            assert canvas.image.pixelColor(point) != colour
            assert any(row.isSelected() for row in first.rows.values())
            picked = canvas.state.selected
            QTest.mouseClick(canvas, Qt.LeftButton, pos=point)
            yield
            assert not canvas.state.selected
            assert canvas.image.pixelColor(point) == colour
            assert not any(row.isSelected() for row in first.rows.values())
            canvas.command("undo")
            yield
            assert canvas.state.selected == picked
            click("parts")
            yield
            assert widget(Parts) is first
            click("extra")
            yield
            second = widget(Parts)
            assert second is not first
            tree = second.tree
            assert not tree.compact and not tree.isHeaderHidden()
            wide_indent = tree.indentation()
            second.setFixedWidth(140)
            yield
            assert second.width() == 140 and tree.compact and tree.isHeaderHidden()
            assert tree.indentation() == 0 and tree.columnViewportPosition(1) == 0
            assert tree.columnWidth(0) >= 90
            assert any(row.isSelected() for row in second.rows.values())
            root_row = tree.topLevelItem(0)
            assert root_row.isExpanded()
            arrow = QPoint(tree.columnViewportPosition(0) + 7,
                           tree.visualItemRect(root_row).center().y())
            QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=arrow)
            assert not root_row.isExpanded()
            second.setMaximumWidth(16777215)
            second.setMinimumWidth(0)
            yield
            assert not tree.compact and not tree.isHeaderHidden()
            assert tree.columnViewportPosition(0) == 0 and tree.indentation() == wide_indent
            assert not root_row.isExpanded()
            root_row.setExpanded(True)
            second.setFixedWidth(140)
            yield
            second.mode.activated.emit(1)
            yield
            assert second.grouping == 1 and first.grouping == 0
            assert tree.compact
            group = second.rows[(scene.parts[0].material,)]
            assert group.toolTip(0) and not group.icon(0).isNull()
            QTest.mouseClick(second.tree.viewport(), Qt.LeftButton,
                             pos=second.tree.visualItemRect(group).center())
            yield
            assert len(canvas.state.selected) == 6
            assert group.isSelected()
            assert len([r for r in first.rows.values() if r.isSelected()]) == 6
            def toggle(row):
                tree = second.tree
                position = QPoint(tree.columnViewportPosition(1) + 9,
                                  tree.visualItemRect(row).center().y())
                QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=position)

            def context(row, label):
                tree = second.tree
                point = tree.visualItemRect(row).center()
                viewport = tree.viewport()
                QTest.mouseClick(viewport, Qt.RightButton, pos=point)
                if QApplication.activePopupWidget() is None:
                    # The offscreen platform does not synthesize Windows context events.
                    QApplication.sendEvent(viewport, QContextMenuEvent(
                        QContextMenuEvent.Mouse, point, viewport.mapToGlobal(point)))
                menu = QApplication.activePopupWidget()
                action = next(a for a in menu.actions() if a.text() == label)
                QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())

            selected = canvas.state.selected
            leaf = group.child(0)
            assert group.checkState(1) == Qt.Checked
            toggle(leaf)
            yield
            assert canvas.state.selected == selected
            assert leaf.checkState(1) == Qt.Unchecked
            assert group.checkState(1) == Qt.PartiallyChecked
            second.setMinimumWidth(0)
            second.setMaximumWidth(16777215)
            yield
            assert not tree.compact and group.checkState(1) == Qt.PartiallyChecked
            assert group.isSelected()
            second.setFixedWidth(140)
            yield
            assert tree.compact and group.checkState(1) == Qt.PartiallyChecked
            assert first.rows[scene.parts[0].path].checkState(1) == Qt.Unchecked
            assert first.tree.topLevelItem(0).checkState(1) == Qt.PartiallyChecked
            toggle(group)
            yield
            assert not canvas.state.visibility.hidden
            context(leaf, "Isolate")
            yield
            assert canvas.state.selected == selected
            assert len(canvas.state.visibility.hidden) == 10
            assert leaf.checkState(1) == Qt.Checked
            context(group, "Restore All")
            yield
            assert not canvas.state.visibility.hidden
            context(group, "Isolate")
            yield
            assert len(canvas.state.visibility.hidden) == 5
            click("undo")
            yield
            assert not canvas.state.visibility.hidden
            click("redo")
            yield
            assert len(canvas.state.visibility.hidden) == 5
            toggle(group)
            yield
            assert len(canvas.state.visibility.hidden) == 11
            assert first.tree.topLevelItem(0).checkState(1) == Qt.Unchecked
            click("restore-all")
            yield
            assert not canvas.state.visibility.hidden
            toggle(group)
            yield
            assert len(canvas.state.visibility.hidden) == 6
            assert canvas.state.selected == selected
            second.setMinimumWidth(0)
            second.setMaximumWidth(16777215)
            yield
            assert not tree.compact
            yield from navigation_steps(canvas, point)
            exported = str(directory / "view.png")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(exported, "PNG")):
                click("png")
            assert QImage(exported).size() == canvas.size()
            assert QImage(exported).pixelColor(0, 0).name() == "#ffeedd"
            parts_id = next(s.id for s in reversed(list(desk.sessions.values())) if s.tool_id.endswith(".parts"))
            assert desk.sessions[parts_id].tool_id.endswith(".parts")
            desk.workbench.detach(parts_id)
            yield
            assert any(host.tab.id == parts_id for host in desk.workbench.presentation.floating)
            floating = widget(Parts)
            paths = canvas.state.visibility.hidden
            floating.tree.topLevelItem(0).setCheckState(1, Qt.Checked)
            yield
            if paths == canvas.state.visibility.hidden:
                floating.tree.topLevelItem(0).setCheckState(1, Qt.Unchecked)
                yield
            changed = canvas.state.visibility.hidden
            assert paths != changed
            floating.tree.setFocus()
            QTest.keyClick(floating.tree, Qt.Key_Z, Qt.ControlModifier)
            yield
            assert paths == canvas.state.visibility.hidden
            QTest.keyClick(floating.tree, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
            yield
            assert changed == canvas.state.visibility.hidden
            desk.timeline.navigate("undo")
            yield
            handle = next(iter(desk.host.captions.values())).float_header
            QTest.mouseClick(handle, Qt.LeftButton)
            QTest.mouseClick(handle, Qt.LeftButton)
            yield
            assert not desk.workbench.presentation.floating
            assert widget(Parts).grouping == 1
            desk.settings()
            yield
            assert any(s.tool_id == "gryth.settings" for s in desk.sessions.values())
            row = "desktop.color-" + BACKGROUND
            from PySide6.QtWidgets import QCheckBox, QLineEdit
            title = widget(QCheckBox, "desktop.model-title")
            assert title.isChecked()
            before = canvas.geometry()
            title.click()
            yield
            assert not canvas.show_title and canvas.geometry() == before
            field = widget(QLineEdit, row)
            field.setFocus()
            cursor = desk.timeline.manager.cursor
            field.selectAll()
            QTest.keyClicks(field, "#ffffff")
            QTest.keyClick(field, Qt.Key_Z, Qt.ControlModifier)
            yield
            assert desk.timeline.manager.cursor == cursor
            widget(QPushButton, row + ":reset").click()
            yield
            background(THEMES["dark"].canvas, "#ffffff")
            with patch("gryth_pyrolyze.shell.pick_color", return_value="#ffeedd") as pick:
                widget(QPushButton, row + ":pick").click()
                yield
                pick.assert_called_once()
            background("#ffeedd", "#000000")
            desk.timeline.navigate("undo")
            yield
            background(THEMES["dark"].canvas, "#ffffff")
            desk.timeline.navigate("redo")
            yield
            background("#ffeedd", "#000000")
            from PySide6.QtWidgets import QMessageBox
            limit = widget(QLineEdit, "desktop.history-limit")
            apply = widget(QPushButton, "desktop.history-apply")
            manager = desk.timeline.manager
            assert limit.text() == "500" and not apply.isEnabled()
            for text in ("-1", "1.5", "0"):
                limit.selectAll()
                QTest.keyClicks(limit, text)
                yield
                assert apply.isEnabled() == (text == "0")
            assert manager.max_undo_steps == 500
            desk.timeline.navigate("undo")
            yield
            desk.timeline.navigate("redo")
            yield
            before_limit = manager.frame_id
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as ask:
                apply.click()
                ask.assert_called_once()
            assert manager.max_undo_steps == 500 and manager.can_undo()
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                apply.click()
            assert desk.timeline.availability.get() == (False, False)
            assert manager.frame_id == before_limit and manager.max_undo_steps == 0
            yield
            assert not widget(QPushButton, "assembly.undo").isEnabled()
            widget(QPushButton, "desktop.history-unlimited").click()
            yield
            apply.click()
            yield
            assert manager.max_undo_steps is None
            widget(QPushButton, "desktop.history-default").click()
            yield
            assert manager.max_undo_steps is None and limit.text() == "500"
            apply.click()
            yield
            assert manager.max_undo_steps == 500
            limit.selectAll()
            QTest.keyClicks(limit, "17")
            yield
            apply.click()
            yield
            assert manager.max_undo_steps == 17 and not manager.can_undo()
            yield from viewer_settings_steps(canvas)

        def navigation_steps(canvas, point):
            scene = canvas.state.scene
            selected = canvas.state.selected
            start = canvas.state.camera
            # Several successive events before a repaint must compose in order.
            offsets = [QPoint(31, 20), QPoint(14, 63)]
            expected = start.rotate(31, -20).rotate(-17, -43)
            for origin in (point, QPoint(5, 5)):
                QTest.mousePress(canvas, Qt.LeftButton, pos=origin)
                for offset in offsets:
                    QTest.mouseMove(canvas, origin + offset)
                yield
                np.testing.assert_allclose(canvas.state.camera.basis(), expected.basis(), atol=1e-12)
                QTest.mouseMove(canvas, origin + offsets[0])
                QTest.mouseMove(canvas, origin)
                QTest.mouseRelease(canvas, Qt.LeftButton, pos=origin)
                yield
                np.testing.assert_allclose(canvas.state.camera.basis(), start.basis(), atol=1e-12)
                assert canvas.state.selected == selected
            side = min(canvas.width(), canvas.height())
            pivot = fit(scene, canvas.state.visibility.hidden).target

            def anchor(pos):
                return ((pos.x() - canvas.width()/2) / side, (canvas.height()/2 - pos.y()) / side)

            for first_key, second_key in ((Qt.LeftButton, Qt.RightButton),
                                          (Qt.RightButton, Qt.LeftButton)):
                before = canvas.state.camera
                QTest.mousePress(canvas, first_key, pos=point)
                join = point + QPoint(20, 8)
                QTest.mouseMove(canvas, join)
                QTest.mousePress(canvas, second_key, pos=join)
                end = join + QPoint(12, 24)
                QTest.mouseMove(canvas, end)
                QTest.mouseRelease(canvas, second_key, pos=end)
                yield
                pan = first_key == Qt.RightButton
                expected = before.move(20, 8, side, pan, pivot=pivot).zoom(1, *anchor(join))
                assert canvas.state.camera == expected
                resumed = end + QPoint(6, -3)
                QTest.mouseMove(canvas, resumed)
                QTest.mouseRelease(canvas, first_key, pos=resumed)
                yield
                assert canvas.state.camera == expected.move(6, -3, side, pan, pivot=pivot)
                assert canvas.state.selected == selected

            before = canvas.state.camera
            QTest.mousePress(canvas, Qt.RightButton, pos=point)
            QTest.mousePress(canvas, Qt.LeftButton, pos=point)
            QTest.mouseRelease(canvas, Qt.RightButton, pos=point)
            QTest.mouseRelease(canvas, Qt.LeftButton, pos=point)
            QTest.mousePress(canvas, Qt.MiddleButton, pos=point)
            QTest.mouseMove(canvas, point + QPoint(25, 0))
            yield
            assert canvas.state.camera == before and canvas.state.selected == selected
            QTest.mouseMove(canvas, point + QPoint(25, 24))
            yield
            assert canvas.state.camera == before.zoom(1, *anchor(point))
            QTest.mouseMove(canvas, point + QPoint(25, -24))
            QTest.mouseRelease(canvas, Qt.MiddleButton, pos=point + QPoint(25, -24))
            yield
            assert canvas.state.camera == before.zoom(1, *anchor(point)).zoom(-2, *anchor(point))
            before_wheel = canvas.state.camera
            wheel = QWheelEvent(point, canvas.mapToGlobal(point), QPoint(), QPoint(0, 120),
                                Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
            cursor = desk.timeline.manager.cursor
            QApplication.sendEvent(canvas, wheel)
            QApplication.sendEvent(canvas, wheel)
            yield
            yield
            assert desk.timeline.manager.cursor == cursor + 1
            assert canvas.state.camera == before_wheel.zoom(1, *anchor(point)).zoom(1, *anchor(point))
            click("undo")
            yield
            assert canvas.state.camera == before_wheel
            click("redo")
            yield
            prior_fit = canvas.state.camera
            assert canvas.state.camera.target != start.target
            assert canvas.state.camera.orientation != start.orientation
            click("fit")
            yield
            assert canvas.state.camera.target == fit(scene, canvas.state.visibility.hidden).target
            fitted = canvas.state.camera
            click("undo")
            yield
            assert canvas.state.camera == prior_fit
            click("redo")
            yield
            assert canvas.state.camera == fitted
            cursor = desk.timeline.manager.cursor
            click("fit")
            yield
            assert desk.timeline.manager.cursor == cursor
            assert canvas.state.scene is scene

        def viewer_settings_steps(canvas):
            from PySide6.QtWidgets import QMenu, QScrollArea
            from pyrolyze_qt6.extensions.controls import DesktopButton, panel_colors, text_size

            click("viewer-settings")
            yield
            sharing = widget(DesktopButton, "assembly.display-sharing")
            assert sharing.accessibleName() == "Viewer settings sharing"
            assert len(sharing.actions()) == 3
            assert widget(DesktopButton, "assembly.smaller").accessibleName() == "Decrease label size"
            assert widget(DesktopButton, "assembly.larger").accessibleName() == "Increase label size"
            for name in ("ticks", "labels", "smaller", "larger", "dashed"):
                assert not widget(DesktopButton, "assembly." + name).isEnabled()
            if mode == "display":
                scroll = next(w for w in QApplication.allWidgets()
                              if isinstance(w, QScrollArea) and w.isAncestorOf(sharing))
                for theme, scale, zoom in (("dark", 10.5, 1.), ("gyldan", 13., 1.),
                                           ("light", 10.5, 1.1), ("solar", 13., 1.), ("dark", 10.5, 1.)):
                    desk.update_appearance(theme=theme, font_scale=scale, zoom=zoom, animations="off")
                    yield
                    yield
                    appearance = desk.appearance.get()
                    image = scroll.viewport().grab().toImage()
                    assert image.pixelColor(0, 0).name() == panel_colors(appearance)[0].lower()
                    assert sharing is widget(DesktopButton, "assembly.display-sharing")
                    assert sharing.font().pixelSize() == text_size(appearance)
                    assert len(sharing.actions()) == 3
                    assert "all viewers" in sharing.toolTip()
                for expected in (True, False):
                    click("cull")
                    yield
                    assert canvas.state.display.cull == expected
                    assert ("both sides" in widget(DesktopButton, "assembly.cull").toolTip()) == expected
            sharing.click()
            yield
            popup = widget(QMenu)
            for group in ("mesh", "projection", "axes"):
                action = next(a for a in sharing.actions() if a.objectName() == "assembly.share-" + group)
                QTest.mouseClick(popup, Qt.LeftButton, pos=popup.actionGeometry(action).center())
                yield
                assert action.isChecked() and popup.isVisible()
            assert "(3)" in sharing.text()
            popup.close()
            yield
            normals = widget(QPushButton, "assembly.normals")
            assert normals.text() == "Normals - Provided normals (using face normals)"
            for normals_mode, label in (("computed", "Computed normals"), ("face", "Face normals"),
                                ("provided", "Provided normals (using face normals)")):
                normals.click()
                yield
                assert canvas.state.display.normals == normals_mode
                assert normals.text() == "Normals - " + label
            canvas.command("undo")
            yield
            assert canvas.state.display.normals == "face"
            canvas.command("undo")
            yield
            assert canvas.state.display.normals == "computed"
            canvas.command("redo")
            yield
            assert canvas.state.display.normals == "face"
            wire = widget(QPushButton, "assembly.wireframe")
            assert wire.y() - sharing.geometry().bottom() < 2 * wire.sizeHint().height() + 18
            assert "triangle edges" in wire.toolTip()
            wire.click()
            yield
            assert canvas.state.display.wireframe is True
            assert "matching normals" in widget(QPushButton, "assembly.wireframe").toolTip()
            click("wireframe")
            yield
            assert canvas.state.display.wireframe == "creases"
            assert "shaded surfaces" in widget(QPushButton, "assembly.wireframe").toolTip()
            click("wireframe")
            yield
            assert canvas.state.display.wireframe == "overlay"
            assert "solid surfaces" in widget(QPushButton, "assembly.wireframe").toolTip()
            click("wireframe")
            yield
            assert not canvas.state.display.wireframe
            canvas.command("undo")
            yield
            assert canvas.state.display.wireframe == "overlay"
            canvas.command("redo")
            yield
            assert not canvas.state.display.wireframe
            for current, target in (("Orthographic", "perspective"), ("Perspective", "orthographic")):
                projection = widget(QPushButton, "assembly.projection")
                assert projection.text() == current and target in projection.toolTip()
                projection.click()
                yield
            for expected in (1, 2, 0):
                click("box")
                yield
                assert canvas.state.display.box == expected
            click("axes")
            yield
            assert canvas.state.display.axes
            click("ticks")
            yield
            labels = widget(QPushButton, "assembly.labels")
            assert labels.text().endswith("Off") and not labels.isEnabled()
            assert not widget(QPushButton, "assembly.larger").isEnabled()
            canvas.command("undo")
            yield
            assert canvas.state.display.labels_visible
            click("labels")
            yield
            for _ in range(2):
                click("ticks")
                yield
            assert canvas.state.display.ticks and not canvas.state.display.labels_visible
            click("labels")
            yield
            click("larger")
            yield
            assert canvas.state.display.label_size == 10
            click("smaller")
            yield
            assert canvas.state.display.label_size == 9
            canvas.command("undo")
            yield
            assert canvas.state.display.label_size == 10
            if mode == "display":
                from dataclasses import replace

                click("dashed")
                yield
                assert not canvas.state.display.dashed
                assert "Use dashed" in widget(DesktopButton, "assembly.dashed").toolTip()
                for size in (6, 32):
                    canvas.command("set-display", replace(canvas.state.display, label_size=size))
                    yield
                    assert widget(DesktopButton, "assembly.smaller").isEnabled() == (size > 6)
                    assert widget(DesktopButton, "assembly.larger").isEnabled() == (size < 32)
            canvas.grab()
            click("models")
            yield
            assert any(s.tool_id == "anchorscad.explorer" for s in desk.sessions.values())

        progress = steps()
        result = []

        def tick():
            try:
                next(progress)
            except StopIteration:
                result.append(True)
                root.host.app.quit()
            except BaseException as exc:
                result.append(exc)
                root.host.app.quit()

        timer = QTimer()
        timer.timeout.connect(tick)
        timer.start(240)
        desk.host.module.run(root, desk.host, 35)
        timer.stop()
        assert result, "Qt event loop timed out"
        if result[0] is not True:
            raise result[0]
        assert not desk.errors


if __name__ == "__main__":
    smoke(Path(sys.argv[1]), sys.argv[2])

def test_display_modes_render_spindle():
    import pytest
    pytest.importorskip("moderngl")
    pytest.importorskip("glial")
    pytest.importorskip("yidl_undoable")
    from dataclasses import replace
    from anchorscad_desktop.scene import load_scene
    from anchorscad_desktop.render import Renderer
    from anchorscad_desktop.view_state import restore

    scene = load_scene(Path(__file__).parents[1] / "dev-docs/viewer-samples/Spindle.3mf")
    state = restore(scene, None)
    renderer = Renderer(scene)

    def frame(**options):
        display = replace(state.display, **options)
        return renderer.render(replace(state, display=display), 400, 300)[0]

    try:
        solid = frame()
        assert renderer.pick(200, 150)
        assert frame(perspective=True) != solid
        assert renderer.pick(200, 150)
        wire = frame(wireframe=True)
        assert wire != solid and wire != frame(wireframe=True, cull=True)
        assert len({solid, frame(box=1), frame(box=2)}) == 3
        axes = frame(axes=True)
        assert axes != solid and axes != frame(axes=True, label_size=18)
        assert frame(axes=True, ticks=False) == frame(axes=True, ticks=False, labels=False)
        for flag in ("ticks", "labels", "dashed"):
            assert frame(axes=True, **{flag: False}) != axes
        assert frame() == solid
    finally:
        renderer.close()


def test_axes_respect_mesh_depth():
    import pytest
    pytest.importorskip("moderngl")
    pytest.importorskip("glial")
    pytest.importorskip("yidl_undoable")
    import numpy as np
    from anchorscad_desktop.scene import Material, Mesh, Part, Scene
    from anchorscad_desktop.render import Renderer
    from anchorscad_desktop.view_state import CameraState, Display, ViewState, VisibilityState

    # A tilted plate crosses the X axis. Its left half is behind, its right half in front.
    mesh = Mesh(np.array([[-1,-1,-.5], [1,-1,.5], [1,1,.5], [-1,1,-.5]]),
                np.array([[0,1,2], [0,2,3]]))
    part = Part(("plate",), ("plate",), Material(1, 0, "white", "#eeeeee"), mesh, True)
    scene = Scene(Path("plate.stl"), "plate", (part,), "test")
    renderer = Renderer(scene)
    try:
        for perspective in (False, True):
            def draw(axes):
                camera = CameraState((0,0,0), 4, tuple(map(tuple, np.eye(3))))
                options = Display(axes=axes, ticks=False, labels=False, dashed=False, perspective=perspective)
                pixels, size = renderer.render(ViewState(scene, camera, VisibilityState(frozenset()),
                                                        display=options), 200, 200)
                return np.frombuffer(pixels, np.uint8).reshape(*size, 4)
            changed = np.any(draw(False) != draw(True), axis=2)
            assert changed[197:203, 140:160].any()
            assert not changed[197:203, 240:260].any()
            assert renderer.pick(75, 100) == (part.path,)
            assert not changed[:, :40].any()
    finally:
        renderer.close()

def test_python_vertex_colours(tmp_path):
    """Two colours in one material survive the worker, GPU upload and reload."""
    import pytest
    for module in ("pythonopenscad", "moderngl", "glial", "yidl_undoable"):
        pytest.importorskip(module)
    import numpy as np
    from anchorscad_desktop.worker import PythonWorker
    from anchorscad_desktop.render import Renderer
    from anchorscad_desktop.view_state import restore

    path = tmp_path / "colour.py"

    def build(rgb):
        path.write_text(f"""import pythonopenscad as p
MODEL = p.Union()(p.Color([1,0,0])(p.Cube(8)),
                  p.Translate([12,0,0])(p.Color({rgb})(p.Cube(8))))
""")
        worker = PythonWorker(path, trust_python=True)
        try:
            return worker.scene(0, None)
        finally:
            worker.close()

    scene = build([0, 0, 1])
    part, = scene.parts
    assert not part.mesh.colours.flags.writeable
    assert set(map(tuple, part.mesh.colours)) == {(255, 0, 0), (0, 0, 255)}
    renderer = Renderer(scene)
    try:
        def channels(model):
            pixels, _ = renderer.render(restore(model, None), 240, 160)
            rgb = np.frombuffer(pixels, np.uint8).reshape(-1, 4)[:, :3]
            return set(np.argmax(rgb[np.ptp(rgb, axis=1) > 80], axis=1))

        assert channels(scene) == {0, 2}
        updated = build([0, 1, 0])
        assert scene.revision != updated.revision
        assert channels(updated) == {0, 1}
    finally:
        renderer.close()



def test_lit_normals_modes_at_a_shallow_crease_and_missing_normals():
    from dataclasses import replace

    import numpy as np
    import pytest

    for module in ("moderngl", "glial", "yidl_undoable"):
        pytest.importorskip(module)
    from anchorscad_desktop.render import Renderer
    from anchorscad_desktop.scene import Material, Scene, mesh_part
    from anchorscad_desktop.view_state import CameraState, ViewState, VisibilityState

    # Two adjoining panels with opposite 6-degree slopes and shared supplied normals.
    # The isolated triangle has no supplied normals, even in Supplied normals mode.
    vertices = [[-1, -1, 0], [0, -1, .1], [1, -1, 0],
                [-1,  0, 0], [0,  0, .1], [1,  0, 0],
                [-1, .25, 0], [1, .25, 0], [0, 1, .2]]
    faces = [[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4], [6, 7, 8]]
    part = mesh_part("plate", "plate", Material(1, 0, "white", "#aaaaaa"), vertices, faces,
                     normals=[[0, 0, 1]] * 6 + [[0, 0, 0]] * 3)
    scene = Scene(Path("plate.glb"), "plate", (part,), "test")
    camera = CameraState((0, 0, 0), 3, tuple(map(tuple, np.eye(3))))
    state = ViewState(scene, camera, VisibilityState(frozenset()))
    renderer = Renderer(scene)

    def draw(mode):
        pixels, (width, height) = renderer.render(
            replace(state, display=replace(state.display, normals=mode)), 120, 120)
        return np.frombuffer(pixels, np.uint8).reshape(height, width, 4)

    try:
        provided = draw("provided")
        assert renderer.pick(40, 80) == (part.path,)
        flat = draw("face")
        computed = draw("computed")
        assert renderer.pick(40, 80) == (part.path,)
        np.testing.assert_array_equal(provided[80, 80], provided[80, 160])
        assert abs(int(flat[80, 80, 0]) - int(flat[80, 160, 0])) > 5
        np.testing.assert_array_equal(flat[80, 80], flat[66, 93])
        assert flat[160, 120, 3] == 255
        np.testing.assert_array_equal(flat[150:], provided[150:])
        np.testing.assert_array_equal(flat[150:], computed[150:])
        assert np.any(computed[66:110, 70:170] != provided[66:110, 70:170])
        assert np.any(computed[66:110, 70:170] != flat[66:110, 70:170])
        assert renderer.pick(40, 80) == (part.path,)
        np.testing.assert_array_equal(computed, draw("computed"))
    finally:
        renderer.close()
