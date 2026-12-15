"""Validation tests."""

from __future__ import annotations

import pytest

from fpvs_studio.core.enums import (
    DutyCycleMode,
    ImageGeometryMode,
    PresentationUnit,
    StimulusModality,
)
from fpvs_studio.core.models import (
    ImageGeometrySettings,
    ImageResolution,
    StimulusPresentationOverride,
    TextHeightScheduleSettings,
    TextPositionSettings,
)
from fpvs_studio.core.validation import (
    APPROVED_MONITOR_REFRESH_RATES_HZ,
    approved_monitor_refresh_rate,
    condition_fixation_guidance,
    condition_stimulus_repeat_guidance,
    measured_refresh_matches_configured,
    nearest_approved_monitor_refresh_rate,
    validate_display_refresh,
    validate_project,
)


def test_refresh_validation_accepts_supported_refresh_rate() -> None:
    report = validate_display_refresh(60.0, duty_cycle_mode=DutyCycleMode.CONTINUOUS)

    assert report.compatible is True
    assert report.frames_per_cycle == 10
    assert report.timing_is_exact is True
    assert report.realized_base_hz == 6.0
    assert report.errors == []
    assert report.warnings == []


def test_refresh_validation_accepts_144hz_as_exact() -> None:
    report = validate_display_refresh(
        144.0,
        duty_cycle_mode=DutyCycleMode.CONTINUOUS,
        base_hz=6.0,
        oddball_every_n=6,
    )

    assert report.compatible is True
    assert report.frames_per_cycle == 24
    assert report.timing_is_exact is True
    assert report.realized_oddball_hz == 1.0
    assert report.warnings == []


def test_refresh_validation_accepts_5994hz_with_realized_rate_warning() -> None:
    report = validate_display_refresh(
        59.94,
        duty_cycle_mode=DutyCycleMode.CONTINUOUS,
        base_hz=6.0,
        oddball_every_n=6,
    )

    assert report.compatible is True
    assert report.frames_per_cycle == 10
    assert report.timing_is_exact is False
    assert report.realized_base_hz == 5.994
    assert report.realized_oddball_hz == 0.999
    assert report.errors == []
    assert "Approximate frame timing" in report.warnings[0]


def test_refresh_validation_accepts_6002hz_with_realized_rate_warning() -> None:
    report = validate_display_refresh(
        60.02,
        duty_cycle_mode=DutyCycleMode.CONTINUOUS,
        base_hz=6.0,
        oddball_every_n=5,
    )

    assert report.compatible is True
    assert report.frames_per_cycle == 10
    assert report.timing_is_exact is False
    assert report.requested_oddball_hz == 1.2
    assert report.realized_base_hz == pytest.approx(6.002)
    assert report.realized_oddball_hz == pytest.approx(1.2004)
    assert report.errors == []
    assert "Approximate frame timing" in report.warnings[0]


def test_100hz_stream_distinguishes_whole_frame_timing_from_drops() -> None:
    exact = validate_display_refresh(100, base_hz=5, oddball_every_n=5)
    assert exact.compatible and exact.timing_is_exact
    assert exact.frames_per_cycle == 20
    assert exact.realized_oddball_hz == 1
    assert not exact.warnings

    rounded = validate_display_refresh(100, base_hz=6, oddball_every_n=5)
    assert rounded.compatible and not rounded.timing_is_exact
    assert rounded.frames_per_cycle == 17
    assert rounded.realized_base_hz == pytest.approx(100 / 17)
    assert rounded.realized_oddball_hz == pytest.approx(100 / 85)
    assert "17 whole frames" in rounded.warnings[0]
    blank = validate_display_refresh(100, base_hz=6, duty_cycle_mode=DutyCycleMode.BLANK_50)
    assert not blank.compatible and "even number" in blank.errors[0]


def test_approved_monitor_refresh_rates_are_canonical() -> None:
    assert APPROVED_MONITOR_REFRESH_RATES_HZ == (59.94, 60.0, 60.02, 100.0, 120.0, 144.0, 240.0)
    assert approved_monitor_refresh_rate(60.0) == 60.0
    assert approved_monitor_refresh_rate(60.02) == 60.02
    assert approved_monitor_refresh_rate(144.0) == 144.0
    assert approved_monitor_refresh_rate(75.0) is None


def test_measured_refresh_selects_nearest_approved_rate_within_tolerance() -> None:
    assert nearest_approved_monitor_refresh_rate(59.94) == 59.94
    assert nearest_approved_monitor_refresh_rate(60.0) == 60.0
    assert nearest_approved_monitor_refresh_rate(60.018) == 60.02
    assert nearest_approved_monitor_refresh_rate(143.8) == 144.0
    assert nearest_approved_monitor_refresh_rate(75.0) is None
    assert measured_refresh_matches_configured(144.0, 143.8) is True
    assert measured_refresh_matches_configured(240.0, 60.0) is False


