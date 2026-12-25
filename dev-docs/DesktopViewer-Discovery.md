# Desktop input discovery

The headless entry point for the [viewer requirements](DesktopViewer-Requirements.md)
is a reporting CLI. It does not render, open a window or parse mesh contents.

```powershell
anchorscad part.stl
anchorscad assembly.3mf
anchorscad --trust-python bracket.py
anchorscad --trust-python --model 0 bracket.py
```

Use `python -m anchorscad_desktop` in place of the installed command if
preferred. Supply exactly one file. Extensions are case-insensitive.
STL and 3MF dispatch uses only the filename and file existence. Native
SCAD is unsupported. Errors exit with status 2.

## Qt 6 desktop viewer

Install with `python -m pip install "anchorscad[desktop]"`. From the repository root, run

```powershell
anchorscad-desktop dev-docs/viewer-samples/Spindle.3mf
```

The [sample spindle](viewer-samples/Spindle.3mf) is a portable PythonOpenSCAD
export with eleven parts and six materials. The [viewer screenshot](viewer-samples/Spindle.png)
shows the retainer selected. The renderer uses a desktop OpenGL 3.3 context
through ModernGL. A standalone file does not import Python CAD models.

### Open, compare and close models

Click **AnchorSCAD** at the top left to slide the navigation pane over
the workspace. Click the same button again, choose **Close menu**, or
select an action to dismiss it. The canvas keeps its size.

Expand **Tools** and choose **Open** in the viewport or **Open file** in the dockable **Models**
tab. You can also drop one or more local 3MF, STL or Python files onto the
main window or a floating tab. Python still requires confirmation before
execution. Cancelling one prompt leaves the other files in the drop available
to open. Each new model has its own Gryth plugin, camera, selection, visibility
and Parts tools. New models open as focused tabs in the main pane.
Choose **Compare** to move the current tab alongside the others or drag
tabs to rearrange, float or redock them. Drag the dotted Tools handle to
move the palette. Click Tools to collapse or expand it. Each model remembers
its palette position and expansion state on normal close. A smaller viewport
keeps the palette within reach. In **Settings → Viewport**, clear **Show model
title in 3D views** to hide the label under the tabs across all models. This
preference survives restart. Clicking a model in **Models** or
opening the same file again focuses its existing view, including a floating
window. Separate command launches start separate desktops.

- **Models** groups available models and examples by file. Selecting a new
  entry builds it once. Closing its viewport tab keeps the model loaded.
  **Unload** closes that model's tabs and releases its live view, renderer,
  undo stack and Python build cache. **Close file** also releases the source,
  shared mesh data and any Python worker. Neither action changes files on disk.
- **Parts** targets the model whose toolbar you used. Repeating the action
  focuses the existing tab. Click **+** beside the grouping selector for an
  additional Parts tab, e.g. Assembly and Materials for one model. Select a
  part, subtree or material, or click geometry to highlight it. Click empty
  space to clear selection.
- Toggle a checkbox to show or hide a part or group. A dash means partial
  visibility. Right-click for **Isolate** or **Restore All**. The viewport
  palette also restores everything.
- Left-drag to rotate, right-drag to pan. Drag down with the middle button
  or both left and right buttons to zoom in, up to zoom out. The wheel also
  zooms. **Fit** frames visible geometry.
- The viewport follows the active Gryth theme. In **Settings > Plugin
  colors > 3D viewport background**, pick a colour or enter a hex value
  and click **Apply**. **Reset** restores that theme's canvas colour.
  **PNG** includes this background and excludes the tools and labels.
  The theme and its per-theme colours persist across files.
- A Python file loads in its own process while the window opens. The
  bottom of the window shows its progress. If the file fails, the error
  and **Try again** appear there. Files opened later still wait for the build.
- The window reopens with the size and position it had when it was last
  closed, whichever file you open. If that monitor is gone, it moves to
  one that is connected.
- Glial saves the camera and visibility per file and model, including the
  Python interpreter and example in the identity. On a changed revision,
  refit and restore only unambiguous hidden names. No geometry, Python
  objects, trust or undo history are saved. Use `--state-dir` for isolation.

### Arrange views and Parts panels

Drag the **Parts** tab out of the main window to keep the part list on a second monitor. Selecting a row still highlights the matching geometry in its original view. Double-click the blue **Drag to dock** handle to return Parts to its previous pane, or drag the handle over the main window to choose a new location.

