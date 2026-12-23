#@pyrolyze
"""Gryth tool factories and GRIP bindings for the model viewer."""
from glial import JSON, Scope
from grip_core import create_atom_value_tap as atom
from gryth_pyrolyze.binding import Binding
from gryth import Plugin, Tool, ToolLink
from gryth_pyrolyze.check_menu import CheckMenu
from pyrolyze.api import pyrolyze
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Q
from pyrolyze_qt6.extensions.inspection import SurfaceBinding, inspection

from .grips import (
    use_grip,
    CAMERA, COMMAND, GROUP, HISTORY, IS_VIEW, MOUNT, NAVIGATE, PALETTE, SCENE, SELECTION,
    SET_OPTION, SHARING, SHARING_MENU, THEME_COLORS, TITLE, TOOLS, VIEW, VISIBILITY,
)
from .widgets import parts, viewport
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
        self.title = atom(TITLE, initial=saved.get("title") is not False)
        self.initial = self.snapshot()

    def snapshot(self):
        appearance = self.desk.appearance.get()
        return dict(theme=appearance.theme, colors=appearance.color_overrides, title=self.title.get())

    def save(self):
        current = self.snapshot()
        if current != self.initial:
            self.store.write(self.address, JSON, current)


@pyrolyze
def assembly_tab(_tab: Binding):
    owner = use_grip(MOUNT)
    scene = use_grip(SCENE)
    visibility = use_grip(VISIBILITY)
    selection = use_grip(SELECTION)
    choose = use_grip(SET_OPTION)
    command = use_grip(COMMAND)
    open_tool = use_grip(NAVIGATE)
    is_view = use_grip(IS_VIEW)
    if owner is None or scene is None or visibility is None or command is None:
        return
    if is_view:
        camera = use_grip(CAMERA)
        availability = use_grip(HISTORY)
        colors = use_grip(THEME_COLORS)
        mode = use_grip(TOOLS)
        title = use_grip(TITLE)
        theme = use_grip(PALETTE)
        if camera is None or colors is None:
            return
        state = ViewState(scene, camera, visibility, selection)
        spec = viewport(state, mode, command, open_tool, choose, colors[BACKGROUND], availability, theme, title)
        inspection(owner, spec)
    else:
        mode = use_grip(GROUP)
        spec = parts(PartsState(scene, visibility, selection), mode, command, open_tool, choose)
        sharing = use_grip(SHARING)
        with Q.CQScrollArea(objectName="assembly.parts-scroll", widgetResizable=True,
                            styleSheet="QScrollArea { border: 0; }"):
            with Q.CQWidget(minimumHeight=172 if sharing[0] else 136):
                with Q.CQVBoxLayout():
                    if sharing[0]:
                        menu = use_grip(SHARING_MENU)
                        palette = use_grip(PALETTE)
                        if menu is None:
                            return
                        count = sum(sharing[1:])
                        with Q.CQPushButton(f"Sharing ({count})  ▾" if count else "Sharing  ▾",
                                             objectName="assembly.sharing", accessibleName="View sharing",
                                             on_mount=menu.attach, on_unmount=menu.detach,
                                             on_clicked=lambda *_: menu.popup(palette)):
                            Q.CQAction("Share selection with other viewers", checkable=True, checked=sharing[1],
                                       objectName="assembly.share-selection", on_triggered=lambda: command("share-selection"))
                            Q.CQAction("Share visibility with other viewers", checkable=True, checked=sharing[2],
                                       objectName="assembly.share-visibility", on_triggered=lambda: command("share-visibility"))
                            Q.CQAction("Share camera with other viewers", checkable=True, checked=sharing[3],
                                       objectName="assembly.share-camera", on_triggered=lambda: command("share-camera"))
                    inspection(owner, spec)


def plugin(keys, *, desk, view, prefix, label):
    def navigate(name):
        if name == "new-view":
            return view.new_view()
        if name == "compare":
            return desk.compare(prefix + ".viewport")
        if name == "open":
            return desk.manage("open")
        if name in ("parts", "extra"):
            return desk.open(ToolLink(prefix + ".parts"), extra=name == "extra")
        return desk.open(ToolLink(name))

    def tool(title, factory, role):
        def seeds(seed):
            if factory is viewport and view.parent is not None:
                view.tab_id = seed.id
                seed.cleanup(view.release_view)
            grouping = view.tools if factory is viewport else atom(GROUP, initial=0)
            local = () if factory is viewport else (
                grouping, atom(SHARING_MENU, initial=CheckMenu(desk.host.module)))
            return (*local,
                    atom(IS_VIEW, initial=factory is viewport),
                    atom(VIEW, initial=view.channel),
                    atom(NAVIGATE, initial=seed.guard(navigate)),
                    atom(SET_OPTION, initial=seed.guard(grouping.set)),
                    atom(MOUNT, initial=SurfaceBinding()),
                    atom(COMMAND, initial=seed.guard(view.command)))
        return Tool(title, views={"qt6": assembly_tab}, role=role, tab_taps=seeds)

    number = view.record.number if view.parent is not None else 1
    marker = chr(0x245F + number) if number <= 20 else f"[{number}]"
    return Plugin(keys.plugin(prefix),
                  tools={prefix + ".viewport": tool(f"{marker} {label}", viewport, "browser"),
                         prefix + ".parts": tool(f"{marker} Parts / {label}", parts, "crew")})
