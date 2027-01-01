# Studio–Toolbox config format

`core/project_config_models.py` defines the `.fpvsconfig` schema and its validation.
`core/project_config_legacy.py` handles historical normalization and validation.
`core/project_config_storage.py` reads, writes and locates retained files.
`core/project_config.py` converts between the exchange models and editable projects
and provides the public API. Setup and completed-session exports use the same
format. The application release number identifies the producer.

Setup and completed exports retain the [image aperture](RUNSPEC.md#image-apertures)
and its parameters with each condition. Older preview projects can retain
[saved Gaussian backgrounds](RUNSPEC.md#optional-image-backgrounds) instead.
Realized per-image gray levels belong to the saved run plan. These settings
add no EEG event codes or frequency changes in Toolbox.

Studio checks the Toolbox event map before generating a handoff. Each
condition and each automatic catch variant needs a distinct start code,
separate from the configured oddball. Repeated presentations share the
same assignment. Before connecting to the trigger device, Studio checks the
handoff against the compiled start, oddball, base-image and fixation markers.
Resolve conflicts in the study before recording.

When Every image is enabled, `toolbox.image_markers` stores the mode and the
base-image codes by condition ID. Enabling the fixation lead-in adds
`toolbox.image_markers.fixation_lead_in_code` in either mode. This metadata
restores the marker option on Setup import.

Completed-session and whole-study exports keep the full planned schedule and
original sender indices in `image_marker_evidence` whenever there are
supplemental markers. Revision 1 covers base-image events. Revision 2 also
covers a fixation lead-in event with a negative frame offset. The standard
analysis fields carry the condition-start and shared oddball anchors. Studio
verifies that its completed-session analysis view agrees with the full evidence
when reopening the handoff. Even without a send log, a supplemental schedule
must preserve the assigned codes, stimulus frames and complete cycle count.
For ordinary FPVS runs with a send log, Studio
also checks marker frames and the recorded run length against the compiled
refresh rate and the condition's stimulus cadence. Receiver timing and
optical onset require separate measurements.

Studio checks project and condition identity, effective base rate, oddball
interval, duty cycle and ordinary FPVS stream length against each compiled
run before capturing or finalizing a handoff. Historical plan exports also
check the current study against the recorded start and oddball markers.
Use the recorded version if the protocol has changed. Editing today's project
cannot repair conflicting markers in a recording. Existing captured
configs and archived plans remain intact.

## Current envelope

| Field | Meaning |
| --- | --- |
| `format` | Exact string `fpvs-handoff`. |
| `format_version` | Integer `2`; strings and booleans are invalid. |
| `kind` | `setup` or `completed_session`, consistent with the completion payload. |
| `producer` | Creating application, application version and export time. |
| `metadata` | Optional descriptive extensions; never executable configuration or scientific interpretation. |

Current files do not contain the historical top-level `schema_version` field.
Project identity, conditions, protocol, session settings, triggers, recording
declarations and optional completed evidence retain their explicit fields.
`completed_session` adds captured execution evidence to the same setup contract;
it does not define another format revision.
The deprecated nested `toolbox.handoff_schema_version` remains readable in
historical files but is omitted by current writers.

The application validates scientific fields and their relationships. Unknown
fields outside the documented metadata area, unknown format revisions and
inconsistent document kinds fail explicitly. A consumer may support fewer
scientific designs than Studio; recognizing the envelope does not establish
support for every frequency policy, experiment category or recording route.

## Versioning and maintenance

Add optional descriptive information inside `metadata` without changing the
format revision. A breaking structure change or a change to existing scientific
meaning requires an explicit new revision and migration. Do not restore
feature-selected envelope numbers or silently ignore unknown scientific fields.

Keep application release provenance separate from format compatibility. Paired
Studio-producer/Toolbox-consumer fixtures establish source compatibility; tested
installer releases and physical hardware acceptance remain separate evidence.
For a handoff, check the export format against the separately installed Toolbox
version. Toolbox builds that accept only 1.x configs reject revision-2 exports.
Updating Studio leaves the Toolbox importer at its installed version. The
producer version identifies the Studio build. Establishing the minimum compatible
published Toolbox version requires testing its release.

Internal project, RunSpec, SessionPlan, acquisition-evidence, hardware-profile
and processing-method versions retain their own contracts. They are not aliases
for the config format or application release.

## Historical files

Readers accept supported historical `schema_version` values `1.0.0` through
`1.15.0`, apply their historical validation/migration rules, and normalize them
at the config model boundary, including retained runtime snapshots. Writers emit
revision 2. Older files are not
rewritten merely by reading them; their recorded producer and completed-session
evidence remain source provenance.
Missing legacy producer information remains unknown; normalization does not
attribute an old export to the current application version or export time.

Restoring a Studio project uses the current editable-project contract and the
validated config content. It does not infer a project schema from the handoff
revision. Existing scientific schedules and seeded realization remain unchanged.
Descriptive `metadata` survives config reads/writes, but is not promoted into the
authored `project.json` contract when creating a Studio project shell.

## User workflow and limits

Use **File > Export** and choose the artifact for the next operator.

| Next task | Studio action and output |
| --- | --- |
| Reopen and run the experiment in Studio | **Project Bundle…** transfers the editable project, stimuli and [participant screens](#moving-participant-screens-between-computers) in a `.fpvsbundle`. |
| Set up a Toolbox analysis project | **FPVS Toolbox Config…** writes a setup `.fpvsconfig` with the authored protocol and recording declarations. |
| Review a participant visit in Toolbox | **Completed Project Config…** exports the latest finalized research session on demand. Full and compact sessions retain their setup and completion receipts locally. [Runtime contract](RUNTIME_EXECUTION.md#completed-toolbox-handoff) |
| Review the completed study in Toolbox | On the completed Home, choose **Export results** and the whole-study Toolbox handoff. **File > Export** offers the same action. [Whole-study format](#whole-study-handoff) |

Single-session export validates the retained receipts and selects the unique
latest recording by its recorded completion time (`acquisition_evidence.updated_at_utc`).
For an older self-contained handoff, both export routes check any separate
acquisition log for the same execution. Conflicting records, duplicate JSON
fields and invalid receipt revisions stop export.
Copying or touching a file cannot reorder visits. A damaged receipt, a tie at
the latest time or missing chronology across candidates blocks automatic choice.
Check individual visits in the study handoff before choosing the recording.
Projects predating acquisition receipts use the finished time from eligible
session summaries. A sole historical plan remains exportable without a summary.

In Toolbox, **Import FPVS Studio Config…** creates a local project for a supported
design. The operator confirms hardware and registers the external EEG recordings.
Import copies neither raw EEG nor stimulus or task media. Completed evidence
starts unbound. Matching participant labels or Studio's trigger-send logs alone
cannot identify a recording or establish EEG sample timing.

For whole-study files, Toolbox stores the confirmed links from visits to
external recordings and reuses them when the same study sends a revised
roster. See `../FPVS-Toolbox/docs/agent/architecture/project-io.md` from this
checkout for the supported protocol subset and review rules.

Studio validates the complete config and its task image digests before import.
It writes one task image at a time and publishes the project folder only after
the entire import succeeds. Two names can share a file only if its bytes match
both digests. Conflicts and occupied project names stop the import. Windows also
rejects device names and trailing dots or spaces in task paths. FPVS stimulus
image libraries remain separate. See the
[GUI workflow](GUI_WORKFLOW.md) for the config and bundle actions.

### Locked project bundles

For a second Studio 4.0 workstation, use **File → Export → Locked Project
Bundle…** on a locked setup. Authorize the export and keep the receiving
computer's recovery code in a private lab vault. The receiving operator can
import and run the approved setup without entering a passcode. The study lead
uses the recovery code there to set the local six-digit passcode. Future
passcode changes apply to that local study copy.

The protected bundle has its own format revision and carries the approved
setup, media and a verifier for its receiving recovery code. It starts a new
local study with an empty roster. Participant results and electrode prefills,
the source passcode verifier and the source study database stay with the
original. Standard editable bundles retain their format. Use Studio 4.0 on
the receiving PC. Verify its display and recorder before collection, and
authorize any changes to saved calibration as the study lead.

### Moving participant screens between computers

Use a **Project Bundle** to preserve project styles, individual screen layouts,
element overrides and task pictures. The receiving computer can open the applied
designs without the original template library. Toolbox `.fpvsconfig` files omit
these appearance settings and font files.

1. In **Participant Screens**, choose **Open Sans** or **Arial** for a portable
   study. Studio includes Open Sans and its license when referenced. Arial comes
   from Windows. Fonts marked **(local only)** require a local installation and
   block bundle export. If Studio names one, check **Project style…**, then
   **Design layout** for screen defaults and individual elements.
2. Apply your changes, save the project and choose **File > Export > Project
   Bundle…**. If a task picture is missing, select it again in the affected task
   and save before retrying.
3. On the receiving computer, choose **File > Import > Project Bundle…**, review
   the local display settings and preview the participant screens before a visit.
   Use a Studio build that supports the saved designs. Older readers may reject
   the new fields.

If Studio reports a missing or unrecognized font or license in a transferred
study, request a fresh export from the saved project. Studio verifies the
[bundled files](EXPERIMENT_LIBRARY.md#participant-fonts-in-project-bundles)
against its approved copies.

### Recording system and electrode montage

The Recording selection is stored in `recording.recording_backend`. A saved
cap choice adds `recording.electrode_montage` to setup and completed configs.
Studio restores both fields when importing a config. The accepted choices are
listed below.

| Recording system | Electrode montage IDs |
| --- | --- |
| BioSemi ActiveTwo 64 (`serial`) | `biosemi64` |
| BioSemi ActiveThree (`biosemi_active_three`) | `biosemi128` for the radial A–D layout, or `recorded` |
| Brain Products (`brainproducts_triggerbox` or `brainproducts_parallel`) | `brainproducts_acticap_gacs_64`, `brainproducts_acticap_gacs_128`, or `recorded` |
| Unicorn Hybrid Black (`unicorn_udp`) | `unicorn8` for the factory layout |
| EGI Net Amps 400 wired DIN (`egi_din`) | Marker output only. Leave the montage and acquisition profile unset. |
| ANT Neuro eego mylab, 8-bit TTL (`ant_mylab_ttl`) | Marker output only. Leave the montage and acquisition profile unset. |

ANT handoffs carry the configured parallel-port address, pulse width and eego
Recorder sample rate. Other recorder handoffs omit these ANT fields.

EGI handoffs include the configured parallel-port address and pulse width. When
another device is selected, Studio retains those preferences in its project and
omits them from the exported recording declaration for older Toolbox readers.

`recorded` instructs Toolbox to use available recording coordinates. Earlier
configs may omit the montage. ActiveTwo and Unicorn may still identify their
fixed layouts through an existing acquisition profile. An older ActiveThree or
Brain Products selection leaves the cap unspecified.

Completed configs repeat the launch selection in
`completed_session.acquisition_evidence.recording.selected_backend` and
`electrode_montage` on that same object. The whole-study export carries the
corresponding pair on each `visits[].recording`. Editing the project after a
visit cannot change its captured pair. Studio rejects conflicting setup and
session declarations. Historical completed exports with only a session plan
leave the electrode montage unspecified. A named declaration requires a
consumer that recognizes the montage field. Toolbox validates the selected
cap against the EEG file.

When a completed config contains acquisition evidence, Studio checks the
selected recorder and effective output, even when the cap was left unspecified.
The project, visit, execution, and ordered run and condition identities must
agree. Condition IDs must be unique. When the handoff contains a marker
log, each attempt must have succeeded, follow the preceding trigger index
and match its role in the code map and its planned frame, code and label
when available. Both oddball map spellings are accepted. Start and oddball
codes must also agree with the setup, including a bound masking catch
when applicable. Ordinary FPVS condition starts must be on stream frame zero,
including after a fixation lead-in. For cycle-based FPVS, the logged oddball
count must equal the sequence count times the cycles per sequence. Every image
mode uses the condition start for the first base image and a base marker for
each remaining base image. Projected markers must retain the original field
types. Marker frames increase strictly within a run. Recorded
callback times cannot decrease, even across a missing timestamp. Neither
clock is compared across runs.

A completed run of N frames has a positive integer count and ends at frame
N − 1. A letter stream with distractor triggers can lead in at frame −1.
Historical summaries can omit frame counts or detailed marker logs.

Studio checks the frame count against the compiled run when creating a
completion receipt and again against the prelaunch snapshot on whole-study
export. The prelaunch marker schedule must also agree with the completed
plan. These checks run outside stimulus presentation. They do not establish
whether the recorder received each code. A rehearsal can reuse the participant and
session identifiers of a research visit. Separate execution IDs keep the real
recording in the roster, while conflicting mode flags on the same recording
require review before export.
The [runtime contract](RUNTIME_EXECUTION.md#completed-toolbox-handoff) describes
acquisition profiles and the evidence captured at launch.

The portable condition map uses display names as keys. Give each condition a
distinct name, including after trimming surrounding spaces. New conditions and
duplicates receive an unused event code and skip the project's oddball marker.
Export preserves the saved codes. Repeated JSON fields in a handoff are ambiguous
and Studio reports the repeated key.

Where a block order is present, each completed run's global, block and
within-block indices must identify that same occurrence. Declared pooled
orders have one block. Randomized blocks present each remaining condition
once per round. A restart can leave the first recorded round incomplete.
In either design, multiple conditions must appear without adjacent repeats.

For EGI DIN, ANT TTL and Brain Products, the setup and active recording
snapshot must agree on pulse width and any active parallel address. Studio
also checks the ANT and Brain Products recorder rates and the Brain Products
amplifier family. Missing snapshot fields remain unknown. The Brain Products
setup defaults to a 10 ms pulse. The saved EEG and physical timing need
independent verification.

### Display cadence in the handoff

Use finite positive numbers for refresh, base rate and optional stream duration.
Sequence counts, cycle repeats and the oddball interval require positive integers.
Boolean and quoted values are invalid for these timing fields.
Project saves retain the refresh target in `settings.display.preferred_refresh_hz`.
Both config kinds carry that setting in `display.preferred_refresh_hz`. A completed
config also carries the refresh used to compile the run in
`completed_session.refresh_hz` and the planned marker frames in
`completed_session.ordered_runs[].trigger_events`. The compiled rate applies to
every run in that session. The saved target can be absent or differ from the
compiled rate. Use the completed plan to describe a recorded session's planned
cadence.

For an ordinary periodic run, the frame gap between consecutive planned oddball
onsets and the compiled refresh determine the planned oddball rate. The oddball
rate times `protocol.oddball_every_n` gives the planned base rate. At 60.02 Hz, a
nominal 6 Hz image stream with an oddball every five images uses 50 display frames
per oddball cycle, giving 6.002 Hz base and 1.2004 Hz oddball. The authored rates
remain in `protocol` and condition overrides. Planned cadence is separate from
observed playback, the recorded marker positions and the EEG sample rate.

Toolbox keeps the configured and compiled rates in the project import receipt.
Both apps advise researchers of the tradeoff at 60.02 Hz. For a nominal 60 Hz
design, Toolbox keeps the requested frequencies for its standard FFT. The
1.2004 Hz planned oddball rate in this example is 0.0004 Hz above the 1.2 Hz
analysis target. At the same frame count, a nominal 120-second run is about
40 ms shorter at 60.02 Hz. Studio's software timing tests ended 36–38 ms earlier
than 120 s. The handoff leaves the recorded markers and sample clock intact.

### From oddball onsets to analyzed cycles

Check the FFT window before collecting a study. In Toolbox's experimental
marker-based workflow, 12 oddball onsets span at most 11 complete intervals.
At 1.2 Hz with 600 Hz EEG and a 256 Hz analysis rate, every three cycles
fit both sample grids exactly. Auto therefore keeps 9 cycles (7.5 s).
With 24 onsets it can keep 21 cycles (17.5 s).

Toolbox needs more than 10 analyzed cycles for its standard neighboring-bin
noise estimate. A shorter recording can still yield FFT amplitudes while
baseline-corrected amplitudes, signal-to-noise ratios and local z scores
remain unavailable. Check the matched recording's Spectral Eligibility
table for the actual window and any filter or noise-bin conflicts.

<a id="planned-whole-study-handoff"></a>

## Whole-study handoff

The whole-study writer uses `format="fpvs-study-handoff"`, integer
`format_version=1`, and the same `.fpvsconfig` extension. The study UUID
identifies the collecting project. `roster_revision` is the SHA-256 digest
of the ordered visits serialized as compact sorted-key UTF-8 JSON.
`roster_sequence` orders revised exports locally. Re-exporting unchanged
evidence preserves both values. Studio serializes evidence capture and
publication per study. It commits each sequence and revision before the
atomic destination replacement. An interrupted write can leave a sequence
gap, and retrying the same evidence reuses its reserved sequence.
`visits` links each execution to an as-run protocol version when known and
to its scientific setup in `setups`.
Retained numbered participant or session history without acquisition evidence
appears in the roster with explicit issues. The file contains recording
declarations and local marker attempts. EEG, participant answers and stimulus
assets stay in the lab's source files.

A completed visit with a [strict timing violation](RUNTIME_EXECUTION.md#playback-cadence-reporting)
retains its completion status and gains `timing_qc_strict_violation` in `issues`.
Studio checks the saved session summary and `logs/session_condition_history.csv`.
Look up the affected run, phase and frame there. A missed frame can alter
[phase and frequency estimates](https://findresearcher.sdu.dk/ws/portalfiles/portal/258782372/Adamian_etal_JCN_Attentional_Modulation_In_AAM.pdf#page=35).
An ambiguous visit identity blocks attribution. Missing historical flags
provide no timing assurance. Re-export the whole study to update older rosters.

A visit missing an as-run protocol version may carry an optional
`manual_version_assignment` with `version_id`, `version_label`, `reason`, and
`assigned_at` (UTC). Only the latest active assignment is included. The
annotation is part of the roster digest. The visit retains its captured
`protocol_version_id`, setup, and issues. Toolbox displays the assignment
during cohort review and continues to flag missing as-run evidence.

After all participants finish, the operator marks **Data Collection Complete**
in Studio and exports one study handoff. The Toolbox analyst opens
that file once and selects the study's EEG folder once. Toolbox inventories the
recordings, presents unresolved or ambiguous visit matches for review, and runs
the supported batch after the analyst resolves the required checks. Raw EEG stays in the
lab's recording files.

Give the collecting Studio project a persistent identity that works offline.
Reopening the study preserves this identity and existing execution IDs. A
standalone study saved from an edited or historical protocol gets its own
identity and exports only visits collected in that study. The same rule
applies to a separate project created from a template or Library experiment.
Restoring a protocol in place preserves the collecting project's identity
and the as-run revision of each earlier visit. Identify the exported roster
revision so Toolbox can recognize an already applied snapshot and preview a
later revision in the same analysis project. The project title, protocol
fingerprint and export timestamp alone cannot establish that relationship.

The file covers the study's completed research visits, including repeat visits.
Each execution refers to the protocol revision used at launch. Include each
revision's common protocol information once. For an in-place change after
research data exists, carry the author's short reason with the revision so
the Toolbox analyst can read it when reviewing the affected visits. The OpenFPVS
protocol fingerprint excludes recording hardware and display geometry. For every
execution, retain the effective hardware, display settings and compiled refresh rate even when the
fingerprint matches another visit. Preserve the execution and visit identifiers,
condition order, randomization, planned marker frames, actual trigger attempts
and operator-reviewed electrode exclusions. Keep unknown exclusions distinct
from an empty list. A sole legacy `N/A` label becomes unknown at export in both
formats. The original logs stay intact. An empty optional entry alone provides
no independent evidence that all electrodes were connected.
The cohort review lists known unfinished research
executions, including interrupted or aborted visits, as exceptions with their
recorded status. Exclude them from the completed visit count and processing
batch. Retain Test/Pilot evidence locally and exclude those runs from the
research cohort.

A linked continuation is a separate recording. Its session ID contains the
parent execution ID after the `continuation-` prefix. Only occurrences actually
completed in the new visit enter its completed handoff. Preserve the original
aborted or interrupted recording as an exception. Never join raw marker clocks,
copy completed rows forward or infer completion of an earlier visit.
When the study still contains the parent, check the participant, visit
order, recorded protocol and remaining run sequence against it. Follow the
links even if an intermediate visit retains only its participant record.
Two continuations cannot claim the same parent. Compare the counts and
codes in a surviving receipt with the other visit's full marker schedule
without filling in missing evidence. An unstarted occurrence consumes no
attempt. A missing ancestor or missing progress leaves the retry count unknown.

Individual run entries can include a one-based `presentation_number` within
the condition, a one-based `attempt_number` within that planned presentation,
and a `completion_status` of `not_started`, `interrupted`, or `completed`.
The completion status covers the occurrence, including its required tasks.
The separate run `state` describes playback. A linked retry keeps its planned
presentation number. A later presentation starts at attempt 1 when it is
first attempted. Fields with insufficient evidence are omitted. Toolbox
can flag incomplete occurrences during cohort review. It uses the EEG recording
for sample positions and marker review.

The optional `session_markers` array in the acquisition receipt, completed
handoff acquisition evidence and study visit records local sender attempts.
Each item carries `code`, `label`, `backend_name`, `attempted_at_utc`,
`status` (sent or error) and optional `message`. The supported sequences are
58 (early_stop), 59 (linked_restart) and 59 then 58. Completed visits can
only carry a successful 59. The attempt time must include an explicit UTC
offset of zero. Omit the field when there are no attempts. An empty list
does not describe a valid stop or restart.
Keep historical stimulus assignments intact when reading older evidence.
Condition starts and optional markers must leave 0 (reset), 55 (oddball),
58 and 59 free. These UTC values cannot locate an EEG sample. Use the
recorded stream to verify marker receipt.

Store the visit facts required for the final export in both compact and full
output modes. Build and write the distributable file at explicit study export.
Acquisition evidence, recovery and authorized session reporting keep their own
lifecycles. The export must work offline and must preserve the protocol used
for each visit even if the operator later edits the experiment.

Historical setup and completed-session files remain readable. New sessions retain
a content-addressed setup, the recording evidence and a private completion receipt.
The operator can export the completed session or the entire study later.
Verify a study with multiple participants, a repeat
visit, a mid-study protocol change, a Test/Pilot run, an unfinished research
execution and an ambiguous EEG match. The analyst must be able to identify the
included visits, see the unfinished execution as an exception and resolve the
recording match before batch processing. Also verify that two visits sharing a
protocol fingerprint retain their different hardware or display settings.
