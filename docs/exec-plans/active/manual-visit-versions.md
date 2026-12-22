# Review missing experiment versions

Status: Active

Single-visit assignment passed source verification. Bulk assignment and version
archiving extend the same workflow. Installer and Toolbox desktop acceptance remain open.

## Workflow

From Experiment version history, review retained research visits whose
acquisition history lacks a protocol version. Choose a saved version of this
study and give a brief reason. Changing or clearing an assignment records
another decision. A recorded as-run version remains authoritative.

## Bulk selection and version archiving

Select unassigned visits in one action, or select individual visits with the
mouse or keyboard. The researcher chooses one saved version and enters one
reason for the selection. A stale or ineligible visit cancels the batch.

Archive an older saved version from Experiment version history. Show archived
versions to inspect them or unarchive one. Archived versions retain their
numbers, snapshots and existing visit associations. They are unavailable
for new manual assignments. The latest saved version and the version pinned
by a setup lock stay available.

In **Version details**, select the manual assignment count to see the
participants and visits for that saved version. Back returns to the same
version. Archived versions retain their manual roster.

## Boundaries

Store decisions in the local study database, keyed by the same visit identity
used in the whole-study export. Publish only the active annotation, separately
from the captured protocol and evidence. Toolbox displays and retains it in
cohort review without admitting visits that lack required as-run evidence.

## Verification

- [x] Exercise Select unassigned and keyboard range selection. Check the selected
  count and updates in light and dark at default and minimum sizes.
- [x] Check archive, Show archived and Unarchive at both sizes. Verify archived
  versions retain numbers and existing assignments, and open read-only and restore
  remain available from the archived list.
- [x] Verify atomic batch rollback, preserved source evidence and a three-visit
  Studio-to-Toolbox import, reopening and clearing the same batch.
- [x] Inspect the short selection and archive feedback. Verify that Reduce motion
  leaves the same information visible immediately.
- [x] Verify assignment, reassignment, clearing, stale decisions, historical files and reopening.
- [x] Check history counts after saving or clearing assignments and reopening the dialog.
- [x] Open the count for the selected version, including an archived version. Check
  repeated participant visits, incomplete legacy visit numbers, Back and Escape.
- [x] Compare acquisition files and evidence fields before and after assignment.
- [x] Import Studio-produced handoffs into Toolbox. Verify the review label, reason,
  saved project state, continued evidence checks and the revised roster after clearing.
- [x] Check the Studio dialog at 560 × 360 and 660 × 435 in both Windows themes.
- [ ] In a visible Toolbox session, import the assigned handoff and open the visit
  from the review table. Check the Version column, reason and Awaiting EEG
  option. Import the cleared revision and verify the label is removed.
