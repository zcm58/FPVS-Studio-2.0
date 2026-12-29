"""Convert between editable Studio projects and Toolbox handoff configurations.

Wire validation lives in project_config_models and file persistence in project_config_storage.
The established interchange entry points and model imports remain available here."""

from __future__ import annotations

import base64
import binascii
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

from pydantic import ValidationError

from fpvs_studio import __version__
from fpvs_studio.core.demographics import default_demographics_questions
from fpvs_studio.core.display_geometry import visual_angle_width_cm, visual_angle_width_px
from fpvs_studio.core.enums import (
    ProjectSchemaVersion,
    StimulusModality,
)
from fpvs_studio.core.execution import AcquisitionEvidence
from fpvs_studio.core.library_origin import load_library_origin
from fpvs_studio.core.models import (
    Condition,
    ConditionDefaults,
    DisplaySettings,
    ProjectFile,
    ProjectMeta,
    ProjectSettings,
    ProtocolSettings,
    SessionSettings,
    StimulusSet,
    TriggerSettings,
    validate_slug,
)
from fpvs_studio.core.paths import (
    cache_dir,
    logs_dir,
    project_dir,
    project_json_path,
    resolve_project_relative_path,
    runs_dir,
    stimuli_dir,
    stimulus_generated_variants_root,
    stimulus_manifest_path,
    stimulus_original_images_root,
    stimulus_originals_dir,
    task_assets_root,
)
from fpvs_studio.core.project_config_models import (
    HANDOFF_FORMAT,
    HANDOFF_FORMAT_VERSION,
    ProjectConfigCompletedRun,
    ProjectConfigCompletedSession,
    ProjectConfigCondition,
    ProjectConfigDisplay,
    ProjectConfigError,
    ProjectConfigFile,
    ProjectConfigImageMarkers,
    ProjectConfigProducer,
    ProjectConfigProject,
    ProjectConfigProtocol,
    ProjectConfigSession,
    ProjectConfigStimulusProvenance,
    ProjectConfigStimulusSet,
    ProjectConfigTaskAsset,
    ProjectConfigToolbox,
    ProjectConfigTriggerEvent,
    ProjectConfigTriggers,
    require_config_category,
)
from fpvs_studio.core.project_config_storage import (
    PROJECT_CONFIG_SUFFIX,
    find_latest_completed_session_dir,
    find_latest_completed_toolbox_config,
    project_config_filename,
    read_completed_session_plan,
    read_project_config,
    read_retained_session_config,
    retain_session_snapshot,
    write_project_config,
)
from fpvs_studio.core.project_service import ProjectScaffold
from fpvs_studio.core.recording_hardware import (
    acquisition_profile_for_recording,
    inactive_ttl_fields,
)
from fpvs_studio.core.serialization import (
    read_json_file,
    save_project_file,
)
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.core.task_assets import owned_image_references
from fpvs_studio.core.trigger_codes import (
    MarkerMode,
    require_available_codes,
    start_code_conflicts,
    supports_every_image_markers,
    validate_oddball_trigger_code_policy,
)
from fpvs_studio.preprocessing.manifest import create_empty_manifest, write_stimulus_manifest
from fpvs_studio.preprocessing.models import StimulusManifest

__all__ = [
    "HANDOFF_FORMAT",
    "HANDOFF_FORMAT_VERSION",
    "PROJECT_CONFIG_SUFFIX",
    "ProjectConfigCompletedRun",
    "ProjectConfigCompletedSession",
    "ProjectConfigCondition",
    "ProjectConfigDisplay",
    "ProjectConfigError",
    "ProjectConfigFile",
    "ProjectConfigProducer",
    "ProjectConfigProject",
    "ProjectConfigProtocol",
    "ProjectConfigSession",
    "ProjectConfigStimulusProvenance",
    "ProjectConfigStimulusSet",
    "ProjectConfigTaskAsset",
    "ProjectConfigToolbox",
    "ProjectConfigTriggerEvent",
    "ProjectConfigTriggers",
    "completed_toolbox_config",
    "create_project_from_config",
    "export_project_config",
    "find_latest_completed_session_dir",
    "find_latest_completed_toolbox_config",
    "project_config_filename",
    "read_project_config",
    "read_retained_session_config",
    "retain_session_snapshot",
    "write_project_config",
]


