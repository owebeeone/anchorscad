# DesktopViewer-Design.md — SAFETY-AXIS RE-REVIEW 1

**Review object:** `dev-docs/DesktopViewer-Design.md`, revised draft, 2026-12-23  
**Baseline:** `68efde6204be6c1059d5b5f711373f6ccc01cccd`  
**Revision:** `8ff30de217ff51fb00245e22b40c2196d51f586e`  
**Date:** 2026-12-23  
**Axis:** Safety and recovery. Independent, adversarial, read-only. Filed verbatim by the lane owner.

**Verdict: GO** — One prior P2 closed. No new findings.

## Prior finding closure

| ID | Status | Evidence |
|---|---|---|
| P2-1 | Closed | Lines 56–61 require rejection before scene construction. Line 109 tests the translated duplicate and diagnostic. |

## Changed-range analysis

Lines 50–61 distinguish supported build-item placement from unsupported component placement. Lines 108–110 separate portable assembly acceptance, rejection of translated component copies and synthetic shared-mesh picking. No new architectural roots or dependency changes.

## 0. Evidence base

`git rev-parse HEAD` confirmed the revision and `git status --porcelain` returned empty at both boundaries. Inspected the complete baseline-to-HEAD diff, `Brief.md`, `DesktopViewer-RemPlan-1.md`, relevant reader/schema passages and unchanged safety rules. The merged plan records the installed reader probe. I did not rerun it.

## Problem, requirement provenance, and scope

Brief 5–7 requires a basic 3MF viewer using the existing reader. Preserving placement is necessary for reliable inspection and picking. The adapter can diagnose unsupported placement using retained attributes or source XML if needed. The change stays within the authorized design and requires no general reader upgrade.

## 2. Invariant analysis

A translated second component now triggers refusal before either copy can appear incorrectly. The fallback covers readers that discard unknown attributes. Distinct baked positions remain accepted. The synthetic scene checks independent picking and hiding for shared geometry. Empty-view recovery, camera preservation, late-result rejection and explicit Python trust remain intact.

## 3. Risks and next action

Runtime behavior remains unverified at this design stage. Accept the revised design and retain the three placement and picking cases for implementation testing.
