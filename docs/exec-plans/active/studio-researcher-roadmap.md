# Studio researcher requests and release roadmap

Status: Active

Agreed December 15, 2026. Phase 3 source work is complete on both branches.
The explicit detection study needs to be usable in the **first week of
January 2027**. Reserve a pilot before that week. Revisit priorities if the
display lab or the production release is delayed. Work on the detection study
can proceed independently once its timing dependencies are defined.

**Current checkpoint, December 17.** Phase 1 is complete at `65dcdbc`.
The researcher deferred the Phase 2 dual-monitor and image-fidelity checks.
Phase 3 is complete in both source checkouts. Phase 4 authoring, playback and scoring
passed a windowed synthetic pilot on experimental. Phases 5A through 5D are
implemented and tested on experimental. Phase 6 source comparisons are
complete. Phase 7 has a separate 4.0.0 integration candidate.
Workstation qualification and the approved beta remain open.
Test the physical Logitech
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

- [x] Compare historical projects across both branches for compiled timing,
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

### 6A. Source comparison, December 16, 2026

Studio main `253d936` (Python 3.10.11), experimental `5543807` (3.11)
and Toolbox experimental/main `2503d2fa` on Windows. The reference matched
remote main. No source branches were switched. Evidence covers copied study
definitions and assets, simulated answers and synthetic recordings. No
participant answers, identifiable results or raw research EEG were used.

**Historical replay.** Before each comparison, isolate the editable file
and stimuli, reject external paths and links, and hash the originals. Use
`scripts/fingerprint_compiler.py` from experimental against each source
checkout and its matching interpreter. Use the project's seeds and refresh
preference (60 Hz fallback), with a zero seed for missing legacy seeds.
Compare the ordered full session, every individual run and each selected
session by exact serialized SHA-256 or the same rejection. Recheck after
a candidate save and reopen, then restore the original on a separate copy
and rerun the reference. Rechecking the original input hashes passed.

| Scope | Observed outcome |
| --- | --- |
| 14 local QA projects, schemas 1.0 through 1.17, 168 planned comparisons | 155 byte-identical outputs on 13 common projects, four identical rejections, nine candidate-only outputs |
| Complete plans on both branches | 11 plans, 108 occurrences, 554,700 frames, 12,162 scheduled markers, 661 fixation events and 154 task modules. Exact timing, image order, triggers, task order and fixation schedules matched. |
| Experimental-only styled project | Main rejects `participant_style`. Candidate adds four occurrences, 1,200 frames, 22 markers and eight task modules. |
| Candidate save and reopen | 164 outputs and four rejections unchanged. Original-file rollback restored all 14 reference outcomes, including the unsupported styled project. |

Two projects rejected the full session and one selected session each.
The existing rule forbids equal neighboring fixation counts. The fixed
schedules violated that rule on both branches. In isolated revisions, keeping the derived
stimulus seed and using explicit fixed randomization with alternate fixation
seeds (9 and 89) gave 13/13 and 17/17 valid comparisons respectively.
Those revisions are excluded from the parity counts.
Changing a seed changes a study. Never silently reroll a collected schedule.

**Answers and timing.** Repeat `scripts/compare_scientific_environments.py`
using main to prepare shared inputs, measure both environments and run
main again with the 3.11 interpreter. All 24 compiled artifacts, decoded
pixels, participant records, normalized CSV and workbook contents matched.
Across environments nine PNG encodings differed, including four rotated
assets that can trigger review on regeneration. Existing assets retained
the original fingerprint. The same-interpreter comparison differed only in
raw timestamped reports.

Paired deterministic checks matched 36 response-window boundary cases at
six rates, eight recognition and feedback records, and one text answer in
each export mode after excluding the write timestamp. A deliberately wrong
answer failed comparison. Replay of 18 simulated 100-frame streams covered
three duty modes with either clean intervals or one doubled interval at
frame 0, 39, 49, 89 or 99. Both engines identified all 15 injected delays
and three controls. All 1,800 intervals and 54 marker submissions matched.
No live participant or physical timing inference follows from this replay.