def export_project_config(
    project: ProjectFile,
    project_root: Path | None,
    *,
    manifest: StimulusManifest | None = None,
    completed_session_dir: Path | None = None,
) -> ProjectConfigFile:
    """Build a setup or completed project config without mutating project state."""

    if any(item.special_condition is not None for item in project.conditions):
        raise ProjectConfigError(
            "This config format cannot represent Explicit detection. Save the project instead."
        )
    require_config_category(project)
    if completed_session_dir is None:
        try:
            require_available_codes(project)
        except ValueError as error:
            raise ProjectConfigError(str(error)) from error
    elif shared := start_code_conflicts(project):
        raise ProjectConfigError(next(iter(shared.values())))
    resolved_manifest = _resolve_manifest(project_root, manifest)
    session_plan = (
        read_completed_session_plan(completed_session_dir) if completed_session_dir else None
    )
    if session_plan is not None:
        _check_recorded_markers(project, session_plan)
    recording = (
        project.settings.recording.model_copy(deep=True) if project.settings.recording else None
    )
    if recording is not None:
        # Earlier Toolbox readers reject unknown recording fields, even for an inactive output.
        for field in inactive_ttl_fields(recording.recording_backend):
            setattr(recording, field, None)
    if recording is not None and session_plan is not None:
        # Historical plan-only exports have no launch snapshot for the operator's cap.
        recording.electrode_montage = None
    # Participant defaults and page layouts belong to editable Studio bundles only.
    # The config omits project defaults by construction, but shares task models.
    task_modules = [task.model_copy(deep=True) for task in project.task_modules]
    for task in task_modules:
        for step in task.steps:
            step.screen_designs.clear()
    config = ProjectConfigFile(
        format=HANDOFF_FORMAT,
        format_version=HANDOFF_FORMAT_VERSION,
        kind="completed_session" if session_plan is not None else "setup",
        producer=ProjectConfigProducer(version=__version__, exported_at=datetime.now(timezone.utc)),
        experiment_category=project.experiment_category,
        condition_defaults=(
            project.settings.condition_defaults.model_copy(deep=True)
            if (project.settings.condition_defaults.stream_duration_seconds is not None
                or project.settings.condition_defaults.presentation_count is not None) else None
        ),
        project=ProjectConfigProject(
            project_id=project.meta.project_id,
            name=project.meta.name,
            template_id=project.meta.template_id,
            description=project.meta.description,
            allow_repeated_participant_sessions=(
                project.settings.allow_repeated_participant_sessions
            ),
            demographics_questions=(
                project.demographics_questions
                if project.demographics_questions != default_demographics_questions() else None
            ),
        ),
        conditions=[
            _copy_condition(ProjectConfigCondition, condition, order_index=condition.order_index)
            for condition in sorted(project.conditions, key=lambda item: item.order_index)
        ],
        stimulus_sets=[
            ProjectConfigStimulusSet(
                set_id=stimulus_set.set_id,
                name=stimulus_set.name,
                modality=stimulus_set.modality,
                source_dir=stimulus_set.source_dir,
                words=stimulus_set.words,
            )
            for stimulus_set in project.stimulus_sets
        ],
        task_modules=task_modules,
        condition_modifiers=[item.model_copy(deep=True) for item in project.condition_modifiers],
        task_assets=_portable_task_assets(project, project_root),
        display=_display_config(project.settings.display),
        presentation=project.settings.presentation.model_copy(deep=True),
        recording=recording,
        protocol=ProjectConfigProtocol(
            base_hz=project.settings.protocol.base_hz,
            oddball_every_n=project.settings.protocol.oddball_every_n,
        ),
        session=_copy_session(ProjectConfigSession, project.settings.session),
        triggers=_trigger_config(project.settings.triggers),
        toolbox=_toolbox_config(project, project_root),
        stimulus_provenance=_stimulus_provenance(resolved_manifest),
        completed_session=(
            _completed_session_config(project_root, completed_session_dir, session_plan)
            if completed_session_dir is not None and session_plan is not None
            else None
        ),
    )
    if session_plan is not None:
        config.check_run_protocol(entry.run_spec for entry in session_plan.ordered_entries())
    return config


