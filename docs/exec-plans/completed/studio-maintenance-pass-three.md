# Studio maintenance pass three

Status: Completed

This pass continues `experimental/studio-code-cleanup` from `435f028`. The
comparison revisions were pass two and main (`d14dc93`), using Python 3.10
on the same Windows workstation. The production diff removes 58 lines in six
files. Changes to the regression tests are counted separately.

## Maintenance changes

- Task-module validation now indexes step and question IDs once. Selection and
  repeat limits share one calculation, and branch rules own the checks for their
  referenced question. Duplicate-ID and invalid-branch errors retain precedence.
- The fixation report parses counts and reaction times once per row and uses
  the same calculation for overall and per-condition summaries. The participant
  workbook and the report now share hit-weighted reaction-time arithmetic.
- Image Equalizer uses one worker loop for ordered progress, cancellation and
  failure handling in both phases. Source pixels are released before the saved
  PNG is reopened for verification. Inspection and equalization share the
  single-frame check while keeping their own messages.

## Evidence from the affected workflows

- Across 4,201 valid and invalid task cases, serialized outputs, schemas and
  validation errors matched both revisions. This included 63 saved task modules.
  In 50 paired measurements, validating the branch rules of a synthetic
  100-step module took 0.428 ms on pass two and 0.228 ms on pass three.
- Fixation summaries and errors matched for 514 histories, including 398 archived
  histories. All 129 populated workbook exports matched byte for byte with a
  fixed clock. The external Birth Control history was read only and gave 910
  hits out of 1,000 targets across 12 sessions on all three builds. Median
  query time on a 9,000-row history fell from 173 to 101 ms across 24 interleaved
  measurements per build.
- The 56 equalizer cases covered six image extensions, four worker settings,
  cancellation and callback failures. All 60 output files matched both
  references byte for byte. Progress, results and errors matched after excluding
  a Pillow process address from one unreadable-input error. On a 12-image serial
  batch peak traced memory fell from 69.2 to 65.4 MiB. Serial and four-worker
  elapsed times were comparable across nine paired runs.

## Study and runtime comparisons

All comparisons used saved study copies and fixed inputs. Runtime received
synthetic responses in Test Mode with a registered test engine, its display
refresh set to the compiled rate, and null triggers. Session evidence used
fixed clocks and execution IDs. Runtime wrote only under disposable QA roots.

- Across 13 saved projects, all 155 successful compiled artifacts matched both
  references byte for byte (61,402,382 bytes). All 73 conditions compiled
  individually. Eleven full plans and 71 selected-condition plans compiled.
  Two Dyslexia and two Valence plan cases encountered the same fixation-count
  constraint on all three revisions.
- All 73 standalone conditions completed through the normal runtime launcher.
  Engine calls, returned summaries and all 815 run output files (30,245,094
  bytes) matched. The simulator accounted for 446,150 planned frames and 9,380
  null-backend markers.
- All 11 available full plans completed through the session launcher, including
  108 condition presentations and 322 task screens. Returned summaries, screen
  contents and history files were byte-identical across all three revisions
  (84 files, 12,297,341 bytes). The 11 workbook exports matched across all 165
  archive parts after normalizing creation/modification times and ignoring ZIP
  entry timestamps.
- Re-exporting a previously recorded 30-run Masking visit produced 409 identical
  files across the three revisions (40,346,807 bytes). The replay preserved
  72,000 observed frame intervals, 2,430 trigger records, and 159 task answers.
  All 31 frame-interval CSVs also matched the original Studio 3.1.7 recording.
  Every original export matched except the participant workbook's document
  modification and ZIP timestamps. Repeating the history commit preserved the
  9,170 original CSV rows without duplication.
- A separate real Windows PsychoPy test rendered synthetic image and word runs
  at 480 × 320. All 342 captured RGB buffers matched the references, including
  frame order, pre-stream frames and the terminal clears. Physical display
  timing, EEG delivery, live service integrations and live macOS playback
  require separate qualification.
- A clean Windows build passed the native origin audit (485 files). All 304
  embedded Studio modules matched this checkout. Packaged startup, Settings
  and the Test Mode toggle passed. The executable SHA-256 is
  `4b549d08cb07c3bd1471dcd6ee04dc969464a442154d54f4ed4910a57ed66e38`.

## Automated suite and remaining GUI failures

The repository precommit tier passed all audits, Ruff, Windows and Darwin type
checks, and 6,770 non-Qt tests (42 skipped). The full registered Windows Qt
suite covered 2,598 distinct cases in 68 modules. After targeted reruns, 2,538
passed, 57 failed and three skipped. The skips cover the native Cocoa alert
and two display scenarios with no advisory.

Initial GUI failures were retried with the same test files against main, pass
two and this pass. Subprocesses verified the imported source locations. Five
originally failing cases passed in isolation on all three builds. The 21
repaired tests passed on each revision. Repairs exercise real save and retry
behavior, dialog validation, complete randomization settings, a compiled
six-run plan, and the corresponding visible setup pages.

All 57 remaining failures matched the assertion or exception on main and pass
two. They span 22 test functions. Counts below refer
to individual cases, including parameter combinations. Several reflect visible
layout concerns. Others assert focus, event timing or fixture behavior.

| GUI coverage | Remaining cases |
| --- | ---: |
| Randomization controls | 16 |
| Recording setup and Home launch | 12 |
| Design setup, including the Image Count label | 8 |
| Experiment Designer hit targets | 6 |
| Masking Modifier text fit | 6 |
| macOS source on Windows, experiment display, and monitor selection | 5 |
| Assets and Run launches, and setup review | 4 |

At 1,100 × 720 with Masking catch trials enabled, the wrapping test measured
18 pixels of label height for 32 pixels of text. The image-source setup test
measured a zero-width Image Count label where 69 pixels were needed. The
geometry assertions remain in place for a future UI change. GUI automation
used isolated settings, simulated devices and offline services.
