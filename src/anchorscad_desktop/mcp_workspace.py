"""AnchorSCAD's opt-in controls for the Gryth workspace MCP extension."""
from gryth_pyrolyze.mcp_workspace import Button, install
from .lighting import MAX_LIGHTS

# No file, Python execution, permission, clipboard or modal dialog callbacks.
_VIEW = {"Fit", "Models", "Parts", "Viewer Settings", "Lighting", "Restore all",
         "Undo", "Redo", "New view", "Compare"}
_PANEL = {"wireframe", "cull", "normals", "box", "projection", "axes", "ticks",
          "labels", "smaller", "larger", "dashed", "add-light", "reset-lights",
          "light-0-background-theme", "light-0-colour-solo"}
for _index in range(1, MAX_LIGHTS + 1):
    _PANEL.update({f"light-{_index}-colour-solo", f"remove-light-{_index}"})


def register(server, desk, ui, views, identity):
    def viewer(tab):
        prefix = tab.tool_id.rpartition(".")[0]
        for source, token, view in views():
            entry = (view.parent.children.get(view.record.node_id) if view.parent
                     else source.loaded.get(token))
            if entry and entry[1].plugin.key.name == prefix:
                return view

    def describe(tab):
        view = viewer(tab)
        return identity(view) if view else None

    def controls(tab):
        view = viewer(tab)
        if view is None:
            return
        if tab.tool_id.endswith(".viewport"):
            widget = view.surface and view.surface.widget
            if widget is None:
                return
            yield widget.palette_widget.toggle
            for label, control in widget.buttons.items():
                if label in _VIEW:
                    yield control
        elif tab.tool_id.endswith((".display", ".lighting")):
            for surface in desk.host.views.values():
                if surface.mount.tab is tab:
                    for key, control in surface.controls.items():
                        if key in _PANEL:
                            yield control

    def buttons(tab):
        for control in controls(tab):
            if control.isVisible():
                yield Button(control.objectName(), control.text(), control.isEnabled(), control.click)

    install(server, desk, ui, buttons=buttons, describe=describe, snapshots=True)
