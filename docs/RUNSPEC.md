# RunSpec Contract

`RunSpec` is the compiled execution plan for one FPVS condition run.

Modular pre/post condition tasks are deliberately excluded. They compile onto the
containing `SessionEntry`, so questionnaire clocks, retries, response collection, and
branching cannot mutate FPVS frame or trigger schedules. `compile_run_spec(...)`
therefore remains a compatible stream-only API.

It stays intentionally separate from:

- editable project models in `ProjectFile`
- multi-condition session ordering in `SessionPlan`
- runtime execution results in `core.execution`

## Compile flow

```text
project.json -> ProjectFile -> compile_run_spec(...) -> RunSpec
project.json + session settings -> compile_session_plan(...) -> SessionPlan
SessionPlan -> runtime session flow -> engine.run_condition(RunSpec, ...)
```

Both compilation entry points validate the entire project's locked experiment
category before selecting conditions. FPVS Oddball Paradigm cannot contain active AB timing
or T2 assignments; Attentional-Blink cannot contain ordinary oddball conditions.
Selecting a compatible subset cannot bypass this check. FPVS remains an unsupported
placeholder. See [Experiment categories](EXPERIMENT_CATEGORIES.md) for legacy
classification and explicit separation. Compiled contract versions are unchanged.

## Why `RunSpec` is separate

- runtime should not inspect editable project state during playback
- engines should consume one neutral condition contract at a time
- all timing should be explicit before runtime starts
- future engine swaps should not require project schema churn
- multi-condition flow should remain above `RunSpec`, not inside it

## Timing model

Native masking scenes use the additional `scene_stream` contract with independent
inclusive onset/exclusive offset frame windows and ordered native visual draws.
They do not also carry a legacy stimulus sequence. A target-absent catch uses
RunSpec 1.5.0 with `scene_stream.is_catch_trial=True`, `target_id=None` and no target
events, while retaining the stream's duration and base/mask timing. Ordinary masking
runs retain RunSpec 1.4.0 when stream seconds are count-based; explicitly authored
seconds use RunSpec 1.6.0 for streams without independent seed provenance;
ordinary independently seeded streams use RunSpec 1.7.0. Catch placement and SOA selection belong to session compilation;
catch detection scoring belongs to runtime. See [Masking](MASKING.md) for the complete
schema, trigger and result contracts.

All execution timing in `RunSpec` is represented in frames.
Compiled stimulus and marker frame indices and counts must be integers.
Rates must be finite numbers. Strings and boolean flags are invalid timing values.

For each condition's effective base rate:

- `frames_per_stimulus` is the nearest positive whole frame count to
  `refresh_hz / requested_base_hz`
- `continuous`
  - `on_frames = frames_per_stimulus`
  - `off_frames = 0`
- `blank_50`
  - `on_frames = frames_per_stimulus / 2`
  - `off_frames = frames_per_stimulus / 2`
  - `frames_per_stimulus` must be even
- `sinusoidal`
  - image-only; the image is drawn for every frame in the cycle
  - `on_frames = frames_per_stimulus`
  - `off_frames = 0`
  - contrast for local frame `k` is sampled from
    `0.5 * (1 - cos(2*pi*k/frames_per_stimulus))`, with odd-frame samples normalized
    so their displayed peak is exactly `1.0`
  - the trough is the selected background. Unmasked images on solid neutral
    gray (`#808080`) retain the original contrast operation. Apertures, other
    colors and saved Gaussian backgrounds use the same envelope as image opacity.

Exact ratios such as 144 Hz / 6 Hz compile without a warning. Non-integral ratios
such as 59.94 Hz / 6 Hz compile to the nearest whole-frame cadence and produce a
display warning with realized base and oddball rates. Runtime timing QC reports actual
dropped or late flips separately from this protocol approximation.

Projects with multiple distinct image presentation frequencies require every image
condition's effective rate to fit the same selected display refresh using whole frames.
For example, 6 Hz and 7.5 Hz both fit 60 Hz; 6 Hz and 7 Hz do not. Inherited rates count
alongside explicit overrides, and `blank_50` still requires even frame counts. Core
checks this in authoring proposals, project validation and compilation, including
single-run/subset compilation from a mixed-rate project. Uniform image rates and
word-only projects retain the approximation policy above. Incompatible mixed image
rates are rejected with condition-specific guidance, without adjusting authored rates.

