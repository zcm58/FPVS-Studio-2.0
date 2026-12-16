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

### Check stimulation length and background

In **Timing**, enter **Oddball cycles** for one presentation. Studio calculates
**Duration** in seconds using the selected display rate. At 60 Hz, a 6 Hz
stream with an oddball every fifth image and 146 cycles takes about 121.67
seconds. **Presentations** repeats the entire condition. The total excludes
instructions, questions, lead-in and breaks.

When you open an older project, Studio converts compatible lengths to cycles
and keeps the original file until you save. If a row says **Set Hz**, select a
display rate. If it says **Review**, check the saved seconds before choosing
a whole number of cycles.

For image **Contrast Modulation**, choose a background in **Display & Session**.
Use **Custom…** for a specific RGB color. The image fades to that color every
cycle. Neutral gray preserves the original contrast behavior. Other backgrounds
can also change the average brightness or color during each cycle.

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
- `image_order.xlsx` compares FPVS image runs across visits, including tests.

### Check the image order

After an FPVS image session, choose **Diagnostics > Open Image Order Workbook**.
Studio updates one workbook, `logs/image_order.xlsx`, for the project.
This works in **Experiment Test Mode** and compact mode. You can leave detailed
timing and trigger exports off.

To check a repeatable order before a study, open **Display & Session**. Set
**Image / word display order** to **Pseudorandom — same for every participant**.
Under **Settings > General**, turn on **Enable experiment test mode**. Launch
the same condition twice without changing its images or timing. With
**Randomized**, differences between launches are expected.

Read down **Reference** to see the first complete run. Read across a row to
compare the same position in later runs. The header and reference stay in
view as you scroll. Studio highlights differences in bold on a peach background
and marks them with `!`. To see only the differences in one run, open that
column's filter and choose **Filter by Color** in Excel.

| Condition | Position | Type | Reference | Run 2 |
| --- | ---: | --- | --- | --- |
| Faces | 1 | Base | face03.png | face03.png |
| Faces | 2 | Base | face01.png | ! face02.png |
| Faces | 3 | Oddball | fear07.png | fear07.png |

- Each condition starts at position 1. **Repeat** appears when a condition
  has multiple presentations. Studio compares like repeats across launches,
  even if the conditions were shuffled. Run numbers count complete runs of
  that condition and repeat. A test can supply the reference.
- **Type** shows Base or Oddball. A change of type or a different folder with
  the same filename is marked in the affected cell. **! Missing** means a
  complete run was shorter than the reference.
- **Incomplete** columns show only the images reached before a stop. A partial
  image is labeled. Use timing records to investigate dropped frames.

Close the workbook without saving your filters or edits. To keep a filtered
view, save a copy. If the file was open during a run, close it and reopen it
from Diagnostics to include pending runs. If you changed the original, restore
it before retrying. Archive the entire project to keep the comparison history.
Studio leaves older CSVs in place and updates only the workbook.

### Group results

Use **File > Export > Group Summary...** to create a group workbook.

Keep the whole project folder, including `runs\` and `logs\`, when archiving or
transferring study data.
