# Local viewer MCP prototype

AnchorSCAD registers its model and view tools with Gryth. Gryth provides
the Settings switch, transport, discovery, theme tools and GRIP graph.
A standard installation includes the MCP SDK. From the repository root,
run `uv pip install .` in your development environment. Launching the desktop
viewer leaves MCP disabled unless you pass `--mcp` or enable it in Settings. The dedicated
MCP commands below explicitly start a session.

## Dedicated standard I/O viewer

Configure an MCP client to run
the environment's Python executable with these arguments, substituting an
absolute path to a mesh in a directory you are willing to share.

```text
-m anchorscad_desktop.mcp_server /absolute/path/to/model.3mf
```

This starts a dedicated viewer using standard input and output. No network
listener is opened. The initial mesh directory and its descendants are the
scope for open_mesh. Models manually added in this dedicated viewer become
visible to the client too. Keep private models in separate viewer processes.
By default the server cannot launch Python models. The optional launch
argument `--trust-model /absolute/path/to/model.py` enables the no-argument
`open_trusted_model` tool for that one file. It executes with your privileges
using the viewer interpreter. Trust its imports and environment as well.
Changes to the main file require relaunch. Dependencies are not frozen. User-visible edits and history are
shared with the person operating this window. Closing the MCP connection
requests shutdown of this dedicated window.

Use list_models to find the view_id and revision. Pass both to inspect_view,
set_camera, set_parts, set_display and capture_view. Use exact paths from
inspect_view for part commands. Capture returns a transparent PNG render.
show_model focuses an available model. grip_graph returns topology without
raw values. history changes the shared desk timeline, including manual edits.

## Application themes

Use `list_themes` to discover available IDs, labels and colour schemes.
`get_theme` returns the current theme. Call `set_theme` with
`{"theme":"Solarized Light"}` or `{"theme":"solar"}`. The change applies
to this viewer's entire desktop, preserves colour overrides and saves on
normal exit. Use separate state directories for independent preferences.

## Discoverable viewers

Both launch commands take `--discovery-dir` and `--instance-name`.
AnchorSCAD defaults to `~/.anchorscad/viewers` and the initial model filename
without its extension. Use a private directory that you own. Keep the
discovery directory separate from the model and state directories.

To open the ordinary desktop with a named registration, run

```sh
anchorscad-desktop --discovery-dir ./viewers --instance-name "Bench A" Spindle.3mf
```

In Settings, select **Model Context Protocol → Enable MCP for this viewer**.
To start with MCP enabled, add `--mcp` to the desktop command instead.

```sh
anchorscad-desktop --mcp --discovery-dir ./viewers --instance-name "Bench A" Spindle.3mf
```

Without the flag, the switch starts off. Switching it off stops the HTTP listener
and removes the registration without closing the desktop. Switching it on
again creates a new runtime instance ID. In a standard I/O session the
switch pauses tool access while keeping the transport connected.

For a dedicated HTTP viewer, supply `ANCHORSCAD_MCP_TOKEN` through the
launch environment using a fresh random URL-safe secret of at least 32
characters. Pass it to the trusted local MCP client as a bearer token.
Keep it out of command arguments, registry metadata and logs.

```sh
anchorscad-mcp --http --discovery-dir ./viewers --instance-name "Bench B" --state-dir ./viewer-state SpacerStack.3mf
anchorscad-mcp --list-viewers --discovery-dir ./viewers --json
anchorscad-mcp --list-viewers --discovery-dir ./viewers --instance-name "Bench B" --json
```

Gryth binds an IPv4 loopback port and rejects browser origins. Discovery
returns HTTP registrations with `instance_id`, `instance_name`, `pid`,
`endpoint`, `started_at` and `metadata`. AnchorSCAD supplies
`metadata.initial_model`. Discovery prunes abandoned registrations.
Names are exact filters and may match multiple running viewers. Match the
runtime ID and process, verify the expected loopback endpoint and recheck
discovery immediately before connecting. Never send credentials to an
untrusted address.

When Settings or `--mcp` starts HTTP without a launch token, Gryth generates a
per-session credential. After verifying the registration, a trusted
same-user client can use `gryth_pyrolyze.mcp_registry.local_token(directory, instance_id)`
with the same discovery directory. Windows uses DPAPI and Unix restricts
the credential file to its owner. Other processes running as that user
may have access. The listing contains no credentials.

## Arrange viewers

Use `list_models` to get the loaded view targets. Pass an ordered list of
objects containing `view_id` and `revision` to `arrange_views` as `targets`.
Choose `columns`, `rows`, `grid` or `tabs` for `layout`. A detached window
must be docked explicitly before it can be included. Use `new_view` with
a view ID and revision to duplicate a model view first. This preserves
its initial camera and display settings and respects existing sharing.
Layout operations move tabs and are separate from model undo history.
Use `detach_view` and `dock_view` with a view ID and revision to float a viewer or return it to its home pane.

## Inspect and operate the desktop

With Gryth's workspace extension installed, use these tools on the same
authenticated connection as the model tools. Check the MCP tool list for
availability. Earlier Gryth packages such as 0.1.4 lack this extension.

- `inspect_workspace` returns the docking tree, active tab, selected tab per
  region, floating tabs and their home regions. A model tab and its associated
  panels share a `context` containing the view ID and model revision.
- `manage_tab` takes a numeric `tab_id` and an action. Use `focus`, `detach` or
  `dock` directly. Supply a destination `region` for `move` or `split`. A split
  also needs an `edge` of `left`, `right`, `above` or `below`. Pass the workspace
  revision to reject stale layout edits. Dock floating tabs before moving them.
- `capture_window` returns a PNG of the viewer with its controls. Omit
  `tab_id` for the main window or pass a floating tab ID for its window.
  Use `capture_view` for the model alone. Images can include filenames and
  other visible information in the application window.
- `list_buttons` takes a selected or floating tab ID. Use `press_button` with
  the same `tab_id` and a returned `button_id`. For example, expand
  `assembly.tools` if necessary, press `assembly.lighting`, then inspect the
  workspace and press `assembly.add-light` on the new panel. Query again
  after each action to allow UI updates. Only approved viewer, display and
  lighting controls are available. File pickers, execution and permissions
  remain under local control.
