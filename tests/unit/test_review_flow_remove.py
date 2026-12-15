"""Review actions exercise the production document mutation seam without loading Qt."""

from types import SimpleNamespace

import pytest

from fpvs_studio.core.attentional_blink_presets import create_attentional_blink_recall_task
from fpvs_studio.core.condition_modifiers import (
    assign_modifier,
    create_backward_counting_modifier,
    create_image_memory_modifier,
)
from fpvs_studio.core.masking_presets import create_masking_modifier
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.participant_design import ScreenDesign
from fpvs_studio.core.post_questions import (
    apply_post_questionnaire,
    apply_pre_questionnaire,
    make_post_questionnaire,
    make_pre_questionnaire,
    make_yes_no_question,
)
from fpvs_studio.core.task_models import (
    TaskBinding,
    TaskBranchRule,
    TaskModule,
    TaskOccurrence,
    TaskPhase,
    TaskStep,
)
from fpvs_studio.gui.document_conditions import DocumentConditionMixin
from fpvs_studio.gui.review_flow_remove import removal_for


class _Document(DocumentConditionMixin):
    def __init__(self, project):
        self._project = project
        self.changes = 0

    @property
    def project(self):
        return self._project

    def _replace_project(self, project):
        self._project = project
        self.changes += 1


def _page(module, phase=TaskPhase.POST_CONDITION, index=0, question=0):
    step = module.steps[index] if module.steps else None
    return SimpleNamespace(
        phase=phase, module=module, step=step,
        question=step.questions[question] if step and step.questions else None,
    )


def _intro():
    return TaskStep(step_id="intro", kind="instruction", text="Look ahead.", continue_key="space")


@pytest.mark.parametrize("factory", [
    create_backward_counting_modifier, create_image_memory_modifier,
])
def test_remove_linked_pair_only_from_selected_condition(multi_condition_project, factory):
    ids = [c.condition_id for c in multi_condition_project.conditions[:2]]
    project = assign_modifier(multi_condition_project, factory(), ids)
    original = project.model_dump_json()
    doc = _Document(project)
    if factory == create_backward_counting_modifier:
        baseline = _page(project.task_modules[0], TaskPhase.PRE_CONDITION)
        assert removal_for(project, ids[0], baseline) is None
    action = removal_for(project, ids[0], _page(project.task_modules[-1]))
    assert "linked" in action.label
    undo = action.apply(doc)
    assert doc.changes == 1 and undo.can_undo(doc)
    assert not doc.project.conditions[0].pre_task_bindings
    assert not doc.project.conditions[0].post_task_bindings
    assert doc.project.conditions[1:] == project.conditions[1:]
    assert doc.project.task_modules == project.task_modules
    final = removal_for(doc.project, ids[1], _page(doc.project.task_modules[-1]))
    if factory == create_backward_counting_modifier:
        assert "baseline" in final.confirmation
    final.apply(doc)
    assert not doc.project.condition_modifiers and not doc.project.task_modules
    assert not undo.can_undo(doc)
    assert project.model_dump_json() == original


@pytest.mark.parametrize("phase", list(TaskPhase))
def test_shared_question_removal_keeps_sibling_design(multi_condition_project, phase):
    ids = [c.condition_id for c in multi_condition_project.conditions[:2]]
    after = phase == TaskPhase.POST_CONDITION
    make = make_post_questionnaire if after else make_pre_questionnaire
    apply = apply_post_questionnaire if after else apply_pre_questionnaire
    module = make([make_yes_no_question("Ready?", question_id=key)
                   for key in ("first", "second")], task_id="questions")
    module.steps[0].screen_designs = {
        q.question_id: ScreenDesign() for q in module.steps[0].questions
    }
    project = apply(multi_condition_project, module, ids)
    doc = _Document(project)
    page = _page(project.task_modules[0], phase, question=1)
    undo = removal_for(project, ids[0], page).apply(doc)
    private = doc.project.task_modules[-1]
    assert private.task_id != module.task_id and private.simple_post_questions == after
    first = doc.project.conditions[0]
    bindings = first.post_task_bindings if after else first.pre_task_bindings
    assert bindings[0].task_id == private.task_id
    assert private.steps[0].questions == module.steps[0].questions[:1]
    assert list(private.steps[0].screen_designs) == ["first"]
    assert doc.project.conditions[1] == project.conditions[1]
    assert doc.project.task_modules[0] == module
    assert ProjectFile.model_validate_json(doc.project.model_dump_json()) == doc.project
    assert removal_for(doc.project, ids[0], page) is None
    undo.undo(doc)
    assert doc.project == project and doc.changes == 2 and not undo.can_undo(doc)


def test_custom_step_preserves_neighbor_and_unrelated_occurrence(sample_project):
    module = TaskModule(task_id="custom", name="Task", steps=[
        _intro(), _intro().model_copy(update={"step_id": "break"}),
    ])
    sample_project.task_modules = [module]
    binding = TaskBinding(task_id="custom", occurrence=TaskOccurrence.FIRST_OCCURRENCE)
    sample_project.conditions[0].pre_task_bindings = [binding]
    doc = _Document(sample_project)
    removal_for(doc.project, "faces", _page(module, TaskPhase.PRE_CONDITION)).apply(doc)
    assert doc.project.conditions[0].pre_task_bindings == [binding]
    assert doc.project.task_modules[0].steps == module.steps[1:]
    page = _page(doc.project.task_modules[0], TaskPhase.PRE_CONDITION)
    removal_for(doc.project, "faces", page).apply(doc)
    assert not doc.project.conditions[0].pre_task_bindings and not doc.project.task_modules


def test_protect_scoring_branches_and_native_masking(sample_project):
    masked = assign_modifier(sample_project, create_masking_modifier(), ["faces"])
    assert removal_for(masked, "faces", _page(masked.task_modules[-1])) is None
    task = create_attentional_blink_recall_task()
    sample_project.task_modules = [task]
    sample_project.conditions[0].post_task_bindings = [TaskBinding(task_id=task.task_id)]
    assert removal_for(sample_project, "faces", _page(task)) is None
    task.task_id = "branch"
    sample_project.conditions[0].post_task_bindings[0].task_id = task.task_id
    task.steps[0].branch_rules = [TaskBranchRule(
        rule_id="skip", question_id=task.steps[0].questions[0].question_id,
        operator="answered", next_step_id=task.steps[1].step_id,
    )]
    assert removal_for(sample_project, "faces", _page(task, index=1)) is None


def test_clear_instructions_requires_explicit_context_and_guards_stale_edits(sample_project):
    sample_project.conditions[0].instructions = "Watch the center."
    doc = _Document(sample_project)
    assert removal_for(doc.project, "faces", None) is None
    action = removal_for(doc.project, "faces", None, instructions=True)
    doc.project.conditions[0].instructions = "New instructions."
    with pytest.raises(ValueError, match="project changed"):
        action.apply(doc)
    assert doc.changes == 0
    undo = removal_for(doc.project, "faces", None, instructions=True).apply(doc)
    assert not doc.project.conditions[0].instructions
    doc.project.conditions[0].name = "New name"
    assert not undo.can_undo(doc)
    with pytest.raises(ValueError, match="project changed"):
        undo.undo(doc)
    assert doc.changes == 1 and doc.project.conditions[0].name == "New name"