def completed_toolbox_config(
    config: ProjectConfigFile, project_root: Path, session_plan: SessionPlan,
    evidence: AcquisitionEvidence,
    *, manual_removed_electrodes: tuple[str, ...] | None = None,
) -> ProjectConfigFile:
    """Join a prelaunch config snapshot with the exact completed session evidence.

    Compact sessions use their retained acquisition directory rather than pretending
    a detailed run directory exists. No recording identity is guessed from timestamps.
    """

    entries = session_plan.ordered_entries()
    if (
        config.project.project_id != session_plan.project_id
        or evidence.project_id != session_plan.project_id
        or evidence.session_id != session_plan.session_id
        or [run.run_id for run in evidence.runs] != [entry.run_id for entry in entries]
    ):
        raise ProjectConfigError(
            "Completed handoff project, session or run identity does not match."
        )
    if evidence.state != "completed" or evidence.export_error or any(
        run.state != "completed" for run in evidence.runs
    ):
        raise ProjectConfigError(
            "Completed handoff requires successfully finalized session evidence."
        )
    if evidence.recording.effective_backend == "null":
        raise ProjectConfigError(
            "Test/Pilot sessions do not produce a completed recording handoff."
        )
    if (not config.matches_recording(evidence.recording)
            or evidence.acquisition_profile != config.toolbox.acquisition_profile):
        raise ProjectConfigError(
            "Completed handoff hardware does not match its prelaunch snapshot."
        )
    config.check_run_protocol(entry.run_spec for entry in entries)
    for entry, run in zip(entries, evidence.runs, strict=True):
        if (run.completed_frames is not None
                and run.completed_frames != entry.run_spec.display.total_frames):
            raise ProjectConfigError(
                f"Completed frame count disagrees with the plan for run {run.run_id}."
            )
    completed = _completed_session_config(
        project_root, project_root / "logs" / "acquisition", session_plan,
    )
    completed = completed.model_copy(update={
        "execution_id": evidence.execution_id,
        "participant_number": evidence.participant_number,
        "participant_session_number": evidence.participant_session_number,
        "acquisition_evidence": evidence.model_copy(deep=True),
        "manual_removed_electrodes": (
            list(manual_removed_electrodes) if manual_removed_electrodes is not None else None
        ),
    })
    try:
        return ProjectConfigFile.model_validate({
            **config.model_dump(mode="python"),
            "kind": "completed_session",
            "completed_session": completed.model_dump(mode="python"),
        })
    except ValidationError as exc:
        raise ProjectConfigError(f"Cannot create the completed recording handoff: {exc}") from exc


