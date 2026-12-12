"""Versioned FPVS Studio project `.fpvsconfig` import/export contracts.

The config file is a JSON-backed interchange summary for Studio projects. It is not a
replacement for `project.json`, `stimuli/manifest.json`, or runtime `runs/` artifacts;
it collects the fields another tool needs for setup plus optional completed-session
reproducibility metadata.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from collections.abc import Iterable, Iterator
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Literal, TypeVar

from pydantic import (
    Field,
    JsonValue,
    ModelWrapValidatorHandler,
    SerializerFunctionWrapHandler,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)

from fpvs_studio import __version__
from fpvs_studio.core.condition_modifiers import ConditionModifier
from fpvs_studio.core.demographics import DemographicsQuestions, default_demographics_questions
from fpvs_studio.core.display_geometry import visual_angle_width_cm, visual_angle_width_px
from fpvs_studio.core.enums import (
    DutyCycleMode,
    ExperimentCategory,
    InterConditionMode,
    ProjectSchemaVersion,
    StimulusModality,
    StimulusVariant,
    TriggerBackendKind,
)
from fpvs_studio.core.execution import (
    AcquisitionEvidence,
    RecordingSnapshot,
    SessionExecutionSummary,
)
from fpvs_studio.core.experiment_categories import require_valid_experiment_category
from fpvs_studio.core.library_origin import load_library_origin
from fpvs_studio.core.models import (
    AttentionalBlinkSettings,
    AttentionalBlinkStreamSettings,
    Condition,
    ConditionDefaults,
    ConditionPresentationSettings,
    DisplaySettings,
    FPVSBaseModel,
    ProjectFile,
    ProjectMeta,
    ProjectPresentationSettings,
    ProjectRecordingSettings,
    ProjectSettings,
    ProtocolSettings,
    RandomizationAlgorithmVersion,
    RandomizationModes,
    RandomizationSeeds,
    SessionSettings,
    StimulusSet,
    TaskBinding,
    TaskModule,
    TriggerSettings,
    validate_project_relative_path,
    validate_slug,
    with_inferred_experiment_category,
    with_legacy_isi_source,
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
from fpvs_studio.core.post_questions import validate_post_question_bindings
from fpvs_studio.core.project_config_legacy import (
    normalize_legacy_config_payload,
    validate_legacy_config_revision,
)
from fpvs_studio.core.project_service import ProjectScaffold
from fpvs_studio.core.recording_hardware import (
    AcquisitionProfile,
    acquisition_profile_for_recording,
    inactive_ttl_fields,
)
from fpvs_studio.core.run_spec import RunRandomizationSpec
from fpvs_studio.core.serialization import (
    atomic_text_write,
    load_project_file,
    read_json_file,
    save_project_file,
)
from fpvs_studio.core.session_ordering import validate_saved_condition_order
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.core.task_assets import owned_image_references
from fpvs_studio.core.trigger_codes import validate_oddball_trigger_code_policy
from fpvs_studio.preprocessing.manifest import create_empty_manifest, write_stimulus_manifest
from fpvs_studio.preprocessing.models import StimulusManifest, StimulusSetManifest

HANDOFF_FORMAT: Literal["fpvs-handoff"] = "fpvs-handoff"
HANDOFF_FORMAT_VERSION: Literal[2] = 2
PROJECT_CONFIG_SUFFIX = ".fpvsconfig"
_CONFIG_FILENAME_RE = re.compile(r"[^a-z0-9]+")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_TASK_ASSET_SUFFIXES = frozenset({".jpg", ".jpeg", ".png"})


class ProjectConfigError(ValueError):
    """Raised when a `.fpvsconfig` file cannot be read, written, or imported safely."""


def project_config_filename(project_name: str, *, completed: bool = False) -> str:
    """Return the default user-facing config filename for a project title."""

    normalized = _CONFIG_FILENAME_RE.sub("", project_name.strip().lower())
    stem = normalized or "fpvsproject"
    if completed:
        stem = f"{stem}-completed"
    return f"{stem}{PROJECT_CONFIG_SUFFIX}"


class ProjectConfigProducer(FPVSBaseModel):
    """Application metadata for the config producer."""

    application: str = "FPVS Studio"
    version: str = Field(min_length=1)
    exported_at: datetime | None = None


class ProjectConfigProject(FPVSBaseModel):
    """Project identity and participant-session policy exported for setup handoff."""

    project_id: str
    name: str
    template_id: str
    description: str = ""
    allow_repeated_participant_sessions: bool = False
    demographics_questions: DemographicsQuestions | None = None

    @model_serializer(mode="wrap")
    def serialize_demographics(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.demographics_questions is None:
            payload.pop("demographics_questions", None)
        return payload

    @field_validator("project_id")
    @classmethod
    def validate_project_id(cls, value: str) -> str:
        return validate_slug(value, field_name="project_id")


class ProjectConfigCondition(FPVSBaseModel):
    """Condition setup fields needed by Studio and downstream setup tools."""

    condition_id: str
    name: str
    trigger_code: StrictInt = Field(ge=0, le=255)
    base_stimulus_set_id: str
    oddball_stimulus_set_id: str
    t2_stimulus_set_id: str | None = None
    isi_stimulus_set_id: str | None = None
    attentional_blink: AttentionalBlinkSettings | AttentionalBlinkStreamSettings | None = None
    stimulus_variant: StimulusVariant = StimulusVariant.ORIGINAL
    sequence_count: int = Field(gt=0)
    oddball_cycle_repeats_per_sequence: int = Field(ge=1)
    base_hz: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    stream_duration_seconds: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    presentation_count: StrictInt | None = Field(default=None, gt=0)
    duty_cycle_mode: DutyCycleMode = DutyCycleMode.CONTINUOUS
    order_index: int = Field(ge=0)
    instructions: str = ""
    presentation: ConditionPresentationSettings = Field(
        default_factory=ConditionPresentationSettings
    )
    pre_task_bindings: list[TaskBinding] = Field(default_factory=list)
    post_task_bindings: list[TaskBinding] = Field(default_factory=list)
    masking_catch: bool = False

    @model_serializer(mode="wrap")
    def serialize_optional_masking_catch(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if not self.masking_catch:
            payload.pop("masking_catch", None)
        if self.base_hz is None:
            payload.pop("base_hz", None)
        if self.stream_duration_seconds is None:
            payload.pop("stream_duration_seconds", None)
        if self.presentation_count is None:
            payload.pop("presentation_count", None)
        return payload

    @field_validator("condition_id", "base_stimulus_set_id", "oddball_stimulus_set_id")
    @classmethod
    def validate_ids(cls, value: str) -> str:
        return validate_slug(value, field_name="condition or stimulus set id")

    @model_validator(mode="before")
    @classmethod
    def preserve_legacy_isi_source(cls, value: object) -> object:
        return with_legacy_isi_source(value)

    @field_validator("t2_stimulus_set_id", "isi_stimulus_set_id")
    @classmethod
    def validate_t2_id(cls, value: str | None) -> str | None:
        return validate_slug(value, field_name="T2 stimulus set id") if value is not None else None


class ProjectConfigStimulusSet(FPVSBaseModel):
    """Editable stimulus-set payload preserved for config import/export."""

    set_id: str
    name: str
    modality: StimulusModality = StimulusModality.IMAGE
    source_dir: str | None = None
    words: list[str] = Field(default_factory=list)

    @field_validator("set_id")
    @classmethod
    def validate_set_id(cls, value: str) -> str:
        return validate_slug(value, field_name="stimulus set id")

    @field_validator("source_dir")
    @classmethod
    def validate_source_dir(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_project_relative_path(value)


class ProjectConfigDisplay(FPVSBaseModel):
    """Display geometry needed to reproduce the intended visual angle."""

    fullscreen: bool = True
    background_color: str | tuple[int, int, int]
    monitor_name: str | None = None
    preferred_refresh_hz: float | None = Field(default=None, gt=0)
    stimulus_width_degrees: float = Field(gt=0)
    viewing_distance_cm: float = Field(gt=0)
    screen_width_cm: float = Field(gt=0)
    screen_width_px: int = Field(gt=0)
    screen_height_px: int = Field(gt=0)
    use_current_screen_resolution: bool = False
    stimulus_width_cm: float = Field(gt=0)
    stimulus_width_px: int = Field(gt=0)


class ProjectConfigProtocol(FPVSBaseModel):
    """Project-wide FPVS base and oddball cadence."""

    base_hz: float = Field(default=6.0, gt=0)
    oddball_every_n: int = Field(default=5, ge=1)


class ProjectConfigSession(FPVSBaseModel):
    """Editable session settings exported with the config."""

    block_count: int = Field(ge=1)
    session_seed: int = Field(ge=0)
    randomization_mode: Literal["fixed", "new"] | None = None
    randomization_modes: RandomizationModes | None = None
    stimulus_seed: StrictInt | None = Field(default=None, ge=0, lt=2**31)
    fixation_seed: StrictInt | None = Field(default=None, ge=0, lt=2**31)
    saved_condition_order: list[StrictStr] | None = None
    condition_ordering: Literal["randomized_blocks"] | None = None
    randomize_conditions_per_block: bool = True
    randomize_across_blocks: bool = False
    inter_condition_mode: InterConditionMode = InterConditionMode.MANUAL_CONTINUE
    inter_condition_break_seconds: float = Field(ge=0)
    continue_key: str = "space"
    show_condition_title_on_screen: bool = False


    @model_validator(mode="before")
    @classmethod
    def validate_randomization_settings(cls, value: object) -> object:
        if isinstance(value, dict) and any(
            value.get(field) is not None
            for field in (
                "randomization_mode", "randomization_modes", "stimulus_seed", "fixation_seed",
                "saved_condition_order", "condition_ordering",
            )
        ):
            # Preserve the source owner's strict seed/policy validation before coercion.
            SessionSettings.model_validate(value)
        return value

    @model_serializer(mode="wrap")
    def serialize_optional_randomization(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        for field in (
            "randomization_mode", "randomization_modes", "stimulus_seed", "fixation_seed",
            "saved_condition_order", "condition_ordering",
        ):
            if getattr(self, field) is None:
                payload.pop(field, None)
        return payload


class ProjectConfigTriggers(FPVSBaseModel):
    """Trigger settings needed by Studio and Toolbox setup."""

    backend: TriggerBackendKind
    enabled: bool
    serial_port: str | None = None
    baudrate: int = Field(gt=0)
    oddball_trigger_code: StrictInt = Field(ge=1, le=255)
    allow_nonstandard_oddball_trigger_code: bool = False
    pulse_width_ms: int = Field(ge=0)
    reset_code: StrictInt | None = Field(default=None, ge=0, le=0)
    reset_delay_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_locked_oddball_trigger_code(self) -> ProjectConfigTriggers:
        validate_oddball_trigger_code_policy(
            self.oddball_trigger_code,
            allow_nonstandard=self.allow_nonstandard_oddball_trigger_code,
        )
        return self


class ProjectConfigToolbox(FPVSBaseModel):
    """Toolbox-oriented setup fields kept simple for future import."""

    project_title: str
    event_map: dict[str, StrictInt] = Field(default_factory=dict)
    oddball_trigger_code: StrictInt = Field(ge=1, le=255)
    handoff_schema_version: Literal["1.0"] | None = Field(default=None, exclude=True)
    acquisition_profile: AcquisitionProfile | None = None
    experiment_id: str | None = None
    experiment_version: str | None = None
    protocol_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    study_id: str | None = None


class ProjectConfigTriggerEvent(FPVSBaseModel):
    """One compiled trigger event included in a completed config."""

    frame_index: int = Field(ge=-1)
    code: StrictInt = Field(ge=1, le=255)
    label: str

    @model_validator(mode="after")
    def validate_pre_stream_marker(self) -> ProjectConfigTriggerEvent:
        if self.frame_index == -1 and self.label != "condition_start":
            raise ValueError("Only condition_start may use pre-stream marker frame -1.")
        return self


class ProjectConfigCompletedRun(FPVSBaseModel):
    """One realized run entry from a completed session plan."""

    global_order_index: int = Field(ge=0)
    block_index: int = Field(ge=0)
    index_within_block: int = Field(ge=0)
    run_id: str
    condition_id: str
    condition_name: str
    random_seed: int = Field(ge=0)
    randomization: RunRandomizationSpec | None = None
    trigger_events: list[ProjectConfigTriggerEvent] = Field(default_factory=list)

    @model_serializer(mode="wrap")
    def serialize_optional_randomization(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.randomization is None:
            payload.pop("randomization", None)
        return payload


def toolbox_electrode_snapshot(labels: list[str] | None) -> list[str] | None:
    """Map the legacy unrecorded sentinel only at the Toolbox boundary."""
    if labels is not None and any(label.strip().upper() == "N/A" for label in labels):
        if len(labels) != 1:
            raise ProjectConfigError("N/A cannot be combined with recorded electrode labels.")
        return None
    return labels


class ProjectConfigCompletedSession(FPVSBaseModel):
    """Optional reproducibility summary for a completed session."""

    session_id: str
    session_seed: int = Field(ge=0)
    randomization_mode: Literal["fixed", "new"] | None = None
    randomization_modes: RandomizationModes | None = None
    randomization_seeds: RandomizationSeeds | None = None
    randomization_algorithm_version: RandomizationAlgorithmVersion | None = None
    ordering_policy: Literal[
        "pooled_no_adjacent", "saved_no_adjacent", "randomized_blocks", "saved_randomized_blocks",
    ] | None = None
    refresh_hz: float = Field(gt=0, allow_inf_nan=False)
    block_orders: list[list[str]] = Field(default_factory=list)
    source_run_dir: str
    ordered_runs: list[ProjectConfigCompletedRun] = Field(default_factory=list)
    execution_id: str | None = None
    participant_number: str | None = None
    participant_session_number: StrictInt | None = Field(default=None, ge=1)
    acquisition_evidence: AcquisitionEvidence | None = None
    manual_removed_electrodes: list[str] | None = None

    @model_serializer(mode="wrap")
    def serialize_electrode_snapshot(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if "manual_removed_electrodes" in self.model_fields_set:
            payload["manual_removed_electrodes"] = self.manual_removed_electrodes
        for field in (
            "randomization_mode", "randomization_modes", "randomization_seeds",
            "randomization_algorithm_version",
            "ordering_policy",
        ):
            if getattr(self, field) is None:
                payload.pop(field, None)
        return payload

    @model_validator(mode="after")
    def validate_randomization_provenance(self) -> ProjectConfigCompletedSession:
        if self.ordering_policy in {"saved_no_adjacent", "saved_randomized_blocks"} and (
            (self.randomization_modes.condition_order if self.randomization_modes is not None
                 else self.randomization_mode) != "fixed" or self.randomization_seeds is None
        ):
            raise ValueError("Saved ordering policy requires fixed randomization.")
        if self.block_orders or self.ordering_policy is not None:
            expected = [
                (block_index, within_block, condition_id)
                for block_index, block in enumerate(self.block_orders)
                for within_block, condition_id in enumerate(block)
            ]
            if len(self.ordered_runs) != len(expected) or any(
                run.global_order_index != index or
                (run.block_index, run.index_within_block, run.condition_id) != expected[index]
                for index, run in enumerate(self.ordered_runs)
            ):
                raise ValueError("Completed block order and positions must match the ordered runs.")
        if self.randomization_modes is not None and (
            self.randomization_mode != self.randomization_modes.aggregate
        ):
            raise ValueError("Per-category randomization must match the overall policy.")
        values = (self.randomization_mode, self.randomization_seeds,
                  self.randomization_algorithm_version)
        if self.randomization_modes is not None or any(value is not None for value in values):
            if any(value is None for value in values):
                raise ValueError("Completed randomization provenance requires mode and all seeds.")
            assert self.randomization_seeds is not None
            if self.session_seed != self.randomization_seeds.condition_order_seed:
                raise ValueError("Completed session_seed must match its condition-order seed.")
            if any(run.randomization is None
                   or run.randomization.seeds != self.randomization_seeds
                   or run.randomization.mode != self.randomization_mode
                   or run.randomization.modes != self.randomization_modes
                   or run.randomization.algorithm_version != self.randomization_algorithm_version
                   or run.randomization.stimulus_order_seed != run.random_seed
                   for run in self.ordered_runs):
                raise ValueError("Completed runs must match the resolved randomization provenance.")
        elif any(run.randomization is not None for run in self.ordered_runs):
            raise ValueError("Completed run randomization requires session provenance.")
        return self

    @field_validator("source_run_dir")
    @classmethod
    def validate_source_run_dir(cls, value: str) -> str:
        return validate_project_relative_path(value)


class ProjectConfigStimulusProvenance(FPVSBaseModel):
    """Stimulus manifest provenance copied into the config."""

    preprocessing_version: str | None = None
    generated_at: datetime | None = None
    sets: list[StimulusSetManifest] = Field(default_factory=list)


class ProjectConfigTaskAsset(FPVSBaseModel):
    """One self-contained task image carried by a portable config."""

    task_id: str
    relative_path: str
    sha256: str
    data_base64: str

    @field_validator("task_id")
    @classmethod
    def validate_task_id(cls, value: str) -> str:
        return validate_slug(value, field_name="task_id")

    @field_validator("relative_path")
    @classmethod
    def validate_relative_path(cls, value: str) -> str:
        return validate_project_relative_path(value)

    @field_validator("sha256")
    @classmethod
    def validate_sha256(cls, value: str) -> str:
        normalized = value.lower()
        if not _SHA256_RE.fullmatch(normalized):
            raise ValueError("Task asset sha256 must contain 64 lowercase hex characters.")
        return normalized

    @model_validator(mode="after")
    def validate_payload(self) -> ProjectConfigTaskAsset:
        path = PurePosixPath(self.relative_path)
        required_prefix = ("stimuli", "task-assets", self.task_id)
        if path.parts[:3] != required_prefix or len(path.parts) < 4:
            raise ValueError(
                f"Task asset must live beneath stimuli/task-assets/{self.task_id}/."
            )
        if path.suffix.lower() not in _TASK_ASSET_SUFFIXES:
            raise ValueError(f"Unsupported task asset extension: {path.suffix}")
        try:
            decoded = base64.b64decode(self.data_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Task asset data_base64 is not valid base64 data.") from exc
        if hashlib.sha256(decoded).hexdigest() != self.sha256:
            raise ValueError("Task asset data does not match its sha256 digest.")
        return self


class ProjectConfigFile(FPVSBaseModel):
    """Top-level Studio `.fpvsconfig` interchange file."""

    format: Literal["fpvs-handoff"]
    format_version: Literal[2]
    kind: Literal["setup", "completed_session"]
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    experiment_category: ExperimentCategory = Field(
        default=ExperimentCategory.FPVS_ODDBALL, frozen=True
    )
    producer: ProjectConfigProducer
    project: ProjectConfigProject
    conditions: list[ProjectConfigCondition] = Field(default_factory=list)
    condition_defaults: ConditionDefaults | None = None
    stimulus_sets: list[ProjectConfigStimulusSet] = Field(default_factory=list)
    task_modules: list[TaskModule] = Field(default_factory=list)
    condition_modifiers: list[ConditionModifier] = Field(default_factory=list)
    task_assets: list[ProjectConfigTaskAsset] = Field(default_factory=list)
    display: ProjectConfigDisplay
    presentation: ProjectPresentationSettings = Field(default_factory=ProjectPresentationSettings)
    recording: ProjectRecordingSettings | None = None
    protocol: ProjectConfigProtocol
    session: ProjectConfigSession
    triggers: ProjectConfigTriggers
    toolbox: ProjectConfigToolbox
    stimulus_provenance: ProjectConfigStimulusProvenance | None = None
    completed_session: ProjectConfigCompletedSession | None = None

    @model_validator(mode="wrap")
    @classmethod
    def normalize_legacy(
        cls, value: Any, handler: ModelWrapValidatorHandler[ProjectConfigFile],
    ) -> ProjectConfigFile:
        payload, legacy_version = normalize_legacy_config_payload(value)
        config = handler(with_inferred_experiment_category(payload))
        if legacy_version is not None:
            validate_legacy_config_revision(config, legacy_version)
        return config

    @field_validator("format_version", mode="before")
    @classmethod
    def validate_format_revision(cls, value: object) -> object:
        if type(value) is not int or value != HANDOFF_FORMAT_VERSION:
            raise ValueError(
                f"Unsupported FPVS handoff format revision: {value!r}. Expected integer 2."
            )
        return value

    @model_validator(mode="after")
    def validate_document_kind(self) -> ProjectConfigFile:
        expected = "completed_session" if self.completed_session is not None else "setup"
        if self.kind != expected:
            raise ValueError(f"Handoff kind must be {expected!r} for its completion content.")
        return self

    def matches_recording(self, snapshot: RecordingSnapshot) -> bool:
        """Compare the saved recorder declaration with the available launch evidence."""
        selected = self.recording.recording_backend if self.recording else "serial"
        montage = self.recording.electrode_montage if self.recording else None
        wired_fields: tuple[tuple[int | None, int | None], ...] = ()
        if self.recording and snapshot.effective_backend == "egi_din":
            wired_fields = (
                (self.recording.egi_parallel_address, snapshot.parallel_port_address),
                (self.recording.egi_pulse_width_ms, snapshot.trigger_pulse_width_ms),
            )
        elif self.recording and snapshot.effective_backend == "ant_mylab_ttl":
            wired_fields = (
                (self.recording.ant_parallel_address, snapshot.parallel_port_address),
                (self.recording.ant_pulse_width_ms, snapshot.trigger_pulse_width_ms),
                (self.recording.ant_sampling_rate_hz, snapshot.ant_sampling_rate_hz),
            )
        return (
            selected == snapshot.selected_backend
            and montage == snapshot.electrode_montage
            and self.toolbox.acquisition_profile == snapshot.acquisition_profile
            and snapshot.acquisition_profile == acquisition_profile_for_recording(selected)
            and all(saved is None or captured is None or saved == captured
                    for saved, captured in wired_fields)
        )

    @model_validator(mode="after")
    def validate_montage_declaration(self) -> ProjectConfigFile:
        montage = self.recording.electrode_montage if self.recording else None
        evidence = self.completed_session.acquisition_evidence if self.completed_session else None
        if montage is not None and self.completed_session and evidence is None:
            raise ValueError("A completed session montage requires captured recording evidence.")
        if (self.recording and montage is not None
                and self.toolbox.acquisition_profile != self.recording.acquisition_profile):
            raise ValueError("The recording montage and Toolbox acquisition profile disagree.")
        if evidence and (not self.matches_recording(evidence.recording)
                         or evidence.acquisition_profile != self.toolbox.acquisition_profile):
            raise ValueError("The recording montage or recorder differs from the captured session. "
                             "Check the recording identity and wired trigger settings.")
        return self

    @model_validator(mode="after")
    def validate_completed_recording(self) -> ProjectConfigFile:
        completed = self.completed_session
        if completed is None or completed.acquisition_evidence is None:
            return self
        evidence = completed.acquisition_evidence
        evidence.check_trigger_transport()
        if evidence.project_id != self.project.project_id:
            raise ValueError("The acquisition evidence belongs to a different project.")
        if (not all(value.strip() for value in (
                    completed.session_id, evidence.execution_id, evidence.participant_number))
                or evidence.session_id != completed.session_id
                or evidence.execution_id != completed.execution_id
                or evidence.participant_number != completed.participant_number
                or evidence.participant_session_number != completed.participant_session_number):
            raise ValueError("The acquisition evidence session association does not match.")
        if (evidence.state != "completed" or evidence.export_error
                or evidence.recording.effective_backend == "null"
                or any(run.state != "completed" for run in evidence.runs)):
            raise ValueError("The recording handoff was not successfully completed.")
        conditions = {item.condition_id: item.name for item in self.conditions}
        planned = completed.ordered_runs
        if (not planned or len(planned) != len(evidence.runs)
                or len({run.run_id for run in planned}) != len(planned)
                or any((run.run_id, run.condition_id, run.condition_name)
                       != (actual.run_id, actual.condition_id, actual.condition_name)
                       or not run.run_id.strip()
                       or conditions.get(run.condition_id) != run.condition_name
                       for run, actual in zip(planned, evidence.runs, strict=True))):
            raise ValueError("Recorded runs must match the project conditions and compiled order.")
        return self

    @model_validator(mode="after")
    def validate_task_asset_inventory(self) -> ProjectConfigFile:
        if any(task.simple_post_questions for task in self.task_modules):
            for condition in self.conditions:
                validate_post_question_bindings(
                    pre_bindings=condition.pre_task_bindings,
                    post_bindings=condition.post_task_bindings, modules=self.task_modules,
                )
        saved_order = self.session.saved_condition_order
        completed_policy = (self.completed_session.ordering_policy
                            if self.completed_session is not None else None)
        if (self.session.condition_ordering is not None
                or completed_policy in {"randomized_blocks", "saved_randomized_blocks"}):
            if self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK:
                raise ValueError(
                    "Randomized condition blocks are unavailable for Attentional-Blink."
                )
        if saved_order is not None:
            masking_tasks = {task_id for modifier in self.condition_modifiers
                             if modifier.masking is not None for task_id in modifier.pre_task_ids}
            if (self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
                    or any(binding.task_id in masking_tasks for condition in self.conditions
                           for binding in condition.pre_task_bindings)):
                raise ValueError("Saved condition order is unavailable for native AB or masking.")
            if (self.session.randomization_modes.condition_order
                if self.session.randomization_modes is not None
                else self.session.randomization_mode) == "fixed":
                validate_saved_condition_order(saved_order, {
                    condition.condition_id: (condition.presentation_count
                                             if condition.presentation_count is not None
                                             else self.session.block_count)
                    for condition in self.conditions
                }, randomized_blocks=self.session.condition_ordering == "randomized_blocks")
        if (self.session.randomization_mode is not None or (
            self.completed_session is not None
            and self.completed_session.randomization_seeds is not None
        )):
            masking_tasks = {task_id for modifier in self.condition_modifiers
                             if modifier.masking is not None for task_id in modifier.pre_task_ids}
            if (self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
                    or any(binding.task_id in masking_tasks for condition in self.conditions
                           for binding in condition.pre_task_bindings)):
                raise ValueError("Randomization controls are unavailable for native AB or masking.")
        has_presentation_counts = any(
            condition.presentation_count is not None for condition in self.conditions
        ) or (
            self.condition_defaults is not None
            and self.condition_defaults.presentation_count is not None
        )
        if has_presentation_counts:
            if self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK:
                raise ValueError("Presentation counts are unavailable for Attentional-Blink.")
            masking_pre_tasks = {
                task_id for modifier in self.condition_modifiers if modifier.masking is not None
                for task_id in modifier.pre_task_ids
            }
            if any(
                (condition.presentation_count is not None or (
                    self.condition_defaults is not None
                    and self.condition_defaults.presentation_count is not None
                )) and any(binding.task_id in masking_pre_tasks
                           for binding in condition.pre_task_bindings)
                for condition in self.conditions
            ):
                raise ValueError("Presentation counts are unavailable for masking groups.")
        if self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK and any(
            condition.stream_duration_seconds is not None for condition in self.conditions
        ) or (
            self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
            and self.condition_defaults is not None
            and self.condition_defaults.stream_duration_seconds is not None
        ):
            raise ValueError("Stream duration overrides are unavailable for Attentional-Blink.")
        if self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK and any(
            condition.base_hz is not None for condition in self.conditions
        ):
            raise ValueError("Condition frequency overrides are unavailable for Attentional-Blink.")
        referenced = set(owned_image_references(self.task_modules, self.condition_modifiers))
        embedded = [(asset.task_id, asset.relative_path) for asset in self.task_assets]
        if len(embedded) != len(set(embedded)):
            raise ValueError("Portable task asset ownership/path pairs must be unique.")
        if referenced != set(embedded):
            missing = sorted(referenced - set(embedded))
            extra = sorted(set(embedded) - referenced)
            details = []
            if missing:
                details.append(
                    "missing embedded assets: "
                    + ", ".join(f"{task_id}:{path}" for task_id, path in missing[:5])
                )
            if extra:
                details.append(
                    "unreferenced embedded assets: "
                    + ", ".join(f"{task_id}:{path}" for task_id, path in extra[:5])
                )
            raise ValueError("Task asset inventory mismatch (" + "; ".join(details) + ").")
        return self


def export_project_config(
    project: ProjectFile,
    project_root: Path | None,
    *,
    manifest: StimulusManifest | None = None,
    completed_session_dir: Path | None = None,
) -> ProjectConfigFile:
    """Build a setup or completed project config without mutating project state."""

    _require_config_category(project)
    resolved_manifest = _resolve_manifest(project_root, manifest)
    session_plan = (
        _read_completed_session_plan(completed_session_dir) if completed_session_dir else None
    )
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
    return ProjectConfigFile(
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
            ProjectConfigCondition(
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
                order_index=condition.order_index,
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
        task_modules=[task.model_copy(deep=True) for task in project.task_modules],
        condition_modifiers=[item.model_copy(deep=True) for item in project.condition_modifiers],
        task_assets=_portable_task_assets(project, project_root),
        display=_display_config(project.settings.display),
        presentation=project.settings.presentation.model_copy(deep=True),
        recording=recording,
        protocol=ProjectConfigProtocol(
            base_hz=project.settings.protocol.base_hz,
            oddball_every_n=project.settings.protocol.oddball_every_n,
        ),
        session=_session_config(project.settings.session),
        triggers=_trigger_config(project.settings.triggers),
        toolbox=_toolbox_config(project, project_root),
        stimulus_provenance=_stimulus_provenance(resolved_manifest),
        completed_session=(
            _completed_session_config(project_root, completed_session_dir, session_plan)
            if completed_session_dir is not None and session_plan is not None
            else None
        ),
    )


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


def write_project_config(path: Path, config: ProjectConfigFile) -> None:
    """Write a `.fpvsconfig` file as UTF-8 JSON."""

    try:
        config = ProjectConfigFile.model_validate(config.model_dump(mode="python"))
    except ValueError as exc:
        raise ProjectConfigError(f"Project config failed validation: {exc}") from exc
    _require_config_category(config)
    completed = config.completed_session
    if completed and completed.manual_removed_electrodes:
        completed.manual_removed_electrodes = toolbox_electrode_snapshot(
            completed.manual_removed_electrodes
        )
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


def create_project_from_config(parent_dir: Path, config: ProjectConfigFile) -> ProjectScaffold:
    """Create a new Studio project shell from a `.fpvsconfig` file."""

    try:
        config = ProjectConfigFile.model_validate(config.model_dump(mode="python"))
    except ValueError as exc:
        raise ProjectConfigError(f"Project config failed validation: {exc}") from exc
    _require_config_category(config)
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
            triggers=_trigger_settings(config.triggers),
            session=_session_settings(config.session),
        ),
        stimulus_sets=stimulus_sets,
        conditions=[
            Condition(
                condition_id=condition.condition_id,
                masking_catch=condition.masking_catch,
                name=condition.name,
                instructions=condition.instructions,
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
                trigger_code=condition.trigger_code,
                duty_cycle_mode=condition.duty_cycle_mode,
                order_index=index,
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
            for index, condition in enumerate(config.conditions)
        ],
        task_modules=[task.model_copy(deep=True) for task in config.task_modules],
        condition_modifiers=[item.model_copy(deep=True) for item in config.condition_modifiers],
    )
    save_project_file(project, project_json_path(target_dir))
    write_stimulus_manifest(target_dir, create_empty_manifest(project.meta.project_id))
    return ProjectScaffold(project_root=target_dir, project=project)


def _require_config_category(project: ProjectFile | ProjectConfigFile) -> None:
    try:
        require_valid_experiment_category(project)
    except ValueError as exc:
        raise ProjectConfigError(str(exc)) from exc


def _task_image_references(project: ProjectFile) -> list[tuple[str, str]]:
    return owned_image_references(project.task_modules, project.condition_modifiers)


def _portable_task_assets(
    project: ProjectFile,
    project_root: Path | None,
) -> list[ProjectConfigTaskAsset]:
    references = _task_image_references(project)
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
        if not candidates:
            if any(path.is_file() for path in root.glob("*.acquisition-v1.json")):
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
                # The final acquisition write is finish(), not the earlier setup export.
                yield completed.acquisition_evidence.updated_at_utc, config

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
    def visits() -> Iterator[tuple[datetime | None, Path]]:
        for candidate in root.iterdir():
            if not candidate.is_dir() or not (candidate / "session_plan.json").is_file():
                continue
            plan = _read_completed_session_plan(candidate)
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


def _read_completed_session_plan(completed_session_dir: Path | None) -> SessionPlan:
    if completed_session_dir is None:
        raise ProjectConfigError("Completed session export requires a session directory.")
    path = completed_session_dir / "session_plan.json"
    if not path.is_file():
        raise ProjectConfigError(f"Completed session is missing session_plan.json: {path}")
    try:
        return read_json_file(path, SessionPlan)
    except Exception as exc:
        raise ProjectConfigError(f"Unable to read completed session plan: {path}") from exc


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


def _session_config(session: SessionSettings) -> ProjectConfigSession:
    return ProjectConfigSession(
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
    return ProjectConfigToolbox(
        project_title=project.meta.name,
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
            name=_stimulus_set_name(config, set_id),
            source_dir=f"stimuli/original-images/{set_id}",
            resolution=None,
            image_count=0,
        )
        for set_id in set_ids
    ]


def _stimulus_set_name(config: ProjectConfigFile, set_id: str) -> str:
    if config.stimulus_provenance is not None:
        for manifest_set in config.stimulus_provenance.sets:
            if manifest_set.set_id == set_id:
                return set_id.replace("-", " ").title()
    return set_id.replace("-", " ").title()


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


def _trigger_settings(config: ProjectConfigTriggers) -> TriggerSettings:
    return TriggerSettings(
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


def _session_settings(config: ProjectConfigSession) -> SessionSettings:
    return SessionSettings(
        block_count=config.block_count,
        session_seed=config.session_seed,
        randomization_mode=config.randomization_mode,
        randomization_modes=config.randomization_modes,
        stimulus_seed=config.stimulus_seed,
        fixation_seed=config.fixation_seed,
        saved_condition_order=config.saved_condition_order,
        condition_ordering=config.condition_ordering,
        randomize_conditions_per_block=config.randomize_conditions_per_block,
        randomize_across_blocks=config.randomize_across_blocks,
        inter_condition_mode=config.inter_condition_mode,
        inter_condition_break_seconds=config.inter_condition_break_seconds,
        continue_key=config.continue_key,
        show_condition_title_on_screen=config.show_condition_title_on_screen,
    )
