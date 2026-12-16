# Windows presentation and researcher setup improvements

Status: Active

December 15, 2026. Start from main `c3b528d`. Use the production Python 3.10
checkout. Experimental sources `c05c82c` and `7258eee` provide the display
changes. Keep participant design, Recording Companion and security review
separate. No release or hardware qualification is implied by a source change.

## Phase 3 timing and contrast work, December 16

- [x] Use positive whole oddball cycles in Timing and show read-only seconds
  from the resolved frame grid. Preserve independent presentations and the
  standard 146 cycles. Keep the downstream FFT crop outside Studio.
- [x] Convert older seconds-based projects on opening the editable copy.
  Save only on normal persistence. Never round an incompatible duration.
- [x] Support the chosen background through validation, modulation and preview.
  Verify the waveform and preserve the existing gray rendering path.
- [x] Check both branches, existing studies, visible Setup, tests and reports.
  Integrate the earlier Phase 3 conveniences into experimental. Physical
  qualification and the deferred soft-image investigation remain separate.


### Phase 3 evidence

- A standard 6 Hz stream with a fifth-image oddball on a 60 Hz grid is
  146 cycles, 730 images and 7,300 frames (121.6667 seconds). Keep the
  144-cycle crop aligned to the first trigger in downstream analysis.
- Replayed 120 synthetic legacy schedules per branch with 24, 144 and 146
  cycles at 5 and 6 Hz across all seven supported display rates. Included
  continuous, sinusoidal and compatible half-blank streams. The 62,800
  image events, displays, triggers, fixation and lead-in matched before and
  after conversion and between branches. Median one-condition conversion
  time was below 0.4 ms. Existing research files were not batch rewritten.
- Checked the actual PsychoPy back buffer on both branches with a solid
  RGB (210, 70, 32) image against black, #2357AB, white and #808080.
  Three passes of 12 and 17 frames per color gave 348 samples per branch.
  Channel error was at most one level, including the historical 127 gray
  trough against 128. Use Studio's texture cleanup between images. Direct
  deletion in an early standalone probe allowed a stale texture deletion.
  Windowed checks establish pixel behavior only. Optical timing, EEG and
  the deferred dual-monitor and image-fidelity checks remain separate.
- Visible Qt runs passed 121 and 107 tests in overlapping selections, including
  both themes at minimum size, timing drafts, save/reopen, custom color
  cancellation, fixation preview and Run. The saved-order lifecycle test
  now exercises integer cycles. Documentation checks passed (13 tests).
- The scientific comparison matched all 24 compiled artifacts, decoded
  pixels, participant data and normalized reports. Against each branch's
  own baseline (main 56c6e77, experimental 7258eee), encoded images and
  protocol fingerprints also matched. Raw report files include timestamps.
  Across Python environments, nine regenerated PNGs differed in encoding
  only. Reuse retained the study fingerprint. Regenerating four rotated
  variants can trigger a study review. The researcher accepted pixel parity.
- Main precommit passed 6,967 tests with 42 skips. The reporting queue
  test hit a temporary file access error on the first run, then passed
  both its isolated check and the full repeat.
## Checkpoints

- [x] Adapt output selection, 100 Hz modes, one measurement per verified visit,
  actual window checks, current display calibration and NumPy viewport handling.
  Preserve main's factories, Setup workflow and Mac behavior.
- [x] Enable first-use step jumps without losing drafts, bypassing validation
  or interrupting busy work. Support a custom size and an automatic separate
  output directory in Image Resizer. Preview and persist custom fixation colors.
- [x] Surface the existing detailed image order for audit. Respect permissions,
  distinguish actual evidence from a plan and cover incomplete runs and repeats.
- [x] Verify focused, visible desktop and precommit checks. Compare the existing
  scientific outputs and preserve existing schedules, modulation and recording formats.

## Excel image order review

- [x] Replace the project CSV with one automatically updated Excel workbook.
  Keep one row per image, the first complete reference, Test Mode and the
  existing Diagnostics workflow. Preserve old exports during migration.
- [x] Provide bold filterable headers, fitted widths, a frozen reference and
  a clear highlight on differing run cells. Preserve literal filenames,
  incomplete evidence and one private project history.
- [x] Verify Test Mode, migration, actual workbook formatting and filtering,
  interruption and retry, representative scale and the repository checks.
  No frame-loop or schedule changes.

### Workbook verification

- Tested locally on Windows with Python 3.10, using the CSV implementation
  at `aa74946` as the baseline. A three-launch comparison matched all 5,840
  reference rows from the earlier report. Run 2 matched throughout. Run 3
  changed only the two deliberately swapped images. Home and Run Test Mode
  both updated one workbook with detailed exports off. The 15 visible Qt
  checks covered Diagnostics in both themes at 760×520 and 1120×720. Six
  additional settings checks passed.
