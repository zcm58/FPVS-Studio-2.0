# Run a Session

Use a saved project to launch each participant session.

## Before the Participant Arrives

Confirm that:

- the intended project is open
- the lab monitor is connected and set to the expected refresh rate
- the display resolution matches the project display settings
- the selected EEG recording setup is ready for acquisition
- participant response devices are connected if fixation accuracy tracking is on
- the project is not stored in a synced folder such as OneDrive or Dropbox

### Choose the participant display

On Windows, use **Check refresh rate** in Setup to choose and measure the
participant monitor. With multiple displays, check the number, resolution and
refresh rate before you continue. Studio remembers the choice while the project
window stays open. Use the same screen for the full-screen Image Size preview.

A normal acquisition checks refresh once before stimulation. On Windows,
Test and Pilot skip the automatic measurement. Use the Setup check for those
modes. If a monitor is disconnected or its mode changes, confirm the display
again before continuing.

## Launch

### Recording Setup

In **Settings > Recording**, choose BioSemi ActiveTwo or ActiveThree,
Brain Products TriggerBox or TriggerBox Plus, Brain Products parallel output for
actiCHamp, or Unicorn Recorder UDP. Use **Apply to Project** to save the choice
for the open project. Projects without a saved recording configuration use the
computer default. Review the device shown on Home and Run before launching.

**Unicorn Recorder UDP sends real markers through the normal launch workflow.**
Select it under **Settings > Recording** and match its local UDP port to
Recorder, initially `1000`. Experiment Test Mode and Pilot Study Mode send no
markers, including with Unicorn selected.

After **Launch Experiment** and participant entry, Studio automatically checks that
Unicorn Recorder is open and writing a raw recording before opening presentation.
If it is closed or stopped, start recording in Recorder and launch again. This check
does not require a recording-confirmation checkbox. When it passes, Studio continues
to the experiment. Test/Pilot skips the Recorder check.

Use Unicorn Recorder on the same Windows computer:
real electrodes, raw BDF/BDF+ recording, and UDP input at `127.0.0.1` on the selected port
(initially `1000`). Recorder owns manual recording start/stop. Actual recorded markers
and timing must be checked before accepting study data. No SDK or additional purchase
is part of Studio's adapter. The
[vendor manual](https://github.com/unicorn-bi/Unicorn-Recorder-Hybrid-Black/blob/main/README.md)
describes Recorder setup. Recorder 1.24.02 retained all 426 synthetic test markers in
classic BDF and parallel CSV, including codes 1–255 and repeated codes. Full receiver,
BDF+/Toolbox and physical timing validation remain pending; this does not block launch.

### Start the session

1. Open FPVS Studio.
2. Choose **Open Project** and select the project.
3. Prepare the EEG recording. For Unicorn, start Recorder's raw recording before launching.
4. On Home, choose **Launch Experiment** and follow the recording and participant prompts.
5. Follow the fullscreen prompts.

The participant details prompt asks for:

- Participant Number
- Age
- Sex
- Handedness

Participant Number must use digits only, such as `0012`. If FPVS Studio finds a
previous session for that participant number, it checks whether the project allows
repeat visits. Keep the same number, including any leading zeros, at each visit.

## Returning Participants

For a study in which participants return more than once:

1. Open **Setup > Project**.
2. Enable **Allow repeat participant sessions** and save the project.
3. Launch the experiment with the participant's existing Participant Number.
4. Review the proposed session number and choose **Start Session 2** (or the next
   available number).

FPVS Studio assigns Session 1 to a participant's first visit and a separate number
to each later visit. These numeric labels distinguish visits without changing the
participant ID. If repeat sessions are disabled, an already-used participant number
is blocked until you correct the number or enable repeat sessions for the project.

Earlier session data stays in place. Aborted or interrupted sessions keep their
allocated number, so a later launch uses a new number. Canceling the repeat-session
confirmation does not start a session.

## During Playback

Playback opens fullscreen on the default display.

Use:

- `Space` to start each condition or continue after a block break
- `Space` for fixation accuracy responses when that task is enabled
- `Escape` only to abort a run when needed

If the participant tutorial is enabled, FPVS Studio shows a short fixation
practice before the first condition.

Condition order is randomized automatically for each launch. Participant screens
use generic condition numbers, while the real condition names are saved in the
run files.

## Outputs

With full run exports enabled, each session has its own folder inside the project.
For participant `1`, the first two session folders are:

```text
runs\
  P1_session01\
  P1_session02\
```

Project-level history and summaries are saved under:

```text
logs\
```

Useful summary files include:

- `logs\session_condition_history.csv`
- `logs\participant_summary.xlsx`
- `logs\participant_summary.csv`

The participant summary CSV and Excel workbook include both **PID** and
**Session Number**. Use the pair to identify a visit, for example PID `1`, Session
Number `2`. The condition history CSV records these as `participant_number` and
`participant_session_number` for new sessions. Compact export mode keeps the
project-level logs and summaries without creating detailed session folders.

### Check the image order

1. Open the project and choose **Diagnostics > Image Order...**.
2. Before the first visit you want to check, turn on **Save image order, timing
   and trigger CSVs for all projects**. This is the same preference as
   **Settings > General > Run exports**. New installations default to compact output.
3. After the session, return to **Diagnostics > Image Order...**. Select the
   participant's visit and choose **Open CSV**. **Open Folder** shows the other
   files saved for that visit.

The list puts the most recently modified file first. Check the folder name.
For example, participant 7's second visit uses `runs/P7_session02/image_order.csv`.
Only ordinary FPVS image streams generate this file. You can still open existing
files with saving turned off. Earlier compact sessions have no CSV to recover.

Filter by `run_id` to check a specific repeat. Read the rows in order to compare
base and oddball images with their planned frame numbers.

The frame status shows how much of each image's scheduled display interval the
engine completed. If a session stops early, look for partial or unreached images.
A missing run result leaves the completed frame count blank. Use the timing
records to investigate dropped frames. The order file cannot tell you what
physically appeared on the monitor.

You can also create a group-level workbook from the app with:

```text
File > Export > Group Summary...
```

Keep the whole project folder, including `runs\` and `logs\`, when archiving or
transferring study data.
