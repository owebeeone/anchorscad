# AnchorSCAD desktop viewer requirements (draft)

The [product vision](DesktopViewer-Vision.md) starts with opening one file.
Inspection, editing and integrations appear only when requested.
See the [technical design](DesktopViewer-Design.md) for the current prototype,
scene contracts and staged delivery.

## Product decisions and proposals

- **Settled** — Target Python 3.12+ for the next AnchorSCAD release. Keep
  `anchorscad_models` and its import paths. Keep `anchorscad-core` independently
  installable and free of desktop dependencies.
- **Proposed** — Ship the desktop with the existing AnchorSCAD product via
  `anchorscad[desktop]`. Use one command, `anchorscad <filename>`. Confirm the
  extra name, launcher and Python model discovery rules during prototyping.

## Mandatory GRIP-only application architecture

All viewer application UI must live in Gryth tab-based modules, including
tools shown in detached windows. Read application information through
`use_grip`. GRIP contexts and taps own reactive state and updates. Route
actions through that context so every following view sees the same change.
Viewer application, tab and plugin code must never import or use
`use_state`, `use_effect` or `use_memo`, even through aliases. Only necessary
Gryth framework integration in `src/anchorscad_desktop/_gryth_integration/`
may receive an explicit exception for one file, line and hook with a written
reason. The allowlist starts empty. Application and plugin code is ineligible.

Keep all first-party viewer Python code under `src/anchorscad_desktop/`.
The architecture test in `tests/test_desktop_grip.py` checks this tree for
forbidden hooks. If the package moves or splits, update the test scope in
the same change. User CAD scripts, model libraries and external framework
or native internals are outside scope. Review UI placement and GRIP data
flow separately from the automated hook check.

### Project history and view state

Each project owns one in-memory YIDL Undoable `UndoRedoManager` shared by
its views. Group each logical gesture into one transaction. Deliver YIDL
notifications through Gryth's existing UI queue. The current multi-file
desk uses one managed graph with per-value subscriptions. Publish distinct
GRIP values for camera, visibility, selection and history availability.
Glial saves the latest restorable values. Gryth owns desk layout.

The [undo and view state design](DesktopViewer-Undo.md) specifies event
ordering, rollback, disposal and acceptance tests.

## 1. Open and inspect one file

The [input discovery CLI](DesktopViewer-Discovery.md) is the first step.
In the model explorer, list AnchorSCAD shapes in definition order and
PythonOpenSCAD models in declared list order. Initially select the last
model. Offer examples within each shape. Switching A/B/A must reuse A
without rerunning the module. Refresh creates a new document revision
with an empty build cache. Never cache failed builds.

Build the first Qt 6 prototype as a PyRolyze Gryth viewer plugin. Open one
file in a fitted 3D view with orbit, pan, zoom and fit. A title-bar button
slides in a contextual menu. Dismiss it to return to the unobstructed view.
Keep the explorer, editor and inspectors closed at launch. Register the
built-in Gryth Settings plugin and make it available on demand. Until the
viewport exists, the desktop prototype opens Model Explorer first.

| Input | Acceptance check |
| --- | --- |
| Standalone PythonOpenSCAD `.3mf` | Open a two-material fixture without its project. Verify both regions, colours and relative placement in the fitted view. |
| Standalone `.stl` | Fit a single mesh, move the camera and restore the fitted view. |
| AnchorSCAD or PythonOpenSCAD `.py` | Explain that loading runs Python with user privileges. Before importing or running untrusted code, offer a trust decision. Cancelling executes nothing. Verify one trusted fixture of each kind renders its default model or example. |

Treat mesh files as inert data. Never run embedded code or load a companion
script. Mesh geometry is read-only. Verify that mesh menus omit Python
editing and execution. Report unsupported files and load failures clearly.

## 2. Inspect and export on demand

- Isolate each named 3MF material region and restore the assembly. Show
  reference helpers separately where available. Toggling helpers must leave
  printable geometry unchanged. Standalone files need no source or helpers.
- Offer PNG for the current view only on request. Check framing, camera and
  visible helpers. Offer 3MF and STL where printable geometry is available.
  Reopen a PythonOpenSCAD 3MF export and verify region names, colours and
  placement. Exclude helpers from print exports. Explain material loss for
  STL and avoid inventing materials when converting a mesh.
- Compare a live model and a standalone export side by side. Link cameras
  independently of model selection. Orbit, pan or zoom either view and
  verify matching framing in both.

## 3. Open an authoring workspace

Use the menu to dock a file explorer on the left, editable Python tabs in
the centre, a viewport on the right and inspectors below. Allow tools to
tear out and redock. On narrow windows collapse side and lower panes into
drawers, then tab the editor and viewport. Preserve edits and view state.

