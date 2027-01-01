"""Versioned Studio-Toolbox handoff schemas, wire validators and legacy normalization."""

from __future__ import annotations

import binascii
import hashlib
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import datetime
from math import isclose
from pathlib import PurePosixPath
from typing import Any, Literal

from pydantic import (
    Field,
    JsonValue,
    ModelWrapValidatorHandler,
    SerializerFunctionWrapHandler,
    StrictInt,
    StrictStr,
    field_validator,
    model_serializer,
    model_validator,
)

from fpvs_studio.core.condition_modifiers import ConditionModifier
from fpvs_studio.core.condition_timing import exact_cycle_count
from fpvs_studio.core.demographics import DemographicsQuestions
from fpvs_studio.core.enums import (
    BLOCK_ORDERING_POLICIES,
    SAVED_ORDERING_POLICIES,
    DutyCycleMode,
    ExperimentCategory,
    InterConditionMode,
    SessionOrderingPolicy,
    StimulusModality,
    StimulusVariant,
    TriggerBackendKind,
)
from fpvs_studio.core.execution import (
    AcquisitionEvidence,
    AcquisitionRunEvidence,
    RecordingSnapshot,
    TriggerRecord,
)
from fpvs_studio.core.experiment_categories import require_valid_experiment_category
from fpvs_studio.core.fixation_planning import seconds_to_frames
from fpvs_studio.core.frame_validation import FRAME_TOLERANCE, frames_per_stimulus, on_off_frames
from fpvs_studio.core.marker_handoff import SUPPLEMENTAL_ONSETS, restore_completed_marker_evidence
from fpvs_studio.core.models import (
    AttentionalBlinkSettings,
    AttentionalBlinkStreamSettings,
    ConditionDefaults,
    ConditionPresentationSettings,
    FPVSBaseModel,
    ProjectFile,
    ProjectPresentationSettings,
    ProjectRecordingSettings,
    ProtocolSettings,
    RandomizationAlgorithmVersion,
    RandomizationModes,
    RandomizationSeeds,
    SessionSettings,
    TaskBinding,
    TaskModule,
    validate_project_relative_path,
    validate_slug,
    with_inferred_experiment_category,
    with_legacy_isi_source,
)
from fpvs_studio.core.post_questions import validate_post_question_bindings
from fpvs_studio.core.presentation import resolve_pre_stream_fixation_seconds
from fpvs_studio.core.project_config_legacy import (
    normalize_legacy_config_payload,
    validate_legacy_config_revision,
)
from fpvs_studio.core.recording_hardware import (
    AcquisitionProfile,
    acquisition_profile_for_recording,
)
from fpvs_studio.core.run_spec import RunRandomizationSpec, RunSpec
from fpvs_studio.core.session_ordering import validate_saved_condition_order
from fpvs_studio.core.task_assets import owned_image_references
from fpvs_studio.core.trigger_codes import (
    FIXATION_LEAD_IN,
    MarkerMode,
    is_reserved_assignment,
    validate_oddball_trigger_code_policy,
    validate_trigger_frame_index,
)
from fpvs_studio.preprocessing.models import StimulusSetManifest

HANDOFF_FORMAT: Literal["fpvs-handoff"] = "fpvs-handoff"
HANDOFF_FORMAT_VERSION: Literal[2] = 2
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_TASK_ASSET_SUFFIXES = frozenset({".jpg", ".jpeg", ".png"})


class ProjectConfigError(ValueError):
    """Raised when a `.fpvsconfig` file cannot be read, written, or imported safely."""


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
    sequence_count: StrictInt = Field(gt=0)
    oddball_cycle_repeats_per_sequence: StrictInt = Field(ge=1)
    base_hz: float | None = Field(default=None, gt=0, strict=True, allow_inf_nan=False)
    stream_duration_seconds: float | None = Field(
        default=None, gt=0, strict=True, allow_inf_nan=False,
    )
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
    preferred_refresh_hz: float | None = Field(default=None, gt=0, strict=True, allow_inf_nan=False)
    stimulus_width_degrees: float = Field(gt=0)
    viewing_distance_cm: float = Field(gt=0)
    screen_width_cm: float = Field(gt=0)
    screen_width_px: int = Field(gt=0)
    screen_height_px: int = Field(gt=0)
    use_current_screen_resolution: bool = False
    stimulus_width_cm: float = Field(gt=0)
    stimulus_width_px: int = Field(gt=0)


