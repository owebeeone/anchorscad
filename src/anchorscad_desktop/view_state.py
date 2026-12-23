"""One logical assembly view. UI commands enter via GRIP and history returns via Gryth."""
from collections import Counter
from dataclasses import asdict, dataclass, replace
from math import cos, sin, isfinite, hypot
import os
from pathlib import Path

from glial import JSON, Scope, Store
from grip_core import create_atom_value_tap as atom
import numpy as np
from yidl_undoable import UndoRedoManager, managed, subscribe, undoable

from .scene import Scene

Instance = tuple[str, ...]


def legacy_orientation(a=.58, e=.57):
    """Convert the original azimuth/elevation to right, up and back rows."""
    return ((cos(a), sin(a), 0.0),
            (-sin(a)*sin(e), cos(a)*sin(e), cos(e)),
            (sin(a)*cos(e), -cos(a)*cos(e), sin(e)))


@dataclass(frozen=True)
class CameraState:
    target: tuple[float, float, float]
    span: float
    orientation: tuple[tuple[float, float, float], ...] = legacy_orientation()

    def basis(self):
        return np.asarray(self.orientation)

    def rotate(self, dx, dy):
        """Apply a screen-plane delta in pixels, with positive y pointing up."""
        distance = hypot(dx, dy)
        if not distance:
            return self
        x, y = -dy / distance, dx / distance
        angle = .009 * distance
        # Left multiplication rotates the projected object in current view space.
        skew = np.array([[0, 0, y], [0, 0, -x], [-y, x, 0]])
        rotation = np.eye(3) + sin(angle)*skew + (1-cos(angle))*(skew @ skew)
        rows = rotation @ self.basis()
        return replace(self, orientation=tuple(tuple(map(float, row)) for row in rows))

    def move(self, dx, dy, side, pan=False):
        """Convert Qt's downward y axis at the input boundary."""
        if not pan:
            return self.rotate(dx, -dy)
        shift = np.array([-dx, dy, 0]) @ self.basis() * self.span / max(1, side)
        return replace(self, target=tuple(map(float, self.target + shift)))

    def zoom(self, steps):
        return replace(self, span=max(1e-8, min(1e12, self.span * .82**steps)))


@dataclass(frozen=True)
class VisibilityState:
    hidden: frozenset[Instance]


@dataclass(frozen=True)
class PartsState:
    scene: Scene
    visibility: VisibilityState
    selected: frozenset[Instance]


@dataclass(frozen=True)
class ViewState:
    scene: Scene
    camera: CameraState
    visibility: VisibilityState
    selected: frozenset[Instance] = frozenset()


def fit(scene, hidden, previous=None):
    visible = [p.mesh.vertices for p in scene.parts if p.path not in hidden]
    if not visible:
        return previous
    lo = np.min([points.min(axis=0) for points in visible], axis=0)
    hi = np.max([points.max(axis=0) for points in visible], axis=0)
    centre = tuple(map(float, (lo + hi) / 2))
    span = max(float(np.linalg.norm(hi-lo))*1.12, 1e-6)
    return replace(previous, target=centre, span=span) if previous else CameraState(centre, span)


@undoable
class Camera:
    target: tuple[float, float, float] = managed()
    span: float = managed()
    orientation: tuple[tuple[float, float, float], ...] = managed()


@undoable
class ModelState:
    token: str = managed()
    geometry_id: str = managed()
    camera: Camera = managed()
    hidden: tuple[Instance, ...] = managed(default=())
    selected: tuple[Instance, ...] = managed(default=())


def create_model(manager, token, geometry_id, state):
    camera = Camera(transaction_manager=manager, **asdict(state.camera))
    return ModelState(transaction_manager=manager, token=token, geometry_id=geometry_id,
                      camera=camera, hidden=tuple(sorted(state.visibility.hidden)))


def pose(camera):
    return CameraState(camera.target, camera.span, camera.orientation)


def publish(tap, value):
    if tap.get() != value:
        tap.set(value)


def restore(scene, saved):
    hidden = {p.path for p in scene.parts if not p.printable}
    camera = fit(scene, hidden)
    if saved:
        if saved["revision"] == scene.revision:
            hidden = {tuple(k) for k in saved["hidden"]}
            values = saved["camera"]
            if "orientation" in values:
                orientation = tuple(map(tuple, values["orientation"]))
            else:
                orientation = legacy_orientation(values["azimuth"], values["elevation"])
            candidate = CameraState(tuple(values["target"]), values["span"], orientation)
            basis = candidate.basis()
            if (len(candidate.target) == 3 and candidate.span > 0 and
                    all(map(isfinite, (*candidate.target, candidate.span))) and
                    basis.shape == (3, 3) and np.allclose(basis @ basis.T, np.eye(3))
                    and np.linalg.det(basis) > 0):
                camera = candidate
        else:
            # Resource IDs and sibling order may have changed across exports.
            counts = Counter(p.labels for p in scene.parts)
            prior = {tuple(k) for k in saved["unique_hidden"]}
            hidden.update(p.path for p in scene.parts if counts[p.labels] == 1 and p.labels in prior)
            camera = fit(scene, hidden, camera)
    return ViewState(scene, camera, VisibilityState(frozenset(hidden)))


