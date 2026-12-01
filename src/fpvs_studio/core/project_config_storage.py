"""Read and write Studio-Toolbox handoffs and retain completed-session snapshots on disk."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from pydantic import ValidationError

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


def write_project_config(path: Path, config: ProjectConfigFile) -> None:
    """Write a `.fpvsconfig` file as UTF-8 JSON."""

    try:
        config = ProjectConfigFile.model_validate(config.model_dump(mode="python"))
    except ValueError as exc:
        raise ProjectConfigError(f"Project config failed validation: {exc}") from exc
    require_config_category(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_text_write(
        path,
        config.model_dump_json(
            indent=2, exclude_none=True,
            exclude={"condition_modifiers"} if not config.condition_modifiers else set(),
        ),
    )


def _unique_handoff_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for name, value in pairs:
        if name in fields:
            raise ProjectConfigError(f"Duplicate JSON field in the Studio handoff: {name!r}.")
        fields[name] = value
    return fields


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


def find_latest_completed_toolbox_config(project_root: Path) -> ProjectConfigFile | None:
    """Read the newest captured handoff without inferring hardware from today's setup.

    Only projects without acquisition-era artifacts may use the legacy plan-only
    export. A missing completed handoff after recording evidence exists is an error.
    """

    try:
        root = resolve_project_relative_path(project_root, "logs/acquisition")
        candidates = [path for pattern in ("*-completed.fpvsconfig", "*.study-session-v1.json")
                      for path in root.glob(pattern) if path.is_file()]
        if not candidates:
            if any(path.is_file() for path in root.glob("*.acquisition-v1.json")):
                raise ProjectConfigError(
                    "No completed recording handoff is available. Complete a recording "
                    "session successfully before exporting its completed config."
                )
            return None
        latest = max(candidates, key=lambda path: (path.stat().st_mtime_ns, path.name))
        path = resolve_project_relative_path(
            project_root, f"logs/acquisition/{latest.name}",
        )
        project = load_project_file(project_json_path(project_root))
    except (OSError, ValueError) as exc:
        raise ProjectConfigError(str(exc)) from exc
    return read_retained_session_config(path, project.meta.project_id)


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
        row = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_handoff_fields)
        key = path.name.removesuffix(".study-session-v1.json")
        digest = row["setup_sha256"]
        if (row["format_version"] != 1 or not re.fullmatch(r"[0-9a-f]{64}", digest)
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
        evidence = json.loads(
            evidence_path.read_text(encoding="utf-8"), object_pairs_hook=_unique_handoff_fields,
        )
        data["completed_session"]["acquisition_evidence"] = evidence
        return ProjectConfigFile.model_validate(data)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise ProjectConfigError(f"Cannot reconstruct recorded session {path.name}: {exc}") from exc


def find_latest_completed_session_dir(project_root: Path) -> Path | None:
    """Return the latest run directory containing a readable completed session plan."""

    root = runs_dir(project_root)
    if not root.is_dir():
        return None
    candidates = [
        candidate
        for candidate in root.iterdir()
        if candidate.is_dir() and (candidate / "session_plan.json").is_file()
    ]
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    for candidate in candidates:
        try:
            read_completed_session_plan(candidate)
        except ProjectConfigError:
            continue
        return candidate
    return None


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
