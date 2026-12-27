# Timing validation on a Windows bench

Use a dedicated bench project with ordinary FPVS Oddball images and no participant.
This feature measures the command schedule, PC flip intervals and, when supplied,
a digital detector and trigger recorded on the same BioSemi clock. The examples
below are synthetic. Physical timing, adapter operation and Windows installation
still require measurements on the target setup.

## Launch and detector setup

1. Check out the feature branch. On Windows run **Setup Windows.cmd** from the
   repository root, then `fpvs-studio` in the activated PowerShell window.
   See [Windows source setup](ENVIRONMENT.md#windows-source-setup). Open a
   saved bench copy of the ordinary image experiment. Keep the study unchanged.
   Use fullscreen PsychoPy, refresh verification and black patch warm-up.
2. For a dry run enable **Experiment Test Mode**. Open **Diagnostics > Timing
   validation (bench only)…**. Each request starts **Off**. The preview works
   while Off, without acquiring a recording device. Choose the presentation
   display and use **Preview…** with **Steady black**, **Steady white**, then
   **Slow alternation**. Each lasts ten seconds or until Esc. Use these to
   position the detector and check levels and polarity.
3. Start with 80 × 80 actual framebuffer pixels at the right edge, zero inset,
   vertically centered at stimulus height. Adjust width, height, edge, inward
   inset and black/white levels (0–255) if needed. Check the selected display
   at its actual Windows scaling. The timed path checks geometry against the
   drawable area, viewport and stimulus. Resolve clipping or overlap before use.
4. Choose a pattern. Enter equipment details only in **Equipment notes
   (optional)**. Record monitor, connection, GPU, variable refresh state,
   threshold and BDF sampling settings. Keep identifiers out of run IDs and
   notes. Notes stay in the local sidecar.
5. Choose **Review launch…**, select the display and check the refresh prompt.
   Read the device, port, pattern, display and **Real markers ON/OFF** warning.
   Cancel if any differs from the intended configuration. Test and Pilot use
   the null backend. For a staffed recording select BioSemi ActiveTwo/2.5
   serial in Studio, verify the port, start the independent BDF recording
   before playback and complete Studio's recording confirmation. Wait for the
   dark return and trigger reset before stopping the BDF.
6. The request is consumed even on cancellation or failure. The completion
   dialog shows the output folder. Review the acquisition state and automatic
   software report before interpreting timing. Always repeat the review for
   another bench session.

| Pattern | Command on stimulation frames | Interpretation |
| --- | --- | --- |
| Oddball onset | Two white frames by default at each compiled oddball onset | Uses that frame's actual code, commonly 55. Include condition start only with a unique frame-zero mapping. |
| Every stimulus onset | Pulse at each compiled image onset, including base images | Inspect optical cadence. Only uniquely mapped commands qualify for trigger delay. |
| Frame alternation | White on frame 0, black on frame 1, then alternate | Inspect both edge polarities and intervals. No per-frame trigger is sent. |

Pulse width is in frames. Pulses need a distinct return to baseline. **Dark
pulse on light** is available for oddballs without a condition-start pulse,
since a dark start at frame zero would blend into the black lead-in. Detector
electrical polarity is an independent analysis option. The patch is opaque
through ramps, shares the original flip after fixation and uses black during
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

Use **Diagnostics > Analyze timing…**. Select the folder containing
`timing.json`, or a detailed session or single-run export for a software
audit. The last bench folder is prefilled within the same window. Leave
**BDF or mapping** blank for software only. Otherwise choose a finalized BDF
and, for a multi-run session, its exact **Run ID**, or select a JSON mapping.
Set **First sample** and **Stop (exclusive)** using zero-based Status samples.
Use **Active-low detector** for the planned adapter. Choose **Save under**
to select a separate output parent, then **Analyze > Show report folder**.
Open `report.html` locally. A repeated analysis gets a new numbered folder.

In the activated Studio environment, the same analysis is available from
PowerShell. Substitute your paths, IDs and measured boundaries in these examples.

```powershell
$bench = 'D:\Bench\session-A'
python -m fpvs_studio.tools.timing_analysis $bench
python -m fpvs_studio.tools.timing_analysis 'D:\Archive\detail' --output 'D:\Reports\baseline'
python -m fpvs_studio.tools.timing_analysis $bench --run-id run-001-faces --bdf 'D:\BDF\A.bdf' --start-sample 4096 --stop-sample 215040 --code 55 --window-ms 100
python -m fpvs_studio.tools.timing_analysis $bench --mapping 'D:\BDF\runs.json' --threshold 1.5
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

The built-in reader needs no additional BDF package. It reads one raw
[BioSemi Status channel](https://www.biosemi.com/faq/file_format.htm) from
continuous 24BIT or BDF+C files and derives its saved Hz from the record layout.
It rejects discontinuous BDF+D, incomplete records and conflicting selections.
Continuity within a structurally valid file remains an assumption. No analog
ERGO, calibration, EEG filtering or resampling is used. A single whole-file
selection requires an unambiguous recording. Inspect warnings about boundary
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

## Evidence and interpretation

Bench outputs live in
`<FPVS Studio Root>/.fpvs-studio/timing-validation/<UTC>-<unique>/`.
Retain the whole folder and original BDF separately. A failed or cancelled
session can contain only a partial plan or partial evidence.

| Path | Contents |
| --- | --- |
| `timing.json` | Versioned `fpvs-timing/1` sidecar, acquisition state, machine and display settings, geometry, run counts, warnings, notes and frame plan hashes |
| `plan-NNN.csv` | Zero-based commanded frames, image indices, levels, edge IDs, mapping status, codes and requested time |
| `detail/` | Detailed Studio session and run data, including flip intervals and host trigger records |
| `analysis/report.html` | Offline tables and plots for coverage, delays, elapsed errors, intervals and anomalies |
| `analysis/summary.json` | `fpvs-timing-analysis/1` statistics, configuration, source hashes where available and assumptions |
| `analysis/events.csv` | Compiled events, PC callbacks and write status, planned edges, BDF samples, signed errors and exclusions |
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
  `1000 × (optical_sample − trigger_sample) / Status_Hz`. Positive means
  later detected light. Sample resolution is `1000 / Status_Hz` ms.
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
