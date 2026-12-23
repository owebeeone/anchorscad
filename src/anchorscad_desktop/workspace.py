"""File lifetimes and per-model Gryth registrations for the Qt viewer."""
import asyncio
from dataclasses import dataclass, field
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

from glial import JSON, Scope, Store
from grip_core import create_atom_value_tap as atom
from gryth import ToolLink
from gryth_pyrolyze import Desktop, Navigation
from pyrolyze.magic_tabs import PaneGroup, Rejected
from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox, QWidget

from . import _assembly, _explorer, _settings
from .discovery import Document, discover
from .scene import Scene, load_scene, load_stl, split_build
from .selection import model_keys, select_model
from .view_state import AssemblyView, publish
from .history import Timeline, DocumentState
from .worker import PythonWorker, interpreter


@dataclass(frozen=True)
class Choice:
    label: str
    index: int | None = None
    example: str | None = None
    mesh: Scene | None = None


@dataclass(eq=False)
class Source:
    doc: Document
    choices: dict[str, Choice]
    worker: PythonWorker | None = None
    loaded: dict = field(default_factory=dict)
    selected: str | None = None
    id: str = field(default_factory=lambda: uuid4().hex)
    record: DocumentState | None = None

    def scene(self, token):
        choice = self.choices[token]
        if choice.mesh:
            return choice.mesh
        if self.worker.process.poll() is not None:
            raise ValueError("This restored Python file is offline. Close and reopen it to trust new builds.")
        return self.worker.scene(choice.index, choice.example)

    def close(self):
        if self.worker:
            self.worker.close()


def read_source(path, python=None, *, trusted=False):
    if path.suffix.lower() == ".py":
        worker = PythonWorker(path, python, trust_python=trusted)
        doc = worker.doc
        choices = {}
        for index, (model, key) in enumerate(zip(doc.models, model_keys(doc))):
            for example in model.examples or (None,):
                label = model.name if example is None else f"{model.name} / {example}"
                if key.rsplit(":", 1)[1] != "1":
                    label += " #" + key.rsplit(":", 1)[1]
                choices[json.dumps([key, example])] = Choice(label, index, example)
        return Source(doc, choices, worker)
    doc = discover(path)
    scenes = split_build(load_scene(path)) if doc.kind == "3MF" else {"main": load_stl(path)}
    return Source(doc, {k: Choice(path.stem if len(scenes) == 1 else f"{i}. {s.name}", mesh=s)
                        for i, (k, s) in enumerate(scenes.items(), 1)})


def address(path):
    return Scope("anchorscad.source.v1", os.path.normcase(str(path)), "viewer", "selection").address()


class ModelDrops(QObject):
    """Handle external file copies on this desk, leaving Gryth tab drags alone."""

    def __init__(self, desk, root):
        super().__init__()
        self.desk = desk
        self.root = root
        for window in root.windows:
            window.setAcceptDrops(True)

    def owns(self, window):
        # Torn-out tabs live in child windows outside the main Qt root.
        return window in self.root.windows or any(
            caption.window() is window for caption in self.desk.host.captions.values())

    def eventFilter(self, widget, event):
        kind = event.type()
        if kind == QEvent.Show and isinstance(widget, QWidget) and widget.isWindow():
            if self.owns(widget):
                widget.setAcceptDrops(True)
        if kind not in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop):
            return False
        if (not isinstance(widget, QWidget) or not self.owns(widget.window())
                or not event.possibleActions() & Qt.CopyAction or not event.mimeData().hasUrls()):
            return False
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        models = [p for p in paths if p.suffix.lower() in (".3mf", ".stl", ".py")]
        if not models:
            return False
        event.setDropAction(Qt.CopyAction)
        event.accept()
        if kind == QEvent.Drop:
            # Finish the native drag before showing dialogs or mounting tabs.
            self.desk.delivery.post(partial(self.open_files, tuple(dict.fromkeys(models))))
        return True

    def open_files(self, paths):
        for path in paths:
            if self.desk.stopping:
                break
            self.desk.manage("open", path)


