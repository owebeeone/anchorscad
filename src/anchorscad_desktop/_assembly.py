#@pyrolyze
"""Gryth tool factories and GRIP bindings for the model viewer."""
from dataclasses import replace

from glial import JSON, Scope
from grip_core import create_atom_value_tap as atom
from gryth import Plugin, Tool, ToolLink
from gryth_pyrolyze import TAB
from gryth_pyrolyze.check_menu import CheckMenu
from pyrolyze.api import ComponentRef, pyrolyze
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Q
from pyrolyze_qt6.extensions.controls import panel_colors
from pyrolyze_qt6.extensions.inspection import SurfaceBinding, inspection

from .grips import (
    use_grip,
    APPEARANCE, RELOAD_STATUS, DISPLAY_SHARING, DISPLAY, CAMERA, COMMAND, GROUP, HISTORY, IS_VIEW, MOUNT, NAVIGATE, PALETTE, PANEL, SCENE, SELECTION,
    SET_OPTION, SHARING, SHARING_MENU, THEME_COLORS, TITLE, TOOLS, VIEW, VISIBILITY,
)
from ._explorer import CatalogPanel
from .light_panel import light_rows
from .ontology import component_details, configure_tree
from .widgets import display_rows, parts, viewport
from .view_state import ViewState, PartsState

BACKGROUND = "anchorscad.assembly.background"


class PartsBinding(SurfaceBinding):
    def attach(self, host):
        super().attach(host)
        configure_tree(self.widget, self.spec, True)

    def update(self, spec):
        reset = self.widget is None or self.spec.mode != spec.mode or (
            [r.key for r in self.spec.rows] != [r.key for r in spec.rows])
        if self.widget is not None and spec.mode == 2 and any(r.selected for r in spec.rows):
            # CheckTree.present scrolls to every selected leaf. Defer selection
            # until all aliases can be checked against the original viewport.
            rows = tuple(replace(r, selected=False) if r.selected else r for r in spec.rows)
            super().update(replace(spec, rows=rows))
            self.spec = self.widget.spec = spec
        else:
            super().update(spec)
        if self.widget is not None:
            configure_tree(self.widget, spec, reset)


class BackgroundPreferences:
    """Share appearance and the window's place across files without restoring a different file's desk."""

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
        self.window_address = Scope("anchorscad.preferences.v1", "desktop", "window", "placement").address()
        desk.restore_window_state(store.read(self.window_address, JSON, None))
        self.window_initial = desk.window_state()

    def snapshot(self):
        appearance = self.desk.appearance.get()
        return dict(theme=appearance.theme, colors=appearance.color_overrides, title=self.title.get())

    def save(self):
        current = self.snapshot()
        if current != self.initial:
            self.store.write(self.address, JSON, current)
        window = self.desk.window_state()
        if window != self.window_initial:
            self.store.write(self.window_address, JSON, window)


@pyrolyze
def assembly_tab():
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
        notices = use_grip(RELOAD_STATUS)
        theme = use_grip(PALETTE)
        if camera is None or colors is None:
            return
        display = use_grip(DISPLAY)
        if display is None:
            return
        state = ViewState(scene, camera, visibility, selection, display)
        spec = viewport(state, mode, command, open_tool, choose, colors[BACKGROUND], availability, theme, title, (notices or {}).get(scene.file))
        inspection(owner, spec)
    else:
        mode = use_grip(GROUP)
        spec = parts(PartsState(scene, visibility, selection), None if mode == -1 else mode, command, open_tool, choose)
        sharing = use_grip(SHARING)
        appearance = use_grip(APPEARANCE)
        if appearance is None:
            return
        # Fill the page and tree container without restyling their controls. Qt can
        # reset the container's palette when an ancestor's style sheet changes.
        fill = f"QWidget#assemblyPartsPage, CheckTree {{ background: {panel_colors(appearance)[0]}; }}"
        with Q.CQScrollArea(objectName="assembly.parts-scroll", widgetResizable=True,
                            styleSheet="QScrollArea { border: 0; }"):
            with Q.CQWidget(objectName="assemblyPartsPage", styleSheet=fill,
                            minimumHeight=172 if sharing[0] else 136):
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
                    details = component_details(scene, selection or ())
                    if details:
                        Q.CQPlainTextEdit(objectName="assembly.component-details", readOnly=True,
                                           plainText=details, maximumHeight=156, minimumHeight=64)