Connect Gryth plugins through the GRIP context graph. Taps provide values
for grips such as file, revision, shape, example, evaluated model, selection,
source location, generated resources and camera. Each instance queries its
context through `use_grip` and receives live values via drips. Avoid direct tab wiring.
Display whether each instance follows the active context or pins a specific
view, example and revision.

**Acceptance checks**

- Edit and save two Python files. List examples per shape and run two.
  Verify the model and generated resources correspond to the chosen example.
  Show shared diagnostics on failure and mark retained results stale.
- Pin one viewport and leave a second following. Switch files, resize, tear
  out and redock. Only the following view should change its model.
- Select a connection in the anchor graph and identify both endpoints in
  the model. Select a 2D path segment built in an imported helper and open
  its defining Python file at the actual construction line.
- Display generated OpenSCAD read-only. Use shared diagnostics without a
  dedicated OpenSCAD errors pane. Later, when provenance is available,
  navigate from a 3D selection or generated statement to its source path
  and line. Report missing or ambiguous mappings without guessing.

## 4. Save and resume projects

Gryth owns desk layout. Use Python Glial with GRIP to persist the last
selected model per file now. Later restore camera, visibility, active
example and file, project and view bindings in their own scopes. Validate
identifiers against the current document and rebuild geometry from trusted
inputs. Never persist arbitrary Python objects, geometry or execution consent.

Desktop Gryth already supports saving and restoring a single desk.
AnchorSCAD would manage project membership, a saved desk per project and
the state of its viewer plugins. Start with one active project at a time.
Keep single-file viewing free of project setup. Offer a project switcher
with a proposed recent thumbnail and optional “where I left off” note
for each project.

**Acceptance checks**

- Add two files to project A. Move views between regions, tear out a tool
  and redock it. Select an example, orbit the model and isolate a region.
  Switch to B and back. Verify independent layouts, tabs, camera, selected
  example and inspection state. Preserve unsaved edits or let the user
  resolve them or cancel before switching.
- Restart by opening A's other file with `anchorscad <filename>`. Restore
  A's desk and focus that file without duplicating its tab. Keep the Python
  trust checks in force. If several projects own the file, offer a choice.

### Future nice-to-have requiring a Gryth extension

Support simultaneous main project windows and dragging file tabs or tools
between projects. Test with an edited tab and a pinned inspector. Verify
that the path on disk and unsaved buffer remain intact. Preserve the
intended GRIP binding or require explicit confirmation before rebinding.
If the destination cannot honour the binding, allow cancellation with
the original view intact.

## 5. Validate desktop providers and rendering

Evaluate Metal on macOS and OpenGL on Windows and Linux using the same
multi-material scene. Check picking, camera alignment, PNG output and
viewport recovery after redocking. Repeat embedding and tear-out tests
with Tk and, on macOS, AppKit. Record blockers before promising support
beyond the initial Qt 6 prototype.

## 6. Propose filament assignments and optional handoff

1. Automatically match model materials to available filaments. Test a
   unique match, an ambiguous match and a missing filament. Show each
   proposal, accept overrides and leave uncertain assignments unresolved.
   Allow portable 3MF export regardless of assignment status.
2. Separately validate PrusaSlicer and OrcaSlicer by version. Check region
   import and filament assignment transfer independently. Treat slicer
   settings as target-specific. Report unresolved or unsupported mappings
   for manual review. Offer explicit handoff of the exported 3MF only for
   validated targets. Never initiate printing.

## 7. Optional MCP access

Propose an opt-in Gryth plugin for Codex and other MCP clients. Scope each
session to an authorised GRIP context. If using HTTP, bind only to loopback,
require authentication and validate the Origin against an allowlist.
Reject unauthorised requests and access outside the granted context.

Expose model inspection and camera controls for standalone meshes. For
trusted source models, expose only declared editable parameters with their
actual units and constraints. Reject undeclared edits, incompatible units
and arbitrary graph writes. Use the same undoable command as the UI.

**Acceptance scenario** — Pin a bracket view, example and revision. Preview
a 2 mm increase to its declared wall thickness without modifying the source.
Switch tabs and compare the pinned original and preview at the same camera.
Discard must leave the source unchanged. Apply must check the pinned
revision at commit time, update only that target and undo in one step.
Change the source before applying and verify the stale preview is rejected.

### Backlog — Open additional Python models through MCP

- [ ] Let a connected client request another AnchorSCAD or Python OpenSCAD
  file in the running viewer. Let the user approve a file or project folder
  and its interpreter in the viewer. Keep execution permissions separate
  from mesh access and reject paths outside the approved scope.
- [ ] Verify that a viewer launched with Coupling can open Anton Fit using
  the workzone virtual environment without restarting or losing other views.
  Verify that declining the request leaves the workspace unchanged.
