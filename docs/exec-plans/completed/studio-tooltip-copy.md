# Studio tooltip review

Status: Completed

## Scope and decision

Impeccable mode is Operate. The audience is researchers and research
assistants, including people setting up their first visit. Explain the effect
of a decision, the scope of a change or how to recover. Leave self-explanatory
text buttons alone. Keep icon names, complete values, diagnostics, consent
details and equipment checks. Keep authored content and participant playback
unchanged.

Keep guidance next to its controls and reuse existing Qt accessibility
bindings. A global text filter could hide paths, measurements and errors.
Use explicit breaks for longer instructions. Native Windows tooltips can span
most of the screen before Qt decides to wrap them.

## Work and evidence

- [x] Reviewed 537 source entries, including shared help and dynamic values.
  Revised or removed 209 entries across the GUI. Matched 123 changed
  literal tooltips by file and unique receiver, excluding dynamic and removed
  tips. Normalizing whitespace, those went from 12,363 to 10,231 characters
  (17% shorter).
- [x] Checked default and disabled actions, project and session scope, marker
  setup, preview versus saved choices, and privacy disclosures. Retained the
  Unicorn timing reminder in visible and accessible help. Clarified that a
  port check sends no marker bytes and that the fixation limit is a
  recommendation.
- [x] Kept explanations in tooltips. SOA refers to the two target starts in
  attentional blink and to the target and mask starts in masking. Compared
  visible Qt text bindings with the starting commit and preserved status,
  caption and connection text shared with controls.
- [x] Checked native popups for Test Mode, automatic sharing, TriggerBox pulse
  width and LiveAmp guidance in both themes at 100% and 200% scaling. At
  100%, adding line breaks reduced the first draft of LiveAmp guidance
  from 1,487 to 418 logical pixels wide and Test Mode from 1,185 to 399.
   All 16 native tooltip events at 125% showed the full hint on screen
  at minimum and default dialog sizes in light and dark themes.
  Six additional hover checks covered SOA, random seed and RMS contrast
  at 125% in both themes.
- [x] Repository precommit passed 7,688 tests and 24 subtests with 43 skips.
  After the terminology edits, 497 visible Qt cases across 31 modules and
  214 focused GUI verification cases passed. The all-in-one Qt rerun stalled
  after creating the natural-width test's temporary directory. That case
  passed in isolation. The other cases ran in three fresh processes with
  independent settings. The cause of the stall is unconfirmed. Lint and
  Windows type checks passed. Counts from overlapping test selections are separate.

## Visible smoke path

Use a disposable project and simulated devices in a visible Windows session.
At minimum and default sizes in both themes, hover over Test Mode under
Settings > General, the automatic sharing option in View > Data Sharing &
Comparison, and the LiveAmp guidance and pulse width in Recording Setup.
Check that the first and last lines fit, and that the marker and privacy
details remain readable. Switch recording devices and verify the guidance
changes. In Setup, compare a preview shuffle with a saved order and check
how the repeat-visit option affects existing results. Avoid live enrollment,
recording, and data uploads.

Validation used Windows source and synthetic data. It did not exercise an
installed build, physical hardware or a live sharing service.