@pyrolyze
def display_tab():
    tab = use_grip(TAB)
    panel = use_grip(PANEL)
    display = use_grip(DISPLAY)
    scene = use_grip(SCENE)
    command = use_grip(COMMAND)
    groups = use_grip(DISPLAY_SHARING)
    menu = use_grip(SHARING_MENU)
    palette = use_grip(PALETTE)
    if (tab is None or panel is None or display is None or scene is None or command is None
            or menu is None or palette is None):
        return
    supplied = any(part.mesh.normals is not None for part in scene.parts)
    owner = panel.present(tab, display_rows(display, command, groups, menu, palette, supplied))
    page: ComponentRef[[object]] = tab.desk.host.module.panel
    page(owner)


@pyrolyze
def lighting_tab():
    tab = use_grip(TAB)
    panel = use_grip(PANEL)
    display = use_grip(DISPLAY)
    command = use_grip(COMMAND)
    colors = use_grip(THEME_COLORS)
    if tab is None or panel is None or display is None or command is None or colors is None:
        return
    owner = panel.present(tab, light_rows(tab, display.lighting, command, colors[BACKGROUND]))
    page: ComponentRef[[object]] = tab.desk.host.module.panel
    page(owner)


def plugin(keys, *, desk, view, prefix, label):
    def navigate(name):
        if name in ("display", "lighting"):
            return desk.open(ToolLink(prefix + "." + name))
        if name == "reload":
            return desk.manage("request-reload", view.scene.file)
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
            if factory in (display_tab, lighting_tab):
                return (atom(VIEW, initial=view.channel),
                        atom(COMMAND, initial=seed.guard(view.command)),
                        atom(PANEL, initial=CatalogPanel()),
                        atom(SHARING_MENU, initial=CheckMenu(desk.host.module)))
            if factory is viewport and view.parent is not None:
                view.tab_id = seed.id
                seed.cleanup(view.release_view)
            surface = SurfaceBinding() if factory is viewport else PartsBinding()
            if factory is viewport:
                view.surface = surface
            grouping = view.tools if factory is viewport else atom(GROUP, initial=-1)
            local = () if factory is viewport else (
                grouping, atom(SHARING_MENU, initial=CheckMenu(desk.host.module)))
            return (*local,
                    atom(IS_VIEW, initial=factory is viewport),
                    atom(VIEW, initial=view.channel),
                    atom(NAVIGATE, initial=seed.guard(navigate)),
                    atom(SET_OPTION, initial=seed.guard(grouping.set)),
                    atom(MOUNT, initial=surface),
                    atom(COMMAND, initial=seed.guard(view.command)))
        return Tool(title, views={"qt6": factory if factory in (display_tab, lighting_tab) else assembly_tab}, role=role, tab_taps=seeds)

    number = view.record.number if view.parent is not None else 1
    marker = chr(0x245F + number) if number <= 20 else f"[{number}]"
    return Plugin(keys.plugin(prefix),
                  tools={prefix + ".viewport": tool(f"{marker} {label}", viewport, "browser"),
                         prefix + ".lighting": tool(f"{marker} Lighting / {label}", lighting_tab, "crew"),
                         prefix + ".display": tool(f"{marker} Viewer Settings / {label}", display_tab, "crew"),
                         prefix + ".parts": tool(f"{marker} Parts / {label}", parts, "crew")})
