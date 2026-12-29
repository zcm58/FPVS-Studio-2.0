"""Fixation-event scheduling tests."""

from __future__ import annotations

import random

import pytest
from pydantic import ValidationError

from fpvs_studio.core.compiler_fixation import build_fixation_events, resolve_realized_target_count
from fpvs_studio.core.compiler_support import CompileError
from fpvs_studio.core.models import FixationTargetOnsetWindow, FixationTaskSettings


def _starts(total_event_count: int, *, seed: int = 42) -> list[int]:
    return [
        event.start_frame
        for event in build_fixation_events(
            total_frames=7200,
            total_event_count=total_event_count,
            target_duration_frames=15,
            min_gap_frames=60,
            rng=random.Random(seed),
        )
    ]


def test_large_count_range_draws_only_from_feasible_counts_without_changing_seed() -> None:
    settings = FixationTaskSettings(
        target_count_mode="randomized", target_count_min=1, target_count_max=10**30,
    )
    rng = random.Random(2026)
    expected = random.Random(2026)
    for previous in (None, 1, 2, 4, 6):
        selected = resolve_realized_target_count(
            settings, rng=rng, previous_count=previous, max_supported_count=4,
        )
        assert selected == expected.choice([i for i in range(1, 5) if i != previous])
        assert rng.getstate() == expected.getstate()
    with pytest.raises(CompileError, match="no-immediate-repeat"):
        resolve_realized_target_count(settings, rng=rng, previous_count=1, max_supported_count=1)


def test_balanced_fixation_events_span_full_condition() -> None:
    starts = _starts(12, seed=2026)

    assert starts == sorted(starts)
    assert starts[0] < 7200 * 0.25
    assert starts[-1] > 7200 * 0.75


def test_fresh_onsets_avoid_piling_up_at_the_first_and_last_permitted_frames():
    first, last = [], []
    for seed in range(256):
        rng = random.Random(seed)
        starts = [
            event.start_frame for event in build_fixation_events(
                total_frames=7200, total_event_count=10, target_duration_frames=15,
                min_gap_frames=60, rng=rng, randomized_onsets=True,
            )
        ]
        prior = _starts(10, seed=seed)
        assert starts[1:-1] == prior[1:-1]
        assert all(b - a >= 75 for a, b in zip(starts, starts[1:], strict=False))
        first.append(starts[0])
        last.append(starts[-1])
    assert min(first) >= 60 and max(last) <= 7125
    assert first.count(60) < 10 and last.count(7125) < 10
    assert len(set(first)) > 100 and len(set(last)) > 100


def test_balanced_fixation_events_respect_minimum_gap_and_duration_at_higher_counts() -> None:
    events = build_fixation_events(
        total_frames=7200,
        total_event_count=30,
        target_duration_frames=15,
        min_gap_frames=60,
        rng=random.Random(123),
    )

    assert len(events) == 30
    assert all(event.duration_frames == 15 for event in events)
    assert events[0].start_frame >= 60
    assert events[-1].start_frame + events[-1].duration_frames <= 7200 - 60
    assert all(
        right.start_frame - (left.start_frame + left.duration_frames) >= 60
        for left, right in zip(events, events[1:], strict=False)
    )


def test_balanced_fixation_events_are_seed_deterministic() -> None:
    starts_a = _starts(10, seed=2026)
    starts_b = _starts(10, seed=2026)
    starts_c = _starts(10, seed=2027)

    assert starts_a == starts_b
    assert starts_a != starts_c


def test_single_fixation_event_is_placed_away_from_condition_edges() -> None:
    starts = _starts(1, seed=99)

    assert len(starts) == 1
    assert 7200 * 0.25 < starts[0] < 7200 * 0.75


def test_balanced_fixation_events_report_impossible_settings() -> None:
    with pytest.raises(CompileError, match="do not fit within one condition run"):
        build_fixation_events(
            total_frames=100,
            total_event_count=2,
            target_duration_frames=30,
            min_gap_frames=30,
            rng=random.Random(1),
        )


def _windowed_events(seed: int, *, bounds: tuple[int, int] = (1800, 2220)):
    return build_fixation_events(
        total_frames=2400,
        total_event_count=1,
        target_duration_frames=18,
        min_gap_frames=90,
        rng=random.Random(seed),
        onset_window_frames=bounds,
    )


def test_windowed_single_target_is_seeded_and_spans_requested_late_window() -> None:
    starts = []
    for seed in range(100):
        events = _windowed_events(seed)
        assert events == _windowed_events(seed)
        assert len(events) == 1
        assert events[0].duration_frames == 18
        starts.append(events[0].start_frame)
    assert all(1800 <= start <= 2220 for start in starts)
    assert min(starts) < 1842
    assert max(starts) > 2178
    assert len(set(starts)) > 50


