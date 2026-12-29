"""Engine-neutral execution-result contracts for completed runs and sessions. Runtime
populates these models from RunSpec and SessionPlan playback so exporters can write
stable summaries without depending on engine internals. This module owns result schemas
and serialization shape, not scoring flow control or presentation behavior."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import (
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StrictBool,
    StrictInt,
    field_validator,
    model_serializer,
    model_validator,
)

from fpvs_studio.core.brainproducts import BrainProductsAmplifier
from fpvs_studio.core.demographics import (
    STUDIO_HANDEDNESS_OPTIONS,
    STUDIO_SEX_OPTIONS,
    DemographicsAnswer,
    DemographicsQuestion,
    DemographicsValue,
    default_demographics_questions,
)
from fpvs_studio.core.enums import (
    BLOCK_ORDERING_POLICIES,
    SAVED_ORDERING_POLICIES,
    RunMode,
    SchemaVersion,
    SessionOrderingPolicy,
)
from fpvs_studio.core.models import (
    FixationCue,
    FPVSBaseModel,
    RandomizationAlgorithmVersion,
    RandomizationModes,
    RandomizationSeeds,
    normalize_manual_removed_electrodes,
    validate_project_relative_path,
)
from fpvs_studio.core.recording_hardware import (
    AcquisitionProfile,
    RecordingBackend,
    recording_trigger_transport,
    validate_electrode_montage,
)
from fpvs_studio.core.run_spec import RunRandomizationSpec
from fpvs_studio.core.task_models import TaskResponseRecord
from fpvs_studio.core.trigger_codes import validate_trigger_frame_index

FixationOutcome = Literal["hit", "miss", "false_alarm", "correct_rejection", "unscored"]
ResponseOutcome = Literal["hit", "false_alarm"]
FixationRtScoringSource = Literal[
    "hardware_timestamp",
    "frame_fallback",
    "not_applicable",
    "mixed",
]
TriggerStatus = Literal["scheduled", "sent", "error", "skipped_disabled", "failed", "skipped"]
TaskAbortStage = Literal["pre_condition", "post_condition"]

PARTICIPANT_SEX_VALUES = frozenset(STUDIO_SEX_OPTIONS)
PARTICIPANT_HANDEDNESS_VALUES = frozenset(STUDIO_HANDEDNESS_OPTIONS)
_LEGACY_HANDEDNESS_VALUES = {
    "Right": "Right handed",
    "Left": "Left handed",
}


def _validate_participant_number(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("participant_number may not be blank.")
    if not cleaned.isdigit():
        raise ValueError("participant_number must contain digits only.")
    return cleaned


class ParticipantMetadata(FPVSBaseModel):
    """Launch-time participant fields collected before an experiment starts."""

    age: StrictInt | None = Field(default=None, ge=1, le=120)
    sex: str | None = Field(default=None, max_length=64)
    handedness: str | None = Field(default=None, max_length=64)
    colorblind: StrictBool | None = None
    manual_removed_electrodes: list[str] | None = None
    demographics_answers: list[DemographicsAnswer] = Field(default_factory=list)

    @model_serializer(mode="wrap")
    def serialize_demographics(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if not self.demographics_answers:
            payload.pop("demographics_answers", None)
        return payload

    @field_validator("manual_removed_electrodes")
    @classmethod
    def validate_manual_removed_electrodes(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else normalize_manual_removed_electrodes(value)

    @field_validator("sex")
    @classmethod
    def validate_sex(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Participant metadata fields may not be blank when provided.")
        if cleaned not in PARTICIPANT_SEX_VALUES:
            allowed = ", ".join(sorted(PARTICIPANT_SEX_VALUES))
            raise ValueError(f"Participant sex must be one of: {allowed}.")
        return cleaned

    @field_validator("handedness")
    @classmethod
    def validate_handedness(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Participant metadata fields may not be blank when provided.")
        cleaned = _LEGACY_HANDEDNESS_VALUES.get(cleaned, cleaned)
        if cleaned not in PARTICIPANT_HANDEDNESS_VALUES:
            allowed = ", ".join(sorted(PARTICIPANT_HANDEDNESS_VALUES))
            raise ValueError(f"Participant handedness must be one of: {allowed}.")
        return cleaned

    @property
    def is_empty(self) -> bool:
        """Return whether no optional participant metadata has been collected."""

        return (
            self.age is None
            and self.sex is None
            and self.handedness is None
            and self.colorblind is None
            and self.manual_removed_electrodes is None
            and not self.demographics_answers
        )


def collect_demographics(
    questions: Sequence[DemographicsQuestion],
    answers: Mapping[str, DemographicsValue | None],
    *,
    manual_removed_electrodes: Sequence[str] = (),
) -> ParticipantMetadata:
    """Snapshot the configured answers and project unchanged Studio questions to fixed fields."""
    defaults = {question.id: question for question in default_demographics_questions()}
    snapshots: list[DemographicsAnswer] = []
    studio_fields: dict[str, DemographicsValue | None] = {}
    for question in questions:
        answer = question.validate_answer(answers.get(question.id))
        snapshots.append(DemographicsAnswer(
            question_id=question.id, prompt=question.prompt, answer=answer,
        ))
        if question.model_copy(update={"required": True}) == defaults.get(question.id):
            studio_fields[question.id] = answer
    return ParticipantMetadata.model_validate({
        **studio_fields,
        "manual_removed_electrodes": list(manual_removed_electrodes),
        "demographics_answers": snapshots,
    })


class RecordingSnapshot(FPVSBaseModel):
    """Versioned local configuration and human confirmation, never EEG telemetry."""

    schema_version: Literal[1] = 1
    selected_backend: RecordingBackend
    effective_backend: Literal[
        "serial", "brainproducts_triggerbox", "brainproducts_parallel", "unicorn_udp",
        "egi_din", "ant_mylab_ttl", "null"
    ]
    selection_source: Literal["legacy_project", "local_settings", "project_settings"]
    udp_host: Literal["127.0.0.1"] | None = None
    udp_port: StrictInt | None = Field(default=None, ge=1, le=65535)
    serial_port: str | None = None
    serial_baudrate: StrictInt | None = Field(default=None, gt=0)
    parallel_port_address: StrictInt | None = Field(default=None, ge=1, le=65535)
    trigger_pulse_width_ms: StrictInt | None = Field(default=None, ge=1, le=1000)
    ant_sampling_rate_hz: StrictInt | None = Field(default=None, ge=1, le=16384)
    brainproducts_amplifier: BrainProductsAmplifier | None = None
    brainproducts_sampling_rate_hz: StrictInt | None = Field(default=None, ge=1)
    operator_confirmed_raw_bdf_recording: bool = False
    recording_association: str | None = None
    recorder_version: str | None = None
    receiver_validation: Literal["pending", "not_applicable"]
    recorded_marker_integrity: Literal["unknown"] = "unknown"
    physical_timing: Literal["uncharacterized"] = "uncharacterized"
    acquisition_status: Literal["unknown"] = "unknown"
    acquisition_profile: AcquisitionProfile | None = None
    electrode_montage: str | None = None

    @model_validator(mode="after")
    def validate_montage(self) -> RecordingSnapshot:
        validate_electrode_montage(self.selected_backend, self.electrode_montage)
        expected = recording_trigger_transport(self.selected_backend)
        if self.effective_backend not in ("null", expected):
            raise ValueError("The effective trigger output conflicts with the selected recorder.")
        return self

    @model_serializer(mode="wrap")
    def serialize_recording(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.electrode_montage is None:
            payload.pop("electrode_montage", None)
        if self.selected_backend != "ant_mylab_ttl":
            payload.pop("ant_sampling_rate_hz", None)
        return payload


class ImagePreparationMetadata(FPVSBaseModel):
    """Condition-local renderer and distinct source/target sizes, in pixels."""

    method: Literal["lanczos_v1"]
    duration_s: float = Field(ge=0, allow_inf_nan=False)
    source_to_target_px: list[tuple[int, int, int, int]]


class RuntimeMetadata(FPVSBaseModel):
    """Measured runtime/display metadata captured while executing a session."""

    engine_name: str
    engine_version: str | None = None
    python_version: str | None = None
    display_index: int | None = Field(default=None, ge=0)
    monitor_name: str | None = None
    screen_width_px: int | None = Field(default=None, gt=0)
    screen_height_px: int | None = Field(default=None, gt=0)
    fullscreen: bool | None = None
    requested_refresh_hz: float | None = Field(default=None, gt=0)
    actual_refresh_hz: float | None = Field(default=None, gt=0)
    frame_interval_recording: bool = False
    # Retained in the v1 export schema for compatibility with existing artifacts.
    # Runtime control flow must not depend on this historical field.
    test_mode: bool = False
    pilot_mode: bool = False
    recording: RecordingSnapshot | None = None
    timing_qc_expected_interval_s: float | None = Field(default=None, gt=0)
    timing_qc_threshold_interval_s: float | None = Field(default=None, gt=0)
    timing_qc_warmup_frames: int | None = Field(default=None, ge=0)
    timing_qc_measured_refresh_hz: float | None = Field(default=None, gt=0)
    timing_qc_max_interval_s: float | None = Field(default=None, gt=0)
    timing_qc_first_bad_phase: str | None = None
    timing_qc_first_bad_frame_index: int | None = Field(default=None, ge=0)
    timing_qc_strict_violation: bool = False
    timing_qc_strict_violation_reason: str | None = None
    timing_qc_strict_abort: bool = False
    graphics_readiness_status: str | None = None
    graphics_readiness_reasons: list[str] = Field(default_factory=list)
    graphics_renderer_vendor: str | None = None
    graphics_renderer_name: str | None = None
    graphics_renderer_version: str | None = None
    graphics_renderer_classification: str | None = None
    graphics_memory_estimated_gpu_bytes: int | None = Field(default=None, ge=0)
    graphics_memory_conservative_gpu_bytes: int | None = Field(default=None, ge=0)
    graphics_memory_budget_bytes: int | None = Field(default=None, ge=0)
    graphics_memory_usage_bytes: int | None = Field(default=None, ge=0)
    graphics_memory_headroom_bytes: int | None = None
    graphics_system_available_bytes: int | None = Field(default=None, ge=0)
    image_preparation: ImagePreparationMetadata | None = None
    condition_cache_unique_variant_count: int = Field(default=0, ge=0)
    condition_cache_gpu_synchronized: bool = False
    condition_cache_cleanup_succeeded: bool | None = None
    condition_cache_cleanup_failure_count: int = Field(default=0, ge=0)
    keyboard_backend: str | None = None
    fixation_rt_scoring_source: FixationRtScoringSource | None = None

    @model_serializer(mode="wrap")
    def serialize_runtime(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if self.image_preparation is None:
            data.pop("image_preparation", None)
        return data


class FrameIntervalRecord(FPVSBaseModel):
    """One measured display frame interval."""

    frame_index: int = Field(ge=0)
    interval_s: float = Field(gt=0)


class PlaybackCadence(FPVSBaseModel):
    """Whole-run cadence on the presentation clock, from first to terminal flip."""

    status: Literal["measured", "incomplete_playback", "incomplete_flip_timing"]
    expected_duration_s: float = Field(ge=0, allow_inf_nan=False)
    observed_duration_s: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    duration_error_ms: float | None = Field(default=None, allow_inf_nan=False)
    observed_refresh_hz: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    observed_oddball_hz: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    earliest_offset_ms: float | None = Field(default=None, allow_inf_nan=False)
    latest_offset_ms: float | None = Field(default=None, allow_inf_nan=False)


class FixationTargetOnsetRecord(FPVSBaseModel):
    """Actual flip time for one compiled fixation target onset."""

    event_index: int = Field(ge=0)
    frame_index: int = Field(ge=0)
    time_s: float = Field(ge=0, allow_inf_nan=False, strict=True)


class AttentionalBlinkOnsetRecord(FPVSBaseModel):
    """Observed stimulus onset, relative to the first stream flip when timestamped."""

    sequence_index: int = Field(ge=0)
    phase: Literal["base", "t1", "separator", "t2"]
    slot_index: int = Field(ge=0)
    frame_index: int = Field(ge=0)
    # None preserves an unavailable flip timestamp rather than inventing one.
    time_s: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class GamepadSamplingSummary(FPVSBaseModel):
    """Longest interval without a successful controller read during scored playback."""

    source: Literal["xinput", "joystick"]
    button: int = Field(ge=1, le=32)
    read_count: int = Field(ge=0)
    gap_start_s: float = Field(ge=0, allow_inf_nan=False)
    longest_gap_s: float = Field(ge=0, allow_inf_nan=False)
    disconnected: bool


class GamepadObservation(FPVSBaseModel):
    """Software observations on a monotonic clock, relative to the first flip return."""

    source: Literal["xinput", "joystick"]
    button: int = Field(ge=1, le=32)
    observed_s: float = Field(ge=0, allow_inf_nan=False)
    poll_gap_s: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    observed_rt_s: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class _CuedRecord(FPVSBaseModel):
    """Keep the original wire shape for responses without a peripheral cue."""

    cue: FixationCue | None = None

    @model_serializer(mode="wrap")
    def serialize_response(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if self.cue is None:
            data.pop("cue", None)
        if data.get("gamepad") is None:
            data.pop("gamepad", None)
        return data


class ResponseRecord(_CuedRecord):
    """One captured participant response during a run."""

    response_index: int = Field(ge=0)
    key: str
    frame_index: int = Field(ge=0)
    time_s: float | None = Field(default=None, ge=0, allow_inf_nan=False, strict=True)
    matched_event_index: int | None = Field(default=None, ge=0)
    rt_frames: int | None = Field(default=None, ge=0)
    rt_s: float | None = Field(default=None, ge=0, allow_inf_nan=False, strict=True)
    correct: bool | None = None
    outcome: ResponseOutcome | None = None
    gamepad: GamepadObservation | None = None

    @field_validator("key")
    @classmethod
    def validate_key(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Response key may not be blank.")
        return cleaned


class FixationResponseRecord(_CuedRecord):
    """Outcome for a scheduled fixation change, including withheld responses."""

    event_index: int = Field(ge=0)
    start_frame: int = Field(ge=0)
    duration_frames: int = Field(gt=0)
    responded: bool
    first_response_key: str | None = None
    response_frame: int | None = Field(default=None, ge=0)
    response_time_s: float | None = Field(default=None, ge=0, allow_inf_nan=False, strict=True)
    target_onset_time_s: float | None = Field(default=None, ge=0, allow_inf_nan=False, strict=True)
    rt_frames: int | None = Field(default=None, ge=0)
    rt_s: float | None = Field(default=None, ge=0, allow_inf_nan=False, strict=True)
    outcome: FixationOutcome

    @model_validator(mode="after")
    def validate_response_fields(self) -> FixationResponseRecord:
        distractor = self.cue is not None and self.cue.role == "distractor"
        if self.responded:
            if (
                self.first_response_key is None
                or self.response_frame is None
                or (self.rt_frames is None and self.rt_s is None)
            ):
                raise ValueError(
                    "Responded fixation events must include the first response key, frame, and RT."
                )
            if self.rt_s is not None and (
                self.target_onset_time_s is None or self.response_time_s is None
            ):
                raise ValueError(
                    "Timestamp-scored fixation responses require target and response times."
                )
            if distractor and self.outcome != "false_alarm":
                raise ValueError("A response to a distractor must be a false alarm.")
            if not distractor and self.outcome != "hit":
                raise ValueError("Responded fixation events must use the 'hit' outcome.")
        else:
            if (
                self.first_response_key is not None
                or self.response_frame is not None
                or self.response_time_s is not None
                or self.rt_frames is not None
                or self.rt_s is not None
            ):
                raise ValueError("Missed fixation events may not include response metadata.")
            if self.outcome == "unscored":
                return self
            if distractor and self.outcome != "correct_rejection":
                raise ValueError("An unanswered distractor must be a correct rejection.")
            if not distractor and self.outcome != "miss":
                raise ValueError("Unanswered fixation events must use the 'miss' outcome.")
        return self


class FixationTaskSummary(FPVSBaseModel):
    """Condition-level fixation accuracy metrics for participant feedback and export."""

    total_targets: StrictInt = Field(ge=0)
    hit_count: StrictInt = Field(ge=0)
    miss_count: StrictInt = Field(ge=0)
    false_alarm_count: StrictInt = Field(ge=0)
    accuracy_percent: float = Field(ge=0, le=100, strict=True, allow_inf_nan=False)
    mean_rt_ms: float | None = Field(default=None, ge=0, strict=True, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_fixation_score(self) -> FixationTaskSummary:
        if self.hit_count + self.miss_count != self.total_targets:
            raise ValueError("Hits and misses must equal the number of scored targets.")
        expected = self.hit_count / self.total_targets * 100 if self.total_targets else 0.0
        if abs(self.accuracy_percent - expected) > 1e-6:
            raise ValueError("Fixation accuracy must match the hit and target counts.")
        if (self.mean_rt_ms is None) != (self.hit_count == 0):
            raise ValueError("Fixation mean RT requires at least one hit and must accompany hits.")
        return self


class TriggerRecord(FPVSBaseModel):
    """One attempted trigger emission observed during execution."""

    trigger_index: StrictInt = Field(ge=0)
    frame_index: StrictInt
    time_s: float | None = Field(default=None, ge=0, allow_inf_nan=False, strict=True)
    code: StrictInt = Field(ge=1, le=255)
    label: str
    backend_name: str
    status: TriggerStatus = "sent"
    message: str | None = None

    @field_validator("label", "backend_name")
    @classmethod
    def validate_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Trigger labels and backend names may not be blank.")
        return cleaned

    @model_validator(mode="after")
    def validate_pre_stream_marker(self) -> TriggerRecord:
        validate_trigger_frame_index(self.frame_index, self.label)
        return self


class AcquisitionCodeMapEntry(FPVSBaseModel):
    """A compiled code/label association; this does not assert emission."""

    code: StrictInt = Field(ge=1, le=255)
    label: str


class AcquisitionRunEvidence(FPVSBaseModel):
    """Runtime attempt evidence for one run, separate from compiled intent."""

    run_id: str
    condition_id: str
    condition_name: str
    code_map: list[AcquisitionCodeMapEntry] = Field(default_factory=list)
    planned_event_count: StrictInt = Field(ge=0)
    attempted_events: list[TriggerRecord] = Field(default_factory=list)
    state: Literal["not_started", "started", "completed", "aborted", "interrupted"] = "not_started"
    completed_frames: StrictInt | None = Field(default=None, ge=0)
    abort_reason: str | None = None


class SessionMarker(FPVSBaseModel):
    """Untimed recording boundary. The local timestamp is not an EEG sample."""

    code: StrictInt
    label: Literal["early_stop", "linked_restart"]
    backend_name: str
    attempted_at_utc: datetime
    status: Literal["sent", "error"]
    message: str | None = None

    @model_validator(mode="after")
    def check_boundary(self) -> SessionMarker:
        from fpvs_studio.core.trigger_codes import SESSION_MARKERS

        if SESSION_MARKERS.get(self.code) != self.label:
            raise ValueError("Invalid Studio session marker.")
        return self


class AcquisitionEvidence(FPVSBaseModel):
    """Candidate versioned Studio handoff, not a receiver reconciliation result."""

    schema_version: Literal["1.0"] = "1.0"
    contract_status: Literal["candidate_receiver_validation_pending"] = (
        "candidate_receiver_validation_pending"
    )
    studio_version: str
    execution_id: str
    project_id: str
    participant_number: str
    participant_session_number: StrictInt | None = Field(default=None, ge=1)
    session_id: str | None = None
    recording: RecordingSnapshot
    acquisition_profile: AcquisitionProfile | None = None
    created_at_utc: datetime
    updated_at_utc: datetime
    wall_clock_meaning: Literal["UTC evidence write time; not EEG synchronization"] = (
        "UTC evidence write time; not EEG synchronization"
    )
    callback_time_units: Literal["seconds"] = "seconds"
    callback_time_origin: Literal["per-run playback clock after warmup; not EEG time"] = (
        "per-run playback clock after warmup; not EEG time"
    )
    sent_status_meaning: Literal[
        "local transport submission only; receipt and disk logging unknown"
    ] = (
        "local transport submission only; receipt and disk logging unknown"
    )
    persistence_boundary: Literal[
        "between runs and on orderly failure; abrupt process loss may omit current run"
    ] = (
        "between runs and on orderly failure; abrupt process loss may omit current run"
    )
    state: Literal["prepared", "running", "completed", "aborted", "interrupted"] = "prepared"
    abort_reason: str | None = None
    export_error: str | None = None
    runs: list[AcquisitionRunEvidence] = Field(default_factory=list)
    session_markers: list[SessionMarker] | None = None

    def check_trigger_transport(self) -> None:
        """Check recorded transport attempts before exporting their research attribution."""
        expected = self.recording.effective_backend
        if self.session_markers is not None:
            from fpvs_studio.core.trigger_codes import EARLY_STOP_CODE, LINKED_RESTART_CODE

            codes = [item.code for item in self.session_markers]
            if (expected == "null" or any(
                        item.backend_name != expected
                        or item.attempted_at_utc.utcoffset() != timedelta(0)
                        for item in self.session_markers
                    )
                    or codes not in ([EARLY_STOP_CODE], [LINKED_RESTART_CODE],
                                     [LINKED_RESTART_CODE, EARLY_STOP_CODE])
                    or (LINKED_RESTART_CODE in codes
                        and not re.fullmatch(
                            r"continuation-[0-9a-f]{32}-[0-9a-f]{32}", self.session_id or "",
                        ))
                    or (self.state == "completed" and (
                        EARLY_STOP_CODE in codes or self.session_markers[0].status != "sent"
                    ))):
                raise ValueError("Session marker evidence conflicts with the recording.")
        next_index: int | None = None
        for run in self.runs:
            if any(event.backend_name != expected for event in run.attempted_events
                   if event.status in ("sent", "error")):
                raise ValueError(f"Trigger log output conflicts with the recorder in {run.run_id}.")
            # Sender indices are session-wide. A historical summary without
            # attempts cannot establish the next index.
            attempts = run.attempted_events
            if (self.state == "completed" and attempts and next_index is not None
                    and attempts[0].trigger_index != next_index):
                raise ValueError(f"Nonconsecutive trigger indices before run {run.run_id}.")
            next_index = attempts[-1].trigger_index + 1 if attempts else None


class AttentionalBlinkBurstRecord(FPVSBaseModel):
    """One AB recall burst, including partial responses and its execution identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["1.0"] = "1.0"
    project_id: str
    participant_number: str | None = None
    participant_session_number: int | None = Field(default=None, ge=1)
    session_id: str
    run_id: str
    condition_id: str
    condition_name: str
    session_seed: int = Field(ge=0)
    run_seed: int = Field(ge=0)
    session_started_at: datetime | None = None
    run_started_at: datetime | None = None
    burst_number: int = Field(ge=1)
    soa_repetition: int = Field(ge=1)
    condition_trigger_code: int = Field(ge=1, le=255)
    requested_soa_ms: float = Field(gt=0, allow_inf_nan=False)
    achieved_soa_ms: float = Field(gt=0, allow_inf_nan=False)
    observed_soa_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    t1_target: str
    t2_target: str
    t1_response: str | None = None
    t2_response: str | None = None
    t1_correct: bool | None = None
    t2_correct: bool | None = None
    t1_rt_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    t2_rt_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    t1_valid: bool = False
    t2_valid: bool = False
    t1_timed_out: bool = False
    t2_timed_out: bool = False
    t1_aborted: bool = False
    t2_aborted: bool = False
    planned_duration_s: float = Field(gt=0, allow_inf_nan=False)
    completed_stimulus_s: float = Field(default=0, ge=0, allow_inf_nan=False)
    cumulative_stimulus_s: float = Field(default=0, ge=0, allow_inf_nan=False)
    stimulus_completed: bool = False
    recall_completed: bool = False
    run_aborted: bool = False
    session_aborted: bool = False
    session_finalized: bool = False
    included_in_accuracy: bool = False
    is_pilot_session: bool = False
    participant_metadata: ParticipantMetadata = Field(default_factory=ParticipantMetadata)

    @property
    def is_test_session(self) -> bool:
        """Keep administrative test identity visible without duplicating persisted state."""

        return self.participant_number in {"0", "00"}


