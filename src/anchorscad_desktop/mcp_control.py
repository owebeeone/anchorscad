"""Lifetime of one desktop's optional local MCP service, owned by the UI thread."""
import asyncio
from pathlib import Path
from secrets import token_urlsafe
from threading import Event, Thread

from grip_core import create_atom_value_tap as atom

from .grips import MCP_STATUS


class ViewerMCP:
    def __init__(self, desk):
        self.desk = desk
        self.status = atom(MCP_STATUS, initial=(False, False, "Off"))
        self.file = None
        self.token = ""
        self.key = None
        self.stdio = False
        self.trusted = None
        self.enabled = False
        self.worker = None
        self.generation = 0
        self.closed = False
        self.sessions = set()

    def session_changed(self, generation, session, connected):
        """Called on the UI queue. Ignore late messages from a retired listener."""
        if self.closed or (not self.stdio and generation != self.generation):
            return
        if connected:
            self.sessions.add(session)
        else:
            self.sessions.discard(session)
        self._update_indicator()

    def _update_indicator(self):
        if self.desk.host is not None:
            self.desk.host.caption_glow = self.enabled and bool(self.sessions)

    def configure(self, file, *, token="", key=None, trusted=None):
        self.file = Path(file).resolve()
        self.token = token
        self.key = key
        if trusted is not None:
            path = trusted.resolve(strict=True)
            self.trusted = (path, path.read_bytes())

    def toggle(self):
        if self.closed:
            return
        if self.stdio:
            self.enabled = not self.enabled
            self.generation += 1
            self._update_indicator()
            self.status.set((self.enabled, False, "Standard I/O" if self.enabled else "Tool access paused"))
        elif self.enabled:
            self.stop()
        elif self.worker is None:
            self.start()

    def start(self):
        if self.file is None or self.closed or self.worker is not None:
            return
        try:
            from .mcp_server import create_server, serve_http
            from .viewer_registry import registry_dir
        except ImportError:
            self.status.set((False, False, "Install the AnchorSCAD mcp extra to enable MCP."))
            return
        if self.token and (not self.token.isascii() or len(self.token) < 32 or
                           not self.token.replace("-", "").replace("_", "").isalnum()):
            self.status.set((False, False, "Invalid ANCHORSCAD_MCP_TOKEN. Check the launch environment."))
            return
        self.generation += 1
        generation = self.generation
        self.enabled = True
        self.status.set((True, True, "Starting local server..."))
        token = (self.token or token_urlsafe(32)).encode()
        self.stop_requested = Event()

        def started(endpoint):
            def update():
                if self.enabled and self.generation == generation:
                    self.status.set((True, False, endpoint))
            self.desk.delivery.post(update)

        async def run():
            server = create_server(self.desk, self.file.parent, http=True, trusted_model=self.trusted)
            shutdown = asyncio.Event()
            async def monitor():
                while not self.stop_requested.is_set():
                    await asyncio.sleep(.05)
                shutdown.set()
            watcher = asyncio.create_task(monitor())
            try:
                await serve_http(server, self.file, self.key, token, shutdown, registry_dir(),
                                 started=started, local_secret=not self.token)
            finally:
                watcher.cancel()

        def ended():
            if self.closed:
                return
            self.worker = None
            self.enabled = False
            self.sessions.clear()
            self._update_indicator()
            message = "Off" if self.stop_requested.is_set() else "Local server stopped unexpectedly."
            self.status.set((False, False, message))

        def serve():
            try:
                asyncio.run(run())
            finally:
                self.desk.delivery.post(ended)

        self.worker = Thread(target=serve, daemon=True, name="AnchorSCAD MCP")
        self.worker.start()

    def stop(self):
        self.enabled = False
        self.generation += 1
        self.sessions.clear()
        self._update_indicator()
        if self.worker is not None:
            self.status.set((False, True, "Stopping local server..."))
            self.stop_requested.set()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.stop()
        if self.worker is not None:
            self.worker.join(timeout=5)
