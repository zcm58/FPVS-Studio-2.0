# Architecture

[`AGENTS.md`](AGENTS.md) · [Task index](docs/agent/agent-index.md)

## Application Shape

PySide6 requests engine-neutral compilation. Runtime coordinates sessions.
Engines lazily import PsychoPy for stimuli.
Windows/Linux use the presentation worker; macOS source uses a child process's main
thread for Cocoa playback and refresh probes. Test/Pilot explicitly selects null
triggers; normal Windows/Linux launches retain hardware and display preflight.
Mac tests retain refresh verification and transient calibration; EEG is excluded.
Test Mode starts disabled.

[Setup](docs/GUI_WORKFLOW.md#frameless-setup-layout-and-copy) retains timing drafts
and owns tutorial authoring. `gui/participant_sequence.py` organizes screens.

Core owns [randomized blocks](docs/SESSION_PLAN.md#explicit-randomized-condition-blocks) and occurrence identity.

## Package Map

| Owner | Responsibility |
| --- | --- |
| `src/fpvs_studio/app/` | Startup and wiring |
| `src/fpvs_studio/assets/` | Packaged branding and licensed task fonts |
| `src/fpvs_studio/core/` | Editable models, validation ([service origins](src/fpvs_studio/core/library_origin.py)), compilation, portable contracts and project services |
| `src/fpvs_studio/data_sharing/` | Consent, protected credentials, durable outbox, delivery and comparisons |
| `src/fpvs_studio/developer/` | Gated maintainer publishing and catalog services |
| `src/fpvs_studio/engines/` | PsychoPy presentation, response pointers and graphics lifetime |
| `src/fpvs_studio/gui/` | PySide6 views, [gamepad setup](docs/GUI_WORKFLOW.md#participant-navigation-and-practice), document/controller bindings, components and worker lifecycle |
| `src/fpvs_studio/library/` | Public and lab catalog transport, enrollment, verified downloads, submissions and update discovery |
| `src/fpvs_studio/preprocessing/` | [Inspection/intake](src/fpvs_studio/preprocessing/inspection.py), [asset hashing](src/fpvs_studio/core/file_hash.py), normalization, [equalization](docs/product-specs/image-equalizer.md), derivatives and manifests |
| `src/fpvs_studio/runtime/` | Launch, preflight, [gamepads](docs/RUNTIME_EXECUTION.md#explicit-detection), participant/task/session flow, [scoring](src/fpvs_studio/runtime/fixation.py), recovery and exports |
| `src/fpvs_studio/support/` | Plain-language errors, diagnostics, reviewed reports and automatic crash outbox |
| `src/fpvs_studio/tools/` | Condition figures, project inputs, Unicorn and [photodiode timing](docs/TIMING_VALIDATION.md) |
| `src/fpvs_studio/triggers/` | Serial/parallel/UDP adapters, manual tests, port discovery, recovery and write completion |
| `src/fpvs_studio/updates/` | [Maintenance](docs/PACKAGING.md#windows-maintenance), updater protocol, verified downloads, bounded cache and install handoff |

The independent updater (`src/fpvs_studio/updater_main.py`) uses GUI without runtime
or engines. `gui/maintenance_dialog.py` confirms actions. `updates/maintenance.py`
verifies handoff to Inno for [maintenance](docs/PACKAGING.md#windows-maintenance).
`packaging/` owns Windows builds, releases, reconciliation and patches.
`scripts/` checks [PATH and DLLs](docs/PACKAGING.md#direct-patch-releases).
`tests/` covers unit, integration and registered Qt checks.

`zcm58/OpenFPVS-Website` owns OpenFPVS accounts, the Library and Results.
`zcm58/FPVS-Studio-Feedback` owns report intake and maintainer email.
`services/results/` is an undeployed reference.

## Contract Flow

```text
ProjectFile -> core compiler -> RunSpec (one condition)
ProjectFile -> session compiler -> SessionPlan (ordered runs + pre/post tasks)
RunSpec / SessionPlan -> runtime (task flow + engine playback)
Runtime -> core execution results -> exporters -> project logs and detailed artifacts
```

| Contract or seam | Canonical owner |
| --- | --- |
| Editable state and migrations | `core/models.py`, `core/migrations.py` |
| [Collection and project versions](docs/product-specs/studio.md#local-version-history) | `core/study_lifecycle.py`, `core/study_versions.py`, `core/run_stimulus_identity.py`, `core/setup_lock.py` |
| Run/session/result schemas | `core/run_spec.py`, `core/session_plan.py`, `core/execution.py` |
| Effective frequency/duration and ordering | `core/condition_timing.py`, `core/session_ordering.py` |
| Common display frame grid for mixed image rates | `core/validation.py`; shared by authoring, readiness and compilation |
| Stimulus scheduling and participant reuse | `core/compiler_schedules.py`, `core/randomization.py`; [scheduling](docs/RUNSPEC.md#v1-scheduling-policy), [reuse](docs/SESSION_PLAN.md#independent-randomization) |
| Tasks and modifiers | `core/task_models.py`, `core/condition_modifiers.py`, `core/screen_templates.py`, [authoring drafts](src/fpvs_studio/gui/condition_task_drafts.py); [task layout](docs/ENGINE_INTERFACE.md#modular-task-rendering), [screen designer](docs/FRONTEND.md#visual-designer) |
| Optional single-target fixation onset window | `core/compiler_fixation.py`; compiled frame events remain the runtime contract |
| Library mouse-task compatibility floor | `core/library_publish.py`; final prepared-bundle verification rechecks it |
| Manifest schemas and persistence | `preprocessing/models.py`, `preprocessing/manifest.py` |
| Paths and persistence | `core/paths.py`, `core/project_service.py`, `core/participant_portability.py` |
| Studio–Toolbox configs | [Conversion](src/fpvs_studio/core/project_config.py), [schema](src/fpvs_studio/core/project_config_models.py), [storage](src/fpvs_studio/core/project_config_storage.py); [format](docs/PROJECT_CONFIG.md) |
| Guarded current-project Library replacement | `core/project_bundle_update.py`; ordinary imports never replace projects |
| Recording and launch | `gui/participant_launch.py`, `gui/recording_dialog.py`, `gui/settings_dialog.py`, `gui/document_runtime.py`, `runtime/recording.py`, `runtime/acquisition_evidence.py` |
| [Companion](companion/README.md) | `gui/recording_companion_dialog.py`, `companion_installer.py`, `recording_companion.py`, `companion/` |
| Windows participant pages | `gui/participant_appearance.py`, `gui/participant_playback.py`, `engines/participant_engine.py` and [handoff](docs/ENGINE_INTERFACE.md#windows-studio-participant-pages) |
| Windows/Mac presentation monitor | `gui/monitor_selection_dialog.py`, `runtime/windows_display.py`, `runtime/macos_display.py`, `runtime/display_refresh.py`, `runtime/macos_session_process.py`, `engines/psychopy_window.py`; [launch contract](docs/GUI_WORKFLOW.md#launch) |
| [Specialized Paradigms](docs/GUI_WORKFLOW.md#specialized-paradigms) | `gui/create_project_dialog.py`, `gui/condition_setup_step.py`, `gui/attentional_blink_stream_designer.py`, `gui/condition_modifier_dialog.py`, `gui/special_condition_dialog.py`. Detection uses `core/special_conditions.py`, `engines/psychopy_detection.py`, `runtime/explicit_detection.py`. |
| Trigger Tester | `gui/trigger_tester.py`, `triggers/manual.py`, `triggers/unicorn_udp_backend.py`, port discovery |
| Interrupted occurrence recovery | `runtime/condition_recovery.py` |
| [Participant results](docs/RUNTIME_EXECUTION.md#exports) | `gui/main_window.py`, `runtime/image_order_exports.py`, `runtime/session_export.py`, `runtime/participant_results.py`, [workbooks](src/fpvs_studio/runtime/participant_workbooks.py), [I/O](src/fpvs_studio/runtime/research_io.py) |
| Settings preferences and account entry | `gui/settings_dialog.py`, `gui/controller.py`; [Settings workflow](docs/GUI_WORKFLOW.md#settings-appearance-and-layout) |
| GUI task lifetime through native cleanup | `gui/update_lifecycle.py`, `gui/thread_completion.py` |
| Mac repair/reporting/display/input adapters | `scripts/macos-source.sh`, `Repair Mac 2.py`, `Repair Mac 2.command`, `scripts/macos_pycharm.py`, `runtime/macos_display.py`, `runtime/macos_session_process.py`, `engines/psychopy_macos_display.py`, `gui/local_test_display_dialog.py`, `gui/native_files.py`; [support](docs/MACOS_SUPPORT.md) |
| Workflow reports | `support/workflow_reporting.py`: stdlib-only reports, opt-out, outbox/receipts; Feedback delivery; [contract](docs/BUG_REPORTING.md#automatic-workflow-completion-reports) |

## Dependency Rules

- Core owns compilation, frame schedules, session order and fixation realization.
  Runtime consumes compiled contracts and owns execution/scoring; engine types never
  enter project schemas or exports. Runtime imports no PySide6 widgets.
- Only engines import PsychoPy, lazily. Core and preprocessing are GUI/hardware
  independent; preprocessing owns image work and may use neutral core contracts.
- GUI delegates domain work to services. Workers retain their lifetime through native
  cleanup and never access widgets or block the GUI thread.
- Persist project-facing paths as project-relative POSIX strings. Filesystem namespace
  adaptation belongs to `core/paths.py`. App templates remain outside projects at
  `<FPVS Studio Root>/.fpvs-studio/templates/`.
- Compiled task screens and native geometry cannot change FPVS scheduling. The oddball
  marker defaults to `55`; nonstandard values require explicit user direction and
  `allow_nonstandard_oddball_trigger_code`.
- Hardware selection, transport writes, observed receiver integrity and physical
  timing are distinct evidence. Software tests never qualify wiring or EEG timing.
- The updater preserves projects. Download and Install requires Save and verified
  handoff. Inno verifies and applies changes. Only packaged Windows supports
  installation. Elsewhere `updates/helper_client.py` checks release metadata
  and suggests manual Git updates.
- `tests/unit/test_import_boundaries.py` checks internal dependency rules without
  importing production modules.

## Source-of-Truth Documents

| Concern | Current contract |
| --- | --- |
| Product, platform and handoff | [Studio](docs/product-specs/studio.md), [exports](docs/PROJECT_CONFIG.md#user-workflow-and-limits) |
| GUI | [Desktop design](docs/DESIGN.md#shared-openfpvs-desktop-experience), [frontend](docs/FRONTEND.md), [workflows](docs/GUI_WORKFLOW.md) |
| Compilation/session flow | `docs/RUNSPEC.md`, `docs/SESSION_PLAN.md` |
| Runtime, recording and exports | `docs/RUNTIME_EXECUTION.md` |
| Engine seam | `docs/ENGINE_INTERFACE.md` |
| Library/import/update/publishing | `docs/EXPERIMENT_LIBRARY.md` |
| Results and storage | `docs/DATA_SHARING.md`, `docs/REPORTING_STORAGE.md` |
| Diagnostics and service activation | `docs/BUG_REPORTING.md` |
| Source setup, release and security | `docs/ENVIRONMENT.md`, `docs/PACKAGING.md`, `docs/SECURITY.md` |

## Task Context Recipes

[Topic recipes](docs/agent/task-recipes.md) locate focused tests and owners.

## Verification and Documentation Freshness

Routes live in the task index, behavior in the owning contract, debt in
`docs/exec-plans/tech-debt-tracker.md` and version in `pyproject.toml`.