class DetectionSummary(FPVSBaseModel):
    """Trial outcomes. Accuracy excludes interrupted prompts."""

    results_file: str
    marker_plan_file: str | None = None
    hits: int = Field(ge=0)
    misses: int = Field(ge=0)
    false_alarms: int = Field(ge=0)
    correct_rejections: int = Field(ge=0)
    omissions: int = Field(ge=0)
    accuracy: float | None = Field(ge=0, le=1)

    @field_validator("results_file", "marker_plan_file")
    @classmethod
    def validate_results_file(cls, value: str | None) -> str | None:
        return validate_project_relative_path(value) if value is not None else None

    @model_serializer(mode="wrap")
    def serialize_marker_plan(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.marker_plan_file is None:
            payload.pop("marker_plan_file", None)
        return payload


class RunExecutionSummary(FPVSBaseModel):
    """Execution result for one `RunSpec` playback."""

    schema_version: str = SchemaVersion.V1_2.value
    randomization: RunRandomizationSpec | None = None
    project_id: str
    session_id: str | None = None
    run_id: str
    condition_id: str
    condition_name: str
    engine_name: str
    run_mode: RunMode
    participant_number: str | None = None
    participant_session_number: StrictInt | None = Field(default=None, ge=1)
    participant_metadata: ParticipantMetadata = Field(default_factory=ParticipantMetadata)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    completed_frames: int = Field(default=0, ge=0)
    aborted: bool = False
    abort_reason: str | None = None
    task_flow_completed: bool = True
    task_flow_aborted: bool = False
    task_abort_stage: TaskAbortStage | None = None
    task_abort_id: str | None = None
    task_abort_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)
    runtime_metadata: RuntimeMetadata | None = None
    playback_cadence: PlaybackCadence | None = None
    frame_intervals: list[FrameIntervalRecord] = Field(default_factory=list)
    fixation_target_onsets: list[FixationTargetOnsetRecord] = Field(default_factory=list)
    gamepad_onsets_s: dict[int, float] = Field(default_factory=dict)
    gamepad_sampling: GamepadSamplingSummary | None = None
    detection: DetectionSummary | None = None
    attentional_blink_onsets: list[AttentionalBlinkOnsetRecord] | None = None
    fixation_responses: list[FixationResponseRecord] = Field(default_factory=list)
    fixation_task_summary: FixationTaskSummary | None = None
    response_log: list[ResponseRecord] = Field(default_factory=list)
    trigger_log: list[TriggerRecord] = Field(default_factory=list)
    task_responses: list[TaskResponseRecord] = Field(default_factory=list)
    output_dir: str | None = None

    @model_serializer(mode="wrap")
    def serialize_optional_run_fields(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.randomization is None:
            payload.pop("randomization", None)
        if self.detection is None:
            payload.pop("detection", None)
        if self.gamepad_sampling is None:
            payload.pop("gamepad_sampling", None)
        if not self.gamepad_onsets_s:
            payload.pop("gamepad_onsets_s", None)
        if self.playback_cadence is None:
            payload.pop("playback_cadence", None)
        return payload

    @field_validator("participant_number")
    @classmethod
    def validate_participant_number(cls, value: str | None) -> str | None:
        return _validate_participant_number(value)

    @field_validator("output_dir")
    @classmethod
    def validate_output_dir(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return validate_project_relative_path(value)

    @model_validator(mode="after")
    def validate_task_abort_metadata(self) -> RunExecutionSummary:
        if self.randomization is not None:
            if self.schema_version != "1.3.0":
                raise ValueError("Run randomization provenance requires result schema 1.3.0.")
            self.randomization.check_schedule_seeds(self.condition_id)
        abort_details = (
            self.task_abort_stage,
            self.task_abort_id,
            self.task_abort_reason,
        )
        if self.task_flow_aborted:
            if self.task_flow_completed:
                raise ValueError("An aborted task flow may not be marked completed.")
            if self.task_abort_stage is None or not self.task_abort_reason:
                raise ValueError("Task-flow aborts require stage and reason metadata.")
        elif any(value is not None for value in abort_details):
            raise ValueError("Task abort metadata requires task_flow_aborted=true.")
        return self


class SessionExecutionSummary(FPVSBaseModel):
    """Session-level aggregate result built by the runtime."""

    schema_version: str = SchemaVersion.V1_2.value
    project_id: str
    session_id: str
    engine_name: str
    run_mode: RunMode
    participant_number: str | None = None
    participant_session_number: StrictInt | None = Field(default=None, ge=1)
    participant_metadata: ParticipantMetadata = Field(default_factory=ParticipantMetadata)
    random_seed: int | None = Field(default=None, ge=0)
    randomization_mode: Literal["fixed", "new"] | None = None
    randomization_modes: RandomizationModes | None = None
    randomization_seeds: RandomizationSeeds | None = None
    randomization_algorithm_version: RandomizationAlgorithmVersion | None = None
    ordering_policy: SessionOrderingPolicy | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    total_condition_count: int = Field(default=0, ge=0)
    completed_condition_count: int = Field(default=0, ge=0)
    aborted: bool = False
    abort_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)
    runtime_metadata: RuntimeMetadata | None = None
    realized_block_orders: list[list[str]] = Field(default_factory=list)
    run_results: list[RunExecutionSummary] = Field(default_factory=list)
    output_dir: str | None = None

    @model_serializer(mode="wrap")
    def serialize_optional_randomization(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        for field in (
            "randomization_mode", "randomization_modes", "randomization_seeds",
            "randomization_algorithm_version",
            "ordering_policy",
        ):
            if getattr(self, field) is None:
                payload.pop(field, None)
        return payload

    @model_validator(mode="after")
    def validate_randomization_provenance(self) -> SessionExecutionSummary:
        if self.ordering_policy is not None:
            block_policy = self.ordering_policy in BLOCK_ORDERING_POLICIES
            if self.schema_version != ("1.5.0" if block_policy else "1.4.0"):
                raise ValueError("Session ordering policy requires result schema 1.4.0.")
            if self.ordering_policy in SAVED_ORDERING_POLICIES and (
                (self.randomization_modes.condition_order if self.randomization_modes is not None
                 else self.randomization_mode) != "fixed" or self.randomization_seeds is None
            ):
                raise ValueError("Saved session ordering requires fixed randomization.")
        if self.randomization_modes is not None and (
            self.randomization_mode != self.randomization_modes.aggregate
        ):
            raise ValueError("Per-category randomization must match the overall policy.")
        values = (self.randomization_mode, self.randomization_seeds,
                  self.randomization_algorithm_version)
        if self.randomization_modes is not None or any(value is not None for value in values):
            if self.schema_version not in {"1.3.0", "1.4.0", "1.5.0"} or any(
                value is None for value in values
            ):
                raise ValueError("Session randomization provenance requires result schema 1.3.0.")
            assert self.randomization_seeds is not None
            if self.random_seed != self.randomization_seeds.condition_order_seed:
                raise ValueError(
                    "Session random_seed must match its resolved condition-order seed."
                )
            if any(run.randomization is None
                   or run.randomization.seeds != self.randomization_seeds
                   or run.randomization.mode != self.randomization_mode
                   or run.randomization.modes != self.randomization_modes
                   or run.randomization.algorithm_version != self.randomization_algorithm_version
                   for run in self.run_results):
                raise ValueError("Run results must match the session randomization provenance.")
        return self

    @field_validator("participant_number")
    @classmethod
    def validate_participant_number(cls, value: str | None) -> str | None:
        return _validate_participant_number(value)

    @field_validator("output_dir")
    @classmethod
    def validate_output_dir(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return validate_project_relative_path(value)
