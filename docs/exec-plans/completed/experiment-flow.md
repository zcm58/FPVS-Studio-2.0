# Review experiment flow

Status: Completed

Operate mode. Researchers need to verify a session from opening to completion
and fix a misplaced or missing screen before saving. Keep the current summary,
Setup gates, editor transactions and the normal Save and Return Home action.

1. Project the current draft onto the supplied Qt concept. Show fixed boundaries,
   randomized examples, repeats, actual start gates and linked pages. Do not
   compile or consume a participant seed. Check synthetic mixed and plain studies.
2. Wire the timeline to existing editors, targeted before/after insertion,
   protected removal and stale-safe undo. Check identity, cancellation and saving.
3. Motion follows a whole condition and its screens when a preview shuffles.
   Keep fixed groups stationary. A short transition reveals the insertion point
   without moving the hit target. Mark changed content briefly. Limit motion to
   direct actions, avoid loops and expensive effects, and use static emphasis
   when system animations are off.
4. Check the native view in both themes at minimum and default sizes, keyboard
   and mouse interactions, long labels, repeated shuffle and reduced motion.
   Run focused GUI checks and precommit. Record findings and archive.

## Local checks on 2026-12-15

- The final surface uses the same native Qt controls, theme and motion policy as
  Setup. Participant screen design and playback retain their existing renderers.
  On a four-condition synthetic study the old Review first opened in 93 ms, the
  embedded Quick prototype in 229–248 ms and the integrated widget view in 19 ms.
  Repeated opens had medians of 6.8 ms, 16.7 ms and 5.3 ms respectively on this
  workstation. These event-loop measurements are indicative UI costs only.
- The visible Windows checks covered the 1120 × 820 and 1320 × 860 main window
  at 100% scaling and a standalone 1120 × 720 wizard. Checked Light, Dark, Auto,
  switch in place, normal and reduced shuffle, keyboard focus, long labels,
  linked removal, cancellation, Undo and a saved/reopened rating prompt.
  The lowest resting text contrast among the timeline block color pairs was
  5.74 to 1 using the sRGB relative luminance formula. The sidebar keeps its
  navy styling in both modes. No participant colors were changed.
- To repeat the smoke check, open Edit Setup and choose Review. Shuffle the
  example. Confirm that the opening and fixed final block stay still. Use the
  arrow after an ordinary stream to add a question and apply the editor draft.
  Check the result, remove it from its context menu and undo. Switch to Settings
  summary, check its edit links and return to Review. Save and reopen the project.
  Repeat with Reduce motion on and switch the appearance while Review is visible.
- The local GUI focused tier passed 214 checks. All 59 targeted Qt cases
  passed, including both compact layout cases after accounting for the intentional
  inner timeline scrollbar. The model tests run under the GUI registry because
  they import the participant editor. This pass did not run participant playback
  or measure hardware timing.
- The repository precommit tier passed with 7,198 tests and 24 subtests, with
  50 skips. Windows and macOS type checks covered 357 and 9 files respectively.
  An earlier run failed one Windows save lock retry case. All 10 serialization
  tests passed in isolation and the full rerun passed without changes to saving.

## Files for this change

- `src/fpvs_studio/gui/` — `setup_wizard_page.py`, `review_flow.py`,
  `review_timeline.py`, `review_flow_model.py`, `review_flow_remove.py`,
  `workspace_icons.py`, `condition_setup_step.py`, `condition_modifier_dialog.py`,
  `condition_task_dialog.py`, `post_questions_dialog.py`.
- `tests/gui/` — `test_review_flow.py`, `test_review_flow_actions.py`,
  `test_review_flow_model.py`,
  `test_setup_review.py`, `test_setup_wizard_shell.py`,
  `test_randomization_controls.py`, `test_setup_experiment_display.py`.
- `tests/unit/test_review_flow_remove.py` stays independent of PySide6.
- `tests/qt_test_files.txt`, `docs/FRONTEND.md`, `docs/GUI_WORKFLOW.md` and this plan.
