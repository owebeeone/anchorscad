"""Qt presentation and input adapters for mounted Gryth tabs."""
from collections import Counter

from PySide6.QtCore import Qt, QSignalBlocker, QSize, QPointF, QRectF
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (
    QAbstractItemView, QGridLayout, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QMenu, QMessageBox,
    QPushButton, QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .render import Renderer


def button(layout, label, action):
    widget = QPushButton(label)
    widget.setStyleSheet("QPushButton {padding: 5px 9px;}")
    widget.setObjectName("assembly." + label.lower().replace(" ", "-"))
    widget.clicked.connect(lambda checked=False: action())
    layout.addWidget(widget)
    return widget


class Canvas(QWidget):
    def __init__(self, parent, command):
        super().__init__(parent)
        self.setObjectName("assembly.canvas")
        self.setMinimumSize(220, 180)
        self.command = command
        self.renderer = None
        self.image = self.state = self.press = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.OpenHandCursor)

    def present(self, state, background):
        if background != getattr(self, "background", None):
            self.background = background
            # Choose the higher contrast of black and white in linear sRGB.
            channels = QColor(background).getRgbF()[:3]
            linear = [v/12.92 if v <= 0.04045 else ((v+0.055)/1.055)**2.4 for v in channels]
            luminance = sum(w*v for w, v in zip((0.2126, 0.7152, 0.0722), linear))
            self.ink = QColor("#000000" if luminance > 0.179 else "#ffffff")
            self.update()
        if state != self.state:
            if not self.state or (state.camera, state.visibility, state.selected) != (self.state.camera, self.state.visibility, self.state.selected):
                self.image = None
            self.state = state
            self.update()

    def release(self):
        if self.renderer:
            self.renderer.close()
            self.renderer = None

    def draw(self, painter):
        painter.fillRect(self.rect(), QColor(self.background))
        if not self.renderer:
            self.renderer = Renderer(self.state.scene)
        if self.image is None or self.image.size() != self.size():
            self.image = self.renderer.render(self.state, self.width(), self.height())
        painter.drawImage(0, 0, self.image)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            try:
                self.draw(painter)
            except Exception as exc:
                painter.setPen(self.ink)
                painter.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap,
                                 f"Unable to render this view with OpenGL 3.3: {exc}")
                return
            painter.setPen(self.ink)
            count = len(self.state.scene.parts) - len(self.state.visibility.hidden)
            if self.show_title:
                self.draw_title(painter, f"{self.state.scene.name}   /   {count} visible")
            if not count:
                painter.drawText(self.rect(), Qt.AlignCenter, "All parts hidden · Restore all")

    def draw_title(self, painter, text):
        metrics = painter.fontMetrics()
        label = metrics.elidedText(text, Qt.ElideMiddle, max(0, self.width() - 40))
        width = metrics.horizontalAdvance(label) + 20
        height = metrics.height() + 9
        # The top edge disappears under the tab strip. Only round the bottom corners.
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(self.theme.panel))
        painter.setPen(QColor(self.theme.border))
        painter.drawRoundedRect(QRectF(10.5, -8, width, height + 8), 7, 7)
        painter.setPen(QColor(self.theme.text))
        painter.drawText(QRectF(10, 0, width, height), Qt.AlignCenter, label)
        painter.restore()

    def save_png(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save current view",
                                              self.state.scene.file.stem + ".png", "PNG (*.png)")
        if path and self.renderer:
            image = QPixmap(self.size())
            with QPainter(image) as painter:
                self.draw(painter)
            if not image.save(path, "PNG"):
                QMessageBox.warning(self, "PNG", f"Could not save {path}")

    def mousePressEvent(self, event):
        if event.button() in (Qt.LeftButton, Qt.MiddleButton, Qt.RightButton):
            self.setFocus()
            self.command("begin-drag")
            # A button transition starts a new delta, never a new pick.
            self.press = (event.position(), event.buttons(), self.press is not None)
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.press is None:
            return
        point, buttons, dragging = self.press
        delta = event.position() - point
        if not dragging and buttons == Qt.LeftButton and delta.manhattanLength() <= 3:
            return
        self.press = (event.position(), buttons, True)
        if buttons & Qt.MiddleButton or (buttons & Qt.LeftButton and buttons & Qt.RightButton):
            if delta.y():
                # One wheel step per 24 logical pixels, independent of event frequency.
                self.command("zoom", delta.y() / 24)
        elif not delta.isNull():
            self.command("move", (delta.x(), delta.y(), min(self.width(), self.height()),
                                  buttons == Qt.RightButton))

    def mouseReleaseEvent(self, event):
        if self.press is None:
            return
        point, buttons, dragging = self.press
        if event.buttons():
            self.press = (event.position(), event.buttons(), True)
            return
        self.press = None
        self.command("end-drag")
        self.setCursor(Qt.OpenHandCursor)
        if (buttons == Qt.LeftButton and event.button() == Qt.LeftButton and not dragging
                and (event.position() - point).manhattanLength() <= 3 and self.renderer):
            self.command("select", self.renderer.pick(int(point.x()), int(point.y())))

    def wheelEvent(self, event):
        if self.press:
            self.press = (event.position(), self.press[1], True)
        self.command("wheel", event.angleDelta().y()/120)
        event.accept()


