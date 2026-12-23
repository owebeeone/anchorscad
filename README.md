# AnchorSCAD

Design parametric parts in Python and inspect them in a desktop 3D viewer. AnchorSCAD uses named **anchors** to position solids, cut holes and assemble parts. For example, you can align a bore with the centre of a cylinder and keep it centred as the cylinder changes size.

The optional desktop viewer opens **STL**, **portable 3MF**, **AnchorSCAD** and **PythonOpenSCAD** files. You can explore an assembly by part or material, compare designs side by side and save the current view as a PNG.

![AnchorSCAD showing a spindle assembly with the retainer highlighted in the 3D view and selected in the Parts tree](https://raw.githubusercontent.com/owebeeone/anchorscad/main/docs/images/desktop-spindle.png)

## Install

Use **Python 3.12 or newer** in a virtual environment. The desktop viewer also needs a graphical session and an **OpenGL 3.3** driver. The examples below use the Python rendering pipeline and run without a separate OpenSCAD installation.

Create a virtual environment with `python -m venv .venv`. Activate it with `.venv\Scripts\Activate.ps1` in Windows PowerShell or `source .venv/bin/activate` in Bash or Zsh. Install the viewer from PyPI.

```sh
python -m pip install "anchorscad[desktop]"
python -m pip check
```

For the model library and command-line inspector alone, run `python -m pip install anchorscad`. The [modelling API](https://github.com/owebeeone/anchorscad-core) is also available separately with `python -m pip install anchorscad-core`.

Download the [sample files](https://github.com/owebeeone/anchorscad/tree/main/dev-docs/viewer-samples) and substitute their local paths below, or clone the repository to run the commands as written.

```sh
git clone https://github.com/owebeeone/anchorscad.git
cd anchorscad
```

## Inspect a 3MF assembly

```sh
anchorscad-desktop dev-docs/viewer-samples/Spindle.3mf
```

The spindle has 11 parts in six materials. Try removing the retainer from view to see what sits underneath.

1. Expand **Tools** and choose **Parts**. Click **Retainer** to highlight it in the model.
2. Clear its checkbox to hide it. Right-click **Bearing** and choose **Isolate** to see just the bearing.
3. Choose **Restore all** in **Tools** to bring the assembly back. Switch the Parts selector from **Assembly** to **Materials** to select related parts together.
4. Choose **PNG** to save the view with the current background and without the tabs, labels or palette.

| Action | Control |
| --- | --- |
| Rotate | Left-drag |
| Pan | Right-drag |
| Zoom | Scroll, or drag down to zoom in and up to zoom out with the middle button or both left and right buttons |
| Select or clear | Click a part or click empty space |
| Frame visible parts | **Tools → Fit** |
| Undo or redo | **Ctrl+Z** or **Ctrl+Y**. **Ctrl+Shift+Z** also redoes an edit. |

Drag files into the window or use **Tools → Open**. Each new model opens in a tab. Reopening a loaded model focuses its existing view. The viewer accepts ASCII and binary STL files and portable 3MF assemblies. It does not open native `.scad` source or every slicer-specific 3MF extension.

### Tear out a window

Drag the **Parts** tab out of the main window to keep the part list on a second monitor. Selecting a row still highlights the matching geometry in its original view. Double-click the blue **Drag to dock** handle to return Parts to its previous pane, or drag the handle over the main window to choose a new location.

![Detached Parts window with the retainer selected and a docking handle at the top](https://raw.githubusercontent.com/owebeeone/anchorscad/main/docs/images/desktop-parts-window.png)

## Build a spacer in Python

Save this as `spacer.py`. Both cylinders use the same centre anchor. Making the bore slightly taller than the body cuts all the way through both faces.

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

**Only open Python files you trust.** Both commands below execute the module and its imports with your permissions. The desktop uses a separate Python process, which does not sandbox the code. STL and 3MF files require no Python model execution.

```sh
anchorscad --trust-python spacer.py
anchorscad-desktop --trust-python spacer.py
```

The first command lists the shapes and examples without building them. The second opens the model. Change `bore_radius` to `8`, then use **Models → Close file** and reopen the file to rebuild it. For a project with its own dependencies, pass `--venv path/to/venv` to `anchorscad-desktop` or choose **Change Python** in the trust dialog.

## Inspect the same model from two angles

Choose **Tools → New view** to open another tab beside the current model. It copies the current camera, selection and visibility and reuses the geometry without running Python again. **Tools → Parts** opens the matching panel. The viewer and its Parts tab have the same number, such as ① or ②.

By default the views work independently. Open **Sharing ▾** at the top of Parts when two or more views of the same model are open. Click as many options as you need, then press **Esc** or click outside the menu. In short panes you can scroll the entire panel to reach the controls and tree.

| Switch | What stays in sync |
| --- | --- |
| **Share selection** | Picking, highlighting and clearing the selection |
| **Share visibility** | Showing, hiding, isolating and restoring parts |
| **Share camera** | Rotation, pan, zoom and Fit |

Enabling a switch copies that setting from the current panel’s view to every other view of the same model. Turning it off leaves each view where it is. For example, enable only **Share camera** and hide the retainer in ② to inspect the bearing while keeping ① assembled.

![The same spindle viewed from above and from the side with independent Parts panels](https://raw.githubusercontent.com/owebeeone/anchorscad/main/docs/images/desktop-new-view.png)

**Split** in the AnchorSCAD menu moves an existing tab into a separate pane. Use **New view** when you want to keep the original in place. Extra views last for the current session.

## Compare two designs from one file

[Coupling.py](https://github.com/owebeeone/anchorscad/blob/main/dev-docs/viewer-samples/Coupling.py) defines a flange and a coupling that adds an orange collar. It exposes two zero-argument PythonOpenSCAD builders in the list `PYTHONOPENSCAD_MODELS = [Flange, Coupling]`.

```sh
anchorscad --trust-python dev-docs/viewer-samples/Coupling.py
anchorscad-desktop --trust-python --model 1 dev-docs/viewer-samples/Coupling.py
```

In **Tools → Models**, select **Flange**. In the flange view, choose **Tools → Compare**. Rotate either model independently to inspect the shared bolt pattern.

![Two docked views in the dark theme showing the orange collar on the coupling at left and the bare blue flange at right](https://raw.githubusercontent.com/owebeeone/anchorscad/main/docs/images/desktop-compare.png)

Python files open on the last model the first time. Use `--model 0` for the first model. For an AnchorSCAD file with multiple examples, try [Shapes.py](https://github.com/owebeeone/anchorscad/blob/main/dev-docs/viewer-samples/Shapes.py) and choose **Enclosure / one_face** in Models.

## Resume a view

Drag the dotted handle to move Tools. On normal close the viewer remembers the palette position and expansion, camera and part visibility for each model. **Settings → Viewport** controls the title under the tabs. **Settings → Plugin colors** changes the 3D background for the current theme.

State lives in `~/.anchorscad/viewer`. Use `--state-dir` to try a separate set of preferences. Reopening a Python file still requires trust. Undo history lasts for the current session.

## Further reading

- [AnchorSCAD Core quick start](https://github.com/owebeeone/anchorscad-core#anchorscad-quick-start) covers shapes, anchors and assemblies.
- [Viewer guide](https://github.com/owebeeone/anchorscad/blob/main/dev-docs/DesktopViewer-Discovery.md) covers model discovery, interpreter selection, supported geometry and undo.
- [PythonOpenSCAD](https://github.com/owebeeone/pythonopenscad) provides the geometry and material pipeline.

## License

AnchorSCAD is licensed under the [GNU Lesser General Public License, version 2.1 or later](https://github.com/owebeeone/anchorscad/blob/main/LICENSE) (`LGPL-2.1-or-later`).
