"""Runtime worker that executes compiled runs through an engine. It iterates RunSpec or
SessionPlan playback, manages runtime-owned transitions and fixation feedback flow, and
builds neutral execution summaries plus exports. The module owns execution orchestration
above the engine seam, not ProjectFile compilation or PsychoPy-specific rendering logic."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal

from fpvs_studio.core.enums import BLOCK_ORDERING_POLICIES, RunMode
from fpvs_studio.core.execution import (
    FixationResponseRecord,
    FixationRtScoringSource,
    FixationTaskSummary,
    FrameIntervalRecord,
    ParticipantMetadata,
    RunExecutionSummary,
    RuntimeMetadata,
    SessionExecutionSummary,
    TriggerRecord,
)
from fpvs_studio.core.models import FixationCue, FixationRegion, PeripheralFixation
from fpvs_studio.core.run_spec import AttentionalBlinkStreamRunSpec, RunSpec
from fpvs_studio.core.session_plan import SessionEntry, SessionPlan
from fpvs_studio.core.task_models import TaskResponseRecord
from fpvs_studio.core.trigger_codes import EARLY_STOP_CODE, LINKED_RESTART_CODE
from fpvs_studio.engines.base import (
    RESEARCHER_CHECK_HEADING,
    PresentationEngine,
    ResolvedTaskStep,
)
from fpvs_studio.engines.psychopy_timing import validate_timing_options
from fpvs_studio.runtime.acquisition_evidence import AcquisitionEvidenceRecorder
from fpvs_studio.runtime.attentional_blink_report import AttentionalBlinkSessionRecorder
from fpvs_studio.runtime.backward_counting import BackwardCountingSession
from fpvs_studio.runtime.condition_recovery import ConditionRecoveryRecorder, verify_continuation
from fpvs_studio.runtime.data_sharing import SharingCapture
from fpvs_studio.runtime.explicit_detection import DetectionRecorder
from fpvs_studio.runtime.export_modes import EXPORT_MODE_FULL
from fpvs_studio.runtime.fixation import build_fixation_task_summary, score_fixation_responses
from fpvs_studio.runtime.gamepad_input import fixation_button_name
from fpvs_studio.runtime.image_order_exports import record_session_orders, record_standalone_order
from fpvs_studio.runtime.masking_report import write_masking_plan_checkpoint
from fpvs_studio.runtime.participant_results import capture_participant_results
from fpvs_studio.runtime.post_condition_responses import PostConditionResponseRecorder
from fpvs_studio.runtime.preflight import (
    PreflightError,
    validate_session_structure,
    validate_stimulus_exposure,
)
from fpvs_studio.runtime.recording import (
    recording_backend_label,
    recording_snapshot,
    resolve_recording_backend,
    validate_recording_trigger_schedule,
)
from fpvs_studio.runtime.session_export import (
    append_compact_task_responses,
    append_session_condition_history,
    compact_task_checkpoint_path,
    write_compact_run_checkpoint,
    write_compact_session_checkpoint,
    write_participant_summary,
    write_run_artifacts,
    write_session_artifacts,
)
from fpvs_studio.runtime.task_runner import (
    TaskResponseCheckpoint,
    run_task_modules,
)
from fpvs_studio.runtime.triggers import (
    LoggedTriggerBackend,
    TriggerEmissionError,
    build_trigger_backend,
)
from fpvs_studio.triggers.base import TriggerCompletionError
from fpvs_studio.triggers.serial_backend import SerialBackendError

_TUTORIAL_REQUIRED_SUCCESSES = 3
LOGGER = logging.getLogger(__name__)
_TUTORIAL_TARGET_DELAY_SECONDS = 1.0
_TUTORIAL_MISS_COOLDOWN_SECONDS = 5.0
_TUTORIAL_REMINDER_MISS_THRESHOLD = 5
_TUTORIAL_RESEARCHER_CHECK_MISS_THRESHOLD = 10
_ACCESSIBLE_FIXATION_DEFAULT_COLOR = "#FFFFFF"
_ACCESSIBLE_FIXATION_TARGET_COLOR = "#D55E00"
_TUTORIAL_INCOMPLETE_WARNING = (
    "Participant did not complete the fixation tutorial after repeated missed practice "
    "attempts; researcher continued the experiment without tutorial completion."
)
_POST_RESPONSE_CSV_WARNING = (
    "Post-condition responses CSV could not be updated. Submitted answers are retained. "
    "Close post_condition_responses.csv in Excel, then use Rebuild responses."
)


@dataclass(frozen=True)
class _TutorialOutcome:
    aborted: bool = False
    warnings: tuple[str, ...] = ()
    repeat: bool = False


class RuntimeWorker:
    """Execute neutral run specs through a selected presentation engine."""

    def __init__(
        self, engine: PresentationEngine, *, bench_asset_root: Path | None = None,
    ) -> None:
        self._engine = engine
        # Bench writes use a disposable project namespace. Only playback and task
        # media resolution may read the original assets.
        self._bench_asset_root = bench_asset_root

    def _play_condition(
        self, spec: RunSpec, root: Path, *, participant_number: str,
        runtime_options: Mapping[str, object] | None, trigger_backend: LoggedTriggerBackend,
        session_id: str | None = None, visit: int | None = None,
    ) -> RunExecutionSummary:
        if spec.detection is None:
            return self._engine.run_condition(
                spec, root, runtime_options=runtime_options, trigger_backend=trigger_backend,
            )

        def drain() -> None:
            trigger_backend.finish_pending_output()
            _finish_triggerbox_pulse(trigger_backend)

        recorder = DetectionRecorder(
            spec, root, participant=participant_number, visit=visit, session=session_id,
            options=runtime_options, drain=drain,
        )
        result = self._engine.run_condition(
            spec, root, runtime_options=runtime_options, trigger_backend=trigger_backend,
            detection_hooks=recorder.hooks,
        )
        return result.model_copy(update={"detection": recorder.summary(aborted=result.aborted)})

    def execute(
        self,
        project_root: Path,
        run_spec: RunSpec,
        output_dir: Path,
        *,
        participant_number: str,
        participant_metadata: ParticipantMetadata | None = None,
        runtime_options: Mapping[str, object] | None = None,
        relative_output_dir: str | None = None,
    ) -> RunExecutionSummary:
        """Run one compiled condition and write its neutral artifact set."""

        run_spec = _run_spec_for_participant(run_spec, participant_metadata)
        write_detailed_exports = _writes_detailed_exports(runtime_options)
        summary_relative_output_dir = relative_output_dir if write_detailed_exports else None
        acquisition = AcquisitionEvidenceRecorder(
            project_root, [run_spec], runtime_options=runtime_options,
            project_id=run_spec.project_id,
            participant_number=participant_number,
        )
        try:
            validate_stimulus_exposure(run_spec)
            validate_recording_trigger_schedule(run_spec, runtime_options)
            trigger_backend, trigger_warnings = _build_and_connect_trigger_backend(runtime_options)
        except Exception as exc:
            _finish_acquisition_after_error(acquisition, exc)
            raise
        session_open = False
        execution_error: Exception | None = None
        trigger_error: TriggerEmissionError | None = None
        trigger_cleanup_error: Exception | None = None
        run_summary: RunExecutionSummary | None = None
        checkpointed_summary: RunExecutionSummary | None = None
        try:
            acquisition.start_run(run_spec.run_id, len(trigger_backend.records))
            self._engine.open_session(runtime_options=runtime_options)
            session_open = True
            _validate_configured_display_resolution(self._engine, run_spec)
            tutorial_outcome = self._show_participant_tutorial(run_spec, project_root)
            run_warnings = [*trigger_warnings, *tutorial_outcome.warnings]
            if tutorial_outcome.aborted:
                run_summary = _build_start_aborted_summary(
                    run_spec,
                    engine_name=self._engine.engine_id,
                    runtime_options=runtime_options,
                    participant_number=participant_number,
                    participant_metadata=participant_metadata,
                    warnings=run_warnings,
                    abort_reason="Run aborted during the participant tutorial.",
                )
            else:
                trigger_start_index = len(trigger_backend.records)
                if run_spec.scene_stream is not None:
                    self._engine.prepare_condition(
                        run_spec, project_root, runtime_options=runtime_options,
                    )
                if self._show_run_start(run_spec):
                    run_summary = _build_start_aborted_summary(
                        run_spec,
                        engine_name=self._engine.engine_id,
                        runtime_options=runtime_options,
                        participant_number=participant_number,
                        participant_metadata=participant_metadata,
                        warnings=run_warnings,
                    )
                else:
                    try:
                        run_summary = self._play_condition(
                            run_spec,
                            project_root,
                            participant_number=participant_number,
                            runtime_options=runtime_options,
                            trigger_backend=trigger_backend,
                        )
                    except TriggerEmissionError as exc:
                        trigger_error = exc
                        run_summary = _build_trigger_aborted_summary(
                            run_spec,
                            engine_name=self._engine.engine_id,
                            runtime_options=runtime_options,
                            participant_number=participant_number,
                            participant_metadata=participant_metadata,
                            warnings=run_warnings,
                            trigger_backend=trigger_backend,
                            trigger_start_index=trigger_start_index,
                            abort_reason=(
                                "Trigger output failed during condition playback: "
                                f"{exc}"
                            ),
                            relative_output_dir=summary_relative_output_dir,
                            session_id=None,
                        )
                    else:
                        run_summary, trigger_error = _finish_playback_trigger_output(
                            run_summary, trigger_backend,
                        )
                        run_summary = self._finalize_run_summary(
                            run_summary,
                            run_spec,
                            runtime_options=runtime_options,
                            relative_output_dir=summary_relative_output_dir,
                            session_id=run_summary.session_id,
                            participant_number=participant_number,
                            participant_metadata=participant_metadata,
                            trigger_backend=trigger_backend,
                            trigger_start_index=trigger_start_index,
                            warnings=run_warnings,
                        )
                    if write_detailed_exports:
                        write_run_artifacts(output_dir, run_spec, run_summary)
                        checkpointed_summary = run_summary
                    acquisition.record_run(run_summary)
                    if not run_summary.aborted and self._show_condition_feedback(
                        run_spec, run_summary
                    ):
                        run_summary = run_summary.model_copy(
                            update={
                                "aborted": True,
                                "abort_reason": "Run aborted during the condition feedback screen.",
                            }
                        )
                    if not run_summary.aborted:
                        self._engine.show_completion_screen(
                            completed_condition_count=1,
                            total_condition_count=1,
                            was_aborted=False,
                        )
            if run_summary.aborted and trigger_error is None:
                acquisition.mark_session(trigger_backend, EARLY_STOP_CODE)
        except Exception as exc:
            execution_error = trigger_error or exc
            if trigger_error is not None:
                LOGGER.exception("Result processing also failed after trigger interruption.")
        finally:
            try:
                if session_open:
                    self._engine.close_session()
            except Exception as exc:
                execution_error = execution_error or trigger_error or exc
            try:
                trigger_backend.close()
            except Exception as exc:
                trigger_cleanup_error = exc
                LOGGER.exception("Trigger shutdown reported an error after run playback.")
                execution_error = execution_error or trigger_error or exc

        if execution_error is not None:
            export_error_text = None
            if (isinstance(trigger_cleanup_error, TriggerCompletionError)
                    and run_summary is not None):
                run_summary = run_summary.model_copy(update={
                    "trigger_log": list(trigger_backend.records),
                })
                if write_detailed_exports:
                    try:
                        write_run_artifacts(output_dir, run_spec, run_summary)
                    except Exception as export_error:
                        export_error_text = str(export_error)
                        LOGGER.exception(
                            "Corrected trigger records could not be exported after shutdown; "
                            "retaining the original execution failure and acquisition evidence."
                        )
            _finish_acquisition_after_error(
                acquisition, execution_error, records=trigger_backend.records,
                export_error=export_error_text,
                trigger_cleanup_error=trigger_cleanup_error,
            )
            raise execution_error
        assert run_summary is not None
        try:
            acquisition.record_run(run_summary)
            acquisition.finish(
                abort_reason=run_summary.abort_reason if run_summary.aborted else None,
                records=trigger_backend.records,
            )
            if write_detailed_exports and run_summary is not checkpointed_summary:
                write_run_artifacts(output_dir, run_spec, run_summary)
        except Exception as exc:
            _finish_acquisition_after_error(
                acquisition, trigger_error or exc,
                records=trigger_backend.records, export_error=str(exc),
            )
            if trigger_error is not None:
                raise trigger_error from exc
            raise
        if acquisition.evidence is not None:
            record_standalone_order(
                project_root, run_spec, run_summary, acquisition.evidence.execution_id,
            )
        return run_summary

    def execute_session(
        self,
        project_root: Path,
        session_plan: SessionPlan,
        output_dir: Path,
        *,
        participant_number: str,
        participant_session_number: int | None = None,
        participant_metadata: ParticipantMetadata | None = None,
        runtime_options: Mapping[str, object] | None = None,
        relative_output_dir: str | None = None,
    ) -> SessionExecutionSummary:
        """Run every entry in a session plan and write session-level artifacts."""

        validate_session_structure(session_plan)
        participant_metadata = (participant_metadata or ParticipantMetadata()).model_copy(deep=True)
        recording = resolve_recording_backend(runtime_options) != "null"
        verify_continuation(
            project_root, session_plan, participant=participant_number,
            visit=participant_session_number, recording=recording,
            version=(runtime_options or {}).get("studio_protocol_version_id"),
            accessible_colors=_use_accessible_fixation_colors(participant_metadata),
        )
        if not session_plan.continuation:
            session_plan = _session_plan_for_participant(session_plan, participant_metadata)
        recovery = ConditionRecoveryRecorder(
            project_root, session_plan, participant_number=participant_number,
            participant_session_number=participant_session_number,
            enabled=recording and self._bench_asset_root is None,
            accessible_colors=_use_accessible_fixation_colors(participant_metadata),
        )
        try:
            result = self._execute_session(
                project_root, session_plan, output_dir, recovery=recovery,
                participant_number=participant_number,
                participant_session_number=participant_session_number,
                participant_metadata=participant_metadata, runtime_options=runtime_options,
                relative_output_dir=relative_output_dir,
            )
        except Exception:
            if recovery.checkpoint.state == "running":
                try:
                    recovery.finish("interrupted")
                except Exception:
                    LOGGER.exception("Recovery checkpoint also failed after interruption.")
            raise
        finally:
            recovery.close()
        return result

    def _execute_session(
        self, project_root: Path, session_plan: SessionPlan, output_dir: Path, *,
        recovery: ConditionRecoveryRecorder, participant_number: str,
        participant_session_number: int | None, participant_metadata: ParticipantMetadata,
        runtime_options: Mapping[str, object] | None, relative_output_dir: str | None,
    ) -> SessionExecutionSummary:
        asset_root = self._bench_asset_root or project_root
        write_detailed_exports = _writes_detailed_exports(runtime_options)
        version = (runtime_options or {}).get("studio_protocol_version_id")
        if version is not None and not isinstance(version, str):
            raise ValueError("Invalid Studio protocol version in session launch settings.")
        acquisition = AcquisitionEvidenceRecorder(
            project_root, [entry.run_spec for entry in session_plan.ordered_entries()],
            project_id=session_plan.project_id,
            runtime_options=runtime_options, participant_number=participant_number,
            participant_session_number=participant_session_number,
            session_id=session_plan.session_id,
            participant_metadata=participant_metadata,
            execution_id=recovery.execution_id,
            session_plan=session_plan,
        )
        try:
            session_codes: dict[int, str] = {}
            for entry in session_plan.ordered_entries():
                validate_stimulus_exposure(entry.run_spec)
                validate_recording_trigger_schedule(
                    entry.run_spec, runtime_options, session_codes=session_codes,
                )
            trigger_backend, trigger_warnings = _build_and_connect_trigger_backend(runtime_options)
        except Exception as exc:
            _finish_acquisition_after_error(acquisition, exc)
            raise
        session_open = False
        trigger_cleanup_error: Exception | None = None
        trigger_evidence_export_error: str | None = None
        warnings = list(trigger_warnings)
        sharing_capture: SharingCapture | None = None
        try:
            sharing_capture = None if self._bench_asset_root else SharingCapture.begin(
                project_root, session_plan, participant_number=participant_number,
                participant_session_number=participant_session_number,
                runtime_options=runtime_options,
                execution_id=acquisition.evidence.execution_id if acquisition.evidence else None,
                participant_metadata=participant_metadata,
            )
        except Exception:
            LOGGER.warning(
                "Data sharing capture could not be initialized; local execution continues.",
                exc_info=True,
            )
            warnings.append(
                "Data sharing capture could not be initialized. Review Data Sharing settings.",
            )
        run_results: list[RunExecutionSummary] = []
        abort_reason: str | None = None
        ordered_entries = session_plan.ordered_entries()
        backward_counting = BackwardCountingSession()
        blink_recorder = AttentionalBlinkSessionRecorder(
            project_root, session_plan, participant_number=participant_number,
            participant_session_number=participant_session_number,
            participant_metadata=participant_metadata,
            pilot_mode=bool((runtime_options or {}).get("pilot_mode", False)),
        )
        has_post_questions = any(
            task.post_question_context is not None
            for entry in ordered_entries for task in entry.post_tasks
        )
        compact_task_checkpoint = (
            None
            if write_detailed_exports
            else TaskResponseCheckpoint(
                compact_task_checkpoint_path(
                    project_root,
                    participant_number=participant_number,
                    session_id=session_plan.session_id,
                    participant_session_number=participant_session_number,
                    execution_id=recovery.execution_id if has_post_questions else None,
                )
            )
        )
        compact_journal_path = (
            compact_task_checkpoint.path if compact_task_checkpoint is not None else None
        )
        journal_paths = {
            entry.run_id: (compact_journal_path if compact_journal_path is not None else
                           output_dir / entry.run_id / "task_responses.jsonl")
            for entry in ordered_entries
        }
        post_responses: PostConditionResponseRecorder | None = None
        active_post_response_run: str | None = None

        def project_post_responses() -> None:
            if (not write_detailed_exports or post_responses is None
                    or not post_responses.enabled):
                return
            try:
                post_responses.write_csv()
            except Exception as exc:
                LOGGER.warning(
                    "Post-condition response CSV could not be updated (%s); "
                    "original context and task journals are retained.", type(exc).__name__,
                )
                if _POST_RESPONSE_CSV_WARNING not in warnings:
                    warnings.append(_POST_RESPONSE_CSV_WARNING)

        def finish_post_response_entry(state: Literal["completed", "aborted", "error"]) -> None:
            nonlocal active_post_response_run
            if post_responses is not None and active_post_response_run is not None:
                post_responses.finish_entry(active_post_response_run, state=state)
                active_post_response_run = None
                project_post_responses()

        def start_post_response_module(run_id: str, task_id: str) -> None:
            if post_responses is not None and post_responses.enabled:
                post_responses.start_module(run_id, task_id)

        def session_result(
            results: list[RunExecutionSummary], reason: str | None,
        ) -> SessionExecutionSummary:
            return SessionExecutionSummary(
                schema_version=(
                    "1.5.0" if session_plan.ordering_policy in BLOCK_ORDERING_POLICIES else
                    "1.4.0" if session_plan.ordering_policy is not None else
                    "1.3.0" if session_plan.randomization_seeds is not None else "1.2.0"
                ),
                project_id=session_plan.project_id,
                session_id=session_plan.session_id,
                engine_name=self._engine.engine_id,
                run_mode=_run_mode(),
                participant_number=participant_number,
                participant_session_number=participant_session_number,
                participant_metadata=participant_metadata or ParticipantMetadata(),
                random_seed=session_plan.random_seed,
                randomization_mode=session_plan.randomization_mode,
                randomization_modes=session_plan.randomization_modes,
                randomization_seeds=session_plan.randomization_seeds,
                randomization_algorithm_version=session_plan.randomization_algorithm_version,
                ordering_policy=session_plan.ordering_policy,
                started_at=results[0].started_at if results else None,
                finished_at=results[-1].finished_at if results else None,
                total_condition_count=session_plan.total_runs,
                completed_condition_count=sum(0 if result.aborted else 1 for result in results),
                aborted=reason is not None,
                abort_reason=reason,
                warnings=warnings,
                runtime_metadata=_pick_session_runtime_metadata(results) or RuntimeMetadata(
                    engine_name=self._engine.engine_id,
                    recording=recording_snapshot(runtime_options),
                    test_mode=bool((runtime_options or {}).get("experiment_test_mode", False)),
                    pilot_mode=bool((runtime_options or {}).get("pilot_mode", False)),
                ),
                realized_block_orders=[
                    list(block.condition_order) for block in session_plan.blocks
                ],
                run_results=results,
                output_dir=relative_output_dir if write_detailed_exports else None,
            )

        compact_run_paths: set[Path] = set()

        def checkpoint_results(results: list[RunExecutionSummary]) -> None:
            acquisition.record_run(results[-1])
            if write_detailed_exports:
                completed = results[-1]
                original = next(
                    entry for entry in ordered_entries if entry.run_id == completed.run_id
                )
                write_run_artifacts(output_dir / completed.run_id, original.run_spec, completed)
            else:
                compact_run_paths.add(
                    write_compact_run_checkpoint(project_root, results[-1]),
                )
            if self._bench_asset_root is not None:
                return
            capture_participant_results(
                project_root, session_plan, session_result(results, None), finalized=False,
                journal_paths=journal_paths, execution_id=recovery.execution_id,
                protocol_version_id=version,
            )

        execution_error: Exception | None = None
        trigger_error: TriggerEmissionError | None = None
        running_post_tasks = False
        running_pre_tasks = False
        task_checkpoint: TaskResponseCheckpoint | None = None
        active_entry: SessionEntry | None = None

        try:
            post_responses = PostConditionResponseRecorder(
                project_root, session_plan, participant_number=participant_number,
                participant_session_number=participant_session_number,
                execution_id=recovery.execution_id, journal_paths=journal_paths,
            )
            if self._bench_asset_root is None:
                capture_participant_results(
                    project_root, session_plan, session_result([], None), finalized=False,
                    journal_paths=journal_paths, execution_id=recovery.execution_id,
                    protocol_version_id=version,
                )
            self._engine.open_session(runtime_options=runtime_options)
            session_open = True
            write_masking_plan_checkpoint(
                project_root, session_plan, participant_number=participant_number,
                participant_session_number=participant_session_number,
            )
            if ordered_entries:
                _validate_configured_display_resolution(self._engine, ordered_entries[0].run_spec)
                tutorial_spec = next(
                    (e.run_spec for e in ordered_entries
                     if e.run_spec.fixation.participant_tutorial_enabled),
                    ordered_entries[0].run_spec,
                )
                link = session_plan.continuation
                if link:
                    acquisition.mark_session(trigger_backend, LINKED_RESTART_CODE)
                tutorial_outcome = (
                    self._show_participant_tutorial(tutorial_spec, asset_root)
                    if not link or link.repeat_tutorial else _TutorialOutcome()
                )
                warnings.extend(tutorial_outcome.warnings)
                if tutorial_outcome.aborted:
                    abort_reason = "Session aborted during the participant tutorial."
            for entry in ordered_entries:
                if abort_reason is not None:
                    break
                native_scene = entry.run_spec.scene_stream is not None
                active_entry = entry
                recovery.start_run(
                    entry.run_id, playback_armed=native_scene, has_pre_tasks=bool(entry.pre_tasks),
                )
                acquisition.start_run(entry.run_id, len(trigger_backend.records))
                _validate_configured_display_resolution(self._engine, entry.run_spec)
                if entry.run_spec.scene_stream is not None:
                    self._engine.prepare_condition(
                        entry.run_spec, asset_root, runtime_options=runtime_options,
                    )
                blink_recorder.start_entry(entry)
                if task_checkpoint is not None:
                    task_checkpoint.close()
                task_checkpoint = TaskResponseCheckpoint(
                    journal_paths[entry.run_id],
                    on_response=blink_recorder.record_response,
                )
                if post_responses.enabled:
                    post_responses.start_entry(entry.run_id)
                    active_post_response_run = entry.run_id
                running_pre_tasks = True
                pre_task_outcome = run_task_modules(
                    self._engine,
                    entry.pre_tasks,
                    project_root=asset_root,
                    run_spec=entry.run_spec,
                    block_index=entry.block_index,
                    global_order_index=entry.global_order_index,
                    checkpoint=task_checkpoint,
                    backward_counting=backward_counting,
                )
                running_pre_tasks = False
                if pre_task_outcome.aborted:
                    task_checkpoint.flush()
                    run_summary = _build_start_aborted_summary(
                        entry.run_spec,
                        engine_name=self._engine.engine_id,
                        runtime_options=runtime_options,
                        participant_number=participant_number,
                        participant_metadata=participant_metadata,
                        warnings=(),
                        abort_reason=pre_task_outcome.abort_reason
                        or "Session aborted during pre-condition tasks.",
                    ).model_copy(
                        update={
                            "session_id": session_plan.session_id,
                            "participant_session_number": participant_session_number,
                            "task_responses": list(pre_task_outcome.responses),
                            "task_flow_completed": False,
                            "task_flow_aborted": True,
                            "task_abort_stage": "pre_condition",
                            "task_abort_id": _last_task_id(pre_task_outcome.responses),
                            "task_abort_reason": pre_task_outcome.abort_reason
                            or "Session aborted during pre-condition tasks.",
                            "output_dir": (
                                f"{relative_output_dir}/{entry.run_id}"
                                if write_detailed_exports and relative_output_dir is not None
                                else None
                            ),
                        }
                    )
                    run_results.append(run_summary)
                    abort_reason = run_summary.abort_reason
                    if write_detailed_exports:
                        write_run_artifacts(
                            output_dir / entry.run_id,
                            entry.run_spec,
                            run_summary,
                        )
                    post_responses.playback_finished(entry.run_id, completed=False)
                    finish_post_response_entry("aborted")
                    break
                # Native authored tasks can end in a timed fixation immediately followed
                # by prepared frame zero. Persist intent before those tasks, never fsync
                # in that interval; "armed" deliberately does not claim observed playback.
                if not native_scene and entry.pre_tasks and entry.show_condition_start_gate:
                    recovery.stage("transition")
                if entry.show_condition_start_gate and self._show_transition(
                    entry,
                    session_plan,
                    runtime_options=runtime_options,
                ):
                    abort_reason = (
                        f"Session aborted during the transition screen before run '{entry.run_id}'."
                    )
                    post_responses.playback_finished(entry.run_id, completed=False)
                    finish_post_response_entry("aborted")
                    if not pre_task_outcome.responses:
                        break
                    run_summary = _build_start_aborted_summary(
                        entry.run_spec,
                        engine_name=self._engine.engine_id,
                        runtime_options=runtime_options,
                        participant_number=participant_number,
                        participant_metadata=participant_metadata,
                        warnings=(),
                        abort_reason=abort_reason,
                    ).model_copy(
                        update={
                            "session_id": session_plan.session_id,
                            "participant_session_number": participant_session_number,
                            "task_responses": list(pre_task_outcome.responses),
                            "task_flow_completed": False,
                            "output_dir": (
                                f"{relative_output_dir}/{entry.run_id}"
                                if write_detailed_exports and relative_output_dir is not None
                                else None
                            ),
                        }
                    )
                    run_results.append(run_summary)
                    if write_detailed_exports:
                        write_run_artifacts(
                            output_dir / entry.run_id,
                            entry.run_spec,
                            run_summary,
                        )
                    break

                run_relative_output_dir = (
                    f"{relative_output_dir}/{entry.run_id}"
                    if write_detailed_exports and relative_output_dir is not None
                    else None
                )
                trigger_start_index = len(trigger_backend.records)
                if not native_scene:
                    recovery.stage("playback")
                playback_completed = False
                try:
                    run_summary = self._play_condition(
                        entry.run_spec,
                        asset_root,
                        participant_number=participant_number,
                        visit=participant_session_number,
                        session_id=session_plan.session_id,
                        runtime_options=runtime_options,
                        trigger_backend=trigger_backend,
                    )
                except TriggerEmissionError as exc:
                    trigger_error = exc
                    run_summary = _build_trigger_aborted_summary(
                        entry.run_spec,
                        engine_name=self._engine.engine_id,
                        runtime_options=runtime_options,
                        participant_number=participant_number,
                        participant_metadata=participant_metadata,
                        warnings=(),
                        trigger_backend=trigger_backend,
                        trigger_start_index=trigger_start_index,
                        abort_reason=(
                            "Trigger output failed during condition playback: "
                            f"{exc}"
                        ),
                        relative_output_dir=run_relative_output_dir,
                        session_id=session_plan.session_id,
                    )
                else:
                    playback_completed = not run_summary.aborted
                    run_summary, trigger_error = _finish_playback_trigger_output(
                        run_summary, trigger_backend,
                    )
                    if run_summary.aborted and trigger_error is None:
                        try:
                            acquisition.mark_session(trigger_backend, EARLY_STOP_CODE)
                        except TriggerEmissionError as exc:
                            # Keep the partial frames and responses even if the stop byte failed.
                            trigger_error = exc
                            run_summary = run_summary.model_copy(update={
                                "abort_reason": f"{run_summary.abort_reason or 'Stopped'}. {exc}",
                            })
                    run_summary = self._finalize_run_summary(
                        run_summary,
                        entry.run_spec,
                        runtime_options=runtime_options,
                        relative_output_dir=run_relative_output_dir,
                        session_id=session_plan.session_id,
                        participant_number=participant_number,
                        participant_metadata=participant_metadata,
                        trigger_backend=trigger_backend,
                        trigger_start_index=trigger_start_index,
                        warnings=(),
                    )
                task_checkpoint.flush()
                task_summary_update: dict[str, object] = {
                    "task_responses": list(pre_task_outcome.responses),
                    "participant_session_number": participant_session_number,
                }
                if not run_summary.aborted or entry.post_tasks:
                    task_summary_update["task_flow_completed"] = False
                run_summary = run_summary.model_copy(update=task_summary_update)
                run_results.append(run_summary)
                checkpoint_results(run_results)
                post_responses.playback_finished(entry.run_id, completed=playback_completed)
                if playback_completed or trigger_error is None:
                    recovery.playback_finished(entry.run_id, aborted=not playback_completed)
                running_post_tasks = True
                run_summary = backward_counting.finish_run(
                    run_summary, entry.run_spec, checkpoint=task_checkpoint.append,
                )
                run_results[-1] = run_summary
                blink_recorder.update_run(run_summary)
                if not run_summary.aborted:
                    post_task_outcome = run_task_modules(
                        self._engine,
                        entry.post_tasks,
                        project_root=asset_root,
                        run_spec=entry.run_spec,
                        block_index=entry.block_index,
                        global_order_index=entry.global_order_index,
                        response_start_index=len(run_summary.task_responses),
                        checkpoint=task_checkpoint,
                        backward_counting=backward_counting,
                        terminal=entry.run_spec.scene_stream is not None,
                        on_module_start=partial(start_post_response_module, entry.run_id),
                    )
                    task_checkpoint.flush()
                    update: dict[str, object] = {
                        "task_flow_completed": not post_task_outcome.aborted,
                        "task_responses": [
                            *run_summary.task_responses,
                            *post_task_outcome.responses,
                        ],
                    }
                    if post_task_outcome.aborted:
                        post_abort_reason = post_task_outcome.abort_reason or (
                            f"Session aborted during post-condition tasks after run "
                            f"'{entry.run_id}'."
                        )
                        update.update(
                            {
                                "task_flow_completed": False,
                                "task_flow_aborted": True,
                                "task_abort_stage": "post_condition",
                                "task_abort_id": _last_task_id(
                                    post_task_outcome.responses
                                ),
                                "task_abort_reason": post_abort_reason,
                            }
                        )
                    run_summary = run_summary.model_copy(update=update)
                    if post_task_outcome.aborted:
                        abort_reason = post_abort_reason
                running_post_tasks = False
                previous_feedback_summary = _latest_fixation_task_summary(run_results[:-1])
                warnings.extend(run_summary.warnings)
                run_results[-1] = run_summary
                checkpoint_results(run_results)
                finish_post_response_entry(
                    "error" if trigger_error is not None else
                    "aborted" if abort_reason is not None or run_summary.aborted else "completed"
                )

                if abort_reason is not None:
                    break
                if run_summary.aborted:
                    abort_reason = run_summary.abort_reason or f"Run '{entry.run_id}' was aborted."
                    break

                recovery.stage("feedback")
                if self._show_condition_feedback(
                    entry.run_spec,
                    run_summary,
                    previous_summary=previous_feedback_summary,
                ):
                    abort_reason = (
                        f"Session aborted during the condition feedback screen after run "
                        f"'{entry.run_id}'."
                    )
                    break

                if (not session_plan.authored_task_flow
                        and self._show_block_break(entry, session_plan, recovery)):
                    abort_reason = (
                        f"Session aborted during the inter-block break after block "
                        f"{entry.block_index + 1}."
                    )
                    break

            if abort_reason is None and not session_plan.authored_task_flow:
                recovery.stage("between_conditions")
                completion_aborted = self._engine.show_completion_screen(
                    completed_condition_count=len(run_results),
                    total_condition_count=session_plan.total_runs,
                    was_aborted=False,
                )
                if completion_aborted:
                    abort_reason = "Session aborted while showing the completion screen."
            if abort_reason is not None and trigger_error is None:
                acquisition.mark_session(trigger_backend, EARLY_STOP_CODE)
        except Exception as exc:
            execution_error = trigger_error or exc
            if trigger_error is not None:
                LOGGER.exception("Result processing also failed after trigger interruption.")
        finally:
            try:
                if task_checkpoint is not None:
                    try:
                        task_checkpoint.flush()
                    finally:
                        task_checkpoint.close()
            except Exception as exc:
                if execution_error is None:
                    execution_error = trigger_error or exc
                else:
                    LOGGER.exception("Task checkpoint also failed after session interruption.")
            try:
                if session_open:
                    self._engine.close_session()
            except Exception as exc:
                if execution_error is None:
                    execution_error = trigger_error or exc
                else:
                    LOGGER.exception("Engine cleanup also failed after session interruption.")
            finally:
                try:
                    trigger_backend.close()
                except Exception as exc:
                    trigger_cleanup_error = exc
                    LOGGER.exception("Trigger shutdown reported an error after session playback.")
                    if execution_error is None:
                        execution_error = trigger_error or exc

        if execution_error is not None and active_entry is not None and task_checkpoint is not None:
            prior = (run_results[-1] if run_results
                     and run_results[-1].run_id == active_entry.run_id else None)
            if isinstance(trigger_cleanup_error, TriggerCompletionError) and prior is not None:
                prior = prior.model_copy(update={
                    "trigger_log": list(trigger_backend.records[trigger_start_index:]),
                })
                run_results[-1] = prior
            try:
                reconciled = task_checkpoint.reconcile_run_responses(
                    active_entry.run_id, list(prior.task_responses) if prior is not None else [],
                )
            except (OSError, ValueError) as journal_error:
                LOGGER.warning(
                    "Submitted task responses could not be reconciled (%s); "
                    "the original journal is retained.", type(journal_error).__name__,
                )
                warnings.append(
                    "Submitted task responses need review in the retained task journal "
                    "before rebuilding responses."
                )
                if isinstance(trigger_cleanup_error, TriggerCompletionError) and prior is not None:
                    try:
                        checkpoint_results(run_results)
                    except Exception as checkpoint_error:
                        trigger_evidence_export_error = str(checkpoint_error)
                        LOGGER.warning(
                            "Corrected trigger records could not be exported after shutdown; "
                            "the original task journal and acquisition evidence are retained.",
                            exc_info=True,
                        )
            else:
                if prior is not None or reconciled:
                    partial_summary = prior or _build_start_aborted_summary(
                        active_entry.run_spec, engine_name=self._engine.engine_id,
                        runtime_options=runtime_options, participant_number=participant_number,
                        participant_metadata=participant_metadata, warnings=(),
                        abort_reason="Session interrupted before playback returned a result.",
                    )
                    updates: dict[str, object] = {
                        "session_id": session_plan.session_id,
                        "participant_session_number": participant_session_number,
                        "task_responses": reconciled,
                    }
                    if running_pre_tasks or running_post_tasks:
                        updates.update(
                            task_flow_completed=False, task_flow_aborted=True,
                            task_abort_stage=("post_condition" if running_post_tasks
                                              else "pre_condition"),
                            task_abort_id=None,
                            task_abort_reason=(
                                f"{type(execution_error).__name__}: {execution_error}"
                            ),
                        )
                    partial_summary = partial_summary.model_copy(update=updates)
                    if prior is None:
                        run_results.append(partial_summary)
                    else:
                        run_results[-1] = partial_summary
                    try:
                        checkpoint_results(run_results)
                    except Exception as checkpoint_error:
                        if isinstance(trigger_cleanup_error, TriggerCompletionError):
                            trigger_evidence_export_error = str(checkpoint_error)
                        LOGGER.warning(
                            "Partial task result checkpoint could not be updated (%s); "
                            "the primary runtime error and original journal are retained.",
                            type(checkpoint_error).__name__,
                        )
                        warnings.append(
                            "Detailed task results could not be refreshed after interruption. "
                            "Submitted answers remain in the original task journal."
                        )

        if post_responses is not None and post_responses.enabled:
            state: Literal["completed", "aborted", "error"] = (
                "error" if execution_error is not None or trigger_error is not None else
                "aborted" if abort_reason is not None else "completed"
            )
            try:
                finish_post_response_entry(state)
                post_responses.finish_session(state=state)
            except Exception as context_error:
                if execution_error is None:
                    execution_error = context_error
                else:
                    LOGGER.warning(
                        "Post-condition response context could not be finalized (%s); "
                        "original task journals are retained.", type(context_error).__name__,
                    )
            project_post_responses()

        if execution_error is not None:
            abort_reason = (
                "Session interrupted: "
                + _execution_error_details(execution_error, trigger_cleanup_error)
            )
        if abort_reason is None and execution_error is None and trigger_error is None:
            recovery.stage("finalizing")
        session_summary = session_result(run_results, abort_reason)
        if sharing_capture is not None:
            try:
                sharing_capture.terminal(session_summary)
            except Exception:
                LOGGER.warning(
                    "Data sharing completion proof could not be saved; "
                    "local finalization continues.",
                    exc_info=True,
                )
                warnings.append(
                    "Data sharing completion proof could not be saved. Report retained for review.",
                )
        try:
            for result in run_results:
                acquisition.record_run(result)
            acquisition.finish(
                abort_reason=abort_reason,
                interrupted=execution_error is not None,
                records=trigger_backend.records,
                export_error=trigger_evidence_export_error,
            )
            compact_summary_path = (
                None if write_detailed_exports
                else write_compact_session_checkpoint(project_root, session_summary)
            )
            if write_detailed_exports:
                write_session_artifacts(output_dir, session_plan, session_summary)
            if self._bench_asset_root is not None:
                # Detailed observations and the acquisition receipt are sufficient.
                # Do not create research journals, workbooks or a Toolbox handoff.
                if execution_error is not None:
                    raise execution_error
                if trigger_error is not None:
                    raise trigger_error
                return session_summary
            append_session_condition_history(
                project_root, session_plan, session_summary, refresh_reports=False,
            )
            if not write_detailed_exports:
                append_compact_task_responses(project_root, session_plan, session_summary)
            capture_participant_results(
                project_root, session_plan, session_summary, journal_paths=journal_paths,
                protocol_version_id=version,
                execution_id=recovery.execution_id,
            )
            blink_recorder.finish(
                session_summary, output_dir=output_dir if write_detailed_exports else None,
            )
            if sharing_capture is not None:
                try:
                    sharing_capture.research_committed()
                except Exception:
                    LOGGER.warning(
                        "Completed data sharing report could not be queued; "
                        "local results remain saved.",
                        exc_info=True,
                    )
                    warnings.append(
                        "Data sharing report could not be queued. Review Data Sharing and retry.",
                    )
            if execution_error is None and trigger_error is None:
                acquisition.write_completed_handoff(session_plan)
            else:
                # Preserve any secondary report failure alongside the primary error.
                write_participant_summary(project_root)
        except Exception as export_error:
            if self._bench_asset_root is not None and (
                export_error is execution_error or export_error is trigger_error
            ):
                # The receipt and detailed export already succeeded.
                raise
            if post_responses is not None and post_responses.enabled:
                try:
                    post_responses.finish_session(state="error")
                except Exception as context_error:
                    LOGGER.warning(
                        "Post-condition response context could not retain finalization failure "
                        "(%s); original task journals are retained.", type(context_error).__name__,
                    )
                project_post_responses()
            _finish_acquisition_after_error(
                acquisition, execution_error or trigger_error or export_error,
                records=trigger_backend.records, export_error=str(export_error),
                trigger_cleanup_error=trigger_cleanup_error,
            )
            if execution_error is not None:
                LOGGER.exception("Result finalization also failed after session interruption.")
                raise execution_error from export_error
            if trigger_error is not None:
                raise trigger_error from export_error
            raise

        # A diagnostic failure must not change an already committed acquisition.
        record_session_orders(project_root, session_plan, session_summary, recovery.execution_id)
        if execution_error is not None:
            raise execution_error
        if trigger_error is not None:
            try:
                recovery.finish("interrupted")
            except Exception as recovery_error:
                raise trigger_error from recovery_error
            return session_summary

        # The research rows and recording receipt are committed. A failure to
        # regenerate a workbook or remove a checkpoint must still surface, but
        # cannot retroactively interrupt playback or invalidate its evidence.
        if session_summary.aborted and (
            session_plan.continuation or (runtime_options or {}).get("retain_stopped_session")
        ):
            recovery.finish("stopped")
        else:
            recovery.finish("cancelled" if session_summary.aborted else "completed")
        write_participant_summary(project_root)
        if compact_summary_path is not None:
            compact_summary_path.unlink(missing_ok=True)
        for path in compact_run_paths:
            path.unlink(missing_ok=True)
        if compact_task_checkpoint is not None and (
            post_responses is None or not post_responses.enabled
        ):
            compact_task_checkpoint.discard()
        return session_summary

    def _finalize_run_summary(
        self,
        run_summary: RunExecutionSummary,
        run_spec: RunSpec,
        *,
        runtime_options: Mapping[str, object] | None,
        relative_output_dir: str | None,
        session_id: str | None,
        participant_number: str,
        participant_metadata: ParticipantMetadata | None,
        trigger_backend: LoggedTriggerBackend,
        trigger_start_index: int,
        warnings: list[str] | tuple[str, ...],
    ) -> RunExecutionSummary:
        scored_fixation_responses = run_summary.fixation_responses
        scored_response_log = run_summary.response_log
        fixation_task_summary = run_summary.fixation_task_summary
        if not scored_fixation_responses:
            scored_fixation_responses, scored_response_log = score_fixation_responses(
                run_spec.fixation_events,
                run_summary.response_log,
                response_key=run_spec.fixation.response_key,
                response_window_frames=run_spec.fixation.response_window_frames,
                fixation_target_onsets=run_summary.fixation_target_onsets,
                gamepad_onsets_s=run_summary.gamepad_onsets_s,
                refresh_hz=run_spec.display.refresh_hz,
                completed_frames=run_summary.completed_frames,
                scoring_enabled=(
                    run_spec.fixation.peripheral is None or run_spec.fixation.accuracy_task_enabled
                ),
            )
        if run_spec.fixation.accuracy_task_enabled and fixation_task_summary is None:
            fixation_task_summary = build_fixation_task_summary(
                scored_fixation_responses,
                scored_response_log,
                refresh_hz=run_spec.display.refresh_hz,
            )
        if not run_spec.fixation.accuracy_task_enabled:
            fixation_task_summary = None

        runtime_metadata = run_summary.runtime_metadata or RuntimeMetadata(
            engine_name=self._engine.engine_id,
            display_index=_coerce_int(runtime_options, "display_index"),
            fullscreen=bool((runtime_options or {}).get("fullscreen", True)),
            requested_refresh_hz=run_spec.display.refresh_hz,
        )
        if runtime_metadata.actual_refresh_hz is None:
            estimated_refresh_hz = _estimate_refresh_hz(run_summary.frame_intervals)
            if estimated_refresh_hz is not None:
                runtime_metadata = runtime_metadata.model_copy(
                    update={"actual_refresh_hz": estimated_refresh_hz}
                )
        runtime_metadata = runtime_metadata.model_copy(
            update={
                "recording": recording_snapshot(runtime_options),
                "test_mode": bool((runtime_options or {}).get("experiment_test_mode", False)),
                "pilot_mode": bool((runtime_options or {}).get("pilot_mode", False)),
                "fixation_rt_scoring_source": _fixation_rt_scoring_source(
                    run_spec,
                    scored_fixation_responses,
                )
            }
        )

        trigger_log = list(run_summary.trigger_log)
        if not trigger_log:
            trigger_log = list(trigger_backend.records[trigger_start_index:])

        combined_warnings = list(warnings) + list(run_summary.warnings)
        return run_summary.model_copy(
            update={
                "schema_version": "1.3.0" if run_spec.randomization is not None else
                run_summary.schema_version,
                "randomization": run_spec.randomization,
                "session_id": session_id,
                "engine_name": self._engine.engine_id,
                "run_mode": _run_mode(),
                "participant_number": participant_number,
                "participant_metadata": participant_metadata or ParticipantMetadata(),
                "warnings": combined_warnings,
                "runtime_metadata": runtime_metadata,
                "fixation_responses": scored_fixation_responses,
                "fixation_task_summary": fixation_task_summary,
                "response_log": scored_response_log,
                "trigger_log": trigger_log,
                "output_dir": run_summary.output_dir or relative_output_dir,
            }
        )

    def _show_transition(
        self,
        entry: SessionEntry,
        session_plan: SessionPlan,
        *,
        runtime_options: Mapping[str, object] | None,
    ) -> bool:
        heading = f"Condition {entry.global_order_index + 1} of {session_plan.total_runs}"
        body_parts = [
            f"Block {entry.block_index + 1}, item {entry.index_within_block + 1}",
        ]
        if entry.run_spec.condition.instructions_text:
            body_parts.insert(0, entry.run_spec.condition.instructions_text)

        continue_key = "space"
        return self._engine.show_transition_screen(
            heading=heading,
            body="\n\n".join(body_parts),
            countdown_seconds=None,
            continue_key=continue_key,
            continue_prompt=(
                "Press space when you're ready to continue."
                if isinstance(entry.run_spec.attentional_blink, AttentionalBlinkStreamRunSpec)
                else "Press Space to begin."
            ),
        )

    def _show_run_start(
        self,
        run_spec: RunSpec,
    ) -> bool:
        heading = "Condition 1 of 1"
        return self._engine.show_transition_screen(
            heading=heading,
            body=run_spec.condition.instructions_text,
            countdown_seconds=None,
            continue_key="space",
            continue_prompt=(
                "Press space when you're ready to continue."
                if isinstance(run_spec.attentional_blink, AttentionalBlinkStreamRunSpec)
                else "Press Space to begin."
            ),
        )

    def _show_participant_tutorial(self, run_spec: RunSpec, project_root: Path) -> _TutorialOutcome:
        fixation = run_spec.fixation
        if not fixation.accuracy_task_enabled or not fixation.participant_tutorial_enabled:
            return _TutorialOutcome()

        settings = fixation.tutorial
        if settings and settings.cross and fixation.peripheral is None:
            fixation = fixation.model_copy(update=settings.cross.model_dump())
            run_spec = run_spec.model_copy(update={"fixation": fixation})
        rounds = settings.rounds if settings else 1
        while True:
            rounds -= 1
            outcome = self._practice_round(run_spec, project_root, more=rounds > 0)
            if outcome.aborted or outcome.warnings:
                return outcome
            if outcome.repeat:
                rounds += 1
            if not rounds:
                return outcome

    def _practice_round(
        self, run_spec: RunSpec, project_root: Path, *, more: bool,
    ) -> _TutorialOutcome:
        fixation = run_spec.fixation
        settings = fixation.tutorial

        response_key_label = _format_key_label(fixation.response_key)
        if button := fixation_button_name():
            response_key_label += f" or {button} on the controller"
        task = fixation.peripheral
        instructions = _peripheral_instructions(task, response_key_label) if task else ""
        practice = _practice_cues(task) if task else ()
        aborted = self._engine.show_transition_screen(
            heading="Participant tutorial",
            body=(
                ((settings.instructions + "\n\n" if settings and settings.instructions else "")
                 + instructions) if task else
                f"{settings.instructions}\n\n"
                f"Press {response_key_label} when the cross changes colors."
                if settings and settings.instructions else
                "Thank you for participating in our experiment today! Your task is to "
                f"press {response_key_label} when the cross changes colors. Ready to "
                "try it?"
            ),
            countdown_seconds=None,
            continue_key="space",
            continue_prompt="Press Space to continue.",
        )
        if aborted:
            return _TutorialOutcome(aborted=True)

        run_attempt = self._engine.run_fixation_tutorial_attempt
        if settings and settings.use_condition_images and run_spec.supports_tutorial_images:
            run_attempt = partial(run_attempt, project_root=project_root)
        attempt_count = 0
        total_hit_count = 0
        miss_count = 0
        hit_rts: list[float] = []
        while total_hit_count < _TUTORIAL_REQUIRED_SUCCESSES:
            cue = practice[total_hit_count] if practice else None
            if cue is None:
                result = run_attempt(
                    run_spec, target_delay_seconds=_TUTORIAL_TARGET_DELAY_SECONDS,
                )
            else:
                result = run_attempt(
                    run_spec, target_delay_seconds=_TUTORIAL_TARGET_DELAY_SECONDS, practice_cue=cue,
                )
            attempt_count += 1
            if result.aborted:
                return _TutorialOutcome(aborted=True)
            should_press = cue is None or cue.role == "target"
            if result.hit == should_press:
                total_hit_count += 1
                if result.hit and result.reaction_time_s is not None:
                    hit_rts.append(result.reaction_time_s)
                if total_hit_count < _TUTORIAL_REQUIRED_SUCCESSES:
                    prompt = (
                        "Great job! Let's try this again."
                        if total_hit_count == 1
                        else "Great! Let's practice one more time." if more
                        else "Great! Let's practice one more time, then we'll start the experiment."
                    )
                    if cue is not None:
                        prompt = ("Correct. You responded to a target." if should_press else
                                  "Correct. You waited through a distractor.")
                    if self._engine.show_transition_screen(
                        heading=prompt,
                        body=None,
                        countdown_seconds=None,
                        continue_key="space",
                        continue_prompt="Press Space to continue.",
                    ):
                        return _TutorialOutcome(aborted=True)
                continue

            miss_count += 1
            if miss_count == _TUTORIAL_REMINDER_MISS_THRESHOLD:
                if self._show_tutorial_reminder(response_key_label, instructions):
                    return _TutorialOutcome(aborted=True)
                continue
            if miss_count == _TUTORIAL_RESEARCHER_CHECK_MISS_THRESHOLD:
                if self._show_tutorial_researcher_check():
                    return _TutorialOutcome(aborted=True)
                return _TutorialOutcome(warnings=(_TUTORIAL_INCOMPLETE_WARNING,))
            if self._show_tutorial_miss_cooldown(instructions, should_press):
                return _TutorialOutcome(aborted=True)

        accuracy_percent = (total_hit_count / attempt_count) * 100.0
        mean_rt_text = _format_tutorial_mean_rt(hit_rts)
        body = (
            f"Your tutorial accuracy was {accuracy_percent:.0f}% "
            f"({total_hit_count}/{attempt_count}).\n"
            f"Your average reaction time was {mean_rt_text}.\n\n"
        )
        if not more and settings and settings.allow_repeat:
            answer = self._engine.render_task_step(ResolvedTaskStep(
                task_id="__tutorial__", step_id="repeat", kind="instruction",
                response_kind="continue", allowed_keys=("space", "r"),
                heading="Tutorial complete.",
                body=body + "Press R to repeat the tutorial or Space to begin the experiment.",
                show_footer=False,
            ), project_root)
            return _TutorialOutcome(aborted=answer.aborted, repeat=answer.key == "r")
        body += (
            "Press Space for the next practice round." if more else
            "You're now ready to begin the experiment. When you're ready, please press "
            "Space to continue."
        )
        if self._engine.show_transition_screen(
            heading="Tutorial complete.",
            body=body,
            countdown_seconds=None,
            continue_key="space",
            continue_prompt=None,
        ):
            return _TutorialOutcome(aborted=True)
        return _TutorialOutcome()

    def _show_tutorial_miss_cooldown(self, instructions: str, should_press: bool) -> bool:
        heading = "Please press the response key when you see the cross change colors."
        if instructions:
            heading = "That was a target." if should_press else "That was a distractor."
        return self._engine.show_transition_screen(
            heading=heading,
            body=instructions or None,
            countdown_seconds=_TUTORIAL_MISS_COOLDOWN_SECONDS,
            continue_key=None,
            continue_prompt=None,
        )

    def _show_tutorial_reminder(self, response_key_label: str, instructions: str) -> bool:
        body = instructions or (
            "Please keep your eyes on the cross in the center of the screen.\n\n"
            f"When the cross changes colors, press {response_key_label} as quickly as you can.\n\n"
            "Only press when the center cross changes colors.\n\n"
            "If you are unsure what to do, please ask the researcher now."
        )
        return self._engine.show_transition_screen(
            heading="Let's pause for a quick reminder.",
            body=body,
            countdown_seconds=None,
            continue_key="space",
            continue_prompt="Press Space to try the practice again.",
        )

    def _show_tutorial_researcher_check(self) -> bool:
        body = (
            "The participant has missed several tutorial practice attempts.\n\n"
            "Researcher: confirm the participant understands the fixation task before "
            "continuing. Press Space to continue the experiment without completing the "
            "tutorial, or press Escape to abort this launch."
        )
        return self._engine.show_transition_screen(
            heading=RESEARCHER_CHECK_HEADING,
            body=body,
            countdown_seconds=None,
            continue_key="space",
            continue_prompt="Researcher: press Space to continue, or Escape to abort.",
        )

    def _show_block_break(
        self,
        entry: SessionEntry,
        session_plan: SessionPlan,
        recovery: ConditionRecoveryRecorder,
    ) -> bool:
        if session_plan.ordering_policy in BLOCK_ORDERING_POLICIES:
            return False
        if entry.block_index >= session_plan.block_count - 1:
            return False
        block = session_plan.blocks[entry.block_index]
        if entry.index_within_block != len(block.entries) - 1:
            return False
        recovery.stage("between_conditions")
        return self._engine.show_block_break_screen(
            completed_block_index=entry.block_index,
            total_block_count=session_plan.block_count,
            next_block_index=entry.block_index + 1,
        )

    def _show_condition_feedback(
        self,
        run_spec: RunSpec,
        run_summary: RunExecutionSummary,
        *,
        previous_summary: FixationTaskSummary | None = None,
    ) -> bool:
        if not run_spec.fixation.accuracy_task_enabled:
            return False
        summary = run_summary.fixation_task_summary
        if summary is None:
            return False
        return self._engine.show_condition_feedback_screen(
            heading="Condition complete.",
            body=_format_condition_feedback(
                summary, previous_summary=previous_summary,
                selective=bool(run_spec.fixation.peripheral
                               and run_spec.fixation.peripheral.rule != "any"),
            ),
            continue_key="space",
        )


def _coerce_int(runtime_options: Mapping[str, object] | None, key: str) -> int | None:
    value = (runtime_options or {}).get(key)
    return value if isinstance(value, int) else None


def _session_plan_for_participant(
    session_plan: SessionPlan,
    participant_metadata: ParticipantMetadata | None,
) -> SessionPlan:
    if not _use_accessible_fixation_colors(participant_metadata):
        return session_plan
    return session_plan.model_copy(
        update={
            "blocks": [
                block.model_copy(
                    update={
                        "entries": [
                            entry.model_copy(
                                update={
                                    "run_spec": _run_spec_with_accessible_fixation_colors(
                                        entry.run_spec
                                    )
                                }
                            )
                            for entry in block.entries
                        ]
                    }
                )
                for block in session_plan.blocks
            ]
        }
    )


def _run_spec_for_participant(
    run_spec: RunSpec,
    participant_metadata: ParticipantMetadata | None,
) -> RunSpec:
    if not _use_accessible_fixation_colors(participant_metadata):
        return run_spec
    return _run_spec_with_accessible_fixation_colors(run_spec)


def _use_accessible_fixation_colors(
    participant_metadata: ParticipantMetadata | None,
) -> bool:
    return participant_metadata is not None and participant_metadata.colorblind is True


def _run_spec_with_accessible_fixation_colors(run_spec: RunSpec) -> RunSpec:
    fixation = run_spec.fixation.model_copy(
        update={
            "default_color": _ACCESSIBLE_FIXATION_DEFAULT_COLOR,
            "target_color": _ACCESSIBLE_FIXATION_TARGET_COLOR,
        }
    )
    if fixation.tutorial and fixation.tutorial.cross:
        cross = fixation.tutorial.cross.model_copy(update={
            "default_color": _ACCESSIBLE_FIXATION_DEFAULT_COLOR,
            "target_color": _ACCESSIBLE_FIXATION_TARGET_COLOR,
        })
        fixation = fixation.model_copy(update={
            "tutorial": fixation.tutorial.model_copy(update={"cross": cross}),
        })
    return run_spec.model_copy(update={"fixation": fixation})


def _finish_playback_trigger_output(
    summary: RunExecutionSummary, backend: LoggedTriggerBackend,
) -> tuple[RunExecutionSummary, TriggerEmissionError | None]:
    """Finish marker output without discarding results already returned by playback."""

    try:
        backend.finish_pending_output()
        _finish_triggerbox_pulse(backend)
    except TriggerEmissionError as error:
        return summary.model_copy(update={
            "aborted": True,
            "abort_reason": f"Trigger output failed after condition playback: {error}",
        }), error
    return summary, None


def _finish_triggerbox_pulse(backend: LoggedTriggerBackend) -> None:
    """Finish asynchronous resets between conditions, outside timed presentation."""

    if backend.backend_name in (
        "brainproducts_triggerbox", "brainproducts_parallel", "egi_din", "ant_mylab_ttl",
    ):
        try:
            backend.reset()
        except Exception as exc:
            device = {"egi_din": "EGI DIN", "ant_mylab_ttl": "ANT eego mylab TTL"}.get(
                backend.backend_name, "Brain Products",
            )
            raise TriggerEmissionError(f"{device} pulse reset failed: {exc}") from exc


def _build_and_connect_trigger_backend(
    runtime_options: Mapping[str, object] | None,
) -> tuple[LoggedTriggerBackend, list[str]]:
    """Create and open the trigger backend before the engine session starts."""

    try:
        validate_timing_options(runtime_options or {})
    except ValueError as exc:
        raise PreflightError(str(exc)) from exc
    trigger_backend: LoggedTriggerBackend | None = None
    try:
        trigger_backend, warnings = build_trigger_backend(runtime_options)
        trigger_backend.connect()
    except Exception as exc:
        if trigger_backend is not None:
            try:
                trigger_backend.close()
            except Exception:
                LOGGER.exception("Trigger cleanup also failed during preflight.")
        if isinstance(exc, SerialBackendError):
            raise PreflightError(str(exc)) from exc
        try:
            label = recording_backend_label(runtime_options)
        except ValueError:
            label = "configured recording backend"
        selected = (runtime_options or {}).get("recording_backend")
        if selected == "unicorn_udp":
            help_text = (
                "Check the configured loopback UDP port. Opening a socket cannot verify "
                "Recorder is listening or saving EEG."
            )
        elif selected in ("brainproducts_parallel", "egi_din", "ant_mylab_ttl"):
            help_text = (
                "Confirm the configured parallel-port I/O address matches this PC and "
                "a compatible InpOut driver is installed and running."
            )
        else:
            help_text = (
                "Confirm the configured serial port is available, the trigger interface "
                "is connected, and no other program has the port open."
            )
        raise PreflightError(
            f"Trigger preflight failed before launch ({label}). {help_text} Details: {exc}"
        ) from exc
    return trigger_backend, warnings


def _execution_error_details(
    error: Exception, trigger_cleanup_error: Exception | None = None,
) -> str:
    details = f"{type(error).__name__}: {error}"
    if (trigger_cleanup_error is not None and trigger_cleanup_error is not error
            and trigger_cleanup_error is not error.__cause__):
        details += (
            f" Trigger cleanup also failed: {type(trigger_cleanup_error).__name__}: "
            f"{trigger_cleanup_error}"
        )
    return details


def _finish_acquisition_after_error(
    acquisition: AcquisitionEvidenceRecorder, error: Exception, *,
    records: Iterable[TriggerRecord] = (), export_error: str | None = None,
    trigger_cleanup_error: Exception | None = None,
) -> None:
    try:
        acquisition.finish(
            abort_reason=_execution_error_details(error, trigger_cleanup_error), interrupted=True,
            records=list(records), export_error=export_error,
        )
    except Exception:
        LOGGER.exception("Acquisition evidence finalization also failed; retaining last snapshot.")


def _estimate_refresh_hz(frame_intervals: list[FrameIntervalRecord]) -> float | None:
    intervals = [
        interval.interval_s
        for interval in frame_intervals
        if hasattr(interval, "interval_s") and interval.interval_s > 0
    ]
    if not intervals:
        return None
    return 1.0 / (sum(intervals) / len(intervals))


def _fixation_rt_scoring_source(
    run_spec: RunSpec,
    fixation_results: list[FixationResponseRecord],
) -> FixationRtScoringSource:
    if not run_spec.fixation.accuracy_task_enabled or not fixation_results:
        return "not_applicable"
    hit_timestamp_sources = [
        result.rt_s is not None for result in fixation_results if result.outcome == "hit"
    ]
    all_targets_timestamped = all(
        result.target_onset_time_s is not None for result in fixation_results
    )
    if all_targets_timestamped and all(hit_timestamp_sources):
        return "hardware_timestamp"
    if not any(hit_timestamp_sources):
        return "frame_fallback"
    return "mixed"


def _pick_session_runtime_metadata(
    run_results: list[RunExecutionSummary],
) -> RuntimeMetadata | None:
    metadata = [
        run_result.runtime_metadata
        for run_result in run_results
        if run_result.runtime_metadata is not None
    ]
    if not metadata:
        return None

    readiness_statuses = {
        item.graphics_readiness_status
        for item in metadata
        if item.graphics_readiness_status is not None
    }
    scoring_sources = {
        item.fixation_rt_scoring_source
        for item in metadata
        if item.fixation_rt_scoring_source is not None
    }
    keyboard_backends = {
        item.keyboard_backend for item in metadata if item.keyboard_backend is not None
    }
    cleanup_states = [
        item.condition_cache_cleanup_succeeded
        for item in metadata
        if item.condition_cache_cleanup_succeeded is not None
    ]
    return metadata[0].model_copy(
        update={
            "graphics_readiness_status": (
                next(iter(readiness_statuses))
                if len(readiness_statuses) == 1
                else ("mixed" if readiness_statuses else None)
            ),
            "graphics_readiness_reasons": list(
                dict.fromkeys(
                    reason
                    for item in metadata
                    for reason in item.graphics_readiness_reasons
                )
            ),
            "graphics_memory_estimated_gpu_bytes": _maximum_optional_int(
                item.graphics_memory_estimated_gpu_bytes for item in metadata
            ),
            "graphics_memory_conservative_gpu_bytes": _maximum_optional_int(
                item.graphics_memory_conservative_gpu_bytes for item in metadata
            ),
            "graphics_memory_budget_bytes": _minimum_optional_int(
                item.graphics_memory_budget_bytes for item in metadata
            ),
            "graphics_memory_usage_bytes": _maximum_optional_int(
                item.graphics_memory_usage_bytes for item in metadata
            ),
            "graphics_memory_headroom_bytes": _minimum_optional_int(
                item.graphics_memory_headroom_bytes for item in metadata
            ),
            "graphics_system_available_bytes": _minimum_optional_int(
                item.graphics_system_available_bytes for item in metadata
            ),
            # Per-condition dimensions cannot be inferred from the first run.
            "image_preparation": None,
            "condition_cache_unique_variant_count": max(
                item.condition_cache_unique_variant_count for item in metadata
            ),
            "condition_cache_gpu_synchronized": all(
                item.condition_cache_gpu_synchronized for item in metadata
            ),
            "condition_cache_cleanup_succeeded": (
                all(cleanup_states) if len(cleanup_states) == len(metadata) else None
            ),
            "condition_cache_cleanup_failure_count": sum(
                item.condition_cache_cleanup_failure_count for item in metadata
            ),
            "keyboard_backend": (
                next(iter(keyboard_backends))
                if len(keyboard_backends) == 1
                else ("mixed" if keyboard_backends else None)
            ),
            "fixation_rt_scoring_source": (
                next(iter(scoring_sources))
                if len(scoring_sources) == 1
                else ("mixed" if scoring_sources else None)
            ),
        }
    )


def _maximum_optional_int(values: Iterable[int | None]) -> int | None:
    present = [value for value in values if value is not None]
    return max(present) if present else None


def _minimum_optional_int(values: Iterable[int | None]) -> int | None:
    present = [value for value in values if value is not None]
    return min(present) if present else None


def _run_mode() -> RunMode:
    return RunMode.SESSION


def _writes_detailed_exports(runtime_options: Mapping[str, object] | None) -> bool:
    return (runtime_options or {}).get("export_mode", EXPORT_MODE_FULL) == EXPORT_MODE_FULL


def _validate_configured_display_resolution(
    engine: PresentationEngine,
    run_spec: RunSpec,
) -> None:
    display = run_spec.display
    if display.use_current_screen_resolution:
        return
    detected_size = engine.current_display_size_px()
    if detected_size is None:
        return
    detected_width, detected_height = detected_size
    if detected_width == display.screen_width_px and detected_height == display.screen_height_px:
        return
    raise PreflightError(
        "Warning: this project was configured to be run on a display with "
        f"{display.screen_width_px}x{display.screen_height_px} resolution, but this monitor "
        f"is currently running at {detected_width}x{detected_height} resolution. This will "
        "affect the size of images displayed on screen. It is strongly recommended that you "
        "either change the monitor resolution to the same resolution that this project was "
        "configured for, or update your project settings if this is your intended behavior."
    )


def _build_start_aborted_summary(
    run_spec: RunSpec,
    *,
    engine_name: str,
    runtime_options: Mapping[str, object] | None,
    participant_number: str,
    participant_metadata: ParticipantMetadata | None,
    warnings: list[str] | tuple[str, ...],
    abort_reason: str = "Run aborted during the start screen.",
) -> RunExecutionSummary:
    return RunExecutionSummary(
        schema_version="1.3.0" if run_spec.randomization is not None else "1.2.0",
        randomization=run_spec.randomization,
        project_id=run_spec.project_id,
        session_id=None,
        run_id=run_spec.run_id,
        condition_id=run_spec.condition.condition_id,
        condition_name=run_spec.condition.name,
        engine_name=engine_name,
        run_mode=_run_mode(),
        participant_number=participant_number,
        participant_metadata=participant_metadata or ParticipantMetadata(),
        completed_frames=0,
        aborted=True,
        abort_reason=abort_reason,
        warnings=list(warnings),
        runtime_metadata=RuntimeMetadata(
            engine_name=engine_name,
            recording=recording_snapshot(runtime_options),
            test_mode=bool((runtime_options or {}).get("experiment_test_mode", False)),
            pilot_mode=bool((runtime_options or {}).get("pilot_mode", False)),
            display_index=_coerce_int(runtime_options, "display_index"),
            fullscreen=bool((runtime_options or {}).get("fullscreen", True)),
            requested_refresh_hz=run_spec.display.refresh_hz,
        ),
    )


def _build_trigger_aborted_summary(
    run_spec: RunSpec,
    *,
    engine_name: str,
    runtime_options: Mapping[str, object] | None,
    participant_number: str,
    participant_metadata: ParticipantMetadata | None,
    warnings: list[str] | tuple[str, ...],
    trigger_backend: LoggedTriggerBackend,
    trigger_start_index: int,
    abort_reason: str,
    relative_output_dir: str | None,
    session_id: str | None,
) -> RunExecutionSummary:
    trigger_log = list(trigger_backend.records[trigger_start_index:])
    return RunExecutionSummary(
        schema_version="1.3.0" if run_spec.randomization is not None else "1.2.0",
        randomization=run_spec.randomization,
        project_id=run_spec.project_id,
        session_id=session_id,
        run_id=run_spec.run_id,
        condition_id=run_spec.condition.condition_id,
        condition_name=run_spec.condition.name,
        engine_name=engine_name,
        run_mode=_run_mode(),
        participant_number=participant_number,
        participant_metadata=participant_metadata or ParticipantMetadata(),
        completed_frames=_completed_frames_from_trigger_log(trigger_log),
        aborted=True,
        abort_reason=abort_reason,
        warnings=list(warnings),
        runtime_metadata=RuntimeMetadata(
            engine_name=engine_name,
            recording=recording_snapshot(runtime_options),
            test_mode=bool((runtime_options or {}).get("experiment_test_mode", False)),
            pilot_mode=bool((runtime_options or {}).get("pilot_mode", False)),
            display_index=_coerce_int(runtime_options, "display_index"),
            fullscreen=bool((runtime_options or {}).get("fullscreen", True)),
            requested_refresh_hz=run_spec.display.refresh_hz,
        ),
        trigger_log=trigger_log,
        output_dir=relative_output_dir,
    )


def _completed_frames_from_trigger_log(trigger_log: list[TriggerRecord]) -> int:
    last_frame = max((record.frame_index for record in trigger_log), default=-1)
    return max(0, last_frame + 1)


def _latest_fixation_task_summary(
    run_results: list[RunExecutionSummary],
) -> FixationTaskSummary | None:
    for run_result in reversed(run_results):
        if run_result.fixation_task_summary is not None:
            return run_result.fixation_task_summary
    return None


def _last_task_id(responses: tuple[TaskResponseRecord, ...]) -> str | None:
    return responses[-1].task_id if responses else None


def _practice_cues(task: PeripheralFixation) -> tuple[FixationCue, ...]:
    if not task.sides:
        return (task.cue_for("border"),) * _TUTORIAL_REQUIRED_SUCCESSES
    first, second = task.sides
    patterns: tuple[FixationRegion, ...] = (
        ("both", first, second) if task.rule == "both" else (first, "both", second)
    )
    return tuple(task.cue_for(region) for region in patterns)


def _peripheral_instructions(task: PeripheralFixation, key: str) -> str:
    if task.layout == "border":
        return f"Watch the border around the screen. Press {key} when it changes color."
    location = "left and right" if task.layout == "vertical_bars" else "top and bottom"
    watch = f"Watch the bars at the {location} of the screen.\n\n"
    if task.rule == "both":
        return watch + (f"Press {key} only when both bars change color together. "
                        "If just one changes, wait.")
    if task.rule == "single":
        return watch + (f"Press {key} when exactly one bar changes color. "
                        "If both change together, wait.")
    return watch + f"Press {key} whenever one or both bars change color."


def _format_key_label(key: str) -> str:
    normalized = key.strip().lower()
    if normalized == "space":
        return "Space"
    return normalized.upper()


def _format_tutorial_mean_rt(hit_rts: list[float]) -> str:
    if not hit_rts:
        return "N/A"
    return f"{(sum(hit_rts) / len(hit_rts)) * 1000.0:.0f} ms"


def _format_condition_feedback(
    summary: FixationTaskSummary,
    *,
    previous_summary: FixationTaskSummary | None = None,
    selective: bool = False,
) -> str:
    target_label = "color change" if summary.total_targets == 1 else "color changes"
    if selective:
        target_label = "target" if summary.total_targets == 1 else "targets"
    detected_line = (
        f"You successfully detected {summary.hit_count}/{summary.total_targets} {target_label}."
        if summary.total_targets > 0
        else "No color changes were scheduled in this condition."
    )
    mean_rt_line = (
        "Your average reaction time was not available for this condition."
        if summary.mean_rt_ms is None
        else f"Your average reaction time was {summary.mean_rt_ms:.0f} milliseconds."
    )
    false_alarm_line = (
        "Great timing: no extra responses were recorded."
        if summary.false_alarm_count == 0
        else (
            "You made 1 extra response outside a color change."
            if summary.false_alarm_count == 1
            else f"You made {summary.false_alarm_count} extra responses outside a color change."
        )
    )
    if selective:
        count = summary.false_alarm_count
        false_alarm_line = f"You made {count} false alarm{'s' if count != 1 else ''}."
    lines = [detected_line, mean_rt_line, false_alarm_line]
    comparison_line = _format_condition_feedback_comparison(summary, previous_summary)
    if comparison_line is not None:
        lines.append(comparison_line)
    return "\n".join(lines)


def _format_condition_feedback_comparison(
    summary: FixationTaskSummary,
    previous_summary: FixationTaskSummary | None,
) -> str | None:
    if previous_summary is None or not previous_summary.total_targets or not summary.total_targets:
        return None

    accuracy_delta = summary.accuracy_percent - previous_summary.accuracy_percent
    if abs(accuracy_delta) < 0.05:
        accuracy_text = "your detection rate stayed about the same"
    elif accuracy_delta > 0:
        accuracy_text = f"your detection rate improved by {accuracy_delta:.1f} percentage points"
    else:
        accuracy_text = (
            f"your detection rate dropped by {abs(accuracy_delta):.1f} percentage points"
        )

    rt_text = _format_rt_comparison(summary.mean_rt_ms, previous_summary.mean_rt_ms)
    if rt_text is None:
        return f"Compared with the previous condition, {accuracy_text}."
    return f"Compared with the previous condition, {accuracy_text}, and {rt_text}."


def _format_rt_comparison(
    current_mean_rt_ms: float | None,
    previous_mean_rt_ms: float | None,
) -> str | None:
    if current_mean_rt_ms is None or previous_mean_rt_ms is None:
        return None

    rt_delta_ms = current_mean_rt_ms - previous_mean_rt_ms
    if abs(rt_delta_ms) < 0.5:
        return "your reaction time stayed about the same"
    if rt_delta_ms < 0:
        return f"you were {abs(rt_delta_ms):.0f} milliseconds faster"
    return f"you were {rt_delta_ms:.0f} milliseconds slower"
