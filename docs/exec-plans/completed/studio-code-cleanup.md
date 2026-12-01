# Studio code cleanup experiment

Status: Completed

Compared `experimental/studio-code-cleanup` with its main baseline, `d14dc93`,
on Windows using one Python 3.10 environment. The comparison covered authoring,
project handoff, preprocessing, post-playback diagnostics, exports and reporting.

The 17 changed application modules remove 766 lines and add 410, reducing
`src/fpvs_studio/**/*.py` from 118,932 to 118,576 physical lines. Tests, tooling
and documentation are counted separately.

## Design changes

- Share explicit condition and session mappings in both directions of the Toolbox
  handoff. Preserve independent editable copies and import-time condition order.
- Use one streaming file digest for preprocessing and authored task assets. Share
  native visual construction across Masking presets.
- Define main-window commands, task editor rows and the paired image-source cards
  once. Keep specialized controls and their actions explicit.
- Use one layout per CSV for run and session exports. Stream the rows in recorded
  order, including their scoring sources and session-specific run IDs.
- Scan warmup, onset and stimulus intervals once for post-run timing diagnostics.
  The presentation loop keeps its existing implementation.
- Share the HTTPS origin check across Library receipts and the Library and Results
  clients. Results validates the error envelope once and constructs each comparison
  row with the applicable local scoring rule.

## Comparing later revisions

Run `python scripts/fingerprint_compiler.py --help` from this branch. Use the
same script, interpreter, project roots and refresh setting with each checkout.
Compare the resulting JSON files. Each successful record contains the serialized
byte count and SHA-256. Rejected cases record the exception type and message.

## Verification

- Across 13 saved projects and 73 conditions, directly compared 61,402,382 bytes
  from 155 compiled outputs (73 standalone runs, 71 selected-condition plans and
  11 full session plans). All matched main. Dyslexia and Valence each had one full
  plan and one selected plan that both revisions rejected with the same fixation
  count constraint error. For a separate diagnostic, disabling only that constraint
  in memory produced matching SHA-256 and lengths for those four plans.
- Replayed a recorded 30-run Masking session and synthetic fixation examples. All
  421 regenerated files matched. On five interleaved replays per checkout, median
  export time on this machine was 3.97 seconds on main and 2.89 seconds on the branch.
- All 5,120 simulated timing-QC cases agreed. On one 2,400-frame recording, peak
  Python allocation for post-run timing analysis fell from 196,145 to 2,722 bytes.
- All 35 synthetic import, normalized and variant images matched byte for byte.
  The image manifests matched after accounting for 29 wall-clock timestamps.
  Repeat builds preserved the images, manifests and file modification times.
- Ten fixed-time configuration and Masking preset serializations matched. All
  2,208 local service-origin and Results error cases produced identical outcomes.
- All 221 affected Windows Qt tests passed in separate batches. Three stale setup
  tests were corrected and checked against main. Six sampled widgets produced
  identical RGBA pixels at 100% Windows scaling.
- A catalog-publisher test now substitutes a copy of the environment. The former
  teardown removed empty Git settings from later Windows subprocesses. The original
  ordered test pair reproduced the failure and the corrected pair passed.
- The local Windows onedir build passed its packaged smoke test, including runtime
  dependencies, Settings and Test Mode. Embedded code matched all 303 Studio
  modules in the checkout. The native origin audit verified 485 files.
- The repository precommit tier passed all audits, Ruff, Windows and Darwin type
  checks and the non-Qt suite (6,755 passed, 42 skipped on this workstation).
- Physical display timing, EEG hardware and live macOS playback require separate
  testing. The recorded-session export comparison replays existing measurements.
