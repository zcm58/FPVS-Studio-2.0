# Studio researcher requests and release roadmap

Status: Active

[Katie’s status at a glance](KATIE_STATUS.md) tracks the candidate and pending decisions.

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
[Setup contract](../../GUI_WORKFLOW.md#specialized-paradigms).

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

### Explicit Detection stimulus markers for 4.0

- [x] Add a marker editor to each Detection condition and preserve old recipes.
- [x] Mark every displayed image, including each trial start and the matched
  neutral image at the target position. Validate the shared target code and
  distinct condition assignments before a recording.
- [x] Preserve the planned trial and image meaning alongside the sender
  receipt in full and compact sessions, including interrupted runs.
- [x] Verify compiled and simulated flip timing, mixed studies, save and
  reopen, and both dialog sizes.
- [ ] Qualify the intended code map, EEG receipt and display onset on the
  installed lab build.

**December 21 source verification** · A 6 Hz synthetic 40-trial run with a
fake TriggerBox matched all 360 sender attempts to the marker plan. The
compact mixed visit with image 1 as the comparison position matched 361
attempts, including the separate condition start. A stopped compact visit
retained 32 attempts, three completed response rows and the full 360-row
plan. Eight ordinary and legacy Detection plan fingerprints matched the
baseline byte for byte at 60 and 120 Hz. Windows Qt passed 11 focused cases
at both normal and 125% scaling in light and dark themes.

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
  `setup_wizard_page.py`, `tutorial_editor.py`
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

## Follow-up · Condition image fidelity and preparation

December 18, 2026. Keep source bytes, compiled order and all authored fixation
and stimulus frame counts intact. Physical display and marker checks remain separate.

- [x] Apply versioned, single-pass sampling to all newly compiled image
  conditions, including existing projects. Preserve frozen visits and fix DPI previews.
- [x] Resolve crop and dimensions from calibration. Budget scratch and retained
  images, prepare before warmup, prime and synchronize before drawing timed frames.
- [x] Report preparation without transferring focus. A slow load can show one
  static message before warmup. Reduce technical blanks without shortening fixation.
- [x] Verify legacy round trips, rendering, progress and failure boundaries, frame
  timing and memory. Run visible Qt checks, focused checks and precommit.

The default is `lanczos_v1` on every new image compilation. Previously frozen
runs omit the tag and retain their original sampling, including on continuation.
Resolution follows the calibrated angle and the selected pixel-width policy.
The CPU reader joins each read before upload. No cross-condition cache or disk
derivative is needed. The native message appears only on slow preparation,
without an extra participant gesture. Windows Studio reuses the launch dialog
for per-condition variant counts. The technical minimum is 36 refreshes, with
the entire authored lead-in preserved. Native scenes keep their own timing.

December 18 source verification on Windows, with private synthetic stimuli
and null output, used the integration checkout and a 960 × 600 decorated
presentation window. Results do not qualify installed fullscreen acquisition,
a second physical monitor, photodiode timing or EEG hardware.

- The prior 257 and 259 pixel square charts lost a row. The new 256, 257,
  258, 259 and 516 square charts matched their original pixels exactly.
  Downsampling 1,024, 2,048 and 3,840 square charts to 258 produced zero
  channel error against the single-pass reference. The strongest spurious
  component on a 272-cycle strip fell from 69.4–86.6 pixel levels to 0.044.
  A 960-pixel dynamic width produced 129 instead of the calibrated 258 at
  1,920 pixels. No Windows scaling setting was changed.
- Six 60 Hz continuous and sinusoidal runs on a GTX 1660 Ti completed
  720 frames and 30 scheduled null markers. Median interval was 16.66 ms,
  p99 16.85 ms, maximum 17.79 ms, zero above 25 ms. Instrumentation found
  zero opens, resizes, image assignments or texture creation for stimuli
  after preparation. Fast preparation took 113–307 ms. Adding 150 ms to
  each of six first reads produced 1.02 and 1.22 s preparation intervals
  and one wait message each. A failed final read released partially created
  resources before any marker.
- 48 preview cases at 100%, 125%, 150% and 200% matched the native Qt
  reference at four measured frequencies. Visible Review checks at 1120 × 820
  and 1360 × 900 in light and dark fit the source, target and enlargement
  guidance. The 390 × 114 launch dialog stayed open at full progress and
  stopped showing its rail before presentation.
- Windows reproduction starts at Setup → Image Size and Review → Settings
  summary. Compare a large source and a small source with the same visual
  angle, then launch in Test Mode. Confirm the participant sees only the
  static preparation message on a deliberately slow batch, followed by the
  full configured fixation. Inspect the per-run preparation grids and duration.

Two additional real windowed PsychoPy probes delayed only the first read by
680 ms. Front-buffer captures on black and white showed only “Preparing the
next condition..” once per run. Both completed 120 frames with five scheduled
null markers each (maximum interval 18.46 ms). Across the eight successful
runs there were 960 measured intervals and 40 matched marker positions.
These diagnostics used the process-local event keyboard and disabled strict
aborts. They do not establish physical key or trigger latency.

Repository precommit passed 7,478 tests and 24 subtests with 43 platform
or permission skips. Keeping the previous seeded plan hashes and testing
only the new field separately proved the remainder of the serialized plans
unchanged. Combined GUI checks initially stalled during deferred window
deletion and exposed an idle worker crossing test lifecycle boundaries.
Launch tests now join their synthetic presentation thread before releasing
the window. The final combined selection passed 226 visible Qt tests
with two collection warnings for imported Test Mode UI classes. The final
focused GUI tier passed 214 tests. Ruff, Windows type checks, verification
configuration (15 scopes) and whitespace checks passed.

## Phase 7 follow-up · Display timing diagnostics

- [x] Measure a short neutral fullscreen sample on demand on the chosen Windows
  output. Compare driver swap evidence, variable refresh indicators and frame
  delivery. Keep launch, research exports and participant timing unchanged.
- [x] Extend the Diagnostics menu using Studio's existing desktop controls.
  Present actionable results with a voluntary local summary and interval CSV.
- [x] Check deterministic timing and failure cases, native worker cleanup, visible
  light and dark layouts, CSV round trips and the shared verification tier.
  Separate source observations from physical lab acceptance.

The [Windows dialog](../../GUI_WORKFLOW.md#display-timing-diagnostics) uses
the existing presentation thread. The [measurement rules](../../RUNTIME_EXECUTION.md#display-timing-diagnostics)
separate configured settings from observed flip timing. The selected monitor,
mode and framebuffer are checked on both sides of the sample. Cancel, failure
and selection changes invalidate pending results. The optional CSV contains
no study or participant fields.

### Source verification

- Focused verification passed 214 GUI, 730 engine and 1,332 runtime tests.
  Five runtime symlink cases were skipped. The targeted timing, display,
  driver and worker routing selection passed 167 tests.
- The visible Windows Qt selection passed 108 tests. Inspected light and dark
  dialogs at 620 × 460 and 680 × 500 with 100%, 125% and 150% process scaling.
  The longer warning initially grew by three logical pixels at higher scales.
  The final size checks held across all 48 state, size, scale and theme combinations.
- A real Qt worker exercise with synthetic flip data made 20 checks, canceled
  four, exported 16 and refreshed the display list three times. The first run
  retained 20 closed progress dialogs. Releasing them after worker completion
  reduced that to zero. One presentation thread was reused and drained.
- Fifteen synthetic modes from 24 to 600 Hz covered 300 samples with 210,240
  intervals. Independent reference calculations checked jitter, effective rate,
  signed drift, short and late counts and estimated misses. Thirty CSV round trips
  retained the expected interval counts, final indices and missed refreshes.
- A neutral 960 × 600 decorated PsychoPy window on the 1920 × 1080 Windows
  output measured 59.971 Hz over 240 intervals after 30 warm-up flips. Interval
  SD was 0.304 ms and final drift was +1.916 ms, with no short or late intervals.
  VSync was requested and the windowed WGL interval was zero. Windows reported
  DRR off. The NVIDIA driver permitted Adaptive Sync. These observations do not
  establish active VRR or fullscreen performance. AMD responses were simulated.
- The first shared suite overlapped the worker cleanup edit. Updating the
  simulated Qt dialog's deletion lifecycle fixed 15 routing failures. An updater
  packaging subprocess also timed out under concurrent load and passed alone
  in 0.53 seconds with the original 20-second watchdog. The final isolated
  repo precommit tier passed 7,539 tests and 24 subtests with 43 skips. Ruff,
  Windows type checks, the Darwin adapter type pass, documentation hygiene
  and the 15-scope verification configuration passed.

### 4.0 manual testing follow-up

- [x] Add short fixation practice with the starting FPVS condition’s base and
  oddball images. Preserve the recorded run, response rules and marker schedule.
- [x] Create a typed Image Resizer output folder when resizing starts. Verify
  the folder picker’s New Folder action, cancellation and selection.
- [x] Complete the Windows source regression and focused visible checks.
- [ ] Qualify the Windows Preview installer and recorder and display timing in
  the lab.

**December 21 source regression** · The pushed Explicit Detection marker commit
`24cda1b` passed 7,743 tests in a clean checkout. The local integration
worktree with the tutorial and resizer follow-ups passed 7,777 tests.
Both runs passed 24 subtests with 43 platform or permission skips.
Visible Windows verification passed 24 focused follow-up tests at native
scaling and 47 integration tests at 125%. The Windows packaging source suite
passed 259 checks. Thirty prior compiled fingerprints matched byte for byte
at 60 and 120 Hz with image practice off. The new 6 Hz practice cases drew a
full base-and-oddball cycle with the expected blank or contrast frames and
left the acquisition plan byte-identical.

### Lab acceptance

Run the actual Windows fullscreen check on each acquisition output. Repeat
with a known adaptive-sync setting and verify display selection after a reconnect.
Compare a loaded condition against photodiode and EEG evidence separately.
Installed fullscreen, active VRR, AMD hardware, multi-monitor switching and
physical onset remain open.

### Files in this change

- The engine uses `src/fpvs_studio/engines/display_probe.py`.
- Under `src/fpvs_studio/runtime/` the files are `display_diagnostics.py`,
  `windows_adaptive_sync.py` and `windows_display.py`.
- Under `src/fpvs_studio/gui/` the files are `display_timing_dialog.py`,
  `main_window.py` and `workers.py`.
- Under `tests/gui/` the files are `test_display_timing_dialog.py`,
  `test_update_dialog.py` and `test_workers.py`. The visible suite uses
  `tests/qt_test_files.txt`.
- Under `tests/unit/` the files are `test_display_diagnostics.py`,
  `test_windows_adaptive_sync.py`, `test_runtime_display_refresh.py` and
  `test_persistent_worker_routing.py`.
- Under `docs/` the files are `ENGINE_INTERFACE.md`, `GUI_WORKFLOW.md`,
  `RUNTIME_EXECUTION.md`, `agent/agent-index.md` and this roadmap.

### Experimental Studio 4 and Toolbox evidence review

- [x] Generate serial and Unicorn exports and two-stop continuation rosters
  with both result retention modes. Compare the real reader and reopened
  selection with the emitted schedule, then vary one receipt field at a time.
- [x] Check completed handoffs before publication against their own captured
  identities, frame limits and attempted markers. Preserve omitted historical
  fields, inspection of incomplete visits and valid pre-stream starts.
- [x] Exercise the recent image/display paths and rerun focused and repository
  verification. Record synthetic results separately from physical qualification.

Two revision imports on each recorder path preserved three matched visits
and one interrupted exception. Reapplying each export preserved the saved
Toolbox project. Both apps now check frame evidence against the captured
plan wherever they hold it. Raw sender evidence remains available for review.

Synthetic display checks covered 352 traces and 196,944 intervals, including
fractional rates and offsets up to seven days. The unsigned grayscale ramp
matched all 65,536 input levels and eight transparency keys after conversion.
The reference hash stayed identical for 56 ordinary image paths. Newly
generated variants matched their 8-bit references, and historical variants
were restored byte for byte. See [rendering](../../ENGINE_INTERFACE.md),
[handoff](../../PROJECT_CONFIG.md) and [diagnostics](../../RUNTIME_EXECUTION.md#display-timing-diagnostics).

An 80-run synthetic preload check used a 120-second plan at 60 Hz and
100 base plus 25 oddball images. All 125 file opens preceded the first
simulated draw on every pass. Equivalent 8-bit and mixed-depth images
produced the same pixels. No file readers remained active after preparation.

Local Windows source checks passed for engines (735), preprocessing (135),
project I/O (1,086), runtime (1,332) and the visible timing dialog (7).
Repository precommit passed 7,597 tests and 24 subtests with 43 skips.
The focused counts overlap precommit. A physical monitor, GPU presentation,
EEG loopback and the installed build still need separate qualification.

## 8. Follow-up requests after the integration review

December 19, 2026. Keep the release decision open. The latest visual
comparison led to **8A and the 8B revision** below. Marker authoring and
image-onset scheduling are tracked in **8D**.

### 8C. Lock a study after piloting

- [x] Protect the validated, saved setup with a project-specific six-digit
  passcode. Require two entries and an explicit final confirmation.
- [x] Protect setup writes and the exact accepted stimulus checkpoint.
  Keep launch, recovery, participant entry and result access independent.
- [x] Prepare locked, setup-only transfer for a second Studio 4.0 installation.
  Keep the short passcode verifier local and give the lead a recovery code
  for the receiving copy.
- [ ] Repeat locked transfer, display and recorder checks using the installed
  Preview on both lab PCs before the pilot.

**Future work** · [Experiment Runner](../planned/experiment-runner.md) covers
  app-wide run-only operation on shared acquisition workstations.

**December 23 source update** · Review owns Save and Lock Setup and Change
Setup Passcode. Locked studies open the keypad before entering Setup. Focused
Windows tests at 100% and 150% covered cancellation before locking, incorrect
passcodes, keyboard entry, passcode rotation and Save and Relock.

**December 21 source evidence** · Native Windows Qt covered setup, confirmation,
keyboard and keypad feedback, read-only Home review, author edits and relocking
in both themes. The Home workflow preserved the participant electrode prefill
without changing the approved protocol or seed. Protected bundle tests matched
the synthetic compiled plan and excluded source credentials and participant
records. An unchanged working revision keeps its original identity when locked,
including for interrupted visits. Verification passed 22 visible Qt cases,
214 focused GUI checks, and repository precommit with 7,726 tests, 43 skips
and 24 passing subtests. Repeat the transfer and recorder checks on the two
installed lab PCs.

### 8D. Event markers

Status: Active

- [x] Add **Conditions → All conditions → Event markers** with a shared oddball code, a condition map and a five-image preview.
- [x] Preserve condition starts and oddballs as the default. In **Every image**, use the condition-start code on the first image, the shared oddball code on oddballs and a dedicated code for subsequent base images.
- [x] Prevent a code from being assigned to distinct roles. Keep repeat and linked-restart codes stable, and preserve the accepted map through Setup locks and exports.
- [x] Exercise native layouts, the marker schedule, pulse-spacing validation, exact sender evidence and Toolbox import with synthetic data.
- [ ] Qualify physical marker receipt and trigger-to-light timing on the lab recorder and display. Confirm the study-specific emotion code map with Katie.

**Source verification** · In Windows Qt, inspected 750×530 light and 620×475
dark dialogs and the source-anchored entrance. Five visible GUI checks covered
the preview, editing, collision feedback, the reduced-motion path and read-only
access from a locked study. Two additional document tests covered save/reopen
and code allocation when conditions are added, duplicated or switched back to
images.

Nine successful standard-mode compiler fingerprints matched the pre-feature
branch byte for byte. Simulated actiCHamp USB and parallel preflight accepted
6 Hz with 10 ms pulses and rejected a 60 Hz one-frame schedule. A dense schedule
with an omitted planned marker also failed before output. Linked recovery uses
the saved run schedule and marker assignments.

Toolbox `experimental/main` at `13b1d0cd` read setup, completed and cohort
handoffs for synthetic BrainVision recordings with oddball codes 55 and 201.
Toolbox read 60 per-image events and selected 14 condition/oddball anchors.
Both runs produced sample-identical FFT crop inputs with the complete marker
stream and the anchor-only stream. The new Studio handoff retains the full
sender evidence. These checks used no physical recorder or display.

Repository precommit passed 7,745 tests and 24 subtests with 43 platform
or permission skips. The final Windows Qt selection passed 11 checks
across the marker dialog, locked Setup, document changes and Setup layout.

### 8G. Presentation and attempt review in Toolbox

Status: Active

- [x] Include the planned presentation number within each condition, the
  attempt number within that presentation and Studio's completion status in
  the whole-study roster when supported by retained evidence.
- [x] Keep linked attempts tied to the same planned occurrence, including
  interruptions during required tasks. Preserve the original recording and
  show unknown fields when evidence is missing.
- [x] Show the selected participant's presentations across visits in Toolbox
  cohort import review. Recording selection and EEG windows use their existing
  review workflows.
- [x] Verify a synthetic repeat and linked retry across the Studio and Toolbox
  checkouts, including an older handoff without these fields.
- [ ] Qualify the workflow with the rebuilt installed Studio and Toolbox pair.

**Source verification** · Both full and compact exports passed a paired test
with four conditions, three planned presentations each, and two linked retries
across three visits. Toolbox reviewed 31 occurrence rows per export and
reopened the same labels after confirmation. Two interrupted visits stayed in
review while the final visit admitted one synthetic recording. The unannotated
handoff produced the same review decisions. Reapplying the same roster left
the project manifest byte-identical. The Qt presentation table passed visible
Windows checks at minimum and default dialog sizes and at 125% scaling.

### 8H. Fixation lead-in marker

Status: Implemented in source. Lab qualification pending.

- [x] Add an opt-in code under **Conditions → All conditions → Event markers**.
- [x] Schedule one pulse on the first visible lead-in frame in an ordinary
  FPVS condition. Keep the first-stimulus and oddball events at their
  original frames. Skip a blank or zero-duration lead-in.
- [x] Retain the full Studio marker record and exercise the normal Toolbox
  condition and shared oddball path with synthetic BrainVision recordings.
- [x] Check the Event markers dialog in visible Windows Qt at 620×475 and
  750×530, including 125% scaling.
- [ ] Qualify physical TriggerBox and actiCHamp receipt and measure display
  onset on the installed lab setup.

**December 21 source verification** · At a simulated 6 Hz presentation rate,
Studio's actiCHamp TriggerBox route retained 88 full attempts in standard
mode (oddball 55) and 422 attempts in Every image mode (oddball 100). Each
Toolbox import reviewed two presentations with 86 analysis anchors. Using
paired BrainVision recordings with identical signal samples, Toolbox chose
the same crop windows and exported identical FFT tables with the supplemental
markers present or absent.

**December 21 post-push stress sweep** · Marker work was published at
Studio commit `64462f5`. The local 4.0 sweep covered 272 compiled
marker configurations and 544 TriggerBox and parallel preflight checks.
The 96 pulse-gap rejections matched the configured timing limits.
Four three-visit restart chains retained their schedules and earlier
recording evidence in both compact and full exports. Protected transfers
preserved the compiled schedules in both marker modes. Twenty-five bulk
batches and 24 stale-batch rejections left all 132 source visit records
byte-identical. The targeted suites passed 696 Studio and 152 Toolbox
tests, plus 27 visible Windows Qt cases. Two Studio symlink checks were
skipped because of Windows permissions. The paired BrainVision inputs
produced identical Toolbox crop windows and FFT tables for codes 55 and
100. Installed builds and lab hardware still need qualification.

### 8J. Setup workflow refinement

Status: Completed in source

Project identifies the study in one column. A blank name keeps the user on
Project and shows the correction beside the field. Fixation owns tutorial
authoring. Display & Session owns the repeat-visit policy. Review shows
condition, presentation and task counts and links back to the Fixation tutorial.
Section 8K supersedes these page placements.

The fixation preview reuses the Event Markers dialog entrance. Studio and
system reduced motion preferences open it immediately.

Windows source verification passed 60 focused Qt cases and 18 at 125% scaling.
The four changed steps fit in the native 1120 × 820 window and in the shorter
1120 × 644 window inspected at 150%. Preview checks covered normal motion,
reduced motion, closing during the entrance and reopening. Setup navigation
and Review preserved the compiled fixation schedule in the parity checks.

### 8K. Dedicated Display, Session and Tutorial steps

Status: Completed in source

Use the approved compact Display and Session forms and the compact Review
summary in Studio's native workspace. Place Display before Timing so durations
can use a configured refresh rate. Keep Session after Timing so saved-order
recovery can use the current presentation counts. Put tutorial authoring after
Fixation and retain its current practice configuration and playback rules.

- [x] Give Display, Session and Tutorial separate steps and update the
  contextual actions that point to them.
- [x] Keep counts above both Review views. Editing a completed step returns
  to the originating Review tab.
- [x] Verify first-time and returning workflows, saved-order recovery, and
  geometry in the normal and shorter native Windows windows.

The Windows walkthrough passed in a 1120 × 820 Light window at 100% and a
1120 × 644 Dark window at 150%. It saved and reopened a synthetic study,
exercised the Tutorial editor's Cancel and Apply, and checked the return from
Review edits. The focused Qt selections passed 62 cases at 100% and 11 at 150%.
Coverage included saved-order repair and compiled fixation schedule parity.
Repository precommit passed 7,778 tests and 24 subtests with 43 skips.

### 8L. Studio display defaults

- [x] Add a Settings display inventory and persist authoring and experiment
  screen choices in the local user profile.
- [x] Seed new projects with the saved pixel dimensions, target refresh rate and
  optional measured width. Restore those fields through the study's usual edit path.
- [x] Open Windows Display settings from the monitor list and preview the Studio
  display assignment with a small window that follows the current selection.
- [x] Keep the launch confirmation and fullscreen checks, including an explicit
  replacement when the saved display is missing.
- [ ] Qualify a physical multiple-monitor setup with mixed refresh rates in the
  built Windows installer.

Windows source checks detected the workstation's 1920 × 1080, 60 Hz mode.
Synthetic display profiles covered restart persistence, explicit selection after
disconnect, new-project seeding, and restoring resolution and refresh defaults
for profiles with no saved screen width. The original visible Settings and Setup checks passed 66 cases at
100% and 19 at 150%, including minimum and default sizes in light and dark.
Focused GUI contract verification passed 215 tests. Repository precommit
passed 7,778 tests and 24 subtests with 43 environment skips.

The follow-up verified equal action sizes and consistent field sizing at 100%
and 150% Windows scaling. Tests covered saved width inheritance, preserving
the project's width when the preference is blank, and preview placement and
disconnect with synthetic monitor geometry. Native detection and the preview
were checked on the workstation's single connected monitor.

[Settings and Setup workflow](../../GUI_WORKFLOW.md#studio-display-defaults)

### 8M. Dedicated Event Markers setup step

Use the existing native Setup layout. Place Event Markers after Conditions,
with the project modes and shared codes above a condition table and an onset
preview below. The preview shows the first oddball even when intervening base
stimuli are omitted. The existing per-trial Explicit Detection editor is
available from the relevant condition row. Timing owns the collapsed stimulus
planning controls.

- [x] Move marker editing and validation to the dedicated step. Apply the
  complete draft through normal Setup navigation and review.
- [x] Move target repeats and the repeat calculator to Timing.
- [x] Check legacy projects, locked review and existing compiled marker output.
  Native Windows checks covered Setup navigation and marker edits, long condition
  names, the late oddball preview and Timing at 100% and 150% scaling. Synthetic
  compiler, Detection playback and handoff regression tests passed.
- The guided order is Display → Image Size → Timing. The refresh-rate shortcut
  returns directly from Display to Timing with the draft intact.

### 8B. Gaussian backgrounds (superseded preview)

Historical checks follow. New studies use the image apertures described
below. The earlier controls have been removed.

- [x] Offer a stationary Gaussian noise field, a smooth central Gaussian
  gradient and a uniform gray that changes between image presentations.
  Keep solid colors as the default and preserve existing projects.
- [x] Connect Setup, Review, saved projects, compiled plans and playback.
  Define the sampling unit and seed independently of image order and fixation.
- [x] Prepare resources before the stream. Check both image display modes,
  exact event timing and repeatability. Leave other screens unchanged.
- [x] Verify visible layouts, old plan parity, performance and the precommit
  suite. Separate simulated checks from physical lab qualification.

**December 19 source verification** · Studio 4.0 integration, Python 3.11,
Windows. [How to configure it](../../GUI_WORKFLOW.md) and
[sampling rules](../../RUNSPEC.md#optional-image-backgrounds).

- The earlier preview offered **Image background** with three experimental
  fields. They also worked with Continuous Display. Varying gray used the
  image index, holding through the blank half or fade. Static noise reproduced
  at the same drawable size. New conditions kept the solid default.
- Seven before/after fingerprints matched for a solid-color session and six
  individual compilations. Image order, fixation events and trigger frames
  remained identical. The default explicit detection design produced 360
  gray levels for 40 trials of nine images in both requested modes.
- A synthetic 120 s stream at 60 Hz with 100 base and 25 oddball files
  retained 7,200 frames and 145 scheduled markers. One additional primed
  texture covers each condition, independent of image count. At 1920×1080
  the readiness model adds 10.55 MiB of texture storage for either static
  field. Varying gray uses one 2×2 white texture and frozen levels. These
  values are estimates. Median CPU generation times over seven 3840×2160
  samples were 27 ms for default grain, 161 ms for 1 px grain and 40 ms
  for the gradient. These preparation timings exclude GPU upload and flips.
- Windowed PsychoPy back-buffer reads checked six combinations at 384×240
  and 385×241, 50 frames each (600 total). Exposed backgrounds matched
  expected RGB exactly, including blank frames and zero contrast. The odd
  grid check also verified center blending and the black and white limits.
  These checks measured pixels, without presenting a flickering stream.
- With disposable projects and the Windows Qt platform at 100% scaling,
  checked light and dark themes, 1120×820 Setup, the 900×600 appearance
  preview and the three background dialogs (420×392 to 420×524). Compared
  three conditions across Display & Session, Review flow and summary.
  Corrected truncated flow details and verified the full labels. Cancel,
  switching to words and save/reopen passed. Focused visible checks
  covered 12 existing layout cases and nine dialog, flow and setup cases.
- Toolbox experimental/main imported a synthetic setup and two completed
  exports (memory-only serial and Unicorn UDP simulations). Each completed
  export represented all six combinations with 258 scheduled marker attempts,
  six distinct condition codes and oddball 55. No Toolbox changes required.
- Focused passes · compiler 857, preprocessing 135, engine 745, GUI 214,
  project I/O 1,086 with four Windows link skips. Repository
  precommit passed 7,635 tests and 24 subtests with 43 skips.
  Counts overlap. The final Review-only change passed the GUI tier, visible
  flow checks, Ruff and Windows mypy.

**Lab checks** · Rebuild the preview before testing installed fullscreen timing.
Check fixation visibility, background luminance on the intended display and
whether changing the whole screen once per image contributes to the signal.
Use the recorder and photodiode for physical marker and onset measurements.

### 8A and 8B revision · Contrast preview and image apertures

The researcher chose the two image masks from the visual comparison. This
supersedes the three experimental background choices above for new setups.
Keep saved studies reproducible, including those with a previous field.

- [x] Freeze Gaussian width or a full-contrast radius and soft-edge width
  per condition. Keep the original image, timing, triggers and fixation intact.
- [x] Apply a circular alpha mask once during image preparation. Share the
  math with a static Setup preview and expose settings in Review.
- [x] Compare default fingerprints, exercise saved studies, rendering, visible
  Qt layouts and downstream import, then record verification and lab limits.

**December 19 source verification** · Studio 4.0 integration on Windows,
Python 3.11. See [the workflow](../../GUI_WORKFLOW.md) and
[the frozen mask definition](../../RUNSPEC.md#image-apertures).

- In Setup → Conditions → Image aperture, Gaussian starts at σ 17%.
  Soft edge starts at full contrast through radius 22%, then σ 9%. Values
  are percentages of the shorter rendered image side. None is the default.
  Static comparisons use the study color, black, dark gray or neutral gray.
  Display & Session still owns playback color. Masking Apply checks for an
  active effect before changing the document or importing assets.
- The seven compiler fingerprints from the unchanged study matched. Two
  pre-aperture synthetic projects retained identical JSON data and all 12
  conditions recompiled. Their completed configs retained all three retired
  field types. Per-condition settings survive project import, frozen run
  and session serialization. Two stops and two restarts preserved the
  remaining randomized entries, aperture values, tasks and 58/59 sequence
  with both full and compact logs.
- The 120 s, 60 Hz fixture with 100 base and 25 oddball images kept 125
  prepared textures, 7,200 frames and 145 markers. Median CPU preparation
  with simulated upload was 116 ms without an aperture, 127 ms for Gaussian
  and 128 ms for Soft edge across five measured runs. Mask generation and
  alpha multiplication occur during preload. These times exclude GPU upload.
- Compared every pixel of 2,200 PsychoPy back-buffer frames against the
  analytic blend. The 385×241 and 640×360 windows covered square, landscape
  and portrait images in grayscale, RGB and RGBA, both apertures, all three
  timing modes and three gray levels. A 640×480 check used a synthetic
  1,254 px face at 342 px with four background colors, including a custom
  color. Maximum absolute channel error was under 1.3 on the 0–255 scale.
  Blank frames and the full-contrast center at peak for Soft edge matched
  exactly. The checks used a neutral window without timed onscreen playback.
- Visible Qt passed 129 tests across Conditions, presentation, Display and
  Review. Inspected the 1120×820 minimum/default setup, base and oddball
  samples, settings summary and flow in light and dark themes. At process
  scale 125%, checked reduced-height 1120×782 and 1120×801 layouts, custom
  color, slider limits and no clipping. Six open/close cycles retained zero
  dialogs after correcting preview disposal. The masking conflict, visible
  instruction and successful retry passed in both themes.
- Completed exports with serial and Unicorn UDP recording simulations had
  258 planned events each. Experimental Toolbox read all six condition codes
  and oddball 55 from both. No Toolbox changes were needed.
- Focused passes included compiler 857, preprocessing 135, engine 751,
  project I/O 1,086 with four Windows link skips, and GUI 214. A final
  682-test selection covered image preparation, graphics readiness, modifier
  conflicts, explanations and engine behavior. The final repository precommit
  passed 7,677 tests and 24 subtests with 43 skips. Counts overlap.

**Lab checks** · Rebuild the preview before installed tests. Pick the
aperture using the study images and lab display. Check visibility of the
eyes, mouth and fixation cue. Measure luminance, fullscreen onsets and EEG
markers with the lab equipment before collection.

### 8B stress tests · December 19

Start from Studio integration `4abcabd`. Use disposable projects, fixed seeds
and simulated recording hardware. Keep acquisition and release checks separate.

- [x] Exercise ordinary and extreme output grids, transparency, missing and
  replaced sources. Compare the computed alpha and visible preview to the
  actual prepared stimulus and verify recovery after a failed preparation.
- [x] Repeat authoring, duplication, cancellation, saving and reopening across
  roles and timing modes. Check that display-only choices never alter the plan.
- [x] Add regression cases for verified defects. Check timing and marker
  parity, visible Qt, focused suites and repository precommit after fixes.

**Confirmed on 4abcabd** · A 1% Gaussian at 16 × 16, 20 × 20, 140 × 14
and 98 × 12 produced zero opacity while scheduling 50 frames and two
markers per example. A 15 × 15 control retained its central pixel. A
narrow mask could also erase all content on a transparent PNG with an
off-center object. Fixed-grid validation now checks both roles. Preload
checks the actual mask and combined alpha. A failed second image released
the first upload with no stimulus draws or markers. A wider aperture retried
successfully. No timing or trigger code changed.

In both themes a corrupt named sample silently showed the checkerboard.
The editor now shows a file warning, discards the stale image and recovers
when the file is restored. Confirmed at 100% and at 125% process scaling.
The original push is the baseline for this sweep. No earlier onset was
established.

**Stress evidence** · 23,390 dimension and parameter combinations, up to
4K, matched independent samples and visibility expectations. Of these
20,833 retained visible alpha and 2,557 were rejected. Two visible Qt
runs exercised 36 editor openings, 576 selection changes, 12 saves and
reopens, duplication, modality switches and cancellation. No retained
editors or unintended changes to a duplicate or the display color.
Recorded exact agreement on all seven unchanged-study fingerprints.
Neutral windowed PsychoPy checks compared 2,200 back-buffer frames with
the expected blend. Maximum channel error was under 1.3 of 255.

**Comparison with 4abcabd** · 144 valid runs covered two seeds, three
timing modes, four image geometries, ordinary and explicit detection
conditions, and both apertures plus an unmasked control. Compiled runs,
17,280 prepared images and frame decisions matched exactly over 345,600
simulated frames and 3,312 scheduled markers. No work was added to timed
frames. These checks establish software parity only.

Two consecutive interruptions and restarts preserved the frozen settings
with both compact and full logs. Simulated serial and Unicorn UDP exports
each contained 258 planned events. Toolbox `experimental/main` imported
all six condition codes and oddball 55 from each export.

Visible Qt passed 131 tests across Conditions, presentation, Display and
Review. Focused checks passed for compiler (857), preprocessing (135),
engine (751) and GUI (214). The additional engine regression exercised
failure while preparing the second image, cleanup and a successful retry.
Repository precommit passed 7,683 tests and 24 subtests with 43 skips.
Counts overlap. Installed fullscreen playback, photodiode timing and
physical marker delivery still require the lab checks above.

### Specialized Paradigms · Attentional Blink and Masking

- [x] Trace the existing native letter-stream experiment, detached Masking editor
  and immutable experiment categories. Capture synthetic Masking plans before
  changing the navigation, including randomized groups and catches.
- [x] Expose native Attentional Blink creation and editing. Reuse Masking's
  setup route alongside the current Participant screens workflow. Keep saved
  categories, compilation, recording, playback and export contracts unchanged.
- [x] Check cancel, handoff, editing and reopening in visible Windows Qt. Compare
  complete seeded Masking plans and run focused and shared verification.

**December 20, 2026** · Specialized Paradigms groups setup actions only. From
an FPVS-Oddball study, Attentional Blink uses the ordinary guarded new-project
handoff. In native studies it opens stream editing and recall questions. The
Masking shortcut enters the existing detached Participant screens draft for
the selected condition. No saved category, run path or marker policy changed.

- The original and updated compilers produced byte-identical synthetic plans
  at 60 Hz across six seeds and five configurations. The first 12 comparisons
  covered 288 runs. The other 18 compared marker-enabled ordinary, automatic
  catch and explicit catch schedules against `f22ba59` and passed simulated
  preflight. Across all 810 runs the plans included 54 catches, 301,320 frames
  and 1,854 scheduled triggers. Physical display and recorder timing remain
  separate lab checks.
- Windows Qt passed 334 selected tests in groups. Long combined pytest runs
  intermittently stalled while releasing closed windows during fixture cleanup.
  Fourteen repeated window checks passed on both the original and updated
  source. Visible light and dark menu walks preserved the original Masking
  study, cancelled drafts and previews, opened recall, saved 20 bursts per SOA
  and recompiled 60 five-second bursts. Setup and editor checks include the
  shorter work area at 150% Qt scaling. See [GUI workflow](../../GUI_WORKFLOW.md#specialized-paradigms).
- GUI focused passed 214 checks and docs focused passed 13. Repository precommit
  passed 7,683 tests and 24 subtests with 43 environment skips. Counts overlap.

### Review visits with no recorded version

Studio adds **Review visits** to Experiment version history. Researchers can
choose a saved version with a reason or clear an existing manual assignment
with a reason. The project database retains the decisions, and the whole-study
handoff carries the current assignment separately from the captured protocol.
Toolbox **Cohort Review** shows the saved version, **Manually assigned** and the
reason. Missing acquisition evidence still requires review.

On December 21, a synthetic two-visit handoff verified the recorded and manual
paths in the integration checkouts, including reopening the Toolbox project
and importing a cleared assignment. The Studio dialog was checked at minimum
and default sizes in both Windows themes. See the [execution plan](manual-visit-versions.md)
for the remaining desktop and installer checks.

### Archive saved versions and assign visits in bulk

In Experiment version history, **Archive** hides an older version from the
default list and new assignments. **Show archived** reveals it for inspection
and **Unarchive**. The newest saved version and the setup lock's pinned version
stay available. Archiving retains snapshots, version numbers, and visit evidence.

**Review visits** supports **Select unassigned**, Shift ranges, and individual
selection. The count identifies existing assignments in the selection. Studio
records the batch with one reason and one transaction. The feedback follows
Studio's Reduce motion preference.

December 21 source checks covered atomic rollback, reopening and clearing two
manual annotations in the actual Toolbox importer, and both Studio dialogs at
default and minimum sizes in Windows light and dark mode.

### Inspect manual assignments by version

Version details displays recorded and manually assigned visits separately.
The manual count opens a read-only participant and visit roster within history.
Back or Escape returns to the selected version. The roster includes assignments
to archived versions and distinguishes repeat visits from the same participant.

Windows source verification covered the saved counts after assignment and
clearing and the roster at minimum and default dialog sizes.

### TriggerBox timing and whole-study export integrity

- [x] Use a high-resolution clock for the TriggerBox pulse and low interval.
  Keep reset timing on the worker and verify windowed 6 Hz playback.
- [x] Confirm pulse-start markers at BrainVision launch on both transports.
  Retain Cancel and the no-output Test and Pilot paths.
- [x] Reserve a durable roster sequence before replacing the export. Serialize
  evidence capture and publication, including exports to the same filename.
- [ ] On the pilot rig, measure the electrical pulse and compare BrainVision
  markers with photodiode onsets at 6 Hz. Qualify the installed 4.0 build.

December 23, 2026. In a native Windows window at 60 Hz, the before and after
paths each produced 1,200 measured frame intervals across four synthetic 6 Hz
conditions. The median was 16.664 ms in both paths, with zero intervals over
25 ms. Corrected 10 ms software pulses measured 10.029–10.834 ms during
playback. The separate clock-phase control reproduced a 0.034 ms pulse on
the original clock and zero short pulses across 192 corrected simulated
events. The timing files are retained under
`%LOCALAPPDATA%/FPVS-QA/studio-4-pulse-export-20261223`.

Six subprocess-exit cases around publication preserved the first handoff
exactly. Changed evidence after an interruption used a higher sequence.
Overlapping export tests protected both shared and separate destinations.
A Windows file-sharing conflict preserved the existing export and reused
the reserved sequence on retry. The existing Toolbox handoff format and
marker codes are used.

Repository precommit passed 7,788 tests and 24 subtests, with 43 platform
or permission skips. The targeted Windows launch and recovery selection
passed 30 cases at each of 100% and 150% scaling in Light and Dark.

### BrainVision actiCHamp workflow bug hunt

- [x] Preserve pulse and idle timing on the parallel port. Keep USB reset and
  native completion waits on the worker with the flip callback free to submit
  or refuse immediately.
- [x] Retain the failed event in Studio’s acquisition evidence even when another
  marker was refused, an early stop was requested, or cleanup also reported it.
- [x] Guard Trigger Tester against a known short actiCHamp pulse and make
  Recording Setup safe when Qt hides an editor during teardown.
- [ ] Verify the actual TriggerBox or LPT route with the lab’s actiCHamp and
  Recorder 2. Record the delivered code sequence and compare electrical pulse
  width and marker onset with a photodiode at 6 Hz.

December 23, 2026. The paced Windows simulations accepted all 801 planned
events at 6 Hz using 10 ms and 20 ms settings across synchronous TriggerBox,
pending USB and parallel paths. At 20 Hz with a 10 ms setting, the 0.8 ms
simulated USB path improved from 94 of 126 accepted events to 126 of 126.
All 1,179 repaired software events preserved pulse and low intervals to the
measurement threshold. With a 20 ms pulse at 20 Hz, parallel delivery rose
from 160 of 201 scheduled events to 201 of 201 after the worker stopped using
a timed condition wait. Both USB controls accepted 201 of 201. A deliberately
slow 24 ms simulated write still refused the overlapping marker.

Native Windows diagnostic playback at 6 Hz and 60 Hz refresh used synthetic
output on both routes. Each route measured 1,200 frame intervals per revision
and had zero intervals over 25 ms. Median frame intervals were within 0.01 ms
of the committed baseline. Full and Compact saved the failed oddball against
its original frame and preserved the earlier completed condition. Both routes
retained identical analysis anchors in the Studio handoff. Evidence is retained
under `%LOCALAPPDATA%/FPVS-QA/studio-actichamp-bug-hunt-20261223`.

### Setup workspace and persistent calibration

- [x] Put viewing distance, physical screen width and resolution directly on Display.
- [x] Align the heading, page content and navigation to shared side margins.
  Keep the same widths for related buttons and controls within each step.
- [x] Complete visible checks at regular and short heights in Light and Dark,
  including keyboard order, desktop scaling and refresh-rate recovery.

Windows checks covered all eleven steps at 100% and 150% scaling, the native
Character Size and Masking workflows, manual and automatic calibration, saved
Studio defaults and scrolling with a long Display notice. Screenshots and
test logs are retained under `%LOCALAPPDATA%/FPVS-QA/studio-setup-layout-20261223`.

### Inline Tutorial and condition frequency controls

- [x] Embed the existing tutorial fields and preview in Setup. Preserve draft
  validation, discard, project save and fixation inheritance.
- [x] Show a single default frequency and a Custom toggle in each Timing row.
  Check persisted overrides, inheritance, keyboard access and short windows.
- [x] Keep the saved oddball interval and clarify its label. Discuss the
  proposed cadence controls before changing the workflow.

Visible Windows checks covered Tutorial drafts, fixation preview inheritance,
Timing switches and compact layouts in both themes at 100% and 150% scaling.
The proposed cadence UI would show the number of base stimuli before an
oddball and a one-cycle preview. With four base stimuli and a 6 Hz presentation
rate the preview would show one oddball at 1.2 Hz.

### Live Timing preview

- [x] Keep the preview beside its controls in Timing. Show the selected FPVS
  condition's opening cycles, time axis, and onset totals for one or all presentations.
- [x] Display base presentations before each oddball while preserving the saved
  interval, including existing edge values. Use the compiler's stream timing
  resolver for draft rates and cycles. Keep Explicit Detection, Masking, and native
  Attentional Blink on their respective timing paths.
- [x] Check compiled onset and duration parity, draft navigation and recovery,
  and visible Timing layouts at default and constrained sizes.

The preview matched compiled onset frames, counts and durations at 59.94 Hz.
Sixteen focused Timing cases passed at 100% and again at 150% Windows scaling.
Visible inspection covered the 1180×860 Light and 1120×640 Dark layouts,
including condition switching and the existing Stimulus planning disclosure.
With twelve conditions and a 1,000-slot cycle, 30 visible cycle edits took a
median 2.44 ms and a maximum 7.48 ms on the verification workstation. The
separate Display scrollbar assertion at 150% reproduced on the prior commit
(`9a88de0`) with the same 68-pixel scroll range. Repository precommit passed
7,802 tests and 24 subtests, with 43 platform or permission skips.

The tighter field layout passed twelve focused Timing checks at each Windows
scale. The frequency and count fields fit their longest values at default and
short window heights, and long condition names retain their hover text.

### Timing cleanup and Stimulus Planning

- [x] Keep the opening base and oddball cycles, rates, counts and stimulus time
  in Timing. Remove the full-presentation strip and onset labels.
- [x] Open condition source estimates and the existing repeat target in a modal
  under Tools. Check the saved design from Home and the current draft when
  opened from Setup.

Windows checks covered the revised Timing and Tools surfaces in Light and Dark
at 100% and 150% scaling. Three broader checks that requested a 720-pixel
window height at 150% hit the workstation's native 667-pixel height limit.
