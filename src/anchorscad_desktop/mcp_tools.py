"""AnchorSCAD tools installed in a Gryth MCP session, only when enabled."""
from dataclasses import asdict, replace
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
import sys
from typing import Any, Literal

from mcp.server.fastmcp import Image
from pydantic import BaseModel, ConfigDict, Field

from .discovery import MESH_SUFFIXES


class ViewTarget(BaseModel):
    view_id: str
    revision: str


class DisplayPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    wireframe: bool | Literal["creases", "overlay"] | None = None
    cull: bool | None = None
    perspective: bool | None = None
    axes: bool | None = None
    ticks: bool | None = None
    labels: bool | None = None
    dashed: bool | None = None
    box: int | None = Field(None, ge=0, le=2)
    label_size: int | None = Field(None, ge=6, le=32)


def mesh_path(folder, name):
    path = Path(name)
    if path.anchor or ".." in path.parts or ":" in name:
        raise ValueError("Use a relative mesh filename inside the model directory")
    path = (folder / path).resolve()
    if not path.is_relative_to(folder) or path.suffix.lower() not in MESH_SUFFIXES or not path.is_file():
        raise ValueError("Expected an existing STL, 3MF or GLB inside the model directory")
    return path


def install(server, desk, ui, *, folder, trusted_model):
    """Register CAD and supported workspace operations. Gryth dispatches ui callbacks on the desktop thread."""
    def views():
        for source in desk.files.values():
            for token, (view, _) in source.loaded.items():
                for current in [view, *(child for child, _ in view.children.values())]:
                    if not current.closed and current.record.present:
                        yield source, token, current

    def identity(view):
        return dict(view_id=str(view.record.node_id), revision=view.scene.revision)

    # Older Gryth releases still provide the original model tools.
    if find_spec("gryth_pyrolyze.mcp_workspace") is not None:
        from .mcp_workspace import register
        register(server, desk, ui, views, identity)

    def resolve(view_id, revision):
        for _, _, view in views():
            if identity(view) == dict(view_id=view_id, revision=revision):
                return view
        raise ValueError("Unknown or stale view. Refresh list_models.")

    def catalog():
        return [dict(source_id=s.id, file=s.doc.path.name, model=choice.label, index=i,
                     selected=s.selected == token,
                     views=[identity(v) for src, key, v in views() if src is s and key == token])
                for s in desk.files.values() for i, (token, choice) in enumerate(s.choices.items())]

    @server.tool()
    async def list_models() -> list[dict]:
        """List available models, examples and loaded view IDs with their revisions."""
        return await ui(catalog)

    @server.tool()
    async def open_mesh(filename: str) -> list[dict]:
        """Open or focus a relative STL, 3MF or GLB in the launch model's directory. Never runs Python."""
        path = mesh_path(folder, filename)

        def load():
            desk.load(path)
            return catalog()
        return await ui(load)

    if trusted_model is not None:
        # Authorization is supplied at launch, never by a remote MCP argument.
        source_path, approved_source = trusted_model

        @server.tool()
        async def open_trusted_model() -> list[dict]:
            """Open the single Python file explicitly trusted at launch, using the viewer interpreter."""
            def load():
                if source_path.resolve(strict=True) != source_path or source_path.read_bytes() != approved_source:
                    raise ValueError("Python file changed. Review and relaunch to trust it again.")
                desk.load(source_path, python=sys.executable, trusted=True)
                return catalog()
            return await ui(load)

    @server.tool()
    async def show_model(source_id: str, index: int) -> dict[str, Any]:
        """Show an available mesh model or focus an already built Python model."""
        def show():
            for source in desk.files.values():
                if source.id == source_id and 0 <= index < len(source.choices):
                    token = list(source.choices)[index]
                    if source.worker and token not in source.loaded:
                        raise ValueError("Build Python models from the desktop first")
                    desk.show(source.doc.path, token)
                    return identity(source.loaded[token][0])
            raise ValueError("Unknown model")
        return await ui(show)

    @server.tool()
    async def new_view(view_id: str, revision: str) -> dict[str, str]:
        """Duplicate this view with an independent camera. Return its new target."""
        def duplicate():
            view = resolve(view_id, revision)
            view.new_view()
            root = view.parent or view
            return dict(view_id=str(root.record.views[-1].node_id), revision=revision)
        return await ui(duplicate)

    @server.tool()
    async def detach_view(view_id: str, revision: str) -> dict[str, bool]:
        """Tear out one viewer into a floating window, preserving the view session."""
        return await ui(lambda: {"detached": desk.float_view(resolve(view_id, revision), True)})

    @server.tool()
    async def dock_view(view_id: str, revision: str) -> dict[str, bool]:
        """Return a floating viewer to its home pane."""
        return await ui(lambda: {"detached": desk.float_view(resolve(view_id, revision), False)})

    @server.tool()
    async def arrange_views(targets: list[ViewTarget], layout: Literal["columns", "rows", "grid", "tabs"] = "columns") -> dict[str, Any]:
        """Arrange distinct loaded views in order. Get view_id and revision pairs from list_models."""
        def arrange():
            selected = [resolve(t.view_id, t.revision) for t in targets]
            return desk.arrange_views(selected, layout)
        return await ui(arrange)

    @server.tool()
    async def inspect_view(view_id: str, revision: str) -> dict[str, Any]:
        """Read camera, display, sharing, part paths, materials, bounds in mm and triangle counts."""
        def inspect():
            view = resolve(view_id, revision)
            state = view.projection()
            return dict(**identity(view), camera=asdict(state.camera), display=asdict(state.display),
                        shared_display=list(desk.timeline.root.display_groups),
                        parts=[dict(path=list(p.path), labels=list(p.labels), material=p.material.name,
                                    colour=p.material.colour, printable=p.printable,
                                    visible=p.path not in state.visibility.hidden,
                                    selected=p.path in state.selected, triangles=len(p.mesh.faces),
                                    bounds_mm=[p.mesh.vertices.min(axis=0).tolist(),
                                               p.mesh.vertices.max(axis=0).tolist()])
                               for p in state.scene.parts])
        return await ui(inspect)

    @server.tool()
    async def set_parts(view_id: str, revision: str, action: Literal["select", "hide", "show", "isolate", "restore"],
                  paths: list[list[str]]) -> dict[str, Any]:
        """Use exact instance paths from inspect_view. Empty select clears selection. Restore shows all."""
        def change():
            view = resolve(view_id, revision)
            targets = {tuple(path) for path in paths}
            if not targets <= view.paths or (not targets and action not in ("select", "restore")):
                raise ValueError("Expected valid part paths for this action")
            view.command(action, targets)
            return identity(view)
        return await ui(change)

    @server.tool()
    async def set_camera(view_id: str, revision: str, fit: bool = False, orbit_x: float = 0,
                   orbit_y: float = 0, zoom_steps: float = 0,
                   target: list[float] | None = None) -> dict[str, Any]:
        """Optionally fit, target a point in mm, orbit by screen pixels (right/up) and zoom in one edit."""
        from math import isfinite
        from .view_state import fit as fit_camera

        def change():
            view = resolve(view_id, revision)
            if (target is not None and len(target) != 3 or abs(zoom_steps) > 100 or
                    not all(isfinite(x) and abs(x) <= 1e9 for x in [orbit_x, orbit_y, zoom_steps, *(target or [])])):
                raise ValueError("Invalid camera input")
            state = view.projection()
            camera = state.camera
            if fit:
                camera = fit_camera(state.scene, state.visibility.hidden, camera)
            if target is not None:
                camera = replace(camera, target=tuple(target))
            camera = camera.rotate(orbit_x, orbit_y, view.orbit_pivot()).zoom(zoom_steps)
            view.command("camera", camera)
            return asdict(camera)
        return await ui(change)

    @server.tool()
    async def set_display(view_id: str, revision: str, settings: DisplayPatch) -> dict[str, Any]:
        """Set mesh, axes or projection options. Box is 0 off, 1 wire, 2 solid. Linked groups propagate."""
        def change():
            view = resolve(view_id, revision)
            display = replace(view.projection().display, **settings.model_dump(exclude_none=True))
            view.command("set-display", display)
            return asdict(display)
        return await ui(change)

    @server.tool()
    async def history(action: Literal["undo", "redo"]) -> bool:
        """Undo or redo one workspace operation, including edits made in the desktop."""
        def navigate():
            desk.timeline.flush()
            return getattr(desk.timeline.manager, action)()
        return await ui(navigate)

    @server.tool()
    async def capture_view(view_id: str, revision: str, width: int = 800, height: int = 600) -> Image:
        """Return a transparent PNG of the current scene and guides, without desktop controls."""
        from PIL import Image as PILImage
        from .render import Renderer

        def capture():
            if not 64 <= width <= 2048 or not 64 <= height <= 2048:
                raise ValueError("Image dimensions must be 64 to 2048 pixels")
            state = resolve(view_id, revision).projection()
            renderer = Renderer(state.scene)
            try:
                data, size = renderer.render(state, width, height)
            finally:
                renderer.close()
            image = PILImage.frombytes("RGBA", size, data, "raw", "RGBA", 0, -1)
            output = BytesIO()
            image.resize((width, height), PILImage.Resampling.LANCZOS).save(output, "PNG")
            return Image(data=output.getvalue(), format="png")
        return await ui(capture)
