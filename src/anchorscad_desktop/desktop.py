"""Open STL, portable 3MF and trusted Python models in one Gryth desktop."""

import asyncio
from contextlib import contextmanager


@contextmanager
def desktop(filename, selected=None, directory=None, *, python=None, trust_python=False):
    import pyrolyze  # Install the component import hook before loading the plugins.
    from .discovery import Document
    from .workspace import ViewerDesk
    from functools import partial
    from pyrolyze_qt6.extensions.interactions import desktop_events

    desk = ViewerDesk(directory)
    try:
        path = filename.path if isinstance(filename, Document) else filename
        desk.load(path, selected, python=python, trusted=trust_python)
        root = desk.mount()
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
    from .__main__ import input_parser

    parser = input_parser(__doc__)
    parser.add_argument("--python", "--venv", help="trusted Python executable or venv directory")
    args = parser.parse_args(argv)
    try:
        with desktop(args.filename, args.model, args.state_dir, python=args.python,
                     trust_python=args.trust_python) as (desk, root):
            desk.host.module.run(root, desk.host, None)
    except ModuleNotFoundError as exc:
        parser.error(f"Missing desktop dependency {exc.name}. See DesktopViewer-Discovery.md.")
    except Exception as exc:
        parser.error(f"Could not open {args.filename}: {exc}")
