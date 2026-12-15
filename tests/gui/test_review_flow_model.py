"""Read-only authoring projections, with no runtime, asset reads or session RNG writes."""

import random

import pytest
from tests.unit.test_compiler_mixed_session import mixed_project

from fpvs_studio.core.attentional_blink_presets import populate_attentional_blink_stream
from fpvs_studio.core.condition_modifiers import assign_modifier, create_image_memory_modifier
from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.masking import MaskingCatchTrialSettings, condition_masking
from fpvs_studio.core.masking_presets import apply_masking_timing_defaults, create_masking_modifier
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.post_questions import (
    apply_post_questionnaire,
    apply_pre_questionnaire,
    make_post_questionnaire,
    make_pre_questionnaire,
    make_yes_no_question,
)
from fpvs_studio.core.session_ordering import randomized_condition_blocks
from fpvs_studio.core.task_models import TaskOccurrence
from fpvs_studio.gui.participant_sequence import CUSTOM, POST_QUESTIONS, PRE_QUESTIONS
from fpvs_studio.gui.review_flow_model import build_flow


def _orders(flow):
    return [[row.condition_id for row in group.rows] for group in flow.groups]


def test_preview_stays_local_to_each_randomized_group(sample_project, sample_project_root):
    project = mixed_project(sample_project, sample_project_root)
    saved = project.model_dump_json()
    state = random.getstate()
    flow = build_flow(project)
    assert len(flow.groups) == 2
    first, mask = flow.groups
    assert first.shuffled and not mask.shuffled
    assert [node.label for node in flow.start] == ["Fixation tutorial", "Counting baseline"]
    assert flow.start[0].detail == "Off" and flow.start[1].detail == "2 s"
    assert len(flow.start[1].pages) == 3
    by_id = {row.condition_id: row for row in first.rows}
    assert set(by_id) == {"easy", "memory", "counting"}
    assert by_id["easy"].before[0].tooltip == "Look at the center."
    assert by_id["easy"].before[0].route == "instructions"
    assert by_id["memory"].before[0].label == "Remember 4 images"
    assert by_id["memory"].after[0].label == "Choose 4 of 8"
    assert [n.label for n in by_id["counting"].before] == ["Count back by 13"]
    assert [n.label for n in by_id["counting"].after] == ["Enter final number"]
    row, = mask.rows
    assert not row.can_add and len(row.before[0].pages) == 2
    assert len(row.after[0].pages) == 3
    assert [n.icon for n in flow.finish] == ["pause", "fix", "finish"]
    assert "8 s of stimulation" in flow.summary
    alternatives = [build_flow(project, preview_seed=i) for i in range(5)]
    assert len({tuple(_orders(f)[0]) for f in alternatives}) > 1
    assert all(_orders(f)[1] == ["mask"] for f in alternatives)
    assert random.getstate() == state
    assert project.model_dump_json() == saved


def test_masks_keep_opening_and_closing_scoped_to_group(sample_project, sample_project_root):
    project = mixed_project(sample_project, sample_project_root)
    project.settings.session.block_count = 2
    condition_masking(project, project.conditions[0]).catch_trial = MaskingCatchTrialSettings(
        trigger_code=10,
    )
    flow = build_flow(project)
    mask = flow.groups[-1]
    assert len(mask.rows) == 3
    assert sum(r.stream.label.startswith("Catch") for r in mask.rows) == 1
    assert mask.rows[0].before and not any(r.before for r in mask.rows[1:])
    assert all(r.after[-1].icon == "fix" for r in mask.rows[:-1])
    assert not flow.groups[0].finish
    assert [n.icon for n in flow.finish] == ["pause", "fix", "finish"]


@pytest.mark.parametrize("saved", [True, False])
def test_fixed_orders_never_change_on_preview(multi_condition_project, saved):
    project = multi_condition_project
    session = project.settings.session
    session.condition_ordering = "randomized_blocks"
    session.randomization_mode = "fixed"
    session.session_seed = 91
    counts = {c.condition_id: 2 for c in project.conditions}
    expected = randomized_condition_blocks(counts, seed=43 if saved else 91)
    if saved:
        session.saved_condition_order = [key for block in expected for key in block]
    for seed in (0, 1):
        flow = build_flow(project, preview_seed=seed)
        assert _orders(flow) == expected
        assert not any(g.shuffled or g.finish for g in flow.groups)


