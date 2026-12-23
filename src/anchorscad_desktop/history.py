"""One YIDL graph per desk. Native resources never enter the managed graph."""
from uuid import uuid4

from glial import JSON, Scope
from grip_core import create_atom_value_tap as atom
from PySide6.QtCore import QObject, QEvent, QTimer, Qt
from PySide6.QtWidgets import (QApplication, QLineEdit, QTextEdit, QPlainTextEdit,
                               QAbstractSpinBox, QDialog)
from yidl_undoable import UndoRedoManager, managed, subscribe, undoable

from .view_state import ModelState, create_model, pose, publish


@undoable
class DocumentState:
    source_id: str = managed()
    selected: str = managed()
    models: tuple[ModelState, ...] = managed(default=())


@undoable
class WorkspaceState:
    documents: tuple[DocumentState, ...] = managed(default=())
    colors: tuple[tuple[str, str, str], ...] = managed(default=())


class Timeline(QObject):
    def __init__(self, desk):
        super().__init__()
        self.desk = desk
        self.manager = UndoRedoManager(notification_queue=desk.delivery.post)
        self.default_limit = self.manager.max_undo_steps
        self.limit_address = Scope("anchorscad.preferences.v1", "desktop", "history", "limit").address()
        saved = desk.preferences.store.read(self.limit_address, JSON, {})
        if isinstance(saved, dict) and "steps" in saved:
            limit = saved["steps"]
            if limit is None or (type(limit) is int and limit >= 0):
                self.manager.max_undo_steps = limit
        self.root = None
        self.availability = atom(desk.keys.key("anchorscad.history"), initial=(False, False))
        self.sources = {}
        self.geometry = {}
        self.documents = {}
        self.closed = False
        self.ready = False
        self.gesture = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.flush)
        self.subscriptions = []

    def attach(self, source, token, state):
        """Register resources once. A new load gets a distinct lifetime ID."""
        self.flush()
        self.sources[source.id] = source
        geometry_id = uuid4().hex
        self.geometry[geometry_id] = state.scene

        def add():
            model = create_model(self.manager, token, geometry_id, state)
            doc = source.record
            if doc is None:
                doc = DocumentState(transaction_manager=self.manager, source_id=source.id,
                                    selected=token, models=(model,))
                if not self.ready:
                    return doc, model
                others = tuple(d for d in self.root.documents
                               if self.sources[d.source_id].doc.path != source.doc.path)
                self.root.documents = (*others, doc)
            else:
                doc.models = (*doc.models, model)
                doc.selected = token
            return doc, model

        if not self.ready:
            source.record, model = add()
            self.root = WorkspaceState(transaction_manager=self.manager, documents=(source.record,),
                                       colors=self.desk.appearance.get().color_overrides)
            self.manager.initialize(self.root)
            self.ready = True
            self.subscriptions = [self.manager.subscribe(self.history_changed),
                                  subscribe(self.root, self.workspace_changed)]
        else:
            with self.manager.begin():
                source.record, model = add()
        self.watch(source)
        return model

    def watch(self, source):
        if source.id not in self.documents:
            self.documents[source.id] = subscribe(
                source.record, lambda event: self.document_changed(source, event))

    def select(self, source, token):
        self.flush()
        if source.record.selected != token:
            with self.manager.begin():
                source.record.selected = token

    def unload(self, source, token):
        self.flush()
        doc = source.record
        with self.manager.begin():
            doc.models = tuple(m for m in doc.models if m.token != token)
            if doc.selected == token and doc.models:
                doc.selected = doc.models[-1].token

    def remove(self, source):
        self.flush()
        with self.manager.begin():
            self.root.documents = tuple(d for d in self.root.documents if d.source_id != source.id)

    def set_colors(self, colors):
        self.flush()
        if colors != self.root.colors:
            with self.manager.begin():
                self.root.colors = colors

    def previewing(self, view):
        return self.gesture is not None and self.gesture[0] is view

    def flush(self):
        if self.gesture:
            self.timer.stop()
            view, _ = self.gesture
            self.gesture = None
            if not view.closed and view.record.present:
                view.set_camera(view.camera_tap.get())

    def begin(self, view, kind):
        if self.gesture != (view, kind):
            self.flush()
            publish(view.camera_tap, pose(view.camera))
            self.gesture = (view, kind)
        if kind == "wheel":
            self.timer.start(220)

    def navigate(self, action):
        self.flush()
        getattr(self.manager, action)()

    def history_changed(self, event):
        if self.closed:
            return
        if event.operation == "rollback" and self.gesture:
            view, _ = self.gesture
            self.timer.stop()
            self.gesture = None
            if not view.closed and view.record.present:
                publish(view.camera_tap, pose(view.camera))
        self.refresh_availability()

    def refresh_availability(self):
        publish(self.availability, (self.manager.can_undo(), self.manager.can_redo()))

    def resize(self, limit):
        """Caller confirms any loss. Save before irreversibly trimming the live manager."""
        if self.closed or self.gesture or self.manager.active_transaction_for() is not None:
            raise RuntimeError("Finish the current edit before applying a history limit.")
        if limit is not None and (type(limit) is not int or limit < 0):
            raise ValueError("Expected a non-negative step count or unlimited history.")
        if limit == self.manager.max_undo_steps:
            return
        self.desk.preferences.store.write(self.limit_address, JSON, {"steps": limit})
        self.manager.max_undo_steps = limit
        self.refresh_availability()

    def workspace_changed(self, event):
        if self.closed:
            return
        if "colors" in event.changed_fields:
            self.desk.update_appearance(color_overrides=self.root.colors)
        if "documents" not in event.changed_fields:
            return
        wanted = {d.source_id for d in self.root.documents}
        for key in self.documents.keys() - wanted:
            self.documents.pop(key)()
        for path, source in list(self.desk.files.items()):
            if source.id not in wanted:
                self.desk.close_file(path, replay=True)
        for doc in self.root.documents:
            source = self.sources[doc.source_id]
            if self.desk.files.get(source.doc.path) is not source:
                self.desk.files[source.doc.path] = source
                self.watch(source)
                self.sync(source)

    def document_changed(self, source, event):
        if (self.closed or not source.record.present
                or self.desk.files.get(source.doc.path) is not source):
            return
        if event.operation != "commit" or source.selected != source.record.selected or (
                "models" in event.changed_fields and set(source.loaded) !=
                {m.token for m in source.record.models}):
            self.sync(source)

    def sync(self, source):
        """Reconcile just one document, using only previously built resources."""
        path = source.doc.path
        selected = source.record.selected
        models = {m.token: m for m in source.record.models}
        for token, (view, _) in list(source.loaded.items()):
            if token not in models or models[token].node_id != view.record.node_id:
                self.desk.unload(path, token, closing=True)
        for token, model in models.items():
            if token not in source.loaded:
                self.desk.show(path, token, self.geometry[model.geometry_id], record=model)
        if selected in source.loaded:
            self.focus(source.loaded[selected][0])
        self.desk.remember_model(path, selected)
        self.desk.refresh_models()

    def focus(self, view):
        if self.closed or view.closed:
            return
        from gryth import ToolLink
        entry = view.source.loaded.get(view.token)
        if entry and entry[0] is view:
            self.desk.open(ToolLink(entry[1].plugin.key.name + ".viewport"), region="main")

    def eventFilter(self, widget, event):
        if event.type() not in (QEvent.ShortcutOverride, QEvent.KeyPress):
            return False
        mods = event.modifiers()
        if mods not in (Qt.ControlModifier, Qt.ControlModifier | Qt.ShiftModifier):
            return False
        if event.key() not in (Qt.Key_Z, Qt.Key_Y):
            return False
        focus = QApplication.focusWidget() or widget
        if isinstance(focus, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)):
            return False
        if QApplication.activeModalWidget() or isinstance(focus.window(), QDialog):
            return False
        event.accept()
        if event.type() == QEvent.KeyPress:
            self.navigate("undo" if event.key() == Qt.Key_Z and mods == Qt.ControlModifier else "redo")
        return True

    def close(self):
        if self.closed:
            return
        self.flush()
        self.closed = True
        if QApplication.instance():
            QApplication.instance().removeEventFilter(self)
        self.timer.stop()
        for unsubscribe in (*self.subscriptions, *self.documents.values()):
            unsubscribe()
        self.documents.clear()
        self.sources.clear()
        self.geometry.clear()
