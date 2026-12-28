# GUI Workflow

## GUI task routes

- **Open or switch projects.** See [opening and saving](#project-opening-and-saving) for project formats and [responsiveness](#authoring-and-project-discovery-responsiveness) for slow reads, cancellations and stale results.
- **Edit conditions in Setup.** See [Home and Setup](#existing-home-and-setup-flow) for copying conditions and editing sources, and [Setup acceptance](#setup-design-and-manual-acceptance) for the visible workflow.
- **Practice or continue a stopped session.** See [participant navigation and practice](#participant-navigation-and-practice) for the local controller and tutorial, and [interrupted conditions](#interrupted-conditions) for linked visits.
- **Launch with current participant results.** See [Launch](#launch) for preflight and [participant results workbook](#participant-results-workbook) for summary refresh.

The [project document recipes](agent/task-recipes.md#project-document-workflows) pair these workflows with their source owners and focused tests.

## Startup crash reporting

Settings > Diagnostics exposes default-on automatic error and crash reporting at the shared
`860x560` minimum and `1000x680` default sizes. The checkbox shows the preference
and remains available while the service connects. The recipient and exclusions
stay visible. Nonempty status messages also appear here and in the checkbox
tooltip and accessible description. **Show report details** reveals the system,
error and matching Windows crash fields without changing consent.
Reporting runs in the background on the first eligible launch. In a
visible smoke test with a fresh Windows profile, check that no crash-reporting
prompt or browser appears. Open Diagnostics in both themes at both sizes, read the
explanation and tab to the checkbox. Simulate a delivery failure, clear the checkbox
and restart to verify the saved preference remains off. Network and storage run
through the application-owned crash controller. See
[Bug reporting](BUG_REPORTING.md) for preferences, wire contracts and activation status.

## OpenFPVS Library access on startup

After root-folder setup and Welcome, Studio reads local protected Library access
in an app-owned worker. If enrollment is missing (including a pending retry), it
shows optional setup at minimum `640x420`, default `700x460`. Select **Sign in to
OpenFPVS** in Studio, generate a computer code in the browser, then paste it into
the Studio dialog and select **Connect this PC**. Join a lab under **My labs** on
OpenFPVS to see its experiments.
Successful enrollment is retained in the existing OS credential store. The code
is cleared when setup finishes or is dismissed. Existing configured access skips
this prompt without a network request. No project settings are changed.

**Continue offline**, Escape or window close dismisses setup for the current
launch; View > Experiment Library can connect later. Closing during enrollment
cancels the app-owned job and suppresses late UI updates, while a completed
enrollment remains saved. Errors leave retry/offline choices available. View-only
access permits catalog browsing and disables download; the server remains the
authority for permission and revocation. See [Experiment Library](EXPERIMENT_LIBRARY.md).

## Project review uploads

File > Export > Upload Project for Review opens a compact form at
minimum `760x600`, default `820x660`. Title/description are prefilled; enter contact,
confirm sharing permission and upload the whole project with one action. Library
enrollment is unnecessary. My Uploads refreshes per-computer decisions; Files holds
optional inventory. Preparation, hashing,
HTTPS and temporary-file cleanup run in app-owned jobs; close/shutdown cancels
without discarding an uncertain submission. See [Experiment Library](EXPERIMENT_LIBRARY.md)
for dependency closure, exclusions, bounds, review and manual smoke acceptance.

## Project switching

Project switches ask once for Save/Discard/Cancel and retain the current draft until
the replacement loads. New edits invalidate that approval. If closing is declined,
the replacement is disposed and the controller restores the original window.
Failed reads and canceled pickers leave ordinary close/save checks intact. Late
startup report notices ignore disposed Welcome and project windows.

## Private experiment sharing

View > Data Sharing & Comparison opens a two-tab dialog at `880x540`, minimum
`820x480`. The main view shows controls, sharing status, queue counts and the enrolled
study title. Privacy fields, action explanations, full enrollment identity and comparison
scope/cohort rules are available through the relevant control, title and table-header
tooltips. Comparison notices show only the current unavailable/error state.
The sharing tooltip lists age, sex, handedness, colorblind status, reviewed electrodes,
opaque study/session identity and available fixation metrics. Original participant
numbers, names, notes, EEG and individual task answers remain local. AB recall summaries
are not uploaded; the Comparison tab remains a fixation-task comparison.
Opening the dialog discovers matching studies through the computer's saved Library
enrollment. One match is selected automatically; multiple matches require a named
selection. Connect requests the existing separately approved Results identity,
without code or project-ID entry. Refresh studies rechecks availability; Lab access
opens the existing Library connection workflow. Long study names expose their full
title, version and identity through a tooltip. No match, unavailable lab access and
pending approval have actionable status text. Discovery is a cancelable worker job,
not a background enrollment or reporting opt-in.
First successful study enrollment defaults sharing on; every saved
off choice stays off. Enrollment never backfills history. App-owned jobs handle hashing,
delivery and descriptive comparison after
completed sessions, with opt-out/backlog release and cancel/shutdown guards.
Accepted uploads automatically archive older local history, keeping the latest
comparison and exact receipts/mappings. Startup retries eligible pending reports
for known projects without reopening them. After the pass, one dismissible modal
shows the full path and issue for the selected project. With multiple issues,
choose a project by name and folder. **Review sharing** opens its Data Sharing &
Comparison dialog. For conflicting Library and Results destinations, compare both
IDs and versions, then choose **Review Library link** to open Update Project Version.
**Change library link** is a separate, explicit edit. Review retains a current open
document and uses normal save and handoff checks when switching projects.
The notice uses `560x360` minimum / `680x440` default with scrollable, selectable
plain-text details. Dismiss, Escape and window close leave report state intact.
Successful checks stay silent. Presentation defers the summary until reporting resumes.
Welcome has no saved-report status line. Presentation cancels reporting across projects.
Retained uploaded counts the active local cache. Archive uploaded history remains a local retry without HTTP.
Active capture capacity is visible; Review captures offers confirmed local archival
of unchanged terminal excluded evidence when capacity needs recovery.
Copy protocol fingerprint supplies the hash for administrator project setup;
View OpenFPVS project opens the private website dashboard after enrollment.
An exact pending-enrollment scope conflict offers an explicit replacement prompt;
its default is No. Confirmed retry runs through the existing worker and rechecks
the pending credential before replacement. See the operator workflow below.
See [Data sharing](DATA_SHARING.md) for exact fields, cohort limits and activation.
Registered checks cover both tabs and connection states at minimum/default sizes.
For visible acceptance, open View > Data Sharing & Comparison, inspect both tabs at
those sizes, hover the checkbox/title/table headers for details, and exercise opt-in/out,
retry, archive and cancellation with a fake service. For a Library mismatch, confirm
the displayed versions against a disposable project. Open each review path from
Welcome. Check that dismissing the notice leaves the link alone and that confirming
the correct link clears the mismatch on the next scan. Production multi-machine
acceptance remains a separate service check.

## Participant navigation and practice

On Windows, open **Settings > Gamepad & Input**. Assignments apply to
this Windows user on this computer and stay out of the project and bundle.

1. Connect the controller and choose **Refresh**. Try **XInput** for Xbox
   controllers and Logitech F310/F710 in X mode. Try **Windows joystick**
   for D mode or other controllers exposed through the Windows joystick API.
   A device may appear under both sources. Use one source for all assignments.
   Clear the old assignments before switching modes, reconnect and remap.
2. Select the intended device. Press one digital button at a time to see its
   name and assigned action. The matching row lights up while held. Release
   to see the last press. Testing never submits an answer or edits a mapping.
   If nothing responds, use **Windows Game Controllers…** (or run
   `joy.cpl`), check the device in **Properties > Test**, then refresh in Studio.
   Stick movement and analog trigger travel are unavailable through XInput.
3. For a guided check select **Test controller…**. Press and release the
   requested buttons one at a time. With no assignments, use any three
   different buttons (two for a two-button device). Close when finished
   or choose **Test reconnect**. Unplug or switch the controller off and
   wait for **Controller disconnected**. Reconnect in the same mode and
   port, release all controls and repeat the first button. If the slot
   changed, close, refresh and check the assignments. Wireless receivers
   may stay visible after the pad is switched off. Disconnect the receiver
   for this optional test if needed.
4. Choose **Assign…** beside **Continue** for navigation or **Fixation response**
   for practice and scored fixation changes, including FPVS Oddball. For a task
   that accepts a key like F or Left, choose or enter that key under **Task key**
   and select **Assign button…**. Release the controls, press the button, then
   release and press it again to verify. Save each assignment separately.
   **Change…** replaces a binding. **Clear** removes that assignment on this PC.
   Use distinct buttons for each action, including any Explicit Detection
   answers configured in **Specialized Paradigms**.
5. Recheck after changing USB ports, wireless receivers or connected
   controllers. Device numbers can move. Identical pads may look the same
   to Windows. Test each physical pad you intend to use.

**Reading the diagram.** In the test, assignment and launch dialogs, an
outline marks an assigned button, a dashed ring marks the requested one,
and a filled button shows live input. The text gives the button and its
action. A quick tap stays in the last-press readout. In assignment, the
first segment means assigned and the second means verified. In a check,
follow the prompt above the diagram. Release both buttons before continuing.
Switching away from the launch check clears verification. Reduced motion
shows completed steps immediately.

**Generic gamepad** appears when Windows supplies no recognized model
name or a previously selected illustration is unavailable. XInput often
reports only the interface name. Its generic view shows A/B/X/Y, the
D-pad, shoulders, stick clicks, Back and Start. Windows joystick uses
a numbered view because the driver may order buttons differently.

When compatible illustrations are available, choose **Xbox layout**,
**Logitech F310**, **Logitech F710** or **DUALSHOCK 4** from the menu.
If the picture does not match, choose **Generic gamepad**. Your choice
applies to this device for the current Studio session. It changes only
the drawing. Verify each assignment by pressing the physical button.
Only digital controls reported by Windows light up. Moving a stick,
pressing a system key or touching a pad may send no button.

**Test reconnect** is optional and only available in Settings. It never
replaces the quick Yes/No check before a gamepad-enabled detection visit.

Release the controller between screens. When a saved controller is unavailable,
choose **Use keyboard** for this visit or cancel to check the mapping. After a
disconnect use the keyboard for the affected controls. Reconnect and test
before the next visit. Gamepad-enabled detection requires its own verified input.

Continue advances untimed participant instructions, practice prompts,
condition starts, feedback and breaks. It cannot bypass a timed page, answer
a question, report a fixation change or authorize a researcher override.

**Fixation response** follows the study's existing cross, bar or border rules.
A press on a single bar still counts as a false alarm when the task requires
both. Windows controller reaction times include delivery and polling delays.
For button times in `gamepad_responses.csv` and the longest interval between
observations in `gamepad_sampling.csv`, turn on
**Settings > General > Save detailed timing, event and trigger CSVs** before
the visit. See [Windows controller timing](RUNTIME_EXECUTION.md#windows-controller-timing).

**Task key** only works on screens that accept that key. It answers a raw-key
prompt. On choice or rating screens that also record a key, the participant
still selects the answer. Buttons cannot type text, fill in numbers, submit a
form or send Escape. The keyboard continues to work.

Open **Setup > Tutorial** to enable and configure participant practice.
Leave the introduction blank for standard instructions or enter up to
600 characters. Studio always gives the configured response key.
Choose 1–10 practice rounds, each requiring three correct attempts.
Select **Use condition images during practice** to show a short sample of
the starting FPVS image condition while the participant practices fixation.
They see real base and oddball images at the condition’s pace. Each attempt
shows at least one oddball cycle before the fixation cue. Practice sends no
EEG markers. Conditions without a standard FPVS image stream use fixation
practice alone.
**Allow R to repeat practice** offers another round on the last
results page. Space or the mapped Continue button starts the experiment.
For a cross task, clear **Use experiment settings** under **Fixation cross** to change
both colors, size and line width for practice only. Recheck it to follow
future experiment edits. While the editor is open, switching back restores
the practice draft. Applying with the box checked discards the override.
Bar and border practice follows the experimental layout, colors and response rule.
The editor keeps an existing practice cross for a later switch back to the cross task.
Choose **Apply tutorial** to stage the edits, or continue with the Setup
navigation to stage them and leave the step. **Discard** restores the last
applied settings. Check **Review**, then save Setup.
The participant's accessible color preset takes precedence in both practice
and playback. Practice requires fixation accuracy and an eligible condition.

## Interrupted conditions

For a study that permits continuation, enable **Allow repeat visits** under **Setup > Session > Participant visits** before collecting data.
During recording,
press **Escape** to stop early and end the current recording. Preserve its
EEG file. Return to **View > Interrupted Sessions**, select the stopped
visit and choose **Continue Session…**. Confirm the participant and color
vision setting, review electrode exclusions and start a separate recording.
The new visit goes through the normal recording and display checks.

If condition 3 stopped halfway, conditions 1–2 remain in the first visit.
The next visit starts condition 3 from the beginning, including its tasks.
Unfinished post-tasks also require replay of that occurrence. A stop during
feedback or a block break starts with the next occurrence. There is no
manual skip or insertion. Scheduled repeats stay in their original order.
A second stop continues from the newest linked visit. Earlier entries show
the successor and remain available for audit or a standalone rerun.

Continuation requires a verified recording, an unchanged protocol and media,
and a matching frozen plan with a safe remaining boundary. Older evidence
without these checks retains its existing rerun options. Never edit Setup
to recover a frozen schedule. Test and Pilot launches have no continuation.

After opening a project, Studio checks local session evidence in a background worker.
An interrupted-session window identifies the participant, visit, run occurrence,
condition and last recorded stage. Completed runs and not-started runs are listed
separately. A completed stimulus presentation with an unfinished follow-up activity
is explicitly distinguished from incomplete playback. **Acknowledge** records
that the operator reviewed the pending notice, then closes the window.
**Acknowledge All** covers every pending notice in the list. Check the
reminder count above the buttons before choosing it.
Acknowledged evidence stops appearing automatically when this project reopens.
Closing with Close, Escape or the window X does not acknowledge anything.

Acknowledgements are saved with the project's logs in an app-owned background job.
While saving, actions and dismissal are disabled. A failed save keeps the dialog
available for retry and reports the error. Original results remain incomplete;
acknowledgement never resumes an experiment or marks missing conditions complete.
New interrupted executions, run occurrences or updated evidence remain pending.

**View > Interrupted Sessions** includes acknowledged history and its acknowledgement
time, preserving manual review and rerun actions. It works offline and independently
of crash-report email. An unavailable original plan for acknowledged evidence does
not repeatedly reopen the automatic notice; real inspection errors remain visible.

**Re-run This Condition** uses the original saved compiled occurrence, including its
before/after activities, in a new participant visit. The original results remain
unchanged. Enable **Allow repeat visits** under
**Setup > Session > Participant visits**. The rerun goes through the
usual participant, recording, display and hardware checks. Test/Pilot mode must be off for a participant retry. Older acquisition receipts
require confirmation that the session is no longer running. If the original plan is
missing or its recorded protocol version is no longer active, **Re-run with Current Setup**
offers one occurrence of the same
condition using current project settings and a new randomized schedule, with an
explicit confirmation. If the condition was removed, this action is disabled.

The recovery dialog has a `640x440` minimum and `760x520` default size, with full
condition names and paths in selectable, scrollable details and combo-box tooltips.
Registered `tests/gui/test_condition_recovery_dialog.py` covers both sizes and themes,
legacy confirmation, missing plans, completed playback, launch guards, acknowledgement
save/retry and background query behavior. Visible manual acceptance: open a synthetic interrupted project, verify
run six is distinguished from five completed runs and two not-started runs, cancel
participant collection, then retry one occurrence and verify a separate visit. Close
and reopen the project after acknowledging: no automatic notice should appear. Inspect
View > Interrupted Sessions to see the retained record, then create a new interruption
and confirm it still prompts. No real EEG hardware
or participant data is needed for this acceptance.

## Bug reporting

Help > Request a Feature opens a separate text-only draft at 700x480
(minimum 620x440), with a 4,000-character counter and copy/save actions.
It collects no logs. Both reporting actions use the approved service by default.

Help > Report a Bug opens a native report editor at 860x760 (minimum 760x680).
Error popups also offer Report this bug. Please!, with plain-language explanations
and original technical details under Show Details. The button prefills a fresh
report; reproduction notes are optional. Details and Diagnostics support editing/excluding logs,
copying, and saving a text report without a project. Drafts are stored locally
for seven days. Reports are sent only after explicit submission and the existing
browser verification; no Cloudflare/GitHub infrastructure is created by the desktop app.
See [Bug reporting](BUG_REPORTING.md) for configuration, retention, acceptance,
and the HTTP contract. Qt jobs remain app-owned and never block the GUI thread.

## Frameless Setup layout and copy

Setup uses a persistent sidebar with eleven numbered steps. Experiment contains
Project and Demographics. Design contains Conditions, Event Markers, Display,
Image Size, Timing and Session. Presentation contains Fixation and Tutorial.
Review stays at the bottom.
The highlighted number identifies the current step. Jumping ahead leaves the
skipped steps unvalidated.

The common heading shows the active step and, outside Project, the study name.
Each step uses the full width between the heading’s side margins, with an 8 px
top inset. Labels and related controls stay grouped within the cards. Back and
Next share a common size. The action row stays at the bottom while lists,
tables or long Display content scroll. The normal 1120 × 820 window uses a
shorter layout on scaled desktops down to a 640 px client height. When opening or switching between Home and Setup, Studio fits the
window frame within the current monitor's work area where the minimum size allows.
Studio preserves maximized windows and restores a custom Home size when it fits.
The Fixation step groups behavior and timing on the left, with response and
appearance on the right. **Preview fixation…** opens the live preview from its
button using Studio’s shared dialog transition. Studio and system reduced
motion preferences open it immediately. Tutorial follows Fixation and owns practice settings.
The Fixation condition comparison shows the same guidance as the project limit
and cannot change a setting.

The guided Conditions editor refreshes its list from document changes. Timing
retains drafts and validates them between steps, with table rows refreshed when
Timing is visible. The compatibility Assets and Run views refresh when shown.
Assets imports copy and inspect images in the background, then update the selected
condition source and catalog. Finish an active import before closing or changing
experiments.
The older Conditions editor is created on request and retains its draft handling.

Project uses a single column. The project name and optional internal
description sit above the read-only category and folder. The
full folder path is available through its tooltip and accessible description.
Selecting **Next** with a blank name focuses the name field and shows an inline
error. Entering a name clears it. Edit participant-facing instructions for each
condition in Conditions.

For a visible check, recover from a blank name, select the display rate before
Timing, and Tab through calibration in Display. At a short window height,
check that long Display status messages can scroll while Back and Next stay
visible. Toggle **Allow repeat visits** in Session. Open the fixation preview
with normal and reduced motion. In Tutorial, edit the introduction and check
the preview, then apply or discard the draft. Confirm Review shows the same
counts on both views. Edit a completed
step, choose **Back to Review**, and check that Studio returns to the same tab.

Conditions places a searchable organizer beside the selected condition. The editor
shows its position in the authored order, with its name, EEG trigger and stimulus type
above the paired image folders or word lists. The lower section groups presentation,
appearance, participant screens and instructions. The list and word editors grow
with the window. At smaller heights, spacing tightens to keep the controls in view.

Timing owns FPVS frequency, oddball cycles, derived duration, presentations and cadence.
For ordinary FPVS, **Default stimulus frequency** and
**Base presentations before each oddball** share the toolbar. Four base
presentations make a five-stimulus cycle. The cadence field updates the existing
saved interval immediately. Enable **Custom frequency** in a row to set a separate
rate, or clear it to inherit the default. **Discard** and **Apply timing** control
the frequency, cycle count and presentation count drafts. Long condition names
retain their full text on hover.

**Stimulus preview** shows the selected condition's first two cycles. It uses the
compiler's whole-frame timing resolver with the current drafts to show stimulus and
oddball rates, base and oddball counts, and stimulus time per presentation and across
repeats. Stimulus time excludes the fixation lead-in, tasks and breaks.
The preview needs a configured refresh rate. Explicit Detection uses its own trial
design in Conditions. Masking keeps its own cadence field and native AB keeps its
stream summary.

For a visible check, open Timing at default and short heights in both themes. Set
four base presentations and switch between conditions at 6 and 5 Hz. Tab between
the toolbar controls, change the cycle and presentation counts, then discard them
and check the preview. Save and reopen after a cadence edit. Registered coverage
is in `tests/gui/test_condition_timing_table.py` and
`tests/gui/test_setup_experiment_display.py`; visible Qt checks remain opt-in.
**Display** has the monitor refresh target, optional fullscreen check, and
background. **Display calibration** is always visible below those controls.
Set viewing distance, physical screen width and resolution there. With
**Use experiment display resolution** enabled, the estimated resolution
appears beside the checkbox and the saved manual values remain visible.
**Restore Studio defaults** follows both sections when defaults are saved.

**Session** has compact order, presentation, and visit settings. **Edit condition
order…** sits beside **Condition order**. Managed Attentional Blink and Masking
repeats stay in Session. **Participant visits** contains **Allow repeat visits**.
The fixed start key is displayed as a value.

**Tutorial** places the practice toggle, introduction, round settings and
fixation preview on the page. On short windows, Tutorial scrolls with Back and
Next anchored. Practice depends on fixation accuracy tracking and a supported
condition. **Review** opens **Experiment flow**.
Both Review views share condition, presentation, and authored before/after task
counts. **Settings summary** uses one row per section with repeat-visit status
and expandable Session order details. Edit a completed step directly and choose
**Back to Review** to return to the tab you were using.

The `experiment` and `timing` routes open Timing. The `display`, `runtime` and
older `display_session` routes open Display. `session` and `tutorial` open their
respective steps.

During Windows image preparation the existing Studio launch dialog shows
condition position and prepared image counts. Counts refer to distinct render
variants, so repeated events can reuse an image. On an extended desktop Studio
can remain visible on the researcher monitor. On one monitor participant playback
covers it. If preparation crosses about half a second during image loading, the
participant sees only “Preparing the next condition..” on the presentation
background. A fast load skips that message. The progress rail disappears before
playback. No extra screen, button press or fixed four-second wait is required.

Display keeps refresh, optional **Check refresh rate**, and background controls. Setup
can continue without running this check or after a failed check; there is no mandatory
verification banner or required-verification state in Review. Busy checks still finish
before navigation, and incompatible timing remains blocking. Successful frame math
and SOA recaps are available through the refresh tooltip, with measured monitor detail
on the verification status tooltip. Errors, approximate-timing warnings and verification
state remain visible. Conditions removes repeated AB stream/SOA explanations and
redundant rate text from each list entry; participant instructions remain per-condition
through Edit Instructions. Optional task interpretation is available on the task button.
Review summarizes the native AB character height and digit/letter stream, without
image-geometry wording.
See [Frontend](FRONTEND.md#setup-text-hierarchy) for the descriptive-text policy.

Display comes before Timing. **Next** on Display confirms the 60 Hz default
when no target was selected. The fullscreen check remains optional. A project
opened directly in Timing without a target shows **Open Display**. Set the rate,
then choose **Back to Timing** to continue with the same draft. Timing can carry
staged edits into Session for saved-order repair. Session applies the draft or
returns to Timing if the timing values are invalid.
Registered coverage is in `tests/gui/test_condition_timing_table.py`.
Check default, missing, unsupported and changed rates in both themes.

Mixed image presentation frequencies must all fit the selected refresh using whole
frames; Setup and compilation identify incompatible conditions without changing
authored frequencies. The canonical rule is in [Run timing](RUNSPEC.md#timing-model).

### Demographics setup

Open **Setup > Demographics**, between Project and Conditions. New and existing
projects start with Age, Sex, Handedness, and “Are you colorblind?” unless a
questionnaire has been saved. Select a question in the outline to edit its wording,
type, choices, and **Required** setting in the editor. Types include short answer,
paragraph, multiple choice, checkboxes, dropdown, linear scale, rating, date, time,
age (1–120), and yes/no. Multiple choice and checkboxes can offer an **Other** text
answer. Linear scales can label both endpoints. New questions start optional and
the four Studio defaults start required.

Duplicate or delete the selected question. To set the order in Participant
Information, drag a question in the outline or select it and press **Alt+Up**
or **Alt+Down**.
The moved question stays selected in its new position and uses the shared
[row reorder feedback](#choose-and-save-condition-order).
The organizer shows each question’s response type and required status.
**Participant preview** shows the selected question with its launch controls.
Try an answer while editing. Switching questions or leaving this step clears
the preview. **Preview questionnaire** checks the entire form without recording
answers. Use **Discard draft** to recover from unfinished edits.
An empty questionnaire leaves participant number and electrode review. **Restore
defaults** replaces the draft with the original four questions in Studio order.
Save Setup to persist the list in `project.json`.
Project bundles and `.fpvsconfig` setup handoffs carry the authored questions.

Test Mode skips demographics by default. Select **Show demographics in Test Mode**
to try the questionnaire after confirming a test from Home or Run. This
preference applies to all projects for the current user on this computer.
Test Mode itself still starts off each time Studio opens. For a one-time
check of the draft, choose **Preview questionnaire** without starting a run.

During a test, **Launch Test** checks required answers and formats. Cancel
or Escape stops the launch. Each rehearsal starts blank and discards answers
before playback. It collects no participant number or electrode changes.
Answers never reach visit records, reports or fixation color selection.
An empty questionnaire skips this step. Pilot Mode and participant visits
continue to collect answers normally.

In an approved visible session, open Setup at `1120x820` and use Next from Project
to reach Demographics. Add a long multiple-choice question, edit its choices, enable
Other, duplicate the question, and drag it above a default. In Light and Dark,
check that **Add question** stays below the outline, and try both reorder
shortcuts. Fill the choice list to its limit and check that both the editor
and the preview scroll while actions stay visible. Try an answer, switch to a
different question and return to confirm the answer cleared. Check that invalid
choices keep the draft open. At `600x360`, preview a mix of types
with an optional blank and a missing required answer. Save and reopen, then check
that Participant Information from Home and Run shows the same order and controls.
Check the empty and restored questionnaires. Complete a compact session with a
paragraph and checkbox selections, then inspect **Demographic Answers** in
**View > Open Participant Results Workbook**.

For a test launch, first leave **Show on every test launch** off. Check that
confirming a condition skips the questionnaire. Turn the preference on and
try the form from both Home and Run. Cancel once, then enter a distinctive
synthetic answer and complete a test. The next form should be blank. Check
that test ID `0` has no demographic answers in the results or exports.

## Launch

Run the authoring application with:

```powershell
.\.venv3.11\Scripts\python -m fpvs_studio.app
```

The installed script entry point is also available as `fpvs-studio`.

In experimental Windows Studio, Home and Run use the same
[Qt Quick participant presenter](ENGINE_INTERFACE.md#windows-studio-participant-pages)
for Test/Pilot, recording and eligible retries. Verify the chosen display with
Test Mode before collecting data. Escape, closing an active participant page
or loss of focus interrupts the visit. Keep the saved project with the visit
records because a compiled session or exported config alone cannot recreate
a custom layout.

Each Windows or Mac launch from Home or Run, including an eligible interrupted-condition re-run,
detects connected desktop monitors in a worker before participant entry. With two or
more monitors, **Choose experiment display** shows display numbers, physical pixel
dimensions and a **Primary** marker. Windows also shows the current native rate
when available and labels dynamic modes. These are mode readings. The live
fullscreen measurement happens separately.

Studio preselects the experiment display saved in **Settings > Display** and
asks for confirmation even if only one display is connected. Without a saved
preference, Windows uses the last confirmed display in this Studio window, and
the operating system's primary display is the initial choice. The same picker
serves Setup, Image Size preview, Home, Run and retries. **Continue** confirms
the output; **Cancel** stops the action. If the preferred or last-used output
disappears, choose a replacement explicitly. A single display proceeds
automatically when no confirmation is needed. Discovery errors block the action
with retry guidance. Display assignments stay in Studio's local preferences.
The dialog has a `520x220` minimum and a `560x240` default size.

**Check refresh rate** uses the same selector to verify the intended monitor and
update the project's timing target. Choosing a launch monitor does not change that
target or calibration; the existing refresh and resolution checks remain authoritative.
If a monitor is disconnected, launch fails explicitly rather than using another screen.
Mac selection uses CoreGraphics' primary display, independently of keyboard focus.
Mirrored secondary outputs are not independently drawable and do not add selector
choices. Mac local calibration, the bounded refresh probe and session playback all
use the selected native display identity, including its Retina backing dimensions.
Existing Test/Pilot, fixed-refresh and explicit resolution-update rules still apply.
Linux retains its existing primary/default display policy.

Setup's optional **Check refresh rate** action and automatic launch preflight use the native configured
mode for the selected Windows/Mac monitor (otherwise the primary/default display), plus
a temporary fullscreen PsychoPy stability
observation. Windows recognizes a 60.02 Hz signal even when the desktop mode is
labeled 60 Hz. Windows timing status identifies the checked display, its approved
rate and the measured rate. Changing to another display invalidates the status,
even when both rates match. The tooltip includes the signal and project target.
The Run page's manual preflight checks the project and offers a recommendation
for the chosen output. Acquisition performs its own fullscreen check at launch.
Windows Test/Pilot skips that automatic measurement. Use **Check refresh rate**
to verify a monitor explicitly before testing. KDE Linux uses KScreen's current-mode and VRR data,
while Linux X11 uses XRandR. Variable-refresh configurations remain blocking for
timing-sensitive playback.

On Windows, **Check refresh rate**, Run preflight, and launch from Home or Run
first check for a higher fixed refresh rate when the presentation display uses
60 or 60.02 Hz. The dialog shows the highest available rate at the current resolution and
recommends the highest rate supported by Studio timing checks. It shows the
display number when the workflow supplies a selected display. **Open Advanced
display settings** opens Windows Settings and ends the pending action. If Settings
fails to open, the dialog stays open and shows the manual path. After changing the
rate, return to Studio and use **Check refresh rate** on the same display to update
and verify the project's refresh setting. **Continue at 60 Hz** or
**Continue at 60.02 Hz** proceeds with normal checks. Continuing is the default
when there is no higher supported option.

At 60.02 Hz, Display shows the Toolbox timing advisory beside the
refresh controls. On Windows, the advisory also appears before Home or Run launch
and before a refresh check, including when no higher mode is available. Choose
**Continue at 60.02 Hz** to proceed. For a 60 Hz design, Toolbox uses the requested
frequencies for its usual FFT. The 60.02 Hz frame cadence shifts the stimulus
frequencies relative to those bins and shortens a nominal 120-second stream by
about 40 ms. Studio timing tests measured a 36–38 ms difference relative to 120 s.
See [Display cadence in the handoff](PROJECT_CONFIG.md#display-cadence-in-the-handoff).

On Mac, the check offers Cancel and a bounded probe; failure/cancellation leaves the
rate unverified and enables retry. Application shutdown cancels a running Setup check.
The [runtime contract](RUNTIME_EXECUTION.md#session-flow) owns timeout/cleanup rules.

## Welcome Flow

Welcome shows the running version as `FPVS Studio Version <version>` above its
project actions. Open Project remains the default action.

### Experiment Library

**View > Experiment Library...** and **Create Project > Download from library** open
the same whole-project browser. **Settings > Account > Manage Studio Connection**
and **Settings > Workspace > Manage Library Access…** open its connection controls.
To move an existing lab-code connection to a personal account, disconnect it and
select **Sign in to OpenFPVS**. Search/select an experiment, then
**Download and set up experiment** verifies its archive and reuses the normal
destination review, new-folder import and display-settings flow. Imported projects are
independent editable copies; Setup and production preflight remain required. Individual
condition imports are deferred to Phase 2.

Library-linked projects check for newer versions on open and every five minutes
while idle. Eligible versions show a Home notice and an automatic update-review
offer. Offers wait for presentation and other dialogs to finish and for Studio
to regain focus.
**File > Project > Update Project Version...** also checks manually, controls automatic
checks, and links earlier downloads explicitly. **Update current project** is primary
for a known older linked version; it replaces authored settings/stimuli in the same
folder, retaining participant data/local setup and a recoverable authored backup.
**Download separately** remains secondary. Review explains collection changes and
any Results reconnection requirement. Unresolved saved Results evidence blocks
replacement. During transfer the dialog shows bytes as a percentage and a Cancel
action. **Remind me later** defers the automatic offer for 30 minutes. See the
[version workflow](EXPERIMENT_LIBRARY.md#project-version-checks).

Library jobs use the application-owned coordinator. Close/Escape/cancel drain transfers;
**Cancel setup** cooperatively stops extraction before commit. The cache lease lasts
until review/import completion. Details, access/storage boundaries and the full visible
acceptance path are in [Experiment Library](EXPERIMENT_LIBRARY.md).

Library minimum/default sizes are `900x640` / `1040x760`. Welcome has four project
actions at `760x520` minimum and `1120x720` default. Settings uses `860x560` minimum
and `1000x680` default sizes, including Library, Test Mode and AB Pilot Mode controls.
Check long content and every connection/progress state in both
themes. Registered Qt coverage remains opt-in in an approved visible environment.

### Local project entry points

If no valid FPVS Studio Root Folder is configured, FPVS Studio first shows a
`Set Up FPVS Studio` dialog explaining the root folder before opening the native
folder picker. Canceling the picker returns to the setup dialog; choosing
`Exit FPVS Studio` quits without configuring a root.

After the root is configured, a `Default EEG Hardware` picker asks: "Please select
your default EEG hardware. You can change this choice later." It lists BioSemi
ActiveTwo, BioSemi ActiveThree, Brain Products TriggerBox / Plus,
Brain Products parallel port (actiCHamp), and Unicorn Hybrid Black.
Its electrode montage choices follow the selected recording device. Continue requires
an explicit device choice. The picker is
`640x300` at minimum/default size and uses no hardware probes. Existing installations
without this preference also see it once, after their saved root is validated.
Exit retains the root but leaves hardware unset, so setup resumes on next launch.
An unreadable preference requires a new choice; a failed save offers retry without
applying it to an open document. Welcome and Library enrollment follow this step.

The welcome window provides:

- `Create Project`
- `Import Project Bundle`
- `Open Project`
- `Change Root Folder…`
- `Settings…`, including the computer's default EEG hardware

Welcome retains `760x520` minimum and `1120x720` default sizes. Settings is a
centered secondary action beneath the four existing entry actions. Its responsive
single-column layout uses compact controls so all five actions remain within the
same minimum size; import-busy state disables Settings with the other actions.

For a visible smoke check, open Welcome at both sizes in Light and Dark. Verify
that the five actions fit and the window has no menu bar. Open a project and
verify that **Tools > Image Equalizer** opens the dialog.

`Change Root Folder…` reopens the guided root-folder setup and native folder picker
without requiring a project to be open. Canceling either step leaves the configured
root unchanged.

Creating an experiment first offers **Create manually** or **Download from library**
with 36-pixel-high buttons.
Downloading opens the Library without creating a blank project. Manual creation shows
**FPVS-Oddball** and a disabled **Standard FPVS (Coming Soon)** card. Choose
**Specialized Paradigms → Attentional Blink…** below the cards to start a letter
stream with digit recall. For cognitive-load
studies, add a pre-task or the **Backward counting** modifier to an FPVS-Oddball condition.
Enter the project name and parent folder on the details page. Studio starts with the
category's built-in defaults. Back returns
through category to the source choice while retaining the manual draft. The category
locks when the experiment is created. See
[Experiment categories](EXPERIMENT_CATEGORIES.md) for persistence and legacy separation.

The creation dialog has a `760x500` minimum and `800x500` default size. Its final
page, **Name your experiment**, groups Project Name and Save Location vertically.
Save Location remains editable and exposes the full path by tooltip. A **New folder**
hint previews the project folder name beneath that location without creating files.
Back sits at the lower left, with the standard Create Experiment/Cancel pair at the
lower right. Keyboard navigation follows the field order.

For visible acceptance at both dialog sizes in Light and Dark, choose **Create manually**,
check both card labels for clipping and confirm that Standard FPVS stays disabled.
Choose Attentional Blink and go Back. Continue must require a card choice unless
a card was already selected. Check that the name and location draft survive.

Opening projects reloads the configured FPVS Studio Root Folder and lists current FPVS
project folders discovered beneath that root. Discovery excludes the reserved
`.fpvs-studio` app-metadata subtree, including templates, staging files, and backups.
Recent projects outside the configured root are not included. The dialog can open a
project, rename its display name, or move a project folder to the Windows Recycle Bin
(native Trash on Mac; failed Trash never substitutes permanent deletion)
after an explicit Yes/No confirmation. **Rename...** pre-fills the selected name and
saves only name/update-time metadata. Folder names, experiment IDs, stimuli and run
records stay in place. The currently open project's title updates immediately, while
other unsaved edits remain unsaved. Empty names are rejected; Cancel and failed writes
preserve the original file. Renaming retains the selected project and clears the search
filter so the new name remains visible. Search matches project names and folder paths,
keeps the selected project while it matches, and selects the first visible project
when it is filtered out. The search field has a clear button. An unmatched search
offers guidance to try another name or folder. Copy Path copies the selected project
folder path. The currently open project is shown but cannot be deleted from its own
open window. When a discovered
folder contains an unreadable or incompatible `project.json`, the dialog keeps Open and
Delete and Rename disabled and asks the user to verify the configured FPVS Studio Root Folder and
the project's FPVS Studio version.

Ordinary project saves, stimulus-manifest saves, template-library saves and metadata-only
renames use the shared atomic UTF-8 writer. It flushes a unique sibling temporary file
before replacing the destination; a failed write or replacement preserves the previous
file. This is single-file atomicity, not a project/manifest transaction.
Brief Windows replacement locks retry the same atomic operation for at most 150 ms;
persistent access failures still surface and never fall back to truncating the file.

Changing a condition's image folder stages a fresh independent pool through preprocessing.
Copied images are decoded and inspected before the selected condition adopts the new set;
old filenames cannot merge into the replacement. Other conditions sharing the previous
set remain unchanged, and old source files are retained. Failed copy/inspection removes
only owned staging; a later manifest-adoption failure preserves the old document/manifest
and may retain the completed unreferenced pool. Conditions and other source-selection routes
share this intake operation. Non-Qt coverage is `tests/unit/test_preprocessing_import.py`;
registered designer coverage also checks repeated replacement.

Importing a new project from Welcome uses the same `.fpvsbundle` import workflow as
`File > Import > Project Bundle...`. Dropping a local `.fpvsbundle` file onto the
Welcome window starts that project-import workflow for the dropped bundle. The Welcome
surface shows modal staged progress during background import, disables all Welcome
actions until the operation finishes, and does not allow the Welcome window or progress
surface to close while the import is active.

Existing projects carry their saved condition defaults and timing in the project file.
The desktop workflow leaves historical condition template libraries in place.
The Settings dialog can reopen the root-folder setup guide and choose whether launched
sessions write full `runs/` folders or compact summary logs
only. It also exposes the default-on `Require recording confirmation before launch` launch gate used
before runtime launch, plus `Show the reminder on Home` to hide/show the
Home ticker without disabling launch confirmation. Windows/Linux and macOS source
expose Experiment Test Mode for explicit
no-hardware launches. Mac authoring skips first-run EEG setup; launch requires Test
or AB Pilot mode and preserves authored recording settings. If only the saved lab
refresh prevents readiness and an approved refresh can fully resolve it, Home and
Run offer **Check Local Display** and allow launch to reach local confirmation.
Structural validation and the actual confirmed display's compilation/preflight still
block invalid playback; Windows/Linux readiness is unchanged. Before Home and Run
launches, the local display dialog shows the detected backing resolution and refresh
rate. The physical width and viewing distance start from the project values. Enter
the measured values for the local screen. A mismatch shows configured and detected
pixel dimensions. **Update resolution and continue** explicitly saves the target
width/height (and fixed-resolution policy) in the launch worker before compiling;
save failure blocks playback. Cancel preserves the project. Matching resolutions
require no write. Physical width, viewing distance and detected refresh stay in the
transient test copy; recording settings are unchanged.
Mac playback and refresh probes use a child process's main thread, retain refresh
verification and defer teardown until completion. The Mac test confirmation explains
desktop-sized presentation without exclusive capture, foreground-window keyboard
input, Escape abort and Command+Tab recovery; this input is not acquisition-qualified.
Native presentation hides the Dock/menu bar while active and restores prior settings
on close/failure. Corrected Retina coordinates keep task text and controls in view.
Mac update UI instructs users to
pull changes from the remote repository and rerun the source setup helper.

## Studio display defaults

Open **Settings > Display** to see connected displays, their pixel dimensions
and reported refresh rates. **Refresh list** reads the current system mode.
**Windows Display settings** opens System > Display, where **Identify** labels
the physical monitors and **Detect** can look for a missing display.

**Studio display** sets where Studio opens its windows. When **Show preview**
is on, the small preview window follows the current selection before you save.
It hides if the selected monitor disappears or when you leave the Display page.
**Experiment display** preselects the screen at launch confirmation. Studio
stores both roles in the local user profile.

Enable **Apply these settings to new projects**, enter the resolution and
refresh target or choose **Use detected mode**. Studio copies the selected
experiment display's reported mode, or the system primary display's mode when
using **Choose at launch**. For **Screen width**, measure the visible width of
the experiment display in centimeters, excluding the bezel. Leave the field
blank to keep the project's width. Select **Save display settings**. The
fullscreen **Check refresh rate** action in Setup verifies frame timing.

New projects start with a copy of the saved values. In **Setup > Display**,
**Restore Studio defaults** applies the saved resolution, refresh target and
any measured width to the open project. The usual project save and version
review still apply. Viewing distance, background and participant records are
preserved.

For a visible smoke check at the Settings minimum and default sizes, refresh
the display list, open Windows Display settings, and switch the Studio display
with its preview enabled. Save a measured width and open a new project.
Confirm the value in Display calibration. In an existing project, edit the
width and restore Studio defaults. Verify that the launch picker still asks
for a new selection when the preferred experiment display is unavailable.

## Settings appearance and layout

Settings lists General, Recording, Display, Appearance, Workspace, Gamepad & Input
(Windows), Diagnostics, Advanced and Experimental. Account sits below a divider
at the bottom, above the version. One native `QListWidget` supports mouse and
keyboard selection across the divider. The gap cannot select Account. The
current category heading appears above the controls on the right.
If Studio cannot save a recording default, appearance preference or root folder,
it keeps the previous value. After write access returns, retry the change in
the same session. The active root switches only after the new location is saved.
The sidebar's Settings heading and the selected category title establish the hierarchy.
Page titles, section headings and subsection headings use the shared text hierarchy.
The sidebar marker moves to the newly selected row in up to 150 ms. The selected
background, page and keyboard navigation update immediately. Rapid selections
retarget the marker from its current position. The marker snaps into place when
Windows Animation effects are off or macOS Reduce motion is on.

General groups run exports, recording reminders and eligible local testing
options. The Home reminder depends on launch confirmation. Appearance owns
the exclusive **Light** / **Dark** / **Auto** toggle and **Reduce motion**.
Workspace keeps **Change folder…** with the active root path. Its tooltip
and accessible name retain the full path. When available, **Experiment Library**
has its own subsection for **Manage Library Access…**.

Recording groups saved project and computer settings above the hardware editor.
Inline port actions are 32 logical pixels high. The 36-pixel project and default
actions share a width. Display matches Save and Close to its other actions. In Settings,
**Trigger support** reads **Verified** for BioSemi, Unicorn and BrainVision.
EGI and ANT indicate software verification with hardware verification pending.
The first-run picker keeps the full labels. Each recording still needs its own
marker receipt and timing checks. For a visible smoke check at both Settings
sizes, open Recording with and without a project, switch devices and check
the trigger support, saved summaries and port feedback. Tab through the
controls after restoring the computer default, ending at Close.

Account is available from Welcome and an open project. In **OpenFPVS account**,
**Manage Account** opens `https://openfpvs.com/account` in the default browser.
If the browser fails to open, the page shows a selectable address. The separate
**Experiment Library** row explains offline access and opens the Studio Library
dialog through **Manage Studio Connection** when available. Its button matches
the size of **Manage Account**. In a visible smoke
test, check both rows and their Tab order at `860x560` and `1000x680` in light and
dark themes. Follow the computer-code prompt, then try **Continue offline** from
the startup dialog.

Diagnostics groups automatic reporting, its privacy summary and any delivery
problem under **Crash reporting**. The **Updates** subsection appears when update
status is available. Expand and collapse **Show report details** with Space.
Only the field list fades, in up to 160 ms. Focus stays on the button. A second
press reverses the transition. Studio or system reduced motion makes it immediate.
See [startup crash reporting](#startup-crash-reporting).

Advanced shows the password field when enabling developer mode, with inline
errors or a pending restart when applicable. Installed Windows builds also
offer maintenance. Experimental shows the **Recorder connection** subsection
only while BioSemi ActiveTwo verification is enabled. Changing pages preserves
drafts and inline errors. Keep the existing enable confirmation and masked key.

The content uses a stacked page area with vertical scrolling when its content needs
additional space. Navigation and Close stay reachable while the selected page scrolls.
The layout prevents horizontal clipping and exposes long paths through their existing
tooltips. Welcome and open-project Settings share an `860x560` minimum and `1000x680`
default size across Library, Test Mode and AB Pilot Mode eligibility.

Theme selection applies immediately and persists for this computer in
`appearance/theme_mode`. Missing or invalid values resolve to `Auto`. Auto's tooltip
is `Follow the system theme.` It follows OS color-scheme changes while Studio is open;
explicit Light/Dark remain selected through OS changes, and returning to Auto uses the
current OS theme. Auto releases the native `QStyleHints` color-scheme override with
`Qt.ColorScheme.Unknown`; existing palette observers restyle open windows/dialogs.
The preference stays outside project/config/bundle/compiled contracts and does not edit
the experiment's authored display background or scientific settings.
The theme selector slides to the saved choice in up to 180 ms and retargets on
subsequent selections. It snaps into place when interface motion is disabled.

Reduce motion applies immediately and persists for this computer in
`appearance/reduce_motion`. It stops Studio interface transitions and repeating effects,
including the reminder ticker and progress indicators. The reminder and progress state
remain visible. With the option off, Studio still honors system motion preferences.
Detection editor motion and the pointer outline on detection questions respect
this preference. Participant input, authored stimulus timing and stimulus
previews remain unchanged.

If the theme callback fails, Settings restores the previous selected button and shows
`Theme could not be saved. Try again.` inline. Successful selection clears that error;
no routine success paragraph or additional confirmation is shown.

Visible acceptance covers every category at the minimum/default sizes in Light, Dark
and Auto, longest paths, relevant unavailable/error states, keyboard selection and
no clipping. Click between distant categories, then reverse direction quickly with
the arrow keys. Check that the marker settles on the visible page's category,
Tab enters that page, and the selected theme button has a visible focus border.
Confirm instant marker updates in a session with system motion disabled. Verify selection
survives closing/reopening Settings and controller restart; check deterministic OS
notifications without changing the host's global OS setting; report native observation
separately. Theme-only edits must preserve
project bytes/settings. Registered coverage uses synthetic preferences and fake service
callbacks; native/visible test results must report the actual environment.

## Main Window

File, View and Tools use a native divider between each visible item, including
items inside Import and Export. In a visible session, open the menus at Home's
`760x520` minimum and `1120x720` default in both themes. Check that every label fits
and neighboring items have one divider. Repeat for Export with Library publishing enabled.

### Copy and save confirmation

Manage Projects, Image Resizer and Run show **Copied** on the path button after
writing to the clipboard. In Settings > Recording, **Save Default Settings** shows
**Saved** after the computer preference is written. The button keeps its size and
focus. The label returns after 1.2 seconds or when its selection, output or draft
changes.

`gui/components.py::ActionFeedbackButton` owns the feedback duration, easing and
accent for all four actions. Its inset border fades out within 120 ms and follows
the shared system motion preference. With motion disabled, the same confirmation
label appears immediately.

For visible acceptance, copy a selected project path and a completed image batch
path at their minimum sizes in both themes. Check the clipboard and select another
project or change the output folder while **Copied** is showing. On Run, use a
summary with a detailed output folder. In Recording, save the default with a fake
service callback, edit a field, and retry with a failed save. Verify stable button
geometry, readable confirmation and immediate text feedback with motion disabled.

### Condition Figure

Open **Tools > Condition Figure** and select an FPVS condition with a configured
Base/Oddball stream. **Automatic** fills the illustrated sequence with distinct
examples from the configured pools and image variant. If a pool runs out of
unused examples, the figure marks the unfilled slots. The dialog previews up to
four base examples and one oddball from the sequence. Choose **Manual** to pick
the four base examples and one oddball that repeat in the figure. Word
conditions use the configured words.

The figure centers the condition name above the stimulus strip and timing
plot. For 50% blank presentation, the upper trace pulses once per stimulus
and the lower trace pulses only for oddballs. Each raised half-cycle is
centered under its image. The legend below the plot identifies both traces.
Continuous presentation shows stimulus-slot timing and an oddball track.
Sinusoidal presentation adds the contrast scale, modulation curve, and
contrast thumbnails. The labels use the condition's requested presentation
rate and the oddball rate derived from its cadence. The Studio defaults
are 6 Hz and 1.2 Hz. Attentional Blink and Masking use separate layouts.

Choose a filename and location for the **600-DPI PNG**. Keep the output outside the
project's stimulus folders. Source resolution and rendering run in a worker.
Canceling the save dialog leaves the selection and files intact.

Condition Figure follows the [figure generation standard](design-docs/figure-generation.md)
at a placed width of 183 mm.

For visible acceptance, open the tool from Tools and Find Action at `860x520`
and `920x560`. In both themes, pick two image conditions with different variants
or rates. Export in Automatic and check that the previews appear in the PNG
and each example occurs once. Use a small pool to check the unfilled-slot
status. Switch to Manual, replace one base and the oddball, and export. Check
the chosen examples, oddball positions, and rates. Check that a 50% blank
plot shows two separate traces with centered pulses and that continuous
presentation shows the time axis and oddball track. Check the contrast
scale and curve on a sinusoidal condition. Repeat with a long condition
name, an incomplete condition, and a word condition. Check the no-data
state and that Cancel preserves the selection.

### Authoring and project discovery responsiveness

Manage Projects shows its loading state before discovery and project JSON reads run
in an application-owned job. Close remains available; list/search/mutation controls
enable after a successful scan. Read failures offer **Try Again** inline. Closing the
dialog cancels its scan, and closed/superseded/shutdown results cannot replace the
current list. Rename and Recycle Bin actions retain their existing persistence and
confirmation behavior, then rescan asynchronously; a successful rename remains selected.
The controller snapshots paths before starting work and constructs/updates widgets only
on the GUI thread. The synchronous metadata helper remains for internal callers.

Hidden Home, Assets and Run surfaces coalesce document notifications into one refresh
when shown. Explicit refresh calls remain immediate, and visible surfaces still update
synchronously. Validation remains authoritative when a surface refreshes or launch
is requested; there is no persistent validation cache. Closed Find Action skips QAction
updates and reads current enabled/visible/text/shortcut state when reopened.

The Attentional Blink editor shares each condition description across validation, digit
counts and the selected preview during one update. The next edit always recalculates,
including recovery from invalid input. Existing digit cells are reused when their
values are unchanged. Experiment state, timing and pending edits are unaffected.

Registered coverage: `test_hidden_page_refresh.py`, `test_manage_projects_responsiveness.py`,
`test_attentional_blink_stream_designer.py` and `test_action_palette.py` in `tests/gui/`.
Run GUI focused and repo precommit checks without Qt. In an approved visible session:

1. Edit several Setup fields, then return Home and revisit Run; confirm current names,
   summaries and readiness. Check all eleven Setup steps at `1120x820`.
2. Verify that skipping the Attentional Blink editor preserves the study. Open
   it under Specialized Paradigms, change a rate or SOA, then check Cancel and Apply.
3. Open Manage Projects at `860x520` in both themes with many projects. Check that
   typing preserves a matching selection, an unmatched search disables project
   actions, and clearing it restores the list. Check loading, Close/reopen,
   selection after Rename, Recycle Bin rescan and failed-read retry. A
   controlled delayed reader in the registered test checks event-loop responsiveness.
4. Close Find Action, change project/action availability, then reopen with Ctrl+F;
   confirm current labels, shortcuts and disabled actions, and keyboard dispatch.

### Project opening and saving

User-selected projects (Recent, Open Project and Manage Projects) load through the
application-owned worker lifecycle. The current project stays open behind an
indeterminate, cancelable Opening project dialog. Only the latest successful request
can create the replacement document/window, on the GUI thread; canceled or failed
reads leave the current project intact. The synchronous document-open helper remains
available for internal callers and focused tests.

File > Save and Ctrl+S share the existing save/navigation gates. Keyboard saving first
commits the focused name field and pending text/design edits. Closing Studio or
changing projects checks the same unsaved state as the menu indicator, including
a project or condition name still being typed. Cancel keeps the edit open.
If the name is blank, Save keeps the editor open for correction.
The menu indicator stays hidden when the project is saved. On Home and Setup it appears
for Unsaved changes, Save blocked, or Save failed. Failures retain the open edits and
expose the reason in the tooltip and existing error dialog. This adds no footer or
extra height to the guided content.

New Project requires an unused folder name even when an earlier study has
lost its `project.json`. Preserve the original directory for recovery.
An open document checks its saved revision before saving, renaming or launching
a reviewed setup. If a second editor has saved changes, keep a copy of the
pending edits and reopen the project before applying them.

Home elides long project titles to the available width while keeping the complete name
in a tooltip and accessible description. Its launch panel reserves the height needed
by wrapped descriptions, metrics and the launch button in both themes.

Cognitive-load authoring, existing paired-condition scaffolds, and reusable
backward-counting tasks are documented in
[Cognitive Load FPVS](COGNITIVE_LOAD_FPVS.md).

### Credits

**Help > Credits** opens a separate dialog with the developer's name
and affiliation. You can also search for **developer** in **Find Action**.
Check the text at 320 × 160 and 380 × 176 in both themes. Press Escape
or choose **Close** to return to the project.

### EEG trigger codes

Open **Help > About** and compare **Reserved codes** with **This project**.
The project tab lists configured codes by number, including named condition
starts and optional markers. Hover over a shortened condition name to read
it in full. This view uses the open project without opening a port or
compiling a session. Check the saved EEG for actual receipt.

Studio reserves **0** for idle or reset, **55** for oddball onset,
**58** for early stop and **59** for linked session restart. Choose
other numbers for condition starts and optional markers. Codes 56 and 57
are available unless the project already uses them.

A recording sends 58 on an orderly early exit and 59 before the first activity
in a linked continuation. A standalone rerun has no restart code. Test and
Pilot send neither. Crashes or connection loss can prevent a marker.

Give each condition a different start code. The same condition keeps its
code across repeats. Keep any custom oddball code separate from all starts,
including automatic catches. The start controls skip reserved and occupied
numbers when stepping. Typing a conflict leaves the previous value intact.

In older projects, **This project** marks shared codes. Correct them one at
a time in Setup before recording or exporting. Studio never renumbers a study.
Keep the original files and trigger definitions for earlier recordings.
A changed protocol cannot resume a frozen schedule. Check actual receipt
on the recorder, including any configured save or pause controls.

For a visible check, open About at 640 × 480 and 740 × 540 in both themes.
All four reserved rows should fit. Use the arrow keys on the tabs to
compare them with an empty project, then a long condition name
and a custom code. The table changes immediately, even during a quick
reversal. Reduced motion places the underline directly under the selected
tab. Close with Escape, change the assignment and reopen.

### Trigger Tester

Open a project, then choose **Tools > Trigger Tester**. The tester preselects the
effective project recording device and uses its configured parameters. Press a
digit on the top row or numeric keypad, or click its button. A successful serial
check opens a confirmation identifying the device or the accessible COM port.
A failed check or test opens a hardware-specific error with recovery guidance.
Successful sends stay inline so you can test several codes in sequence.
If the saved actiCHamp pulse is below the minimum for its configured EEG
sampling rate, nonzero codes are disabled and the status shows the required
width. Update the pulse in Settings > Recording. Port checks and **0**
remain available for connection and idle-reset checks.

After a BioSemi or BrainVision TriggerBox connection error, dismiss the dialog
and press or click a digit to try again. Each attempt checks the selected
connection again. If the interface is still unavailable, Studio shows the error
for that attempt. Once the connection recovers, Studio sends only the digit
you just chose. **Check Connection** or **Check Port** tests access without
sending a marker.

For **BrainVision (TriggerBox / Plus)**, Studio automatically looks for a single
TriggerBox listed by the driver, opens and closes the connection without sending a
trigger, and confirms success. If Studio finds no TriggerBox, finds several,
or cannot open the connection, the dialog shows recovery guidance.
Choose **Check Connection** to try detection again or **Choose Port…**
to enter a COM port manually. Press Enter or choose **Check Port** after editing.
If the manual selection differs from the TriggerBox ports Windows lists, Studio
shows the mismatch before opening the selected port. If Windows lists no named
TriggerBox, Studio can still check the manually selected port.

For **BioSemi USB Trigger Interface**, Studio checks a single BioSemi-named port
when available. With generic USB serial names, it checks the project's configured
port at the project baud rate. To find a reassigned generic port, choose **Find
Port…**, unplug the trigger interface from the Studio computer, and choose **Scan
Unplugged**. Reconnect it and choose **Find Connected Port**. Studio checks only
the single port added during the reconnect. If other ports changed or no port
appeared, Studio shows how to retry. For a known device, a manual port mismatch
points to the listed port before opening anything.

When Windows identifies either interface by name, Studio checks that it is
still listed on the checked COM port before sending. If it disappears or
moves, check the connection again. A manually checked generic port remains
usable when the driver does not report a device name. After editing the port
or starting **Find Port…**, finish the port check before sending.

Detected ports and COM edits in the tester apply to this dialog only. Recording
uses the port saved in **Settings > Recording**. Set the parallel I/O address there.

For **EGI Net Amps 400 (wired DIN)**, enter the Windows parallel-port I/O address
and the pulse width verified for the amplifier, output device and cable in
**Settings > Recording**. Studio uses this width for the high pulse and as the
minimum idle interval between pulses. Leave Test and Pilot modes off for a bench
playback. Start acquisition in Net Station and save the MFF there.
The tester displays the configured address and enables the digits once both
settings are present. Digits `1`–`9` send a code and `0` writes idle. For any
decimal code from 1 to 255, type it in **DIN code** and choose **Send code** or
press Enter. Typing in that field does not send markers. A successful local
write still requires checking the event track in Net Station.

For **ANT Neuro eego mylab (8-bit wired TTL)**, first confirm the amplifier has
the eight-bit input and that the ANT trigger-to-DB25 adapter matches its
connector. In **Settings > Recording**, enter the Windows parallel output's
I/O address, the EEG sampling rate selected in eego Recorder, and the pulse
width in milliseconds. Studio uses that width for both the high pulse and the
minimum time at zero between markers. Allow at least three EEG sample periods
for each phase, for example 6 ms high and 6 ms low at 500 Hz.

In **Trigger Tester**, type a decimal value from 1 to 255 in **TTL code** and
choose **Send code** or press Enter. The quick `0` button writes idle.
Start recording in eego Recorder to check the received words. For a playback
check, enable detailed run folders, leave Test and Pilot off, and save the native
`.cnt` and its companion files in Recorder. Compare its events with the same
Studio run's `runspec.json` and `trigger_log.csv` using Toolbox.
[ANT setup and timing checks](RUNTIME_EXECUTION.md#ant-neuro-eego-mylab-wired-ttl-output)

For **Unicorn Recorder UDP**, the tester displays the loopback endpoint using the
port from **Settings > Recording**. Enable **Trigger UDP Input** in Unicorn Recorder
on the same computer with the matching IP address and port, and start a recording
to check saved markers. Each digit `1`–`9` submits one UDP datagram. Digit `0` is
disabled. The tester reports local submission. Verify receipt in Recorder and
check the saved `Status` channel in the raw BDF.

Each send opens the selected output, writes the code and releases the connection.
Wait for the result before sending the next digit. Studio reports the outcome of
the local write. Use digits `1`–`9` to verify receipt in BrainVision Recorder or
BioSemi ActiView. For these hardware outputs, digit `0` writes the idle value,
which may be omitted from the marker display.

#### Visible smoke path

1. In an approved visible GUI session, open **Tools > Trigger Tester** at `560x340`
   in both themes. With TriggerBox selected, confirm the connection message and
   enabled digits appear after a successful check, with the COM field hidden.
   Confirm the output selector, actions, digits, status, and Close fit in both
   automatic and manual modes.
2. With Brain Products hardware connected, check `1`, `9`, and a repeated `5` in
   BrainVision Recorder. Repeat with the BioSemi USB Trigger Interface and ActiView.
   Check that `0` reports an idle write in Studio.
3. Disconnect the TriggerBox and choose **Check Connection**. Dismiss the warning,
   click `5`, dismiss the error, then press `5` on the keyboard.
   Check that both attempts show a TriggerBox error. Reconnect on the same port,
   press `5` once and verify one marker in BrainVision Recorder. Repeat the failure check with an occupied port and
   with multiple devices listed during automatic detection.
   Choose **Choose Port…** and enter a different port with a named
   TriggerBox connected. Confirm Studio points to the listed port. Check the
   listed port manually and verify that the next digit sends the chosen code.
   Switch away and back to confirm automatic detection runs again.
4. For a generic BioSemi USB serial device, verify that the configured port still
   checks on open and that missing or occupied configured ports show the recovery
   dialog. After dismissing it, click a digit and then use the keypad, dismissing
   the BioSemi error each time. Restore access, send one digit and check for one
   marker in ActiView. Use **Find Port…** and reconnect the trigger interface.
   Verify the single new port is selected and a test digit appears in ActiView.
   Repeat with another USB serial device added during the scan and verify
   that neither port is opened. Check the dialog at `560x340` during both scans.
5. Select **Unicorn Recorder UDP**. At `560x340`, check the complete endpoint and
   status text with the default port `1000` and a saved custom port. Confirm that
   COM controls are hidden and that keyboard and button input allow `1`–`9` only.
   With Recorder logging a bench recording, send `1`, `9`, `5`, `5` and compare
   the order in the saved raw BDF. Switch back to a hardware output and check
   that `0` is available after any required connection check.
6. In **Settings > Recording**, select **EGI Net Amps 400 (wired DIN)**. Check that
   missing address or pulse width gives actionable guidance. Apply the verified
   bench values and reopen Recording to check both. In **Tools > Trigger Tester**,
   confirm the selected EGI address and the absence of COM controls at `560x340`.
   On an approved, recording bench, use **DIN code** to send `55`, `55`, `128`,
   and `255`, waiting for each send to finish. Check the event track and saved
   MFF for four ordered events, including both copies of 55. Check that typing
   the digits alone sends nothing and that the quick `0` button restores idle.
7. Select **ANT Neuro eego mylab (8-bit wired TTL)** in Recording settings.
   At 500 Hz, check that 5 ms is rejected and 6 ms can be saved with a valid
   parallel address. Reopen settings and check the three values. Open Trigger
   Tester at `560x340` and confirm the ANT address appears and the COM controls
   are hidden. With a simulated output, enter `55` twice, then `128` and `255`,
   submitting each separately. Check that `0` writes idle and that a failed
   send displays the error and allows a retry. On a bench, compare these words
   with the event track in eego Recorder and the saved CNT.

Registered GUI coverage lives in `tests/gui/test_trigger_tester.py`.

### Experimental visual cycle designer

The Attentional Blink editor provides a three-condition burst designer with
shared **Presentation rate (Hz)** and **Bursts per SOA** fields,
letter distractor/T1 digit/T2 digit sources, editable onset-to-onset SOAs, and a
labelled target-focused timeline. Default SOAs are 100/300/500 ms at 10 Hz, with 0/2/4
intervening letters. The default 24 bursts per SOA yields 120 seconds of EEG per SOA
and 72 bursts in a shuffled session. Home shows the total burst count and T1/T2
recall tracking; Session uses the same persisted burst count.
Character Size edits native text height. Timing validates exact
frame compatibility. The post-condition questionnaire button reuses the condition
task editor. See [Experiment Categories](EXPERIMENT_CATEGORIES.md) for the current contract.
Open **Conditions → Specialized Paradigms → Attentional Blink…** in a native
letter-stream study. The dialog has a `1024x620` minimum and a `1080x720` default.
On shorter desktops it reserves space for window controls and the taskbar.
Cancel discards the stream draft and stops the preview. **Recall questions…**
opens a separate editor for the selected condition.

The rate accepts positive finite decimal values and stays an editor draft until Apply.
Rate, burst count, character sources, colors and SOAs are validated and saved together. Existing
SOAs are preserved when the rate changes; incompatible values stay visible for
correction. The timeline, character duration, cycle duration and quarter-speed preview
follow the draft rate. New burst studies keep their five-second duration when the
rate changes. Editable decimal SOAs retain full precision when reopened.
Explicit repeated-target studies retain their authored burst duration, first T1
onset and target interval on exact rate/SOA edits. Their summary includes both
target counts, the timeline brackets the first actual pair, and accessibility text
lists every target position and the initial T2 omission. See
[the repeated-target contract](EXPERIMENT_CATEGORIES.md#repeated-targets-within-a-burst).
Extremely slow/fast rates outside the animation timer's range retain a static timeline
with an explanation; this does not change the authored rate or runtime validation.

Visible acceptance at `1120x820`, in both themes: open an AB study, enter 20 Hz,
confirm 50 ms characters, 100 characters per five-second burst and unchanged SOAs.
Change bursts per SOA to 20; confirm 100 seconds per SOA and 60 total bursts.
Apply, save and reopen to confirm persistence in the editor, Session and Home.
On a saved legacy native study, 7.5 Hz with SOAs `133.33333333333334`, `400`, and
`666.6666666666666` ms remains supported when frame-compatible; new five-second
bursts reject rates that cannot represent their duration and target positions exactly.
Enter zero or an incompatible SOA
and verify that the error remains visible, preview stops, and the saved project is
unchanged. Display timing remains subject to the existing exact-frame check.

Repeated-target visible acceptance at `1120x820` in both themes: open MSMS AB,
verify 90 characters / 9 seconds / 6 T1 / 5 T2, 216 seconds per SOA and 72 bursts.
Inspect each SOA, source-edit and Apply, save/reopen, and confirm the first T1
remains at 2.1 seconds. At 20 Hz verify 180 characters with unchanged onset times;
an incompatible rate must keep the draft invalid. Check the stream editor and
expanded `1448x1086` layout for clipping. Local Qt execution remains opt-in.

### Participant results workbook

**View > Open Participant Results Workbook** checks the active project's
`logs/participant_summary.xlsx` in a background worker and opens it with the system's
spreadsheet application. The worker rebuilds the workbook only when it is missing or
out of date. Find Action offers the same command. The workbook is the main entry
point for demographics, fixation results and before/after task answers. If a rebuild
is needed and Excel has locked the file, close it and try again.

The workbook includes Participant Summary, Demographics, Demographic Answers,
Fixation by Condition, Fixation Responses and Task Answers. Demographic Answers shows
each visit's questionnaire in its recorded order. The Task Answers sheet retains
phase, recorded status, original prompts/options when available, response time in
seconds and attempt identity.
`Record Type` distinguishes question answers and other responses from task activity;
answers appear first, and completed instruction/duration activity is not mislabeled
as unanswered. Research tabs lead with measures/answers and keep participant/visit
columns frozen. The workbook opens on condition fixation results when history exists.
Fixation accuracy is a percentage and fixation mean response time is milliseconds.
Fixation Responses shows individual target hit/miss response times in seconds and
unmatched keypresses, including records captured during compact sessions.
Historical compact post-task labels are recovered from retained original contexts and
journals when available; missing original labels stay explicitly unavailable. Research
sheets distinguish reserved test-participant IDs from Test Mode and Pilot Mode launch
flags. The original Participant Summary inclusion rules remain unchanged. Detailed
interpretation and source ownership belong to [runtime exports](RUNTIME_EXECUTION.md#exports).

Fresh GUI preferences use compact output. **Settings > General > Run exports**
offers **Save detailed timing, event and trigger CSVs**. Existing Full preferences
stay effective. Both modes write the main workbook and automatically update
[image order diagnostics](#image-order-diagnostics) for FPVS image streams.
Existing outputs are preserved, while the duplicate
`participant_summary.csv` is no longer regenerated. Compact mode uses the workbook for
question answers; explicit Rebuild responses remains available for the legacy
post-condition CSV.

Visible smoke path in an approved environment: run a compact session with before/after
questions and choose Open Participant Results Workbook from View at the 760×520
minimum and 1120×720 default Home sizes. Check that the menu shows the full label.
Inspect demographics and both time units. Reopen the current workbook and check
that its modification time is unchanged. With Excel closed, move a synthetic
test project's workbook out of its logs folder and confirm the command recreates it.
Verify the no-data, stale workbook, Excel-lock retry and open failure states.
Registered GUI coverage stubs the workbook service and spreadsheet launcher.

### Photodiode Test

Open **Diagnostics > Photodiode Test** on Welcome or in a project.
The six-step walkthrough opens by default. Choose **Simulation** in step 1
to practice with generated signals and no screen flashes or markers.
For a real test, use a Windows bench PC without a participant or electrodes.
Read the [BioSemi adapter warning](TIMING_VALIDATION.md#short-acquisition-protocol)
before connecting a detector.

1. **Choose your recorder.** Select the configured recorder.
2. **Connect and position the sensor.** Choose the display and follow
   the diagram to cover the patch halfway down the right edge.
3. **Record the 10-second check.** Start saving in the acquisition software,
   then start the check. Keep recording until the patch disappears.
4. **Check the detector signal.** Close the check file and choose it in
   Studio. A successful match opens the signal graph in step 5.
5. **Run the timing test.** Start a new recording for **Practice** (12
   oddballs) or **Validation** (120 oddballs). Enable real markers for this
   run and check the recorder and display in **Review run…**.
6. **Review the results.** Close the timed file and select it or confirm
   the suggested file. Use the same format for both recordings, either BDF
   or synchronized sample CSV. Check the matched counts, delay, jitter and
   any warnings. Open the report, export a PDF or choose **Run again**.

**Advanced settings** stays hidden until requested. Use **Lab limits…**
in step 1 or after analysis in step 6. Saving limits in step 6 creates a
new report. Leave delay or jitter unset to require review. For custom
patterns, saved experiments, software-only tests and offline analysis,
choose **Advanced settings > Manual tools…** in step 1.

See the [bench protocol and examples](TIMING_VALIDATION.md) and
[guide to results](TIMING_VALIDATION.md#reading-the-guided-results).

### Display timing diagnostics

On Windows, open **Diagnostics > Display Timing…** from a project. Check the
monitor name, resolution and rate. If Windows has changed the display layout,
choose **Refresh list**. The dialog suggests the previous participant display
when available. Selecting a monitor here does not change the next launch.

**Run check** covers that monitor with a steady gray screen for about five
seconds after the engine loads. Esc cancels the check. No participant, stimuli,
recorder or markers are involved. Inspect the three results together.

- **Vertical sync** compares the requested synchronization, driver swap interval
  and observed flips. If these disagree, check vertical sync in the graphics
  control panel and run the check again.
- **Variable refresh** separates Windows Dynamic Refresh Rate (DRR) from
  per-display driver settings. If flagged, choose a fixed Windows rate and check
  G-SYNC, FreeSync or Adaptive Sync in the graphics control panel and monitor.
  A driver permitting adaptive sync cannot establish that it is currently active.
- **Frame stability** shows jitter, drift and short or late intervals. Close
  other graphics-intensive applications and repeat an irregular sample.
  [Measurement rules](RUNTIME_EXECUTION.md#display-timing-diagnostics) explain
  how Studio estimates missed refreshes and handles unknown settings.

The result lasts until another check, monitor change, refresh or close.
**Export CSV…** saves one summary and one row per interval to the chosen file.
A canceled save or a locked file leaves the result available. The diagnostic
does not change launch verification, study files or automatic exports. Confirm
physical stimulus onset separately with a photodiode.

For a visible smoke check, use both themes at 620 × 460 and 680 × 500. Check
selection, cancellation, warning and missing-driver states, retry a failed save,
and verify that switching outputs clears the result and disables export.
See `tests/gui/test_display_timing_dialog.py` and `tests/gui/test_workers.py`.

### Image order diagnostics

Choose **Diagnostics > Open Image Order Workbook** or search Find Action for
`image_order.xlsx`. A worker checks the open project's [single comparison
report](RUNTIME_EXECUTION.md#image-order-comparison) in `logs` before the desktop
opens it. The command works with detailed exports disabled. If the report is
missing, Studio checks for saved order history and earlier image order CSVs.
It explains when no recorded orders are available. A spreadsheet lock during a visit leaves a retry message
in the launch summary. Close the spreadsheet and reopen the report from
Diagnostics to include saved visits. Errors that prevent saving the order
itself produce a separate warning. They do not invalidate playback.

Visible check at 760×520 and 1120×720 in both themes. Verify the command fits,
then try a new project without data. Launch the same selected image condition
twice in Test Mode, once through Home and once through Run. Confirm that the
same file lists each image position once with **Reference** beside **Run 2**.
For the same pseudorandom pattern, both columns should have identical filenames.
Verify the header stays visible when scrolling, the reference stays visible
when scrolling right and the filters cover every row. A third launch with
two swapped images should highlight only those two cells in **Run 3**.
Check the unavailable application, locked file and window handoff cases.

### Attentional Blink accuracy

**View > T1 and T2 Accuracy...** loads the active AB project's saved burst
records through a worker. The compact SOA summary shows recorded condition trigger
codes, correct/answered counts, and separate T1 and T2 accuracy percentages; the
chronological table retains participant, visit, burst number, targets, responses,
correctness, EEG time and incomplete/aborted state. **Export Excel...** writes the
loaded data to the chosen workbook path using the same backend summary.
The default SOA/trigger rows are 100 ms / 1, 300 ms / 3 and 500 ms / 5. Historical
custom codes are shown from recorded data. Other experiment categories retain
**View > Fixation Task Accuracy...**. Tools includes Condition Figure, Image Resizer, Image Equalizer,
and Trigger Tester.
Test sessions (participant IDs `0`/`00`) record and display accuracy and are marked
in the burst table and workbook. The SOA summary includes their completed answers.

New recall tasks accept typed answers, submitted with Enter or **Next**. Before
every burst, the participant sees "Press space when you're ready to continue."
and must press Space. In a visible presentation check, submit T1 with Enter and
T2 with Next, verify Enter cannot start the next burst, then use Space to continue.

Visible acceptance: open the dialog at its `920x600` minimum and `1080x680` default
in both themes. Exercise no-data, populated, loading, export and error states.
Verify long participant/session names remain accessible, table scrolling exposes
all columns, and buttons fit. Confirm a partially answered burst retains T1 when
the participant aborts at T2, then inspect its workbook row. Registered Qt tests
cover these surfaces; they require an approved visible environment to run locally.
Open an AB project, trigger the T1 and T2 Accuracy View item, and confirm its
three SOA rows and codes. Open an Oddball project and confirm the same View menu
position opens Fixation Task Accuracy. Check all seven summary columns at both sizes.

For image experiments, Setup > **Conditions** shows **Choose base images…** and
**Choose oddball images…** for the selected condition. Each source shows its image
count and resolution. The information button opens full-path details with Copy path. There are no image
thumbnails, cycle canvas or image-preview controls in this Setup step.
The native AB character and SOA editor opens from [Specialized Paradigms](#specialized-paradigms)
in Conditions. Setup keeps the same eleven steps. Image pairs and the ISI
editor are no longer available. See [Experiment Categories](EXPERIMENT_CATEGORIES.md).

Folder imports run on workers and immediately update only the selected condition
using a fresh project-contained source set; old/new folders are never merged.
Imports block navigation and condition switching until completion. Normalization
runs before leaving Conditions. Canceling the
folder picker leaves the saved sources unchanged, and failed imports show an inline
error that clears after a successful retry. Missing sources block progression.
Image selection preserves the existing cycle and timing; frequency authoring remains
in Timing. Default and short condition names are accepted under core's
existing nonempty schema. The condition list's Add, Duplicate, Remove and Separate
actions are 36 logical pixels high. **Edit Instructions** is 32 pixels high and opens
a modal text dialog. Save commits the text, empty Save clears it and Cancel preserves
the previous instructions.

The optional standalone image designer retains its visual cycle editor, thumbnail
cache, quarter-speed preview and Timing & display details dialog. Preview reads run
on workers, decode only the first four base images and first oddball image, and can
retry after failure. Source or manifest changes invalidate that editor's cache.
The AB SOA table reserves its styled header, three complete rows and frame at 1120x820.
Preview slowly uses a cancellable animation. Timing &
display details opens a separate small dialog with requested/achieved frame timing
and T2 marker; preview refresh is never treated as display measurement.

Normal experimental playback supports the
custom AB compound slot, dedicated T2 and ISI assets, and separate target onset records.
Visible acceptance must cover both categories and themes, realistic long names/paths,
folder-picker cancellation, replacement and per-condition source isolation, import
failure/retry and busy navigation. AB and standalone checks also cover invalid/sub-frame
timing, draft switching, apply/discard, pending workers and preview stop/close.
The ten-step wizard must fit
`1120x820`. The optional standalone designer retains `1040x760` minimum and
`1400x920` default dimensions bounded by available screen space.

Registered GUI coverage is not a claim of visual acceptance until run in an approved
visible environment.

### Lock a saved experiment setup

After piloting, open **Setup → Review** and choose **Save and Lock Setup…**.
Enter and confirm a project-specific six-digit passcode. Studio saves and locks
the validated version and shows a separate recovery code for the study lead.
Canceling the keypad keeps you on Review.

Home shows **Setup locked**. Choose **Unlock Setup…** and enter the passcode
before Setup opens. Use the keyboard or click the keypad. Backspace removes the
last digit, Enter activates the enabled action, and Escape cancels. Key feedback
respects Reduce Motion. **Save and Relock** saves authorized edits with the
existing research-data safeguards. Discarding returns to the approved checkpoint.

In an unlocked editing session, choose **Change Setup Passcode…** on Review and
enter the current passcode before setting a new one. If you forget it, use
**Use Recovery Code** from the entry keypad. A replacement keeps the setup
locked and gives the study lead a new recovery code. Participant entry, result
access, ordinary launch and eligible interrupted visits require no passcode.
Resolve any authored display or recording changes as the study lead. A locked
project can download a Library update separately. Updating that folder in place
is blocked while its setup is locked.

For a visible smoke check, use a disposable ready study in each theme. Lock it
from Home, reopen it, view the summary, cancel an incorrect or abandoned entry,
unlock and change one setting, then save and relock. Confirm the locked study
still offers **Launch Experiment**. For a receiving PC see the
[locked bundle workflow](PROJECT_CONFIG.md#locked-project-bundles).

### Existing Home and Setup flow

The authoring window is organized around two user-facing modes:

- `Home`
  - daily-use launch surface for ready projects
  - keeps `File`, `View`, `Tools`, `Diagnostics` and `Help` available in that order while
    preserving the same centered launch-card placement used by the menu-free home
    surface
  - a centered project card with project title, inline launch readiness, condition count, block
    count, fixation cross status, accuracy tracking status, project open/create
    actions, including create, import, and open, setup editing, and a prominent centered
    `Launch Experiment`
  - uses the same shared launch-surface frame as Welcome so the outer window and
    inner card styling stay aligned across the two launch surfaces
  - the four project actions form a two-by-two grid at the `760x520` minimum and
    one row at `1120x720`. A study created from a saved version shows its source
    under the project title
  - ready projects show `Edit Setup` as a secondary action for intentional edits
  - incomplete projects keep the same setup button slot but relabel it `Complete Setup`
    and style it as the primary enabled action
  - `Complete Setup` opens the guided setup workflow at the earliest incomplete step
    using the existing setup-step completion checks
  - when launch is disabled, the first actionable setup blocker appears below the
    project identity and remains available in the launch button tooltip and status tip
  - when Recording Reminder and its ticker display option are enabled, Home shows a green
    horizontally scrolling `RECORDING REMINDER ENABLED` ticker at the top of the launch panel
  - returning from app-expanded Setup restores the compact Home footprint unless
    the user manually resized the larger setup window
  - opening a project builds Home first. The Setup Wizard, Run page, Image
    Resizer, and bundle processing pages are created only when the user requests those
    workflows
- `Setup Wizard`
  - in-window setup flow for new/incomplete projects and intentional edits
  - ordered steps are Project, Demographics, Conditions, Event Markers, Display,
    Image Size (Display Geometry for masking or Character Size for native AB),
    Timing, Session, Fixation, Tutorial and Review
  - Idle `Next` remains enabled on incomplete steps. On Project, a blank name
    shows an inline correction and focuses the field. Other blocking requirements,
    including missing condition sources, use the step’s existing corrective dialog.
  - image import, normalization and display verification still disable `Next` while
    busy and show separate concise status; existing validation and image-readiness
    gates remain active
  - **Edit Setup** and resumed projects allow sidebar jumps. Guided creation uses
    **Next**, and Review links can revisit steps completed in that pass.
    Jumping flushes pending edits and pauses during background work. Skipped steps
    keep their numbers. **Next** validates the current step, and visiting Review
    does not make an incomplete project ready to launch.
  - The participant screen shortcut in Conditions uses the selected condition
    and the same draft and busy checks as its local button. Select or add a
    condition first.
  - The sidebar, title and footer stay in place while the form changes. Setup
    normally opens at `1120x820` with extra height recovered on short desktops.
  - all eleven Setup steps fit inside the compact `1120x820` window. Tables,
    timelines and long summaries scroll within their own panes. The page
    heading and footer stay visible.
  - the wizard avoids generic footer/status copy; individual step cards should
    only show information needed for the current decision
  - Project puts the required name and optional internal description above the
    read-only category and folder in one column. Refresh preserves pending name edits.
  - Tutorial embeds its enable toggle, introduction, practice settings and
    fixation preview. Practice requires an eligible condition and fixation accuracy tracking.
  - Review has counts above both views, compact Settings summary rows, and Edit
    shortcuts with a direct return.
  - Image Size retains **Configure Presentation…** for the draft-based presentation editor.
  - Display exposes an approved monitor-refresh dropdown (`59.94`, `60`,
    `60.02`, `100`, `120`, `144`, or `240 Hz`), optional `Check refresh rate`, and presentation background
    (`Black`, `Dark Gray`, `Neutral Gray` or `Custom…`). Image Contrast Modulation
    fades to the selected color, including when an aperture is active. Earlier
    preview projects may still have a saved condition background.
    Canceling the picker preserves the previous value.
    Timing owns **Base presentations before each oddball**, the default stimulus
    frequency, and the custom frequency switches for image and word conditions.
    Changes to a different custom rate ask for explicit confirmation with No selected.
    Clearing the switch
    restores inheritance. Default edits preserve custom rates. Apply validates every affected
    condition before
    committing, preserving its oddball cycles when the frequency changes. Invalid
    changes retain the project and the draft for correction. Setup can advance
    without running the optional fullscreen refresh check; a visible notice explains its
    effect before activation. Changing the dropdown clears the prior check. Uniform-rate
    projects retain requested-versus-realized approximation warnings; mixed image rates
    must all fit the selected refresh exactly. Current launches always use PsychoPy
    and fullscreen session playback; Windows and Mac offer a monitor choice at launch when
    multiple monitors are connected.
  - the Image Size step exposes Image sizing, horizontal image width and vertical image
    height in visual degrees, calibrated display geometry and a concise summary of
    the project presentation defaults. Width/Height, keep proportions authors one axis;
    the other displays `From image`. Stretch sets both angles exactly, Fit preserves the
    whole image inside the two-axis box, and Crop fills the box with a central crop.
    Changing calibration never changes the authored geometry or per-condition overrides.
    Review → Settings summary → Image Size shows the source or center crop and
    target pixel sizes for available base and oddball sets. An enlargement can
    look soft. Review lists the largest enlargements first and marks a dynamic
    monitor estimate. The selected monitor at launch determines the actual grid.
    The presentation thumbnail uses the Qt backing resolution at every scale.
    Windows scaling is unchanged.
    The existing natural-width default remains unchanged. Controls also include
    approximate viewing distance in cm, physical screen width in cm, intended test
    display resolution in pixels and **Use experiment display resolution**.
    With this option the Windows guide uses the last chosen display or the primary
    before selection. Fullscreen preview redetects the target and checks its scaled
    dimensions. The preview includes a side control panel for live edits to those
    same values and sizing modes, and source image resolution remains independent from
    on-screen playback size; new projects default to the display geometry of 5.0 deg image
    width, 80.0 cm viewing distance, 52.0 cm screen width, and 1920 x 1080 px
    resolution
  - new projects default the fixation cross appearance to the ACR-matched 27 px cross
    size and 2 px line width
  - the Session step exposes image/word order, condition order and fixation-timing reuse choices, session totals,
    managed AB/masking repeats and the fixed Space start key. Ordinary FPVS presentation
    counts stay on Timing. Condition names remain internal during participant
    transition screens; fixed/new seed policy and exact saved arrangements retain their
    existing behavior
  - Conditions lists each name with its current source state and timing.
    The organizer groups Add, Duplicate and Remove beneath the list. Masking and
    native character streams show their saved stream settings in place of folder
    pickers. **Participant screens…** opens the before and after sequence for the
    selection. **Edit instructions…** opens a modal text editor. Saving an empty
    value clears the instructions. Cancel keeps the saved value. Incomplete and
    legacy-repair guidance remains visible when needed.
    Visible acceptance: use six populated conditions at 1120x820, then enlarge to
    1120x960 and 1448x1086. Check aligned navigator/editor tops, growing text editors,
    the three image-mode labels and two word-mode labels, and no page scrolling.
    Changing a populated condition between Images and Words shows a Yes/No warning
    (No by default). Yes clears that condition's base/oddball selections and opens
    empty lists of the chosen type; No restores the selector and keeps the selections.
    Pending word edits are committed before confirmation. Other conditions sharing
    the sources and image files on disk are preserved. Empty conditions switch directly.
    Base Images and Oddball Images buttons select folders for the highlighted
    condition without a preview. AB hides modality, ordinary
    presentation-mode choices and oddball repeat-balance controls, retaining names,
    instructions, task bindings and appearance settings. Legacy projects that mix AB
    and FPVS expose a separation action here and cannot advance until category
    conflicts are resolved. [FPVS and masking](#mixed-fpvs-and-masking-setup)
    can share a visit.
  - Masking exposes **Add Catch Condition** in Conditions for a selected ordinary
    variant. It adds a real condition with its own name, ID and Trigger Code, sharing
    the native modifier sources and questions. The list identifies catch markers and
    random SOAs; a Catch schedule summary explains once-per-variant placement and
    standalone sampling from the project's ordinary same-variant conditions. Existing
    automatic catches or an existing explicit catch disable creation with a visible
    explanation. Other modifiers are never changed silently. The modifier's older
    Catch trials tab remains available for automatic-catch projects and directs new
    visible-condition authoring back here; see [Masking](MASKING.md)
  - each selected condition exposes a compact `Project defaults` / `Custom settings`
    action for inherited condition and role settings; AB shares its target appearance
    overrides between T1 and T2. The draft-based dialog supports
    reset-to-inherited controls and a live representative-stimulus preview
  - **Participant screens** opens the selected condition's sequence. Choose
    **Add question** before or after the stream for a new Yes/No item, or
    select a listed screen and use **Edit screen** to change an existing one.
    The question order, live preview and response settings share one workspace.
    Reorder, duplicate or remove questions independently in each phase. Use
    **Choose conditions** to assign a set and **Test answers** to check rules
    without recording a response. The stream entry shows the condition sources
    and timing. **Edit instructions…** uses the same condition start text as
    Conditions. Inside the sequence, **Back to sequence** stages the edit and
    **Cancel** in the outer window still discards it. Returning to Conditions
    without an edit leaves the document and the session plan unchanged.
  - Older Masking and Cognitive Load tasks open here automatically. Choose
    their instruction, study or response page and **Preview** to check the
    layout. Use **Edit screen** and **Edit appearance…** to customize it.
    Existing studies need no conversion or resave. Recognition distractors
    look like the other options. The saved task determines which choices count.
    Repeated choice grids show **No repeat choices** or **Repeat choices allowed**
    below the preview. For a four-round recognition grid, open **Edit screen**
    and clear **Allow the same choice across repetitions** on the **Choices**
    tab to require four distinct answers. Check each variant before saving.
  - **Add activity** offers linked tasks and saved presets. Use **Custom tasks**
    for advanced rules and **Responses** for project exports and rebuilding.
    Existing protected start gates, branching, response scoring and catch trials
    stay attached to their activities. Presets, applying the draft to the project
    and saving the project are separate operations.
    See [Participant screens](CONDITION_MODIFIERS.md) and
    [before and after questions](POST_CONDITION_QUESTIONS.md).
  - **Project style…** in Participant Screens sets the background, font,
    accent and corner radius across conditions. Check the sample and apply
    the workspace draft. Custom backgrounds and the masking scene keep their
    own colors. Page and element overrides take priority. **Reset defaults**
    removes the project defaults without clearing individual designs.
  - For simple questions, choose **Edit appearance…**. For Masking or image
    memory, select a screen and choose **Design layout**. Custom tasks expose
    **Edit appearance…** for the selected step. Nested editors replace the
    current view inside the same window. The standalone
    [screen designer](FRONTEND.md#visual-designer) opens at 1280 × 780
    with a 1024 × 640 minimum. Change screen defaults or select a layer, drag
    or resize it and fine-tune its position in reference pixels. Alt bypasses
    snapping. Arrows move one pixel and Shift moves ten. Tab visits layers,
    Ctrl+Tab leaves the canvas, Ctrl+Z undoes and Ctrl+Y redoes. **Auto position**
    rejoins the grid. **Reset page** clears that page's layout and styling.
    Select a display or preview size, then **Preview**. Submit or Escape returns
    to the editor and discards the answers. Apply each enclosing draft and
    save the project to keep the design. Cancel discards pending edits.
    Simple questions keep content editing in the question builder. Advanced
    text and picture edits change the task itself. Windows Studio applies saved
    layouts to live Qt Quick pages. Passive frame-counted scene steps keep
    their compiled geometry.
  - In the designer, **Layouts…** opens the library configured by the Studio
    Root Folder in Settings. Select **Current page**, enter a name and choose
    **Save layout**. Select an existing layout to preview your own content or
    **Save copy** under a new name. Saving a layout is independent of the
    project and survives Cancel. **Apply to page** copies the design. Use
    **Style only** to keep your current positions and individual styling,
    including when the control types differ. Ctrl+Z undoes either application.
    Reusable layouts and runnable bundles support Arial and Open Sans.
    **Replace local fonts** changes this page's local overrides to Open Sans.
    Change any local project font under **Project style…** separately.
  - Participant Screens normally opens at `1360x840` with a `1100x720` minimum.
    The available work area limits the initial height on scaled desktops. The
    advanced task editor remains available for custom pre/post steps. Its modules
    stay on the left, selected step occupies the center, and preview stays on the
    right. Empty phases explain how to add a module. **Module settings** opens
    naming, occurrence, repetition and step-order
    controls; **Back to step** returns to the selected step. Step settings use Content,
    Text & layout, Response and, for choice grids, Choices pages. Questionnaires split
    Question, Answers and Rules into focused pages. Lists, tables and text fields still
    support their normal data navigation for long authored content. Full module, step
    and question names are available through tooltips. Apply/Cancel remain in the footer
  - task modules can contain ordered instruction/content, study display, choice grid,
    questionnaire, raw-key response, and timed-feedback steps; whole modules and
    individual choice steps can repeat, and bindings can run on every, first, or last
    occurrence of a condition; a pre-condition binding can explicitly replace the
    standard condition start screen when its authored reminder already serves that role
  - every task-step editor exposes a `Font family` choice of Arial or Open Sans; Arial
    remains the default for existing and newly added steps, while the bundled Open Sans
    face is used by both the authoring preview and runtime task screen when selected;
    the choice applies to all text belonging to that step
  - instruction, study and choice displays expose editable item tables and can opt into exact
    center-origin PsychoPy geometry; exact items support degrees of visual angle or
    fractions of window height and per-item position and size. Study/choice displays
    default to responsive grids. During presentation, task layouts use the actual
    fullscreen viewport and oversized positioned content scales down to fit.
    This applies in Test/Pilot and recording. Choice behavior retains selectable/scored targets,
    one-valid-choice completion, duplicate choices across repeats, explicit submission,
    retries, and randomized display order
  - text items offer Left, Center and Right alignment within their authored width;
    X/Y remain the center anchor. The editor preview and runtime both honor alignment,
    and instruction items can form separate heading/body/footer text without changing
    response behavior. Alignment defaults to Center and is not serialized when unchanged.
    Only text items can use non-centered alignment. The Masking 1.3.0 project uses
    left-aligned instruction sections and a distinct Space prompt; built-in factory
    instructions and unrelated saved projects are not rewritten
  - questionnaires support ordered single choice, multiple choice, short text, long
    text, numeric, and rating items, including required/optional responses, selection
    and numeric bounds, option randomization, stable IDs, scores/correctness, and bounded
    forward conditional routes; participant-facing previews remain authoring aids rather
    than runtime substitutes
  - task images are staged in the dialog and copied into
    `stimuli/task-assets/<task-id>/` only when `Apply Tasks` succeeds; Cancel leaves both
    the project model and task-asset tree unchanged, and editing a shared reusable module
    cannot silently alter another condition
  - runtime presentation transforms are none, horizontal mirror, vertical mirror, and
    180-degree rotation for both images and words; these write no stimulus files and
    stay distinct from file-backed grayscale/phase-scrambled variants
  - image geometry supports Exact Box, Contain, Cover, and Natural Aspect; word
    presentation supports fixed or balanced-randomized height in degrees or window
    height, fixed Arial rendering, opaque color, and authored position
  - each selected FPVS Oddball Paradigm image condition exposes an advanced presentation selector for
    Continuous Display, 50% Blank, or Sinusoidal Contrast Modulation; word conditions
    expose only the first two, and changing the selection updates only that condition
  - In **Setup → Conditions → Image aperture**, use **None** (default) for
    the full image. **Gaussian** fades from the center. Increase **Gaussian
    width (σ)** to show more of the image. **Soft edge** keeps full contrast
    inside a chosen **Full-contrast radius** and fades over **Edge width (σ)**.
    Adjust the sliders or enter percentages of the shorter rendered image side.
    Start with 17% for Gaussian or 22% radius and 9% edge width for Soft edge.
    A wide falloff can leave the image boundary visible. Inspect both roles.
  - Select a base or oddball example, or use the sample pattern before import.
    Compare **Preview background** colors on a stationary image. Adjust
    **Preview contrast** for Sinusoidal Contrast Modulation or select **Show
    blank frame** for 50% Blank. Apply saves only the aperture for this
    condition. Set the playback color in **Display**.
  - **Preview unavailable** means the named sample could not be read.
    Check the file or select another sample. The pattern is reserved for
    slots without a selected file. If Studio flags an invisible image,
    increase the width or image size, check transparency, or choose **None**.
    The editor checks both roles, including the role outside the preview.
    With current screen resolution the estimate is advisory. Preload checks
    the final pixels before presenting the condition.
  - The same mask settings apply to both roles in all three image modes,
    including explicit detection. Review lists the types in Display. Hover
    over a condition in Experiment flow to inspect its parameters. Switching
    to words clears the effect. Before adding masking, select **None** under
    **Image aperture** and apply. Masking and attentional blink use their own
    presentation rules. See [image apertures](RUNSPEC.md#image-apertures).
  - A project from the earlier preview can keep its saved noise, gradient or
    varying gray field. Applying None or an aperture replaces it. Cancel
    preserves the original. Those fields are unavailable in new setups.
  - image conditions use compact Base/Oddball source cards in Conditions; oddball word conditions
    use typed Base Words and Oddball Words editors with one word or short phrase per line
  - word editors save only non-empty lines while preserving the focused editor's
    in-progress blank line during debounce/refresh, so pressing Enter keeps the cursor
    on the new line
  - **Tools → Stimulus Planning** opens a modal dialog for ordinary FPVS image
    and word conditions. Choose a condition and set the target repeats per stimulus
    to estimate the number of sources needed. The target is saved with Setup.
  - **Event Markers** follows Conditions. **Starts + oddballs** is the default.
    **Every image** adds a base-image code for each standard FPVS image
    condition. The first image uses its condition start code. Oddballs share
    **55** or the configured replacement. Explicit Detection trial markers
    are available from the corresponding condition row.
  - **Fixation lead-in** adds a code when timed fixation first appears in an
    ordinary FPVS condition. Studio suggests an unused code. The preview
    includes the first oddball even when it omits intervening stimuli. Select a
    row to see its sequence and lead-in. A blank or zero-duration lead-in skips
    the pulse. Leaving the step stages a valid map for the final Setup save.
    Conflicts stay inline and **Discard marker edits** restores the previous
    map. Locked studies require the setup passcode before opening this page.
  - For visible acceptance, check Conditions → Event Markers → Display at
    default and compact Setup sizes. Use long condition names, a late first
    oddball, optional fixation with and without a timed lead-in, and a shared
    code conflict. Open Tools → Stimulus Planning and check condition selection,
    source estimates, and target editing.
  - raw image-folder import is permissive; folders with mixed or rectangular image
    sizes are not rejected at selection time
  - when users leave Conditions, FPVS Studio checks condition images for mixed
    sizes or unsupported runtime formats through a progress task; uniform rectangular
    sets are valid native inputs, while inconsistent folders can still be normalized to
    project-local PNG copies before moving on. Studio stages the selected image sets
    together and restores prior normalized folders if replacing the batch fails.
    If restoration is blocked, Studio retains the recovery files and records their
    location in the log
  - conditions can be added, duplicated and edited manually. Existing condition records,
    variants and runtime transforms remain supported; no condition/assets migration
    or deletion is required
  - image normalization and image materialization remain image-only paths and are
    disabled or skipped for word conditions
  - raw timing fields such as `Cycles / Repeat` are hidden from the guided workflow
    while the friendly per-condition timing-template choice remains available
  - Conditions is complete when category conflicts are resolved and every condition
    has a nonempty name, an available trigger code and configured Base/Oddball
    sources appropriate to its modality. Default and short names are accepted;
    there is no custom descriptive-name rule
  - Attentional-Blink exposes **Show fixation cross** in Fixation. Turning it off
    disables fixation color changes, accuracy responses and the participant tutorial.
    Appearance/task controls become inactive, the preview and Review show that the
    cross is off, and any configured lead-in becomes a blank interval. The choice
    applies to native letter-stream AB experiments and persists
    with the project. Existing projects default to showing the cross.
  - FPVS Oddball Paradigm Fixation shows the schedule, target counts,
    timing, and the fixation-only lead-in shown after Space but before condition onset;
    new projects default to randomized 8–13 color changes per condition, a 300 ms color
    change duration, and a two-second lead-in, while migrated legacy projects retain zero
  - **Default color** and **Change color** each offer presets and **Custom…**.
    Pick an opaque RGB color or enter a hex value. Cancel keeps the previous
    selection. Compare both swatches against the study background in the preview.
  - Fixation exposes accuracy tracking, response key/window, and appearance.
    **Preview fixation…** shows the current settings on the display background; accuracy tracking is enabled by default
    for new projects and by the one-time migration of older projects
  - Review opens Experiment flow beside Settings summary. `Save and Return Home` and
    `Return Home Without Saving` stay in the bottom navigation alongside Back.
    Returning without saving always asks for confirmation.
- `View > Fixation Task Accuracy...` for FPVS / FPVS Oddball projects
  - opens a compact view of the active project's pooled fixation-task results
  - loads `logs/session_condition_history.csv` in the background through the runtime
    reporting boundary, keeping log parsing and aggregation out of GUI widgets
  - shows overall weighted accuracy, hit-weighted mean reaction time, included
    participant-session count, and condition rows with included sessions, hits/targets,
    and pooled weighted accuracy
  - shows `No fixation data yet` when history is missing or has no target-bearing
    included sessions; unreadable or malformed history produces a recoverable error
    state and leaves project data unchanged
  - groups renamed conditions under their stable condition identity and exposes long
    display names without clipping; detailed inclusion and weighting rules are defined
    in `RUNTIME_EXECUTION.md`
  - `Export Excel...` opens the native save dialog and writes the currently displayed
    summary to the selected `.xlsx` path in the background; cancelling makes no changes,
    and export errors leave the loaded results available
- `View > Open Participant Results Workbook`
  - checks the participant workbook in a worker, rebuilds it if needed, and opens it; see
    [Participant results workbook](#participant-results-workbook)
- `Diagnostics > Photodiode Test`
- `Diagnostics > Display Timing…` (Windows)
  - runs the optional [fullscreen display check](#display-timing-diagnostics)
- `Diagnostics > Open Image Order Workbook`
  - opens the [image order comparison](#image-order-diagnostics) for the current project
- `Tools > Image Resizer`
  - in-window utility for optimizing an arbitrary folder of source images
  - primary action is `Resize Images`
  - outputs center-cropped PNG copies at `512x512` by default, with secondary
    `256x256` and `1024x1024` choices. **Custom** exposes width and height in
    pixels (1 to 8192) with aspect-preserving center crop. In-project
    normalization keeps its original presets and geometry calculations.
  - unsigned 16-bit grayscale sources use the full input range when converted
    to 8-bit output. The same rule applies to new grayscale and phase-scrambled
    copies. The manifest records `source_conversion` as `gray16-to-8-v1`
    for those derivatives. Restoring an existing study still requires the
    recorded file hash, including when a historical copy used clipping.
    To replace an already clipped image, resize from the original source
    into a new folder. Lost shades cannot be recovered from a clipped copy.
  - automatically creates the displayed sibling folder named
    `<source-folder>-fpvs-optimized` on resize. Custom dimensions append
    `-<width>x<height>`. Under **Choose Output Folder**, navigate to the parent
    and type a **Folder name**. Studio creates that folder when you click
    **Resize Images**. You can also right-click the folder list and choose
    **New Folder**, then select it. Existing output files are skipped.
    Changing dimensions clears stale results.
  - explains why optimization is unavailable when required folders are missing or
    invalid
  - after a successful batch, exposes `Open Folder` and `Copy Folder Path`. A short
    underline marks **Results** after progress closes when the batch wrote images.
    It fades within 150 ms and follows the system motion preference. Changing either
    folder clears the result actions and cue. A failed batch keeps the error status
    visible until the operator changes a folder or retries
  - at `960x640` and `1120x720`, verify the result and actions after a new batch,
    an all-skipped batch and a failure in both themes. Confirm immediate result
    feedback with motion disabled
  - does not update project conditions, stimulus sets, manifests, compiler
    contracts, runtime contracts, or PsychoPy behavior
- `Tools > Image Equalizer`
  - multiple input/output folder pairs, one automatic grayscale mean/RMS target
    across the batch, parallel processing and cancellation
  - saves verified PNG copies and a matching report in new/empty output folders;
    preserves originals and existing output files
  - use after resizing/cropping, then explicitly select prepared folders in Conditions
  - numerical, file-safety and interaction details live in the
    [Image Equalizer specification](product-specs/image-equalizer.md)

Detailed Conditions remains available internally for existing document bindings, but it
is no longer exposed as a wizard advanced step and does not expose duty-cycle editing.
Display, Image Size, Timing, Session, Fixation and Tutorial have separate guided
pages. After calibrating the monitor in Display, choose the stimulus size and
then set the timing. If Timing sends you to Display to set the refresh rate,
**Back to Timing** returns directly to your timing draft.
The internal Run page shows readiness, launch controls, and session details. The
session details pane shows the preview, validation issues, or launch feedback.
Run exposes `Open Folder` and `Copy Folder Path` after a launch
completion or abort when the runtime summary includes an output directory. In compact
summary export mode, the runtime summary has no run-folder output path, so those buttons
stay hidden and completion text points users to `View > Open Participant Results Workbook`.
Studio refreshes the participant workbook after launch and checks its freshness on
explicit open. Project opening can proceed independently. Manual group-summary export calculates its rows
directly from recorded condition history, without creating a duplicate participant CSV
or refreshing the complete results workbook. A results-workbook lock or malformed raw
task-answer file therefore does not block the separate fixation-only group export.
Existing results can be consolidated separately through the guarded
[maintenance CLI](RUNTIME_EXECUTION.md#existing-output-maintenance); normal opening
does not archive or remove files.
Launching an experiment opens Participant Information, which collects the participant
number and each answer in the [configured questionnaire](#demographics-setup) before
runtime starts. The same dialog includes the optional
`Input manually removed electrodes (optional)` text box for electrodes physically
removed or unplugged before recording. Comma-, semicolon-, or line-separated entries
are normalized to stable uppercase labels and saved under that participant number in
the project's top-level `manual_removed_electrodes` map in `project.json`; an empty list
records that the administrator reviewed the field and reported none removed. Returning
participants prefill the saved list for review and correction.
**Setup > Session > Participant visits** includes `Allow repeat visits`, disabled by default for projects without an explicit setting. Its tooltip explains returning with the same
participant number, separate numbered visits/results, preservation of previous data,
and blocking reused numbers when disabled. It distinguishes participant visits from
condition repeats within a session; the same help is available through What's This
and the control's accessible description. Both Home and Run check participant history in
a worker after participant entry. A previously used PID, including an aborted visit,
is blocked when repeat sessions are disabled. When enabled, the operator confirms
`Start Session N`; declining returns to FPVS Studio without launching. Earlier visit data is
preserved. Runtime checks the selected number again after preflight, so a competing
launch cannot overwrite or silently change the confirmed visit. Session 1 is assigned
to the first visit, and launch results show the assigned session number. Runtime
numbering/report compatibility is documented in
[Runtime execution](RUNTIME_EXECUTION.md#repeat-participant-sessions).
The confirmation fits `600x260`; Setup remains `1120x820`. Visible acceptance should
save/reopen the repeat-session checkbox, launch a fresh PID, repeat with accept and
cancel, and confirm disabled reuse is blocked on both Home and Run. Check long PID
text and a multi-digit session number, then verify full and compact exports and an
aborted visit advance the next number. Active history checks/playback block closing
or switching projects. Registered GUI tests cover these states; ordinary local
verification excludes Qt execution.
Participant Number remains the participant identity and duplicate-history lookup key.
Each question marked **Required** must be answered. The original wording, order,
and responses are recorded for the visit. Answering `Yes` to the Studio default
colorblindness question selects the accessible fixation preset for the tutorial and
condition playback.
The manually removed electrode list remains editable project metadata, and each new
visit stores a reviewed snapshot in its execution metadata. It does not alter
`RunSpec`, `SessionPlan`, or playback behavior. Accepting the participant dialog persists
its participant entry before compilation and before the Recording Reminder gate. Launch then
compiles the session and runs routine preflight checks after participant details are
collected, so the prompt appears before any project image-set scan. When the app-level
Recording Reminder setting is enabled for the existing eligible BioSemi launches,
launch shows a blocking dialog titled `Recording Reminder` with this exact prompt:
`Please ensure that you've started recording EEG data before continuing. Type 'Confirmed' to continue.`
The placeholder is `Type Confirmed to continue`; `Continue` enables only when the
trimmed, case-insensitive input equals `confirmed`. The former `Confirm` token is
rejected. Cancelling returns to FPVS Studio without starting the experiment.
This wording/token update retains backend eligibility, Test/Pilot bypasses and the
persisted `launch/require_biosemi_recording_confirmation` and
`launch/show_sophia_mode_ticker` preference keys.

Settings > Experimental offers **Verify recording before launch** for BioSemi ActiveTwo only.
Turning it back on requires confirmation. Studio stops checking during playback. Home and Run display the recording status and disable launch
until the paired recording PC observes new records in the selected recording’s signal file. Studio requests a fresh
status again immediately before dispatching playback. Experiment Test Mode and local pilot
  runs skip this check. **Tools > Recording Companion** saves the Windows installer
  to Desktop or USB and tests pairing before a visit. Its **Stimulus PC** tab shares
  the verification preference and credentials with Settings > Experimental. Verification defaults
  to enabled across projects on the workstation and respects a saved opt-out.
  See [Recording Companion setup](../companion/README.md).

Studio validates recording configuration before participant collection. **Settings > Recording**
edits the project's BioSemi ActiveTwo/ActiveThree, Brain Products TriggerBox/Plus,
actiCHamp parallel, or Unicorn Recorder UDP selection. **Electrode montage** records the
cap used for the study. ActiveTwo 64 and Unicorn Hybrid Black factory 8 have fixed layouts.
ActiveThree offers the BioSemi 128 radial cap, and both Brain Products marker connections
offer actiCAP slim/snap GACS 64 and 128. For other variable layouts, choose **Use recording
coordinates** when the EEG recording supplies positions, or leave the montage unspecified.
BioSemi uses a serial-port
selector, TriggerBox uses its own detected-port list, parallel uses an I/O address,
and Unicorn uses a loopback port. Both Brain Products options expose sampling rate
and pulse width. **Apply to Project** atomically saves `settings.recording` and, for
BioSemi, the selected `settings.triggers.serial_port` in that project's
`project.json`. Editing fields or changing Settings categories does not save them.
Closing Settings discards unapplied recording edits; failed saves retain the displayed
draft and accepted device. Other unsaved setup edits remain pending. Project actions
and the project-only BioSemi port are hidden without an open project. The obsolete
`recording/backend` and `recording/unicorn_udp_port`
preferences remain ignored.

**Save Default Settings** saves the displayed hardware fields as a typed JSON preference
at `recording/default_configuration` in the app's
local user-profile QSettings store. Root-folder changes do not reset this preference.
This action is also available without a project and never saves the project's BioSemi
serial port. Its tooltip explains that scope. The first-time picker chooses the recording
device and electrode montage. The inline editor can save the Brain Products amplifier and EEG
sampling rate to prefill project setup. Settings no longer opens nested project/default recording editors.

An explicit project's `settings.recording` overrides the computer default. An unset
field inherits it dynamically; changing the default updates an inheriting open
document and projects opened later without saving or dirtying them. **Apply to Project**
creates an override, and **Use Computer Default** clears only that field on disk while
preserving other saved values and unrelated open drafts. It replaces the recording
form's pending edits with the computer default while retaining the project's BioSemi
port. Summaries distinguish inheritance from an override and identify the saved
computer default. Failed saves retain the previous accepted choice.
The first normal Brain Products launch from Home, Run, or a condition re-run
opens project **Recording Setup** if the project inherits its device or has no
saved amplifier or EEG sampling rate. For parallel output, the amplifier is
actiCHamp. Confirm the settings used in BrainVision Recorder and click **Apply**.
Studio saves the project choice before asking for participant details. Cancel or
a save failure stops that launch. Later launches use the project's saved values.
**Use Computer Default** clears that confirmation so the next Brain Products
launch asks again. Test/Pilot can run without first configuring recording.
Home shows a centered `Recording Device: <selected device>` immediately above Launch
Experiment, including the ActiveThree and TriggerBox/Plus identities.
This summary is a wrapping, keyboard-accessible link to **Settings > Recording**,
including when it shows the Mac transport summary, Test/Pilot output or required setup.
The normal Settings menu still opens General. The Home link follows Settings' disabled
state during project processing and cannot open while a launch is busy.
Its GUI-only display-name map in `gui/home_page.py` can be extended when recording
backends are added. The existing effective transport, endpoint and Recorder-check
details remain in the link's tooltip and accessible description; Run retains its
full output summary. Home and Run preserve the no-marker Test/Pilot text and
show when Recording Setup is required. The device label identifies the configuration,
not a detected connection or recording-readiness result.
Visible acceptance: at Home's `760x520` minimum and `1120x720` default in both themes,
activate the recording text by mouse and by Tab/Enter. Confirm Settings opens on
Recording with the hardware fields already visible. Apply saves the current project;
closing without applying preserves it.
At the 640×300 first-run picker and 700×640 Recording Setup dialog, select Brain Products
GACS 128, switch between TriggerBox and parallel, then switch to ActiveThree and select
the radial 128 cap. Apply and reopen the project to check the chosen cap and full labels.
Check long device names, missing setup and the Mac/Test/Pilot summaries without clipping;
changing hardware should refresh the Home link after Apply to Project.
Projects without `settings.recording` inherit the computer default in the native app.
Save/reopen and project switching preserve overrides and inheritance; `.fpvsconfig`
and `.fpvsbundle` authoring transfers retain that distinction. Standalone document/API
callers without an injected computer preference retain the legacy BioSemi default.
Runtime Toolbox handoffs use a detached effective recording snapshot, so local
hardware is recorded accurately without inserting an override into the source project.
Manual completed-config export uses the newest private completion receipt or historical
completed `.fpvsconfig` in either output mode. Each preserves the hardware recorded
at collection time. Invalid newest snapshots or acquisition-era evidence without a completed
handoff surface an error. Only sessions without acquisition artifacts retain the
legacy full-run plan-only export path. Authoring-only exports remain unchanged.
The typed `recording_backend` values are `serial`, `biosemi_active_three`,
`brainproducts_triggerbox`, `brainproducts_parallel`, `unicorn_udp`, `egi_din`,
and `ant_mylab_ttl`.
`core/models.py::ProjectRecordingSettings` owns defaults and ranges, including
`brainproducts_parallel_address` and the transport-specific port fields. Select the
amplifier and sampling rate before normal TriggerBox launch. Brain Products parallel
output selects actiCHamp. EGI DIN uses its own parallel address and pulse width.
ANT TTL stores its own `ant_parallel_address`, `ant_sampling_rate_hz` and
`ant_pulse_width_ms` for the selected mylab setup.
Malformed saved configurations are rejected on load. Choosing another recording device
preserves BioSemi's serial settings. Editing its port preserves the project baudrate
and all other trigger fields; no recording choice changes compiled experiment timing.

After Launch Experiment and the normal participant flow, the existing background
launch worker checks that Unicorn Recorder is open and writing a raw BDF. A failure
returns an actionable error and restores the launch controls before presentation or
visit reservation. There is no manual Unicorn recording-confirmation dialog. The
operator still selects real electrodes, raw logging, the intended recording and the
matching UDP input in Recorder. Successful readiness allows the normal launch to send
real markers to the selected loopback UDP port, initially `1000`. Full receiver and
physical timing qualification remain pending in the exported metadata; they do not
block launch or require a separate mode or approval. Recording Reminder retains its
existing BioSemi-only eligibility; the generic wording does not extend it to Unicorn.
Test/Pilot uses null output and skips Recorder checks. Runtime validation remains the
authority if callers bypass the GUI; see
[Runtime execution](RUNTIME_EXECUTION.md#unicorn-recorder-udp-receiver-validation-pending).

On a normal Brain Products / BrainVision launch from Home, Run, or a condition
re-run, **Confirm BrainVision markers** asks the operator to confirm Recorder
marks the start of each trigger pulse. The actiCHamp and actiCHamp Plus routes
name BrainVision Recorder 2. Start saving the EEG recording before continuing.
For USB, quit TriggerBox Test IO and Configuration on the Studio PC to free
the COM port. The dialog links to the
[Brain Products trigger setup guide](https://www.brainproducts.com/download/communication-with-the-trigger-port-a-beginners-guide/#page=4).
**Confirm and continue** starts the usual launch checks. **Cancel** (the default)
and Escape return without starting presentation or reserving a visit. Experiment
Test Mode and Pilot Study Mode skip the reminder. The dialog is `480x200`
minimum and `520x210` by default. On Windows, check both sizes and themes,
the two BrainVision transports, the keyboard-accessible guide, Cancel/Escape,
and the Test Mode bypass. Confirm with a stubbed launch or a prepared recording.

The shared `RecordingSetupEditor` is an embeddable QWidget owned by
`gui/recording_dialog.py`. Settings supplies the save actions and uses its existing
vertical scroll area at `860x560` minimum and `1000x680` default. The standalone
pre-launch `RecordingSetupDialog` wraps the same editor and retains its `700x640`
minimum/default size. Hiding/closing/replacing an editor cancels pending checks and
detaches callbacks; late results cannot update a replacement or reopened check.
BioSemi ActiveTwo and ActiveThree share the existing project serial settings and
Recording Reminder prompt. Their selector defaults unset ports to COM3 and lists available driver
ports on a worker without opening them. Refresh retains the selected/manual value,
including when that port is not currently listed; generic USB serial names do not
identify BioSemi and never replace the current choice automatically.
Check Port opens/closes only the selected port at the project baudrate (normally
115200), 8N1, no flow control, without reading or writing device bytes or making
explicit buffer-reset/flush calls. RTS/DTR are requested low before opening, though
the OS/driver may still change them. Success means the port was accessible at that
moment, not that BioSemi identity, recording or marker receipt was verified. Failed
checks display BioSemi-specific recovery for the observed port error; raw diagnostics
remain in tooltips and accessible descriptions. Missing Studio serial support is
distinct from unavailable device metadata or an unlisted interface. Setup guidance
keeps ActiView recording while fully exiting other tools using the trigger port;
it distinguishes the stimulus PC's USB Trigger Interface from the EEG receiver.
Launch popups preserve the backend's specific BioSemi explanation and keep technical
details in Show Details. Edits and dismissal invalidate pending results; manual
entry and Apply remain usable after errors. Computer-default setup hides these
project-only port controls and never writes a BioSemi COM preference.
TriggerBox discovery starts when its setup is first shown and reads device metadata
without opening ports. Detect refreshes the list and checks recognized candidates plus
the saved or manually selected COM port by opening and closing them at 2,000,000
baud / 8N1 without sending or reading bytes. The selected port is checked even
with generic or absent driver metadata and is labelled as identity not verified;
unrelated generic ports are not probed. The selection is captured before worker dispatch.
Both operations use an app-owned worker. A single match can fill the COM3 placeholder
in first-time setup. Saved ports, including COM3 and COM4, and manual edits survive
discovery. Multiple matches require a choice during first-time setup. Empty/error
states retain manual entry. Access failures keep candidates visible and
expose their errors; successful access applies only to the checked port at that moment.
Detect opens an error dialog when it finds no candidates, cannot run, or cannot
open the selected port. The error identifies a checked alternative when one is
available, while retaining the operator's selection. A generic USB Serial Port
can be checked by entering its COM number from Device Manager and clicking Detect.
Metadata-only status says a port is listed, not that the hardware is connected;
access success says "when checked". Details explain persistent unplugged rev.02 ports
and distinguish port access from amplifier/Recorder readiness. Detection and launch
share concise recovery messages for denied/busy, missing, configuration-rejected,
device-I/O, timeout, close and unknown failures. Details explain exclusive ownership
without claiming a specific process owns the handle. Raw errors stay in tooltips or
Show Details. Missing Studio serial support prompts repairing Studio; missing port
metadata suggests connection/driver checks without claiming the vendor driver is absent.
Cancel/Apply cancels outstanding discovery without waiting on the GUI thread; late
results cannot modify the accepted or dismissed draft. Full detected names and access
errors are available in tooltips. Detection and access checks do not establish marker
receipt or recording readiness; marker testing remains a separate manual task.
The amplifier/rate dropdowns use the vendor table and show the minimum pulse. Invalid
pulse settings disable Apply; runtime rechecks them and compiled marker spacing.
TriggerBox uses its own port and fixed vendor baudrate. Visible guidance requires
installing TriggerBox software/drivers on the stimulus PC, closing Configuration/Test IO
before launch and throughout experiments, and keeping BrainVision Recorder recording.
The installed driver remains available when the utilities close; Studio opens the COM
port directly. actiCHamp guidance includes Recorder 1 and 2 and names Recorder 2's
Workspace Editor. LiveAmp is labelled **LiveAmp (wired 8-bit STE)** and names
Recorder 1; visible guidance
requires wired STE/STE compact input. Details explain extension-only marker grouping,
the native jack limitation, variable Recorder row numbering, polarity verification
and STE compact prerequisites. Tooltips also expose driver/cable, Plus PC-switch
and amplifier-sampling requirements. It has no automatic Recorder probe
and advises disabling Recorder Debouncing unless validated for the intended markers.
Normal launches use **Confirm BrainVision markers** as described above. Home identifies
the selected device independently of ActiveThree's shared serial transport.
Test/Pilot remains no-output for all choices.
The [runtime contract](RUNTIME_EXECUTION.md#biosemi-activethree-and-brain-products-triggerbox)
owns pulse/low-interval scheduling, errors and hardware acceptance.
The Recording page uses the shared Settings size budgets documented above.
Run retains the `1120x720` main-window minimum, and Home supports `760x520`. Registered
`tests/gui/test_recording_setup.py` covers Apply/Cancel, project reopen/switch, failed saves, invalid saved
choices/ports, fake asynchronous discovery, manual overrides, amplifier/rate pulse
validation and wrapping in both themes. It also checks that both launch surfaces
queue Recorder checks off the GUI thread, surface failures, restore controls, and
never create the presentation engine or reserve a visit after a failed check. This coverage is
registered for a safe visible environment and is not run by ordinary local checks.

Visible TriggerBox acceptance: inspect Settings > Recording at `860x560` and `1000x680`
in both themes, and the standalone launch review at `700x640`.
Confirm Detect matches the height of the COM dropdown. Failed checks and invalid
Apply attempts open Studio's error dialog with expandable diagnostics. Progress and
successful checks stay in Recording Setup.
Exercise Detect with no device, one device and synthetic multiple/error results;
enter a manual port while a scan is pending and confirm it survives completion.
Check manual COM3/COM4 with generic metadata: simulate access denied, verify the visible
close-and-retry action, then release the port and Detect again. Also exercise missing
ports, rejected serial settings, disconnected-device I/O, timeout, close failure and
missing Studio serial support. No trigger bytes should be sent by Detect. An edit
during the check must not inherit the old port's success.
Choose actiCHamp at 100 Hz. Apply with 10 ms must report an error and keep the draft
open. Apply with 20 ms must save. Reopen the project and confirm the amplifier and
rate still match the saved choice.
Switch between actiCHamp and LiveAmp at both Settings sizes in both themes, including pulse
validation errors. Recorder version and input guidance must follow the selection;
LiveAmp must not inherit actiCHamp's lower-eight-Recorder-bit instruction. The full
hardware details remain accessible through the tooltip and accessible description.
Save COM3 or COM4 with actiCHamp using each save action, reopen Settings > Recording, and
confirm the saved port stays selected when discovery lists a different port.
Also finish a pending first-time discovery after saving: the saved port must remain
selected even when the only discovered port differs.
Select a detected port, type a different COM port and click Detect: the displayed
port must remain the manually entered value while that same port is checked.
Switch devices, close without saving and reopen to check staged fields. With lab equipment,
confirm normal-run saved markers separately from port discovery and check that
Test/Pilot sends none.

Visible BioSemi acceptance: open a project and Settings > Recording at `860x560` and
`1000x680` in both themes. Verify ActiveTwo/ActiveThree port selection, manual COM193, empty/error/busy
states, and full status/error details without clipping. Refresh must retain the
selection. Check Port must report only that selection; edit or switch devices during
a held check, then dismiss/reopen and confirm late results cannot overwrite state.
Apply/reopen must preserve the port and existing baudrate; closing without applying and a failed save
must preserve the previous saved values and unrelated drafts. Save Default Settings and Use
Computer Default must retain the project COM field. Use fake services for this UI
smoke path; real interface access and manually recorded markers remain separate checks.

Visible computer-default acceptance: start with an isolated preference profile,
choose a Root Folder and then each hardware option at `640x300`. Restart and confirm
the picker stays closed. Use Welcome > Settings > Recording to change the default
without a project. Open an inheriting project, create an override, change the PC
default and then Use Computer Default; check the Home label and preserved drafts.
Inspect Settings at its existing minimum size and Welcome at `760x520` / `1120x720`,
both themes and both responsive layouts. Registered Qt checks are not executed by
ordinary local verification.

Visible acceptance: open Settings > Recording, choose Unicorn, enter port `65535`,
Apply and reopen. Check Home's full device name above Launch Experiment, its transport
tooltip, and Run's complete output summary at their minimum sizes in both themes.
Switch back to BioSemi and confirm Home updates to `Recording Device: BioSemi ActiveTwo`.
Cancel a second edit and verify the saved
selection is unchanged. Attempt an ordinary launch from Home and Run with Recorder
closed, open/stopped, acquiring without recording, and actively writing raw BDF.
Failures must appear after the worker check and return to enabled launch controls;
successful readiness must continue to the ordinary presentation workflow with Unicorn output.
Repeat while Recorder is minimized and verify the same result. Enable Test/Pilot
and verify the label says no marker output and no Recorder probe runs;
restore the original setting afterward. Check an invalid saved choice and nonnumeric
port, keyboard navigation, and both light/dark themes. No visible smoke here establishes
actual BDF receipt or physical timing.

Also choose ActiveThree and TriggerBox at `640x560` in both themes. Verify full device
names, conditional COM/pulse fields, validation, keyboard navigation and Apply/Cancel;
save/reopen and switch projects to verify independent settings. On Home/Run at
`1120x720`, check selected identity and COM/pulse details. With a configured vendor
setup, verify boundary/repeated markers and acquisition evidence in a synthetic
normal launch. Repeat in Test/Pilot to verify no interface opens. Hardware receipt
and physical timing require inspection of the saved recording and measurement.

When Experiment Test Mode is enabled, launch first applies the same full-project
validation gate as a production launch, then replaces participant collection with an
explicit acknowledgement and a `Condition to run` selector. The optional
[questionnaire rehearsal](#demographics-setup) follows that confirmation.
The selector defaults to
`All conditions (current behavior)` each time the dialog opens; choosing one numbered
condition passes its stable condition ID only to that accepted launch. The selection is
not saved in app settings or the project, and no dedicated selector field is added to
compiled contracts; the resulting ordinary `SessionPlan` contains only the compiled
condition entries. A selected condition uses its saved presentation count, or the
legacy block count when no override applies. Its ordinary tasks, timing,
preflight and output behavior still apply. Test mode uses reserved
participant ID `0`, skips manual-electrode
project updates, suppresses the Recording Reminder gate, uses logged null-trigger output,
and disables connected-display refresh verification. Fullscreen playback, frame
schedules, task flow, timing warmup/QC, and normal test exports remain unchanged.
Production launches do not expose the selector and continue to compile all conditions.
Participant summaries already exclude reserved IDs `0` and `00`.

The Stimuli Manager is an internal support page for variant and materialization
behavior. The source table preserves the full path in each cell and its tooltip. Its raw
source-folder import path is permissive like guided Conditions import; strict inspection
and materialization still surface invalid or inconsistent source details before runtime
launch. Word stimulus rows are shown for readiness context but cannot use image-folder
import, inspection, or materialization actions.

**Settings > Advanced > Enable developer mode** accepts the developer password and
saves an app preference. Close and reopen Studio to apply enabling or disabling; no
project switch activates a pending change. General retains participant, Test Mode and
AB Pilot Mode controls, and Workspace provides root-folder and Library actions.
The Advanced page provides masked
password entry, inline incorrect-password feedback, Cancel and restart-required status.

With developer mode active, **File > Export > Publish to Experiment Library...** checks
maintainer access, saves pending edits before preparing, shows a clean-bundle review,
and publishes only on the final action. App-owned workers prepare, upload and commit
the online catalog; failures preserve the exact payload for retry. Minimum/default
sizes are `860x680` / `940x760`. Both source and standard packaged builds include the
feature. See [developer publishing](EXPERIMENT_LIBRARY.md#developer-publishing-in-studio)
for authorization, cancellation and recovery.

The top-level menu order is `File`, `View`, `Tools`, `Diagnostics`, `Help`. The
`File` menu groups project management, `Import`, `Export`, Find Action and Settings.
`View` starts with `Experiment Library...`, the participant workbook and
`T1 and T2 Accuracy...` for Attentional Blink or `Fixation Task Accuracy...` for other
categories. These actions and Image Order are disabled with other project
actions during bundle processing. `Import > Project Bundle...` first
shows a review dialog with bundle identity, manifest file count/size, the receiving
project path, collision-safe naming guidance, and included/excluded content. Confirming
the review imports a
`.fpvsbundle` into a new project folder under the configured FPVS Studio Root Folder,
verifies archive paths and hashes in an app-owned staging folder, resolves
project-folder collisions, and shows staged verify/base-stimuli/oddball-stimuli/project
setup progress. Local imports from an open project use the embedded processing page.
Welcome and Library imports use the page inside a modal progress dialog. The import
page shows one row per worker stage. The first row reads **Verifying experiment files…**
while active and **Experiment files validated** when complete. **File locations** reveals
the original file and destination with access to the full paths. Marker transitions
follow worker events and the motion preference. **Cancel setup** in a Library import
disables the action while the worker stops. Import failures keep the failed stage and
  recovery guidance visible until **Close**. **Error details** opens the diagnostic
  and bug reporting action on demand. Success hands off to display confirmation.
In-place updates show the verification and commit events they receive. The export
result shows the file, contents and path actions in one frame. The
configured Studio root is persisted and loaded as an absolute path; import destinations
never fall back to the application working directory. Bundle reads, collision checks
and destination creation use the core Windows path adapter, including long source and
receiving paths; the returned project location retains the ordinary configured path.
The final folder rename retries brief Windows access/sharing locks for at most
150 ms. It remains cancellable between attempts, never replaces an existing project,
and reports persistent access failures without committing an incomplete import.
In an approved visible session, check the import page in Light and Dark at `940x600`
and `1040x680`. Tab through **File locations** and the available footer action, reveal
a long source path, and test cancellation and a damaged file. Confirm the stage rows
and error remain readable with reduced motion and that a successful import opens
the display review.
Opening project/manifest JSON, root-folder selection/preferences, recent projects,
restart discovery, template storage and image-readiness signatures reuse that adapter.
Disk-full and permission errors identify the storage action needed to retry.
Legacy relative root settings are
discarded so the root-folder setup flow can collect an explicit location again. The
display confirmation dialog fills the refresh and pixel resolution fields through
**Choose display** on Windows and **Detect Primary Display** elsewhere.
Physical screen width starts from the imported value and stays
as entered when detection runs. Measure the lit screen width and enter it manually.
The dialog offers `Open with Imported Values` and `Apply & Open Project`. The visual-angle
target remains imported, and PsychoPy stays behind the engine boundary. Detected
resolution uses native Windows physical pixels or Qt geometry multiplied by the
device pixel ratio on other platforms. The Image Size preview converts its physical dimensions to Qt logical drawing
coordinates so Windows scaling does not enlarge the actual-size stimulus box. Windows
refresh detection uses native mode information. Other platforms use Qt and map the
reported rate within the approved tolerance. Unsupported readings are shown for review.
Closing or pressing Escape cannot bypass the two explicit open actions.
It leaves the imported project available under the configured Studio root without
opening it, so the user can reopen it later through `Open Project`.
Bundles use the same format on Mac and Windows. Transfer validation rejects ambiguous
case/Unicode aliases, unsupported filename components and link/special-file payloads.
Canonical-equivalent filesystem spellings are exported using authored reference
spelling. Unreferenced Finder metadata is ignored only when recognized by its file
signature during image discovery and bundle export. Explicit references to metadata
are errors; ordinary authored `._` images and word bytes remain unchanged.
`Import > Project Config...` creates a new
Studio project shell under the configured FPVS Studio Root Folder from a `.fpvsconfig`
setup handoff; it does not merge into the current project or carry the FPVS base and
oddball stimulus image libraries. Modular-task definitions are included, and their
comparatively small task media are embedded with hashes so import can reconstruct the
project-contained `stimuli/task-assets/` tree without machine-local paths. The config
import dialog accepts `.fpvsconfig`, legacy `.config`, and `.json` files.
`Export > Project Bundle...` first asks for the project name embedded in
the portable copy and shows the resulting import-folder slug and suggested bundle
filename. Changing that name rewrites only the archived project and stimulus-manifest
identity; the open project and its folder remain unchanged. Export then validates the
saved project, checks project-relative stimulus paths, performs a compile dry run at the
preferred refresh rate or 60 Hz, hashes the final archived payload, and writes one
portable `.fpvsbundle` archive containing `project.json`, `stimuli/manifest.json`, and
the project `stimuli/` files while excluding `cache/`, `logs/`, and `runs/`. While the archive is being created, the
main window switches to an embedded processing screen with source/destination context,
an indeterminate activity spinner, and staged validation/stimulus/write status. A
successful export stays on a persistent completion page showing the bundle path,
packaged-file count, exclusions, and `Copy Path`, `Open Folder`, and `Done` actions;
`Done` restores the previous authoring surface.

Bundle payload hashes and sizes are computed from the exact bytes streamed into the
temporary ZIP; its manifest is written after payloads. This removes a separate hashing
read pass and prevents a hash/copy mismatch if source bytes change between phases.
Limits and cancellation remain enforced during streaming. The existing destination is
replaced only after archive checks pass; failures remove only the current operation's
unique temporary archive. Export does not claim a multi-file snapshot during external edits.
`Export > FPVS Toolbox Config...`
writes a JSON-backed `.fpvsconfig` setup handoff with project title, condition trigger
mapping, display/session settings, modular-task definitions and media, and
Toolbox-oriented `event_map` metadata.
`Export > Completed Project Config...` writes the same setup handoff plus a summary of
the latest completed session's order, seeds, trigger schedule, display geometry, and
stimulus-manifest provenance. Studio checks the completion receipts in a
background worker. A tie or unverified completion chronology blocks selection.
Both actions use the same revision-2
[Studio–Toolbox config format](PROJECT_CONFIG.md), with distinct document kinds;
optional features no longer select a different envelope revision. Historical
configs remain readable. The legacy completed-session export covers one capture. After collection closes,
**File > Export > Completed Study for Toolbox** covers the research roster.
[Collection and project management](product-specs/studio.md#collection-workflow)
The default setup export filename is the compact project
title in lowercase with spaces and punctuation removed, such as
`semanticcategories.fpvsconfig` for `Semantic Categories`; completed exports append
`-completed`. `Export > Group
Summary...` manually writes an Excel workbook from the current participant summary rows,
with a first row aggregating rows marked `Include In Analysis = Y` and participant rows
remaining visible underneath for filtering/audit. **Help > Tutorials** opens the OpenFPVS Studio getting-started guide. Settings shows the current app
version from `pyproject.toml` during source-tree runs and from package metadata in
bundled installs, and exposes the app-level run export mode. Compact mode is the default
for fresh GUI preferences, skips detailed run folders and writes the participant results
workbook plus canonical project research logs. Existing saved mode choices remain in
effect. Opting into Full writes detailed `runs/` folders after launch. Settings also exposes default-on
`Require recording confirmation before launch`, which reminds operators to start recording EEG data
before eligible launches and requires trimmed, case-insensitive `Confirmed` before
continuing. `Show the reminder on Home` controls the
`RECORDING REMINDER ENABLED` ticker independently of the launch gate. In source and
installed builds on Windows
and Linux, Settings also exposes Experiment Test Mode with a detailed tooltip that
names every skipped hardware/participant check and every timing behavior that remains.
Experiment Test Mode starts off each time FPVS Studio opens, including after an older
version saved it as enabled. Enabling it applies only to the current app session;
reopening Settings or switching projects preserves that session's choice. Restarting
Studio requires enabling it again. The controller clears the obsolete saved keys at
startup and keeps the current choice in memory.
Moving a project to the Recycle Bin remains a controller-owned filesystem operation
guarded by `project.json` validation, confirmation, a post-action path check, and a disk
refresh of the manage list after each attempt. In packaged Windows builds,
`Check for Updates` delegates to the independent updater through `HelperClient`, without
blocking the GUI. It shows the current and latest versions and the selected download's
size. **Release Notes** opens the published release page.
**Update Now** starts the verified download and installation. **Remind Me Later**
pauses prompts for that version for 24 hours across restarts. Welcome and the
Help menu still show the available version. Selecting either checks again.
`Settings > Diagnostics` shows the last successful check in local time and
the latest unresolved failure, with a manual check action.
Discovery and download do not scan installed payload files; final patch compatibility
belongs to the native installer. A newer release without a trusted installer SHA-256
digest is still shown as available, with an explanation that in-app installation is
unavailable and a release-page link; it is not reported as up to date. Manual
update-check failures show a clear try-again-later message. Background checks start
at Welcome and repeat daily. Failures retry after 5 minutes, then 30 minutes, then
every 2 hours. Automatic checks and prompts wait through participant sessions.
Packaged Preview builds disable these stable release checks and actions.
Independently, normal application startup schedules offline update-cache
housekeeping before root-folder onboarding, even with no configured project root or
network connection. Source checkouts and non-Windows platforms use metadata-only release
checks for both startup and manual notices. Their dialog links to release notes and asks the
user to close Studio, pull remote changes, and restart. Installer, repair and cache cleanup
actions are unavailable; error and cancellation states retain source-update guidance.
Studio does not run Git automatically. Cache ownership, retention and update routing
rules belong to the backend; see `docs/PACKAGING.md`.

Updater workers belong to an application-level lifecycle coordinator, not the dialog
that requested them. Close, window X, and Escape cancel a busy operation and keep the
dialog responsive in `Canceling...` until the worker thread really finishes. Incomplete
downloads are discarded and retries start from zero. Application quit and last-window
closure also cancel outstanding jobs and defer final exit without a GUI-thread wait;
parent-window destruction cannot destroy a running updater thread. Cache checks run in
workers; helper subprocesses own release/download work and installation coordination.
After a verified download worker finishes and is cleaned up, **Update Now**
continues directly through the existing project Save callback, once, before starting
the handoff worker. Canceling Save stops the chain with the cached installer ready
for retry through the same button. Closing/disposal, application shutdown, cancellation
or download failure prevents automatic continuation. The Save prompt remains on the
GUI thread. The staged helper authenticates the package and the registered
Studio process, then requires explicit acceptance of its ready nonce. Studio quits only
after acceptance and local worker completion. The helper waits for that identified
process to exit, installs under a separate installation lock, and restarts Studio once
after successful setup. It never force-closes Studio or edits project data. A canceled
or failed handoff keeps Studio open; setup failure opens the repair path without restart.

The update dialog has a `600x270` minimum and a `620x280` default size. Its summary
shows the current and latest versions and the selected download's size when known.
The download size tooltip can explain package selection. **Release Notes** opens
the release page. **Release Notes** and **Check Again** are 32 logical pixels high.
The dismiss and install buttons are 36 pixels high. Errors show the next action
inline with technical details in a tooltip. The progress rail supplies motion during
checks and downloads and honors the system animation setting.

Installed Windows builds offer **Settings > Advanced > Maintenance** and a
separate **FPVS Studio Maintenance** Start menu entry (**FPVS Studio Preview
Maintenance** for Preview). Finish active work first. Studio asks about unsaved
changes before closing. Canceling a save or failing to stage the helper keeps
Studio open. Choosing an option opens a review with **Cancel** as the default.
The utility opens independently at a `580x390` minimum and `660x430` default.

**Repair** keeps preferences. Preview uses the original installer and can
locate a moved copy. **Uninstall** keeps preferences for the next installation.
**Uninstall and reset** also clears the current account's Studio preferences,
including the root folder selection, recent project list, recording defaults
and controller assignments. Both reviews show an estimated size when available.
All three options preserve research data. See
[Windows maintenance](PACKAGING.md#windows-maintenance) for exact cleanup scope.

Production Maintenance opens **Update & Repair** at a `600x300` minimum and
`620x320` default. It supports a verified full installer for the current
version and requires all Studio windows to close before installation.
After the repair check, review the version and choose **Download and Install**.
The download bar shows the percentage from received bytes and animates a highlight
within the filled portion. Work without a percentage shows a moving segment. With
system animations disabled, the highlight is hidden and the activity segment stays still.

The managed install-progress dialog has a `480x140` minimum and `560x160` default.
It shows **Preparing installation** until setup takes over, then **Installing version X**.
The target version comes from the installation handoff. Both
patch and full setup report actual Inno installation progress with a solid fill. The
percentage stops at 99% until setup exits successfully, registration is verified and
Studio restarts; 100% means the managed update succeeded. Older setup builds without
progress reporting use the activity segment. Error details and action buttons remain
hidden during installation. Failure expands the dialog to a
`480x300` minimum and `560x340` default, with a plain-language cause/recovery message.
**Show Details** reveals the read-only scrolling diagnostics and expands the height
to at least 440 pixels; **Hide Details** hides technical text again.
Closing the window cancels before setup begins and is ignored after explicit installation
commitment. Late cancellation cannot turn a failed handoff or installation into a false
cancellation message. Failure exposes **Open Update & Repair**; successful installation
closes the progress window after restart.
Helper staging, trust, locks, and native installation contracts are in `docs/PACKAGING.md`.

The `Tools` menu exposes standalone utilities such as Image Resizer; these utilities may use
preprocessing services but must not silently mutate the active project.

## GUI Implementation Map

- Shared GUI components and reusable theme styles live in
  `src/fpvs_studio/gui/components.py`.
- Button-anchored dialog entrances use `open_dialog_from` in
  `src/fpvs_studio/gui/dialog_motion.py` and follow the shared motion preference.
- Welcome and Home use the shared `LaunchSurfaceFrame` helper for the full-window
  launch card, border styling, and first-paint background.
  Welcome places Open Project first, styles it as the primary teal action,
  and gives it initial focus/default Enter activation. Create, Import and Root Folder
  remain secondary; compact layouts preserve the same order.
- Shared Setup Wizard presentation components include the numbered sidebar,
  shared setup step surface, metric strips, and source cards used by compact guided
  pages.
- Raw color, spacing, width, and text-elision tokens live in
  `src/fpvs_studio/gui/design_system.py`; page modules should prefer component
  helpers instead of local stylesheets for shared UI concepts.
- Session structure widgets live in `src/fpvs_studio/gui/session_structure_page.py`.
- Fixation-task widgets live in `src/fpvs_studio/gui/fixation_settings_page.py`.
- `src/fpvs_studio/gui/session_pages.py` is a compatibility export facade for those
  session/fixation page classes.
- Guided setup composition lives in `src/fpvs_studio/gui/setup_wizard_page.py`; it
  uses existing document services and editor widgets rather than duplicating project
  state. The main window assembles the wizard before attaching it to the styled
  workflow stack, which takes ownership. The shared setup-theme helper skips unchanged
  stylesheets so parenting and palette events do not repeatedly restyle the entire
  wizard. Theme changes, all eleven pages, and existing navigation gates remain active.
- Main-window styles use the palette observer in `gui/components.py` and pass their
  fresh palette to an existing Setup page after handling `ApplicationPaletteChange`
  in `event()`; Qt does not route that application event through `changeEvent()`.
  The shared shell's header/footer styles also observe palette changes so heading
  text remains readable when the existing page changes mode.
  Switch dark/light/dark with an existing Setup window and Welcome open; the native
  Windows caption and buttons, menu, Home and Setup must agree on the current mode.
  Maximize and restore while checking. Registered shell/Welcome checks cover this
  transition; Windows 11 coverage reads the native caption's dark-mode state.
- Display and image-size settings editing lives in
  `src/fpvs_studio/gui/runtime_settings_page.py`; refresh/background controls stay
  separate from visual-angle geometry controls.
- Feature-sized GUI workflow reworks should create or update an execution plan in
  `docs/exec-plans/active/` before implementation.
- First-run, Welcome, and Settings root-folder onboarding lives in
  `src/fpvs_studio/gui/root_folder_setup_dialog.py`; the controller owns folder
  selection and settings persistence.
- App-level Settings preferences, including run export mode, live in
  `src/fpvs_studio/gui/settings_dialog.py`; the controller persists them with
  `QSettings` and injects runtime-only launch choices into the open document.
- Project management lives in `src/fpvs_studio/gui/manage_projects_dialog.py`; it uses
  shared component-layer cards, path labels, status badges, and button role helpers while
  leaving project discovery and deletion side effects in the controller.
- In-app update presentation lives in `src/fpvs_studio/gui/update_dialog.py` and calls
  `updates/helper_client.py` through workers. `gui/updater_window.py` owns standalone
  Update & Repair and managed install progress, reusing the existing component layer.
  `gui/maintenance_dialog.py` owns the three choices and their confirmation screens.
  `src/fpvs_studio/updater_main.py` selects review, standalone, backend pipe or apply mode.
  Protocol, staging, registered identity, package trust, and installation coordination
  stay in `updates/helper_*`; complete patch checks and file replacement remain in Inno.
- App-owned worker/cancellation lifetime lives in
  `src/fpvs_studio/gui/update_lifecycle.py`; `application.py` owns startup and the final
  asynchronous shutdown drain. These contain no cache-retention or installer-trust rules.
  This includes ordinary background/progress tasks and the persistent presentation
  thread. Closing or destroying a requester never destroys its running thread;
  late results for a destroyed requester or during shutdown are suppressed.
  Persistent presentation jobs route results, errors and completion by request identity;
  overlapping queued jobs cannot consume each other's outcome. Shutdown or requester
  destruction cancels queued work while the active callback retains its owner thread.
  Deferred launch after seed preparation checks that its project window remains visible
  and the application is not shutting down. Participant-history completion rechecks shutdown before
  showing confirmation or continuing a launch. Recovery discovery does not start new
  work while shutdown is draining existing workers.
  `thread_completion.py` uses a join monitor outside the GUI to wait for Qt's deferred
  deletion and native thread cleanup after `QThread.finished`. Only then are worker
  wrappers released and completion delivered. Presentation reuse remains unchanged;
  shutdown has no five-second cutoff and never abandons a running presentation.
  Studio and the standalone updater keep processing events through worker cleanup
  if a direct `QApplication.exit()` ends the initial event loop. Both return the
  original exit code.
- Startup offline cache-housekeeping and one-shot metadata-check orchestration live in
  `src/fpvs_studio/gui/controller.py`; housekeeping errors are nonfatal/logged, and the
  metadata check should stay silent unless a newer release is available.
- Standalone image resizing lives in `src/fpvs_studio/gui/image_resizer_page.py`; it uses
  the shared component layer and delegates batch work to preprocessing through Qt workers.
- Standalone equalization lives in `src/fpvs_studio/gui/image_equalizer_dialog.py` and
  `src/fpvs_studio/preprocessing/equalization.py`. MainWindow exposes the
  project-independent dialog. No image work occurs on the GUI thread.
- Bundle review and Welcome-hosted progress dialogs live in
  `src/fpvs_studio/gui/bundle_import_dialog.py`; shared embedded progress and persistent
  export-result pages live in `src/fpvs_studio/gui/processing_page.py`.

## GUI Theme and Components

Use `fpvs_studio.gui.components` as the public starting point for shared page shells,
section cards, status badges, path labels, action-button roles, and reusable stylesheet
helpers.

New GUI work should:

- import shared widgets such as `SectionCard`, `NonHomePageShell`, `StatusBadgeLabel`,
  and `PathValueLabel` from `gui.components`
- use role helpers such as `mark_primary_action`, `mark_secondary_action`, and
  `mark_launch_action` instead of setting shared button properties inline
- add reusable styling through a named helper in `gui.components`, not a page-local
  `setStyleSheet(...)`
- keep project, compiler, preprocessing, runtime, and engine behavior outside the
  component/theme layer

## Supported Authoring Tasks

The current GUI supports:

- creating a new project scaffold
- opening and editing an existing project
- importing a complete project from an `.fpvsbundle` file from Welcome, Home, or the
  File menu
- opening known or recent projects from `Open Project`
- managing known projects and moving project folders to the Recycle Bin after confirmation
- saving and reopening project state
- launching ready projects from Home without exposing setup tabs
- completing or revisiting project setup through the Setup Wizard
- configuring repeats per condition; condition order is randomized automatically for
  each launch and condition starts are fixed to `Press Space to begin`
- configuring display refresh rate and choosing a black or dark-gray presentation
  background
- configuring fixation settings, with the fixation accuracy task (Space within 1.0 s of
  each fixation color change) and participant tutorial enabled by default while remaining
  independently user-configurable
- configuring fixed or randomized fixation change counts per condition run. Compiled
  color changes are balanced across the full condition with seeded jitter and
  deterministic no-immediate-repeat behavior across consecutive compiled runs
- checking for app updates from `Help > Check for Updates`
- reviewing the active project's pooled fixation accuracy and reaction-time history from
  `View > Fixation Task Accuracy...` without modifying logs or scoring, with an optional
  Excel export written only to the user-selected destination
- opening demographics, condition fixation measures and original before/after task
  answers together through `View > Open Participant Results Workbook`
- adding, duplicating and editing ordinary conditions
- importing base and oddball image folders
- authoring base and oddball word lists for word-based conditions
- configuring inherited image/word presentation rules separately for Base and Oddball,
  including runtime transforms, word-size schedules, position/color, and native image
  geometry
- mixing image-based and word-based conditions in one session
- reviewing Target Stimulus Repeats and base/oddball repeat-balance warnings
- normalizing inconsistent condition image folders to project-local PNG copies
- using `Tools > Image Resizer` to create standalone FPVS-ready PNG copies
- using `Tools > Image Equalizer` in an open project to match grayscale
  images across multiple folders, cancel/retry safely and inspect saved matching reports
- materializing original, grayscale, rot180, and phase-scrambled variants
- validating and compiling the multi-condition session plan
- running the supported session launch path with fullscreen PsychoPy playback
  and manual inter-block continue screens

## Runtime Scope

The run page exposes `Launch Experiment`, with tooltip and status text that describe
fullscreen display verification and timing checks.

Current honest behavior:

- runtime launch uses normal session mode without restoring the retired runtime
  production/test Boolean gate
- launched PsychoPy playback uses the selected Windows/Mac monitor. The Windows picker
  remembers the last choice in the current Studio window. Mac retains its nonexclusive
  desktop-sized presentation adapter and Linux its existing primary/default policy
- selection appears with multiple independent displays or a missing prior Windows
  output. Fullscreen policy remains fixed
- if the project uses an intended display resolution, launched playback blocks before
  stimulus presentation when PsychoPy reports a different fullscreen resolution
- each condition waits for `Space` before playback starts
- non-final blocks show a separate `Press Space to continue` break screen
- PsychoPy remains behind the runtime and engine layers
- serial trigger model fields remain in backend contracts; Settings exposes the local
  BioSemi/Unicorn choice and UDP port while serial parameters remain project-owned
- GUI startup itself still does not initialize PsychoPy
- runtime launch settings keep presentation and timing-QC policies explicit
- Experiment Test Mode in source and installed builds on Windows and Linux composes those settings
  to disable serial and connected-refresh checks while preserving fullscreen playback,
  compilation, asset checks, timing QC, task flow, and exports; its per-launch selector
  defaults to all conditions and may instead compile one condition without changing its
  configured block count or pre/post tasks

## Fixation Accuracy Task

In **Setup → Fixation**, choose **Fixation cross** (the default), **Vertical bars**
(left and right), **Horizontal bars** (top and bottom), or **Screen border**.
Set the number of changes per condition, duration and minimum gap. Count a
simultaneous change once. A border always changes as one piece. Detection and
native masking keep their own fixation settings.

In **Setup → Fixation**, enable accuracy tracking and choose the response
key, time window, colors and thickness. Space and one second are the defaults.
For paired bars, use **Respond to** to choose the target.

| Choice | Press | Wait |
| --- | --- | --- |
| Both bars together | Both bars change on one frame | Just one changes |
| Exactly one bar | Either bar changes alone | Both change together |
| One or both bars | Any change | No change |

For selective rules, **Target share** sets the proportion of all changes that
require a response. With 10 changes and a 60% share, Studio schedules 6 targets
and 4 distractors. For each condition it rounds to the nearest whole number,
rounding halves up. Two or more changes always include both kinds. One change
is always a target. Zero changes schedules none. Check the resulting counts
and the **Press** and **Wait** examples. The preview enlarges thin edges for
legibility. Check the selected colors against the real display background.

Review the task and rule in **Review → Settings summary** before saving.
A response to a distractor is a false alarm. Withholding the response is a
correct rejection. Target accuracy is hits divided by targets. A participant
can hit every target and still have false alarms, so inspect both figures.

- The optional tutorial teaches the rule before the first condition.
- A round requires three correct attempts. Bar practice includes both single
  sides and a simultaneous change. A mistake repeats that example.
- After five mistakes Studio repeats the response instructions.
- after ten missed tutorial attempts, a researcher check screen can continue without
  tutorial completion or abort the launch; continuing records a session warning
- runtime shows a participant-facing end-of-condition feedback screen with:
  - accuracy percentage and hits/total
  - mean RT (ms, or N/A when no hits)
  - false alarms

This engagement task is orthogonal to FPVS stimulus timing and does not change
base/oddball scheduling.

## GUI Test Guidance

Add or update registered pytest-qt coverage for changed GUI behavior. Ordinary local
verification excludes registered Qt modules before import and runs backend, boundary,
lint, and compilation checks:

```powershell
./scripts/verify.ps1 -Scope gui -Tier focused
```

Do not set `QT_QPA_PLATFORM=offscreen`. Registered Qt tests run only through the optional
`full` tier with `FPVS_ALLOW_QT_TESTS=1`, explicit user approval, and a safe visible
environment. There is no GitHub test workflow to run them automatically.

For GUI coverage:

- register every Qt module in `tests/qt_test_files.txt`
- monkeypatch modal dialogs and runtime launch calls
- do not let tests open real `QFileDialog`, `QMessageBox`, or the PsychoPy runtime
- use `tests/gui/helpers.py` for project windows, compile-ready stimuli, fixation
  controls and fake runtime summaries
- show changed surfaces at their minimum/default size and cover realistic longest text
  plus important success, empty, busy, validation, and error states
- keep tests organized by focused workflow instead of reading broad files:
  `test_setup_wizard_shell.py` for shell/layout, `test_setup_project_details.py` for
  project details, `test_setup_conditions.py` for condition identity, per-condition
  image selection, instruction dialogs and the import/normalization handoff,
  `test_experiment_designer.py` for standalone visual editing, and
  `test_experiment_categories_gui.py` for category-specific controls,
  `test_setup_experiment_display.py` for timing/display, Session and image-size settings,
  `test_setup_review.py` for review/return behavior, `test_home_launch_surface.py`
  for Home, `test_run_page_launch.py` for launch wiring, and
  `test_image_resizer_page.py` for the utility page

Local handoff must document a visible manual smoke path for the changed workflow and
state whether registered Qt coverage was not run or ran in an explicitly approved
visible environment.

Run display calibration smoke checks in an approved visible session.

1. Open project bundle display review at `720x640` and `780x660`. Check that the
   width starts at the imported value, edit it, and select **Choose display** on
   Windows or **Detect Primary Display** on other platforms.
   Verify the edit persists and that the detected resolution and refresh text fit.
   Check the review message on a display with an unsupported refresh rate.
2. On macOS, open Test/Pilot display confirmation at `520x360` and `600x380`.
   Verify the width starts at the project value and the detected mode fits. Edit
   the width for the test and confirm that the saved project width is preserved.

3. On Windows with extended displays, choose a 100 Hz secondary alongside a
   240 Hz primary. Check the picker at `520x220` and `560x240`. Confirm the
   display number and rates, then use **Check refresh rate** and verify the
   measurement window and reported result. Confirm Image Size opens on the
   same output and matches its physical pixel size at mixed scaling.
4. From Home and Run, check that the chosen display remains selected.
   Cancel a change, disconnect the previous display between attempts and
   confirm that Continue requires a replacement. With a test project verify
   the preview, Qt participant pages and PsychoPy playback on the same output.
   Separately verify a normal launch with a matching target, then repeat with
   an incompatible project.
   The latter must stop before the first stimulus.

In a disposable Windows Preview installation, check **Settings > Advanced**
at `860x560` and `1000x680` and Maintenance at `580x390` and `660x430` in
light and dark themes. Open all three reviews, go back and cancel. Check the
original installer name, disk estimate and the settings reset warning. Test
the save cancellation and busy paths, then compare synthetic preferences and
project data before and after each operation. Verify both Start menu entries
and confirm the other installation is unchanged.

Updater visible/manual smoke (run only in an approved visible Windows session):

1. Open `Help > Check for Updates` and inspect the `600x270` minimum and `620x280`
   default sizes with long versions, a known or missing download size, and error
   details. Check that progress and actions stay in view, Tab reaches the enabled
   actions in order, the error tooltip exposes technical details, and **Release Notes**
   opens the release page. Check Welcome at 760×520 and 1120×720 in both themes.
   Simulate a failure, a successful retry and **Remind Me Later**. Reopen Studio,
   confirm the version is still visible, then check again from Diagnostics.
2. Using controlled offline callbacks (as in `tests/gui/test_update_dialog.py`), exercise
   current, newer/trusted, newer/missing-digest, busy, canceled, and failed states. A
   missing digest must disable **Update Now** while preserving the newer-version copy.
   Use synthetic byte counts beyond 2 GiB to check the percentage and moving highlight
   in both themes. Disable Windows animation effects and confirm the percentage still
   updates and work without a percentage shows a stationary segment.
3. Hold fake metadata/download/verification work open, then use Close, X, and Escape.
   Check that cancellation is visible, controls stay responsive, and the dialog closes
   only after worker completion. Repeat with application quit, last-window closure,
   parent destruction, and first-run root-picker cancellation. No running-thread warning
   or hidden updater job may remain; temporary root-picker transitions must not quit.
4. Stub installer launch and the project Save prompt. Click **Update Now** once.
   Verify a successful download continues only after its worker is cleaned up, without
   a second button or install confirmation. Confirm hashing and launching stay off the
   GUI thread, Save is called once, canceling Save retains the cached installer for
   the same-button retry, and an accepted fake handoff quits only after its worker
   finishes. Closing/disposal, shutdown, failure or cancellation must stop continuation.
5. With offline service callbacks, inspect **Update & Repair** at `600x300` and `620x320`.
   Check the separate repair lookup and combined Download and Install action, same-version
   full repair, unavailable metadata, package progress, and all button
   labels without clipping. Close before deferred startup and while work is pending.
6. Exercise the independent apply dialog at `480x140` and `560x160` with fake callbacks.
   Check the preparation heading, the change to **Installing version X** at commitment,
   and the solid installation bar. Simulate 99% and confirm 100% appears
   only on success. At `480x300` and `560x340`, check long failure details and the repair
   transition. Check cancellation before commitment.
   Simulate setup commitment before the GUI receives its phase signal, then cancel and
   return a failed setup result: it must show failure/repair and never claim cancellation
   before installation. Do not execute a real installer for this GUI check.

`tests/unit/test_update_dialog_jobs.py` covers combined-action sequencing with fake jobs
without importing Qt; the registered updater module covers visible states and geometry.
Source, lint and compilation checks do not validate real Qt event delivery or visible layout.
Actual installer/upgrade lifecycle checks remain separately documented in
`docs/PACKAGING.md`; this smoke must not launch a real installer or clean a real cache.
The completed independent-updater plan records verification performed and remaining installed
or clean-PC acceptance; implementing these surfaces does not establish those results.

## Action Discovery And Condition Search

Find Action is available from File > Find Action and `Ctrl+F`.
The native dialog searches action names, menu locations, shortcut
text and common terms such as recording, pilot, results and stimuli. Its Action,
Location and Shortcut columns disambiguate Import and Export commands. Up/Down moves
through available results while focus stays in search; Enter or Open invokes the
selected existing QAction once, and Escape cancels. Hidden actions are omitted;
disabled actions remain visible and cannot run. Empty searches provide a recovery
message. Intentionally elided rows retain complete text through tooltips and their
accessible text. Launch and publication stay on their dedicated surfaces.

Opening search does not construct Setup, compile a session or read project assets.
Dispatch uses the existing command handlers. Home navigation respects pending-edit
validation; Complete Setup retains Home's earliest-incomplete-step decision. Opening
Setup from search while already editing leaves the current step intact. Launch,
bundle transfer/result, stimulus processing and image-resizer work block the palette
with a nonmodal status message. The guard is checked again before dispatch.

The Conditions search field filters names and EEG trigger codes. Clear the field
with its native clear button to restore the full list.
Filtering preserves authored order and selected condition identity. A selected
nonmatching condition remains visible, with explicit match feedback, so the visible
editor never silently refers to a hidden row. Choosing a matching condition uses the
existing selection/commit path. Search itself does not flush or reload drafts;
ordinary editor focus-loss/debounce commits still apply. Full names and trigger codes
remain available in row tooltips and accessible text.

Visible acceptance (not run by safe local verification):

1. In both themes, inspect Home at `760x520` and `1120x720`, and Setup at `1120x820`.
   The saved state must leave the menu corner empty. Unsaved changes, Save blocked
   and Save failed must fit the menu chrome without colliding with menus; saving
   successfully must hide the indicator again. Inspect at 125/150% display scaling.
2. Open Find Action from the File menu and shortcut. Confirm there is no separate
   Find Action button or View-menu entry. Check its `600x400`
   minimum and `680x460` default. Search `import bundle`, `export bundle`, `recording`
   and an unmatched term; clear search, use arrows/Enter/Escape, and inspect the full
   tooltip for a long row. Verify Settings opens once and Cancel runs nothing.
3. With controlled synthetic callbacks, check unavailable commands and active launch,
   transfer and image work. These checks must not launch a real experiment or transfer.
   Verify an incomplete project still enters the earliest incomplete Setup step.
4. At `1120x820`, search six or more long-named image, word and AB conditions by
   partial name and trigger. Save an instruction edit or start a word draft, filter out its condition,
   clear, rename, add, duplicate and remove. Check retained selection, match feedback,
   keyboard focus, row tooltips and editor/list bounds. Scrollable condition lists
   remain intentional; the wizard itself must not require scrolling.

Registered coverage: `tests/gui/test_action_palette.py`,
`tests/gui/test_condition_search.py`, and the updated Conditions layout test.
Research and implementation rationale are recorded in the
[UI action-discovery plan](exec-plans/completed/ui-action-discovery.md).

## Setup Design And Manual Acceptance

The shared component owner supplies theme-aware form fields, keyboard focus states,
validation text, dialog headers, and button roles. Shared cards and fixation-editor
styles follow application palette changes in place. Settings hierarchy, theme behavior,
size budgets and acceptance are defined in
[Settings appearance and layout](#settings-appearance-and-layout).
Presentation (`900x600` minimum) and Participant Screens retain staged Apply/Cancel behavior.
Numeric fields omit step buttons. Native dropdowns and system file pickers remain available.

For an integrated smoke pass, first check that a new project cannot skip to Timing.
Open a prepared copy via Edit Setup. Use the sidebar and the Conditions action to
open the same participant sequence. Add text before the stream and multiple choice
after it, test answers and return to the sequence. Close an inner editor without
applying and check the parent draft. Apply to the working project, save at Review
and reopen to check both phases and their assignments. Repeat with a masking
choice, a linked memory activity and the attentional-blink recall editor. Check
that no test answers reach the results directory. The workspace tests compare
unchanged project bytes and a session compiled with a fixed seed.

### Review experiment flow

Review opens **Experiment flow**. Read each row left to right. Start shows the
effective tutorial setting and any session counting baseline. The center shows
the condition with its rate and duration when known. The surrounding screens
follow their presentation rules. A grouped screen opens a choice of pages.
Masking groups stay after ordinary conditions in a mixed project.

**Shuffle preview** tries another allowed example without choosing a participant
seed or changing saved order. Fixed sections stay put. Above 24 presentations,
Review groups repeats by condition, showing counts instead of a trial sequence.
The overview does not resolve a participant’s branch choices.

- Select a condition or tutorial to return to the relevant completed Setup step.
  Initial setup still validates each step on Next. Select an authored screen to
  open its position in Participant screens.
- Hover or focus an arrow beside an ordinary stream and press Enter or click.
  Choose a question type, instructions, study words, a break, a custom task or an
  activity. The side selects Before or After. Linked activities retain their own
  phase rules. Apply the child edits and the Participant screens draft.
- Right-click or use the keyboard context menu to see available actions. Confirm
  removal for the selected condition. Linked activities detach as a unit.
  Structured masking and protected tasks stay in their owning editors.
  Undo removal is available until another project change or save.

Settings summary lists Project, Conditions, Event Markers, Display, Image Size,
Timing, Session, Fixation and Tutorial. The tabs share the visit counts. Each Edit shortcut opens
a completed step on first use or the requested step in a saved study. **Back to
Review** applies valid edits and returns to the same tab. The footer keeps
**Return Home Without Saving**, **Back**, and **Save and Return Home**. A successful
save returns to Home and clears the unsaved indicator.
Home keeps the status bar hidden. Returning without saving explains that edits
remain in memory until the project closes.
Conditions places Base Images and Oddball Images folder buttons beside the highlighted
condition's fields. Edit Instructions opens its own Save/Cancel text dialog.
`ParticipantInstructionsDialog` has a `520x360` minimum and `640x460` default size,
shows the condition name and uses a plain text editor.
Next validates Conditions before the existing image-readiness and normalization
handoff. The [Attentional Blink designer](VISUAL_EXPERIMENT_DESIGNER.md)
resolves its draft before returning to Conditions. Next preserves saved settings.
Fixation shows the lowest recommended count limit and the condition that
sets it. Inspect individual limits in the condition list or tooltip.
Opening Setup, adjusting timing and saving from Review preserve the authored
schedule settings. Review shows the configured count or randomized range.
If a count exceeds the recommendation, **Use … per condition** applies the
suggested reduction to the active schedule only. A range reduced to one
number permits consecutive repeats. If the required changes cannot fit,
lengthen the stream or lower the count before running.

For a visible check, open the Navigation lab study at 60 Hz. Check that
Fixation still shows two changes for each 10-second stream and recommends
one. Leave the suggestion alone, save from Review and reopen. Confirm the
two changes remain. On a disposable copy, accept the suggestion and check
that Review and the reopened project show one change per condition.

For visible acceptance on Windows, walk all eleven steps at `1120x820` in both themes,
then repeat at the normal expanded size and available 125/150% scaling. Include long
condition names and source paths, image and word conditions, missing-field recovery,
verification busy/failure/verified states, and unequal condition durations. Inspect
default and one-character names, both image-folder pickers, import failure/retry,
and instruction Save/Cancel/clear at both dialog sizes. Use Next and Back, then jump
between steps in Edit Setup. Check that the connectors settle at the selected step
after rapid reversals and update instantly with the OS animation preference off.
Confirm saved AB settings are unchanged through all eleven steps. Inspect
Presentation and Participant Screens at their documented sizes; check keyboard
focus and popup controls. Save/reopen to verify persistence, and confirm Cancel leaves
staged dialogs unchanged. The implementation's registered Qt coverage is separate from
this manual review and is not run by ordinary local verification.


### Attentional Blink Pilot Study Mode

For an open AB study on Windows/Linux, Settings > General > Pilot mode for
Attentional Blink enables local pilots with participant number and the project's
demographics questionnaire. It defaults off, persists for this computer,
and takes precedence over Test Mode only in AB. Other categories retain Test Mode's
existing behavior. The participant dialog identifies a pilot without EEG hardware.
Repeat-visit rules still apply to entered participant numbers.

Pilot uses null triggers, skips Recording Reminder confirmation and connected-display
refresh/graphics verification, and preserves fullscreen playback and compiled timing.
T1/T2 accuracy includes pilots; Bursts over time marks them Pilot. Hover the participant
cell for standard demographics. Export Excel includes those fields and Pilot columns.
The project participant workbook includes the visit's full questionnaire answers.
Settings with Pilot and Library access shares the `860x560` minimum and `1000x680`
default sizes, with pilot controls on General and Library access on Workspace.

Recording persistence manual acceptance: open one Unicorn and one BioSemi project;
confirm Home and Run agree after switching and restarting. Change a device through
Settings, cancel a draft, and confirm Apply persists without saving unrelated pending
setup edits. Check Recording Setup at `700x640` and Settings in both themes.

### Presentation frequency acceptance

In an approved visible Windows session, open image and word projects at 1120x820
in both themes. In Timing, apply a shared frequency, decline and accept a
condition-specific override, then use the shared value again. Check inherited/custom
labels, long condition-name tooltips, keyboard focus, pending-draft navigation and
invalid-duration recovery. Verify that Conditions preserves the frequency, saved custom
rates survive reopen, and requested/realized rates remain distinguishable at 59.94 Hz.
Edit Oddball every directly in an image-only project and a word project; save/reopen
must retain the cadence without changing either condition's modality.
Registered Qt coverage is maintained separately from the default non-Qt checks.

### Specialized Paradigms

**Setup → Conditions → Specialized Paradigms** groups authoring tools. Opening
the menu never converts a study or switches its playback engine.

- **Attentional Blink (new experiment)…** starts a separate letter-stream study
  from an FPVS-Oddball window. The normal save prompt protects current edits.
  From Welcome, use **Create manually → Specialized Paradigms → Attentional Blink…**.
  In a native study, **Attentional Blink…** edits the stream and **Recall questions…**
  selects the first post-stream question for the chosen condition. Pilot Study Mode
  stays in Settings and accuracy stays in the study's data view.
- **Masking** opens Color, Faces or Number for an unassigned condition. On a
  configured condition, **Masking…** opens its existing activity settings, including
  any shared catch assignment. **Participant screens → Add activity → Masking**
  remains available. Both routes use the same draft. Applying defaults is a separate
  choice. See [Masking](MASKING.md) for timing, sources and marker settings.

#### Explicit detection

In an FPVS-Oddball project, open **Setup → Conditions** and choose
**Specialized Paradigms → Explicit detection…**. Add it on its own or
alongside ordinary conditions. Select the Base and Oddball image folders as usual.
Use **Trial design** to revise the recipe. Type or paste whole numbers directly
into the four fields. Clearing a field shows the allowed range and keeps the
unaffected preview available. Cancel leaves the project untouched.

The default plan contains 40 trials of nine images. In 20 trials, all images come
from Base. In the other 20, only image 5 comes from Oddball. The preview counts
340 base and 20 oddball presentations and one “Did you see fear?” question per trial.
Set **Total trials** and **Trials with oddball** independently. For example, seven
out of 31 leaves 24 all-base trials. Zero and all are valid. A count above the
total blocks saving until corrected. Opening an earlier percentage-based draft
converts it to a whole count without rounding. The question, images per trial
and one-based oddball position are editable.

**Image sequence** aligns both patterns on one axis beside **Trial design**.
The dot marks the oddball. Longer sequences show position ranges and counts
on either side of the oddball. Image shuffling and fixation sit below these
patterns. Invalid counts or positions show the allowed range in the affected
preview. Clearing the question keeps both diagrams visible.

**Image order** and **Trial order** apply to this condition independently.
New detection conditions start with **Pseudorandom — same for every participant**
on both. Session controls the ordinary conditions in a mixed project.

- **Pseudorandom** saves the pattern. **Shuffle again** replaces the saved
  trial pattern when you apply the changes. Cancelling restores the original.
- **Randomized — new for each participant** draws a fresh pattern at launch.
  The numbered grid shows an example. **New example** changes only this preview.
  A retry of the pending launch keeps the same draw.
- For images, **Sequential — filename or list order** plays each folder in
  filename order. Number files with leading zeroes to choose the order manually.
  Base and Oddball restart separately after the last file in each folder.
- For trials, **Manual — choose trials with an oddball** starts from the visible
  pattern. Select one filled and one outlined trial to swap their roles, even
  on different pages. Press Space on a focused trial for keyboard editing.
  Selecting the same trial again cancels the first selection. Reducing the
  count keeps the earliest selected trials. New targets fill from the end.

The grid reads left to right, then top to bottom. Filled numbers mark oddball
trials. Outlined numbers mark all-base trials. Use the arrows to review more
than 40 trials. Position changes move the dot between slots. Underlines briefly
mark trials that changed roles. A randomized trial order can change the combined
image sequence even if the two image pools each repeat their own order.

Fixation starts off for this condition.
Select one or more response methods. Y/N and mouse clicks start enabled. Gamepad
is optional. These preferences are saved with the recipe. Timing shows image
time only. Review shows one condition including all its trials. Save and reopen
the project on experimental (schema 1.18.0). The simplified Toolbox config
cannot represent this task. Studio skips that
handoff for the whole project, including any ordinary conditions in it.

Choose **EEG markers…** in the Detection editor to send a marker for every
image in that condition. Studio suggests unused codes for trial start, base
images, and the matched neutral image. The matched neutral image occupies the
oddball position in all-base trials. Oddball images use the project's shared
oddball code. When the oddball position is image 1, its oddball or matched-neutral
code also marks the trial start. Apply the marker map, apply the condition, then
save Setup. An unchecked map uses the condition start and oddballs.

On Windows, connect the controller before launch. In **Explicit
detection** under **Specialized Paradigms**, open **Yes / No buttons…**
and select the device. Press and release
the button for Yes, then a different button for No. Each indicator fills
halfway when assigned and fully when you repeat the press to verify it.
After verifying both, choose **Save buttons**. This enables Gamepad in the editor. Apply the
condition and save the project. **Clear buttons** removes the local pair.
Button assignments stay on this computer.
If the device is missing, reconnect it, choose **Refresh** and verify the
buttons. A project with Gamepad enabled requires that controller at preflight.
Before recording confirmation, **Check gamepad** asks for a fresh Yes,
release, No and release. Use **Assign buttons…** to fix a missing or
incorrect mapping. Cancel returns without starting playback. This check
covers Home, Run, test visits and recovery when the actual selection
includes a gamepad-enabled question. Continue can use its own button or
the keyboard. Enabling gamepad in a condition is a separate project choice
from assigning buttons in [Settings](#participant-navigation-and-practice).

After every trial, including the last, the question stays up until the
participant answers. Moving the pointer over a clickable answer outlines it.
It clears on exit and resets for each question. The outline gives no accuracy
feedback. Use a fresh press on an enabled method. Escape interrupts
the run. A disconnected controller stops collection. Completed answers remain
in the project under `logs/explicit_detection/`. Each run writes a response CSV,
including in Experiment Test Mode. Every-image marking adds a planned code
CSV beside it. See [trial results](RUNTIME_EXECUTION.md#explicit-detection)
for scoring and timing.

For a visible smoke check in both themes, open Setup at 1120×820. Check the editor
at 720×520 and 810×610. Open **EEG markers…** at 420×300 and 460×340.
Try an occupied code, apply an unused map, and reopen to check the values.
Try seven oddball trials out of 31. Shuffle, check the
seven filled numbers and confirm the order persists after saving and reopening.
Change the oddball position twice quickly. Check the final slot, reshuffle,
then switch pages while the comparison is visible. Repeat with Reduce motion
on. Raise the total to 43 and check the last three numbers on the second page.
Switch to Manual, swap two different roles across pages and check that the
count stays at seven. Switch to Randomized, try New example and confirm that
switching back to Manual restores the swap. In a detection-only study check
that Session points to Trial design. In a mixed study confirm that
the ordinary image order remains editable.
At 1,000 trials, check the final page, shuffle controls and the full prompt
on hover. Tab through settings, preview controls, prompt, answers and actions.
Check error contrast and the allowed ranges after reducing either total.
Cancel and reopen. Save a gamepad-only preference, reopen the project and duplicate
the condition. Add an ordinary condition. Check its cycles still work independently
and verify a missing controller blocks launch. With Gamepad off, run three
trials in Experiment Test Mode and check the CSV against the preview. See
`tests/gui/test_special_conditions.py` and `tests/unit/test_detection_playback.py`.

### Per-condition stream duration

Enter **Oddball cycles** for one presentation of an image or word condition.
**Duration** shows read-only seconds. The tooltip shows the resolved frame calculation.
**Presentations** repeats that entire stream with its own tasks. **Total** counts
stimulation only. Changing the frequency, cadence or display rate updates seconds.
The standard count is 146. Analysis cropping remains downstream.

Older seconds-based conditions and defaults convert in the editable copy when the
saved duration fits complete cycles at the selected refresh. Opening a project
leaves the file untouched. Select a refresh for **Set Hz** or choose an explicit
count for **Review**. No incompatible duration is silently rounded.

At minimum and default size in both themes, edit a count and change frequency.
Verify seconds and totals, apply, save and reopen. Check an unresolved study
at 59.94 Hz. In Display, choose a custom color, cancel a second choice
and confirm that fixation preview and Run retain the first color.

### Per-condition presentation counts

Timing places total Presentations beside each condition's frequency and
stream seconds. A count of three runs that stream three separate times, each with its
normal instructions, tasks and transitions. Per-row totals and the session estimate
report stimulation separately from participant-paced time. Apply timing validates the
whole draft; infeasible no-adjacent-repeat counts retain every saved value and explain
which count must be reduced or supplemented.

Ordinary FPVS hides the former global-repeat row. Session retains native AB's Bursts
per SOA and masking's group controls. Timing displays managed counts without unsupported
individual overrides. Existing global counts are preserved as fallback totals. A
single ordinary condition retains every requested presentation; pools with multiple
conditions still require enough presentations to separate identical conditions.

Visible acceptance: at 1120x820 in both themes, set A=3/B=2, confirm five separate
presentations and their stimulation totals, then reject A=3/B=1 without mutation.
With a single condition, apply four presentations and confirm Session reports four;
both a generated order and a saved order must retain every occurrence.
Check required focus, long condition-name tooltips, frequency confirmation alongside
count drafts, and masking/AB managed states.

### Mixed FPVS and masking setup

In experimental Studio, assign masking to selected conditions in **Participant
screens**. Choose ordinary stimuli in **Conditions** and native masking sources
in **Participant screens**. If a source is missing, Setup names the condition and
directs you to its editor.

In **Session**, set **Shared repeats** for the masking SOA passes and
any ordinary conditions without custom counts. Set ordinary **Presentations**
in **Timing** to override that shared value. Masking counts are read-only here.
Each enabled catch adds one presentation per variant. Session and Review show
the order and both totals, for example **3 FPVS then 1 masking**. The independent
reuse choices and saved-order editor are unavailable with masking.

For a short check, set shared repeats to one and use one condition each for
instructions, recognition, backward counting and Color masking. Save, reopen
and select all four in Experiment Test Mode. Check the baseline appears once,
the three ordinary conditions retain their own screens, and Color finishes the
visit with its questions and closing screen. See the
[mixed schedule](SESSION_PLAN.md#mixed-fpvs-and-masking-visits) and
[masking timing defaults](MASKING.md#authoring).

### Participant reuse choices and launch snapshots

Session has three independent choices: **Image / word display order**, **Condition
order**, and **Fixation cross color change timing**. Each offers **Randomized — new for each
participant** or **Pseudorandom — same for every participant**. **Image / word display
order** also offers **Sequential — filename or list order**. It follows the
[ordered pool rules](RUNSPEC.md#v1-scheduling-policy). Each field uses a compact semibold
field heading above its dropdown under the Session column heading; optional explanation stays in the tooltip and
accessible description. Condition-order actions sit in that section, with a concise
status shown only for a saved arrangement (in use or inactive). Numeric seeds and
launch seed values are not shown. Pseudorandom
reuses a stored random pattern for corresponding condition presentations while inputs
stay unchanged; different image pools, condition durations and repeat numbers retain
independently valid schedules. All choices preserve cadence and timing.

Visible acceptance at 1120x820 in both themes: select Sequential in Session,
check that Review shows the same policy, then save and reopen the project. The
registered `test_randomization_controls.py` covers selection, persistence and layout.

Fixation's **Number of color changes** control chooses **Same number per condition**
or **Vary within a range**. It controls counts, not participant timing reuse. Both count
choices obey Session's fixation timing policy: Pseudorandom reuses counts and onset times
for corresponding presentations with unchanged settings; Randomized resolves fresh
participant patterns. Changing counts, duration or gap does not change that policy or
its stored random patterns. The count control's tooltip points back to Session;
there is no second participant-reuse selector on Fixation. Minimum gap protects the
start and end of each condition as well as the interval between changes; 2000 ms
reserves the first two seconds. Seeded schedules retain these bounds.

Visible acceptance: in both themes at 1120x820, select each Session fixation policy,
visit Fixation and change between the two count choices, then return to Session.
Confirm its selection survives, all field labels fit, and save/reopen preserves both
choices. Registered coverage: `test_randomization_controls.py`; safe count/onset policy
coverage: `tests/unit/test_randomization.py`. Visible Qt execution remains opt-in.

The document resolves one launch snapshot after participant/visit confirmation, keeping
configured roots for pseudorandom categories and refreshing randomized categories.
Retries reuse that snapshot; completion or relevant author edits clear it. Existing
projects inherit their former overall choice without changing stored patterns merely
by opening Session. Home, Run and direct document launches share this lifecycle.
Frozen occurrence recovery replays the original plan; a current-setup replacement is
freshly compiled and labeled accordingly.

The panel applies to ordinary FPVS image/word streams. AB and masking retain their
existing group/task workflows. Legacy invalid stored patterns show an actionable
**Create new random patterns** repair. Visible acceptance at 1120x820 in both themes:
exercise each choice and mixed combinations, reopen, check heading hierarchy, tooltips,
saved/inactive arrangements and keyboard order. Retry failed edits and verify all
labels, controls, errors and Review fit without
scrolling. Registered Qt coverage remains opt-in.

### Choose and save condition order

**Edit condition order...** in Session is Setup's sole entry to the
**Pseudorandom Condition Order Editor**. Drag conditions within a block to arrange
them; Alt+Up/Down provides keyboard moves. Block headers are fixed and cannot be selected
or moved. **Generate new order** creates another candidate; **Save order** uses the
exact displayed block arrangement for every participant.

An accepted manual move selects the destination immediately. A brief inset outline
fades within 150 ms to help track the moved row. Both this editor and Demographics
use `gui/components.py::MoveFeedbackList`, which follows the system motion preference.
With motion disabled, the destination keeps its normal selection highlight. Verify
rapid moves, a rejected cross-block move, and a new selection in both themes at the
minimum and default sizes.

Repeated occurrences show chronological presentation numbers; long names remain
available by tooltip. Each block contains each condition with presentations remaining
once, and later blocks are labeled partial when totals differ. Cross-block/external
drops are rejected; generation, stale setup and dismissal guard all reorder paths.
The modal fits 700x520 minimum / 780x620 default in both themes.

New ordinary Studio GUI projects explicitly use randomized blocks. Existing projects
retain their pooled design until an editor block order is saved. Opening the editor
only creates a round-grouped draft; its Save consequence text makes conversion clear.
Saved counts must allow the existing no-adjacent rule across boundaries. Both generated
and saved block designs compile into actual SessionBlocks, without extra block-break
screens; per-condition occurrence seeds retain fixation/image timing. See
[SessionPlan](SESSION_PLAN.md#explicit-randomized-condition-blocks) for schema and legacy contracts.

Timing checks count feasibility separately from saved-order validity and has no order
editor shortcut. Order-only conflicts stay on Session, including persisted
orders invalidated by adding/removing conditions. The editor receives staged counts;
Save order validates and commits order plus timing/count edits atomically. Other timing
or count errors return to Timing with drafts retained. Back also retains timing drafts.

Generate new order previews a pseudorandom candidate. Manual moves retain a draft and report
adjacent duplicates in multi-condition pools or count mismatches. Save order persists the exact
choice and any combined timing/count draft through the existing atomic project save
path, selecting Pseudorandom for condition order while preserving the image/word and
fixation reuse choices and their configured roots.
Cancel, declined frequency confirmation, stale generation and write failure leave the
live project and previous project file unchanged. Randomized condition order retains
the saved arrangement inactive.
**Use automatic condition order** removes the saved list without changing reuse choices.

If counts or conditions invalidate a saved arrangement, open the editor and generate
or arrange a matching list; it can save matching count/order changes together. Studio
never silently inserts, drops or reshuffles presentations. The editor is 780x620,
minimum 700x520; the list intentionally scrolls. Registered coverage checks both
sizes/themes, the 1120x820 wizard with all three choices and saved/inactive orders,
keyboard moves, validation/retry, Save/reopen and fixed-vs-inactive behavior. Visible Qt checks remain
unperformed unless explicitly approved.
