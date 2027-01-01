# Engine Interface

The engine layer is the only place that may talk to presentation backends such
as PsychoPy. Runtime owns flow and calls engines through
`src/fpvs_studio/engines/base.py`.

## Boundary Rules

- Runtime passes compiled `RunSpec` objects and project roots into engines.
- Engines render transition, instruction, break, feedback, completion, and
  condition playback screens.
- Engines render one fixation tutorial practice attempt when runtime asks for it;
  runtime owns the tutorial state machine and metrics.
- Condition-start transition screens are manual participant gates: runtime passes
  `continue_key="space"` and engines render `Press Space to begin.`
- Engines may receive runtime options, but runtime-only options must not be
  persisted into `RunSpec`.
- Engines may report the active session window size so runtime can block launches
  whose configured display resolution does not match the actual fullscreen display.
  PsychoPy's NumPy dimensions are accepted on all platforms; Mac reports realized
  backing pixels. The explicit use-current-resolution policy remains unchanged.
- Engines expose a neutral refresh-measurement method. PsychoPy implements it with a
  temporary fullscreen probe window; measured values do not leak PsychoPy types across
  the engine boundary. Runtime combines that stability observation with the exact
  Windows rational display mode; engines do not classify `59.94` versus `60`.
  Runtime owns one explicit fullscreen refresh measurement per verified launch.
  All probe and playback windows use `checkTiming=False` to prevent PsychoPy from
  running another measurement inside each constructor. The explicit probe still
  calls `getActualFrameRate`. On Mac, runtime owns the bounded refresh subprocess.
  Frame-based timing QC remains active independently of constructor settings.
  `psychopy_macos_display` bounds the backend's DisplayLink polling without disabling
  synchronization and selects foreground `event` keyboard input for Mac Test/Pilot.
  Missing callbacks fail explicitly; Windows retains its original backend/input path.
  The Mac keyboard adapter replaces only the returned device's event dispatcher:
  it delivers every queued string key name to PsychoPy's existing parser and receiver.
  This avoids the legacy dispatcher's timestamp-pair name mismatch and dropped batch
  entries. Foreground muting, response filters, clearing and clocks remain intact;
  no keyboard class or Windows dispatcher is patched.