Choose **Tools → New view** to split the current viewer and open a second view of its model. A wide viewer splits side by side and a tall one splits top and bottom. It copies the current camera, selection and visibility and reuses the geometry without running Python again. **Tools → Parts** opens the matching panel. The viewer and its Parts tab have the same number, such as ① or ②.

By default the views work independently. Open **Sharing ▾** at the top of Parts when two or more views of the same model are open. Click as many options as you need, then press **Esc** or click outside the menu.

| Switch | What stays in sync |
| --- | --- |
| **Share selection** | Picking, highlighting and clearing the selection |
| **Share visibility** | Showing, hiding, isolating and restoring parts |
| **Share camera** | Rotation, pan, zoom and Fit |

Enabling a switch copies that setting from the current panel’s view to every other view of the same model. Turning it off leaves each view where it is. For example, enable only **Share camera** and hide the retainer in ② to inspect the bearing while keeping ① assembled.

> If the Parts pane is too short, scroll the whole panel to reach the controls and tree.

**Split** in the AnchorSCAD menu moves an existing tab into a separate pane. Use **New view** when you want to keep the original in place. Extra views last for the current session.

### Shared Undo and Redo

Use **Ctrl+Z**, **Ctrl+Y** or **Ctrl+Shift+Z** in this desktop, including
floating tabs. Text editors keep their own shortcuts. Tools and Models
also provide buttons. History follows edit order across models, including
selection, clearing selection, visibility, Fit, camera gestures (one drag
or a burst of wheel ticks), model and example changes in Models, opening
another file, unloading, closing a file and viewport colour overrides.

In **Settings > Undo history > Maximum undo steps**, enter a whole number
or choose **Unlimited**. The default is 500. Zero disables undo and redo.
**Reset to 500** stages the default. Click **Apply** to save and resize
the current desk's history. Confirm any permanent loss of steps. This
preference applies to all files in the same viewer state directory.

Undo can restore previously built geometry from memory. It never imports
Python or calls a builder. A restored closed Python file has no running
worker. Close and reopen it with trust to build additional designs.
The [managed workspace](DesktopViewer-Undo.md) stores resource IDs in YIDL.
The desk keeps built geometry in memory until the desk closes, including
geometry from discarded redo branches.
Startup, tab focus and placement, closing a tab without unloading its
model, palette movement, grouping, general Gryth settings, and PNG writes
are outside history. Undo cannot reverse Python side effects.

### Inputs and Python environments

```powershell
anchorscad-desktop part.stl
anchorscad-desktop dev-docs/viewer-samples/Spindle.3mf
anchorscad-desktop --trust-python dev-docs/viewer-samples/Coupling.py
anchorscad-desktop --trust-python --model 0 dev-docs/viewer-samples/Shapes.py
anchorscad-desktop --trust-python --venv .venv model.py
anchorscad-desktop --trust-python --python .venv/Scripts/python.exe model.py
```

For a comparison, start the spindle and use **Open** to select
[Coupling.py](viewer-samples/Coupling.py). Review it before approving
execution. Choose **Flange** in Models to see the other design. The
[AnchorSCAD examples](viewer-samples/Shapes.py) include an enclosure and
a spacer.

The trust dialog shows the remembered interpreter or the viewer's default.
Choose **Open** only if you trust both the file and interpreter. Use
**Change Python** to enter another venv folder or executable. The path
is remembered per file. Use
**Models > Change Python** to switch. Each newly loaded Python file
requires confirmation or the desktop CLI flag. A separate interpreter
runs discovery and builds for that document. It uses isolated Python
startup, JSON messages and numeric triangle buffers. It does not activate
or install packages. **This is not a sandbox.** The environment needs
Python 3.12+, NumPy, PythonOpenSCAD with its Manifold material pipeline,
AnchorSCAD Core for AnchorSCAD models, and the file's own dependencies.
Opening and building are synchronous, so complex models may pause the UI.
Close and reopen a file to reload changed source and imports.

- ASCII and binary STL use millimetres and a neutral material. Multiple
  ASCII solids are parts of one model.
- Portable 3MF uses the AnchorSCAD 3MF parser and schema. Each printable
  top-level build item is a model. Components and material regions stay
  together. File-wide nonprinting build references start hidden. Build
  transforms are supported. Required extensions and component transforms
  are rejected. The first printable item opens initially.
- Python solids use PythonOpenSCAD material regions, including nonphysical
  helpers when provided. Uniform colours survive. Mixed colours within one
  region use a neutral swatch. Use separate LazyUnion children for distinct
  materials. The viewer requires 3D solids.

