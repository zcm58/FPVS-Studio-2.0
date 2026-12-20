# Distinct choices in repeated recognition

Status: Completed

## Goal

Count each remembered object at most once within a four-response round. Keep
single-choice advancement, one second of feedback after each accepted choice,
and fresh choices for the next presentation. Preserve saved visits, frozen
plans, intentional repeat policies in other tasks, and the generic four-image
template's explicit Submit behavior.

## Checkpoints

- [x] Inspect the current study definitions and reproduce the duplicate response.
- [x] Verify the existing nonrepeat setting with two schedules per affected study.
- [x] Protect scoring from disallowed duplicate input and exercise Qt activation.
- [x] Make the effective repeat rule visible when reviewing a repeated grid.
- [x] Deliver the corrected protocols as separate, locally validated bundles and
  verify schedules, identities, media and unchanged originals.
- [x] Verify focused, visible Windows and precommit checks and record limits.

## Windows verification · December 20, 2026

The current library of 13 local project definitions had five repeated memory
grids in three studies. They use four presentations of a single-choice grid,
each followed by one second of feedback. The original projects permitted
repeated choices by design. This correction supersedes that policy for the new
copies only. The separate linked image-memory modifier already requires four
unique selections before submission.

- Reproduced one eligible object receiving credit four times in the original
  configurations. Disabled **Allow the same choice across repetitions** only
  on the five recognition grids in separate authored copies. Existing studies,
  recorded visits, frozen schedules, source bundles and custom repeat policies
  remain intact. These protocols are local and have no published release.
- Before the runtime correction, malformed input could be simultaneously
  invalid, correct and scored. Two failing regression cases now verify no
  credit for a previously accepted ID or a duplicated ID in one submission.
  Invalid input stays in the journal. No extra feedback is generated.
- Each corrected grid removed one eligible target at a time. Real Windows
  Qt clicks and Space on prior targets and clicks on distractors left the
  current response open. All ten scheduled rounds produced exactly four
  distinct responses and four feedback records. Repeated presentations
  restored eligibility. A windowed replay on the imported Cognitive Load
  copy exercised 74 interactive and 37 timed pages, including the 30-second
  baseline. All six rounds had four different selections. Replaying the
  captured inputs reproduced 111 task records exactly.
- Exported each corrected study, imported it under a new identity and compared
  its stimuli with the original. All six full plans matched their original
  checksums after accounting for identity and the requested repeat rule
  at 60 Hz with seeds 79 and 158. This covers FPVS timing, markers, item
  order, fixations and other settings.
- To check Setup, open Participant screens, choose each repeated recognition
  grid and verify **No repeat choices** below Preview at 1100 × 720 and
  1360 × 840 in light and dark themes. Check an intentionally repeating
  draft shows **Repeat choices allowed** and Cancel leaves the project clean.
- Simulated the native mouse path at two scales using fitted positions.
  All 24 target orders succeeded for each of the five grids at each scale,
  covering 240 rounds. The Qt setup and input modules passed 142 cases and
  the combined scoring, native mouse and memory test set passed 289.
- A first broad run exposed eight typed-answer cases that needed the
  optional empty-history default. After correcting that regression, the
  focused runtime and GUI routes passed 1,334 and 214 tests, with
  five runtime skips. Repo precommit passed 7,685 tests and 24
  subtests with 43 skips. Hardware, installed fullscreen acquisition and
  receiver qualification were outside this local workflow.
