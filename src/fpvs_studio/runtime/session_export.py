"""Full and compact execution artifacts, condition-history commits and export entry points."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from operator import attrgetter
from pathlib import Path

from fpvs_studio.core.execution import (
    FixationResponseRecord,
    ResponseRecord,
    RunExecutionSummary,
    SessionExecutionSummary,
)
from fpvs_studio.core.models import DisplayValidationReport
from fpvs_studio.core.paths import logs_dir
from fpvs_studio.core.run_spec import (
    AttentionalBlinkRunSpec,
    AttentionalBlinkStreamRunSpec,
    RunSpec,
    StimulusEvent,
)
from fpvs_studio.core.serialization import (
    atomic_text_write,
    write_json_file,
)
from fpvs_studio.core.session_plan import SessionEntry, SessionPlan
from fpvs_studio.core.validation import validate_display_refresh
from fpvs_studio.runtime.masking_report import (
    MASKING_SCENE_EVENTS_FILENAME,
    MASKING_SCENE_EVENTS_HEADER,
    MASKING_TRIALS_V2_FILENAME,
    MASKING_TRIALS_V2_HEADER,
    masking_scene_event_rows,
    masking_trial_v2_row,
)

# Keep the established export functions, filenames and headers available to callers.
from fpvs_studio.runtime.participant_history import (  # noqa: F401
    ADMIN_TEST_PARTICIPANT_IDS,
    SESSION_CONDITION_HISTORY_FILENAME,
)
from fpvs_studio.runtime.participant_workbooks import (  # noqa: F401
    GROUP_SUMMARY_HEADER,
    GROUP_SUMMARY_XLSX_FILENAME,
    GROUP_SUMMARY_XLSX_SHEET_NAME,
    PARTICIPANT_SUMMARY_FILENAME,
    PARTICIPANT_SUMMARY_HEADER,
    PARTICIPANT_SUMMARY_XLSX_FILENAME,
    PARTICIPANT_SUMMARY_XLSX_SHEET_NAME,
    ensure_participant_summary,
    refresh_participant_summary_if_stale,
    write_group_summary,
    write_participant_summary,
)
from fpvs_studio.runtime.reporting_csv import (
    commit_numbered_rows,
    format_float,
    spreadsheet_safe_value,
    write_csv,
)
from fpvs_studio.runtime.reporting_lock import project_reporting_lock
from fpvs_studio.runtime.task_response_export import (  # noqa: F401
    BACKWARD_COUNTING_FIELDS,
    COMPACT_TASK_RESPONSES_HEADER,
    IMAGE_MEMORY_FIELDS,
    MODIFIER_FIELDS,
    TASK_CHECKPOINT_DIRNAME,
    TASK_RESPONSES_FILENAME,
    TASK_RESPONSES_HEADER,
    append_compact_task_responses,
    append_task_response_checkpoint,
    compact_task_checkpoint_path,
    task_response_row,
)

ATTENTIONAL_BLINK_EVENTS_FILENAME = "attentional_blink_events.csv"
ATTENTIONAL_BLINK_STREAM_EVENTS_FILENAME = "attentional_blink_stream_events_v1.csv"
RANDOMIZATION_PROVENANCE_HEADER = [
    "randomization_mode",
    "condition_order_seed",
    "stimulus_seed",
    "fixation_seed",
    "randomization_algorithm_version",
    "stimulus_order_seed",
    "fixation_count_seed",
    "fixation_onset_seed",
    "condition_order_randomization_mode",
    "stimulus_randomization_mode",
    "fixation_randomization_mode",
]
_PLAYBACK_CADENCE_HEADER = [
    "playback_cadence_status",
    "playback_cadence_expected_duration_s",
    "playback_cadence_observed_duration_s",
    "playback_cadence_duration_error_ms",
    "playback_cadence_observed_refresh_hz",
    "playback_cadence_observed_oddball_hz",
    "playback_cadence_earliest_offset_ms",
    "playback_cadence_latest_offset_ms",
]
SESSION_CONDITION_HISTORY_HEADER = [
    "logged_at_utc",
    "project_id",
    "project_name",
    "participant_number",
    "participant_age",
    "participant_sex",
    "participant_handedness",
    "participant_colorblind",
    "session_id",
    "session_seed",
    "session_started_at",
    "session_finished_at",
    "session_aborted",
    "session_abort_reason",
    "output_dir",
    "block_index",
    "index_within_block",
    "global_order_index",
    "condition_id",
    "condition_name",
    "run_id",
    "run_seed",
    "run_started_at",
    "run_finished_at",
    "completed_frames",
    "run_aborted",
    "abort_reason",
    "timing_qc_strict_violation",
    "timing_qc_first_bad_phase",
    "timing_qc_first_bad_frame_index",
    "timing_qc_max_interval_s",
    "timing_qc_strict_violation_reason",
    "keyboard_backend",
    "fixation_rt_scoring_source",
    "graphics_readiness_status",
    "graphics_renderer_classification",
    "graphics_renderer_name",
    "graphics_memory_estimated_gpu_bytes",
    "graphics_memory_conservative_gpu_bytes",
    "graphics_memory_budget_bytes",
    "graphics_memory_usage_bytes",
    "graphics_memory_headroom_bytes",
    "graphics_system_available_bytes",
    "condition_cache_unique_variant_count",
    "condition_cache_gpu_synchronized",
    "condition_cache_cleanup_succeeded",
    "condition_cache_cleanup_failure_count",
    "total_targets",
    "hit_count",
    "miss_count",
    "false_alarm_count",
    "accuracy_percent",
    "mean_rt_ms",
    "block_accuracy_percent",
    "requested_stream_duration_seconds",
    "resolved_stream_duration_seconds",
    "condition_presentation_index",
    "condition_presentation_count",
    *RANDOMIZATION_PROVENANCE_HEADER,
    "ordering_policy",
    "participant_session_number",
    "manual_removed_electrodes",
    "manual_removed_electrodes_recorded",
    *_PLAYBACK_CADENCE_HEADER,
]
_EVENTS_HEADER = [
    "sequence_index",
    "role",
    "stimulus_modality",
    "stimulus_id",
    "stimulus_value",
    "image_path",
    "text",
    "on_start_frame",
    "on_frames",
    "off_frames",
]
_FIXATION_EVENTS_HEADER = [
    "event_index",
    "start_frame",
    "duration_frames",
    "responded",
    "first_response_key",
    "response_frame",
    "response_time_s",
    "rt_frames",
    "outcome",
    "target_onset_time_s",
    "rt_s",
    "rt_scoring_source",
]
_RESPONSES_HEADER = [
    "response_index",
    "key",
    "frame_index",
    "time_s",
    "matched_event_index",
    "rt_frames",
    "correct",
    "outcome",
    "rt_s",
    "rt_scoring_source",
]
_FRAME_INTERVALS_HEADER = [
    "frame_index",
    "interval_s",
]
_TRIGGER_LOG_HEADER = [
    "trigger_index",
    "frame_index",
    "time_s",
    "code",
    "label",
    "backend_name",
    "status",
    "message",
]


def _write_warnings(path: Path, warnings: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(warnings) + ("\n" if warnings else ""), encoding="utf-8")


def _write_execution_summary(path: Path, summary: object) -> None:
    """Write summary metadata while keeping raw task answers in research artifacts."""

    model_dump = getattr(summary, "model_dump", None)
    if not callable(model_dump):
        raise TypeError("Execution summaries must provide model_dump().")
    payload = model_dump(mode="json", exclude_none=True)
    payload.pop("task_responses", None)
    for run_result in payload.get("run_results", []):
        if isinstance(run_result, dict):
            run_result.pop("task_responses", None)
    atomic_text_write(path, json.dumps(payload, indent=2, ensure_ascii=False))


def write_compact_session_checkpoint(
    project_root: Path, summary: SessionExecutionSummary,
) -> Path:
    """Keep completed execution results recoverable until all final exports succeed."""

    task_path = compact_task_checkpoint_path(
        project_root, participant_number=summary.participant_number or "",
        session_id=summary.session_id,
        participant_session_number=summary.participant_session_number,
    )
    path = task_path.with_suffix(".session.json")
    _write_execution_summary(path, summary)
    return path


def write_compact_run_checkpoint(project_root: Path, summary: RunExecutionSummary) -> Path:
    """Checkpoint only the current run, avoiding repeated writes of all previous runs."""

    task_path = compact_task_checkpoint_path(
        project_root, participant_number=summary.participant_number or "",
        session_id=summary.session_id or "",
        participant_session_number=summary.participant_session_number,
    )
    run_key = hashlib.sha256(summary.run_id.encode()).hexdigest()[:16]
    path = task_path.with_suffix(f".{run_key}.run.json")
    _write_execution_summary(path, summary)
    return path


def _display_report_for_run(run_spec: RunSpec) -> DisplayValidationReport:
    timing = run_spec.attentional_blink
    target_interval = (
        timing.target_interval_slots
        if isinstance(timing, AttentionalBlinkStreamRunSpec) else None
    )
    return validate_display_refresh(
        run_spec.display.refresh_hz,
        duty_cycle_mode=run_spec.display.duty_cycle_mode,
        base_hz=run_spec.condition.base_hz,
        oddball_every_n=target_interval or run_spec.condition.oddball_every_n,
    )


def _stimulus_value(event: object) -> str:
    image_path = getattr(event, "image_path", None)
    text = getattr(event, "text", None)
    if image_path is not None:
        return str(image_path)
    if text is not None:
        return str(text)
    return ""


def _event_row(event: StimulusEvent) -> tuple[object, ...]:
    return (
        event.sequence_index,
        event.role,
        event.stimulus_modality.value,
        event.stimulus_id,
        _stimulus_value(event),
        event.image_path,
        event.text,
        event.on_start_frame,
        event.on_frames,
        event.off_frames,
    )


_fixation_fields = attrgetter(*_FIXATION_EVENTS_HEADER[:-1])
_response_fields = attrgetter(*_RESPONSES_HEADER[:-1])
_frame_interval_row = attrgetter(*_FRAME_INTERVALS_HEADER)
_trigger_row = attrgetter(*_TRIGGER_LOG_HEADER)


def _write_result_tables(
    output_dir: Path, summary: RunExecutionSummary | SessionExecutionSummary,
) -> None:
    """Use the same row layout at both export levels, prefixing session rows with run ID."""

    def write_table(
        name: str, header: list[str],
        run_rows: Callable[[RunExecutionSummary], Iterable[tuple[object, ...]]],
        *, id_column: str = "run_id",
    ) -> None:
        if isinstance(summary, SessionExecutionSummary):
            rows = ((run.run_id, *row) for run in summary.run_results for row in run_rows(run))
            write_csv(output_dir / name, [id_column, *header], rows)
        else:
            write_csv(output_dir / name, header, run_rows(summary))

    runs = summary.run_results if isinstance(summary, SessionExecutionSummary) else [summary]
    peripheral = any(event.cue for run in runs for event in run.fixation_responses)
    extra = ["changed_region", "cue_role"] if peripheral else []

    def scored_rows(
        run: RunExecutionSummary, records: Iterable[FixationResponseRecord | ResponseRecord],
        fields: attrgetter,
    ) -> Iterable[tuple[object, ...]]:
        source = run.runtime_metadata.fixation_rt_scoring_source if run.runtime_metadata else ""
        for record in records:
            if peripheral:
                cue = record.cue
                yield (*fields(record), source, cue.region if cue else "", cue.role if cue else "")
            else:
                yield (*fields(record), source)

    write_table(
        "fixation_events.csv", _FIXATION_EVENTS_HEADER + extra,
        lambda run: scored_rows(run, run.fixation_responses, _fixation_fields),
    )
    write_table(
        "responses.csv", _RESPONSES_HEADER + extra,
        lambda run: scored_rows(run, run.response_log, _response_fields),
    )
    if any(run.gamepad_sampling for run in runs):
        def sampling_rows(run: RunExecutionSummary) -> Iterable[tuple[object, ...]]:
            coverage = run.gamepad_sampling
            if coverage is not None:
                yield (
                    coverage.source, coverage.button, coverage.read_count,
                    round(coverage.gap_start_s, 6), round(coverage.longest_gap_s * 1000, 3),
                    coverage.disconnected,
                )

        write_table(
            "gamepad_sampling.csv",
            ["source", "button", "read_count", "gap_start_s", "longest_gap_ms", "disconnected"],
            sampling_rows,
        )
    if any(record.gamepad for run in runs for record in run.response_log):
        def observation_rows(run: RunExecutionSummary) -> Iterable[tuple[object, ...]]:
            for record in run.response_log:
                sample = record.gamepad
                if sample is not None:
                    yield (
                        record.response_index, record.frame_index, sample.source, sample.button,
                        round(sample.observed_s, 6),
                        round(sample.poll_gap_s * 1000, 3)
                        if sample.poll_gap_s is not None else None,
                        record.matched_event_index, record.outcome,
                        round(sample.observed_rt_s * 1000, 3)
                        if sample.observed_rt_s is not None else None,
                    )

        write_table(
            "gamepad_responses.csv",
            ["response_index", "frame_index", "source", "button", "observed_s",
             "poll_gap_ms", "matched_event_index", "outcome", "observed_rt_ms"],
            observation_rows,
        )
    write_table("frame_intervals.csv", _FRAME_INTERVALS_HEADER,
                lambda run: map(_frame_interval_row, run.frame_intervals))
    write_table("trigger_log.csv", _TRIGGER_LOG_HEADER,
                lambda run: map(_trigger_row, run.trigger_log))
    write_table(TASK_RESPONSES_FILENAME, TASK_RESPONSES_HEADER,
                lambda run: map(task_response_row, run.task_responses), id_column="session_run_id")


def write_run_artifacts(output_dir: Path, run_spec: RunSpec, summary: RunExecutionSummary) -> None:
    """Write the per-run artifact set for one executed `RunSpec`."""

    output_dir.mkdir(parents=True, exist_ok=True)
    write_json_file(output_dir / "runspec.json", run_spec)
    _write_execution_summary(output_dir / "run_summary.json", summary)
    if summary.runtime_metadata is not None:
        write_json_file(output_dir / "runtime_metadata.json", summary.runtime_metadata)
    write_json_file(output_dir / "display_report.json", _display_report_for_run(run_spec))
    if run_spec.scene_stream is not None:
        write_csv(output_dir / MASKING_SCENE_EVENTS_FILENAME, MASKING_SCENE_EVENTS_HEADER,
                   masking_scene_event_rows(run_spec, summary))
    if isinstance(run_spec.attentional_blink, AttentionalBlinkRunSpec):
        write_csv(
            output_dir / ATTENTIONAL_BLINK_EVENTS_FILENAME,
            ATTENTIONAL_BLINK_EVENTS_HEADER,
            _attentional_blink_event_rows(run_spec, summary),
        )
    elif isinstance(run_spec.attentional_blink, AttentionalBlinkStreamRunSpec):
        write_csv(
            output_dir / ATTENTIONAL_BLINK_STREAM_EVENTS_FILENAME,
            ATTENTIONAL_BLINK_STREAM_EVENTS_HEADER,
            _attentional_blink_stream_event_rows(run_spec, summary),
        )

    write_csv(
        output_dir / "events.csv",
        _EVENTS_HEADER,
        [_event_row(event) for event in run_spec.stimulus_sequence],
    )
    _write_result_tables(output_dir, summary)
    _write_warnings(output_dir / "warnings.log", summary.warnings)


def write_session_artifacts(
    output_dir: Path,
    session_plan: SessionPlan,
    summary: SessionExecutionSummary,
    *,
    project_root: Path | None = None,
) -> None:
    """Write the session-level artifact bundle for a compiled/executed session."""

    output_dir.mkdir(parents=True, exist_ok=True)
    write_json_file(output_dir / "session_plan.json", session_plan)
    _write_execution_summary(output_dir / "session_summary.json", summary)
    run_results = {result.run_id: result for result in summary.run_results}
    ordered_entries = session_plan.ordered_entries()
    scene_entries = [entry for entry in ordered_entries
                     if entry.run_spec.scene_stream is not None and entry.run_id in run_results]
    if scene_entries:
        write_csv(
            output_dir / MASKING_SCENE_EVENTS_FILENAME, MASKING_SCENE_EVENTS_HEADER,
            (row for entry in scene_entries for row in masking_scene_event_rows(
                entry.run_spec, run_results[entry.run_id], entry=entry,
            )),
        )
    ab_entries = [
        entry for entry in ordered_entries
        if isinstance(entry.run_spec.attentional_blink, AttentionalBlinkRunSpec)
        and entry.run_id in run_results
    ]
    if ab_entries:
        write_csv(
            output_dir / ATTENTIONAL_BLINK_EVENTS_FILENAME,
            ATTENTIONAL_BLINK_EVENTS_HEADER,
            (
                row for entry in ab_entries
                for row in _attentional_blink_event_rows(entry.run_spec, run_results[entry.run_id])
            ),
        )
    stream_entries = [
        entry for entry in ordered_entries
        if isinstance(entry.run_spec.attentional_blink, AttentionalBlinkStreamRunSpec)
        and entry.run_id in run_results
    ]
    if stream_entries:
        write_csv(
            output_dir / ATTENTIONAL_BLINK_STREAM_EVENTS_FILENAME,
            ATTENTIONAL_BLINK_STREAM_EVENTS_HEADER,
            (
                row for entry in stream_entries
                for row in _attentional_blink_stream_event_rows(
                    entry.run_spec, run_results[entry.run_id], entry=entry,
                )
            ),
        )
    if summary.runtime_metadata is not None:
        write_json_file(output_dir / "runtime_metadata.json", summary.runtime_metadata)

    write_csv(
        output_dir / "participant_metadata.csv",
        [
            "participant_number",
            "participant_age",
            "participant_sex",
            "participant_handedness",
            "participant_colorblind",
            "participant_session_number",
            "manual_removed_electrodes",
            "manual_removed_electrodes_recorded",
        ],
        [
            (
                summary.participant_number or "",
                summary.participant_metadata.age
                if summary.participant_metadata.age is not None
                else "",
                summary.participant_metadata.sex or "",
                summary.participant_metadata.handedness or "",
                _participant_colorblind_value(summary.participant_metadata.colorblind),
                summary.participant_session_number or "",
                ";".join(summary.participant_metadata.manual_removed_electrodes or []),
                summary.participant_metadata.manual_removed_electrodes is not None,
            )
        ],
    )

    write_csv(
        output_dir / "conditions.csv",
        [
            "global_order_index",
            "block_index",
            "index_within_block",
            "condition_id",
            "condition_name",
            "run_id",
            "requested_stream_duration_seconds",
            "resolved_stream_duration_seconds",
            "condition_presentation_index",
            "condition_presentation_count",
            *RANDOMIZATION_PROVENANCE_HEADER,
            "ordering_policy",
            *_PLAYBACK_CADENCE_HEADER,
        ],
        [
            (
                entry.global_order_index,
                entry.block_index,
                entry.index_within_block,
                entry.condition_id,
                entry.condition_name,
                entry.run_id,
                entry.run_spec.condition.requested_duration_seconds,
                entry.run_spec.display.total_frames / entry.run_spec.display.refresh_hz,
                entry.condition_presentation_index,
                entry.condition_presentation_count,
                *_run_randomization_values(entry.run_spec),
                session_plan.ordering_policy,
                *_playback_cadence_values(run_results.get(entry.run_id)),
            )
            for entry in ordered_entries
        ],
    )
    write_csv(
        output_dir / "events.csv",
        ["run_id", *_EVENTS_HEADER],
        [
            (entry.run_id, *_event_row(event))
            for entry in ordered_entries
            for event in entry.run_spec.stimulus_sequence
        ],
    )
    _write_result_tables(output_dir, summary)
    _write_warnings(output_dir / "warnings.log", summary.warnings)
    if project_root is not None:
        append_session_condition_history(project_root, session_plan, summary)


def append_session_condition_history(
    project_root: Path,
    session_plan: SessionPlan,
    summary: SessionExecutionSummary,
    *,
    refresh_reports: bool = True,
) -> Path:
    """Append project-level condition-history rows for one launched session."""

    with project_reporting_lock(project_root):
        path = _append_session_condition_history_unlocked(project_root, session_plan, summary)
    if refresh_reports:
        write_participant_summary(project_root)
    return path


def _append_session_condition_history_unlocked(
    project_root: Path,
    session_plan: SessionPlan,
    summary: SessionExecutionSummary,
) -> Path:

    path = logs_dir(project_root) / SESSION_CONDITION_HISTORY_FILENAME
    commit_numbered_rows(
        path, SESSION_CONDITION_HISTORY_HEADER,
        _session_condition_history_rows(session_plan, summary),
        identity=("project_id", "participant_number", "participant_session_number", "session_id",
                  "run_id"),
    )
    _append_attentional_blink_events(project_root, session_plan, summary)
    _append_masking_scene_events(project_root, session_plan, summary)
    return path


def _append_masking_scene_events(
    project_root: Path, session_plan: SessionPlan, summary: SessionExecutionSummary,
) -> None:
    """Commit numbered scene rows idempotently under the caller's reporting lock."""
    results = {result.run_id: result for result in summary.run_results}
    entries = [entry for entry in session_plan.ordered_entries()
               if entry.run_spec.scene_stream is not None and entry.run_id in results]
    if entries:
        commit_numbered_rows(
            logs_dir(project_root) / MASKING_TRIALS_V2_FILENAME, MASKING_TRIALS_V2_HEADER,
            (masking_trial_v2_row(entry, results[entry.run_id]) for entry in entries),
            identity=("project_id", "participant_number", "participant_session_number",
                      "session_id", "run_id"),
        )
        commit_numbered_rows(
            logs_dir(project_root) / MASKING_SCENE_EVENTS_FILENAME, MASKING_SCENE_EVENTS_HEADER,
            (row for entry in entries for row in masking_scene_event_rows(
                entry.run_spec, results[entry.run_id], entry=entry,
            )),
            identity=("project_id", "participant_number", "participant_session_number",
                      "session_id", "run_id", "event_index"),
        )


