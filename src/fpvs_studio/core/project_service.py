"""Project scaffold and creation helpers for new FPVS Studio workspaces. It assembles
starter ProjectFile state, folder structure, template defaults, and empty preprocessing
manifest records for the authoring flow. The module owns project initialization on disk,
not ongoing compilation, runtime execution, or engine control."""

from __future__ import annotations

import json
import logging
import sqlite3
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from fpvs_studio.core.attentional_blink_presets import populate_attentional_blink_stream
from fpvs_studio.core.cognitive_load_presets import populate_cognitive_load_fpvs
from fpvs_studio.core.condition_template_profiles import (
    apply_condition_template_profile_to_settings,
    desktop_starter_condition_profile,
)
from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.migrations import migrate_project_payload
from fpvs_studio.core.models import (
    ConditionTemplateProfile,
    DisplaySettings,
    ProjectFile,
    ProjectMeta,
    ProjectPresentationSettings,
    ProjectRecordingSettings,
    ProjectSettings,
    ProtocolSettings,
    utc_now,
)
from fpvs_studio.core.paths import (
    cache_dir,
    filesystem_path,
    is_reserved_root_entry_name,
    logs_dir,
    project_dir,
    project_json_path,
    runs_dir,
    slugify_project_name,
    stimuli_dir,
    stimulus_generated_variants_root,
    stimulus_original_images_root,
    task_assets_root,
    validate_project_id,
)
from fpvs_studio.core.serialization import (
    atomic_text_write,
    same_project_revision,
    save_project_file,
)
from fpvs_studio.core.study_lifecycle import study_transaction
from fpvs_studio.core.template_library import DEFAULT_TEMPLATE_ID, get_template
from fpvs_studio.preprocessing.cognitive_load_placeholders import (
    create_cognitive_load_placeholder_images,
)
from fpvs_studio.preprocessing.manifest import create_empty_manifest, write_stimulus_manifest


@dataclass(frozen=True)
class ProjectScaffold:
    """Paths and models created when scaffolding a project."""

    project_root: Path
    project: ProjectFile


def discover_project_roots(
    root: Path, *, cancelled: Callable[[], bool] = lambda: False,
) -> list[Path]:
    """Find projects beneath one configured root without entering project assets or links."""
    projects: list[Path] = []
    pending = [root]
    while pending:
        if cancelled():
            raise InterruptedError("Project discovery cancelled.")
        directory = pending.pop()
        path = filesystem_path(directory)
        try:
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode) or (
                getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            ):
                continue
            if filesystem_path(project_json_path(directory)).is_file():
                projects.append(directory)
                continue
            pending.extend(
                directory / child.name for child in path.iterdir()
                if directory != root or not is_reserved_root_entry_name(child.name)
            )
        except FileNotFoundError:
            continue
        except OSError as error:
            logging.getLogger(__name__).warning(
                "Could not discover projects in %s: %s", directory, error,
            )
    return sorted(projects)


def _save_metadata_edit(path: Path, before: bytes, payload: dict) -> None:
    """Serialize narrow edits with setup saves, retaining legacy JSON layouts."""
    try:
        # Rename is synchronous. Never wait on a busy authoring worker here.
        with study_transaction(path.parent, timeout=0) as db:
            if path.read_bytes() != before:
                raise ValueError("The saved project has changed. Reopen it before saving.")
            atomic_text_write(path, json.dumps(payload, indent=2, ensure_ascii=False))
            # No database changes belong to this metadata-only write.
            db.rollback()
    except sqlite3.Error as exc:
        raise ValueError("Could not lock the study for editing. Reopen it and retry.") from exc


def rename_project(
    project_root: Path, name: str, *, expected_project: ProjectFile | None = None,
) -> ProjectMeta:
    """Atomically change only saved display-name metadata, preserving identity and paths."""
    name = name.strip()
    if not name:
        raise ValueError("Enter a project name.")
    path = filesystem_path(project_json_path(project_root))
    before = path.read_bytes()
    payload = json.loads(before)
    if not isinstance(payload, dict):
        raise ValueError("Project file must contain a JSON object.")
    project = migrate_project_payload(payload)
    if expected_project is not None and not same_project_revision(project, expected_project):
        raise ValueError("The saved project has changed. Reopen it before renaming.")
    if project.meta.name == name:
        return project.meta
    meta = project.meta.model_copy(update={"name": name, "updated_at": utc_now()})
    # Renaming is metadata-only, including for legacy projects awaiting separation.
    # Do not rewrite schema versions, conditions, or any other authoring state.
    payload["meta"]["name"] = meta.name
    payload["meta"]["updated_at"] = meta.updated_at.isoformat()
    _save_metadata_edit(path, before, payload)
    return meta


