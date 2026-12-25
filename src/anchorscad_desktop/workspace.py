"""File lifetimes and per-model Gryth registrations for the Qt viewer."""
import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from uuid import uuid4

from glial import JSON, Store
from grip_core import Grok, create_atom_value_tap as atom
from gryth import ToolLink
from gryth_pyrolyze import Desktop, Navigation
from pyrolyze.magic_tabs import PaneGroup, Rejected
from pyrolyze_qt6.extensions import interactions as ui

from . import _assembly, _explorer, _loading, _settings
from .discovery import Document, discover
from .scene import Scene, load_scene, load_stl, split_build
from .selection import address, model_keys, remembered, select_model, state_directory
from .view_state import AssemblyView, publish
from .history import Timeline, DocumentState
from .grips import CATALOG, REGISTRY, LOADING, RELOAD_REPORT, RELOAD_STATUS, ViewTap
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

    def pick(self, index, token=None):
        """Return the choice for a model, keeping ``token`` when it is one of its examples."""
        if token not in self.choices or self.choices[token].index != index:
            matches = [k for k, c in self.choices.items() if c.index == index]
            if not matches:
                raise ValueError("This shape has no renderable examples")
            token = next((k for k in matches if self.choices[k].example == "default"), matches[0])
        return token

    def close(self):
        if self.worker:
            self.worker.close()


def python_source(worker):
    doc = worker.doc
    choices = {}
    for index, (model, key) in enumerate(zip(doc.models, model_keys(doc))):
        for example in model.examples or (None,):
            label = model.name if example is None else f"{model.name} / {example}"
            if key.rsplit(":", 1)[1] != "1":
                label += " #" + key.rsplit(":", 1)[1]
            choices[json.dumps([key, example])] = Choice(label, index, example)
    return Source(doc, choices, worker)


def first_build(worker, *, index, saved):
    """Build the model that will probably open. Runs on a thread, so it only reads."""
    worker.connect()
    source = python_source(worker)
    token = saved.get("model")
    if index is None:
        index = source.choices[token].index if token in source.choices else source.doc.default_index
    if not 0 <= index < len(source.doc.models):
        return source, None  # Installing the source reports this.
    token = source.pick(index, token)
    return source, (token, source.scene(token))


def rebuild(worker, *, tokens, previous=None):
    """Build a snapshot of the open models without reading live UI state."""
    if previous is None:
        worker.connect()
        source, ready = python_source(worker), {}
    else:
        source, ready = previous
    for token in tokens:
        if token in source.choices and token not in ready:
            ready[token] = source.scene(token)
    return source, ready


def read_source(path, python=None, *, trusted=False):
    if path.suffix.lower() == ".py":
        return python_source(PythonWorker(path, python, trust_python=trusted))
    doc = discover(path)
    scenes = split_build(load_scene(path)) if doc.kind == "3MF" else {"main": load_stl(path)}
    return Source(doc, {k: Choice(path.stem if len(scenes) == 1 else f"{i}. {s.name}", mesh=s)
                        for i, (k, s) in enumerate(scenes.items(), 1)})


try:
    from ._anchor_icon import anchor_icon
except ImportError:  # Older PyRolyze versions have no window icons.
    anchor_icon = None


