"""Gryth desktop composition, document installation and viewer session lifetimes."""
import asyncio
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

from glial import JSON, Store
from grip_core import Grok, create_atom_value_tap as atom
from gryth import Plugin, ToolLink
from gryth_pyrolyze import Desktop, Navigation
from pyrolyze.magic_tabs import PaneGroup, Rejected
from pyrolyze_qt6.extensions import interactions as ui

from . import _assembly, _explorer, _loading, _settings, view_layout
from .builds import ModelBuilds
from .grips import CATALOG, REGISTRY, ViewTap
from .history import Timeline
from .selection import address, remembered, select_model, state_directory
from .sources import read_source
from .view_state import AssemblyView, publish
from .worker import interpreter


try:
    from pyrolyze.windows import window_icon
    from ._anchor_icon import anchor_icon
except ImportError:  # Older PyRolyze versions have no window icons.
    anchor_icon = None


class ViewerDesk(Desktop):
    def __init__(self, directory, *, mcp=None):
        super().__init__(backend="qt6", grok=Grok(REGISTRY))
        self.configure_layout("main")
        if mcp is not None:
            from gryth_pyrolyze.mcp import DesktopMCP
            DesktopMCP(self, mcp)
        self.configure_navigation(Navigation("AnchorSCAD", menu_only=True, overlay=True))
        self.pane("compare", expand=lambda layout: PaneGroup((layout, "compare"), weights=(1, 1)))
        self.pane("side", expand=lambda layout: PaneGroup((layout, "side"), weights=(7, 3)))
        if anchor_icon is not None:
            self.add(lambda k: Plugin(k.plugin("anchorscad.brand"), window_mounts={window_icon: anchor_icon}))
        self.directory = state_directory(directory)
        self.owns_grok = True  # The desk created this graph and closes it on shutdown.
        self.view_tap = ViewTap()
        self.files = {}
        self.catalog = atom(CATALOG, initial=())
        self.builds = ModelBuilds(self)
        self.loading_status = self.builds.loading_status
        self.add(partial(_loading.plugin, status=self.loading_status, retry=partial(self.manage, "retry")))
        self.reload_status = self.builds.reload_status
        self.reload_report = self.builds.reload_report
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

    @property
    def loading(self):
        return self.builds.loading

    @property
    def reloads(self):
        return self.builds.reloads

    def begin(self, path, index=None, *, python=None, worker=None):
        return self.builds.begin(path, index, python=python, worker=worker)

    def load(self, path, index=None, *, python=None, trusted=False, replace=False):
        path = Path(path).resolve()
        if path in self.files and not replace:
            current = self.files[path]
            if not current.worker or python is None or current.worker.python == interpreter(python):
                return self.show(path, current.selected)
        saved = self.remembered(path)
        source = read_source(path, python or saved.get("python"), trusted=trusted)
        return self.install_source(source, saved, index)

    def reload_python(self, path):
        """Synchronous reload for callers without a running UI event loop."""
        return self.builds.reload_python(path)

    def install_source(self, source, saved, index, built=None):
        """``built`` is a (token, scene) pair that a thread already prepared."""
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
            scene = built[1] if built and built[0] == token else source.scene(token)
        except BaseException:
            source.close()
            raise
        return self.install_scene(source, token, scene)

    def install_scene(self, source, token, scene):
        """Swap in a validated document only once its initial geometry is ready."""
        path = source.doc.path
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
            self.builds.loading_status.set(None)  # Drop the error from an earlier failed start.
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
        self.builds.cancel_reload(path)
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
            region, edge = view_layout.split_target(self, view.origins.pop(state.node_id, view), view)
            result = self.open(ToolLink(prefix + ".viewport"), region=region)
            if isinstance(result, Rejected):
                self.retire_view(*view.children.pop(state.node_id))
                raise ValueError(f"Could not open a second view: {result}")
            if edge:
                self.workbench.split(result.tab_id, region=region, edge=edge)

    def viewer_tab(self, view):
        return view_layout.viewer_tab(self, view)

    def float_view(self, view, detached):
        return view_layout.float_view(self, view, detached)

    def arrange_views(self, views, layout):
        return view_layout.arrange_views(self, views, layout)

    def compare(self, name):
        return view_layout.compare(self, name)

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
            if action == "retry":
                return self.builds.retry()
            if action == "settings":
                return self.settings()
            if action == "request-reload":
                return self.builds.request_reload(path)
            if action == "reload":
                return self.builds.complete(path)
            if action == "show":
                return self.show(path, token)
            if action == "unload":
                return self.unload(path, token)
            if action == "close":
                return self.close_file(path)
            if action == "open":
                if path is None:
                    path = ui.open_file("Open model", "Models (*.3mf *.stl *.glb *.py)")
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
            if action == "request-reload":
                return self.builds.report_error(path, exc)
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
        self.builds.close()
        if self.timeline:
            self.timeline.close()
        for source in self.files.values():
            source.close()
        self.preferences.save()
        for source in self.files.values():
            for view, _ in source.loaded.values():
                view.close()
