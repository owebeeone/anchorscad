"""AnchorSCAD discovery defaults and per-launch tool permissions."""
from pathlib import Path

MCP_HELP = "https://github.com/owebeeone/anchorscad/blob/main/docs/EnablingMCP.md"


def discovery_directory(value=None):
    if value is None:
        return Path.home() / ".anchorscad" / "viewers"
    return Path(value).expanduser().absolute()


def discovery_arguments(parser):
    parser.add_argument("--discovery-dir", type=discovery_directory, default=discovery_directory(),
                        help="Private directory for this user's Gryth viewer registrations")
    parser.add_argument("--instance-name", help="Viewer name for registration or exact discovery filtering")


def viewer_config(file, discovery_dir, instance_name):
    from gryth_pyrolyze.mcp import MCPConfig

    return MCPConfig(
        name="AnchorSCAD", directory=discovery_directory(discovery_dir),
        instance_name=file.stem if instance_name is None else instance_name,
        extra="AnchorSCAD", help_url=MCP_HELP, label="Enable MCP for this viewer",
        scope="Connected clients can inspect models, capture model and window images, arrange tabs, "
              "press supported viewer buttons, change views and themes, "
              "use undo and open meshes from the initial model folder.",
    )


def register_tools(desk, file, *, token, trusted):
    approved = None
    if trusted is not None:
        source = Path(trusted).resolve(strict=True)
        if source.suffix.lower() != ".py" or not source.is_file():
            raise ValueError("Choose an existing Python file to trust")
        approved = source, source.read_bytes()

    def install(server, desk, ui):
        # The SDK and tool schemas are only needed once a session starts.
        from .mcp_tools import install as install_tools
        install_tools(server, desk, ui, folder=file.parent, trusted_model=approved)

    desk.mcp.configure(token=token, metadata={"initial_model": file.name})
    desk.mcp.register(install)
