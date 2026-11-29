# Side-by-Side Frequency Tagging

Status: Planned

Date: 2026-11-27

## Goal and scope

Let researchers present two image streams side by side on one display, each
with its own frequency and image order. The reference experiment presented
faces and houses at 6 Hz and 7.5 Hz on a 60 Hz display and counterbalanced both
rate and side across four sequences. Use that design as an acceptance example,
with synthetic image sets. [Van den Broeck et al., visual paradigm](https://doi.org/10.1186/s13229-025-00672-2)

The first scope is two base-only image streams with sinusoidal contrast on one
monitor. The streams start together and each runs on its own cadence throughout
the shared sequence. Decide where the new design belongs in the experiment
category model before implementation. Defer arbitrary layouts, additional
streams, audiovisual tagging and per-stream oddballs. Reuse the
[sequence contrast fade plan](sequence-contrast-fades.md) for optional
sequence-wide fades. The study's brief outline targets around both streams are
a separate task design.

## Proposed user workflow

- In Setup, choose **Side-by-side frequency tagging**. Set an image folder and
  label for each stream, assign left and right positions and enter both rates
  and one sequence duration. Use the existing display calibration and visual
  angle settings with a simple placement preview. Flag clipping or overlap
  before launch.
- Give researchers an explicit way to swap sides or rates across conditions.
  Show each condition's actual mapping in Review and reuse the existing
  session-order choices for the resulting conditions. A four-condition example
  should allow each image set to appear at each rate on both sides.
- Show the selected display refresh, each stream's frames per cycle and its
  achievable rate in Timing. Flag unsupported combinations at the field and
  block launch when the verified display cannot run the configured schedule.
  Use Test Mode to check layout and playback with synthetic images.

## Implementation boundaries

1. Keep authored image sources, side, rates and duration in the project. Have
   core compile both streams to one display frame grid with separate cycle
   counters and independently seeded image selection. At 60 Hz, use exactly 10
   and 8 frames per cycle for 6 and 7.5 Hz. Reuse current refresh verification and
   document how requested and achieved rates are reported. Keep the first
   implementation to whole-frame cycles of constant length.
2. Use one render loop and one flip per display frame. Draw both planned
   stimulus regions before the flip, including both updates when cycle
   boundaries coincide. Keep the frame schedule and image selection in the
   compiler and record observed flip times through existing runtime paths.
   Extend the versioned [RunSpec](../../RUNSPEC.md) and
   [SessionPlan](../../SESSION_PLAN.md) contracts where needed.
3. Carry the realized condition order and stream mapping through exports.
   Include the stream identity, side, stimulus identity, requested and
   achieved rates, and planned onsets with observed flip times where
   available. Use the existing condition-start marker path. Preserve both
   stream onset events in timing logs when they share a frame. Define and
   qualify recorder behavior separately before exposing optional per-stream
   hardware markers. [Runtime trigger behavior](../../RUNTIME_EXECUTION.md#trigger-behavior)
4. Round-trip this design across project save and reopen and supported bundle
   imports. Require compatible consumers for the new schedule and define the
   Toolbox handoff before offering processing for these records. Document
   that independent tags can share harmonics, such as 30 Hz for 6 Hz and
   7.5 Hz. Preserve existing single-stream plans, exports and session behavior.

## Verification before release

- Test the 60 Hz reference and a higher compatible refresh, incompatible
  rates, deterministic independent image orders, all four counterbalanced
  assignments, coincident boundaries and sequence completion. Check existing
  oddball schedule and trigger fixtures for parity.
- Check saved and reopened setups, bounds and error placement, keyboard
  navigation, and Review at the minimum and default window sizes. Use a fake
  engine to verify that both changes appear in one flip and that interrupted
  runs retain accurate logs. Run visible Studio checks in an approved desktop
  environment.
- On a supported Windows acquisition setup, capture both regions with two
  photodiodes on a shared timebase and record the EEG event marker. Compare
  optical rates, onset offsets, phase stability and missed frames against
  software logs over complete sequences and all four mappings. Record the
  limits of the tested display and recorder.
