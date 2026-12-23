# Local viewer MCP prototype

Install the desktop and mcp extras together. Configure an MCP client to run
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

For a dedicated localhost endpoint, set ANCHORSCAD_MCP_TOKEN in the launch
environment to a fresh random URL-safe secret (at least 32 characters).
Pass it to the trusted local MCP client as a bearer token. Keep it out of
command arguments, the registry and logs. Use separate state directories
for simultaneous instances.

```text
anchorscad-mcp --http --key spindle --state-dir ./viewer-state Spindle.3mf
anchorscad-mcp --list-viewers --json
anchorscad-mcp --list-viewers --key spindle --json
```

The asyncio server binds a system-assigned IPv4 loopback port. It rejects
browser origins. The registry under ~/.anchorscad/viewers contains endpoint
metadata for HTTP viewers only. Each process holds an exclusive lock on its
own sidecar. Discovery tries a shared lock and removes abandoned registrations.
A lock conflict establishes occupancy only. A key is a filter and can match
multiple viewers. Use the instance ID to disambiguate and recheck discovery
before connecting. Do not forward credentials to untrusted addresses.
The client must connect separately to each endpoint. Existing desktop
processes do not gain a listener.

## Live Settings switch

In an ordinary desktop with the MCP extra installed, choose Settings,
then Model Context Protocol and Enable MCP for this viewer. The default
is off each launch. Switching off stops the HTTP listener and removes its
registration without closing the desktop. In stdio sessions switching off
pauses tools while keeping the client transport connected.

If no launch token is configured, enabling HTTP from Settings creates
a random per-session credential. A trusted same-user local client can
obtain it with `anchorscad_desktop.viewer_registry.local_token(instance_id)`
after matching the specific registration. Windows protects this with
DPAPI and Unix restricts the credential file to the user. Any process
running as the same user may have access. No credential is printed in
the discovery listing. Switching back on creates a new registration.

## Arrange viewers

Use `list_models` to get the loaded view targets. Pass an ordered list of
objects containing `view_id` and `revision` to `arrange_views` as `targets`.
Choose `columns`, `rows`, `grid` or `tabs` for `layout`. A detached window
must be docked explicitly before it can be included. Use `new_view` with
a view ID and revision to duplicate a model view first. This preserves
its initial camera and display settings and respects existing sharing.
Layout operations move tabs and are separate from model undo history.
Use `detach_view` and `dock_view` with a view ID and revision to float a viewer or return it to its home pane.