class ProjectConfigProtocol(ProtocolSettings):
    """Project-wide FPVS base and oddball cadence."""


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


class ProjectConfigImageMarkers(FPVSBaseModel):
    """Studio's editable map, separate from the Toolbox analysis anchors."""

    schema_version: Literal[1] = 1
    mode: MarkerMode
    base_codes: dict[str, StrictInt] = Field(default_factory=dict)
    fixation_lead_in_code: StrictInt | None = Field(default=None, ge=1, le=255)

    @model_serializer(mode="wrap")
    def serialize_optional_lead_in(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.fixation_lead_in_code is None:
            payload.pop("fixation_lead_in_code", None)
        return payload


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
    image_markers: ProjectConfigImageMarkers | None = None

    @model_serializer(mode="wrap")
    def serialize_image_markers(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.image_markers is None:
            payload.pop("image_markers", None)
        return payload


class ProjectConfigTriggerEvent(FPVSBaseModel):
    """One compiled trigger event included in a completed config."""

    frame_index: StrictInt
    code: StrictInt = Field(ge=1, le=255)
    label: str

    @model_validator(mode="after")
    def validate_pre_stream_marker(self) -> ProjectConfigTriggerEvent:
        validate_trigger_frame_index(self.frame_index, self.label)
        return self


class ProjectConfigCompletedRun(FPVSBaseModel):
    """One realized run entry from a completed session plan."""

    global_order_index: StrictInt = Field(ge=0)
    block_index: StrictInt = Field(ge=0)
    index_within_block: StrictInt = Field(ge=0)
    run_id: str
    condition_id: str
    condition_name: str
    random_seed: StrictInt = Field(ge=0)
    randomization: RunRandomizationSpec | None = None
    trigger_events: list[ProjectConfigTriggerEvent] = Field(default_factory=list)

    def check_marker_evidence(
        self, run: AcquisitionRunEvidence, *, start_codes: set[int], oddball_code: int,
        allow_lead: bool, base_code: int | None = None, fixation_lead_in_code: int | None = None,
    ) -> None:
        """Check the sender receipt against this run without inferring EEG delivery."""
        limit = run.completed_frames
        if limit is not None and (
            limit <= 0 or any(event.frame_index >= limit for event in self.trigger_events)
        ):
            raise ValueError(f"Invalid completed frame count for run {self.run_id}.")
        attempts = run.attempted_events
        if not attempts and not run.planned_event_count and not run.code_map:
            if any(event.label in SUPPLEMENTAL_ONSETS for event in self.trigger_events):
                raise ValueError(f"Incomplete image marker attempts for run {self.run_id}.")
            return  # Historical summary without a marker log.
        if not attempts or len(attempts) != run.planned_event_count or (
            self.trigger_events and len(attempts) != len(self.trigger_events)
        ):
            raise ValueError(f"Incomplete marker attempts for run {self.run_id}.")
        # Some older maps spell the oddball role differently from their event log.
        declared = {
            ("oddball_onset" if item.label == "oddball" else item.label): item.code
            for item in run.code_map
        }
        if len(declared) != len(run.code_map):
            raise ValueError(f"Duplicate marker role for run {self.run_id}.")
        # Trigger numbers can start above zero in a multi-run session. The
        # callback clock restarts per run and can be absent for individual sends.
        lead_in = self.trigger_events[0] if self.trigger_events else None
        if lead_in is not None and lead_in.label != FIXATION_LEAD_IN:
            lead_in = None
        if lead_in is not None and (lead_in.code != fixation_lead_in_code or len(attempts) < 2):
            raise ValueError(f"Invalid recorded fixation lead-in for run {self.run_id}.")
        start_position = 1 if lead_in is not None else 0
        start_frames = (-1, 0) if allow_lead and lead_in is None else (0,)
        last_time = 0.0
        last_frame = lead_in.frame_index - 1 if lead_in is not None else (-2 if allow_lead else -1)
        for position, event in enumerate(attempts):
            if event.time_s is not None:
                if event.time_s < last_time:
                    raise ValueError(f"Marker times are out of order for run {self.run_id}.")
                last_time = event.time_s
            if (
                event.status != "sent"
                or event.frame_index <= last_frame
                or declared.get(event.label) != event.code
                or (event.label == FIXATION_LEAD_IN) != (start_position == 1 and position == 0)
                or (event.label == "condition_start") != (position == start_position)
                or (position == start_position and event.code not in start_codes)
                or (position == start_position and event.frame_index not in start_frames)
                or (event.label in ("oddball_onset", "t1_onset") and event.code != oddball_code)
                or (event.label == "base_onset" and event.code != base_code)
                or event.trigger_index != attempts[0].trigger_index + position
                or (limit is not None and event.frame_index >= limit)
            ):
                raise ValueError(f"Failed or inconsistent marker attempt for run {self.run_id}.")
            last_frame = event.frame_index
            if self.trigger_events:
                planned = self.trigger_events[position]
                if (event.frame_index, event.code, event.label) != (
                    planned.frame_index, planned.code, planned.label,
                ):
                    raise ValueError(
                        f"Marker attempt disagrees with the plan for run {self.run_id}."
                    )

    def check_periodic_frames(
        self, run: AcquisitionRunEvidence | None, condition: ProjectConfigCondition,
        protocol: ProjectConfigProtocol, refresh_hz: float, *, base_code: int | None,
        oddball_code: int,
    ) -> None:
        """Check the authored grid independently of agreement between marker lists."""
        events: Sequence[TriggerRecord | ProjectConfigTriggerEvent] = (
            run.attempted_events if run is not None else self.trigger_events
        )
        every_image = base_code is not None
        step = frames_per_stimulus(refresh_hz, condition.base_hz or protocol.base_hz)
        on_off_frames(step, condition.duty_cycle_mode)
        every = protocol.oddball_every_n
        seconds = condition.stream_duration_seconds
        cycles = (condition.sequence_count * condition.oddball_cycle_repeats_per_sequence
                  if seconds is None else exact_cycle_count(seconds, refresh_hz, every * step))
        counts = Counter(event.label for event in events)
        if cycles is None or counts["oddball_onset"] != cycles:
            raise ValueError(f"Oddball count conflicts with setup for run {self.run_id}.")
        if (run is not None and run.completed_frames is not None
                and run.completed_frames != cycles * every * step):
            raise ValueError(f"Completed frame count conflicts with setup for run {self.run_id}.")
        # The first base image carries the condition start.
        if every_image and counts["base_onset"] != cycles * (every - 1) - 1:
            raise ValueError(f"Base marker count conflicts with setup for run {self.run_id}.")
        start = counts[FIXATION_LEAD_IN]
        for position, event in enumerate(events, start=-start):
            if position < 0:
                continue  # The lead-in has been checked separately.
            if position == 0:
                if (event.label != "condition_start" or event.frame_index != 0
                        or event.code != condition.trigger_code):
                    raise ValueError(f"Invalid condition start marker in run {self.run_id}.")
                continue
            image = position if every_image else position * every - 1
            label = "oddball_onset" if (image + 1) % every == 0 else "base_onset"
            code = oddball_code if label == "oddball_onset" else base_code
            if event.label != label or event.frame_index != image * step or event.code != code:
                raise ValueError(f"Marker misses its stimulus frame in run {self.run_id}.")

    @model_serializer(mode="wrap")
    def serialize_optional_randomization(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.randomization is None:
            payload.pop("randomization", None)
        return payload


class ProjectConfigCompletedSession(FPVSBaseModel):
    """Optional reproducibility summary for a completed session."""

    session_id: str
    session_seed: StrictInt = Field(ge=0)
    randomization_mode: Literal["fixed", "new"] | None = None
    randomization_modes: RandomizationModes | None = None
    randomization_seeds: RandomizationSeeds | None = None
    randomization_algorithm_version: RandomizationAlgorithmVersion | None = None
    ordering_policy: SessionOrderingPolicy | None = None
    refresh_hz: float = Field(gt=0, allow_inf_nan=False, strict=True)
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
        if self.ordering_policy in SAVED_ORDERING_POLICIES and (
            (self.randomization_modes.condition_order if self.randomization_modes is not None
                 else self.randomization_mode) != "fixed" or self.randomization_seeds is None
        ):
            raise ValueError("Saved ordering policy requires fixed randomization.")
        if self.block_orders or self.ordering_policy is not None:
            if not self.block_orders or not all(self.block_orders):
                raise ValueError("Completed block order must contain nonempty blocks.")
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
            if self.ordering_policy is not None:
                order = [entry.condition_id for entry in self.ordered_runs]
                validate_saved_condition_order(order, Counter(order))
                if self.ordering_policy in BLOCK_ORDERING_POLICIES:
                    previous = None
                    for index, block in enumerate(self.block_orders):
                        members = set(block)
                        if len(members) != len(block) or (
                            previous is not None and not members <= previous
                        ):
                            raise ValueError(
                                "Completed blocks must present each remaining condition once."
                            )
                        # A continuation can start partway through its original first block.
                        if index or not self.session_id.startswith("continuation-"):
                            previous = members
                elif len(self.block_orders) != 1:
                    raise ValueError("A pooled condition order requires a single block.")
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
            # A continuation may start at any original presentation number.
            last: dict[str, int] = {}
            for run in self.ordered_runs:
                assert run.randomization is not None
                index = run.randomization.condition_presentation_index
                prior = last.get(run.condition_id)
                if prior is not None and index != prior + 1:
                    raise ValueError("Each condition needs consecutive presentation numbers.")
                run.randomization.check_schedule_seeds(run.condition_id)
                last[run.condition_id] = index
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
        if hashlib.sha256(self.decoded_payload()).hexdigest() != self.sha256:
            raise ValueError("Task asset data does not match its sha256 digest.")
        return self

    def decoded_payload(self) -> bytes:
        """Decode ASCII directly, without copying the full encoded string first."""
        try:
            return binascii.a2b_base64(self.data_base64, strict_mode=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Task asset data_base64 is not valid base64 data.") from exc


def toolbox_event_map(project: ProjectFile | ProjectConfigFile) -> dict[str, int]:
    """Build the same event map for editable projects and frozen handoffs."""
    from fpvs_studio.core.masking import condition_masking

    names: set[str] = set()
    event_map: dict[str, int] = {}
    for condition in project.conditions:
        name = condition.name.strip()
        if name in names:
            # Renaming cannot resolve a mixed-paradigm handoff.
            require_config_category(project)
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
    return event_map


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
        payload, legacy_version = normalize_legacy_config_payload(
            restore_completed_marker_evidence(value),
        )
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
        condition_ids = {condition.condition_id for condition in self.conditions}
        if len(condition_ids) != len(self.conditions):
            raise ValueError("The handoff contains duplicate condition IDs.")
        markers = self.toolbox.image_markers
        if markers is not None:
            if not markers.base_codes.keys() <= condition_ids:
                raise ValueError("The handoff image marker map references an unknown condition.")
            codes = list(markers.base_codes.values())
            if any(not 1 <= code <= 255 for code in codes):
                raise ValueError("A base image marker code must be an integer from 1 to 255.")
            taken = {condition.trigger_code for condition in self.conditions}
            taken.add(self.triggers.oddball_trigger_code)
            if markers.mode == "every_image" and (
                len(set(codes)) != len(codes) or taken.intersection(codes)
                or any(is_reserved_assignment(code) for code in codes)
            ):
                raise ValueError("The handoff image marker map has shared or reserved codes.")
            lead_in = markers.fixation_lead_in_code
            if lead_in is not None and (
                is_reserved_assignment(lead_in) or lead_in in taken
                or lead_in in self.toolbox.event_map.values()
                or markers.mode == "every_image" and lead_in in codes
            ):
                raise ValueError("The handoff fixation lead-in marker code is shared or reserved.")
        return self

    def _check_fixation_lead(
        self, condition: ProjectConfigCondition, refresh_hz: float, frame: int, code: int,
    ) -> None:
        seconds = resolve_pre_stream_fixation_seconds(self.presentation, condition.presentation)
        markers = self.toolbox.image_markers
        if (markers is None or code != markers.fixation_lead_in_code
                or frame != -seconds_to_frames(seconds, refresh_hz)):
            raise ProjectConfigError(
                f"Recorded fixation lead-in for {condition.name!r} differs from its setup."
            )

    def _check_run_markers(self, spec: RunSpec, condition: ProjectConfigCondition) -> None:
        """Check the same authored codes before connection and at plan-only export."""
        from fpvs_studio.core.masking import condition_masking

        start = condition.trigger_code
        if spec.scene_stream and spec.scene_stream.is_catch_trial and not condition.masking_catch:
            masking = condition_masking(self, condition)
            if masking is None or masking.catch_trial is None:
                raise ProjectConfigError("The original catch trigger code is missing.")
            start = masking.catch_trial.trigger_code
        markers = self.toolbox.image_markers
        every_image = (
            markers is not None and markers.mode == "every_image"
            and spec.condition.stimulus_modality == StimulusModality.IMAGE
            and spec.scene_stream is None and spec.attentional_blink is None
        )
        base = markers.base_codes.get(condition.condition_id) if markers and every_image else None
        oddball = self.triggers.oddball_trigger_code
        lead = spec.fixation_lead_in_marker
        if lead is not None:
            self._check_fixation_lead(
                condition, spec.display.refresh_hz, lead.frame_index, lead.code,
            )
        elif markers and markers.fixation_lead_in_code is not None and spec.has_fixation_lead_in:
            raise ProjectConfigError(f"Missing fixation lead-in for {condition.name!r}.")
        if ((spec.marker_mode == "every_image") != every_image
                or (every_image and base is None)
                or spec.condition.trigger_code not in (None, start)
                or any(
                    (event.label == "condition_start" and event.code != start)
                    or (event.label in ("oddball_onset", "t1_onset") and event.code != oddball)
                    or (event.label == "base_onset" and event.code != base)
                    for event in spec.trigger_events
                )):
            raise ProjectConfigError(
                f"Trigger codes for {condition.name!r} differ from the recorded session. "
                "Use the study version used to compile the runs."
            )

    def check_run_protocol(self, specs: Iterable[RunSpec]) -> None:
        """Compare effective FPVS settings with the frozen runs, using their display clock."""
        conditions = {condition.condition_id: condition for condition in self.conditions}
        for spec in specs:
            run = spec.condition
            condition = conditions.get(run.condition_id)
            if (spec.project_id != self.project.project_id or condition is None
                    or condition.name != run.name):
                raise ProjectConfigError(
                    f"Project or condition for {run.name!r} differs from the recorded session."
                )
            self._check_run_markers(spec, condition)
            if spec.scene_stream is not None or spec.attentional_blink is not None:
                continue
            base = condition.base_hz if condition.base_hz is not None else self.protocol.base_hz
            seconds = condition.stream_duration_seconds
            if seconds is None:
                cycles = condition.sequence_count * condition.oddball_cycle_repeats_per_sequence
                length_matches = cycles == run.total_oddball_cycles
            else:
                length_matches = isclose(
                    seconds * spec.display.refresh_hz, spec.display.total_frames,
                    rel_tol=0, abs_tol=FRAME_TOLERANCE,
                )
            if (condition.attentional_blink is not None or base != run.base_hz
                    or self.protocol.oddball_every_n != run.oddball_every_n
                    or condition.duty_cycle_mode != spec.display.duty_cycle_mode
                    or not length_matches):
                raise ProjectConfigError(
                    f"FPVS timing for {run.name!r} differs from the recorded session. "
                    "Export from the study version used for recording."
                )

    def matches_recording(self, snapshot: RecordingSnapshot) -> bool:
        """Compare the saved recorder declaration with the available launch evidence."""
        selected = self.recording.recording_backend if self.recording else "serial"
        montage = self.recording.electrode_montage if self.recording else None
        wired_fields: tuple[tuple[int | str | None, int | str | None], ...] = ()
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
        elif self.recording and snapshot.effective_backend in (
            "brainproducts_triggerbox", "brainproducts_parallel",
        ):
            wired_fields = (
                (self.recording.brainproducts_amplifier, snapshot.brainproducts_amplifier),
                (self.recording.brainproducts_sampling_rate_hz,
                 snapshot.brainproducts_sampling_rate_hz),
                (self.recording.brainproducts_pulse_width_ms, snapshot.trigger_pulse_width_ms),
            )
            if snapshot.effective_backend == "brainproducts_parallel":
                wired_fields += (
                    (self.recording.brainproducts_parallel_address, snapshot.parallel_port_address),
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
        if completed is None:
            return self
        conditions = {item.condition_id: item for item in self.conditions}
        markers = self.toolbox.image_markers
        bases = markers.base_codes if markers and markers.mode == "every_image" else {}
        for run in completed.ordered_runs:
            events = run.trigger_events
            if completed.acquisition_evidence is None and events:
                if any(event.label == FIXATION_LEAD_IN for event in events[1:]):
                    raise ValueError(f"Misplaced fixation lead-in for run {run.run_id}.")
                if run.condition_id in bases or any(e.label in SUPPLEMENTAL_ONSETS for e in events):
                    captured = conditions.get(run.condition_id)
                    if captured is None or captured.name != run.condition_name:
                        raise ValueError(f"Unknown image marker condition for run {run.run_id}.")
                    run.check_periodic_frames(
                        None, captured, self.protocol, completed.refresh_hz,
                        base_code=bases.get(run.condition_id),
                        oddball_code=self.triggers.oddball_trigger_code,
                    )
            if not events or events[0].label != FIXATION_LEAD_IN:
                continue
            if (run.condition_id not in conditions or len(events) < 2
                    or events[1].label != "condition_start" or events[1].frame_index != 0
                    or events[1].code != conditions[run.condition_id].trigger_code):
                raise ValueError(f"Invalid fixation lead-in for run {run.run_id}.")
            self._check_fixation_lead(
                conditions[run.condition_id], completed.refresh_hz, events[0].frame_index,
                events[0].code,
            )
        if completed.acquisition_evidence is None:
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
        planned = completed.ordered_runs
        if (not planned or len(planned) != len(evidence.runs)
                or len({run.run_id for run in planned}) != len(planned)
                or any((run.run_id, run.condition_id, run.condition_name)
                       != (actual.run_id, actual.condition_id, actual.condition_name)
                       or not run.run_id.strip()
                       or run.condition_id not in conditions
                       or conditions[run.condition_id].name != run.condition_name
                       for run, actual in zip(planned, evidence.runs, strict=True))):
            raise ValueError("Recorded runs must match the project conditions and compiled order.")
        # Legacy masking can bind a separate catch trigger to the same source condition.
        masking = {
            task_id: modifier.masking.catch_trial
            for modifier in self.condition_modifiers
            if modifier.masking is not None
            for task_id in modifier.pre_task_ids
        }
        for run, actual in zip(planned, evidence.runs, strict=True):
            condition = conditions[run.condition_id]
            starts = {condition.trigger_code}
            bound = [
                masking[b.task_id] for b in condition.pre_task_bindings if b.task_id in masking
            ]
            if not condition.masking_catch:
                starts.update(catch.trigger_code for catch in bound if catch is not None)
            stream = condition.attentional_blink
            base_code = bases.get(run.condition_id)
            run.check_marker_evidence(
                actual, start_codes=starts, oddball_code=self.triggers.oddball_trigger_code,
                allow_lead=(isinstance(stream, AttentionalBlinkStreamSettings)
                            and stream.distractor_trigger_code is not None),
                base_code=base_code,
                fixation_lead_in_code=markers.fixation_lead_in_code if markers else None,
            )
            if (actual.attempted_events and stream is None
                    and not bound and not condition.masking_catch):
                run.check_periodic_frames(
                    actual, condition, self.protocol, completed.refresh_hz,
                    base_code=base_code, oddball_code=self.triggers.oddball_trigger_code,
                )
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
                or completed_policy in BLOCK_ORDERING_POLICIES):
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

    @model_validator(mode="after")
    def validate_toolbox_trigger_map(self) -> ProjectConfigFile:
        if (self.toolbox.event_map != toolbox_event_map(self)
                or self.toolbox.oddball_trigger_code != self.triggers.oddball_trigger_code):
            raise ValueError("Toolbox trigger codes disagree with the handoff setup.")
        return self


def require_config_category(project: ProjectFile | ProjectConfigFile) -> None:
    try:
        require_valid_experiment_category(project)
    except ValueError as exc:
        raise ProjectConfigError(str(exc)) from exc
