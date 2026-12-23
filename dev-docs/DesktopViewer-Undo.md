# Desktop undo and view state

The [multi-file viewer](DesktopViewer-Discovery.md) shares one in-memory
YIDL Undoable manager across a Gryth desk. The first restored model sets
the baseline. Opening another file, changing the selected model or example,
unloading, closing a file and changing the viewport colour each make one
edit. Picking, visibility, Fit and camera gestures use the same manager.
Focus, docking and PNG export stay outside the history.

## History limit

The viewer inherits YIDL's default of **500 undo steps** across the desk.
Once full, each new edit drops the oldest step. The cursor stays at 500
while the new frame ID advances. The viewer uses notifications for edits
and the manager's Undo and Redo availability for controls. A stationary
cursor does not imply an unchanged model.

Open **Settings > Undo history > Maximum undo steps** to change the
shared limit. Enter a non-negative whole number. **0** disables undo and
redo. **Unlimited** removes the cap. **Reset to 500** stages the default.
Only **Apply** changes the limit. Confirm if the new limit discards steps.
Increasing the limit cannot recover discarded history.

The [AnchorSCAD settings extension](../src/anchorscad_desktop/_settings.py)
uses Gryth's standard form and keeps the preference in the viewer's Glial
state directory. A fresh state directory inherits the manager default.
The setting belongs to the application, independent of the current file
or theme. Apply requires idle history, resizes `max_undo_steps` directly
and refreshes GRIP availability immediately. Resizing records no edit and
sends no history event. The desk retains cached geometry until disposal,
even after the corresponding steps expire.

## Managed graph

- [WorkspaceState](../src/anchorscad_desktop/history.py) owns the tuple of
  document handles and per-theme colour overrides.
- Each DocumentState holds a source ID, selected token and loaded model
  handles. A token identifies a design and example within its source.
- Each [ModelState](../src/anchorscad_desktop/view_state.py) holds its token,
  geometry ID, hidden and selected instance paths and a managed Camera.
  It also owns any extra views and the three sharing switches. Each extra
  view has its own camera, hidden paths and selected paths. Opening or
  closing one edits the tuple of views without duplicating the scene.
  Camera target, span and orientation change independently.

Sharing applies to all views of one model. Enabling a switch copies the
initiating view's value into the other views in the same transaction.
Disabling it preserves their current values. Linked camera gestures preview
on every linked canvas and commit once. Undoing a link restores the previous
independent values. Each numbered Parts tab uses its matching view's GRIP
context. Extra views and sharing are session-only. The primary camera and
visibility are the ones restored on restart.

A transaction writes changed attributes directly. YIDL owns every frame,
including object membership. A drag or wheel burst previews the new pose in
the camera grip and commits once at release or timeout. The desk finishes
pending gestures before a different edit or navigation. No-op commands
skip the transaction.

The desk retains previously built scenes and source resources by lifetime
ID until disposal. Undoing a removal reconnects the managed model to the
same scene without running Python. Closing a file stops its worker. Restoring
that file permits inspection of the retained geometry. Building another
design requires reopening it with explicit trust. Glial saves confirmed
camera and visibility values, model and environment choices and appearance.
It never persists the history graph, trust, workers, meshes or GPU resources.

## Delivery contract

1. Construct the manager with `notification_queue=desk.delivery.post`.
   YIDL schedules one batch per confirmed operation for the Gryth native
   loop. Listeners do not post a second callback.
2. The manager subscription publishes a separate GRIP value for Undo and
   Redo availability. Rollback clears a working gesture preview even when
   the selected frame ID is unchanged.
3. `yidl_undoable.subscribe(instance, callback)` delivers direct net changes.
   Workspace and document subscriptions reconcile membership and focus.
   Each live model publishes only changed visibility or selection values.
   A camera subscription publishes a frozen CameraState. Parts reads the
   scene, selection and visibility grips without subscribing to the camera.
4. Read the live committed values when a batch runs. Several operations can
   precede a drain. Ignore absent objects and disposed bindings. Unsubscribe
   when removing a model or document and when disposing the desk.

## Acceptance checks

1. Open the same assembly in A and B with distinct cameras. Isolate one
   instance in A. Undo from another project view, then redo. Only A's
   visibility changes. Both cameras, B's visibility, selection and the
   geometry build count stay unchanged. Check undo and redo availability.
2. Preview several changes and roll back without changing the frame ID.
   Drain the queue and verify the preview disappears, the committed pose
   returns and no new history step or preview reaches storage.
3. Queue commit, undo and redo before one drain. Verify ordered delivery,
   final values and no event for a failed redo. Close a tab and confirm
   remaining views still receive updates. Close and reopen the project
   before a pending delivery runs. Verify the old subscription is removed
   and the stale event cannot change the new project or its saved values.
