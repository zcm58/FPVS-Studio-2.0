# Studio researcher requests and release roadmap

Status: Active

Agreed December 15, 2026. Phase 3 source work is complete on both branches.
The explicit detection study needs to be usable in the **first week of
January 2027**. Reserve a pilot before that week. Revisit priorities if the
display lab or the production release is delayed. Work on the detection study
can proceed independently once its timing dependencies are defined.

**Current checkpoint, December 16.** Phase 1 is complete at `65dcdbc`.
The researcher deferred the Phase 2 dual-monitor and image-fidelity checks.
Phase 3 is complete in both source checkouts. Phase 4 authoring, playback and scoring
passed a windowed synthetic pilot on experimental. Phases 5A through 5D are
implemented and tested on experimental. Test the physical Logitech
controller, fullscreen display and hardware markers before lab collection.
Keep the six-phase participant designer plan separate from this seven-phase roadmap.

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
- Visible Qt runs passed 150 and 108 tests in overlapping selections, including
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
- Experimental precommit passed 7,274 tests and 24 subtests with
  43 skips. Verification configuration passed for all 15 scopes. Main
  precommit passed 6,967 tests with 42 skips.
## How to resume

Start at the first unchecked checkpoint in the current phase. Record the
branch, changes, verification and remaining risks here after each pass.
The numbers in parentheses refer to the original meeting notes. A checked
source test does not qualify physical acquisition.

- Keep stable Windows acquisition and installers on `main`. Start small shared
  fixes there when independent of the new designer, then integrate them into
  `experimental/python-3.11`. Compare both implementations before porting.
  Keep the Qt participant designer, mixed visits, timeline and Recording
  Companion on experimental. Keep security review isolated.
- Use one implementation of the scheduling rules in core and test both
  launch paths. Keep computer-specific choices out of ProjectFile, RunSpec
  and SessionPlan. Preserve compiled plans, output meanings, seeds and
  marker order for existing studies. Keep engine imports lazy.
- For each delivery run focused tests and the repository precommit tier for
  shared changes. Check GUI interactions visibly at minimum and default size,
  update the owning contracts and document installed and hardware tests
  separately. Keep the last qualified build available for rollback.

## 1. Preserve the experimental baseline

- [x] Inventory the experimental changes, including the four-task study
  support, media portability and Review timeline. Exclude participant files,
  local QA projects, environments and unrelated worktree edits.
- [x] Check the verification configuration, documentation and precommit suite.
  Retain the [designer acceptance record](participant-screen-designer.md).
- [x] Commit the baseline separately before changing display behavior.

**Done when** the experimental commit can be checked out independently,
has recorded verification and leaves main untouched.

**December 15 baseline verification.** Experimental Python 3.11 passed the
configuration check, 13 focused documentation tests and precommit with
7,205 passes, 43 skips and 24 passing subtests. The baseline adds the mixed
study and Review workflow to `2240a9b`. Physical acceptance remains open.

## 2. Participant display, frame timing and image fidelity (1, 3, 4, 14)

- [x] Trace Setup, launch, reruns, native mode lookup, fullscreen probe,
  PsychoPy playback and Qt participant screens on both branches. Identify
  where a selection can change or a check can be bypassed.
- [x] Make the experimental Windows choice clear even with equal-size monitors. Include
  the current mode, retain the intended display through the workflow and
  resolve the same device at every handoff. Require a fresh choice on loss
  or ambiguity. Never silently retarget to the primary.
- [x] On experimental validate the chosen display's native refresh against fullscreen measured
  delivery **once per experiment**, before stimulation. Preserve optional
  Setup checks and clearly separate test overrides from acquisition. Reject
  unstable delivery, variable refresh and incompatible saved targets.
- [x] Simulate primary A at 240 Hz and selected B at 100 Hz, then reverse them.
  Include swapped screen order, identical resolutions, disconnects, changed
  modes, mirrored outputs, mixed DPI and an unapproved rate. At 100 Hz a
  5 Hz request takes 20 frames per image. A 6 Hz request cannot divide evenly.
  Explain the effective cadence under the existing frame policy. Do not
  silently modify the saved experiment.
- [ ] Compare the source file, preprocessing output, requested pixels,
  framebuffer and presented detail at different scale factors. Check soft
  images independently of dropped frames. Review the 5.77 Hz citation and
  distinguish refresh arithmetic from irregular presentation.
