# Report sharing recovery

Status: Completed

Date: 2026-12-20

## Goal and boundaries

Help an operator check the specific project behind a startup notice and compare
its Library link with the Results registration. Use the existing version and
sharing workflows. Never infer a new destination, change consent, move queued
reports, or hide unresolved delivery failures.

## Work and evidence

- [x] Reproduce a version-only disagreement with a matching protocol. Verify the
  corrected workstation link and enrollment on two consecutive startup scans.
- [x] Carry verified link conflicts from the worker. Route the selected project
  through normal open and handoff checks, with a read-only first review.
- [x] Check default and minimum sizes, both palettes, selection, dismissal,
  guards, pending delivery, and routing. Run focused and repository checks.

## Verification

- Visible Windows source checks passed 158 Qt cases, including recovery from
  Welcome through the version and sharing dialogs. Confirmed a manual relink
  updates the open sharing panel without a Results request. A canceled handoff
  did not route the operator to another project.
- Light and dark checks covered startup at 560×360 and 680×440, and both sharing
  tabs at 820×480 and 880×540. A 400-selection stress run verified same-name
  folders, busy controls and maximum-length identifiers. Added line wrapping
  after spotting clipped identifiers and repeated both runs.
- Focused GUI and data-sharing checks passed 214 and 371 cases respectively.
  The 1,500-session receipt and history test passed. Repository precommit
  passed 7,688 tests and 24 subtests with 43 platform or permission skips.
  Final lint, compilation, both type checks and 351 affected unit tests passed.
- All 20 reference Results tests and 576 website tests passed with repository
  line endings. Windows CRLF export alone failed an unrelated website copy
  fixture. No website code or configuration changed for this fix.
- This is source coverage. It does not qualify a new installer, multi-machine
  upload or acquisition. See [the sharing contract](../../DATA_SHARING.md).

## Decisions

Use structured information from the existing validation read. Avoid another
filesystem scan on startup or interpreting diagnostic text as a navigation target.
The Library and Results can each be the side needing correction. The operator
must verify the installed release before editing either.
