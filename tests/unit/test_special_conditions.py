"""Verify exact detection schedules and isolation from ordinary FPVS compilation."""

import pytest
from pydantic import ValidationError

from fpvs_studio.core.compiler import CompileError, compile_run_spec, compile_session_plan
from fpvs_studio.core.condition_timing import (
    propose_condition_timing,
    resolve_condition_stream_timing,
)
from fpvs_studio.core.models import ProjectFile, RandomizationModes, RandomizationSeeds
from fpvs_studio.core.project_config import ProjectConfigError, export_project_config
from fpvs_studio.core.randomization import participant_randomization_seeds
from fpvs_studio.core.special_conditions import (
    DetectionMarkerCodes,
    ExplicitDetection,
    detection_trials,
)
from fpvs_studio.core.validation import condition_stimulus_repeat_guidance
from fpvs_studio.runtime.recording import (
    RecordingConfigurationError,
    validate_recording_trigger_schedule,
)


def _trials(design, trial_seed=1, image_seed=2):
    return list(detection_trials(
        design, [f"base-{n}" for n in range(12)], ["fear-1", "fear-2", "fear-3"],
        trial_seed=trial_seed, image_seed=image_seed,
    ))


def test_default_exact_roles_and_question_after_each_trial():
    recipe = ExplicitDetection()
    trials = _trials(recipe)
    assert recipe.trial_order_mode == recipe.image_order == "fixed"
    assert not recipe.show_fixation
    assert len(trials) == 40 and sum(t.oddball_position == 5 for t in trials) == 20
    roles = [image.split("-")[0] for t in trials for image in t.images]
    assert roles.count("base") == 340 and roles.count("fear") == 20
    for trial in trials:
        assert len(trial.images) == 9
        assert trial.question == "Did you see fear?"
        for i, image in enumerate(trial.images, 1):
            assert image.startswith("fear") == (i == trial.oddball_position)


@pytest.mark.parametrize(
    "position,target_trials,lead_frames", [(5, 20, 120), (9, 20, 120), (1, 0, 120),
                                          (1, 40, 120), (1, 20, 0)],
)
def test_detection_marker_map_covers_every_image_and_matches_neutral(
    sample_project, sample_project_root, position, target_trials, lead_frames,
):
    condition = sample_project.conditions[0]
    sample_project.settings.session.session_seed = 19
    condition.presentation.pre_stream_fixation_seconds = lead_frames / 60
    recipe = ExplicitDetection(
        oddball_position=position, target_trials=target_trials, trial_seed=91,
    )
    condition.special_condition = recipe
    args = dict(project_root=sample_project_root, refresh_hz=60, random_seed=19, run_id="paired")
    baseline = compile_run_spec(sample_project, **args)
    assert "event_markers" not in recipe.model_dump()
    triggers = sample_project.settings.triggers
    triggers.oddball_trigger_code = 100
    triggers.allow_nonstandard_oddball_trigger_code = True
    condition.special_condition = recipe.model_copy(update={
        "event_markers": DetectionMarkerCodes(
            trial_start_code=101, base_image_code=102, matched_neutral_code=103,
        ),
    })
    saved = ProjectFile.model_validate_json(sample_project.model_dump_json())
    run = compile_run_spec(saved, **args)
    assert type(run).model_validate_json(run.model_dump_json()) == run
    assert run.stimulus_sequence == baseline.stimulus_sequence
    assert run.display == baseline.display
    assert run.fixation == baseline.fixation
    assert run.pre_stream_fixation_frames == baseline.pre_stream_fixation_frames

    images = [marker for marker in run.trigger_events if marker.frame_index >= 0]
    assert [e.frame_index for e in images] == [e.on_start_frame for e in run.stimulus_sequence]
    assert len(images) == len(run.stimulus_sequence) == 360
    slot = images[position - 1::9]
    assert [m.code for m in slot] == [100 if present else 103 for present in recipe.trial_order()]
    if position == 1:
        assert run.trigger_events[0].frame_index == -max(1, lead_frames)
        assert run.trigger_events[0].code == condition.trigger_code
        assert all(m.code in (100, 103) for m in images[::9])
    else:
        assert images[0].code == condition.trigger_code
        assert all(m.code == 101 for m in images[9::9])
        assert images[1].code == 102

    options = dict(
        recording_backend="brainproducts_triggerbox", brainproducts_amplifier="actichamp",
        brainproducts_sampling_rate_hz=500, brainproducts_pulse_width_ms=10,
    )
    if position == 1 and lead_frames == 0:
        with pytest.raises(RecordingConfigurationError, match="frames -1 and 0"):
            validate_recording_trigger_schedule(run, options)
    else:
        validate_recording_trigger_schedule(run, options)
    malformed = run.model_dump()
    malformed["trigger_events"].pop()
    with pytest.raises(ValueError, match="markers disagree"):
        type(run).model_validate(malformed)


