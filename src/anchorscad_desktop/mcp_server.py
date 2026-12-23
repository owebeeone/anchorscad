"""Opt-in local MCP transport for a dedicated AnchorSCAD desktop."""
from argparse import ArgumentParser
import asyncio
from concurrent.futures import Future
from contextlib import asynccontextmanager
import json
import os
from secrets import compare_digest
import socket
from dataclasses import asdict, replace
from io import BytesIO
from pathlib import Path
from threading import Thread
from typing import Any, Literal
import sys

from mcp.server.fastmcp import FastMCP, Image
from pydantic import BaseModel, ConfigDict, Field


class ViewTarget(BaseModel):
    view_id: str
    revision: str


class DisplayPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    wireframe: bool | None = None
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
    if not path.is_relative_to(folder) or path.suffix.lower() not in (".stl", ".3mf") or not path.is_file():
        raise ValueError("Expected an existing STL or 3MF inside the model directory")
    return path


def create_server(desk, folder, *, http=False, trusted_model=None):
    control = desk.mcp
    generation_at_start = control.generation

    @asynccontextmanager
    async def session_lifetime(_server):
        # Stateful HTTP runs this once per session, including across idle periods.
        session = object()
        desk.delivery.post(lambda: control.session_changed(generation_at_start, session, True))
        try:
            yield {}
        finally:
            desk.delivery.post(lambda: control.session_changed(generation_at_start, session, False))

    server = FastMCP("AnchorSCAD", lifespan=session_lifetime, session_idle_timeout=120 if http else None)
    folder = folder.resolve()

    async def ui(fn):
        # Only Gryth's event loop may access live views, history and GL resources.
        if not control.enabled:
            raise ValueError("MCP disabled in Settings")
        generation = control.generation
        result = Future()

        def run():
            if not result.set_running_or_notify_cancel():
                return
            try:
                if not control.enabled or generation != control.generation:
                    raise ValueError("MCP disabled in Settings")
                if desk.stopping:
                    raise ValueError("Viewer closed")
                result.set_result(fn())
            except Exception as exc:
                result.set_exception(exc)

        desk.delivery.post(run)
        try:
            pending = asyncio.wrap_future(result)
            return await asyncio.wait_for(asyncio.shield(pending), timeout=30)
        except TimeoutError:
            if result.cancel():
                raise ValueError("Viewer unavailable") from None
            return await pending
        except asyncio.CancelledError:
            result.cancel()
            raise

    def views():
        for source in desk.files.values():
            for token, (view, _) in source.loaded.items():
                for current in [view, *(child for child, _ in view.children.values())]:
                    if not current.closed and current.record.present:
                        yield source, token, current

    def identity(view):
        return dict(view_id=str(view.record.node_id), revision=view.scene.revision)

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

    def theme_info(key):
        from gryth_pyrolyze.appearance import THEMES
        palette = THEMES[key]
        return dict(id=key, label=palette.label, scheme=palette.scheme)

    @server.tool()
    async def list_themes() -> list[dict]:
        """List the installed Gryth themes by ID, display label and colour scheme."""
        from gryth_pyrolyze.appearance import THEMES
        return await ui(lambda: [theme_info(key) for key in THEMES])

    @server.tool()
    async def get_theme() -> dict[str, str]:
        """Read the application theme for this viewer window."""
        return await ui(lambda: theme_info(desk.appearance.get().theme))

    @server.tool()
    async def set_theme(theme: str) -> dict[str, str]:
        """Apply a theme ID or full label to this viewer. Saved on normal exit."""
        from gryth_pyrolyze.appearance import THEMES

        def change():
            name = theme.strip().casefold()
            for key, palette in THEMES.items():
                if name in (key.casefold(), palette.label.casefold()):
                    desk.update_appearance(theme=key)
                    return theme_info(desk.appearance.get().theme)
            raise ValueError("Unknown theme. Choose an ID or label from list_themes.")
        return await ui(change)

    @server.tool()
    async def list_models() -> list[dict]:
        """List available models, examples and loaded view IDs with their revisions."""
        return await ui(catalog)

    @server.tool()
    async def grip_graph() -> dict[str, Any]:
        """Inspect this viewer's GRIP context and provider topology without values."""
        from grip_core import GraphDumpOptions, GripGraphDumper

        def graph():
            nodes = GripGraphDumper(desk.grok, opts=GraphDumpOptions(include_values=False)).dump().nodes
            return dict(contexts=[dict(id=c.key, parents=[p["ctx"] for p in c.parents])
                                  for c in nodes.contexts],
                        providers=[dict(id=t.key, context=t.publisher_context, grips=list(t.provides_grips))
                                   for t in nodes.taps],
                        consumers=[dict(context=d.dest_context, grip=d.grip, provider=d.provider_tap)
                                   for d in nodes.drips])
        return await ui(graph)

    @server.tool()
    async def open_mesh(filename: str) -> list[dict]:
        """Open or focus a relative STL or 3MF in the launch model's directory. Never runs Python."""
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
            camera = camera.rotate(orbit_x, orbit_y).zoom(zoom_steps)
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

    return server


