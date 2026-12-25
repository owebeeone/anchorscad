# Enable MCP in the desktop viewer

The Model Context Protocol (MCP) lets an AI client inspect and control an open
AnchorSCAD viewer. It is optional and needs extra packages. If Settings says
**Install the AnchorSCAD mcp extra to enable MCP**, follow these steps.

## 1. Install the extra

Close the viewer. Install into the **same Python environment** that runs it.

```sh
python -m pip install "anchorscad[desktop,mcp]"
```

If you use `uv`, name that environment's Python executable.

```sh
uv pip install --python /path/to/environment/python "anchorscad[desktop,mcp]"
```

Running from a source checkout? Follow the
[development setup](../dev-docs/DesktopViewer-MCP.md), which also covers the
matching `pyrolyze-gryth` checkout.

## 2. Turn it on

Open the viewer. In **Settings → Model Context Protocol**, select
**Enable MCP for this viewer**. The switch starts off each time you launch the
viewer. When it is on, Settings shows the local server address.

Connected clients can inspect models, capture images, change views and themes,
use undo and open meshes from the initial model's folder. Turn the switch off
to stop access.

## 3. Connect a client

See [the MCP guide](../dev-docs/DesktopViewer-MCP.md) for client configuration,
viewer discovery and credentials.