- Desktop Excel opened the sample read-only. The header was bold, the
  filter range was A1:G5841 and the frozen pane started at F2. Filtering
  Run 3 by highlight color isolated just the swapped pair. An in-memory
  change to a matching cell activated the highlight and restoring the name
  cleared it. The saved workbook was byte-identical after the check.
  A second case with 31 complete runs and two incomplete attempts flagged
  exactly the expected role, path, missing and extra images, leaving partial
  status and unavailable evidence unhighlighted. Formula-like labels stayed
  literal in Excel.
- All four standard publication probes passed. Four more disposable workbook
  writers exited immediately before or after first publication and replacement.
  The prior version survived before replacement. A fresh process recovered
  the new version and retried without duplicate columns in all four cases.
  Early exits left a staging file only inside the disposable fixture.
  A real Windows lock across two additional launches preserved the old file
  and both pending orders. A separate control project stayed byte-identical.
- Twelve paired Test Mode studies after warmup used the same seeded plan,
  source images and stub engine in alternating order. All 5,840 positions
  matched per study. For the first three launches, median times for the
  order export alone were 25.1, 30.8 and 35.5 ms with CSV and 31.2, 35.2
  and 37.7 ms with Excel. The median total time across those three launches
  was 2.019 s for CSV and 2.078 s for Excel, including unrelated launch work.
  The new format adds a small fixed cost after playback. It avoids rebuilding
  cell objects for every image in every run. With 100 matching launches the
  workbook took about 0.26 s to update and used 2.2 MB, compared with 10 MB
  for CSV. An alternate compact representation omitted explicit cell addresses
  and failed import in a second spreadsheet reader. Keep explicit addresses.
- 1,268 focused runtime checks passed with five skips. The 210 GUI support
  checks, documentation checks and both platform type checks passed. The
  repository precommit passed 6,954 tests with 42 skips. The runs used synthetic evidence and a stub engine.
  Stimulus presentation, physical display timing and EEG were outside this change.

## Manual review of image order (CSV layout before the Excel upgrade)

- [x] Keep one project CSV through Diagnostics and Test Mode. Show image
  positions down the page and simple run columns next to the reference.
  Use filenames and roles, with only the condition detail needed to keep
  presentations distinct. Never show unplayed planned images as displayed.
- [x] Preserve chronological order within a condition and repeat regardless
  of shuffled scheduling. Keep the first complete sequence as reference.
  Retain internal identity, recovery and history without exposing IDs in the
  report. Migrate existing reports without losing sessions or creating more CSVs.
- [x] Verify the old report, repeated and interrupted launches, filename
  collisions, write failures, compact and full exports and visible Qt
  Diagnostics. Check the sample, update the instructions and run precommit.

### Manual comparison verification

- On local Windows with Python 3.10, the sample from `a1b89b2` converted
  from 749 columns to seven. All 5,840 reference positions matched Run 2.
  The only flags in Run 3 were the two intentionally swapped images.
- The 15 visible Qt checks included Home and Run Test Mode launches using
  isolated settings, a stub engine and a stub spreadsheet association. Menu
  and window checks covered both themes at minimum and default sizes.
- The four atomic exit probes and retries passed on disposable fixtures.
  Earlier exits left only the probe's staging file, cleaned by the probe.
  A separate failure between history and CSV publication preserved the old
  report and Diagnostics restored the new one. A real Windows file lock
  covering two more synthetic launches recovered both in one CSV.
- With 100 simulated launches of eight runs of 730 images, the shared-order
  CSV measured 9.8 MB. Updating it took 442 ms and looking up the unchanged
  file averaged 1.1 ms. The earlier wide layout measured 34 MB, 834 ms and
  2.7 ms in the same scale check. These timings exclude opening a spreadsheet.
  Repeated openings inspect the short header. Every update verifies the content.
- A fresh process recovered a deferred run after a Windows file lock.
  A second project stayed byte-identical. A repeated write of that run
  did not add another column. Accented filenames survived the round trip.
- The runtime checks passed 1,264 tests with five Windows symlink skips.
  All 210 GUI support checks, 13 docs checks and both type checks passed.
  The repository precommit run passed 6,950 tests with 42 skips.

## Initial project comparison CSV (layout superseded by manual review)

- [x] Replace the visit picker and per-visit image order files with one
  `logs/image_order.csv` for the open project. Keep other detailed CSVs optional.
  Preserve previous visit files and include their recorded orders when available.
