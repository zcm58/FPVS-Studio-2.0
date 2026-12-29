"""Read and write Studio-Toolbox handoffs and retain completed-session snapshots on disk."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any, TypeVar

from pydantic import ValidationError

from fpvs_studio.core.execution import AcquisitionEvidence, SessionExecutionSummary
from fpvs_studio.core.marker_handoff import SUPPLEMENTAL_ONSETS, project_completed_marker_evidence
from fpvs_studio.core.paths import (
    project_json_path,
    resolve_project_relative_path,
    runs_dir,
)
from fpvs_studio.core.project_config_models import (
    ProjectConfigError,
    ProjectConfigFile,
    require_config_category,
)
from fpvs_studio.core.serialization import (
    atomic_text_write,
    load_project_file,
    read_json_file,
)
from fpvs_studio.core.session_plan import SessionPlan

PROJECT_CONFIG_SUFFIX = ".fpvsconfig"
_CONFIG_FILENAME_RE = re.compile(r"[^a-z0-9]+")


def project_config_filename(project_name: str, *, completed: bool = False) -> str:
    """Return the default user-facing config filename for a project title."""

    normalized = _CONFIG_FILENAME_RE.sub("", project_name.strip().lower())
    stem = normalized or "fpvsproject"
    if completed:
        stem = f"{stem}-completed"
    return f"{stem}{PROJECT_CONFIG_SUFFIX}"


def toolbox_electrode_snapshot(labels: list[str] | None) -> list[str] | None:
    """Map the legacy unrecorded sentinel only at the Toolbox boundary."""
    if labels is not None and any(label.strip().upper() == "N/A" for label in labels):
        if len(labels) != 1:
            raise ProjectConfigError("N/A cannot be combined with recorded electrode labels.")
        return None
    return labels


def write_project_config(path: Path, config: ProjectConfigFile) -> None:
    """Write a `.fpvsconfig` file as UTF-8 JSON."""

    try:
        config = ProjectConfigFile.model_validate(config.model_dump(mode="python"))
    except ValueError as exc:
        raise ProjectConfigError(f"Project config failed validation: {exc}") from exc
    require_config_category(config)
    completed = config.completed_session
    if completed and completed.manual_removed_electrodes:
        completed.manual_removed_electrodes = toolbox_electrode_snapshot(
            completed.manual_removed_electrodes
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    exclude = {"condition_modifiers"} if not config.condition_modifiers else set()
    if completed and any(
        event.label in SUPPLEMENTAL_ONSETS
        for run in completed.ordered_runs for event in run.trigger_events
    ):
        payload = config.model_dump(mode="json", exclude_none=True, exclude=exclude)
        project_completed_marker_evidence(payload)
        text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    else:
        text = config.model_dump_json(indent=2, exclude_none=True, exclude=exclude)
    atomic_text_write(path, text)


def _unique_handoff_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for name, value in pairs:
        if name in fields:
            raise ProjectConfigError(f"Duplicate JSON field in the Studio handoff: {name!r}.")
        fields[name] = value
    return fields


def read_study_record(path: Path) -> dict[str, Any]:
    """Read retained evidence with the handoff's duplicate-field check."""
    row = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_handoff_fields)
    if not isinstance(row, dict):
        raise ProjectConfigError(f"Invalid study record in {path.name}.")
    return row


def read_retained_acquisition(
    path: Path, archived: AcquisitionEvidence | None,
) -> AcquisitionEvidence:
    """Reconcile an acquisition log with a separately retained completed handoff."""
    evidence = AcquisitionEvidence.model_validate(read_study_record(path))
    if archived is not None and archived != evidence:
        raise ProjectConfigError(
            f"Completed handoff conflicts with retained acquisition evidence for {path.name}."
        )
    return evidence


