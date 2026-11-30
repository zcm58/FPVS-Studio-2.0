"""Crash-safe task journals and detailed or compact task-answer CSV rows."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from fpvs_studio.core.execution import SessionExecutionSummary
from fpvs_studio.core.paths import logs_dir
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.core.task_models import TaskResponseRecord
from fpvs_studio.runtime.reporting_csv import commit_numbered_rows, spreadsheet_safe_value
from fpvs_studio.runtime.reporting_lock import project_reporting_lock

TASK_RESPONSES_FILENAME = "task_responses.csv"
TASK_CHECKPOINT_DIRNAME = ".task-response-checkpoints"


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
        values.append("" if value is None else spreadsheet_safe_value(value))
    return tuple(values)


def task_response_row(response: TaskResponseRecord) -> tuple[object, ...]:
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
        spreadsheet_safe_value(response.text_value or ""),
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
    commit_numbered_rows(
        path, COMPACT_TASK_RESPONSES_HEADER,
        ([spreadsheet_safe_value(value) for value in (
            *prefix, *task_response_row(response), summary.participant_session_number or "",
        )] for response in responses),
        identity=("project_id", "participant_number", "participant_session_number", "session_id",
                  "run_id", "response_index"),
    )
    return path