ATTENTIONAL_BLINK_EVENTS_HEADER = [
    "project_id", "session_id", "run_id", "condition_id", "participant_number",
    "sequence_index", "slot_index", "phase", "image_path", "planned_onset_frame",
    "duration_frames", "refresh_hz", "planned_onset_s", "planned_duration_ms",
    "requested_t1_ms", "requested_isi_ms", "requested_t2_ms",
    "achieved_t1_ms", "achieved_isi_ms", "achieved_t2_ms", "planned_soa_ms",
    "presented", "actual_onset_s", "run_aborted",
    "participant_session_number",
]
ATTENTIONAL_BLINK_STREAM_EVENTS_HEADER = [
    "schema_version", "layout", "project_id", "session_id", "run_id", "condition_id",
    "condition_name", "participant_number", "block_index", "global_order_index",
    "sequence_index", "cycle_index", "slot_index", "slot_index_within_cycle", "phase",
    "symbol", "planned_onset_frame", "duration_frames", "refresh_hz", "requested_stream_hz",
    "achieved_stream_hz", "planned_onset_s", "planned_duration_ms", "requested_soa_ms",
    "achieved_soa_ms", "soa_frames", "target_lag", "intervening_digits", "presented",
    "actual_onset_s", "observed_pair_soa_ms", "run_aborted",
    "participant_session_number",
]


