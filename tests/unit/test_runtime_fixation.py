"""Fixation response scoring tests."""

from __future__ import annotations

import math
from fractions import Fraction

import pytest

from fpvs_studio.core.execution import (
    FixationTargetOnsetRecord,
    FixationTaskSummary,
    ResponseRecord,
)
from fpvs_studio.core.run_spec import FixationEvent
from fpvs_studio.runtime.fixation import build_fixation_task_summary, score_fixation_responses


def test_score_fixation_responses_counts_hit_within_one_second_window() -> None:
    fixation_events = [FixationEvent(event_index=0, start_frame=10, duration_frames=5)]
    responses = [
        ResponseRecord(response_index=0, key="space", frame_index=50, time_s=0.8),
    ]

    fixation_results, scored_responses = score_fixation_responses(
        fixation_events,
        responses,
        response_key="space",
        response_window_frames=60,
    )

    assert fixation_results[0].outcome == "hit"
    assert fixation_results[0].rt_frames == 40
    assert scored_responses[0].matched_event_index == 0
    assert scored_responses[0].outcome == "hit"


def test_score_fixation_responses_counts_miss_when_no_response_in_window() -> None:
    fixation_events = [FixationEvent(event_index=0, start_frame=10, duration_frames=5)]
    responses = [
        ResponseRecord(response_index=0, key="space", frame_index=71, time_s=1.2),
    ]

    fixation_results, scored_responses = score_fixation_responses(
        fixation_events,
        responses,
        response_key="space",
        response_window_frames=60,
    )

    assert fixation_results[0].outcome == "miss"
    assert scored_responses[0].outcome == "false_alarm"
    assert scored_responses[0].correct is False


def test_score_fixation_responses_counts_false_alarm_outside_open_window() -> None:
    fixation_events = [FixationEvent(event_index=0, start_frame=40, duration_frames=5)]
    responses = [ResponseRecord(response_index=0, key="space", frame_index=10, time_s=0.2)]

    fixation_results, scored_responses = score_fixation_responses(
        fixation_events,
        responses,
        response_key="space",
        response_window_frames=60,
    )

    assert fixation_results[0].outcome == "miss"
    assert scored_responses[0].matched_event_index is None
    assert scored_responses[0].outcome == "false_alarm"
    assert scored_responses[0].correct is False


def test_score_fixation_responses_uses_only_first_response_per_target_window() -> None:
    fixation_events = [FixationEvent(event_index=0, start_frame=20, duration_frames=4)]
    responses = [
        ResponseRecord(response_index=0, key="space", frame_index=21, time_s=0.35),
        ResponseRecord(response_index=1, key="space", frame_index=22, time_s=0.37),
    ]

    fixation_results, scored_responses = score_fixation_responses(
        fixation_events,
        responses,
        response_key="space",
        response_window_frames=60,
    )

    assert fixation_results[0].response_frame == 21
    assert scored_responses[0].outcome == "hit"
    assert scored_responses[1].outcome == "false_alarm"
    assert scored_responses[1].correct is False


@pytest.mark.parametrize("update", [
    {"hit_count": True},
    {"false_alarm_count": 1.0},
    {"miss_count": 0},
    {"total_targets": 1, "hit_count": 2, "miss_count": 0, "accuracy_percent": 200},
    {"accuracy_percent": 80.0},
    {"mean_rt_ms": None},
    {"mean_rt_ms": float("inf")},
    {"hit_count": 0, "miss_count": 3, "accuracy_percent": 0.0},
])
def test_saved_fixation_summary_rejects_inconsistent_results(update) -> None:
    metrics = dict(total_targets=3, hit_count=1, miss_count=2, false_alarm_count=0,
                   accuracy_percent=100 / 3, mean_rt_ms=250.0)
    summary = FixationTaskSummary.model_validate(metrics)
    assert FixationTaskSummary.model_validate_json(summary.model_dump_json()) == summary
    with pytest.raises(ValueError):
        FixationTaskSummary.model_validate({**metrics, **update})