@pytest.mark.parametrize("start", [90, 1800, 2220, 2292])
def test_windowed_single_target_accepts_exact_inclusive_bounds(start: int) -> None:
    assert _windowed_events(42, bounds=(start, start))[0].start_frame == start


@pytest.mark.parametrize("bounds", [(89, 2220), (1800, 2293), (2220, 1800)])
def test_windowed_single_target_rejects_window_outside_available_run(bounds) -> None:
    with pytest.raises(CompileError, match="onset window does not fit"):
        _windowed_events(42, bounds=bounds)


@pytest.mark.parametrize("count", [0, 2])
def test_windowed_fixation_rejects_non_single_target_count(count: int) -> None:
    with pytest.raises(CompileError, match="requires exactly one"):
        build_fixation_events(
            total_frames=2400, total_event_count=count, target_duration_frames=18,
            min_gap_frames=90, rng=random.Random(42), onset_window_frames=(1800, 2220),
        )


def test_fixation_window_is_opt_in_and_survives_json_round_trip() -> None:
    assert FixationTaskSettings().target_onset_window is None
    assert "target_onset_window" not in FixationTaskSettings().model_dump()
    assert "target_onset_window" not in FixationTaskSettings().model_dump(mode="json")
    settings = FixationTaskSettings(
        changes_per_sequence=1,
        target_onset_window=FixationTargetOnsetWindow(
            earliest_seconds_before_end=10, latest_seconds_before_end=3,
        ),
    )
    assert settings.model_dump(mode="json")["target_onset_window"] == {
        "earliest_seconds_before_end": 10, "latest_seconds_before_end": 3,
    }
    assert FixationTaskSettings.model_validate_json(settings.model_dump_json()) == settings


@pytest.mark.parametrize("earliest,latest", [
    (3, 10), (0, 0), (10, -1), (float("inf"), 3), (10, float("inf")),
    (float("nan"), 3), (10, float("nan")),
])
def test_fixation_window_rejects_invalid_relative_bounds(earliest, latest) -> None:
    with pytest.raises(ValidationError):
        FixationTargetOnsetWindow(
            earliest_seconds_before_end=earliest, latest_seconds_before_end=latest,
        )


@pytest.mark.parametrize("overrides", [
    {"changes_per_sequence": 0},
    {"changes_per_sequence": 2},
    {"target_count_mode": "randomized"},
    {"enabled": False, "accuracy_task_enabled": False},
    {"show_cross": False, "enabled": False, "accuracy_task_enabled": False,
     "participant_tutorial_enabled": False},
])
def test_fixation_window_requires_enabled_visible_single_fixed_target(overrides) -> None:
    with pytest.raises(ValidationError, match="onset window requires"):
        FixationTaskSettings.model_validate({
            "changes_per_sequence": 1,
            "target_onset_window": {
                "earliest_seconds_before_end": 10, "latest_seconds_before_end": 3,
            },
            **overrides,
        })


@pytest.mark.parametrize("layout", ["vertical_bars", "horizontal_bars", "border"])
@pytest.mark.parametrize("rule", ["both", "single", "any"])
def test_peripheral_schedule_controls_roles_without_moving_frames(
    sample_project, sample_project_root, layout, rule,
):
    from fpvs_studio.core.compiler import compile_run_spec
    from fpvs_studio.core.models import PeripheralFixation
    from fpvs_studio.core.run_spec import RunSpec

    if layout == "border" and rule != "any":
        with pytest.raises(ValueError, match="entire border"):
            PeripheralFixation(layout=layout, rule=rule)
        return
    fixation = sample_project.settings.fixation_task
    fixation.accuracy_task_enabled = True
    options = dict(refresh_hz=60, project_root=sample_project_root, random_seed=11, run_id="cue")
    before = compile_run_spec(sample_project, **options)
    assert "peripheral" not in fixation.model_dump()
    assert "peripheral" not in before.fixation.model_dump()
    assert all("cue" not in event.model_dump() for event in before.fixation_events)
    task = PeripheralFixation(layout=layout, rule=rule, target_percent=30)
    fixation.peripheral = task
    after = compile_run_spec(sample_project, **options)
    assert after.stimulus_sequence == before.stimulus_sequence
    assert after.trigger_events == before.trigger_events
    assert [e.model_dump(exclude={"cue"}) for e in after.fixation_events] == [
        e.model_dump() for e in before.fixation_events
    ]
    assert after.fixation.realized_target_count == (2 if rule == "any" else 1)
    assert all(e.cue == task.cue_for(e.cue.region) for e in after.fixation_events)
    assert RunSpec.model_validate_json(after.model_dump_json()) == after
    assert compile_run_spec(sample_project, **options).fixation_events == after.fixation_events
    broken = after.model_dump()
    broken["fixation_events"][0]["cue"] = None
    with pytest.raises(ValueError, match="cue"):
        RunSpec.model_validate(broken)
    fixation.peripheral = None
    assert compile_run_spec(sample_project, **options).model_dump_json() == before.model_dump_json()


