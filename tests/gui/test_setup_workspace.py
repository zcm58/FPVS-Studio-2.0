"""Cross-page checks for Setup and nested participant authoring."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog
from tests.gui.helpers import open_created_project, prepare_compile_ready_project

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.task_models import TaskPhase
from fpvs_studio.gui.condition_modifier_dialog import ConditionModifierDialog
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.participant_instructions import ParticipantInstructionsDialog
from fpvs_studio.gui.post_questions_dialog import PostQuestionsDialog


def _prepared(controller, qtbot, tmp_path):
    doc, window = open_created_project(controller, qtbot, tmp_path, "Scene recognition")
    prepare_compile_ready_project(window, tmp_path / "stimuli")
    doc.save()
    window.show_setup_wizard(allow_step_jumps=True)
    window.show()
    wizard = window.setup_wizard_page
    qtbot.waitUntil(lambda: not wizard._next_navigation_busy())
    return doc, wizard


def _plan(doc):
    return compile_session_plan(
        doc.project,
        refresh_hz=60,
        project_root=doc.project_root,
        manifest=doc.manifest,
        random_seed=193,
        session_id="setup-comparison",
    ).model_dump_json()


def test_workspace_navigation_preserves_gates_and_unchanged_session(
    qtbot,
    controller,
    tmp_path,
    monkeypatch,
):
    doc, wizard = _prepared(controller, qtbot, tmp_path)
    rail = wizard.progress_steps
    saved = doc.project_root / "project.json"
    snapshot = saved.read_bytes()
    baseline = _plan(doc)
    wizard.open_wizard(step_key="project", allow_step_jumps=False)
    assert not rail.screens.isEnabled()
    rail.screens.click()
    assert wizard._current_step_key() == "project"
    wizard.open_wizard(step_key="conditions", allow_step_jumps=False)
    qtbot.waitUntil(rail.screens.isEnabled)
    assert not rail.step_items[-1].isEnabled()
    wizard.open_wizard(step_key="review", allow_step_jumps=True)
    assert rail.step_items[-1].isEnabled()
    with monkeypatch.context() as patch:
        patch.setattr(wizard.condition_setup_step, "is_busy", lambda: True)
        wizard._refresh_progress_steps()
        assert not rail.screens.isEnabled()
        assert not rail.step_items[0].isEnabled()
    wizard._refresh_progress_steps()
    opened = []
    execute = ConditionModifierDialog.exec

    def cancel(dialog):
        opened.append(dialog._condition_id)
        QTimer.singleShot(0, dialog.reject)
        return execute(dialog)

    monkeypatch.setattr(ConditionModifierDialog, "exec", cancel)
    rail.screens.setFocus()
    qtbot.keyClick(rail.screens, Qt.Key.Key_Space)
    assert wizard._current_step_key() == "conditions"
    wizard.condition_setup_step.task_button.click()
    assert opened == [doc.project.conditions[0].condition_id] * 2
    assert saved.read_bytes() == snapshot
    assert _plan(doc) == baseline
    qtbot.waitUntil(lambda: not wizard.findChildren(ConditionModifierDialog))


def test_inspecting_setup_and_returning_from_the_stream_keeps_project_clean(
    qtbot, controller, tmp_path
):
    doc, wizard = _prepared(controller, qtbot, tmp_path)
    name = wizard.project_overview_editor.project_name_edit
    name.setFocus()
    qtbot.waitUntil(name.hasFocus)
    wizard.progress_steps.screens.setFocus()
    qtbot.waitUntil(lambda: not name.hasFocus())
    assert not doc.dirty

    wizard.open_wizard(step_key="conditions", allow_step_jumps=True)
    condition = wizard.condition_setup_step
    condition.condition_name_edit.setFocus()
    qtbot.waitUntil(condition.condition_name_edit.hasFocus)
    condition.task_button.setFocus()
    qtbot.waitUntil(lambda: not condition.condition_name_edit.hasFocus())
    assert not doc.dirty

    sequence = ConditionModifierDialog(
        doc, condition_id=doc.project.conditions[0].condition_id, parent=wizard,
    )
    qtbot.addWidget(sequence)
    sequence.show()
    qtbot.waitExposed(sequence)
    assert sequence.desk.return_button.isVisible()
    sequence.desk.return_button.click()
    qtbot.waitUntil(lambda: not sequence.isVisible())
    assert not doc.dirty

    doc.save()
    window = controller.main_window
    assert window.statusBar().currentMessage() == "Project saved."
    doc.update_project_name("A different name")
    assert window.statusBar().currentMessage() != "Project saved."
    assert window.save_state_label.isVisible()


def test_condition_instructions_share_the_sequence_apply_boundary(
    qtbot, controller, tmp_path, monkeypatch
):
    doc, wizard = _prepared(controller, qtbot, tmp_path)
    original = doc.project.conditions[0]
    text = "Look at the center.\n\nWait for the next scene."
    execute = ParticipantInstructionsDialog.exec

    def submit(editor):
        def edit():
            try:
                assert editor.isVisible() and editor.window() is sequence
                editor.text_edit.setPlainText(text)
                editor.accept()
            finally:
                if editor.isVisible():
                    editor.reject()

        QTimer.singleShot(0, edit)
        return execute(editor)

    monkeypatch.setattr(ParticipantInstructionsDialog, "exec", submit)
    for apply in (False, True):
        sequence = ConditionModifierDialog(
            doc, condition_id=original.condition_id, parent=wizard, start_on_stream=True,
        )
        qtbot.addWidget(sequence)
        sequence.show()
        qtbot.waitExposed(sequence)
        assert sequence.desk.instructions_button.isVisible()
        sequence.desk.instructions_button.click()
        assert sequence.apply_button.text() == "Apply to 1 condition"
        assert not doc.dirty
        assert doc.project.conditions[0].instructions == original.instructions
        if apply:
            sequence.apply_button.click()
        else:
            sequence.reject()
        qtbot.waitUntil(lambda view=sequence: not view.isVisible())
        assert doc.dirty is apply
    doc.save()
    reopened = ProjectDocument.open_existing(doc.project_root)
    assert reopened.project.conditions[0].instructions == text
    assert _plan(reopened) == _plan(doc)


def test_nested_question_drafts_commit_together_and_reopen(
    qtbot, controller, tmp_path, monkeypatch
):
    doc, wizard = _prepared(controller, qtbot, tmp_path)
    saved = doc.project_root / "project.json"
    snapshot = saved.read_bytes()
    original = doc.project.model_copy(deep=True)
    sequence = ConditionModifierDialog(
        doc,
        condition_id=doc.project.conditions[0].condition_id,
        parent=wizard,
    )
    qtbot.addWidget(sequence)
    sequence.setModal(True)
    sequence.show()
    qtbot.waitExposed(sequence)
    execute = PostQuestionsDialog.exec
    prompts = {
        TaskPhase.PRE_CONDITION: "What place comes to mind?",
        TaskPhase.POST_CONDITION: "Which details did you recognize?",
    }

    def answer(child):
        def edit():
            try:
                assert QApplication.activeModalWidget() is sequence
                assert child.window() is sequence and child.isVisible()
                assert not sequence.modifier_list.isVisible()
                editor = child.editor
                editor.question_prompt_edit.setPlainText(prompts[child._phase])
                kind = (
                    "short_text" if child._phase == TaskPhase.PRE_CONDITION else "multiple_choice"
                )
                editor.question_kind_combo.setCurrentIndex(
                    editor.question_kind_combo.findData(kind)
                )
                child.apply_button.click()
                assert child.result() == QDialog.DialogCode.Accepted
            finally:
                if child.isVisible():
                    child.reject()

        QTimer.singleShot(0, edit)
        return execute(child)

    monkeypatch.setattr(PostQuestionsDialog, "exec", answer)
    for button in (sequence.before_questions_button, sequence.questions_button):
        button.click()
        assert sequence.modifier_list.isVisible()
        assert doc.project == original and saved.read_bytes() == snapshot
    sequence.apply_button.click()
    qtbot.waitUntil(lambda: not sequence.isVisible(), timeout=8000)
    assert sequence.result() == QDialog.DialogCode.Accepted
    assert saved.read_bytes() == snapshot
    doc.save()
    reopened = ProjectDocument.open_existing(doc.project_root)
    condition = reopened.project.conditions[0]
    modules = {item.task_id: item for item in reopened.project.task_modules}
    for phase, bindings in (
        (TaskPhase.PRE_CONDITION, condition.pre_task_bindings),
        (TaskPhase.POST_CONDITION, condition.post_task_bindings),
    ):
        assert len(bindings) == 1
        question = modules[bindings[0].task_id].steps[0].questions[0]
        assert question.prompt == prompts[phase]
    assert _plan(reopened) == _plan(doc)