def test_detection_markers_share_target_code_and_reserve_local_roles(multi_condition_project):
    project = multi_condition_project
    project.settings.triggers.marker_mode = "every_image"
    project.settings.triggers.oddball_trigger_code = 100
    project.settings.triggers.allow_nonstandard_oddball_trigger_code = True
    for index, condition in enumerate(project.conditions, 31):
        condition.base_trigger_code = index
    detection, ordinary, *_ = project.conditions
    args = dict(refresh_hz=60, run_id="ordinary", random_seed=31)
    baseline = compile_run_spec(project, condition_id=ordinary.condition_id, **args)

    codes = DetectionMarkerCodes(
        trial_start_code=101, base_image_code=102, matched_neutral_code=103,
    )
    detection.special_condition = ExplicitDetection(event_markers=codes)
    regular = compile_run_spec(project, condition_id=ordinary.condition_id, **args)
    assert regular.model_dump_json() == baseline.model_dump_json()

    for conflict in (ordinary.trigger_code, ordinary.base_trigger_code, 100):
        detection.special_condition = ExplicitDetection(event_markers=codes.model_copy(
            update={"matched_neutral_code": conflict},
        ))
        with pytest.raises(CompileError, match="shared by"):
            compile_session_plan(project, refresh_hz=60)
    with pytest.raises(ValueError, match="reserves 55"):
        DetectionMarkerCodes(trial_start_code=55, base_image_code=102, matched_neutral_code=103)


def test_independent_randomization_and_unshuffled_order():
    design = ExplicitDetection()
    original = _trials(design)
    assert original == _trials(design)
    images = _trials(design, image_seed=27)
    assert images != original
    assert [t.oddball_position for t in images] == [t.oddball_position for t in original]
    order = _trials(design, trial_seed=53)
    assert [t.oddball_position for t in order] != [t.oddball_position for t in original]
    for role in ("base", "fear"):
        assert [s for t in original for s in t.images if s.startswith(role)] == [
            s for t in order for s in t.images if s.startswith(role)
        ]
    fixed = ExplicitDetection(shuffle_images=False, shuffle_trials=False)
    assert _trials(fixed) == _trials(fixed, trial_seed=98, image_seed=99)
    assert fixed.trial_order(0) == (False, True) * 20
    assert fixed.image_order == "sequential" and fixed.trial_order_mode == "manual"
    legacy = ExplicitDetection.model_validate({"shuffle_trials": True, "shuffle_images": True})
    assert legacy.image_order is None and legacy.trial_order_mode == "fixed"
    assert ExplicitDetection.model_validate_json(legacy.model_dump_json()) == legacy
    assert _trials(fixed)[0].images == tuple(f"base-{i}" for i in range(9))


@pytest.mark.parametrize("count", [0, 1, 5, 9, 12])
def test_alternate_positions_and_counts(count):
    design = ExplicitDetection(
        trials=12, images_per_trial=7, oddball_position=7, target_trials=count,
    )
    trials = _trials(design)
    assert sum(t.images[-1].startswith("fear") for t in trials) == count
    assert all(s.startswith("base") for t in trials for s in t.images[:-1])


