# FPVS Condition Modifiers

Open **Participant Screens** from Setup or from a selected condition. The
sequence lists each authored page under **Before** or **After** in its saved
order. Setup opens the sequence at **Stimulus stream**. Check its sources
and timing here and return to Conditions to change them. A condition can run
with no added screens.

Use **Edit instructions…** on an ordinary stream to change the text on the
condition start screen. A task can replace that screen on presentations
where it supplies the start prompt. For a separate instruction with its own
layout and continuation rule, use **Custom tasks**.

## Authoring

- Choose **Add question** beside **Before** or **After** for one blank Yes/No
  question. Choose a different response type or add more questions in the
  editor. Select an existing row and choose **Edit question** to change it.
  Reordering questions in one phase preserves the order in the other phase.
- Use **Add activity** for **Remember four images**, **Backward counting** or
  **Masking**. **Library and saved presets** includes built-in and local
  activities. Each activity keeps its screens, response rules and settings
  together. A condition supports one sustained activity or masking stream.
- Use **Custom tasks** for instructions, study screens, branches and other task
  steps. **Edit screen** opens the selected step and its response rules. An
  imported task keeps its original type.
- Select an activity screen to see its layout, occurrence and rules. **Activity
  settings** controls the linked activity. **Activity summary** explains the
  phases and recorded data. **Try activity** uses example inputs or an overview
  of the selected phase. **Responses** exposes the saved response folder and
  the action to rebuild the [after-question CSV](POST_CONDITION_QUESTIONS.md).

**Preview** opens one interactive screen. It uses the authored order and saves
no responses. The list marks branches, group boundaries and one-time session
pages. The preview does not run a session, consume its seed, time the stream or
predict which branch a participant will take. Use **Design layout** for a
linked masking or image-memory page. Experimental Windows Studio applies
saved layouts to interactive pages. Passive frame-counted scenes retain their
compiled geometry. For screens that continue on a key, a choice or a timer, the caption
identifies the playback rule. The preview button on those screens ends only
the example.

### Assignments and pending edits

An activity starts on the current condition if it has no sustained activity.
When another activity already occupies the condition, choose **Assignments**
for the new activity or remove the previous one first. Shared changes affect
every assigned condition. Choose **Make independent** to copy an activity for
this condition and keep the others unchanged.

**Remove activity** detaches the linked screens from this condition. **Remove
question set** detaches the selected questionnaire. To remove a single question
within a set, use **Edit question**. The Apply button counts affected conditions.
Returning from an edit keeps the selected set and question, even if two sets
use the same question IDs. Reverting the content and assignments removes
those edits from the count.

In **Custom tasks**, editing a shared task creates a private copy for the
current condition. Leave its ID unchanged and choose **Apply shared module
edits to all bound conditions** to update all users of that task. Unedited
tasks keep their IDs and bindings. Scored attentional-blink recall requires
the `ab-recall` module and its `t1-recall` and `t2-recall` questions. Changing
a shared recall prompt requires the shared setting. Removing or renaming
scored recall requires confirmation.

Older standalone counting tasks retain their original settings. **Add activity >
Convert existing counting** groups eligible linked tasks and preserves saved
numbers, duration and instructions. The review explains when a session requests
the grouped baseline.

Edits remain staged until **Apply** validates the draft and copies selected media
into the project. **Cancel** discards the draft. Neither action deletes existing
project images. Use Save in Setup to persist the experiment.

## Masking

Masking variants add native visual source pools, exact target-to-mask SOA and
source-style before/after screens. Their stream windows compile into RunSpec,
independently of task clocks. **Setup > Conditions > Add Catch Condition** creates a
visible, once-per-variant condition sharing the selected ordinary condition's modifier
and tasks. Its ID, name and EEG marker belong to that condition. The modifier's
**Catch trials** tab preserves Studio 2.0.0 automatic extra sequences; those settings
do not create condition rows. Explicit and automatic catches cannot coexist within
a variant. The action explains when existing automatic settings must first be disabled,
without editing shared modifiers automatically.

