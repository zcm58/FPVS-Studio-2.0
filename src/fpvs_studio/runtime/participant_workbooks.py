"""Participant and group results workbooks derived from project research history."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook  # type: ignore[import-untyped]
from openpyxl.styles import Alignment, Font, PatternFill  # type: ignore[import-untyped]
from openpyxl.utils import get_column_letter  # type: ignore[import-untyped]

from fpvs_studio.core.models import validate_project_relative_path
from fpvs_studio.core.paths import (
    LOGS_DIRNAME,
    ProjectPathResolver,
    from_project_relative_posix,
    logs_dir,
)
from fpvs_studio.core.serialization import (
    read_json_file,
    replace_file_atomically,
)
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.runtime.fixation import weighted_mean_rt_ms
from fpvs_studio.runtime.participant_history import (
    SESSION_CONDITION_HISTORY_FILENAME,
    ParticipantSessionNumberSource,
    group_participant_history,
    infer_participant_session_numbers,
    session_history_rows_aborted,
)
from fpvs_studio.runtime.reporting_csv import format_float, read_csv_rows
from fpvs_studio.runtime.reporting_lock import project_reporting_lock
from fpvs_studio.runtime.task_response_export import TASK_RESPONSES_FILENAME
from fpvs_studio.runtime.workbook_layout import autofit_workbook, autofit_worksheet

PARTICIPANT_SUMMARY_FILENAME = "participant_summary.csv"
PARTICIPANT_SUMMARY_XLSX_FILENAME = "participant_summary.xlsx"
GROUP_SUMMARY_XLSX_FILENAME = "group_summary.xlsx"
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
    history_rows = read_csv_rows(history_path) if history_path.is_file() else []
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
    if history_rows is None and history.is_file() and read_csv_rows(history):
        return
    tasks = log_root / TASK_RESPONSES_FILENAME
    if tasks.is_file() and read_csv_rows(tasks):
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
        history_rows = read_csv_rows(history_path) if history_path.is_file() else []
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


def _participant_summary_rows(
    project_root: Path,
    history_rows: list[dict[str, str]],
) -> list[list[object]]:
    grouped_rows = group_participant_history(history_rows)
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


def _participant_summary_row(project_root: Path, rows: list[dict[str, str]]) -> list[object]:
    ordered_rows = sorted(rows, key=_condition_history_order_key)
    total_targets = sum(_csv_int(row.get("total_targets")) or 0 for row in ordered_rows)
    hit_count = sum(_csv_int(row.get("hit_count")) or 0 for row in ordered_rows)
    false_alarm_count = sum(
        _csv_int(row.get("false_alarm_count")) or 0 for row in ordered_rows
    )
    mean_accuracy = (hit_count / total_targets) * 100.0 if total_targets > 0 else None
    mean_rt_ms = _weighted_mean_rt_ms(ordered_rows)
    aborted = session_history_rows_aborted(ordered_rows)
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
        format_float(mean_accuracy),
        format_float(mean_rt_ms),
    ]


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
    _save_workbook_atomically(workbook, path)


def _save_workbook_atomically(workbook: Any, path: Path) -> None:
    temporary_path: Path | None = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp",
                                delete=False) as handle:
            temporary_path = Path(handle.name)
        workbook.save(temporary_path)
        with temporary_path.open("r+b") as handle:
            os.fsync(handle.fileno())
        replace_file_atomically(temporary_path, path)
    finally:
        workbook.close()
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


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
    workbook.save(path)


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
        "Mean Accuracy Across All Conditions (%)": format_float(mean_accuracy),
        "Mean Reaction Time Across All Conditions (ms)": format_float(mean_rt_ms),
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
    return weighted_mean_rt_ms(
        (_csv_int(row.get(hit_count_column)), _csv_float(row.get(mean_rt_column))) for row in rows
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