**Archives and rollback.** An older masking study retained all 25
fingerprints across forward bundle import, save, reopen and original-copy
rollback. Main rejects the candidate's Open Sans bundle declaration
(`participant_fonts`). Preserve the original project, its media, logs,
versions, original bundle and qualified application separately. Roll back
between visits by reopening the preserved copy with its compatible build.
Do not strip fields or rely on reverse import of a new bundle.

**Toolbox.** Setup exports from all 13 shared projects agreed after removal
of producer metadata. Ten per branch reopened with the expected maps and
matching frequency protocols. Two names with Windows-invalid characters
(> or :) were rejected and both imported after renaming on test copies.
One masking study is outside the supported analysis contract. The extra
candidate setup also fails the stream-duration restriction. Keep those
exclusions explicit. Setup import does not certify launchability or EEG.
Twelve synthetic BDF files at 600, 1,200 and 2,048 Hz covered control,
stop, restart and both markers. All decoded samples matched the generated
events. Interrupted blocks required review and each valid 144-cycle span
began at the first oddball and lasted exactly 120 seconds. No raw clocks
were joined.

### 6B–6C. Workstation checks and remaining gates

- [x] Relocate the mixed-task bundle with its source unavailable. A retained
  four-condition design kept 252 asset hashes, styles and 1,200 stimulus
  frames. A synthetic mixed project ran after relocation in full and
  compact modes with 480 simulated frames and 15 task records each.
- [x] Run the windowed participant probe in dual and single modes with
  `--auto`, synthetic ID 0, null markers, no strict timing and 960 × 600
  windows. Each completed 100 frames, markers 1 at frame 0 and 55 at
  40 and 90, four correct selections and rating 4. Observed 60.003 and
  60.023 Hz, maxima 17.169 and 17.443 ms, no interval over 25 ms. These
  are diagnostic flip intervals with a temporary monitor definition.
