# DesktopViewer-Design.md — SAFETY-AXIS REVIEW

**Review object:** `dev-docs/DesktopViewer-Design.md`, draft, 2026-12-23  
**Baseline:** Isolated snapshot `68efde6204be6c1059d5b5f711373f6ccc01cccd`, clean working tree  
**Date:** 2026-12-23  
**Axis:** Safety and recovery. Independent, adversarial, read-only. The other axis runs in parallel. Nothing here relies on it. Filed verbatim by the lane owner.

**Verdict: NO-GO** — One P2 blocks. I pre-commit to GO on a revision that resolves P2-1 as specified.

---

## 0. Evidence base

`git rev-parse HEAD` returned the baseline and `git status --porcelain` was empty before and after inspection. Read `Brief.md` 1–7, design 1–114, `reference/__init__.py` 1–104 and `reference/schema.py` 1–138 via `rg`. Checked discovery, trust and helper passages in Discovery, Requirements and desktop sources. No execution tests.

## Problem, requirement provenance, and scope

Brief 5–7 requests a basic 3MF viewer. Existing mesh handling stops at file information. Only the design is editable. The prescribed reader supports a portable subset. A local placement rejection rule suffices without expanding that dependency, implementing general 3MF support or gating delivery on future architecture.

## 1. Findings

### [P2-1] Component placement can disappear before validation

Design 50–60 and 102–103 require the scene adapter to preserve alignment or report unsupported placement. `read_model` returns deserialized objects (`reference/__init__.py` 74–84). Only `BuildItem` exposes `transform`. `Component` retains just `objectid` (`schema.py` 86–88, 115–118).

Reference one mesh twice, translating the second component. If deserialization ignores the extra attribute, both occurrences coincide and picking cannot distinguish them visually. The returned schema cannot diagnose that loss.

Specify that component transforms are outside the initial subset. Require a clear rejection before placement information is lost, using reader rejection if confirmed or a local source check otherwise. Test a translated duplicate for explicit refusal and an ordinary portable assembly for successful display.

## 2. Invariant analysis

Hidden rows remain recoverable. Empty Fit preserves camera and offers Restore all. Ambiguous reload matches default visible. Late loads and errors are discarded. Saved selection grants no Python trust.

## 3. Risks and next action

Unknown-attribute handling was not executed. Clarify the placement boundary and add the rejection check to the draft.