def read_project_config(path: Path) -> ProjectConfigFile:
    """Read a UTF-8 JSON `.fpvsconfig` file."""

    try:
        raw_payload = json.loads(
            path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_handoff_fields,
        )
    except OSError as exc:
        raise ProjectConfigError(f"Unable to read project config: {path}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ProjectConfigError(f"Project config is not valid JSON: {path}") from exc
    if not isinstance(raw_payload, dict):
        raise ProjectConfigError("Project config must contain a JSON object.")
    try:
        return ProjectConfigFile.model_validate(raw_payload)
    except ValidationError as exc:
        raise ProjectConfigError(f"Project config failed validation: {exc}") from exc


_Visit = TypeVar("_Visit")


def _latest_completion(candidates: Iterable[tuple[datetime | None, _Visit]]) -> _Visit | None:
    """Only a unique recorded maximum identifies the latest completed visit."""
    latest: _Visit | None = None
    latest_time: datetime | None = None
    tied = False
    for timestamp, candidate in candidates:
        if latest is not None and (
            latest_time is None or timestamp is None
            or latest_time.utcoffset() is None or timestamp.utcoffset() is None
        ):
            raise ProjectConfigError(
                "Missing or ambiguous completion time. Review the recorded visits individually."
            )
        if latest_time is None or (timestamp is not None and timestamp > latest_time):
            latest, latest_time, tied = candidate, timestamp, False
        elif timestamp == latest_time:
            tied = True
    if tied:
        raise ProjectConfigError(
            "Several recordings share the same completion time. "
            "Review the individual visits before selecting one for Toolbox."
        )
    return latest


def find_latest_completed_toolbox_config(project_root: Path) -> ProjectConfigFile | None:
    """Read the newest captured handoff without inferring hardware from today's setup.

    Only projects without acquisition-era artifacts may use the legacy plan-only
    export. A missing completed handoff after recording evidence exists is an error.
    """

    try:
        root = resolve_project_relative_path(project_root, "logs/acquisition")
        candidates = [path for pattern in ("*-completed.fpvsconfig", "*.study-session-v1.json")
                      for path in root.glob(pattern) if path.is_file()]
        acquisitions = {
            path.name.removesuffix(".acquisition-v1.json"): path.name
            for path in root.glob("*.acquisition-v1.json") if path.is_file()
        }
        if not candidates:
            if acquisitions:
                raise ProjectConfigError(
                    "No completed recording handoff is available. Complete a recording "
                    "session successfully before exporting its completed config."
                )
            return None
        project = load_project_file(project_json_path(project_root))

        def visits() -> Iterator[tuple[datetime, ProjectConfigFile]]:
            for candidate in candidates:
                path = resolve_project_relative_path(
                    project_root, f"logs/acquisition/{candidate.name}",
                )
                config = read_retained_session_config(path, project.meta.project_id)
                completed = config.completed_session
                assert completed is not None and completed.acquisition_evidence is not None
                evidence = completed.acquisition_evidence
                if path.suffix == ".fpvsconfig" and evidence.execution_id in acquisitions:
                    name = acquisitions[evidence.execution_id]
                    read_retained_acquisition(
                        resolve_project_relative_path(project_root, f"logs/acquisition/{name}"),
                        evidence,
                    )
                # The final acquisition write is finish(), not the earlier setup export.
                yield evidence.updated_at_utc, config

        return _latest_completion(visits())
    except (OSError, ValueError) as exc:
        raise ProjectConfigError(str(exc)) from exc


def read_retained_session_config(path: Path, project_id: str) -> ProjectConfigFile:
    """Validate one captured session against its source project and recording."""
    config = (_read_session_snapshot(path) if path.name.endswith(".study-session-v1.json")
              else read_project_config(path))
    completed = config.completed_session
    evidence = completed.acquisition_evidence if completed is not None else None
    if completed is None or evidence is None:
        raise ProjectConfigError("Retained completed handoff is missing captured session evidence.")
    if config.project.project_id != project_id:
        raise ProjectConfigError("Retained completed handoff belongs to a different project.")
    if completed.manual_removed_electrodes:
        completed.manual_removed_electrodes = toolbox_electrode_snapshot(
            completed.manual_removed_electrodes
        )
    return config


def retain_session_snapshot(root: Path, config: ProjectConfigFile) -> Path:
    """Store the deduplicated authoring snapshot and a small completion receipt."""
    completed = config.completed_session
    if completed is None or completed.acquisition_evidence is None or not completed.execution_id:
        raise ProjectConfigError("A completed research execution is required.")
    setup = config.model_dump(mode="json", exclude_none=True, exclude={"completed_session"})
    setup["kind"] = "setup"
    exported_at = setup["producer"].pop("exported_at", None)
    serialized = json.dumps(setup, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    fingerprint = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    blob = resolve_project_relative_path(root, f"logs/acquisition/setups/{fingerprint}.json")
    if not blob.exists():
        atomic_text_write(blob, serialized)
    receipt = {
        "format_version": 1, "setup_sha256": fingerprint, "exported_at": exported_at,
        "completed": completed.model_dump(
            mode="json", exclude_none=True, exclude={"acquisition_evidence"},
        ),
    }
    path = resolve_project_relative_path(
        root, f"logs/acquisition/{completed.execution_id}.study-session-v1.json",
    )
    atomic_text_write(path, json.dumps(receipt, ensure_ascii=False, separators=(",", ":")))
    return path


def _read_session_snapshot(path: Path) -> ProjectConfigFile:
    root = path.parent.parent.parent
    try:
        row = read_study_record(path)
        key = path.name.removesuffix(".study-session-v1.json")
        digest = row["setup_sha256"]
        if (type(row["format_version"]) is not int or row["format_version"] != 1
                or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or row["completed"]["execution_id"] != key):
            raise ValueError("Invalid stored study completion receipt.")
        setup = resolve_project_relative_path(root, f"logs/acquisition/setups/{digest}.json")
        blob = setup.read_bytes()
        if hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError("Stored as-run setup fingerprint does not match.")
        data = json.loads(blob, object_pairs_hook=_unique_handoff_fields)
        data["producer"]["exported_at"] = row["exported_at"]
        data["kind"] = "completed_session"
        data["completed_session"] = row["completed"]
        evidence_path = resolve_project_relative_path(
            root, f"logs/acquisition/{key}.acquisition-v1.json",
        )
        data["completed_session"]["acquisition_evidence"] = read_study_record(evidence_path)
        return ProjectConfigFile.model_validate(data)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise ProjectConfigError(f"Cannot reconstruct recorded session {path.name}: {exc}") from exc


def find_latest_completed_session_dir(project_root: Path) -> Path | None:
    """Return the latest run directory containing a readable completed session plan."""

    root = runs_dir(project_root)
    if not root.is_dir():
        return None
    def visits() -> Iterator[tuple[datetime | None, Path]]:
        for candidate in root.iterdir():
            if not candidate.is_dir() or not (candidate / "session_plan.json").is_file():
                continue
            plan = read_completed_session_plan(candidate)
            summary_path = candidate / "session_summary.json"
            if not summary_path.is_file():
                # A sole historical plan can still be exported without a summary.
                yield None, candidate
                continue
            try:
                result = read_json_file(summary_path, SessionExecutionSummary)
            except (OSError, ValueError) as exc:
                raise ProjectConfigError(f"Cannot verify session in {candidate.name}.") from exc
            if result.project_id != plan.project_id or result.session_id != plan.session_id:
                raise ProjectConfigError(f"Session identity mismatch in {candidate.name}.")
            if result.aborted or result.completed_condition_count != plan.total_runs:
                continue
            if result.runtime_metadata and (
                result.runtime_metadata.test_mode or result.runtime_metadata.pilot_mode
            ):
                continue
            yield result.finished_at, candidate

    return _latest_completion(visits())


def read_completed_session_plan(completed_session_dir: Path | None) -> SessionPlan:
    if completed_session_dir is None:
        raise ProjectConfigError("Completed session export requires a session directory.")
    path = completed_session_dir / "session_plan.json"
    if not path.is_file():
        raise ProjectConfigError(f"Completed session is missing session_plan.json: {path}")
    try:
        return read_json_file(path, SessionPlan)
    except Exception as exc:
        raise ProjectConfigError(f"Unable to read completed session plan: {path}") from exc
