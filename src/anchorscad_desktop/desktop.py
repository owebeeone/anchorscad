"""Open STL, portable 3MF and trusted Python models in one Gryth desktop."""

import asyncio
from contextlib import contextmanager
from pathlib import Path

from .mcp_config import discovery_arguments, register_tools, viewer_config


@contextmanager
def desktop(filename, selected=None, directory=None, *, python=None, trust_python=False,
            discovery_dir=None, instance_name=None, mcp_token="", mcp_trusted=None):
    import pyrolyze  # Install the component import hook before loading the plugins.
    from .app_icon import app_icon
    from .discovery import Document
    from .workspace import ViewerDesk
    from functools import partial
    from pyrolyze_qt6.extensions.interactions import desktop_events

    path = Path(filename.path if isinstance(filename, Document) else filename).resolve()
    desk = ViewerDesk(directory, mcp=viewer_config(path, discovery_dir, instance_name))
    try:
        register_tools(desk, path, token=mcp_token, trusted=mcp_trusted)
        desk.load(path, selected, python=python, trusted=trust_python)
        root = desk.mount()
        root.host.app.setWindowIcon(app_icon())
        try:
            with desktop_events(desk, root, suffixes=(".stl", ".3mf", ".py"),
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


def main(argv=None):
    import os
    from .__main__ import input_parser
    from .app_icon import identify_app

    parser = input_parser(__doc__)
    parser.add_argument("--python", "--venv", help="trusted Python executable or venv directory")
    discovery_arguments(parser)
    args = parser.parse_args(argv)
    identify_app()
    token = os.environ.pop("ANCHORSCAD_MCP_TOKEN", "")
    try:
        with desktop(args.filename, args.model, args.state_dir, python=args.python,
                     trust_python=args.trust_python, mcp_token=token,
                     discovery_dir=args.discovery_dir, instance_name=args.instance_name) as (desk, root):
            desk.host.module.run(root, desk.host, None)
    except ModuleNotFoundError as exc:
        parser.error(f"Missing desktop dependency {exc.name}. See DesktopViewer-Discovery.md.")
    except Exception as exc:
        parser.error(f"Could not open {args.filename}: {exc}")
