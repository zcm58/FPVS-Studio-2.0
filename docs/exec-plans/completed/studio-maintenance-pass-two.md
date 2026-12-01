# Studio maintenance pass two

Status: Completed

The second pass on `experimental/studio-code-cleanup` compares with the first
pass (`7f0dfd5`) and main (`d14dc93`) on Windows with Python 3.10.

## Ownership

- Core defines the saved and randomized-block ordering policies used by the
  compiler, validation, handoff, preflight, execution and UI. Session validation
  grants features only to recognized schema revisions.
- Home and Run share participant launch preparation and the worker operation.
  Each surface controls the order of its recording confirmations, progress and errors.
- Ordinary task screens and questionnaire questions share response indexing,
  scoring, retry and checkpoint handling. Native timed scenes retain deferred
  checkpoint writes. Required questions still stop the questionnaire on exhaustion.
- Results uses the same enrollment identity for displaying, retrying and
  archiving reports. Archive cleanup reuses the validated payload and tracks the
  latest completion and report ID per enrollment in one pass. All records and
  archive destinations are checked before evidence moves.

## Comparison with the reference builds

- Direct byte comparisons of all 155 successful outputs across 13 saved projects
  matched both references (61,402,382 bytes). All 73 standalone runs compiled.
  Seventy-one selected-condition plans and eleven full-session plans compiled.
  The same four Dyslexia and Valence session plans hit the same fixation-count
  constraint in all three builds. The inputs were the unmodified local study copies.
- The schema gate produced the same results and errors in 6,080 compatibility
  cases. The generated JSON schemas for plans, execution summaries and completed
  handoffs matched. Subset eligibility, policy and identity matched in 4,856
  comparisons. Validation of an 18-run, 67-task saved plan measured 57.6 microseconds
  on pass one and 28.8 microseconds on pass two. Median complete Masking compilation was
  comparable at 1.386 seconds and 1.368 seconds across 30 paired runs.
- Across 104 synthetic task runs, 216 screen and response pairs, checkpoint order
  and 155,314 journal bytes matched. The cases included retries, timeouts, aborts,
  ordinary steps and all six questionnaire question types. In 30 paired runs of a
  synthetic 250-question questionnaire, median task handling fell from 22.5 ms
  to 14.4 ms. These timings exclude participant input and physical presentation.
- In 320 Home and Run launch comparisons, participant and display inputs, saved
  settings, seed handoff, confirmation and cancellation order, and launch results
  matched the first pass.
- With 96 synthetic outbox records, cleanup archived the same 80 reports. The
  paths and contents of all 103 resulting files matched, excluding the process
  lock. Five interleaved runs per build on this workstation had median cleanup
  times of 688 ms for the first pass and 549 ms for the second.

## Verification on Windows

- The branch has 122 fewer production Python lines across 16 files than the first
  pass. Regression coverage includes schema spellings, questionnaire retries,
  archive retention ties and malformed records found late in a scan.
- All 55 selected native Windows Qt cases passed across the launch checks. The
  same 17 cases covering the repaired fixtures passed on both the first and second
  pass. The tests now inject display-save failures at the versioned save operation
  and explicitly hold and release the session-start callback before checking playback.
- The launch tests simulate playback and the macOS display path. Physical display
  timing, EEG hardware and live macOS playback require separate qualification.
- The repository precommit tier passed Ruff, Windows and Darwin type checks,
  documentation and contract audits, and 6,763 non-Qt tests. There were 42 skips
  on this workstation.
- The clean Windows build passed the packaged smoke test, including Settings and
  the Test Mode toggle. All 304 embedded Studio modules matched the branch.
  The native origin audit verified 485 files. The experimental executable has
  SHA-256 `2526367f48796a17b2bdd22d02ba755fbc192a88d4a7addd1acf1e64ff432b8e`.