class ViewerDesk(Desktop):
    def __init__(self, directory, *, mcp=None):
        super().__init__(backend="qt6", grok=Grok(REGISTRY), mcp=mcp, status_view=_loading.loading_status,
                         navigation=Navigation("AnchorSCAD", menu_only=True, overlay=True),
                         layout="main", lazy_panes={
                             "compare": lambda layout: PaneGroup((layout, "compare"), weights=(1, 1)),
                             "side": lambda layout: PaneGroup((layout, "side"), weights=(7, 3)),
                         })
        self.window_icon = anchor_icon
        self.directory = state_directory(directory)
        self.owns_grok = True  # The desk created this graph and closes it on shutdown.
        self.view_tap = ViewTap()
        self.files = {}
        self.catalog = atom(CATALOG, initial=())
        self.reload_status = atom(RELOAD_STATUS, initial={})
        self.reload_report = atom(RELOAD_REPORT, initial='')
        self.loading = None
        self.reloads = {}
        self.loading_status = atom(LOADING, initial=None)
        self.retry = None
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
        return remembered(self.preferences.store, path)

    def begin(self, path, index=None, *, python=None, worker=None):
        """Open a trusted Python file without waiting for its model.

        ``worker`` is one already started for this file. The desk closes it.
        """
        saved = self.remembered(path)
        if worker is None:
            worker = PythonWorker(path, python or saved.get("python"), trust_python=True, wait=False)
        self.cancel_loading()
        self.retry = partial(self.begin, path, index, python=python)
        self.loading_status.set((f"Loading {path.name}\u2026", ""))
        self.loading = _loading.Build(
            worker, partial(first_build, index=index, saved=saved),
            lambda *result: self.delivery.post(partial(self.finish_loading, path, index, saved, *result)))

    def finish_loading(self, path, index, saved, build, result, error):
        if build is not self.loading:
            return  # Cancelling a build also closes its worker.
        self.loading = None
        try:
            if error is not None:
                raise error
            source, built = result
            if path in self.files:
                source.close()  # Opened again by hand in the meantime.
                self.show(path, self.files[path].selected)
            else:
                self.install_source(source, saved, index, built)
        except (Exception, SystemExit) as exc:
            build.worker.close()
            detail = f"{exc}\n\n{exc.report}" if isinstance(exc, PythonFailure) else str(exc)
            self.loading_status.set((f"Could not open {path.name}", detail))
            print(f"Could not open {path}: {exc}", file=sys.stderr)
        else:
            self.retry = None
            self.loading_status.set(None)

    def cancel_loading(self):
        build, self.loading = self.loading, None
        if build is not None:
            build.cancel()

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
        if source.worker is None:
            return self.manage("reload", path)  # Reports why it can't reload.
        self.reload_notice(path, True, "Reloading " + path.name + "...")
        started = perf_counter()
        # A local Reload click authorizes one fresh run with this file's interpreter.
        worker = PythonWorker(path, source.worker.python, trust_python=True, wait=False)
        self.start_reload(path, started, worker, tuple(source.loaded))

    def start_reload(self, path, started, worker, tokens, previous=None):
        try:
            self.reloads[path] = _loading.Build(
                worker, partial(rebuild, tokens=tokens, previous=previous),
                lambda *result: self.delivery.post(partial(self.finish_reload, path, started, *result)))
        except Exception:
            worker.close()
            raise

    def finish_reload(self, path, started, build, result, error):
        if self.reloads.get(path) is not build:
            return  # Cancelling a build also closes its worker.
        del self.reloads[path]
        if error is not None:
            build.worker.close()
        self.manage("reload", path, reload=(started, result, error))

    def cancel_reload(self, path):
        build = self.reloads.pop(path, None)
        if build is not None:
            build.cancel()
            self.reload_status.set({k: v for k, v in self.reload_status.get().items() if k != path})

    def reload_python(self, path, built=None):
        """Replace a file's models. ``built`` is what ``rebuild`` returned, if it already ran."""
        source = self.files[path]
        if source.worker is None:
            raise ValueError("Reload requires a Python source")
        self.timeline.flush()
        fresh, ready = built or (read_source(path, source.worker.python, trusted=True), {})
        # A removed model can still be referenced by undo. Keep the old catalog
        # with its original document and use normal file replacement in that case.
        if not source.loaded or source.choices.keys() - fresh.choices.keys():
            selected = fresh.choices.get(source.selected)
            return self.install_source(fresh, self.remembered(path), selected.index if selected else None,
                                       reload_scenes=ready if built else None)
        try:
            scenes = {key: ready[key] if built else fresh.scene(key) for key in source.loaded}
            self.timeline.replace_geometry(source, scenes)
        except BaseException:
            fresh.close()
            raise
        old = source.worker
        source.doc, source.choices, source.worker = fresh.doc, fresh.choices, fresh.worker
        old.close()
        self.remember_model(path, source.selected)
        self.refresh_models()

    def install_source(self, source, saved, index, built=None, *, reload_scenes=None):
        """``built`` is a (token, scene) pair that a thread already prepared."""
        path = source.doc.path
        try:
            token = saved.get("model")
            if source.worker:
                index = asyncio.run(select_model(source.doc, index, self.directory))
                token = source.pick(index, token)
            elif index is not None:
                if not 0 <= index < len(source.choices):
                    raise ValueError("Model index out of range")
                token = list(source.choices)[index]
            elif token not in source.choices:
                token = next(iter(source.choices))
            # Validate before replacing a working session or publishing a new file.
            if reload_scenes is not None:
                scene = reload_scenes[token]
            else:
                scene = built[1] if built and built[0] == token else source.scene(token)
        except BaseException:
            source.close()
            raise
        if path in self.files:
            self.timeline.flush()
            self.close_file(path, replay=True)
        self.files[path] = source
        try:
            result = self.show(path, token, scene)
        except BaseException:
            self.close_file(path)
            raise
        if self.loading is None:
            self.loading_status.set(None)  # Drop the error from an earlier failed start.
        return result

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
        self.cancel_reload(path)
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
            region, edge = self.split_target(view.origins.pop(state.node_id, view), view)
            result = self.open(ToolLink(prefix + ".viewport"), region=region)
            if isinstance(result, Rejected):
                self.retire_view(*view.children.pop(state.node_id))
                raise ValueError(f"Could not open a second view: {result}")
            if edge:
                self.workbench.split(result.tab_id, region=region, edge=edge)

    def split_target(self, *views):
        """Choose the pane of the first open viewer, and the edge that gives the squarest halves.

        The active tab can be a settings or Parts panel, so it does not say which viewer is in use.
        """
        layout = self.workbench.presentation
        for view in views:
            try:
                tab = self.viewer_tab(view)
            except (ValueError, KeyError):
                continue
            for region in layout.regions:
                if any(t.id == tab for t in region.tabs):
                    widget = view.surface and view.surface.widget
                    tall = widget is not None and widget.height() > widget.width()
                    return region.id, "below" if tall else "right"
            # A floating window cannot be split, so use the pane it came from.
            home = next((f.home for f in layout.floating if f.tab.id == tab), None)
            for region in layout.regions:
                if region.id == home:
                    return home, "right" if region.tabs else None
        return "main", "right" if any(r.id == "main" and r.tabs for r in layout.regions) else None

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

    def manage(self, action, path=None, token=None, *, reload=None):
        try:
            self.timeline.flush()
            if action in ("undo", "redo"):
                return self.timeline.navigate(action)
            if action == "retry":
                return self.retry() if self.retry and not self.loading else None
            if action == "settings":
                return self.settings()
            if action == "request-reload":
                return self.request_reload(path)
            if action == "reload":
                def revisions():
                    return {key: self.timeline.geometry[view.record.geometry_id].revision
                            for key, (view, _) in self.files[path].loaded.items()}
                before = revisions()
                started, built, error = reload or (perf_counter(), None, None)
                if error is not None:
                    raise error
                if built is not None:
                    # A model may have opened during the build, or the selected
                    # example may have disappeared from the new Python file.
                    fresh, ready = built
                    source = self.files[path]
                    try:
                        if not source.loaded or source.choices.keys() - fresh.choices.keys():
                            selected = fresh.choices.get(source.selected)
                            index = asyncio.run(select_model(fresh.doc, selected.index if selected else None,
                                                             self.directory))
                            needed = (fresh.pick(index, self.remembered(path).get("model")),)
                        else:
                            needed = tuple(source.loaded)
                    except Exception:
                        fresh.close()
                        raise
                    if any(token not in ready for token in needed):
                        return self.start_reload(path, started, fresh.worker, needed, built)
                result = self.reload_python(path, built)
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
            if action in ("reload", "request-reload"):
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
        self.cancel_loading()
        for path in list(self.reloads):
            self.cancel_reload(path)
        if self.timeline:
            self.timeline.close()
        for source in self.files.values():
            source.close()
        self.preferences.save()
        for source in self.files.values():
            for view, _ in source.loaded.values():
                view.close()
