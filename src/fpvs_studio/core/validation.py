"""Validation helpers for editable authoring state before compilation or launch. These
routines check ProjectFile settings against protocol rules and frame-compatibility
constraints so compiler inputs stay explicit and friendly. The module owns authoring-
time diagnostics, not manifest generation, session execution, or engine timing loops."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, copysign, floor, isclose, isfinite

from fpvs_studio.core.compiler_support import validate_fixation_change
from fpvs_studio.core.condition_timing import (
    effective_condition_base_hz,
    resolve_condition_stream_timing,
)
from fpvs_studio.core.display_geometry import visual_angle_width_cm
from fpvs_studio.core.enums import (
    DutyCycleMode,
    PresentationUnit,
    StimulusModality,
    TextHeightMode,
    ValidationSeverity,
)
from fpvs_studio.core.experiment_categories import validate_experiment_category
from fpvs_studio.core.fixation_planning import (
    max_supported_color_changes,
    milliseconds_to_frames,
    seconds_to_frames,
)
from fpvs_studio.core.frame_validation import (
    FrameValidationError,
    frames_per_stimulus,
    raw_frames_per_stimulus,
    validate_blank_mode_frames,
    validate_sinusoidal_mode_frames,
)
from fpvs_studio.core.image_layout import aperture_grid_issue
from fpvs_studio.core.masking import condition_masking, validate_masking_catch_trials
from fpvs_studio.core.models import (
    AttentionalBlinkSettings,
    AttentionalBlinkStreamSettings,
    Condition,
    DisplayValidationReport,
    FixationTaskSettings,
    ProjectFile,
    ProjectValidationReport,
    StimulusSet,
    ValidationIssue,
)
from fpvs_studio.core.presentation import PresentationRole, resolve_role_presentation
from fpvs_studio.core.template_library import default_template
from fpvs_studio.core.trigger_codes import (
    RESERVED_TRIGGER_CODES,
    event_marker_assignment_error,
    has_detection_markers,
    reserved_assignments,
    reserved_code_message,
    start_code_conflicts,
)

APPROVED_MONITOR_REFRESH_RATES_HZ: tuple[float, ...] = (
    59.94,
    60.0,
    60.02,
    100.0,
    120.0,
    144.0,
    240.0,
)
REFRESH_MEASUREMENT_RELATIVE_TOLERANCE = 0.01


def approved_monitor_refresh_rate(refresh_hz: float) -> float | None:
    """Return the canonical approved rate for an authored value, if any."""

    if not isfinite(refresh_hz) or refresh_hz <= 0:
        return None
    return next(
        (
            candidate
            for candidate in APPROVED_MONITOR_REFRESH_RATES_HZ
            if isclose(refresh_hz, candidate, rel_tol=0.0, abs_tol=1e-6)
        ),
        None,
    )


def measured_refresh_matches_configured(
    configured_hz: float,
    measured_hz: float,
) -> bool:
    """Return whether a measured rate is close enough to the configured target."""

    if approved_monitor_refresh_rate(configured_hz) is None:
        return False
    if not isfinite(measured_hz) or measured_hz <= 0:
        return False
    return isclose(
        configured_hz,
        measured_hz,
        rel_tol=REFRESH_MEASUREMENT_RELATIVE_TOLERANCE,
        abs_tol=0.0,
    )


def nearest_approved_monitor_refresh_rate(measured_hz: float) -> float | None:
    """Return the nearest approved rate when a display measurement is within tolerance."""

    if not isfinite(measured_hz) or measured_hz <= 0:
        return None
    nearest = min(
        APPROVED_MONITOR_REFRESH_RATES_HZ,
        key=lambda candidate: abs(candidate - measured_hz),
    )
    return nearest if measured_refresh_matches_configured(nearest, measured_hz) else None


def approved_monitor_refresh_rates_text() -> str:
    """Return the approved rates as compact user-facing text."""

    values = [f"{rate:g}" for rate in APPROVED_MONITOR_REFRESH_RATES_HZ]
    return f"{', '.join(values[:-1])}, or {values[-1]} Hz"


@dataclass(frozen=True)
class ConditionFixationGuidance:
    """Read-only condition-level fixation feasibility guidance for the GUI."""

    condition_id: str
    condition_name: str
    total_cycles: int
    total_frames: int
    condition_duration_seconds: float
    estimated_max_color_changes_per_condition: int
    recommended_max_color_changes_per_condition: int


@dataclass(frozen=True)
class StimulusRepeatRoleGuidance:
    """Read-only condition-role stimulus repeat balance guidance."""

    condition_id: str
    condition_name: str
    role: str
    modality: StimulusModality
    presentation_count: int
    image_count: int
    target_repeats_per_image: int
    recommended_minimum_images: int
    min_repeats_per_image: int
    max_repeats_per_image: int
    evenly_distributed: bool
    balanced_schedule: bool = True


def duration_based_fixation_change_cap(condition_duration_seconds: float) -> int:
    """Return the conservative fixation change cap derived from condition duration."""

    return max(1, floor(condition_duration_seconds * 15 / 120))


def validate_display_refresh(
    refresh_hz: float,
    *,
    duty_cycle_mode: DutyCycleMode | None = None,
    base_hz: float | None = None,
    oddball_every_n: int | None = None,
) -> DisplayValidationReport:
    """Resolve requested FPVS timing and report exact or approximate compatibility."""

    template = default_template()
    base_rate = base_hz if base_hz is not None else template.base_hz
    frames_per_cycle_raw = raw_frames_per_stimulus(refresh_hz, base_rate)
    if oddball_every_n is not None and (type(oddball_every_n) is not int or oddball_every_n < 1):
        raise FrameValidationError("Oddball interval must be a positive integer.")
    errors: list[str] = []
    warnings: list[str] = []
    frames_per_cycle: int | None = None
    timing_is_exact = False
    realized_base_hz: float | None = None
    requested_oddball_hz = base_rate / oddball_every_n if oddball_every_n is not None else None
    realized_oddball_hz: float | None = None
    compatible = True

    if approved_monitor_refresh_rate(refresh_hz) is None:
        compatible = False
        errors.append(
            "Monitor refresh rate must be an approved value: "
            f"{approved_monitor_refresh_rates_text()}."
        )

    try:
        frames_per_cycle = frames_per_stimulus(refresh_hz, base_rate)
    except FrameValidationError as exc:
        compatible = False
        errors.append(str(exc))

    if frames_per_cycle is not None:
        timing_is_exact = isclose(
            frames_per_cycle_raw,
            frames_per_cycle,
            abs_tol=1e-6,
        )
        realized_base_hz = refresh_hz / frames_per_cycle
        if oddball_every_n is not None:
            realized_oddball_hz = realized_base_hz / oddball_every_n
        if not timing_is_exact:
            oddball_detail = (
                f" and {realized_oddball_hz:.6g} Hz oddball timing"
                if realized_oddball_hz is not None
                else ""
            )
            warnings.append(
                "Approximate frame timing: "
                f"{refresh_hz:g} Hz / {base_rate:g} Hz = {frames_per_cycle_raw:.6g} "
                f"frames. Using {frames_per_cycle} whole frames realizes "
                f"{realized_base_hz:.6g} Hz base timing{oddball_detail}. "
                "Dropped or late frames are reported separately by runtime timing QC."
            )

    if compatible and duty_cycle_mode == DutyCycleMode.BLANK_50 and frames_per_cycle is not None:
        try:
            validate_blank_mode_frames(frames_per_cycle)
        except FrameValidationError as exc:
            compatible = False
            errors.append(str(exc))
    if compatible and duty_cycle_mode == DutyCycleMode.SINUSOIDAL and frames_per_cycle is not None:
        try:
            validate_sinusoidal_mode_frames(frames_per_cycle)
        except FrameValidationError as exc:
            compatible = False
            errors.append(str(exc))

    return DisplayValidationReport(
        refresh_hz=refresh_hz,
        base_hz=base_rate,
        duty_cycle_mode=duty_cycle_mode,
        frames_per_cycle_raw=frames_per_cycle_raw,
        frames_per_cycle=frames_per_cycle,
        timing_is_exact=timing_is_exact,
        realized_base_hz=realized_base_hz,
        oddball_every_n=oddball_every_n,
        requested_oddball_hz=requested_oddball_hz,
        realized_oddball_hz=realized_oddball_hz,
        compatible=compatible,
        errors=errors,
        warnings=warnings,
    )


def fixation_response_window_issue(settings: FixationTaskSettings) -> ValidationIssue | None:
    window = settings.response_window_seconds
    if (isinstance(window, bool) or not isinstance(window, (int, float))
            or not isfinite(window) or window <= 0):
        return ValidationIssue(
            location="settings.fixation_task.response_window_seconds",
            message="Fixation response window must be finite and greater than 0 seconds.",
        )
    return None


def validate_fixation_settings(settings: FixationTaskSettings) -> list[ValidationIssue]:
    """Return user-facing fixation-task validation issues."""

    issues: list[ValidationIssue] = []
    max_changes = (settings.target_count_max if settings.target_count_mode == "randomized"
                   else settings.changes_per_sequence)
    if settings.enabled and (settings.peripheral or max_changes):
        try:
            validate_fixation_change(settings.base_color, settings.target_color)
        except ValueError as exc:
            issues.append(ValidationIssue(
                location="settings.fixation_task.target_color", message=str(exc),
            ))
    if not settings.show_cross and (
        settings.enabled or settings.accuracy_task_enabled or settings.participant_tutorial_enabled
    ):
        issues.append(
            ValidationIssue(
                location="settings.fixation_task.show_cross",
                message=(
                    "Hidden fixation crosses cannot have color changes, responses or tutorials."
                ),
            )
        )
    if settings.enabled and settings.target_duration_ms <= 0:
        issues.append(
            ValidationIssue(
                location="settings.fixation_task.target_duration_ms",
                message=(
                    "Target duration must be greater than 0 ms when the fixation task is enabled."
                ),
            )
        )
    if settings.accuracy_task_enabled and not settings.enabled:
        issues.append(
            ValidationIssue(
                location="settings.fixation_task.accuracy_task_enabled",
                message="Fixation task must be enabled when the fixation accuracy task is enabled.",
            )
        )
    window_issue = fixation_response_window_issue(settings)
    if window_issue is not None:
        issues.append(window_issue)
    if not settings.response_key.strip():
        issues.append(
            ValidationIssue(
                location="settings.fixation_task.response_key",
                message="Fixation response key may not be blank.",
            )
        )
    if settings.target_count_mode == "randomized":
        if settings.target_count_min > settings.target_count_max:
            issues.append(
                ValidationIssue(
                    location="settings.fixation_task",
                    message=(
                        "Fixation target_count_min must be less than or equal to target_count_max."
                    ),
                )
            )
        if (
            settings.no_immediate_repeat_count
            and settings.target_count_min == settings.target_count_max
        ):
            issues.append(
                ValidationIssue(
                    location="settings.fixation_task",
                    message=(
                        "Randomized color changes per condition (target counts) require "
                        "min/max to differ when no immediate repeat is enabled."
                    ),
                )
            )
    if settings.changes_per_sequence < 0:
        issues.append(
            ValidationIssue(
                location="settings.fixation_task.changes_per_sequence",
                message="Color changes per condition must be non-negative.",
            )
        )
    return issues


def presentation_clipping_warnings(project: ProjectFile) -> list[ValidationIssue]:
    """Warn for image boxes and text bounds resolvable without renderer font metrics."""

    issues: list[ValidationIssue] = []
    stimulus_sets = {item.set_id: item for item in project.stimulus_sets}
    for condition in project.conditions:
        role_sets: dict[PresentationRole, StimulusSet | None] = {
            "base": stimulus_sets.get(condition.base_stimulus_set_id),
            "oddball": stimulus_sets.get(condition.oddball_stimulus_set_id),
        }
        for role, stimulus_set in role_sets.items():
            if stimulus_set is None:
                continue
            settings = resolve_role_presentation(
                project.settings.presentation,
                condition.presentation,
                role,
            )
            if stimulus_set.modality == StimulusModality.IMAGE:
                if stimulus_set.resolution is None:
                    continue
                width_px, height_px = _image_box_size_px(
                    project,
                    settings.image_geometry.width_degrees,
                    settings.image_geometry.height_degrees,
                    stimulus_set,
                )
                if (
                    width_px > project.settings.display.screen_width_px
                    or height_px > project.settings.display.screen_height_px
                ):
                    issues.append(
                        _presentation_clipping_warning(
                            condition,
                            role,
                            "Image presentation box may extend beyond the configured display.",
                        )
                    )
                continue

            maximum_height = max(settings.text_height.values)
            height_px = _presentation_value_px(
                project,
                maximum_height,
                settings.text_height.unit,
            )
            position = settings.text_position
            x_px = _presentation_value_px(project, position.x, position.unit)
            y_px = _presentation_value_px(project, position.y, position.unit)
            if abs(y_px) + (height_px / 2.0) > (project.settings.display.screen_height_px / 2.0):
                issues.append(
                    _presentation_clipping_warning(
                        condition,
                        role,
                        "Text height and vertical position may extend beyond the configured "
                        "display.",
                    )
                )
            if abs(x_px) > project.settings.display.screen_width_px / 2.0:
                issues.append(
                    _presentation_clipping_warning(
                        condition,
                        role,
                        "Text center is outside the configured horizontal display bounds. "
                        "Full glyph-width clipping is evaluated by the renderer.",
                    )
                )
    return issues


def _presentation_clipping_warning(
    condition: Condition,
    role: str,
    message: str,
) -> ValidationIssue:
    return ValidationIssue(
        location=f"conditions.{condition.condition_id}.presentation.{role}",
        message=message,
        severity=ValidationSeverity.WARNING,
    )


def _image_box_size_px(
    project: ProjectFile,
    width_degrees: float | None,
    height_degrees: float | None,
    stimulus_set: StimulusSet,
) -> tuple[float, float]:
    resolution = stimulus_set.resolution
    if resolution is None:
        return (0.0, 0.0)
    width_px = (
        _presentation_value_px(project, width_degrees, PresentationUnit.DEGREES)
        if width_degrees is not None
        else None
    )
    height_px = (
        _presentation_value_px(project, height_degrees, PresentationUnit.DEGREES)
        if height_degrees is not None
        else None
    )
    if width_px is None:
        assert height_px is not None
        width_px = height_px * resolution.width_px / resolution.height_px
    if height_px is None:
        height_px = width_px * resolution.height_px / resolution.width_px
    return (width_px, height_px)


def _presentation_value_px(
    project: ProjectFile,
    value: float,
    unit: PresentationUnit,
) -> float:
    display = project.settings.display
    if unit == PresentationUnit.WINDOW_HEIGHT_FRACTION:
        return value * display.screen_height_px
    if value == 0:
        return 0.0
    physical_cm = visual_angle_width_cm(
        degrees=abs(value),
        viewing_distance_cm=display.viewing_distance_cm,
    )
    return copysign(
        physical_cm * display.screen_width_px / display.screen_width_cm,
        value,
    )


def condition_fixation_guidance(
    project: ProjectFile,
    *,
    refresh_hz: float,
) -> list[ConditionFixationGuidance]:
    """Return condition-level duration and max-feasible fixation guidance."""

    fixation = project.settings.fixation_task
    target_duration_frames = milliseconds_to_frames(
        fixation.target_duration_ms,
        refresh_hz,
    )
    min_gap_frames = milliseconds_to_frames(fixation.min_gap_ms, refresh_hz)
    scored_window = (
        seconds_to_frames(fixation.response_window_seconds, refresh_hz)
        if fixation.accuracy_task_enabled else 0
    )

    guidance_rows: list[ConditionFixationGuidance] = []
    for condition in sorted(project.conditions, key=lambda item: item.order_index):
        timing = resolve_condition_stream_timing(project, condition, refresh_hz)
        total_cycles = timing.total_oddball_cycles
        total_frames = timing.total_frames
        physical_max = max_supported_color_changes(
            response_window_frames=scored_window,
            peripheral=fixation.peripheral is not None,
            total_frames=total_frames,
            target_duration_frames=target_duration_frames,
            min_gap_frames=min_gap_frames,
        )
        duration_cap = duration_based_fixation_change_cap(total_frames / refresh_hz)
        guidance_rows.append(
            ConditionFixationGuidance(
                condition_id=condition.condition_id,
                condition_name=condition.name,
                total_cycles=total_cycles,
                total_frames=total_frames,
                condition_duration_seconds=total_frames / refresh_hz,
                estimated_max_color_changes_per_condition=physical_max,
                recommended_max_color_changes_per_condition=min(physical_max, duration_cap),
            )
        )
    return guidance_rows


def condition_stimulus_repeat_guidance(
    project: ProjectFile, *, refresh_hz: float | None = None,
) -> list[StimulusRepeatRoleGuidance]:
    """Return per-image repeat guidance, including target-pair source exposure."""

    oddball_every_n = project.settings.protocol.oddball_every_n
    stimulus_sets = {item.set_id: item for item in project.stimulus_sets}
    target_repeats = project.settings.condition_defaults.target_repeats_per_image
    guidance_rows: list[StimulusRepeatRoleGuidance] = []
    known_refresh = refresh_hz if refresh_hz is not None else (
        project.settings.display.preferred_refresh_hz
    )

    for condition in sorted(project.conditions, key=lambda item: item.order_index):
        balanced_schedule = not isinstance(
            condition.attentional_blink, AttentionalBlinkStreamSettings
        )
        oddball_presentations = (
            condition.oddball_cycle_repeats_per_sequence * condition.sequence_count
        )
        if condition.stream_duration_seconds is not None:
            if known_refresh is None:
                continue
            try:
                oddball_presentations = resolve_condition_stream_timing(
                    project, condition, known_refresh,
                ).total_oddball_cycles
            except ValueError:
                continue
        role_presentations = {
            "base": oddball_presentations * (oddball_every_n - 1),
            "oddball": oddball_presentations,
        }
        if condition.special_condition is not None:
            recipe = condition.special_condition
            role_presentations = {
                "base": recipe.image_count - recipe.target_trials,
                "oddball": recipe.target_trials,
            }
        role_set_ids = {
            "base": condition.base_stimulus_set_id,
            "oddball": condition.oddball_stimulus_set_id,
        }
        if condition.attentional_blink is not None:
            if isinstance(condition.attentional_blink, AttentionalBlinkStreamSettings):
                ab = condition.attentional_blink
                t2_count = ab.target_count - int(ab.omit_first_t2)
                role_presentations["base"] = oddball_presentations * (
                    oddball_every_n - ab.target_count - t2_count
                )
                role_presentations["oddball"] = oddball_presentations * ab.target_count
            if (isinstance(condition.attentional_blink, AttentionalBlinkSettings)
                    and condition.attentional_blink.isi_mode == "image"
                    and condition.isi_stimulus_set_id is not None):
                role_presentations["isi"] = oddball_presentations
                role_set_ids["isi"] = condition.isi_stimulus_set_id
            if condition.t2_stimulus_set_id is not None:
                role_presentations["t2"] = oddball_presentations * (
                    condition.attentional_blink.target_count
                    - int(condition.attentional_blink.omit_first_t2)
                    if isinstance(condition.attentional_blink, AttentionalBlinkStreamSettings)
                    else 1
                )
                role_set_ids["t2"] = condition.t2_stimulus_set_id
        for role, presentation_count in role_presentations.items():
            stimulus_set = stimulus_sets.get(role_set_ids[role])
            modality = stimulus_set.modality if stimulus_set is not None else StimulusModality.IMAGE
            image_count = (
                stimulus_set.image_count
                if stimulus_set is not None and modality == StimulusModality.IMAGE
                else stimulus_set.word_count
                if stimulus_set is not None and modality == StimulusModality.WORD
                else 0
            )
            if image_count <= 0:
                min_repeats = 0
                max_repeats = 0
                evenly_distributed = False
            else:
                min_repeats = presentation_count // image_count
                max_repeats = ceil(presentation_count / image_count)
                evenly_distributed = presentation_count % image_count == 0
                if not balanced_schedule:
                    # Character streams sample with replacement; exact identities and
                    # counts are part of the seeded compiled schedule, not this estimate.
                    min_repeats = 0
                    max_repeats = presentation_count
                    evenly_distributed = False
            guidance_rows.append(
                StimulusRepeatRoleGuidance(
                    condition_id=condition.condition_id,
                    condition_name=condition.name,
                    role=role,
                    modality=modality,
                    presentation_count=presentation_count,
                    image_count=image_count,
                    target_repeats_per_image=target_repeats,
                    recommended_minimum_images=ceil(presentation_count / target_repeats),
                    min_repeats_per_image=min_repeats,
                    max_repeats_per_image=max_repeats,
                    evenly_distributed=evenly_distributed,
                    balanced_schedule=balanced_schedule,
                )
            )
    return guidance_rows


def validate_condition_repeat_cycle_consistency(
    project: ProjectFile, *, refresh_hz: float | None = None,
) -> list[ValidationIssue]:
    """Preserve specialized AB/masking count constraints without coupling FPVS lengths."""

    ordered_conditions = sorted(
        (condition for condition in project.conditions
         if condition.attentional_blink is not None
         or condition_masking(project, condition) is not None),
        key=lambda item: item.order_index,
    )
    if len(ordered_conditions) <= 1:
        return []

    first_by_rate: dict[float, Condition] = {}
    issues: list[ValidationIssue] = []
    known_refresh = refresh_hz if refresh_hz is not None else (
        project.settings.display.preferred_refresh_hz
    )

    for condition in ordered_conditions:
        rate = effective_condition_base_hz(project, condition)
        if rate not in first_by_rate:
            first_by_rate[rate] = condition
            continue
        first_condition = first_by_rate[rate]
        if (condition.stream_duration_seconds is not None
                or first_condition.stream_duration_seconds is not None):
            if known_refresh is None:
                first_seconds = first_condition.stream_duration_seconds
                condition_seconds = condition.stream_duration_seconds
                if (first_seconds is None or condition_seconds is None
                        or isclose(first_seconds, condition_seconds, rel_tol=0, abs_tol=1e-9)):
                    continue
            else:
                try:
                    first_timing = resolve_condition_stream_timing(
                        project, first_condition, known_refresh,
                    )
                    timing = resolve_condition_stream_timing(project, condition, known_refresh)
                except ValueError:
                    continue
                if first_timing.total_oddball_cycles == timing.total_oddball_cycles:
                    continue
            issues.append(ValidationIssue(
                location=f"conditions.{condition.condition_id}.stream_duration_seconds",
                message=(
                    "Masking conditions with the same presentation frequency must use "
                    f"matching stream durations: '{first_condition.name}' and '{condition.name}'."
                ),
            ))
            continue
        expected_sequence_count = first_condition.sequence_count
        expected_cycle_repeats = first_condition.oddball_cycle_repeats_per_sequence
        if (
            condition.sequence_count == expected_sequence_count
            and condition.oddball_cycle_repeats_per_sequence == expected_cycle_repeats
        ):
            continue
        issues.append(
            ValidationIssue(
                location=f"conditions.{condition.condition_id}",
                message=(
                    "Condition repeat/cycle settings must match across all conditions. "
                    f"Expected pair from first ordered condition '{first_condition.name}': "
                    f"(Condition Repeats={expected_sequence_count}, "
                    f"Cycles / Condition Repeat={expected_cycle_repeats}). "
                    f"Actual pair for condition '{condition.name}': "
                    f"(Condition Repeats={condition.sequence_count}, "
                    f"Cycles / Condition Repeat={condition.oddball_cycle_repeats_per_sequence}). "
                    "Align all conditions before save/run."
                ),
            )
        )

    return issues


def validate_attentional_blink_condition(
    project: ProjectFile,
    condition: Condition,
    *,
    refresh_hz: float | None = None,
    require_ready_sources: bool = True,
) -> list[str]:
    """Validate the image-only target-pair extension before authoring or compilation."""
    settings = condition.attentional_blink
    if settings is None:
        return []
    if isinstance(settings, AttentionalBlinkStreamSettings):
        return _validate_attentional_blink_stream_condition(
            project, condition, settings, refresh_hz=refresh_hz
        )
    from fpvs_studio.core.attentional_blink import (
        SlotRole,
        describe_attentional_blink,
        preview_attentional_blink,
    )

    errors: list[str] = []
    if condition.duty_cycle_mode != DutyCycleMode.CONTINUOUS:
        errors.append("Attentional blink requires Continuous Images presentation.")
    if project.settings.protocol.oddball_every_n < 2:
        errors.append("Attentional blink needs at least one Base slot before the target pair.")
    stimulus_sets = {item.set_id: item for item in project.stimulus_sets}
    for role, set_id in (
        ("Base", condition.base_stimulus_set_id),
        ("T1", condition.oddball_stimulus_set_id),
        ("T2", condition.t2_stimulus_set_id),
        *(([("ISI", condition.isi_stimulus_set_id)]) if settings.isi_mode == "image" else []),
    ):
        stimulus_set = stimulus_sets.get(set_id) if set_id is not None else None
        if stimulus_set is None:
            errors.append(f"Choose a {role} image folder for attentional blink.")
        elif stimulus_set.modality != StimulusModality.IMAGE:
            errors.append(f"Attentional blink requires images for {role}, not words.")
        elif require_ready_sources and (
            stimulus_set.image_count <= 0 or stimulus_set.source_dir is None
        ):
            errors.append(f"The {role} image source must contain imported images.")
        elif require_ready_sources and stimulus_set.resolution is None:
            errors.append(f"The {role} image source needs a known uniform resolution.")
    reserved_codes = {item.trigger_code for item in project.conditions}
    reserved_codes.add(project.settings.triggers.oddball_trigger_code)
    if settings.t2_trigger_code in reserved_codes:
        errors.append("T2 marker must differ from the condition-start and T1/oddball markers.")
    base_role: SlotRole = "base"
    roles: tuple[SlotRole, ...] = (
        (base_role,) * (project.settings.protocol.oddball_every_n - 1) + ("target_pair",)
    )
    try:
        describe_attentional_blink(
            roles, base_hz=project.settings.protocol.base_hz,
            t1_ms=settings.t1_duration_ms, isi_ms=settings.isi_ms,
        )
        if refresh_hz is not None:
            preview_attentional_blink(
                roles, base_hz=project.settings.protocol.base_hz, refresh_hz=refresh_hz,
                t1_ms=settings.t1_duration_ms, isi_ms=settings.isi_ms,
            )
    except ValueError as error:
        errors.append(str(error))
    return errors


def _validate_attentional_blink_stream_condition(
    project: ProjectFile,
    condition: Condition,
    settings: AttentionalBlinkStreamSettings,
    *,
    refresh_hz: float | None,
) -> list[str]:
    from fpvs_studio.core.attentional_blink_stream import (
        attentional_blink_burst_grid,
        describe_attentional_blink_stream,
        preview_attentional_blink_stream,
        validate_attentional_blink_stream_symbols,
    )

    errors: list[str] = []
    if condition.duty_cycle_mode != DutyCycleMode.CONTINUOUS:
        errors.append("Letter streams require continuous characters without blank frames.")
    if condition.isi_stimulus_set_id is not None:
        errors.append("Letter streams use intervening digits, not a separate ISI image source.")
    stimulus_sets = {item.set_id: item for item in project.stimulus_sets}
    pools: list[list[str]] = []
    for role, set_id in (
        ("Base", condition.base_stimulus_set_id),
        ("T1", condition.oddball_stimulus_set_id),
        ("T2", condition.t2_stimulus_set_id),
    ):
        source = stimulus_sets.get(set_id) if set_id else None
        if source is None or source.modality != StimulusModality.WORD:
            errors.append(f"Choose a native character pool for {role}.")
        else:
            pools.append(source.words)
    if len(pools) == 3:
        try:
            validate_attentional_blink_stream_symbols(*pools)
        except ValueError as error:
            errors.append(str(error))
    roles: tuple[PresentationRole, ...] = ("base", "oddball")
    presentations = [
        resolve_role_presentation(project.settings.presentation, condition.presentation, role)
        for role in roles
    ]
    heights = [item.text_height for item in presentations]
    if any(height.mode != TextHeightMode.FIXED for height in heights) or heights[0] != heights[1]:
        errors.append(
            "Letter streams require the same fixed character size for digits and targets."
        )
    reserved_codes = {item.trigger_code for item in project.conditions}
    reserved_codes.add(project.settings.triggers.oddball_trigger_code)
    if settings.t2_trigger_code in reserved_codes:
        errors.append("T2 marker must differ from the condition-start and T1/oddball markers.")
    all_target_codes = reserved_codes | {
        item.attentional_blink.t2_trigger_code for item in project.conditions
        if item.attentional_blink is not None
    }
    if settings.distractor_trigger_code in all_target_codes:
        errors.append("Distractor marker must differ from all condition-start, T1, and T2 markers.")
    protocol = project.settings.protocol
    if any(item.trigger_code == project.settings.triggers.oddball_trigger_code
           for item in project.conditions):
        errors.append("Condition-start markers must differ from the T1 marker in letter streams.")
    try:
        if any(binding.task_id == "ab-recall" for binding in condition.post_task_bindings):
            if settings.target_count == 1:
                burst_slots, burst_t2_slot = attentional_blink_burst_grid(protocol.base_hz)
                if (protocol.oddball_every_n != burst_slots
                        or settings.t2_slot_index != burst_t2_slot
                        or condition.sequence_count != 1
                        or condition.oddball_cycle_repeats_per_sequence != 1):
                    errors.append(
                        "Target number recall requires one five-second burst with one target "
                        "pair and T2 at three seconds. Apply the burst design to update its timing."
                    )
            elif (condition.sequence_count != 1
                  or condition.oddball_cycle_repeats_per_sequence != 1):
                errors.append("Repeated-target recall requires one burst per condition entry.")
            if len(pools) == 3 and any(
                len(symbol) != 1 or symbol not in "0123456789"
                for pool in pools[1:] for symbol in pool
            ):
                errors.append("Target number recall requires digit targets and letter distractors.")
        describe_attentional_blink_stream(
            base_hz=protocol.base_hz, cycle_slots=protocol.oddball_every_n,
            soa_ms=settings.soa_ms, t2_slot_index=settings.t2_slot_index,
            target_count=settings.target_count,
            target_interval_slots=settings.target_interval_slots,
            omit_first_t2=settings.omit_first_t2,
        )
        if refresh_hz is not None:
            preview_attentional_blink_stream(
                refresh_hz=refresh_hz, base_hz=protocol.base_hz,
                cycle_slots=protocol.oddball_every_n, soa_ms=settings.soa_ms,
                t2_slot_index=settings.t2_slot_index,
                target_count=settings.target_count,
                target_interval_slots=settings.target_interval_slots,
                omit_first_t2=settings.omit_first_t2,
            )
    except ValueError as error:
        errors.append(str(error))
    return errors


def validate_mixed_image_refresh_rates(
    project: ProjectFile, *, refresh_hz: float,
) -> list[ValidationIssue]:
    """Require mixed image presentation frequencies to share an exact display frame grid."""
    sets = {item.set_id: item for item in project.stimulus_sets}
    image_conditions = [
        condition for condition in project.conditions
        if (source := sets.get(condition.base_stimulus_set_id)) is not None
        and source.modality == StimulusModality.IMAGE
    ]
    if len({effective_condition_base_hz(project, item) for item in image_conditions}) < 2:
        return []
    issues: list[ValidationIssue] = []
    for condition in image_conditions:
        rate = effective_condition_base_hz(project, condition)
        report = validate_display_refresh(
            refresh_hz, base_hz=rate, duty_cycle_mode=condition.duty_cycle_mode,
            oddball_every_n=project.settings.protocol.oddball_every_n,
        )
        if not report.compatible or not report.timing_is_exact:
            issues.append(ValidationIssue(
                location=f"conditions.{condition.condition_id}.base_hz",
                message=(
                    f"{condition.name}: {rate:g} Hz does not fit the {refresh_hz:g} Hz display. "
                    "All image presentation rates in a mixed-rate project must use whole "
                    "display frames. Choose a compatible monitor refresh rate or change "
                    "this condition's frequency."
                ),
            ))
    return issues


def validate_project(
    project: ProjectFile, *, refresh_hz: float | None = None
) -> ProjectValidationReport:
    """Validate cross-field project rules with user-friendly issues."""

    issues = validate_experiment_category(project)
    for field, code in reserved_assignments(project).items():
        issues.append(ValidationIssue(location=field, message=reserved_code_message(code)))
    for code, message in start_code_conflicts(project).items():
        if code not in RESERVED_TRIGGER_CODES:
            issues.append(ValidationIssue(location="conditions.trigger_code", message=message))
    triggers = project.settings.triggers
    if (triggers.marker_mode != "standard" or triggers.fixation_lead_in_code is not None
            or has_detection_markers(project)):
        error = event_marker_assignment_error(project)
        if error and all(issue.message != error for issue in issues):
            if triggers.marker_mode != "standard":
                location = "settings.triggers.marker_mode"
            elif triggers.fixation_lead_in_code is not None:
                location = "settings.triggers.fixation_lead_in_code"
            else:
                location = "conditions.special_condition.event_markers"
            issues.append(ValidationIssue(location=location, message=error))
    stimulus_sets = {item.set_id: item for item in project.stimulus_sets}
    task_modules = {item.task_id: item for item in project.task_modules}

    for task in project.task_modules:
        required_prefix = f"stimuli/task-assets/{task.task_id}/"
        for step in task.steps:
            asset_paths = [
                item.image_path for item in step.items if item.image_path is not None
            ] + [
                option.image_path
                for question in step.questions
                for option in question.options
                if option.image_path is not None
            ]
            for image_path in asset_paths:
                if not image_path.startswith(required_prefix):
                    issues.append(
                        ValidationIssue(
                            location=f"task_modules.{task.task_id}.{step.step_id}",
                            message=(
                                f"Task image assets must live beneath '{required_prefix}': "
                                f"{image_path}"
                            ),
                        )
                    )

    if refresh_hz is not None:
        issues.extend(validate_mixed_image_refresh_rates(project, refresh_hz=refresh_hz))
        protocol = project.settings.protocol
        protocol_report = validate_display_refresh(
            refresh_hz,
            base_hz=protocol.base_hz,
            oddball_every_n=protocol.oddball_every_n,
        )
        for error in protocol_report.errors:
            issues.append(
                ValidationIssue(
                    location="settings.protocol.base_hz",
                    message=error,
                )
            )
        for warning in protocol_report.warnings:
            issues.append(
                ValidationIssue(
                    location="settings.protocol.base_hz",
                    message=warning,
                    severity=ValidationSeverity.WARNING,
                )
            )

    issues.extend(validate_fixation_settings(project.settings.fixation_task))
    from fpvs_studio.core.session_ordering import (
        active_saved_condition_order,
        validate_condition_presentation_counts,
    )

    try:
        validate_condition_presentation_counts(project)
    except ValueError as exc:
        issues.append(ValidationIssue(location="conditions.presentation_count", message=str(exc)))
    try:
        active_saved_condition_order(project)
    except ValueError as exc:
        issues.append(ValidationIssue(location="settings.session.saved_condition_order",
                                      message=str(exc)))
    try:
        validate_masking_catch_trials(project, project.conditions, refresh_hz=refresh_hz)
    except ValueError as exc:
        issues.append(ValidationIssue(location="condition_modifiers.masking.catch_trial",
                                      message=str(exc)))
    issues.extend(validate_condition_repeat_cycle_consistency(project, refresh_hz=refresh_hz))
    issues.extend(presentation_clipping_warnings(project))
    for row in condition_stimulus_repeat_guidance(project, refresh_hz=refresh_hz):
        if row.image_count <= 0 or not row.balanced_schedule:
            continue
        role_label = {"base": "Base", "oddball": "Oddball", "t2": "T2", "isi": "ISI"}[row.role]
        item_label = "images" if row.modality == StimulusModality.IMAGE else "words"
        repeat_label = "image" if row.modality == StimulusModality.IMAGE else "word"
        repeat_range = (
            f"{row.min_repeats_per_image}"
            if row.min_repeats_per_image == row.max_repeats_per_image
            else f"{row.min_repeats_per_image}-{row.max_repeats_per_image}"
        )
        if row.image_count < row.recommended_minimum_images:
            issues.append(
                ValidationIssue(
                    location=f"conditions.{row.condition_id}.{row.role}_stimulus_set_id",
                    message=(
                        f"{role_label} stimulus set for condition '{row.condition_name}' has "
                        f"{row.image_count} {item_label}, but "
                        f"{row.recommended_minimum_images} are recommended for <= "
                        f"{row.target_repeats_per_image} repeats/{repeat_label} across "
                        f"{row.presentation_count} presentations. Current scheduling gives "
                        f"{repeat_range} repeats/{repeat_label}."
                    ),
                    severity=ValidationSeverity.WARNING,
                )
            )
        if not row.evenly_distributed:
            issues.append(
                ValidationIssue(
                    location=f"conditions.{row.condition_id}.{row.role}_stimulus_set_id",
                    message=(
                        f"{role_label} presentations for condition '{row.condition_name}' "
                        f"do not divide evenly across {row.image_count} {item_label}; "
                        f"current scheduling gives {repeat_range} repeats/{repeat_label}."
                    ),
                    severity=ValidationSeverity.WARNING,
                )
            )

    for condition in project.conditions:
        if condition.stream_duration_seconds is not None:
            duration_refresh = refresh_hz if refresh_hz is not None else (
                project.settings.display.preferred_refresh_hz
            )
            if duration_refresh is None:
                issues.append(ValidationIssue(
                    location=f"conditions.{condition.condition_id}.stream_duration_seconds",
                    message="Select a monitor refresh rate to validate the stream duration.",
                    severity=ValidationSeverity.WARNING,
                ))
            else:
                try:
                    resolve_condition_stream_timing(project, condition, duration_refresh)
                except ValueError as duration_error:
                    issues.append(ValidationIssue(
                        location=f"conditions.{condition.condition_id}.stream_duration_seconds",
                        message=str(duration_error),
                    ))
        issues.extend(
            ValidationIssue(
                location=f"conditions.{condition.condition_id}.attentional_blink",
                message=message,
            )
            for message in validate_attentional_blink_condition(
                project, condition, refresh_hz=refresh_hz
            )
        )
        if (
            condition.t2_stimulus_set_id is not None
            and condition.t2_stimulus_set_id not in stimulus_sets
        ):
            issues.append(ValidationIssue(
                location=f"conditions.{condition.condition_id}.t2_stimulus_set_id",
                message=f"Condition '{condition.name}' references a missing T2 stimulus set.",
            ))
        for phase_name, bindings in (
            ("pre_task_bindings", condition.pre_task_bindings),
            ("post_task_bindings", condition.post_task_bindings),
        ):
            for binding in bindings:
                if binding.task_id not in task_modules:
                    issues.append(
                        ValidationIssue(
                            location=(
                                f"conditions.{condition.condition_id}.{phase_name}."
                                f"{binding.task_id}"
                            ),
                            message=(
                                f"Condition '{condition.name}' references missing task module "
                                f"'{binding.task_id}'."
                            ),
                        )
                    )
        if not condition.name.strip():
            issues.append(
                ValidationIssue(
                    location=f"conditions.{condition.condition_id}.name",
                    message="Condition name may not be empty.",
                )
        )
        masking = condition_masking(project, condition)
        source = stimulus_sets.get(condition.base_stimulus_set_id)
        aperture = condition.presentation.aperture
        if (aperture or condition.presentation.gaussian_background) and (
            masking is not None or condition.masking_catch
            or condition.attentional_blink is not None
            or (source is not None and source.modality != StimulusModality.IMAGE)
        ):
            field = "aperture" if aperture else "gaussian_background"
            effect = "an aperture" if aperture else "a Gaussian background"
            issues.append(ValidationIssue(
                location=f"conditions.{condition.condition_id}.presentation.{field}",
                message=(
                    f"Choose an image condition without attentional blink or masking "
                    f"to use {effect} in '{condition.name}'."
                ),
            ))
        elif aperture is not None:
            grid_issue = aperture_grid_issue(
                project.settings, condition.presentation, source,
                stimulus_sets.get(condition.oddball_stimulus_set_id),
            )
            if grid_issue:
                issues.append(ValidationIssue(
                    location=f"conditions.{condition.condition_id}.presentation.aperture",
                    message=f"{condition.name}: {grid_issue}",
                ))
        if masking is not None:
            from fpvs_studio.core.compiler_masking import validate_masking_settings

            try:
                validate_masking_settings(
                    project, condition, masking,
                    refresh_hz or project.settings.display.preferred_refresh_hz or 60.0,
                )
            except ValueError as exc:
                issues.append(ValidationIssue(
                    location=f"conditions.{condition.condition_id}.masking", message=str(exc),
                ))
            continue
        if condition.base_stimulus_set_id not in stimulus_sets:
            issues.append(
                ValidationIssue(
                    location=f"conditions.{condition.condition_id}.base_stimulus_set_id",
                    message=(
                        f"Condition '{condition.name}' references missing base stimulus set "
                        f"'{condition.base_stimulus_set_id}'."
                    ),
                )
            )
        if condition.oddball_stimulus_set_id not in stimulus_sets:
            issues.append(
                ValidationIssue(
                    location=f"conditions.{condition.condition_id}.oddball_stimulus_set_id",
                    message=(
                        f"Condition '{condition.name}' references missing oddball stimulus set "
                        f"'{condition.oddball_stimulus_set_id}'."
                    ),
                )
            )

        base_set = stimulus_sets.get(condition.base_stimulus_set_id)
        oddball_set = stimulus_sets.get(condition.oddball_stimulus_set_id)
        if (
            base_set is not None
            and oddball_set is not None
            and base_set.modality != oddball_set.modality
        ):
            issues.append(
                ValidationIssue(
                    location=f"conditions.{condition.condition_id}",
                    message=(
                        f"Condition '{condition.name}' cannot mix base "
                        f"{base_set.modality.value} stimuli with oddball "
                        f"{oddball_set.modality.value} stimuli."
                    ),
                )
            )
            continue
        if (
            condition.duty_cycle_mode == DutyCycleMode.SINUSOIDAL
            and base_set is not None
            and oddball_set is not None
            and base_set.modality == StimulusModality.WORD
        ):
            issues.append(
                ValidationIssue(
                    location=f"conditions.{condition.condition_id}.duty_cycle_mode",
                    message=(
                        f"Condition '{condition.name}' cannot use Contrast Modulation with "
                        "word stimuli; sinusoidal contrast modulation currently supports "
                        "images only."
                    ),
                )
            )
        if (
            base_set is not None
            and oddball_set is not None
            and base_set.modality == StimulusModality.IMAGE
            and base_set.source_dir == oddball_set.source_dir
        ):
            issues.append(
                ValidationIssue(
                    location=f"conditions.{condition.condition_id}",
                    message=(
                        f"Condition '{condition.name}' cannot use the same folder for base "
                        "and oddball images."
                    ),
                )
            )
        if (
            base_set is not None
            and base_set.modality == StimulusModality.IMAGE
            and base_set.image_count <= 0
        ):
            issues.append(
                ValidationIssue(
                    location=f"stimulus_sets.{base_set.set_id}.image_count",
                    message=f"Stimulus set '{base_set.name}' does not contain any imported images.",
                )
            )
        if (
            oddball_set is not None
            and oddball_set.modality == StimulusModality.IMAGE
            and oddball_set.image_count <= 0
        ):
            issues.append(
                ValidationIssue(
                    location=f"stimulus_sets.{oddball_set.set_id}.image_count",
                    message=(
                        f"Stimulus set '{oddball_set.name}' does not contain any imported images."
                    ),
                )
            )
        if (
            base_set is not None
            and base_set.modality == StimulusModality.WORD
            and base_set.word_count <= 0
        ):
            issues.append(
                ValidationIssue(
                    location=f"stimulus_sets.{base_set.set_id}.words",
                    message=f"Stimulus set '{base_set.name}' does not contain any words.",
                )
            )
        if (
            oddball_set is not None
            and oddball_set.modality == StimulusModality.WORD
            and oddball_set.word_count <= 0
        ):
            issues.append(
                ValidationIssue(
                    location=f"stimulus_sets.{oddball_set.set_id}.words",
                    message=f"Stimulus set '{oddball_set.name}' does not contain any words.",
                )
            )
        for role, stimulus_set in (("base", base_set), ("oddball", oddball_set)):
            if stimulus_set is None:
                continue
            if stimulus_set.modality != StimulusModality.IMAGE:
                continue
            role_label = "Base" if role == "base" else "Oddball"
            if stimulus_set.resolution is None:
                issues.append(
                    ValidationIssue(
                        location=f"conditions.{condition.condition_id}.{role}_stimulus_set_id",
                        message=(
                            f"{role_label} stimulus set for condition '{condition.name}' "
                            "requires a known uniform image resolution before launch."
                        ),
                    )
                )

        if refresh_hz is not None:
            display_report = validate_display_refresh(
                refresh_hz,
                duty_cycle_mode=condition.duty_cycle_mode,
                base_hz=effective_condition_base_hz(project, condition),
                oddball_every_n=project.settings.protocol.oddball_every_n,
            )
            for error in display_report.errors:
                if condition.base_hz is None and error in protocol_report.errors:
                    continue
                issues.append(
                    ValidationIssue(
                        location=f"conditions.{condition.condition_id}.duty_cycle_mode",
                        message=error,
                    )
                )

            if condition.base_hz is not None:
                issues.extend(
                    ValidationIssue(
                        location=f"conditions.{condition.condition_id}.base_hz",
                        message=warning,
                        severity=ValidationSeverity.WARNING,
                    )
                    for warning in display_report.warnings
                )

    if not project.conditions:
        issues.append(
            ValidationIssue(
                location="conditions",
                message="Project does not contain any conditions to compile or run.",
                severity=ValidationSeverity.WARNING,
            )
        )

    return ProjectValidationReport(issues=issues)