class Palette(QWidget):
    """Only the drag offset is native pointer capture. The tab owns placement."""
    offset = None

    def __init__(self, parent, update):
        super().__init__(parent)
        self.change = update
        self.setAttribute(Qt.WA_NoMousePropagation)
        self.setCursor(Qt.SizeAllCursor)
        self.setToolTip("Drag to move tools")
        layout = QVBoxLayout(self)
        layout.setSpacing(3)
        self.toggle = button(layout, "Tools", self.expand)
        self.toggle.setCursor(Qt.PointingHandCursor)
        layout.setContentsMargins(19, 5, 5, 5)
        self.body = QWidget()
        self.body.setCursor(Qt.ArrowCursor)
        layout.addWidget(self.body)
        self.grid = QGridLayout(self.body)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(2)
        self.grid.setSizeConstraint(QGridLayout.SetNoConstraint)

    def resizeEvent(self, event):
        # Leave the area below the projecting grip available for picking and orbit.
        body = QRectF(self.rect()).adjusted(15, 1, -1, -1)
        self.outline = QPainterPath()
        self.outline.addRoundedRect(body, 8, 8)
        self.grip = QRectF(1, 7, 22, 24)
        tab = QPainterPath()
        tab.addRoundedRect(self.grip, 6, 6)
        self.outline = self.outline.united(tab)
        mask = QPainterPath()
        mask.addRoundedRect(body.adjusted(-2, -2, 2, 2), 10, 10)
        mask.addRoundedRect(self.grip.adjusted(-2, -2, 2, 2), 8, 8)
        mask.setFillRule(Qt.WindingFill)
        self.setMask(QRegion(mask.toFillPolygon().toPolygon(), Qt.WindingFill))

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillPath(self.outline, QColor(self.theme.panel))
            # A fine keyline follows the canvas contrast even with a custom background.
            edge = QColor(self.parentWidget().canvas.ink)
            edge.setAlphaF(0.55)
            painter.strokePath(self.outline, QPen(edge, 1.5))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(self.theme.muted))
            for x in (6, 11):
                for dy in (-5, 0, 5):
                    painter.drawEllipse(QPointF(x, self.grip.center().y() + dy), 1.25, 1.25)

    def expand(self):
        self.change((self.x(), self.y(), not self.position[2]))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.offset = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self.offset is not None:
            point = self.parentWidget().mapFromGlobal(event.globalPosition().toPoint()) - self.offset
            self.change((point.x(), point.y(), self.position[2]))

    def mouseReleaseEvent(self, event):
        self.offset = None

    def place(self, position):
        self.position = position
        x, y, expanded = position
        self.body.setVisible(expanded)
        self.toggle.setText("Tools  -" if expanded else "Tools  +")
        self.layout().activate()
        self.adjustSize()
        self.move(max(0, min(x, self.parentWidget().width()-self.width())),
                  max(0, min(y, self.parentWidget().height()-self.height())))


