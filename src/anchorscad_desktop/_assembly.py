#@pyrolyze
"""Gryth tool factories and GRIP bindings for the model viewer."""
from glial import JSON, Scope
from grip_core import create_atom_value_tap as atom
from gryth import Plugin, Tool, ToolLink
from gryth_pyrolyze.check_menu import CheckMenu
from pyrolyze.api import pyrolyze
from pyrolyze_qt6.box_layout import Qt
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Q
from pyrolyze_qt6.extensions.inspection import SurfaceBinding, inspection

from .grips import (
    use_grip,
    RELOAD_STATUS, DISPLAY_SHARING, DISPLAY, CAMERA, COMMAND, GROUP, HISTORY, IS_VIEW, MOUNT, NAVIGATE, PALETTE, SCENE, SELECTION,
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


@pyrolyze
def display_tab():
    display = use_grip(DISPLAY)
    command = use_grip(COMMAND)
    groups = use_grip(DISPLAY_SHARING)
    menu = use_grip(SHARING_MENU)
    palette = use_grip(PALETTE)
    if display is None or command is None or menu is None:
        return
    with Q.CQScrollArea(widgetResizable=True, styleSheet="QScrollArea { border: 0; }"):
        with Q.CQWidget():
            with Q.CQVBoxLayout(alignment=Qt.AlignmentFlag.AlignTop, spacing=6):
                with Q.CQPushButton(f"Sharing ({len(groups)})  ▾" if groups else "Sharing  ▾",
                                    objectName="assembly.display-sharing", accessibleName="Viewer settings sharing",
                                    toolTip="Share settings with all viewers in this workspace",
                                    on_mount=menu.attach, on_unmount=menu.detach,
                                    on_clicked=lambda *_: menu.popup(palette)):
                    Q.CQAction("Share mesh settings with all viewers", checkable=True, checked="mesh" in groups,
                               objectName="assembly.share-mesh", on_triggered=lambda: command("share-display", "mesh"))
                    Q.CQAction("Share projection with all viewers", checkable=True, checked="projection" in groups,
                               objectName="assembly.share-projection", on_triggered=lambda: command("share-display", "projection"))
                    Q.CQAction("Share world axes with all viewers", checkable=True, checked="axes" in groups,
                               objectName="assembly.share-axes", on_triggered=lambda: command("share-display", "axes"))
                Q.CQLabel("Mesh")
                Q.CQPushButton("Wireframe - On" if display.wireframe else "Wireframe - Off",
                                toolTip="Show solid surfaces" if display.wireframe else "Show triangle edges as wireframe",
                                objectName="assembly.wireframe", on_clicked=lambda *_: command("display", "wireframe"))
                Q.CQPushButton("Cull back faces - On" if display.cull else "Cull back faces - Off",
                                toolTip="Show both sides of each triangle" if display.cull else "Hide back-facing triangles",
                                objectName="assembly.cull", on_clicked=lambda *_: command("display", "cull"))
                Q.CQPushButton("Bounding box - " + ("Off", "Wireframe", "Solid")[display.box],
                                objectName="assembly.box",
                                toolTip=("Show a wireframe bounding box", "Show a solid bounding box",
                                         "Hide the bounding box")[display.box],
                                on_clicked=lambda *_: command("display", "box"))
                Q.CQLabel("Camera")
                Q.CQPushButton("Perspective" if display.perspective else "Orthographic",
                                objectName="assembly.projection",
                                toolTip="Switch to orthographic projection" if display.perspective else "Switch to perspective projection",
                                on_clicked=lambda *_: command("display", "perspective"))
                Q.CQLabel("World axes")
                Q.CQPushButton("Axes - On" if display.axes else "Axes - Off",
                                toolTip="Hide the world axes and graduations" if display.axes else "Show the X, Y and Z axes",
                                objectName="assembly.axes", on_clicked=lambda *_: command("display", "axes"))
                Q.CQPushButton("Tick marks - On" if display.ticks else "Tick marks - Off",
                                toolTip=("Hide tick marks and numeric labels" if display.ticks else "Show tick marks and numeric labels")
                                        if display.labels else ("Hide tick marks" if display.ticks else "Show tick marks"),
                                objectName="assembly.ticks", enabled=display.axes, on_clicked=lambda *_: command("display", "ticks"))
                Q.CQPushButton("Numeric labels - On" if display.labels_visible else "Numeric labels - Off",
                                toolTip=("Enable axes and tick marks to use numeric labels" if not (display.axes and display.ticks)
                                         else "Hide numeric labels" if display.labels else "Show numeric labels along the axes"),
                                objectName="assembly.labels", enabled=display.axes and display.ticks, on_clicked=lambda *_: command("display", "labels"))
                with Q.CQHBoxLayout(alignment=Qt.AlignmentFlag.AlignLeft, spacing=5):
                    Q.CQPushButton("-", objectName="assembly.smaller", maximumWidth=36, accessibleName="Decrease label size",
                                    toolTip="Decrease axis label size by one pixel",
                                    enabled=display.labels_visible and display.label_size > 6,
                                    on_clicked=lambda *_: command("display", "smaller"))
                    Q.CQLabel(f"Labels {display.label_size} px")
                    Q.CQPushButton("+", objectName="assembly.larger", maximumWidth=36, accessibleName="Increase label size",
                                    toolTip="Increase axis label size by one pixel",
                                    enabled=display.labels_visible and display.label_size < 32,
                                    on_clicked=lambda *_: command("display", "larger"))
                Q.CQPushButton("Dashed negative axes - On" if display.dashed else "Dashed negative axes - Off",
                                toolTip="Use solid lines for negative axes" if display.dashed else "Use dashed lines for negative axes",
                                objectName="assembly.dashed", enabled=display.axes, on_clicked=lambda *_: command("display", "dashed"))


def plugin(keys, *, desk, view, prefix, label):
    def navigate(name):
        if name == "display":
            return desk.open(ToolLink(prefix + ".display"))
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
        return Tool(title, views={"qt6": display_tab if factory is display_tab else assembly_tab}, role=role, tab_taps=seeds)

    number = view.record.number if view.parent is not None else 1
    marker = chr(0x245F + number) if number <= 20 else f"[{number}]"
    return Plugin(keys.plugin(prefix),
                  tools={prefix + ".viewport": tool(f"{marker} {label}", viewport, "browser"),
                         prefix + ".display": tool(f"{marker} Viewer Settings / {label}", display_tab, "crew"),
                         prefix + ".parts": tool(f"{marker} Parts / {label}", parts, "crew")})