def _attentional_blink_event_rows(
    run_spec: RunSpec, summary: RunExecutionSummary,
) -> Iterable[tuple[object, ...]]:
    timing = run_spec.attentional_blink
    if not isinstance(timing, AttentionalBlinkRunSpec):
        return
    frame_ms = 1000.0 / run_spec.display.refresh_hz
    onsets = {item.sequence_index: item for item in summary.attentional_blink_onsets or ()}
    for event in run_spec.stimulus_sequence:
        onset = onsets.get(event.sequence_index)
        yield tuple(spreadsheet_safe_value(value) for value in (
            run_spec.project_id, summary.session_id or "", run_spec.run_id,
            run_spec.condition.condition_id, summary.participant_number or "",
            event.sequence_index, event.slot_index, event.phase, event.image_path,
            event.on_start_frame, event.on_frames, run_spec.display.refresh_hz,
            event.on_start_frame / run_spec.display.refresh_hz, event.on_frames * frame_ms,
            timing.requested_t1_duration_ms, timing.requested_isi_ms,
            1000.0 / run_spec.condition.base_hz
            - timing.requested_t1_duration_ms - timing.requested_isi_ms,
            timing.t1_frames * frame_ms, timing.isi_frames * frame_ms, timing.t2_frames * frame_ms,
            (timing.t1_frames + timing.isi_frames) * frame_ms,
            onset is not None, onset.time_s if onset is not None else None, summary.aborted,
            summary.participant_session_number,
        ))