Instruction steps expose positioned display items in the existing task editor. Text
items support left/center/right alignment within their width while retaining a center
X/Y anchor, independent item sizes/colors and a shared step font. The delivered
Masking 1.3.0 instruction redesign uses this contract; it does not rewrite built-in
factory instructions or other projects. See [Masking](MASKING.md) for authoring, variant grouping,
version requirements, migration corrections and physical acceptance limits.

## Backward counting

One modifier owns the optional timed session baseline, random-number start prompt,
silent counting instruction, and final-number response. Factory defaults are
subtract 13, a random starting integer from 1000 through 9999, and a 120-second
baseline. Existing saved values, including a 30-second baseline, are retained.

The compiler gathers baseline requests from selected counting conditions and runs
one compatible baseline before the first actual session entry, including when that
entry has no load. A test selecting only no-load conditions has no baseline request
from unselected modifiers. Legacy standalone baseline bindings retain their previous
occurrence behavior. Conflicting baseline settings or overlap with legacy baseline
bindings must be resolved explicitly.

The starting-number prompt is the final before step and replaces the ordinary
condition readiness gate. Counting starts at image onset and stops at image offset.
The endpoint question is the first after step. Its response time is outside the
counting interval. Counting duration follows compiled FPVS duration, independently
of the baseline duration.

