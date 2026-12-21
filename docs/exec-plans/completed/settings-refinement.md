# Studio Settings refinement

Status: Completed

## Brief

Researchers and new RAs need to locate the right preference, understand
consequences and recover from problems. Keep the native Windows controls,
Studio palette, Account content and existing eligibility rules.

## Decisions

- [x] Keep one keyboard list. Use the last row’s spare space for a divider and
  pin Account above the version. Keep the gap outside the hit target. Order
  Advanced and Experimental last in the main group.
- [x] Group the General reminders and Workspace actions. Keep the full root
  path accessible. Align gamepad assignments and retain complete long keys
  in tooltips and accessible names. Keep Close stable and last in the tab
  order even when a recording default replaces the editor.
- [x] Keep consent, recipient, exclusions and failures visible in Diagnostics.
  Reveal the inventory in place with a reversible 160 ms fade. Reduced motion
  applies immediately. Preserve recording safety notes, pending restart state,
  the Recording Companion enable prompt and the masked key.
- [x] Update the [workflow and smoke path](../../GUI_WORKFLOW.md#settings-appearance-and-layout),
  the [reporting contract](../../BUG_REPORTING.md) and the packaged smoke check.
  Participant playback, data collection and the installed application are unchanged.

## Verification

- Native Windows Qt from source, minimum 860×560 and default 1000×680, both
  themes at 100% and 125%. The packaged smoke helper checked 72 page states
  and four wheel-scroll cases. All fit horizontally. Tall hardware forms and
  long assignment lists scroll vertically. Checked all seven recording choices,
  offline and reconnected synthetic controllers, a 24-character key, keyboard
  order, developer errors and reporting delays. Checked both directions of
  the disclosure with system or Studio reduced motion. The stepped capture
  review covered focus and state continuity. Frame pacing was unmeasured.
- Two consecutive runs of 626 visible Qt tests passed across seven related
  modules. Two collection warnings for imported classes and a deprecated
  drag-event constructor remain. The GUI focused tier passed 214 cases and
  the docs tier passed 13. Repository precommit passed 7,701 with 43 skips
  and 24 passing subtests. Configuration, lint and Windows typing passed.
- One earlier combined run exited with Windows error 0xc0000374 during
  garbage collection while a startup update check was active. Welcome tests
  now suppress live update checks just like the shared controller fixture.
  A separate synthetic overlap probe stalled once under concurrent test load.
  Instrumented reruns completed 40 and 80 dialog cycles with 120 synthetic
  background jobs, no retained Settings dialogs and no pending jobs. The
  underlying cause of the earlier failures was not established. No physical
  controller, recording hardware or installer qualification was attempted.
