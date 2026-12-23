"""Immutable PyRolyze descriptions. All input and view state belongs to GRIP."""
from collections import Counter
from functools import partial

from pyrolyze_qt6.extensions.inspection import Action, ImageView, Outline, Row

from .render import Renderer


def viewport(state, position, command, open_tool, set_option, background, availability, theme, title, notice=None):
    def viewport_command(name, value=None):
        # The provider reports a click as select. Keep explicit Parts selections idempotent.
        return command("pick" if name == "select" else name, value)

    busy, feedback = notice or (False, "")
    actions = (
        Action("Open", partial(open_tool, "open")),
        *((Action("Reloading..." if busy else "Reload", partial(open_tool, "reload"), enabled=not busy,
                  tooltip="Run this Python file again with the same interpreter"),)
          if state.scene.file.suffix.lower() == ".py" else ()),
        Action("Models", partial(open_tool, "anchorscad.explorer")),
        Action("Parts", partial(open_tool, "parts")),
        Action("Viewer Settings", partial(open_tool, "display")),
        Action("Fit", partial(command, "fit")),
        Action("Restore all", partial(command, "restore")),
        Action("PNG", None),
        Action("Undo", partial(command, "undo"), availability[0]),
        Action("Redo", partial(command, "redo"), availability[1]),
        Action("New view", partial(open_tool, "new-view"),
               tooltip="View this model alongside the original with a separate camera"),
        Action("Compare", partial(open_tool, "compare"),
               tooltip="Move this model beside the other main tabs"),
    )
    count = len(state.scene.parts) - len(state.visibility.hidden)
    caption = f"{state.scene.name}   /   {count} visible" if title else ""
    # Older Qt providers can still show feedback in the title badge.
    overlay = {"toast": feedback} if hasattr(ImageView, "toast") else {}
    return ImageView(
        name="assembly", state=state, renderer=partial(Renderer, state.scene), command=viewport_command,
        actions=actions, position=position, on_position=set_option, theme=theme,
        background=background, title=caption if overlay else feedback or caption, **overlay,
        message="" if count else "All parts hidden · Restore all", filename=state.scene.file.stem + ".png",
    )


def part_rows(state, grouping):
    scene = state.scene
    emitted = set()
    groups = scene.groups(grouping)
    duplicates = Counter(p.labels[-1] for p in scene.parts)
    seen = Counter()
    for part in scene.parts:
        name = part.labels[-1]
        seen[name] += 1
        label = f"{name}  ·  {seen[name]}" if duplicates[name] > 1 else name
        if grouping:
            keys = [(part.material,), (part.material, part.path)]
            labels = (part.material.name, label)
        else:
            keys = [part.path[:i] for i in range(1, len(part.path)+1)]
            labels = (*part.labels[:-1], label)
        parent = None
        for key, name in zip(keys, labels):
            if key not in emitted:
                emitted.add(key)
                paths = frozenset(groups[key])
                active = paths - state.visibility.hidden
                checked = None if active and active != paths else bool(active)
                swatch = part.material.colour if grouping or key == part.path else ""
                tip = (name + " · " + part.material.name + " · " + "/".join(part.path)
                       if swatch else name + " · Double-click to expand or collapse")
                yield Row(key, parent, name, paths, checked, paths <= state.selected, swatch, tip)
            parent = key


def parts(state, grouping, command, open_tool, change_group):
    return Outline(
        name="assembly", headings=("Part", "Visible"), modes=("Assembly", "Materials"),
        mode=grouping, on_mode=change_group, rows=tuple(part_rows(state, grouping)),
        extra=Action("+", partial(open_tool, "extra"), tooltip="Open another Parts tab for this model"),
        on_select=partial(command, "select"),
        on_check=lambda targets, checked: command("show" if checked else "hide", targets),
        item_actions=(Action("Isolate", partial(command, "isolate")),),
        actions=(Action("Restore All", partial(command, "restore")),),
    )
