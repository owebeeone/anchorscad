# Basic desktop viewer design

Open a file, see the model, select a part and inspect it from any angle.
Build the first working version around a standalone multi-material 3MF
from PythonOpenSCAD. It must work without the original Python project.

## Starting point

The [existing CLI](DesktopViewer-Discovery.md) classifies four inputs.
`anchorscad-desktop` opens a Qt 6 Gryth window with Model Explorer and
built-in Settings. Python model selection works. STL and 3MF currently
show file information only. Everything below describes the next viewer work.

## First working session

1. Run `anchorscad-desktop assembly.3mf` or choose **Open** from the menu.
   Show the complete printable assembly fitted to the viewport. Use a
   standard window with a small toolbar for Open, Models, Parts and Fit.
   Leave Settings in the Gryth menu.
2. Open **Models** to see the available models and the active choice.
   A portable 3MF assembly is one model. Its material regions belong in
   Parts. Selecting a different model updates the viewport and parts list.
3. Open **Parts** to see the assembly hierarchy, names, material colours
   and visibility. Pick a part in the viewport or select its row. Highlight
   the same instance in both places. Selection alone changes no visibility.
4. **Hide** turns off the selected part. Its row remains available for
   **Show**. **Isolate** shows just that part or its subtree. **Restore all**
   makes every part visible again. Leave the camera unchanged throughout.
5. Drag to orbit around the target, middle-drag to pan and scroll to zoom.
   **Fit** frames visible geometry. If all parts are hidden, retain the
   camera and offer Restore all. Resizing preserves the current view.

## Data flow

```text
Open -> Document -> selected model -> scene adapter -> shared CPU scene
                                                           |
Models / Parts / Viewport -> commands -> YIDL -> Gryth UI queue -> GRIP taps -> use_grip
```

Keep the [desktop host](../src/anchorscad_desktop/desktop.py) and extend
[Model Explorer](../src/anchorscad_desktop/_explorer.py). Add Parts and
Viewport as Gryth tabs. Each reads its context through `use_grip` and
sends actions to taps. No direct tab references, `use_state` or `use_effect`.
The viewport owns drawing and picking. Parts owns the list and visibility
controls. Both consume the same selection and visibility values. Only the
viewport reads the camera grip. The [shared history](DesktopViewer-Undo.md)
publishes Undo and Redo availability independently of the model values.

### Read 3MF first

Use `anchorscad_lib.threemf.read_model` from `anchorscad-3mf` for its portable
subset. Follow the single printable build item through component references
to indexed objects. Keep any additional non-printable helpers separate.
Resolve `pid` and `pindex` to material names and display colours. Preserve
units and build-item placement. Report invalid references and cycles.

Component transforms are outside this first subset. Before constructing
the scene, reject any component with a `transform` attribute and explain
which placement is unsupported. The current reader retains this attribute
in `component.xdatatree_unused_xml_attributes`. If a reader drops unknown
attributes, check the original component XML before deserialization instead.
Never draw translated copies at the same origin.

Produce a scene containing indexed meshes, an instance tree and bounds.
Each leaf references a mesh, transform and material. Repeated uses of a
mesh share geometry but have distinct instance paths. Map temporary pick
IDs to these paths. Use stable names and occurrence keys from the assembly
hierarchy where available. On reload, carry visibility across only unique
matches. New or ambiguous instances default to visible. Clear any selection
that cannot be matched reliably.

### View state and drawing

Keep a frozen `CameraState` with target, orientation, projection, distance
and zoom per viewport and model. A separate frozen `VisibilityState` holds
immutable overrides by instance path. Track the selected path separately.
Replace these values through GRIP. Hiding, picking and moving the camera
must reuse the scene without rebuilding geometry.

Start with Qt 6 and OpenGL on Windows. The renderer accepts the scene and
view state, draws visible instances, returns pick IDs and releases its
buffers on close. Keep native handles out of the document. If loading runs
asynchronously, tag each request with its document revision, model choice
and sequence number. Accept only the current result on Gryth's UI thread.
Ignore late results and errors after a switch or close.

### Reuse the viewer for other inputs

After 3MF works, adapt the remaining [document types](../src/anchorscad_desktop/discovery.py)
to the same scene and controls.

| File | Models and parts |
| --- | --- |
| STL | One mesh, one selectable part. Mesh files never execute Python. |
| AnchorSCAD Python | Use Core's locally defined shapes in source order. List examples under their shape and start with its default example. |
| PythonOpenSCAD Python | Use `PYTHONOPENSCAD_MODELS` in list order, accepting nodes or zero-argument builders returning `PoscBase`. Fall back to a `MODEL` node only when the list is absent. |

Require explicit trust before loading Python. The file and imports execute
with user privileges. A saved choice never grants trust. Honour an explicit
model index, otherwise resume a valid [Glial selection](../src/anchorscad_desktop/selection.py)
when available, otherwise select the last model. Build only the chosen
model and example. Reuse successful builds on A/B/A switches. Refresh
starts a new document cache. Failed builds remain retryable.

## Acceptance checks

| Test | Expected result |
| --- | --- |
| Open one printable 3MF assembly with two same-label meshes at distinct baked positions and a third mesh in a contrasting material | Models lists one assembly. Fit, colours and alignment match the fixture. |
| Repeat a component reference with a translation on the second occurrence | Refuse the unsupported component transform with a placement diagnostic before showing the assembly. |
| Supply a synthetic scene with two placed instances of one shared mesh | Picking returns distinct paths. Hiding one leaves the other visible. |
| Select by picking, then by row | Both tools highlight the same occurrence. Hiding one copy leaves the other visible. |
| Hide, show, isolate and restore | List and viewport agree after every action. Camera and geometry build count stay unchanged. |
| Orbit, pan, zoom, resize and fit | The target stays stable during orbit. Fit frames visible parts. An empty view can be restored. |
| Open a second file while the first loads | The second file remains active even if the first finishes last. |
| Add STL and trusted Python fixtures | STL opens without CAD imports. Model order, selection, cache reuse and trust refusal match the discovery contract. |

**Optional stretch goal** — Save the current viewport as a PNG on demand,
preserving camera, framing, colours and visibility without the application chrome.

For later work see the [vision](DesktopViewer-Vision.md),
[requirements](DesktopViewer-Requirements.md) and [managed undo design](DesktopViewer-Undo.md).
None is a prerequisite for the first 3MF viewer.