def _attentional_blink_stream_event_rows(
    run_spec: RunSpec, summary: RunExecutionSummary, *, entry: SessionEntry | None = None,
) -> Iterable[tuple[object, ...]]:
    """Write the native stream contract without reinterpreting legacy pair columns."""

    timing = run_spec.attentional_blink
    if not isinstance(timing, AttentionalBlinkStreamRunSpec):
        return
    refresh_hz = run_spec.display.refresh_hz
    onsets = {item.sequence_index: item for item in summary.attentional_blink_onsets or ()}
    observed_targets = {
        (event.cycle_index, event.phase): onsets[event.sequence_index].time_s
        for event in run_spec.stimulus_sequence
        if event.phase in ("t1", "t2") and event.sequence_index in onsets
    }
    for event in run_spec.stimulus_sequence:
        onset = onsets.get(event.sequence_index)
        t1_onset = observed_targets.get((event.cycle_index, "t1"))
        t2_onset = observed_targets.get((event.cycle_index, "t2"))
        observed_soa_ms = (
            (t2_onset - t1_onset) * 1000.0
            if t1_onset is not None and t2_onset is not None else None
        )
        yield tuple(spreadsheet_safe_value(value) for value in (
            "1.0", timing.layout, run_spec.project_id, summary.session_id or "",
            run_spec.run_id, run_spec.condition.condition_id, run_spec.condition.name,
            summary.participant_number or "", entry.block_index if entry is not None else None,
            entry.global_order_index if entry is not None else None,
            event.sequence_index, event.cycle_index, event.slot_index,
            event.sequence_index % timing.cycle_slots, event.phase, event.text,
            event.on_start_frame, event.on_frames, refresh_hz, run_spec.condition.base_hz,
            refresh_hz / timing.frames_per_item, event.on_start_frame / refresh_hz,
            event.on_frames * 1000.0 / refresh_hz, timing.requested_soa_ms,
            timing.achieved_soa_ms, timing.lag * timing.frames_per_item, timing.lag,
            timing.lag - 1, onset is not None, onset.time_s if onset is not None else None,
            observed_soa_ms, summary.aborted,
            summary.participant_session_number,
        ))


