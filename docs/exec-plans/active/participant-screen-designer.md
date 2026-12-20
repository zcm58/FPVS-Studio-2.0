# Participant Screen Designer

Status: Active

## Decision and scope

Researchers will be able to design participant screens visually, save reusable
layouts and override individual elements. Participants will see the same Qt Quick
components that researchers preview. PsychoPy will continue to present timed
stimulus streams, including image, word, Masking and attentional-blink sequences,
their fixation events and flip-locked markers.

**Decision, December 14, 2026.** Participant Screens will be the standard
Setup workspace for all participant-facing authoring. Replace the separate
question, advanced task and modifier-screen dialogs with a single workflow.
Phase 3 delivered the visual editor in `2b765d3` on `experimental/python-3.11`.
The [Setup workflow checkpoint](#phase-3b--participant-screens-in-setup)
extends authoring before the separate Phase 4 playback decision.

The shared engine change in Phase 1E removes duplicate refresh measurements from
Studio playback windows. Existing studies, installers and releases stay unchanged. The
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

**Gate.** The fullscreen follow-up below supplements the windowed comparison.
Phase 2 awaits review. Before integrating live Qt into participant launches,
check multi-monitor placement, DPI and foreground recovery in Studio itself.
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

### Phase 1B — Fullscreen comparison on Windows

**Revised decision.** Keep live Qt Quick. Start with Qt alone, then close
the PsychoPy session before presenting the questions. The original comparison
below predates the [startup correction](#phase-1c--blank-startup-correction)
and the [return correction](#phase-1d--blank-return-correction).
The prepared single surface returned faster. It still needs manually mapped
input and pre-rendered variants for every interactive state. The small delay
with live Qt occurred outside the timed stream. Both remain isolated prototypes.

[Try one condition](../../../scripts/participant_probe/README.md) with no study,
hardware output or participant record. The 240-frame Studio warmup includes
120 frames of fixation. The 100 stimulus frames take about 1.67 seconds at
60 Hz. Timing from Start to the first question includes the handoff, warmup,
stream and return. Pages awaiting an answer are self-paced.

- [x] **1B.1 Preserve the stimulus sequence.** Source baseline `d2b72f5`,
  same environment and display as above, native Windows fullscreen at
  1920 × 1080. The new compiled plan enables the default fixation cross and
  lead-in, retaining the seed, stimulus order and marker pairs.
  SHA-256 `bf4631b847de328b408e91ac3cb313e62c9ef19e7b43fb4931f25bcaeaa125ae`.
- [x] **1B.2 Check foreground and cursor.** Initially, live Qt had two slow
  intervals at the beginning of warmup and the first page sometimes lacked a
  pointer. Explicitly restore the pointer on pages. Allow five neutral flips
  for the compositor before the full warmup and count them in handoff time.
  The foreground window, coverage of the primary display and cursor state are
  checked at the transitions. Check focus and cursor at all three null callbacks.
- [x] **1B.3 Compare consecutive trials.** Twenty per route, ten matched and
  ten alternating navy pages per route. The handoff itself always uses slate.
  Automatic tokens test edits, premature submission, a fifth choice, and the
  expected responses. The table gives median (range) in milliseconds, including
  the first trial. Times refer to software events. No capture or pixel reads
  ran during these benchmarks.

| Measure | Live Qt | Prepared single |
| --- | ---: | ---: |
| Start to engine entry | 184.88 (168.11–202.07) | 0.50 (0.24–1.40) |
| Start to frame-zero callback | 4218.06 (4201.29–4235.28) | 4035.24 (4026.77–4036.02) |
| Last warmup flip to frame zero | 16.67 (16.62–16.71) | 16.66 (16.63–16.70) |
| First stimulus interval | 16.66 (16.63–16.72) | 16.66 (16.62–16.80) |
| Terminal flip to question | 52.40 (51.81–55.17) | 16.74 (16.58–16.87) |
| Start to question | 5937.08 (5919.80–5954.13) | 5718.63 (5710.26–5719.36) |

Both completed 2,000 of 2,000 stimulus frames and 60 expected null callbacks
per route. No interval exceeded 25 ms in warmup, onset or playback. The worst
stimulus intervals were 18.53 ms (live) and 18.29 ms (prepared). Neutral
settling flips preceding the live warmup took up to 57.26 ms. These were
identical solid backgrounds. All scripted answers matched, with no stray stream
keys, foreground failures or unexpected cursor states across 400 page, boundary
and marker records. Windows reported the pointer visible on participant pages
and hidden at stream entry, frames 0, 40 and 90, and offset. Both launches
exited normally.

- [x] **1B.4 Interrupt and recover.** On each route a controlled loss of
  foreground to the probe's own Qt window at the handoff and separately at
  frame zero cancelled the attempt with exit 2. Fresh launches completed.
  Exclude aborted trials from timing. Never resume a partially presented stream.
  Computer Use sent Escape on instructions, during PsychoPy playback and
  after making a selection on return. Each cancelled cleanly with exit 2.
  The post-benchmark input changes preserve Escape when the engine clears
  queued keys and discard answers delivered before a page's first swap.
  Same-page edits retain rapid input. After these changes, each route repeated
  two fullscreen trials with alternating backgrounds and one decorated trial.
  All six completed with the expected 100 frames, correct responses, no focus
  misses or stray stream keys and no stimulus interval above 25 ms.
- [x] **1B.5 Check actual participant pages.** Computer Use verified the
  instruction, four study pictures, neutral background, eight choices,
  confidence and completion pages in the saved demo. The live windows retained
  the same handles. A first mouse press and, separately, a first number key
  registered on return. Both workflows completed with choices 1, 3, 6, 8 and
  rating 4. No desktop, taskbar or title bar appeared in captured pages.
  Fullscreen OpenGL capture could retain the initial frame. On the prepared
  route, post-flip window titles and the recorded answers verified progression.
  Separate `--check-draws` runs checked the central 192 × 192 pixels of each
  back buffer on both routes. Each had 120 uniform draws, 120 fixation draws
  (108 changed pixels), 100 shape draws (11,497–11,578 changed pixels)
  and a final fixation draw. Exclude these checks from timing comparisons.

**Definition of done.** Both probes can be replayed and the short launcher
can be tried directly. Fourteen visible-suite tests passed with the known
recoverable Qt COM diagnostic. Focused docs, GUI, engine and repo checks
passed (13, 214, 657 and 90 tests). Two repo tests skipped for Windows
symlink permissions and the optional engine in the developer environment.
The standalone source probe uses Test Mode, ID 0, null markers, the event
keyboard and relaxed timing checks.
This is a source feasibility result at one display size and scale. Window
captures and rendering checks do not establish continuous visibility or
rule out a single-frame desktop or cursor flash. Physical display timing,
hardware markers, installed acquisition, other displays and the Studio
worker lifecycle remain unverified. Phase 2 still requires approval.

### Phase 1C — Blank startup correction

**Reported on Windows at `41d19cd`.** The participant saw a blank slate
screen until cancelling. A captured Qt window and a successful focus check
had missed the problem. The blank matched the underlying PsychoPy surface.
The exact cause on the physical display was not established.

- [x] Create the live fullscreen PsychoPy window only after the study page's
  Start action. The instructions and study page now have no competing window.
- [x] Hide Qt after the neutral PsychoPy flip. On return, present the question,
  hide PsychoPy and redraw Qt before accepting responses. Verify that the
  inactive window is hidden and the active one covers the primary display.
- [x] Retest the saved launcher. Computer Use, without raising either window,
  showed the instructions, study pictures and recognition page. It listed only
  Qt before Start, only PsychoPy during playback and only Qt after return.
  A first click selected the sailboat. Escape closed the demo. The startup
  log confirmed the engine window was absent on both initial pages.
- [x] Check cold and repeated playback. Two consecutive automatic trials on
  the same 60 Hz setup took 8.57 s and 5.92 s from Start to recognition.
  The first includes 2.70 s of window creation. Both finished all 100 frames
  with the expected answers, markers and cursor states and no focus misses
  or intervals over 25 ms in warmup or playback. All 18 visible tests passed.

**Gate.** The earlier 20-trial live timing table describes the superseded
implementation. The subsequent physical check confirmed the instructions
and exposed the return failure described below.

### Phase 1D — Blank return correction

**Reported on Windows at `fe58083`.** The monitor showed a blank slate
background on return. Two blind selections reached the recognition page.
The input log, focus checks and window captures alone had missed this failure.

- [x] Keep the same opening sequence and colors. Use software rendering for
  the visible Qt Quick pages. Leave PsychoPy's native fullscreen stream intact.
  Add “Esc to exit” to the participant pages.
- [x] Cover the desktop with Qt on return. Close PsychoPy's session and
  verify the previous window handle has been destroyed before drawing
  recognition. Discard early answers. Reopen for each subsequent stream.
- [x] Two consecutive automatic trials took 8.60 and 8.18 s from Start to
  recognition. The terminal flip to recognition took 71.7 and 72.1 ms,
  including 37.2 and 36.2 ms of shutdown. All 200 stimulus frames and six
  expected null callbacks completed. No sampled focus or cursor mismatches
  or stimulus intervals over 25 ms. All 18 visible tests passed with both
  the software and default Qt renderers.
- [x] The user completed the saved demo and confirmed the physical display
  worked as expected. Computer Use showed the recognition choices and exit
  hint. The interactive run reached confidence and Finish, with 100 frames,
  all three callbacks, 8.57 s from Start to recognition and 71.7 ms from
  the terminal flip to recognition. No engine window remained on any question.

**Gate.** Retain this as the working one-condition demo. The individual
contributions of graphics backend and session retirement remain unisolated.
Opening a new session cost 2.29–2.72 s per condition here. Reassess that cost
and repeat the longer comparison before integrating multi-condition visits.
Phase 2 remains paused.

### Phase 1E — One refresh check per verified launch

The user requested the same initialization policy in the Studio engine and
the standalone fullscreen comparison. Keep the full preflight in the demo,
accepting the extra time before the first page. Keep Phase 2 paused.

- [x] Profile the Phase 1D baseline and isolate repeated work in window creation.
- [x] Keep display validation in runtime preflight. Remove automatic constructor
  checks. Preserve the explicit check for every new verified launch and recovery,
  as well as the independent frame timing checks and display setup action.
- [x] Run preflight before either fullscreen prototype presents instructions.
  Separate participant flow, window ownership and diagnostic measurements.
- [x] Check engine, launch, Qt and repository tests, plus compiled output parity.
- [x] Compare native startup, profile repeated fullscreen trials and review
  answers, markers, focus, timing and resource use against the baseline.

**Evidence, 2026-12-14.** Compared `8081084` and the Phase 1E source on
Windows 11, Python 3.11.18, PsychoPy 2026.2.5 and PySide6 6.12.0. Same
i9-12900, High performance plan, primary P2422H at 1920 × 1080, 100% and
60 Hz. Used private profiles, Test Mode ID 0, foreground keyboard, null
output and the seed 311 shape fixture. No hardware timing claim.

- In two fresh processes per version, native preflight plus opening Studio's
  playback window took 8.18–8.19 s before and 6.23–6.26 s after. The full
  check still took 5.84–5.87 s. These calls exclude imports and participant
  screens. Studio normally opens one playback window per session.
- Profiling two dual trials originally found two implicit constructor calls
  to `getActualFrameRate` (4.01 s combined). The optimized profile recorded
  one explicit 300-flip measurement across three windows, including the probe.
- Two three-trial baseline runs and a 20-trial optimized run used
  `dual --fullscreen --auto --alternate`. Median window opening fell from
  2.33 to 0.39 s. Median Start to recognition fell from 8.20 to 6.32 s
  (6.28–6.34 s after). Median terminal flip to recognition was 66 ms after.
  The measurement now happens before instructions. The first scripted
  completion took 16.3 s versus 13.4–13.6 s, including imports and scripted
  waits. The user accepted that cost for the full check. Three completions
  took 31.3 s versus 32.0–32.3 s.
- All 2,000 stimulus intervals were at most 16.85 ms. All 60 expected null
  callbacks, scripted choices and ratings matched. No early stream responses
  or sampled focus or cursor failures. Two long warmup intervals (33.3 ms
  at frames 8 and 9 on separate trials) fell inside Studio's existing 30-frame
  settling period. The bare engine benchmark went straight from open to
  warmup and also saw initial settling up to 68 ms. No thresholds changed.
- Three-trial peak working set fell from 510 to 505 MiB. In 20 trials, working
  set rose from 471 to 514 MiB while handle count went from 889 to 884.
  PsychoPy retains closed window references for exit callbacks. The share of
  growth attributable to that behavior is unknown. Check longer visits before
  adopting repeated window retirement in production. Keep native cleanup.
- Prepared fullscreen pages initially left a locked NVIDIA shader cache file
  in the temporary profile. Both prototypes now use the same Qt software
  renderer. Both sizes exited cleanly for each route. Separate fullscreen
  pixel checks verified all 341 draws per route, including terminal fixation.
  The demo now reports completion only after temporary profile cleanup succeeds.
- A separate native run with strict startup and playback checks completed
  all 100 frames and three callbacks. PsychoPy logged a 50 ms interval during
  display verification and two early warmup outliers (maximum 65 ms).
  The longest stimulus interval was 16.72 ms or less.
- Repo precommit passed (6,959 tests and 24 subtests, 49 skips for environment
  or platform requirements). Focused engine and runtime checks passed
  (657 and 1,244 tests respectively, five runtime symlink skips). All 18
  visible Qt tests passed under each renderer. Compiler fingerprints matched
  byte for byte for the full plan, selected condition plan and standalone run.

**Gate.** The one-time check and initialization changes are complete in
source. The user authorized Phase 2 with the live Qt Quick approach.
The source tests do not qualify installed acquisition, physical display
timing or EEG equipment.

## Phase 2 — Build the presentation components

**Entry, 2026-12-14.** Build from `c77474b`. Retain the Phase 1 slate and
mint participant styling for the examples. Use a shared Qt Quick surface for
an interactive preview and a participant window in a synthetic source demo.
Verify the versioned model, legacy bytes and stable response IDs first. Check
fitted geometry and edits at two viewport sizes, then visible scaled input.
Leave project opt-in, the editor and live experiment routing for later phases.
Keep the repeated window memory question open for integration.

- [x] **2.1 Contract.** Define a versioned, data-only appearance and layout
  model. Keep Qt types out of core and machine settings out of compiled plans.
  Existing projects retain their renderer and serialized defaults until opt-in.
- [x] **2.2 Components.** Share headings, instructions, images, choices, ratings,
  editable text and submission controls between preview and playback. Support
  fonts, color, spacing, alignment, focus, selection, disabled and error states.
- [x] **2.3 Fit and input.** Verify long and multilingual text, multiline editing,
  pointer coordinates, keyboard navigation, Escape and scaling in visible tests.
  Reject unusable layouts before collection.

**Definition of done.** Representative previews and playback agree on content,
geometry and interaction. The [engine boundary](../../ENGINE_INTERFACE.md#modular-task-rendering)
remains intact and legacy fixtures round-trip without changes.

### Phase 2 verification — December 14, 2026

- Data-only version 1 uses reference boxes and ordered element IDs. Role
  defaults accept screen and element overrides. The [component contract](../../FRONTEND.md#participant-screen-components)
  describes fitting, input, submission and ownership. The
  [three-page demo](../../../scripts/participant_probe/README.md#try-the-phase-2-components)
  uses synthetic pictures. Phase 1 playback and the installed workflow stay separate.
- Compared five synthetic project inputs from schema 1.0 through 1.4 against
  `c77474b`. Migration produced identical serialized bytes for each version
  and left each source file untouched. The seeded sample project and compiled
  session round-tripped exactly. All 71 screen model tests passed.
- On Windows 11 with Python 3.11.18 and PySide6 6.12.0, opened both modes at 800 × 500
  and 960 × 600. The initial pictures, recognition and response pages matched
  pixel for pixel in each pair. Inspected both sizes including the disabled
  button, over-selection warning and the light rating page. The initial dark
  mark on teal was hard to read. Choose the checkmark color from the accent
  luminance and keep a separate keyboard focus outline.
- All 19 visible tests passed with software rendering at 100%, 125% and 150% Qt
  scale factors, plus the default renderer at 100%. Included wide margins,
  long multilingual prompts, plain-text markup, Unicode input, single and
  multiline editing, tab order, selection changes, Escape, disabled controls,
  one submission, missing assets, unavailable fonts and invalid layouts.
  The single and multiline editors now preserve bold type and ensure contrast
  for selected text. A pixel check reproduced hover tint on recognition images.
  The border now shows hover without changing the picture's sampled color.
  The separate scripted run completed all three pages with matching picture
  IDs, rating and text. No visit, response file or timed stream was created.
- Verification configuration passed. Focused checks passed for core (1,026
  passed, one symlink skip) and GUI (214 passed). Tested a disposable
  Python wheel from the local build cache. Both QML files, the model, the
  renderer, the form and Open Sans were byte-identical to source.
- The first precommit run flagged an overlong architecture guide. Linked
  to the component contract and shortened the guide. The full rerun passed
  with 7,030 tests, 24 subtests and 49 environment or platform skips.
  The combined visible Phase 1 and 2 suite passed all 37 cases.

**Gate.** Phase 2 covers the standalone, interactive components. Review the
demo before Phase 3. These source checks do not qualify the installer,
macOS, physical DPI changes across displays or acquisition timing.

## Phase 3 — Build the visual designer

**Entry, 2026-12-14.** The user accepted the shared renderer and authorized
the visual designer on `experimental/python-3.11`, starting at `a8a5fcd`.

- Persist optional, versioned appearance overrides beside an editable task
  step. Keep compiled tasks, calibration, answers and timing independent.
- Integrate with the existing task draft and its staged image intake. Build
  a layer list, direct manipulation on the shared Qt Quick page and a property
  inspector. Keep the Studio desktop theme separate from participant colors.
- Test nested Apply and Cancel, project reopen, isolation of unrelated data,
  geometry, keyboard input, scaling and interactive preview. Stop before
  routing real participant visits to Qt Quick.

- [x] **3.1 Author.** Add a canvas with drag, resize, snapping, alignment,
  layering and keyboard adjustments. Offer responsive grids and precise values
  with clearly identified units. Keep existing calibrated placement available.
- [x] **3.2 Customize.** Show inherited styles and per-screen or element
  overrides. Support reset, undo, redo, Apply and Cancel with staged assets.
- [x] **3.3 Preview.** Exercise each interaction at the selected display size
  without creating research records. Check minimum and default editor sizes,
  realistic content, both Studio themes and multiple display scales.

**Definition of done.** A researcher can create, preview, revise, save and reopen
a screen without writing QML. Cancel leaves the saved project and assets unchanged.
Unrelated conditions and scientific settings stay intact.

### Phase 3 verification — December 14, 2026

- Compared with `a8a5fcd` on Windows 11, Python 3.11.18 and PySide6 6.12.0.
  The [designer](../../FRONTEND.md#visual-designer) is available from both
  question builders, advanced tasks and editable modifier screens. The
  [two disposable demos](../../../scripts/participant_probe/README.md#try-the-screen-designer)
  exercise the same editor. Existing visits still use PsychoPy. Only text
  and media edits affect the live task. Use an experimental checkout to
  open styled projects, since older readers may reject the new field.
- **3.1 and 3.2**. Dragged, resized, aligned, snapped, nudged, changed columns,
  layered panels and edited styles. Checked keyboard traversal, inherited
  fonts, undo/redo, reset, overlap recovery, ID reuse and renamed questions.
  Confirmed that Cancel preserves project files. An accepted study picture
  entered the project only on outer Apply and survived save and reopen.
  Simple question edits retained the requested shared or private scope.
- **3.3**. Reviewed the editor at 1024 × 640 and 1280 × 780, light and dark
  palettes, and Qt scale factors 1, 1.25 and 1.5. Checked typed responses,
  multiple choice, ratings and word and image grids. All eight factory
  Masking Color pages fit at 800 × 500 and 960 × 600. The four color centers
  matched the authored RGB values. A 1920 × 1080 fullscreen preview returned
  focus to the editor on Escape. These are visible software checks, without
  physical monitor, EEG or live visit timing evidence.
- **Corrections**. Hide the selection warning until it is selected or needed.
  The first 150% desktop check put Apply below the usable 1280 × 688 area.
  Bound the initial window to the available space and verified the complete
  1256 × 661 frame. Rapid nested Apply on the masking identification step
  intermittently aborted while the outer save was starting. Dispose of the
  finished designer before returning its result and preserve the existing
  controls for styling-only edits. Seven consecutive isolated repetitions,
  followed by the combined suite, passed including save and reopen. The
  regression checks widget release, task content, shuffling and calibrated
  placement. The precise native failure site was not established.
- **Scientific and exchange parity**. At 60 Hz and seed 311, eight synthetic
  studies covered plain images, randomized questions, word and picture
  memory, Masking Color and Number, backward counting and attentional blink.
  All 40 compiler records matched byte for byte before and after styling
  25 pages (eight full plans, 16 selected plans and 16 standalone runs).
  Across 36 repeated batches per version, median compilation took 445 ms
  on the baseline, 447 ms unstyled and 446 ms styled, with no consistent
  direction across runs. Each image memory compile read 12 distinct paths
  once each. No stimulus scheduler or display preflight changes.
- Excluded preview styles from protocol identity and Toolbox handoffs after
  reproducing fingerprint drift and identifying strict older readers. All
  eight protocol fingerprints and timestamp-normalized setup exports matched.
  Verified both setup and completed config parity and design retention in
  Studio bundles. Text and media changes still alter protocol identity.
- **Verification**. Config check passed for 15 scopes. Repo precommit passed
  7,072 tests and 24 subtests with 49 environment skips. Focused core passed
  1,068 with one skip, GUI 214 and docs 13. Visible Qt passed 316 with one
  Windows file-link skip. At each additional scale 60 passed with the same
  skip. After the window fit correction, nine affected tests passed at all
  three scales. Checked the source wheel for QML, font and designer modules.
  The checks cover the source build. Installer and macOS remain unqualified.

**Review checkpoint**. The user chose a single Participant Screens workspace
as the destination for participant authoring. The editor currently opens
through **Edit appearance…**. The next checkpoint replaces that navigation.

## Phase 3B — Participant Screens in Setup

**Implementation brief, December 14, 2026.** The user approved a complete
Setup redesign on `experimental/python-3.11` from `66ec575`. Preserve the
nine steps, initial navigation gates, direct editing of ready projects,
category-specific tooling, scientific values, staging and final review.
The surface is an Operate workspace for lab researchers preparing studies on
Windows monitors in both bright offices and dim acquisition rooms. A permanent
ink sidebar groups the work. A neutral light or dark work area gives priority
to the current content. Teal marks focus, selection and the next action.
Use the existing application type scale, original line icons and slim separators.

- [x] Check every step with representative content at 1120 × 820 and a larger
  working size, including first-time setup, edit mode and both palettes.
- [x] Verify transitions into and out of participant editing with real drafts,
  pre/post questions, activity settings, images and word conditions.
- [x] Run focused and shared regression checks and capture native screenshots.

**Workflow.** Open **Participant Screens** directly from Setup or
from a selected condition. Both routes lead to the same workspace with the
current condition selected. Show the participant's sequence in order, with a
clear boundary between **Before**, **Stimulus stream** and **After**. Selecting
a screen opens its content, response rules and appearance together. Selecting
the stream leads to the existing condition settings for sources and timing.
A researcher can add a single question using defaults without creating a
modifier or editing a layout. Allow a condition with no extra screens.

- [x] **3B.1 Establish the workflow.** Map the existing [modifier](../../CONDITION_MODIFIERS.md)
  and [question](../../POST_CONDITION_QUESTIONS.md) actions to the workspace.
  Test the shortest path from a blank condition to a typed question, a
  multiple-choice question and a working preview. Include add, reorder,
  duplicate, remove and edit. Show when a screen runs, including once per
  group, once per session and on a branch, where supported.
- [x] **3B.2 Keep activities connected.** Offer built-in and saved presets
  alongside individual screens. Show how study and recognition share targets
  and foils, counting uses a session baseline, and masking links target
  answers to the stream. Expose those settings in context. Preserve custom
  tasks, catch trials, activation limits, branching and scoring. Explain
  conflicts before moving or deleting a required screen. Keep rendering,
  task rules and the timed stimulus engine separate.
- [x] **3B.3 Preserve assignments and edits.** Show affected conditions and
  offer a shared edit, an independent copy or removal from this condition.
  Retain existing order, identifiers, calibrated coordinates and media.
  Stage edits and assets together with one Apply/Cancel boundary. Keep
  project Save separate. Preview with synthetic answers and a separate seed.
  Retain access to response exports and rebuilding from the saved records.
- [x] **3B.4 Replace the old entry points.** Check existing study fixtures
  through open, preview, edit, cancel, save and reopen. Compare unchanged
  project bytes and seeded plans. Verify linked presets, custom questions,
  shared edits, private copies, keyboard access and both desktop themes.
  Route all task-authoring actions to this workspace and remove redundant
  dialogs once parity is verified. Keep a tested rollback revision.

**Definition of done.** Starting in Setup, a researcher can build a condition
with a single question or a complete memory or masking activity, preview the
sequence and revise any supported screen without leaving the workspace for
another participant editor. Opening a saved study never silently changes its
protocol. Review this workflow before Phase 4. Live presentation remains
unchanged at this checkpoint.

### Phase 3B verification — December 14, 2026

Setup uses the existing document, validation, navigation and save paths.
Both entry points open the current condition at the stimulus stream. Nested
question, instruction, custom task and layout pages use one native window.
Returning from an inner editor updates the pending draft. Apply publishes to
the working project and the normal Save or Review action persists it.

- Checked first-time gates, keyboard activation, ready-project jumps, pending
  text and timing edits, background imports and the final review. Focusing a
  name and returning from an unchanged sequence preserve a clean document.
- Exercised shared and independent edits, including two question sets with
  identical question IDs. Verified save and reopen, staged assets, aborting an
  inner edit and cancelling the complete draft. Checked ordinary questions,
  typed answers, masking color choices, memory, counting and custom tasks.
  Attentional-blink recall retained its two scoring IDs and compiled answers
  after a shared edit and reopen.
- Compared the same prepared project on Windows with the source at
  `66ec575` in alternating order. First opening Setup took 383–398 ms
  compared with 427–431 ms. Opening the sequence overview took 43–46 ms
  compared with 74–84 ms for the older list. In the new workspace the first
  selected question renders a live Qt Quick preview. From Conditions to the
  editable layout, including the intervening question preview, took 425–429 ms
  on first use and 344–360 ms on repeat visits, compared with 548–578 ms and
  363–383 ms. The entire repeated path including dismissal took 403–417 ms
  compared with 396–416 ms. Five cycles left no closed participant workspaces
  under Setup. These are local UI observations, separate from acquisition.
- Repository precommit passed 7,072 tests and 24 subtests with 49 skips.
  The focused GUI checks passed 214 cases, the documentation checks passed
  13 and the verification configuration passed all 15 scopes. Ruff and
  the Windows type check passed. A temporary settings write failed during
  an early concurrent GUI pass. The isolated GUI run passed. One simultaneous
  precommit run missed a synthetic Companion shared-folder response. Three
  isolated reruns and the final precommit run passed without Companion edits.
- The visible Setup suite passed 835 tests with one file-link skip. A
  198-test follow-up passed after compacting the numeric fields. It includes
  two new cases for lazy masking controls and nine-place decimal entry
  using both comma and point separators. The suites overlap.
- Verified all nine Setup pages and nested editors on the Windows desktop
  in light and dark palettes. Sizes included 1120 × 820 and 1320 × 862 at
  100%, 1120 × 782 at 125% and 1120 × 644 at 150%. Verified that scrolling
  reaches the last layout property at the two higher scales. Captured 18
  distinct views in each theme using isolated settings and synthetic data.
- Ran `scripts/fingerprint_compiler.py` against the same two project roots
  on both revisions. All 20 full session, selected session and standalone
  run outputs matched byte for byte across 120 Hz and 60 Hz fixtures.
- The overview avoids eager creation of inactive settings. Editor pages
  inherit the host stylesheet and are built directly in their destination
  instead of transferring a populated layout and restyling every field.

**Review gate.** The selected-page preview and answer tests do not simulate
a complete randomized session. The layouts are saved for authoring and
preview. Live visits still use the current playback engine. Acquisition
timing, physical EEG output, other platforms and installer behavior were
outside this source check. Retain `66ec575` as the pre-redesign comparison
point and review the workspace before starting Phase 4.

## Phase 4 — Integrate task execution

**Entry, December 15, 2026.** The user approved moving on from the Setup
redesign. Pushed and verified `051b013` on `experimental/python-3.11`.
Use this revision for comparison and rollback. Route Windows Studio launches
through a GUI-thread Qt Quick presenter paired with the existing presentation
worker. Keep compiled data and exchange formats unchanged. Preserve calibrated,
frame-quantized scene steps and timed fixation practice in the playback engine.
Use disposable Test Mode studies with null markers for the native checks.
Review this phase before starting the layout library.

- [x] **4.1 Route.** Integrate instructions, breaks, study, recognition,
  questionnaires and completion with the selected approach. Preserve timed
  transitions into prepared scenes. Document task response clocks separately
  from stimulus timing.
- [x] **4.2 Preserve semantics.** Keep order, repeats, branches, validation,
  scoring and checkpoints in Studio. Replay [four-image memory](../../CONDITION_MODIFIERS.md#remember-four-images),
  word study and recall, typed answers and ratings. Check exact identities,
  distractors, revised selections and Submit behavior.
- [x] **4.3 Recover.** Test timeout, abort before and after playback, focus loss,
  restart and interrupted output. Compare compact and full journals, response
  exports, scores and completion status with fixed inputs.

**Definition of done.** Replay matches expected records with clock differences
accounted for. No response disappears or counts twice. Stream, fixation and
trigger schedules match the baseline bit for bit.

**Implementation and review, December 15, 2026.** Windows Studio uses the
[Qt Quick presenter](../../ENGINE_INTERFACE.md#windows-studio-participant-pages)
around the native PsychoPy engine. The presentation thread owns the native
window. A queued request and a single answer connect it to the GUI thread.
The selected display, swap and focus must agree before input starts. The
fullscreen window must be destroyed before interactive Qt pages return.
Reusing an exclusive hidden window reproduced a blank physical screen in
Phase 1. Reuse is limited to windowed diagnostics or consecutive native steps.
A single preflight covers repeated conditions. The task clock starts when
the active Qt window has swapped. It is independent of the stimulus clock.

- Layouts are copied once per launch. Moving a control in an exact layout
  preserves the relative positions of its neighbors from the reference
  canvas. Style-only changes retain calibrated positions. A keyboard prompt
  reuses the preview button area if the author occupied the footer. Timed
  content clears on expiry while the next page is prepared. Invalid content
  fails visibly. No answers are accepted on a hidden or inactive page.
- On this Windows workstation, synthetic Test Mode sessions used Python
  3.11.18, PsychoPy 2026.2.5, PySide6 6.12, seed 311 and log-only markers.
  Fullscreen used one 1920 × 1080 P2422H at 60 Hz, strict timing, normal
  240-frame technical warmup for image runs and refresh verification. The
  linked memory visit reached the first active page in 7.97 s including
  fixture setup. Space to active recognition took 6.50 and 6.28 s, including
  warmup, fixation and the 100-frame stream. The earlier isolated Phase 1
  handoff median was 6.32 s. Each stream logged 0/1, 40/55 and 90/55
  (frame/code). Both scores were 4/4 after revising a foil. Both ratings
  were 4 and the text read “leaf”. All eight responses were preserved.
- A second fullscreen visit exercised Color Masking with 120 stream frames,
  the start marker on frame zero, timed fixation, a visibility report,
  identification, frequency, break and completion. The incorrect choice
  scored zero. Across all three streams the largest software frame interval
  was 17.73 ms or shorter. No strict violation occurred. These runs used
  the source worker, synthetic input, no graphics memory gate and no
  recording hardware. They do not qualify installed acquisition or light onset.
- Separately, windowed 960 × 600 diagnostics used event input and 12 warmup
  frames without strict timing. Escape before playback produced a single
  aborted study record with no stream frames. Escape after playback preserved
  exactly one partial recognition with the selected picture. A fresh visit
  then completed. These checks do not measure fullscreen performance.
- Recompiled all five test inputs with the pushed revision. Serialized plans,
  including fixation and marker schedules, were byte-identical. Replayed 23
  captured records with their observed response times on both versions in
  compact and full modes. All ten comparisons matched the checkpoint sequence,
  recorded responses, scores, outcomes, marker records and CSV fields after
  omitting only the compact CSV write timestamp. A one-trial bundle round trip
  retained the styled rating and the same 100-frame plan.
- Visible checks covered 561 passing cases across participant pages, input,
  transitions, authoring and launch, plus 60 repeats at 125% and 150% Qt
  scaling. One file-link test lacked Windows privileges. The original probe
  ran with its documented basic render loop. Launch suites ran separately
  after an intermittent stall under concurrent verification. The word
  study and recall test exercised a revised answer, a partial timeout,
  retry, branch and repeat exclusions. The engine tests cover focus and
  shutdown during playback, monitor mismatch, cleanup and failed handoffs.
- The final repository precommit passed with 7,096 tests, 24 subtests and 49
  skips. Ruff, bytecode compilation, Windows and Darwin type checks, harness
  audits and documentation checks passed. The verification configuration
  covered 15 scopes. Native playback used the separate engine environment.

**Review gate.** The older runtime stores a rating of 4 with its option ID.
When evaluating a numeric greater-than or less-than branch it uses that ID
list instead of the number. A rating of 4 therefore did not take a branch
above 3 in either renderer. Keep this recorded behavior unchanged for this
parity check. Resolve the scientific compatibility decision separately.
Styles are still outside compiled sessions, protocol identity and Toolbox
configs. Retain the project used at launch. Review Phase 4 before implementing
the Phase 5 library and revision capture. Physical multi-monitor, optical,
EEG and packaged validation remain in Phase 6.

## Phase 5 — Make styles and layouts reusable

**Entry, December 15, 2026.** The user approved the rating correction and
Phase 5 following the Phase 4 replay. Before implementation, three new tests
reproduced missed greater-than and less-than branches. The shared runner now
evaluates each rule against the valid response record, using the scale value
for thresholds and preserving selection IDs for equality and membership.
All 132 focused task cases and a live Qt repeat-and-branch replay passed.
Existing response data and compiled schedules are unchanged.

**Execution.** Keep named styles in the Studio root and copy only data onto
the target page. Provide a preview with its own content, a style-only option,
and one-step undo. Stage project defaults in Participant Screens, preserve
overrides and validate the same effective design on launch. Use the existing
project bundle, asset and revision boundaries. Keep strict Toolbox formats,
old project serialization and unversioned recovery provenance intact. Test
each checkpoint before advancing. Phase 6 remains a separate review gate.

- [x] **5.1 Library.** Save, copy and apply named templates. Resolve project
  defaults, screen styles and element overrides predictably. Keep the library
  independent from project copies.
- [ ] **5.2 Portability (physical second PC pending).** Bundle approved assets, fonts and style data using
  project-relative paths. Test missing media, incompatible versions and moving
  a study to another machine without the originating library.
- [x] **5.3 Versioning.** Capture the applied presentation with the study revision.
  Exercise explicit migration of prior studies, mid-study review, restore,
  fork and legacy open/save.
  Reject executable template content and paths outside the permitted root.

**Definition of done.** A second machine can reproduce the authored screens.
Changing a template cannot alter existing visits or saved study copies. Restoring
a revision recovers its appearance and behavior.

### Phase 5 checks on Windows, December 15

- **Library and editor.** Open Setup → Conditions → Participant Screens.
  Change **Project style**, cancel and verify the project is untouched.
  Apply a style, open an appearance editor, select **Layouts** and save the
  current page. Preview a copy on another question, try **Style only** with
  different controls, then undo and redo. Save the enclosing project, reopen
  and inspect both conditions. The registered visible tests cover these actions,
  an unreadable layout, name collisions, missing fonts and canceled drafts.
  Verified the new dialogs at minimum and default sizes, including 125% and
  150% scale. The participant input, playback, rendering and screen suites
  passed 74 checks. Launch integration passed 93 checks.
- **Corrections.** Capture the source grid even when it inherits the task's
  column count. Retain the masking scene background ahead of project defaults
  so white instruction text remains visible on light-themed projects.
  Show missing-font errors without reverting to an approximate preview.
  Replace local font overrides only on an explicit, undoable edit.
- **Portability.** Tested the ordinary and Library archive paths, approved
  Open Sans files and license, missing media, unsupported template versions,
  modified files and transfer to a clean root. A template contains roles
  and appearance only. The copy stored in a study survives removing the
  template. No study path or arbitrary font binary is loaded from the library.
- **History.** An unstyled file omits both optional fields. A 1.0 study
  remained untouched until its explicit migration save. Changing only
  presentation requires review once research data exists. Verified restore,
  fork, stale launch rejection, Test Mode subset launch and isolation from
  an unattributed frozen schedule. The compiled plan, sharing fingerprint
  and Toolbox config exclude the applied styles.

### Transfer rehearsal and remaining gate

The first repository-wide run identified a masking inventory check that
expected only scene media and the two contracts. The new bundle also includes
the approved font and license. The updated check requires the exact extended
inventory and verifies both digests. All 45 focused portability checks passed.

On this PC, two separate Python 3.11 installations using PySide6 6.12.0 ran
a synthetic picture question. One captured a named layout, applied it to
the project and exported a bundle. Its temporary project and library were
removed before the other imported into a clean root with separate settings.
At 800 × 500, 960 × 600 and 1280 × 720 the project, compiled schedule,
resolved screen and image bytes matched. A cold standalone preview initially
rendered text differently from an immediate repeat. Registering bundled fonts
before creating the Qt Quick view fixed that difference, matching the live
presenter's preflight. After the fix, same-size repeats matched exactly.
Independent processes with normal hash randomization differed by at most
one channel level on 5–12 text-edge pixels in the final comparison. A separate
125% run with fixed Qt and Python hash seeds matched pixel for pixel. Studio
does not set those seeds.

**Local verification.** Repository precommit passed with 7,168 passes,
24 subtests and 50 platform, privilege or optional dependency skips. The
final visible rendering and designer run passed 115 checks with one file-link
privilege skip. The workspace passed 38 tests, and the advanced task and
question editors passed 187. The synthetic Picture recall sample uses a
10-stimulus, 6 Hz stream, a project theme, a per-rating override and a
greater-than-three jump. Imported copies on Windows reached the correct
paths through native Qt windows at ratings 3 and 4, including the text
response at 3, four-picture score and the final Space prompt. These two
diagnostics used Test Mode, a synthetic stream engine and no marker output.
They provide no new fullscreen or stimulus timing evidence.

A physical second workstation remains unverified. To close 5.2, import a
styled picture-question bundle on another Windows PC without the source
library, inspect the question, compare the picture, font, layout and answer
IDs, and confirm the same randomized plan with a fixed session seed. Keep
this separate from Phase 6 acquisition and timing qualification.

## Phase 6 — Qualify the integrated workflow

Entry requires the integrated workflow and reproducible study fixtures.

**December 15 trial scope.** Keep the experimental branch separate from main.
Use one GUI-authored study for instructions, four-picture recognition, counting
and native color masking. Reopen it from disk, run all conditions in one
non-participant visit, inspect responses and timing, and qualify the remaining
release checks separately. Preserve native groups and ordinary ordering within
their own blocks. Exercise missing assets, standalone reruns and portability.
Keep the saved study and its test outputs in the private trial profile.

- [x] **6.1 Compatibility (Windows source).** Verify old and new studies, both export modes,
  repeated launches, shutdown, recovery and long sessions. Check memory and
  graphics resource use across repeated transitions.
- [ ] **6.2 Display.** Exercise Windows fullscreen on the intended acquisition
  hardware, including mixed DPI and monitor selection. Record macOS source
  checks independently. Verify packaged dependencies only through the approved
  [main-only build process](../../PACKAGING.md).
- [ ] **6.3 Timing.** Compare baseline and candidate frame intervals, drops,
  marker order and stream boundaries. Use photodiode and EEG receiver evidence
  for physical timing claims. Record missing hardware evidence as unqualified.
- [x] **6.4 Sign-off (local review only).** Document supported configurations, known limits,
  reproducible tests and rollback. Update ownership and workflow contracts.
  Review release readiness independently of permission to publish.

**Definition of done.** Each claimed configuration has recorded acceptance
evidence. No unresolved regression affects the proposed scope. Verify the
rollback procedure independently of the standard authoring workflow. Archive
this plan when accepted. Release remains a separate decision.

### Phase 6 Windows source results, December 15

The comparison point is `2240a9b` on `experimental/python-3.11`. The candidate
keeps the Phase 4 engine, renderer and once-per-visit preflight. Its new
[mixed schedule](../../SESSION_PLAN.md#mixed-fpvs-and-masking-visits) places an
ordinary prefix before complete native groups. A single shuffled pool would
split the groups and invalidate their first and last screen bindings.
Independent seed controls, saved orders and Attentional Blink are unavailable
for a mixed visit. A separate session remains appropriate for those designs.

**Manual study.** In the private Windows 3.11 trial GUI, create a blank project
and use **Conditions** and **Participant screens** to add the following tasks.
The saved project is named **Phase 6 Mixed Tasks**. All authoring, import,
saving, reopening, launching and participant input used visible controls.
The source images and visit records stay on the test workstation.

| Condition | Setup | Check |
| --- | --- | --- |
| Simple viewing | Two object sets, 6 Hz, written instructions only | Read the custom text and press Space |
| Picture recognition | Reverse the object sets, 6 Hz, four targets and four foils | Select the studied apple, calculator, glasses and purse. Submit enables on the fourth choice |
| Cognitive load | Object sets, 6 Hz, subtract 13, five-second baseline once per visit | Enter a whole number after the baseline and after the stream |
| Color masking | Native color preset, 5 Hz, 50 ms SOA, no ordinary source folders | Rate visibility, choose a color, report frequency and continue through the break |

Choose one presentation each, five seconds per stream, oddball every five
items, 60 Hz and a visible fixed cross with zero changes and scoring off.
Enable detailed CSVs and Experiment Test Mode. Save, restart Studio, re-enable
Test Mode, open the project and choose **All conditions**. The first launch
found an empty image folder check during handoff. The corrected build opened
the same saved project without a data edit. Native-only empty slots are now
recognized in fingerprinting, bundle import/export and local Library preparation.
Populated, shared and missing ordinary assets still undergo validation.

Test ID 0, session `session-0534937629`, finished all four presentations
in two blocks and returned to **Launch Complete**. The full output had 15
task records including the final fixation and thanks. The baseline endpoint
was arbitrary test input. The load response 7,576 to 7,524 gave four steps.
Recognition scored 4/4. The five yellow target flashes, visibility 1, blue
guess, frequency 1 and incorrect score matched the exports. New presets
use a neutral Space prompt on the shared break. Existing authored text is
preserved. Review now reports zero fixed changes as off. Reconstructing
Task Answers from the captured definitions restored five missing activity
prompts with the same answers, scores, and reaction times.

After restarting with compact output and selecting only Color masking in
Test Mode, `session-1905496459` opened directly on the color instructions.
The rearranged yellow choice scored correctly and both ratings were 2.
The refreshed workbook retained the first test visit and contained 23
task rows without missing prompts. Exporting **Mixed Tasks Demo** through
Studio produced a 256-file payload plus its manifest, with no test logs,
cache or run folders. The saved study retains its original final break
wording. Pressing Space there leads to fixation, thanks and Studio Home.

**Timing evidence.** The diagnostic used real PsychoPy, a decorated
1920 × 1080 window on the primary display, event keyboard, no recording,
no marker hardware and relaxed timing. All 1,200 planned frames completed.
The overall observed rate was 60.021 Hz. The four estimates from logged
stream intervals ranged from 59.974 to 60.060 Hz. These are playback
statistics, independent of preflight. Median, p99 and maximum software
intervals were 16.663, 17.071 and 21.567 ms. None exceeded 25 ms. All
22 planned frame, label and code combinations matched the null trigger
log in order. Recompilation with the recorded seed produced the same
serialized plan. All 256 exported SHA-256 digests matched the payload.
This run cannot establish fullscreen cadence or physical input latency.

**Independent fullscreen probe.** Windows reported one primary 1920 × 1080
Dell P2422H at 100% scale. Run the source probe with
`dual --fullscreen --auto --alternate --repeat 2 --check-draws`. Initial
background starts failed the foreground guard at page zero. The probe now
allows four seconds for activation before input. With the initial window
activated through Computer Use, two successive two-trial checks passed.
Each invocation ran one refresh check. The final one measured 59.981 Hz.
Both 100-frame streams logged marker pairs 0/1, 40/55 and 90/55. The
longest intervals were 16.953 and 17.091 ms. There were no warmup or
stream intervals over 25 ms, missing draws, cursor mismatches or sampled
focus losses. Some neutral settling flips before warmup took longer.
Terminal flip to recognition was 75.69 and 69.75 ms in software. This is
the standalone comparison probe with scripted responses and null markers.
The installed acquisition path and mixed-DPI displays remain unverified.

**Compatibility and recovery.** Run `scripts/fingerprint_compiler.py` on
the same roots and interpreter for the checkpoint and candidate. All
25 fingerprints from Masking and 13 from Cognitive Load matched byte for
byte, as did all eight standalone and single-condition fingerprints from
the new study. Only its combined launch changed, from rejection to a plan.
A separate 26-plan comparison covered 295 runs and 300,960 frames with
identical serialized results. Full and compact export tests include the
session baseline, ordinary gate, image score, native scene log and recovery
with and without a post-question context. An isolated ordinary rerun
regains its own completion screen. Seeded application and local Library
bundle round trips retained the plan with and without manifest placeholders.

The [visible presenter soak](../../../scripts/participant_probe/README.md#check-repeated-windows-participant-launches)
finished 20 fresh launches and 80 cycles with three cancellations.
No Qt Quick window or presentation stage remained after any visit.
Between visits 15 and 20 private memory rose from 948.51 to 948.82 MB,
working set from 212.32 to 212.94 MB, process handles fell from 640 to
638 and GDI/USER counts stayed at 16/21. GPU memory was not measured.
Separately, a simulated engine completed 2,500 handoffs in 100 visits,
125,000 frames, 5,000 matching marker records and 100 refresh probes.
All simulated windows were collectible. A deterministic timing replay of
12 target/catch cases before and after the renderer change matched
1,440 frame intervals and 60 marker records. Both detected the injected
33.333 ms interval at frame 49.

**Final verification.** Repository precommit passed with 7,191 tests and
24 subtests. The 50 skips covered platform, file-link privilege and optional
dependencies. A prior run observed a fourth replace attempt in the Windows
lock test. All ten serialization checks passed in isolation and the full
rerun passed unchanged. Ruff, compilation, Windows and Darwin type checks,
repository audits and verification configuration passed. Visible Windows
checks passed 28 design cases, 55 timing cases, four repeats at 125% and
18 probe cases. The four foreground-dependent probe cases required a
foreground test runner. A six-visit repeat verified the final soak logger,
including Escape and a clean relaunch.

**Rollback and qualification limits.** Close Studio between visits. Keep
the candidate project root, versions and results together. Use a clean
checkout of `2240a9b` with a separate copy of the earlier project and its
own profile. Recheck its fingerprints before launching. That version rejects
the combined study. To return to the pre-style version `051b013`, use the
original pre-style copy. Rehearsal confirmed that version loads the original
and rejects the new style field. Never strip fields or replace a study in
place. No fallback occurs during a visit.

The source trial is suitable for researcher review. Keep 6.2 and physical
6.3 open for a second display with different scaling, monitor selection,
the approved packaged build, optical onset and a synchronized EEG receiver.
The earlier primary-display fullscreen evidence above is separate from
the mixed diagnostic. Darwin type checks do not qualify native macOS
playback. Phase 5.2 still requires a second physical workstation.

### Existing participant screens, December 20

The [Windows migration checks](../completed/participant-exact-layout-migration.md)
cover older Masking and Cognitive Load layouts, participant input, saved project
and schedule parity, and the wider study sweep. The installed and physical
acceptance items above remain open.
