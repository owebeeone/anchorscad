"""Open STL, portable 3MF, GLB and trusted Python models in one Gryth desktop."""

import asyncio
from contextlib import contextmanager
from pathlib import Path
import sys

from .discovery import MESH_SUFFIXES
from .mcp_config import discovery_arguments, register_tools, viewer_config


def start_python(path, python, directory, trusted):
    """Start the model's own Python now, before the slow desktop imports."""
    from glial import Store
    from .selection import remembered, state_directory
    from .worker import PythonWorker

    saved = remembered(Store(state_directory(directory)), path)
    return PythonWorker(path, python or saved.get("python"), trust_python=trusted, wait=False)


@contextmanager
def desktop(filename, selected=None, directory=None, *, python=None, trust_python=False,
            discovery_dir=None, instance_name=None, mcp_token="", mcp_trusted=None):
    from .discovery import Document

    path = Path(filename.path if isinstance(filename, Document) else filename).resolve()
    # Importing the model's libraries takes as long as importing the desktop, so do both at once.
    worker = start_python(path, python, directory, trust_python) if path.suffix.lower() == ".py" else None
    try:
        import pyrolyze  # Install the component import hook before loading the plugins.
        from .workspace import ViewerDesk
        from functools import partial
        from pyrolyze_qt6.extensions.interactions import desktop_events

        desk = ViewerDesk(directory, mcp=viewer_config(path, discovery_dir, instance_name))
    except BaseException:
        if worker:
            worker.process.kill()
            worker.close()
        raise
    try:
        if worker:
            desk.begin(path, selected, python=python, worker=worker)
        register_tools(desk, path, token=mcp_token, trusted=mcp_trusted)
        if not worker:
            desk.load(path, selected)
        root = desk.mount()
        try:
            with desktop_events(desk, root, suffixes=(*MESH_SUFFIXES, ".py"),
                                on_open=partial(desk.manage, "open"), on_history=desk.timeline.navigate):
                yield desk, root
        finally:
            desk.host.close()
            root.close()
    finally:
        try:
            desk.finish()
        finally:
            asyncio.run(desk.shutdown())


def identify_app():
    """Give Windows a taskbar identity. Otherwise it groups the viewer with Python.

    This belongs to the process, so it must run before the first window opens.
    """
    if sys.platform == "win32":
        from ctypes import windll

        windll.shell32.SetCurrentProcessExplicitAppUserModelID("owebeeone.AnchorSCAD.Viewer")


def main(argv=None):
    import os
    from .__main__ import input_parser

    parser = input_parser(__doc__)
    parser.add_argument("--python", "--venv", help="trusted Python executable or venv directory")
    parser.add_argument("--mcp", action="store_true",
                        help="Start authenticated loopback MCP for this viewer at launch (default off)")
    discovery_arguments(parser)
    args = parser.parse_args(argv)
    identify_app()
    token = os.environ.pop("ANCHORSCAD_MCP_TOKEN", "")
    try:
        with desktop(args.filename, args.model, args.state_dir, python=args.python,
                     trust_python=args.trust_python, mcp_token=token,
                     discovery_dir=args.discovery_dir, instance_name=args.instance_name) as (desk, root):
            if args.mcp and not desk.mcp.start():
                parser.error(desk.mcp.status.get()[2])
            desk.host.module.run(root, desk.host, None)
    except ModuleNotFoundError as exc:
        parser.error(f"Missing desktop dependency {exc.name}. See DesktopViewer-Discovery.md.")
    except Exception as exc:
        parser.error(f"Could not open {args.filename}: {exc}")