@pytest.mark.parametrize("invalid", [
    {"trials": 0}, {"trials": 19}, {"target_trials": -1}, {"target_trials": True},
    {"target_trials": 1.5}, {"trial_seed": -1}, {"trial_seed": 2**31},
    {"trials": 41, "oddball_percent": 50}, {"oddball_percent": False},
    {"oddball_percent": 50, "target_trials": 20}, {"trials": True}, {"question": "  "},
    {"images_per_trial": 3}, {"oddball_position": 0}, {"oddball_percent": 101},
    {"keyboard": False, "mouse": False, "gamepad": False}, {"kind": "unknown"},
])
def test_unschedulable_designs_are_rejected(invalid):
    with pytest.raises(ValidationError):
        ExplicitDetection(**invalid)


def test_legacy_draft_converts_exactly_without_mutating_input(multi_condition_project):
    payload = multi_condition_project.model_dump()
    original = {"trials": 20, "oddball_percent": 25}
    payload["conditions"][0]["special_condition"] = original
    migrated = ProjectFile.model_validate(payload)
    recipe = migrated.conditions[0].special_condition
    assert recipe == ExplicitDetection(trials=20, target_trials=5)
    assert original == {"trials": 20, "oddball_percent": 25}
    assert "oddball_percent" not in migrated.model_dump_json()
    assert ProjectFile.model_validate_json(migrated.model_dump_json()) == migrated


def test_authored_order_drives_planner_after_reopening():
    recipe = ExplicitDetection(trials=31, target_trials=7, trial_seed=9283)
    order = recipe.trial_order()
    assert sum(order) == 7
    restored = ExplicitDetection.model_validate_json(recipe.model_dump_json())
    for seed in (0, 10):
        plan = detection_trials(restored, ["neutral"], ["fear"], image_seed=seed)
        assert tuple(trial.images[4] == "fear" for trial in plan) == order
    assert restored.trial_order() == order
    assert restored.trial_order(seed=9284) != order


def test_draft_timing_and_guardrails(multi_condition_project):
    project = multi_condition_project
    assert "special_condition" not in project.conditions[0].model_dump()
    project.conditions[0].special_condition = ExplicitDetection()
    project = ProjectFile.model_validate_json(project.model_dump_json())
    condition = project.conditions[0]
    assert project.schema_version.value == "1.18.0"
    timing = resolve_condition_stream_timing(project, condition, 60)
    assert timing.total_frames == 3600 and timing.duration_seconds == 60
    rows = condition_stimulus_repeat_guidance(project)
    assert [row.presentation_count for row in rows[:2]] == [340, 20]
    with pytest.raises(ValueError, match="number of trials"):
        propose_condition_timing(project, cycle_counts={condition.condition_id: 24}, refresh_hz=60)
    run = compile_run_spec(project, condition_id=condition.condition_id, refresh_hz=60)
    assert run.detection == condition.special_condition
    assert not run.fixation.show_cross and not run.fixation_events
    assert len(run.stimulus_sequence) == 360 and len(run.trigger_events) == 21
    assert tuple(e.role == "oddball" for e in run.stimulus_sequence[4::9]) == (
        run.detection.trial_order()
    )
    plan = compile_session_plan(project, refresh_hz=60)
    assert {e.condition_id for e in plan.ordered_entries() if e.run_spec.detection} == {
        condition.condition_id
    }
    with pytest.raises(ProjectConfigError, match="Explicit detection"):
        export_project_config(project, None)
    normal = project.conditions[1]
    assert compile_run_spec(project, condition_id=normal.condition_id, refresh_hz=60)


@pytest.mark.parametrize("count", [0, 3, 7])
def test_frame_zero_detection_and_static_cross(multi_condition_project, count):
    from fpvs_studio.runtime.preflight import _validate_trigger_timing
    from fpvs_studio.runtime.recording import validate_recording_trigger_schedule

    project = multi_condition_project
    condition = project.conditions[0]
    condition.special_condition = ExplicitDetection(
        trials=7, target_trials=count, images_per_trial=3, oddball_position=1,
        show_fixation=True, shuffle_trials=False,
    )
    run = compile_run_spec(project, condition_id=condition.condition_id, refresh_hz=60)
    assert run.fixation.show_cross and not run.fixation.accuracy_task_enabled
    assert run.trigger_events[0].frame_index == (-1 if count == 7 else 0)
    assert len(run.trigger_events) == count + 1
    _validate_trigger_timing(run)
    validate_recording_trigger_schedule(run)
    assert type(run).model_validate_json(run.model_dump_json()) == run
    run.stimulus_sequence[1].role = "oddball"
    with pytest.raises(ValueError, match="trial order"):
        validate_recording_trigger_schedule(run)
    with pytest.raises(ValidationError, match="trial order"):
        type(run).model_validate_json(run.model_dump_json())