- [x] Compare condition ID and repeat across visits using the entire sequence of
  roles and relative image paths. State the first differing position and prevent
  incomplete runs or missing evidence from counting as matches.
- [x] Verify compact, full, standalone, interrupted and shuffled runs, repeated
  writes, legacy data, failure handling and direct Diagnostics access. Keep
  comparisons outside playback, protect prior records and update user guidance.

### Comparison verification

- On Windows with Python 3.10, the real compiler and launcher plus a simulated
  engine produced one report from three compact Test Mode visits. The 24 rows
  included eight references, 15 matches and the one intentional path swap.
  The differing position was 1. Two standalone tests matched the same first
  presentation and kept distinct visits. The full session test compared each
  sequence with its event log.
- A separate mixed project confirmed that Test, Experiment and Pilot have
  independent references. The second Test and Experiment visits matched their
  respective first visits. Equal sequences shared one group across all modes.
- Holding the CSV open across another visit kept the original intact. After
  closing it, Diagnostics merged the fourth visit. A bad header initially
  marked an already completed visit interrupted. Moving report finalization
  outside the acquisition commit fixed this. The fifth visit remained completed
  and the restored report contained all 40 rows after retry.
- The 130 focused runtime tests passed with one Windows symlink skip. Coverage
  includes blocked or damaged reports and checkpoints, legacy import, partial
  playback, changed lengths, roles and shuffled condition positions.
