"""Writers for runtime-owned neutral session artifacts. It serializes RunSpec, SessionPlan
context, validation reports, and execution summaries into stable JSON, CSV, and XLSX
outputs after playback completes. This module owns export file emission only; scoring,
session flow, and engine behavior are provided by other runtime components."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from collections.abc import Iterable
from datetime import datetime, timezone
from itertools import chain
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook  # type: ignore[import-untyped]
from openpyxl.styles import Alignment, Font, PatternFill  # type: ignore[import-untyped]
from openpyxl.utils import get_column_letter  # type: ignore[import-untyped]

from fpvs_studio.core.execution import (
    FixationResponseRecord,
    FrameIntervalRecord,
    ResponseRecord,
    RunExecutionSummary,
    SessionExecutionSummary,
    TriggerRecord,
)
from fpvs_studio.core.models import DisplayValidationReport, validate_project_relative_path
from fpvs_studio.core.paths import (
    LOGS_DIRNAME,
    ProjectPathResolver,
    from_project_relative_posix,
    logs_dir,
)
from fpvs_studio.core.run_spec import (
    AttentionalBlinkRunSpec,
    AttentionalBlinkStreamRunSpec,
    RunSpec,
    StimulusEvent,
)
from fpvs_studio.core.serialization import (
    atomic_text_write,
    read_json_file,
    replace_file_atomically,
    write_json_file,
)
from fpvs_studio.core.session_plan import SessionEntry, SessionPlan
from fpvs_studio.core.task_models import TaskResponseRecord
from fpvs_studio.core.validation import validate_display_refresh
from fpvs_studio.runtime.image_order_exports import IMAGE_ORDER_FILENAME
from fpvs_studio.runtime.masking_report import (
    MASKING_SCENE_EVENTS_FILENAME,
    MASKING_SCENE_EVENTS_HEADER,
    MASKING_TRIALS_V2_FILENAME,
    MASKING_TRIALS_V2_HEADER,
    masking_scene_event_rows,
    masking_trial_v2_row,
)
from fpvs_studio.runtime.participant_history import (
    ParticipantSessionNumberSource,
    infer_participant_session_numbers,
    participant_session_history_identity,
    validate_history_scores,
)
from fpvs_studio.runtime.reporting_lock import project_reporting_lock
from fpvs_studio.runtime.research_io import (
    read_research_csv,
    safe_csv_text,
    save_workbook_atomically,
)
from fpvs_studio.runtime.workbook_layout import autofit_workbook, autofit_worksheet

SESSION_CONDITION_HISTORY_FILENAME = "session_condition_history.csv"
PARTICIPANT_SUMMARY_FILENAME = "participant_summary.csv"
PARTICIPANT_SUMMARY_XLSX_FILENAME = "participant_summary.xlsx"
GROUP_SUMMARY_XLSX_FILENAME = "group_summary.xlsx"
TASK_RESPONSES_FILENAME = "task_responses.csv"
ATTENTIONAL_BLINK_EVENTS_FILENAME = "attentional_blink_events.csv"
ATTENTIONAL_BLINK_STREAM_EVENTS_FILENAME = "attentional_blink_stream_events_v1.csv"
TASK_CHECKPOINT_DIRNAME = ".task-response-checkpoints"
ADMIN_TEST_PARTICIPANT_IDS = frozenset({"0", "00"})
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
PARTICIPANT_SUMMARY_HEADER = [
    "PID",
    "Age",
    "Sex",
    "Handedness",
    "Colorblind",
    "Session ID",
    "Condition Display Order Seed",
    "Image Display Order Seeds",
    "Total Targets",
    "Hits",
    "False Alarms",
    "Aborted Y/N",
    "Include In Analysis",
    "Mean Accuracy Across All Conditions (%)",
    "Mean Reaction Time Across All Conditions (ms)",
    "Session Number",
]
PARTICIPANT_SUMMARY_XLSX_SHEET_NAME = "Participant Summary"
GROUP_SUMMARY_XLSX_SHEET_NAME = "Group Summary"
GROUP_SUMMARY_HEADER = [
    "Row Type",
    "PID",
    "Age",
    "Sex",
    "Handedness",
    "Colorblind",
    "Session ID",
    "Condition Display Order Seed",
    "Image Display Order Seeds",
    "Included Sessions",
    "Excluded Sessions",
    "Total Targets",
    "Hits",
    "False Alarms",
    "Aborted Y/N",
    "Include In Analysis",
    "Mean Accuracy Across All Conditions (%)",
    "Mean Reaction Time Across All Conditions (ms)",
    "Generated At UTC",
    "Session Number",
]
_PARTICIPANT_SUMMARY_INTEGER_COLUMNS = frozenset(
    {
        "Total Targets",
        "Hits",
        "False Alarms",
        "Session Number",
    }
)
_PARTICIPANT_SUMMARY_FLOAT_COLUMNS = frozenset(
    {
        "Mean Accuracy Across All Conditions (%)",
        "Mean Reaction Time Across All Conditions (ms)",
    }
)
_GROUP_SUMMARY_INTEGER_COLUMNS = frozenset(
    {
        "Included Sessions",
        "Excluded Sessions",
        *_PARTICIPANT_SUMMARY_INTEGER_COLUMNS,
    }
)
_GROUP_SUMMARY_FLOAT_COLUMNS = _PARTICIPANT_SUMMARY_FLOAT_COLUMNS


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


def _write_csv(path: Path, header: Iterable[str], rows: Iterable[Iterable[object]] = ()) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            writer = csv.writer(handle)
            writer.writerow(list(header))
            writer.writerows(rows)
            handle.flush()
            os.fsync(handle.fileno())
        replace_file_atomically(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _commit_numbered_rows(
    path: Path, header: list[str], rows: Iterable[Iterable[object]], *, identity: tuple[str, ...],
) -> None:
    """Atomically replace numbered execution rows; retain unnumbered legacy batches.

    The caller holds the project reporting lock. A numbered visit is the execution
    identity; a compiled session ID alone is deliberately never enough to replace data.
    """

    incoming_buffer = io.StringIO(newline="")
    writer = csv.writer(incoming_buffer)
    writer.writerow(header)
    writer.writerows(rows)
    incoming_buffer.seek(0)
    incoming = list(csv.DictReader(incoming_buffer))
    existing: list[dict[str, str]] = []
    if path.is_file() and path.stat().st_size:
        existing = _upgrade_csv_header(path, header)
    replacements = {
        tuple(row.get(column, "") for column in identity): row
        for row in incoming if row.get("participant_session_number")
    }
    replacement_keys = set(replacements)
    committed: list[dict[str, str]] = []
    for row in existing:
        key = tuple(row.get(column, "") for column in identity)
        if row.get("participant_session_number") and key in replacement_keys:
            replacement = replacements.pop(key, None)
            if replacement is not None:
                committed.append(replacement)
        else:
            committed.append(row)
    committed.extend(replacements.values())
    committed.extend(row for row in incoming if not row.get("participant_session_number"))
    _write_csv(path, header, ([row.get(column, "") for column in header]
                              for row in committed))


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


def append_task_response_checkpoint(path: Path, response: object) -> None:
    """Append one raw task response to a crash-safe participant research journal."""

    path.parent.mkdir(parents=True, exist_ok=True)
    model_dump = getattr(response, "model_dump", None)
    payload = model_dump(mode="json") if callable(model_dump) else response
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False))
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def compact_task_checkpoint_path(
    project_root: Path,
    *,
    participant_number: str,
    session_id: str,
    participant_session_number: int | None = None,
    execution_id: str | None = None,
) -> Path:
    """Return a contained, opaque checkpoint path for one compact-mode session."""

    identity_text = f"{participant_number}\0{session_id}"
    if participant_session_number is not None:
        identity_text += f"\0{participant_session_number}"
    if execution_id is not None:
        identity_text += f"\0{execution_id}"
    identity = identity_text.encode()
    filename = f"{hashlib.sha256(identity).hexdigest()[:24]}.jsonl"
    return logs_dir(project_root) / TASK_CHECKPOINT_DIRNAME / filename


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


def _task_csv_value(value: object) -> object:
    """Protect raw task text from spreadsheet formula interpretation."""

    if not isinstance(value, str):
        return value
    visible_prefix = value.lstrip(" \t\r\n")
    return f"'{value}" if visible_prefix.startswith(("=", "+", "-", "@")) else value


BACKWARD_COUNTING_FIELDS = [
    "role", "link_id", "start_number", "subtraction_step", "interval_seconds",
    "duration_basis", "observed_interval_seconds", "interval_completed", "endpoint",
    "estimated_steps", "subtraction_remainder", "steps_per_second",
    "baseline_steps_per_second", "baseline_rate_ratio",
]


MODIFIER_FIELDS = [
    "modifier_id", "name", "kind", "session_baseline", "requested_modifier_ids",
]
IMAGE_MEMORY_FIELDS = [
    "role", "link_id", "target_item_ids", "foil_item_ids", "study_order",
    "recognition_order", "image_paths", "target_count", "targets_selected",
    "exact_set_correct", "completed",
]


TASK_RESPONSES_HEADER = [
    "response_index",
    "task_id",
    "step_id",
    "phase",
    "condition_id",
    "run_id",
    "block_index",
    "global_order_index",
    "repetition_index",
    "step_repetition_index",
    "attempt_index",
    "question_id",
    "response_kind",
    "key",
    "selected_option_ids",
    "text_value",
    "numeric_value",
    "mouse_x",
    "mouse_y",
    "mouse_button",
    "reaction_time_s",
    "key_reaction_time_s",
    "key_duration_s",
    "realized_option_order",
    "valid",
    "correct",
    "score",
    "timed_out",
    "aborted",
    *[f"backward_counting_{field}" for field in BACKWARD_COUNTING_FIELDS],
    "modifier_id",
    *[f"modifier_{field}" for field in MODIFIER_FIELDS[1:]],
    *[f"image_memory_{field}" for field in IMAGE_MEMORY_FIELDS],
]


def _task_detail_values(record: object, fields: list[str]) -> tuple[object, ...]:
    model_dump = getattr(record, "model_dump", None)
    payload = model_dump(mode="json") if callable(model_dump) else {}
    values: list[object] = []
    for field in fields:
        value = payload.get(field)
        if isinstance(value, list):
            value = ";".join(str(item) for item in value)
        elif isinstance(value, dict):
            value = json.dumps(value, ensure_ascii=False, sort_keys=True)
        values.append("" if value is None else _task_csv_value(value))
    return tuple(values)


def _task_response_row(response: TaskResponseRecord) -> tuple[object, ...]:
    selected_ids = response.selected_option_ids
    option_order = response.realized_option_order
    phase = response.phase
    response_kind = response.response_kind
    counting = (
        response.backward_counting.model_dump(mode="json")
        if response.backward_counting is not None else {}
    )
    return (
        response.response_index,
        response.task_id,
        response.step_id,
        getattr(phase, "value", phase),
        response.condition_id,
        response.run_id,
        response.block_index,
        response.global_order_index,
        response.repetition_index,
        response.step_repetition_index,
        response.attempt_index,
        response.question_id or "",
        getattr(response_kind, "value", response_kind),
        response.key or "",
        ";".join(selected_ids),
        _task_csv_value(response.text_value or ""),
        response.numeric_value if response.numeric_value is not None else "",
        response.mouse_x if response.mouse_x is not None else "",
        response.mouse_y if response.mouse_y is not None else "",
        response.mouse_button if response.mouse_button is not None else "",
        response.reaction_time_s if response.reaction_time_s is not None else "",
        response.key_reaction_time_s
        if response.key_reaction_time_s is not None
        else "",
        response.key_duration_s if response.key_duration_s is not None else "",
        ";".join(option_order),
        response.valid,
        response.correct if response.correct is not None else "",
        response.score if response.score is not None else "",
        response.timed_out,
        response.aborted,
        *(counting.get(field) if counting.get(field) is not None else ""
          for field in BACKWARD_COUNTING_FIELDS),
        *_task_detail_values(response.modifier, MODIFIER_FIELDS),
        *_task_detail_values(response.image_memory, IMAGE_MEMORY_FIELDS),
    )


COMPACT_TASK_RESPONSES_HEADER = [
    "logged_at_utc",
    "project_id",
    "participant_number",
    "session_id",
    "session_seed",
    "session_aborted",
    "session_abort_reason",
    *TASK_RESPONSES_HEADER,
    "participant_session_number",
]


def append_compact_task_responses(
    project_root: Path,
    session_plan: SessionPlan,
    summary: SessionExecutionSummary,
) -> Path | None:
    """Append raw task answers to the compact, session-keyed research log."""

    with project_reporting_lock(project_root):
        return _append_compact_task_responses_unlocked(project_root, session_plan, summary)


def _append_compact_task_responses_unlocked(
    project_root: Path,
    session_plan: SessionPlan,
    summary: SessionExecutionSummary,
) -> Path | None:

    responses = [
        response
        for run_result in summary.run_results
        for response in run_result.task_responses
    ]
    if not responses:
        return None

    path = logs_dir(project_root) / TASK_RESPONSES_FILENAME
    logged_at = datetime.now(timezone.utc).isoformat()
    prefix = (
        logged_at,
        session_plan.project_id,
        summary.participant_number or "",
        summary.session_id,
        summary.random_seed if summary.random_seed is not None else "",
        summary.aborted,
        summary.abort_reason or "",
    )
    _commit_numbered_rows(
        path, COMPACT_TASK_RESPONSES_HEADER,
        ([_task_csv_value(value) for value in (
            *prefix, *_task_response_row(response), summary.participant_session_number or "",
        )] for response in responses),
        identity=("project_id", "participant_number", "participant_session_number", "session_id",
                  "run_id", "response_index"),
    )
    return path


def _image_order_rows(
    run: RunSpec, result: RunExecutionSummary | None, *, entry: SessionEntry | None = None,
) -> Iterable[tuple[object, ...]]:
    """Relate the compiled order to the executed frame prefix without inferring onset times."""
    if run.attentional_blink is not None or run.scene_stream is not None:
        return
    repeat = entry.condition_presentation_index if entry else (
        run.randomization.condition_presentation_index if run.randomization else None
    )
    prefix = (
        entry.global_order_index if entry else None, entry.block_index if entry else None,
        safe_csv_text(run.condition.name), repeat, safe_csv_text(run.run_id),
        safe_csv_text(result.engine_name) if result else None,
        result.aborted if result else None,
    )
    for event in run.stimulus_sequence:
        if event.image_path is None or event.is_blank:
            continue
        completed = None
        if result is None:
            status = "no_run_result"
        else:
            remaining = result.completed_frames - event.on_start_frame
            completed = max(0, min(remaining, event.on_frames))
            if completed == 0:
                status = "not_reached"
            elif completed < event.on_frames:
                status = "partial"
            else:
                status = "complete"
        yield (
            *prefix, event.sequence_index, event.role, safe_csv_text(event.image_path),
            event.on_start_frame, event.on_frames, completed, status,
        )


def _write_image_order(output_dir: Path, rows: Iterable[tuple[object, ...]]) -> None:
    iterator = iter(rows)
    first = next(iterator, None)
    if first is None:
        return
    _write_csv(
        output_dir / IMAGE_ORDER_FILENAME,
        [
            "global_order_index", "block_index", "condition_name", "condition_presentation_index",
            "run_id", "engine", "run_aborted", "sequence_index", "role", "image_path",
            "planned_start_frame", "planned_on_frames", "completed_on_frames", "frame_status",
        ],
        chain((first,), iterator),
    )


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


def _fixation_response_row(
    event: FixationResponseRecord, summary: RunExecutionSummary,
) -> tuple[object, ...]:
    return (
        event.event_index,
        event.start_frame,
        event.duration_frames,
        event.responded,
        event.first_response_key,
        event.response_frame,
        event.response_time_s,
        event.rt_frames,
        event.outcome,
        event.target_onset_time_s,
        event.rt_s,
        (
            summary.runtime_metadata.fixation_rt_scoring_source
            if summary.runtime_metadata is not None
            else ""
        ),
    )


def _response_row(response: ResponseRecord, summary: RunExecutionSummary) -> tuple[object, ...]:
    return (
        response.response_index,
        response.key,
        response.frame_index,
        response.time_s,
        response.matched_event_index,
        response.rt_frames,
        response.correct,
        response.outcome,
        response.rt_s,
        (
            summary.runtime_metadata.fixation_rt_scoring_source
            if summary.runtime_metadata is not None
            else ""
        ),
    )


def _frame_interval_row(interval: FrameIntervalRecord) -> tuple[object, ...]:
    return (interval.frame_index, interval.interval_s)


def _trigger_row(trigger: TriggerRecord) -> tuple[object, ...]:
    return (
        trigger.trigger_index,
        trigger.frame_index,
        trigger.time_s,
        trigger.code,
        trigger.label,
        trigger.backend_name,
        trigger.status,
        trigger.message,
    )


def write_run_artifacts(output_dir: Path, run_spec: RunSpec, summary: RunExecutionSummary) -> None:
    """Write the per-run artifact set for one executed `RunSpec`."""

    output_dir.mkdir(parents=True, exist_ok=True)
    write_json_file(output_dir / "runspec.json", run_spec)
    _write_execution_summary(output_dir / "run_summary.json", summary)
    if summary.runtime_metadata is not None:
        write_json_file(output_dir / "runtime_metadata.json", summary.runtime_metadata)
    write_json_file(output_dir / "display_report.json", _display_report_for_run(run_spec))
    if run_spec.scene_stream is not None:
        _write_csv(output_dir / MASKING_SCENE_EVENTS_FILENAME, MASKING_SCENE_EVENTS_HEADER,
                   masking_scene_event_rows(run_spec, summary))
    if isinstance(run_spec.attentional_blink, AttentionalBlinkRunSpec):
        _write_csv(
            output_dir / ATTENTIONAL_BLINK_EVENTS_FILENAME,
            ATTENTIONAL_BLINK_EVENTS_HEADER,
            _attentional_blink_event_rows(run_spec, summary),
        )
    elif isinstance(run_spec.attentional_blink, AttentionalBlinkStreamRunSpec):
        _write_csv(
            output_dir / ATTENTIONAL_BLINK_STREAM_EVENTS_FILENAME,
            ATTENTIONAL_BLINK_STREAM_EVENTS_HEADER,
            _attentional_blink_stream_event_rows(run_spec, summary),
        )

    _write_csv(
        output_dir / "events.csv",
        _EVENTS_HEADER,
        [_event_row(event) for event in run_spec.stimulus_sequence],
    )
    if summary.session_id is None:
        _write_image_order(output_dir, _image_order_rows(run_spec, summary))
    _write_csv(
        output_dir / "fixation_events.csv",
        _FIXATION_EVENTS_HEADER,
        [_fixation_response_row(event, summary) for event in summary.fixation_responses],
    )
    _write_csv(
        output_dir / "responses.csv",
        _RESPONSES_HEADER,
        [_response_row(response, summary) for response in summary.response_log],
    )
    _write_csv(
        output_dir / "frame_intervals.csv",
        _FRAME_INTERVALS_HEADER,
        [_frame_interval_row(interval) for interval in summary.frame_intervals],
    )
    _write_csv(
        output_dir / "trigger_log.csv",
        _TRIGGER_LOG_HEADER,
        [_trigger_row(trigger) for trigger in summary.trigger_log],
    )
    _write_csv(
        output_dir / "task_responses.csv",
        TASK_RESPONSES_HEADER,
        [_task_response_row(response) for response in summary.task_responses],
    )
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
        _write_csv(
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
        _write_csv(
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
        _write_csv(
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

    _write_csv(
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

    _write_csv(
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
    _write_csv(
        output_dir / "events.csv",
        ["run_id", *_EVENTS_HEADER],
        [
            (entry.run_id, *_event_row(event))
            for entry in ordered_entries
            for event in entry.run_spec.stimulus_sequence
        ],
    )
    _write_image_order(
        output_dir,
        (
            row for entry in ordered_entries
            for row in _image_order_rows(
                entry.run_spec, run_results.get(entry.run_id), entry=entry,
            )
        ),
    )
    _write_csv(
        output_dir / "fixation_events.csv",
        ["run_id", *_FIXATION_EVENTS_HEADER],
        [
            (run_result.run_id, *_fixation_response_row(event, run_result))
            for run_result in summary.run_results
            for event in run_result.fixation_responses
        ],
    )
    _write_csv(
        output_dir / "responses.csv",
        ["run_id", *_RESPONSES_HEADER],
        [
            (run_result.run_id, *_response_row(response, run_result))
            for run_result in summary.run_results
            for response in run_result.response_log
        ],
    )
    _write_csv(
        output_dir / "frame_intervals.csv",
        ["run_id", *_FRAME_INTERVALS_HEADER],
        [
            (run_result.run_id, *_frame_interval_row(interval))
            for run_result in summary.run_results
            for interval in run_result.frame_intervals
        ],
    )
    _write_csv(
        output_dir / "trigger_log.csv",
        ["run_id", *_TRIGGER_LOG_HEADER],
        [
            (run_result.run_id, *_trigger_row(trigger))
            for run_result in summary.run_results
            for trigger in run_result.trigger_log
        ],
    )
    _write_csv(
        output_dir / "task_responses.csv",
        ["session_run_id", *TASK_RESPONSES_HEADER],
        [
            (run_result.run_id, *_task_response_row(response))
            for run_result in summary.run_results
            for response in run_result.task_responses
        ],
    )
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
    _commit_numbered_rows(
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
        _commit_numbered_rows(
            logs_dir(project_root) / MASKING_TRIALS_V2_FILENAME, MASKING_TRIALS_V2_HEADER,
            (masking_trial_v2_row(entry, results[entry.run_id]) for entry in entries),
            identity=("project_id", "participant_number", "participant_session_number",
                      "session_id", "run_id"),
        )
        _commit_numbered_rows(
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
        yield tuple(_task_csv_value(value) for value in (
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
        yield tuple(_task_csv_value(value) for value in (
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
        _commit_numbered_rows(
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
        _commit_numbered_rows(
            path, ATTENTIONAL_BLINK_STREAM_EVENTS_HEADER,
            (row for entry in stream_entries for row in _attentional_blink_stream_event_rows(
                entry.run_spec, results[entry.run_spec.run_id], entry=entry,
            )),
            identity=("project_id", "participant_number", "participant_session_number",
                      "session_id", "run_id", "sequence_index"),
        )


def write_participant_summary(project_root: Path, *, require_data: bool = False) -> Path:
    """Write the project participant-results workbook without a duplicate CSV."""

    with project_reporting_lock(project_root):
        return _write_participant_summary_unlocked(project_root, require_data=require_data)


def _write_participant_summary_unlocked(
    project_root: Path, *, require_data: bool = False,
) -> Path:
    log_root = logs_dir(project_root)
    xlsx_path = log_root / PARTICIPANT_SUMMARY_XLSX_FILENAME
    history_path = log_root / SESSION_CONDITION_HISTORY_FILENAME
    history_rows = _read_csv_dict_rows(history_path) if history_path.is_file() else []
    if require_data:
        _require_participant_summary_data(project_root, history_rows)
    participant_summary_rows = _participant_summary_rows(project_root, history_rows)
    _write_participant_summary_xlsx(
        xlsx_path, participant_summary_rows, project_root=project_root,
        history_rows=history_rows,
    )
    return xlsx_path


def _require_participant_summary_data(
    project_root: Path, history_rows: list[dict[str, str]] | None = None,
) -> None:
    from fpvs_studio.runtime.participant_results import has_captured_participant_results

    if history_rows or has_captured_participant_results(project_root):
        return
    log_root = logs_dir(project_root)
    history = log_root / SESSION_CONDITION_HISTORY_FILENAME
    if history_rows is None and history.is_file() and _read_csv_dict_rows(history):
        return
    tasks = log_root / TASK_RESPONSES_FILENAME
    if tasks.is_file() and _read_csv_dict_rows(tasks):
        return
    raise ValueError("No participant results are available. Run a participant session first.")


def ensure_participant_summary(project_root: Path) -> Path:
    """Return the current results workbook, rebuilding it only when necessary."""
    log_root = logs_dir(project_root)
    path = log_root / PARTICIPANT_SUMMARY_XLSX_FILENAME
    with project_reporting_lock(project_root):
        if _participant_summary_is_stale(project_root, path):
            return _write_participant_summary_unlocked(project_root, require_data=True)
        _require_participant_summary_data(project_root)
        return path


def refresh_participant_summary_if_stale(project_root: Path) -> Path | None:
    """Refresh the workbook when recorded results change or sheets are missing."""

    from fpvs_studio.runtime.participant_results import participant_results_source_paths

    log_root = logs_dir(project_root)
    history_path = log_root / SESSION_CONDITION_HISTORY_FILENAME
    # History establishes there is something to check. Inventory its sources
    # only after acquiring the lock that protects the freshness decision.
    if not history_path.is_file() and not participant_results_source_paths(project_root):
        return None

    with project_reporting_lock(project_root):
        path = log_root / PARTICIPANT_SUMMARY_XLSX_FILENAME
        if _participant_summary_is_stale(project_root, path):
            return _write_participant_summary_unlocked(project_root)
        return None


def _participant_summary_is_stale(project_root: Path, path: Path) -> bool:
    from fpvs_studio.runtime.participant_results import participant_results_source_paths

    paths = ProjectPathResolver(project_root)
    workbook = paths.resolve(path.relative_to(project_root).as_posix())
    history, tasks = (
        paths.resolve(f"{LOGS_DIRNAME}/{name}")
        for name in (SESSION_CONDITION_HISTORY_FILENAME, TASK_RESPONSES_FILENAME)
    )
    if not workbook.is_file():
        return True
    workbook_mtime = workbook.stat().st_mtime_ns
    if any(
        source.is_file() and source.stat().st_mtime_ns > workbook_mtime
        for source in (history, tasks)
    ):
        return True
    if any(
        source.stat().st_mtime_ns > workbook_mtime
        for source in participant_results_source_paths(project_root)
    ):
        return True
    return _summary_output_schema_is_stale(workbook)


def _summary_output_schema_is_stale(path: Path) -> bool:
    from fpvs_studio.runtime.participant_results import DEMOGRAPHIC_ANSWERS_SHEET_NAME

    try:
        workbook = load_workbook(path, read_only=True)
        try:
            worksheet = workbook[PARTICIPANT_SUMMARY_XLSX_SHEET_NAME]
            header = list(next(worksheet.iter_rows(values_only=True), ()))
            return header != PARTICIPANT_SUMMARY_HEADER or not {
                "Demographics", DEMOGRAPHIC_ANSWERS_SHEET_NAME, "Fixation by Condition",
                "Fixation Responses", "Task Answers", "Results Notes",
            }.issubset(workbook.sheetnames)
        finally:
            workbook.close()
    except PermissionError:
        raise
    except (OSError, ValueError, KeyError, BadZipFile):
        return True


def write_group_summary(project_root: Path, output_path: Path) -> Path:
    """Write a manual compact group-level summary workbook for the project."""

    with project_reporting_lock(project_root):
        history_path = logs_dir(project_root) / SESSION_CONDITION_HISTORY_FILENAME
        history_rows = _read_csv_dict_rows(history_path) if history_path.is_file() else []
        participant_rows = [
            dict(zip(PARTICIPANT_SUMMARY_HEADER, (str(value) for value in row), strict=True))
            for row in _participant_summary_rows(project_root, history_rows)
        ]
    if not participant_rows:
        raise ValueError(
            "No participant summary rows are available. Run at least one participant "
            "session before exporting a group summary."
        )

    path = _ensure_xlsx_path(output_path)
    generated_at = datetime.now(timezone.utc).isoformat()
    _write_group_summary_xlsx(path, participant_rows, generated_at=generated_at)
    return path


def _upgrade_csv_header(path: Path, header: list[str]) -> list[dict[str, str]]:
    """Add compatible export fields with an atomic replacement of the old table."""

    columns, rows = read_research_csv(path)
    if columns != header:
        if not columns or any(column not in header for column in columns):
            raise ValueError(
                f"{path.name} has an incompatible header; existing data was preserved."
            )
        _write_csv(path, header, ([row.get(column, "") for column in header] for row in rows))
    return rows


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
        _float_value(metadata.timing_qc_max_interval_s if metadata is not None else None),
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
        _float_value(fixation.accuracy_percent if fixation is not None else None),
        _float_value(fixation.mean_rt_ms if fixation is not None else None),
        _float_value(block_accuracy_percent),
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


def _read_csv_dict_rows(path: Path) -> list[dict[str, str]]:
    return read_research_csv(path)[1]


def _participant_summary_rows(
    project_root: Path,
    history_rows: list[dict[str, str]],
) -> list[list[object]]:
    validate_history_scores(history_rows)
    grouped_rows = _participant_session_history_groups(history_rows)
    groups = list(grouped_rows.values())
    session_numbers = infer_participant_session_numbers([
        ParticipantSessionNumberSource(
            _first_non_blank(rows, "participant_number"),
            Path(_first_non_blank(rows, "output_dir")).name,
            _first_non_blank(rows, "session_started_at")
            or _first_non_blank(rows, "session_finished_at")
            or _first_non_blank(rows, "logged_at_utc"),
            _csv_int(_first_non_blank(rows, "participant_session_number")),
        )
        for rows in groups
    ])
    return [
        [*_participant_summary_row(project_root, rows), session_number]
        for rows, session_number in zip(groups, session_numbers, strict=True)
    ]


def _participant_session_history_groups(
    history_rows: list[dict[str, str]],
) -> dict[tuple[str, str, str, str], list[dict[str, str]]]:
    """Group non-admin history rows by the participant-summary session identity."""

    grouped_rows: dict[tuple[str, str, str, str], list[dict[str, str]]] = {}
    for row in history_rows:
        if _is_admin_test_participant_id(row.get("participant_number", "")):
            continue
        key = _participant_session_history_identity(row)
        if not any(key):
            continue
        grouped_rows.setdefault(key, []).append(row)
    return grouped_rows


def _participant_session_history_identity(row: dict[str, str]) -> tuple[str, str, str, str]:
    """Return the participant-summary identity for one condition-history row."""

    return participant_session_history_identity(row)


def _is_admin_test_participant_id(participant_number: str) -> bool:
    return participant_number.strip() in ADMIN_TEST_PARTICIPANT_IDS


def _participant_summary_row(project_root: Path, rows: list[dict[str, str]]) -> list[object]:
    ordered_rows = sorted(rows, key=_condition_history_order_key)
    total_targets = sum(_csv_int(row.get("total_targets")) or 0 for row in ordered_rows)
    hit_count = sum(_csv_int(row.get("hit_count")) or 0 for row in ordered_rows)
    false_alarm_count = sum(
        _csv_int(row.get("false_alarm_count")) or 0 for row in ordered_rows
    )
    mean_accuracy = (hit_count / total_targets) * 100.0 if total_targets > 0 else None
    mean_rt_ms = _weighted_mean_rt_ms(ordered_rows)
    aborted = _session_history_rows_aborted(ordered_rows)
    return [
        _first_non_blank(ordered_rows, "participant_number"),
        _first_non_blank(ordered_rows, "participant_age"),
        _first_non_blank(ordered_rows, "participant_sex"),
        _first_non_blank(ordered_rows, "participant_handedness"),
        _first_non_blank(ordered_rows, "participant_colorblind"),
        _first_non_blank(ordered_rows, "session_id"),
        _first_non_blank(ordered_rows, "session_seed"),
        _image_display_order_seed_text(project_root, ordered_rows),
        total_targets,
        hit_count,
        false_alarm_count,
        "Y" if aborted else "N",
        "N" if aborted else "Y",
        _float_value(mean_accuracy),
        _float_value(mean_rt_ms),
    ]


def _session_history_rows_aborted(rows: list[dict[str, str]]) -> bool:
    """Return whether any condition row aborts its whole participant session."""

    return any(
        _csv_bool(row.get("session_aborted")) or _csv_bool(row.get("run_aborted"))
        for row in rows
    )


def _write_participant_summary_xlsx(
    path: Path, rows: list[list[object]], *, project_root: Path | None = None,
    history_rows: list[dict[str, str]] | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = PARTICIPANT_SUMMARY_XLSX_SHEET_NAME
    worksheet.append(PARTICIPANT_SUMMARY_HEADER)
    for row in rows:
        worksheet.append(
            [
                _summary_xlsx_value(
                    header,
                    value,
                    integer_columns=_PARTICIPANT_SUMMARY_INTEGER_COLUMNS,
                    float_columns=_PARTICIPANT_SUMMARY_FLOAT_COLUMNS,
                )
                for header, value in zip(PARTICIPANT_SUMMARY_HEADER, row, strict=True)
            ]
        )

    if worksheet.max_column > 0:
        worksheet.auto_filter.ref = worksheet.dimensions
    worksheet.freeze_panes = "A2"
    _format_summary_xlsx(
        worksheet,
        integer_columns=_PARTICIPANT_SUMMARY_INTEGER_COLUMNS,
        float_columns=_PARTICIPANT_SUMMARY_FLOAT_COLUMNS,
    )
    if project_root is not None:
        from fpvs_studio.runtime.participant_results import add_participant_results_sheets

        try:
            add_participant_results_sheets(workbook, project_root, history_rows or [])
        except Exception:
            workbook.close()
            raise
    else:
        autofit_workbook(workbook)
    save_workbook_atomically(workbook, path)


def _write_group_summary_xlsx(
    path: Path,
    participant_rows: list[dict[str, str]],
    *,
    generated_at: str,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = GROUP_SUMMARY_XLSX_SHEET_NAME
    worksheet.append(GROUP_SUMMARY_HEADER)
    for row in _group_summary_rows(participant_rows, generated_at=generated_at):
        worksheet.append(
            [
                _summary_xlsx_value(
                    header,
                    row.get(header, ""),
                    integer_columns=_GROUP_SUMMARY_INTEGER_COLUMNS,
                    float_columns=_GROUP_SUMMARY_FLOAT_COLUMNS,
                )
                for header in GROUP_SUMMARY_HEADER
            ]
        )

    if worksheet.max_column > 0:
        worksheet.auto_filter.ref = worksheet.dimensions
    worksheet.freeze_panes = "A2"
    _format_summary_xlsx(
        worksheet,
        integer_columns=_GROUP_SUMMARY_INTEGER_COLUMNS,
        float_columns=_GROUP_SUMMARY_FLOAT_COLUMNS,
    )
    autofit_workbook(workbook)
    save_workbook_atomically(workbook, path)


def _group_summary_rows(
    participant_rows: list[dict[str, str]],
    *,
    generated_at: str,
) -> list[dict[str, object]]:
    included_rows = [
        row
        for row in participant_rows
        if row.get("Include In Analysis", "").strip().upper() == "Y"
    ]
    total_targets = sum(_csv_int(row.get("Total Targets")) or 0 for row in included_rows)
    hit_count = sum(_csv_int(row.get("Hits")) or 0 for row in included_rows)
    false_alarm_count = sum(_csv_int(row.get("False Alarms")) or 0 for row in included_rows)
    mean_accuracy = (hit_count / total_targets) * 100.0 if total_targets > 0 else None
    mean_rt_ms = _weighted_mean_rt_ms(
        included_rows,
        hit_count_column="Hits",
        mean_rt_column="Mean Reaction Time Across All Conditions (ms)",
    )
    included_aborted = any(
        row.get("Aborted Y/N", "").strip().upper() == "Y" for row in included_rows
    )
    group_row: dict[str, object] = {
        "Row Type": "Group Summary",
        "PID": "GROUP_INCLUDED",
        "Included Sessions": len(included_rows),
        "Excluded Sessions": len(participant_rows) - len(included_rows),
        "Total Targets": total_targets,
        "Hits": hit_count,
        "False Alarms": false_alarm_count,
        "Aborted Y/N": "Y" if included_aborted else "N" if included_rows else "",
        "Include In Analysis": "Y" if included_rows else "",
        "Mean Accuracy Across All Conditions (%)": _float_value(mean_accuracy),
        "Mean Reaction Time Across All Conditions (ms)": _float_value(mean_rt_ms),
        "Generated At UTC": generated_at,
    }
    session_rows: list[dict[str, object]] = [
        {
            "Row Type": "Participant Session",
            **{header: row.get(header, "") for header in PARTICIPANT_SUMMARY_HEADER},
            "Generated At UTC": generated_at,
        }
        for row in participant_rows
    ]
    return [group_row, *session_rows]


def _summary_xlsx_value(
    header: str,
    value: object,
    *,
    integer_columns: frozenset[str],
    float_columns: frozenset[str],
) -> object:
    if header in integer_columns:
        parsed_int = _csv_int(str(value))
        return parsed_int if parsed_int is not None else None
    if header in float_columns:
        parsed_float = _csv_float(str(value))
        return parsed_float if parsed_float is not None else None
    return value


def _format_summary_xlsx(
    worksheet: Any,
    *,
    integer_columns: frozenset[str],
    float_columns: frozenset[str],
) -> None:
    centered = Alignment(horizontal="center", vertical="center", wrap_text=True)
    header_fill = PatternFill(fill_type="solid", fgColor="D9EAF7")
    for row in worksheet.iter_rows():
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            cell.alignment = centered
            if cell.row == 1:
                cell.font = Font(bold=True)
                cell.fill = header_fill
            if cell.value is None:
                continue
            header = worksheet.cell(row=1, column=cell.column).value
            if header in integer_columns:
                cell.number_format = "0"
            elif header in float_columns:
                cell.number_format = "0.00"

    for column_index in range(1, worksheet.max_column + 1):
        worksheet.column_dimensions[get_column_letter(column_index)].alignment = centered
    autofit_worksheet(worksheet)


def _ensure_xlsx_path(path: Path) -> Path:
    return path if path.suffix.lower() == ".xlsx" else path.with_suffix(".xlsx")


def _condition_history_order_key(row: dict[str, str]) -> tuple[int, str]:
    return (_csv_int(row.get("global_order_index")) or 0, row.get("run_id", ""))


def _weighted_mean_rt_ms(
    rows: list[dict[str, str]],
    *,
    hit_count_column: str = "hit_count",
    mean_rt_column: str = "mean_rt_ms",
) -> float | None:
    weighted_rt_sum = 0.0
    hit_count_for_rt = 0
    for row in rows:
        hit_count = _csv_int(row.get(hit_count_column))
        mean_rt_ms = _csv_float(row.get(mean_rt_column))
        if hit_count is None or hit_count <= 0 or mean_rt_ms is None:
            continue
        weighted_rt_sum += mean_rt_ms * hit_count
        hit_count_for_rt += hit_count
    return weighted_rt_sum / hit_count_for_rt if hit_count_for_rt > 0 else None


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


def _image_display_order_seed_text(
    project_root: Path,
    rows: list[dict[str, str]],
) -> str:
    plan_seed_lookup = (
        _session_plan_run_seed_lookup(project_root, _first_non_blank(rows, "output_dir"))
        if any(row.get("run_id") and not row.get("run_seed") for row in rows) else {}
    )
    parts: list[str] = []
    seen_run_ids: set[str] = set()
    for row in rows:
        run_id = row.get("run_id", "")
        if not run_id or run_id in seen_run_ids:
            continue
        seed = row.get("run_seed", "") or plan_seed_lookup.get(run_id, "")
        if seed:
            parts.append(f"{run_id}={seed}")
        seen_run_ids.add(run_id)
    return "; ".join(parts)


def _session_plan_run_seed_lookup(project_root: Path, output_dir: str) -> dict[str, str]:
    if not output_dir:
        return {}
    try:
        relative_output_dir = validate_project_relative_path(output_dir)
    except ValueError:
        return {}

    session_dir = from_project_relative_posix(project_root, relative_output_dir)
    try:
        session_dir.resolve().relative_to(project_root.resolve())
    except (OSError, ValueError):
        return {}

    session_plan_path = session_dir / "session_plan.json"
    if not session_plan_path.is_file():
        return {}
    try:
        session_plan = read_json_file(session_plan_path, SessionPlan)
    except Exception:
        return {}
    return {
        entry.run_id: str(entry.run_spec.random_seed)
        for entry in session_plan.ordered_entries()
    }


def _first_non_blank(rows: list[dict[str, str]], column: str) -> str:
    for row in rows:
        value = row.get(column, "")
        if value:
            return value
    return ""


def _csv_int(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _csv_float(value: str | None) -> float | None:
    if value is None or not value.strip():
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _csv_bool(value: str | None) -> bool:
    return value is not None and value.strip().lower() in {"1", "true", "yes", "y"}


def _datetime_value(value: object | None) -> str:
    if value is None:
        return ""
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _participant_colorblind_value(value: bool | None) -> str:
    if value is None:
        return ""
    return "Yes" if value else "No"


def _float_value(value: float | None) -> str:
    return "" if value is None else f"{value:.2f}"
