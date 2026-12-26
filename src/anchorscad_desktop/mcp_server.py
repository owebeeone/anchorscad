"""Launch or discover an AnchorSCAD desktop with Gryth MCP."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path

from .discovery import MESH_SUFFIXES
from .mcp_config import discovery_arguments


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("filename", type=Path, nargs="?", help="Initial 3MF, STL or GLB. Its directory is the mesh root.")
    parser.add_argument("--state-dir", type=Path, default=Path.home()/".anchorscad"/"mcp-viewer")
    parser.add_argument("--trust-model", type=Path, help="Allow MCP to execute this trusted Python model with your privileges")
    discovery_arguments(parser)
    parser.add_argument("--http", action="store_true", help="Serve authenticated loopback MCP")
    parser.add_argument("--list-viewers", action="store_true", help="List live HTTP viewers and prune stale registrations")
    parser.add_argument("--json", action="store_true", help="Machine-readable viewer list")
    args = parser.parse_args()
    if args.list_viewers:
        from gryth_pyrolyze.mcp_registry import discover

        entries = list(discover(args.discovery_dir, args.instance_name))
        if args.json:
            print(json.dumps(entries))
        else:
            for item in entries:
                print(item["instance_id"], item["instance_name"], item["endpoint"],
                      item["metadata"].get("initial_model", "-"))
        return
    if not args.filename:
        parser.error("Choose a mesh file or --list-viewers")
    file = args.filename.resolve()
    if not file.is_file() or file.suffix.lower() not in MESH_SUFFIXES:
        parser.error("Launch with a 3MF, STL or GLB file")
    if args.trust_model and (not args.trust_model.is_file() or args.trust_model.suffix.lower() != ".py"):
        parser.error("--trust-model requires an existing Python file")
    token = os.environ.pop("ANCHORSCAD_MCP_TOKEN", "")
    from gryth_pyrolyze.mcp import valid_token
    if args.http and not valid_token(token):
        parser.error("Set ANCHORSCAD_MCP_TOKEN to a random URL-safe secret of at least 32 characters")
    from .desktop import desktop
    with desktop(file, directory=args.state_dir, mcp_token=token,
                 discovery_dir=args.discovery_dir, instance_name=args.instance_name,
                 mcp_trusted=args.trust_model) as (desk, root):
        control = desk.mcp
        started = control.start() if args.http else control.start_stdio(on_exit=root.host.app.quit)
        if not started:
            parser.error(control.status.get()[2])
        desk.host.module.run(root, desk.host, None)


if __name__ == "__main__":
    main()
