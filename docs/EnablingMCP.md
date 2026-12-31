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

## Connect a client

See [the MCP guide](../dev-docs/DesktopViewer-MCP.md) for client configuration,
viewer discovery and credentials.
