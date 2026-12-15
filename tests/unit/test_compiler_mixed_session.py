"""Cross-paradigm plans retain ordinary task gates and complete native masking groups."""

from collections import Counter

import pytest
from tests.unit.test_condition_modifiers import _memory

from fpvs_studio.core.compiler import CompileError, compile_session_plan
from fpvs_studio.core.compiler_limits import CompilationLimits
from fpvs_studio.core.condition_modifiers import assign_modifier, create_backward_counting_modifier
from fpvs_studio.core.data_sharing import protocol_fingerprint_with_assets
from fpvs_studio.core.enums import ProjectSchemaVersion
from fpvs_studio.core.masking import (
    MaskingCatchTrialSettings,
    add_masking_catch_condition,
    condition_masking,
)
from fpvs_studio.core.masking_presets import apply_masking_timing_defaults, create_masking_modifier
from fpvs_studio.core.models import ProjectFile, StimulusSet
from fpvs_studio.core.session_ordering import session_presentation_count
from fpvs_studio.core.session_plan import SessionPlan


def mixed_project(sample_project, sample_project_root):
    """Synthetic compiler inputs for the mixed runtime and session tests."""
    project = sample_project.model_copy(deep=True)
    condition = project.conditions[0]
    project.conditions = [
        condition.model_copy(deep=True, update={
            "condition_id": key, "name": key.title(), "order_index": index,
            "trigger_code": index + 1,
            "instructions": "Look at the center." if key == "easy" else "",
        })
        for index, key in enumerate(("mask", "memory", "counting", "easy"))
    ]
    project = assign_modifier(project, create_masking_modifier(), ["mask"])
    project = assign_modifier(project, _memory(sample_project_root), ["memory"])
    project = assign_modifier(
        project, create_backward_counting_modifier(baseline_duration_seconds=2), ["counting"],
    )
    project = apply_masking_timing_defaults(project)
    project.settings.session.block_count = 1
    for item in project.conditions:
        item.oddball_cycle_repeats_per_sequence = 2
    return project


def test_masking_placeholders_do_not_block_handoff(sample_project, sample_project_root):
    project = mixed_project(sample_project, sample_project_root)
    masking, ordinary = project.conditions[:2]
    _, original = protocol_fingerprint_with_assets(project, sample_project_root)
    assert original
    for role in ("base", "oddball"):
        key = f"empty-{role}"
        project.stimulus_sets.append(StimulusSet(
            set_id=key, name=key, source_dir=f"stimuli/original-images/{key}",
        ))
        setattr(masking, f"{role}_stimulus_set_id", key)
    _, assets = protocol_fingerprint_with_assets(project, sample_project_root)
    assert assets == original
    ordinary.base_stimulus_set_id = masking.base_stimulus_set_id
    with pytest.raises(CompileError, match="empty-base"):
        protocol_fingerprint_with_assets(project, sample_project_root)


def _compile(project, root, **kwargs):
    return compile_session_plan(
        project, project_root=root, random_seed=311, refresh_hz=60, session_id="mixed", **kwargs,
    )


def test_mixed_plan_preserves_gates_tasks_and_session_baseline(sample_project, sample_project_root):
    project = mixed_project(sample_project, sample_project_root)
    plan = _compile(project, sample_project_root)
    assert plan.total_runs == 4 and plan.block_count == 2
    assert SessionPlan.model_validate_json(plan.model_dump_json()) == plan
    assert plan.authored_task_flow is True
    assert set(plan.blocks[0].condition_order) == {"memory", "counting", "easy"}
    assert plan.blocks[1].condition_order == ["mask"]
    entries = {entry.condition_id: entry for entry in plan.ordered_entries()}
    assert entries["easy"].show_condition_start_gate
    assert entries["easy"].run_spec.condition.instructions_text == "Look at the center."
    assert not any(entries[key].show_condition_start_gate for key in ("counting", "memory", "mask"))
    assert entries["mask"].run_spec.scene_stream.soa_frames == 3
    assert all(entry.run_spec.display.total_frames == 120 for entry in entries.values())
    assert [entry.global_order_index for entry in entries.values()] == list(range(4))
    assert [task.task_id for entry in entries.values() for task in entry.pre_tasks
            if task.task_id.endswith("-baseline")] == ["backward-counting-baseline"]
    assert plan.ordered_entries()[0].pre_tasks[0].task_id == "backward-counting-baseline"
    assert entries["memory"].pre_tasks[-1].image_memory is not None
    assert entries["memory"].post_tasks[0].image_memory is not None
    assert entries["counting"].post_tasks[0].backward_counting is not None
    assert entries["mask"].pre_tasks[0].steps[0].step_id == "masking-instructions"
    assert entries["mask"].post_tasks[-1].steps[-1].step_id == "masking-thanks"