def test_fixation_task_summary_computes_mean_rt_from_hits_only() -> None:
    fixation_events = [
        FixationEvent(event_index=0, start_frame=0, duration_frames=5),
        FixationEvent(event_index=1, start_frame=100, duration_frames=5),
        FixationEvent(event_index=2, start_frame=200, duration_frames=5),
    ]
    responses = [
        ResponseRecord(response_index=0, key="space", frame_index=12, time_s=0.2),
        ResponseRecord(response_index=1, key="space", frame_index=130, time_s=0.6),
        ResponseRecord(response_index=2, key="space", frame_index=270, time_s=1.2),
    ]
    fixation_results, scored_responses = score_fixation_responses(
        fixation_events,
        responses,
        response_key="space",
        response_window_frames=60,
    )
    summary = build_fixation_task_summary(
        fixation_results,
        scored_responses,
        refresh_hz=60.0,
    )

    assert summary.total_targets == 3
    assert summary.hit_count == 2
    assert summary.miss_count == 1
    assert summary.false_alarm_count == 1
    assert summary.accuracy_percent == pytest.approx((2 / 3) * 100.0)
    assert summary.mean_rt_ms == 350.0


def test_timestamp_scoring_uses_actual_onset_and_response_times_after_dropped_frames() -> None:
    fixation_events = [FixationEvent(event_index=0, start_frame=10, duration_frames=5)]
    responses = [
        ResponseRecord(response_index=0, key="space", frame_index=80, time_s=1.4),
    ]

    fixation_results, scored_responses = score_fixation_responses(
        fixation_events,
        responses,
        response_key="space",
        response_window_frames=60,
        fixation_target_onsets=[
            FixationTargetOnsetRecord(event_index=0, frame_index=10, time_s=1.0)
        ],
        refresh_hz=60.0,
    )
    summary = build_fixation_task_summary(
        fixation_results,
        scored_responses,
        refresh_hz=60.0,
    )

    assert fixation_results[0].outcome == "hit"
    assert fixation_results[0].target_onset_time_s == 1.0
    assert fixation_results[0].rt_frames == 70
    assert fixation_results[0].rt_s == pytest.approx(0.4)
    assert scored_responses[0].rt_s == pytest.approx(0.4)
    assert summary.mean_rt_ms == pytest.approx(400.0)


@pytest.mark.parametrize("rate, frames, onset", [
    (60, 60, 0.128), (60, 60, 0.118), (60.02, 61, 0.015), (59.94, 60, 0.021),
])
def test_timestamp_window_excludes_its_exact_decimal_endpoint(rate, frames, onset):
    end = float(Fraction(str(onset)) + frames / Fraction(str(rate)))
    event = FixationEvent(event_index=0, start_frame=1, duration_frames=5)
    flip = FixationTargetOnsetRecord(event_index=0, frame_index=1, time_s=onset)
    for time, hit in ((math.nextafter(end, -math.inf), True), (end, False),
                      (math.nextafter(end, math.inf), False)):
        press = ResponseRecord(response_index=0, key="space", frame_index=1 + frames, time_s=time)
        events, responses = score_fixation_responses(
            [event], [press], response_key="space", response_window_frames=frames,
            fixation_target_onsets=[flip], refresh_hz=rate,
        )
        assert events[0].responded is hit
        assert responses[0].outcome == ("hit" if hit else "false_alarm")


@pytest.mark.parametrize("time", [math.inf, math.nan, True])
def test_invalid_times_cannot_change_hits_into_misses_or_fall_back_to_frames(time):
    with pytest.raises(ValueError):
        FixationTargetOnsetRecord(event_index=0, frame_index=1, time_s=time)
    with pytest.raises(ValueError):
        ResponseRecord(response_index=0, key="space", frame_index=3, time_s=time)


def test_timestamp_scoring_marks_time_outside_window_as_false_alarm() -> None:
    fixation_events = [FixationEvent(event_index=0, start_frame=10, duration_frames=5)]
    responses = [
        ResponseRecord(response_index=0, key="space", frame_index=20, time_s=3.1),
    ]

    fixation_results, scored_responses = score_fixation_responses(
        fixation_events,
        responses,
        response_key="space",
        response_window_frames=60,
        fixation_target_onsets=[
            FixationTargetOnsetRecord(event_index=0, frame_index=10, time_s=2.0)
        ],
        refresh_hz=60.0,
    )

    assert fixation_results[0].outcome == "miss"
    assert fixation_results[0].target_onset_time_s == 2.0
    assert scored_responses[0].outcome == "false_alarm"
    assert scored_responses[0].rt_s is None


