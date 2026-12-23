# AnchorSCAD desktop viewer vision

Open a file and see the model. The proposed `anchorscad <filename>` command
fits a standalone 3MF or STL to the window. For a trusted AnchorSCAD or
PythonOpenSCAD script, it runs the Python model and shows the result. The
first screen gives the model the space. Orbit, zoom or open the slide-in
menu from the title bar to see what this file supports.

## From viewing to authoring

A maker can inspect a bracket's material regions and save a PNG without
opening an editor. An author can bring in the file explorer, Python tabs,
examples and construction tools as needed. Pin the original bracket, try
a wall 2 mm thicker and compare both from the same angle. Keep the change
or discard it. A later optional Gryth plugin could let Codex or another
MCP client assist with the same preview under the user's control.

## Pick up a project where you left off

Opening one file stays simple. Later, add related files to a project and
arrange views across its saved Gryth desktop. Tear out a tool for a second
screen or dock it again. Switch projects and return to the same tabs,
camera, example and inspection state. Reopening a known file brings back
its project with that file in focus.

Gryth already saves a single desk. AnchorSCAD would manage one saved desk
per project. The proposed project switcher shows a recent thumbnail and an
optional “where I left off” note for each project.

**Future nice-to-have requiring a Gryth extension** — Open several main
project windows at once and drag file tabs or tools between them. Moving a
view should keep files in place, preserve unsaved edits and make any change
of project context explicit.

## From materials to a slicer

First preserve the model's material regions in a portable 3MF. Later,
suggest a filament for each material from the user's available filaments.
Show the proposed assignments together, let the user override any match
and flag anything unresolved. The user can still export the portable model.

Once tested for a specific slicer and version, offer to open the exported
3MF in PrusaSlicer or OrcaSlicer. Explain which assignments transfer and
which need review in the slicer. The workflow ends at handoff. AnchorSCAD
does not start a print.

See the [draft requirements](DesktopViewer-Requirements.md) for milestones,
acceptance checks and open decisions.