- The Windows [Display Timing diagnostic](RUNTIME_EXECUTION.md#display-timing-diagnostics)
  is independent of launch verification. `engines/display_probe.py` uses the
  presentation thread, fullscreen window factory and graphics lifetime. It checks
  the live HWND, native mode and drawable size at both ends. It collects only
  neutral flip timestamps, the blanking and Pyglet requests and, when supported,
  the current WGL swap interval. Esc or cancellation discards partial results.
  Window and cursor cleanup runs on the owner thread after every exit.
- PsychoPy imports must remain lazy and local to engine implementations.
- Windows/Mac window creation resolves the runtime device identity against Pyglet's current
  screens for both refresh probing and session playback, explicitly using the Pyglet
  backend. With no explicit selection,
  it resolves the native primary monitor. Missing or ambiguous selections fail before
  PsychoPy can silently substitute screen zero. Selection remains a launch option,
  outside compiled schedules. See [runtime display policy](RUNTIME_EXECUTION.md#session-flow).
  Windows checks the actual window handle with `MonitorFromWindow` and
  `GetMonitorInfoW` before and after measuring and at playback opening.
  A verified launch also compares the selected native mode at each opening.
  Stimulus geometry and resolution checks accept NumPy drawable sizes. An
  unusable viewport fails explicitly. Fixed physical calibration remains in
  force unless the study uses the current display resolution.
  Mac additionally confirms actual NSWindow placement and realized backing dimensions
  before the first flip; mixed-DPI cached metadata is refreshed through the existing
  nonexclusive backend resize path and revalidated.
- Engines return core-owned execution summaries; exporters stay outside engine
  code.
- Production playback requires a backend declaring `emits_external_markers`; the legacy
  `emits_hardware_triggers` property remains compatible for existing serial adapters.
  Unicorn UDP declares external output without claiming a direct hardware connection.
  The unchanged flip callback submits one prepared marker at each compiled event;
  payload preparation, receiver qualification and acquisition exports stay outside it.
  Test/Pilot uses null output. Neither capability nor a successful send establishes
  receiver delivery or EEG sample timing. See [Runtime execution](RUNTIME_EXECUTION.md#trigger-behavior).
- Runtime may pass one `ResolvedTaskStep` at a time to `render_task_step(...)`.
  Engines return `TaskEngineInput`; they do not own module ordering, repeats, retries,
  branching, validation, scoring, abort policy, or response export.
- Native scene runs use `prepare_condition(...)` before their timed pre-task screens.
  The engine retains one prepared condition until `run_condition(...)` consumes it,
  then releases it normally; abort/session close also releases unconsumed resources.
  Scene playback adds no ordinary blank warmup. Timed scene task screens receive
  resolved frame counts; terminal screens clear at their duration boundary. See
  [Masking](MASKING.md) for the authored flow and checkpoint timing.
- `ResolvedTaskStep.font_family` is the engine-neutral Arial/Open Sans choice compiled
  from the authored step. An engine must use it consistently for every text surface in
  that step; it must not substitute a machine-dependent font path into the contract.
- Engines apply compiled image/word transforms and geometry at presentation time. They
  must not write transformed stimulus assets or infer authoring inheritance.
- Experimental attentional-blink playback expands a target-pair slot into contiguous
  T1, Base-image separator, and T2 events. Engines follow each event's compiled onset
  and duration; they do not divide the slot again. Resolve image geometry through
  `core.run_spec.event_presentation`, including the separate T2 source resolution in
  resource preparation and graphics-budget estimation. The full contract lives in
  [RunSpec](RUNSPEC.md#experimental-attentional-blink-slots).
- Engines apply sinusoidal contrast only when the explicit compiled image presentation
  mode requests it. The envelope is core-owned and frame-count-derived; engines must not
  infer it from the full-cycle on/off split or recompute it from a nominal frequency.
  For unmasked images on solid neutral gray (`#808080`), keep PsychoPy's original contrast assignment.
  For any other presentation background, set image opacity to the same sample
  before drawing over the selected background. For an opaque source and sample `a`,
  the expected RGB channel is `background × (1 − a) + image × a`, subject to
  framebuffer rounding. Fixation draws separately. A non-gray background can
  introduce luminance or color modulation. This is not a luminance calibration.
- For [image apertures](RUNSPEC.md#image-apertures), cache an 8-bit mask per
  rendered size during preload. Multiply source opacity by the mask after
  cropping and Lanczos sampling, then upload the resulting RGBA image once.
  Preload may reuse its detached RGB or RGBA pixels. Keep the shared mask
  and any caller-owned preview pixels unchanged.
  On the actual output grid, reject an entirely zero mask. Also reject a
  mask that takes an image with nonzero alpha to zero alpha everywhere.
  Report the affected file and release prior uploads before any stimulus
  draws or condition markers. A source that already has zero alpha is
  distinct from visibility loss caused by the aperture.
  Include mask workspace in CPU readiness. Do no mask generation or image I/O
  on timed flips. Sinusoidal modulation sets image opacity even on neutral gray.
  Pixel weight is prepared alpha times temporal opacity. Use ordinary image
  draws on continuous and 50% Blank on-frames. Off-frames expose the display
  background. Draw fixation separately at its authored contrast.
- Saved [Gaussian backgrounds](RUNSPEC.md#optional-image-backgrounds) use one extra
  condition-local RGB texture, included in the graphics budget, priming barrier
  and cleanup. Generate the stationary fields at drawable resolution during
  preparation. Varying gray uses one 2×2 white texture at signed contrast
  `2 × level / 255 − 1`. Bind background then image before playback, keeping
  fixation last. Draw the field through blank frames and contrast troughs,
  even with a neutral gray project default. Warmup and the lead-in use the
  first sample. The measured offset uses the last displayed sample. There is
  no extra swap, marker, file read or sampling in the timed loop. Questions,
  instructions and practice screens keep their existing backgrounds.
- A compiled pre-stream fixation phase is rendered after the participant gate and
  before the stream clock starts. The optional fixation lead-in marker is queued
  on the first flip that draws visible fixation. The condition start and first
  base stimulus share the stream frame zero flip. Opted-in AB distractor marking
  uses one neutral flip at compiled frame `-1` for its condition start. Stream
  frame zero follows with its distractor marker. See [RunSpec](RUNSPEC.md#triggerevent).
- A PsychoPy condition may not begin until every unique render variant and both
  immutable fixation colors have been created, drawn once to force deferred upload or
  glyph work, the back buffer has been cleared, and queued GPU work has completed.
  Conservative RAM/graphics-budget checks run before and after upload. A measured
  rejection blocks frame zero; unavailable or ambiguous telemetry proceeds as an
  explicit `unverified` warning and does not claim hardware qualification.
- The engine owns exactly one condition cache at a time. It releases textures, masks,
  pixel-buffer objects (PBOs), legacy display lists, retained in-memory crops, prepared
  draw plans, and strong references, then calls `glFinish()` after deletion before
  runtime can advance. Cleanup failure closes the graphics context and surfaces an error;
  it is not treated as a successful release.
- Each PsychoPy window belongs to its presentation thread. The Pyglet adapter in
  `psychopy_graphics_lifetime.py` guards texture and buffer finalizers: collection on
  another thread, or after the originating window closes, queues deletion in the
  shared object space instead of issuing native GL calls. Context activation drains
  those queues before resource preparation, after untimed screens and before close;
  no new collection or deletion barrier runs inside condition playback or between
  an authored timed scene fixation and its prepared stream. Late references retained
  by exception tracebacks remain guarded after close. Python's process-wide garbage
  collection policy is otherwise unchanged.
- Engine exception boundaries release completed traceback-frame locals on the
  presentation thread before closing the context or delivering errors to the GUI.
  This covers failed PsychoPy window construction for both experiment playback and
  refresh-rate measurement, as well as stimulus constructors with their own
  display-list finalizers. Objects held by those frames can be released on the
  presentation thread while preserving the original exception and stack locations.
- Transition, feedback, break and completion screens create their heading, body and
  footer stimuli once per screen, update the countdown only when its displayed text
  changes, and release them on continue, cancellation and exceptions. They never
  allocate a replacement set of text stimuli on every display refresh.
  Their heading, body and footer flow as separate measured blocks using pixel
  units and top anchors. Wrapping follows the actual viewport with screen margins;
  rendered bounds determine spacing instead of fixed vertical offsets. Layout
  recomputes when the viewport or countdown text changes. Font fitting stops at a
  readable minimum (16 px footer, proportionally larger heading/body); content
  that still cannot fit raises an actionable error rather than clipping or adding
  pages. Authored text, continuation keys and countdown behavior remain unchanged.

## First Files

- Interface: `src/fpvs_studio/engines/base.py`
- Registry: `src/fpvs_studio/engines/registry.py`
- PsychoPy implementation facade: `src/fpvs_studio/engines/psychopy_engine.py`
- PsychoPy helpers:
  - `src/fpvs_studio/engines/psychopy_loader.py`
  - `src/fpvs_studio/engines/psychopy_graphics_lifetime.py`
  - `src/fpvs_studio/engines/psychopy_tasks.py`
  - `src/fpvs_studio/engines/psychopy_task_cursor.py`
  - `src/fpvs_studio/engines/psychopy_text_screens.py`
  - `src/fpvs_studio/engines/psychopy_stimuli.py`
  - `src/fpvs_studio/engines/psychopy_preload.py`
  - `src/fpvs_studio/engines/psychopy_timing.py`
  - `src/fpvs_studio/engines/psychopy_metadata.py`
  - `src/fpvs_studio/engines/psychopy_window.py`
  - `src/fpvs_studio/engines/psychopy_triggers.py`
  - `src/fpvs_studio/engines/graphics_readiness.py`
  - `src/fpvs_studio/engines/windows_graphics_budget.py`
- Runtime caller: `src/fpvs_studio/runtime/launcher.py`
- Boundary test: `tests/unit/test_import_boundaries.py`

Keep `PsychoPyEngine` as the public implementation surface. Prefer adding or editing
focused helper modules for lazy loading, text screens, stimuli, timing, metadata, window
construction, or trigger behavior before expanding the facade. Avoid splitting the frame
loop unless the new seam has focused tests and preserves frame-accurate behavior.

PsychoPy stimulus preparation occurs automatically after the participant's Space gate
and before technical warmup or timed playback. Image and text objects are keyed by their
complete resolved render identity, including role transform and resolved word height,
so the frame loop only invokes preselected bound draw calls. Horizontal and vertical
mirrors use PsychoPy's native flip properties; 180-degree rotation uses native
orientation.

For `lanczos_v1`, `core/image_layout.py` resolves the integer display size using
the configured visual angle, physical screen width, viewing distance and either
the calibrated pixel width or the active drawable width. Cover crops once at
source resolution. Pillow prepares one detached image for each render identity,
using Lanczos only when dimensions differ. No source or derived asset changes.
For unsigned 16-bit grayscale PNG inputs, the 8-bit texture uses the nearest
level over the fixed 0–65,535 range. A transparent gray is matched at source
precision before quantization. Equal source shades therefore remain equal
across images, even when their individual contrast ranges differ.
A half-pixel offset toward the positive axis when viewport and target parity
differ keeps the ordinary image's edges on pixel boundaries. PsychoPy uses
one texel per pixel with interpolation disabled. Native scenes use their own
monitor transform to prepare textures while preserving authored position, size,
units, color and interpolation.

One CPU reader lets the presentation thread show a single static wait message
if an image read or preparation batch is slow. It owns no Qt or OpenGL objects.
Each read joins before upload. The reader stops before warmup or any timed
scene fixation. The memory check accounts for decoded sources, transient
filtering work, retained prepared images and target-sized GPU resources.
Priming, GPU synchronization, post-upload checks and cleanup remain mandatory.
The engine performs no file reads, resizing, texture creation or progress
notifications for images inside the timed stream.

Before creating either the temporary refresh probe or the session window, the PsychoPy
helper queries the selected Pyglet screen and passes its native pixel dimensions as the
fullscreen `size`. This avoids PsychoPy interpreting its own `800x600` constructor
default as the requested fullscreen size. Windows/Linux retain warning-only sizing
delegation if enumeration fails. Mac requires known logical screen dimensions and
uses a borderless desktop-sized window at `(0, 0)` with Retina backing pixels, rather
than Pyglet's exclusive capture/shielding path. Actual backing pixels must still match
the local calibration. No system display mode is changed.
The Mac adapter changes PsychoPy's coordinate-only `useRetina` flag after the native
surface is realized, before creating stimuli. This removes the dependency's second
factor-of-two transform; pixel, normalized, height and mouse conversions share the
same backing-pixel convention. The constructor still requests Retina backing storage,
and framebuffer size/content scale are unchanged. App-scoped HideDock/HideMenuBar
options provide fullscreen presentation and restore on every exit without capture
or disabled recovery shortcuts.

Production launch settings enable graphics-memory verification. The engine rejects
known software renderers and uses Windows DXGI per-process budgets plus physical-RAM
availability with conservative headroom and estimation factors. When multiple DXGI
entries could represent the active OpenGL renderer, every compatible candidate must
pass; the engine does not guess one. Missing/failed telemetry is `unverified`, not a
pass: playback continues after the resource-preparation barrier, while the uncertainty
is written to run/session warnings and readiness metadata. Known software rendering or
measured insufficient graphics/system-memory headroom remains a pre-onset rejection.
Experiment Test Mode can explicitly disable this machine qualification without claiming
timing-valid hardware.

The prepared cache spans both kinds of memory used by real presentation hardware:
decoded/retained process data in ordinary system RAM and uploaded OpenGL textures in a
discrete GPU's VRAM or an integrated GPU's shared system RAM. Cleanup deterministically
releases FPVS Studio's process-owned objects and graphics handles. It does not attempt
to purge Windows' global filesystem page cache, which is outside the process and can be
reclaimed by the operating system.

OpenGL does not provide a cross-driver promise that these uploaded textures stay pinned
in VRAM for the whole condition. The driver still owns residency decisions; the engine's
strong references, pre/post memory checks, priming draws, and synchronization are the
available software controls.

The readiness barrier means image decoding, stimulus construction, initial draw/upload,
and queued GPU work finish before frame zero. The production memory gate runs before and
after upload; measured insufficiency rejects launch, while diagnostic uncertainty is
preserved as `unverified`. This removes those known jobs from the timed loop, but it
cannot control later operating-system scheduling, graphics-driver behavior, display
scanout, or physical pixel response.

The timed plan is compiled before frame zero: stimulus/fixation draw selection,
sinusoidal image contrast operations, and trigger lookup do not traverse validated
models per frame. During playback, Python GC is paused, interval/key/target data is
collected as primitive values, and core result models are constructed after the
terminal flip. Default and target fixation crosses are separate pre-primed stimuli, so
changing the secondary attention task does not mutate a PsychoPy property on every FPVS
frame. Peripheral layouts bind default and changed rectangles in drawable pixels
before playback. Bars extend along both opposite edges. Border corners belong
to the horizontal pieces so the four rectangles meet without overlap. All parts
of a cue draw before the same flip. The prepared plan selects a bound draw
for the frozen region and captures the onset for distractors as well as targets.
Practice takes an optional `practice_cue` and reports whether a key was pressed.
Runtime decides whether pressing or withholding was correct.

Only PsychoPy's PTB and ioHub keyboard backends provide fixation timestamps used for
same-clock RT scoring. The `event` or an unknown backend uses whole-condition frame
fallback. Runtime exports both the detected `keyboard_backend` and the resulting
`fixation_rt_scoring_source`; the engine does not silently treat an `event` timestamp as
hardware timing.

After the last compiled frame, the engine performs one neutral background/default-
fixation flip. This offset boundary is not a `RunSpec` frame and emits no trigger. It
removes the final image in continuous mode, closes the final blank in 50%-blank mode,
captures responses made during the last frame, and supplies the missing duration for
that frame. The final `frame_intervals` list therefore covers every completed compiled
frame.

During playback, Studio captures intervals from PsychoPy's returned flip timestamps
with PsychoPy's optional interval recorder disabled. The separate refresh probe uses
PsychoPy's own recorder. Studio evaluates and reports playback timing after the run.

After playback, the engine derives the optional `RunExecutionSummary.playback_cadence`
from the measured stream flips, beginning at frame zero and ending at the neutral
terminal flip. Warmup and any pre-stream marker flip are outside this span. A
missing measured boundary leaves the cadence unavailable even if another timing
consumer can use a fallback timestamp. See [playback cadence reporting](RUNTIME_EXECUTION.md#playback-cadence-reporting).

Without a photodiode, returned flip times and recorded trigger markers are software and
electrical evidence, not proof of photon onset. They cannot measure panel scanout or pixel
response latency, so the engine must not claim physical display-onset accuracy from them.

### Bench-only optical marker

For an explicit timing launch, `core/optical_marker.py` indexes the compiled image
onsets and trigger roles. It never modifies `RunSpec`. Only an unambiguous marker
at the exact onset frame with the expected role supplies a code. The optional
condition-start pulse requires a mapping at frame zero. Every-stimulus pulses can
include base images without codes. Frame alternation starts white and uses both
edges throughout stimulation, including blank halves. The pattern does not sample
the image contrast or establish when its content becomes perceptible.

The separate waveform option precomputes grayscale values from the same
sinusoidal contrast schedule as the image. The marker plan stores the
commanded intensity per frame. Waveform recording requires at least eight
images and a unique condition-start trigger. Analysis uses a continuous
analog signal with that code on the same sample clock. The built-in 6 Hz
test compiles temporary images through the ordinary FPVS pipeline. No
detector processing or reporting runs inside the playback loop.

`engines/optical_marker.py` maps the patch into the actual framebuffer. Its
top-left coordinates, dimensions and edge inset use backing pixels. The other
axis is centered, rounding toward the top or left by at most half a pixel.
Prepared image and fixation bounds are checked on this grid. A scissored color
clear draws a solid patch after the other layers and restores the previous
clear color and scissor state before the existing flip. It needs no texture,
extra swap, timed allocation of graphics objects or additional trigger. The
command on every Windows handoff swap, warmup, fixation lead-in and offset flip
is black. Instructions, practice and loading screens are outside this window.
A dark pulse needs a bright background, so inversion is restricted to oddballs
without a frame-zero pulse. Its first bright boundary is outside the pulse set.
An edge at the terminal offset is outside steady stimulation.

The desktop Qt preview and optional Windows PsychoPy preview share the same
untimed setup sequence. The default holds black and white for two seconds
each, then changes level once per second for six seconds starting with black.
Steady black, steady white and slow alternation remain available separately.
Each preview closes after ten seconds, Escape or cancellation. No trigger
backend opens. The operator must still check the patch and detector on the
physical display, including scaling, overlays or occlusion outside Studio.

## Controller navigation

Qt and PsychoPy use the same optional Windows Continue mapping. Each eligible
untimed page starts disarmed, requires a neutral sample, then accepts a single
mapped button. Chords and holds require another release. Qt stops its timer
on answer or teardown. PsychoPy reads only on navigation pages after flip.
Instruction and study advances retain the input label `gamepad-continue`.
Timed pages, questionnaires, raw keys, researcher overrides, practice responses
and stimulus presentation do not poll this mapping. A read failure leaves the
displayed keyboard shortcut active. For GUI visits the worker passes its
navigation state into the Qt stage before thread transfer. On controller
loss, transition screens give keyboard guidance and the visit disables
further Continue polling. Detection answer input retains its own preflight
and disconnect failure behavior.

The optional workstation response map is separate from Continue and detection.
A task button passes its assigned logical key to Qt or PsychoPy only when
the current raw-key, choice or rating step accepts that key. Both engines
preserve auxiliary key semantics. No operating-system key events are generated.

During scored fixation and its tutorial a visit-scoped sampler reads the
controller off the presentation thread. A read must begin after the first
stimulus flip and finish before the terminal boundary to qualify. The engine
stores a monotonic clock reading immediately after each flip returns in a
preallocated buffer. It resolves the displayed frame for each observation
after the timed loop. No input callback runs on flip. The existing keyboard
clock, terminal flip, trigger path and compiled response windows stay intact.
See [Windows controller timing](RUNTIME_EXECUTION.md#windows-controller-timing).

## Windows Studio participant pages

Experimental Windows GUI launches use `ParticipantEngine` with a per-visit
`QtPresenter`. The registry, CLI and Mac process retain their existing
PsychoPy path. Runtime only sees the engine contract. It preflights the
selected display once per visit, even if the native window is reopened.

- `gui/participant_appearance.py` snapshots the verified project's defaults,
  designs and slot identities at launch. Unattributed schedules cannot inherit
  today's design. Validate approved font files before launch and register
  families on the GUI thread. Generic transition pages inherit the project
  background, font and accent, with a readable fallback for a low-contrast
  prompt. The masking scene background takes precedence over the project
  background on its task pages. Explicit page designs take priority. `participant_pages.py` projects a resolved step onto the designer's
  layout. Exact positions use calibrated physical pixels. Shuffled content uses
  the realized order. Stable answer IDs survive changes to position or styling.
  [Older exact task screens](FRONTEND.md#visual-designer) use the same generated
  layout as Setup. Text controls can grow to fit, and recognition distractors
  receive the same visual treatment as targets. Only eligible items can be
  recorded. Compiled schedules and response rules stay independent of layout.
- The worker decodes contained media and submits one page at a time. The GUI
  thread creates the view, checks fit and waits for exposure, focus and a
  frame swap on the selected display. It ignores input until all three hold.
  Task reaction time starts there and uses the application monotonic clock.
  Keyboard duration requires an observed release. Mouse coordinates use
  physical pixels from the center with positive Y up. These event times do
  not measure light onset or share the stimulus or trigger clock.
- The GUI retains an opaque layer during handoff. The worker creates and
  verifies the PsychoPy surface before preparation and normal warmup. Native
  fixation practice and passive frame-counted scene steps stay on that
  surface. No GUI request belongs between timed fixation and frame zero or
  inside the stream. Before a live return page can receive input, the worker
  destroys the exclusive fullscreen window and checks its handle. Windowed
  diagnostics can hide and reuse a verified inactive native window.
- The first answer, cancellation or deadline resolves the request once.
  Deadlines conceal the content during checkpointing. An interrupted edit
  returns partial values to runtime. Lost focus, a removed display or an
  unsafe handoff stops presentation. A failed fit or missing asset raises a
  visible error without switching renderers.

For a visible check, use a disposable Windows Test Mode project with log-only
markers. Assign **Remember four images**, a rating and a short answer. Give
the rating a distinct background. Study the pictures, run the short stream,
revise a selection and submit four targets. Check the saved score, rating
and text. Repeat with Escape before and after the stream and confirm that
only one partial result is retained. Repeat a launch after interruption.
Use the registered `test_participant_playback.py`, `test_participant_input.py`
and `test_participant_pages.py` for visible Qt coverage and
`test_participant_engine.py` for the worker and graphics lifetime.

## Explicit detection trials

A detection RunSpec requires runtime-provided `DetectionHooks`. PsychoPy
retains the native window, keyboard and prepared image resources for the
condition. Each trial closes on its own offset flip. Trigger draining,
the self-paced prompt, answer recording and preparation for the next
trial take place outside measured image intervals. The engine returns
a raw decision to runtime. Optional hook labels identify XInput buttons
on the prompt. Raw button numbers still identify the control in the CSV.
Only runtime scores and writes the response.
Regular participant pages before and after the condition keep the existing
Qt handoff. Ordinary conditions require no hooks.

## Modular task rendering

The following details describe the PsychoPy renderer. For live Windows GUI
task pages see [Windows Studio participant pages](#windows-studio-participant-pages).

Runtime converts authored degrees into nominal task pixels. Window-height fractions
and responsive grids use the realized presentation viewport when available.
Responsive grids bound image and shape sizes and text wrapping to their cells.
Before the first flip, the PsychoPy task renderer uniformly reduces positioned
content that exceeds the viewport's usable area, including choice hitboxes and
positioned prompts. The same fit applies in Test/Pilot and recording. Timed FPVS
stimulus geometry uses its own calibrated rendering path.
The task renderer supports instructions, study displays, single/multiple image or text choices,
short/long text, numeric input, rating scales, raw keys, and unskippable timed feedback.
It applies the resolved Arial or Open Sans family to headings, prompts, item and option
labels, editable response text, validation messages, submit controls, and footers. Arial
is the compatibility default. Open Sans is loaded from FPVS Studio's bundled regular
font and registered with both the Pyglet `TextStim` path and PsychoPy `TextBox2`; the
renderer does not rely on a host installation. It prepares task images through
contained project-relative path resolution and returns stable selected ids plus raw
key/text/numeric and mouse/RT details. It uses native editable text controls for shifted
characters, Unicode, and multiline long text; long text submits through the visible
Submit control. Task clocks and keyboard clocks reset and carried events clear on the
first task flip, without altering the FPVS run clock, compiled frame sequence, or
flip-locked trigger schedule.

Pyglet task screens retain native mouse presses and their pixel positions until the
renderer consumes them, including a press and release delivered between polls. Capture
is armed as the first visible-flip callback, before keyboard clearing can dispatch
more native events. Pre-swap clicks remain ignored. Capture passes events through to
PsychoPy controls and is removed on every exit. Recognition selectability and
submission rules stay authored.
Capture uses the presentation window's native event pump without reading PsychoPy's
separate legacy mouse state. Each press uses current window dimensions and content
scaling so its hit-test coordinates match the visible choice after a resize or DPI change.
This path is shared by image/text single choice, multiple choice and rating screens
from any condition modifier, plus editable-text submit controls.

Text-choice hit testing accounts for left/right alignment inside Pyglet's wrapping
frame and for overflowing lines, using the actual rendered content width. The native
containment check retains ownership of vertical bounds; image/shape and ordinary
centered text tests are unchanged. Missing aligned-text metrics fail explicitly.

Cursor presentation is engine-owned. Windows/Pyglet mouse-response screens use a
high-contrast `ImageMouseCursor` drawn into the presented frame, covering both local
and remote viewers without depending on a hardware cursor overlay. Pyglet retains
ownership of pointer coordinates, motion, scaling, focus/leave handling and native
cursor bookkeeping; click capture and hit testing are unchanged. Other platform and
backend paths retain their native pointer behavior. Projects store no cursor setting.
Pyglet draws the pointer on texture unit 0 and restores the preceding texture state.
This keeps the pointer visible after PsychoPy draws shapes, including the Colors
identification choices in Masking. This repair is included in Studio 3.1.1 source.

Each response screen restores its previous cursor and visibility on completion,
Escape, rendering errors and input-setup failures. The pointer's owned texture is
created and released on the presentation thread, with cursor restoration and texture
cleanup attempted independently. Unsupported software-cursor setup fails explicitly.
Timed feedback and FPVS playback do not install a software response cursor.
Regression checks cover repeated recognition/feedback transitions and queued clicks.
Visible acceptance requires an actual moving pointer and aligned clicks; neither
`mouseVisible=True` nor Windows `CURSOR_SHOWING` proves that the participant sees it.
Session and refresh-probe teardown explicitly restores visibility before closing the
native window, including after setup, measurement or graphics-cleanup errors. This
avoids relying on PsychoPy's restoration after backend teardown, which can fail first.
Window close is still attempted if pointer restoration fails; that failure is logged
and propagated when close succeeds.
The native capture repair first shipped in Studio 2.5.0; Library compatibility guards
are documented in [Experiment Library](EXPERIMENT_LIBRARY.md).

Each task screen reuses its text and controls across frames, updating them when the
response, selection or validation state changes. Task graphics use the same
deterministic texture, pixel-buffer and display-list cleanup as condition stimuli.
Cleanup runs after completion, cancellation and rendering errors, rolls back partially
prepared item sets, and attempts every item without replacing an existing presentation
error. Input-state restoration covers setup failures too and attempts every restoration
even when another cleanup step fails. Numeric input rejects NaN, infinity and overflow before
step validation or result construction, allowing the participant to correct the entry.
