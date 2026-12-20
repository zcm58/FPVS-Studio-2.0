# Existing participant screens in Qt

Status: Completed

## Workflow and boundaries

Open established studies in Setup → Conditions → Participant screens, preview and
edit the original pages, then use the Windows Qt presenter for interactive tasks.
Keep authored content, assignments, option identities and response rules. Keep
frame-counted passive steps and stimulation on the existing native path. Preserve
the project files, versions, compiler, timing, marker and export contracts.

## Checkpoints

- [x] Reproduce saved multi-column masking instructions, multiline memorization
  and dense word choices. Record original project and compiled plan checksums.
- [x] Share the layout migration between Setup and the Windows visit, preserving
  explicit designs and strict fit errors.
- [x] Add synthetic regression cases, verify editable pages and blinded runtime
  inputs, and compare the saved studies across scales and schedules.
- [x] Run focused and precommit checks. Document the migration, limits and
  visible Windows smoke path. Qualify hardware separately.

## Integration result · December 20, 2026

Tested the Windows integration worktree based on `f22ba59e` with Python 3.11.
Studio derives the participant layout when it opens a page. It keeps explicit
designer overrides, the authored text and alignment, response identities and
the compiled shuffle. There is no project upgrade step. The compact preview
now uses the same Qt Quick board as the editor. Changing a picture refreshes
the source even if the option ID stays the same.

The original failures came from treating letter heights as paragraph heights,
shrinking both axes of two-column instructions together, and fitting dense
word grids into the space needed by a caption. A centered stationary caption
now sits above its grid. Exact recognition options use the same visual states
and tab stops for eligible words and distractors. The form still checks every
activation against the original response rules. The preview of the two native
Masking fixation cues keeps the red plus centered on the gray scene. Ordinary
text, explicit overrides and live pages still undergo contrast and fit checks.

### Visible smoke path

1. In Setup → Conditions → Participant screens, open each study and select the
   instruction and response pages. Check light and dark Studio themes at
   1100 × 720 and 1360 × 840. Compare the compact panel and Preview. Close
   without saving and confirm that the document stays unchanged.
2. In Masking, check both columns of instructions, the fixation mark, awareness,
   identification, frequency, breaks and final message. Repeat for color, number,
   face and target-absent sequences. Inspect the original keys and choice order.
3. In Cognitive Load, check the counting prompt, interval and numeric response.
   Check the multiline study prompt, the four-item study row and eight-word
   recognition grid. Verify no visual cue reveals the eligible choices and that
   only accepted clicks advance. Review the existing repeat policy separately.
4. Before collection, repeat with the installed build on the acquisition PC.
   Check fullscreen focus, physical input, display timing and captured EEG
   markers against the compiled plan.

### Source verification

- The two study files and four complete serialized session plans matched their
  pre-change SHA-256 digests at 60 Hz with seeds 79 and 158. All 47 modules
  survived a draft round trip. In-memory appearance edits to 88 steps survived
  serialization without altering either recompiled schedule.
- The condition and task editors passed the visible smoke path at both sizes
  in both themes. The private compatibility sweep checked 13 current project
  definitions with 68 conditions. The initial sweep reproduced 169 failed
  fits across four projects. The final sweep built 220 authoring pages, 616 participant
  task pages and 384 transitions without fit errors. Viewports ranged from
  800 × 500 to 3840 × 2160 at scales from 100% to 200%. Three other definitions
  needed different valid test seeds for their fixation constraints.
- At 100% scale a windowed Qt task replay used 197 synthetic interactions
  across 30 Masking and 18 Cognitive Load entries. It simulated passive steps.
  The runtime produced the same 270 serialized records when given the captured
  inputs again. Rapid unpaced automation once missed foreground activation.
  The successful replay waited 32 ms after each page became ready before
  sending input. Production focus checks and clocks are unchanged.
- At 125% and 150% scaling the task replay also exercised the production
  participant engine routing and the actual Qt timers. All 36 frame-counted
  Masking steps went to the simulated native boundary. Cognitive Load completed
  24 feedback pages, 12 final pages and one 30-second interval on the Qt clock.
  Each run reproduced all 270 records from its own captured inputs.
- The saved recognition task permits repeated selections. Six rounds with
  four distinct eligible selections and a repeated-selection replay both
  followed the saved rule. Distractor clicks never advanced the page.
  A later [distinct-choice correction](distinct-memory-responses.md) covers
  separate copies of the three affected studies. The findings here describe
  the original protocols.
- The 15 registered Windows Qt modules passed 317 tests with one file-link
  permission skip. The isolated participant graphics probe used the basic
  render loop. Focused GUI, core and scientific checks passed 214, 1,135 and
  348 tests respectively. Core skipped two link tests.
- Repository precommit passed lint, compilation, Windows and Darwin type
  checks, repository audits, 7,683 tests and 24 subtests with 43 skips.

These were source and windowed checks with private test settings. The sweep
covered current project definitions and scheduled screens. Archived visits,
installed fullscreen behavior, photodiode timing and physical marker receipt
remain outside this evidence. No research data or test outputs are in the repo.