def create_project_from_config(parent_dir: Path, config: ProjectConfigFile) -> ProjectScaffold:
    """Create a new Studio project shell from a `.fpvsconfig` file."""

    try:
        config = ProjectConfigFile.model_validate(config.model_dump(mode="python"))
    except ValueError as exc:
        raise ProjectConfigError(f"Project config failed validation: {exc}") from exc
    require_config_category(config)
    decoded_task_assets = _decoded_task_assets(config)
    target_dir, project_id = _unique_import_project_dir(parent_dir, config.project.project_id)
    for folder in (
        target_dir,
        stimuli_dir(target_dir),
        stimulus_original_images_root(target_dir),
        stimulus_generated_variants_root(target_dir),
        task_assets_root(target_dir),
        runs_dir(target_dir),
        cache_dir(target_dir),
        logs_dir(target_dir),
    ):
        folder.mkdir(parents=True, exist_ok=True)

    stimulus_sets = _placeholder_stimulus_sets(config)
    image_markers = config.toolbox.image_markers
    base_codes = image_markers.base_codes if image_markers is not None else {}
    for stimulus_set in stimulus_sets:
        if stimulus_set.modality == StimulusModality.IMAGE:
            stimulus_originals_dir(target_dir, stimulus_set.set_id).mkdir(
                parents=True,
                exist_ok=True,
            )

    for relative_path, payload in decoded_task_assets:
        destination = resolve_project_relative_path(target_dir, relative_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(payload)

    project = ProjectFile(
        # Imported authoring state uses the current internal project contract.
        # Its version is independent from the shared interchange revision.
        schema_version=ProjectSchemaVersion.V1_17,
        experiment_category=config.experiment_category,
        meta=ProjectMeta(
            project_id=project_id,
            name=config.project.name,
            template_id=config.project.template_id,
            description=config.project.description,
        ),
        demographics_questions=(
            default_demographics_questions() if config.project.demographics_questions is None
            else config.project.demographics_questions
        ),
        settings=ProjectSettings(
            recording=config.recording,
            allow_repeated_participant_sessions=(
                config.project.allow_repeated_participant_sessions
            ),
            display=_display_settings(config.display),
            presentation=config.presentation.model_copy(deep=True),
            protocol=_protocol_settings(config.protocol),
            condition_defaults=(
                config.condition_defaults.model_copy(deep=True)
                if config.condition_defaults is not None else ConditionDefaults()
            ),
            triggers=_trigger_settings(
                config.triggers, marker_mode=image_markers.mode if image_markers else "standard",
                fixation_lead_in_code=(
                    image_markers.fixation_lead_in_code if image_markers else None
                ),
            ),
            session=_copy_session(SessionSettings, config.session),
        ),
        stimulus_sets=stimulus_sets,
        conditions=[
            _copy_condition(Condition, condition, order_index=index).model_copy(
                update={"base_trigger_code": base_codes.get(condition.condition_id)},
            )
            for index, condition in enumerate(config.conditions)
        ],
        task_modules=[task.model_copy(deep=True) for task in config.task_modules],
        condition_modifiers=[item.model_copy(deep=True) for item in config.condition_modifiers],
    )
    save_project_file(project, project_json_path(target_dir))
    write_stimulus_manifest(target_dir, create_empty_manifest(project.meta.project_id))
    return ProjectScaffold(project_root=target_dir, project=project)


def _portable_task_assets(
    project: ProjectFile,
    project_root: Path | None,
) -> list[ProjectConfigTaskAsset]:
    references = owned_image_references(project.task_modules, project.condition_modifiers)
    if references and project_root is None:
        raise ProjectConfigError(
            "A project root is required to export image-backed task modules."
        )
    assets: list[ProjectConfigTaskAsset] = []
    seen: set[str] = set()
    for task_id, relative_path in references:
        if relative_path in seen:
            continue
        seen.add(relative_path)
        assert project_root is not None
        try:
            source = resolve_project_relative_path(project_root, relative_path)
        except ValueError as exc:
            raise ProjectConfigError(f"Unsafe task asset path: {relative_path}") from exc
        if not source.is_file():
            raise ProjectConfigError(f"Task asset is missing or is not a file: {relative_path}")
        try:
            payload = source.read_bytes()
        except OSError as exc:
            raise ProjectConfigError(f"Unable to read task asset: {relative_path}") from exc
        assets.append(
            ProjectConfigTaskAsset(
                task_id=task_id,
                relative_path=relative_path,
                sha256=hashlib.sha256(payload).hexdigest(),
                data_base64=base64.b64encode(payload).decode("ascii"),
            )
        )
    return assets


def _decoded_task_assets(config: ProjectConfigFile) -> list[tuple[str, bytes]]:
    decoded: list[tuple[str, bytes]] = []
    for asset in config.task_assets:
        try:
            payload = base64.b64decode(asset.data_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ProjectConfigError(
                f"Unable to decode task asset: {asset.relative_path}"
            ) from exc
        if hashlib.sha256(payload).hexdigest() != asset.sha256:
            raise ProjectConfigError(
                f"Task asset hash does not match config: {asset.relative_path}"
            )
        decoded.append((asset.relative_path, payload))
    return decoded


def _resolve_manifest(
    project_root: Path | None,
    manifest: StimulusManifest | None,
) -> StimulusManifest | None:
    if manifest is not None:
        return manifest
    if project_root is None:
        return None
    path = stimulus_manifest_path(project_root)
    if not path.is_file():
        return None
    try:
        return read_json_file(path, StimulusManifest)
    except Exception as exc:
        raise ProjectConfigError(f"Unable to read stimulus manifest: {path}") from exc


def _display_config(display: DisplaySettings) -> ProjectConfigDisplay:
    width_cm = visual_angle_width_cm(
        degrees=display.stimulus_width_degrees,
        viewing_distance_cm=display.viewing_distance_cm,
    )
    width_px = visual_angle_width_px(
        degrees=display.stimulus_width_degrees,
        viewing_distance_cm=display.viewing_distance_cm,
        screen_width_cm=display.screen_width_cm,
        screen_width_px=display.screen_width_px,
    )
    return ProjectConfigDisplay(
        fullscreen=display.fullscreen,
        background_color=display.background_color,
        monitor_name=display.monitor_name,
        preferred_refresh_hz=display.preferred_refresh_hz,
        stimulus_width_degrees=display.stimulus_width_degrees,
        viewing_distance_cm=display.viewing_distance_cm,
        screen_width_cm=display.screen_width_cm,
        screen_width_px=display.screen_width_px,
        screen_height_px=display.screen_height_px,
        use_current_screen_resolution=display.use_current_screen_resolution,
        stimulus_width_cm=width_cm,
        stimulus_width_px=width_px,
    )


_ConditionModel = TypeVar("_ConditionModel", Condition, ProjectConfigCondition)
_SessionModel = TypeVar("_SessionModel", SessionSettings, ProjectConfigSession)


def _copy_condition(
    model: type[_ConditionModel],
    condition: Condition | ProjectConfigCondition,
    *,
    order_index: int,
) -> _ConditionModel:
    """Copy portable condition settings without sharing editable nested objects."""
    return model(
        condition_id=condition.condition_id,
        masking_catch=condition.masking_catch,
        name=condition.name,
        trigger_code=condition.trigger_code,
        base_stimulus_set_id=condition.base_stimulus_set_id,
        oddball_stimulus_set_id=condition.oddball_stimulus_set_id,
        t2_stimulus_set_id=condition.t2_stimulus_set_id,
        isi_stimulus_set_id=condition.isi_stimulus_set_id,
        attentional_blink=(
            condition.attentional_blink.model_copy(deep=True)
            if condition.attentional_blink is not None else None
        ),
        stimulus_variant=condition.stimulus_variant,
        sequence_count=condition.sequence_count,
        oddball_cycle_repeats_per_sequence=(condition.oddball_cycle_repeats_per_sequence),
        base_hz=condition.base_hz,
        stream_duration_seconds=condition.stream_duration_seconds,
        presentation_count=condition.presentation_count,
        duty_cycle_mode=condition.duty_cycle_mode,
        order_index=order_index,
        instructions=condition.instructions,
        presentation=condition.presentation.model_copy(deep=True),
        pre_task_bindings=[
            binding.model_copy(deep=True)
            for binding in condition.pre_task_bindings
        ],
        post_task_bindings=[
            binding.model_copy(deep=True)
            for binding in condition.post_task_bindings
        ],
    )


def _copy_session(
    model: type[_SessionModel], session: SessionSettings | ProjectConfigSession,
) -> _SessionModel:
    return model(
        block_count=session.block_count,
        session_seed=session.session_seed,
        randomization_mode=session.randomization_mode,
        randomization_modes=session.randomization_modes,
        stimulus_seed=session.stimulus_seed,
        fixation_seed=session.fixation_seed,
        saved_condition_order=session.saved_condition_order,
        condition_ordering=session.condition_ordering,
        randomize_conditions_per_block=session.randomize_conditions_per_block,
        randomize_across_blocks=session.randomize_across_blocks,
        inter_condition_mode=session.inter_condition_mode,
        inter_condition_break_seconds=session.inter_condition_break_seconds,
        continue_key=session.continue_key,
        show_condition_title_on_screen=session.show_condition_title_on_screen,
    )


def _trigger_config(triggers: TriggerSettings) -> ProjectConfigTriggers:
    oddball_trigger_code = _validated_project_oddball_trigger_code(triggers)
    return ProjectConfigTriggers(
        backend=triggers.backend,
        enabled=triggers.enabled,
        serial_port=triggers.serial_port,
        baudrate=triggers.baudrate,
        oddball_trigger_code=oddball_trigger_code,
        allow_nonstandard_oddball_trigger_code=(triggers.allow_nonstandard_oddball_trigger_code),
        pulse_width_ms=triggers.pulse_width_ms,
        reset_code=triggers.reset_code,
        reset_delay_ms=triggers.reset_delay_ms,
    )


def _toolbox_config(
    project: ProjectFile, project_root: Path | None = None,
) -> ProjectConfigToolbox:
    from fpvs_studio.core.masking import condition_masking, validate_masking_catch_trials

    validate_masking_catch_trials(project, project.conditions)
    oddball_trigger_code = _validated_project_oddball_trigger_code(project.settings.triggers)
    names: set[str] = set()
    event_map: dict[str, int] = {}
    for condition in project.conditions:
        name = condition.name.strip()
        if name in names:
            raise ProjectConfigError(
                f"Two conditions use the name {name!r}. Give each condition a distinct name "
                "before exporting its trigger map."
            )
        names.add(name)
        event_map[condition.name] = condition.trigger_code
    seen_variants: set[str] = set()
    for condition in project.conditions:
        masking = condition_masking(project, condition)
        if masking is None or masking.catch_trial is None or masking.variant in seen_variants:
            continue
        label = f"{masking.variant.capitalize()} catch"
        if label in names:
            raise ProjectConfigError(
                f"The catch marker label '{label}' is already a condition name."
            )
        event_map[label] = masking.catch_trial.trigger_code
        seen_variants.add(masking.variant)
    recording_backend = (
        project.settings.recording.recording_backend if project.settings.recording else "serial"
    )
    origin = (
        load_library_origin(project_root)
        if project_root is not None and project_root.is_dir() else None
    )
    mode = project.settings.triggers.marker_mode
    lead_in_code = project.settings.triggers.fixation_lead_in_code
    base_codes = {
        condition.condition_id: condition.base_trigger_code
        for condition in project.conditions
        if condition.base_trigger_code is not None
        and (mode == "standard" or supports_every_image_markers(project, condition))
    }
    return ProjectConfigToolbox(
        project_title=project.meta.name,
        image_markers=(
            ProjectConfigImageMarkers(
                mode=mode, base_codes=base_codes, fixation_lead_in_code=lead_in_code,
            ) if mode != "standard" or base_codes or lead_in_code is not None else None
        ),
        event_map=event_map,
        oddball_trigger_code=oddball_trigger_code,
        acquisition_profile=acquisition_profile_for_recording(recording_backend),
        experiment_id=origin.item_id if origin else project.meta.project_id,
        experiment_version=origin.installed_version if origin else None,
    )


def _validated_project_oddball_trigger_code(triggers: TriggerSettings) -> int:
    try:
        return validate_oddball_trigger_code_policy(
            triggers.oddball_trigger_code,
            allow_nonstandard=triggers.allow_nonstandard_oddball_trigger_code,
        )
    except (TypeError, ValueError) as exc:
        raise ProjectConfigError(str(exc)) from exc


def _stimulus_provenance(
    manifest: StimulusManifest | None,
) -> ProjectConfigStimulusProvenance | None:
    if manifest is None:
        return None
    return ProjectConfigStimulusProvenance(
        preprocessing_version=manifest.preprocessing_version,
        generated_at=manifest.generated_at,
        sets=manifest.sets,
    )


def _check_recorded_markers(project: ProjectFile, session_plan: SessionPlan) -> None:
    """Do not pair an edited map with an older plan that lacks a launch snapshot."""
    from fpvs_studio.core.masking import condition_masking

    if session_plan.project_id != project.meta.project_id:
        raise ProjectConfigError("Project identity differs from the recorded session.")
    conditions = {item.condition_id: item for item in project.conditions}
    oddball = project.settings.triggers.oddball_trigger_code
    for entry in session_plan.ordered_entries():
        spec = entry.run_spec
        condition = conditions.get(entry.condition_id)
        if condition is None:
            raise ProjectConfigError(
                f"The original condition {entry.condition_name!r} is missing. "
                "Export from the study version used for recording."
            )
        start = condition.trigger_code
        if spec.scene_stream and spec.scene_stream.is_catch_trial and not condition.masking_catch:
            masking = condition_masking(project, condition)
            if masking is None or masking.catch_trial is None:
                raise ProjectConfigError("The original catch trigger code is missing.")
            start = masking.catch_trial.trigger_code
        requested_mode = (project.settings.triggers.marker_mode
                          if supports_every_image_markers(project, condition) else "standard")
        lead_in = spec.fixation_lead_in_marker
        expected_lead_in = (
            project.settings.triggers.fixation_lead_in_code if spec.has_fixation_lead_in else None
        )
        if (spec.marker_mode != requested_mode or spec.condition.trigger_code not in (None, start)
                or (lead_in.code if lead_in is not None else None) != expected_lead_in
                or any(
                    (event.label == "condition_start" and event.code != start)
                    or (event.label in ("oddball_onset", "t1_onset") and event.code != oddball)
                    or (event.label == "base_onset" and event.code != condition.base_trigger_code)
                    for event in spec.trigger_events
                )):
            raise ProjectConfigError(
                f"Trigger codes for {entry.condition_name!r} differ from the recorded session. "
                "Export from the study version used for recording."
            )


def _completed_session_config(
    project_root: Path | None,
    completed_session_dir: Path,
    session_plan: SessionPlan,
) -> ProjectConfigCompletedSession:
    if project_root is None:
        raise ProjectConfigError("Completed session export requires a project root.")
    entries = session_plan.ordered_entries()
    if any(entry.run_spec.display.refresh_hz != session_plan.refresh_hz for entry in entries):
        raise ProjectConfigError("Completed handoff runs must share the session refresh rate.")
    source_run_dir = completed_session_dir.resolve().relative_to(project_root.resolve()).as_posix()
    return ProjectConfigCompletedSession(
        session_id=session_plan.session_id,
        session_seed=session_plan.random_seed,
        randomization_mode=session_plan.randomization_mode,
        randomization_modes=session_plan.randomization_modes,
        randomization_seeds=session_plan.randomization_seeds,
        randomization_algorithm_version=session_plan.randomization_algorithm_version,
        ordering_policy=session_plan.ordering_policy,
        refresh_hz=session_plan.refresh_hz,
        block_orders=[list(block.condition_order) for block in session_plan.blocks],
        source_run_dir=source_run_dir,
        ordered_runs=[
            ProjectConfigCompletedRun(
                global_order_index=entry.global_order_index,
                block_index=entry.block_index,
                index_within_block=entry.index_within_block,
                run_id=entry.run_id,
                condition_id=entry.condition_id,
                condition_name=entry.condition_name,
                random_seed=entry.run_spec.random_seed,
                randomization=entry.run_spec.randomization,
                trigger_events=[
                    ProjectConfigTriggerEvent(
                        frame_index=trigger.frame_index,
                        code=trigger.code,
                        label=trigger.label,
                    )
                    for trigger in entry.run_spec.trigger_events
                ],
            )
            for entry in entries
        ],
    )


def _unique_import_project_dir(parent_dir: Path, source_project_id: str) -> tuple[Path, str]:
    source_project_id = validate_slug(source_project_id, field_name="project_id")
    candidate_id = source_project_id
    candidate_dir = project_dir(parent_dir, candidate_id)
    if not candidate_dir.exists():
        return candidate_dir, candidate_id

    base_id = f"{source_project_id}-from-config"
    candidate_id = base_id
    candidate_dir = project_dir(parent_dir, candidate_id)
    suffix = 2
    while candidate_dir.exists():
        candidate_id = f"{base_id}-{suffix}"
        candidate_dir = project_dir(parent_dir, candidate_id)
        suffix += 1
    return candidate_dir, candidate_id


def _placeholder_stimulus_sets(config: ProjectConfigFile) -> list[StimulusSet]:
    if config.stimulus_sets:
        return [
            StimulusSet(
                set_id=stimulus_set.set_id,
                name=stimulus_set.name,
                modality=stimulus_set.modality,
                source_dir=stimulus_set.source_dir
                if stimulus_set.modality == StimulusModality.IMAGE
                else None,
                resolution=None,
                image_count=0,
                words=stimulus_set.words,
            )
            for stimulus_set in config.stimulus_sets
        ]
    set_ids: list[str] = []
    for condition in config.conditions:
        for set_id in (
            condition.base_stimulus_set_id, condition.oddball_stimulus_set_id,
            condition.t2_stimulus_set_id,
            condition.isi_stimulus_set_id,
        ):
            if set_id is not None and set_id not in set_ids:
                set_ids.append(set_id)
    return [
        StimulusSet(
            set_id=set_id,
            name=set_id.replace("-", " ").title(),
            source_dir=f"stimuli/original-images/{set_id}",
            resolution=None,
            image_count=0,
        )
        for set_id in set_ids
    ]


def _display_settings(config: ProjectConfigDisplay) -> DisplaySettings:
    return DisplaySettings(
        fullscreen=config.fullscreen,
        background_color=config.background_color,
        monitor_name=config.monitor_name,
        preferred_refresh_hz=config.preferred_refresh_hz,
        stimulus_width_degrees=config.stimulus_width_degrees,
        viewing_distance_cm=config.viewing_distance_cm,
        screen_width_cm=config.screen_width_cm,
        screen_width_px=config.screen_width_px,
        screen_height_px=config.screen_height_px,
        use_current_screen_resolution=config.use_current_screen_resolution,
    )


def _protocol_settings(config: ProjectConfigProtocol) -> ProtocolSettings:
    return ProtocolSettings(
        base_hz=config.base_hz,
        oddball_every_n=config.oddball_every_n,
    )


def _trigger_settings(
    config: ProjectConfigTriggers, *, marker_mode: MarkerMode = "standard",
    fixation_lead_in_code: int | None = None,
) -> TriggerSettings:
    return TriggerSettings(
        marker_mode=marker_mode,
        fixation_lead_in_code=fixation_lead_in_code,
        backend=config.backend,
        enabled=config.enabled,
        serial_port=config.serial_port,
        baudrate=config.baudrate,
        oddball_trigger_code=config.oddball_trigger_code,
        allow_nonstandard_oddball_trigger_code=config.allow_nonstandard_oddball_trigger_code,
        pulse_width_ms=config.pulse_width_ms,
        reset_code=config.reset_code,
        reset_delay_ms=config.reset_delay_ms,
    )
