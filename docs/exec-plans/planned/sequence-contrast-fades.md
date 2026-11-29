# Sequence contrast fades

Status: Planned

Date: 2026-11-27

## User workflow and scope

Add optional sequence-level contrast fades to image FPVS conditions that use
sinusoidal contrast modulation. In **Setup → Timing**, add a per-condition
**Fade sequence contrast** checkbox, off by default. When enabled, show two
fields in seconds labeled **Fade in** and **Fade out**. Propose 2 seconds for
each as a starting value. Allow 0 seconds on either side for a one-sided fade.
Keep the choice visible in Review and show the envelope in the existing
Condition Figure timing view.

Fade in at the start of the condition's image stream and fade out at its end.
The fades count toward the existing stream duration. Apply them once to each
continuous condition occurrence, including when its duration is built from
multiple internal repetitions. Each image keeps its existing sinusoidal cycle
under the sequence envelope. Feuerriegel et al. used 2-second fades at the
edges of the stimulus stream. [Author manuscript](https://15138e68bf.clvaw-cdnwnd.com/1caef9d353414e8be4f34c4530c14df0/200001937-9de859eeb8/Feuerriegel2018.pdf#page=3)

## Implementation boundaries

1. Add the authored durations to the existing condition timing model. Validate
   finite, nonnegative values and use the selected display's frame grid to
   resolve durations. Show a field-level error when the fades leave no
   full-contrast interval. Show the effective frame-rounded durations in
   Review when they differ from the requested values.
2. Core compiles the envelope against the existing
   [RunSpec](../../RUNSPEC.md) frame schedule. Start with a linear gain ramp
   that reaches zero at an enabled stream edge and full gain in the middle.
   Specify which frames are included in each ramp, including the one-frame
   case. Multiply this gain by the existing
   [within-cycle contrast samples](../../../src/fpvs_studio/core/contrast_modulation.py).
   Resolve the gains before playback and reuse the existing image render path.
   Keep the fixation cross, stream duration, stimulus order, frame cadence,
   and existing trigger schedule independent of the gain. The sequence marker
   still identifies the first scheduled frame. A zero-gain first frame can
   precede the first visible change in contrast.
3. Keep missing settings and disabled fades on the existing compilation
   and rendering paths. Preserve the setting in saves, versions, and
   supported project handoffs and bundles. Set the schema and minimum-client
   requirements before shipping a fade-enabled artifact. Include the planned
   fade durations and full-contrast frame range in detailed timing evidence
   so analysis can choose the interval it needs. Follow the existing
   [runtime export](../../RUNTIME_EXECUTION.md#exports) and
   [project handoff](../../PROJECT_CONFIG.md) contracts.
4. Reuse Timing editor validation, keyboard navigation, and shared Setup
   controls. Cover empty, invalid, and too-long input inline. Apply the
   setting in Test Mode and normal playback through the same compiled spec.
   Update the owning timing and workflow contracts after implementation.

The first implementation covers sinusoidal image conditions. Additional
presentation modes and the fade semantics for the
[planned side-by-side protocol](side-by-side-frequency-tagging.md) can be
evaluated with those designs.

## Verification and acceptance

- Verify disabled and legacy parity for compiled schedules, triggers, seeds,
  and normal playback. Check one-sided, symmetric, asymmetric, one-frame,
  and overlong fades at representative refresh rates. Assert zero at the
  enabled edge, full gain through the plateau, and the expected product of
  sequence gain and per-image contrast. Exercise multiple occurrences and
  save, reopen, and export round trips.
- Verify the GUI with registered Qt checks and approved visible desktop
  acceptance. Check keyboard editing, error focus, and Review at the supported
  minimum and default window sizes. Confirm users can enable, adjust, and
  remove a fade without disturbing the condition's timing fields.
- Compare timed playback against the existing mode on the same fixture and
  measure dropped frames, duration, and marker placement. Before physical
  timing qualification, compare a photodiode signal from a known test image
  with frame logs and EEG markers on a supported Windows acquisition setup.
  Keep software and physical verification results distinct.
