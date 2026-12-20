# Specialized Paradigms

The [menu](../GUI_WORKFLOW.md#specialized-paradigms) groups authoring actions.
Attentional Blink owns a separate native stream experiment. Masking reuses
the condition's participant screen editor. The design below covers the
Explicit detection preset.

## Explicit detection

Operate mode. Researchers use the existing Conditions workspace in bright
offices and dim labs. Follow the selected Studio theme. A researcher should be
able to check the exact oddball placement and the two counts before saving.

## Direction contract

**Thesis** — Compare the two image patterns, then show which trials use
each pattern. One experiment list serves both kinds of condition.

**Own-world** — Inherit Studio's Slate and Signal Teal, system type, field
metrics, focus indicators and dialog actions. Use text as well as color.

**Story** — Choose a preset, adjust the design, verify the image pattern and
counts, choose inputs, then return to the normal source selectors.

**First viewport** — Pair trial settings with the two image sequences and
keep the trial order full width. Group the prompt with its answer methods.
Place totals beside Cancel and the primary action at the bottom.

**Form** — Existing Conditions inspector extension, seed: none (unavailable).

**Finish** — "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance"

## Finish review

The paired preview makes the difference at position five visible without relying
on color. Filled and outlined trial numbers show the order in groups of 40,
with hover text and accessible names. Both themes passed the visible layout
checks at 720×520 and 810×610 at 100%, 125% and 150% Qt scaling.
The common axis shows where the oddball falls, even in the compact view with
99 images. At the minimum width a shorter range label keeps both paging arrows
and shuffle controls visible through trial 1,000. Validation explains the valid
range in the affected diagram. Keyboard order follows the visible controls.
The editor inherits the parent palette, so its labels and chart retain contrast
when the application theme differs from the system theme. No raster assets ship
with this editor.

**Verdict** — Experimental playback uses a single question and two equal-size
choices after every trial. Enabled method labels appear beside the answers.
Physical controller and acquisition checks remain in the
[roadmap](../exec-plans/active/studio-researcher-roadmap.md).

## Detection motion

Operate mode. Researchers need to see exactly what changed after an edit.

- [x] Track the oddball across its numbered slots. Preserve the final role
  and number when edits interrupt one another or a compact range replaces slots.
- [x] Mark only visible trial numbers that changed role. Never move the numbers
  or queue pages. Keep the comparison visible briefly with reduced motion.
- [x] Show each controller assignment and verification immediately. Use the
  two halves of the button indicator to distinguish these stages.
- [x] Keep participant choices neutral until fresh pointer motion. Ease in a
  stationary outline on the current answer only. Use the existing mouse redraw
  loop. No extra flips, input delays, correctness cues or stimulus animation.
- [x] Verify both themes, reduced motion, actual rendered transitions, rapid
  changes, keyboard access and frame/answer parity before handoff.

**Motion review** — Ship the reviewed marker, changed-role indicators,
controller progress and pointer feedback. Light 810×610 and dark 720×520
editor captures covered normal and reduced motion. Rapid retargeting,
page changes and enabling reduced motion during transitions have focused
tests. Two windowed synthetic mixed sessions each recorded 470 image
frames and three responses with matching scores. Warmup intervals above
25 ms were logged in both modes. These checks do not qualify fullscreen
acquisition, physical gamepad latency, or EEG timing.
