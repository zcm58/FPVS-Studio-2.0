# Participant Screen Designer

Status: Active

## Decision and scope

Researchers will be able to design participant screens visually, save reusable
layouts and override individual elements. Participants will see the same Qt Quick
components that researchers preview. PsychoPy will continue to present timed
stimulus streams, including image, word, Masking and attentional-blink sequences,
their fixation events and flip-locked markers.

**Only Phase 1 is authorized** on `experimental/python-3.11`. It compares two
presentation approaches in an isolated Windows source prototype. No existing study,
acquisition path, installer or release changes in this phase. The
[question styling proposal](../planned/participant-results-and-question-presentation.md)
informs this work. Its results viewer and exports remain separate.

## How to advance

Start each phase with the previous decision recorded and explicit approval for
the next phase. At each checkpoint, record the revision, environment, test inputs,
expected and observed results, skips and remaining risks. Tick only verified items.
For a defect, record how to reproduce it, fix it in the current phase, add regression
coverage and repeat the affected comparison. Keep unresolved failures visible.
Stop at each definition of done for review, even when all checks pass.

Use the [verification routes](../../agent/agent-index.md#verification-tiers) for
affected owners. Run repo precommit for shared changes and check the configuration
after harness changes. Keep native visible checks separate from non-Qt tests.
If the new path fails, stop with an actionable error. Preserve existing artifacts
and resume development from the last accepted checkpoint. Never switch renderer
silently during a visit.

## Phase 1 — Compare transitions

Entry requires a working Python 3.11 source checkout and native PsychoPy smoke
test. Use isolated synthetic inputs, Test Mode and null triggers.

- [x] **1.1 Baseline.** Fix the display, viewport, refresh target, seed, assets
  and compiled run. Define the same instruction, memory study, stimulus stream,
  recognition and questionnaire sequence for both prototypes.
- [x] **1.2 Separate windows.** Transfer control between a Qt Quick participant
  window and a PsychoPy presentation window on the selected display.
- [x] **1.3 Single presentation window.** Present Qt Quick content through
  PsychoPy's window. Check input mapping, content updates and cleanup.
- [x] **1.4 Compare.** Repeat both directions under matched conditions. Measure
  software handoff times separately from participant waits and stream intervals.
  Report sample counts, first and repeated results, extremes, planned and
  completed frames, aborts and any stale input, lost focus, visible flashes,
  pointer misalignment or cleanup failures. Inspect keyboard and mouse behavior
  visibly. Separate observations from unmeasured risks.
- [x] **1.5 Decide.** Reject approaches with reproducible input loss, wrong
  answers, altered schedules or unreliable recovery. Compare remaining choices
  by handoff consistency, interaction fidelity, implementation cost and platform
  risk. If neither passes, identify the next experiment and remain in Phase 1.

**Definition of done.** Both routes have reproducible launch instructions and
recorded results. The decision cites evidence, limitations and any fixes retested.
Normal Studio operation is unchanged. Windowed observations cannot qualify
fullscreen display timing or EEG delivery.

### Phase 1 decision record — December 14, 2026

**Recommend live Qt Quick in a separate window for the next prototype.**
Both routes completed every planned frame. The single window transferred control
to the engine more consistently. Returning to the question was slightly quicker
at the median with live Qt. Since the stream alone needs frame precision,
the stronger reason to choose live Qt is that it preserves actual controls for
text entry, flexible layout and the eventual interactive designer. Keep the
single-window probe as a comparison if fullscreen focus, pointer or blank-frame
tests expose a problem. Do not select a second renderer automatically.

**Gate.** Phase 1 is complete for windowed feasibility. Phase 2 awaits review.
Before integrating live Qt into participant launches, test foreground recovery,
an interrupted handoff, multi-monitor placement, DPI and fullscreen transitions.
Do not rely on the current diagnostic's single-thread event processing model
to integrate with Studio's worker and main-thread lifecycle.

#### Evidence

[Run both prototypes and interpret the log](../../../scripts/participant_probe/README.md).
Source baseline `3c6a856`, Python 3.11.18, PySide6 6.12.0, PsychoPy 2026.2.5,
Windows, DELL P2422H, 100% scaling. Both native engine smoke tests passed on
this source before development. The same seed (311), synthetic assets, task
order and 60 Hz run were used throughout. The serialized run SHA-256 was
`e10dd043060f00d410090089f3a543af240f90dec95374b350e24448b9febf6a`.

Four fresh launches ran five scripted trials each at 960 × 600, in dual,
single, single, dual order. Each route has two first trials and eight repeats.
Each row below gives milliseconds. The range covers all ten trials per route.

| Measure | Route | First trial per launch | Repeat median | Overall median | Range |
| --- | --- | --- | ---: | ---: | ---: |
| Release study page and check focus | Dual | 3.95, 4.37 | 3.88 | 3.94 | 3.05–6.20 |
| Release study page and check focus | Single | 0.26, 0.32 | 0.41 | 0.37 | 0.26–0.51 |
| Start to frame-zero callback | Dual | 250.32, 317.85 | 241.86 | 241.93 | 236.25–317.85 |
| Start to frame-zero callback | Single | 235.71, 240.04 | 235.92 | 235.92 | 231.78–240.04 |
| Terminal flip to recognition | Dual | 14.63, 16.08 | 13.92 | 14.51 | 9.78–56.75 |
| Terminal flip to recognition | Single | 67.98, 17.46 | 17.09 | 17.10 | 16.72–67.98 |
| Engine return to recognition | Dual | 13.90, 15.32 | 11.26 | 12.10 | 9.29–15.32 |
| Engine return to recognition | Single | 21.65, 16.59 | 16.48 | 16.53 | 16.13–21.65 |

The start interval includes engine preparation and 12 warmup frames. Both routes
had isolated longer delays after the terminal flip, before the engine returned.
The two renderers report different software completion events. These small
samples do not establish a perceptible or statistically reliable difference.
Qt preparation plus surface setup took 234–243 ms for dual and 475–550 ms for
single, excluding engine opening. The single approach captures each page and
selected tile in advance, then maps key and pointer input itself. It does not
demonstrate live text editing inside a texture.

- Both routes completed 1,000 of 1,000 frames and all 30 expected null markers
  each. Frame/code pairs were 0/1, 40/55 and 90/55. No stream interval exceeded
  25 ms. Worst intervals were 21.13 ms for dual and 20.73 ms for single.
  Measured cadence ranged from 59.84 to 60.16 Hz and 59.87 to 60.18 Hz,
  respectively. No scripted trial aborted, recorded stray stream keys, missed
  a sampled foreground check, or failed to close. Every synthetic answer matched
  IDs 1, 3, 6, 8 and confidence 4.
- Computer Use separately exercised mouse and keyboard through both workflows,
  including Submit, rating and Finish. Retests after the input changes verified
  a first click, deselection and Escape on return to live Qt and a lower-right
  hit and Escape on the single surface. Both exited as aborted. No clipping,
  incorrect selection or stale click was observed at 800 × 500 or 960 × 600.
  No desktop flash was captured. Discrete captures cannot exclude brief flashes
  or prove cursor invisibility during the stream.
- Fixed lookup of repeated QML tiles using the visual tree, recorded null
  callbacks directly because the engine leaves the runtime trigger log empty,
  aligned selection to mouse press and preserved rapid edits and cancellation
  across redraws. Six visible Qt tests passed at the two sizes. Windows emitted
  the known [recoverable COM diagnostic](../../BUG_REPORTING.md) with a clean
  test exit. Focused GUI, engine and repository checks passed (214, 657 and 90
  tests with two repository skips). The configuration check passed. After
  switching diagnostic output to structured logging, a fresh trial per route
  repeated the expected frames, markers and answers.

No real participant data, installed application, strict timing enforcement,
physical display onset, EEG output or macOS presentation were tested. This
decision covers the isolated Windows probe only.

## Phase 2 — Build the presentation components

Entry requires agreement on the Phase 1 approach and its remaining risks.

- [ ] **2.1 Contract.** Define a versioned, data-only appearance and layout
  model. Keep Qt types out of core and machine settings out of compiled plans.
  Existing projects retain their renderer and serialized defaults until opt-in.
- [ ] **2.2 Components.** Share headings, instructions, images, choices, ratings,
  editable text and submission controls between preview and playback. Support
  fonts, color, spacing, alignment, focus, selection, disabled and error states.
- [ ] **2.3 Fit and input.** Verify long and multilingual text, multiline editing,
  pointer coordinates, keyboard navigation, Escape and scaling in visible tests.
  Reject unusable layouts before collection.

**Definition of done.** Representative previews and playback agree on content,
geometry and interaction. The [engine boundary](../../ENGINE_INTERFACE.md#modular-task-rendering)
remains intact and legacy fixtures round-trip without changes.

## Phase 3 — Build the visual designer

Entry requires accepted components and a stable presentation model.

- [ ] **3.1 Author.** Add a canvas with drag, resize, snapping, alignment,
  layering and keyboard adjustments. Offer responsive grids and precise values
  with clearly identified units. Keep existing calibrated placement available.
- [ ] **3.2 Customize.** Show inherited styles and per-screen or element
  overrides. Support reset, undo, redo, Apply and Cancel with staged assets.
- [ ] **3.3 Preview.** Exercise each interaction at the selected display size
  without creating research records. Check minimum and default editor sizes,
  realistic content, both Studio themes and multiple display scales.

**Definition of done.** A researcher can create, preview, revise, save and reopen
a screen without writing QML. Cancel leaves the saved project and assets unchanged.
Unrelated conditions and scientific settings stay intact.

## Phase 4 — Integrate task execution

Entry requires a validated authoring and preview workflow.

- [ ] **4.1 Route.** Integrate instructions, breaks, study, recognition,
  questionnaires and completion with the selected approach. Preserve timed
  transitions into prepared scenes. Document task response clocks separately
  from stimulus timing.
- [ ] **4.2 Preserve semantics.** Keep order, repeats, branches, validation,
  scoring and checkpoints in Studio. Replay [four-image memory](../../CONDITION_MODIFIERS.md#remember-four-images),
  word study and recall, typed answers and ratings. Check exact identities,
  distractors, revised selections and Submit behavior.
- [ ] **4.3 Recover.** Test timeout, abort before and after playback, focus loss,
  restart and interrupted output. Compare compact and full journals, response
  exports, scores and completion status with fixed inputs.

**Definition of done.** Replay matches expected records with clock differences
accounted for. No response disappears or counts twice. Stream, fixation and
trigger schedules match the baseline bit for bit.

## Phase 5 — Make styles and layouts reusable

Entry requires verified task and output parity.

- [ ] **5.1 Library.** Save, copy and apply named templates. Resolve project
  defaults, screen styles and element overrides predictably. Keep the library
  independent from project copies.
- [ ] **5.2 Portability.** Bundle approved assets, fonts and style data using
  project-relative paths. Test missing media, incompatible versions and moving
  a study to another machine without the originating library.
- [ ] **5.3 Versioning.** Capture the applied presentation with the study revision.
  Exercise explicit opt-in, mid-study review, restore, fork and legacy open/save.
  Reject executable template content and paths outside the permitted root.

**Definition of done.** A second machine can reproduce the authored screens.
Changing a template cannot alter existing visits or saved study copies. Restoring
a revision recovers its appearance and behavior.

## Phase 6 — Qualify the integrated workflow

Entry requires the complete opt-in workflow and reproducible study fixtures.

- [ ] **6.1 Compatibility.** Verify old and new studies, both export modes,
  repeated launches, shutdown, recovery and long sessions. Check memory and
  graphics resource use across repeated transitions.
- [ ] **6.2 Display.** Exercise Windows fullscreen on the intended acquisition
  hardware, including mixed DPI and monitor selection. Record macOS source
  checks independently. Verify packaged dependencies only through the approved
  [main-only build process](../../PACKAGING.md).
- [ ] **6.3 Timing.** Compare baseline and candidate frame intervals, drops,
  marker order and stream boundaries. Use photodiode and EEG receiver evidence
  for physical timing claims. Record missing hardware evidence as unqualified.
- [ ] **6.4 Sign-off.** Document supported configurations, known limits,
  reproducible tests and rollback. Update ownership and workflow contracts.
  Review release readiness independently of permission to publish.

**Definition of done.** Each claimed configuration has recorded acceptance
evidence. No unresolved regression affects the proposed scope. Preserve a tested
legacy path and archive this plan when accepted. Release remains a separate decision.
