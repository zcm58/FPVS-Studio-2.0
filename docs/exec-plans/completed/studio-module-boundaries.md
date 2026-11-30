# Studio module boundaries

Status: Completed

The comparison revisions were main (`d14dc93`) and the prior cleanup build
(`0a48ebf`), using the same Windows Python 3.10 environment.

## Ownership

| Original entry point | Lines before → after | Responsibilities |
| --- | ---: | --- |
| `gui/condition_task_dialog.py` | 3,571 → 1,044 | The dialog arranges modules and phases. `condition_task_drafts.py` converts staged edits and plans media copies. `condition_task_fields.py` provides shared question controls, `condition_task_step_editor.py` edits individual steps and `condition_task_preview.py` paints the participant preview. |
| `runtime/session_export.py` | 1,806 → 901 | The exporter coordinates run and session output. `reporting_csv.py` owns atomic CSV updates, `task_response_export.py` owns raw answers and journals, and `participant_workbooks.py` builds participant and group spreadsheets. |
| `core/project_config.py` | 1,547 → 735 | Project conversion keeps import and export mappings together. `project_config_models.py` owns the exchanged schema and validation. `project_config_storage.py` owns file I/O and retained session receipts. Historical normalization still lives in `project_config_legacy.py`. |

Existing named entry points remain importable. The simple post-question editor
imports its controls directly. Drafts can be converted without starting Qt. The task runner
loads neither the launcher nor the spreadsheet writer until those operations are
requested. A fresh-process regression test covers these boundaries and the public
runtime launch exports. Across nine interleaved observations per revision, loading
the task runner used 680 modules on pass three and 454 after the split.

The pass adds 364 net production Python lines across the application package,
including explicit imports, module documentation and compatibility exports.

## Output comparisons

- The 13 saved study copies produced 155 byte-identical compiler outputs
  (61,402,382 bytes per revision). All 73 standalone conditions compiled. Two
  Dyslexia and two Valence plan cases hit the same fixation-count constraint.
  All 11 compilable full plans completed in simulated Test Mode, covering 108
  condition presentations and 322 task screens. Summaries, screen contents and
  history files matched directly. All 165 parts of 11 workbooks matched after
  accounting for file and document timestamps.
- Replaying a recorded 30-run Masking visit produced 409 byte-identical detailed
  exports (40,346,807 bytes). This preserved 72,000 recorded frame intervals,
  2,430 markers and 159 task answers. Compact export of a synthetic numbered
  visit using these observations produced 38 byte-identical files. Repeating
  either history commit preserved the existing rows.
- The configuration comparison matched 531 files and outcomes byte for byte
  (123,872,317 bytes) across the three revisions. Inputs included all 13 saved
  projects, 112 legacy cases, malformed files, embedded task media, repeated
  imports and recovery from retained session receipts. The 29 existing public
  configuration names, the generated JSON schemas, and loading a pickle created
  through the prior import path were checked.
- All 278 task-draft conversions, validation results and media-copy plans
  matched byte for byte. With the same Windows DPI and fixed Qt and Python hash
  seeds, all 16 preview scenarios had identical pixels and edit-signal traces.
  Unseeded captures in separate processes occasionally differed by a few text
  pixels. The seeded results reproduced in fresh processes.

Study comparisons used read-only saved projects and disposable output roots.
Physical display timing, EEG delivery and macOS playback require separate
native verification.

## Windows verification

The repository precommit completed with 6,770 tests passing and 42 skipped.
Ruff and the configured Windows and Darwin mypy checks passed. The same 363
targeted native Qt tests passed on each of main, pass three and this build.
These covered the editors, project-config import/export, document refresh,
participant results, fixation reporting and the attentional blink designer.
Windows intermittently denied access to the temporary Qt settings during
fixture setup on main and this build. The affected cases passed in isolation.
The full GUI registry results from the [prior comparison](studio-maintenance-pass-three.md)
remain the reference for workflows outside this pass.

The experimental 3.1.7 Windows executable passed the packaged GUI smoke check,
including Test Mode, runtime dependencies and version metadata. Its 313 Studio
modules matched code freshly compiled from this checkout. The build also
verified the origins of 485 native files. Executable SHA-256:
`33361de0069e9e3a17e3bda2ef1368d7a1e27280caaefdeac97f848021ad653f`.
