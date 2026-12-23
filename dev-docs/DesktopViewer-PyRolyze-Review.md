# Desktop UI review

## Application boundary

The initial viewer managed native widgets for the canvas, floating controls and Parts tree. File dialogs, drop events, theme updates and shortcuts also reached Qt from application modules. This made the viewer responsible for widget lifetime as well as model state.

The viewer now describes each [viewport and Parts outline](../src/anchorscad_desktop/widgets.py) with immutable PyRolyze provider values. Gryth tabs read GRIP projections and send commands. The Qt6 provider owns native widgets, event delivery, painting, file dialogs and window integration. A provider adapter is still needed to run these surfaces on other backends.

## Code that remains imperative

- Domain commands apply edits through YIDL. GRIP publishes the resulting projections.
- The renderer manages OpenGL resources and produces pixels and picking data. It has no Qt dependency.
- File loading, worker lifecycle, persistence and export perform I/O. Native event hooks and widgets live in the provider.
- Integration tests exercise the actual Qt controls, including a detached Parts panel.

[Architecture tests](../tests/test_desktop_grip.py) scan viewer application sources for Qt imports and forbidden hooks. They complement the [desktop integration tests](../tests/test_desktop_plugins.py) and [viewport checks](../tests/test_desktop_viewport.py). They cannot prove that arbitrary dynamically imported code is declarative.

## View routing

[Module-level grips](../src/anchorscad_desktop/grips.py) define typed keys once. Each Gryth desk owns a separate Grok and its own values and subscriptions. The weather demo in grip-pyrolyze uses a destination location for each column. Here a viewport and its Parts panels supply the same `VIEW` destination parameter. A single desk-level `ViewTap` resolves `SCENE`, `CAMERA`, `VISIBILITY`, `SELECTION`, `TOOLS` and `SHARING` for each destination. All tabs read the same grip names. The assembly component takes no arguments. Models and Settings use Gryth’s tab-local `TAB` grip to access their panel hosts.

Each channel contains the current projections for one view. Commands stay guarded by their tab lifetime. YIDL delivers changed values to the relevant channel. A camera change reaches only destinations that read the camera for that view. The [routing regression](../tests/test_desktop_assembly.py) retargets a Parts consumer between two channels and checks that a camera edit leaves unrelated consumers alone.
