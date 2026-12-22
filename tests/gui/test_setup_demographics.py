"""Live demographics authoring uses ephemeral launch controls in Setup."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QAbstractAnimation, QPoint, Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)
from tests.gui.helpers import assert_visible_children_within_parent, open_created_project

from fpvs_studio.core.demographics import (
    DEMOGRAPHICS_OPTION_COUNT_LIMIT,
    default_demographics_questions,
)
from fpvs_studio.gui.components import (
    apply_setup_wizard_theme,
    apply_studio_reduce_motion,
    apply_studio_theme,
)
from fpvs_studio.gui.demographics_form import DemographicsForm
from fpvs_studio.gui.demographics_setup_step import DemographicsSetupStep
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.packaged_smoke import _verification_palette


def _workspace(qtbot, tmp_path, *, dark=False, width=870, height=478):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Question preview")
    root = QWidget()
    root.setPalette(_verification_palette(dark=dark))
    apply_studio_theme(root)
    qtbot.addWidget(root)
    layout = QVBoxLayout(root)
    layout.setContentsMargins(0, 0, 0, 0)
    step = DemographicsSetupStep(document, root)
    apply_setup_wizard_theme(step)
    layout.addWidget(step)
    assert step.preview.form is None
    root.resize(width, height)
    root.show()
    qtbot.waitUntil(lambda: step.preview.form is not None and step.preview.form.isVisible())
    root.resize(width, height)
    QApplication.processEvents()
    assert step.size().toTuple() == (width, height)
    return document, root, step


def _wait_for_field(qtbot, step, field_type, suffix):
    def field():
        form = step.preview.form
        if form is None:
            return None
        question = step.question_list.currentItem().data(Qt.ItemDataRole.UserRole)
        return form.findChild(field_type, f"participant_{question}_{suffix}")

    qtbot.waitUntil(lambda: field() is not None and field().isVisible())
    return field()


def _check_fit(step):
    QApplication.processEvents()
    assert_visible_children_within_parent(step, allow_scroll_content=True)
    for button in step.findChildren(QPushButton):
        if button.isVisible() and button.text():
            assert button.width() >= button.sizeHint().width(), button.text()
    for label in step.findChildren(QLabel):
        if label.isVisible() and label.text() and label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()


@pytest.mark.parametrize("width,height,dark", [(870, 478, False), (1040, 624, True)])
def test_question_selection_exercises_unsaved_launch_controls(
    qtbot, tmp_path, width, height, dark,
):
    document, root, step = _workspace(qtbot, tmp_path, width=width, height=height, dark=dark)
    before = document.project.model_copy(deep=True)
    age = _wait_for_field(qtbot, step, QLineEdit, "edit")
    assert age.validator() is not None
    age.setText("32")
    _check_fit(step)
    step.question_list.setCurrentRow(1)
    female = _wait_for_field(qtbot, step, QRadioButton, "option_0")
    female.click()
    assert female.isChecked()
    assert not step.has_pending_edits()
    assert document.project == before
    step.question_list.setCurrentRow(3)
    assert step.editor.fixation_note.isVisible()
    yes_no = _wait_for_field(qtbot, step, QComboBox, "combo")
    yes_no.setCurrentIndex(2)
    assert yes_no.currentData() is True
    assert document.project == before
    _check_fit(step)
    step.question_list.setCurrentRow(0)
    assert not step.editor.fixation_note.isVisible()
    assert not _wait_for_field(qtbot, step, QLineEdit, "edit").text()
    root.hide()
    assert step.preview.form is None
    assert step.flush_pending_edits()
    assert document.project == before


@pytest.mark.parametrize("dark", [False, True])
def test_long_choices_and_other_keep_preview_and_actions_reachable(qtbot, tmp_path, dark):
    document, _root, step = _workspace(qtbot, tmp_path, dark=dark)
    step.add_button.click()
    editor = step.editor
    assert step.preview.form is None
    assert "wording" in step.preview.message.text()
    prompt = ("Which languages do you use at home or at work? " * 5).strip()
    editor.prompt_edit.setText(prompt)
    editor.kind_combo.setCurrentIndex(editor.kind_combo.findData("checkboxes"))
    editor._option_edits[0].setText("English")
    editor._option_edits[1].setText("Spanish")
    editor.other_button.click()
    for index in range(2, DEMOGRAPHICS_OPTION_COUNT_LIMIT):
        editor.add_option_button.click()
        editor._option_edits[-1].setText(f"Language {index + 1}")
    other = _wait_for_field(qtbot, step, QCheckBox, "other_option")
    other.click()
    other_answer = _wait_for_field(qtbot, step, QLineEdit, "other_edit")
    assert other_answer.isEnabled()
    other_answer.setText("Preview entry")
    step.preview.form.ensureWidgetVisible(other_answer)
    assert step.preview.form.verticalScrollBar().maximum() > 0
    assert prompt in step.question_list.currentItem().toolTip()
    assert not editor.add_option_button.isEnabled()
    _check_fit(step)
    assert step.flush_pending_edits()
    saved = document.project.demographics_questions[-1]
    assert saved.prompt == prompt
    assert saved.options[0] == "English" and saved.allow_other
    assert "Preview entry" not in document.project.model_dump_json()
    assert not _wait_for_field(qtbot, step, QLineEdit, "other_edit").text()


def test_type_changes_update_each_answer_control_and_dismiss_stale_values(qtbot, tmp_path):
    document, _root, step = _workspace(qtbot, tmp_path)
    editor = step.editor
    step.add_button.click()
    editor.prompt_edit.setText("When did you start?")
    for kind, field_type, suffix in (
        ("text", QLineEdit, "edit"), ("date", QLineEdit, "edit"),
        ("time", QLineEdit, "edit"), ("paragraph", QPlainTextEdit, "paragraph"),
        ("scale", QComboBox, "combo"), ("rating", QComboBox, "combo"),
        ("dropdown", QComboBox, "combo"),
    ):
        previous = step.preview.form
        editor.kind_combo.setCurrentIndex(editor.kind_combo.findData(kind))
        if kind == "scale":
            previous = step.preview.form
            editor.scale_min_combo.setCurrentIndex(0)
            editor.scale_min_label_edit.setText("Never")
            editor.scale_max_label_edit.setText("Always")
        if kind == "dropdown":
            editor._option_edits[0].setText("Monday")
            editor._option_edits[1].setText("Tuesday")
        qtbot.waitUntil(lambda previous=previous: step.preview.form is not previous)
        control = _wait_for_field(qtbot, step, field_type, suffix)
        if kind == "scale":
            assert control.itemText(1) == "0 — Never"
            assert control.itemText(control.count() - 1) == "5 — Always"
        elif kind == "dropdown":
            assert control.itemText(1) == "Monday"
        _check_fit(step)
    editor._option_edits[1].setText("MONDAY")
    qtbot.waitUntil(lambda: step.preview.form is None)
    assert "different" in step.preview.message.text()
    assert not step.flush_pending_edits()
    assert editor.error_label.isVisible() and step.preview.message.isHidden()
    assert document.project.demographics_questions == default_demographics_questions()
    step.discard_button.click()
    for _ in range(step.question_list.count()):
        editor.remove_button.click()
    assert step.preview.isHidden() and step.preview.form is None
    assert step.empty_label.isVisible()
    step.restore_defaults_button.click()
    assert _wait_for_field(qtbot, step, QLineEdit, "edit").isVisible()


def test_launch_layout_keeps_explicit_prompt_width(qtbot):
    owner = QWidget()
    qtbot.addWidget(owner)
    launch = DemographicsForm(default_demographics_questions(), owner, prompt_width=134)
    assert launch.findChild(QLabel, "participant_age_prompt").width() == 134
    assert launch.findChild(QLabel, "participant_sex_prompt").width() == 134


def test_rehearsal_preference_survives_project_switch_without_saving_drafts(
    controller, qtbot, tmp_path,
):
    document, window = open_created_project(controller, qtbot, tmp_path, "Questionnaire")
    qtbot.waitUntil(lambda: not controller.welcome_window.isVisible())
    window.show_setup_wizard(step_key="demographics")
    step = window.setup_wizard_page.demographics_setup_step
    toggle = step.test_demographics_checkbox
    assert toggle.isVisible() and not toggle.isChecked()
    assert not document.show_test_demographics
    assert "skips demographics by default" in toggle.toolTip()
    original = document.project_file_path.read_bytes()
    step.editor.prompt_edit.setText("Unapplied draft wording")
    toggle.click()
    assert document.show_test_demographics
    assert not document.experiment_test_mode_enabled and not document.dirty
    assert step.has_pending_edits()
    assert step.editor.prompt_edit.text() == "Unapplied draft wording"
    step.discard_button.click()
    assert not step.has_pending_edits() and toggle.isChecked()
    assert document.project_file_path.read_bytes() == original

    other, second = open_created_project(controller, qtbot, tmp_path, "Next project")
    second.show_setup_wizard(step_key="demographics")
    next_toggle = second.setup_wizard_page.demographics_setup_step.test_demographics_checkbox
    assert next_toggle.isChecked() and other.show_test_demographics
    next_toggle.click()
    assert not other.show_test_demographics and not other.dirty


def test_rehearsal_preference_write_failure_restores_check(qtbot, tmp_path, monkeypatch):
    document, _root, step = _workspace(qtbot, tmp_path)
    messages = []

    def fail(_enabled):
        raise OSError("Settings unavailable")

    document.save_test_demographics_preference = fail
    monkeypatch.setattr(QMessageBox, "warning", lambda _, title, text: messages.append(text))
    step.test_demographics_checkbox.click()
    assert messages == ["Settings unavailable"]
    assert not step.test_demographics_checkbox.isChecked()
    assert not document.show_test_demographics and not step.has_pending_edits()


def test_demographics_outline_scrolls_only_on_overflow_and_keeps_add_reachable(qtbot, tmp_path):
    document, root, step = _workspace(qtbot, tmp_path)
    questions = step.question_list
    scrollbar = questions.verticalScrollBar()
    assert scrollbar.maximum() == 0 and not scrollbar.isVisible()
    assert questions.height() == sum(
        questions.visualItemRect(questions.item(index)).height()
        for index in range(questions.count())
    )
    last = questions.visualItemRect(questions.item(questions.count() - 1))
    bottom = questions.viewport().mapTo(step, last.bottomLeft()).y()
    assert 0 < step.add_button.mapTo(step, QPoint()).y() - bottom < 16

    questions.setFocus()
    qtbot.keyClick(questions, Qt.Key.Key_Tab)
    assert root.focusWidget() is step.add_button
    qtbot.keyClick(step.add_button, Qt.Key.Key_Space)
    assert root.focusWidget() is step.editor.prompt_edit
    step.editor.prompt_edit.setText("Background question")
    for index in range(7):
        step.add_button.click()
        step.editor.prompt_edit.setText(f"Background question {index + 2}")
        QApplication.processEvents()
    assert scrollbar.maximum() > 0 and scrollbar.isVisible()
    assert questions.currentRow() == questions.count() - 1
    assert questions.viewport().rect().contains(questions.visualItemRect(questions.currentItem()))
    button_y = step.add_button.mapTo(step, QPoint()).y()
    questions.scrollToTop()
    assert scrollbar.value() == 0
    assert step.add_button.mapTo(step, QPoint()).y() == button_y
    _check_fit(step)

    step.discard_button.click()
    QApplication.processEvents()
    assert scrollbar.maximum() == 0 and not scrollbar.isVisible()
    assert document.project.demographics_questions == default_demographics_questions()
    while questions.count():
        step.editor.remove_button.click()
    QApplication.processEvents()
    assert questions.isHidden() and step.empty_label.isVisible()
    assert step.add_button.isVisible() and root.focusWidget() is step.add_button
    assert step.move_down_button.isHidden() and step.move_up_button.isHidden()
    _check_fit(step)


def test_added_and_duplicated_questions_use_existing_row_feedback(
    qtbot, qapp, tmp_path, monkeypatch,
):
    monkeypatch.setattr("fpvs_studio.gui.components._system_motion_enabled", lambda: True)
    _, root, step = _workspace(qtbot, tmp_path)
    previous = qapp.property("studioReduceMotion")
    outline = step.question_list
    animation = outline._accent_animation
    try:
        apply_studio_reduce_motion(qapp, False)
        step.add_button.click()
        assert animation.state() == QAbstractAnimation.State.Running
        assert outline.currentRow() == outline.count() - 1
        animation.pause()
        animation.setCurrentTime(animation.duration() // 3)
        assert 0 < outline._accent_opacity < 1
        step.editor.duplicate_button.click()
        assert animation.state() == QAbstractAnimation.State.Running
        assert outline._accent_opacity == 1

        apply_studio_reduce_motion(qapp, True)
        assert animation.state() == QAbstractAnimation.State.Stopped
        step.add_button.click()
        assert animation.state() == QAbstractAnimation.State.Stopped
        assert outline.currentRow() == outline.count() - 1
        assert step.editor.prompt_edit.hasFocus()
        assert outline._accent_opacity == 0

        apply_studio_reduce_motion(qapp, False)
        step.add_button.click()
        assert animation.state() == QAbstractAnimation.State.Running
        root.hide()
        assert animation.state() == QAbstractAnimation.State.Stopped
    finally:
        qapp.setProperty("studioReduceMotion", previous)