- [ ] Adapt the shared changes to main and repeat the source and visible
  checks in the Python 3.10 environment before a production candidate.
- [ ] On a real mixed-rate Windows setup collect per-display native and
  observed rates, effective stimulus rate, frame intervals, drops, marker
  order, actual window location and visible artifacts. Compare one and
  multiple conditions. Use photodiode and receiver evidence for optical
  and EEG timing claims.

**Done when** both supported launch paths either present on the verified
display or stop with a useful error, timing and image findings are documented,
and physical evidence identifies which configurations are qualified.

### Phase 2 evidence and next actions

**Shared baseline.** Main `c3b528d` and experimental `65dcdbc` already
looked up a named Windows output, resolved its Pyglet index and compared
native mode and measured delivery. Neither offered 100 Hz. The picker reset
to primary, manual Run advice and calibration could use primary, and Windows
had no check of the actual probe window. Experimental alone already disabled
PsychoPy constructor timing on all playback windows. Keep that behavior
when porting. A dry run of the shared patch against main identified
`gui/runtime_settings_page.py`, `runtime/launcher.py` and
`tests/unit/test_psychopy_engine.py` for manual adaptation. Keep main's
engine creation and existing UI layout. Exclude experimental participant
presenter code. No production changes were applied.

**Experimental source.** See the [selection workflow](../../GUI_WORKFLOW.md#launch)
and [runtime policy](../../RUNTIME_EXECUTION.md#session-flow). Windows remembers
a confirmed GDI output only in the open Studio window. The picker, import,
preview and launch show or use its native mode and dimensions. Reconfirm a
missing choice. A device name identifies a Windows output, not a permanent
physical panel serial number. Recheck the layout after re-cabling.
Acquisition verifies one fullscreen observation per launch. It checks
the actual window on both sides of that observation and checks Windows
metadata on playback opening. Test/Pilot retains its Windows exception.
Use **Check refresh rate** for an explicit observation.

- Simulated four-condition launches selected 100 and 240 Hz independently.
  One measurement covered each visit. The wrong monitor, changes during
  the probe, changed modes, incompatible targets and unstable delivery stop
  playback. Tests cover a negative desktop origin, 150% secondary scaling,
  reordered screens, mirrored paths, cancellation and loss of selection.
- A synthetic NumPy viewport of 3840 × 2160 previously produced a default
  of 1920 × 1080 in stimulus sizing. The renderer now reads the real
  drawable dimensions. Fixed calibration and source files remain unchanged.
  Verify the reported soft images with original examples before assigning
  a cause. Record physical width and viewing distance as well as resolution.
- December 15 Windows source precommit passed 7,230 tests and 24 subtests
  with 43 skips. Focused GUI verification passed 214 tests. Visible Qt
  checks with simulated displays passed 137 with two expected advisory
  skips. A focused rerun after the stale-verification fix passed 38.
  The [scientific comparison](../../../scripts/compare_scientific_environments.py)
  against `65dcdbc` matched all 24 compiled artifacts byte for byte,
  image outputs, participant data and normalized report contents.
  Raw CSV and XLSX hashes include varying write timestamps.
- **One real display only.** Display 1 at 1920 × 1080 reported 60.000 Hz
  and PsychoPy measured 59.979061 Hz in a standalone fullscreen refresh check.
  No participant session or EEG output was involved. No physical 100/240 Hz
  combination, tearing, optical timing or packaged build is qualified.

**December 15 confirmation before push.** The sizing fix is in `c05c82c`.
The integrated regression in `tests/unit/test_psychopy_engine.py` drives
`launch_run` through native mode lookup, the fullscreen probe and image
drawing with simulated Windows and Pyglet outputs. It selects a 3840 × 2160
secondary beside a 1920 × 1080, 240 Hz primary. Only the secondary gets
a measurement, both at 100 Hz and when both outputs run at 240 Hz. Reversing
the Pyglet order after measurement still gives the selected output and the
4K image geometry during playback. All 439 focused tests passed.

On the one connected monitor, a separate check read the Windows device name
from the actual fullscreen window handle at the measurement call. It matched
Display 1 and the 1920 × 1080 drawable. PsychoPy measured 60.003318 Hz against
60 Hz native. Physical secondary-display verification remains open.

**Next hardware pass.** Follow the [manual checks](../../GUI_WORKFLOW.md#launch)
with two independent outputs at 240 and 100 Hz. Check 5 Hz (20 frames at
100 Hz, 48 at 240 Hz) and uniform continuous 6 Hz (17 frames at 100 Hz,
40 at 240 Hz). Confirm the warning and actual event order. Swap primary,
unplug the chosen display between attempts, and change its mode between
preflight and the next opening. Keep project hashes and session evidence.
Do not alter the original study or collect participant data for diagnostics.

## 3. Production quality of life and shared experiment rules (5–9, 15)

- [x] Let researchers jump directly between Setup steps on first use,
  preserve drafts and keep final validation. Check both main's step bar and
  experimental's sidebar. Confirm Image Resizer creates its default sibling
  folder, expose the destination and support custom dimensions (5, 6).
- [x] Offer custom resting and target fixation colors with a preview (8).
  Make pseudorandom presentation order easy to audit in a file, using
  existing detailed events where available. Distinguish planned and observed
  images and account for aborts, repeats and export permissions (9, starred).
- [x] Enter whole oddball cycles and display read-only seconds computed from
  cycles × images per cycle × frames per image ÷ refresh Hz. Keep condition
  repetitions separate. Preserve older time-based projects without rounding
  their schedules on open (15).
- [x] Allow any background, including black, with contrast modulation (7).
  Specify the trough, test pixel values and the waveform, retain historical
  gray behavior, and document implications before shipping.
- [x] Deliver independently verified changes to main in small groups,
  integrate into experimental and check old studies and exported results.

**Done when** each delivered improvement works in its intended interface,
old studies replay unchanged and scientific changes have explicit acceptance.

## 4. Explicit detection pilot on experimental (13)

### Special condition scaffold

A researcher can start an FPVS-Oddball project with only Explicit detection
or mix it with ordinary conditions. Keep one Conditions list, the same media
import, ordering, duplication and save workflows. Keep this on experimental.
Use a local condition preset, never a new immutable project category.

- [x] Author and persist a typed trial recipe. Preserve existing project bytes
  for ordinary studies. Reject incompatible settings, including an oddball
  trial count larger than the total.
- [x] Show the two trial patterns and exact totals in a Qt editor. Edit trial
  count, image count, target position, oddball count, question, independent
  shuffles, fixation and response methods. Verify cancel, reopen and mixing.
- [x] Resolve deterministic trial roles and image selections. Separate trial
  and image order from session order. Show stimulation-only time in Timing.
- [x] Protect the draft from ordinary continuous playback and lossy exports.
  Check both themes, the authoring flow and regression coverage.

**Trial count and order revision**

- [x] Replace the percentage with an exact count (20 out of 40 by default).
  Load earlier percentage recipes without rounding. Validate the full range
  from zero to all trials and reject counts larger than the trial total.
- [x] Show every trial number and whether it contains the oddball. Keep the
  preview stable across edits, save and reopen. Let researchers reshuffle the
  trial order independently of image order. Preserve ordinary schedules.
- [x] Check the preview against the planned roles, including both themes,
  a non-divisible ratio, long orders, revising and cancelling a draft.

The saved condition owns a trial seed. The preview and planner use the same
trial-order function. The windowed pilot matched every saved trial role.

**Detection order controls**

- [x] Share Setup's order labels and seed resolution. Keep image selection
  independent of target placement and leave ordinary conditions unchanged.
- [x] Preserve existing recipes, clearly distinguish saved orders from examples
  and keep the exact target count, including all-base and all-target runs.
- [x] Check launch retries, repeat visits, mixed sessions, playback and scores.
  Verify saving, reopening and keyboard editing at both dialog sizes and themes.

**Editor layout**

- [x] Pair total and oddball counts, then image count and position, beside the
  two sequence examples. Keep both previews visible with the default settings.
- [x] Group order controls and answer options with their respective previews.
  Preserve the full order at 40 trials, paging, keyboard focus and draft isolation.
- [x] Inspect both themes at 720×520 and 810×610, including invalid counts,
  a long question and 1,000 trials. Confirm the same planner output and save path.

The editor now pairs the four numeric controls with a common position axis.
The full-width trial order has its own shuffle controls. Response choices sit
below the prompt and the footer shows the totals before saving. The editor
uses the existing recipe and planner. Focused verification covered nine visible
editor tests, 214 GUI checks and 13 documentation checks. The narrow last page
and the light-theme error label both needed corrections during visual review.

**December 16 verification on experimental/python-3.11.** The precommit suite
passed 7,301 tests with 43 skips after the count revision. All 6,200 valid
legacy count and percentage pairs yielded identical schedules at the same seed.
A mixed project saved and reopened with seven oddballs in 31 trials. All
31 cells matched the planned fifth image, including after cancelling a new
shuffle. Visible Qt checks covered both palettes, editing,
cancellation, mixed and detection-only projects, save, reopen and duplication.
Fixed a hidden hint taking up space in the word editor and reran the combined
layout and special-condition checks (49 passed). See the
[Setup contract](../../GUI_WORKFLOW.md#special-conditions).

### Playback implementation checkpoints

- [x] Compile the saved role order and separate image draws into one auditable
  image stream. Reject mismatched frame, role, fixation and marker schedules.
- [x] Keep the native display and image cache alive across trials. End each
  stream with a real offset flip, drain triggers, then show one self-paced
  question. Keep response time out of frame intervals.
- [x] Accept enabled Y/N keys, mouse or mapped controller inputs. Check the
  controller before the visit, require release, reject unplug and handle Escape.
- [x] Persist per-trial evidence and score four detection outcomes. Preserve
  answers on interruption and keep test and participant results identifiable.
- [x] Exercise synthetic playback, input, checkpoints and both project types.
  Report physical gamepad, display and marker verification separately.

**Playback evidence, December 16.** Experiment Test Mode, participant 0,
windowed 960×600, strict timing off, synthetic images and input, null markers.
The 40-trial run matched every saved role. All 360 images and 3,600 intervals
completed at approximately 60 Hz. Intervals ranged from 16.19 to 17.40 ms.
All 40 prompts were answered using keyboard, mouse and simulated controller
buttons. The test deliberately produced ten of each outcome. Separate tests
covered Escape, missing and disconnected devices, stale keys and held buttons.
A saved and reopened mixed study completed ordinary → detection → ordinary
through the document launcher with Qt instructions and completion. One
native window and image cache serve all questions in the detection run.

Studio keeps trial results under `logs/explicit_detection/`. Its simplified
Toolbox config cannot describe the recipe. The document launcher skips
this handoff for projects containing detection, including mixed projects.
Keep participant studies on experimental. The existing acquisition and
protocol checks remain in effect.

Precommit passed 7,313 tests with 43 skips. A separate visible Qt selection
passed 159 checks. The 18 ordinary plan fingerprints at 60 and 120 Hz
matched `9aa575c`. Mock frame intervals, cadence and markers also matched.
Repeated mock playback medians overlapped (25.95 ms baseline, 26.05 ms local).
These measurements do not establish fullscreen, controller or EEG timing.

### Pilot acceptance

- [ ] Author one condition with 40 trials of nine images. Positions 1–4 and
  6–9 are neutral. Only position 5 can be fearful. Randomize exactly 20
  target-present and 20 all-neutral trials with a reproducible seed. Define
  image reuse, rate, answer keys and response deadline with the researcher.
- [ ] Compile and present each nine-image stream with frame-locked timing.
  Ask “Did you see fear?” after **every** stream. Record the response,
  latency from prompt onset, target presence, images and trial identity.
  Distinguish omissions from negative answers. Validate any required prompt
  timing before claiming response precision.
- [ ] Build, save, reopen and pilot from the GUI. Check 360 presentations
  (340 neutral, 20 fearful), 40 prompts, hit, miss, false alarm and correct
  rejection scoring, missing responses, interruption and export.

**Done when** the researcher can run and audit the pilot in the first week
of January without scripts or 40 separately authored conditions.

## 5. Participant workflow and recovery (2, 11, 12)

December 16, experimental branch starting at `0b20aba`. Source implementation
and workstation checks cover 5A–5D. Installed and physical qualification stays
open. No publishing or promotion is included.

- [x] **5A.** Map a controller button to Continue independently of fixation responses.
  Check keyboard support, held buttons and disconnects (2).
- [x] **5B.** Edit and repeat the tutorial like a condition, with an independent
  tutorial fixation cross that inherits experiment defaults initially (11).
- [x] **5C.** Support explicit early stopping and linked continuation from a safe
  boundary. If interrupted in condition 3, preserve completed 1–2, restart
  3 and continue the frozen remaining order. Keep partial data auditable
  and distinct from standalone reruns. Define skips and repeats explicitly (12).

**Source checkpoints.** Settings has an independent release-gated Continue
binding. Setup stages tutorial instructions, rounds, optional R replay and
a cross override. The first 50 controller/renderer tests, 126 compiler,
fixation and launcher tests and 15 focused visible and runtime cases passed.
Full and compact simulated serial visits stopped halfway through occurrence
3, restarted it, stopped again and finished the remaining sequence. The
cohort retained two aborted visits and a completed suffix. Tests cover
mixed memory, counting and masking flow, native fixation lead-ins, detection
schedules, unchanged tasks, stale claims and mismatched metadata. An initial
Tab-order regression was fixed and verified in light and dark themes.

**Verification on Windows.** All 36 full, selected and standalone fingerprints
for ordinary and mixed detection studies matched `0b20aba` at 60 and 120 Hz.
Focused tiers passed 214 GUI, 712 engine, 842 compiler and 1,293 runtime
checks with five runtime skips. The final visible selection passed 91 tests
with isolated synthetic profiles and stubbed controller and recording input.
Checked Settings at 860 × 560 and 1000 × 680, tutorial at 600 × 480 and
680 × 520, Review at 1120 × 720 and 1280 × 820, recovery at 640 × 440 and
760 × 520 in light and dark. The participant details check used 600 × 360.
Follow [navigation and practice](../../GUI_WORKFLOW.md#participant-navigation-and-practice)
then [interrupted conditions](../../GUI_WORKFLOW.md#interrupted-conditions)
to repeat the visible workflow. Check release between pages, answer isolation,
an R repeat and the link back to the prior visit.

**Final checks.** `./scripts/verify.ps1 -Scope repo -Tier precommit -Workers 4`
passed Ruff, compilation, Windows and macOS type checks, harness checks
and 7,360 tests plus 24 subtests. There were 43 skips, including unavailable
Windows symlink privileges. The focused documentation tier passed 13 tests.
The separate visible Qt selection above used synthetic data and local
settings. No remote, installed-build or hardware verification is implied.

**Recording overhead.** An initial comparison was noisy and sometimes slower.
Removed redundant recovery writes for absent pre-tasks and block breaks.
Hash the plan before the atomic write, then verify and parse the same bounded
bytes on recovery. A regression test compares the snapshot with the normal
JSON writer. With other tests idle, alternated four groups of five visits per
build (baseline, current, current, baseline, then reversed). Compiling and
running eight conditions with compact reporting, simulated serial, a stub
engine and 58,400 simulated frames took a median 824.5 ms at `0b20aba`
(range 803–1101) and 819.5 ms on Phase 5 (766–1061). The ranges overlap.
These measurements include real checkpoint and workbook writes. They do
not establish physical frame timing.

**Reproduction and path checks.** Run
`./scripts/verify.ps1 -Scope gui -Tier focused -Workers 4` and repeat with
`engine`, `compiler` and `runtime`. In an isolated visible Windows session
use `FPVS_ALLOW_QT_TESTS=1` with pytest on the five GUI modules listed
below plus `test_run_page_launch.py` and `test_welcome_settings_flow.py`.
Select the tutorial, controller, participant form, launch and recovery
cases. Smoke tests stub the controller, recording confirmations, participant
details, display selection and launch worker where appropriate. Visible
bounds, wrapping and button size checks passed. The two collection warnings
were for the Test Mode dialog and selection helper classes.

Setup uses the active project's `project.json`. Snapshot, acknowledgement,
acquisition and participant result paths resolve under that project's
`logs/`. Continue uses computer-local `continue.json` alongside the detection
mapping. Cancelling tutorial edits leaves Setup unchanged. Missing mappings
permit keyboard navigation. Missing or changed snapshots cannot authorize
continuation. Missing locks and rejected recording prompts prevent launch.

**Windowed diagnostic.** Used the private decorated launcher profile and
its Test Mode gate, ID 0, null output, event keyboard, strict timing off.
The synthetic one-condition study used an enlarged white/red practice cross,
F and a 30 s response window for automated input. Session `session-0000000073`
visit 1 stopped on focus loss before playback. Visit 2 used PsychoPy pages,
completed three hits, R and three more hits. Visit 3 passed the Qt and
PsychoPy handoff with three hits. Both successful visits completed one
block, one condition, 25 images at ten frames each, no authored questions
and 250/250 measured frames. Refresh was 60.0026 and 60.0016 Hz respectively,
max intervals 21.60 and 20.53 ms, zero intervals above 25 ms. Waiting and
practice are outside those counts. Physical Logitech input, installed
fullscreen, optical timing and receiver-side EEG markers remain unqualified.

**Operating limits.** Enable repeat visits before collection. The new
continuation action requires verified evidence and unchanged setup and media.
Historical records without a snapshot digest keep the previous rerun path.
Never merge recording clocks or treat the first visit as complete. Practice
scores and counting baselines are local to the recording. See the
[execution contract](../../RUNTIME_EXECUTION.md#interrupted-condition-recovery).

<details>
<summary>Phase 5 files changed</summary>

- `docs/`
  `ENGINE_INTERFACE.md`, `GUI_WORKFLOW.md`, `PROJECT_CONFIG.md`, `RUNSPEC.md`,
  `RUNTIME_EXECUTION.md`, `SESSION_PLAN.md`
- `docs/exec-plans/active/`
  `studio-researcher-roadmap.md`
- `src/fpvs_studio/core/`
  `compiler.py`, `models.py`, `run_spec.py`, `session_plan.py`
- `src/fpvs_studio/engines/`
  `base.py`, `psychopy_tasks.py`, `psychopy_text_screens.py`
- `src/fpvs_studio/gui/`
  `condition_recovery_dialog.py`, `document_runtime.py`, `gamepad_dialog.py`,
  `main_window.py`, `participant_input.py`, `participant_playback.py`,
  `participant_transition.py`, `project_overview_page.py`,
  `review_flow_model.py`, `run_page.py`, `settings_dialog.py`,
  `setup_wizard_page.py`, `tutorial_dialog.py`
- `src/fpvs_studio/runtime/`
  `condition_recovery.py`, `data_sharing.py`, `gamepad.py`, `launcher.py`,
  `participant_results.py`, `run_worker.py`, `task_runner.py`
- `tests/gui/`
  `test_condition_recovery_dialog.py`, `test_participant_playback.py`,
  `test_setup_project_details.py`, `test_setup_review.py`,
  `test_special_conditions.py`
- `tests/unit/`
  `test_condition_recovery.py`, `test_psychopy_recall_input.py`,
  `test_runtime_launcher_flow.py`

</details>

### 5D. Reserved recording markers

- [x] Reserve 58 for early stop and 59 for linked restart. Prevent collisions
  in authoring, generated assignments, compilation, exports and frozen launches.
- [x] Send outside timed presentation, persist distinct local evidence and
  update the About reference. Keep test modes silent.
- [x] Verify Toolbox import, recording boundaries and legacy marker maps
  with paired synthetic visits. Check error handling and run both repositories'
  verification gates. Physical qualification stays separate.

**December 16, Studio experimental/python-3.11 and Toolbox experimental/main.**
Help > About lists default and active trigger assignments. Keep 55 for the
usual oddball. Correct reserved codes in Setup before compiling. Preserve
historical data and reject conflicting frozen launches. The receipt stores
session attempts outside frame logs. Crashes can leave no marker. Sender UTC
times do not establish receiver timing.

**Paired evidence.** A synthetic compact recording stopped in condition 3,
resumed, stopped again and finished on visit 3. The exported visits carried
58, then 59 and 58, then 59. Toolbox deferred two exceptions and reopened
the reviewed project with one matched synthetic placeholder. Completed
import succeeded. A synthetic 600 Hz event array retained restart sample
zero and five clean occurrences. No partial recording was joined to the
completed visit. The serial and Unicorn paired probes each reopened 43
attempts including 42 oddballs. All seven paired fixtures passed.
Explicit legacy mappings remain readable. New Studio assignments on ordinary
Toolbox saves reject reserved numbers. Unrelated manual projects keep their
own marker semantics.

**Checks.** Studio precommit passed 7,371 tests and 24 subtests with 43
skips. Both type checks passed. Trigger scope passed 468 tests. Visible
Studio checks passed 87 tests including light and dark About at minimum and
default size. Six simulated output routes verified marker ordering and
drain behavior. Additional checks covered failed restart before presentation
and a standalone rerun without a restart. The initial failures identified
fixtures using 58 as a spare value, an isolated method missing the new guard,
a simulated null sender in a recording and a mock counting the wrong
callback. Those tests now distinguish reserved conflicts and stimulus writes.
Toolbox precommit passed 453 tests with 2 skips, project I/O 1,834 with 15
skips and processing 4,117 with 10 skips. Toolbox visible UI, physical
Logitech input, installed fullscreen and physical marker timing remain
unverified. See the Toolbox project I/O contract for the manual cohort check.

<details>
<summary>Phase 5D changed files</summary>

Studio

- `docs/` — `GUI_WORKFLOW.md`, `PROJECT_CONFIG.md`, `RUNTIME_EXECUTION.md`,
  `exec-plans/active/studio-researcher-roadmap.md`
- `src/fpvs_studio/core/` — `compiler.py`, `execution.py`, `masking.py`,
  `project_config.py`, `trigger_codes.py`, `validation.py`
- `src/fpvs_studio/gui/` — `about_dialog.py`, `components.py`,
  `condition_modifier_dialog.py`, `condition_pages.py`, `condition_setup_step.py`,
  `document.py`, `document_conditions.py`, `experiment_designer_dialog.py`,
  `setup_wizard_page.py`
- `src/fpvs_studio/runtime/` — `acquisition_evidence.py`, `recording.py`,
  `run_worker.py`, `study_handoff.py`, `triggers.py`
- `tests/gui/` — `test_setup_conditions.py`, `test_update_dialog.py`
- `tests/unit/` — `test_attentional_blink_stream_core.py`,
  `test_condition_recovery.py`, `test_data_sharing_gui_jobs.py`,
  `test_data_sharing_runtime.py`, `test_masking_event_markers.py`

Toolbox

- `docs/agent/architecture/` — `fft-crop-method.md`, `project-io.md`
- `src/Main_App/gui/` — `marker_occurrence_review.py`, `studio_cohort_review.py`
- `src/Main_App/io/` — `studio_acquisition_evidence.py`
- `src/Main_App/processing/` — `marker_integrity.py`, `preflight_qc_plan.py`
- `src/Main_App/projects/` — `project.py`, `studio_cohort.py`, `studio_handoff.py`
- `tests/processing/` — `test_marker_integrity.py`
- `tests/project_io/` — `test_condition_trigger_maps.py`, `test_fpvs_config_import.py`,
  `test_studio_acquisition_evidence.py`, `test_studio_cohort.py`

</details>

## 6. Scientific parity, migration and beta

- [ ] Compare historical projects across both branches for compiled timing,
  randomization, fixation, triggers, answers, archives and Toolbox import.
  Test migration on copies, including older projects and rollback.
- [ ] Close the [participant designer](participant-screen-designer.md)
  display and timing gates, mixed-task transfer to a second workstation,
  packaging dependencies and supported OS checks. Separate diagnostic
  playback, installed fullscreen and physical EEG evidence.
- [ ] Run a limited approved beta, log issues and retest fixes. Document
  any intentionally changed scientific output and unresolved exclusions.

**Done when** regressions are resolved, beta and rollback evidence is
available and the release decision can be made independently.

## 7. Promotion decision

- [ ] Review support, migration, installer, update and hardware readiness.
  Decide whether to promote experimental as Studio 4.0 and separately
  approve the scope of any Recording Companion release.
- [ ] Only after approval, integrate the qualified candidate into main,
  build through the main release workflow, verify upgrades and rollback,
  and publish only with release authorization.

**Done when** the approved build and its support limits are documented
and the previous qualified release remains recoverable.

## Separate research follow-up (10)

Locate prior results with angry faces as base and neutral faces as oddball.
Compare with neutral base and angry oddball. Report what the existing data
support before drawing conclusions or sharing anything externally.