@pytest.mark.parametrize("blocked", [True, False])
def test_mixed_counts_and_lead_ins_do_not_cross_the_group_boundary(
    sample_project, sample_project_root, blocked,
):
    project = mixed_project(sample_project, sample_project_root)
    project.schema_version = ProjectSchemaVersion.V1_17
    project.settings.session.block_count = 2
    if blocked:
        project.settings.session.condition_ordering = "randomized_blocks"
    ordinary = project.conditions[1:]
    for item, count in zip(ordinary, (1, 2, 2), strict=True):
        item.presentation_count = count
        item.base_hz = 6
    saved = project.model_dump_json()
    plan = _compile(project, sample_project_root)
    assert project.model_dump_json() == saved
    assert _compile(
        ProjectFile.model_validate_json(saved), sample_project_root,
    ).model_dump_json() == plan.model_dump_json()
    entries = plan.ordered_entries()
    assert plan.total_runs == session_presentation_count(project) == 7
    assert Counter(e.condition_id for e in entries) == {
        "memory": 1, "easy": 2, "counting": 2, "mask": 2,
    }
    assert [len(block.entries) for block in plan.blocks] == ([3, 2, 2] if blocked else [5, 2])
    assert all(
        a.condition_id != b.condition_id for a, b in zip(entries[:4], entries[1:5], strict=True)
    )
    assert all(e.run_spec.display.total_frames == 100 for e in entries[:5])
    assert all(e.run_spec.display.total_frames == 120 for e in entries[5:])
    assert entries[6].pre_tasks[0].steps[0].step_id == "masking-break-fixation"
    assert entries[5].pre_tasks[0].steps[0].step_id == "masking-instructions"
    assert entries[6].post_tasks[-1].steps[-1].step_id == "masking-thanks"
    isolated = _compile(
        project, sample_project_root, condition_ids=[item.condition_id for item in ordinary],
    )
    assert isolated.authored_task_flow is None
    assert [b.condition_order for b in isolated.blocks] == [
        b.condition_order for b in plan.blocks[:-1]
    ]
    assert sum(
        task.task_id.endswith("-baseline") for e in entries for task in e.pre_tasks
    ) == 1


@pytest.mark.parametrize("catch", ["explicit", "automatic", None])
def test_mixed_schedule_keeps_isolated_masking_streams_and_budgets_catches(
    sample_project, sample_project_root, catch,
):
    project = mixed_project(sample_project, sample_project_root)
    project.settings.session.block_count = 2
    mask_ids = ["mask"]
    if catch == "automatic":
        settings = condition_masking(project, project.conditions[0])
        settings.catch_trial = MaskingCatchTrialSettings(trigger_code=10)
        project.schema_version = ProjectSchemaVersion.V1_9
    elif catch == "explicit":
        project, key = add_masking_catch_condition(project, "mask")
        mask_ids.append(key)
    total = 8 + int(bool(catch))
    assert session_presentation_count(project) == total
    with pytest.raises(CompileError, match="session entries"):
        _compile(
            project, sample_project_root, limits=CompilationLimits(max_session_entries=total - 1),
        )
    plan = _compile(
        project, sample_project_root, limits=CompilationLimits(max_session_entries=total),
    )
    separate = _compile(project, sample_project_root, condition_ids=mask_ids)
    assert plan.total_runs == total
    assert separate.authored_task_flow
    mixed_entries = plan.blocks[-1].entries
    catches = [e for e in mixed_entries if e.run_spec.scene_stream.is_catch_trial]
    assert len(catches) == int(bool(catch))
    for mixed, solo in zip(mixed_entries, separate.ordered_entries(), strict=True):
        assert mixed.condition_id == solo.condition_id
        assert mixed.run_spec.scene_stream == solo.run_spec.scene_stream
        assert mixed.run_spec.trigger_events == solo.run_spec.trigger_events
        assert mixed.run_spec.random_seed == solo.run_spec.random_seed


def test_randomized_fixation_history_stops_at_masking_boundary(
    sample_project, sample_project_root,
):
    project = mixed_project(sample_project, sample_project_root)
    settings = project.settings.fixation_task
    settings.enabled = True
    settings.target_count_mode = "randomized"
    # Only zero changes fit the two-second ordinary stream with this gap.
    settings.min_gap_ms = 1500
    settings.target_duration_ms = 200
    settings.target_count_min = 0
    settings.target_count_max = 1
    settings.no_immediate_repeat_count = True
    isolated = _compile(project, sample_project_root, condition_ids=["mask"])
    mixed = _compile(project, sample_project_root, condition_ids=["mask", "easy"])
    assert mixed.ordered_entries()[-1].run_spec.scene_stream == (
        isolated.ordered_entries()[0].run_spec.scene_stream
    )


def test_multiple_masking_variants_follow_the_ordinary_prefix(sample_project, sample_project_root):
    project = mixed_project(sample_project, sample_project_root)
    project = assign_modifier(
        project, create_masking_modifier(variant="number", modifier_id="numbers"), ["easy"],
    )
    project.settings.session.block_count = 2
    plan = _compile(project, sample_project_root)
    separate = _compile(project, sample_project_root, condition_ids=["mask", "easy"])
    assert plan.total_runs == 8
    assert set(plan.blocks[0].condition_order) == {"memory", "counting"}
    assert [b.condition_order for b in plan.blocks[1:]] == [
        b.condition_order for b in separate.blocks
    ]
    for block in plan.blocks[1:]:
        first, last = block.entries
        assert first.condition_id == last.condition_id
        assert first.pre_tasks[0].steps[0].step_id == "masking-instructions"
        assert last.pre_tasks[0].steps[0].step_id == "masking-break-fixation"
        assert last.post_tasks[-1].steps[-1].step_id == "masking-thanks"


def test_mixed_launch_rejects_unsupported_modes_and_impossible_ordinary_counts(
    sample_project, sample_project_root,
):
    project = mixed_project(sample_project, sample_project_root)
    session = project.settings.session
    session.randomization_mode = "fixed"
    session.stimulus_seed = session.fixation_seed = 1
    with pytest.raises(CompileError, match="Independent randomization"):
        _compile(project, sample_project_root)
    session.randomization_mode = session.stimulus_seed = session.fixation_seed = None
    session.saved_condition_order = [item.condition_id for item in project.conditions]
    with pytest.raises(CompileError, match="Saved condition order"):
        _compile(project, sample_project_root)
    session.saved_condition_order = None
    project.conditions[1].presentation_count = 4
    with pytest.raises(CompileError, match="adjacent repeats"):
        _compile(project, sample_project_root)
