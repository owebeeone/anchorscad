#@pyrolyze
"""Gryth tool factories and GRIP bindings for the model viewer."""
from glial import JSON, Scope
from grip_core import create_atom_value_tap as atom
from grip_pyrolyze import use_grip
from gryth import Plugin, Tool, ToolLink
from pyrolyze.api import pyrolyze
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Q
from PySide6.QtWidgets import QVBoxLayout

from .widgets import Parts, Viewport
from .view_state import ViewState, PartsState

BACKGROUND = "anchorscad.assembly.background"


class BackgroundPreferences:
    """Share appearance across files without restoring a different file's desk."""

    def __init__(self, desk, store):
        self.desk = desk
        self.store = store
        self.address = Scope("anchorscad.preferences.v1", "desktop", "viewport", "background").address()
        saved = store.read(self.address, JSON, None)
        if not isinstance(saved, dict):
            saved = {}
        try:
            desk.update_appearance(theme=saved.get("theme", desk.appearance.get().theme),
                                   color_overrides=saved.get("colors", ()))
        except (ValueError, TypeError):
            pass  # Ignore invalid or obsolete appearance records.
        self.title = atom(desk.keys.key("anchorscad.title"), initial=saved.get("title") is not False)
        self.initial = self.snapshot()

    def snapshot(self):
        appearance = self.desk.appearance.get()
        return dict(theme=appearance.theme, colors=appearance.color_overrides, title=self.title.get())

    def save(self):
        current = self.snapshot()
        if current != self.initial:
            self.store.write(self.address, JSON, current)


class Mount:
    """One native surface per tab binding, including after tear-out."""
    def __init__(self, factory):
        self.factory = factory
        self.widget = None

    def present(self, state, grouping, command, open_tool, set_option, background, availability, theme=None, title=True):
        self.inputs = (state, grouping)
        if self.factory is Viewport:
            self.inputs += (background, availability, theme, title)
        self.actions = command, open_tool, set_option
        if self.widget is not None:
            self.widget.present(*self.inputs)

    def attach(self, host):
        self.widget = self.factory(host, *self.actions)
        layout = QVBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.widget)
        self.widget.present(*self.inputs)

    def detach(self, host):
        if self.widget is not None and self.widget.parentWidget() is host:
            self.widget.release()
            self.widget = None


@pyrolyze
def assembly_tab(tab):
    owner = use_grip(tab.keys.key("anchorscad.mount"))
    prefix = use_grip(tab.keys.key("anchorscad.view_key"))
    scene = use_grip(tab.keys.key(prefix + ".scene"))
    visibility = use_grip(tab.keys.key(prefix + ".visibility"))
    selection = use_grip(tab.keys.key(prefix + ".selection"))
    choose = use_grip(tab.keys.key("anchorscad.set_option"))
    command = use_grip(tab.keys.key("anchorscad.command"))
    open_tool = use_grip(tab.keys.key("anchorscad.navigate"))
    if owner.factory is Viewport:
        camera = use_grip(tab.keys.key(prefix + ".camera"))
        availability = use_grip(tab.keys.key("anchorscad.history"))
        colors = use_grip(tab.keys.THEME_COLORS)
        mode = use_grip(tab.keys.key(prefix + ".tools"))
        title = use_grip(tab.keys.key("anchorscad.title"))
        theme = use_grip(tab.keys.PALETTE)
        state = ViewState(scene, camera, visibility, selection)
        owner.present(state, mode, command, open_tool, choose, colors[BACKGROUND], availability, theme, title)
    else:
        mode = use_grip(tab.keys.key("anchorscad.group"))
        owner.present(PartsState(scene, visibility, selection), mode, command, open_tool, choose,
                      None, None)
    Q.CQWidget(on_mount=owner.attach, on_unmount=owner.detach)


def plugin(keys, *, desk, view, prefix, label):
    def navigate(name):
        if name == "compare":
            return desk.compare(prefix + ".viewport")
        if name == "open":
            return desk.manage("open")
        if name in ("parts", "extra"):
            return desk.open(ToolLink(prefix + ".parts"), extra=name == "extra")
        return desk.open(ToolLink(name))

    def tool(title, factory, role):
        def seeds(seed):
            grouping = view.tools if factory is Viewport else atom(keys.key("anchorscad.group"), initial=0)
            local = () if factory is Viewport else (grouping,)
            return (*local,
                    atom(keys.key("anchorscad.view_key"), initial=prefix + ".view"),
                    atom(keys.key("anchorscad.navigate"), initial=seed.guard(navigate)),
                    atom(keys.key("anchorscad.set_option"), initial=seed.guard(grouping.set)),
                    atom(keys.key("anchorscad.mount"), initial=Mount(factory)),
                    atom(keys.key("anchorscad.command"), initial=seed.guard(view.command)))
        return Tool(title, views={"qt6": assembly_tab}, role=role, tab_taps=seeds)

    return Plugin(keys.plugin(prefix),
                  tools={prefix + ".viewport": tool(label, Viewport, "browser"),
                         prefix + ".parts": tool("Parts / " + label, Parts, "crew")},
                  root_taps=lambda _: view.taps)
