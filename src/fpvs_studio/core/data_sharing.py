"""Allowlisted remote session reports and local experiment sharing preferences."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StrictBool,
    StrictInt,
    ValidationInfo,
    field_validator,
    model_serializer,
    model_validator,
)

from fpvs_studio.core.compiler_assets import load_manifest, resolve_image_paths
from fpvs_studio.core.execution import PARTICIPANT_HANDEDNESS_VALUES, PARTICIPANT_SEX_VALUES
from fpvs_studio.core.masking import masking_placeholder_set_ids
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.paths import ProjectPathResolver
from fpvs_studio.core.randomization import randomization_protocol_identity
from fpvs_studio.core.session_ordering import condition_ordering_identity

MAX_REPORT_BYTES = 128 * 1024
Identifier = Annotated[
    str, Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
]
VersionText = Annotated[
    str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Count = Annotated[StrictInt, Field(ge=0, le=1_000_000)]
AggregateCount = Annotated[StrictInt, Field(ge=0, le=9_007_199_254_740_991)]


class SharingModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)


def _utc(value: datetime) -> datetime:
    offset = value.utcoffset()
    if value.tzinfo is None or offset is None:
        raise ValueError("Sharing timestamps require an explicit UTC offset.")
    if offset.total_seconds() != 0:
        raise ValueError("Sharing timestamps must be UTC.")
    return value.astimezone(timezone.utc)


def _uuid(value: str) -> str:
    if str(UUID(value)) != value:
        raise ValueError("Report IDs must be canonical lowercase UUIDs.")
    return value


class SharingProfile(SharingModel):
    """Service-reviewed version and protocol, without its secure-store credential."""

    schema_version: Literal["1.0"] = "1.0"
    experiment_id: Identifier
    experiment_version: VersionText
    protocol_sha256: Sha256
    title: str = Field(min_length=1, max_length=160)
    device_id: Identifier
    project_id: str | None = None

    @field_validator("project_id")
    @classmethod
    def validate_project_id(cls, value: str | None) -> str | None:
        return _uuid(value) if value is not None else None


class SharingSettings(SharingModel):
    """Machine-local opt-in; never part of ProjectFile or a compiled contract."""

    schema_version: Literal["1.0"] = "1.0"
    enabled: bool = False
    profile: SharingProfile | None = None

    @model_validator(mode="after")
    def require_profile(self) -> SharingSettings:
        if self.enabled and self.profile is None:
            raise ValueError("Enabling sharing requires enrollment in an experiment.")
        return self


class SharingStudyChoice(SharingModel):
    """A permitted matching study, without any machine credential or report data."""

    project_id: str
    title: str = Field(min_length=1, max_length=160)
    experiment_id: Identifier
    experiment_version: VersionText
    protocol_sha256: Sha256

    @field_validator("project_id")
    @classmethod
    def validate_project_id(cls, value: str) -> str:
        return _uuid(value)


class SharingStudyChoices(SharingModel):
    schema_version: Literal["1.0"] = "1.0"
    projects: tuple[SharingStudyChoice, ...] = Field(max_length=256)

    @model_validator(mode="after")
    def unique_projects(self) -> SharingStudyChoices:
        if len({project.project_id for project in self.projects}) != len(self.projects):
            raise ValueError("Matching studies must have distinct project IDs.")
        return self


class FixationOccurrence(SharingModel):
    condition_id: Identifier
    occurrence_index: StrictInt = Field(ge=1, le=4096)
    total_targets: Count
    hit_count: Count
    miss_count: Count
    false_alarm_count: Count
    accuracy_percent: float | None = Field(ge=0, le=100)
    mean_rt_ms: float | None = Field(ge=0, le=600_000)
    rt_count: Count
    scoring_source: Literal["timestamps", "frames"]
    refresh_hz: float = Field(ge=1, le=1000)
    response_window_ms: float = Field(ge=0, le=600_000)

    @model_validator(mode="after")
    def conserve_counts(self) -> FixationOccurrence:
        if self.hit_count + self.miss_count != self.total_targets:
            raise ValueError("Hits and misses must equal the target count.")
        expected = 100 * self.hit_count / self.total_targets if self.total_targets else None
        if expected is None:
            if self.accuracy_percent is not None:
                raise ValueError("Zero targets require null accuracy.")
        elif self.accuracy_percent is None or abs(self.accuracy_percent - expected) > 1e-6:
            raise ValueError("Accuracy must match the hit and target counts.")
        if self.rt_count > self.hit_count:
            raise ValueError("RT observations cannot exceed hits.")
        if (self.mean_rt_ms is None) != (self.rt_count == 0):
            raise ValueError("Mean RT is present only with RT observations.")
        return self


class ElectrodeExclusions(SharingModel):
    """Reviewed per-execution labels, without participant identity or free-form notes."""

    schema_version: Literal["1.0"] = "1.0"
    execution_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    visit_id: StrictInt = Field(ge=1, le=999_999_999)
    removed_electrodes: tuple[
        Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9_.+-]{0,79}$")], ...
    ] | None = Field(max_length=256)

    @field_validator("removed_electrodes", mode="before")
    @classmethod
    def validate_labels(cls, value: object) -> object:
        if isinstance(value, list):
            value = tuple(value)
        if isinstance(value, tuple):
            if any(not isinstance(label, str) for label in value):
                raise ValueError("Removed electrode labels must be text.")
            if len(set(value)) != len(value):
                raise ValueError("Removed electrode labels must be unique.")
        return value


class ParticipantSummary(SharingModel):
    """User-authorized categorical/demographic summary under an opaque study identity."""

    schema_version: Literal["1.0"] = "1.0"
    subject_id: str
    age: StrictInt | None = Field(ge=1, le=120)
    sex: str | None
    handedness: str | None
    colorblind: StrictBool | None

    _validate_subject = field_validator("subject_id")(_uuid)

    @field_validator("sex", "handedness")
    @classmethod
    def validate_categories(cls, value: str | None, info: ValidationInfo) -> str | None:
        allowed = (
            PARTICIPANT_SEX_VALUES if info.field_name == "sex" else PARTICIPANT_HANDEDNESS_VALUES
        )
        if value is not None and value not in allowed:
            raise ValueError("Participant summary category is not supported.")
        return value


class SessionReport(SharingModel):
    schema_version: Literal["1.0", "1.1", "1.2"] = "1.0"
    report_id: str
    experiment_id: Identifier
    experiment_version: VersionText
    protocol_sha256: Sha256
    completed_at: datetime
    studio_version: VersionText
    occurrences: tuple[FixationOccurrence, ...] = Field(max_length=4096)
    electrode_exclusions: ElectrodeExclusions | None = None
    participant_summary: ParticipantSummary | None = None

    _validate_id = field_validator("report_id")(_uuid)
    _validate_time = field_validator("completed_at")(_utc)

    @model_serializer(mode="wrap")
    def serialize_version(self, serializer: SerializerFunctionWrapHandler) -> dict[str, object]:
        data: dict[str, object] = serializer(self)
        if self.schema_version == "1.0":
            data.pop("electrode_exclusions", None)
        if self.schema_version != "1.2":
            data.pop("participant_summary", None)
        return data

    @model_validator(mode="after")
    def validate_occurrences(self) -> SessionReport:
        if self.schema_version == "1.0" and "electrode_exclusions" in self.model_fields_set:
            raise ValueError("Legacy reports cannot contain electrode exclusions.")
        if self.schema_version != "1.2" and "participant_summary" in self.model_fields_set:
            raise ValueError("Earlier reports cannot contain participant summaries.")
        if self.schema_version == "1.0" and not self.occurrences:
            raise ValueError("Legacy reports require fixation occurrences.")
        if self.schema_version != "1.0" and self.electrode_exclusions is None:
            raise ValueError("New reports require an electrode exclusion snapshot.")
        if self.schema_version == "1.2" and self.participant_summary is None:
            raise ValueError("Version 1.2 requires a participant summary snapshot.")
        indices = [item.occurrence_index for item in self.occurrences]
        if len(set(indices)) != len(indices):
            raise ValueError("Report occurrence indices must be unique.")
        if len({item.condition_id for item in self.occurrences}) > 512:
            raise ValueError("Report exceeds the 512 distinct condition limit.")
        if len(self.model_dump_json().encode("utf-8")) > MAX_REPORT_BYTES:
            raise ValueError("Report exceeds the 128 KiB limit.")
        return self


class DeliveryReceipt(SharingModel):
    schema_version: Literal["1.0"] = "1.0"
    report_id: str
    experiment_id: Identifier
    experiment_version: VersionText
    protocol_sha256: Sha256
    sha256: Sha256
    received_at: datetime

    _validate_id = field_validator("report_id")(_uuid)
    _validate_time = field_validator("received_at")(_utc)


class ComparisonCondition(SharingModel):
    condition_id: Identifier
    session_count: AggregateCount
    device_count: AggregateCount
    eligible: bool
    total_targets: AggregateCount | None
    hit_count: AggregateCount | None
    accuracy_percent: float | None = Field(ge=0, le=100)
    mean_rt_ms: float | None = Field(ge=0, le=600_000)
    rt_count: AggregateCount | None
    scoring_source: Literal["timestamps", "frames"] | None
    response_window_ms: float | None = Field(ge=0, le=600_000)

    @model_validator(mode="after")
    def validate_metrics(self) -> ComparisonCondition:
        metrics = (
            self.total_targets,
            self.hit_count,
            self.accuracy_percent,
            self.mean_rt_ms,
            self.rt_count,
            self.scoring_source,
            self.response_window_ms,
        )
        if not self.eligible:
            if any(value is not None for value in metrics):
                raise ValueError("Insufficient cohorts must suppress all metrics.")
        else:
            if self.scoring_source is None or self.response_window_ms is None:
                raise ValueError("Eligible cohorts require a uniform scoring definition.")
            if self.total_targets is None or self.hit_count is None or self.rt_count is None:
                raise ValueError("Eligible cohorts require counts.")
            if self.hit_count > self.total_targets or self.rt_count > self.hit_count:
                raise ValueError("Invalid comparison counts.")
            expected = 100 * self.hit_count / self.total_targets if self.total_targets else None
            if expected is None:
                if self.accuracy_percent is not None:
                    raise ValueError("Zero targets require null accuracy.")
            elif self.accuracy_percent is None or abs(self.accuracy_percent - expected) > 1e-6:
                raise ValueError("Comparison accuracy must match counts.")
            if (self.mean_rt_ms is None) != (self.rt_count == 0):
                raise ValueError("Comparison RT requires RT observations.")
        return self


class ComparisonSnapshot(SharingModel):
    schema_version: Literal["1.0"] = "1.0"
    experiment_id: Identifier
    experiment_version: VersionText
    protocol_sha256: Sha256
    minimum_sessions: Literal[10] = 10
    minimum_devices: Literal[3] = 3
    conditions: tuple[ComparisonCondition, ...] = Field(max_length=512)
    generated_at: datetime

    _validate_time = field_validator("generated_at")(_utc)

    @model_validator(mode="after")
    def validate_thresholds(self) -> ComparisonSnapshot:
        if len({item.condition_id for item in self.conditions}) != len(self.conditions):
            raise ValueError("Comparison conditions must be unique.")
        for item in self.conditions:
            if item.eligible and (item.session_count < 10 or item.device_count < 3):
                raise ValueError(
                    "Eligible comparison cohorts require ten sessions and three devices."
                )
        return self


def protocol_fingerprint(
    project: ProjectFile,
    project_root: Path,
    *,
    cancelled: Callable[[], bool] | None = None,
) -> str:
    """Hash authored protocol and actual stimulus bytes, excluding identity and machine state.

    This is a read-only worker operation. Image provenance is rehashed so editing an
    image without updating its manifest cannot silently retain a registered protocol.
    """

    fingerprint, _ = protocol_fingerprint_with_assets(project, project_root, cancelled=cancelled)
    return fingerprint


def protocol_fingerprint_with_assets(
    project: ProjectFile, project_root: Path, *, cancelled: Callable[[], bool] | None = None,
) -> tuple[str, dict[str, str]]:
    """Return the protocol fingerprint and referenced media hashes from the same reads."""

    def check_cancelled() -> None:
        if cancelled is not None and cancelled():
            raise InterruptedError("Protocol verification cancelled.")

    check_cancelled()
    payload = project.model_dump(
        mode="json",
        exclude={
            "meta": True,
            "manual_removed_electrodes": True,
            "demographics_questions": True,
            # The current sharing format covers task content and media but excludes layouts.
            "participant_style": True,
            "task_modules": {"__all__": {"steps": {"__all__": {"screen_designs"}}}},
        },
    )
    payload["template_id"] = project.meta.template_id
    settings = payload["settings"]
    for field in ("recording", "allow_repeated_participant_sessions", "condition_profile_id"):
        settings.pop(field, None)
    for field in (
        "fullscreen",
        "monitor_name",
        "screen_width_cm",
        "viewing_distance_cm",
        "screen_width_px",
        "screen_height_px",
        "use_current_screen_resolution",
    ):
        settings["display"].pop(field, None)
    for field in ("serial_port", "baudrate", "pulse_width_ms", "reset_code", "reset_delay_ms"):
        settings["triggers"].pop(field, None)
    settings["session"].pop("session_seed", None)
    for name in ("randomization_mode", "randomization_modes", "stimulus_seed", "fixation_seed",
                 "saved_condition_order"):
        settings["session"].pop(name, None)
    asset_paths: set[str] = set()
    image_sets = {
        item.set_id: item for item in project.stimulus_sets if item.source_dir is not None
    }
    requested = {
        (set_id, condition.stimulus_variant)
        for condition in project.conditions
        for set_id in (
            condition.base_stimulus_set_id,
            condition.oddball_stimulus_set_id,
            condition.t2_stimulus_set_id,
            condition.isi_stimulus_set_id,
        )
        if set_id in image_sets
    }
    if requested:
        manifest = load_manifest(project_root, None)
        placeholders = masking_placeholder_set_ids(project, manifest)
        for set_id, variant in requested:
            check_cancelled()
            if set_id in placeholders:
                continue
            asset_paths.update(
                resolve_image_paths(
                    image_sets[set_id],
                    variant=variant,
                    project_root=project_root,
                    manifest=manifest,
                )
            )

    def inspect(value: object) -> None:
        check_cancelled()
        if isinstance(value, dict):
            for key, child in value.items():
                if key in {"seed", "random_seed", "session_seed"}:
                    value[key] = None
                else:
                    inspect(child)
        elif isinstance(value, list):
            for child in value:
                inspect(child)
        elif isinstance(value, str) and value.startswith("stimuli/task-assets/"):
            asset_paths.add(value)

    inspect(payload)
    provenance: list[tuple[str, str]] = []
    paths = ProjectPathResolver(project_root)
    for relative_path in sorted(asset_paths):
        check_cancelled()
        path = paths.resolve(relative_path)
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while True:
                check_cancelled()
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
        provenance.append((relative_path, digest.hexdigest()))
    check_cancelled()
    fingerprint_payload: dict[str, object] = {"project": payload, "assets": provenance}
    ordering_identity = condition_ordering_identity(project)
    if ordering_identity is not None:
        fingerprint_payload["condition_ordering"] = ordering_identity
    randomization_identity = randomization_protocol_identity(project)
    if randomization_identity is not None:
        payload.pop("schema_version", None)
        fingerprint_payload["randomization"] = randomization_identity
    encoded = json.dumps(
        fingerprint_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest(), dict(provenance)
