# Peripheral fixation tasks

Status: Completed

## Researcher workflow

In Setup, choose the task and total change count in Fixation, then the rule,
target share, response key, timing window, colors and edge thickness in Response.
Review the counts and practice examples before saving. Earlier studies still
use their cross. Both side bars span the full height, top and bottom bars span
the full width, and the border changes as a single unit.

## Decisions

- Count simultaneous changes once. For paired bars, support both together,
  exactly one or any change. A selective rule starts at 50% targets. Round
  halves up, retain both roles from two changes onward, and make a lone
  change a target. Distribute single changes across the two sides.
- Keep the original onset and image randomization streams. Freeze the changed
  region and response role alongside each scheduled change. Bind rectangles
  and draw callbacks before the timed loop. All changed edges share a flip.
- Preserve the optional practice cross for switching back. Bar practice
  covers both sides and the simultaneous change. Count correct withholding
  toward practice progress. Preserve the experimental hit-rate definition.
- Log the first press at a distractor as a linked false alarm with its reaction
  time. Withholding through its response window is a correct rejection. Disabled
  scoring and interrupted unanswered windows receive no credit. Keep detection
  and masking on their existing fixation paths.

## Verification on December 17, 2026

- Repository precommit passed 7,426 tests and 24 subtests with 43 platform
  or permission skips. Ruff, compilation, type checks, harness audits and
  documentation checks passed.
- All 275 selected Qt cases passed across isolated runs. The light and dark
  Windows walkthrough at 1120 × 820 (also the local default) checked Setup,
  practice and Review. A four-condition save and portable bundle round trip
  preserved the rule, thickness, practice override and onset frames.
- Before and after the change, seven existing study designs produced identical
  serialized plans for 109 runs and 2,713 markers. Nine full-session, selected
  and standalone compiler fingerprints and 32 legacy scoring records matched.
- A deterministic stress run checked 2,000 schedules with 29,869 changes and
  29,816 presses using both timestamp and frame scoring. Simulated full and
  compact visits survived two stops, retaining original cues through completion.
- Three windowed PsychoPy Test Mode conditions completed all 1,800 frames.
  Ten prepared patterns passed edge, corner and center pixel checks. The
  event keyboard used synthetic responses, a null backend and strict timing
  off. Observed means were 59.99–60.00 Hz with zero intervals over 25 ms.
  These source checks do not qualify an installed build, physical controls,
  fullscreen acquisition, photodiode timing or EEG hardware.
- The single-process Qt selection stalled while releasing native windows
  after randomization checks. Repeating the same selection with the
  pre-feature source snapshot stopped at the same test. Smaller isolated
  processes completed every case. The single-process issue remains open.
- The direct Studio walkthrough completed 12 open and save cycles in one
  process, including two version checkpoints, 48 layout changes and tutorial
  dialogs, and 96 rule selections. The study retained its cross customization
  and all four conditions kept their original change times.
