"""Editable engine-neutral project schemas for FPVS Studio. These Pydantic models define
ProjectFile state, settings, conditions, validation reports, and related metadata that
feed compilation and preprocessing. They own persisted authoring truth, not compiled
RunSpec or SessionPlan artifacts and not runtime-only machine options."""

from __future__ import annotations

import random
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from math import isfinite
from typing import Annotated, Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StrictInt,
    StrictStr,
    field_validator,
    model_serializer,
    model_validator,
)

from fpvs_studio.core.brainproducts import BrainProductsAmplifier
from fpvs_studio.core.condition_modifiers import ConditionModifier, validate_condition_modifiers
from fpvs_studio.core.demographics import DemographicsQuestions, default_demographics_questions
from fpvs_studio.core.display_geometry import scaled_visual_angle_degrees
from fpvs_studio.core.enums import (
    ConditionTemplateSchemaVersion,
    DutyCycleMode,
    ExperimentCategory,
    ImageGeometryMode,
    InterConditionMode,
    PresentationUnit,
    ProjectSchemaVersion,
    StimulusModality,
    StimulusTransform,
    StimulusVariant,
    TextHeightMode,
    TriggerBackendKind,
    ValidationSeverity,
)
from fpvs_studio.core.participant_design import ParticipantStyle
from fpvs_studio.core.paths import validate_project_relative_path
from fpvs_studio.core.recording_hardware import (
    AcquisitionProfile,
    RecordingBackend,
    acquisition_profile_for_recording,
    inactive_ttl_fields,
    validate_electrode_montage,
)
from fpvs_studio.core.special_conditions import ExplicitDetection
from fpvs_studio.core.task_models import (
    TaskBinding,
    TaskModule,
    task_requires_text_alignment_schema,
)
from fpvs_studio.core.trigger_codes import (
    LOCKED_ODDBALL_TRIGGER_CODE,
    MarkerMode,
    validate_oddball_trigger_code_policy,
)

HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
NAMED_COLOR_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

SUPPORTED_VARIANTS = [
    StimulusVariant.ORIGINAL,
    StimulusVariant.GRAYSCALE,
    StimulusVariant.ROT180,
    StimulusVariant.PHASE_SCRAMBLED,
]
MAX_WORD_STIMULUS_CHARS = 64
DEFAULT_BACKGROUND_COLOR = "#000000"
DEFAULT_STIMULUS_WIDTH_DEGREES = 5.0
DEFAULT_SCREEN_WIDTH_CM = 52.0
DEFAULT_FIXATION_TARGET_COUNT_MIN = 8
DEFAULT_FIXATION_TARGET_COUNT_MAX = 13
DEFAULT_FIXATION_TARGET_DURATION_MS = 300
LEGACY_WORD_HEIGHT_TO_STIMULUS_WIDTH_RATIO = 0.25
DEFAULT_WORD_HEIGHT_DEGREES = scaled_visual_angle_degrees(
    degrees=DEFAULT_STIMULUS_WIDTH_DEGREES,
    scale=LEGACY_WORD_HEIGHT_TO_STIMULUS_WIDTH_RATIO,
)
RESERVED_RESPONSE_KEYS = frozenset({"escape"})
_MANUAL_REMOVED_ELECTRODE_SPLIT_RE = re.compile(r"[,;\r\n]+")

_BIDI_CONTROL_CODEPOINTS = {
    ord("\u061c"): None,  # Arabic Letter Mark
    ord("\u200e"): None,  # Left-to-Right Mark
    ord("\u200f"): None,  # Right-to-Left Mark
    ord("\u202a"): None,  # Left-to-Right Embedding
    ord("\u202b"): None,  # Right-to-Left Embedding
    ord("\u202c"): None,  # Pop Directional Formatting
    ord("\u202d"): None,  # Left-to-Right Override
    ord("\u202e"): None,  # Right-to-Left Override
    ord("\u2066"): None,  # Left-to-Right Isolate
    ord("\u2067"): None,  # Right-to-Left Isolate
    ord("\u2068"): None,  # First Strong Isolate
    ord("\u2069"): None,  # Pop Directional Isolate
}


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""

    return datetime.now(timezone.utc)


def default_session_seed() -> int:
    """Return a persisted default seed for reproducible session compilation."""

    return random.SystemRandom().randrange(2**31)


def validate_slug(value: str, *, field_name: str) -> str:
    """Validate a stable slug-like identifier."""

    if not SLUG_RE.fullmatch(value):
        raise ValueError(f"{field_name} must contain only lowercase letters, digits, and hyphens.")
    return value


def validate_color(value: str | tuple[int, int, int]) -> str | tuple[int, int, int]:
    """Validate a color value represented as a string or RGB triplet."""

    if isinstance(value, str):
        if HEX_COLOR_RE.fullmatch(value) or NAMED_COLOR_RE.fullmatch(value):
            return value
        raise ValueError("Color must be a named color or hex string like '#RRGGBB'.")
    if len(value) != 3:
        raise ValueError("RGB colors must contain exactly three channel values.")
    if any(channel < 0 or channel > 255 for channel in value):
        raise ValueError("RGB channel values must be between 0 and 255.")
    return value


def validate_response_key_name(value: str) -> str:
    """Validate a participant response key name against runtime control keys."""

    cleaned = value.strip().lower()
    if not cleaned:
        raise ValueError("response_key may not be blank.")
    if cleaned in RESERVED_RESPONSE_KEYS:
        raise ValueError(f"'{cleaned}' is reserved for abort and cannot be a response key.")
    return cleaned


def strip_bidi_controls(value: str) -> str:
    """Remove invisible bidirectional control characters from persisted text."""

    return value.translate(_BIDI_CONTROL_CODEPOINTS)


def normalize_manual_removed_electrodes(value: str | Iterable[str]) -> list[str]:
    """Return stable uppercase electrode labels from launch-time administrator input."""

    raw_values = [value] if isinstance(value, str) else value
    normalized: list[str] = []
    seen: set[str] = set()
    for raw_value in raw_values:
        if not isinstance(raw_value, str):
            raise ValueError("Manually removed electrode labels must be text values.")
        for candidate in _MANUAL_REMOVED_ELECTRODE_SPLIT_RE.split(raw_value):
            label = strip_bidi_controls(candidate).strip().upper()
            if label and label not in seen:
                normalized.append(label)
                seen.add(label)
    return normalized


class FPVSBaseModel(BaseModel):
    """Base model configuration for persisted FPVS Studio data."""

    model_config = ConfigDict(extra="forbid", validate_default=True)


class ImageResolution(FPVSBaseModel):
    """Shared image-resolution model."""

    width_px: int = Field(gt=0)
    height_px: int = Field(gt=0)

    def as_tuple(self) -> tuple[int, int]:
        """Return the resolution as a plain tuple."""

        return (self.width_px, self.height_px)


class ValidationIssue(FPVSBaseModel):
    """User-facing validation issue."""

    location: str
    message: str
    severity: ValidationSeverity = ValidationSeverity.ERROR


class ProjectValidationReport(FPVSBaseModel):
    """Aggregate validation result for a project model."""

    issues: list[ValidationIssue] = Field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        """Return whether the report contains any errors."""

        return not any(issue.severity == ValidationSeverity.ERROR for issue in self.issues)


class DisplayValidationReport(FPVSBaseModel):
    """Display refresh compatibility and realized frame timing."""

    refresh_hz: float = Field(gt=0)
    base_hz: float = Field(gt=0)
    duty_cycle_mode: DutyCycleMode | None = None
    frames_per_cycle_raw: float = Field(gt=0)
    frames_per_cycle: int | None = Field(default=None, ge=1)
    timing_is_exact: bool = True
    realized_base_hz: float | None = Field(default=None, gt=0)
    oddball_every_n: int | None = Field(default=None, ge=1)
    requested_oddball_hz: float | None = Field(default=None, gt=0)
    realized_oddball_hz: float | None = Field(default=None, gt=0)
    compatible: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ProjectMeta(FPVSBaseModel):
    """Top-level project metadata."""

    project_id: str
    name: str
    template_id: str
    description: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("project_id")
    @classmethod
    def validate_project_id(cls, value: str) -> str:
        return validate_slug(value, field_name="project_id")

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Project name may not be empty.")
        return value

    @field_validator("template_id")
    @classmethod
    def validate_template_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("template_id may not be empty.")
        return value