class AssemblyView:
    def __init__(self, scene, desk, directory=None, view_id="main", *, grip_name="anchorscad.view",
                 source=None, token="main", record=None):
        self.store = Store(directory or Path.home() / ".anchorscad" / "viewer")
        self.address = Scope("anchorscad.view.v1", os.path.normcase(str(scene.file)),
                             view_id, "assembly").address()
        self.paths = frozenset(p.path for p in scene.parts)
        self.closed = False
        self.timeline = getattr(desk, "timeline", None)
        self.scene = scene
        self.source = source
        self.token = token
        saved = self.store.read(self.address, JSON, None)
        tools = saved.get("tools") if isinstance(saved, dict) else None
        if not (isinstance(tools, list) and len(tools) == 3 and type(tools[2]) is bool
                and all(type(n) is int for n in tools[:2])):
            tools = (10, 42, False)
        if record is None:
            initial = restore(scene, saved)
        if self.timeline:
            self.history = self.timeline.manager
            if record is None:
                record = self.timeline.attach(source, token, initial)
        else:
            self.history = UndoRedoManager(notification_queue=desk.delivery.post)
            record = create_model(self.history, token, scene.revision, initial)
            self.history.initialize(record)
        self.record = record
        self.camera = record.camera

        def tap(name, value):
            return atom(desk.keys.key(grip_name + "." + name), initial=value)

        self.tools = tap("tools", tuple(tools))
        self.scene_tap = tap("scene", scene)
        self.camera_tap = tap("camera", pose(self.camera))
        self.visibility_tap = tap("visibility", VisibilityState(frozenset(record.hidden)))
        self.selection_tap = tap("selection", frozenset(record.selected))
        self.taps = self.scene_tap, self.camera_tap, self.visibility_tap, self.selection_tap, self.tools
        self.subscriptions = (subscribe(record, self.model_changed),
                              subscribe(self.camera, self.camera_changed))

    def projection(self):
        return ViewState(self.scene, self.camera_tap.get(), self.visibility_tap.get(),
                         self.selection_tap.get())

    def model_changed(self, event):
        if self.closed or not self.record.present or not event.current_present:
            return
        if "hidden" in event.changed_fields:
            publish(self.visibility_tap, VisibilityState(frozenset(self.record.hidden)))
        if "selected" in event.changed_fields:
            publish(self.selection_tap, frozenset(self.record.selected))
        self.focus_on_navigation(event)

    def camera_changed(self, event):
        if self.closed or not self.camera.present or not event.current_present:
            return
        if not self.timeline or not self.timeline.previewing(self):
            publish(self.camera_tap, pose(self.camera))
        self.focus_on_navigation(event)

    def focus_on_navigation(self, event):
        if self.timeline and event.operation in ("undo", "redo") and event.previous_present:
            self.timeline.focus(self)

    def set_camera(self, value):
        before = pose(self.camera)
        if value == before:
            return
        with self.history.begin():
            if before.target != value.target:
                self.camera.target = value.target
            if before.span != value.span:
                self.camera.span = value.span
            if before.orientation != value.orientation:
                self.camera.orientation = value.orientation

    def command(self, name, value=None):
        if self.closed or not self.record.present:
            return
        timeline = self.timeline
        if timeline:
            if name == "begin-drag":
                return timeline.begin(self, "drag")
            if name == "end-drag":
                return timeline.flush()
            if name == "wheel":
                timeline.begin(self, "wheel")
                name = "zoom"
            if name not in ("move", "zoom") or not timeline.previewing(self):
                timeline.flush()
        if name in ("undo", "redo"):
            return getattr(self.history, name)()
        record = self.record
        if name == "select":
            selected = tuple(sorted(self.paths.intersection(value)))
            if selected != record.selected:
                with self.history.begin():
                    record.selected = selected
            return
        if name in ("camera", "move", "zoom", "fit"):
            preview = timeline and timeline.previewing(self)
            camera = self.camera_tap.get() if preview else pose(self.camera)
            if name == "move":
                value = camera.move(*value)
            elif name == "zoom":
                value = camera.zoom(value)
            elif name == "fit":
                value = fit(self.scene, record.hidden, camera)
            if preview:
                publish(self.camera_tap, value)
            else:
                self.set_camera(value)
            return
        targets = set(record.selected) if value is None else self.paths.intersection(value)
        hidden = set(record.hidden)
        if name == "restore":
            hidden.clear()
        elif not targets:
            return
        elif name == "hide":
            hidden.update(targets)
        elif name == "show":
            hidden.difference_update(targets)
        elif name == "isolate":
            hidden = self.paths - targets
        else:
            raise ValueError(name)
        updated = tuple(sorted(hidden))
        if updated != record.hidden:
            with self.history.begin():
                record.hidden = updated

    def close(self):
        if self.closed:
            return
        self.closed = True
        for unsubscribe in self.subscriptions:
            unsubscribe()
        if self.record.present:
            camera = pose(self.camera.current)
            hidden = set(self.record.current.hidden)
        else:
            # An undo may already have removed the node before its UI detaches.
            camera = self.camera_tap.get()
            hidden = self.visibility_tap.get().hidden
        counts = Counter(p.labels for p in self.scene.parts)
        self.store.write(self.address, JSON, {
            "tools": list(self.tools.get()),
            "revision": self.scene.revision, "camera": asdict(camera),
            "hidden": [list(k) for k in sorted(hidden)],
            "unique_hidden": [list(p.labels) for p in self.scene.parts
                              if p.path in hidden and counts[p.labels] == 1],
        })
