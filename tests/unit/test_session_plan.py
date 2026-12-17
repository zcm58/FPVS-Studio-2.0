"""Session-plan compilation tests."""

from __future__ import annotations

from collections import Counter

import pytest

from fpvs_studio.core.compiler import CompileError, compile_session_plan
from fpvs_studio.core.enums import DutyCycleMode, InterConditionMode, StimulusModality
from fpvs_studio.core.models import Condition, StimulusSet
from fpvs_studio.core.session_plan import SessionPlan


def _block_orders(session_plan) -> list[list[str]]:
    return [block.condition_order for block in session_plan.blocks]


def _realized_fixation_counts(session_plan) -> list[int]:
    return [
        entry.run_spec.fixation.realized_target_count for entry in session_plan.ordered_entries()
    ]


@pytest.mark.parametrize("version", ["1.999.0", "2.0.0", "1.03.0", "1.3"])
def test_unrecognized_session_versions_do_not_enable_authored_flow(version):
    payload = {
        "schema_version": version, "session_id": "session", "project_id": "study",
        "project_name": "Study", "random_seed": 1, "refresh_hz": 60, "block_count": 1,
        "transition": {"mode": "fixed_break", "break_seconds": 0},
        "blocks": [{"block_index": 0}], "total_runs": 0,
    }
    assert SessionPlan.model_validate(payload).schema_version == version
    with pytest.raises(ValueError, match="Authored task session flow requires"):
        SessionPlan.model_validate({**payload, "authored_task_flow": True})


def test_session_plan_default_block_contains_all_conditions_once(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.session.block_count = 1

    session_plan = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=123,
    )

    assert session_plan.schema_version == "1.7.0"
    assert all(entry.run_spec.schema_version == "1.7.0" for entry in session_plan.ordered_entries())
    assert session_plan.block_count == 1
    assert session_plan.total_runs == 4
    assert len(session_plan.blocks) == 1
    assert sorted(session_plan.blocks[0].condition_order) == [
        "condition-1",
        "condition-2",
        "condition-3",
        "condition-4",
    ]
    assert [entry.global_order_index for entry in session_plan.ordered_entries()] == [0, 1, 2, 3]


def test_session_plan_preserves_mixed_condition_timing(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.session.block_count = 1
    multi_condition_project.conditions[0].duty_cycle_mode = DutyCycleMode.CONTINUOUS
    multi_condition_project.conditions[1].duty_cycle_mode = DutyCycleMode.BLANK_50

    session_plan = compile_session_plan(
        multi_condition_project,
        refresh_hz=120.0,
        project_root=multi_condition_project_root,
        random_seed=123,
    )

    displays_by_condition = {
        entry.run_spec.condition.condition_id: entry.run_spec.display
        for entry in session_plan.ordered_entries()
    }
    continuous_display = displays_by_condition[multi_condition_project.conditions[0].condition_id]
    blank_display = displays_by_condition[multi_condition_project.conditions[1].condition_id]

    assert continuous_display.on_frames == continuous_display.frames_per_stimulus
    assert continuous_display.off_frames == 0
    assert blank_display.on_frames == blank_display.frames_per_stimulus // 2
    assert blank_display.off_frames == blank_display.frames_per_stimulus // 2


def test_session_plan_pooled_randomization_is_deterministic_for_fixed_seed(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    plan_a = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=42,
    )
    plan_b = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=42,
    )

    assert len(plan_a.blocks) == 1
    assert plan_a.total_runs == 8
    assert _block_orders(plan_a) == _block_orders(plan_b)
    order = plan_a.blocks[0].condition_order
    assert Counter(order) == {
        condition.condition_id: 2 for condition in multi_condition_project.conditions
    }
    assert all(left != right for left, right in zip(order, order[1:], strict=False))


def test_session_plan_reproducibility_and_seed_variation(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    baseline_plan = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=100,
    )
    repeated_plan = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=100,
    )

    assert _block_orders(baseline_plan) == _block_orders(repeated_plan)
    assert any(
        _block_orders(
            compile_session_plan(
                multi_condition_project,
                refresh_hz=60.0,
                project_root=multi_condition_project_root,
                random_seed=seed,
            )
        )
        != _block_orders(baseline_plan)
        for seed in range(101, 120)
    )


def test_session_plan_reshuffles_images_each_time_condition_is_shown(
    sample_project,
    sample_project_root,
) -> None:
    sample_project.settings.session.block_count = 2
    sample_project.conditions.append(sample_project.conditions[0].model_copy(update={
        "condition_id": "separator", "name": "Separator", "order_index": 1,
        "trigger_code": 2,
    }))

    session_plan = compile_session_plan(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        random_seed=42,
    )
    entries = [entry for entry in session_plan.ordered_entries() if entry.condition_id == "faces"]
    base_orders = [
        [event.image_path for event in entry.run_spec.stimulus_sequence if event.role == "base"]
        for entry in entries
    ]

    assert len(entries) == 2
    assert base_orders[0] != base_orders[1]
    assert all(
        set(base_order)
        == {
            "stimuli/original-images/base-set/base-set-01.png",
            "stimuli/original-images/base-set/base-set-02.png",
            "stimuli/original-images/base-set/base-set-03.png",
        }
        for base_order in base_orders
    )