class DisplaySettings(FPVSBaseModel):
    """Editable display preferences."""

    fullscreen: bool = True
    background_color: str | tuple[int, int, int] = DEFAULT_BACKGROUND_COLOR
    monitor_name: str | None = None
    preferred_refresh_hz: float | None = Field(default=None, gt=0, strict=True, allow_inf_nan=False)
    # Kept as a compatibility mirror for 1.0 projects and config interchange.
    # ProjectSettings.presentation is authoritative for new presentation geometry.
    stimulus_width_degrees: float = Field(default=DEFAULT_STIMULUS_WIDTH_DEGREES, gt=0)
    viewing_distance_cm: float = Field(default=80.0, gt=0)
    screen_width_cm: float = Field(default=DEFAULT_SCREEN_WIDTH_CM, gt=0)
    screen_width_px: int = Field(default=1920, gt=0)
    screen_height_px: int = Field(default=1080, gt=0)
    use_current_screen_resolution: bool = False

    @field_validator("background_color")
    @classmethod
    def validate_background_color(
        cls, value: str | tuple[int, int, int]
    ) -> str | tuple[int, int, int]:
        return validate_color(value)


class TextHeightScheduleSettings(FPVSBaseModel):
    """Fixed or balanced-randomized word heights for one presentation role."""

    mode: TextHeightMode = TextHeightMode.FIXED
    unit: PresentationUnit = PresentationUnit.DEGREES
    values: list[float] = Field(default_factory=lambda: [DEFAULT_WORD_HEIGHT_DEGREES])
    # Internal migration metadata preserving the v1 renderer's intermediate pixel
    # rounding. It is intentionally not exposed as an authoring unit.
    legacy_stimulus_width_fraction: float | None = None

    @field_validator("values")
    @classmethod
    def validate_values(cls, value: list[float]) -> list[float]:
        if not value:
            raise ValueError("Text height values may not be empty.")
        normalized = [float(item) for item in value]
        if any(not isfinite(item) or item <= 0 for item in normalized):
            raise ValueError("Text height values must be finite and greater than zero.")
        if len(normalized) != len(set(normalized)):
            raise ValueError("Text height values must not contain duplicates.")
        return normalized

    @model_validator(mode="after")
    def validate_mode_count(self) -> TextHeightScheduleSettings:
        if self.mode == TextHeightMode.FIXED and len(self.values) != 1:
            raise ValueError("Fixed text height requires exactly one value.")
        if self.mode == TextHeightMode.BALANCED_RANDOMIZED and len(self.values) < 2:
            raise ValueError("Balanced-randomized text height requires at least two values.")
        if self.legacy_stimulus_width_fraction is not None:
            if (
                not isfinite(self.legacy_stimulus_width_fraction)
                or self.legacy_stimulus_width_fraction <= 0
            ):
                raise ValueError(
                    "Legacy stimulus-width text-height fraction must be finite and greater "
                    "than zero."
                )
            if self.mode != TextHeightMode.FIXED or self.unit != PresentationUnit.DEGREES:
                raise ValueError(
                    "Legacy stimulus-width text-height compatibility requires fixed degree "
                    "settings."
                )
        return self


class TextPositionSettings(FPVSBaseModel):
    """Text center position in visual degrees or active-window-height fractions."""

    unit: PresentationUnit = PresentationUnit.DEGREES
    x: float = 0.0
    y: float = 0.0

    @field_validator("x", "y")
    @classmethod
    def validate_coordinate(cls, value: float) -> float:
        normalized = float(value)
        if not isfinite(normalized):
            raise ValueError("Text position values must be finite.")
        return normalized


class ImageGeometrySettings(FPVSBaseModel):
    """Authored image fit policy and visual-angle box dimensions."""

    mode: ImageGeometryMode = ImageGeometryMode.NATURAL_ASPECT
    width_degrees: float | None = DEFAULT_STIMULUS_WIDTH_DEGREES
    height_degrees: float | None = None

    @model_validator(mode="before")
    @classmethod
    def preserve_height_only_natural_aspect(cls, value: Any) -> Any:
        # Project/config serializers omit None fields. A saved height-only rule
        # must not gain the default width when its omitted width is loaded again.
        if (
            isinstance(value, Mapping)
            and value.get("mode", ImageGeometryMode.NATURAL_ASPECT)
            == ImageGeometryMode.NATURAL_ASPECT
            and "width_degrees" not in value
            and value.get("height_degrees") is not None
        ):
            return {**value, "width_degrees": None}
        return value

    @field_validator("width_degrees", "height_degrees")
    @classmethod
    def validate_dimension(cls, value: float | None) -> float | None:
        if value is None:
            return None
        normalized = float(value)
        if not isfinite(normalized) or normalized <= 0:
            raise ValueError("Image geometry dimensions must be finite and greater than zero.")
        return normalized

    @model_validator(mode="after")
    def validate_mode_dimensions(self) -> ImageGeometrySettings:
        has_width = self.width_degrees is not None
        has_height = self.height_degrees is not None
        if self.mode == ImageGeometryMode.NATURAL_ASPECT:
            if has_width == has_height:
                raise ValueError("Natural-aspect geometry requires exactly one authored dimension.")
            return self
        if not has_width or not has_height:
            raise ValueError(
                f"{self.mode.value} geometry requires both width_degrees and height_degrees."
            )
        return self


def validate_presentation_text_color(value: str) -> str:
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError("Presentation text color must be an opaque hex value like '#FFFFFF'.")
    return value.upper()


class StimulusPresentationDefaults(FPVSBaseModel):
    """Fully specified project-level presentation defaults."""

    transform: StimulusTransform = StimulusTransform.NONE
    image_geometry: ImageGeometrySettings = Field(default_factory=ImageGeometrySettings)
    text_height: TextHeightScheduleSettings = Field(default_factory=TextHeightScheduleSettings)
    text_color: str = "#FFFFFF"
    text_position: TextPositionSettings = Field(default_factory=TextPositionSettings)

    @field_validator("text_color")
    @classmethod
    def validate_text_color(cls, value: str) -> str:
        return validate_presentation_text_color(value)