@pytest.mark.parametrize("rule", ["both", "single", "any"])
def test_balanced_peripheral_cues_replay_for_short_and_odd_counts(rule):
    from collections import Counter

    from fpvs_studio.core.models import PeripheralFixation
    from fpvs_studio.core.peripheral_fixation import schedule_cues

    for share in (1, 30, 50, 99):
        task = PeripheralFixation(layout="horizontal_bars", rule=rule, target_percent=share)
        for n in range(16):
            cues = schedule_cues(task, n, seed=314)
            assert cues == schedule_cues(task, n, seed=314)
            counts = Counter(cue.region for cue in cues)
            assert len(cues) == n
            assert abs(counts["top"] - counts["bottom"]) <= 1
            assert set(counts) <= {"top", "bottom", "both"}
            targets = sum(cue.role == "target" for cue in cues)
            assert targets == task.target_count(n)
            if n < 2 or rule == "any":
                assert targets == n
            elif rule == "both":
                assert 0 < targets == counts["both"] < n
            else:
                assert 0 < targets == n - counts["both"] < n
    assert PeripheralFixation(layout="vertical_bars", rule="both").target_count(5) == 3


def test_edge_geometry_covers_the_outer_pixels_only():
    from fpvs_studio.core.models import PeripheralFixation
    from fpvs_studio.core.peripheral_fixation import fixation_rectangles

    for layout in ("vertical_bars", "horizontal_bars", "border"):
        task = PeripheralFixation(layout=layout, thickness_px=2)
        pixels = [
            (i, j) for _, x, y, w, h in fixation_rectangles(task, 21, 13)
            for i in range(x, x + w) for j in range(y, y + h)
        ]
        assert len(pixels) == len(set(pixels))
        assert set(pixels) == {
            (i, j) for i in range(21) for j in range(13)
            if (layout != "horizontal_bars" and (i < 2 or i >= 19))
            or (layout != "vertical_bars" and (j < 2 or j >= 11))
        }
        with pytest.raises(ValueError, match="thickness"):
            fixation_rectangles(task, 4, 4)


@pytest.mark.parametrize("normal,changed", [
    ("blue", "Blue"), ("blue", "#00f"), ("#0FF", "#00ffff"), ("aqua", "cyan"),
    ("gray", "grey"), ("Red", (255, 0, 0)), ("navvy", "red"),
])
def test_cross_change_requires_distinct_visible_colors(
    sample_project, sample_project_root, normal, changed,
):
    from fpvs_studio.core.compiler import compile_run_spec
    from fpvs_studio.core.validation import validate_fixation_settings

    task = sample_project.settings.fixation_task
    task.changes_per_sequence = 2
    task.base_color, task.target_color = normal, changed
    assert any("color" in issue.message.lower() for issue in validate_fixation_settings(task))
    with pytest.raises(ValueError, match="color"):
        compile_run_spec(sample_project, project_root=sample_project_root, refresh_hz=60)


def test_static_cross_needs_no_color_change(sample_project, sample_project_root):
    from fpvs_studio.core.compiler import compile_run_spec
    from fpvs_studio.core.validation import validate_fixation_settings

    task = sample_project.settings.fixation_task
    task.changes_per_sequence = 0
    task.base_color, task.target_color = "#ff0", "yellow"
    assert not validate_fixation_settings(task)
    run = compile_run_spec(sample_project, project_root=sample_project_root, refresh_hz=60)
    assert not run.fixation_events


@pytest.mark.parametrize("peripheral", [False, True])
def test_rgb_equivalents_cannot_hide_color_change(sample_project, sample_project_root, peripheral):
    from fpvs_studio.core.compiler import compile_run_spec
    from fpvs_studio.core.models import PeripheralFixation
    from fpvs_studio.core.validation import validate_fixation_settings

    task = sample_project.settings.fixation_task
    task.peripheral = PeripheralFixation(layout="border") if peripheral else None
    task.changes_per_sequence = 2
    task.base_color, task.target_color = (255, 0, 0), "#f00"
    assert any("different default" in i.message for i in validate_fixation_settings(task))
    task.target_color = "#0F0"
    run = compile_run_spec(sample_project, project_root=sample_project_root, refresh_hz=60)
    assert (run.fixation.default_color, run.fixation.target_color) == ("#FF0000", "#00FF00")
    task.base_color, task.target_color = "Blue", "rebeccapurple"
    run = compile_run_spec(sample_project, project_root=sample_project_root, refresh_hz=60)
    assert (run.fixation.default_color, run.fixation.target_color) == ("#0000FF", "#663399")
    assert (task.base_color, task.target_color) == ("Blue", "rebeccapurple")
