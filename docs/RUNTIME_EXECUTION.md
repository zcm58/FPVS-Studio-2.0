# Runtime Execution

Opt-in completed-session reporting uses explicit launch/terminal/commit proof above
the engine seam, after local research commits and before derived workbooks. Test/Pilot
and reserved IDs `0`/`00` stay local; sharing metadata stays outside compiled contracts.
See [Data sharing](DATA_SHARING.md) for capture/recovery, privacy and delivery ownership.

Phase 4 introduces the first real execution path from `SessionPlan` to PsychoPy.

## Runtime task routes

| Task and contract | Source owner | Regression coverage |
| --- | --- | --- |
| [Bench timing validation](#bench-timing-validation) | [Isolated launch](../src/fpvs_studio/runtime/timing_bench.py) · [Offline analysis](../src/fpvs_studio/tools/timing_analysis.py) | [Optical commands](../tests/unit/test_optical_marker.py) · [Isolation and coverage](../tests/unit/test_timing_analysis.py) · [BioSemi](../tests/unit/test_biosemi.py) |
| [Measure playback cadence](#playback-cadence-reporting) and export it per run | [Flip-time calculation](../src/fpvs_studio/engines/psychopy_timing.py) · [Session export](../src/fpvs_studio/runtime/session_export.py) | [Complete and incomplete flip timing](../tests/unit/test_psychopy_engine.py) · [Full and compact exports, legacy history](../tests/unit/test_runtime_launcher_export.py) |
| [Recover an interrupted condition](#interrupted-condition-recovery) | [Checkpoints, continuation and rerun logic](../src/fpvs_studio/runtime/condition_recovery.py) | [Interrupted vs. completed runs, locks and acknowledgements](../tests/unit/test_condition_recovery.py) |
| [Export the completed study to Toolbox](PROJECT_CONFIG.md#whole-study-handoff) | [Session acquisition evidence](../src/fpvs_studio/runtime/acquisition_evidence.py) · [Study handoff writer](../src/fpvs_studio/runtime/study_handoff.py) | [Multiple visits, historical sessions and missing evidence](../tests/unit/test_whole_study_handoff.py) |

## Ownership split

- core compiles neutral contracts
  - `ProjectFile`
  - `RunSpec`
  - `SessionPlan`
  - execution-result models in `core.execution`
- runtime owns execution orchestration
  - preflight
  - session flow
  - trigger backend wiring
  - fixation-response scoring
  - export writers
- engines own rendering/presentation
  - window lifecycle
  - text screens
  - frame-accurate playback
  - keyboard polling

## Rating branches

Greater-than and less-than rules use the selected rating's numeric scale
value, including its minimum and tick spacing. Equality and membership
rules continue to use selection IDs. The last valid answer supplies both
representations, so a threshold and an ID check can refer to the same
response. Earlier builds missed numeric jumps on ratings. Check these
routes before resuming a study that used such a rule. Historical records
are unchanged.

## Session flow

Windows Studio passes a per-visit engine factory to `launch_session`. The
engine ID must match the requested engine. The factory holds an independent
copy of the project layouts. It is never serialized into a plan, launch
settings or export. The [presentation boundary](ENGINE_INTERFACE.md#windows-studio-participant-pages)
changes where task input is collected. Runtime still resolves each step,
validates responses, scores, branches and checkpoints exactly once. Direct
callers without a factory use the engine registry.

The runtime worker drives sessions as follows.

```text
SessionPlan
  -> preflight every RunSpec
  -> read the selected platform-native display mode and verify PsychoPy frame stability once
  -> compare the approved exact mode to every compiled refresh target
  -> create trigger backend
  -> engine.open_session(...)
  -> verify active fullscreen resolution against the configured intended display
  -> if fixation accuracy and the participant tutorial are enabled:
       -> run configured practice before the first condition-start screen
  -> for each SessionEntry in order:
       -> execute compiled pre-condition task modules, if any
       -> engine.show_transition_screen(..., continue_key="space")
       -> engine.run_condition(RunSpec, ...)
            -> estimate condition memory and evaluate the pre-upload RAM/DXGI gate
            -> create, prime, and GPU-synchronize exactly one condition cache
            -> evaluate the post-upload RAM/DXGI gate
            -> complete technical warmup, using its final configured frames for the
               fixation-only lead-in
            -> reset input and run-relative timing
            -> optionally emit an AB condition marker on neutral frame -1
            -> present stream frame zero and its compiled marker together
            -> end the last compiled frame with a neutral, trigger-free offset flip
            -> release the condition cache before returning
       -> execute compiled post-condition task modules, if any
       -> if this completed a non-final block:
            -> engine.show_block_break_screen(...)
       -> runtime scores fixation responses
       -> when fixation accuracy task is enabled:
            -> engine.show_condition_feedback_screen(...)
       -> runtime writes per-run artifacts when full export mode is enabled
  -> engine.show_completion_screen(...)
  -> engine.close_session()
  -> runtime writes session artifacts when full export mode is enabled
  -> runtime appends logs/session_condition_history.csv
  -> runtime retains eligible completed recording receipts after research commit
  -> runtime regenerates logs/participant_summary.xlsx (participant results workbook)
```

The engine never receives `ProjectFile`. It only receives one compiled
`RunSpec`, the project root for asset resolution, and runtime-only launch
options.

Masking entries use authored task modules for introductions and completion.
A [mixed visit](#mixed-session-flow) keeps the individual start gates for ordinary
conditions. Runtime skips generic block breaks and the extra completion page
when the plan sets `authored_task_flow`.

Modular task clocks are separate from the FPVS clock. Runtime expands module repeats
outside step repeats, renders questionnaire questions one at a time, evaluates bounded
branch rules, validates raw engine input, applies authored retry policies, and records
module repetition, step repetition, and attempt indices separately. A required timeout
or invalid response ends the task flow after its configured attempts. Model validation
and session preflight reject no-duplicate repeat plans unless their fixed required
selection count can be satisfied from distinct choice-grid, questionnaire-option, or
rating-tick pools across every module and step repetition; runtime repeats this check
before rendering as a defense against unvalidated compiled copies.

For a repeated grid with repeat choices disabled, only accepted choices leave
the pool. Feedback between repetitions does not reset it. Each new occurrence
of the module starts with the full pool. Participant input ignores a blocked
choice. If a renderer still submits a previously used ID or repeats an ID
within one submission, the journal retains that invalid attempt with no
correctness or score. The authored invalid-response retry limit still applies.

An abort during a pre-task or the transition that follows it creates a
start-aborted run result containing every response collected so far. A post-task
abort keeps the completed FPVS run and records the separate task-flow abort
stage before ending the session.

Numeric-response step alignment uses core's `numeric_step_aligned`
in both runtime acceptance and engine input validation, preserving integer precision
and the existing fractional-step tolerance.

Task assets are preflighted as contained project-relative paths before participant
screens open. Routine preflight checks existence; deep preflight also decodes task
images. The selected engine must advertise the neutral modular-task rendering seam.
Task fonts are not project assets: runtime carries the authored Arial or Open Sans enum
from `TaskStepSpec` into every `ResolvedTaskStep`. Missing font values from compatible
project data resolve to Arial; Open Sans is supplied by FPVS Studio rather than a
machine-local font installation.

Default launch settings require connected-display refresh verification. Preflight first
asks a runtime-owned platform adapter for the selected display's configured
native mode, then asks the engine for one fullscreen observation per session.
That observation covers every entry in the compiled plan. It expires with the
launch. A fresh launch or recovery checks the selected display again. Creating
a playback window runs no additional refresh measurement. Per-condition warmup,
flip recording and cadence checks still run on the compiled schedule. Windows
uses `QueryDisplayConfig`. The native fraction `60000/1001` maps to `59.94 Hz`.
An exact fixed mode near 60.02 Hz is supported. For a progressive, unscaled Windows
signal with complete mode data, a desktop mode of `60/1` also maps to 60.02 Hz when
the configured pixel clock divided by total pixels per frame is within 0.001 Hz of
60.02 Hz. The same dual-reported mode remains compatible with compiled 60 Hz projects.
Refresh verification logs the nominal rate, configured signal rate when available,
and PsychoPy probe result. Use the exported playback cadence to evaluate observed
timing over the full condition.
KDE Linux uses `kscreen-doctor --json` to select the enabled priority output, resolve
its current mode, and read its VRR policy. Linux X11 uses the active primary XRandR
mode. Floating Linux mode metadata maps to the nearest approved FPVS rate only within
the existing measurement tolerance. PsychoPy validates stable delivery and material
agreement on both platforms; it does not replace the native query. Missing or ambiguous
native modes, unsupported Wayland compositors, Windows Dynamic Refresh Rate, KDE
Adaptive Sync/VRR, unstable observation, or a mode-versus-compiled mismatch block
launch. Native queries are read-only and do not alter display settings. This check is
independent of the Setup Wizard's one-click detection, so Home and Run cannot bypass
it, and verification does not modify the compiled frame schedule.

Windows/Mac launch selection carries a transient `LaunchSettings.display_device_name`
outside project, RunSpec and SessionPlan formats. Windows uses the GDI device name;
Mac uses `macos:<CGDisplayID>`. Native enumeration records the operating system's
primary flag and pixel dimensions without requiring a fixed refresh rate, so a
variable-refresh primary does not prevent choosing a fixed-rate external display.
Mac omits mirrored secondary outputs. Without a choice, the native primary is used
even when it is not Pyglet screen zero. The engine maps the identity to its current
Pyglet screen before probe and session window creation. Disconnected, missing or
ambiguous selections block playback without a screen-zero fallback. Windows' legacy
index API remains available; Mac's numeric index zero retains its primary-display
meaning while alternate displays use native identity. The selected device is carried
through refresh verification and Mac probe IPC. Selection itself does not modify
compiled timing or calibration.

On Windows the picker joins monitor geometry to the current active paths by GDI
name. Those labels are advisory. A new native query for the chosen output and
a single PsychoPy measurement must agree within 0.5% at verified launch.
A 100 Hz output is supported alongside a 240 Hz primary. A 240 Hz probe result
or a 240 Hz compiled target on that 100 Hz output blocks the launch.
Preflight returns its verification to the launcher. For Windows PsychoPy it
pins the resolved name, including an implicit primary, and the native mode
snapshot in transient runtime options. The engine checks the actual window's
monitor before and after measuring and when opening a playback window. It
compares the current native mode at playback opening with the preflight snapshot.
These checks perform no additional frame measurements and run outside timed
sequences. A moved window or changed mode requires a fresh launch.

The Windows GUI can separately request a refresh-rate recommendation. The runtime
adapter compares the selected display's exact fixed 60 Hz mode with progressive
modes the driver offers at the same resolution and color depth. It returns higher
nominal rates for guidance. The adapter makes no display or timing changes.

macOS source queries the selected display through CoreGraphics and matches its ID
to AppKit's fixed refresh intervals. Unknown or variable intervals (Adaptive Sync/
ProMotion) fail explicitly; a zero CoreGraphics rate is usable only with a proven
fixed native interval. The fullscreen engine still verifies delivery. Local Test/Pilot
compiles a deep project copy using confirmed local physical calibration and backing
pixels, then runs the existing runtime on a child process's main thread. Before either
Home or Run compiles, a detected resolution mismatch requires explicit acceptance.
Accepting updates the project's target pixel width/height through its existing save
owner in the launch worker; a failed save blocks launch. Physical width, viewing
distance and refresh from the local dialog remain test-only. Cancel saves nothing.
Retina
framebuffer size must match that calibration before resource upload. Mac presentation
uses a borderless desktop-sized window, avoiding Pyglet's exclusive display capture
and shielding-level window. The requested fullscreen/selected-display policy remains
mandatory; this is a Mac implementation adapter, not an optional smaller test window.
App-scoped Cocoa presentation options hide the Dock/menu bar while active and restore
previous options on close/failure, without disabling application switching or quit.
After native backing storage is realized, the Mac adapter normalizes PsychoPy's
coordinate flag so `pix` means one backing pixel. The backing framebuffer, viewport
and native content scale remain intact; no authored positions or schedules are scaled.
Before the first flip, the Mac engine confirms the actual NSWindow display identity
and backing pixels. If mixed display scaling left PsychoPy's cached dimensions stale,
its existing nonexclusive resize path refreshes backing metadata, viewport and scissor;
a remaining mismatch fails explicitly before stimuli are presented.
Mac launch guards
reject production, trigger output, windowed/unverified playback and invalid display identities
before creating engines or acquisition services. Test/Pilot does not qualify EEG or
physical timing; native GUI acceptance is tracked in [Mac support](MACOS_SUPPORT.md).

Mac Setup detection and automatic preflight use the same refresh-only child, with a
20-second parent deadline covering imports, window creation, measurement and
window cleanup. A stalled or canceled probe is killed and reaped, then its private
transport is removed; no rate is accepted and preflight cannot start playback.
Setup's Cancel action and application shutdown signal cancellation without waiting
on the GUI thread. This deadline applies only to the disposable probe, not an active
experiment session or its result finalization. Both Mac probe and playback windows additionally
bound PsychoPy's DisplayLink callback polling to one second per flip; a missing
callback raises an explicit error and closes the window rather than bypassing sync.
This does not interrupt a blocked native driver call or qualify physical timing.

Mac Test/Pilot explicitly selects PsychoPy's `event` keyboard backend before opening
the window. It consumes foreground-window input instead of a global PTB HID queue
that requires macOS Input Monitoring permission. The active backend is recorded in
existing runtime metadata; this is not acquisition-qualified keyboard timing.
The engine's [Mac input adapter](ENGINE_INTERFACE.md#boundary-rules) normalizes legacy
event key names per device while retaining foreground muting and response filtering.
Windows keeps its default keyboard selection and dispatcher. Mac children write bounded, redacted
local support logs identifying operation, window/input readiness and failure locations;
they do not create separate automatic crash-report sessions or log participant payloads.

Preflight validates the compiled stimulus payload before playback. Routine participant
launches require image events to reference existing project-relative files, while full
image decoding is reserved for preprocessing/manual deep preflight and engine stimulus
preparation. Word events require non-empty text and do not require filesystem assets.
Unknown modalities, missing payload fields, missing image files, or reused stimulus ids
with conflicting payloads fail before launch instead of falling back to image behavior.
Sinusoidal contrast runs require image events and a full-cycle draw schedule.
The selected display background defines the trough. The engine chooses the drawing
operation before playback. Timing, event positions and fixation remain unchanged.
See [the engine contract](ENGINE_INTERFACE.md) for the blending rule.

Attentional-Blink runs use the native character-stream contract. Preflight checks
its exact frame grid, target onsets and markers. Retired within-slot image-pair
RunSpecs are rejected before asset/display checks, and the direct engine entry point
also rejects them before opening a window. Historical records remain decodable.

## Bench timing validation

`launch_timing_session` accepts an explicit transient pattern for full-screen
Windows PsychoPy image sessions. The normal launch entry points reject bench
parameters. Photodiode Test defaults to a temporary Test Mode override.
Real output requires a new opt-in and operator confirmation. Apply the
selected transport's existing preflight and Test/Pilot suppression. Leave the compiled frame schedule, trigger events, randomization
and fixation intact. Render the independent command on the existing flip.
The experiment supplies assets. Acquisition evidence and forced detailed
exports use the isolated application data folder without visit reservation,
study results, sharing or Toolbox handoff.

The [operator protocol and analysis contract](TIMING_VALIDATION.md) describe
the versioned sidecar, per-frame commands and post-playback QC. Offline
association reads raw BioSemi Status or synchronized digital, analog or
packed CSV samples independently of the Unicorn report. The desktop
level check has no timed-playback or recording backend.
Keep the host, receiver and optical evidence distinct.

## Display timing diagnostics

The [Windows Diagnostics command](GUI_WORKFLOW.md#display-timing-diagnostics)
uses `runtime/display_diagnostics.py` to match the selected Windows output
and exact mode before and after an independent fullscreen sample. It does
not call the session launcher, approve a refresh mode or change launch policy.
No diagnostic samples are collected in a visit.

The engine targets half a second of neutral warm-up (10–300 flips), followed
by a baseline flip and four seconds of intervals (30–2,400). It checks a
12-second deadline between flips. The host timestamps must be finite and
strictly increasing. For N intervals spanning T seconds, observed Hz is N/T.
Expected milliseconds per refresh are 1,000 divided by the nominal Windows
rational Hz. The configured signal rate is a separate measurement in the CSV.

- Jitter is the population standard deviation of intervals. Drift at interval
  i is elapsed time minus i expected periods. Positive drift means behind.
- Short intervals are below half a period. Late intervals exceed 1.5 periods.
  A late interval contributes its nearest whole period count minus one to
  the estimated misses. Late intervals and missed refreshes can differ.
  Exact half-period ties in that estimate round up. At a classification
  boundary Studio allows for floating-point subtraction of timestamps,
  capped at one nanosecond. The exported intervals, drift and jitter retain
  their measured values. Launch checks and playback timing are unchanged.
- Stable requires no short or late intervals, jitter at most 0.5 ms, final
  drift within one period and an observed rate within the launch comparison
  tolerance of 0.5%. These are diagnostic thresholds for the complete sample.
- Consistent VSync also requires the blanking and sync requests and an observed
  WGL swap interval of one. Unknown driver evidence stays unconfirmed.
  These are host observations. A steady blank screen cannot qualify loaded
  stimulus performance, physical onset, panel scanout or EEG timing.

Windows [display path flags](https://learn.microsoft.com/windows/win32/api/wingdi/ns-wingdi-displayconfig_path_info)
report DRR. Older queries without virtual refresh awareness leave its status
unknown. `runtime/windows_adaptive_sync.py` optionally reads 64-bit system
drivers by display identity. [NVIDIA NVAPI](https://github.com/NVIDIA/nvapi/blob/main/nvapi.h)
reports the Adaptive Sync disable flag. [AMD ADL](https://gpuopen-librariesandsdks.github.io/adl/display_8h.html)
reports configured FreeSync use cases on a uniquely connected and mapped
output. Missing APIs, ambiguous mappings or failed reads give no assurance.
Neither setting proves active variable refresh. No display setting is written.

The optional UTF-8 CSV contains mode and host evidence, thresholds and one
row per interval after the baseline. It excludes warm-up, absolute flip clocks,
study data and participant identity. Publication uses a flushed sibling file
and atomic replacement. No check or export result is added to visit evidence.

## PsychoPy engine

The PsychoPy implementation:

- keeps imports lazy inside `psychopy_engine.py`
- measures actual refresh with a temporary fullscreen `visual.Window` and
  `getActualFrameRate(...)`, then closes that probe window before session playback opens
- opens one playback `visual.Window` per launched session, with `checkTiming=False`
  on both probe and playback constructors so only preflight measures refresh
- reuses that window across all runs in the `SessionPlan`
- opens launched playback on the selected Windows/Mac display, defaulting to the
  native primary; Mac retains nonexclusive desktop-sized playback and Linux its
  existing primary/default policy
- supplies the selected Pyglet screen's native pixel dimensions to both fullscreen
  window constructors instead of inheriting PsychoPy's `800x600` default request;
  detection failure is warning-only because PsychoPy still resolves the actual size
- reports the active window resolution so runtime can block configured visual-angle
  playback when the current display resolution differs from the intended test resolution
- shows manual Continue condition-start screens and one final `All done!` / participant-
  thanks screen after every condition has completed; transition headings always use
  generic `Condition X of Y` numbers while authored condition names stay in runtime
  artifacts
- runs participant tutorial attempts, with optional FPVS condition images behind fixation
- shows a dedicated manual inter-block break screen between non-final blocks
- renders runtime-resolved modular instruction, study, image/text choice-grid,
  questionnaire, raw-key, and fixed-duration feedback screens outside FPVS timing
- applies each task step's Arial or Open Sans choice to every modular-task text surface,
  including headings, prompts, item/option labels, editable response text, validation,
  submit controls, and footers; bundled Open Sans is registered for both PsychoPy text
  renderers before use
- honors exact calibrated geometry or runtime-created responsive grids and resolves
  task images through the contained project-path helper before creating stimuli
- starts each task response clock and clears carried keyboard events on the first task
  flip; mouse responses return stable item ids, coordinates, button, and reaction time
- ignores all non-Escape keys on fixed-duration feedback screens so authored durations
  cannot be skipped
- preloads each condition's unique image or word render variants before playback,
  explicitly primes both fixation colors, waits for queued GPU work once, and releases
  condition-local resources before the next condition
- deletes condition-owned textures, masks, PBOs, and legacy display lists, then waits on
  a post-delete `glFinish()` before the next condition may prepare its cache
- verifies production graphics readiness before and after upload using renderer strings,
  conservative unique-image estimates, Windows DXGI budgets, and physical-RAM headroom;
  software renderers and measured insufficient memory block frame zero, while missing or
  ambiguous telemetry proceeds with an exported `unverified` warning
- records readiness, renderer, memory/headroom, synchronization, and cleanup diagnostics
  in `RuntimeMetadata`
- prepares every unique resolved render identity before playback, including runtime
  mirrors/rotation, word height/color/position, and native rectangular image geometry
- performs `cover` cropping centrally in memory during preparation without creating
  derived files
- renders the selected fixation layout in its default color for the exact pre-stream lead-in
  frame count. When enabled, one fixation marker is submitted on the first visible flip
  of that phase. The engine resets the run clock before stream frame zero. The fixation
  marker records its negative frame offset and leaves the stream-clock timestamp empty.
- compiles stimulus/fixation draw calls and trigger/onset lookup before frame zero, then
  executes that immutable frame plan without per-frame result-model construction
- derives the core-defined sinusoidal contrast samples once from the compiled frame
  count, then applies them through preselected image operations; 4, 5, 6, and other
  base rates use their resolved cycle lengths without a nominal-frequency lookup
- selects a prepared cross or set of edge rectangles for each compiled `FixationEvent`
  window. Every part of a simultaneous change shares a flip and the existing marker schedule
- when compiled `fixation.show_cross` is false, creates and draws no fixation stimuli,
  including cache priming, lead-in and terminal offset; any lead-in duration remains
  a blank interval, and stimulus/target/trigger timing is unchanged
- polls response keys and escape
- treats only PsychoPy's PTB and ioHub keyboard backends as timestamp-capable; for those
  backends, it converts each returned flip timestamp into the keyboard clock's time base
  so RT does not depend on the later frame in which a buffered key is retrieved
- discards key timestamps from PsychoPy's `event` backend (and unknown backends) and uses
  frame scoring for the whole condition instead of presenting those values as hardware
  timestamps
- performs one neutral, trigger-free terminal flip and records one duration for every
  completed compiled frame, including the final continuous image or 50%-blank interval
- records frame intervals and runtime metadata; validated execution models and timing QC
  are materialized after playback rather than in the frame loop
- summarizes [playback cadence](#playback-cadence-reporting) from complete measured
  flip timing, separately from single-frame timing misses
- treats strict timing misses as post-run quality-control flags instead of aborting
  playback; `RuntimeMetadata` records `timing_qc_strict_violation`,
  `timing_qc_strict_violation_reason`, `timing_qc_first_bad_phase`,
  `timing_qc_first_bad_frame_index`, and `timing_qc_max_interval_s` for later review

## Trigger behavior

[Trigger Tester](GUI_WORKFLOW.md#trigger-tester) checks temporary port selections
and uses the transport adapters for operator-selected digits. Normal acquisition
uses saved recording settings. Digit `0` is a manual idle write.

- runtime passes a logged trigger backend through the engine seam
- when serial output is enabled, runtime opens the configured serial port before the
  engine session starts so wrong, missing, busy, or unavailable COM ports fail before
  the participant-facing launch flow begins
- engine observes compiled `TriggerEvent` entries during playback
- the PsychoPy engine uses flip-locked scheduling with `window.callOnFlip(...)`, tying
  marker-write callbacks to the flip that presents the compiled frame
- trigger payloads are validated before playback; the flip callback reads the run clock,
  performs the synchronous prepared hardware write, and appends a primitive log entry.
  Validated `TriggerRecord` construction is deferred until runtime requests records.
- trigger writes are the only experiment callbacks registered on timed image-onset
  flips; secondary fixation timing uses the returned flip timestamp instead
- trigger attempts are recorded with frame/time metadata, backend name, status, and
  failure message when applicable; exported trigger `time_s` values are run-playback
  times and do not include timing warmup frames
- opt-in native AB `distractor_trigger_code` marks every distractor, including the
  first character and omitted-T2 replacements. Its condition marker is emitted on
  one neutral flip at frame `-1`, after warmup and before stream frame zero. Trigger
  records and acquisition evidence retain `-1`; their continuous clock starts
  before that marker, so stream trigger times include this one-frame lead-in.
  Character-onset measurements remain relative to the first stream flip. The marker
  flip is separate from warmup and excluded from the nine-second stimulus duration;
  a write failure aborts before the stream. Legacy marker timing is unchanged.
- BioSemi's project serial port defaults to `COM3`. Condition starts use the configured
  condition code, and oddball onsets use project trigger code `55`
- for standard FPVS image conditions in **Every image** mode, the compiled
  schedule also has one base-image marker per subsequent base image. The first
  image still sends the condition start code. Recording preflight validates
  that codes identify distinct roles across the session and applies the selected
  hardware's existing pulse-gap checks to the denser schedule. The flip callback
  sends the single marker already compiled for the frame.
- the `oddball_onset` marker code defaults to `55`; a nonstandard oddball marker code
  is only valid when the project or `.fpvsconfig` explicitly records
  `allow_nonstandard_oddball_trigger_code=true` in response to user direction
- Session preflight and the runtime worker check the frozen marker assignments
  across runs before opening the trigger backend. Repeats of the same condition
  and automatic catches sampled from different sources are allowed. Conflicting
  starts, a start that disagrees with the compiled code, or a code used for
  different event roles stop launch. For ordinary FPVS, verify the compiled
  cycle count, frequency, stimulus roles and onset frames. The same marker
  role must keep its code across repetitions of a condition. Validation adds
  no work to frame callbacks.
- normal GUI launches resolve an explicit project recording selection before the
  injected computer default. With BioSemi selected, serial output remains enabled regardless of legacy
  project `triggers.enabled` or `triggers.backend` values; the project port and baudrate
  remain in use. Unicorn selects a separate loopback UDP endpoint and never inherits COM3
- runtime launch settings default to serial output. Explicit boolean
  `experiment_test_mode=true` or `pilot_mode=true` always selects null output, including
  when serial is enabled or Unicorn is selected. Outside those modes, disabling serial
  without selecting an external transport is an error. Open/write errors never select null
- serial-port execution writes single-byte marker codes to the configured COM port and
  baudrate

Unset, null, blank and whitespace-only port settings resolve to `COM3`; explicit
nonempty ports are preserved. This also repairs the empty port stored by early
Library bundles without requiring those projects to be reimported. The shared
serial adapter owns resolution, and launch options record the resolved port.
The logged wrapper requires an explicit backend and a matching backend name;
omitting a backend cannot silently construct null output. The PsychoPy playback
entry point also rejects a missing backend before opening its session.
The shared backend contract defaults `emits_external_markers` to the legacy
`emits_hardware_triggers` capability. Serial reports both; Unicorn reports external
marker output without claiming direct hardware output. Logging wrappers preserve the
capability and the distinct `serial`, `brainproducts_triggerbox`, `unicorn_udp`, or
`null` transport identity.
Playback independently rejects a log-only backend unless an explicit boolean test or
pilot flag is true, including callers that bypass runtime's factory. Preflight and
playback also reject an empty trigger schedule instead of silently running without markers.
Preflight and the worker check the display duty cycle and each stimulus's on/off frames
against the compiled mode before connecting. A correct marker cadence alone cannot
establish how long each image or word is shown.

Project trigger settings such as COM port, baudrate, pulse width, reset code, and reset
delay are mapped into runtime-only launch options. They are not stored in `RunSpec` or
`SessionPlan`. The BioSemi serial backend writes exactly one byte per normal event with
`bytes([code])`, where event codes are `1` through `255`. Code `0` is reserved for
manual reset, and manual reset is disabled by default because the BioSemi USB Trigger
Interface auto-resets markers.

Studio reserves two session-level codes on every recording transport. The
standard oddball remains 55. A linked continuation sends **59** once after
display verification, before participant activity. An orderly early stop
sends **58** once after playback yields control, including a stop on a
navigation screen. A second interrupted visit can therefore have both, in
that order. Ordinary starts, normal completion and standalone rerun starts
have no boundary marker. Test and Pilot produce neither marker.

Session writes drain pending output outside stimulus presentation. They do
not add frames, change the compiled schedule or consume run trigger indices.
The acquisition receipt records local attempts separately from the per-run
trigger log. Treat a send error as a recording failure. Do not retry a
failed pulse or infer a stop from the last oddball. Process death, power
loss and disconnected hardware can leave no recorded boundary. Verify the
two codes and intervening idle state in a saved lab recording.

Configured serial failures do not silently fall back to null output. Missing `pyserial`,
COM open failures, and write failures surface as runtime errors before or during
playback depending on when they are discovered. A marker is recorded as `sent` only after
the backend write path succeeds; disabled/null output records `skipped_disabled`, and
backend send failures record `error` before the run/session is aborted and exported.
The pre-run COM-port open check verifies OS-level serial availability; it does not prove
that downstream EEG/status-channel cabling is physically correct.

BioSemi setup and launch share `triggers/biosemi_errors.py`, using the neutral
`triggers/serial_errors.py` classifier also used by TriggerBox. Native and serialized
Windows/POSIX reasons retain the observed operation; raw diagnostics stay in Show
Details, logs and interrupted recording evidence. Access denial does not identify
the owning application or establish a missing driver. Cancelled access checks still
log a failed close even when their dialog has already closed.

| Observed BioSemi failure | Recovery shown |
| --- | --- |
| Port occupied/access denied | Fully exit serial test tools or other Studio instances using that port; stopping a test can leave it occupied |
| Port missing | Reconnect the USB Trigger Interface and check its current COM number in Device Manager |
| Serial settings rejected | Check the selected interface port and settings; the standard BioSemi interface uses 115200 baud |
| USB communication failure/timeout | Reconnect the USB Trigger Interface and check Device Manager |
| Studio serial support unavailable | Repair/reinstall Studio; this is separate from the device driver |
| Port-check/refresh worker cannot start | Restart Studio; no port operation ran, so this is not a USB diagnosis |
| Marker/reset write failure or incomplete write | Stop, reconnect and review saved EEG markers; do not resend the failed marker automatically |
| Port close or unconfirmed native cancellation | Restart Studio before reuse; preserve the connection or pending native storage rather than report a clean close |

On Windows, BioSemi uses the existing native completion helper to retain one pending
write and its byte buffer. A subsequent marker first polls without waiting; an
unfinished previous write aborts instead of reusing its storage or queuing a marker.
The condition boundary and close drain the final write outside presentation with a
bounded deadline. Deferred failures abort before post-tasks, feedback or completion;
close requests cancellation only when needed. Unconfirmed cancellation
retains native storage until process exit. Successful submission or completion still
does not prove electrical timing or EEG receipt. No implicit zero byte or reset
worker is added to BioSemi's auto-reset interface.
If a deferred marker failure appears on the next send or during abort cleanup,
runtime corrects that original attempt's evidence while preserving any distinct
unsent attempt. Repeated marker codes do not determine which record is updated.
Per-run trigger exports are refreshed through the existing writers after a late
completion failure, including when the task journal cannot be reconciled. If that
refresh fails, the original experiment error remains primary and acquisition
evidence records the export failure; existing output paths and formats are unchanged.

The BioSemi **USB Trigger Interface** on the stimulus PC is separate from the EEG
**USB Receiver** and its driver on the recording PC. Windows normally recognizes the
trigger interface automatically; if it does not, follow its own vendor driver/setup
instructions rather than installing TriggerBox or EEG-receiver drivers. Keep ActiView
acquiring and saving EEG while fully exiting other tools that own the trigger COM
port. Check the interface-to-receiver cable and ActiView's trigger/status display and
saved markers separately from Check Port. ActiView can assign low-eight-bit marker
codes to Pause save control, so review that configuration if saving unexpectedly
pauses; a successful serial write cannot establish recording state. See BioSemi's
[interface instructions](https://www.biosemi.com/faq/USB%20Trigger%20interface%20cable.htm),
[receiver installation](https://www.biosemi.com/faq/install_USB.htm) and
[trigger handling](https://www.biosemi.com/faq/trigger_signals.htm).

### Net Amps 400 wired DIN output

Select **EGI Net Amps 400 (wired DIN)** for a compatible Windows
parallel data port and a lab-verified cable to the amplifier's digital inputs.
Enter the actual I/O address and the pulse width qualified for that setup.
Studio emits the compiled condition-start and oddball bytes (1–255) on their
scheduled flips and returns the data lines to zero after each pulse. The required
low interval equals the configured pulse width. Preflight rejects schedules with
spacing less than or equal to twice that width. During playback a busy output or
failed write/reset is an error, including when the next event repeats the same
code. Each per-run trigger log identifies the transport as `egi_din`.

For a recorded comparison, enable **detailed run folders** before launching.
Start and save the recording in Net Station. Use the Toolbox MFF diagnostic
with the selected run's `runspec.json`, `trigger_log.csv`, DIN track and
lab-verified code map. The [execution plan](exec-plans/active/egi-din-markers.md)
records the software checks and the hardware and optical timing checks still due.

### ANT Neuro eego mylab wired TTL output

Use the mylab's documented eight-bit TTL input, an appropriate ANT DB25 trigger
adapter for the specific amplifier, and a Windows stimulus PC with a native
parallel data port. Select **ANT Neuro eego mylab (8-bit wired TTL)**. Enter the
actual port address, eego Recorder sampling rate, and high pulse width. The
output sends one byte (1–255) on the scheduled flip and writes zero for idle.
On the documented EE-22x input, rising edges set the bits of the recorded code.
The low interval equals the configured high width, including between identical
markers. ANT recommends two to three sample periods in each state. Studio uses
three as its minimum, rounded up to whole milliseconds. At 512 Hz the minimum
is 6 ms high and 6 ms low. Schedule preflight requires more than the sum of the
two intervals between successive markers. Driver and pulse errors abort emission
and appear in the run log under `ant_mylab_ttl`.

eego Recorder owns acquisition and saves the native CNT. Enable detailed Studio
run folders for comparison with the saved CNT. Electrical compatibility, the
correct DB25 adapter and bit ordering require confirmation on the actual setup.
Physical receipt and latency against a photodiode remain unmeasured.
[ANT mylab specifications](https://www.ant-neuro.com/products/eego-mylab)
· [ANT trigger guidance](https://academy.ant-neuro.com/blog/application-notes-2/using-stimulus-presentation-packages-with-your-eegotm-system-25)
· [EE-22x manual, section 2.3](https://academy.ant-neuro.com/web/content/43636?download=true&unique=e22eaaa36decad62beea35309bb41cb67effcdbe)

### actiCHamp parallel-port output

Settings > Recording includes **Brain Products / BrainVision (Parallel port)** for
actiCHamp and actiCHamp Plus. This is an alternative to the USB TriggerBox route for
a stimulus PC with a compatible native or expansion-card LPT interface and the correct
amplifier trigger cable. A printer-style USB adapter is not assumed compatible.
The amplifier's trigger input is an eight-bit TTL input; configure Recorder's eight
bits as high-active Stimulus inputs, as for TriggerBox.

Select the explicit I/O address in Recording Setup, enter the sampling rate actually
configured in Recorder and choose a pulse width satisfying the existing actiCHamp
minimum table. Addresses are integers from 1 to 65535, displayed/entered as hexadecimal.
No default address is inferred. Detect reads Windows PnP device and I/O-resource
metadata on the app-owned worker, without opening an output driver or writing any
markers. Missing or ambiguous resources require manual address entry; multiple ports
require selection. A listed LPT device does not identify its attached amplifier.

Windows must already have a compatible InpOut32/InpOutx64 kernel driver installed and
running, with access granted to the Studio process. The adapter opens its existing
device and submits checked byte-write requests directly. Studio does not load the
vendor DLL, install/start a driver, elevate privileges or change Windows security
settings. This avoids the vendor DLL's automatic driver installation and its void
write API. No driver binary is bundled. Driver compatibility with the target Windows
configuration must be established locally. See the [vendor project and source](https://www.highrez.co.uk/downloads/inpout32/).

The `brainproducts_parallel` backend sends codes 1–255 synchronously at the existing
flip callback, returns to zero through a connection-owned worker, requires a complete
low interval and rejects overlaps without sleeping or queueing. The worker measures
the pulse and low interval with the high-resolution performance counter. It waits
for the reset deadline with a high-resolution Windows sleep outside the flip lock.
Runtime validates scheduled spacing and drains pending pulses at condition
boundaries. Test/Pilot uses null output. Recording snapshots capture the
parallel address, actiCHamp sampling rate
and pulse width separately from serial endpoints; compiled contracts stay unchanged.
Port access or a successful write is not proof of recorded markers or physical timing.
If a normal parallel-port launch cannot open the InpOut device, its existing error
popup prompts the user to ensure the parallel-interface and compatible InpOut drivers
are installed/running and to close other apps using the port. Other recording choices
and Test/Pilot do not show this driver reminder. No driver is bundled or installed.

Manual acceptance: on the lab stimulus PC, open Recording Setup, select parallel
output and check Detect, manual entry, invalid/missing address, multiple candidates,
Cancel and close during discovery at the documented dialog sizes in both themes.
Start a separate Recorder test acquisition and verify distinct and repeated codes,
condition boundaries and reset-to-zero behavior, then measure event/display timing.
Use the correct amplifier cable and the intended sampling rate; this lab check is
separate from fake-driver unit tests. [PsychoPy's trigger-test guidance](https://psychopy.org/hardware/parallelPortInstr.html)
describes receiving-side and photodiode checks.

### BioSemi ActiveThree and Brain Products TriggerBox

Settings > Recording also offers BioSemi ActiveThree and Brain
Products TriggerBox / TriggerBox Plus. The selected identities are
`biosemi_active_three` and `brainproducts_triggerbox`; Test/Pilot always resolves
either to null output. No adapter starts or stops vendor EEG acquisition.

ActiveThree reuses the BioSemi USB Trigger Interface and existing project serial
settings: raw bytes 1–255, normally 115200 baud, 8N1, no flow control. Its effective
transport is `serial`, while snapshots preserve the ActiveThree selection. BioSemi
lists the interface for Active3, Active2.5 and Active2; its standard pulse resets
automatically after 8 ms. USB-C interfaces can have a reprogrammed pulse duration,
which Studio does not infer or change; older micro-USB interfaces use the fixed
duration. Electrode count does not change the marker protocol.
See [BioSemi compatibility](https://www.biosemi.com/faq/prices.htm) and the
[USB Trigger Interface protocol](https://www.biosemi.com/faq/USB%20Trigger%20interface%20cable.htm),
including [USB-C pulse programming](https://www.biosemi.com/faq/USB_Trigger_interface_ProgramPulseLength.htm).

Project Recording Setup exposes the shared ActiveTwo/ActiveThree serial port while
retaining `settings.triggers.serial_port` as its persisted owner and preserving the
configured baudrate. COM3 is only the unset default. Generic port metadata fills
choices without identifying or automatically selecting BioSemi hardware. An explicit
Check Port uses `triggers/serial_port_access.py` on an app-owned worker to open/close
only the selection with the same project baudrate and 8N1/no-flow settings. It sends
no marker/read bytes and calls no explicit reset/flush; requested low RTS/DTR cannot
prevent OS/driver control-line transitions. Access success does not verify identity,
wiring, EEG recording or marker receipt. Computer-default hardware preferences do
not store this project port, and runtime preflight still checks the saved selection.

Brain Products support uses USB TriggerBox rev.02 or TriggerBox Plus with the
amplifier-specific output cable. It does not connect directly to an amplifier or
control BrainVision Recorder. Install the TriggerBox software package on the stimulus
PC to install its USB serial driver and setup/testing utilities. Select the actual
COM port, fully exit Configuration/Test IO and keep those utilities closed throughout
the experiment. Pressing Stop stops cyclic test output; it does not establish that
the utility released the COM port. The installed driver remains available after they close; Studio talks
directly to the port. Keep BrainVision Recorder open and saving EEG. On Plus, set
lower-eight-bit switches to PC. Configure all
eight Recorder bits as high-active Stimulus inputs for actiCHamp/BrainAmp so codes
remain 1–255. LiveAmp requires the extension-specific mapping described below.
Windows serial ports are exclusive: the TriggerBox utility and Studio cannot own
the same COM port simultaneously. `PermissionError(13, ..., 5)` / Windows error 5
means access was denied, commonly because another program has the port open. Runtime
keeps launch blocked and explains closing Configuration/Test IO, checking access with
Detect, and retrying. It preserves the original error without asserting which process
holds the port. Selecting COM4 manually cannot release another program's handle.
`triggers/brainproducts_errors.py` shares concise connection recovery between Detect
and launch. It recognizes native and pyserial-serialized errors and keeps the raw
cause in diagnostic details. Common cases are:

| Observed failure | Recovery shown |
| --- | --- |
| Access denied or busy | Names the occupied/access-denied COM port; fully exit TriggerBox Configuration/Test IO and other apps using it, then retry; pressing Stop can leave the port occupied |
| COM port not found | Reconnect USB, check its current COM number in Device Manager; install/repair the vendor driver if absent |
| Required settings rejected | Select the actual TriggerBox port and check the vendor driver; Plus requires 2,000,000 baud |
| Device communication failure or timeout | Check USB/power, reconnect and retry |
| Port close failed | Restart Studio before retrying; retain the original error in details |
| Studio serial support missing | Repair/reinstall Studio; this is distinct from the vendor USB driver |
| Marker or reset write timed out / short write | Abort without resending; reconnect and inspect saved markers |
| Reset worker stopped or pulse/low interval overlaps | Retain existing restart/marker-review or amplifier-safe spacing guidance |

No listed port does not establish a missing driver or missing vendor application.
Discovery does not inspect installed applications or identify port-owning processes.
Likewise a process being open would not prove it owns the handle. The successful
Test IO-to-Recorder test reported for the COM4 incident supports a working driver and
downstream route, while the simultaneous Studio access denial is consistent with
exclusive port ownership. Configuration and test utilities must release it first.

Other open serial applications, including another Studio instance, can also hold the
port. Windows device-access permissions can deny opening it independently of ownership;
the error alone cannot distinguish these causes. If full exit does not resolve access,
fully exit extra Studio windows and serial tools, reconnect TriggerBox and check its current
COM number and driver in Device Manager. If it persists, restart the PC or ask IT to
check device permissions. A driver stall is possible but is not established by an
access-denied message. Original rev.02 ports may remain listed when USB is disconnected;
enumeration alone is not proof of attachment.

There is no supported priority message that evicts a COM-port owner. Windows requires
exclusive access before Studio can send anything; CPU scheduling priority does not
grant that access. Studio does not terminate other programs, forcibly close their
handles, change device permissions or reset drivers to take a port. Microsoft warns
that forced handle closure can destabilize applications or Windows. For persistent
failures, IT can inspect the actual open device handles on the affected PC; a process
list alone does not identify the port owner. See Microsoft's
[serial ownership](https://learn.microsoft.com/en-us/windows/win32/devio/communications-resource-handles),
[device access](https://learn.microsoft.com/en-us/windows-hardware/drivers/kernel/controlling-device-access),
[priority](https://learn.microsoft.com/en-us/windows/win32/procthread/scheduling-priorities)
and [Handle](https://learn.microsoft.com/en-us/sysinternals/downloads/handle) documentation,
and Brain Products' [revision guidance](https://www.brainproducts.com/support-resources/differences-between-triggerbox-plus-and-rev-02/).

Disable Recorder's Debouncing for Studio-generated markers unless its effect has
been deliberately validated: it can discard real closely spaced markers, as the
vendor [trigger guide, page 6](https://www.brainproducts.com/download/communication-with-the-trigger-port-a-beginners-guide/)
explains.
See the vendor [programming examples](https://www.brainproducts.com/download/triggerbox-programming-examples/)
and [setup diagram](https://www.brainproducts.com/download/how-to-set-up-the-triggerbox-plus/).

Timing guidance: the operator reported BrainVision staff advising a constant 1 ms
delay in this pathway during training on 2026-11-05. This is attributed training
guidance, not a supplied measurement or Studio qualification. The current
[TriggerBox Plus specifications](https://www.brainproducts.com/solutions/triggerbox/)
state USB delay <1 ms and jitter <1 ms. Neither establishes a universal fixed
display-to-EEG offset. Studio does not add, subtract or compensate a fixed 1 ms;
verify physical timing for the actual PC/display/TriggerBox/amplifier configuration.

Recording Setup automatically enumerates explicitly named TriggerBox COM ports on an
app-owned worker without opening them. Both `VirtualSerial` and `Virtual Serial`
driver-name spellings are recognized. One candidate can fill the first-time placeholder.
A saved port or manual edit is retained. Multiple candidates require selection or
manual entry during first-time setup. No match or enumeration failure leaves manual
entry available.

Pressing Detect also checks access to recognized candidates and the saved or manually selected
COM port at 2,000,000 baud / 8N1 without flow control. Generic or missing metadata
does not exclude that selection; it is labelled as identity not verified.
Other generic ports are not checked. It opens and closes each candidate without issuing probe reads,
marker writes or explicit reset/flush calls. Constructed ports are closed on
errors/cancellation, and cancellation stops between metadata records and access candidates.
Failed candidates remain visible with their access errors; success establishes port
access at that moment only. Metadata is not
connection proof: the rev.02 virtual port can remain listed when unplugged. Opening a
port does not establish TriggerBox identity or marker receipt, and an unavailable port
may belong to another application. There is no marker test in this workflow.
See the vendor's [rev.02/Plus interface comparison](https://www.brainproducts.com/support-resources/differences-between-triggerbox-plus-and-rev-02/).
The access check requests inactive RTS/DTR before opening, although the OS/driver may
change control lines during serial-port initialization. Both models use the same serial
settings, so detection never changes saved baudrate or pulse width. Runtime still
performs its separate prelaunch serial-open check.

The dedicated adapter always opens at 2,000,000 baud, 8N1, without flow control.
`brainproducts_serial_port` defaults to COM3 and must be nonblank text;
`brainproducts_pulse_width_ms` is a strict integer 1–1000, default 10 ms. It writes
zero on connect, submits the event byte in the existing flip callback,
then uses one connection-owned worker to reset to zero after the pulse. The adapter
requires a low interval of the same duration before the next event. Send never
sleeps, retries or queues events. Reset/close finish the final pulse outside timed
presentation; runtime also drains it between conditions before tasks/feedback.
Code zero is electrical idle, never a normal logged event; 255 remains a valid event.
Windows pySerial's nonblocking write can return success while OS transmission is
pending; `sent` records successful submission, not completed USB transfer or EEG
receipt. `triggers/brainproducts_windows.py` retains each native write buffer and
completion structure until Windows reports completion; another write cannot reuse
them while pending. The callback submits and checks without waiting. The owned worker
observes completion before starting the high-pulse deadline, and observes zero-reset
completion before starting the low interval. TriggerBox deadlines use Python's
high-resolution performance counter. The reset worker uses short, high-resolution
sleeps on Windows while waiting for native completion or the reset deadline. It
releases the backend lock while sleeping and checks elapsed time after waking.
The configured pulse width is a software minimum. Scheduling and transport can
lengthen the interval. When Windows reports a late event or automatic zero-reset
failure, Studio updates the original marker to error. A later flip refused because
the previous pulse is active has its own diagnostic record. Initial and final
zeros are drained outside presentation. Measure electrical pulse width and
alignment to the display on the lab hardware.

Pending-write and cancellation waits are bounded. If the driver never acknowledges
cancellation, Studio reports a restart-required cleanup failure and retains the
connection and native storage until process exit instead of freeing storage still
owned by Windows or reporting a clean close. Cleanup preserves reset, worker-stop
and port-close errors together so a primary failure cannot hide cleanup failure.

The saved optional `brainproducts_amplifier` selects `actichamp` (including Plus),
`brainamp`, or `liveamp`; `brainproducts_sampling_rate_hz` records the positive integer
EEG sampling rate configured in Recorder. Existing projects remain readable with
unset fields. Normal TriggerBox launch requires both, rejects unlisted rate/family
pairs and pulses below the vendor minimum. Test/Pilot permits unset hardware details
and sends no markers; malformed supplied details still fail validation. No amplifier
or sampling rate is inferred from a driver, COM port or display refresh rate.
`core/brainproducts.py` owns the January 2025 vendor guide's tables 1, 4 and 6.

Preflight rejects adjacent scheduled events whose gap is at most twice the pulse
width, including the optional AB condition marker at frame -1. The adapter separately
rejects overlap or insufficient actual low time rather than merging events. Choose
pulse width for the amplifier sampling rate: actiCHamp/LiveAmp needs at least 8 ms
at 250 Hz; actiCHamp at 100 Hz needs 20 ms. A shorter pulse is appropriate only when
the amplifier supports it; see the vendor
[trigger guide](https://www.brainproducts.com/download/communication-with-the-trigger-port-a-beginners-guide/).
Windows scheduling can extend pulses or low intervals. Open/write/short-write,
overlap and asynchronous reset/cleanup failures surface explicitly and prevent a
successful completed handoff. A successful event write alone does not qualify the
later electrical reset or recorded marker timing.

Snapshots record the configured COM port, fixed baudrate and requested pulse width.
Project/config transfers and recording snapshots also carry the amplifier, sampling
rate and electrode montage when declared by the operator.
New-device receiver validation remains `pending`, physical timing `uncharacterized`.
Inspect saved markers for boundary values, repeated codes, counts/order and the
shortest event spacing, then characterize physical onset timing on the actual
amplifier/display. Fake-serial tests verify software behavior only.

At exactly 60 Hz, 6 Hz FPVS uses ten display frames per image (166.667 ms). With the
default oddball every fifth image, compiled oddball markers recur every fifty frames
(833.333 ms, 1.2 Hz). The first oddball at frame 40 follows the condition marker at
frame 0 by 666.667 ms. A 10 ms pulse plus its required 10 ms low interval fits all
these gaps. The reset worker is independent of display flips, so the pulse need not
equal a display-frame duration. This establishes planned compatibility, not measured
USB, amplifier, recorded-marker or screen-light timing.

#### Recorder 1 and Recorder 2 workflow

Studio sends markers; BrainVision Recorder owns EEG acquisition and saving. Connect
the Studio computer's USB to TriggerBox, its amplifier-specific output cable to
actiCHamp **Trigger In**, and actiCHamp's USB to the Recorder computer. Studio opens
the TriggerBox COM port; Recorder receives markers with the amplifier data rather
than opening that port. Close Test IO/Configuration before using Studio. Separate
computers fit this wiring; using one computer still needs local acquisition and
presentation timing qualification.

In Recorder 1, configure **Amplifier > Digital Port Settings** as described above.
Recorder 2 supports actiCHamp (Plus) and configures amplifier/marker settings in its
Workspace Editor; preserve the same eight-bit codes and onset-edge interpretation.
Its exact control labels must be checked in the installed version's manual, rather
than assuming Recorder 1 menu names. See the vendor's
[Recorder 2 workflow](https://pressrelease.brainproducts.com/brainvision-recorder-2/)
and [downloads/licensing](https://www.brainproducts.com/downloads/recorder/).

For LiveAmp with Recorder 1, use the wired eight-bit input on an STE or STE compact,
connected to TriggerBox with the amplifier-specific cable. The native LiveAmp jack
provides one bit (two separate one-bit inputs on LiveAmp 64), so it cannot carry
Studio's complete 1–255 marker range. In Recorder, group the eight extension inputs
together as Stimulus and exclude the native jack inputs. Their row numbers vary:
the vendor's examples place STE at bits 1–8 on a single LiveAmp and 2–9 on LiveAmp 64.
Do not select the first eight Recorder rows blindly. Configure polarity so idle zero
is ignored and the sent values are preserved; verify actual recorded onset markers
instead of silently inverting Studio bytes. See the
[trigger-port guide, LiveAmp section](https://www.brainproducts.com/download/communication-with-the-trigger-port-a-beginners-guide/).

STE compact additionally requires LiveAmp revision 04 or later, firmware 4.77 or
later and Recorder 1.27.0001 or later, with wired trigger input enabled. See the
[hardware requirements](https://www.brainproducts.com/solutions/liveamp-ste/) and
[Recorder requirement](https://pressrelease.brainproducts.com/liveamp-ste-compact-mobility-set/).
This support is for the wired input. The separate Wireless Trigger accessory has
its own pulse/spacing requirements and is not qualified by Studio's wired LiveAmp
table; wireless EEG transmission alone does not imply a wireless trigger path.

Select the actual amplifier family and the same EEG sampling rate in Studio. Start **saving a
recording** in Recorder before a normal Studio launch, then stop Recorder after the
experiment. Monitoring traces alone is not proof a recording is being saved. Studio
asks the operator to confirm before a normal BrainVision launch. This is a manual
check. Studio does not start/stop either Recorder or read its recording state.
Test/Pilot sends no markers, so use a short normal run for receipt validation. Inspect saved distinct
and repeated codes, counts/order and timing. LiveAmp/Recorder 1 and
actiCHamp/Recorder 2 are separate supported acquisition pairings; Recorder 2 uses
[BVRF](https://www.brainproducts.com/support-resources/brainvision-recording-format/),
so do not require a legacy `.vmrk` file as its recording evidence. Remote control
would require a separate integration; USB trigger output does not provide it.

#### Hardware-free BrainVision verification

The trigger focused route and `tests/unit/test_runtime_recording.py` exercise the
supported software path without installing TriggerBox software or opening a device.
Keep the evidence boundaries explicit:

| Check | What it verifies | What it cannot verify |
| --- | --- | --- |
| Injected discovery/access failures | Named and manual COM selection, occupied/missing-port recovery, byte-free Detect and cancellation | The actual driver, COM owner or connected device identity |
| Real pySerial Windows open with intercepted native calls | The Windows error-to-pySerial-to-Studio chain, exclusive open request, blocked launch and retained diagnostics | Why a particular physical computer denied COM4 |
| Real pySerial localhost receiver | All event bytes 1–255, repeated codes, zero resets, shutdown and reconnection | USB settings applied by the vendor driver, electrical levels or Recorder receipt |
| Synthetic Windows pending/completed/error writes | Completion ordering, buffer lifetime and cleanup failure handling | USB latency, physical pulse widths or amplifier sampling |

The localhost test is explicit test injection; normal Studio launches cannot select
it as a fallback. pySerial's socket handler transfers real bytes but ignores hardware
serial/control settings. Its simple loop handler simulates a transmission duration
and rejects a nonempty write with zero write timeout, so it is not interchangeable
with Studio's nonblocking Windows transport. See the
[pySerial transport documentation](https://pyserial.readthedocs.io/en/latest/url_handlers.html).

The official [TriggerBox application interface](https://www.brainproducts.com/download/triggerbox-programming-examples/)
defines the byte protocol; the vendor does not document a complete USB TriggerBox
emulator in the reviewed interface/software resources. The older
[trigger2marker tool](https://pressrelease.brainproducts.com/trigger-code-design/)
models Recorder marker decoding, not USB or electrical behavior; it predates
Recorder 2 and cannot establish Recorder 2 compatibility. RCS2 is a remote-control
server version, not a promise of Recorder 2 support. Do not substitute RCS, RDA or
LSL data streaming for qualification of this USB-to-amplifier route.

Physical acceptance still requires the actual driver/device, amplifier cable and
switches, matching declared amplifier/sample rate, Recorder 1/2 marker decoding,
recording state and saved marker counts/order. Test distinct and repeated codes,
including 1, 55, 127, 128 and 255, at the experiment's shortest spacing. Inspect the
saved Recorder recording rather than relying only on on-screen markers. Measure
stimulus-to-EEG delay and jitter separately with a photosensor or equivalent
measurement; a nominal 1 ms training statement and passing simulations do not
establish that delay. Exact Recorder 2 controls require its installed-version manual.

### Unicorn Recorder UDP: receiver validation pending

Selecting Unicorn for the open project in Settings enables real marker output through the normal
launch workflow. `runtime/recording.py` validates the configuration; the launch worker
checks that Recorder is open and writing a raw BDF before reserving a participant
visit or opening presentation. A valid configuration and successful readiness check
allow playback to send markers to the configured loopback port, initially 1000.
Test/Pilot always uses null output and skips Recorder checks.

Recorder 1.24.02 saved all 11 expected markers in the raw BDF `Status` channel at
250 Hz in the Windows USB Bluetooth bench test. The file contained four Trigger Tester
markers and all seven markers from a completed normal Studio launch, in order. An
earlier 426-marker test verified codes 1–255 and repeated codes in classic BDF and CSV.
The [active plan](exec-plans/active/unicorn-hybrid-black-support.md#decision-and-progress-log)
tracks the bench evidence and the remaining BDF+/Toolbox, loss handling and physical
timing checks. Exported receiver-validation metadata stays `pending`.

The project selection is `serial`, `biosemi_active_three`, `brainproducts_triggerbox`,
`brainproducts_parallel`, `egi_din`, `ant_mylab_ttl` or `unicorn_udp`. Native GUI projects without saved recording settings inherit the
reviewed computer default. Callers without an injected preference keep the legacy
BioSemi default. Invalid persisted values are rejected on load. The UDP port is a
strict integer from 1 through 65535, initially 1000. The host is always `127.0.0.1`; there
is no remote host option. `ProjectSettings.recording` persists the choice independently
of serial COM fields. GUI launch settings carry it to runtime outside `RunSpec` and
`SessionPlan`, so Library COM3 normalization does not overwrite the selected device.

The GUI injects computer preferences without changing the authored project. Runtime
launch options resolve their hardware/endpoint fields and retain `selection_source`
as `local_settings` for inheritance or `project_settings` for an override. The native
Toolbox handoff config is built from an in-memory project copy containing the
effective recording selection, preventing config/evidence identity mismatches.
Portable authoring exports keep the original override/inheritance state. No local
preference enters `RunSpec`, `SessionPlan`, protocol timing or a guessed montage.
`core/project_config_storage.py::find_latest_completed_toolbox_config` reads and validates
the retained completed handoff for manual completed export. It checks project,
session, participant, run association and selected hardware against captured
acquisition evidence. A changed current default never substitutes for historical
recording hardware. Only histories with no acquisition artifacts use the legacy
full-run plan-only path; invalid/missing captured handoffs surface an error.

The standard-library UDP adapter prepares decimal ASCII payloads for codes 1–255 before
presentation. Code 55 is `b"55"`. Each compiled flip callback makes one nonblocking
datagram submission, with no retries, waits, reset messages, background queue, or assumed
Bluetooth compensation. Would-block, socket and short-write errors fail the run through
the logged trigger path. Reset sends no datagram while reset semantics remain unverified.
Serial bytes, frame scheduling, oddball codes, and warmup exclusion remain unchanged.

`sent` means the local backend accepted the submission. It does not establish Recorder
reception, a saved marker, an EEG sample index, disk activity, or a connected headset.
The receiver has no acknowledgement channel. Studio cannot automatically detect an absent
or paused Recorder or a wrong destination port from a successful UDP send.

The operator workflow is to open Recorder on the same Windows computer,
select real electrodes and raw BDF/BDF+ logging, enable UDP input on the matching port, and
start the intended participant/session recording before Studio playback. Recorder owns
acquisition and manual start/stop. Toolbox owns BDF inspection, event reconciliation,
sample integrity and any measured alignment correction.

`runtime/unicorn_recorder.py` provides the automatic launch check for effective Unicorn
output. Home and Run invoke it through their existing background launch worker; direct
`launch_run` and `launch_session` callers use the same check before engine creation or
visit reservation. Serial and effective Test/Pilot null output skip it. A fresh check
runs for every launch, with a 12-second timeout on hidden Windows PowerShell and no elevation,
Recorder control clicks, marker sends, or changes to Recorder settings/raw files.

Recorder 1.24.02 (executable 1.24.2.2760) has no reliable accessible recording-mode
flag: its Record button changes visual style. The Windows adapter therefore checks one
Recorder process, its version, the configured raw BDF logger, a matching file held by
that exact process, and growth in two consecutive one-second observations. Closed, idle, ambiguous, unsupported,
unreadable, timed-out, or non-growing states block launch with an actionable message.
The check reads Recorder's per-user configuration/output; project paths and persisted
experiment settings do not acquire vendor-specific paths. No manual recording checkbox
can override a failed check.

Errors distinguish Recorder not being open, an active raw recording not being
verifiable using its saved settings, and a Recorder-owned raw file that is no longer
growing. Missing-output errors show the saved raw folder and filename prefix when
available, and explain how to save changed settings before retrying. They must not
claim Recorder is stopped: its live settings may differ from the saved configuration.
No error claims that the headset is disconnected; this check cannot distinguish that
cause from stopped acquisition, buffering or a logging problem.
Unavailable/unsupported checks have separate errors.

The checked output must be a local directory without redirected links, with at most
1,024 files; only the five most recently written matching BDF files are inspected.
Restart Manager resource queries identify the owning PID and process start time;
shutdown/restart functions are never called. A newly started recording may need time
to create and begin writing the raw file before launch can pass.

This Recorder saves configuration only when its window closes, not when its Settings
dialog is accepted. After changing raw logging options, folder or filename prefix,
stop recording, close and reopen Recorder, reconnect and start recording. Otherwise the saved
configuration can point the check at the previous output and cause a blocked launch.
Recorder exposes no supported live raw-logger configuration query. Studio does not
guess another folder or accept an arbitrary growing BDF: processed output can use
an arbitrary folder and prefix too. Restarting Recorder after changing these settings
remains required; the diagnostic improvement does not remove that limitation.

This evidence means Recorder was writing a raw file at the check, not that electrodes
were selected, the correct participant was associated, markers arrived, or all EEG was
valid. It is not continuous monitoring or a promise that recording cannot stop afterward.
Existing optional operator-reported metadata stays available to explicit API callers,
but the GUI does not manufacture human confirmation from automatic readiness.

Receiver qualification and physical timing qualification are distinct. Neither a callback
timestamp nor a successful socket submission measures pixel onset or headset latency.
No timing shift is applied in Studio. See the
[active execution plan](exec-plans/active/unicorn-hybrid-black-support.md) for receiver
fixtures, repeated/boundary/rate tests, loss evidence, and the no-purchase timing route.

#### Unicorn Recorder timing report

From a Studio source environment, compare a finalized raw Recorder `24BIT` BDF with
the matching Studio acquisition-v1 JSON for a single normal run. Start a separate
Recorder file for the run so the BDF contains exactly that run's marker sequence.

```powershell
python -m fpvs_studio.tools.unicorn_timing recording.bdf run.acquisition-v1.json --refresh-hz 60 --oddball-hz 1.2 --oddball-code 55 --output timing.md
```

The refresh rate, oddball rate and code default to `60`, `1.2` and `55`. The report
prints Markdown to standard output by default. `--output` creates a new file and
refuses an existing path. Both input files are read-only. The report stops if the BDF
file identity, size or modification time changes during the read.

The report checks the full marker count and code order, available BDF sample counter
and validation channels, and the oddball callback frame and time gaps. At 60 Hz, a 1.2 Hz
oddball schedule expects 50 frames per interval. At the nominal 250 Hz BDF rate,
833.333… ms spans 208⅓ samples, so 208- and 209-sample gaps can reflect sample
quantization. A steady change in BDF elapsed time relative to callback elapsed time
is measured separately from this interval variation. The report gives the drift
slope and RMS residual where the sequence and timing evidence support a fit. It
withholds the fit if marker matching or required timing checks fail.
For single-run continuations the report expects the recorded restart (59)
before the run. It checks any sent early stop (58) after the run. These
visit markers and an optional fixation lead-in have separate clocks. The
fit starts at the condition marker and covers playback only. Incomplete
sends, export errors, conflicting marker roles, out-of-order frames and
interrupted sessions withhold the fit even when the codes match.

The comparison uses Studio's callback clock. The apparent sample rate can reflect
both acquisition clock error and Recorder's marker placement. The acquisition-v1
sidecar contains callback frame indices and timestamps. Establishing dropped display
frames requires per-frame timing evidence, and measuring physical stimulus onset
requires an optical signal. Estimating an absolute EEG sample rate requires an
independent timing reference. The report leaves the saved EEG and event indices intact.

### Acquisition evidence contract, version 1

`core/execution.py` owns `RecordingSnapshot` and `AcquisitionEvidence`; runtime's
`acquisition_evidence.py` writes the latter. Its status is explicitly
`candidate_receiver_validation_pending`: a Studio software contract awaiting the
companion Toolbox validation, not a qualified interchange claim.

Each recording execution writes
`logs/acquisition/<execution_id>.acquisition-v1.json` beneath the active project in
both full and compact modes. `execution_id` is a new UUID, so repeat visits or reusing
a compiled plan cannot overwrite an earlier execution. The payload carries Studio
version, project ID, participant number, reserved visit number (when applicable),
session ID, ordered run/condition IDs and names. Full mode keeps its existing event
and trigger files as well. Compact evidence survives successful removal of recovery
checkpoints and does not create a detailed `runs/` directory.

The recording snapshot records selected/effective transport, legacy, local or project selection
source, loopback endpoint, operator-reported recording association and Recorder version
(unknown when absent). It labels receiver validation as pending, saved-marker integrity
and acquisition status as unknown, and physical timing as uncharacterized. Test/Pilot
snapshots show effective null output and cannot claim raw recording confirmation.
Snapshots also appear in additive `RuntimeMetadata.recording`; older metadata without
that field remains readable.

Each run separates its compiled code/label map and planned marker count from ordered
`attempted_events`. Actual `TriggerRecord` entries retain callback frame, code, label,
time, backend, `sent`/`error` status and error details. Null `skipped_disabled` entries
are excluded from actual attempts. The file declares callback units as seconds and
origin as the per-run playback clock after warmup. Evidence-write timestamps are UTC;
neither clock is synchronized with EEG or a measured screen onset.

Runtime atomically replaces the sidecar before presentation, at safe run boundaries
and during orderly failure/finalization. States distinguish prepared, running,
completed, aborted and interrupted executions; run states distinguish unstarted work
from attempted work. Export failures retain the last saved evidence and record the
error when writing remains possible. No disk I/O is added to a flip callback. An abrupt
process kill or machine failure can omit the current run's in-memory attempts; the
export explicitly states that persistence boundary. Do not reconstruct missing attempts
from compiled intent or infer a successful recording from a completed Studio session.
If trigger shutdown also fails after a presentation or marker error, the interrupted
evidence retains both errors in `abort_reason` and the application log records the
cleanup failure, including restart/reconnect guidance. The original exception remains
the raised error; cleanup cannot replace it or create a completed handoff.

These software checks do not prove physical display onset timing. Lab timing precision
still needs BioSemi/BDF and photodiode validation on the actual machine and display.

### Completed Toolbox handoff

Core's `recording_hardware.py` owns the hardware declarations. Saved
`ProjectSettings.recording.acquisition_profile`, `.fpvsconfig`'s
`toolbox.acquisition_profile`, runtime recording snapshots and acquisition evidence
use the same exact Toolbox IDs/versions where a supported profile is declared.
Legacy missing fields stay readable;
recording-setting saves add the declaration without rewriting an opened project.
Current configs use the shared revision-2
[exchange envelope](PROJECT_CONFIG.md). Internal project/execution and acquisition
profile versions retain their existing meaning. Historical
`toolbox.handoff_schema_version="1.0"` declarations remain readable; current
writers omit that redundant config marker.

| Recording choice | Profile / montage / decoder version 1.0 | Reference |
| --- | --- | --- |
| BioSemi ActiveTwo 64 | `biosemi_active_two_64` / `biosemi64` / `biosemi_edge` | `biosemi_exg_pair_then_average` |
| Unicorn Hybrid Black | `unicorn_hybrid_black` / `unicorn8` / `unicorn_sample` | `average_scalp` |

ActiveThree and Brain Products use separate recorder and montage declarations.
Their configs may specify an ActiveThree radial 128 or an actiCAP slim/snap
GACS 64 or 128. These selections leave the versioned acquisition profile
absent. The optional `electrode_montage` field is frozen with the selected
recorder at launch. Older recordings retain their original declarations.
See the [config contract](PROJECT_CONFIG.md#recording-system-and-electrode-montage)
for the fields in setup, completed-session and study exports.

The Unicorn definition declares `EEG 1` through `EEG 8` as Fz, C3, Cz, C4, Pz,
PO7, Oz, PO8 using `source_to_canonical` and `label_mapping_evidence.status="declared"`.
This is the selected factory wiring contract, not measured electrode qualification.
No map is guessed from transport at Toolbox ingestion. Raw-file marker/channel,
sample integrity, native sampling and timing checks remain Toolbox responsibilities.

For current native GUI session launches, the launch worker exports a neutral
prelaunch config snapshot. After successful local research finalization, runtime
atomically writes `logs/acquisition/<execution_id>.study-session-v1.json`, in both full
and compact modes. This completion receipt refers to a shared setup by SHA-256 and
joins the exact execution evidence when a handoff is requested. Historical
`*-completed.fpvsconfig` snapshots remain readable. `completed_session` retains the realized plan/order/seeds, explicit
execution/participant/visit/session identity and the complete `acquisition_evidence`
with actual `sent`/`error` attempts and clock semantics. Its `source_run_dir` points
to `logs/acquisition`; compact mode does not invent a detailed run directory.
The completed session also carries nullable `manual_removed_electrodes` from the same
frozen launch snapshot used by reporting. A sole historical `N/A` becomes null
(unknown) in the handoff. An empty list records no entered labels. Since entry
is optional, this alone cannot establish that all electrodes were connected.
It never uses a later edit to the participant prefill map.
Aborted/interrupted and Test/Pilot sessions retain evidence but produce no completed
recording handoff. A stale externally supplied compiled plan has no current native
snapshot; callers may explicitly provide a matching `LaunchSettings.toolbox_handoff_config`.

`toolbox.experiment_id` is the explicit Library item ID or authored project ID;
`experiment_version` uses the installed Library version when known. A current matching
results enrollment adds `experiment_id`, `experiment_version` and `study_id` (the
OpenFPVS project UUID) when its protocol matches, including when sharing is off.
The prelaunch worker computes `protocol_sha256` from the authored protocol and actual
assets independently of contribution preferences. Missing identity stays missing,
never latest or guessed. Enrollment settings and credentials remain excluded from
authored config.
Toolbox verifies the metadata and lets the researcher register the raw recording;
Studio does not start/stop Recorder, read EEG, overwrite raw files or perform HTTP.

## Explicit detection

After each trial's offset flip, runtime drains pending markers and accepts
a single response. Questions are self-paced. Keyboard, left click and
Windows controller inputs can be combined. Controller buttons must be
released before a new press. A missing mapping or controller blocks a
gamepad-enabled start. Losing the controller at a prompt stops the run
and preserves a disconnect omission alongside earlier decisions.

Windows GUI launches verify the actual Yes/No pair before recording
confirmation. Recovery derives relevant occurrences from the original plan
during the existing read. A rerun uses the chosen occurrence, a linked visit
uses the remaining suffix and a replacement uses its current condition.
The presentation worker checks that the local answer mapping still matches
this visit at preflight and when opening detection. Noninteractive preflight
checks availability only. The optional Continue mapping is fixed per visit.
On loss, navigation stays on keyboard and Studio reports it after playback.
No input check changes a run specification, random seed or frame schedule.

The existing Windows joystick mappings retain their one-based button
numbers. The XInput reader uses the system library and only digital
buttons. Stored response controls 1–4 mean A, B, X, Y, 5–8 mean D-pad
up, down, left, right, 9–10 mean Start, Back, 11–12 mean left and right
stick clicks, and 13–14 mean LB, RB. CSV source remains `gamepad`.
Record the chosen input source and mapping with lab setup notes. Slots and
capabilities cannot distinguish physically identical replacement devices.
Studio reads just the assigned interface, with no guessing across sources.
The operator diagram consumes the dialog's existing button samples. Selecting
an illustration never translates a saved number or runs a second poller.
Only the optional Settings reconnect test requests strict joystick errors
for the selected slot. Two consecutive missing scans, a matching device
and a fresh press and release are needed to confirm a return. This check
has no effect on the visit context, recording, response logs or timing.
See [controller setup](GUI_WORKFLOW.md#participant-navigation-and-practice).

`logs/explicit_detection/<mode>_<unique id>.csv` is relative to the project.
It is created separately for each condition run, even with detailed exports
off. Modes are test, pilot and recording. Rows are flushed after each
decision. They identify the participant, visit, session, run, condition,
one-based trial, zero-based inclusive stimulus frame range, prompt, target
presence and one-based position if present, answer, source, control,
reaction time in milliseconds, correctness, outcome and image names in order.

Yes with a target is a hit. No with a target is a miss. Yes without a
target is a false alarm. No without a target is a correct rejection.
Escape or controller loss at an unanswered question records an omission
with empty answer, latency and correctness. Unpresented trials have no row.
`RunExecutionSummary.detection` stores the relative file, counts and fraction
correct among answered trials, or null accuracy when none were answered.

The optional per-image EEG map adds a sibling `<mode>_<unique id>_marker_plan.csv`
before playback in both full and compact runs. The summary references the
file under `detection.marker_plan_file`. Rows carry the planned code and role,
stimulus-relative frame, trial and image position, and image name. Position 1
identifies the trial start even when its pulse also marks the condition,
target or matched neutral. A separate pre-stream condition pulse has blank
trial and image fields. The plan covers every scheduled trial, including any
unplayed suffix. Match it to the run's marker attempt log by participant,
visit, session, run, and frame to identify which pulses Studio attempted.
For EEG sample timing, use the markers received by the recorder.

Reaction time measures prompt flip callback to software input detection.
Device latency and refresh can influence it. The stimulus cadence excludes
inter-trial pauses. No periodic oddball frequency is inferred across questions.

## Fixation logging

With PsychoPy's PTB or ioHub keyboard backend, the engine captures raw response-key and
fixation-target flip times in the same keyboard-clock time base. With the `event` backend,
an unknown backend, or incomplete same-clock timing data, runtime scores the whole
condition by frame instead; it never mixes timestamp and frame scoring within a condition.

Runtime then scores them against compiled `FixationEvent` windows and exports:

- one fixation-event log with target and, where scheduled, distractor outcomes
- one raw/scored response log with hit/false-alarm classification
- one condition-level fixation summary (targets, hits, misses, false alarms,
  accuracy %, mean RT)
- compiled fixation event timing preserved in the exported fixation rows
- `keyboard_backend` and `fixation_rt_scoring_source` provenance in runtime metadata and
  condition history, plus `rt_scoring_source` on detailed fixation/response rows

That keeps the scoring logic testable without requiring PsychoPy.

Scoring semantics for the fixation accuracy task:

- the response key defaults to `space`
- `escape` is reserved for participant/operator abort and is rejected as a response key
- The default response window starts at target onset and requests one second.
  Studio rounds up to whole frames at the configured refresh rate. At 60.02 Hz
  this is 61 frames, about 1,016.33 ms. A press at the exact end is excluded.
  New accuracy schedules reserve the complete window before the terminal flip,
  even with a short minimum gap. Saved plans keep their original frame counts.
- RT and response-window matching use seconds-based hardware timestamps when every
  target and task-key response has complete same-clock data; otherwise the entire run
  falls back to legacy frame scoring rather than mixing time bases
- `fixation_rt_scoring_source` is `hardware_timestamp`, `frame_fallback`, or
  `not_applicable` for a condition; session-level metadata may be `mixed`
- a target gets a `hit` or `miss`. A distractor gets a `false_alarm` for a
  response or a `correct_rejection` when the participant withholds. Neither
  distractor outcome contributes to the hit-rate denominator. An unanswered
  cross or peripheral event is `unscored` if playback ends before the
  response window closes. A press already observed retains its outcome.
  Peripheral events are also `unscored` when accuracy tracking is disabled.
- the first task-key press within the window links to the event, including
  `correct=false` on a distractor. Extra presses and presses outside a window
  are false alarms. Count false alarms once from the response log.
- peripheral runs and sessions add `changed_region` and `cue_role` to
  `fixation_events.csv` and `responses.csv`. JSON stores the cue on both
  linked records. The Fixation Responses sheet shows the role and region
  together. Cross-only data retains the original columns.
- mean RT is computed from hits only
- the optional tutorial runs before the first condition. Older projects retain
  one round. Configured rounds and optional R repeats reset hits, misses and
  reaction times per round. A researcher override exits the whole tutorial.
  The configured response key, window and accessibility override still apply
- opt-in image practice uses whole cycles from the starting eligible image
  condition. The display uses its compiled image onset, blank or contrast
  frames, transforms and background. The first oddball cycle finishes before
  the practice cue. The practice renderer sends no markers or trial rows, and
  the run that follows retains its original schedule
- each tutorial round requires three correct attempts. Bar practice checks one
  simultaneous and two single changes. Correctly withholding counts toward
  practice completion. Only target presses contribute to practice reaction time.
- after five missed attempts the reminder restates the task and configured key
- after ten missed tutorial attempts, runtime shows a researcher check screen; the
  researcher can press Space to continue without tutorial completion or Escape to abort,
  and continuing records a session warning

### Windows controller timing

Continue, fixation, task keys and Explicit Detection operate independently.
Studio snapshots local button assignments for a GUI visit. The optional
`responses.json` sits beside `continue.json` and `gamepad.json` under the
Windows user's local FPVS Studio settings. Project files, compiled plans,
trial order and task answers on other computers do not inherit these bindings.
A disconnected optional device stays disabled for the visit and the keyboard
remains available. A required detection device still has its own checks.

The [XInput state](https://learn.microsoft.com/en-us/windows/win32/api/xinput/ns-xinput-xinput_state)
and [Windows joystick state](https://learn.microsoft.com/en-us/windows/win32/api/joystickapi/ns-joystickapi-joyinfoex)
contain button states without a timestamp for physical switch closure. For
fixation, a separate thread requests a 2 ms wait between reads. Driver calls,
Windows scheduling and Python can lengthen the actual interval. A press
entirely between polls can go undetected. The device, radio, USB and display
also contribute uncertainty. Never subtract a fixed latency or half a poll.

A `gamepad-fixation` record leaves the hardware `time_s` and `rt_s` empty.
One such press selects the existing whole-run frame scoring path, including
any keyboard responses. Keyboard timestamps remain in the raw response log.
The additional `gamepad` observation and run `gamepad_onsets_s` use one
monotonic software clock with zero at the first stimulus flip return. Scoring
links each observation to its actual matched event. Controller observations
do not affect the hit window or the reported frame-based summary.

Detailed exports add `gamepad_sampling.csv` for runs that actually displayed
frames with the fixation sampler enabled, including runs without a press.
`read_count` counts successful reads during the stream. `gap_start_s` locates
the longest period without a successful observation. `longest_gap_ms` covers
the worst gap between reads or at the first or terminal flip boundary. On
disconnect the final gap includes the remaining stream. A long gap can hide
a complete press. Review `disconnected` and the timing evidence before
interpreting misses. The summary retains only these counters and the longest
gap, without storing a trace of every device sample.

Detailed exports with controller fixation presses add `gamepad_responses.csv`
at run and session level. Join by `response_index` within a run and by
`run_id` plus `response_index` across the session. `source` identifies
`xinput` or `joystick`. `button` uses the one-based Studio number.

- `observed_s` measures time to the first sample showing a fresh press.
- `poll_gap_ms` measures the gap from the previous sample, when available.
  It does not bound the total input delay.
- `observed_rt_ms` measures time from the matched cue's flip return to the
  observation. A linked distractor can have a time and a false alarm.
  Unmatched presses have no reaction time.
- Other task keys keep their existing task clock and logical key. Detection
  keeps its separate question log. Neither uses the fixation sampler.

For studies that depend on absolute latency, compare repeated wired and
wireless trials against an independent timing reference measuring actual
screen onset and switch closure together. Record the display, controller,
input mode, connection, polling gaps, bias and spread. A software check alone
cannot establish physical reaction-time accuracy.

## Fixation task accuracy query and export

The GUI-neutral runtime reporting query for `View > Fixation Task Accuracy...` reads only
the active project's `logs/session_condition_history.csv`. The caller supplies the
active project root, and the service resolves its `logs/` directory through the shared
`core.paths.logs_dir` project-path helper. It does not inspect detailed `runs/` folders,
use the process working directory as a fallback, regenerate participant summaries, or
write project data. The GUI runs this query in a background task so opening the view
does not block the UI thread.

The query shares the established group-summary inclusion and weighting semantics:

- participant IDs `0` and `00` are excluded
- if any row for a participant session is aborted, that whole session is excluded;
  separate included sessions for the same participant remain separate contributions
- overall and per-condition weighted accuracy is
  `100 * sum(hit_count) / sum(total_targets)`; false alarms remain separately scored and
  do not reduce this accuracy value
- overall mean reaction time is
  `sum(mean_rt_ms * hit_count) / sum(hit_count)` over rows with hits; no included hits
  produces `N/A`, not zero
- condition rows are grouped by stable `condition_id` and use the latest nonblank logged
  condition name, so renaming a condition does not split its history

Missing history and history with no target-bearing included sessions return the normal
`No fixation data yet` result. Unreadable or malformed history returns a recoverable
error result rather than changing the file. A populated result reports the distinct
included participant-session count and condition rows with included-session and
hits/targets totals. This query is a read-only projection: it changes neither fixation
scoring nor existing session/group CSV/XLSX schemas or either run-export mode.

The dialog can pass the already loaded typed summary to the runtime Excel writer after
the user selects a destination. The writer creates one flat `Fixation Task Accuracy`
worksheet with a single header row, one overall row, and one row per condition. Counts,
accuracy, and reaction time remain numeric with units in their headers; identifiers and
condition names remain literal text even when they resemble formulas. The full table has
column filters, all populated cells are centered and wrapped, and colors and fills remain
Excel defaults; column widths, number formats, condition-row heights, and a frozen header
improve navigation without encoding data. When the selected filename does not already
end in `.xlsx`, the writer appends `.xlsx` without replacing another suffix. It touches
only that explicit destination and never rewrites project logs or summary artifacts.

## Repeat participant sessions

**Setup > Session > Participant visits** exposes **Allow repeat visits**, persisted as `ProjectSettings.allow_repeated_participant_sessions` (false
when omitted). The GUI
blocks a reused PID until that project option is enabled. An enabled project confirms
the next session number before launch. The same guard is used by Home and Run.

Runtime owns visit identity through `participant_sessions.py`. Its read-only preview
and authoritative reservation consider historical full summaries, condition history,
legacy bare/P-prefixed folders and `_runN` suffixes, new numbered folders, and prior
reservation markers. Aborted/partial visits count, and PID text retains leading zeros.
After preflight, runtime exclusively creates a permanent reservation under
`logs/.participant-sessions/P<PID>/session-N.json` before playback. A stale confirmed
number or another launch's reservation blocks launch instead of replacing data.
Failed or crashed launches can leave unused numbers; those numbers are never recycled.

Each new full export uses `runs/P<PID>_session<NN>/` (for example,
`P0012_session01` and `P0012_session02`) and exclusively creates its output folder.
Compact exports use the same numbering without creating detailed run folders.
Existing folders and raw historical recordings stay in place. New run/session results
carry an optional positive `participant_session_number`; missing legacy values remain
readable. Reporting and task-checkpoint identity distinguish participant session
numbers even if a caller reuses the same compiled session plan. This does not change
the compiled session ID, frame schedules, randomization, or fixation scoring.

Reporting appends the numbered-session field while retaining the earlier columns.
Participant and group summaries expose `Session Number`; historical visits receive
deterministic inferred numbers when a summary is regenerated, without rewriting their
raw recordings. New participant metadata also snapshots the reviewed manually removed
electrodes. The project PID map remains the latest prefill, while an earlier visit's
snapshot stays with that visit. Missing historical electrode snapshots stay unknown.
New CSV rows append `manual_removed_electrodes_recorded` so reviewed empty lists survive
compact-history reconstruction. Legacy blank cells without this evidence stay unknown.
CSV header migration and shared report writes hold an OS lock under
`logs/.reporting.lock`; process exit releases ownership, and concurrent writers wait
up to 30 seconds before reporting a timeout. Reading old history to regenerate a
summary does not rewrite that history. A future append upgrades its header while
preserving existing rows and column values.
History migration, visit lookup and participant reporting accept UTF-8 with or
without a leading byte-order mark. The marker is encoding metadata, not part of
the first column name. New writes retain the ordinary UTF-8 comma-separated format;
unknown or duplicate columns and extra row fields remain errors that preserve the
original table. Reading and regenerating a summary never normalizes the source file.

## Exports

Participant and group summary text fields remain literal Excel text. Group,
fixation and attentional-blink workbook exports replace the destination after
the complete workbook has been written. Research CSV migration validates each
row against its original header before rewriting the table.

Launch-time participant metadata:

- the GUI collects Participant Number and the ordered project demographics
  questionnaire. Questions marked required must be answered to launch. An unanswered
  optional question still has a snapshot with its original wording and position
- Participant Number remains the required participant identity; each visit also has
  its own participant session number
- an answer of `Yes` to the Studio default colorblindness question selects the
  accessible fixation preset of white `#FFFFFF` to vermillion `#D55E00` for both
  the participant tutorial and condition playback
- each visit captures the question ID, prompt and typed answer in presentation order
  in `ParticipantMetadata`. Full execution summaries and private participant-result
  records retain the snapshots. Both export modes show them in the participant workbook
- unchanged Studio questions also populate the corresponding fixed fields in
  execution summaries, full-mode `participant_metadata.csv`, and
  `logs/session_condition_history.csv`. Reordering and toggling Required preserve this mapping

Project-level reporting index:

- `logs/session_condition_history.csv`
  - append-only one-row-per-condition-occurrence session history
  - includes participant number, age, sex, handedness, colorblind status, random order
    seed, per-run stimulus shuffle seed, run timing, block/order metadata, abort
    fields, timing-QC metadata, playback cadence, fixation metrics, and block accuracy
  - used for compact reporting and for participant/seed-history lookup when detailed
    run folders are not written

Participant results workbook:

- `logs/participant_summary.xlsx`
  - the single automatic reader-facing Excel workbook in both export modes; the GUI
    opens it through `View > Open Participant Results Workbook`
  - refreshed after research commits. On demand, Studio reuses the existing workbook
    if it is current and rebuilds it when missing, when source files are newer, or
    when the workbook schema needs updating. Rebuilds use recorded history and
    original participant-result sources, including the original question wording
    when retained.
  - uses the same visit identity in participant, demographics and condition rows.
    For unnumbered compact visits without a run path, the history batch timestamp
    separates repeated uses of one plan, with session start as a fallback.
    Participant, group and fixation reports reject malformed abort flags, negative
    counts, more hits than targets and hits without a valid mean reaction time
    before replacing any workbook.
  - `Participant Summary` preserves the existing headers and one row per participant
    session, excluding admin/test participant IDs `0` and `00`; it includes demographics,
    visit identity, display-order seeds, target/hit/false-alarm counts, abort/inclusion
    flags, weighted fixation accuracy and mean reaction time
  - `Demographics` makes participant/visit details directly accessible; test IDs are
    retained with an explicit label
  - `Demographic Answers` contains one row per captured question, including visit,
    original position, wording and answer. Checkbox selections occupy separate lines
    in the answer cell, paragraph breaks are preserved, and optional skips are blank.
    Scale and rating answers are numbers, and date and time answers use `YYYY-MM-DD`
    and `HH:MM` text. Older visits with only standard fields appear in `Demographics`
  - research sheets distinguish `Test Participant` (reserved IDs `0`/`00`) from the
    recorded `Test Mode` and `Pilot Mode` launch flags, including interrupted visits.
    Missing historical flags remain unavailable. The study-version guard excludes
    reserved IDs even when a historical record has a missing or incorrect mode flag.
    The Participant Summary sheet retains its original inclusion rules.
  - `Fixation by Condition` exposes condition-occurrence target/hit/miss/false-alarm
    counts, accuracy (%) and mean reaction time (ms), with abort/inclusion context
  - `Fixation Responses` retains individual target hit/miss outcomes and response
    times (s), plus unmatched keypresses; missing historical detail stays unavailable
  - `Task Answers` contains before/after task answers, original prompts and selected
    option labels when retained, response time (s), validity/timeout/abort state,
    correctness when defined, and stable run/task/question/repetition/attempt identity
  - `Record Type` separates question answers, other task responses and task activity;
    answers appear before instruction-keypress/duration activity, and completed
    nonresponse activity is labeled `Completed` rather than `Unanswered`
  - for an activity without a heading or body, the text of its single saved
    display item supplies the prompt, including masking instructions and fixation.
    Missing historical prompts or labels remain explicitly unavailable. The
    workbook only uses labels captured at the visit.
  - filters and frozen headers support inspection; participant IDs and other text stay
    text, while numeric accuracy and time values retain their units in headers
  - all populated cells, including headers and new results, use horizontal and vertical
    centering with wrapped text each time the workbook is generated or refreshed;
    column defaults use the same alignment for subsequently entered cells
  - column widths and wrapped row heights are fitted to formatted contents on every
    generation or refresh, including newly added results; exceptionally long values
    remain intact and are also split into readable parts in a conditional `Full Text`
    tab when one cell exceeds Excel's display limits
  - research sheets lead with measures/answers and freeze participant/visit columns;
    the workbook opens on Fixation by Condition when history exists, otherwise
    Demographics, and Results Notes explains units and interpretation
  - weighted mean accuracy is total hits divided by total targets
  - weighted mean reaction time is the hit-weighted mean of condition-level mean RT,
    using each condition's hit count
- `logs/participant_summary.csv`
  - historical derived duplicate; no longer generated automatically, and any existing
    file is left untouched

`runtime/participant_results.py` checkpoints original compiled before/after task
definitions, recorded task answers and individual fixation responses in minimal
private JSON under `logs/.participant-results/`, before later screens and during
terminal finalization.
These participant research records retain submitted partial answers and original
meaning across project edits. They contain no frame/stimulus event arrays. Numbered
visit retries are idempotent. Existing full-mode task CSVs/journals and archived plans,
or compact raw task CSVs, supply historical answers. Retained typed post-condition
contexts and their original journals additionally recover historical compact post-task
wording and labels read-only. When no original evidence survives, labels remain
unavailable. No source is rewritten during these joins, and source paths must resolve
inside the active project root.

Manual group summary:

- `group_summary.xlsx`
  - created only when the user chooses `File > Export Group Summary...`
  - defaults to the project `logs/` folder when it already exists, but can be saved to
    any user-selected `.xlsx` path
  - calculates participant rows from current project-level condition history in memory;
    it does not require or recreate a participant CSV or refresh the complete results
    workbook; an Excel lock or malformed raw task-answer source cannot block this
    separate fixation-only export
  - writes one `Group Summary` sheet with a first aggregate row and participant/session
    rows underneath for filtering/audit
  - aggregate metrics include only rows marked `Include In Analysis = Y`
  - includes export-time `Generated At UTC`, included/excluded session counts, total
    targets, hits, false alarms, weighted mean accuracy, and hit-weighted mean reaction
    time
  - applies per-column filters, freezes the header row, centers cells, and sizes
    columns to the exported text width

Run export modes:

- `Full runs folder`
  - optional app setting; existing saved Full preferences remain in effect
  - writes the detailed `runs/P<participant>_session<NN>/` session folder and per-condition run
    folders
  - keeps the Run page `Open Run Folder` and `Copy Run Folder` actions available after
    launch
- `Compact summaries only`
  - default for fresh GUI preferences, configured in `File > Settings...`
  - skips detailed `runs/` session and run artifact folders
  - still appends `logs/session_condition_history.csv` and regenerates
    `logs/participant_summary.xlsx`
  - when modular tasks collect responses, appends raw participant/session-keyed rows to
    `logs/task_responses.csv`; an opaque journal under
    `logs/.task-response-checkpoints/` protects partial responses during execution and
    is removed only after the compact CSV is finalized
  - returns no run-folder output path, so Run page folder actions stay hidden
  - does not automatically generate `post_condition_responses.csv`; retained original
    contexts/journals and the explicit Rebuild responses action remain available

Both modes update [one image order report](#image-order-comparison) for ordinary
FPVS images, including in Test Mode. Compact sessions still keep the workbook,
condition history and any task answers in separate research files. Category-specific
AB/Masking reports remain separate. Full diagnostics retain their detailed CSV formats
and legacy automatic post-condition CSV projection. The standalone runtime launch
API keeps its existing full-output default. Changing preferences does not delete or
rewrite historical exports.

### Existing-output maintenance

`scripts/consolidate_existing_results.py` is an explicit maintenance operation,
separate from normal workbook refresh. Run it from the repository using the Studio
Python environment and `PYTHONPATH=src`. Dry-run is the default:

```powershell
$env:PYTHONPATH = 'src'
python scripts/consolidate_existing_results.py --root '<FPVS Studio Root>'
python scripts/consolidate_existing_results.py --root '<FPVS Studio Root>' --apply
```

Discovery visits only direct child projects containing `project.json` beneath the
named root. It never combines projects. The dry-run reports candidate counts/sizes;
`--apply` obtains the project reporting lock and rejects active recording, redirected
paths and source changes. Projects without existing participant outputs are untouched.
Discovery skips directory aliases, including Windows junctions. A workbook that
appears between inventory and cleanup is preserved for the next review.

The maintenance tool stages the native unified workbook and retains minimal original
full-mode research records before retiring detailed CSVs. It compares workbook sheet
row counts and content hashes before/after materialization and cleanup, excluding only
the changed Source paths and row order. This proves later rebuilds retain the same
research values. Historical ambiguity and unavailable labels remain explicit.

Only recognized generated result filenames and provably covered summary backups are
eligible for retirement. Canonical project-level history, raw task logs/journals,
specialty reports and authoring inputs remain in place; unknown CSVs are preserved.
Recognized detailed run CSVs are retained in the archive, including timing/trigger
evidence. The tool rejects custom workbook sheets, unmatched summary content,
formulas, external links and drawings for review.

Before replacing the workbook or retiring files, it creates
`logs/.output-archives/<timestamp>-<identity>.zip` in each project. Original relative
paths and exact bytes are retained, including the previous workbook. `manifest.json`
records source size/SHA-256/CSV row counts and verified workbook sheet row counts/hashes.
ZIP integrity, entry sets and every archived hash are verified before cleanup. Changed
sources or parity failures stop cleanup; failures restore removed originals and the
prior workbook when safe. Archives are retained for recovery and never sent through
authored bundles or data sharing.

Per session, full export mode:

- `session_plan.json`
- `session_summary.json`
- `runtime_metadata.json`
- `participant_metadata.csv`
- `conditions.csv`
  - includes the [playback cadence](#playback-cadence-reporting) columns
- `events.csv`
- `attentional_blink_events.csv` when AB runs have execution results
- `fixation_events.csv`
- `responses.csv`
- `frame_intervals.csv`
- `trigger_log.csv`
- `task_responses.csv`
- `warnings.log`

Per run, full export mode:

- `runspec.json`
- `run_summary.json`
  - includes `playback_cadence` when supplied by the engine
- `runtime_metadata.json`
- `display_report.json`
  - a display-compatibility report derived from the compiled run timing, including
    exact/approximate status and realized base/oddball rates when the requested cadence
    does not divide evenly into the monitor refresh
- `events.csv`
- `attentional_blink_events.csv` for an AB run
- `fixation_events.csv`
- `responses.csv`
- `frame_intervals.csv`
- `trigger_log.csv`
- `task_responses.csv`
- `task_responses.jsonl` (append-only partial-response checkpoint)
- `warnings.log`

### Interrupted condition recovery

The checkpoint and acquisition receipt determine the continuation, even if
the receiver missed a session marker. A frozen schedule using 58 or 59 for
stimuli cannot be replayed. Preserve that evidence and start a new reviewed
visit with corrected codes. Editing the setup cannot repair a frozen plan.

`runtime/condition_recovery.py` writes a separate project-local checkpoint beneath
`logs/.condition-recovery/` for each recording session, independently of crash-report
consent, registration and network delivery. Before presentation it saves the frozen
compiled session plan and holds an OS file lock for that execution's lifetime. Process
exit releases the lock; discovery never treats a still-held or unreadable lock as proof
of interruption. Read-only inspection does not create, repair or delete research files.

Test/Pilot sessions retain execution identity and ordinary result/acquisition exports,
but do not persist recovery locks, checkpoints or frozen-plan snapshots. Discovery
excludes historical Test/Pilot acquisition receipts identified by their effective null
recording backend. Older checkpoints are excluded only when matching acquisition
evidence confirms that mode; missing, invalid or mismatched evidence remains available
for review. These exclusions apply on Windows and macOS without changing saved files.

At safe boundaries the snapshot records the exact run occurrence, original ordinal,
condition, participant/visit, completed playback runs and runs not yet reached. Stages
distinguish pre-condition tasks, transition, playback, post-condition tasks, feedback,
between-condition screens and finalization. Ordinary entries without pre-tasks
start at transition. Between-condition checkpoints are needed only before
block breaks and the completion screen. The feedback checkpoint already
establishes the same safe boundary for adjacent entries. Native authored scenes persist
an `armed` intent before pre-condition tasks and perform no recovery writes between
those tasks and playback returning. An interrupted `armed` record cannot distinguish
pre-condition tasks from playback or establish that frame zero was presented. This
preserves the timed fixation-to-frame-zero boundary. A completed playback followed by a later
task or feedback failure is explicitly reported as completed playback. A verified desktop
recording retains early Escape as `stopped` and preserves the aborted session,
partial answers and acquisition receipt. Direct callers retain cancellation
unless they opt into `retain_stopped_session` or are continuing a visit.
Completed and cancelled visits retire duplicate plan snapshots.

Linked continuation requires an inactive versioned recording checkpoint with
a SHA-256 match to the saved plan. Hash the intended UTF-8 bytes before
the atomic save. Check the same bounded bytes used for parsing on recovery.
Validate the acquisition identity and
completed prefix, study, protocol, participant, accessible fixation choice and
new visit number. The desktop also verifies working media against launch
digests. Never recompile or resolve seeds. A gap in started or completed IDs,
a changed receipt or plan, or finalization without remaining work cannot
authorize a continuation.

The first unconfirmed occurrence restarts with all of its pre-tasks, playback
and post-tasks. This includes an interrupted post-task even after all frames
were shown. Feedback and between-condition stages commit the occurrence for
this purpose. A stop in tutorial setup repeats practice. Later visits do not
repeat completed setup, create a new counting baseline or infer a baseline
ratio from another recording. Each recording counts only its own rows.

The child execution ID derives from the parent's UUID. Exclusive creation of
its lifetime lock prevents two linked successors. A stale claim with missing
evidence requires review. Interrupted children can themselves be continued.
Automatic notices follow the newest interruption. Manual history retains each
link, and acknowledgements remain independent. Full plans, checkpoints and
private participant results identify the parent and original offset. The
session ID `continuation-<parent execution>-<new UUID>` carries the link in
existing CSV and handoff formats. Continuations do not create a shared
whole-session report. A separate single-condition rerun never consumes the link.

Explicit operator acknowledgement is separate from completion or cancellation.
`acknowledge_condition_recovery` atomically writes versioned records under
`logs/.condition-recovery/acknowledgements/`, keyed by execution/run and bound to
the reviewed evidence snapshot. It validates current inactive evidence before writing
and preserves the first acknowledgement timestamp on retry. Original checkpoint,
acquisition, compiled-plan and research files are not changed. A partial storage
failure propagates to the caller; retry preserves already-written acknowledgements.

`query_condition_recovery` remains read-only and includes acknowledged history by
default. The automatic GUI query passes `include_acknowledged=False`, excluding
acknowledged records and their missing-original-plan notices before loading saved
plans. New executions, occurrences or updated evidence still prompt. Invalid or
unsafe acknowledgement records cannot silently suppress interruption evidence.

Trigger-output failures are interruptions, even when the runtime returns an aborted
summary. They retain the frozen plan and incomplete occurrence for recovery instead
of being retired as voluntary cancellation. A final TriggerBox reset failure retains
the playback result already returned by the engine while marking the run aborted.

The query can also inspect older `logs/acquisition/*.acquisition-v1.json` receipts.
Their ordered run IDs identify repeated occurrences, but they lack lifetime evidence
and are labelled **Session ended without completion confirmation**. The operator must
confirm that the old session is no longer running before rerunning an available original
plan. A missing saved plan remains actionable diagnostic information; the application
does not silently compile the current project to replace the missing original. An
explicit **Re-run with Current Setup** action may instead compile the surviving
condition after warning that current settings and a new random seed replace the missing
original schedule. `build_replacement_session_plan` restricts that new compilation to
one occurrence, even when the condition repeats across blocks. The replacement visit
records the newly compiled protocol and stimuli. A versioned frozen rerun requires
the same saved protocol and unchanged working stimulus files. Older frozen plans
without a recorded version retain unknown protocol provenance.

An explicit rerun selects exactly one saved occurrence, retaining its original RunSpec,
seed and pre/post tasks, and creates a new session UUID. It repeats the complete selected
occurrence, including its tasks; it does not resume a partially presented stimulus stream.
Normal participant-repeat permission, visit reservation, hardware readiness and preflight
still apply. Prior outputs remain intact, and the original run ID links the new execution
to the occurrence reviewed by the operator. No network action is part of this workflow.

Full single-condition launches save completed playback before feedback, completion
screens and shutdown, so later failures do not discard that result. Full sessions
save completed playback artifacts before post-condition tasks as well as after task
completion. Compact sessions checkpoint each completed run beneath
`logs/.task-response-checkpoints/` before post-condition tasks and feedback, and
update that run's checkpoint after its task flow completes. These atomic `.run.json`
files retain neutral execution results without raw task answers; task answers remain
in the existing incremental task journal. Each run is written independently, so later
bursts do not repeatedly rewrite all previous runs. A final `.session.json` checkpoint
records session completion or explicit interruption. Successful finalization removes
the checkpoints only after research tables and derived summaries have been written.
Interrupted or failed exports retain them for recovery; the runtime still raises the
original presentation or cleanup error if subsequent finalization also fails.

Numbered condition-history, task-response and AB-event commits are retry-safe under
the project reporting lock. They identify an execution by participant, visit and
session, plus run/response/event identity, rather than by the compiled session ID alone.
Atomic table replacement preserves legacy unnumbered rows and prior row order.
The runtime commits the completed recording receipt and closes the recovery entry
before regenerating the participant workbook or removing checkpoints. A locked
workbook still raises an export error. It leaves the completed recording and
post-question session state intact. Close the workbook and refresh participant
results. A failed research write or missing receipt still blocks that visit's
completed handoff. Rebuilding a spreadsheet cannot certify an earlier interrupted
recording. Retrying
the same numbered commit or regenerating summaries does not duplicate research rows.
Participant, group, fixation and attentional-blink exports keep the previous workbook
until its replacement is fully written. Historical session plans are read for seed
backfill only when the corresponding CSV seed is missing.

Task response exports contain stable task/step/question ids, realized option order,
module and step repetition, retry attempt, raw value, RT, mouse details, validity,
timeout/abort state, and optional correctness/score. Participant-entered text that
could be interpreted as a spreadsheet formula is apostrophe-prefixed in CSV while the
JSON/JSONL research record retains the raw value. Raw task responses are deliberately
absent from the generic Participant Summary sheet, group summaries, condition-history
rows, project files, templates, configs, and portable project bundles. The dedicated
Task Answers sheet is participant research output and may contain sensitive answers;
it and the private participant-result records stay local and outside authored
bundles/configs and data-sharing payloads.

Backward-counting modules additionally attach typed start/decrement/endpoint,
interval completion and duration, estimated steps, remainder, rate and eligible
baseline-rate comparison to those records. See [Cognitive Load FPVS](COGNITIVE_LOAD_FPVS.md)
for interpretation and abort semantics. These estimates do not verify intermediate
arithmetic or change FPVS frame/trigger scheduling.

Condition modifiers add grouping/session-baseline provenance and typed image-memory
records to the same task responses. Recognition records target/foil identity, both
orders, image paths, selected targets out of four, exact-set correctness, completion,
and RT. Incomplete responses remain unscored; study and partial selections survive
abort checkpoints. Existing compact CSV headers are migrated before appending new
columns. See [Condition modifiers](CONDITION_MODIFIERS.md) for the workflow and
project/preset ownership boundaries.

### Image order comparison

After playback, ordinary FPVS image runs update one local
`logs/image_order.xlsx` per project. Compact, full, Test Mode and standalone
launches use the same workbook. Studio no longer writes image order CSVs.
Words, masking scenes and Attentional Blink keep their existing outputs.
[Diagnostics](GUI_WORKFLOW.md#image-order-diagnostics) opens the file.

- `runtime/image_order_report.py` emits one row per nonblank image position.
  **Condition**, optional **Repeat**, **Position**, **Type** and **Reference**
  precede **Run 2** and later runs. Each condition and repeat uses its first
  complete sequence as the reference, including Test Mode. Group internally by
  stable condition ID and compiled presentation index, with chronological
  occurrence as the fallback. This keeps shuffled or selected conditions aligned.
  A run number counts complete presentations in that group, never participants.
- Compare exact relative paths and base/oddball roles, retaining duplicates.
  Display filenames as literal text. Prefix differences with
  `!`, marking missing positions, role changes and basename collisions explicitly.
  Leave cells blank for runs that do not exist. **Type** uses the reference role
  or an available role where there is no reference image.
- Incomplete attempts have separate columns and cannot set the reference.
  Report only whole on-intervals and a labeled partial interval reached by the
  software frame prefix. Mark absent evidence as **No result**. Planned but
  unreached filenames stay out of the workbook. This does not verify image bytes,
  physical display timing or dropped frames.
- `runtime/image_order_workbook.py` freezes the header and columns through
  **Reference**, fits and wraps text, preserves numeric positions and repeats,
  and filters the full sheet. Excel conditional formatting highlights nonblank
  run cells that differ from the reference. Incomplete columns highlight only
  recorded mismatches. Absence of evidence and partial status alone do not
  indicate a changed sequence. Filenames and labels never become formulas.
- `runtime/image_order_exports.py` retains the visit and run keys, evidence
  and ordered relative paths in the project's private `logs/.image-order.jsonl`.
  A shared catalog and deduplicated sequences keep repeated orders compact.
  Retries replace the same visit and run in place. Version 2 tracks workbook
  publication. Version 1 history from the compact CSV supplies the same orders.
  With no history or workbook, Studio imports an earlier wide project CSV or
  detailed visit CSVs. Source CSVs are preserved. The compact CSV by itself
  lacks the run identities needed to reconstruct history.
  Earlier compact sessions without a recorded order remain unavailable.
- The project reporting lock covers both atomic replacements. After staging
  the workbook, save history with the previous and staged file hashes before
  publishing the workbook. A missing or interrupted publication can be rebuilt.
  File identity, length and timestamp allow fast read-only lookup. Updates
  verify the prior workbook and history checksums. An unexpected edit prevents
  replacement. A blocked update retains a private pending checkpoint for the
  next launch or Diagnostics request. Report failures leave committed
  acquisition status intact and warn when the order itself could not be saved.

### Event files

Run and session `events.csv` exports include neutral stimulus columns:
`stimulus_modality`, `stimulus_id`, `stimulus_value`, `image_path`, and `text`.
`stimulus_value` is a spreadsheet convenience field derived from `image_path` for image
events and `text` for word events; role and frame timing columns stay unchanged.
Resolved presentation details remain available in `runspec.json`, the authoritative
engine input, without adding per-event styling columns or a separate replay artifact.

Studio `.fpvsconfig` export is a separate summary/interchange file built from the editable
project, stimulus manifest, and optionally an existing completed session directory. A
completed `.fpvsconfig` preserves the session seed, realized condition order, per-run
stimulus shuffle seeds, trigger schedule, display geometry, and stimulus-generation
provenance so another lab can recreate the setup. Configs omit FPVS stimulus libraries
but embed hashed modular-task media together with task definitions so those workflows
remain portable. They never contain participant task responses. A config does not
replace the authoritative artifacts under `runs/`, and runtime does not consume
`.fpvsconfig` during playback.
Both setup and completed exports use the same
[revision-2 format](PROJECT_CONFIG.md); historical readers normalize earlier
config revisions without changing internal runtime contracts.

### Attentional Blink recall results

`core.execution.AttentionalBlinkBurstRecord` is the versioned record for one burst
and its two answers. `runtime.attentional_blink_report` owns recording, read-only
queries and the explicit Excel writer; engines continue to return neutral task
input and actual stimulus onset times.

New studies bind `ab-recall` after each five-second entry. Core resolves
`t1-recall` and `t2-recall` text answer keys from that entry's actual compiled
target pair. Runtime scores them independently through the ordinary task scorer.
The participant types a digit or **unsure** on each separate screen, then presses
Enter or clicks **Next**. Raw text is preserved; scoring compares the trimmed text
with the expected digit. Saved single-choice recall tasks remain supported.
Explicit repeated-target bursts use the same questions and one unique digit per
phase. Preflight verifies every declared occurrence, omission, identity, pair index
and marker. Their burst-level observed SOA is the arithmetic mean of complete
observed T1/T2 pairs; the initial unpaired T1 and pairs missing timestamps are
excluded. No complete observed pair yields an unavailable value. Individual
onset records and event CSV rows retain all occurrences and missing measurements.
An explicit unknown answer counts as incorrect; missing, invalid or aborted
answers have null correctness and are excluded from that target's denominator.
Each SOA summary shows its separate T1/T2 answer counts. T2 recall is unconditional
on T1 correctness; the individual records support additional analyses.

Both full and compact modes write the durable
`logs/attentional_blink_bursts_v1.jsonl` journal. It checkpoints target identities
and SOA before presentation, completed stream timing before the questions, and
each answer before the next question. `load_attentional_blink_data(project_root)`
reads the latest complete checkpoint per participant, visit, session and run
without modifying the project. This preserves T1 after a T2 abort and allows
inspection of interrupted sessions. An incomplete final write, including one
cut short within a UTF-8 character, raises a visible warning. Malformed complete
records stop the read. Only physical line endings separate records. If an
append fails during flush, sync or close, finalization checks the original
file and exact submitted bytes before carrying the answer forward. The
session still reports the write failure.

Finalization regenerates `logs/attentional_blink_bursts_v1.csv` with one row per
burst. Full mode also writes session and per-run CSV/JSON copies. Generic
`task_responses.csv`/`.jsonl` exports remain available. The dedicated burst record
contains participant/visit/session/run identity, session/run seeds, condition and
trigger code, requested/achieved/observed SOA, presented digits, both responses,
correctness, response times, and completion/abort state.

`burst_number` is the one-based chronological entry number within the session;
`soa_repetition` counts entries within that SOA. `cumulative_stimulus_s` records
EEG stream time only, excluding response screens and breaks. Session/run start
timestamps retain their separate wall-clock meaning. Missing observed SOA means
actual target onset timestamps were unavailable; compiled timing is not used as
a substitute for physical measurement.

View > **T1 and T2 Accuracy...** shows SOA summaries and chronological
burst records. `write_attentional_blink_accuracy_xlsx(summary, output_path)` exports
**Accuracy by SOA**, **Participant SOA**, **Bursts** and **Read me** worksheets.
The pooled SOA rates are descriptive and answer-weighted; participant/visit rows
and individual bursts preserve the repeated-measure structure for analysis.
The GUI and workbook SOA summaries show sorted condition trigger codes from the
recorded bursts, including custom codes or multiple codes recorded at one SOA.
The View action continues to open Fixation Task Accuracy for non-AB categories.
Completed streams with valid answers remain eligible when a later answer/session
is aborted. Test IDs `0`/`00` are included in accuracy and explicitly identified in
the GUI and CSV/Excel exports, including records from older journals. General
fixation-report inclusion flags do not change this dedicated
recall report. Raw answers stay out of general participant summary workbooks.

### Attentional-blink event exports

Native letter streams use a separate `attentional_blink_stream_events_v1.csv` in
full run/session output and compact project logs. Its versioned rows add the actual
character, `base`/`t1`/`t2` phase, cycle and slot, requested/achieved SOA, and planned
plus observed timing. A missing flip timestamp stays unavailable. Session exports
carry block/order context; individual run exports join to that context using `run_id`.
For repeated-target bursts, `cycle_index` identifies each repeated pair, while
`slot_in_cycle` remains the character position within the complete burst grid.
Thus the first omitted T2 has no target row or marker, and that unpaired T1 has
no observed SOA. Each later pair retains its own observed SOA.
The existing text cache and frame loop handle native events, and preflight verifies
exact-grid exposures, complete cycles, digit/target roles, and condition/T1/T2 markers.
Post-condition task responses retain their separate clocks and exports. The default
Yes/No/Unsure question has neither a correctness label nor a recognition accuracy score.

The following image-pair export schema is retained for historical records only.
New image-pair compilation and playback are blocked.

AB run results carry optional `RunExecutionSummary.attentional_blink_onsets` records.
Each observed image onset includes its sequential event index, phase, global slot
index, frame index, and `time_s`. The engine captures the returned display-flip
timestamp at every Base, T1, separator, and T2 onset. `time_s` is relative to the
**first stream flip**, excluding warmup and pre-stream fixation. If that first flip
has no timestamp, all relative onset times remain unavailable. A missing timestamp
on a later onset leaves only that onset's time unavailable; planned timing or a
fallback clock is never substituted. Existing trigger and fixation timestamp fields
keep their established clock origins and must not be assumed to share this zero.

`attentional_blink_events.csv` is written beside each full AB run and in the full
session folder. Both full and compact sessions also append these rows to
`logs/attentional_blink_events.csv`; compact mode does not create a `runs/` folder.
The table joins the complete compiled sequence to observed onset records and includes:

- project, session, run, condition, and participant identifiers
- event index, global slot index, phase, and project-relative image path
- planned onset frame, duration frames, refresh rate, onset seconds, and duration ms
- requested and achieved T1/ISI/T2 durations, plus achieved onset-to-onset separation
  (`planned_soa_ms`)
- `presented`, `actual_onset_s`, and run-aborted status

An event not reached before abort has `presented=False` and an empty actual time.
An observed event with an unavailable timestamp has `presented=True` and an empty
actual time. These software-flip records do not measure the panel's emitted-light
onset or establish whether a participant recognized either target.

Standard runs omit the optional AB result field and produce no AB event table.
Their existing `events.csv`, fixation scoring, trigger scheduling, and export columns
remain unchanged. Editable `.fpvsconfig` and portable project bundles preserve the
AB settings and T2 source reference; bundles include the referenced image assets.

## Session mode

The supported runtime uses normal session mode. `LaunchSettings` has no production/test
Boolean gate; presentation, trigger, connected-refresh verification, and timing-QC
behavior use explicit runtime settings.

In session mode:

- runtime summaries use `run_mode="session"`
- the backward-compatible `RuntimeMetadata.test_mode` export field remains present and
  is always `false`; runtime control flow does not read it
- GUI launch fixes PsychoPy playback to fullscreen presentation
- session order is randomized within each block using the current random order seed
- ordinary start gates wait for Space or the mapped Continue button
- recording launches use the resolved project or computer-default transport, with
  BioSemi's port and baud rate owned by the project. The [trigger contract](#trigger-behavior)
  defines the oddball code and explicit override
- completion screens retain the explicit 0.5-second auto-dismiss duration
- GUI launches use report-only timing misses, a `1.5`-frame-interval miss threshold,
  strict post-settle warmup QC, a 36-frame technical warmup and production graphics-memory
  verification. The first 30 frames allow compositor settling. The remaining frames
  retain post-settle checks. The configured fixation occupies the final frames,
  so a two-second lead-in at 60 Hz lasts 120 frames including warmup. Explicit
  timing overrides require Boolean QC flags, a nonnegative integer warmup
  and a finite threshold multiplier greater than one. Invalid timing settings
  fail before recorder connection. Native scenes use their own pre-task timing.
- A run with prepared images records `runtime_metadata.image_preparation` with
  method, untimed preparation duration in seconds and distinct pixel dimensions
  (source width, source height, target width, target height). A session aggregate
  omits this per-condition field. Read the corresponding run to inspect its grid.

Windows/Linux runs and macOS source can enable the app-level Experiment Test Mode. The
GUI supplies reserved participant ID `0`, omits participant metadata and manual-electrode
updates, and skips the Recording Reminder gate. After the ordinary full-project
launch validation succeeds, the test confirmation defaults to all conditions and may
instead pass one stable condition ID into session compilation for that launch only. A
selected condition is still compiled once per configured block and keeps its normal
pre/post tasks, timing, asset preflight, and output behavior. The selection is not
saved in the project or app settings and has no dedicated compiled field; the resulting
ordinary `SessionPlan` records only the compiled entries. Production launches continue
to compile all conditions. The document launch adapter keeps the authored trigger
settings unchanged while creating `LaunchSettings` with `serial_enabled=false`,
`experiment_test_mode=true`,
`verify_refresh_rate=false` on Windows/Linux (`true` on Mac), and
`verify_graphics_memory=false`. Fullscreen playback, compilation, asset preflight,
condition/task flow, frame timing, timing warmup/QC, and normal test exports remain
active, but the result does not claim graphics-hardware qualification. The preference
is available in source and installed builds and is not persisted in ProjectFile,
RunSpec, or SessionPlan.

Compilation, session flow, scoring, and export behavior remain independent of the
retired runtime mode gate; test behavior is composed only from explicit launch options.

## Current deferrals

Still deferred after Phase 4:

- GUI project editor
- arbitrary executable/scripted task code and task controls beyond the declarative
  modular primitives
- more sophisticated balancing/counterbalancing beyond compiled `SessionPlan`
- non-PsychoPy presentation backends

## BioSemi Hardware Checklist

Use this manual checklist when validating a real lab rig:

- connect the BioSemi USB Trigger Interface
- confirm the COM port in Windows Device Manager
- start ActiView
- use ordinary recording mode; Test/Pilot deliberately sends no markers
- select the interface port, run Check Port and close Recording Setup before the
  marker test; an accessible port is not receiving-side evidence
- manually send well-separated test values `1`, `2`, `4`, `8`, `16`, `32`, `64`,
  `128`, `55`, `55`, `255`, `255` to check individual bits, high-bit codes and repeats
- confirm ActiView displays the expected trigger/status values
- retain a BDF recording and compare the received values and order with the requested
  sequence; Studio's `sent` records establish write submission only
- run one FPVS condition
- confirm `condition_start` and `oddball_onset` markers appear in the BDF/status channel
- use native resolution and a fixed approved refresh rate; disable Windows Dynamic
  Refresh Rate, VRR/Adaptive Sync, display power saving, overlays, and notifications
- use AC power/high-performance mode and close unrelated GPU- or disk-heavy applications
- confirm `graphics_readiness_status=ready`, condition-cache synchronization/cleanup
  succeeded, and `len(frame_intervals) == completed_frames`
- an `unverified` graphics status no longer aborts playback, but it remains a visible
  warning that the machine's RAM/VRAM headroom could not be fully qualified
- inspect `timing_qc_strict_violation`; a `true` value invalidates the run for timing-
  sensitive analysis even though playback safely reached its terminal boundary
- when no photodiode is available, treat flip timestamps and BDF markers as the strongest
  software evidence only: a flip timestamp marks the software/display-swap boundary and
  a BDF marker confirms marker delivery, but neither proves when the panel emitted light
- if a photodiode becomes available later, validate software flip/trigger alignment and
  panel latency on the intended display before making photon-onset claims


### AB pilot execution identity

`LaunchSettings.pilot_mode` is runtime-only and is copied to `RuntimeMetadata.pilot_mode`.
The AB-only GUI preference selects the same local hardware options as explicit testing
while retaining the normal demographic and participant visit flow. Every AB burst
checkpoint adds `is_pilot_session` and a `ParticipantMetadata` snapshot, so even a
partial pilot retains demographics and answered targets in compact mode. Old journal
rows default to non-pilot with empty demographics. Dedicated CSV/Excel output flattens
metadata into participant columns; JSON retains the typed nested structure. Pilot
does not change accuracy inclusion or the reserved test-ID convention.

## Authored stream duration reporting

Compiled streams retain optional requested seconds alongside resolved display frames.
Full-session `conditions.csv` and project-level `logs/session_condition_history.csv`
include `requested_stream_duration_seconds` and `resolved_stream_duration_seconds`.
Count-based runs, including converted projects, leave requested seconds blank.
Resolved seconds equal stream
frames divided by the compiled refresh rate. These are planned stream lengths;
see [playback cadence reporting](#playback-cadence-reporting) for measured playback.
Lead-in, participant tasks, transitions and feedback are excluded. Existing history
rows and participant/visit identity remain intact when the added columns are introduced.

## Playback cadence reporting

The optional `RunExecutionSummary.playback_cadence` records software-observed timing
for one stream, from the first measured playback flip through the neutral terminal
flip. Warmup, a pre-stream marker, and work after the terminal flip are outside that
span. The report is calculated after playback and leaves the compiled frame and
trigger schedules in effect.

| Field | Meaning |
| --- | --- |
| `status` | `measured`, `incomplete_playback`, or `incomplete_flip_timing`. |
| `expected_duration_s` | Compiled stream frames divided by compiled refresh rate. |
| `observed_duration_s` | Duration between the first and terminal measured flips. |
| `duration_error_ms` | Observed minus expected duration. A negative value means playback ended ahead of the compiled timeline. |
| `observed_refresh_hz` | Completed stream frames divided by observed duration. |
| `observed_oddball_hz` | Number of oddball intervals divided by the measured flip span between the first and last compiled `oddball_onset` frames. Available for regularly spaced oddball schedules with at least two onsets. |
| `earliest_offset_ms`, `latest_offset_ms` | Minimum and maximum signed phase offsets at stream frame boundaries relative to the compiled timeline, starting from the first flip. |

Incomplete playback, missing flip measurements, or fallback timestamps leave the
observed values unavailable. Full export keeps the object in `run_summary.json`.
The same fields appear with a `playback_cadence_` prefix in full-session
`conditions.csv` and in `logs/session_condition_history.csv` for both export modes.
Historical runs and engines without the summary leave the added fields blank.

For example, the expected duration for 7,200 frames at an authored 60.02 Hz is
approximately 119.960013 seconds. Comparing that result to a 120-second external
target is a separate calculation from the exported difference against the compiled duration.

Single-frame timing QC still flags long intervals. Cadence can show a persistent
rate difference across a complete run even when no single frame misses its threshold.
The reported rates are timing evidence. The protocol and analysis targets remain
the fixed configured frequencies. The software flip clock measures delivery in
Studio's timebase. Qualifying the physical display rate requires measuring light
onsets against an independently calibrated timebase.

## Mixed session flow

A [mixed visit](SESSION_PLAN.md#mixed-fpvs-and-masking-visits) uses one session
and one refresh preflight. Ordinary FPVS runs come first. Runtime honors each
entry's `show_condition_start_gate`, including instructions on a simple condition.
A counting baseline precedes the first run when required. Study and recognition
screens stay paired around their own stream. Masking entries use their authored
introductions, timed fixations, questions and closing screens.

Before participant input, `masking_report.py` checkpoints the compiled scene plan.
Only runs with a `scene_stream` contribute masking trials and scene events.
Both full and compact exports retain planned frame events, exact visual properties
and available execution evidence. The task response log covers the whole visit.
Unmeasured display-onset timestamps stay empty. See [Masking](MASKING.md) for
source fidelity and the visible acceptance path.

Exact single-run recovery keeps the selected run's schedule and tasks. Recovering
an ordinary entry clears the visit's masking flow flag so the participant gets a
completion screen. Recovering a masking entry keeps authored flow. A mixed
`1.9.0` plan projects to `1.5.0` for a recovered entry without post-question
context. Coverage lives in `tests/unit/test_mixed_participant_runtime.py`.

## Condition presentation identity

New ordinary-only sessions carry chronological per-condition presentation index/count in
SessionEntry. Full `conditions.csv` and project `session_condition_history.csv` expose
that identity separately from block/global order and task-module repetition. Each
presentation runs the existing task/transition flow independently; requested stream
seconds apply once per entry. Exact-occurrence recovery retains the original index and
total, while historical plans without those fields remain readable.

## Independent randomization provenance

Ordinary-only sessions and results preserve the overall reuse mode, optional per-category
`randomization_modes`, resolved condition-order,
stimulus and fixation root seeds and algorithm version. Full/compact condition/history
exports also retain `condition_order_randomization_mode`, `stimulus_randomization_mode`,
`fixation_randomization_mode` and derived `stimulus_order_seed`, `fixation_count_seed` and
`fixation_onset_seed`. Root values describe the participant launch; derived values describe
one chronological condition presentation. Completed configs use the compiled snapshot,
not later document edits. Older rows/artifacts without these fields remain readable.
Raw task-response exports retain their existing repetition semantics.

Runtime verifies provenance and plays concrete schedules. Fixed seeds may yield the
same compiled session ID across participants; checkpoints, acquisition evidence and
numbered exports retain participant/visit/execution identity, preserving separate records.
Recovery uses retained seeds/events and never resolves a fresh triplet for an exact rerun.

## Saved-order provenance

Compiled sessions, schema1.4 session results, full/compact condition/history CSVs and
completed config snapshots record the actual `ordering_policy`. Historical configs
introduced it in revision 1.13; current exports use the shared format.
`saved_no_adjacent`
identifies an exact chosen list; `pooled_no_adjacent` identifies seed-generated order.
The condition-order seed remains provenance and does not alone describe a manually
arranged list. Entry order and chronological condition presentation identity are retained.
Older result/config formats remain readable and omitted source fields stay omitted.

## Readable post-condition responses

Explicit Post-condition Questions retain their original compiled context and existing
answer journals in both export modes. If the final line lacks its newline, the
reader can still recover complete answers. Further appends stop for review so a
new answer cannot become part of an unfinished one. A run can hold one
unbuffered reader to check the final byte. On Windows it permits renaming the
file. Direct replacement can require closing the reader at the end of the run.
After an append error, retry a deferred answer only if the same file grew by
zero bytes or exactly one matching line. Sync a complete line without writing
it again. If a backward-counting completion update writes zero bytes, keep
the recorded start without adding a completion or notifying twice.
Full diagnostics also derives project-root `post_condition_responses.csv`
outside playback; compact mode uses the Task Answers workbook sheet and leaves any
older CSV untouched. Explicit Rebuild responses remains available in either mode.
The CSV separates stream completion, question status and session finalization; locked
views preserve prior data. Original journals remain canonical and never enter authored
bundles/configs or generic summaries. See
[Post-condition Questions](POST_CONDITION_QUESTIONS.md) for schema, identity, recovery,
privacy and visible acceptance details.
