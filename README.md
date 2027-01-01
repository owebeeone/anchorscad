# AnchorSCAD

AnchorSCAD is a Python library for parametric 3D modelling. Define reusable shapes, cut holes and assemble parts using named **anchors**. Attach a seal to the top of a sleeve, for example, and the seal moves with the sleeve when you change its height.

Generate STL, multi-material 3MF or OpenSCAD source from Python. The desktop viewer lets you inspect the result, explore individual parts and compare designs.

## Install

Use **Python 3.12 or newer**. Create a virtual environment with `python -m venv .venv` and activate it with `.venv\Scripts\Activate.ps1` in Windows PowerShell or `source .venv/bin/activate` in Bash or Zsh.

Install the desktop viewer, MCP support, modelling API, model library and command-line inspector from PyPI.

```sh
python -m pip install anchorscad
```

The viewer requires a graphical session and **OpenGL 3.3**. Open a model with `anchorscad-desktop model.3mf`.

**MCP is off by default.** To connect an AI client, open **Settings → Model Context Protocol** and select **Enable MCP for this viewer**. You can also start a named session with `anchorscad-desktop --mcp --instance-name "Bench A" model.3mf`. See the [MCP setup guide](https://github.com/owebeeone/anchorscad/blob/main/docs/EnablingMCP.md).

For the modelling API alone, use `python -m pip install anchorscad-core`. The examples below use the Python rendering pipeline and need no external OpenSCAD installation.

## Build a spacer in Python

Save this as `spacer.py`. The three fields define the dimensions in millimetres. For example, `Spacer(height=24, bore_radius=8)` makes a 24 mm spacer with a 16 mm through-hole.

```python
import anchorscad as ad


@ad.shape
@ad.datatree(frozen=True)
class Spacer(ad.CompositeShape):
    height: float = 18
    outer_radius: float = 12
    bore_radius: float = 6

    def build(self):
        body = ad.Cylinder(h=self.height, r=self.outer_radius, fn=60)
        bore = ad.Cylinder(h=self.height + 1, r=self.bore_radius, fn=60)
        maker = body.solid("outer").at("centre")
        maker.add(bore.hole("bore").at("centre"))
        return maker
```

`@ad.datatree` turns the fields into constructor parameters. `@ad.shape` registers the class as a shape. A `CompositeShape` combines other shapes in its `build()` method.

Here `solid("outer")` adds material and `hole("bore")` removes it. Both cylinders share the `centre` anchor. The extra millimetre of bore length extends the cut half a millimetre beyond each face, even when you change `height`.

**Only open Python files you trust.** Both commands below execute the module and its imports with your permissions. The desktop uses a separate Python process, which does not sandbox the code. STL and 3MF files require no Python model execution.

List the shapes and examples without building them.

```sh
anchorscad --trust-python spacer.py
```

Open the spacer in the desktop viewer.

```sh
anchorscad-desktop --trust-python spacer.py
```

## Assemble three parts and export a 3MF

[SpacerStack.py](https://github.com/owebeeone/anchorscad/blob/main/dev-docs/viewer-samples/SpacerStack.py) reuses `Spacer` three times. A blue PETG foot supports an orange PLA sleeve and a green TPU seal. Each ring has its own `ad.Part` and `ad.Material` and shares the same bore radius.

The sleeve attaches to the top of the foot. The seal attaches to the top of the sleeve. Each ring starts at its base, so `ad.ROTX_180` turns the mating faces towards each other.

```python
stack.add_at(sleeve, "Foot", "outer", "top", post=ad.ROTX_180)
stack.add_at(seal, "Sleeve", "outer", "top", post=ad.ROTX_180)
```

Download the [sample files](https://github.com/owebeeone/anchorscad/tree/main/dev-docs/viewer-samples) and substitute their local paths below, or clone the repository to run the commands as written.

```sh
git clone https://github.com/owebeeone/anchorscad.git
cd anchorscad
```

Run the sample with the base installation. It calls `ad.render` and passes the separate material regions to PythonOpenSCAD’s `write_3mf`.

```sh
python dev-docs/viewer-samples/SpacerStack.py
```

The script writes `SpacerStack.3mf` in your current directory. Try changing `SpacerStack()` to `SpacerStack(height=30)` in the export block and run it again. The seal moves up 12 mm and the foot stays in place.

The [AnchorSCAD Core quick start](https://github.com/owebeeone/anchorscad-core#anchorscad-quick-start) goes deeper into defining anchors, composing shapes and building assemblies.

## Desktop viewer

Drop your generated `SpacerStack.3mf` or the [ready-made assembly](https://github.com/owebeeone/anchorscad/raw/main/dev-docs/viewer-samples/SpacerStack.3mf) into the viewer. Choose **Tools → Parts** to see all three rings in the assembly.

![AnchorSCAD showing the spacer stack with the orange PLA sleeve, green TPU seal and blue PETG foot listed in the Parts panel](https://raw.githubusercontent.com/owebeeone/anchorscad/main/docs/images/desktop-spacer-stack.png)

Switch from **Assembly** to **Materials** and hide the green seal to expose the sleeve. You can also launch the viewer directly from the directory where you generated the file.

```sh
anchorscad-desktop SpacerStack.3mf
```

Drag files into the window or use **Tools → Open**. Each new model opens in a tab. Reopening a loaded model focuses its existing view. The viewer accepts ASCII and binary STL files and portable 3MF assemblies and GLB files, including those that KiCad exports. GLB textures are not shown, and translucent materials look solid. It does not open native `.scad` source or every slicer-specific 3MF extension.

### Inspect components and connections

**Tools → Parts** opens in **Ontology** when a model supplies component
relationships. The same controls work for annotated GLB, portable 3MF and
trusted Python models. Files without an ontology open in **Assembly**.

Expand a category to inspect its components, or use its checkbox to show
or hide the whole group. For example, expand **connector → pin header**
to find both headers on a board. Select a component to see its properties
and pin connections below the tree. Expand **Nets** for groups named
`net/…`. A component can appear in several places. Hiding it through one
group updates its visibility everywhere. Right-click a group and choose
**Isolate** to inspect just its members.

### Inspect a 3MF assembly

```sh
anchorscad-desktop dev-docs/viewer-samples/Spindle.3mf
```

The spindle has 11 parts in six materials. Try removing the retainer from view to see what sits underneath.

1. Expand **Tools** and choose **Parts**. Click **Retainer** to highlight it in the model.
2. Clear its checkbox to hide it. Right-click **Bearing** and choose **Isolate** to see just the bearing.
3. Choose **Restore all** in **Tools** to bring the assembly back. Switch the Parts selector from **Assembly** to **Materials** to select related parts together.
4. Choose **Lighting** in **Tools** to adjust brightness, ambient colour and up to four directional lights for this view. Use **Solo** to inspect a light by itself and **Unsolo** to restore the mix. Azimuth and elevation are relative to the camera.
5. Pick a background colour or choose **Theme** to follow the viewer theme. **Reset lights** leaves the background alone.
6. Choose **PNG** to save the view with the current background and without the tabs, labels or palette.

![AnchorSCAD showing a spindle assembly with the retainer highlighted in the 3D view and selected in the Parts tree](https://raw.githubusercontent.com/owebeeone/anchorscad/main/docs/images/desktop-spindle.png)

| Action | Control |
| --- | --- |
| Rotate | Left-drag |
| Pan | Right-drag |
| Zoom | Scroll or drag vertically with the middle button or both left and right buttons |
| Select or clear | Click a part or click empty space |
| Frame visible parts | **Tools → Fit** |
| Undo or redo | **Ctrl+Z** or **Ctrl+Y**. **Ctrl+Shift+Z** also redoes an edit. |

### Tear out a window

Drag the **Parts** tab out of the main window. Selecting a row in the floating window still highlights the matching part in the model.

![Detached Parts window with the retainer selected and a docking handle at the top](https://raw.githubusercontent.com/owebeeone/anchorscad/main/docs/images/desktop-parts-window.png)

### Inspect the same model from two angles

Choose **Tools → New view** to copy the current view without rebuilding the model. The new view splits the viewer you opened it from, side by side or one above the other, whichever keeps both closest to square. Each view has a matching numbered **Parts** panel. The views start independent. Use **Sharing ▾** in Parts to link them.

| Switch | What stays in sync |
| --- | --- |
| **Share selection** | Picking, highlighting and clearing the selection |
| **Share visibility** | Showing, hiding, isolating and restoring parts |
| **Share camera** | Rotation, pan, zoom and Fit |

Enable only **Share camera** and hide the retainer in ② to inspect the bearing while keeping ① assembled.

![The same spindle viewed from above and from the side with independent Parts panels](https://raw.githubusercontent.com/owebeeone/anchorscad/main/docs/images/desktop-new-view.png)

### Compare two designs from one file

[Coupling.py](https://github.com/owebeeone/anchorscad/blob/main/dev-docs/viewer-samples/Coupling.py) defines a flange and a coupling that adds an orange collar. It exposes two zero-argument PythonOpenSCAD builders in the list `PYTHONOPENSCAD_MODELS = [Flange, Coupling]`.

List the available models and their zero-based indices.

```sh
anchorscad --trust-python dev-docs/viewer-samples/Coupling.py
```

The first time you open a Python file, the viewer selects the last model in the list. On later visits it remembers your selection. Use `--model 1` to start this walkthrough on **Coupling** even if you previously selected **Flange** (`--model 0`).

```sh
anchorscad-desktop --trust-python --model 1 dev-docs/viewer-samples/Coupling.py
```

In **Tools → Models**, select **Flange**. In the flange view, choose **Tools → Compare**. Rotate either model independently to inspect the shared bolt pattern.

![Two docked views in the dark theme showing the orange collar on the coupling at left and the bare blue flange at right](https://raw.githubusercontent.com/owebeeone/anchorscad/main/docs/images/desktop-compare.png)

For an AnchorSCAD file with multiple examples, try [Shapes.py](https://github.com/owebeeone/anchorscad/blob/main/dev-docs/viewer-samples/Shapes.py) and choose **Enclosure / one_face** in Models.

## Further reading

- [Viewer guide](https://github.com/owebeeone/anchorscad/blob/main/dev-docs/DesktopViewer-Discovery.md) covers docking, sharing, Python environments, saved views and undo.
- [PythonOpenSCAD](https://github.com/owebeeone/pythonopenscad) provides the geometry and material pipeline.

## License

AnchorSCAD is licensed under the [GNU Lesser General Public License, version 2.1 or later](https://github.com/owebeeone/anchorscad/blob/main/LICENSE) (`LGPL-2.1-or-later`).