- The [visible smoke path](../../GUI_WORKFLOW.md#image-order-diagnostics) uses
  isolated settings, test projects, a simulated engine and a stub for the
  desktop CSV association. All 43 focused Qt checks passed. The Pseudorandom
  image order choice produced REFERENCE and MATCH for 730 images when only
  Condition 2 was selected in a two-condition project. The Home and Run notices
  also surfaced the lock and retry cases. No physical playback or external
  spreadsheet was involved.
- A synthetic scale check used eight runs of 730 images per visit. Finalizing
  visits 1, 10 and 100 took 23, 87 and 834 ms for the report on this machine.
  Existing report lookup averaged 1.5 to 2.7 ms over ten requests per size.
  File replacement streams older visits once to check their order digests,
  accommodate wider sequences and prevent duplicate retries. It avoids per-frame
  writes or a second permanent archive. Lookup leaves the report unmodified.
- The first complete check after adding the damaged-report regression saw
  one extra file replacement retry in the existing Windows project save test.
  Its saved data was correct. All ten serialization tests passed on three
  isolated reruns without code or test changes. The repeat precommit
  run passed 6,944 tests with 42 skips. Both type checks, the 210 focused
  GUI support checks and the 13 documentation checks passed.

## Initial image order access on main (superseded by the project comparison)

- [x] Add **Diagnostics > Image Order...** to the project menu and Find Action.
  List saved exports by folder and modification time, newest first. Let the
  researcher open a CSV or its folder and change the existing global preference
  for future sessions. Keep compact mode as the default.
- [x] Discover only the active project's direct run folders when requested.
  Keep file work off the GUI thread, never infer a missing export and recheck
  the selection before opening it. Leave acquisition and file contents unchanged.
- [x] Verify synthetic missing, multiple, changed and inaccessible files, failed
  desktop opens, settings persistence, window closure and both Home sizes.
  Run the repository checks and document the route in the session guide.

### Diagnostics checks

- On the Windows desktop at 100% scaling, 44 focused Qt cases passed with
  isolated settings, synthetic data and stubbed desktop opens. Home fit
  760×520 and 1120×720. The picker fit 520×320 and 640×400 in light and
  dark themes. Long folder names and paths expose their full values. See
  [the visible check](../../GUI_WORKFLOW.md#image-order-diagnostics).
- A separate 125% Qt check passed with 1,000 synthetic visit folders.
  The dialog appeared in 17–18 ms and the first and second lists were ready
  in 281 and 277 ms on this machine during the repository checks. The longest
  observed gap between timer ticks was 57 ms. Only opening or refreshing
  Diagnostics scans the folders. Loading file metadata keeps the cost
  independent of the number of rows inside a CSV.
- Discovery found one file for a full synthetic session and none for compact.
  All 5,840 image rows across eight runs matched the event log by run, index,
  role and image path. Browsing preserved file sizes and modification times.
  No physical playback or external spreadsheet application was required.
- The 210 focused GUI checks, 13 documentation checks and configuration check
  passed. Windows and macOS type checks passed. The Python 3.10.11 repository
  precommit run passed 6,938 tests with 42 skips.

## Source handoff

Main carries the production portion of Phase 2 and the Phase 3 changes
(items 5 through 9 and 15). Experimental includes the same behavior in
its own authoring interface. The nine-face explicit detection pilot is a
separate Phase 4 milestone for experimental.

- [Windows presentation](../../ENGINE_INTERFACE.md) checks the actual monitor of
  the probe and playback window. No refresh measurement runs inside a condition.
  The automatic acquisition check happens once per experiment. Test/Pilot and
  an optional manual Setup measurement retain separate behavior.
- [Setup](../../GUI_WORKFLOW.md) keeps the native step bar, draft and busy-state
  protections and final launch gate. A jump keeps skipped steps numbered.
  Default and change colors support independent RGB choices with a preview.
  Existing RGB tuples survive unrelated changes.
- [Image Resizer](../../../docs-site/prepare-images.md) creates the displayed
  sibling folder on resize. Explicit custom dimensions are 1 to 8192 px per
  axis and use a centered crop of the source to bound memory for large aspect
  differences. Existing square presets use the original resampling path.
- [Image order](../../RUNTIME_EXECUTION.md#image-order-comparison) uses the
  compiled sequence and completed frames. One comparison at finalization
  keeps file work outside the frame loop. The same project report covers
  Test Mode, pilot, participant and standalone launches. The optional detailed
  setting controls extra timing, event and trigger exports.

## Timing reference

The strongest match for the handwritten 5.77 Hz note is
[Coll et al., Methods 2.2.3–2.2.5](https://pure.royalholloway.ac.uk/ws/files/33419799/FPVS_novel_emotion_paradigm_Coll_et_al_accepted.pdf#page=11).
They report 57.7 Hz measured refresh, 5.77 Hz stimulation and a fifth-image
oddball at 1.154 Hz. That is ten refresh frames per image. The paper also
uses nine-face explicit trials with an optional target in position five.
The citation is a likely match pending confirmation of the author's name.

On a 100 Hz output, 5.77 Hz would require about 17.33 frames per image.
Constant 17-frame spacing gives about 5.882 Hz. That predictable difference
from the request is separate from irregular frame intervals or dropped frames.
The reference does not qualify a new display mode for Studio.

## Source verification

- The 470 focused Windows engine and runtime checks covered the 240 Hz primary
  with a selected 100 Hz secondary, matching refresh rates on both screens,
  changed screen order, loss of output, mode changes and NumPy 3840 × 2160 sizing.
- The synthetic comparison against `c3b528d` matched all 24 compiled artifacts
  byte for byte, image results, library media, participant data and normalized
  history and workbook contents. Raw CSV and Excel file hashes varied with
  timestamps. Tests retain the previous CSV bytes for deterministic fields.
- Windows Qt tests used synthetic projects on a visible desktop. The temporary
  fixture now seeds both preferences in one atomic write. Separate batches
  avoid long-lived Qt processes that stalled during repeated theme switches.
  Windows on this machine reported just Display 1 at 1920 × 1080 and 60 Hz.
  No physical second display or EEG equipment was exercised on main.
- Python 3.10.11 Windows precommit passed 6,933 tests with 42 skips.
  The GUI focused tier passed 210 tests. The verification configuration,
  documentation hygiene, Windows and Darwin type checks passed.
  Visible checks passed 265 cases in separate batches with two advisory skips.
  In a single open synthetic project, 60 additional step jumps retained
  every draft and kept launch blocked while the setup was incomplete.
  The median click and event processing time was 10.8 ms, maximum 22.9 ms.
  This sample does not qualify every machine or large study.
  Rerun the registered monitor selection, monitor launch, experiment display,
  recommendation and config import tests, Image Resizer, fixation, Setup shell,
  dashboard, project details, Review, stepper, timing drafts and Settings export
  cases in separate visible Qt processes.

## Manual smoke path and remaining acceptance

On Windows at minimum and default sizes, start a new project, edit and jump
between steps, return to Review and verify an incomplete setup cannot run.
Choose and cancel custom colors. Check the preview and reopen saved settings.
Resize a non-square image in a new folder and check both dimensions and source
preservation. Inspect the order of a repeated and an interrupted test run.

The researcher deferred the physical display and soft-image checks. The cause
of the reported softness remains unverified.

- [ ] Follow the display checks in [GUI workflow](../../GUI_WORKFLOW.md) on two
independent monitors at 240 and 100 Hz. Verify the measured output, placement,
scaling, actual frames, drops and marker order.
- [ ] Compare the reported soft images against
the original source files, processed copies and actual display on the lab
system. Optical and EEG claims require separate hardware evidence.
No packaging or publication in this pass.