class StimulusPresentationOverride(FPVSBaseModel):
    """Atomic presentation groups optionally overriding inherited settings."""

    transform: StimulusTransform | None = None
    image_geometry: ImageGeometrySettings | None = None
    text_height: TextHeightScheduleSettings | None = None
    text_color: str | None = None
    text_position: TextPositionSettings | None = None

    @field_validator("text_color")
    @classmethod
    def validate_text_color(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_presentation_text_color(value)


class ProjectPresentationSettings(FPVSBaseModel):
    """Project presentation defaults plus the fixation-only condition lead-in."""

    pre_stream_fixation_seconds: float = Field(default=2.0, ge=0, strict=True)
    defaults: StimulusPresentationDefaults = Field(default_factory=StimulusPresentationDefaults)

    @field_validator("pre_stream_fixation_seconds")
    @classmethod
    def validate_lead_in(cls, value: float) -> float:
        normalized = float(value)
        if not isfinite(normalized):
            raise ValueError("Pre-stream fixation duration must be finite.")
        return normalized


class _GaussianField(FPVSBaseModel):
    model_config = ConfigDict(frozen=True)
    algorithm: Literal["gaussian_v1"] = "gaussian_v1"


class _SampledGray(_GaussianField):
    mean: StrictInt = Field(default=128, ge=0, le=255)
    standard_deviation: StrictInt = Field(default=40, ge=1, le=128)
    seed: StrictInt = Field(default=77, ge=0, lt=2**31)


class GaussianNoise(_SampledGray):
    """One fixed field of normally distributed gray values."""

    kind: Literal["noise"] = "noise"
    grain_px: StrictInt = Field(default=4, ge=1, le=64)


class GaussianGradient(_GaussianField):
    """White at the center with a circular falloff toward black."""

    kind: Literal["gradient"] = "gradient"
    sigma_percent: StrictInt = Field(default=20, ge=1, le=100)


class GaussianGray(_SampledGray):
    """One normally distributed uniform gray level per image cycle."""

    kind: Literal["varying_gray"] = "varying_gray"


GaussianBackground = Annotated[
    GaussianNoise | GaussianGradient | GaussianGray, Field(discriminator="kind"),
]


class _ImageAperture(FPVSBaseModel):
    """Distances are percentages of the shorter rendered image dimension."""

    model_config = ConfigDict(frozen=True)
    algorithm: Literal["aperture_v1"] = "aperture_v1"


class GaussianAperture(_ImageAperture):
    """Contrast tapers from the image center."""

    kind: Literal["gaussian"] = "gaussian"
    sigma_percent: StrictInt = Field(default=17, ge=1, le=50)


class SoftEdgeAperture(_ImageAperture):
    """Full contrast through the specified radius, then a Gaussian taper."""

    kind: Literal["soft_edge"] = "soft_edge"
    inner_radius_percent: StrictInt = Field(default=22, ge=1, le=49)
    sigma_percent: StrictInt = Field(default=9, ge=1, le=50)


ImageAperture = Annotated[GaussianAperture | SoftEdgeAperture, Field(discriminator="kind")]


class ConditionPresentationSettings(FPVSBaseModel):
    """Condition-wide and role-specific presentation overrides."""

    common: StimulusPresentationOverride = Field(default_factory=StimulusPresentationOverride)
    base: StimulusPresentationOverride = Field(default_factory=StimulusPresentationOverride)
    oddball: StimulusPresentationOverride = Field(default_factory=StimulusPresentationOverride)
    pre_stream_fixation_seconds: float | None = Field(default=None, ge=0, strict=True)
    aperture: ImageAperture | None = None
    gaussian_background: GaussianBackground | None = None

    @model_validator(mode="after")
    def validate_aperture(self) -> ConditionPresentationSettings:
        if self.aperture and self.gaussian_background:
            raise ValueError("Remove the saved Gaussian background before applying an aperture.")
        return self

    @model_serializer(mode="wrap")
    def serialize_settings(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if self.aperture is None:
            data.pop("aperture", None)
        if self.gaussian_background is None:
            data.pop("gaussian_background", None)
        return data

    @field_validator("pre_stream_fixation_seconds")
    @classmethod
    def validate_lead_in(cls, value: float | None) -> float | None:
        if value is None:
            return None
        normalized = float(value)
        if not isfinite(normalized):
            raise ValueError("Pre-stream fixation duration must be finite.")
        return normalized


class ProtocolSettings(FPVSBaseModel):
    """Project-wide editable FPVS presentation cadence."""

    base_hz: float = Field(default=6.0, gt=0, strict=True, allow_inf_nan=False)
    oddball_every_n: StrictInt = Field(default=5, ge=1)

    @property
    def oddball_hz(self) -> float:
        """Return the oddball rate derived from the integer stimulus cadence."""

        return self.base_hz / self.oddball_every_n


class FixationTargetOnsetWindow(FPVSBaseModel):
    """Inclusive single-target onset window measured backward from stream offset."""

    earliest_seconds_before_end: float = Field(gt=0)
    latest_seconds_before_end: float = Field(ge=0)

    @model_validator(mode="after")
    def validate_window(self) -> FixationTargetOnsetWindow:
        if not all(isfinite(value) for value in (
            self.earliest_seconds_before_end, self.latest_seconds_before_end,
        )):
            raise ValueError("Fixation target onset window values must be finite.")
        if self.earliest_seconds_before_end < self.latest_seconds_before_end:
            raise ValueError(
                "Fixation target onset window earliest time must be at least "
                "the latest time before the end."
            )
        return self


class TutorialCross(FPVSBaseModel):
    default_color: str
    target_color: str
    cross_size_px: StrictInt = Field(gt=0)
    line_width_px: StrictInt = Field(gt=0)

    @model_validator(mode="after")
    def validate_cross(self) -> TutorialCross:
        validate_color(self.default_color)
        validate_color(self.target_color)
        if self.default_color.casefold() == self.target_color.casefold():
            raise ValueError("Choose two different tutorial colors.")
        return self


class TutorialSettings(FPVSBaseModel):
    """Optional practice-only overrides. Absent cross follows the experiment."""

    instructions: str = Field(default="", max_length=600)
    rounds: StrictInt = Field(default=1, ge=1, le=10)
    allow_repeat: bool = False
    cross: TutorialCross | None = None
    use_condition_images: bool = False

    @model_serializer(mode="wrap")
    def serialize_practice_options(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if not self.use_condition_images:
            data.pop("use_condition_images", None)
        return data

    def summary(self, *, include_cross: bool = True) -> str:
        parts = [f"{self.rounds} rounds" if self.rounds > 1 else "1 round"]
        if self.allow_repeat:
            parts.append("repeat with R")
        if self.use_condition_images:
            parts.append("condition images")
        if self.cross and include_cross:
            parts.append(f"custom cross {self.cross.cross_size_px} px")
        if self.instructions:
            parts.append("custom instructions")
        return " · ".join(parts)


FixationRegion = Literal["left", "right", "top", "bottom", "both", "border"]


class FixationCue(FPVSBaseModel):
    """Physical change and expected behavior, frozen together for replay and scoring."""

    region: FixationRegion
    role: Literal["target", "distractor"]


class PeripheralFixation(FPVSBaseModel):
    """Paired bars or a continuous border. Thickness is in display pixels."""

    layout: Literal["vertical_bars", "horizontal_bars", "border"]
    rule: Literal["both", "single", "any"] = "any"
    target_percent: StrictInt = Field(default=50, ge=1, le=99)
    thickness_px: StrictInt = Field(default=20, ge=1, le=200)

    @model_validator(mode="after")
    def validate_rule(self) -> PeripheralFixation:
        if self.layout == "border" and self.rule != "any":
            raise ValueError("The entire border changes together.")
        return self

    @property
    def sides(self) -> tuple[FixationRegion, ...]:
        if self.layout == "border":
            return ()
        return ("left", "right") if self.layout == "vertical_bars" else ("top", "bottom")

    def cue_for(self, region: FixationRegion) -> FixationCue:
        if region not in (*self.sides, "both" if self.sides else "border"):
            raise ValueError("The fixation change does not match the selected layout.")
        required_rule = "both" if region == "both" else "single"
        target = self.rule in ("any", required_rule)
        return FixationCue(region=region, role="target" if target else "distractor")

    def target_count(self, changes: int) -> int:
        """Round halves up. Keep both roles when possible, favor a lone target."""
        if self.rule == "any" or changes < 2:
            return changes
        return max(1, min(changes - 1, (changes * self.target_percent + 50) // 100))


class FixationTaskSettings(FPVSBaseModel):
    """Project-level fixation color-change task settings."""

    peripheral: PeripheralFixation | None = None
    show_cross: bool = True
    enabled: bool = True
    accuracy_task_enabled: bool = True
    participant_tutorial_enabled: bool = True
    tutorial: TutorialSettings | None = None
    changes_per_sequence: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices("changes_per_sequence", "color_changes_per_condition"),
    )
    target_count_mode: Literal["fixed", "randomized"] = "fixed"
    target_count_min: int = Field(default=DEFAULT_FIXATION_TARGET_COUNT_MIN, ge=0)
    target_count_max: int = Field(default=DEFAULT_FIXATION_TARGET_COUNT_MAX, ge=0)
    no_immediate_repeat_count: bool = True
    target_onset_window: FixationTargetOnsetWindow | None = None
    base_color: str | tuple[int, int, int] = "#0000FF"
    target_color: str | tuple[int, int, int] = "#FF0000"
    target_duration_ms: int = Field(default=DEFAULT_FIXATION_TARGET_DURATION_MS, ge=0)
    min_gap_ms: int = Field(default=1500, ge=0)
    max_gap_ms: int = Field(default=3000, ge=0)
    response_key: str = "space"
    response_window_seconds: float = Field(default=1.0, gt=0, strict=True, allow_inf_nan=False)
    response_keys: list[str] = Field(default_factory=lambda: ["space"])
    cross_size_px: int = Field(default=27, gt=0)
    line_width_px: int = Field(default=2, gt=0)

    @model_serializer(mode="wrap")
    def serialize_settings(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if self.tutorial is None:
            data.pop("tutorial", None)
        if self.peripheral is None:
            data.pop("peripheral", None)
        if self.target_onset_window is None:
            # Preserve existing persisted settings and protocol fingerprints when unused.
            data.pop("target_onset_window", None)
        return data

    @property
    def color_changes_per_condition(self) -> int:
        """Return the fixed color-change count per condition (legacy key compatible)."""

        return self.changes_per_sequence

    @field_validator("base_color", "target_color")
    @classmethod
    def validate_fixation_colors(
        cls, value: str | tuple[int, int, int]
    ) -> str | tuple[int, int, int]:
        return validate_color(value)

    @field_validator("response_keys")
    @classmethod
    def validate_response_keys(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("At least one response key must be provided.")
        cleaned = [validate_response_key_name(item) for item in value if item.strip()]
        if not cleaned:
            raise ValueError("Response key values may not be blank.")
        return cleaned

    @field_validator("response_key")
    @classmethod
    def validate_response_key(cls, value: str) -> str:
        return validate_response_key_name(value)

    @model_validator(mode="after")
    def validate_ranges(self) -> FixationTaskSettings:
        if not self.show_cross and (
            self.enabled or self.accuracy_task_enabled or self.participant_tutorial_enabled
        ):
            raise ValueError(
                "Hidden fixation crosses cannot have color changes, responses or tutorials."
            )
        if self.enabled and self.target_duration_ms <= 0:
            raise ValueError("Fixation target duration must be greater than 0 ms when enabled.")
        if self.accuracy_task_enabled and not self.enabled:
            raise ValueError(
                "Fixation task must be enabled when the fixation accuracy task is enabled."
            )
        if self.target_onset_window is not None and (
            not self.show_cross
            or not self.enabled
            or self.target_count_mode != "fixed"
            or self.changes_per_sequence != 1
        ):
            raise ValueError(
                "A fixation target onset window requires an enabled, visible cross "
                "with exactly one fixed color change per condition."
            )
        if self.target_count_mode == "randomized":
            if self.target_count_min > self.target_count_max:
                raise ValueError(
                    "Fixation target_count_min must be less than or equal to target_count_max."
                )
            if self.no_immediate_repeat_count and self.target_count_min == self.target_count_max:
                raise ValueError(
                    "Randomized color changes per condition (target counts) require "
                    "min/max to differ when no immediate repeat is enabled."
                )
        if self.response_key not in self.response_keys:
            self.response_keys = [self.response_key, *self.response_keys]
        return self


class ConditionDefaults(FPVSBaseModel):
    """Project-level default values applied to new or standardized conditions."""

    duty_cycle_mode: DutyCycleMode = DutyCycleMode.CONTINUOUS
    sequence_count: StrictInt = Field(default=1, ge=1)
    oddball_cycle_repeats_per_sequence: StrictInt = Field(default=146, ge=1)
    stream_duration_seconds: float | None = Field(
        default=None, gt=0, strict=True, allow_inf_nan=False,
    )
    presentation_count: StrictInt | None = Field(default=None, gt=0)
    target_repeats_per_image: int = Field(default=7, ge=1)

    @model_serializer(mode="wrap")
    def serialize_optional_duration(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.stream_duration_seconds is None:
            payload.pop("stream_duration_seconds", None)
        if self.presentation_count is None:
            payload.pop("presentation_count", None)
        return payload


class TriggerSettings(FPVSBaseModel):
    """Project-level trigger backend configuration."""

    backend: TriggerBackendKind = TriggerBackendKind.SERIAL
    enabled: bool = True
    serial_port: str | None = "COM3"
    baudrate: int = Field(default=115200, gt=0)
    oddball_trigger_code: StrictInt = Field(default=LOCKED_ODDBALL_TRIGGER_CODE, ge=1, le=255)
    allow_nonstandard_oddball_trigger_code: bool = False
    marker_mode: MarkerMode = "standard"
    fixation_lead_in_code: StrictInt | None = Field(default=None, ge=1, le=255)
    pulse_width_ms: int = Field(default=10, ge=0)
    reset_code: StrictInt | None = Field(default=None, ge=0, le=0)
    reset_delay_ms: int = Field(default=5, ge=0)

    @model_serializer(mode="wrap")
    def serialize_marker_mode(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.marker_mode == "standard":
            payload.pop("marker_mode", None)
        if self.fixation_lead_in_code is None:
            payload.pop("fixation_lead_in_code", None)
        return payload

    @model_validator(mode="after")
    def validate_locked_oddball_trigger_code(self) -> TriggerSettings:
        validate_oddball_trigger_code_policy(
            self.oddball_trigger_code,
            allow_nonstandard=self.allow_nonstandard_oddball_trigger_code,
        )
        return self


class RandomizationSeeds(FPVSBaseModel):
    """Resolved session roots, including an optional independent detection draw."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    condition_order_seed: StrictInt = Field(ge=0, lt=2**31)
    stimulus_seed: StrictInt = Field(ge=0, lt=2**31)
    fixation_seed: StrictInt = Field(ge=0, lt=2**31)
    detection_seed: StrictInt | None = Field(default=None, ge=0, lt=2**31)

    @model_serializer(mode="wrap")
    def serialize_seeds(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.detection_seed is None:
            payload.pop("detection_seed", None)
        return payload


RandomizationAlgorithmVersion = Annotated[StrictInt, Field(ge=1, le=1)]


class RandomizationModes(FPVSBaseModel):
    """Participant reuse choices for the three independent schedule domains."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    condition_order: Literal["fixed", "new"]
    stimulus: Literal["fixed", "new", "sequential"]
    fixation: Literal["fixed", "new"]

    @property
    def aggregate(self) -> Literal["fixed", "new"]:
        return "new" if "new" in (self.condition_order, self.stimulus, self.fixation) else "fixed"


class SessionSettings(FPVSBaseModel):
    """Project-level session flow settings."""

    block_count: int = Field(default=2, ge=1)
    session_seed: int = Field(default_factory=default_session_seed, ge=0)
    randomization_mode: Literal["fixed", "new"] | None = None
    randomization_modes: RandomizationModes | None = None
    stimulus_seed: StrictInt | None = Field(default=None, ge=0, lt=2**31)
    fixation_seed: StrictInt | None = Field(default=None, ge=0, lt=2**31)
    saved_condition_order: list[StrictStr] | None = Field(default=None, min_length=1)
    condition_ordering: Literal["randomized_blocks"] | None = None
    randomize_conditions_per_block: bool = True
    randomize_across_blocks: bool = False
    inter_condition_mode: InterConditionMode = InterConditionMode.MANUAL_CONTINUE
    inter_condition_break_seconds: float = Field(default=0.0, ge=0)
    continue_key: str = "space"
    show_condition_title_on_screen: bool = False

    @model_serializer(mode="wrap")
    def serialize_optional_randomization(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        for name in (
            "randomization_mode", "randomization_modes", "stimulus_seed", "fixation_seed",
            "saved_condition_order", "condition_ordering",
        ):
            if getattr(self, name) is None:
                payload.pop(name, None)
        return payload

    @model_validator(mode="before")
    @classmethod
    def validate_explicit_order_seed(cls, value: object) -> object:
        if isinstance(value, dict) and value.get("randomization_mode") is not None:
            if "session_seed" not in value:
                raise ValueError("Randomization mode requires a condition-order seed.")
            seed = value["session_seed"]
            if type(seed) is not int or not 0 <= seed < 2**31:
                raise ValueError("Condition-order seed must be an integer from 0 to 2147483647.")
        return value

    @model_validator(mode="after")
    def validate_randomization_fields(self) -> SessionSettings:
        if self.randomization_modes is not None and (
            self.randomization_mode != self.randomization_modes.aggregate
        ):
            raise ValueError("Per-category randomization must match the overall policy.")
        if self.randomization_mode is None:
            if self.stimulus_seed is not None or self.fixation_seed is not None:
                raise ValueError("Independent seeds require a fixed or new randomization mode.")
        elif self.stimulus_seed is None or self.fixation_seed is None:
            raise ValueError("Randomization mode requires stimulus and fixation seeds.")
        elif not 0 <= self.session_seed < 2**31:
            raise ValueError("Condition-order seed must be an integer from 0 to 2147483647.")
        return self

    @field_validator("saved_condition_order")
    @classmethod
    def validate_saved_order_ids(cls, value: list[str] | None) -> list[str] | None:
        if value is not None:
            for condition_id in value:
                validate_slug(condition_id, field_name="saved condition id")
        return value

    @field_validator("continue_key")
    @classmethod
    def validate_continue_key(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("continue_key may not be blank.")
        return cleaned


class ProjectRecordingSettings(FPVSBaseModel):
    """Saved recording-device choice, separate from compiled timing contracts."""

    recording_backend: RecordingBackend = "serial"
    unicorn_udp_port: StrictInt = Field(default=1000, ge=1, le=65535)
    brainproducts_serial_port: StrictStr = "COM3"
    brainproducts_parallel_address: StrictInt | None = Field(default=None, ge=1, le=65535)
    egi_parallel_address: StrictInt | None = Field(default=None, ge=1, le=65535)
    egi_pulse_width_ms: StrictInt | None = Field(default=None, ge=1, le=1000)
    ant_parallel_address: StrictInt | None = Field(default=None, ge=1, le=65535)
    ant_pulse_width_ms: StrictInt | None = Field(default=None, ge=1, le=1000)
    ant_sampling_rate_hz: StrictInt | None = Field(default=None, ge=1, le=16384)
    brainproducts_pulse_width_ms: StrictInt = Field(default=10, ge=1, le=1000)
    brainproducts_amplifier: BrainProductsAmplifier | None = None
    brainproducts_sampling_rate_hz: StrictInt | None = Field(default=None, ge=1)
    acquisition_profile: AcquisitionProfile | None = None
    electrode_montage: StrictStr | None = None

    @model_serializer(mode="wrap")
    def serialize_recording(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.electrode_montage is None:
            payload.pop("electrode_montage", None)
        for key in inactive_ttl_fields(self.recording_backend):
            if payload.get(key) is None:
                payload.pop(key, None)
        return payload

    @field_validator("brainproducts_serial_port")
    @classmethod
    def validate_brainproducts_serial_port(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Brain Products TriggerBox serial port may not be blank.")
        return cleaned

    @model_validator(mode="after")
    def resolve_hardware_declaration(self) -> ProjectRecordingSettings:
        validate_electrode_montage(self.recording_backend, self.electrode_montage)
        if self.recording_backend == "brainproducts_parallel":
            if self.brainproducts_amplifier not in (None, "actichamp"):
                raise ValueError("Parallel-port output supports actiCHamp / actiCHamp Plus only.")
            self.brainproducts_amplifier = "actichamp"
        declared = acquisition_profile_for_recording(self.recording_backend)
        if self.acquisition_profile is None:
            self.acquisition_profile = declared
        elif self.acquisition_profile != declared:
            raise ValueError("Acquisition profile does not match the selected recording hardware.")
        return self


class ProjectSettings(FPVSBaseModel):
    """Editable project-level settings."""

    allow_repeated_participant_sessions: bool = False
    recording: ProjectRecordingSettings | None = None
    condition_profile_id: str | None = None
    condition_defaults: ConditionDefaults = Field(default_factory=ConditionDefaults)
    display: DisplaySettings = Field(default_factory=DisplaySettings)
    presentation: ProjectPresentationSettings = Field(default_factory=ProjectPresentationSettings)
    protocol: ProtocolSettings = Field(default_factory=ProtocolSettings)
    fixation_task: FixationTaskSettings = Field(default_factory=FixationTaskSettings)
    triggers: TriggerSettings = Field(default_factory=TriggerSettings)
    session: SessionSettings = Field(default_factory=SessionSettings)
    supported_variants: list[StimulusVariant] = Field(
        default_factory=lambda: list(SUPPORTED_VARIANTS)
    )

    @field_validator("condition_profile_id")
    @classmethod
    def validate_condition_profile_id(cls, value: str | None) -> str | None:
        if value is None:
            return value
        cleaned = value.strip()
        if not cleaned:
            return None
        return validate_slug(cleaned, field_name="condition_profile_id")


class StimulusSet(FPVSBaseModel):
    """Imported stimulus-set metadata stored in the project file."""

    set_id: str
    name: str
    modality: StimulusModality = StimulusModality.IMAGE
    source_dir: str | None = None
    resolution: ImageResolution | None = None
    image_count: int = Field(default=0, ge=0)
    available_variants: list[StimulusVariant] = Field(
        default_factory=lambda: [StimulusVariant.ORIGINAL]
    )
    manifest_tag: str | None = None
    words: list[str] = Field(default_factory=list)

    @field_validator("set_id")
    @classmethod
    def validate_set_id(cls, value: str) -> str:
        return validate_slug(value, field_name="set_id")

    @field_validator("name")
    @classmethod
    def validate_set_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Stimulus set name may not be empty.")
        return value

    @property
    def word_count(self) -> int:
        """Return the number of authored word stimuli."""

        return len(self.words)

    @field_validator("source_dir")
    @classmethod
    def validate_source_dir(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_project_relative_path(value)

    @field_validator("words")
    @classmethod
    def validate_words(cls, value: list[str]) -> list[str]:
        cleaned_words: list[str] = []
        for word in value:
            cleaned = strip_bidi_controls(word.strip())
            if not cleaned:
                raise ValueError("Word stimuli may not contain blank entries.")
            if len(cleaned) > MAX_WORD_STIMULUS_CHARS:
                raise ValueError(
                    f"Word stimuli may not exceed {MAX_WORD_STIMULUS_CHARS} characters."
                )
            cleaned_words.append(cleaned)
        return cleaned_words

    @model_validator(mode="after")
    def validate_modality_payload(self) -> StimulusSet:
        if self.modality == StimulusModality.IMAGE:
            if self.source_dir is None:
                raise ValueError("Image stimulus sets require source_dir.")
            if self.words:
                raise ValueError("Image stimulus sets may not store word stimuli.")
            return self
        if self.modality == StimulusModality.WORD:
            if self.source_dir is not None:
                raise ValueError("Word stimulus sets must persist source_dir=None.")
            if self.image_count != 0:
                raise ValueError("Word stimulus sets may not store image_count.")
            if self.resolution is not None:
                raise ValueError("Word stimulus sets may not store image resolution.")
            if self.available_variants != [StimulusVariant.ORIGINAL]:
                raise ValueError("Word stimulus sets may not store image variants.")
            return self
        raise ValueError(f"Unsupported stimulus modality '{self.modality}'.")


class AttentionalBlinkSettings(FPVSBaseModel):
    """Within-slot target pair with an image or blank ISI."""

    layout: Literal["within_slot"] = "within_slot"
    t1_duration_ms: float = Field(default=50.0, gt=0, allow_inf_nan=False)
    isi_ms: float = Field(default=50.0, gt=0, allow_inf_nan=False)
    isi_mode: Literal["image", "blank"] = "image"
    t2_trigger_code: StrictInt = Field(default=56, ge=1, le=255)


class AttentionalBlinkStreamSettings(FPVSBaseModel):
    """Independent letter targets in a continuous digit stream."""

    layout: Literal["letter_stream"] = "letter_stream"
    soa_ms: float = Field(default=300.0, gt=0, allow_inf_nan=False)
    t2_slot_index: int = Field(default=15, ge=1)
    target_count: int = Field(default=1, ge=1, le=1000)
    target_interval_slots: int | None = Field(default=None, ge=1, le=1000)
    omit_first_t2: bool = False
    t1_color: str = "#FF0000"
    t2_color: str = "#FFFFFF"
    t2_trigger_code: StrictInt = Field(default=56, ge=1, le=255)
    distractor_trigger_code: StrictInt | None = Field(default=None, ge=1, le=255)

    @model_serializer(mode="wrap")
    def serialize_optional_repetition(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if (self.target_count == 1 and self.target_interval_slots is None
                and not self.omit_first_t2):
            for name in ("target_count", "target_interval_slots", "omit_first_t2"):
                payload.pop(name, None)
        if self.distractor_trigger_code is None:
            payload.pop("distractor_trigger_code", None)
        return payload

    @field_validator("t1_color", "t2_color")
    @classmethod
    def validate_target_color(cls, value: str) -> str:
        return validate_presentation_text_color(value)


def with_legacy_isi_source(value: object) -> object:
    """Keep the Base set as the ISI source in legacy within-slot payloads."""
    if isinstance(value, dict) and "isi_stimulus_set_id" not in value:
        settings = value.get("attentional_blink")
        if (isinstance(settings, dict) and "isi_mode" not in settings
                and settings.get("layout", "within_slot") == "within_slot"):
            return {**value, "isi_stimulus_set_id": value.get("base_stimulus_set_id")}
    return value


class Condition(FPVSBaseModel):
    """Editable condition definition."""

    condition_id: str
    name: str
    instructions: str = ""
    base_stimulus_set_id: str
    oddball_stimulus_set_id: str
    t2_stimulus_set_id: str | None = None
    isi_stimulus_set_id: str | None = None
    attentional_blink: AttentionalBlinkSettings | AttentionalBlinkStreamSettings | None = None
    stimulus_variant: StimulusVariant = StimulusVariant.ORIGINAL
    sequence_count: StrictInt = Field(gt=0)
    oddball_cycle_repeats_per_sequence: StrictInt = Field(default=146, ge=1)
    base_hz: float | None = Field(default=None, gt=0, strict=True, allow_inf_nan=False)
    stream_duration_seconds: float | None = Field(
        default=None, gt=0, strict=True, allow_inf_nan=False,
    )
    presentation_count: StrictInt | None = Field(default=None, gt=0)
    trigger_code: StrictInt = Field(default=1, ge=1, le=255)
    base_trigger_code: StrictInt | None = Field(default=None, ge=1, le=255)
    duty_cycle_mode: DutyCycleMode = DutyCycleMode.CONTINUOUS
    order_index: int = Field(default=0, ge=0)
    presentation: ConditionPresentationSettings = Field(
        default_factory=ConditionPresentationSettings
    )
    pre_task_bindings: list[TaskBinding] = Field(default_factory=list)
    post_task_bindings: list[TaskBinding] = Field(default_factory=list)
    masking_catch: bool = False
    special_condition: ExplicitDetection | None = None

    @model_serializer(mode="wrap")
    def serialize_optional_masking_catch(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.special_condition is None:
            payload.pop("special_condition", None)
        if self.base_trigger_code is None:
            payload.pop("base_trigger_code", None)
        if not self.masking_catch:
            payload.pop("masking_catch", None)
        if self.base_hz is None:
            payload.pop("base_hz", None)
        if self.stream_duration_seconds is None:
            payload.pop("stream_duration_seconds", None)
        if self.presentation_count is None:
            payload.pop("presentation_count", None)
        return payload

    @field_validator("condition_id")
    @classmethod
    def validate_condition_id(cls, value: str) -> str:
        return validate_slug(value, field_name="condition_id")

    @field_validator("name")
    @classmethod
    def validate_condition_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Condition name may not be empty.")
        return value

    @field_validator("instructions")
    @classmethod
    def sanitize_instructions(cls, value: str) -> str:
        return strip_bidi_controls(value)

    @field_validator("base_stimulus_set_id", "oddball_stimulus_set_id")
    @classmethod
    def validate_set_reference(cls, value: str) -> str:
        return validate_slug(value, field_name="stimulus set reference")

    @model_validator(mode="before")
    @classmethod
    def preserve_legacy_isi_source(cls, value: object) -> object:
        return with_legacy_isi_source(value)

    @field_validator("t2_stimulus_set_id", "isi_stimulus_set_id")
    @classmethod
    def validate_t2_set_reference(cls, value: str | None) -> str | None:
        return (
            validate_slug(value, field_name="T2 stimulus set reference")
            if value is not None else None
        )

    @model_validator(mode="after")
    def validate_unique_task_bindings(self) -> Condition:
        if self.special_condition is not None and (
            self.attentional_blink is not None or self.masking_catch
            or self.stream_duration_seconds is not None
        ):
            raise ValueError("Explicit detection uses its own image trials.")
        if ((self.base_hz is not None or self.stream_duration_seconds is not None)
                and self.attentional_blink is not None):
            raise ValueError("Condition timing overrides are unavailable for Attentional-Blink.")
        if self.presentation_count is not None and self.attentional_blink is not None:
            raise ValueError(
                "Per-condition presentation counts are unavailable for Attentional-Blink."
            )
        for label, bindings in (
            ("pre", self.pre_task_bindings),
            ("post", self.post_task_bindings),
        ):
            task_ids = [binding.task_id for binding in bindings]
            if len(task_ids) != len(set(task_ids)):
                raise ValueError(f"Condition {label}-task bindings must be unique.")
        if any(binding.replaces_condition_start_gate for binding in self.post_task_bindings):
            raise ValueError(
                "Only a pre-condition task binding may replace the standard start gate."
            )
        if sum(
            binding.replaces_condition_start_gate for binding in self.pre_task_bindings
        ) > 1:
            raise ValueError(
                "At most one pre-condition task binding may replace the standard start gate."
            )
        return self


def with_inferred_experiment_category(value: object) -> object:
    """Classify legacy project/config payloads without rewriting their conditions."""

    if not isinstance(value, Mapping) or "experiment_category" in value:
        return value
    category = ExperimentCategory.FPVS_ODDBALL
    conditions = value.get("conditions", [])
    if isinstance(conditions, (list, tuple)):
        for condition in conditions:
            timing = (
                condition.get("attentional_blink")
                if isinstance(condition, Mapping)
                else getattr(condition, "attentional_blink", None)
            )
            if timing is not None:
                category = ExperimentCategory.ATTENTIONAL_BLINK
                break
    return {**value, "experiment_category": category}


class ProjectFile(FPVSBaseModel):
    """Canonical editable project file."""

    schema_version: ProjectSchemaVersion = ProjectSchemaVersion.V1_4
    experiment_category: ExperimentCategory = Field(
        default=ExperimentCategory.FPVS_ODDBALL, frozen=True
    )
    meta: ProjectMeta
    settings: ProjectSettings = Field(default_factory=ProjectSettings)
    stimulus_sets: list[StimulusSet] = Field(default_factory=list)
    conditions: list[Condition] = Field(default_factory=list)
    task_modules: list[TaskModule] = Field(default_factory=list)
    condition_modifiers: list[ConditionModifier] = Field(default_factory=list)
    manual_removed_electrodes: dict[str, list[str]] = Field(default_factory=dict)
    demographics_questions: DemographicsQuestions = Field(
        default_factory=default_demographics_questions,
    )
    participant_style: ParticipantStyle | None = None

    @model_serializer(mode="wrap")
    def serialize_optional_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.participant_style is None:
            payload.pop("participant_style", None)
        if self.demographics_questions == default_demographics_questions():
            payload.pop("demographics_questions", None)
        return payload

    @model_validator(mode="before")
    @classmethod
    def infer_legacy_category(cls, value: object) -> object:
        return with_inferred_experiment_category(value)

    @field_validator("manual_removed_electrodes", mode="before")
    @classmethod
    def normalize_manual_removed_electrode_map(
        cls,
        value: object,
    ) -> dict[str, list[str]]:
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ValueError("manual_removed_electrodes must be a participant map.")

        normalized: dict[str, list[str]] = {}
        for participant_number, electrodes in value.items():
            if not isinstance(participant_number, str):
                raise ValueError("Manual electrode participant numbers must be text values.")
            participant_number = participant_number.strip()
            if not participant_number or not participant_number.isdigit():
                raise ValueError("Manual electrode participant numbers must contain digits only.")
            if participant_number in normalized:
                raise ValueError(
                    "Manual electrode participant numbers must be unique after trimming."
                )
            if not isinstance(electrodes, (str, list, tuple)):
                raise ValueError("Manual electrode entries must be text or a list of text values.")
            normalized[participant_number] = normalize_manual_removed_electrodes(electrodes)
        return normalized

    @model_validator(mode="after")
    def validate_unique_ids(self) -> ProjectFile:
        has_block_ordering = self.settings.session.condition_ordering is not None
        if has_block_ordering and self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK:
            raise ValueError("Randomized condition blocks are unavailable for Attentional-Blink.")
        has_simple_questions = any(task.simple_post_questions for task in self.task_modules)
        if has_simple_questions:
            self.schema_version = ProjectSchemaVersion.V1_16
            from fpvs_studio.core.post_questions import validate_post_question_bindings

            for condition in self.conditions:
                validate_post_question_bindings(
                    pre_bindings=condition.pre_task_bindings,
                    post_bindings=condition.post_task_bindings, modules=self.task_modules,
                )
        has_saved_order = self.settings.session.saved_condition_order is not None
        if has_saved_order:
            if self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK:
                raise ValueError("Saved condition order is unavailable for Attentional-Blink.")
            if self.schema_version not in {ProjectSchemaVersion.V1_16, ProjectSchemaVersion.V1_17}:
                self.schema_version = ProjectSchemaVersion.V1_15
        has_randomization = self.settings.session.randomization_mode is not None
        if has_randomization:
            if self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK:
                raise ValueError("Independent randomization is unavailable for Attentional-Blink.")
            if self.schema_version not in {ProjectSchemaVersion.V1_15, ProjectSchemaVersion.V1_16,
                                           ProjectSchemaVersion.V1_17}:
                self.schema_version = ProjectSchemaVersion.V1_14
        has_presentations = self.settings.condition_defaults.presentation_count is not None or any(
            condition.presentation_count is not None for condition in self.conditions
        )
        if has_presentations:
            if self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK:
                raise ValueError(
                    "Per-condition presentation counts are unavailable for Attentional-Blink."
                )
            if self.schema_version not in {
                ProjectSchemaVersion.V1_14, ProjectSchemaVersion.V1_15, ProjectSchemaVersion.V1_16,
                ProjectSchemaVersion.V1_17, ProjectSchemaVersion.V1_18,
            }:
                self.schema_version = ProjectSchemaVersion.V1_13
        has_duration = self.settings.condition_defaults.stream_duration_seconds is not None or any(
            condition.stream_duration_seconds is not None for condition in self.conditions
        )
        if has_duration or any(condition.base_hz is not None for condition in self.conditions):
            if self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK:
                raise ValueError(
                    "Condition timing overrides are unavailable for Attentional-Blink."
                )
            if has_duration and self.schema_version not in {
                ProjectSchemaVersion.V1_13, ProjectSchemaVersion.V1_14,
                ProjectSchemaVersion.V1_15, ProjectSchemaVersion.V1_16,
                ProjectSchemaVersion.V1_17, ProjectSchemaVersion.V1_18,
            }:
                self.schema_version = ProjectSchemaVersion.V1_12
            elif self.schema_version not in {
                ProjectSchemaVersion.V1_12, ProjectSchemaVersion.V1_13,
                ProjectSchemaVersion.V1_14, ProjectSchemaVersion.V1_15, ProjectSchemaVersion.V1_16,
                ProjectSchemaVersion.V1_17, ProjectSchemaVersion.V1_18,
            }:
                self.schema_version = ProjectSchemaVersion.V1_11
        if any(isinstance(item.attentional_blink, AttentionalBlinkStreamSettings)
               for item in self.conditions) and self.schema_version not in {
                   ProjectSchemaVersion.V1_5, ProjectSchemaVersion.V1_6, ProjectSchemaVersion.V1_7,
                   ProjectSchemaVersion.V1_8,
                   ProjectSchemaVersion.V1_9, ProjectSchemaVersion.V1_10,
                   ProjectSchemaVersion.V1_11,
                   ProjectSchemaVersion.V1_12, ProjectSchemaVersion.V1_13,
                   ProjectSchemaVersion.V1_14, ProjectSchemaVersion.V1_15,
                   ProjectSchemaVersion.V1_16,
                ProjectSchemaVersion.V1_17, ProjectSchemaVersion.V1_18,
               }:
            raise ValueError("Letter-stream projects require project schema 1.5.0.")
        if (self.condition_modifiers or any(task.image_memory for task in self.task_modules)) and (
            self.schema_version not in {
                ProjectSchemaVersion.V1_6, ProjectSchemaVersion.V1_7, ProjectSchemaVersion.V1_8,
                ProjectSchemaVersion.V1_9, ProjectSchemaVersion.V1_10, ProjectSchemaVersion.V1_11,
                ProjectSchemaVersion.V1_12, ProjectSchemaVersion.V1_13,
                ProjectSchemaVersion.V1_14, ProjectSchemaVersion.V1_15, ProjectSchemaVersion.V1_16,
                ProjectSchemaVersion.V1_17, ProjectSchemaVersion.V1_18,
            }
        ):
            raise ValueError("Condition modifiers and image memory require project schema 1.6.0.")
        set_ids = [item.set_id for item in self.stimulus_sets]
        if len(set_ids) != len(set(set_ids)):
            raise ValueError("Stimulus set ids must be unique.")
        condition_ids = [item.condition_id for item in self.conditions]
        if len(condition_ids) != len(set(condition_ids)):
            raise ValueError("Condition ids must be unique.")
        task_ids = [item.task_id for item in self.task_modules]
        if len(task_ids) != len(set(task_ids)):
            raise ValueError("Task module ids must be unique.")
        validate_condition_modifiers(self)
        if has_randomization:
            from fpvs_studio.core.masking import condition_masking

            if any(condition_masking(self, condition) is not None for condition in self.conditions):
                raise ValueError("Independent randomization is unavailable for masking groups.")
        if has_block_ordering:
            # An ordinary design can remain dormant after a masking modifier is assigned.
            # Compilation selects masking grouping without discarding the authored design.
            self.schema_version = ProjectSchemaVersion.V1_17
        if has_saved_order:
            from fpvs_studio.core.masking import condition_masking

            if any(condition_masking(self, condition) is not None for condition in self.conditions):
                raise ValueError("Saved condition order is unavailable for masking groups.")
        if has_presentations:
            from fpvs_studio.core.masking import condition_masking

            if any(condition_masking(self, condition) is not None and (
                condition.presentation_count is not None
                or self.settings.condition_defaults.presentation_count is not None
            ) for condition in self.conditions):
                raise ValueError(
                    "Per-condition presentation counts are unavailable for masking groups. "
                    "Use the session repeat count."
                )
        from fpvs_studio.core.task_models import task_requires_scene_schema

        if (any(modifier.masking is not None for modifier in self.condition_modifiers)
                or any(task_requires_scene_schema(task) for task in self.task_modules)):
            if self.schema_version not in {
                ProjectSchemaVersion.V1_7, ProjectSchemaVersion.V1_8, ProjectSchemaVersion.V1_9,
                ProjectSchemaVersion.V1_10, ProjectSchemaVersion.V1_11,
                ProjectSchemaVersion.V1_12, ProjectSchemaVersion.V1_13,
                ProjectSchemaVersion.V1_14, ProjectSchemaVersion.V1_15, ProjectSchemaVersion.V1_16,
                ProjectSchemaVersion.V1_17, ProjectSchemaVersion.V1_18,
            }:
                raise ValueError("Masking and native task scenes require project schema 1.7.0.")
        if any(modifier.masking is not None and modifier.masking.catch_trial is not None
               for modifier in self.condition_modifiers):
            if self.schema_version not in {
                ProjectSchemaVersion.V1_8, ProjectSchemaVersion.V1_9, ProjectSchemaVersion.V1_10,
                ProjectSchemaVersion.V1_11,
                ProjectSchemaVersion.V1_12, ProjectSchemaVersion.V1_13,
                ProjectSchemaVersion.V1_14, ProjectSchemaVersion.V1_15, ProjectSchemaVersion.V1_16,
                ProjectSchemaVersion.V1_17, ProjectSchemaVersion.V1_18,
            }:
                raise ValueError("Masking catch trials require project schema 1.8.0.")
        if any(condition.masking_catch for condition in self.conditions):
            if self.schema_version not in {
                ProjectSchemaVersion.V1_9, ProjectSchemaVersion.V1_10, ProjectSchemaVersion.V1_11,
                ProjectSchemaVersion.V1_12, ProjectSchemaVersion.V1_13,
                ProjectSchemaVersion.V1_14, ProjectSchemaVersion.V1_15, ProjectSchemaVersion.V1_16,
                ProjectSchemaVersion.V1_17, ProjectSchemaVersion.V1_18,
            }:
                raise ValueError("Explicit masking catch conditions require project schema 1.9.0.")
        if any(task_requires_text_alignment_schema(task) for task in self.task_modules):
            if self.schema_version not in {
                ProjectSchemaVersion.V1_9, ProjectSchemaVersion.V1_10, ProjectSchemaVersion.V1_11,
                ProjectSchemaVersion.V1_12, ProjectSchemaVersion.V1_13,
                ProjectSchemaVersion.V1_14, ProjectSchemaVersion.V1_15, ProjectSchemaVersion.V1_16,
                ProjectSchemaVersion.V1_17, ProjectSchemaVersion.V1_18,
            }:
                raise ValueError("Task text alignment requires project schema 1.9.0.")
        if any(modifier.masking is not None and modifier.masking.event_triggers is not None
               for modifier in self.condition_modifiers):
            if self.schema_version not in {
                ProjectSchemaVersion.V1_10, ProjectSchemaVersion.V1_11,
                ProjectSchemaVersion.V1_12, ProjectSchemaVersion.V1_13,
                ProjectSchemaVersion.V1_14, ProjectSchemaVersion.V1_15, ProjectSchemaVersion.V1_16,
                ProjectSchemaVersion.V1_17, ProjectSchemaVersion.V1_18,
            }:
                raise ValueError("Masking event triggers require project schema 1.10.0.")
        special = [item for item in self.conditions if item.special_condition is not None]
        if special:
            from fpvs_studio.core.masking import condition_masking

            if self.experiment_category != ExperimentCategory.FPVS_ODDBALL:
                raise ValueError("Explicit detection requires an FPVS-Oddball project.")
            modalities = {pool.set_id: pool.modality for pool in self.stimulus_sets}
            for item in special:
                if condition_masking(self, item) is not None:
                    raise ValueError("Explicit detection cannot use a masking modifier.")
                if any(modalities.get(key) != StimulusModality.IMAGE for key in (
                    item.base_stimulus_set_id, item.oddball_stimulus_set_id,
                )):
                    raise ValueError("Explicit detection requires two image sources.")
            self.schema_version = ProjectSchemaVersion.V1_18
        return self


class TemplateSpec(FPVSBaseModel):
    """Built-in protocol template metadata."""

    template_id: str
    display_name: str
    description: str
    base_hz: float = Field(gt=0)
    oddball_every_n: int = Field(gt=0)
    oddball_hz: float = Field(gt=0)
    supported_duty_cycle_modes: tuple[DutyCycleMode, ...]
    default_oddball_cycle_repeats_per_sequence: int = Field(ge=1)


class ConditionTemplateDisplayDefaults(FPVSBaseModel):
    """Display defaults that can be snapshotted into a project from a profile."""

    preferred_refresh_hz: float | None = Field(default=None, gt=0, strict=True, allow_inf_nan=False)
    background_color: str | tuple[int, int, int] | None = None

    @field_validator("background_color")
    @classmethod
    def validate_background_color(
        cls, value: str | tuple[int, int, int] | None
    ) -> str | tuple[int, int, int] | None:
        if value is None:
            return None
        return validate_color(value)


class ConditionTemplateDefaults(FPVSBaseModel):
    """Condition-template profile defaults."""

    attentional_blink_layout: Literal["within_slot", "letter_stream"] = "within_slot"
    condition: ConditionDefaults = Field(default_factory=ConditionDefaults)
    protocol: ProtocolSettings | None = None
    display: ConditionTemplateDisplayDefaults = Field(
        default_factory=ConditionTemplateDisplayDefaults
    )
    fixation_task: FixationTaskSettings = Field(default_factory=FixationTaskSettings)
    presentation: ProjectPresentationSettings = Field(default_factory=ProjectPresentationSettings)


class ConditionTemplateProfile(FPVSBaseModel):
    """One reusable condition-template profile stored at the FPVS root."""

    profile_id: str
    experiment_category: ExperimentCategory = ExperimentCategory.FPVS_ODDBALL
    display_name: str
    description: str = ""
    built_in: bool = False
    defaults: ConditionTemplateDefaults = Field(default_factory=ConditionTemplateDefaults)

    @model_validator(mode="after")
    def validate_duration_category(self) -> ConditionTemplateProfile:
        if (self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
                and self.defaults.condition.stream_duration_seconds is not None):
            raise ValueError("Stream duration defaults are unavailable for Attentional-Blink.")
        if (self.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
                and self.defaults.condition.presentation_count is not None):
            raise ValueError("Presentation count defaults are unavailable for Attentional-Blink.")
        return self

    @field_validator("profile_id")
    @classmethod
    def validate_profile_id(cls, value: str) -> str:
        return validate_slug(value, field_name="profile_id")

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("display_name may not be empty.")
        return value

    @field_validator("description")
    @classmethod
    def sanitize_description(cls, value: str) -> str:
        return strip_bidi_controls(value)


class ConditionTemplateProfileLibrary(FPVSBaseModel):
    """Persisted app-level condition-template library."""

    schema_version: ConditionTemplateSchemaVersion = ConditionTemplateSchemaVersion.V1_2
    profiles: list[ConditionTemplateProfile] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_unique_profile_ids(self) -> ConditionTemplateProfileLibrary:
        if any(profile.defaults.condition.stream_duration_seconds is not None
               for profile in self.profiles):
            if self.schema_version != ConditionTemplateSchemaVersion.V1_4:
                self.schema_version = ConditionTemplateSchemaVersion.V1_3
        if any(profile.defaults.condition.presentation_count is not None
               for profile in self.profiles):
            self.schema_version = ConditionTemplateSchemaVersion.V1_4
        profile_ids = [item.profile_id for item in self.profiles]
        if len(profile_ids) != len(set(profile_ids)):
            raise ValueError("Condition template profile ids must be unique.")
        return self


class TemplateLibraryRecord(FPVSBaseModel):
    """Internal helper model for static template registration."""

    templates: dict[str, TemplateSpec]

    model_config = ConfigDict(extra="forbid", frozen=True)
