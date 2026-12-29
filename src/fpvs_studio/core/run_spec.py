"""Compiled single-condition execution contracts for FPVS playback. Compiler emits these
frame-based models from editable ProjectFile state and manifest-backed assets so runtime
and engines can consume a neutral plan. This module owns one-condition playback schema
only; session ordering lives in SessionPlan and machine-specific launch options stay
outside RunSpec."""

from __future__ import annotations

from math import isclose, isfinite
from typing import Annotated, Any, Literal

from pydantic import (
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StrictInt,
    field_validator,
    model_serializer,
    model_validator,
)

from fpvs_studio.core.compiler_support import validate_fixation_change
from fpvs_studio.core.enums import (
    DutyCycleMode,
    ImageGeometryMode,
    PresentationUnit,
    SchemaVersion,
    StimulusModality,
    StimulusTransform,
)
from fpvs_studio.core.models import (
    FixationCue,
    FPVSBaseModel,
    GaussianBackground,
    GaussianGray,
    ImageAperture,
    ImageGeometrySettings,
    ImageResolution,
    PeripheralFixation,
    RandomizationAlgorithmVersion,
    RandomizationModes,
    RandomizationSeeds,
    TutorialSettings,
    validate_color,
    validate_presentation_text_color,
    validate_project_relative_path,
    validate_response_key_name,
    validate_slug,
)
from fpvs_studio.core.scene_models import SceneStreamSpec
from fpvs_studio.core.special_conditions import ExplicitDetection, detection_marker_schedule
from fpvs_studio.core.trigger_codes import (
    DETECTION_CONDITION_LEAD_IN,
    DETECTION_IMAGE_MARKERS,
    FIXATION_LEAD_IN,
    LOCKED_ODDBALL_TRIGGER_CODE,
    MarkerMode,
    is_reserved_assignment,
    validate_trigger_frame_index,
)

StimulusRole = Literal["base", "oddball"]
AttentionalBlinkPhase = Literal["base", "t1", "separator", "t2"]
STUDIO_WORD_FONT_NAME: Literal["Arial"] = "Arial"


class ImageGeometrySpec(FPVSBaseModel):
    """Resolved image fit geometry for one condition role."""

    mode: ImageGeometryMode
    width_degrees: float | None = None
    height_degrees: float | None = None
    source_resolution: ImageResolution

    @model_validator(mode="after")
    def validate_geometry(self) -> ImageGeometrySpec:
        ImageGeometrySettings(
            mode=self.mode,
            width_degrees=self.width_degrees,
            height_degrees=self.height_degrees,
        )
        return self


class TextPresentationSpec(FPVSBaseModel):
    """Resolved typography shared by all events in one condition role."""

    font_name: Literal["Arial"] = STUDIO_WORD_FONT_NAME
    color: str = "#FFFFFF"
    position_unit: PresentationUnit = PresentationUnit.DEGREES
    position_x: float = 0.0
    position_y: float = 0.0
    height_unit: PresentationUnit = PresentationUnit.DEGREES
    legacy_stimulus_width_fraction: float | None = None

    @field_validator("color")
    @classmethod
    def validate_text_color(cls, value: str) -> str:
        return validate_presentation_text_color(value)

    @field_validator("position_x", "position_y")
    @classmethod
    def validate_position(cls, value: float) -> float:
        normalized = float(value)
        if not isfinite(normalized):
            raise ValueError("Compiled text positions must be finite.")
        return normalized

    @field_validator("legacy_stimulus_width_fraction")
    @classmethod
    def validate_legacy_height_fraction(cls, value: float | None) -> float | None:
        if value is None:
            return None
        normalized = float(value)
        if not isfinite(normalized) or normalized <= 0:
            raise ValueError(
                "Legacy stimulus-width text-height fraction must be finite and greater than zero."
            )
        return normalized


class RolePresentationSpec(FPVSBaseModel):
    """Resolved runtime presentation for one base or oddball role."""

    transform: StimulusTransform = StimulusTransform.NONE
    image_geometry: ImageGeometrySpec | None = None
    text: TextPresentationSpec | None = None

    @model_validator(mode="after")
    def validate_payload(self) -> RolePresentationSpec:
        if (self.image_geometry is None) == (self.text is None):
            raise ValueError("A role presentation requires exactly one of image_geometry or text.")
        return self


