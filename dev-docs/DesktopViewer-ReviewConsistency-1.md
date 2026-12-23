# DesktopViewer-Design.md — CONSISTENCY-AXIS REVIEW 1

**Review object:** `dev-docs/DesktopViewer-Design.md`, revised draft, 2026-12-23  
**Baseline:** Isolated snapshot `viewer-design-01f25192` at `8ff30de217ff51fb00245e22b40c2196d51f586e`, compared with `68efde6204be6c1059d5b5f711373f6ccc01cccd`.  
**Date:** 2026-12-23  
**Axis:** Consistency and user surface. Independent, adversarial, read-only. No reliance on concurrent review findings. Filed verbatim by the lane owner.

**Verdict: GO** — Previous P3 closed. No new findings.

## Prior finding closure

| ID | Disposition | Evidence |
| --- | --- | --- |
| P3-1 | Closed | Lines 108–111 separate the supported assembly fixture, unsupported translated reference and synthetic shared-mesh picking test. |

## Changed-range analysis

Lines 50–61 distinguish build-item placement from unsupported component transforms. Lines 108–111 remove the need to represent spatially separated copies using unsupported placement. The revised test requires one printable build item and allows independent selection of two same-label objects with baked coordinates. A synthetic scene exercises shared geometry independently.

**New architectural roots:** None. The existing adapter owns placement validation.

## 0. Evidence base

Verified the revised SHA and clean `git status --porcelain` at both boundaries. Read the merged remediation plan, `Brief.md`, both help captures, baseline-to-HEAD diff, full revised design, `reference/schema.py` 87–128 and `reference/__init__.py` 42–84. No runtime tests.

## Problem, requirement provenance, and scope

The brief requires a basic 3MF-first viewer with reliable part inspection. Superimposed copies would defeat independent picking. The local fixture correction and adapter rejection address that failure without requiring schema changes or broader renderer work. Only the design changed.

## 2. Invariant analysis

The writer assigns separate object IDs even when materials share names. Distinct baked positions permit independent picks. The reader permits one printable build item, matching the fixture. The revised diagnostic prevents unsupported placements from masquerading as valid assemblies. Existing commands, defaults, visibility recovery, camera controls, GRIP ownership and trust boundaries remain unchanged.

## 3. Risks and next action

The retained-attribute behavior rests on the probe recorded in the merged plan. Exercise the translated-reference rejection when implementing the adapter. No further design remediation is required.