def _append_attentional_blink_events(
    project_root: Path, session_plan: SessionPlan, summary: SessionExecutionSummary,
) -> None:
    """Preserve phase timing and observed onsets in both compact and full sessions."""
    results = {result.run_id: result for result in summary.run_results}
    ordered_entries = session_plan.ordered_entries()
    entries = [
        entry for entry in ordered_entries
        if isinstance(entry.run_spec.attentional_blink, AttentionalBlinkRunSpec)
        and entry.run_spec.run_id in results
    ]
    if entries:
        path = logs_dir(project_root) / ATTENTIONAL_BLINK_EVENTS_FILENAME
        commit_numbered_rows(
            path, ATTENTIONAL_BLINK_EVENTS_HEADER,
            (row for entry in entries for row in _attentional_blink_event_rows(
                entry.run_spec, results[entry.run_spec.run_id],
            )),
            identity=("project_id", "participant_number", "participant_session_number",
                      "session_id", "run_id", "sequence_index"),
        )
    stream_entries = [
        entry for entry in ordered_entries
        if isinstance(entry.run_spec.attentional_blink, AttentionalBlinkStreamRunSpec)
        and entry.run_spec.run_id in results
    ]
    if stream_entries:
        path = logs_dir(project_root) / ATTENTIONAL_BLINK_STREAM_EVENTS_FILENAME
        commit_numbered_rows(
            path, ATTENTIONAL_BLINK_STREAM_EVENTS_HEADER,
            (row for entry in stream_entries for row in _attentional_blink_stream_event_rows(
                entry.run_spec, results[entry.run_spec.run_id], entry=entry,
            )),
            identity=("project_id", "participant_number", "participant_session_number",
                      "session_id", "run_id", "sequence_index"),
        )