def test_occurrence_and_question_identity(sample_project):
    project = sample_project
    project.settings.session.block_count = 2
    project.settings.fixation_task.accuracy_task_enabled = True
    project.settings.fixation_task.participant_tutorial_enabled = True
    pre = make_pre_questionnaire(
        [make_yes_no_question("Ready?", question_id="ready")], task_id="intro",
    )
    post = make_post_questionnaire(
        [make_yes_no_question("Done?", question_id="done")], task_id="response",
    )
    project = apply_pre_questionnaire(project, pre, ["faces"])
    project = apply_post_questionnaire(project, post, ["faces"])
    flow = build_flow(project)
    assert flow.start[0].detail == "On"
    row = flow.groups[0].rows[0]
    assert row.before[0].page.key == PRE_QUESTIONS
    assert row.before[0].page.module is project.task_modules[0]
    assert row.after[0].page.key == POST_QUESTIONS
    assert row.after[0].page.page_id == "done"
    assert row.after[-1].route == "response"
    binding = project.conditions[0].pre_task_bindings[0]
    binding.occurrence = TaskOccurrence.FIRST_OCCURRENCE
    binding.replaces_condition_start_gate = True
    first, last = build_flow(project).groups[0].rows
    assert len(first.before) == 1 and first.before[0].page.key == CUSTOM
    assert len(last.before) == 1 and last.before[0].route == "instructions"


def test_empty_invalid_and_large_counts_still_allow_review(sample_project, multi_condition_project):
    sample_project.conditions.clear()
    assert not build_flow(sample_project).groups
    project = multi_condition_project
    project.conditions[0].presentation_count = 13
    group, = build_flow(project).groups
    assert not group.shuffled and "separate" in group.hint
    project.conditions[0].presentation_count = 1_000_000
    flow = build_flow(project)
    assert len(flow.groups[0].rows) == 4
    assert "×1000000" in flow.groups[0].rows[0].stream.detail


def test_partial_memory_draft_does_not_claim_ready_images(sample_project):
    project = assign_modifier(sample_project, create_image_memory_modifier(), ["faces"])
    row = build_flow(project).groups[0].rows[0]
    assert row.before[0].detail == "0 of 4"
    assert row.after[0].detail == "0 of 8"


def test_only_possible_order_does_not_offer_shuffle(multi_condition_project):
    project = multi_condition_project
    project.conditions = project.conditions[:2]
    project.conditions[0].presentation_count = 3
    group, = build_flow(project).groups
    assert not group.shuffled
    assert [row.condition_id for row in group.rows] == [
        "condition-1", "condition-2", "condition-1", "condition-2", "condition-1",
    ]


def test_masking_suppresses_generic_fixation_and_keeps_cross_after_extra_questions(sample_project):
    project = apply_masking_timing_defaults(
        assign_modifier(sample_project, create_masking_modifier(), ["faces"]),
    )
    post = make_post_questionnaire(
        [make_yes_no_question("Confident?", question_id="confidence")], task_id="response",
    )
    project = apply_post_questionnaire(project, post, ["faces"])
    project.settings.fixation_task.accuracy_task_enabled = True
    project.settings.fixation_task.participant_tutorial_enabled = True
    flow = build_flow(project)
    assert flow.start[0].detail == "Off"
    first, second, last = flow.groups[0].rows
    for row in (first, second):
        assert [n.label for n in row.after] == [
            "Masking questions", "Break", "Confident?", "Fixation",
        ]
        assert row.after[-1].page.phase.value == "post_condition"
    assert [n.label for n in last.after] == [
        "Masking questions", "Break", "Fixation", "Thank you", "Confident?",
    ]


def test_only_ordinary_streams_use_project_accuracy(sample_project, sample_project_root):
    project = mixed_project(sample_project, sample_project_root)
    project.settings.fixation_task.accuracy_task_enabled = True
    project.settings.fixation_task.participant_tutorial_enabled = True
    flow = build_flow(project)
    assert flow.start[0].detail == "On"
    assert all(row.after[-1].route == "response" for row in flow.groups[0].rows)
    assert all(node.route != "response" for node in flow.groups[1].rows[0].after)
    assert [node.icon for node in flow.finish] == ["pause", "fix", "finish"]


def test_native_ab_blocks_retain_recall_and_only_actual_breaks(sample_project):
    draft = ProjectFile(
        meta=sample_project.meta, experiment_category=ExperimentCategory.ATTENTIONAL_BLINK,
    )
    draft.settings.protocol.base_hz = 10
    project = populate_attentional_blink_stream(draft)
    project.settings.session.block_count = 2
    project.settings.display.preferred_refresh_hz = 60
    pooled, = build_flow(project).groups
    assert not pooled.finish
    assert all(r.stream.detail == "10 Hz · 5 s" for r in pooled.rows)
    assert all([n.page.page_id for n in r.after if n.page] == [
        "t1-recall", "t2-recall",
    ] for r in pooled.rows)
    project.settings.session.randomize_across_blocks = False
    first, last = build_flow(project).groups
    assert first.finish[0].label == "Block break" and not last.finish


def test_invalid_group_binding_keeps_review_accessible(sample_project):
    pre = make_pre_questionnaire(
        [make_yes_no_question("Ready?", question_id="ready")], task_id="intro",
    )
    project = apply_pre_questionnaire(sample_project, pre, ["faces"])
    project.conditions[0].pre_task_bindings[0].occurrence = TaskOccurrence.FIRST_STREAM_GROUP_ENTRY
    group, = build_flow(project).groups
    assert "require masking" in group.hint
    assert group.rows[0].before[0].page.module is project.task_modules[0]
