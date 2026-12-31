"""One logical assembly view. UI commands enter via GRIP and history returns via Gryth."""
from collections import Counter
from dataclasses import asdict, astuple, dataclass, replace
from math import cos, sin, isfinite, hypot
import os
from pathlib import Path
from typing import Literal

from glial import JSON, Scope, Store
import numpy as np
from yidl_undoable import UndoRedoManager, managed, subscribe, undoable

from .lighting import Lighting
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

    def rotate(self, dx, dy, pivot=None):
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
        # Keep the pivot at the same eye-space position, even after a pan.
        target = self.target
        if pivot is not None and pivot != self.target:
            offset = np.subtract(self.target, pivot) @ self.basis().T
            target = tuple(map(float, pivot + offset @ rows))
        return replace(self, target=target, orientation=tuple(tuple(map(float, row)) for row in rows))

    def move(self, dx, dy, side, pan=False, *, pivot=None):
        """Convert Qt's downward y axis at the input boundary."""
        if not pan:
            return self.rotate(dx, -dy, pivot)
        shift = np.array([-dx, dy, 0]) @ self.basis() * self.span / max(1, side)
        return replace(self, target=tuple(map(float, self.target + shift)))

    def zoom(self, steps, u=0., v=0.):
        span = max(1e-8, min(1e12, self.span * .82**steps))
        # The projection denominator is span (orthographic) or span - 0.8*z
        # (perspective). Translating parallel to the screen leaves z unchanged.
        shift = (self.span - span) * (np.array([u, v, 0.]) @ self.basis())
        return replace(self, span=span, target=tuple(map(float, self.target + shift)))


@dataclass(frozen=True)
class VisibilityState:
    hidden: frozenset[Instance]


@dataclass(frozen=True)
class PartsState:
    scene: Scene
    visibility: VisibilityState
    selected: frozenset[Instance]


DISPLAY_GROUPS = {
    "mesh": ("wireframe", "cull", "box", "normals"),
    "projection": ("perspective",),
    "axes": ("axes", "ticks", "labels", "dashed", "label_size"),
}


NORMALS_MODES = ("provided", "computed", "face")


@dataclass(frozen=True)
class Display:
    wireframe: bool | Literal["creases", "overlay"] = False
    cull: bool = False
    perspective: bool = False
    axes: bool = False
    ticks: bool = True
    labels: bool = True
    dashed: bool = True
    box: int = 0
    label_size: int = 9
    normals: str = "provided"
    lighting: Lighting = Lighting()

    def merge(self, source, groups):
        return replace(self, **{name: getattr(source, name) for group in groups
                                for name in DISPLAY_GROUPS[group]})

    def encode(self):
        return astuple(self)

    @property
    def labels_visible(self):
        return self.axes and self.ticks and self.labels

    @classmethod
    def decode(cls, values):
        if not isinstance(values, (tuple, list)) or len(values) not in (8, 9, 10, 11):
            return cls()
        if len(values) >= 9 and (type(values[8]) is not int or not 6 <= values[8] <= 32):
            return cls()
        if type(values[0]) is not bool and values[0] not in ("creases", "overlay"):
            return cls()
        if any(type(v) is not bool for v in values[1:7]) or type(values[7]) is not int or values[7] not in range(3):
            return cls()
        if len(values) >= 10 and values[9] not in NORMALS_MODES:
            return cls()
        if len(values) == 11:
            return cls(*values[:10], lighting=Lighting.decode(values[10]))
        return cls(*values)


@dataclass(frozen=True)
class ViewState:
    scene: Scene
    camera: CameraState
    visibility: VisibilityState
    selected: frozenset[Instance] = frozenset()
    display: Display = Display()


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
class ExtraViewState:
    number: int = managed()
    camera: Camera = managed()
    display: tuple = managed(default=())
    hidden: tuple[Instance, ...] = managed(default=())
    selected: tuple[Instance, ...] = managed(default=())


