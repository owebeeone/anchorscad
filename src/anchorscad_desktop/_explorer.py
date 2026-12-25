#@pyrolyze
"""One dockable model catalogue across the viewer's loaded documents."""
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from grip_core import create_atom_value_tap as atom
from gryth import Command, Plugin, ThemeColor, Tool
from gryth_pyrolyze import TAB
from gryth_pyrolyze.appearance import THEMES
from gryth_pyrolyze.binding import Binding
from gryth_pyrolyze.shell import Item, Mount
from pyrolyze.api import ComponentRef, pyrolyze
from pyrolyze_qt6.extensions.controls import DesktopButton
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Q

from .grips import (
    use_grip,
    CATALOG, HISTORY, MANAGE, PANEL, RELOAD_REPORT, RELOAD_STATUS,
)

EXPLORER = "anchorscad.explorer"


RELOAD_ERRORS = "anchorscad.reload-errors"


@pyrolyze
def reload_errors():
    report = use_grip(RELOAD_REPORT)
    Q.CQPlainTextEdit(objectName="anchorscad.reload-report", readOnly=True,
                       plainText=report or "No Python reload errors this session.",
                       styleSheet="font-family: Consolas, monospace; padding: 8px;")


@dataclass(frozen=True)
class ModelButton(Item):
    """Show a model, with a mark on the same button to unload it."""
    close_action: Callable[[], None] | None = None
    close_name: str = ""
    close_label: str = ""


@dataclass(frozen=True)
class PathHint(Item):
    """A path that can be selected or copied in full."""
    tooltip: str = ""
    copy_text: str = ""
    copy_name: str = ""
    copy_label: str = ""


def path_hint(key, path, label):
    return PathHint(key, "hint", str(path), tooltip=str(path), copy_text=str(path),
                    copy_name=f"desktop.{key}-copy", copy_label=label)


class CatalogPanel:
    """Keep one native mount per binding while GRIP updates its rows."""
    owner = None

    def present(self, tab: Binding, items):
        if self.owner is None:
            self.owner = Mount(tab.desk.host, "page", tab)
        self.owner.set_items(items)
        return self.owner


@pyrolyze
def explorer():
    tab = use_grip(TAB)
    if tab is None:
        return
    catalog = use_grip(CATALOG)
    notices = use_grip(RELOAD_STATUS)
    action = use_grip(MANAGE)
    panel = use_grip(PANEL)
    availability = use_grip(HISTORY)
    if panel is None:
        return
    owner = panel.present(tab, rows(catalog, action, availability, notices))
    view: ComponentRef[[object]] = tab.desk.host.module.panel
    view(owner)


def rows(catalog, action, availability, notices=None):
    items = [Item("open", "button", "Open file…", partial(action, "open"))]
    for name, enabled in zip(("undo", "redo"), availability):
        items.append(Item(name, "button", name.title(), partial(action, name), row="history", enabled=enabled))
    for i, (path, python, entries) in enumerate(catalog):
        key = f"file-{i}"
        items.append(Item(key, "heading", path.name))
        items.append(path_hint(key + "-path", path, "Copy file path"))
        if python:
            items.append(path_hint(key + "-venv", python, "Copy Python path"))
            busy, feedback = (notices or {}).get(path, (False, ""))
            items.append(Item(key + "-reload", "button", "Reloading..." if busy else "Reload",
                              partial(action, "request-reload", path), enabled=not busy))
            if feedback and not busy:
                items.append(Item(key + "-feedback", "hint", feedback))
            items.append(Item(key + "-change", "button", "Change Python…",
                              partial(action, "change", path)))
        for j, (token, label, loaded) in enumerate(entries):
            row = f"{key}-model-{j}"
            show = partial(action, "show", path, token)
            unload = partial(action, "unload", path, token) if loaded else None
            if hasattr(DesktopButton, "present_close"):
                items.append(ModelButton(
                    row, "button", label, show, close_action=unload,
                    close_name=f"desktop.{row}-unload", close_label=f"Unload {label}"))
                continue
            # Older Qt providers need a separate button.
            items.append(Item(row, "button", label, show, row=row, weight=3))
            if unload:
                items.append(Item(row + "-unload", "button", "Unload", unload, row=row))
        items.append(Item(key + "-close", "button", "Close file", partial(action, "close", path)))
    items.append(Item("settings", "button", "Settings", partial(action, "settings")))
    return items


def plugin(keys, *, desk, preferences):
    from ._assembly import BACKGROUND


    def seeds(seed):
        return (atom(PANEL, initial=CatalogPanel()),
                atom(MANAGE, initial=seed.guard(desk.manage)),)

    return Plugin(keys.plugin("anchorscad.assembly"),
                  tools={EXPLORER: Tool("Models", views={"qt6": explorer}, role="crew", tab_taps=seeds),
                         RELOAD_ERRORS: Tool("Reload errors", views={"qt6": reload_errors}, role="browser")},
                  commands={"anchorscad.open": Command("Open file", lambda _: desk.manage("open"))},
                  theme_colors={BACKGROUND: ThemeColor(
                      "3D viewport background", {key: theme.canvas for key, theme in THEMES.items()}
                  )},
                  root_taps=lambda _: (desk.view_tap, desk.catalog, desk.loading_status, desk.reload_status, desk.reload_report, desk.timeline.availability,
                                       desk.timeline.display_sharing, preferences.title))
