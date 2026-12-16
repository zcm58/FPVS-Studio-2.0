"""Verify exact detection schedules and isolation from ordinary FPVS compilation."""

import pytest
from pydantic import ValidationError

from fpvs_studio.core.compiler import CompileError, compile_run_spec, compile_session_plan
from fpvs_studio.core.condition_timing import (
    propose_condition_timing,
    resolve_condition_stream_timing,
)
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.project_config import ProjectConfigError, export_project_config
from fpvs_studio.core.special_conditions import ExplicitDetection, detection_trials
from fpvs_studio.core.validation import condition_stimulus_repeat_guidance


def _trials(design, trial_seed=1, image_seed=2):
    return list(detection_trials(
        design, [f"base-{n}" for n in range(12)], ["fear-1", "fear-2", "fear-3"],
        trial_seed=trial_seed, image_seed=image_seed,
    ))


def test_default_exact_roles_and_question_after_each_trial():
    recipe = ExplicitDetection()
    trials = _trials(recipe)
    assert recipe.shuffle_trials and recipe.shuffle_images and not recipe.show_fixation
    assert len(trials) == 40 and sum(t.oddball_position == 5 for t in trials) == 20
    roles = [image.split("-")[0] for t in trials for image in t.images]
    assert roles.count("base") == 340 and roles.count("fear") == 20
    for trial in trials:
        assert len(trial.images) == 9
        assert trial.question == "Did you see fear?"
        for i, image in enumerate(trial.images, 1):
            assert image.startswith("fear") == (i == trial.oddball_position)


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
    with pytest.raises(CompileError, match="setup only"):
        compile_run_spec(project, condition_id=condition.condition_id, refresh_hz=60)
    with pytest.raises(CompileError, match="setup only"):
        compile_session_plan(project, refresh_hz=60)
    with pytest.raises(ProjectConfigError, match="Explicit detection"):
        export_project_config(project, None)
    normal = project.conditions[1]
    assert compile_run_spec(project, condition_id=normal.condition_id, refresh_hz=60)