class ViewerDesk(Desktop):
    def __init__(self, directory):
        super().__init__(backend="qt6", navigation=Navigation("AnchorSCAD", menu_only=True, overlay=True),
                         layout="main", lazy_panes={
                             "compare": lambda layout: PaneGroup((layout, "compare"), weights=(1, 1)),
                             "side": lambda layout: PaneGroup((layout, "side"), weights=(7, 3)),
                         })
        self.directory = directory or Path.home() / ".anchorscad" / "viewer"
        self.files = {}
        self.catalog = atom(self.keys.key("anchorscad.catalog"), initial=())
        self.preferences = _assembly.BackgroundPreferences(self, Store(self.directory))
        self.timeline = Timeline(self)
        self.add(partial(_explorer.plugin, desk=self, preferences=self.preferences))
        self.add(partial(_settings.plugin, timeline=self.timeline, preferences=self.preferences))

    def open(self, link, *, region=None, _wired=False, extra=False):
        """All native menu, tab and toolbar routes share this focus policy."""
        name = "gryth.settings" if link.tool_id == "settings" else link.tool_id
        if not extra and not _wired and not link.params and link.version == 1:
            for session in self.sessions.values():
                if session.tool_id == name and self.live(session.id):
                    return self.focus(session.id)
        result = super().open(link, region=region, _wired=_wired)
        if name.endswith(".viewport") and not isinstance(result, Rejected) and self.host is not None:
            # Opening selects the tab, but a drop can leave keyboard focus in another pane.
            self.host.request_focus(self.sessions[result.tab_id], self._floating_host(result.tab_id))
        return result

    def refresh_models(self):
        publish(self.catalog, tuple(
            (path, src.worker.python if src.worker else None,
             tuple((key, choice.label, key in src.loaded) for key, choice in src.choices.items()))
            for path, src in self.files.items()))

    def remembered(self, path):
        value = self.preferences.store.read(address(path), JSON, {})
        return value if isinstance(value, dict) else {}

    def load(self, path, index=None, *, python=None, trusted=False, replace=False):
        path = Path(path).resolve()
        if path in self.files and not replace:
            current = self.files[path]
            if not current.worker or python is None or current.worker.python == interpreter(python):
                return self.show(path, current.selected)
        saved = self.remembered(path)
        source = read_source(path, python or saved.get("python"), trusted=trusted)
        try:
            token = saved.get("model")
            if source.worker:
                index = asyncio.run(select_model(source.doc, index, self.directory))
                if token not in source.choices or source.choices[token].index != index:
                    matches = [k for k, c in source.choices.items() if c.index == index]
                    if not matches:
                        raise ValueError("This shape has no renderable examples")
                    token = next((k for k in matches if source.choices[k].example == "default"),
                                 matches[0])
            elif index is not None:
                if not 0 <= index < len(source.choices):
                    raise ValueError("Model index out of range")
                token = list(source.choices)[index]
            elif token not in source.choices:
                token = next(iter(source.choices))
            # Validate before replacing a working session or publishing a new file.
            scene = source.scene(token)
        except BaseException:
            source.close()
            raise
        if path in self.files:
            self.timeline.flush()
            self.close_file(path, replay=True)
        self.files[path] = source
        try:
            return self.show(path, token, scene)
        except BaseException:
            self.close_file(path)
            raise

    def show(self, path, token, scene=None, *, record=None):
        source = self.files[path]
        choice = source.choices[token]
        python = str(source.worker.python) if source.worker else None
        if token not in source.loaded:
            scene = scene or source.scene(token)
            identity = json.dumps([os.path.normcase(str(path)), python, token])
            key = sha256(identity.encode()).hexdigest()
            prefix = "anchorscad.m" + key
            if self.keys.plugin(prefix) in self.plugins:
                # A recently closed native surface may still be releasing its binding.
                prefix += "_" + uuid4().hex
            label = choice.label if token == "main" or choice.label == path.stem else f"{path.stem} / {choice.label}"
            if any(other != path and other.stem == path.stem for other in self.files):
                label = f"{path.parent.name} / {label}"
            view = AssemblyView(scene, self, self.directory, "main" if token == "main" else key,
                                grip_name=prefix + ".view", source=source, token=token, record=record)
            try:
                reg = self.add(partial(_assembly.plugin, desk=self, view=view,
                                       prefix=prefix, label=label))
            except BaseException:
                view.close()
                raise
            source.loaded[token] = (view, reg)
        view, reg = source.loaded[token]
        region = "main"
        result = self.open(ToolLink(reg.plugin.key.name + ".viewport"), region=region)
        if isinstance(result, Rejected):
            raise ValueError(f"Could not open {choice.label}: {result}")
        if record is None:
            self.timeline.select(source, token)
            self.remember_model(path, token)
        self.refresh_models()
        return result

    def remember_model(self, path, token):
        source = self.files[path]
        choice = source.choices[token]
        python = str(source.worker.python) if source.worker else None
        if choice.index is not None:
            asyncio.run(select_model(source.doc, choice.index, self.directory))
        source.selected = token
        self.preferences.store.write(address(path), JSON, dict(model=token, python=python))

    def unload(self, path, token, *, closing=False):
        source = self.files[path]
        if not closing:
            self.timeline.flush()
        view, reg = source.loaded.pop(token)
        for tab in list(self.sessions.values()):
            if tab.tool_id in reg.plugin.tools and self.live(tab.id):
                self.close(tab.id)
        view.close()
        # Native mounts may still hold bindings until the next Qt turn.
        def release():
            if self.stopping:
                return
            if any(t.tool_id in reg.plugin.tools and not t.released for t in self.sessions.values()):
                QTimer.singleShot(50, release)
            else:
                asyncio.run(self.remove(reg))
        release()
        if not closing:
            self.timeline.unload(source, token)
            if source.selected != source.record.selected:
                self.remember_model(path, source.record.selected)
        self.refresh_models()
        if source.worker and not closing and source.worker.process.poll() is None:
            choice = source.choices[token]
            source.worker.request(drop=[choice.index, choice.example])

    def close_file(self, path, *, replay=False):
        source = self.files[path]
        if not replay:
            self.timeline.flush()
        try:
            for token in list(source.loaded):
                self.unload(path, token, closing=True)
        finally:
            source.close()
            del self.files[path]
            if not replay and source.record is not None:
                self.timeline.remove(source)
            self.refresh_models()

    def compare(self, name):
        tab = next(t for t in self.sessions.values() if t.tool_id == name and self.live(t.id))
        return self.workbench.split(tab.id, region="main", edge="right")

    def set_theme_color(self, *args, **kwargs):
        result = super().set_theme_color(*args, **kwargs)
        if result:
            self.timeline.set_colors(self.appearance.get().color_overrides)
        return result

    def manage(self, action, path=None, token=None):
        parent = QApplication.activeWindow()
        try:
            self.timeline.flush()
            if action in ("undo", "redo"):
                return self.timeline.navigate(action)
            if action == "settings":
                return self.settings()
            if action == "show":
                return self.show(path, token)
            if action == "unload":
                return self.unload(path, token)
            if action == "close":
                return self.close_file(path)
            if action == "open":
                if path is None:
                    path, _ = QFileDialog.getOpenFileName(
                        parent, "Open model", "", "Models (*.3mf *.stl *.py)")
                    if not path:
                        return
                path = Path(path).resolve()
                if path in self.files or path.suffix.lower() != ".py":
                    return self.load(path)
            previous = self.remembered(path).get("python")
            python = self.choose_python(parent, path, previous, action == "change")
            if python is not None:
                return self.load(path, python=python, trusted=True, replace=action == "change")
        except (Exception, SystemExit) as exc:
            QMessageBox.warning(parent, "Could not open model", f"{path}\n{exc}")

    def choose_python(self, parent, path, previous, change):
        value = previous or str(interpreter())
        while True:
            if change:
                value, ok = QInputDialog.getText(parent, "Python environment",
                    "Python executable or virtual environment folder", text=value)
                if not ok:
                    return None
            box = QMessageBox(parent)
            box.setWindowTitle("Trust Python code?")
            box.setTextFormat(Qt.PlainText)
            box.setText(f"Open {path}?")
            box.setInformativeText(f"This runs the file and its imports with your privileges. "
                                   f"Only open trusted code.\n\nPython: {value}")
            box.setStandardButtons(QMessageBox.Open | QMessageBox.Cancel)
            box.setDefaultButton(QMessageBox.Cancel)
            edit = box.addButton("Change Python...", QMessageBox.ActionRole)
            result = box.exec()
            if box.clickedButton() is edit:
                change = True
                continue
            return interpreter(value.strip().strip('"')) if result == QMessageBox.Open else None

    def finish(self):
        if self.timeline:
            self.timeline.close()
        for source in self.files.values():
            source.close()
        self.preferences.save()
        for source in self.files.values():
            for view, _ in source.loaded.values():
                view.close()