async def serve_http(server, file, key, token, shutdown, directory, *, started, local_secret):
    import uvicorn
    from starlette.responses import PlainTextResponse
    from .viewer_registry import register

    app = server.streamable_http_app()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host = "127.0.0.1:" + str(sock.getsockname()[1])
        endpoint = "http://" + host + "/mcp"

        async def local(scope, receive, send):
            if scope["type"] == "http":
                headers = dict(scope["headers"])
                if headers.get(b"host") != host.encode() or b"origin" in headers:
                    return await PlainTextResponse("Forbidden", 403)(scope, receive, send)
                if not compare_digest(headers.get(b"authorization", b""), b"Bearer " + token):
                    return await PlainTextResponse("Unauthorized", 401)(scope, receive, send)
            elif scope["type"] == "websocket":
                return await send({"type": "websocket.close"})
            await app(scope, receive, send)

        config = uvicorn.Config(local, log_config=None, access_log=False, proxy_headers=False, log_level="warning",
                                timeout_graceful_shutdown=2, ws="none")
        http = uvicorn.Server(config)
        task = asyncio.create_task(http.serve(sockets=[sock]))
        try:
            while not http.started and not task.done() and not shutdown.is_set():
                await asyncio.sleep(.02)
            if http.started and not shutdown.is_set():
                with register(directory, endpoint, file, key, secret=token if local_secret else None):
                    started(endpoint)
                    stopping = asyncio.create_task(shutdown.wait())
                    try:
                        await asyncio.wait((task, stopping), return_when=asyncio.FIRST_COMPLETED)
                    finally:
                        stopping.cancel()
        finally:
            http.should_exit = True
            await task


def main():
    from .viewer_registry import discover, registry_dir

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("filename", type=Path, nargs="?", help="Initial 3MF or STL. Its directory is the mesh root.")
    parser.add_argument("--state-dir", type=Path, default=Path.home()/".anchorscad"/"mcp-viewer")
    parser.add_argument("--trust-model", type=Path, help="Allow MCP to execute this trusted Python model with your privileges")
    parser.add_argument("--key", help="Optional discovery label")
    parser.add_argument("--http", action="store_true", help="Serve authenticated loopback MCP")
    parser.add_argument("--list-viewers", action="store_true", help="List live HTTP viewers and prune stale registrations")
    parser.add_argument("--json", action="store_true", help="Machine-readable viewer list")
    args = parser.parse_args()
    if args.list_viewers:
        async def listing():
            return await asyncio.to_thread(lambda: list(discover(registry_dir(), args.key)))
        entries = asyncio.run(listing())
        if args.json:
            print(json.dumps(entries))
        else:
            for item in entries:
                print(item["instance_id"], item["key"] or "-", item["endpoint"], item["initial_model"])
        return
    if not args.filename:
        parser.error("Choose a mesh file or --list-viewers")
    file = args.filename.resolve()
    if not file.is_file() or file.suffix.lower() not in (".stl", ".3mf"):
        parser.error("Launch with a 3MF or STL file")
    if args.trust_model and (not args.trust_model.is_file() or args.trust_model.suffix.lower() != ".py"):
        parser.error("--trust-model requires an existing Python file")
    token = os.environ.pop("ANCHORSCAD_MCP_TOKEN", "")
    if args.http and (len(token) < 32 or not token.isascii() or not token.isalnum() and
                      not token.replace("-", "").replace("_", "").isalnum()):
        parser.error("Set ANCHORSCAD_MCP_TOKEN to a random URL-safe secret of at least 32 characters")
    from .desktop import desktop
    with desktop(file, directory=args.state_dir) as (desk, root):
        control = desk.mcp
        control.configure(file, token=token, key=args.key, trusted=args.trust_model)
        if args.http:
            control.start()
        else:
            control.stdio = True
            control.toggle()
            server = create_server(desk, file.parent, trusted_model=control.trusted)

            def serve():
                try:
                    asyncio.run(server.run_stdio_async())
                finally:
                    desk.delivery.post(root.host.app.quit)

            Thread(target=serve, daemon=True, name="AnchorSCAD MCP").start()
        desk.host.module.run(root, desk.host, None)


if __name__ == "__main__":
    main()
