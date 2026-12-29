"""Runtime helpers for participant-session history lookup. It reads prior execution
summaries and naming conventions so launch flows can resolve stable output labels
without changing core contracts. The module owns runtime filesystem history queries
only; scoring, compilation, and export writing stay in adjacent runtime or core layers."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from random import SystemRandom
from typing import Protocol

from fpvs_studio.core.enums import RunMode
from fpvs_studio.core.execution import ParticipantMetadata, SessionExecutionSummary
from fpvs_studio.core.paths import logs_dir, runs_dir
from fpvs_studio.core.serialization import read_json_file
from fpvs_studio.runtime.reporting_csv import format_float
from fpvs_studio.runtime.research_io import read_research_csv

ADMIN_TEST_PARTICIPANT_IDS = frozenset({"0", "00"})
SESSION_CONDITION_HISTORY_FILENAME = "session_condition_history.csv"

_SESSION_SEED_UPPER_BOUND = 2**31
_MAX_SEED_GENERATION_ATTEMPTS = 10_000


class _SeedRng(Protocol):
    def randrange(self, start: int, stop: int | None = None, step: int = 1) -> int:
        """Return a random integer from the requested range."""
        ...


@dataclass(frozen=True)
class CompletedParticipantSessionRecord:
    """One completed participant session discovered from run exports."""

    output_label: str
    summary: SessionExecutionSummary


@dataclass(frozen=True)
class ParticipantSessionNumberSource:
    """Evidence for one participant visit, including unnumbered historical exports."""

    participant_number: str
    output_label: str
    occurred_at: str = ""
    participant_session_number: int | None = None


def infer_participant_session_numbers(sources: list[ParticipantSessionNumberSource]) -> list[int]:
    """Assign deterministic legacy numbers while retaining explicit recorded numbers.

    Legacy folder suffixes are evidence, not a unique identity: both ``1`` and
    ``P1`` can hold separate sessions. Date order breaks those historical collisions.
    """

    assigned = [0] * len(sources)
    occupied: dict[str, set[int]] = {}
    for index, source in enumerate(sources):
        if source.participant_session_number is not None:
            assigned[index] = source.participant_session_number
            occupied.setdefault(source.participant_number, set()).add(assigned[index])
    unnumbered = sorted(
        (index for index, number in enumerate(assigned) if not number),
        key=lambda index: (
            sources[index].occurred_at,
            participant_session_number_from_output_label(
                sources[index].output_label, sources[index].participant_number
            ) or 1,
            sources[index].output_label,
            index,
        ),
    )
    for index in unnumbered:
        source = sources[index]
        used = occupied.setdefault(source.participant_number, set())
        number = participant_session_number_from_output_label(
            source.output_label, source.participant_number
        ) or 1
        while number in used:
            number += 1
        assigned[index] = number
        used.add(number)
    return assigned


def participant_session_history_identity(row: dict[str, str]) -> tuple[str, str, str, str]:
    """Identify numbered visits and recover separate legacy compact export batches."""

    output_dir = row.get("output_dir", "")
    session_number = row.get("participant_session_number", "")
    if not session_number and not output_dir and row.get("logged_at_utc"):
        session_number = f"legacy-export:{row['logged_at_utc']}"
    elif not session_number and not output_dir and row.get("session_started_at"):
        session_number = f"legacy-start:{row['session_started_at']}"
    return (
        row.get("participant_number", ""),
        row.get("session_id", ""),
        output_dir,
        session_number,
    )


def group_participant_history(
    history_rows: list[dict[str, str]],
) -> dict[tuple[str, str, str, str], list[dict[str, str]]]:
    """Group non-admin history rows by the participant-summary session identity."""

    grouped_rows: dict[tuple[str, str, str, str], list[dict[str, str]]] = {}
    for row in history_rows:
        if _is_admin_test_participant_id(row.get("participant_number", "")):
            continue
        key = participant_session_history_identity(row)
        if not any(key):
            continue
        grouped_rows.setdefault(key, []).append(row)
    return grouped_rows


def included_history_sessions(
    history_rows: list[dict[str, str]],
) -> set[tuple[str, str, str, str]]:
    """Use the same complete, non-admin sessions for both fixation reports."""
    return {
        session for session, rows in group_participant_history(history_rows).items()
        if not session_history_rows_aborted(rows)
    }


def _is_admin_test_participant_id(participant_number: str) -> bool:
    return participant_number.strip() in ADMIN_TEST_PARTICIPANT_IDS


def session_history_rows_aborted(rows: list[dict[str, str]]) -> bool:
    """Return whether any condition row aborts its whole participant session."""

    return any(
        _csv_bool(row.get("session_aborted")) or _csv_bool(row.get("run_aborted"))
        for row in rows
    )


_TRUE_VALUES = frozenset({"1", "true", "yes", "y"})
_FALSE_VALUES = frozenset({"", "0", "false", "no", "n"})


def validate_history_scores(
    rows: list[dict[str, str]], *, require_condition_id: bool = False,
) -> None:
    """Check the same reporting values before any workbook aggregates them.

    Historical participant summaries may lack condition IDs and optional
    columns. Only per-condition fixation reports require the ID.
    """
    for row_number, row in enumerate(rows, start=2):
        validated_history_score(row, row_number, require_condition_id=require_condition_id)


def validated_history_score(
    row: dict[str, str], row_number: int, *, require_condition_id: bool,
) -> tuple[int, int, float | None]:
    """Return validated targets, hits and mean RT for a single history row."""
    _history_bool(row, "session_aborted", row_number=row_number)
    _history_bool(row, "run_aborted", row_number=row_number)
    total_targets = history_count(row, "total_targets", row_number=row_number)
    if total_targets and not row.get("hit_count", "").strip():
        raise ValueError(f"Fixation history row {row_number} has targets but no hit_count.")
    hit_count = history_count(row, "hit_count", row_number=row_number)
    history_count(row, "false_alarm_count", row_number=row_number)
    miss_count = history_count(row, "miss_count", row_number=row_number)
    if hit_count > total_targets:
        raise ValueError(
            f"Fixation history row {row_number} has more hits than targets."
        )
    if row.get("miss_count", "").strip() and hit_count + miss_count != total_targets:
        raise ValueError(f"Fixation history row {row_number} has an inconsistent miss_count.")
    accuracy = _history_float(row, "accuracy_percent", row_number=row_number)
    if accuracy is not None:
        expected = hit_count / total_targets * 100 if total_targets else 0.0
        if accuracy > 100 or (
            accuracy != float(format_float(expected))
            and not math.isclose(accuracy, expected, abs_tol=1e-6)
        ):
            raise ValueError(
                f"Fixation history row {row_number} has an inconsistent accuracy_percent."
            )
    if require_condition_id and total_targets > 0 and not row["condition_id"].strip():
        raise ValueError(
            f"Fixation history row {row_number} has targets but no condition id."
        )
    mean_rt_ms = _history_float(row, "mean_rt_ms", row_number=row_number)
    if hit_count > 0 and mean_rt_ms is None:
        raise ValueError(
            f"Fixation history row {row_number} has hits but no mean reaction time."
        )
    if not hit_count and mean_rt_ms is not None:
        raise ValueError(f"Fixation history row {row_number} has a mean reaction time but no hits.")
    return total_targets, hit_count, mean_rt_ms


def _history_bool(
    row: dict[str, str],
    column: str,
    *,
    row_number: int,
) -> bool:
    value = row.get(column, "").strip().lower()
    if value in _TRUE_VALUES:
        return True
    if value in _FALSE_VALUES:
        return False
    raise ValueError(
        f"Fixation history row {row_number} has an invalid {column} value."
    )


def history_count(
    row: dict[str, str],
    column: str,
    *,
    row_number: int | None = None,
) -> int:
    value = row.get(column, "").strip()
    if not value:
        return 0
    try:
        count = int(value)
    except ValueError as exc:
        location = f" row {row_number}" if row_number is not None else ""
        raise ValueError(
            f"Fixation history{location} has an invalid {column} value."
        ) from exc
    if count < 0:
        location = f" row {row_number}" if row_number is not None else ""
        raise ValueError(
            f"Fixation history{location} has a negative {column} value."
        )
    return count


def _history_float(
    row: dict[str, str],
    column: str,
    *,
    row_number: int,
) -> float | None:
    value = row.get(column, "").strip()
    if not value:
        return None
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(
            f"Fixation history row {row_number} has an invalid {column} value."
        ) from exc
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError(
            f"Fixation history row {row_number} has an invalid {column} value."
        )
    return parsed


def find_completed_sessions_for_participant(
    project_root: Path,
    participant_number: str,
) -> list[CompletedParticipantSessionRecord]:
    """Return completed prior session summaries for one participant number."""

    completed_records: list[CompletedParticipantSessionRecord] = []
    for output_label, summary in _iter_session_history_summaries(project_root):
        if summary.participant_number != participant_number:
            continue
        if not _session_completed(summary):
            continue
        completed_records.append(
            CompletedParticipantSessionRecord(
                output_label=output_label,
                summary=summary,
            )
        )
    return completed_records


def participant_session_number_from_output_label(
    output_label: str, participant_number: str
) -> int | None:
    """Read a visit number from current or legacy participant folder names."""

    match = re.fullmatch(
        rf"P?{re.escape(participant_number)}(?:(?:_run|_session)([0-9]+))?",
        output_label,
    )
    if match is None:
        return None
    number = int(match.group(1) or "1")
    return number if number > 0 else None


def completed_session_seeds(project_root: Path) -> set[int]:
    """Return seeds consumed by completed, non-aborted prior sessions."""

    seeds: set[int] = set()
    for _output_label, summary in _iter_session_history_summaries(project_root):
        if not _session_completed(summary):
            continue
        if summary.random_seed is not None:
            seeds.add(summary.random_seed)
    return seeds


def generate_unused_session_seed(
    project_root: Path,
    *,
    rng: _SeedRng | None = None,
    upper_bound: int = _SESSION_SEED_UPPER_BOUND,
) -> int:
    """Generate a session seed that has not been used by a completed session."""

    consumed_seeds = completed_session_seeds(project_root)
    generator = rng or SystemRandom()
    for _attempt in range(_MAX_SEED_GENERATION_ATTEMPTS):
        candidate = generator.randrange(upper_bound)
        if candidate not in consumed_seeds:
            return candidate
    raise RuntimeError("Unable to generate an unused session seed for this project.")


def _iter_session_history_summaries(
    project_root: Path,
    *,
    strict: bool = False,
    timing_violations: set[tuple[str | None, int | None, str]] | None = None,
) -> list[tuple[str, SessionExecutionSummary]]:
    discovered: list[tuple[str, SessionExecutionSummary]] = []
    seen_sessions: set[tuple[str | None, str, str | None, int | None]] = set()
    for output_label, summary in _iter_session_summaries(project_root, strict=strict):
        if timing_violations is not None and (
            (summary.runtime_metadata and summary.runtime_metadata.timing_qc_strict_violation)
            or any(run.runtime_metadata and run.runtime_metadata.timing_qc_strict_violation
                   for run in summary.run_results)
        ):
            timing_violations.add((
                summary.participant_number, summary.participant_session_number, summary.session_id,
            ))
        discovered.append((output_label, summary))
        seen_sessions.add(_session_identity(summary))
    for output_label, summary in _iter_session_condition_history_summaries(
        project_root, timing_violations=timing_violations,
    ):
        if summary.output_dir and _session_identity(summary) in seen_sessions:
            continue
        discovered.append((output_label, summary))
    return discovered


def _session_identity(
    summary: SessionExecutionSummary,
) -> tuple[str | None, str, str | None, int | None]:
    return (
        summary.participant_number,
        summary.session_id,
        summary.output_dir,
        summary.participant_session_number,
    )


def _iter_session_summaries(
    project_root: Path,
    *,
    strict: bool = False,
) -> list[tuple[str, SessionExecutionSummary]]:
    runs_root = runs_dir(project_root)
    if not runs_root.is_dir():
        return []

    discovered: list[tuple[str, SessionExecutionSummary]] = []
    for entry in runs_root.iterdir():
        if not entry.is_dir():
            continue
        summary_path = entry / "session_summary.json"
        if not summary_path.is_file():
            continue
        try:
            summary = read_json_file(summary_path, SessionExecutionSummary)
        except Exception as exc:
            if strict:
                raise ValueError(
                    f"Could not read session history in '{entry.name}'. "
                    "Repair or restore the history before launching another session."
                ) from exc
            continue
        discovered.append((entry.name, summary))
    return discovered


def _iter_session_condition_history_summaries(
    project_root: Path,
    *,
    timing_violations: set[tuple[str | None, int | None, str]] | None = None,
) -> list[tuple[str, SessionExecutionSummary]]:
    history_path = logs_dir(project_root) / SESSION_CONDITION_HISTORY_FILENAME
    if not history_path.is_file():
        return []

    header, rows = read_research_csv(history_path)
    if not {"session_id", "participant_number"}.issubset(header):
        raise ValueError("Participant session history has an incompatible header.")

    grouped_rows: dict[tuple[str, str, str, str], list[dict[str, str]]] = {}
    for row_number, row in enumerate(rows, start=2):
        _history_bool(row, "session_aborted", row_number=row_number)
        _history_bool(row, "run_aborted", row_number=row_number)
        session_id = row.get("session_id", "")
        participant_number = row.get("participant_number", "")
        if not session_id:
            raise ValueError("Participant session history contains a row without a session ID.")
        if not participant_number:
            raise ValueError("Participant session history contains a row without a participant ID.")
        number_text = row.get("participant_session_number", "").strip()
        if number_text and (
            not number_text.isascii() or not number_text.isdigit() or int(number_text) < 1
        ):
            raise ValueError("Participant session history contains an invalid session number.")
        # Check each row, including detailed sessions with a second CSV record.
        if timing_violations is not None and _history_bool(
            row, "timing_qc_strict_violation", row_number=row_number,
        ):
            number = int(number_text) if number_text else None
            timing_violations.add((participant_number, number, session_id))
        grouped_rows.setdefault(participant_session_history_identity(row), []).append(row)

    summaries: list[tuple[str, SessionExecutionSummary]] = []
    for (
        participant_number, session_id, output_dir, _visit_identity
    ), session_rows in grouped_rows.items():
        first_row = session_rows[0]
        recorded_text = first_row.get("manual_removed_electrodes_recorded", "")
        recorded = _csv_bool_or_none(recorded_text)
        if recorded_text and recorded is None:
            raise ValueError("Participant history contains an invalid electrode review flag.")
        if recorded is False and first_row.get("manual_removed_electrodes"):
            raise ValueError("Unknown electrode snapshots cannot contain recorded labels.")
        session_aborted = session_history_rows_aborted(session_rows)
        total_condition_count = len(session_rows)
        completed_condition_count = sum(
            1
            for row in session_rows
            if not _csv_bool(row.get("run_aborted")) and bool(row.get("run_finished_at", ""))
        )
        if not session_aborted and completed_condition_count == 0:
            completed_condition_count = total_condition_count
        output_label = Path(output_dir).name if output_dir else session_id
        summaries.append(
            (
                output_label,
                SessionExecutionSummary(
                    project_id=first_row.get("project_id", ""),
                    session_id=session_id,
                    engine_name="history",
                    run_mode=RunMode.SESSION,
                    participant_number=participant_number or None,
                    participant_session_number=_csv_int(first_row.get("participant_session_number")),
                    started_at=_csv_datetime(
                        first_row.get("session_started_at") or first_row.get("logged_at_utc")
                    ),
                    finished_at=_csv_datetime(first_row.get("session_finished_at")),
                    participant_metadata=ParticipantMetadata(
                        age=_csv_int(first_row.get("participant_age")),
                        sex=first_row.get("participant_sex") or None,
                        handedness=first_row.get("participant_handedness") or None,
                        colorblind=_csv_bool_or_none(
                            first_row.get("participant_colorblind")
                        ),
                        manual_removed_electrodes=(
                            first_row["manual_removed_electrodes"].split(";")
                            if first_row.get("manual_removed_electrodes") else (
                                [] if recorded is True else None
                            )
                        ),
                    ),
                    random_seed=_csv_int(first_row.get("session_seed")),
                    total_condition_count=total_condition_count,
                    completed_condition_count=completed_condition_count,
                    aborted=session_aborted,
                    abort_reason=first_row.get("session_abort_reason") or None,
                    output_dir=output_dir or None,
                ),
            )
        )
    return summaries


def _session_completed(summary: SessionExecutionSummary) -> bool:
    if summary.aborted:
        return False
    if summary.total_condition_count <= 0:
        return False
    return summary.completed_condition_count == summary.total_condition_count


def _csv_bool(value: str | None) -> bool:
    return value is not None and value.strip().lower() in {"1", "true", "yes", "y"}


def _csv_bool_or_none(value: str | None) -> bool | None:
    if value is None:
        return None
    cleaned = value.strip().lower()
    if not cleaned:
        return None
    if cleaned in {"1", "true", "yes", "y"}:
        return True
    if cleaned in {"0", "false", "no", "n"}:
        return False
    return None


def _csv_int(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _csv_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None