def test_refresh_validation_rejects_unapproved_refresh_rate() -> None:
    report = validate_display_refresh(75.0, duty_cycle_mode=DutyCycleMode.CONTINUOUS)

    assert report.compatible is False
    assert "approved value" in report.errors[0]


def test_refresh_validation_rejects_sub_frame_base_rate() -> None:
    report = validate_display_refresh(
        60.0,
        duty_cycle_mode=DutyCycleMode.CONTINUOUS,
        base_hz=120.0,
    )

    assert report.compatible is False
    assert report.frames_per_cycle is None
    assert "at least one display frame" in report.errors[0]


def test_refresh_validation_rejects_blank_50_on_odd_frame_cycles() -> None:
    report = validate_display_refresh(
        60.0,
        duty_cycle_mode=DutyCycleMode.BLANK_50,
        base_hz=4.0,
    )

    assert report.compatible is False
    assert any("blank_50" in message for message in report.errors)


def test_refresh_validation_rejects_degenerate_sinusoidal_cycle() -> None:
    report = validate_display_refresh(
        60.0,
        duty_cycle_mode=DutyCycleMode.SINUSOIDAL,
        base_hz=20.0,
    )

    assert report.compatible is False
    assert any("at least 4 frames" in message for message in report.errors)


def test_project_validation_requires_neutral_gray_for_sinusoidal_mode(sample_project) -> None:
    sample_project.conditions[0].duty_cycle_mode = DutyCycleMode.SINUSOIDAL

    report = validate_project(sample_project)

    assert report.is_valid is False
    assert any(
        issue.location == "settings.display.background_color"
        and "Neutral Gray (#808080)" in issue.message
        for issue in report.issues
    )


def test_project_validation_rejects_sinusoidal_word_condition(sample_project) -> None:
    for index, stimulus_set in enumerate(sample_project.stimulus_sets):
        sample_project.stimulus_sets[index] = stimulus_set.model_copy(
            update={
                "modality": StimulusModality.WORD,
                "source_dir": None,
                "resolution": None,
                "image_count": 0,
                "words": ["word"],
            }
        )
    sample_project.settings.display.background_color = "#808080"
    sample_project.conditions[0].duty_cycle_mode = DutyCycleMode.SINUSOIDAL

    report = validate_project(sample_project)

    assert report.is_valid is False
    assert any(
        issue.location == "conditions.faces.duty_cycle_mode"
        and "currently supports images only" in issue.message
        for issue in report.issues
    )


def test_project_validation_accepts_different_square_source_resolutions(sample_project) -> None:
    sample_project.stimulus_sets[1].resolution = ImageResolution(width_px=512, height_px=512)

    report = validate_project(sample_project)

    assert report.is_valid is True
    assert not any("non-square" in issue.message for issue in report.issues)


def test_project_validation_accepts_uniform_rectangular_source_resolution(sample_project) -> None:
    sample_project.stimulus_sets[1].resolution = ImageResolution(width_px=512, height_px=384)

    report = validate_project(sample_project)

    assert report.is_valid is True
    assert not any("non-square" in issue.message for issue in report.issues)


def test_project_validation_warns_when_image_box_exceeds_display(sample_project) -> None:
    sample_project.conditions[0].presentation.common = StimulusPresentationOverride(
        image_geometry=ImageGeometrySettings(
            mode=ImageGeometryMode.EXACT_BOX,
            width_degrees=100.0,
            height_degrees=100.0,
        )
    )

    report = validate_project(sample_project)

    assert report.is_valid is True
    assert any(
        issue.location == "conditions.faces.presentation.base"
        and "Image presentation box may extend" in issue.message
        for issue in report.issues
    )


def test_project_validation_warns_when_positioned_text_exceeds_display(sample_project) -> None:
    for index, stimulus_set in enumerate(sample_project.stimulus_sets):
        sample_project.stimulus_sets[index] = stimulus_set.model_copy(
            update={
                "modality": StimulusModality.WORD,
                "source_dir": None,
                "resolution": None,
                "image_count": 0,
                "words": ["word"],
            }
        )
    sample_project.conditions[0].presentation.common = StimulusPresentationOverride(
        text_height=TextHeightScheduleSettings(
            unit=PresentationUnit.WINDOW_HEIGHT_FRACTION,
            values=[0.2],
        ),
        text_position=TextPositionSettings(
            unit=PresentationUnit.WINDOW_HEIGHT_FRACTION,
            x=0.0,
            y=0.49,
        ),
    )

    report = validate_project(sample_project)

    assert report.is_valid is True
    assert any(
        issue.location == "conditions.faces.presentation.oddball"
        and "Text height and vertical position may extend" in issue.message
        for issue in report.issues
    )


def test_project_validation_rejects_same_base_and_oddball_folder(sample_project) -> None:
    sample_project.stimulus_sets[1] = sample_project.stimulus_sets[1].model_copy(
        update={"source_dir": sample_project.stimulus_sets[0].source_dir}
    )

    report = validate_project(sample_project)

    assert report.is_valid is False
    assert any(
        "same folder for base and oddball images" in issue.message for issue in report.issues
    )