@pytest.mark.parametrize("invalid", [
    {"manual_targets": [1, 2]}, {"trial_order_mode": "manual", "manual_targets": [1]},
    {"trial_order_mode": "manual", "manual_targets": [1, 1]},
    {"trial_order_mode": "manual", "manual_targets": [1, 5]},
    {"trial_order_mode": "manual", "manual_targets": [0, 1]},
    {"trial_order_mode": "manual", "manual_targets": [True, 2]},
    {"image_order": "fixed", "shuffle_images": True}, {"shuffle_trials": "false"},
    {"image_order": "unknown"},
])
def test_invalid_manual_or_ambiguous_order(invalid):
    with pytest.raises(ValidationError):
        ExplicitDetection(trials=4, target_trials=2, **invalid)


@pytest.mark.parametrize("session_mode", ["fixed", "new", "sequential"])
@pytest.mark.parametrize("image_mode", ["fixed", "new", "sequential"])
@pytest.mark.parametrize("trial_mode", ["fixed", "new", "manual"])
def test_mixed_visit_orders_are_independent(
    multi_condition_project, session_mode, image_mode, trial_mode,
):
    project = multi_condition_project
    modes = RandomizationModes(stimulus=session_mode, fixation="fixed", condition_order="fixed")
    project.settings.session = project.settings.session.model_copy(update={
        "session_seed": 33, "stimulus_seed": 76, "fixation_seed": 151,
        "randomization_mode": modes.aggregate, "randomization_modes": modes, "block_count": 1,
    })
    condition = project.conditions[0]
    manual = (1, 3, 8, 9, 11, 12) if trial_mode == "manual" else None
    condition.special_condition = ExplicitDetection(
        trials=12, target_trials=6, manual_targets=manual, trial_order_mode=trial_mode,
        image_order=image_mode, trial_seed=71,
    )
    project = ProjectFile.model_validate_json(project.model_dump_json())

    def visit(seed):
        roots = participant_randomization_seeds(project, RandomizationSeeds(
            condition_order_seed=seed, fixation_seed=seed, stimulus_seed=seed,
        ))
        plan = compile_session_plan(project, refresh_hz=60, resolved_seeds=roots)
        runs = [entry.run_spec for entry in plan.ordered_entries()]
        detection = next(run for run in runs if run.detection)
        ordinary = next(run for run in runs if not run.detection)
        assert type(detection).model_validate_json(detection.model_dump_json()) == detection
        return detection, ordinary

    a, first = visit(423)
    b, second = visit(931)
    assert (first.stimulus_sequence != second.stimulus_sequence) == (session_mode == "new")
    assert first.fixation_events == second.fixation_events
    assert (a.detection.trial_order() != b.detection.trial_order()) == (trial_mode == "new")
    assert sum(a.detection.trial_order()) == sum(b.detection.trial_order()) == 6
    if manual:
        assert tuple(i for i, v in enumerate(a.detection.trial_order(), 1) if v) == manual
    if trial_mode != "new":
        assert a.detection.trial_order() == condition.special_condition.trial_order()
    for role in ("base", "oddball"):
        left = [e.image_path for e in a.stimulus_sequence if e.role == role]
        right = [e.image_path for e in b.stimulus_sequence if e.role == role]
        if role == "base":
            assert (left != right) == (image_mode == "new")
        if image_mode != "new":
            assert left == right
        if image_mode == "sequential":
            pool = sorted(set(left))
            assert left == [pool[i % len(pool)] for i in range(len(left))]
    assert a == visit(423)[0]
    assert project.conditions[0].special_condition == condition.special_condition
