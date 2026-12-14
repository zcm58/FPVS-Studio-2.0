"""Visible editor, preview, and detached draft integration."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QScreen
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from fpvs_studio.core.participant_design import ScreenDesign
from fpvs_studio.gui.condition_task_drafts import TaskOptionDraft, TaskQuestionDraft, TaskStepDraft
from fpvs_studio.gui.condition_task_step_editor import TaskStepEditor
from fpvs_studio.gui.screen_designer import ScreenDesignerDialog


def _sample():
    return TaskStepDraft(
        "memory", kind="questionnaire", title="Picture memory",
        prompt="Think back to the pictures you just saw.", submission_mode="explicit",
        questions=[
            TaskQuestionDraft(
                "features", kind="multiple_choice", maximum_selections=2,
                prompt="Which features helped you recognize the pictures?",
                options=[TaskOptionDraft(k, k.title()) for k in ("color", "shape", "texture")],
            ),
            TaskQuestionDraft("why", kind="long_text", prompt="What do you remember?"),
            TaskQuestionDraft("word", kind="short_text", prompt="Name one picture."),
            TaskQuestionDraft("scale", kind="rating", prompt="How sure are you?"),
        ],
    )


def _open(qtbot, tmp_path, step, **kwargs):
    dialog = ScreenDesignerDialog(tmp_path, step, **kwargs)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.activateWindow()
    qtbot.waitUntil(lambda: dialog.windowHandle().isExposed() and dialog.isActiveWindow())
    assert not dialog.board.view.errors()
    assert not dialog.message.text()
    return dialog


@pytest.mark.parametrize("width,height", [(1024, 640), (1280, 780)])
def test_canvas_drag_inspect_history_and_reopen(qtbot, tmp_path, width, height):
    step = _sample()
    dialog = _open(qtbot, tmp_path, step)
    available = dialog.screen().availableGeometry()
    if available.width() >= 1048 and available.height() >= 688:
        assert dialog.width() <= available.width() - 24
        assert dialog.height() <= available.height() - 48
        assert available.contains(dialog.apply.mapToGlobal(dialog.apply.rect().center()))
    dialog.resize(width, height)
    qtbot.waitUntil(lambda: dialog.size() == QSize(width, height))
    canvas = dialog.board.canvas
    assert canvas.geometry() == dialog.board.view.geometry()
    assert canvas.width() > 420
    assert isinstance(dialog.target.itemData(3), QScreen)
    for widget in (dialog.apply, dialog.layers, dialog.target, dialog.preview_button,
                   dialog.inspector, dialog.columns, dialog.reference, dialog.cancel):
        assert widget.isVisible()
        assert dialog.rect().contains(widget.rect().translated(widget.mapTo(dialog, QPoint())))
    assert dialog.reference.fontMetrics().horizontalAdvance(
        dialog.reference.text()
    ) <= dialog.reference.width()
    center = QPoint(canvas.width() // 2, round(canvas.height() * 62 / 600))
    end = center + QPoint(12, 0)
    dialog.grid.click()
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=center)
    QTest.mouseMove(canvas, end)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=end)
    assert dialog.edits.state.selected == "heading"
    assert len(dialog.edits.undo) == 1
    moved = dialog.edits.design.elements["heading"].box
    assert moved.x > 72
    QTest.keyClick(canvas, Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier)
    assert dialog.inspector.position["x"].value() == moved.x - 10
    qtbot.waitUntil(canvas.hasFocus)
    QTest.keyClick(dialog.windowHandle(), Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert dialog.inspector.position["x"].value() == moved.x
    QTest.keyClick(dialog.windowHandle(), Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert dialog.inspector.position["x"].value() == moved.x - 10
    align = dialog.inspector.align_to
    align.activated.emit(align.findData("right"))
    assert dialog.inspector.position["x"].value() == 144
    dialog.inspector.auto.click()
    assert dialog.inspector.position["x"].value() == 72
    dialog.defaults.click()
    size = dialog.inspector.style_fields["size"]
    size.setValue(21)
    dialog.select("question")
    assert size.value() == 21
    size.setValue(25)
    reset = dialog.inspector.rows["size"][1]
    assert reset.isEnabled()
    reset.click()
    assert size.value() == 21 and not reset.isEnabled()
    dialog.columns.setValue(2)
    dialog.apply.click()
    assert dialog.result() == QDialog.DialogCode.Accepted, dialog.message.text()
    assert step == _sample()
    saved = dialog.result_step
    assert set(saved.screen_designs) == {"features"}
    assert saved.screen_designs["features"].style.family is None
    reopened = _open(qtbot, tmp_path, saved)
    assert reopened.columns.value() == 2
    assert reopened.inspector.style_fields["size"].value() == 21
    reopened.reset.click()
    assert not reopened.edits.state.step.screen_designs
    reopened.cancel.click()
    assert reopened.result_step == saved


def test_invalid_draft_recovery_panels_and_text(qtbot, tmp_path):
    step = _sample()
    dialog = _open(qtbot, tmp_path, step)
    dialog.select("question")
    content = dialog.inspector.content
    content.setFocus()
    content.selectAll()
    content.insertPlainText("What stood out?")
    dialog.board.canvas.setFocus()
    qtbot.waitUntil(lambda: "What stood out?" in dialog.pages.currentText())
    dialog.inspector.position["y"].setValue(32)
    assert "overlap" in dialog.message.text()
    assert not dialog.preview_button.isEnabled() and not dialog.apply.isEnabled()
    dialog.undo.click()
    assert dialog.apply.isEnabled()
    dialog.add_panel.click()
    first = dialog.edits.state.selected
    dialog.add_panel.click()
    second = dialog.edits.state.selected
    assert first != second and dialog.lower_layer.isEnabled()
    dialog.lower_layer.click()
    assert dialog.edits.design.elements[first].layer > dialog.edits.design.elements[second].layer
    dialog.remove_panel.click()
    assert dialog.edits.design.panels == (first,)
    dialog.select("question")
    dialog.inspector.style_fields["size"].setValue(500)
    dialog._switch(1)
    dialog.apply.click()
    assert dialog.isVisible() and dialog.message.text()
    assert dialog.edits.state.page == "features"
    dialog.undo.click()
    dialog.apply.click()
    assert dialog.result() == QDialog.DialogCode.Accepted, dialog.message.text()
    assert dialog.result_step.questions[0].prompt == "What stood out?"
    assert step == _sample()


@pytest.mark.parametrize("page", ["features", "why", "word", "scale"])
def test_preview_submit_escape_and_cleanup(qtbot, tmp_path, page):
    step = _sample()
    dialog = _open(qtbot, tmp_path, step, page=page, appearance_only=True)
    dialog.target.setCurrentIndex(0)
    dialog.select("answer" if page in ("why", "word") else "question")
    assert not dialog.inspector.content.isVisible()
    for submit in (True, False):
        dialog.preview_button.click()
        view = dialog._preview
        assert view is not None, dialog.message.text()
        qtbot.waitUntil(lambda view=view: view.isExposed() and view.isActive())
        assert view.size() == QSize(800, 500)
        answers = []
        view.submitted.connect(answers.append)
        if submit:
            if page in ("why", "word"):
                QTest.keyClick(view, Qt.Key.Key_T)
            else:
                QTest.keyClick(view, Qt.Key.Key_Space)
                if page == "features":
                    QTest.keyClick(view, Qt.Key.Key_Tab)
                    QTest.keyClick(view, Qt.Key.Key_Space)
            QTest.keyClick(view, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
            if page == "features":
                QTest.keyClick(view, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
            QTest.keyClick(view, Qt.Key.Key_Return)
            assert len(answers) == 1
            if page == "features":
                assert answers[0]["choices"] == ("option-color", "option-shape")
            if page in ("why", "word"):
                assert answers[0]["text"] == {"answer": "t"}
        else:
            QTest.keyClick(view, Qt.Key.Key_Escape)
            assert not answers
        qtbot.waitUntil(lambda: dialog._preview is None)
        assert dialog.isVisible() and dialog.edits.state.step == step
    dialog.preview_button.click()
    assert dialog._preview is not None
    dialog.reject()
    assert dialog._preview is None
    assert not list(tmp_path.iterdir())


def test_advanced_question_rename_delete_and_reuse(qtbot, tmp_path):
    step = _sample()
    step.screen_designs = {"features": ScreenDesign(columns=2)}
    editor = TaskStepEditor(tmp_path)
    qtbot.addWidget(editor)
    editor.set_step(step)
    questions = editor.questionnaire_editor
    questions.question_id_edit.clear()
    questions.question_id_edit.setText("question")
    assert editor.step().screen_designs == {"question": ScreenDesign(columns=2)}
    questions.remove_button.click()
    questions.add_button.click()
    assert editor.step().questions[-1].question_id == "question"
    assert not editor.step().screen_designs
    assert set(step.screen_designs) == {"features"}