def save_project_recording_settings(
    project_root: Path, recording: ProjectRecordingSettings | None,
    *, serial_port: str | None = None, reviewed_save: Callable[[ProjectFile], None] | None = None,
) -> None:
    """Save a device and optional BioSemi port together, preserving other project data."""

    if recording is not None:
        recording = ProjectRecordingSettings.model_validate(recording.model_dump())
    if serial_port is not None:
        if not isinstance(serial_port, str) or not serial_port.strip():
            raise ValueError("BioSemi serial port must be nonblank text.")
        if recording is None or recording.recording_backend not in (
            "serial", "biosemi_active_three",
        ):
            raise ValueError("Only a BioSemi recording device can change its serial port.")
        serial_port = serial_port.strip()
    path = filesystem_path(project_json_path(project_root))
    before = path.read_bytes()
    payload = json.loads(before)
    if not isinstance(payload, dict):
        raise ValueError("Project file must contain a JSON object.")
    migrate_project_payload(payload)
    payload.setdefault("settings", {})["recording"] = (
        recording.model_dump(mode="json") if recording is not None else None
    )
    if serial_port is not None:
        payload["settings"].setdefault("triggers", {})["serial_port"] = serial_port
    if reviewed_save is not None:
        from fpvs_studio.core.serialization import project_from_json
        reviewed_save(project_from_json(json.dumps(payload)))
    else:
        _save_metadata_edit(path, before, payload)


def build_starter_project(
    project_name: str,
    *,
    template_id: str = DEFAULT_TEMPLATE_ID,
    condition_template_profile: ConditionTemplateProfile | None = None,
    experiment_category: ExperimentCategory = ExperimentCategory.FPVS_ODDBALL,
) -> ProjectFile:
    """Build a minimal starter project with engine-neutral defaults."""

    experiment_category = ExperimentCategory(experiment_category)
    if experiment_category == ExperimentCategory.FPVS:
        raise ValueError(
            "Standard FPVS is coming soon. Choose FPVS Oddball Paradigm or Attentional-Blink."
        )
    if (
        experiment_category in {
            ExperimentCategory.ATTENTIONAL_BLINK, ExperimentCategory.COGNITIVE_LOAD_FPVS,
        }
        and condition_template_profile is None
    ):
        condition_template_profile = desktop_starter_condition_profile(experiment_category)
    template = get_template(template_id)
    project_id = slugify_project_name(project_name)
    validate_project_id(project_id)
    settings = ProjectSettings(
        presentation=ProjectPresentationSettings(pre_stream_fixation_seconds=2.0),
        protocol=ProtocolSettings(
            base_hz=(
                10.0 if experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
                else template.base_hz
            ),
            oddball_every_n=(
                20 if experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
                else template.oddball_every_n
            ),
        ),
    )
    if condition_template_profile is not None:
        settings = apply_condition_template_profile_to_settings(
            settings,
            condition_template_profile,
            experiment_category=experiment_category,
        )
    project = ProjectFile(
        experiment_category=experiment_category,
        meta=ProjectMeta(
            project_id=project_id,
            name=project_name,
            template_id=template.template_id,
        ),
        settings=settings,
        stimulus_sets=[],
        conditions=[],
    )
    if (
        experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
        and condition_template_profile is not None
        and condition_template_profile.defaults.attentional_blink_layout == "letter_stream"
    ):
        return populate_attentional_blink_stream(project)
    if experiment_category == ExperimentCategory.COGNITIVE_LOAD_FPVS:
        return populate_cognitive_load_fpvs(project)
    return project


def create_project(
    parent_dir: Path,
    project_name: str,
    *,
    template_id: str = DEFAULT_TEMPLATE_ID,
    condition_template_profile: ConditionTemplateProfile | None = None,
    experiment_category: ExperimentCategory = ExperimentCategory.FPVS_ODDBALL,
    display_overrides: Mapping[str, object] | None = None,
) -> ProjectScaffold:
    """Create the on-disk folder structure and starter files for a new project."""

    validate_project_id(slugify_project_name(project_name))
    project = build_starter_project(
        project_name,
        template_id=template_id,
        condition_template_profile=condition_template_profile,
        experiment_category=experiment_category,
    )
    if display_overrides:
        project.settings.display = DisplaySettings.model_validate(
            {**project.settings.display.model_dump(), **display_overrides},
        )
    target_dir = project_dir(parent_dir, project.meta.project_id)
    # Claim a new directory atomically. An absent project.json can mean a
    # damaged study or an interrupted restore, even with valid research inside.
    try:
        target_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise FileExistsError(f"Project folder already exists: {target_dir}") from exc
    for folder in (
        stimuli_dir(target_dir),
        stimulus_original_images_root(target_dir),
        stimulus_generated_variants_root(target_dir),
        task_assets_root(target_dir),
        runs_dir(target_dir),
        cache_dir(target_dir),
        logs_dir(target_dir),
    ):
        folder.mkdir(parents=True, exist_ok=True)

    if experiment_category == ExperimentCategory.COGNITIVE_LOAD_FPVS:
        create_cognitive_load_placeholder_images(project, target_dir)
    else:
        write_stimulus_manifest(target_dir, create_empty_manifest(project.meta.project_id))
    save_project_file(project, project_json_path(target_dir))
    return ProjectScaffold(project_root=target_dir, project=project)