def test_session_plan_supports_image_and_word_conditions_together(
    sample_project,
    sample_project_root,
) -> None:
    sample_project.conditions.append(
        Condition(
            condition_id="word-condition",
            name="Word Condition",
            base_stimulus_set_id="word-base-set",
            oddball_stimulus_set_id="word-oddball-set",
            sequence_count=1,
            trigger_code=2,
            order_index=1,
        )
    )
    sample_project.stimulus_sets.extend(
        [
            StimulusSet(
                set_id="word-base-set",
                name="Word Base Set",
                modality=StimulusModality.WORD,
                source_dir=None,
                words=["cat", "dog", "cat"],
            ),
            StimulusSet(
                set_id="word-oddball-set",
                name="Word Oddball Set",
                modality=StimulusModality.WORD,
                source_dir=None,
                words=["chair", "table"],
            ),
        ]
    )

    session_plan = compile_session_plan(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        random_seed=42,
    )

    entries_by_condition = {
        entry.condition_id: entry.run_spec for entry in session_plan.ordered_entries()
    }
    assert entries_by_condition["faces"].condition.stimulus_modality == StimulusModality.IMAGE
    assert (
        entries_by_condition["word-condition"].condition.stimulus_modality == StimulusModality.WORD
    )
    word_events = entries_by_condition["word-condition"].stimulus_sequence
    assert all(event.stimulus_modality == StimulusModality.WORD for event in word_events)
    assert all(event.image_path is None for event in word_events)
    assert {event.text for event in word_events if event.role == "base"} == {"cat", "dog"}


def test_session_plan_pools_even_when_legacy_block_flags_are_false(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.session.randomize_conditions_per_block = False

    session_plan = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=42,
    )

    order = session_plan.blocks[0].condition_order
    assert len(session_plan.blocks) == 1
    assert Counter(order) == {
        condition.condition_id: 2 for condition in multi_condition_project.conditions
    }
    assert all(left != right for left, right in zip(order, order[1:], strict=False))


def test_session_plan_transition_settings_force_space_start_metadata(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    default_plan = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=7,
    )

    multi_condition_project.settings.session.inter_condition_mode = (
        InterConditionMode.MANUAL_CONTINUE
    )
    multi_condition_project.settings.session.inter_condition_break_seconds = 5.0
    multi_condition_project.settings.session.continue_key = "return"
    legacy_override_plan = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=7,
    )

    assert default_plan.transition.mode == InterConditionMode.MANUAL_CONTINUE
    assert default_plan.transition.break_seconds is None
    assert default_plan.transition.continue_key == "space"
    assert legacy_override_plan.transition.mode == InterConditionMode.MANUAL_CONTINUE
    assert legacy_override_plan.transition.break_seconds is None
    assert legacy_override_plan.transition.continue_key == "space"


def test_session_plan_generated_ids_avoid_redundant_prefixes(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    session_plan = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=77,
    )

    assert multi_condition_project.meta.project_id not in session_plan.session_id
    assert all(
        session_plan.session_id not in entry.run_id for entry in session_plan.ordered_entries()
    )


def test_session_plan_uses_persisted_session_seed_when_no_override_is_provided(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.session.session_seed = 54321

    session_plan = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
    )

    assert session_plan.random_seed == 54321
    assert session_plan.session_id == "session-0000054321"


def test_session_plan_randomized_fixation_counts_are_seeded_and_non_repeating(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    fixation = multi_condition_project.settings.fixation_task
    fixation.enabled = True
    fixation.target_count_mode = "randomized"
    fixation.target_count_min = 1
    fixation.target_count_max = 3
    fixation.no_immediate_repeat_count = True
    multi_condition_project.settings.session.randomization_mode = "fixed"
    multi_condition_project.settings.session.session_seed = 2468
    multi_condition_project.settings.session.stimulus_seed = 12
    multi_condition_project.settings.session.fixation_seed = 11

    plan_a = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=2468,
    )
    plan_b = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=2468,
    )
    counts = _realized_fixation_counts(plan_a)

    assert counts == _realized_fixation_counts(plan_b)
    assert all(1 <= count <= 3 for count in counts)
    assert all(left != right for left, right in zip(counts, counts[1:], strict=False))
    for entry in plan_a.ordered_entries():
        starts = [event.start_frame for event in entry.run_spec.fixation_events]
        assert starts == sorted(starts)
        assert all(isinstance(start, int) for start in starts)


def test_session_plan_fixed_color_changes_per_condition_produce_expected_realized_count(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    fixation = multi_condition_project.settings.fixation_task
    fixation.enabled = True
    fixation.target_count_mode = "fixed"
    fixation.changes_per_sequence = 4

    session_plan = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=1357,
    )

    assert _realized_fixation_counts(session_plan) == [4] * session_plan.total_runs


def test_session_plan_compile_error_identifies_the_failing_condition(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.session.randomize_conditions_per_block = False
    multi_condition_project.conditions[2].oddball_cycle_repeats_per_sequence = 2
    fixation = multi_condition_project.settings.fixation_task
    fixation.enabled = True
    fixation.target_count_mode = "fixed"
    fixation.changes_per_sequence = 4
    fixation.target_duration_ms = 230
    fixation.min_gap_ms = 1000
    fixation.max_gap_ms = 3000

    with pytest.raises(CompileError) as exc_info:
        compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=123,
        )

    message = str(exc_info.value)
    assert "Condition 'Condition 3' (id 'condition-3') failed compilation" in message
    assert "Color changes are distributed across the full condition duration." in message
    assert "Minimum cycle count needed at 60.00 Hz: 8 total (8 per condition repeat" in message
