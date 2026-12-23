#@pyrolyze
"""AnchorSCAD-only extension of the standard Gryth Settings form."""
from dataclasses import replace
from functools import partial

from grip_core import create_atom_value_tap as atom
from gryth_pyrolyze import TAB
from gryth_pyrolyze.components import settings_plugin
from gryth_pyrolyze.shell import Item, settings_form
from pyrolyze.api import ComponentRef, pyrolyze
from pyrolyze_qt6.extensions.interactions import confirm, warning

from .grips import (
    use_grip,
    APPLY_LIMIT, COLOR_DRAFTS, EDIT_COLORS, EDIT_LIMIT, LIMIT, SETTINGS_PANEL, TITLE,
    MCP_STATUS, TOGGLE_MCP, TOGGLE_TITLE,
)
from ._explorer import CatalogPanel


def display(limit):
    return "Unlimited" if limit is None else str(limit)


def parse(text):
    value = text.strip().lower()
    if value == "unlimited":
        return None
    if not value.isascii() or not value.isdecimal():
        raise ValueError
    return int(value)


def history_rows(state, edit, apply, allowed):
    current, default, draft = state
    try:
        valid = True
        changed = parse(draft) != current
    except ValueError:
        valid = changed = False
    return [
        Item("history", "heading", f"Undo history (current limit: {display(current)})"),
        Item("history-label", "label", "Maximum undo steps"),
        Item("history-limit", "input", "Steps or Unlimited", edit, draft, allowed),
        Item("history-hint", "hint",
             "0 disables history. Unlimited removes the cap. Lowering the limit can discard undo and redo steps."
             if valid else "Enter a whole number of zero or more, or Unlimited."),
        Item("history-apply", "button", "Apply", apply, enabled=allowed and changed, row="limits"),
        Item("history-default", "button", f"Reset to {default}", partial(edit, str(default)),
             enabled=allowed and draft != str(default), row="limits"),
        Item("history-unlimited", "button", "Unlimited", partial(edit, "Unlimited"),
             enabled=allowed and draft != "Unlimited", row="limits"),
    ]


@pyrolyze
def settings():
    tab = use_grip(TAB)
    if tab is None:
        return
    keys = tab.keys
    panel = use_grip(SETTINGS_PANEL)
    state = use_grip(LIMIT)
    edit = use_grip(EDIT_LIMIT)
    apply = use_grip(APPLY_LIMIT)
    drafts = use_grip(COLOR_DRAFTS)
    colors = use_grip(EDIT_COLORS)
    appearance = use_grip(keys.APPEARANCE)
    change = use_grip(keys.SET_APPEARANCE)
    reset = use_grip(keys.RESET_LAYOUT)
    read_only = use_grip(keys.READ_ONLY)
    reduced = use_grip(tab.desk.reduced_key)
    status = use_grip(keys.IMAGE_STATUS)
    registry = use_grip(keys.REGISTRY)
    notice = use_grip(tab.desk.notice_key)
    title = use_grip(TITLE)
    toggle = use_grip(TOGGLE_TITLE)
    mcp = use_grip(MCP_STATUS)
    toggle_mcp = use_grip(TOGGLE_MCP)
    if panel is None:
        return
    items = history_rows(state, edit, apply, not read_only)
    items.append(Item("viewport", "heading", "Viewport"))
    items.append(Item("model-title", "check", "Show model title in 3D views", toggle, title, not read_only))
    items.append(Item("mcp", "heading", "Model Context Protocol"))
    items.append(Item("mcp-enabled", "check", "Enable MCP for this viewer", toggle_mcp, mcp[0],
                      not read_only and not mcp[1]))
    items.append(Item("mcp-status", "hint", mcp[2]))
    items.append(Item("mcp-scope", "hint", "Connected clients can inspect models, capture images, change views, use undo and open meshes from the initial model folder."))
    standard = settings_form(tab, appearance, change, reset, read_only, reduced, status,
                             registry, drafts, colors)
    owner = panel.present(tab, items + standard)
    view: ComponentRef[[object]] = tab.desk.host.module.panel
    view(owner)


def plugin(keys, *, timeline, preferences):
    standard = settings_plugin(keys)
    tool = standard.tools["gryth.settings"]

    def seeds(seed):
        manager = timeline.manager
        default = timeline.default_limit

        def state(text):
            return manager.max_undo_steps, default, text

        limit = atom(LIMIT, initial=state(display(manager.max_undo_steps)))
        drafts = atom(COLOR_DRAFTS, initial={})

        def edit(text):
            limit.set(state(text))

        def apply():
            try:
                steps = parse(limit.get()[2])
                if steps is not None and steps < manager.undo_count + manager.redo_count:
                    answer = confirm(
                        "Discard history?",
                        f"Keeping {steps} steps permanently discards older undo or redo history. "
                        "Increasing the limit later cannot recover it. Apply this change?")
                    if not answer:
                        return
                timeline.resize(steps)
                edit(display(steps))
            except (OSError, RuntimeError, ValueError) as exc:
                warning("Could not apply undo limit", str(exc))

        def toggle_title():
            title = preferences.title
            title.set(not title.get())

        return (atom(TOGGLE_MCP, initial=seed.guard(timeline.desk.mcp.toggle)),
                atom(TOGGLE_TITLE, initial=seed.guard(toggle_title)),
                atom(SETTINGS_PANEL, initial=CatalogPanel()),
                limit, drafts,
                atom(EDIT_LIMIT, initial=seed.guard(edit)),
                atom(APPLY_LIMIT, initial=seed.guard(apply)),
                atom(EDIT_COLORS, initial=seed.guard(drafts.set)))

    extended = replace(tool, views={**tool.views, "qt6": settings}, tab_taps=seeds)
    return replace(standard, tools={**standard.tools, "gryth.settings": extended})
