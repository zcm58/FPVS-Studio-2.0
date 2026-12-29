"""Regression coverage for the final scored target and authored decimals."""

import random
from fractions import Fraction
from math import ceil

import pytest

from fpvs_studio.core.compiler import CompileError, compile_run_spec
from fpvs_studio.core.compiler_fixation import build_fixation_events
from fpvs_studio.core.contrast_modulation import sinusoidal_contrast_envelope
from fpvs_studio.core.fixation_planning import (
    max_supported_color_changes,
    milliseconds_to_frames,
    required_fixation_frames,
    seconds_to_frames,
)
from fpvs_studio.core.frame_validation import validate_sinusoidal_mode_frames
from fpvs_studio.core.models import FixationTaskSettings


@pytest.mark.parametrize("hz", [59.94, 60, 60.02, 120, 144, 240])
def test_decimal_frame_ceilings(hz):
    rate = Fraction(str(hz))
    for ms in range(1, 5001):
        assert milliseconds_to_frames(ms, hz) == ceil(rate * ms / 1000)
    for hundredths in range(1, 1001):
        assert seconds_to_frames(hundredths / 100, hz) == ceil(rate * hundredths / 100)


@pytest.mark.parametrize("gap_ms", [0, 300, 1500])
def test_response_fits_without_extra_flips(sample_project, sample_project_root, gap_ms):
    condition = sample_project.conditions[0]
    condition.sequence_count = 1
    condition.oddball_cycle_repeats_per_sequence = 42
    sample_project.settings.fixation_task = FixationTaskSettings(
        changes_per_sequence=4, min_gap_ms=gap_ms, target_duration_ms=300,
    )
    for seed in range(12):
        run = compile_run_spec(sample_project, refresh_hz=60,
                               project_root=sample_project_root, random_seed=seed)
        assert run.display.total_frames == 2100
        assert len(run.fixation_events) == 4
        assert run.fixation_events[-1].start_frame + 60 <= run.display.total_frames


def test_explicit_window_cannot_shorten_response(sample_project, sample_project_root):
    sample_project.settings.fixation_task = FixationTaskSettings.model_validate({
        "changes_per_sequence": 1, "min_gap_ms": 0, "target_duration_ms": 300,
        "target_onset_window": {
            "earliest_seconds_before_end": 2, "latest_seconds_before_end": 0.5,
        },
    })
    with pytest.raises(CompileError, match="response window"):
        compile_run_spec(sample_project, refresh_hz=60, project_root=sample_project_root)


@pytest.mark.parametrize("count", [1, 3])
@pytest.mark.parametrize("response", [0, 15, 20])
def test_exact_fit_counts_reserve_only_uncovered_tail(count, response):
    timing = dict(target_duration_frames=10, min_gap_frames=5, response_window_frames=response)
    duration = count * 15 + 5 + max(0, response - 15)
    assert required_fixation_frames(color_change_count=count, **timing) == duration
    assert max_supported_color_changes(total_frames=duration, **timing) == count
    assert max_supported_color_changes(total_frames=duration - 1, **timing) == count - 1
    events = build_fixation_events(
        total_frames=duration, total_event_count=count, rng=random.Random(5), **timing,
    )
    assert [event.start_frame for event in events] == [5 + i * 15 for i in range(count)]
    with pytest.raises(CompileError):
        build_fixation_events(
            total_frames=duration - 1, total_event_count=count, rng=random.Random(5), **timing,
        )


@pytest.mark.parametrize("peripheral,capacity", [(False, 2), (True, 1)])
def test_short_run_capacity_preserves_distinct_changes_and_bar_responses(
    sample_project, sample_project_root, peripheral, capacity,
):
    from fpvs_studio.core.compiler import compile_session_plan
    from fpvs_studio.core.models import PeripheralFixation
    from fpvs_studio.core.validation import condition_fixation_guidance

    condition = sample_project.conditions[0]
    condition.sequence_count = 1
    condition.oddball_cycle_repeats_per_sequence = 2
    task = FixationTaskSettings(
        changes_per_sequence=capacity, min_gap_ms=0, target_duration_ms=333,
        peripheral=PeripheralFixation(layout="border") if peripheral else None,
    )
    sample_project.settings.fixation_task = task
    guidance = condition_fixation_guidance(sample_project, refresh_hz=60)[0]
    assert guidance.estimated_max_color_changes_per_condition == capacity
    task.changes_per_sequence += 1
    with pytest.raises(CompileError, match="do not fit"):
        compile_run_spec(sample_project, refresh_hz=60, project_root=sample_project_root)
    task.target_count_mode = "randomized"
    task.target_count_min, task.target_count_max = capacity, capacity + 1
    for seed in range(8):
        plan = compile_session_plan(
            sample_project, refresh_hz=60, project_root=sample_project_root, random_seed=seed,
        )
        events = plan.ordered_entries()[0].run_spec.fixation_events
        assert len(events) == capacity
        assert events[-1].start_frame + 60 <= 100
        for earlier, later in zip(events, events[1:], strict=False):
            assert later.start_frame > earlier.start_frame + earlier.duration_frames


def test_four_frame_sinusoidal_minimum_matches_the_display_envelope():
    validate_sinusoidal_mode_frames(4)
    assert sinusoidal_contrast_envelope(4) == pytest.approx((0, 0.5, 1, 0.5))
