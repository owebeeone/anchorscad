# DesktopViewer-Design.md — CONSISTENCY-AXIS REVIEW

**Review object:** `dev-docs/DesktopViewer-Design.md`, draft, 2026-12-23  
**Baseline:** Isolated snapshot `viewer-design-01f25192` at `68efde6204be6c1059d5b5f711373f6ccc01cccd`, read directly from clean files.  
**Date:** 2026-12-23  
**Axis:** Consistency and user surface. Independent, adversarial, read-only. The other axis runs in parallel. Nothing here relies on it. Filed verbatim by the lane owner.

**Verdict: GO** — One P3 documentation finding.

---

## 0. Evidence base

`git rev-parse HEAD` returned the baseline and `git status --porcelain` was empty at both boundaries. Read both `reference/*help.txt` captures and Discovery cold, then `Brief.md`, Design 1–114, Requirements 1–78, desktop discovery, selection and explorer sources, `reference/schema.py`, reader/writer and README. No execution tests.

## Problem, requirement provenance, and scope

`Brief.md` requests a basic single-file viewer. Current mesh dispatch exposes metadata only. The proposed adapter and Gryth tabs address that gap using existing tools. Only Design is editable. No new dependency release, window redesign or wider project work gates delivery.

## 1. Findings

### [P3-1] Repeated-part fixture leaves placement ambiguous

Design 50–60, 102–103 requires independently identifiable copies. `reference/schema.py` 87–88 exposes only `objectid` on components. Repeating that ID without placement superimposes copies. Separate printable build items fail `reference/__init__.py` 74–84. Either choice obscures the picking test. Specify two spatially separated meshes with baked coordinates and the same part label, plus a contrasting material. Verify each picks independently and hiding one leaves the other visible. Check shared-mesh identity separately using a synthetic scene.

## 2. Invariant analysis

The existing commands distinguish reporting from exploration. Help alone omits setup, selection defaults and saved-state reset. Discovery explains setup and defaults. These existing limitations sit outside the draft. Proposed Hide/Show, Isolate/Restore all and Fit cover recovery. GRIP owns changes. Selection preserves visibility, camera gestures reuse geometry, and saved choices confer no trust.

## 3. Risks and next action

Clarify the fixture before implementing the first picking test. No additional product scope is needed.