def _session_condition_history_rows(
    session_plan: SessionPlan,
    summary: SessionExecutionSummary,
) -> list[list[object]]:
    logged_at = datetime.now(timezone.utc).isoformat()
    run_results_by_id = {run_result.run_id: run_result for run_result in summary.run_results}
    block_accuracy = _block_accuracy_percentages(session_plan, run_results_by_id)
    return [
        _session_condition_history_row(
            entry,
            summary,
            run_results_by_id.get(entry.run_id),
            logged_at=logged_at,
            block_accuracy_percent=block_accuracy.get(entry.block_index),
            ordering_policy=session_plan.ordering_policy,
        )
        for entry in session_plan.ordered_entries()
    ]


def _session_condition_history_row(
    entry: SessionEntry,
    summary: SessionExecutionSummary,
    run_result: RunExecutionSummary | None,
    *,
    logged_at: str,
    block_accuracy_percent: float | None,
    ordering_policy: str | None,
) -> list[object]:
    fixation = run_result.fixation_task_summary if run_result is not None else None
    metadata = run_result.runtime_metadata if run_result is not None else None
    return [
        logged_at,
        summary.project_id,
        entry.run_spec.project_name,
        summary.participant_number or "",
        summary.participant_metadata.age
        if summary.participant_metadata.age is not None
        else "",
        summary.participant_metadata.sex or "",
        summary.participant_metadata.handedness or "",
        _participant_colorblind_value(summary.participant_metadata.colorblind),
        summary.session_id,
        summary.random_seed if summary.random_seed is not None else "",
        _datetime_value(summary.started_at),
        _datetime_value(summary.finished_at),
        summary.aborted,
        summary.abort_reason or "",
        summary.output_dir or "",
        entry.block_index + 1,
        entry.index_within_block + 1,
        entry.global_order_index + 1,
        entry.condition_id,
        entry.condition_name,
        entry.run_id,
        entry.run_spec.random_seed,
        _datetime_value(run_result.started_at if run_result is not None else None),
        _datetime_value(run_result.finished_at if run_result is not None else None),
        run_result.completed_frames if run_result is not None else "",
        run_result.aborted if run_result is not None else "",
        run_result.abort_reason if run_result is not None and run_result.abort_reason else "",
        metadata.timing_qc_strict_violation if metadata is not None else "",
        metadata.timing_qc_first_bad_phase if metadata is not None else "",
        metadata.timing_qc_first_bad_frame_index
        if metadata is not None and metadata.timing_qc_first_bad_frame_index is not None
        else "",
        format_float(metadata.timing_qc_max_interval_s if metadata is not None else None),
        metadata.timing_qc_strict_violation_reason
        if metadata is not None and metadata.timing_qc_strict_violation_reason
        else "",
        metadata.keyboard_backend if metadata is not None and metadata.keyboard_backend else "",
        metadata.fixation_rt_scoring_source
        if metadata is not None and metadata.fixation_rt_scoring_source
        else "",
        metadata.graphics_readiness_status
        if metadata is not None and metadata.graphics_readiness_status
        else "",
        metadata.graphics_renderer_classification
        if metadata is not None and metadata.graphics_renderer_classification
        else "",
        metadata.graphics_renderer_name
        if metadata is not None and metadata.graphics_renderer_name
        else "",
        metadata.graphics_memory_estimated_gpu_bytes
        if metadata is not None and metadata.graphics_memory_estimated_gpu_bytes is not None
        else "",
        metadata.graphics_memory_conservative_gpu_bytes
        if metadata is not None and metadata.graphics_memory_conservative_gpu_bytes is not None
        else "",
        metadata.graphics_memory_budget_bytes
        if metadata is not None and metadata.graphics_memory_budget_bytes is not None
        else "",
        metadata.graphics_memory_usage_bytes
        if metadata is not None and metadata.graphics_memory_usage_bytes is not None
        else "",
        metadata.graphics_memory_headroom_bytes
        if metadata is not None and metadata.graphics_memory_headroom_bytes is not None
        else "",
        metadata.graphics_system_available_bytes
        if metadata is not None and metadata.graphics_system_available_bytes is not None
        else "",
        metadata.condition_cache_unique_variant_count if metadata is not None else "",
        metadata.condition_cache_gpu_synchronized if metadata is not None else "",
        metadata.condition_cache_cleanup_succeeded
        if metadata is not None and metadata.condition_cache_cleanup_succeeded is not None
        else "",
        metadata.condition_cache_cleanup_failure_count if metadata is not None else "",
        fixation.total_targets if fixation is not None else "",
        fixation.hit_count if fixation is not None else "",
        fixation.miss_count if fixation is not None else "",
        fixation.false_alarm_count if fixation is not None else "",
        format_float(fixation.accuracy_percent if fixation and fixation.total_targets else None),
        format_float(fixation.mean_rt_ms if fixation is not None else None),
        format_float(block_accuracy_percent),
        entry.run_spec.condition.requested_duration_seconds
        if entry.run_spec.condition.requested_duration_seconds is not None else "",
        entry.run_spec.display.total_frames / entry.run_spec.display.refresh_hz,
        entry.condition_presentation_index
        if entry.condition_presentation_index is not None else "",
        entry.condition_presentation_count
        if entry.condition_presentation_count is not None else "",
        *_run_randomization_values(entry.run_spec),
        ordering_policy or "",
        summary.participant_session_number or "",
        ";".join(summary.participant_metadata.manual_removed_electrodes or []),
        summary.participant_metadata.manual_removed_electrodes is not None,
        *_playback_cadence_values(run_result),
    ]