@undoable
class ModelState:
    token: str = managed()
    geometry_id: str = managed()
    views: tuple[ExtraViewState, ...] = managed(default=())
    share_selection: bool = managed(default=False)
    share_visibility: bool = managed(default=False)
    share_camera: bool = managed(default=False)
    camera: Camera = managed()
    display: tuple = managed(default=())
    hidden: tuple[Instance, ...] = managed(default=())
    selected: tuple[Instance, ...] = managed(default=())


def create_model(manager, token, geometry_id, state):
    camera = Camera(transaction_manager=manager, **asdict(state.camera))
    return ModelState(transaction_manager=manager, token=token, geometry_id=geometry_id,
                      camera=camera, display=state.display.encode(), hidden=tuple(sorted(state.visibility.hidden)))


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
    return ViewState(scene, camera, VisibilityState(frozenset(hidden)),
                     display=Display.decode(saved.get("display") if isinstance(saved, dict) else None))


class AssemblyView:
    def __init__(self, scene, desk, directory=None, view_id="main", *,
                 source=None, token="main", record=None, parent=None):
        self.store = Store(directory or Path.home() / ".anchorscad" / "viewer")
        self.address = Scope("anchorscad.view.v1", os.path.normcase(str(scene.file)),
                             view_id, "assembly").address()
        self.paths = frozenset(p.path for p in scene.parts)
        self.closed = False
        self.timeline = getattr(desk, "timeline", None)
        self.scene = scene
        self._orbit_bounds = None
        self.source = source
        self.token = token
        self.desk = desk
        self.parent = parent
        self.tab_id = None
        self.surface = None
        self.origins = {}  # New view id: the view it was opened from.
        self.children = {}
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
                record = self.timeline.attach(
                    source, token, initial, has_saved_display=isinstance(saved, dict) and "display" in saved)
        else:
            self.history = UndoRedoManager(notification_queue=desk.delivery.post)
            record = create_model(self.history, token, scene.revision, initial)
            self.history.initialize(record)
        self.record = record
        self.camera = record.camera

        # Standalone domain tests can also use a plain Gryth desk.
        from . import grips as g
        self.channel = g.ViewChannel(getattr(desk, "view_tap", None) or g.ViewTap())
        field = self.channel.field
        self.tools = field(g.TOOLS, tuple(tools) if parent is None else parent.tools.get())
        self.scene_tap = field(g.SCENE, scene)
        self.display_tap = field(g.DISPLAY, Display.decode(record.display))
        self.camera_tap = field(g.CAMERA, pose(self.camera))
        self.visibility_tap = field(g.VISIBILITY, VisibilityState(frozenset(record.hidden)))
        self.selection_tap = field(g.SELECTION, frozenset(record.selected))
        self.sharing = field(g.SHARING, self.sharing_state())
        self.taps = tuple(self.channel.fields.values())
        self.subscriptions = (subscribe(record, self.model_changed),
                              subscribe(self.camera, self.camera_changed))

    def sharing_state(self):
        root = (self.parent or self).record
        return bool(root.views), root.share_selection, root.share_visibility, root.share_camera

    def set_parts(self, field, value):
        root = (self.parent or self).record
        shared = root.share_selection if field == "selected" else root.share_visibility
        for target in (root, *root.views) if shared else (self.record,):
            if getattr(target, field) != value:
                setattr(target, field, value)

    def toggle_sharing(self, command):
        root = (self.parent or self).record
        with self.history.begin():
            if command == "share-camera":
                root.share_camera = not root.share_camera
                if root.share_camera:
                    self.write_camera(pose(self.camera))
            elif command == "share-selection":
                root.share_selection = not root.share_selection
                if root.share_selection:
                    self.set_parts("selected", self.record.selected)
            else:
                root.share_visibility = not root.share_visibility
                if root.share_visibility:
                    self.set_parts("hidden", self.record.hidden)

    def new_view(self):
        self.timeline.flush()
        root = self.parent or self
        with self.history.begin():
            camera = Camera(transaction_manager=self.history, **asdict(pose(self.camera)))
            number = max((v.number for v in root.record.views), default=1) + 1
            child = ExtraViewState(transaction_manager=self.history, number=number, camera=camera,
                                   display=self.record.display, hidden=self.record.hidden, selected=self.record.selected)
            root.origins[child.node_id] = self
            root.record.views = (*root.record.views, child)

    def release_view(self):
        # Tab cleanup also runs during undo, model unload and application shutdown.
        if (self.closed or self.timeline.closed or self.desk.stopping or not self.record.present
                or self.parent.closed or not self.parent.record.present
                or self.source.loaded.get(self.token, (None,))[0] is not self.parent):
            return
        self.timeline.flush()
        with self.history.begin():
            self.parent.record.views = tuple(v for v in self.parent.record.views
                                             if v.node_id != self.record.node_id)

    def projection(self):
        return ViewState(self.scene, self.camera_tap.get(), self.visibility_tap.get(),
                         self.selection_tap.get(), self.display_tap.get())

    def replace_geometry(self, key):
        """Preserve parts by unique label. Python region indices can change order."""
        old = self.timeline.geometry[self.record.geometry_id]
        new = self.timeline.geometry[key]
        counts = Counter(p.labels for p in old.parts)
        counts_new = Counter(p.labels for p in new.parts)
        prior = {p.labels: p.path for p in old.parts if counts[p.labels] == counts_new[p.labels] == 1}
        for record in (self.record, *self.record.views):
            record.hidden = tuple(sorted(p.path for p in new.parts
                                         if (prior[p.labels] in record.hidden if p.labels in prior else not p.printable)))
            record.selected = tuple(sorted(p.path for p in new.parts if prior.get(p.labels) in record.selected))
        self.record.geometry_id = key

    def model_changed(self, event):
        if self.closed or not self.record.present or not event.current_present:
            return
        if "geometry_id" in event.changed_fields:
            scene = self.timeline.geometry[self.record.geometry_id]
            for view in (self, *(child for child, _ in self.children.values())):
                view.scene = scene
                view.paths = frozenset(p.path for p in scene.parts)
                publish(view.scene_tap, scene)
        if "display" in event.changed_fields:
            # Queued notifications from an earlier setting must not overwrite
            # a newer slider preview before the history timer commits it.
            if not self.timeline or not self.timeline.previewing_light(self):
                publish(self.display_tap, Display.decode(self.record.display))
            if not self.timeline or not self.timeline.root.display_groups:
                self.focus_on_navigation(event)
        if "views" in event.changed_fields:
            self.desk.sync_views(self)
        if any(field in event.changed_fields for field in ("views", "share_selection", "share_visibility", "share_camera")):
            current = self.sharing_state()
            publish(self.sharing, current)
            for child, _ in self.children.values():
                publish(child.sharing, current)
        if "hidden" in event.changed_fields:
            publish(self.visibility_tap, VisibilityState(frozenset(self.record.hidden)))
        if "selected" in event.changed_fields:
            publish(self.selection_tap, frozenset(self.record.selected))
        _, selection, visibility, _ = self.sharing_state()
        if (("selected" in event.changed_fields and not selection)
                or ("hidden" in event.changed_fields and not visibility)):
            self.focus_on_navigation(event)

    def camera_changed(self, event):
        if self.closed or not self.camera.present or not event.current_present:
            return
        if not self.timeline or not any(self.timeline.previewing(v) for v in self.camera_views()):
            publish(self.camera_tap, pose(self.camera))
        if not (self.parent or self).record.share_camera:
            self.focus_on_navigation(event)

    def focus_on_navigation(self, event):
        if self.timeline and event.operation in ("undo", "redo") and event.previous_present:
            self.timeline.focus(self)

    def camera_views(self):
        root = self.parent or self
        if root.record.share_camera:
            yield root
            for child, _ in root.children.values():
                if not child.closed and child.record.present:
                    yield child
        else:
            yield self

    def orbit_pivot(self):
        # Reuse Fit's visible bounds across drag events until the model changes.
        hidden = self.record.hidden
        cached = self._orbit_bounds
        if cached is None or cached[0] is not self.scene or cached[1] != hidden:
            bounds = fit(self.scene, hidden)
            self._orbit_bounds = self.scene, hidden, bounds.target if bounds else None
        return self._orbit_bounds[2]

    def preview_camera(self, value):
        for view in self.camera_views():
            publish(view.camera_tap, value)

    def write_camera(self, value):
        root = (self.parent or self).record
        for record in (root, *root.views) if root.share_camera else (self.record,):
            camera = record.camera
            if camera.target != value.target:
                camera.target = value.target
            if camera.span != value.span:
                camera.span = value.span
            if camera.orientation != value.orientation:
                camera.orientation = value.orientation

    def set_camera(self, value):
        if value != pose(self.camera):
            with self.history.begin():
                self.write_camera(value)

    def command(self, name, value=None):
        if self.closed or not self.record.present:
            return
        timeline = self.timeline
        if timeline:
            if name == "lighting" and value[0] in ("brightness", "ambient", "intensity", "azimuth", "elevation"):
                return timeline.preview_light(self, *value)
            if name == "begin-drag":
                return timeline.begin(self, "drag")
            if name == "end-drag":
                return timeline.flush()
            if name == "wheel":
                timeline.begin(self, "wheel")
            if name not in ("move", "zoom", "wheel") or not timeline.previewing(self):
                timeline.flush()
        if name in ("undo", "redo"):
            return getattr(self.history, name)()
        record = self.record
        if name in ("share-selection", "share-visibility", "share-camera"):
            return self.toggle_sharing(name)
        if name == "share-display":
            return timeline.toggle_display_group(record, value)
        if name == "set-display":
            if not isinstance(value, Display):
                raise TypeError("Expected Display settings")
            if value != Display.decode(record.display):
                with self.history.begin():
                    record.display = value.encode()
                    if timeline:
                        timeline.apply_display(record, timeline.root.display_groups, edited=True)
            return
        if name == "lighting":
            display = Display.decode(record.display)
            return self.command("set-display", replace(display, lighting=display.lighting.edit(*value)))
        if name == "display":
            options = vars(Display.decode(record.display)).copy()
            if value in ("larger", "smaller"):
                updated = options["label_size"] + (1 if value == "larger" else -1)
                if not 6 <= updated <= 32:
                    return
                options["label_size"] = updated
            elif value == "wireframe":
                options[value] = {False: True, True: "creases", "creases": "overlay", "overlay": False}[options[value]]
            elif value == "box":
                options["box"] = (options["box"] + 1) % 3
            elif value == "normals":
                mode = NORMALS_MODES.index(options["normals"])
                options["normals"] = NORMALS_MODES[(mode + 1) % len(NORMALS_MODES)]
            elif type(options.get(value)) is bool:
                options[value] = not options[value]
            else:
                raise ValueError("Unknown display option")
            return self.command("set-display", Display(**options))
        if name in ("select", "pick"):
            paths = self.paths.intersection(value)
            if name == "pick" and len(paths) == 1 and paths.issubset(record.selected):
                paths = set(record.selected) - paths
            selected = tuple(sorted(paths))
            if selected != record.selected:
                with self.history.begin():
                    self.set_parts("selected", selected)
            return
        if name == "wheel":
            name = "zoom"
        if name in ("camera", "move", "zoom", "fit"):
            preview = timeline and timeline.previewing(self)
            camera = self.camera_tap.get() if preview else pose(self.camera)
            if name == "move":
                value = camera.move(*value, pivot=self.orbit_pivot())
            elif name == "zoom":
                value = camera.zoom(*value) if isinstance(value, tuple) else camera.zoom(value)
            elif name == "fit":
                value = fit(self.scene, record.hidden, camera)
            if preview:
                self.preview_camera(value)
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
                self.set_parts("hidden", updated)

    def close(self):
        if self.closed:
            return
        self.closed = True
        for unsubscribe in self.subscriptions:
            unsubscribe()
        if self.parent is not None:
            return
        for child, _ in self.children.values():
            child.close()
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
            "display": list(self.record.current.display) if self.record.present else list(self.display_tap.get().encode()),
            "revision": self.scene.revision, "camera": asdict(camera),
            "hidden": [list(k) for k in sorted(hidden)],
            "unique_hidden": [list(p.labels) for p in self.scene.parts
                              if p.path in hidden and counts[p.labels] == 1],
        })