## Trust and model explorer

Only use `--trust-python` with code and dependencies you trust. Discovery
runs the file as an imported module with your privileges, including all
top-level side effects. A main guard stays inactive. No saved selection
authorises execution. Regular packages with `__init__.py` support relative
imports. Standalone scripts can import siblings.

- AnchorSCAD uses Core's `find_all_shape_classes` to exclude imported
  shapes. Display local classes once in module definition order, with
  each shape's own examples.
- PythonOpenSCAD uses a nonempty `PYTHONOPENSCAD_MODELS` list in list
  order. Entries are `PoscBase` nodes or synchronous builders callable
  without arguments. Validate the returned node only on build. A legacy
  `MODEL` node is used only when the list is absent. Reject mixed CAD
  families, malformed lists and files with no recognised models.
- Initially select the last model. The CLI marks the default and actual
  selection separately. Use `--model N` to override by zero-based index.
  The reporting CLI never invokes builders. The desktop builds the selected entry.

```python
from anchorscad_desktop.discovery import discover

doc = discover("bracket.py", trust_python=True)
first = doc.build(0)
last = doc.build()
assert doc.build(0) is first
updated = doc.refresh(trust_python=True)
```

AnchorSCAD builds return Core's (maker, shape) pair. Pass `example="name"`
to choose a variant. PythonOpenSCAD builds return nodes. One document
caches successful builds by index and example. Treat results as shared.
Refresh runs the entry file again with an empty cache. Imported dependencies
remain in Python's module cache. Restart for changed helpers or colliding
package names. Loading and building temporarily modify process import
state, so serialize these operations.

## Resuming a selection

With Python Glial and GRIP installed, the CLI uses Glial's `GripSource`
and local store under `~/.anchorscad/viewer`. Override with `--state-dir`
for a private local directory. Without Glial the base command is stateless
and an explicit state directory requires the extension.

Scope the model name and occurrence by canonical file path and CAD family.
Prefer named builders or named node variables for stable identity across
reordering. Anonymous nodes of the same type and duplicate names depend
on occurrence order. A missing selection falls back to the last model.
The model selection binding stores identifiers only. Rebuild models from trusted source.

## Local development on Windows

From the nested AnchorSCAD repository, use a fresh environment and local
editable sources. Use an existing Glial development checkout if available.
The tested Glial revision was `8ae157702f9e0fd6871cf86aa56e21eb2948c76f`.

```powershell
$v = "$env:TEMP/ad-viewer-cli"
$g = (Resolve-Path ../../grip-pyrolyze-wz).Path
uv venv --python 3.12 $v
$py = "$v/Scripts/python.exe"
gh repo clone owebEEone/glial-py "$v/glial-py" -- --branch codex/glial-taut-0121
$env:ASTICHI_SKIP_NATIVE_BUILD = "1"
uv pip install --python $py pytest -e ".[desktop]" -e ../anchorscad-core -e ../anchorscad-3mf `
  -e ../anchorscad-linear -e ../anchorscad-utils -e ../anchorscad-test-tools `
  -e ../datatrees -e ../xdatatrees -e ../pythonopenscad `
  -e "$g/astichi" -e "$g/yidl" -e "$g/yidl-cache" -e "$g/yidl-lifecycle" `
  -e "$g/grip-py" -e "$g/grip-pyrolyze" -e "$g/pyrolyze" `
  -e "$g/pyrolyze-qt6[desktop]" -e "$g/pyrolyze-gryth[qt6]" -e "$v/glial-py[grip]" -e "$g/yidl_undoable"
uv pip list --python $py --editable
uv pip check --python $py
& $py -m pytest -q tests/test_desktop_discovery.py tests/test_desktop_grip.py tests/test_desktop_plugins.py tests/test_desktop_assembly.py tests/test_desktop_viewport.py tests/test_desktop_worker.py
& "$v/Scripts/anchorscad.exe" --trust-python src/anchorscad_models/homewares/coaster.py
```

The editable stack uses Glial 0.1.0 with taut-proto 0.12.1, Gryth 0.1.1,
PyRolyze 0.1.6, Qt6 provider 0.1.5 and PySide6 6.12.1. Use the local
YIDL Undoable checkout with `UndoRedoManager(notification_queue=...)`,
`max_undo_steps` and `yidl_undoable.subscribe(instance, callback)`. The version string
alone may not distinguish unreleased changes. The base CLI does not require
Gryth, ModernGL or Glial.
