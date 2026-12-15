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

Playback opens fullscreen on the selected participant display.

Use:

- `Space` to start each condition or continue after a block break
- `Space` for fixation accuracy responses when that task is enabled
- `Escape` only to abort a run when needed

If the participant tutorial is enabled, FPVS Studio shows a short fixation
practice before the first condition.

Studio follows the project's condition order settings. Participant screens
use generic condition numbers. The output files retain the condition names.

## Outputs

With full run exports enabled, each session has its own folder inside the project.
For participant `1`, the first two session folders are:

```text
runs\
  P1_session01\
  P1_session02\
```

Studio keeps project summaries in `logs` even when detailed exports are off.

- `participant_summary.xlsx` identifies visits by **PID** and **Session Number**.
- `session_condition_history.csv` records the same pair as `participant_number`
  and `participant_session_number`.
- `image_order.csv` compares FPVS image runs across visits, including tests.

### Check the image order

After an FPVS image session, choose **Diagnostics > Open Image Order CSV**.
Studio automatically updates one file, `logs/image_order.csv`, for the project.
This works in **Experiment Test Mode** and compact mode. You can leave detailed
timing and trigger exports off.

To check a repeatable order before a study, open **Display & Session**. Set
**Image / word display order** to **Pseudorandom — same for every participant**.
Under **Settings > General**, turn on **Enable experiment test mode**. Launch
the same condition twice without changing its images or timing. With
**Randomized**, differences between launches are expected.

Each row is one presentation of a condition. Read **comparison** first.

| Result | Meaning |
| --- | --- |
| REFERENCE | First complete run of that condition and repeat in this mode. |
| MATCH | Every image path and base or oddball role matches the reference in order. |
| DIFFERENT | Check `first_difference`, `reference_image` and `run_image`. Positions start at 1. |
| INCOMPLETE | Playback stopped, ended early or has no result. The run cannot verify a match. |

For example, compare `P0_session01` and `P0_session02` to check two Test Mode
visits. Studio compares the first presentation of a condition with the first
presentation on other visits, even if condition order changed. Test, pilot and
participant visits have separate references. To compare any two complete runs
directly, check whether their **order_group** numbers match within the file.
Scroll right to inspect `image_1`, `image_2` and the remaining planned images.

The report checks the recorded schedule and software completion. Use timing
records for dropped frames. If your spreadsheet app locks the CSV, close it
and open it again from Diagnostics. Studio merges any pending visits.
Keep the original CSV unchanged. If an edit prevents updates, restore the
original and reopen it from Diagnostics.
Older compact sessions without recorded image orders cannot be reconstructed.

### Group results

Use **File > Export > Group Summary...** to create a group workbook.

Keep the whole project folder, including `runs\` and `logs\`, when archiving or
transferring study data.