The approved authored monitor rates are 59.94, 60, 60.02, 100, 120, 144, and 240 Hz.
At 100 Hz a 5 Hz stream uses exactly 20 frames per image. For a uniform
continuous 6 Hz request the nearest cadence uses 17 frames per image and
realizes about 5.88235 Hz. A 50% blank cycle cannot split 17 frames evenly.
The display target and the requested frequency remain separate.
At 60.02 Hz, a requested 6 Hz base with an oddball every fifth image compiles to
10 frames per image and 50 per oddball. Those counts imply 6.002 Hz and 1.2004 Hz,
and 144 oddball cycles span approximately 119.960013 seconds. Connected-display
measurement is machine-specific runtime state. See [refresh verification](RUNTIME_EXECUTION.md#session-flow).

Runtime and engines must consume these compiled frame counts directly. They do
not recompute protocol logic from `ProjectFile`.

The editable project stores shared `ProtocolSettings.base_hz` (6 Hz by default),
integer `oddball_every_n`, and optional `Condition.base_hz` overrides. A null override
inherits the shared frequency. `core/condition_timing.py` owns effective-rate
resolution, duration resolution and atomic timing proposals. Setup uses positive
whole oddball cycles per presentation (146 by default). Duration in seconds equals
cycles × oddball cadence × frames per stimulus ÷ selected refresh Hz. Optional
`Condition.stream_duration_seconds` stores requested stream-only seconds for one
presentation. Without it, saved continuous sequence/cycle counts retain their meaning;
legacy seconds remain unresolved until a valid refresh target is known.

Explicit seconds must fit whole frames and complete oddball cycles at the effective
frequency. Incompatible values are rejected with neighboring valid durations, without
rounding or partial mutation. The stream includes blank halves and contrast modulation
but excludes lead-in, instructions, tasks, waiting and feedback. Setup frequency
edits preserve the cycle count and update seconds. Explicit seconds remain supported
for older inputs. On opening the editable copy, Studio converts compatible seconds
and condition defaults using the selected refresh and effective stimulus frequency.
Unresolved values remain in seconds until a target is selected or the researcher
chooses a valid count. Saving persists the conversion. Native AB timing is separate.
`ConditionRunSpec.requested_duration_seconds` retains authored seconds in RunSpec
schema 1.6.0 (omitted for count-based runs). Resolved timing remains frame-based. Project
schema 1.12.0 carries explicit seconds; frequency-only overrides retain project
1.11.0. Historical config revisions were 1.10.0 and 1.9.0 respectively; current
configs use the shared [revision-2 format](PROJECT_CONFIG.md).
Inherited count-based projects retain their prior versions and omit optional fields.
Duty-cycle mode remains per condition. Project-level
condition-template profiles only seed defaults for authoring. Mixed Continuous Images,
50% Blank Between Images, and image-only Contrast Modulation sessions compile into
separate `RunSpec` entries with each condition's resolved frame counts. The contrast
envelope is derived from that count, so 4, 5, 6, and other supported requested base
rates do not require mode-specific tables.

### Retired image-pair records

`AttentionalBlinkRunSpec` and the old project settings remain decodable for historical
records. Their within-slot T1/ISI/T2 design is unsupported: category validation blocks
compilation, runtime preflight rejects old runs, and direct engine launch rejects them
before opening a window. No image-pair compiler or ISI authoring route remains.
Native character streams use `AttentionalBlinkStreamRunSpec` and onset-to-onset SOAs.

## Explicit detection

RunSpec 1.8.0 carries the resolved `detection` recipe. Manual trial order uses
the one-based `manual_targets` list. Older unshuffled trials without a list
use even spacing. Pseudorandom trials use the authored trial seed. Randomized
trials replace that seed on the run copy only, using a separate
`detection-trials` draw for the condition and presentation.

`detection_image_seed` records the actual image draw. Older runs use the
run seed. Sequential images follow the standard source filename order.
Pseudorandom images use the configured stimulus root and Randomized images
use the pending participant draw. Both use the normal `stimulus-order`
namespace. When the session fixes ordinary image order, a fresh detection
draw is carried in the optional `detection_seed` of the resolved seed
snapshot. The three ordinary roots are unchanged. Each pool is exhausted
before reuse and shuffled pools avoid repeating a file across passes.
The total count of oddball trials stays exact in every mode.

Split the flat sequence every `images_per_trial` images. One-based position
`oddball_position` is an oddball only on a target-present trial. All other
positions are base images. The cycle count records the exact target count.
Ordinary protocol frequency fields do not define target placement here.
Total frames cover image presentation only. Each actual target has an
oddball marker, with a single condition start on frame zero or on the
preceding flip (frame −1) if the very first image is an oddball.
Optional fixation is a static cross. There are no fixation targets or
fixation accuracy responses during these trials.

With the optional condition-level marker map, every image onset carries one
pulse. The target position uses the project's shared oddball code when a
target is present and the condition's matched-neutral code when it is absent.
Other trial-opening images use the trial-start code, with the condition code
serving both roles on the first image of the run. Remaining base images use
the condition's base-image code.

When the target position is image 1, the target or matched-neutral pulse also
anchors the trial start. The condition code is sent on the first authored
lead-in flip using the `detection_condition_start` role. Its frame offset is
relative to the first stimulus. With zero authored lead-in, the condition
code uses the single neutral flip at frame `-1`. Pulse-spacing preflight
checks all the compiled events. The marker map leaves image order and
stimulus frame intervals at their existing values.

## Main fields

### `DisplayRunSpec`

- refresh rate
- background color
- explicit presentation/duty-cycle mode
- per-stimulus frame count
- on/off frame split
- duty cycle
- total frame count

The display contract also carries the calibrated screen geometry used to resolve
degrees of visual angle. Role-specific image boxes and word presentation rules live in
the condition presentation spec described below rather than being inferred by the
engine from a project-wide square size.

### `ConditionRunSpec`

- condition identity and name
- legacy title-display flag retained for compatibility; participant transition screens
  still use generic condition numbers
- stimulus modality: `image` or `word`
- template id
- instructions text
- fixed v1 protocol constants
- total oddball cycles
- total stimuli
- condition trigger code

### `StimulusEvent`

Each event contains:

- sequential event index
- role: `base` or `oddball`
- stimulus modality: `image` or `word`
- deterministic stimulus id
- project-relative image path for image events
- display text for word events
- a compiled text-height value for word events
- `on_start_frame`
- `on_frames`
- `off_frames`
- optional AB `phase`: `base`, `t1`, `separator`, or `t2`
- optional AB `slot_index`, shared by the three events in a target-pair slot

Image events must carry `image_path` and no `text`. Word events must carry `text` and
no `image_path`. Runtime preflight and playback treat any inconsistent modality/payload
pair as an error.

### `AttentionalBlinkRunSpec`

`RunSpec.attentional_blink` is absent for standard conditions. When enabled it carries
the requested T1 and ISI milliseconds, resolved `t1_frames`, `isi_frames`, `t2_frames`,
the T2 marker code, and `t2_presentation`. Event roles remain `base` for Base/separator
images and `oddball` for T1/T2; `phase` distinguishes the two targets. Each event has
its own resolved `on_frames` and zero `off_frames`.

Use `core.run_spec.event_presentation(run_spec, event)` to resolve presentation.
T2 inherits the condition's Oddball transform/geometry rules but carries its own
source resolution. Rendering, graphics-budget estimation, and deep asset preflight
must use that T2 geometry instead of assuming every `oddball` event uses T1's source.

### Presentation specs

`RunSpec.presentation` contains resolved Base and Oddball presentation rules. The
compiler has already applied project-default, condition, and role-level inheritance, so
runtime and engines never inspect editable project settings.

Each role specifies one runtime transform: none, horizontal mirror, vertical mirror, or
180-degree rotation. These transforms are presentation properties and do not create or
select generated image files. They remain separate from preprocessing variants such as
grayscale and phase scrambling.

Image roles compile one of four geometry modes:

- `exact_box`: use the authored width and height, including intentional stretching
- `contain`: preserve source aspect ratio inside the authored box
- `cover`: preserve source aspect ratio and crop centrally to fill the box
- `natural_aspect`: author one dimension and derive the other from the source image

Width and height are independent visual angles for the two-axis modes. Height-driven
natural aspect remains height-driven when a project/config omits its null width during
serialization; loading it must not introduce the legacy default width. Existing
width-driven defaults and compiled frame schedules are unchanged.

### Image apertures

An ordinary image or explicit detection condition can set `presentation.aperture`.
The compiler freezes it in `display.aperture` with `algorithm = "aperture_v1"`
and `image_sampling = "lanczos_v1"`. Omit the field for no aperture. Both roles
share the same parameters. Each role uses its own final pixel grid after any
crop or resize. Words, native attentional blink and masking exclude apertures.

- `kind = "gaussian"` uses `sigma_percent` (integer 1–50, default 17).
- `kind = "soft_edge"` uses `inner_radius_percent` (integer 1–49, default 22)
  and `sigma_percent` (integer 1–50, default 9).

Convert percentages to pixels using `min(width, height) / 100`. At each pixel
center the radial distance `r` is measured from the image center. Set `R` to
the inner radius for Soft edge or zero for Gaussian. The 8-bit mask is
`round(255 × exp(−0.5 × (max(0, r − R) / σ)²))`, ties to even. It attenuates
contrast toward the display color without blurring the original image.
Multiply existing alpha by the mask fraction and round to an 8-bit alpha.
The weight at one σ beyond R is about 61%. A wide taper can reach the image
boundary before becoming transparent. No spatial stretching or normalization
forces the boundary to zero. The timing schedule, markers, response windows
and fixation remain independent of the aperture.

Check the nearest pixel center to detect an entirely zero mask without
allocating an image. Each even dimension contributes half a pixel to the
distance along that axis. At 1% width, for example, the Gaussian center on
a 16 × 16 grid rounds to zero while a 15 × 15 grid has a central sample
at full contrast. Reject a zero mask for either role on a known fixed grid
during authoring validation and compilation. With current screen resolution,
the selected monitor estimate is advisory and preload checks the actual grid.
Never change the requested parameters or shift the grid to force visibility.

### Optional image backgrounds

Earlier preview projects can retain `presentation.gaussian_background`. This
field and an aperture are mutually exclusive in both projects and runs. The compiler
copies that choice into `display.gaussian_background`. Its `algorithm` is
`gaussian_v1`. The ordinary `background_color` remains available for the rest
of the visit. Solid-color studies and older plans omit the field and gray levels.
The three `kind` values are independent of the timing mode.

- `noise` samples one stationary field for the drawable grid. A private NumPy
  PCG64 generator takes normal samples in row-major order from the top left.
  Each fills a square of `grain_px` pixels (1–64, default 4), cropped at the
  right and bottom. Reproduction needs the same grid, settings and generator.
- `gradient` evaluates `255 exp(−r² / (2σ²))` at each pixel center, rounded to
  8 bits. Radius is in pixels from the display center. `sigma_percent` sets σ
  relative to the shorter axis (1–100%, default 20%).
- `varying_gray` uses a separate Python `random.Random(seed).gauss` stream.
  The compiler freezes the samples in `display.gray_levels`, one byte value per
  stimulus event in order, including repeated images. Every frame of a cycle
  uses that value. A question or blank half consumes no additional sample.

Both sampled fields use an integer mean (0–255, default 128), standard deviation
(1–128, default 40) and seed (0–2³¹−1, default 77). Samples round to nearest
integer, ties to even, then clip to 0–255. Actual means and deviations may
differ after clipping. Each presentation of a condition restarts the same
sequence, independent of participant, trial, stimulus and fixation randomization.
Words, native attentional blink and masking cannot select this override.

### Image sampling

Newly compiled conditions that contain images carry
`display.image_sampling = "lanczos_v1"`. This includes launches from older editable
projects, tutorials, detection, image ISIs and native scenes. No project migration
or image resizer pass is required. The compiled policy resolves the display grid
when the presentation window is available. It never changes event order, image
selection, fixation frames or trigger positions. Word-only runs omit the field.
A previously frozen run without this field retains the legacy sampling path on
replay and continuation. Reading and serializing it does not add the field.

Word roles compile the fixed Studio experiment font, an opaque color, x/y position,
and the unit used by text height and position. A fixed or balanced-randomized authored
height rule is resolved before playback; each word event carries its resolved height.
The engine never changes font geometry in the timed frame loop.

Projects loaded from schema 1.0 retain an internal compatibility marker for the old
word-height calculation's intermediate pixel rounding. It is not an authoring unit and
is cleared when the user authors a native text-height rule.

`RunSpec.pre_stream_fixation_frames` is a separate fixation-only phase after the
participant's Space gate and before stream frame zero. It is outside
`DisplayRunSpec.total_frames` and contains no stream stimuli or response targets.
In ordinary FPVS the first image or word and the condition start marker begin
together at stream frame zero. The optional fixation lead-in marker uses the
first visible fixation frame. Native AB streams with distractor markers use
the neutral condition marker flip described below after the fixation phase.

When `FixationStyleSpec.show_cross` is false, this lead-in is a blank interval of
the same duration. The engine also omits the cross during stimulus playback and
the terminal offset frame, including stimulus-resource priming.

### `FixationStyleSpec`

The style spec now contains everything runtime/engines need to render the
fixation task without consulting editable project models:

- default and target colors
- `show_cross` (defaults to true when absent from older files); false prohibits
  fixation events, accuracy responses and the participant fixation tutorial
- response keys
- whether the participant fixation tutorial should run before the first condition
- optional `fixation.tutorial` from the project's `fixation_task.tutorial` stores
  introduction text, round count, optional participant repeat and an optional
  cross override. The override holds default and target colors, pixel size and
  line width. Missing values at the tutorial or cross level preserve the original
  single round and inherited style respectively. The compiler omits unused
  tutorial settings from the run. Practice uses a separate copy of the style.
  Optional `use_condition_images` prepares a short display-only prefix for
  fixation practice. Older projects and their compiled plans omit this option
  and retain fixation-only behavior.
  Its controls never enter the frame, stimulus, fixation-event or marker schedule.
- optional `peripheral` holds `layout` (`vertical_bars`, `horizontal_bars`, or
  `border`), `thickness_px`, `rule` (`both`, `single`, or `any`) and
  `target_percent` (1–99, default 50, used for selective rules only).
  A border requires `any`. Absent `peripheral` selects the legacy cross.
  `show_cross` controls visibility for all layouts. A practice cross override
  is dormant for a peripheral task.
- cross size in pixels
- cross line width in pixels
- target duration in frames

Launch-time participant accessibility can derive an execution-only `RunSpec` copy with
white `#FFFFFF` default and vermillion `#D55E00` target fixation colors when the
participant reports colorblindness. This does not mutate editable project settings.

### `FixationEvent`

Each fixation event contains a concrete change onset and duration in frames.
Scheduled changes require two distinct colors. A [web color name](https://psychopy.org/general/colours.html),
hex shorthand and an RGB triplet can represent the same color. Compilation
converts names, shorthand and triplets to six-digit hex for both crosses and bars.
Peripheral events also carry a frozen `cue.region` (left, right, top, bottom,
both or border) and `cue.role` (target or distractor). Cross events omit
`cue` and always count as targets. `realized_target_count` counts targets.
The original fixed or randomized change count includes distractors.
Early 1.0.0 cross plans without a count use the number of scheduled events.
An explicit count must match the schedule, including when it is zero.

The compiler allocates roles after scheduling all onsets. The separate
`peripheral-fixation-v1` stream uses the fixation onset seed or the legacy
run seed. For selective rules the nearest integer target count rounds halves
up and retains both roles when possible. A lone event is a target. Single
sides balance to within one event. Under `any`, all three bar patterns balance
to within one event. Border changes are simultaneous on all four edges.
Changing the rule preserves image order, onset frames and markers. Linked
continuations use the saved cues. Runtime checks role, region and count
consistency without sampling a new sequence.

New compilations round authored decimal durations up to whole frames without
adding a frame at exact boundaries. The effective scoring window is the compiled
frame count divided by the configured refresh rate. For example, a second at
60.02 Hz occupies 61 frames. For accuracy tasks, the last onset must allow both
the full response window and the target plus its trailing gap before the terminal
flip. These intervals may overlap. This can move seeded targets in a short-gap
design. It never extends the stream or changes previously compiled plans or scores.

New schedules reserve at least one normal frame between changes even with a zero
minimum gap. This does not add a gap at the start or end. Scored peripheral cues
also reserve the entire response window before the next cue. Preflight rejects
adjacent identical cues that would appear as one continuous change.

Editable `FixationTaskSettings.target_onset_window` optionally restricts the single
target's onset using `earliest_seconds_before_end` and
`latest_seconds_before_end`, measured backward from the end of the stimulus stream.
It requires a visible, enabled task with exactly one fixed color change. The
compiler samples an inclusive seeded frame window and rejects a window that cannot
fit the run, target duration and minimum-gap edge buffers. The pre-stream fixation
phase is outside this interval. Only the resulting concrete `FixationEvent` enters
`RunSpec`; runtime and engines need no authored window or project special case.
Without an onset window, the compiler balances target times across the run.
For newly compiled multi-target runs with **Randomized** fixation timing, an
outward draw at the first or last time limit reflects into the allowed range.
This avoids concentrating half the draws at one frame. The number of draws,
target spacing constraints and response window stay the same. **Pseudorandom**
timing retains the original fixed schedule. Previously compiled runs and
continuations keep their recorded frames.

### `TriggerEvent`

Trigger events remain generic and frame-based. The compiler emits the condition
marker on the first stimulus onset frame and oddball markers on each oddball
stimulus onset frame. Runtime and engines observe these frame markers while
serial-port details stay behind the trigger backend boundary.

Standard FPVS image conditions can opt into `marker_mode = "every_image"`.
The first image keeps its `condition_start` marker. Each subsequent base image
uses the condition's `base_onset` code, and every oddball uses the configured
`oddball_onset` code. One event is compiled on each image's `on_start_frame`;
for 50% Blank, the blank half has no separate event. For sinusoidal presentation,
the marker denotes the contrast-cycle boundary. Within a recording, each code
identifies one event role, and repeating the same role can reuse its code.
Linked continuations reuse the saved schedule for the same condition occurrence.
The standard mode is the default and omits the optional mode field from saved
runs. Words, Explicit Detection, Masking and Attentional Blink use their
paradigm-specific marker schedules.

Ordinary FPVS conditions can use a shared `fixation_lead_in_code` in either
marker mode. The compiler places `fixation_lead_in` at
`-pre_stream_fixation_frames` relative to the first stimulus. At 60 Hz a
two-second lead-in gives frame `-120`. A zero-duration or hidden fixation
skips the marker. The code is off by default and must differ from all
condition, oddball, base and specialized event codes.
Completed handoffs check the lead-in against the condition override or project
duration, rounded up to a whole frame at the compiled refresh rate. New compact
study runs retain `pre_stream_fixation_frames` when the marker is used. A retry
must preserve the full marker plan even when the analysis anchors are unchanged.

For Masking, the condition marker is stream frame zero, before its first base image.
Opt-in modifier event settings additionally emit `oddball_onset`, `mask_onset` and
`catch_slot_onset` through this same contract. The latter identifies an omitted
target's scheduled onset, never a displayed target. See [Masking](MASKING.md#optional-target-mask-and-catch-slot-markers).

For AB pairs, `t1_onset` retains the existing Oddball marker (55 by default, including
the explicit nonstandard-code override). `t2_onset` uses the authored T2 code (56 by
default). The separator has no target marker. T2's code must differ from T1 and all
condition-start codes in the project. Runtime verifies one target marker at each
compiled T1/T2 onset; marker delivery remains flip-locked.

Native AB letter streams may opt into `distractor_trigger_code` (absent by default).
It must differ from T1, T2, and every condition code. The compiler then emits
`distractor_onset` at every base-character onset, including stream frame zero and
any omitted-T2 replacement letter. To retain one marker byte per flip, the condition
marker uses frame `-1`: one neutral display flip immediately before stream frame
zero, after warmup/fixation. For AB, only the opted-in condition start uses a
negative frame index. The neutral flip falls outside `DisplayRunSpec.total_frames`
and leaves character and target onsets at their compiled frames. The compiled contract and runtime preflight reject
missing, additional, conflicting, or misaligned character markers.

Normal event trigger codes must be integers from 1 through 255. Studio
reserves 0 for reset, 55 for the oddball marker and 58 and 59 for session
boundaries. Only the oddball and equivalent target onsets may use 55.
A nonstandard oddball override leaves 55 reserved. Condition starts and
optional markers must avoid all four codes. Codes 56 and 57 are available
subject to the project's own marker assignments.

One start code identifies one condition across its repeated presentations.
Automatic catches use one distinct start per variant across sampled source
conditions. All starts must differ from the configured oddball, including
an explicit override. This check runs before compiling a run or session.
Existing saved studies stay readable for explicit correction.

## Export relationship

Runtime writes one `display_report.json` and one scored `fixation_events.csv`
next to each executed `RunSpec`.

- `display_report.json` reflects compatibility of the compiled frame timing
- `fixation_events.csv` preserves each compiled fixation event's frame window
  plus the realized hit/miss outcome
- AB runs additionally write `attentional_blink_events.csv`; its planned/observed
  timing fields and compact-export location are defined in
  [Runtime execution](RUNTIME_EXECUTION.md#attentional-blink-event-exports)

## Asset resolution

Image `RunSpec.stimulus_sequence[*].image_path` values use project-relative POSIX paths.

When a project root and preprocessing manifest are available, the compiler
resolves real source or derived asset paths from the manifest. Runtime preflight
verifies those paths are project-relative and exist before launch, and the presentation
engine resolves them relative to the project root during playback.

Launchable image sets must have known, uniform source resolution, but that resolution
may be rectangular. Base and oddball source resolutions may differ because playback
size is controlled by compiled role geometry rather than native image dimensions.
Existing padded-square migrations remain valid and resolve through Natural Aspect until
an explicit audited conversion changes their presentation settings.

Word stimuli are resolved from typed project word lists. They do not create image files,
do not enter the preprocessing manifest, and use the same base/oddball schedule and
frame timing as image stimuli.

## v1 scheduling policy

Native attentional-blink letter streams use `RunSpec` schema `1.3.0` and
`AttentionalBlinkStreamRunSpec`. They compile directly to continuous WORD events
with explicit `base`/`t1`/`t2` phases, absolute slot indices, zero-based cycle indices,
and exactly equal whole-frame exposures. Requested and achieved SOA, target lag,
target positions, cycle size, T2 presentation, and T2 marker are in the stream contract.
T1 uses the resolved oddball presentation color; T2 has its own compiled color.
Default markers are T1=55 and T2=56, distinct from the condition-start marker.
Native streams use seeded random character sampling with adjacent-distractor and
same-pair-target exclusions. They support letter distractors with digit targets
and the legacy inverse arrangement. They do not promise the balanced image-bag policy below.
New burst runs contain exactly one target pair in five seconds (50 characters at
10 Hz), with condition markers 1/3/5 for 100/300/500 ms SOAs. Recall questions are
compiled onto the surrounding `SessionEntry`, not the timed `RunSpec`. Participant
response time separates successive bursts and is not a periodic target frequency.
The layout and exact-grid defaults are defined in [Experiment Categories](EXPERIMENT_CATEGORIES.md).

Explicit repeated-target bursts additionally carry `target_count`,
`target_interval_slots` and `omit_first_t2`. Nominal target slots retain their
onset-to-onset lag even when the first T2 is omitted. Events contain the actual
six/five (or authored) target exposures, with one sampled identity per phase in
each burst. `cycle_index` identifies each repeated pair, including the initial
unpaired T1; the complete burst still owns `cycle_slots`. For repeated targets,
`ConditionRunSpec.oddball_hz` records the T1 repetition cadence. See the
[repeated-target contract](EXPERIMENT_CATEGORIES.md#repeated-targets-within-a-burst).

For ordinary FPVS Oddball Paradigm, the compiler emits a seed-deterministic schedule:

- oddball every project-selected Nth normal slot (every 5th by default)
- manifest-backed variant resolution when available
- Sequential uses case-insensitive alphabetical order of source filenames (including
  for generated variants) or authored word-list order. Base and Oddball advance
  independently and return to the start of their respective lists after each pass.
  Use zero-padded numbers in filenames when the order is numeric.
- Randomized and Pseudorandom use independently seeded role bags. Each authored entry
  is shown once per role cycle before that role's pool is reshuffled;
  immediate repeated display values are avoided within bags, across bag refills, and
  across Base/Oddball boundaries whenever the remaining authored multiplicities make
  an alternative possible
- A shuffled image pool with more than one distinct file starts each new pass with
  a different file from the one that ended its previous pass, even when a presentation
  from the other role intervenes. This guard compares resolved paths.
- fresh Base/Oddball pools at the start of each condition run, including later runs of
  the same condition; within-run cycle repetitions continue consuming those pools.
  Optional carryover between runs is [planned future work](exec-plans/planned/image-pool-reset-policy.md),
  not current behavior.
- independently seeded balanced word-height bags for Base and Oddball roles, also with
  no immediate repeat across bag boundaries; style randomization does not perturb
  stimulus selection order
- balanced seeded-jitter fixation target onsets from the realized target count,
  target duration, and minimum-gap edge/inter-target buffers, or one seeded random
  onset inside an explicitly authored `target_onset_window`
- a condition-start trigger event at the first stimulus onset when a condition trigger
  code is present
- an `oddball_onset` trigger event at each oddball stimulus onset, using marker code
  `55`; this code is locked Studio behavior and nonstandard oddball marker codes require
  an explicit user-directed `allow_nonstandard_oddball_trigger_code` override
- deterministic trigger sorting by frame while preserving generated order for
  diagnostics
- a compile-time failure when multiple trigger events land on the same frame, because
  BioSemi serial output writes one marker byte per flip and does not merge codes

`RunSpec` must remain single-condition even as execution/export behavior gets
richer around it.

AB expansion preserves the existing Base/T1 selection bags and uses separately seeded,
balanced ISI-image and T2 bags. Blank ISIs have no image selection. ISI selection
does not change the ordinary Base-slot bag. It does not promise avoidance of image
repeats across the independently selected Base/T1/separator/T2 phase boundaries.

Image or blank ISI: `AttentionalBlinkRunSpec.isi_mode` records the choice, and
`isi_presentation` carries independent ISI source geometry using Base presentation
rules. A blank separator has `is_blank=true`, no image/text payload, and the same
positive `on_frames` interval as an image separator. Engines skip image allocation
and drawing for that phase while preserving background, fixation, timing and target
markers. Preflight rejects blank flags on other phases or modes.

## Independent seed provenance

Ordinary GUI previews and sessions provide a resolved triplet and emit RunSpec 1.7
`randomization` metadata: reuse mode, root seeds, algorithm version, condition
presentation index and derived stimulus/fixation-count/fixation-onset seeds. Runtime
consumes the concrete events; it introduces no new randomness. Seed provenance is
validated against its stable namespaces and the session snapshot.

Legacy standalone `compile_run_spec` calls without explicit randomization retain the
historical explicit `random_seed` behavior for that single run. Explicit settings or a
resolved triplet enable independent provenance. Native AB and masking retain their
existing run contracts. Equal seeds require equal inputs/settings/refresh/algorithm
to reproduce schedules, and cannot guarantee unique outcomes in a constrained solution
space or identical measured hardware timing.
