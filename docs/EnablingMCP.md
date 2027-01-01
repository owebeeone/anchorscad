# Enable MCP in the desktop viewer

The Model Context Protocol (MCP) lets an AI client inspect and control an open
AnchorSCAD viewer. AnchorSCAD 0.1.7 and later include MCP support. It is
disabled each time you launch the desktop viewer.

If you have an older version or Settings reports missing dependencies, close
the viewer and upgrade in the Python environment that runs it.

```sh
python -m pip install --upgrade anchorscad
```

## Enable MCP for this session

Open the viewer. In **Settings → Model Context Protocol**, select
**Enable MCP for this viewer**. When it is on, Settings shows the local server address.

Connected clients can inspect models, capture images, change views and themes,
use undo and open meshes from the initial model's folder. Turn the switch off
to stop access.

## Start the viewer with MCP enabled

Pass `--mcp` to start the same local server at launch. Give the viewer a name
so your client can find it. In another terminal, list the matching sessions.

```sh
anchorscad-desktop --mcp --instance-name "Bench A" model.3mf
anchorscad-mcp --list-viewers --instance-name "Bench A" --json
```

The viewer generates a session credential unless you supply
`ANCHORSCAD_MCP_TOKEN` in its environment. The flag applies only to this
launch. You can stop the server from Settings without closing the model.

## Connect a client

See [the MCP guide](../dev-docs/DesktopViewer-MCP.md) for client configuration,
viewer discovery and credentials.