def _playback_cadence_values(run_result: RunExecutionSummary | None) -> tuple[object, ...]:
    cadence = run_result.playback_cadence if run_result is not None else None
    if cadence is None:
        return (None,) * len(_PLAYBACK_CADENCE_HEADER)
    return (
        cadence.status,
        cadence.expected_duration_s,
        cadence.observed_duration_s,
        cadence.duration_error_ms,
        cadence.observed_refresh_hz,
        cadence.observed_oddball_hz,
        cadence.earliest_offset_ms,
        cadence.latest_offset_ms,
    )


def _block_accuracy_percentages(
    session_plan: SessionPlan,
    run_results_by_id: dict[str, RunExecutionSummary],
) -> dict[int, float | None]:
    percentages: dict[int, float | None] = {}
    for block in session_plan.blocks:
        total_targets = 0
        hit_count = 0
        for entry in block.entries:
            run_result = run_results_by_id.get(entry.run_id)
            if run_result is None or run_result.fixation_task_summary is None:
                continue
            fixation = run_result.fixation_task_summary
            total_targets += fixation.total_targets
            hit_count += fixation.hit_count
        percentages[block.block_index] = (
            (hit_count / total_targets) * 100.0 if total_targets > 0 else None
        )
    return percentages


def _run_randomization_values(run_spec: RunSpec) -> tuple[object, ...]:
    provenance = run_spec.randomization
    if provenance is None:
        return ("",) * len(RANDOMIZATION_PROVENANCE_HEADER)
    return (
        provenance.mode,
        provenance.seeds.condition_order_seed,
        provenance.seeds.stimulus_seed,
        provenance.seeds.fixation_seed,
        provenance.algorithm_version,
        provenance.stimulus_order_seed,
        provenance.fixation_count_seed,
        provenance.fixation_onset_seed,
        provenance.modes.condition_order if provenance.modes is not None else provenance.mode,
        provenance.modes.stimulus if provenance.modes is not None else provenance.mode,
        provenance.modes.fixation if provenance.modes is not None else provenance.mode,
    )


def _datetime_value(value: object | None) -> str:
    if value is None:
        return ""
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _participant_colorblind_value(value: bool | None) -> str:
    if value is None:
        return ""
    return "Yes" if value else "No"