class ConditionPresentationSpec(FPVSBaseModel):
    """Resolved base and oddball presentation contract for one run."""

    base: RolePresentationSpec
    oddball: RolePresentationSpec


class DisplayRunSpec(FPVSBaseModel):
    """Frame-level display timing for one compiled condition run."""

    # Missing on frozen plans from before the single-pass renderer.
    image_sampling: Literal["lanczos_v1"] | None = None
    aperture: ImageAperture | None = None
    gaussian_background: GaussianBackground | None = None
    gray_levels: tuple[Annotated[StrictInt, Field(ge=0, le=255)], ...] = ()
    refresh_hz: float = Field(gt=0, strict=True, allow_inf_nan=False)
    background_color: str
    stimulus_width_degrees: float = Field(gt=0)
    viewing_distance_cm: float = Field(gt=0)
    screen_width_cm: float = Field(gt=0)
    screen_width_px: int = Field(gt=0)
    screen_height_px: int = Field(gt=0)
    use_current_screen_resolution: bool = False
    duty_cycle_mode: DutyCycleMode = DutyCycleMode.CONTINUOUS
    frames_per_stimulus: StrictInt = Field(gt=0)
    on_frames: StrictInt = Field(ge=0)
    off_frames: StrictInt = Field(ge=0)
    duty_cycle: float = Field(gt=0, le=1, strict=True)
    total_frames: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def validate_aperture(self) -> DisplayRunSpec:
        if self.aperture and self.gaussian_background:
            raise ValueError("Remove the saved Gaussian background before applying an aperture.")
        if self.aperture and self.image_sampling is None:
            raise ValueError("Image apertures require the single-pass image renderer.")
        return self

    @model_serializer(mode="wrap")
    def serialize_display(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if self.image_sampling is None:
            data.pop("image_sampling", None)
        if self.aperture is None:
            data.pop("aperture", None)
        if self.gaussian_background is None:
            data.pop("gaussian_background", None)
        if not self.gray_levels:
            data.pop("gray_levels", None)
        return data

    @field_validator("background_color")
    @classmethod
    def validate_background_color(cls, value: str) -> str:
        validated = validate_color(value)
        if not isinstance(validated, str):
            raise ValueError("Display background color must be stored as a string.")
        return validated


class ConditionRunSpec(FPVSBaseModel):
    """Condition metadata and fixed protocol constants for runtime execution."""

    condition_id: str
    name: str
    show_title_on_screen: bool = False
    template_id: str
    instructions_text: str | None = None
    base_hz: float = Field(gt=0, strict=True, allow_inf_nan=False)
    oddball_every_n: StrictInt = Field(gt=0)
    oddball_hz: float = Field(gt=0, strict=True, allow_inf_nan=False)
    total_oddball_cycles: StrictInt = Field(ge=0)
    total_stimuli: StrictInt = Field(ge=0)
    requested_duration_seconds: float | None = Field(
        default=None, gt=0, strict=True, allow_inf_nan=False,
    )
    stimulus_modality: StimulusModality
    trigger_code: StrictInt | None = Field(default=None, ge=0, le=255)

    @model_serializer(mode="wrap")
    def serialize_optional_requested_duration(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.requested_duration_seconds is None:
            payload.pop("requested_duration_seconds", None)
        return payload


class StimulusEvent(FPVSBaseModel):
    """One scheduled stimulus presentation in frame units."""

    sequence_index: StrictInt = Field(ge=0)
    role: StimulusRole
    stimulus_modality: StimulusModality
    stimulus_id: str
    image_path: str | None = None
    text: str | None = None
    text_height_value: float | None = None
    on_start_frame: StrictInt = Field(ge=0)
    on_frames: StrictInt = Field(ge=0)
    off_frames: StrictInt = Field(ge=0)
    is_blank: bool = False
    phase: AttentionalBlinkPhase | None = None
    slot_index: int | None = Field(default=None, ge=0)
    cycle_index: int | None = Field(default=None, ge=0)

    @field_validator("stimulus_id")
    @classmethod
    def validate_stimulus_id(cls, value: str) -> str:
        return validate_slug(value, field_name="stimulus_id")

    @field_validator("image_path")
    @classmethod
    def validate_image_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_project_relative_path(value)

    @field_validator("text")
    @classmethod
    def validate_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Word stimulus text may not be blank.")
        return cleaned

    @field_validator("text_height_value")
    @classmethod
    def validate_text_height_value(cls, value: float | None) -> float | None:
        if value is None:
            return None
        normalized = float(value)
        if not isfinite(normalized) or normalized <= 0:
            raise ValueError("Compiled text height must be finite and greater than zero.")
        return normalized

    @model_validator(mode="after")
    def validate_payload(self) -> StimulusEvent:
        if self.is_blank:
            if self.phase != "separator" or self.image_path is not None or self.text is not None:
                raise ValueError("Only an ISI separator may be blank, without an image or text.")
            return self
        if self.stimulus_modality == StimulusModality.IMAGE:
            if self.image_path is None:
                raise ValueError("Image stimulus events require image_path.")
            if self.text is not None:
                raise ValueError("Image stimulus events may not contain text.")
            if self.text_height_value is not None:
                raise ValueError("Image stimulus events may not contain text_height_value.")
            return self
        if self.stimulus_modality == StimulusModality.WORD:
            if self.text is None:
                raise ValueError("Word stimulus events require text.")
            if self.image_path is not None:
                raise ValueError("Word stimulus events may not contain image_path.")
            return self
        raise ValueError(f"Unsupported stimulus modality '{self.stimulus_modality}'.")


class FixationStyleSpec(FPVSBaseModel):
    """Fixation rendering and response settings used during a run."""

    model_config = ConfigDict(revalidate_instances="always")

    peripheral: PeripheralFixation | None = None
    show_cross: bool = True
    accuracy_task_enabled: bool = False
    participant_tutorial_enabled: bool = False
    tutorial: TutorialSettings | None = None
    default_color: str
    target_color: str
    response_key: str = "space"
    response_window_frames: StrictInt = Field(default=1, gt=0)
    response_keys: list[str]
    cross_size_px: int = Field(gt=0)
    line_width_px: int = Field(gt=0)
    target_duration_frames: StrictInt = Field(ge=0)
    realized_target_count: StrictInt = Field(default=0, ge=0)

    @model_serializer(mode="wrap")
    def serialize_style(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if self.peripheral is None:
            data.pop("peripheral", None)
        if self.tutorial is None:
            data.pop("tutorial", None)
        return data

    @field_validator("default_color", "target_color")
    @classmethod
    def validate_fixation_color(cls, value: str) -> str:
        validated = validate_color(value)
        if not isinstance(validated, str):
            raise ValueError("Fixation colors must be stored as strings.")
        return validated

    @field_validator("response_key")
    @classmethod
    def validate_response_key(cls, value: str) -> str:
        return validate_response_key_name(value)

    @field_validator("response_keys")
    @classmethod
    def validate_response_keys(cls, value: list[str]) -> list[str]:
        if not value:
            return value
        cleaned = [validate_response_key_name(item) for item in value if item.strip()]
        if not cleaned:
            raise ValueError("Response key values may not be blank.")
        return cleaned


class FixationEvent(FPVSBaseModel):
    """One scheduled color change. Cross events are always targets."""

    model_config = ConfigDict(revalidate_instances="always")

    event_index: StrictInt = Field(ge=0)
    start_frame: StrictInt = Field(ge=0)
    duration_frames: StrictInt = Field(gt=0)
    cue: FixationCue | None = None

    @model_serializer(mode="wrap")
    def serialize_event(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if self.cue is None:
            data.pop("cue", None)
        return data

    @property
    def is_target(self) -> bool:
        return self.cue is None or self.cue.role == "target"


class TriggerEvent(FPVSBaseModel):
    """One trigger pulse scheduled relative to the frame clock."""

    frame_index: StrictInt
    code: StrictInt = Field(ge=1, le=255)
    label: str

    @model_validator(mode="after")
    def validate_pre_stream_marker(self) -> TriggerEvent:
        validate_trigger_frame_index(self.frame_index, self.label)
        return self


class AttentionalBlinkRunSpec(FPVSBaseModel):
    """Resolved subdivision of each terminal oddball slot."""

    layout: Literal["within_slot"] = "within_slot"
    requested_t1_duration_ms: float = Field(gt=0, allow_inf_nan=False)
    requested_isi_ms: float = Field(gt=0, allow_inf_nan=False)
    t1_frames: int = Field(gt=0)
    isi_frames: int = Field(gt=0)
    t2_frames: int = Field(gt=0)
    t2_trigger_code: StrictInt = Field(ge=1, le=255)
    isi_mode: Literal["image", "blank"] = "image"
    isi_presentation: RolePresentationSpec | None = None
    t2_presentation: RolePresentationSpec


class AttentionalBlinkStreamRunSpec(FPVSBaseModel):
    """Independent target slots in an exactly timed, repeating character stream."""

    layout: Literal["letter_stream"] = "letter_stream"
    requested_soa_ms: float = Field(gt=0, allow_inf_nan=False)
    achieved_soa_ms: float = Field(gt=0, allow_inf_nan=False)
    lag: int = Field(ge=1)
    frames_per_item: int = Field(gt=0)
    cycle_slots: int = Field(ge=4, le=1000)
    t1_slot_index: int = Field(ge=1)
    t2_slot_index: int = Field(ge=2)
    target_count: int = Field(default=1, ge=1, le=1000)
    target_interval_slots: int | None = Field(default=None, ge=1, le=1000)
    omit_first_t2: bool = False
    t2_trigger_code: StrictInt = Field(ge=1, le=255)
    distractor_trigger_code: StrictInt | None = Field(default=None, ge=1, le=255)
    t2_presentation: RolePresentationSpec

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

    @model_validator(mode="after")
    def validate_target_positions(self) -> AttentionalBlinkStreamRunSpec:
        from fpvs_studio.core.attentional_blink_stream import attentional_blink_target_roles

        if self.t2_slot_index - self.t1_slot_index != self.lag:
            raise ValueError("Compiled target positions must match target lag.")
        if self.t2_slot_index >= self.cycle_slots - 1:
            raise ValueError("Compiled stream must retain digits after T2.")
        if self.t2_presentation.text is None:
            raise ValueError("Compiled letter streams require a text presentation for T2.")
        attentional_blink_target_roles(
            cycle_slots=self.cycle_slots, t1_slot_index=self.t1_slot_index,
            t2_slot_index=self.t2_slot_index, target_count=self.target_count,
            target_interval_slots=self.target_interval_slots, omit_first_t2=self.omit_first_t2,
        )
        return self


class RunRandomizationSpec(FPVSBaseModel):
    """Resolved roots and stable per-condition presentation schedule seeds."""

    mode: Literal["fixed", "new"]
    modes: RandomizationModes | None = None
    seeds: RandomizationSeeds
    algorithm_version: RandomizationAlgorithmVersion = 1
    condition_presentation_index: StrictInt = Field(ge=1)
    stimulus_order_seed: StrictInt = Field(ge=0, lt=2**31)
    fixation_count_seed: StrictInt = Field(ge=0, lt=2**31)
    fixation_onset_seed: StrictInt = Field(ge=0, lt=2**31)

    @model_serializer(mode="wrap")
    def serialize_optional_modes(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.modes is None:
            payload.pop("modes", None)
        return payload

    @model_validator(mode="after")
    def validate_modes(self) -> RunRandomizationSpec:
        if self.modes is not None and self.mode != self.modes.aggregate:
            raise ValueError("Per-category randomization must match the overall policy.")
        return self

    def check_schedule_seeds(self, condition_id: str) -> None:
        """Bind the saved seeds to this condition and its original occurrence."""
        from fpvs_studio.core.randomization import derive_schedule_seed

        for actual, root, domain in (
            (self.stimulus_order_seed, self.seeds.stimulus_seed, "stimulus-order"),
            (self.fixation_count_seed, self.seeds.fixation_seed, "fixation-count"),
            (self.fixation_onset_seed, self.seeds.fixation_seed, "fixation-onset"),
        ):
            if actual != derive_schedule_seed(
                root, domain=domain, condition_id=condition_id,
                presentation_index=self.condition_presentation_index,
            ):
                raise ValueError("Compiled schedule seeds do not match their stable namespace.")


class RunSpec(FPVSBaseModel):
    """Compiled execution plan for one condition run."""

    schema_version: str = SchemaVersion.V1_1.value
    run_id: str
    project_id: str
    project_name: str
    template_id: str
    random_seed: int = Field(ge=0)
    randomization: RunRandomizationSpec | None = None
    condition: ConditionRunSpec
    display: DisplayRunSpec
    fixation: FixationStyleSpec
    presentation: ConditionPresentationSpec | None = None
    attentional_blink: AttentionalBlinkRunSpec | AttentionalBlinkStreamRunSpec | None = None
    detection: ExplicitDetection | None = None
    detection_image_seed: StrictInt | None = Field(default=None, ge=0)
    scene_stream: SceneStreamSpec | None = None
    pre_stream_fixation_frames: StrictInt = Field(default=0, ge=0)
    stimulus_sequence: list[StimulusEvent] = Field(default_factory=list)
    fixation_events: list[FixationEvent] = Field(default_factory=list)
    trigger_events: list[TriggerEvent] = Field(default_factory=list)
    marker_mode: MarkerMode = "standard"

    @model_serializer(mode="wrap")
    def serialize_optional_scene(
        self, handler: SerializerFunctionWrapHandler,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = handler(self)
        if self.detection is None:
            payload.pop("detection", None)
        if self.detection_image_seed is None:
            payload.pop("detection_image_seed", None)
        if self.scene_stream is None:
            payload.pop("scene_stream", None)
        if self.randomization is None:
            payload.pop("randomization", None)
        if self.marker_mode == "standard":
            payload.pop("marker_mode", None)
        return payload

    @property
    def supports_tutorial_images(self) -> bool:
        """Whether the first FPVS cycle has base and oddball images for practice."""
        cycle = self.condition.oddball_every_n
        return (
            self.condition.stimulus_modality == StimulusModality.IMAGE
            and self.detection is None
            and self.attentional_blink is None
            and self.scene_stream is None
            and 1 < cycle <= len(self.stimulus_sequence)
            and self.stimulus_sequence[0].role == "base"
            and self.stimulus_sequence[cycle - 1].role == "oddball"
        )

    @property
    def has_fixation_lead_in(self) -> bool:
        """Whether this run shows the ordinary FPVS fixation before the stream."""
        return (
            self.pre_stream_fixation_frames > 0
            and self.fixation.show_cross
            and self.condition.stimulus_modality in (StimulusModality.IMAGE, StimulusModality.WORD)
            and self.attentional_blink is None
            and self.detection is None
            and self.scene_stream is None
        )

    @property
    def fixation_lead_in_marker(self) -> TriggerEvent | None:
        if self.trigger_events and self.trigger_events[0].label == FIXATION_LEAD_IN:
            return self.trigger_events[0]
        return None

    @property
    def detection_lead_in_marker(self) -> TriggerEvent | None:
        if not self.trigger_events or not self.pre_stream_fixation_frames:
            return None
        marker = self.trigger_events[0]
        recipe = self.detection
        if (marker.label == DETECTION_CONDITION_LEAD_IN
                and recipe is not None and recipe.event_markers is not None
                and recipe.oddball_position == 1
                and marker.frame_index == -self.pre_stream_fixation_frames
                and marker.code == self.condition.trigger_code):
            return marker
        return None

    def validate_fixation_lead_in_marker(self, marker: TriggerEvent) -> None:
        if (not self.has_fixation_lead_in or marker.frame_index != -self.pre_stream_fixation_frames
                or len(self.trigger_events) < 2):
            raise ValueError("The fixation lead-in marker must start a visible FPVS lead-in.")
        start = self.trigger_events[1]
        if (start.label != "condition_start" or start.frame_index != 0
                or start.code != self.condition.trigger_code):
            raise ValueError("The condition start must mark the first stimulus after the lead-in.")
        if (is_reserved_assignment(marker.code)
                or any(event.code == marker.code for event in self.trigger_events[1:])):
            raise ValueError("Choose a distinct code for the fixation lead-in marker.")

    def validate_marker_schedule(self) -> None:
        markers = self.trigger_events
        if lead_in := self.fixation_lead_in_marker:
            self.validate_fixation_lead_in_marker(lead_in)
            markers = markers[1:]
        if self.marker_mode == "standard":
            for marker in markers:
                if marker.label == "base_onset":
                    raise ValueError("Base-onset codes require Every image event markers.")
                if marker.label == FIXATION_LEAD_IN:
                    raise ValueError("A fixation lead-in marker must precede the stimulus markers.")
                if (self.detection is None and (
                    marker.label == DETECTION_CONDITION_LEAD_IN
                    or marker.label in DETECTION_IMAGE_MARKERS
                )):
                    raise ValueError("Detection marker roles require an Explicit Detection design.")
            return

        stimuli = self.stimulus_sequence
        if (self.condition.stimulus_modality != StimulusModality.IMAGE
                or self.detection is not None or self.attentional_blink is not None
                or self.scene_stream is not None or not stimuli or stimuli[0].role != "base"):
            raise ValueError("Every image requires a standard FPVS image condition.")
        if len(markers) != len(stimuli):
            raise ValueError("Every image requires one marker at each image onset.")
        if markers[0].code != self.condition.trigger_code:
            raise ValueError("The first image marker must use the condition start code.")
        assignments: dict[str, int] = {}
        previous_frame = -1
        for index, (stimulus, marker) in enumerate(zip(stimuli, markers, strict=True)):
            expected_label = "condition_start" if index == 0 else f"{stimulus.role}_onset"
            if (stimulus.stimulus_modality != StimulusModality.IMAGE
                    or stimulus.phase is not None or stimulus.is_blank
                    or marker.frame_index != stimulus.on_start_frame
                    or marker.frame_index <= previous_frame
                    or marker.label != expected_label):
                raise ValueError("Each image marker must match its scheduled onset and role.")
            if is_reserved_assignment(marker.code, oddball=expected_label == "oddball_onset"):
                raise ValueError("An image marker uses a code reserved for another role.")
            if assignments.setdefault(expected_label, marker.code) != marker.code:
                raise ValueError("Every image requires a consistent code for each marker role.")
            previous_frame = marker.frame_index
        if len(set(assignments.values())) != len(assignments):
            raise ValueError("Condition start, base and oddball marker codes must be distinct.")

    def validate_fixation_cues(self) -> None:
        task = self.fixation.peripheral
        if not self.fixation.show_cross and (
            self.fixation_events
            or self.fixation.accuracy_task_enabled
            or self.fixation.participant_tutorial_enabled
            or self.fixation.response_keys
            or self.fixation.realized_target_count
        ):
            raise ValueError("Hidden fixation crosses cannot schedule fixation tasks or responses.")
        if self.fixation_events:
            validate_fixation_change(self.fixation.default_color, self.fixation.target_color)
        if task is None:
            if any(event.cue is not None for event in self.fixation_events):
                raise ValueError("A cross cannot have peripheral fixation cues.")
            if (self.schema_version == "1.0.0"
                    and "realized_target_count" not in self.fixation.model_fields_set):
                self.fixation = self.fixation.model_copy(
                    update={"realized_target_count": len(self.fixation_events)},
                )
            if self.fixation.realized_target_count != len(self.fixation_events):
                raise ValueError("The fixation target count does not match the cross changes.")
            return
        if self.detection is not None or self.scene_stream is not None:
            raise ValueError("This stream uses its own fixation.")
        PeripheralFixation.model_validate(task.model_dump())
        for event in self.fixation_events:
            if event.cue is None or event.cue != task.cue_for(event.cue.region):
                raise ValueError("Fixation cue does not match the selected response rule.")
        targets = sum(event.is_target for event in self.fixation_events)
        if (targets != self.fixation.realized_target_count
                or targets != task.target_count(len(self.fixation_events))):
            raise ValueError("The fixation target count does not match the scheduled cues.")

    @model_validator(mode="after")
    def validate_stream_schema(self) -> RunSpec:
        self.validate_fixation_cues()
        self.validate_marker_schedule()
        background = self.display.gaussian_background
        if self.display.aperture is not None and (
            self.condition.stimulus_modality != StimulusModality.IMAGE
            or self.attentional_blink is not None or self.scene_stream is not None
        ):
            raise ValueError("Apertures require an image stream without AB or masking.")
        if background is not None and (
            self.condition.stimulus_modality != StimulusModality.IMAGE
            or self.attentional_blink is not None or self.scene_stream is not None
        ):
            raise ValueError("Gaussian backgrounds require an image stream without AB or masking.")
        expected = len(self.stimulus_sequence) if isinstance(background, GaussianGray) else 0
        if len(self.display.gray_levels) != expected:
            raise ValueError("Only varying gray requires exactly one gray level per image.")
        if (self.detection is not None) != (self.schema_version == "1.8.0"):
            raise ValueError("Explicit detection requires RunSpec schema 1.8.0 and a trial design.")
        if self.detection is not None:
            self.validate_detection_schedule()
        elif self.detection_image_seed is not None:
            raise ValueError("A detection image seed requires an explicit detection condition.")
        if self.randomization is not None:
            RunRandomizationSpec.model_validate(self.randomization.model_dump())
            if self.schema_version not in {"1.7.0", "1.8.0"}:
                raise ValueError("Independent randomization requires RunSpec schema 1.7.0.")
            if self.attentional_blink is not None or self.scene_stream is not None:
                raise ValueError("Independent randomization is unavailable for native AB/masking.")
            provenance = self.randomization
            provenance.check_schedule_seeds(self.condition.condition_id)
            if self.random_seed != provenance.stimulus_order_seed:
                raise ValueError("Run seed must match the derived stimulus-order seed.")
        elif self.schema_version == "1.7.0":
            raise ValueError("RunSpec schema 1.7.0 requires independent randomization provenance.")
        if self.condition.requested_duration_seconds is not None:
            if self.schema_version not in {"1.6.0", "1.7.0"}:
                raise ValueError("Requested stream duration requires RunSpec schema 1.6.0.")
            if self.attentional_blink is not None:
                raise ValueError("Requested stream duration is unavailable for Attentional-Blink.")
            if not isclose(
                self.condition.requested_duration_seconds * self.display.refresh_hz,
                self.display.total_frames, abs_tol=1e-6, rel_tol=0.0,
            ):
                raise ValueError("Requested stream duration does not match compiled stream frames.")
        if self.scene_stream is not None:
            if self.schema_version not in {"1.4.0", "1.5.0", "1.6.0"}:
                raise ValueError("Scene streams require RunSpec schema 1.4.0.")
            if (self.scene_stream.is_catch_trial is not None
                    and self.schema_version not in {"1.5.0", "1.6.0"}):
                raise ValueError("Catch-trial scenes require RunSpec schema 1.5.0.")
            if self.stimulus_sequence or self.attentional_blink is not None:
                raise ValueError("Scene streams cannot also contain a legacy stimulus stream.")
            if self.condition.stimulus_modality != StimulusModality.SCENE:
                raise ValueError("Scene stream modality must be scene.")
            self.scene_stream.validate_frame_bounds(self.display.total_frames)
        if (isinstance(self.attentional_blink, AttentionalBlinkStreamRunSpec)
                and self.schema_version != "1.3.0"):
            raise ValueError("Letter-stream execution requires RunSpec schema 1.3.0.")
        return self

    def validate_detection_schedule(self) -> None:
        recipe = self.detection
        assert recipe is not None
        events = self.stimulus_sequence
        if (self.scene_stream or self.attentional_blink or self.fixation_events
                or self.fixation.show_cross != recipe.show_fixation
                or self.fixation.accuracy_task_enabled or self.fixation.response_keys
                or self.fixation.participant_tutorial_enabled or self.fixation.realized_target_count
                or self.condition.stimulus_modality != StimulusModality.IMAGE
                or self.condition.total_oddball_cycles != recipe.target_trials
                or self.condition.total_stimuli != recipe.image_count
                or len(events) != recipe.image_count
                or self.display.total_frames != (
                    recipe.image_count * self.display.frames_per_stimulus)):
            raise ValueError("Detection stream and trial design disagree.")
        order = recipe.trial_order()
        frames = []
        for index, event in enumerate(events):
            trial, slot = divmod(index, recipe.images_per_trial)
            target = recipe.is_oddball(slot + 1, target_present=order[trial])
            if (event.stimulus_modality != StimulusModality.IMAGE or event.is_blank
                    or event.role != ("oddball" if target else "base")
                    or event.on_start_frame != index * self.display.frames_per_stimulus):
                raise ValueError("Detection image sequence disagrees with the saved trial order.")
            if target and recipe.event_markers is None:
                frames.append(event.on_start_frame)
        if not self.trigger_events:
            raise ValueError("Missing detection markers.")
        if recipe.event_markers is not None:
            self.validate_detection_image_markers(recipe, order)
            return
        start, *markers = self.trigger_events
        if (start.label != "condition_start" or start.code != self.condition.trigger_code
                or start.frame_index != (-1 if frames and frames[0] == 0 else 0)
                or [marker.frame_index for marker in markers] != frames
                or any(marker.label != "oddball_onset" for marker in markers)
                or len({marker.code for marker in markers}) > 1):
            raise ValueError("Detection markers disagree with the image schedule.")

    def validate_detection_image_markers(
        self, recipe: ExplicitDetection, order: tuple[bool, ...],
    ) -> None:
        assignments = recipe.event_markers
        assert assignments is not None
        start_code = self.condition.trigger_code
        targets = {marker.code for marker in self.trigger_events if marker.label == "oddball_onset"}
        if (start_code is None or is_reserved_assignment(start_code)
                or start_code in assignments.codes or len(targets) != bool(recipe.target_trials)
                or any(
                    is_reserved_assignment(code, oddball=True) or code == start_code
                    or code in assignments.codes for code in targets
                )):
            raise ValueError("Detection target and condition codes must use distinct roles.")
        expected = detection_marker_schedule(
            recipe, condition_code=start_code,
            oddball_code=next(iter(targets), LOCKED_ODDBALL_TRIGGER_CODE),
            frames_per_image=self.display.frames_per_stimulus,
            lead_in_frames=self.pre_stream_fixation_frames, order=order,
        )
        if (len(self.trigger_events) != recipe.image_count + (recipe.oddball_position == 1)
                or any((marker.frame_index, marker.code, marker.label) != planned
                       for marker, planned in zip(self.trigger_events, expected, strict=True))):
            raise ValueError("Detection markers disagree with the image schedule.")

    @model_validator(mode="after")
    def validate_distractor_markers(self) -> RunSpec:
        if self.detection is not None:
            return self  # Detection markers have their own exact position checks.
        timing = self.attentional_blink
        if (not isinstance(timing, AttentionalBlinkStreamRunSpec)
                or timing.distractor_trigger_code is None):
            if any(
                (marker.frame_index == -1 and marker.label == "condition_start")
                or marker.label == "distractor_onset" for marker in self.trigger_events
            ):
                raise ValueError(
                    "Pre-stream and distractor markers require an opted-in letter stream."
                )
            return self
        t1_codes = {marker.code for marker in self.trigger_events if marker.label == "t1_onset"}
        if len(t1_codes) != 1:
            raise ValueError("Distractor-marked streams require one consistent T1 marker code.")
        t1_code = next(iter(t1_codes))
        codes = {self.condition.trigger_code, t1_code,
                 timing.t2_trigger_code, timing.distractor_trigger_code}
        if len(codes) != 4:
            raise ValueError("Condition, T1, T2, and distractor marker codes must be distinct.")
        phase_markers = {
            "base": (timing.distractor_trigger_code, "distractor_onset"),
            "t1": (t1_code, "t1_onset"),
            "t2": (timing.t2_trigger_code, "t2_onset"),
        }
        expected = [(-1, self.condition.trigger_code, "condition_start")]
        for event in self.stimulus_sequence:
            if event.phase not in phase_markers:
                raise ValueError("Distractor-marked streams require base, T1, or T2 events.")
            code, label = phase_markers[event.phase]
            expected.append((event.on_start_frame, code, label))
        actual = [(marker.frame_index, marker.code, marker.label) for marker in self.trigger_events]
        if actual != expected:
            raise ValueError(
                "Distractor-marked streams require condition_start at frame -1 and exactly "
                "one marker at every character onset."
            )
        return self


def event_presentation(run_spec: RunSpec, event: StimulusEvent) -> RolePresentationSpec | None:
    """Resolve T2's source geometry while retaining Oddball authoring rules."""
    if run_spec.presentation is None:
        return None
    if event.phase == "separator" and isinstance(
        run_spec.attentional_blink, AttentionalBlinkRunSpec
    ):
        if run_spec.attentional_blink.isi_presentation is not None:
            return run_spec.attentional_blink.isi_presentation
    if event.phase == "t2" and run_spec.attentional_blink is not None:
        return run_spec.attentional_blink.t2_presentation
    return run_spec.presentation.base if event.role == "base" else run_spec.presentation.oddball
