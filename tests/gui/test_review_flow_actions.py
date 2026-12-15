"""Review uses the existing participant workspace and its detached child editors."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QDialog

from fpvs_studio.core.condition_modifiers import assign_modifier, create_backward_counting_modifier
from fpvs_studio.core.post_questions import (
    apply_post_questionnaire,
    make_post_questionnaire,
    make_yes_no_question,
)
from fpvs_studio.core.task_models import TaskPhase
from fpvs_studio.gui.condition_modifier_dialog import ConditionModifierDialog
from fpvs_studio.gui.condition_setup_step import ConditionSetupStep
from fpvs_studio.gui.condition_task_dialog import ConditionTaskDialog
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.participant_sequence import sequence
from fpvs_studio.gui.post_questions_dialog import PostQuestionsDialog


def test_review_targets_the_requested_condition_and_question(qtbot, tmp_path, monkeypatch):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Review")
    first = document.create_condition(name="Words")
    second = document.create_condition(name="Pictures")
    module = make_post_questionnaire([
        make_yes_no_question("Recognized?", question_id=key) for key in ("apple", "pear")
    ])
    document.apply_condition_modifier_project(
        apply_post_questionnaire(document.project, module, [second]),
    )
    step = ConditionSetupStep(document)
    qtbot.addWidget(step)
    step.condition_search_edit.setText("Words")
    assert step.select_review_condition(second)
    assert not step.condition_list.currentItem().isHidden()
    assert step.select_review_condition(first)
    target = sequence(document.project, second, {TaskPhase.POST_CONDITION: {module.task_id}})[-1]
    seen = []

    def inspect(workspace):
        seen.append((workspace._condition_id, workspace._page.identity))
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(ConditionModifierDialog, "exec", inspect)
    step.open_review_screen(second, page=target)
    assert seen == [(second, target.identity)]
    assert step.selected_condition_id() == first
    assert step.condition_search_edit.text() == "Words"


@pytest.mark.parametrize(
    ("phase", "action", "kind"),
    [
        (TaskPhase.PRE_CONDITION, "text", "short_text"),
        (TaskPhase.POST_CONDITION, "choice", "multiple_choice"),
        (TaskPhase.POST_CONDITION, "rating", "rating"),
    ],
)
def test_review_question_preserves_linked_screens_and_cancel(
    qtbot, tmp_path, monkeypatch, phase, action, kind,
):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Review")
    key = document.create_condition(name="Counting")
    linked = create_backward_counting_modifier()
    document.apply_condition_modifier_project(assign_modifier(document.project, linked, [key]))
    saved = document.project.model_dump()
    workspace = ConditionModifierDialog(document, condition_id=key, start_on_stream=True)
    qtbot.addWidget(workspace)
    seen = []

    def answer(dialog):
        seen.append(dialog._phase)
        assert dialog.editor.question_list.count() == 1
        assert dialog.editor.question_kind_combo.currentData() == kind
        assert not dialog.editor.question_prompt_edit.toPlainText()
        dialog.editor.question_prompt_edit.setPlainText("How confident are you?")
        dialog.accept()
        assert dialog.project_result is not None, dialog.status.text()
        return dialog.result()

    monkeypatch.setattr(PostQuestionsDialog, "exec", answer)
    workspace.prepare_review(page=None, phase=phase, action=action)
    workspace.show()
    qtbot.waitUntil(lambda: bool(seen))
    assert seen == [phase]
    assert workspace._page.question.kind.value == kind
    condition = workspace._build_project().conditions[0]
    assert condition.pre_task_bindings[-1].task_id == linked.modifier.pre_task_ids[-1]
    assert condition.post_task_bindings[0].task_id == linked.modifier.post_task_ids[0]
    workspace.reject()
    assert document.project.model_dump() == saved


@pytest.mark.parametrize(
    ("phase", "template"),
    [(TaskPhase.PRE_CONDITION, "words"), (TaskPhase.POST_CONDITION, "break")],
)
def test_review_adds_editable_tasks_in_the_requested_phase(
    qtbot, tmp_path, monkeypatch, phase, template,
):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Review")
    key = document.create_condition(name="Pictures")
    saved = document.project.model_dump()
    workspace = ConditionModifierDialog(document, condition_id=key, start_on_stream=True)
    qtbot.addWidget(workspace)
    seen = []

    def fill(dialog):
        editor = dialog.pre_editor if phase == TaskPhase.PRE_CONDITION else dialog.post_editor
        seen.append(dialog.phase_tabs.currentWidget())
        assert seen == [editor]
        step = editor.module_editor.step_editor
        if template == "words":
            assert step.option_table.rowCount() == 4
            for row, word in enumerate(["lamp", "paper", "table", "rose"]):
                step.option_table.item(row, 1).setText(word)
        else:
            assert "break" in step.prompt_edit.toPlainText()
        dialog.accept()
        assert dialog.staged_result is not None, dialog.validation_label.text()
        return dialog.result()

    monkeypatch.setattr(ConditionTaskDialog, "exec", fill)
    workspace.prepare_review(page=None, phase=phase, action=template)
    workspace.show()
    qtbot.waitUntil(lambda: bool(seen))
    assert workspace._page.phase == phase
    assert workspace._page.step.step_id == template
    assert document.project.model_dump() == saved
    workspace.accept()
    qtbot.waitUntil(lambda: workspace._active_task is None, timeout=10000)
    assert workspace.result() == QDialog.DialogCode.Accepted, workspace.status.text()
    screen = document.project.task_modules[0].steps[0]
    assert screen.step_id == template
    if template == "words":
        assert [item.text for item in screen.items] == ["lamp", "paper", "table", "rose"]
