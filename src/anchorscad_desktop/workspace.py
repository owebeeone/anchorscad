"""File lifetimes and per-model Gryth registrations for the Qt viewer."""
import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from glial import JSON, Scope, Store
from grip_core import Grok, create_atom_value_tap as atom
from gryth import ToolLink
from gryth_pyrolyze import Desktop, Navigation
from pyrolyze.magic_tabs import PaneGroup, Rejected
from pyrolyze_qt6.extensions import interactions as ui

from . import _assembly, _explorer, _settings
from .discovery import Document, discover
from .scene import Scene, load_scene, load_stl, split_build
from .selection import model_keys, select_model
from .view_state import AssemblyView, publish
from .mcp_control import ViewerMCP
from .history import Timeline, DocumentState
from .grips import CATALOG, REGISTRY, RELOAD_REPORT, RELOAD_STATUS, ViewTap
from .worker import PythonFailure, PythonWorker, interpreter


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


class ViewerDesk(Desktop):
    def __init__(self, directory):
        super().__init__(backend="qt6", grok=Grok(REGISTRY),
                         navigation=Navigation("AnchorSCAD", menu_only=True, overlay=True),
                         layout="main", lazy_panes={
                             "compare": lambda layout: PaneGroup((layout, "compare"), weights=(1, 1)),
                             "side": lambda layout: PaneGroup((layout, "side"), weights=(7, 3)),
                         })
        self.directory = directory or Path.home() / ".anchorscad" / "viewer"
        self.owns_grok = True  # The desk created this graph and closes it on shutdown.
        self.view_tap = ViewTap()
        self.files = {}
        self.catalog = atom(CATALOG, initial=())
        self.reload_status = atom(RELOAD_STATUS, initial={})
        self.reload_report = atom(RELOAD_REPORT, initial='')
        self.preferences = _assembly.BackgroundPreferences(self, Store(self.directory))
        self.mcp = ViewerMCP(self)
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
        return self.install_source(source, saved, index)

    def reload_notice(self, path, busy, text):
        notice = (busy, text)
        self.reload_status.set({**self.reload_status.get(), path: notice})

        def clear():
            if not self.stopping and self.reload_status.get().get(path) is notice:
                self.reload_status.set({k: v for k, v in self.reload_status.get().items() if k != path})

        if not busy and self.host is not None:
            ui.defer(5000, clear)

    def request_reload(self, path):
        if self.reload_status.get().get(path, (False, ""))[0]:
            return
        source = self.files[path]
        self.reload_notice(path, True, "Reloading " + path.name + "...")

        def run():
            if self.stopping or self.files.get(path) is not source:
                return
            self.manage("reload", path)

        # Let Gryth paint the busy state before the synchronous Python build.
        ui.defer(80, run)

    def reload_python(self, path):
        """A local Reload click authorizes one fresh run with this file's interpreter."""
        source = self.files[path]
        if source.worker is None:
            raise ValueError("Reload requires a Python source")
        self.timeline.flush()
        fresh = read_source(path, source.worker.python, trusted=True)
        # A removed model can still be referenced by undo. Keep the old catalog
        # with its original document and use normal file replacement in that case.
        if not source.loaded or source.choices.keys() - fresh.choices.keys():
            selected = fresh.choices.get(source.selected)
            return self.install_source(fresh, self.remembered(path), selected.index if selected else None)
        try:
            scenes = {key: fresh.scene(key) for key in source.loaded}
            self.timeline.replace_geometry(source, scenes)
        except BaseException:
            fresh.close()
            raise
        old = source.worker
        source.doc, source.choices, source.worker = fresh.doc, fresh.choices, fresh.worker
        old.close()
        self.remember_model(path, source.selected)
        self.refresh_models()

    def install_source(self, source, saved, index):
        path = source.doc.path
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
                                source=source, token=token, record=record)
            view.label = label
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
        if record is not None and record.views:
            self.sync_views(view)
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
        for child, registration in list(view.children.values()):
            self.retire_view(child, registration)
        view.children.clear()
        self.retire_view(view, reg)
        if not closing:
            self.timeline.unload(source, token)
            if source.selected != source.record.selected:
                self.remember_model(path, source.record.selected)
        self.refresh_models()
        if source.worker and not closing and source.worker.process.poll() is None:
            choice = source.choices[token]
            source.worker.request(drop=[choice.index, choice.example])

    def retire_view(self, view, reg):
        view.close()
        for tab in list(self.sessions.values()):
            if tab.tool_id in reg.plugin.tools and self.live(tab.id):
                self.close(tab.id)
        # Native mounts may still hold bindings until the next Qt turn.
        def release():
            if self.stopping:
                return
            if any(t.tool_id in reg.plugin.tools and not t.released for t in self.sessions.values()):
                ui.defer(50, release)
            else:
                asyncio.run(self.remove(reg))
        release()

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
            if path in self.reload_status.get():
                self.reload_status.set({k: v for k, v in self.reload_status.get().items() if k != path})
            if not replay and source.record is not None:
                self.timeline.remove(source)
            self.refresh_models()

    def sync_views(self, view):
        entry = view.source.loaded.get(view.token)
        if not entry or entry[0] is not view or self.stopping:
            return
        label = view.label
        wanted = {state.node_id for state in view.record.views}
        for key in list(view.children):
            if key not in wanted:
                self.retire_view(*view.children.pop(key))
        for state in view.record.views:
            if state.node_id in view.children:
                continue
            prefix = "anchorscad.v" + uuid4().hex
            child = AssemblyView(view.scene, self, self.directory,
                                 source=view.source, token=view.token, record=state, parent=view)
            try:
                reg = self.add(partial(_assembly.plugin, desk=self, view=child, prefix=prefix,
                                       label=label))
            except BaseException:
                child.close()
                raise
            view.children[state.node_id] = child, reg
            layout = self.workbench.presentation
            region = next((r.id for r in layout.regions if any(
                t.id == layout.active for t in r.tabs)), "main")
            result = self.open(ToolLink(prefix + ".viewport"), region=region)
            if isinstance(result, Rejected):
                self.retire_view(*view.children.pop(state.node_id))
                raise ValueError(f"Could not open a second view: {result}")
            self.workbench.split(result.tab_id, region=region, edge="right")

    def viewer_tab(self, view):
        if view.parent:
            tab = view.tab_id
        else:
            reg = view.source.loaded[view.token][1]
            tool = reg.plugin.key.name + ".viewport"
            tab = next((s.id for s in self.sessions.values() if s.tool_id == tool and self.live(s.id)), None)
        if tab is None or not self.live(tab):
            raise ValueError("Reopen the viewer tab first")
        return tab

    def float_view(self, view, detached):
        tab = self.viewer_tab(view)
        if bool(self._floating_host(tab)) != detached:
            result = self.workbench.detach(tab) if detached else self.dock(tab)
            if isinstance(result, Rejected):
                raise ValueError(f"Cannot move viewer: {result}")
        return self._floating_host(tab) is not None

    def arrange_views(self, views, layout):
        """Move existing tabs through public Gryth operations, splitting balanced subgroups."""
        if not views or len(set(map(id, views))) != len(views):
            raise ValueError("Select one or more distinct viewers")
        if layout not in ("columns", "rows", "grid", "tabs"):
            raise ValueError("Unknown layout")
        tabs = [self.viewer_tab(view) for view in views]
        if any(self._floating_host(tab) is not None for tab in tabs):
            raise ValueError("Dock the detached viewer before arranging it")
        bench = self.workbench

        def check(result):
            if isinstance(result, Rejected):
                raise ValueError(f"Layout change rejected: {result}")

        def region(tab):
            return next(r.id for r in bench.presentation.regions if any(t.id == tab for t in r.tabs))

        def divide(group, horizontal):
            if len(group) < 2:
                return
            middle = (len(group) + 1) // 2
            check(bench.split(group[middle], region=region(group[0]),
                              edge="right" if horizontal else "below"))
            next_axis = not horizontal if layout == "grid" else horizontal
            divide(group[:middle], next_axis)
            divide(group[middle:], next_axis)

        # Regroup first so repeated requests don't leave nested empty panes.
        for tab in tabs:
            check(bench.move(tab, region="main"))
        check(bench.select(tabs[0]))
        if layout != "tabs":
            divide(tabs, layout != "rows")
        return dict(layout=layout, views=[dict(view_id=str(v.record.node_id), region=region(t))
                                           for v, t in zip(views, tabs)])

    def compare(self, name):
        tab = next(t for t in self.sessions.values() if t.tool_id == name and self.live(t.id))
        return self.workbench.split(tab.id, region="main", edge="right")

    def set_theme_color(self, *args, **kwargs):
        result = super().set_theme_color(*args, **kwargs)
        if result:
            self.timeline.set_colors(self.appearance.get().color_overrides)
        return result

    def manage(self, action, path=None, token=None):
        try:
            self.timeline.flush()
            if action in ("undo", "redo"):
                return self.timeline.navigate(action)
            if action == "settings":
                return self.settings()
            if action == "request-reload":
                return self.request_reload(path)
            if action == "reload":
                def revisions():
                    return {key: self.timeline.geometry[view.record.geometry_id].revision
                            for key, (view, _) in self.files[path].loaded.items()}
                before = revisions()
                started = perf_counter()
                result = self.reload_python(path)
                elapsed = perf_counter() - started
                outcome = "geometry updated" if before != revisions() else "geometry unchanged"
                self.reload_notice(path, False, f"Reloaded in {elapsed:.2f} seconds  \u00b7  {outcome}")
                return result
            if action == "show":
                return self.show(path, token)
            if action == "unload":
                return self.unload(path, token)
            if action == "close":
                return self.close_file(path)
            if action == "open":
                if path is None:
                    path = ui.open_file("Open model", "Models (*.3mf *.stl *.py)")
                    if not path:
                        return
                path = Path(path).resolve()
                if path in self.files or path.suffix.lower() != ".py":
                    return self.load(path)
            previous = self.remembered(path).get("python")
            python = self.choose_python(path, previous, action == "change")
            if python is not None:
                return self.load(path, python=python, trusted=True, replace=action == "change")
        except (Exception, SystemExit) as exc:
            if action == "reload":
                self.reload_notice(path, False, "Reload failed - see Reload errors")
                from traceback import format_exc

                detail = exc.report if isinstance(exc, PythonFailure) else format_exc()
                self.reload_report.set(
                    f"Reload failed   {datetime.now():%Y-%m-%d %H:%M:%S}\n"
                    f"File: {path}\nPython: {self.remembered(path).get('python')}\n\n{detail}")
                result = self.open(ToolLink(_explorer.RELOAD_ERRORS), region="main")
                if not isinstance(result, Rejected):
                    return result
            ui.warning("Could not open model", f"{path}\n{exc}")

    def choose_python(self, path, previous, change):
        value = previous or str(interpreter())
        while True:
            if change:
                value = ui.prompt_text("Python environment", "Python executable or virtual environment folder", value)
                if value is None:
                    return None
            result = ui.confirm_open(
                "Trust Python code?", f"Open {path}?",
                f"This runs the file and its imports with your privileges. "
                f"Only open trusted code.\n\nPython: {value}", "Change Python...")
            if result != "alternate":
                return interpreter(value.strip().strip('"')) if result == "open" else None
            change = True

    def finish(self):
        self.mcp.close()
        if self.timeline:
            self.timeline.close()
        for source in self.files.values():
            source.close()
        self.preferences.save()
        for source in self.files.values():
            for view, _ in source.loaded.values():
                view.close()
