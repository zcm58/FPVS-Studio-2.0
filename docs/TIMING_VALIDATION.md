# Photodiode Test

Open **Diagnostics > Photodiode Test** from Welcome or a project.
For a first test, use a bench PC with **no participant**. Leave the
electrodes disconnected. Read the [adapter warning](#short-acquisition-protocol)
before connecting any detector. A digital detector can test timing. Measuring
the shape of a contrast ramp requires an analog light signal.

## First test on a Windows PC

1. In **Set up detector**, cover the marked spot. Start a short recording
   in the acquisition program, then click **Start 10-second check**.
2. Stop saving and close that file. Choose **Calibrate from file…** and
   select the check BDF or synchronized sample CSV. Resolve any signal
   warning. Click **Next** to select the recommended oddball test.
3. Leave **Practice** selected. Start a **new** recording. If you use
   Recording Companion, select that file there. Check **Send real markers
   with the configured recorder**. From Welcome, choose your BioSemi port
   if prompted. Check the port and display in **Review run…**. Without
   the check mark you get software timing only.
4. After playback, stop saving and close the timed recording. In **Results**,
   check the filename or browse to the timed file. Click **Analyze**.
   For the standard oddball pattern, look for 12 oddball pairs, one
   condition-start code, 24 matched light transitions and no extra
   transitions. Investigate gaps, code differences or missing intervals.
   The condition start has no light pulse by default.
5. Use **Validation** to repeat with 120 oddballs. Inspect the delay, its
   variability and the event counts. **Open report** shows the details.
   **Export PDF** creates a separate shareable folder. Review all files
   before sharing. Studio does not set a universal passing threshold.

Both presets use generated images with a sinusoidal contrast envelope,
a target of six images per second, four base images then one oddball, start
code 1 and oddball code 55. Practice targets 10 seconds. Validation targets
100 seconds. Allow additional time for preparation, warm-up and lead-in.
Use the saved frame plan for actual cadence on each display. Generated
inputs are temporary. No study, participant visit or stimulus folders
are needed. To exercise the images and settings in a saved ordinary FPVS
project, choose **My saved experiment** instead.

## Detector setup

1. Confirm the display and position. Studio starts with the primary display
   and an 80 × 80 pixel patch centered on its right edge. Place the sensor
   where the diagram shows the outline. The outline and cross only appear in
   the diagram.
2. Choose **Start 10-second check**. The patch holds black for two seconds,
   white for two seconds, then alternates every second for six seconds.
   Check levels, polarity and threshold on your detector or recorder. Esc
   stops the check. **Repeat 10-second check** runs it again.
3. For individual checks, open **Advanced settings** and change **Signal**
   to **Steady black**, **Steady white** or **Slow alternation**. You can also
   change the inset, dimensions or black and white levels (0–255).
   **Reset patch** restores the defaults including the automatic signal.

Calibration recognizes one complete automatic sequence in a finalized
recording of up to two minutes. Use a short steady margin at both ends.
It looks for a unique match on Status inputs 9–16 or labeled analog sensors
and reports polarity. For a specific analog input, enter its BDF label under
**Advanced settings**. Enter **Status** to check digital inputs alone.
An analog match supplies the dark and bright reference levels and cutoff
in recorded units. A digital match cannot set the physical comparator
threshold. If the signal stays flat or changes too often, check the wiring,
detector placement, room light and comparator setting before repeating.
Keep the channel, gain, levels and placement unchanged. A failed calibration
clears the prior choice. Settings apply to this wizard session only.

The desktop preview uses Qt on a gray background. It sends no triggers and
measures neither detector output nor refresh timing. On Windows, **Choose in
PsychoPy…** in the display list uses Studio's native monitor picker to check
the stimulus renderer. Its diagram is illustrative. Check the patch footprint
at the selected display scaling before use.

## Timed Windows playback

1. From the branch checkout, run **Setup Windows.cmd**, then `fpvs-studio`
   in its activated PowerShell window. See [Windows source setup](ENVIRONMENT.md#windows-source-setup).
   Open the wizard. Use fullscreen PsychoPy, refresh verification
   and black patch warm-up. The timed path rejects clipping or overlap with
   prepared image and fixation bounds.
2. In **Run test**, choose a pattern. **Next** suggests oddball onset. Open **Pulse
   settings** to change the pulse length or oddball options. For a software
   check, leave **Send real markers with the configured recorder** unchecked
   and choose **Review run…**. This applies Test Mode for one launch without
   changing saved settings. Test and Pilot modes hide the hardware option.
3. Optionally use **Add equipment notes** to record monitor, connection, GPU,
   variable refresh, threshold and sampling settings. Omit names and participant
   details. Free text stays in the local sidecar.
4. To collect a recording, first configure hardware under **Settings > Recording**.
   Start the independent recording, explicitly opt in to real markers and choose
   **Review run…**. Check the selected display, refresh, pattern, device, port
   and **Real markers ON/OFF**. Cancel on any discrepancy. Complete the applicable
   recorder and companion checks. Wait for a dark return and trigger reset
   before stopping the recording.
5. Review consumes the pattern and hardware opt-in even after cancellation or
   failure. After a saved run, **Results** opens with the folder
   selected. Check the completion status, then choose **Open report** for
   software timing or add the recording. Interrupted runs are incomplete.

Windows playback uses the existing Studio routes for BioSemi ActiveTwo/2.5
and ActiveThree, Unicorn UDP, Brain Products TriggerBox and parallel output,
EGI DIN and ANT eego mylab TTL. A selected transport does not imply a
particular detector input or recording format. Direct BDF analysis requires
BioSemi Status. For other systems, export synchronized samples as CSV.
Inspect the laboratory's actual wiring, thresholds, recorder and saved file.

| Pattern | Command on stimulation frames | Interpretation |
| --- | --- | --- |
| Oddball onset | Two white frames by default at each compiled oddball onset | Uses that frame's actual code, commonly 55. Include condition start only with a unique frame-zero mapping. |
| Every stimulus onset | Pulse at each compiled image onset, including base images | Inspect optical cadence. Only uniquely mapped commands qualify for trigger delay. |
| Frame alternation | White on frame 0, black on frame 1, then alternate | Inspect both edge polarities and intervals. No per-frame trigger is sent. |
| Contrast waveform | Grayscale patch follows the compiled sinusoidal contrast on each frame | Use an analog channel and one unique received condition start. |

Pulse width is in frames. Pulses need a distinct return to baseline. **Dark
pulse on light** is available for oddballs without a condition-start pulse,
since a dark start at frame zero would blend into the black lead-in. Detector
electrical polarity is an independent analysis option. The timing pulses stay opaque
through ramps. The patch shares the original flip and uses black during
warm-up, lead-in and offset. Physically measured transitions depend on the
panel, scan position and detector. They cannot establish when a modulated
image becomes perceptible. No extra markers are added to the compiled protocol.

## Short acquisition protocol

**No human participants. Verify the external adapter before connection.**
BioSemi's [standard USB trigger cable](https://www.biosemi.com/faq/USB%20Trigger%20interface%20cable.htm)
drives inputs 1–8 and grounds pins 9–16, including pin 11. The proposed
external adapter must isolate cable pin 11 from receiver input 11. Have a
qualified operator verify the isolation, electrical compatibility and receiver
assignment before use. Software cannot enable a grounded line. Review
[BioSemi trigger inputs](https://www.biosemi.com/faq/trigger_signals.htm)
including the function keys sharing those inputs. Keep F3 inactive.

1. For each PC, monitor, connection, display mode and driver configuration,
   record Studio version/commit, requested and measured refresh, GPU and VRR,
   detector placement, threshold and acquisition rate. Keep the same equipment,
   settings and protocol across repeats. Document any differences.
2. Collect an unmodified baseline with normal playback, no timing action and
   no optical patch in a separate disposable project. Retain detailed logs.
   Match the intended recording configuration when comparing overhead and
   report any Test Mode baseline separately. Use no study visit or person.
3. Repeat black/white/slow preflight. Verify stable levels and clean transitions.
   Save a short test BDF. Inspect raw Status to confirm one entry per expected
   code, the mapped condition start, oddball codes, input 11 high in darkness
   and low in light for the default detector. Check that optical changes
   during a held trigger leave its code unchanged. Resolve any stuck line,
   clipping, polarity issue or unexplained code before collecting repeats.
4. Collect **three Oddball onset** and **three Frame alternation** runs per
   configuration, recording each selection and any interruptions. Every
   stimulus onset is an optional additional cadence check. Prefer one finalized
   BDF per run. For shared files retain disjoint sample ranges with a short
   stable baseline on both sides, excluding detector setup and other runs.
5. At exactly 6 Hz and every fifth image, 120 cycles mean 600 images,
   120 oddballs and 100 s of stimulation. At 120 Hz this gives 12,000 frames.
   Verify the actual frame and image counts, any optional condition pulse,
   compiled and received code sequences, matched light counts and coverage for
   each repeat. Use the compiled schedule for rounded cadence. Report each
   configuration and its anomalies, including incomplete repeats.

## Offline analysis

In **Photodiode Test > Results**, select the folder containing
`timing.json`, or a detailed session or single-run export for a software
audit. The latest bench folder is prefilled in this Studio window. Leave
**Recording** blank for software only. Otherwise choose a finalized BDF,
sample CSV or JSON mapping. For a shared file, expand **Advanced settings**.
Provide the exact **Run ID**, **First sample** and **Stop (exclusive)**. Use
zero-based sample numbers and check polarity. Review any retained overrides
when switching inputs. **Save under** sets a separate output parent.
Click **Analyze**, then **Open report** or **Show folder**. To repeat with
the same inputs, select **Analyze again** under **Advanced settings**.
Repeating the analysis creates a new numbered directory.

**Recording Companion** supplies a filename. Studio looks only for a
recent matching file in the configured shared folder or a folder you choose
under **Advanced settings > Recording folder…**. The acquisition file must
be accessible to Studio. An IP address alone does not transfer it. Check
the selection and stop recording before clicking **Analyze**. Browse
manually if the file is still growing or appears on a different share.

In the activated Studio environment, the same analysis is available from
PowerShell. Substitute your paths, IDs and measured boundaries in these examples.

```powershell
$bench = 'D:\Bench\session-A'
python -m fpvs_studio.tools.timing_analysis $bench
python -m fpvs_studio.tools.timing_analysis 'D:\Archive\detail' --output 'D:\Reports\baseline'
python -m fpvs_studio.tools.timing_analysis $bench --run-id run-001-faces --bdf 'D:\BDF\A.bdf' --start-sample 4096 --stop-sample 215040 --code 55 --window-ms 100
python -m fpvs_studio.tools.timing_analysis $bench --mapping 'D:\BDF\runs.json' --threshold 1.5
python -m fpvs_studio.tools.timing_analysis $bench --recording 'D:\Bench\sensor.csv' --detector-threshold 1.65 --active-high
```

Example `runs.json` for two bounded selections in one file. Paths are relative
to the mapping file or absolute. Use the IDs in your own sidecar. Select one
file/range per run. Do not combine a mapping with single-selection arguments.

```json
{
  "run-001-faces": {"bdf": "A.bdf", "start_sample": 4096, "stop_sample": 215040},
  "run-002-faces": {"bdf": "A.bdf", "start_sample": 220160, "stop_sample": 431104}
}
```

The mapping accepts either `recording` for a BDF or CSV, or the existing
`bdf` field. Use only one field per run. CLI `--recording` and `--bdf` are
aliases.

### CSV for other recorders

Use UTF-8 comma-separated values with one row per saved sample and a header
from the table below. Use consecutive sample indices starting at zero and
repeat the positive sample rate in Hz on each row. Preserve the original
sample grid and a stable baseline on both sides. Do not use PC timestamps,
an event-only list or separately clocked recordings.

| Header | Signal convention |
| --- | --- |
| `sample,hz,code,light` | Decoded integer trigger value and logical light state, 0 dark or 1 bright. Polarity is already resolved. |
| `sample,hz,code,detector` | Decoded integer code and raw numeric sensor reading. Enter a calibrated **Analog cutoff** in the same units. Active-low means light at or below the cutoff. Active-high means at or above it. |
| `sample,hz,status` | Packed unsigned status word. Choose disjoint masks and one detector bit. Decimal and 0x hexadecimal words are supported. |

Use zero for idle trigger samples and preserve held codes. Leave masks at
their default for decoded columns. The CLI threshold above is illustrative.
Calibrate it with your own dark and bright readings. A threshold crossing is
a detection event and may include noise. Inspect chatter and missed edges.

### Direct BioSemi input

The built-in reader needs no additional BDF package. It reads one raw
[BioSemi Status channel](https://www.biosemi.com/faq/file_format.htm) from
continuous 24BIT or BDF+C files and derives its saved Hz from the record layout.
It rejects discontinuous BDF+D, incomplete records and conflicting selections.
Continuity within a structurally valid file remains an assumption. For
analog input, add the BDF channel label under **Advanced settings** or
use `--channel Erg1`. Studio applies the saved physical scaling of that
channel and requires the same sample grid as Status. Calibrate first or
set `--detector-threshold` for pulse timing. No filtering or resampling is
applied. The **BioSemi · Input 11** preset restores digital defaults.
A single whole-file selection requires an unambiguous recording. Inspect warnings about boundary
states, code order, missing transitions and the alignment reference.

- Default code is `status & 0x00FF`. An entry is counted on change into a
  nonzero code, including a change from another nonzero code. Holding a code
  while the detector changes does not create another trigger.
- Input 11 is `status & 0x0400`. A high-to-low electrical transition is a
  rising light edge by default. The initial sample only establishes state.
  Override with `--code-mask`, `--detector-mask` and `--active-high` as
  appropriate. The single detector bit must be separate from the code mask.
  Repeat `--code` to restrict matching to selected compiled codes.
- Association is ordered and one-to-one. The default symmetric window is the
  smaller of 100 ms and 49% of the applicable planned spacing. Pulses use
  like-polarity spacing. Nearby received codes can narrow the window further.
  An explicit radius must be below half the spacing. Review excluded, extra
  and ambiguous observations in the event CSV. Alternation uses both edges,
  with ordered correspondence for a complete clean train. Check raw gaps
  even when phase alignment is uncertain.

## Contrast waveform

Use the same analog detector channel and gain for the level check and timed
recording. A digital thresholded signal loses the ramp shape. Choose
**Contrast waveform** and record the entire run with real triggers.
For CSV, export the raw detector samples in the `detector` column.
For command-line analysis, add `--dark-level` and `--white-level`
from the independent level check and confirm polarity.

- Compare the planned and recorded trace, spectrum, fundamental frequency
  and harmonic amplitudes. The plan uses the compiled frames per image
  and the measured refresh. A delay is positive when the light lags.
  Phase wraps at half a cycle and cannot determine whole-cycle delays.
- Depth compares the robust detector span to the dark-to-white calibration
  span. It is unavailable without both reference levels. The 10–90% rise and
  fall times describe the contrast cycle. They do not measure pixel step
  response or absolute luminance.
- Trace error includes the delay. Ramp error compares the average cycles
  after phase alignment. Both use normalized signals. Distortion includes
  the display, sensor and acquisition chain. The patch measures a small
  region of the display. Check the actual stimulus separately.

## Comparisons and export

The GUI compares completed recorded standard tests of the same duration
and patch configuration. To compare a different computer, add its
`summary.json` under **Advanced settings > Compare other runs…** before
analysis, or repeat `--compare` in the command line. Reanalyzing one
acquisition counts once. Repeat statistics keep different workstations
and equipment settings separate and omit flagged runs. Review those runs
individually, including interruptions and missing signals.

Studio retains up to 100 summary observations, a random station identifier
and the last unflagged recorded full-test configuration in the local
application data folder under `timing-validation`. Changes in available
monitor, graphics adapter, driver, OS or refresh settings prompt another
check. Missing hardware details remain unknown. No raw EEG is kept in the
comparison history.

**Export PDF** saves a new `Validation` folder beside the HTML report.
It contains a PDF, event and interval CSVs, and the analysis summary.
Analog waveform exports also include plotted trace and spectrum samples.
Only completed hardware recordings contribute to the draft `Methods.txt`.
Check the measurements, settings and any flags before using this text.
Synthetic and software-only reports remain labeled throughout.

## Evidence and interpretation

Bench outputs live in
`<FPVS Studio Root>/.fpvs-studio/timing-validation/<UTC>-<unique>/`.
Retain the whole folder and the original recording separately. A failed or cancelled
session can contain only a partial plan or partial evidence.

| Path | Contents |
| --- | --- |
| `timing.json` | Versioned `fpvs-timing/1` sidecar, acquisition state, machine and display settings, geometry, run counts, warnings, notes and frame plan hashes |
| `plan-NNN.csv` | Zero-based commanded frames, image indices, levels, edge IDs, mapping status, codes and requested time |
| `detail/` | Detailed Studio session and run data, including flip intervals and host trigger records |
| `analysis/report.html` | Offline tables and plots for coverage, delays, elapsed errors, intervals and anomalies |
| `analysis/summary.json` | `fpvs-timing-analysis/1` statistics, configuration, source hashes where available and assumptions |
| `analysis/events.csv` | Compiled events, PC callbacks and write status, planned edges, recording samples, signed errors and exclusions |
| `analysis/intervals.csv` | Flip and optical intervals, units, thresholds, flags and available agreement |

The software audit uses one export level, preferring session records over
per-run copies. It can read unambiguous ordinary detailed logs without a
sidecar. Old logs and Test/Pilot runs cannot establish receiver timing.
Reports omit equipment free text and participant fields. Use neutral run IDs.
A command, a flip, a host write, a received code and detected light are
different observations. A recorded-hardware label identifies the selected
data source only. No report certifies hardware or scores a pass/fail.

- **Software.** Use the native expected interval T, falling back to inverse
  requested refresh. Count each stimulation flip through the next flip,
  including the last image to offset. Exclude warm-up and lead-in. Coverage
  is valid intervals divided by planned frames. Long fraction is intervals
  strictly above the diagnostic threshold (default 1.5T) divided by valid
  intervals. Native Studio flags remain separate. Sum
  `max(0, round(interval / T) - 1)` over flagged intervals, nearest integer
  with ties to even. Missing observations are unavailable. At 120 Hz a 25 ms
  interval is one long interval and two estimated missed opportunities.
- **Relative timing.** Signed milliseconds equal
  `1000 × (optical_sample − trigger_sample) / saved_Hz`. Positive means
  later detected light. Sample resolution is `1000 / saved_Hz` ms.
  Compare n, mean, median, sample SD (undefined for n < 2), range and
  interpolated 5th/95th percentiles. SD includes the complete measurement
  chain. It cannot isolate USB jitter. PC timestamps stay on their own clock.
- **Phase.** Compare optical elapsed time since the first matched edge with
  elapsed planned frames divided by measured refresh. Prefer independent
  preflight Hz. A run estimate can absorb stalls or drift. The reference
  removes constant offset and is excluded from statistics. Report absolute
  errors, their maximum and the last signed error as drift without detrending.
  Requested cadence errors use requested image onset times separately.
- **Gaps.** Review rising and falling intervals separately. Compare optical
  gaps with software flags only where endpoints align and flip coverage is
  complete. Inspect chatter, missed or extra edges and unscored intervals.
  Sparse pulses, parity alone and incomplete data cannot establish the loss
  of an individual displayed frame.

## Synthetic examples

Open the [oddball report](examples/timing/oddball/report.html) and
[alternation report](examples/timing/alternation/report.html) locally.
The first uses delays of 8, 10 and 12 samples at 2,048 Hz. Mean delay is
4.8828125 ms and sample SD is 0.9765625 ms. The second omits two light
transitions near a 25 ms flip interval. Co-occurrence alone cannot identify
the cause. Regenerate both in a new folder from the repository root with
`python -m tests.unit.timing_examples D:\Reports\synthetic` in a Studio
development environment with pytest. No display or trigger device is needed.