Endpoint estimates, rate interpretation, and existing counting exports are described
in [Cognitive Load FPVS](COGNITIVE_LOAD_FPVS.md#results-and-interpretation). Modifier
provenance identifies a session baseline even when a no-load entry hosts it.

## Remember four images

The new generic template presents four target images together in a 2-by-2 study
screen. Study is self-paced with Space by default, or uses a configured duration.
Participants retain the images during FPVS. Immediately afterward they choose four
unique images from eight randomized options: the four targets plus four distinct
foils. Selections can be revised before explicit Submit/Enter. All choices are
selectable; incorrect choices are recorded without corrective feedback or retries.

Supply real target and foil images before running. Missing/incomplete media produces
an actionable compile error. Study and recognition share stable target identities;
duplicated target files must contain the same image bytes. Dedicated task seeds
realize order without changing FPVS stimulus, fixation, or session-order seeds.

This template does not replace an existing cognitive-decline or other imported
protocol. Its study timing, recognition timing, click rules, and scoring are its own
explicit defaults.

Memory records include target/foil identities, image paths, study and recognition
order, selected identities, response time, completion status, target hits out of four,
and exact-set correctness. Incomplete, timed-out, and aborted responses retain raw
input but do not receive a fabricated score. Aborting the stream skips recognition
and preserves the unscored study record. Existing task-response journals and full/
compact CSVs carry these values; ordinary participant/group summaries do not expose
raw task answers.

## Local presets and portability

**Save preset** is a deliberate local-library action separate from Apply. Name the
copy and optionally describe its purpose. Updating a saved preset identifies that
specific preset; duplicate display names do not overwrite another record. A local
save remains saved if the outer project draft is later canceled. The editor's status
states this distinction.

Presets live under the configured root at
`.fpvs-studio/templates/condition-modifiers/<preset-id>/preset.json`, with their own
contained media. Library reads do not create folders. Invalid records and missing
assets are reported rather than silently ignored. Presets contain no condition
assignments or participant responses.

Loading creates an independent project draft with new modifier/task/link identities.
Applying includes project-owned image copies beneath `stimuli/task-assets/<task-id>/`.
The experiment remains portable after its source library disappears. Project JSON
and `.fpvsbundle` retain grouping, media and participant layouts. Use a bundle to
transfer an editable design to another compatible Studio installation. Toolbox
`.fpvsconfig` exports include task content and media and omit participant layouts.
Layout-only edits preserve the data-sharing protocol fingerprint. Older Studio
readers may reject files containing saved screen designs. Library changes never
propagate into previously applied experiments.

## Ownership and compatibility

- `core/condition_modifiers.py`: strict grouping definitions, built-in factories,
  explicit typed-counting adoption, and detached assignment operations. `apply_modifier_draft`
  applies assignment differences without rebuilding unchanged conditions' bindings.
- `core/modifier_presets.py`: local preset records, remapping, contained asset intake,
  and staged media commits. `task_assets.py` owns shared media path enumeration.
- `core/compiler.py` / `compiler_tasks.py`: selected baseline requirements, deterministic
  linked memory realization, and neutral task specs.
- `runtime/task_runner.py`: response validation, scoring, provenance, and checkpointing.
  Engines render steps; `RunSpec` retains its frame schedule.
- `gui/condition_modifier_dialog.py` stages edits, manages assignments and presets,
  and applies the validated draft. `participant_sequence.py` lists the authored
  pages. `sequence_preview.py` uses the shared Qt Quick board and preview window.

Projects using modifiers require project schema **1.6.0**. Current configs use the
shared [revision-2 format](PROJECT_CONFIG.md); historical modifier configs used
**1.4.0**.
Older projects retain their schema and omit empty modifier grouping on serialization.
New schema versions are rejected by old strict readers instead of dropping behavior.
The portable bundle envelope is unchanged. Masking streams and catch conditions have
their own schema requirements described in [Masking](MASKING.md). Non-centered task
text requires project **1.9.0**, SessionPlan **1.5.0**, and modifier preset
**1.2.0**. Default-centered alignment is omitted, so existing centered task payloads
retain their previous internal formats and presentation; historical configs added
alignment in **1.7.0**.

## Verification and visible acceptance

Use core/compiler/project-io/runtime/engine focused routes and repo precommit after
shared changes. Registered GUI coverage is excluded from ordinary local runs. A
visible Qt session requires explicit safe-environment approval; do not use offscreen
Qt locally.

Check Participant Screens at 1100×720 and its 1360×840 default where space allows.
Use both themes and include long names, empty and populated libraries, assignments,
validation, baseline on and off, incomplete and complete memory activities, and
local preset updates. Select a specific page with the keyboard, try Preview,
then open its editor and discard the nested edit. Verify the same page remains
selected. Check the entry and summary in Setup at 1120×820. Required controls
must fit without clipping.
Include visible catch creation, saved condition/marker identity, automatic-catch
blocking, and Instruction item alignment and preview. Registered coverage does not
establish visible acceptance unless it is actually run in an approved environment.

In a disposable experiment, preserve a 30-second baseline through open/cancel and
open/apply/save/reopen; verify explicit typed-counting adoption. Stage images then
cancel and confirm project media is unchanged. Save a local preset, cancel the project
draft, and reopen My presets. Apply to selected conditions and verify other conditions.
Assign one modifier to two conditions, remove it from the first, and Apply. Reopen
both sequences. The first must omit the activity and the second must retain the
activity and its settings. Add a different modifier to the first and verify the second again.
Repeat removal with Cancel and confirm neither condition changes.

Finally run short counting and memory sessions on the intended presentation machine:
check randomized no-load-first baseline, selected no-load-only testing, explicit memory
Submit, revised choices, incorrect responses, and Escape in each phase. Inspect full
and compact output. Source/fake-renderer checks do not establish physical display or
trigger acceptance.

## Simple before and after questions

Simple before questions use compatible ordinary, unmarked questionnaires and run
before protected counting/memory start screens. Simple after questions retain their
marked after-only bindings and run after existing modifier post-steps. Assignments
default to the selected condition; explicit shared assignments and private copies
preserve other conditions. Complex, specialized, modifier-owned and specially scoped tasks
remain available through their detailed editors. See
[the question and response contracts](POST_CONDITION_QUESTIONS.md) for basic editing,
ordinary before-task exports and the after-only project-root response CSV.