def test_timestamp_scoring_uses_earliest_hardware_response_per_target() -> None:
    fixation_events = [FixationEvent(event_index=0, start_frame=10, duration_frames=5)]
    responses = [
        ResponseRecord(response_index=0, key="space", frame_index=24, time_s=0.4),
        ResponseRecord(response_index=1, key="space", frame_index=23, time_s=0.3),
    ]

    fixation_results, scored_responses = score_fixation_responses(
        fixation_events,
        responses,
        response_key="space",
        response_window_frames=60,
        fixation_target_onsets=[
            FixationTargetOnsetRecord(event_index=0, frame_index=10, time_s=0.1)
        ],
        refresh_hz=60.0,
    )

    assert fixation_results[0].response_time_s == 0.3
    assert scored_responses[0].outcome == "false_alarm"
    assert scored_responses[1].outcome == "hit"


def test_timestamp_scoring_accepts_final_response_captured_after_last_stimulus_frame() -> None:
    fixation_events = [FixationEvent(event_index=0, start_frame=590, duration_frames=5)]
    responses = [
        ResponseRecord(response_index=0, key="space", frame_index=660, time_s=10.2),
    ]

    fixation_results, scored_responses = score_fixation_responses(
        fixation_events,
        responses,
        response_key="space",
        response_window_frames=60,
        fixation_target_onsets=[
            FixationTargetOnsetRecord(event_index=0, frame_index=590, time_s=9.9)
        ],
        refresh_hz=60.0,
    )

    assert fixation_results[0].outcome == "hit"
    assert fixation_results[0].rt_s == pytest.approx(0.3)
    assert scored_responses[0].outcome == "hit"


def test_timestamp_scoring_falls_back_atomically_when_an_onset_is_missing() -> None:
    fixation_events = [
        FixationEvent(event_index=0, start_frame=10, duration_frames=5),
        FixationEvent(event_index=1, start_frame=100, duration_frames=5),
    ]
    responses = [
        ResponseRecord(response_index=0, key="space", frame_index=80, time_s=1.4),
    ]

    fixation_results, scored_responses = score_fixation_responses(
        fixation_events,
        responses,
        response_key="space",
        response_window_frames=60,
        fixation_target_onsets=[
            FixationTargetOnsetRecord(event_index=0, frame_index=10, time_s=1.0)
        ],
        refresh_hz=60.0,
    )

    assert [result.outcome for result in fixation_results] == ["miss", "miss"]
    assert all(result.target_onset_time_s is None for result in fixation_results)
    assert scored_responses[0].outcome == "false_alarm"
    assert scored_responses[0].rt_s is None


def test_aborted_run_excludes_unpresented_targets_and_keeps_presented_timestamp_scoring() -> None:
    fixation_events = [
        FixationEvent(event_index=0, start_frame=10, duration_frames=5),
        FixationEvent(event_index=1, start_frame=100, duration_frames=5),
    ]
    responses = [
        ResponseRecord(response_index=0, key="space", frame_index=20, time_s=1.25),
    ]

    fixation_results, scored_responses = score_fixation_responses(
        fixation_events,
        responses,
        response_key="space",
        response_window_frames=60,
        fixation_target_onsets=[
            FixationTargetOnsetRecord(event_index=0, frame_index=10, time_s=1.0)
        ],
        refresh_hz=60.0,
        completed_frames=50,
    )

    assert [result.event_index for result in fixation_results] == [0]
    assert fixation_results[0].outcome == "hit"
    assert fixation_results[0].rt_s == pytest.approx(0.25)
    assert scored_responses[0].outcome == "hit"


def test_timestamp_scoring_falls_back_when_task_response_time_is_missing() -> None:
    fixation_events = [FixationEvent(event_index=0, start_frame=10, duration_frames=5)]
    responses = [
        ResponseRecord(response_index=0, key="space", frame_index=20, time_s=None),
    ]

    fixation_results, scored_responses = score_fixation_responses(
        fixation_events,
        responses,
        response_key="space",
        response_window_frames=60,
        fixation_target_onsets=[
            FixationTargetOnsetRecord(event_index=0, frame_index=10, time_s=1.0)
        ],
        refresh_hz=60.0,
    )

    assert fixation_results[0].outcome == "hit"
    assert fixation_results[0].rt_frames == 10
    assert fixation_results[0].target_onset_time_s is None
    assert fixation_results[0].rt_s is None
    assert scored_responses[0].outcome == "hit"


