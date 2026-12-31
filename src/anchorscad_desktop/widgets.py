"""Immutable PyRolyze descriptions. All input and view state belongs to GRIP."""
from collections import Counter
from functools import partial

from pyrolyze_qt6.extensions.inspection import Action, ImageView, Outline, Row

from .render import Renderer
from .ontology import component_label, groups as ontology_groups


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
        Action("Lighting", partial(open_tool, "lighting")),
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
    if hasattr(ImageView, "cursor_zoom"):
        overlay["cursor_zoom"] = True
    return ImageView(
        name="assembly", state=state, renderer=partial(Renderer, state.scene), command=viewport_command,
        actions=actions, position=position, on_position=set_option, theme=theme,
        background=state.display.lighting.background or background, title=caption if overlay else feedback or caption, **overlay,
        message="" if count else "All parts hidden · Restore all", filename=state.scene.file.stem + ".png",
    )


def part_rows(state, grouping):
    scene = state.scene
    if grouping == 2:
        for key, parent, title, paths, colour in ontology_groups(scene):
            active = paths - state.visibility.hidden
            checked = None if active and active != paths else bool(active)
            yield Row(key, parent, title, paths, checked, paths <= state.selected, colour, title)
        return
    emitted = set()
    groups = scene.groups(grouping)
    def title(part):
        if part.component and part.labels[-1] == 'default':
            return component_label(scene, part.component)
        return part.labels[-1]

    duplicates = Counter(title(p) for p in scene.parts)
    seen = Counter()
    for part in scene.parts:
        name = title(part)
        seen[name] += 1
        label = f"{name}  ·  {seen[name]}" if duplicates[name] > 1 else name
        if grouping:
            keys = [(part.material,), (part.material, part.path)]
            material = part.material.name
            if part.component and material == "default":
                material = f"Default · {part.material.colour}"
            labels = (material, label)
        else:
            keys = [part.path[:i] for i in range(1, len(part.path)+1)]
            labels = (*part.labels[:-1], label)
            if (part.component and len(keys) > 1 and labels[-2] == name
                    and len(groups[keys[-2]]) == 1):
                keys.pop(-2)
                labels = (*labels[:-2], label)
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


def scene_has_ontology(scene):
    return bool((scene.annotations or {}).get('ontology') and any(p.component for p in scene.parts))


def parts(state, grouping, command, open_tool, change_group):
    if grouping is None:
        grouping = 2 if scene_has_ontology(state.scene) else 0
    return Outline(
        name="assembly", headings=("Part", "Visible"), modes=("Assembly", "Materials", "Ontology"),
        mode=grouping, on_mode=change_group, rows=tuple(part_rows(state, grouping)),
        extra=Action("+", partial(open_tool, "extra"), tooltip="Open another Parts tab for this model"),
        on_select=partial(command, "select"),
        on_check=lambda targets, checked: command("show" if checked else "hide", targets),
        item_actions=(Action("Isolate", partial(command, "isolate")),),
        actions=(Action("Restore All", partial(command, "restore")),),
    )


def display_rows(display, command, groups, menu, palette, supplied):
    """Describe Viewer Settings using the same page controls as Models and Settings."""
    from gryth_pyrolyze.shell import Item, MenuAction, PanelControl

    def button(key, label, tooltip, *, enabled=True, **options):
        field = "perspective" if key == "projection" else key
        return PanelControl(key, "button", label, partial(command, "display", field),
                            object_name="assembly." + key, tooltip=tooltip, enabled=enabled, **options)

    def toggle(key, label, active, on_tip, off_tip, *, enabled=True):
        text = label + (" - On" if active else " - Off")
        return button(key, text, on_tip if active else off_tip, enabled=enabled)

    actions = tuple(
        MenuAction("assembly.share-" + group, f"Share {label} with all viewers",
                   group in groups, partial(command, "share-display", group))
        for group, label in (("mesh", "mesh settings"), ("projection", "projection"), ("axes", "world axes"))
    )
    ticks = "tick marks and numeric labels" if display.labels else "tick marks"
    label_tip = "Hide numeric labels" if display.labels else "Show numeric labels along the axes"
    if not (display.axes and display.ticks):
        label_tip = "Enable axes and tick marks to use numeric labels"
    normals = display.normals.capitalize() + " normals"
    if display.normals == "provided" and not supplied:
        normals += " (using face normals)"
    next_normals = {
        "provided": "Compute normals from the mesh, preserving sharp edges",
        "computed": "Use one normal per triangle for all surfaces",
        "face": "Use provided normals where available",
    }
    return [
        PanelControl("display-sharing", "button", f"Sharing ({len(groups)})  ▾" if groups else "Sharing  ▾",
                     partial(menu.popup, palette), object_name="assembly.display-sharing",
                     accessible_name="Viewer settings sharing",
                     tooltip="Share settings with all viewers in this workspace",
                     on_mount=menu.attach, on_unmount=menu.detach, menu_actions=actions),
        Item("mesh", "heading", "Mesh"),
        button("wireframe", "Wireframe - " + {
            False: "Off", True: "On", "creases": "Creases", "overlay": "Overlay"}[display.wireframe],
               {False: "Show triangle edges as wireframe",
                True: "Emphasize creases and dim edges with matching normals",
                "creases": "Overlay triangle edges and creases on shaded surfaces",
                "overlay": "Show solid surfaces"}[display.wireframe]),
        toggle("cull", "Cull back faces", display.cull,
               "Show both sides of each triangle", "Hide back-facing triangles"),
        button("normals", "Normals - " + normals, next_normals[display.normals]),
        button("box", "Bounding box - " + ("Off", "Wireframe", "Solid")[display.box],
               ("Show a wireframe bounding box", "Show a solid bounding box", "Hide the bounding box")[display.box]),
        Item("camera", "heading", "Camera"),
        button("projection", "Perspective" if display.perspective else "Orthographic",
               "Switch to orthographic projection" if display.perspective else "Switch to perspective projection"),
        Item("world-axes", "heading", "World axes"),
        toggle("axes", "Axes", display.axes, "Hide the world axes and graduations", "Show the X, Y and Z axes"),
        toggle("ticks", "Tick marks", display.ticks, "Hide " + ticks, "Show " + ticks, enabled=display.axes),
        button("labels", "Numeric labels - " + ("On" if display.labels_visible else "Off"),
               label_tip, enabled=display.axes and display.ticks),
        button("smaller", "-", "Decrease axis label size by one pixel", row="label-size",
               accessible_name="Decrease label size", enabled=display.labels_visible and display.label_size > 6),
        Item("label-size", "label", f"Labels {display.label_size} px", row="label-size", weight=4),
        button("larger", "+", "Increase axis label size by one pixel", row="label-size",
               accessible_name="Increase label size", enabled=display.labels_visible and display.label_size < 32),
        toggle("dashed", "Dashed negative axes", display.dashed, "Use solid lines for negative axes",
               "Use dashed lines for negative axes", enabled=display.axes),
    ]