class Viewport(QWidget):
    def __init__(self, parent, command, open_tool, set_option):
        super().__init__(parent)
        self.canvas = Canvas(self, command)
        self.palette_widget = tools = Palette(self, set_option)
        actions = (
            ("Open", lambda: open_tool("open")),
            ("Models", lambda: open_tool("anchorscad.explorer")),
            ("Parts", lambda: open_tool("parts")),
            ("Fit", lambda: command("fit")),
            ("Restore all", lambda: command("restore")),
            ("PNG", self.canvas.save_png),
            ("Undo", lambda: command("undo")),
            ("Redo", lambda: command("redo")),
            ("Compare", lambda: open_tool("compare")),
        )
        self.buttons = {}
        for i, (label, action) in enumerate(actions):
            control = button(tools.grid, label, action)
            tools.grid.addWidget(control, i//2, i%2, 1, 2 if label == "Compare" else 1)
            control.setStyleSheet("QPushButton {padding: 2px 4px;}")
            self.buttons[label] = control
        self.buttons["Compare"].setToolTip("Move this model beside the other main tabs")

    def resizeEvent(self, event):
        self.canvas.setGeometry(self.rect())
        self.palette_widget.place(self.palette_widget.position)

    def present(self, state, position, background, availability, theme, title):
        self.canvas.theme = theme
        self.canvas.show_title = title
        self.canvas.update()
        self.canvas.present(state, background)
        self.palette_widget.theme = theme
        self.palette_widget.place(position)
        self.palette_widget.update()
        self.buttons["Undo"].setEnabled(availability[0])
        self.buttons["Redo"].setEnabled(availability[1])

    def release(self):
        self.canvas.release()


class PartLabel(QStyledItemDelegate):
    """Keep full row data for tooltips and accessibility while the header is hidden."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        tree = self.parent()
        if tree.compact:
            option.text = option.text.replace("  ·  ", " ")
            if index.model().hasChildren(index):
                arrow = QStyle.SP_ArrowDown if tree.isExpanded(index) else QStyle.SP_ArrowRight
                icon = tree.style().standardIcon(arrow)
                if not option.icon.isNull():
                    # Material groups retain their swatch beside the disclosure arrow.
                    pixmap = QPixmap(22, 10)
                    pixmap.fill(Qt.transparent)
                    with QPainter(pixmap) as painter:
                        icon.paint(painter, 0, 0, 10, 10)
                        option.icon.paint(painter, 12, 0, 10, 10)
                    icon = QIcon(pixmap)
                    option.decorationSize = pixmap.size()
                option.icon = icon
                option.features |= option.ViewItemFeature.HasDecoration


class PartTree(QTreeWidget):
    """Keep the same rows and check states as the pane changes width."""
    compact = False

    def mousePressEvent(self, event):
        point = event.position().toPoint()
        if (self.compact and event.button() == Qt.LeftButton
                and 0 <= point.x() - self.columnViewportPosition(0) < 14):
            row = self.itemAt(point)
            if row and row.childCount():
                row.setExpanded(not row.isExpanded())
                return
        super().mousePressEvent(event)

    def set_compact(self, compact):
        if compact == self.compact:
            return
        self.compact = compact
        header = self.header()
        self.setHeaderHidden(compact)
        self.setTreePosition(0)
        header.moveSection(header.visualIndex(1), 0 if compact else 1)
        if compact:
            header.setMinimumSectionSize(0)
            header.setSectionResizeMode(1, QHeaderView.Fixed)
            self.setColumnWidth(1, self.style().pixelMetric(QStyle.PM_IndicatorWidth) + 6)
            self.setIndentation(0)
        else:
            header.setMinimumSectionSize(-1)
            header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
            self.resetIndentation()
        self.setIconSize(QSize(10, 10) if compact else QSize())
        self.setTextElideMode(Qt.ElideMiddle if compact else Qt.ElideRight)


class Parts(QWidget):
    def __init__(self, parent, command, open_tool, change_group):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.normal_margins = layout.contentsMargins()
        self.mode = QComboBox()
        self.mode.setObjectName("assembly.group")
        self.mode.addItems(["Assembly", "Materials"])
        self.mode.activated.connect(change_group)
        modes = QHBoxLayout()
        layout.addLayout(modes)
        modes.addWidget(self.mode, 1)
        extra = button(modes, "+", lambda: open_tool("extra"))
        extra.setObjectName("assembly.add-parts")
        extra.setFixedWidth(26)
        extra.setToolTip("Open another Parts tab for this model")
        self.tree = PartTree()
        self.tree.setObjectName("assembly.tree")
        self.tree.setItemDelegateForColumn(0, PartLabel(self.tree))
        self.tree.setHeaderLabels(["Part", "Visible"])
        self.tree.setStyleSheet("QTreeWidget::item {padding: 4px 0;}")
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.setSelectionMode(QAbstractItemView.NoSelection)
        self.tree.setAlternatingRowColors(True)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)

        def choose(row, col):
            if col == 0:
                command("select", row.data(0, Qt.UserRole))

        def toggle(row, col):
            if col == 1:
                action = "show" if row.checkState(1) == Qt.Checked else "hide"
                command(action, row.data(0, Qt.UserRole))

        def context_menu(point):
            row = self.tree.itemAt(point)
            menu = QMenu(self.tree)
            menu.setAttribute(Qt.WA_DeleteOnClose)
            if row is not None:
                targets = row.data(0, Qt.UserRole)
                menu.addAction("Isolate", lambda: command("isolate", targets))
            menu.addAction("Restore All", lambda: command("restore"))
            menu.popup(self.tree.viewport().mapToGlobal(point))

        self.tree.itemClicked.connect(choose)
        self.tree.itemActivated.connect(choose)
        self.tree.itemChanged.connect(toggle)
        self.tree.customContextMenuRequested.connect(context_menu)
        layout.addWidget(self.tree)
        self.rows = {}
        self.grouping = None
        self.displayed = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = event.size().width() < max(240, 13 * self.fontMetrics().height())
        if self.tree.compact == compact:
            return
        if compact:
            self.layout().setContentsMargins(2, 4, 2, 2)
        else:
            self.layout().setContentsMargins(self.normal_margins)
        self.tree.set_compact(compact)

    def populate(self, scene, grouping):
        self.tree.clear()
        self.rows.clear()
        self.grouping = grouping
        self.mode.setCurrentIndex(grouping)
        groups = scene.groups(grouping)
        duplicates = Counter(p.labels[-1] for p in scene.parts)
        seen = Counter()
        for part in scene.parts:
            name = part.labels[-1]
            seen[name] += 1
            label = f"{name}  ·  {seen[name]}" if duplicates[name] > 1 else name
            if grouping:
                keys = [(part.material,), (part.material, part.path)]
                labels = (part.material.name, label)
            else:
                keys = [part.path[:i] for i in range(1, len(part.path)+1)]
                labels = (*part.labels[:-1], label)
            parent = self.tree.invisibleRootItem()
            for key, label in zip(keys, labels):
                if key not in self.rows:
                    row = QTreeWidgetItem(parent, [label])
                    row.setData(0, Qt.UserRole, frozenset(groups[key]))
                    row.setToolTip(0, label + " · Double-click to expand or collapse")
                    row.setToolTip(1, "Toggle visibility of " + label)
                    if grouping or key == part.path:
                        swatch = QPixmap(12, 12)
                        swatch.fill(QColor(part.material.colour))
                        row.setIcon(0, QIcon(swatch))
                        row.setToolTip(0, label + " · " + part.material.name + " · " + "/".join(part.path))
                    self.rows[key] = row
                parent = self.rows[key]
        self.tree.expandAll()

    def present(self, state, grouping):
        displayed = (grouping, state.visibility, state.selected)
        if self.displayed == displayed:
            return
        self.displayed = displayed
        with QSignalBlocker(self.tree):
            if self.grouping != grouping:
                self.populate(state.scene, grouping)
            for row in self.rows.values():
                paths = row.data(0, Qt.UserRole)
                active = paths - state.visibility.hidden
                row.setCheckState(1, Qt.Checked if active == paths else
                                  Qt.PartiallyChecked if active else Qt.Unchecked)
                row.setSelected(paths <= state.selected)
                if paths == state.selected and row.childCount() == 0:
                    self.tree.scrollToItem(row)


    def release(self):
        pass