@pytest.mark.parametrize("timestamps", [False, True])
@pytest.mark.parametrize("rule", ["both", "single"])
def test_distractor_response_is_a_linked_false_alarm_not_a_hit(rule, timestamps):
    from fpvs_studio.core.models import PeripheralFixation

    task = PeripheralFixation(layout="vertical_bars", rule=rule)
    regions = ("left", "both", "right", "both") if rule == "both" else (
        "both", "left", "both", "right",
    )
    events = [
        FixationEvent(event_index=i, start_frame=i * 100, duration_frames=5,
                      cue=task.cue_for(region))
        for i, region in enumerate(regions)
    ]
    onsets = [
        FixationTargetOnsetRecord(event_index=i, frame_index=i * 100, time_s=i + 0.1)
        for i in range(4)
    ]
    presses = [
        ResponseRecord(response_index=i, key=key, frame_index=frame, time_s=frame / 100 + 0.1)
        for i, (key, frame) in enumerate([
            ("space", 6), ("space", 7), ("space", 110), ("other", 210), ("space", 350),
        ])
    ]
    results, log = score_fixation_responses(
        events, presses, response_key="space", response_window_frames=50, refresh_hz=100,
        fixation_target_onsets=onsets if timestamps else (),
    )
    assert [r.outcome for r in results] == ["false_alarm", "hit", "correct_rejection", "miss"]
    assert [r.outcome for r in log] == ["false_alarm", "false_alarm", "hit", None, "false_alarm"]
    assert [r.matched_event_index for r in log] == [0, None, 1, None, None]
    assert log[0].correct is False and log[0].cue == results[0].cue == events[0].cue
    assert log[0].rt_frames == 6 and results[0].response_frame == 6
    assert log[0].rt_s == (pytest.approx(0.06) if timestamps else None)
    summary = build_fixation_task_summary(results, log, refresh_hz=100)
    assert (summary.total_targets, summary.hit_count, summary.miss_count) == (2, 1, 1)
    assert summary.false_alarm_count == 3
    assert summary.accuracy_percent == 50 and summary.mean_rt_ms == pytest.approx(100)
    partial, _ = score_fixation_responses(
        events, presses[:1], response_key="space", response_window_frames=50, refresh_hz=100,
        fixation_target_onsets=onsets[:1], completed_frames=20,
    )
    assert len(partial) == 1 and partial[0].outcome == "false_alarm"
    assert partial[0].rt_s == pytest.approx(0.06)


@pytest.mark.parametrize("end, outcome", [(361, "unscored"), (419, "unscored"), (420, "miss")])
@pytest.mark.parametrize("timestamps", [False, True])
def test_interrupted_cross_needs_a_complete_window_to_count_as_a_miss(end, outcome, timestamps):
    events = [FixationEvent(event_index=i, start_frame=t, duration_frames=15)
              for i, t in enumerate((60, 360))]
    onsets = [FixationTargetOnsetRecord(event_index=i, frame_index=t, time_s=t / 60)
              for i, t in enumerate((60, 360))]
    press = ResponseRecord(response_index=0, key="space", frame_index=78, time_s=1.3)
    results, log = score_fixation_responses(
        events, [press], response_key="space", response_window_frames=60, refresh_hz=60,
        fixation_target_onsets=onsets if timestamps else (), completed_frames=end,
    )
    assert [result.outcome for result in results] == ["hit", outcome]
    summary = build_fixation_task_summary(results, log, refresh_hz=60)
    assert summary.total_targets == (1 if end < 420 else 2)
    assert summary.accuracy_percent == (100 if end < 420 else 50)
    assert summary.mean_rt_ms == pytest.approx(300)


def test_unobserved_distractor_window_cannot_earn_correct_rejection():
    from fpvs_studio.core.models import PeripheralFixation

    task = PeripheralFixation(layout="vertical_bars", rule="both")
    events = [FixationEvent(
        event_index=0, start_frame=20, duration_frames=3, cue=task.cue_for("left"),
    )]
    for end, enabled, expected in [
        (20, True, []), (21, True, ["unscored"]), (49, True, ["unscored"]),
        (50, True, ["correct_rejection"]), (100, False, ["unscored"]),
    ]:
        results, _ = score_fixation_responses(
            events, [], response_key="space", response_window_frames=30,
            completed_frames=end, scoring_enabled=enabled,
        )
        assert [r.outcome for r in results] == expected