def test_stimulus_repeat_guidance_reports_default_v1_presentation_counts(
    sample_project,
) -> None:
    rows = condition_stimulus_repeat_guidance(sample_project)
    rows_by_role = {row.role: row for row in rows}

    base = rows_by_role["base"]
    oddball = rows_by_role["oddball"]

    assert base.presentation_count == 584
    assert base.recommended_minimum_images == 84
    assert base.min_repeats_per_image == 194
    assert base.max_repeats_per_image == 195
    assert base.evenly_distributed is False
    assert oddball.presentation_count == 146
    assert oddball.recommended_minimum_images == 21
    assert oddball.min_repeats_per_image == 48
    assert oddball.max_repeats_per_image == 49
    assert oddball.evenly_distributed is False


def test_project_validation_warns_for_too_few_stimulus_images_without_blocking(
    sample_project,
) -> None:
    report = validate_project(sample_project)

    assert report.is_valid is True
    assert any(issue.severity.value == "warning" for issue in report.issues)
    assert any(
        "Base stimulus set" in issue.message and "84 are recommended for <= 7 repeats/image"
        for issue in report.issues
    )
    assert any(
        "Oddball stimulus set" in issue.message and "21 are recommended for <= 7 repeats/image"
        for issue in report.issues
    )


def test_project_validation_warns_for_uneven_stimulus_repeat_distribution(
    sample_project,
) -> None:
    sample_project.settings.condition_defaults.target_repeats_per_image = 10
    sample_project.stimulus_sets[0].image_count = 100
    sample_project.stimulus_sets[1].image_count = 100

    report = validate_project(sample_project)

    assert report.is_valid is True
    assert not any("are recommended for <=" in issue.message for issue in report.issues)
    assert any(
        "Base presentations" in issue.message and "5-6 repeats/image" in issue.message
        for issue in report.issues
    )
    assert any(
        "Oddball presentations" in issue.message and "1-2 repeats/image" in issue.message
        for issue in report.issues
    )


def test_project_validation_accepts_independent_continuous_condition_lengths(
    multi_condition_project,
):
    multi_condition_project.conditions[1].sequence_count = 3

    report = validate_project(multi_condition_project)

    assert report.is_valid
    durations = condition_fixation_guidance(multi_condition_project, refresh_hz=60)
    assert durations[1].condition_duration_seconds == 3 * durations[0].condition_duration_seconds


def test_project_validation_accepts_independent_condition_cycle_lengths(multi_condition_project):
    multi_condition_project.conditions[2].oddball_cycle_repeats_per_sequence = 120

    report = validate_project(multi_condition_project)

    assert report.is_valid
    durations = condition_fixation_guidance(multi_condition_project, refresh_hz=60)
    assert durations[2].condition_duration_seconds == 100


def test_project_validation_accepts_uniform_condition_repeat_cycle_settings(
    multi_condition_project,
) -> None:
    multi_condition_project.conditions[0].sequence_count = 2
    multi_condition_project.conditions[1].sequence_count = 2
    multi_condition_project.conditions[2].sequence_count = 2
    multi_condition_project.conditions[3].sequence_count = 2
    multi_condition_project.conditions[0].oddball_cycle_repeats_per_sequence = 99
    multi_condition_project.conditions[1].oddball_cycle_repeats_per_sequence = 99
    multi_condition_project.conditions[2].oddball_cycle_repeats_per_sequence = 99
    multi_condition_project.conditions[3].oddball_cycle_repeats_per_sequence = 99

    report = validate_project(multi_condition_project)

    assert report.is_valid is True
    assert not any(
        "Condition repeat/cycle settings must match across all conditions." in issue.message
        for issue in report.issues
    )


def test_condition_fixation_guidance_reports_duration_and_max_feasible_changes(
    sample_project,
) -> None:
    sample_project.conditions[0].sequence_count = 2
    sample_project.conditions[0].oddball_cycle_repeats_per_sequence = 3
    sample_project.settings.fixation_task.target_duration_ms = 250
    sample_project.settings.fixation_task.min_gap_ms = 1000

    guidance_rows = condition_fixation_guidance(sample_project, refresh_hz=60.0)

    assert len(guidance_rows) == 1
    row = guidance_rows[0]
    assert row.condition_name == "Faces"
    assert row.total_cycles == 6
    assert row.total_frames == 300
    assert row.condition_duration_seconds == 5.0
    assert row.estimated_max_color_changes_per_condition == 3
    assert row.recommended_max_color_changes_per_condition == 1


def test_project_validation_ignores_legacy_fixation_max_gap_contract(sample_project) -> None:
    sample_project.settings.fixation_task.min_gap_ms = 3000
    sample_project.settings.fixation_task.max_gap_ms = 1000

    report = validate_project(sample_project)

    assert not any("max_gap_ms" in issue.message for issue in report.issues)