- [x] Verify source and dependency checks. Studio precommit passed 7,373
  tests and 24 subtests with 43 skips. Overlapping focused passes covered
  packaging (246), updates (377), macOS source on Windows (2,063), engine
  (712), compiler (842), project I/O (1,051) and runtime (1,307). Windows
  base, engine and development requirements passed including the pinned
  MoviePy archive hash and pip check. Toolbox push checks passed for the
  [agent harness](https://github.com/zcm58/FPVS-Toolbox/actions/runs/49850888004)
  and [Python package](https://github.com/zcm58/FPVS-Toolbox/actions/runs/49850887949).
  No Studio push run was returned for this experimental SHA.
- [x] Prepare a local synthetic kit with tested Navigation, Detection and
  Mixed bundles, Navigation Toolbox setup, checksums, worksheet and log.
- [ ] Qualify the actual build. The trial environment lacks PyInstaller.
  The source still declares 3.2.1, already tagged. No installer, update
  or release was built. Use a separately approved main candidate for
  installation, upgrade, launch and rollback acceptance.
- [ ] On a second PC verify mixed-task transfer, actual Logitech mappings,
  display selection and scaling. On the acquisition setup verify fullscreen,
  optical timing and received EEG codes including 58 and 59. Check native
  Mac source separately. See the [lab worksheet](../../agent/phase-6-lab-checks.md).
- [ ] Obtain beta approval, record tester findings, resolve regressions,
  retest and record exclusions before the separate promotion decision.

### 6D. Windows gamepad qualification and setup

December 16, experimental/python-3.11 at `5543807`. Keep assignments on
the individual computer. The physical response check belongs in the
operator workflow before recording confirmation. Use only simulated pads
in automated tests.

- [x] Add native XInput alongside Windows joystick support. Keep existing
  joystick numbers intact. Select one interface at a time and reject
  mixed-source assignments. Windows can expose the same device twice.
  Slots and capability reports cannot uniquely identify identical pads.
- [x] Add **Settings > Gamepad & Input**, live action highlighting, paired
  Yes/No assignment, separate Continue, reset, Windows diagnostics and
  Logitech mode guidance. Retain the General and condition editor shortcuts.
- [x] Require fresh, ordered Yes and No presses and releases on relevant
  Home, Run and recovery launches. Derive recovery requirements during
  the existing frozen-plan read. Scope verification to the launch worker.
  Keep the check and all controller polling out of stimulus intervals.
- [x] On optional Continue loss, keep the keyboard live and report the
  issue. At a required question, retain earlier answers, record a
  disconnect omission and interrupt. Preserve the timestamp of a keyboard
  answer while checking for simultaneous controller failure.

**Windows source evidence.** Native XInput and WinMM loaded and found
zero devices. All four XInput slots reported disconnected. Test doubles
exercise both interfaces in memory without installing a driver or sending
system events. A sweep checked all 65,536 button masks and 34,292
assignment combinations with distinct Yes and No, including 2,348
Continue conflicts. One thousand simulated launch contexts, including
250 exceptions across four reused worker threads, left no stale checks.

Inspected light and dark Settings at 860 × 560 and 1000 × 680.
Reduced the sidebar spacing and removed the empty message row so all
categories and Logitech guidance fit at minimum size. Checked assignment,
controlled disconnect, the keyboard choice and the verification gate.
Compared diagnostics paths with the system files using a stub launcher.
See [Windows setup and expected behavior](../../GUI_WORKFLOW.md#participant-navigation-and-practice)
and the [lab checks](../../agent/phase-6-lab-checks.md).

The 15:36 Central windowed PsychoPy diagnostic used a private synthetic
shapes project, test ID 0, 960 × 600, a temporary monitor definition,
strict timing off and a null backend. Two Continue screens required
release. Four nine-image trials recorded Yes, No, No, Yes from the
simulated controller, two hits and two correct rejections. All 360 frames
and intervals were present. Maximum 18.395 ms, none over 25 ms. Null
callbacks matched the plan at frame 0 (1) and frames 40 and 310 (55).
This measures source behavior only. Physical Logitech, Xbox, other
controllers, receiver/USB latency, installed fullscreen, optical timing,
EEG hardware and the external beta remain separate gates.

**Regression evidence.** Focused GUI 214 passed, engine 712 passed and
runtime 1,308 passed with five Windows permission skips. The repository
precommit pass covered 7,378 tests, 24 subtests and 43 skips. Type checks
passed for 374 Windows and nine Darwin source files. The documentation
budget check caught an overlong architecture entry in the first pass.
The revised entry points to the owning contracts.

A broad 792-case visible Qt run flagged ten cases. Rechecking on an isolated
archive of `5543807` and the changed checkout gave the same seven passes
and three failures. The Unicorn checks missed the Windows presenter
factory. The library update fixture adopted a project it had never saved
to disk. Updated those test fixtures and verified the per-visit context
inside recording preflight. All ten passed together on retry. Neither the
recorder checks nor the stale-project guard was relaxed.
The final visible matrix passed all 792 cases across 16 modules in
separate processes. Two participant-results fixtures initially failed
during temporary QSettings writes. That module passed all nine cases
on a fresh retry. The intermittent settings write issue also appeared
elsewhere in the combined pass. It remains a test-environment caveat.

<details>
<summary>Phase 6D changes</summary>

- `ARCHITECTURE.md`, `docs/ENGINE_INTERFACE.md`, `docs/GUI_WORKFLOW.md`,
  `docs/RUNTIME_EXECUTION.md`, `docs/agent/agent-index.md`,
  `docs/agent/phase-6-lab-checks.md` and this plan
- `src/fpvs_studio/engines/` — `base.py`, `psychopy_detection.py`,
  `psychopy_text_screens.py`
- `src/fpvs_studio/gui/` — `components.py`, `gamepad_check.py`,
  `gamepad_dialog.py`, `gamepad_panel.py`, `main_window.py`,
  `participant_launch.py`, `participant_playback.py`, `run_exports.py`,
  `run_page.py`, `settings_dialog.py`
- `src/fpvs_studio/runtime/` — `condition_recovery.py`,
  `explicit_detection.py`, `gamepad.py`, `xinput.py`
- `tests/gamepad_simulator.py`, `tests/qt_test_files.txt`
- `tests/gui/` — `test_condition_recovery_dialog.py`, `test_gamepad.py`,
  `test_participant_playback.py`, `test_project_version_dialog.py`,
  `test_randomization_controls.py`, `test_recording_setup.py`,
  `test_settings_dialog.py`, `test_special_conditions.py`
- `tests/unit/` — `test_condition_recovery.py`, `test_detection_playback.py`

</details>

### 6E. Visual button checks

December 16. Operate mode. A researcher should be able to identify a working
button and its assigned action without starting playback. Extend the current
controller assignment and preflight dialogs. Keep their save, cancel and
release rules. Use the existing Settings page for an optional diagnostic.

- [x] Offer the supplied Xbox layout, Logitech F310, F710 and DUALSHOCK 4
  illustrations for compatible button counts. Never infer a controller
  brand from the input source or alter a live button number when changing
  the illustration. See 6F for the generic default.
- [x] Depress the active keycap and retract its edge on a fresh press.
  Retarget on release, retain the last input and use both rings and text
  for assignments. Settle immediately with reduced motion. Repaint only
  for changed input and brief transitions. Reuse the current samples.
- [x] Guide several physical presses, releases and optional disconnect,
  reconnect and confirmation. Never save bindings, qualify a visit or
  alter research data through this exercise.
- [x] Inspect both themes, 460 and 540 wide dialogs, minimum/default
  Settings, short taps, simultaneous presses, focus changes, device changes
  and missing input. Keep acquisition timing outside the UI.

The Xbox outline, center controls and offset sticks follow the researcher’s
reference. The other native Qt drawings use the
[Logitech F310 guide](https://www.logitech.com/assets/35017/gamepad-f310-gsw.pdf),
[Logitech F710 guide](https://www.logitech.com/assets/34885/2/f710620-002923003403gswamr.pdf)
and [Sony DUALSHOCK 4 controls](https://manuals.playstation.net/document/en/ps4/basic/pn_controller.html).
The illustrative Windows joystick positions use common
[Windows button mappings](https://github.com/mdqinc/SDL_GameControllerDB/blob/master/gamecontrollerdb.txt).
No images, network service or controller database are needed at runtime.

`gui/gamepad_map.py` uses the assignment, preflight or diagnostic dialog's
existing sample. `gui/gamepad_test_dialog.py` owns the optional guided test
under Settings. Unexpected driver errors stop the test. Neither the
illustration nor test state enters the local binding, project or visit.
See [setup](../../GUI_WORKFLOW.md#participant-navigation-and-practice) and
[physical checks](../../agent/phase-6-lab-checks.md).

**Windows verification.** In visible light and dark windows, inspected
Settings at 860 × 560 and 1000 × 680 and the check and assignment dialogs
at widths 460 and 540. Widened the layout control and kept long button
names with their actions. The simulated sweep covered every reported
button across joystick counts 2–32, the available illustrations and
XInput. Across 80 views, 1,274 individual presses changed the drawing
and returned to the original pixels on release with zero device reads
by the renderer. Compared 21 matching frames per mode on the dark
460 × 557 Xbox check, including a rapid reversal. Press and release
retargeted from the current pose over 110 ms. Reduced motion settled
immediately. These were manually advanced Qt timelines.

The registered Qt selection passed 43 tests after fixing test teardown
to let parents dispose of their own dialogs. The focused GUI check
passed 214 tests. Checked release gating, wrong and overlapping buttons,
loss of focus, a device or slot change, driver errors, return verification
and unchanged local settings. Verified the optional reconnect sequence
with both simulated Windows sources. This is software evidence only.
Physical pads, USB or wireless latency, installed fullscreen presentation,
optical timing and EEG marker receipt still require lab checks.

The repository precommit run passed 7,378 tests and 24 subtests with
43 platform and permission skips. Type checking passed for 376 Windows
and nine Darwin files. The final legend wrapping adjustment also passed
the visible Qt selection, changed-file Ruff and type checks.

### 6F. Generic gamepad fallback

- [x] Offer an unbranded layout in assignment, Settings tests and launch checks.
  Use it for an unknown controller or a layout that is no longer available.
  Keep digital XInput labels and raw Windows joystick numbers intact.
- [x] Verify manual choices, unavailable layouts, disconnection and both
  themes. Check the complete Phase 6 change before the experimental push.

December 16. **Generic gamepad** is the first choice for unidentified
devices. Only an explicit, compatible model name or a manual selection
can open a branded drawing. An unavailable choice falls back to generic.
No new USB probe, device fingerprint or saved setting is needed. XInput
shows the standard digital controls on a neutral shell. Windows joystick
shows its raw numbers on that shell. A missing controller still blocks
a required check.

The registered Qt selection passed 53 tests and the focused GUI tier
passed 214. A visible sweep of 82 views in both themes exercised 1,302
simulated presses. Every control lit up and returned to its resting image
without an extra device read. Verified the generic drawing in assignment,
diagnostics and launch at 460 and 540 logical pixels, with light and dark
Settings at 860 × 560 and 1000 × 680. Rechecked keyboard layout selection,
label fit and the three-button test at 125% Qt scaling. No physical device
was connected. See the [lab checks](../../agent/phase-6-lab-checks.md).

## 7. Promotion decision

### 7A. Isolated source integration

December 17. The version-only change on `experimental/python-3.11` is
`a1d350e` (Studio 4.0.0). The separate `codex/studio-4-integration` branch
combines it with `253d936`. Production, the installer and Companion remain
outside this step.

- [x] Reconcile 40 sections in 25 files and review ten automatic changes.
  Keep one refresh check per visit, the selected display and the per-launch
  participant presenter. Preserve fixed detection trials alongside editable
  ordinary cycles, keyboard fallback, linked recovery and image order warnings.
  Use the existing reporting CSV safeguard for masking as well as task output.
- [x] Recheck older studies, Windows Setup and launch, timing, recovery,
  exports and the local Toolbox handoff using private synthetic data.

**Verification.** All eight focused scopes passed. Windows type checking
covered 376 files and the Darwin adapter check covered nine. The precommit
suite passed 7,382 tests and 24 subtests, with 43 platform or permission
skips. A separate 87-case visible Qt selection
covered light and dark Setup at 1120 × 820, long labels, first-use jumps,
legacy durations, display cancellation, recovery and results. To repeat,
open a mixed study, set the shared rate to 5 Hz at 60 Hz refresh and set
the ordinary row to 30 cycles. Apply, save and reopen. Detection must still
show 40 trials and 72 seconds. Use Test Mode ID 0 from Home and Run and
check that Diagnostics opens one image order workbook.

**Parity.** Five synthetic studies at 60, 100, 120 and 240 Hz matched the
experimental parent for 105 compiled outputs and three expected rejections
of a 16.67 ms masking target at 100 Hz. The 3.2.1 detection bundle retained
its 360 images, trial key and scores. Six simulated streams matched the
earlier baseline across 1,296,000 frames, 25,926 marker attempts and 18
deliberate timing faults.

Repeated compilation of 96 navigation and four mixed entries preserved
plan bytes and file-read counts. Both checkouts changed speed after about
a dozen calls. With two warm-ups per process, 96 calls per checkout gave
medians of 235 ms on experimental and 269 ms on integration. Repeating
after 20 warm-ups gave 312 and 281 ms respectively. The difference changed
direction. These source runs establish output parity only.

**Recovery.** For each of compact and full output, 22 intentional stops
preserved all 24 scheduled entries through completion. A separate eight
abrupt process exits per mode preserved the interrupted evidence. XInput and
Windows joystick simulations agreed. After two stops halfway through
condition 3, experimental Toolbox `2503d2fa` retained `58`, `59, 58` and
`59` on three successive visits after review, save and reopen. It rejected
a mislabeled or duplicated restart. The hardware routes used test doubles.

**Windowed Windows diagnostic.** The resolution guard rejected a 1920 × 1080
project in a 960 × 600 window. Matching the private copy to that window
allowed two Continue screens and four detection trials with simulated input.
Test Mode ID 0 recorded two hits and two correct rejections. All 360 intervals
were present, maximum 17.19 ms, none over 25 ms. Strict timing was off.
Null output logged 1 at frame 0 and 55 at frames 40 and 310. See the
[lab checks](../../agent/phase-6-lab-checks.md) for physical verification.

#### Researcher interface pass, December 17, 2026

- [x] The Windows gamepad dialogs now show one active request. The
  assignment and verification steps share the same progress display.
  The optional reconnect exercise stays in Settings. Detection response
  choices use the device names.
- [x] The tutorial shows the introduction length and the effective cross.
  Switching to experiment values preserves the draft until Apply. Recovery
  separates continuation, a standalone re-run and acknowledgement. Close
  is the keyboard default.
- [x] Help > About lists only 0, 55, 58 and 59 under Reserved codes.
  This project shows configured assignments. Optional codes such as 56 and
  57 stay local to the study. Setup skips the four numbers and explains
  typed conflicts. Saved projects remain readable. Compilation, new config
  exports and frozen launch checks reject conflicts without renumbering.
- [x] Use interruptible, paint-only feedback up to 150 ms for progress and
  the trigger tab underline. Selection, eligibility and prompt changes
  remain immediate. Participant playback, scoring, schedules and marker
  delivery are unchanged.

**Visual checks.** Visible Windows Qt with synthetic data, both themes,
minimum and default sizes at 100% and 125% process scale. Tutorial and
detection also fit at 150%. Placeholder contrast was 5.80:1 in Light
and 4.88:1 in Dark. Checks included long names, offline devices, custom
colors, history navigation, acknowledgement errors and keyboard reversal.

The motion review covered 75 paired normal and reduced-motion samples
across assignment, launch verification, optional reconnect and the About
tabs. Qt animation clocks were sampled at known points. A separate live
event-loop check in both modes kept Continue disabled until the final
release and preserved control positions. Controller input was simulated.
Installed, physical controller and recorder qualification remain separate.

**Source checks.** 140 visible Qt cases, 214 focused GUI checks and 13
documentation checks passed. Repository precommit passed with 7,382 tests,
24 subtests and 43 platform or privilege skips. The first run inherited
a GUI-only setting that disabled the mock reporting path. The reporting
tests and full tier passed in the normal isolated test environment.
See the [visible workflow](../../GUI_WORKFLOW.md#participant-navigation-and-practice)
for the checks to repeat with a physical controller.

**Trigger reference follow-up, December 17.** Both About tabs fit at
640 × 480 and 740 × 540 in light and dark themes at 100%, 125% and 150%.
All 43 visible Qt checks passed, including typing, stepping, correcting
a saved study and retaining optional markers across save and reopen.
An exhaustive synthetic study accepted 252 of 256 condition-start values.
Only 0, 55, 58 and 59 failed validation, compilation, new config export
and frozen launch checks. With seed 1107 and 60 Hz, all 252 valid run
specifications matched after removing the two condition-start code fields.
Each kept 730 stimuli, two fixation events and 147 trigger events.
A mock EGI run verified the custom oddball override and code 56 through
the multi-block session and whole-study handoff. No physical output was used.

Seven complete session plans matched integration commit 80f3621 byte for
byte across 109 runs and 2,713 markers. They covered randomized blocks,
an oddball override, a letter stream, masking with and without both catch
options, and a mixed study. The focused GUI and documentation checks passed
(214 and 13 respectively). The final repository precommit passed with
7,389 tests and 24 subtests. Platform and permission limits skipped 43 tests.

#### December 17 • Source checks before installer qualification

**December 17 follow-up.** On the 148acf2 integration base, duplicate
starts and custom oddballs that matched starts passed Studio and failed
Toolbox import. Opening Setup also cut the Navigation example from eight
fixation targets to four without a count edit. Regressions reproduced both
paths before the fixes. The second pass found the same marker problem
with automatic catches, an edited study map paired with an older plan,
and an appearance edit enabling a disabled fixation task.

- [x] Block ambiguous assignments before compilation, launch or new export.
  Allow explicit repairs one at a time. Compare plan-only historical exports
  with recorded starts and oddball events. Keep existing evidence intact.
- [x] Preserve authored settings through Setup and show the count or range
  in Review. The six light/dark Navigation saves at 1120 × 820 kept all
  eight original targets for view-only and restored-timing paths. Only
  accepting the suggestion reduced the count to four. Stimuli, markers and
  response keys matched. Space scored 8/8 and F scored 0/8 on both clocks.
- [x] Check all 256 default starts and 252 custom oddball collisions.
  Seven valid plans with 109 runs and 2,713 markers matched 148acf2 byte
  for byte. Ten compiler fixture digests were checked against that commit
  with distinct starts. Restoring the old marker fields recovered the
  previous hashes.
- [x] Repeat 5,120 storage actions. Compact and full recovery each retained
  88 evidence files unchanged, rejected 22 stale continuations and completed
  the same 24 entries in 23 visits as the uninterrupted control.
- [x] Verify serial and Unicorn simulations with Toolbox 2503d2f. Both
  reopened with 43 sender attempts including 42 oddballs. Five supported
  handoffs reopened with exact maps. Four archived ambiguous examples and
  both unsupported masking examples were rejected as expected.

Precommit passed 7,398 tests and 24 subtests with 43 platform or privilege
skips. GUI, core, runtime, project I/O and compiler focused routes passed.
All 799 visible tests passed across 20 files. Long Qt runs had stalled.
A nine-case probe found a closed main window still alive in a later test.
Draining deferred deletion between GUI tests left zero such windows.
The same 460-case and 339-case groups then reached interpreter exit.
A common cause for every stall remains unconfirmed. Toolbox passed 306
importer, evidence and cohort tests.

In ten fresh-process compact launch pairs each version finished first five
times. Median simulated launch time for 24 entries was 2.906 seconds before
and 2.923 after. The median for marker checks was 0.251 and 0.326 ms
respectively, including both checks before launch. Two matched full
recovery pairs differed by −0.75 and +2.08 seconds over 23 visits. The
samples do not establish a consistent end-to-end speed change. No frame
callback or compiled schedule changed.

The [Windows worksheet](../../agent/phase-6-lab-checks.md) covers physical
checks. Source results leave installer, real controller, fullscreen display,
EEG receipt and beta qualification open.

#### Test Mode demographics follow-up, December 17, 2026

[Setup > Demographics](../../GUI_WORKFLOW.md#demographics-setup) keeps the
draft preview and offers a default-off, per-user preference on this computer.
Home and Run share a confirmation step. The optional form validates the
answers in memory and only the test condition selection continues to launch.
Production and pilot collection remain separate.

Visible Windows checks at `1120x820` in both themes covered draft preview,
required answers, cancellation and startup in a second process. The preference
persisted across projects and restart while Test Mode started off. Alternating
Home and Run for 24 extra checks showed blank forms and released dialogs.

With the test presenter, six launches covered single-condition and full
runs, tutorials on and off, compact and full exports and the default bypass.
Test ID `0` retained its usual session records. Demographic fields were empty,
fixation colors matched the compiled settings and each set of 79 files and
24 archive entries contained no synthetic answer. This was a source check
without physical presentation or EEG equipment.

All 143 selected visible Qt tests and 214 GUI-focused checks passed. One
12-test Home batch stalled after an assertion had passed. All 12 passed
individually and then together in a fresh process.

#### Windows preview installer, December 17, 2026

- [x] Build Windows Preview 4.0.0 from clean integration commit
  `6f373f7aade51c5e526c77f8a3e0fac265a41161`.
  Follow [the preview instructions](../../PACKAGING.md#windows-preview-for-integration-testing).
  The unsigned setup SHA-256 is
  `aca740b20a6623ba01b8677b885db5be4f7db030c99baadd03e590e6c15ceda5`.
  Both native origin checks passed for Studio (696 files) and the separate
  updater diagnostic (69). This earlier Preview omitted the updater, patches
  and public update manifests. Production setup and pre-upload checks rejected it.
- [x] Inspect the wizard, cancel, reject an alternate destination, then
  install alongside 3.2.1. Verify all 6,364 owned files, launch the installed
  application and check first-run exit. Confirm Preview alone opens from
  its Start menu shortcut. Reinstall after removing one owned file, compare
  all files again, then uninstall. An unrelated file survived both operations.
  The production version, install path, executable and settings content
  matched the baseline after removal.
- [x] With Python absent from PATH, installed Preview loaded 14 runtime
  dependencies. Both at normal scale and at 125% it passed 36 Settings
  layouts, two scrolling checks and 59 simulated online workflow screens.
  Fullscreen synthetic playback completed 50 of 50 frames at 1920 × 1080
  with strict timing disabled and a null trigger backend. This checks
  rendering only.

The desktop test launcher initially opened 3.2.1.
It was closed at Welcome. Its settings timestamp changed with identical
content. A comparison after the first direct Preview run also flagged a
difference once. Follow-up comparisons in both profiles matched. Repeating
the direct and shortcut launches verified the Preview path, clean exits
and unchanged production file hashes and settings timestamp.

Precommit passed 7,439 tests and 24 subtests with 43 platform or privilege
skips. In an additional five-case native Qt group the process crashed while
waiting for a simulated macOS source update prompt on Windows. It occurred
on both b759ded and 6f373f7. All five cases passed individually. Physical
controller, display timing, recording, EEG markers, production upgrade and
rollback still need qualification.

#### Phase 7 Windows maintenance

- [x] Add **Repair**, **Uninstall** and **Uninstall and reset** in
  Settings > Advanced and the independent Windows Maintenance utility.
  Preserve the save and session checks, require explicit review, and
  give Cancel initial focus. See [maintenance scope](../../PACKAGING.md#windows-maintenance).
- [x] Keep Preview installation, registration, settings and caches separate.
  Use the original installer's fingerprint for offline Preview repair.
  Retain verified production repair. Limit reset to this installation's
  preferences for the current account.
- [x] Build the unsigned 4.0.0 Windows Preview from clean integration commit
  `e5f568459e40192f937ea35e54aaf122b5ab69a4`. Setup SHA-256 is
  `a71a91e6468dd1a98d4e6aebc54d32531898e8b8b0b3072efdcb04535e3c6cfe`.
  Studio (696 native files) and the included utility (69) passed origin
  checks. The independent production utility also passed its build check.
  The production release gate rejected the Preview artifact.
- [x] Verify 6,365 installed files after fresh setup, restoration of a missing
  metadata file and reinstallation after ordinary uninstall. Verify both Start
  menu targets and installer fingerprints. A simulated active Studio mutex
  blocked setup before file writes (exit 7). A wrong installer failed the
  maintenance check. Validate all three launch commands with process creation
  intercepted, then exercise native setup and both removal modes separately.
- [x] Inspect all installed utility reviews and cancel. A synthetic Qt Settings
  session handed off to the installed reset review and closed the test window.
  Ordinary uninstall retained the preferences and cleared the staged helper
  and test update cache. Reset removed the preferences. The synthetic project,
  run, template, log and unrelated files in both installation and settings
  folders survived. Studio 3.2.1 registration location, version, executable
  and preferences matched the baseline throughout. Remove the test installation.

Precommit passed 7,467 tests and 24 subtests with 43 platform or privilege
skips. Focused checks passed 259 packaging, 377 updates (four skips) and
214 GUI cases. Native Windows Qt passed 20 maintenance cases at each of 100%
and 125% scale plus 12 updater cases. Light and dark layouts fit at minimum
and default sizes. The 15-step synthetic Windows patch and repair sequence
also passed.

The installed Preview loaded 14 dependencies with no Python on PATH. Both
scales passed 36 Settings layouts, two scrolling checks and 59 simulated
online states. Synthetic fullscreen playback completed 50 of 50 frames at
1920 × 1080. Production upgrade, rollback, live release downloads, physical
controller, recording, display timing and EEG markers remain separate checks.

### 7B. Release decision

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
