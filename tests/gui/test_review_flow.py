"""The Review flow is a projection of the open document, never a session launch."""

from __future__ import annotations

import sys

import pytest
from PySide6.QtCore import QAbstractAnimation, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox
from tests.gui.helpers import open_created_project
from tests.unit.test_compiler_mixed_session import mixed_project

from fpvs_studio.core.task_models import TaskPhase
from fpvs_studio.gui.condition_modifier_dialog import ConditionModifierDialog
from fpvs_studio.gui.design_system import StudioColorScheme, resolve_studio_theme
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.post_questions_dialog import PostQuestionsDialog
from fpvs_studio.gui.review_flow_model import build_flow
from fpvs_studio.gui.setup_wizard_page import SetupWizardPage


@pytest.fixture
def review(qtbot, sample_project, sample_project_root):
    project = mixed_project(sample_project, sample_project_root)
    project.meta.name = "Mixed tasks"
    for condition, name in zip(project.conditions, (
        "Color masking", "Picture recognition", "Cognitive load", "Simple viewing",
    ), strict=True):
        condition.name = name
    document = ProjectDocument(project_root=sample_project_root, project=project)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.resize(1120, 820)
    wizard.show()
    QApplication.processEvents()
    return wizard, document


def _choose(monkeypatch, label):
    class ChoosingMenu(QMenu):
        def exec(self, pos):
            return next(action for action in self.actions() if action.text() == label)

    monkeypatch.setattr("fpvs_studio.gui.review_flow.QMenu", ChoosingMenu)


def _button(pane, key, icon, action="open"):
    return next(
        button for button in pane.view.canvas.buttons
        if button.node.condition_id == key and button.node.icon == icon
        and button.action == action and not button.empty
    )


def test_shuffle_preview_and_edit_targets(review, qtbot, monkeypatch):
    wizard, document = review
    wizard.open_wizard(step_key="review", allow_step_jumps=True)
    pane = wizard.review_pane
    before = document.project.model_dump_json()
    assert pane.tabs.currentIndex() == 0 and pane.shuffle.isVisible()
    qtbot.waitUntil(lambda: pane.view.isVisible())
    mask_y = _button(pane, "mask", "wave").y()
    assert _button(pane, "memory", "images").text() == "Remember 4 images"
    monkeypatch.setattr("fpvs_studio.gui.review_timeline.widget_animation_duration",
                        lambda *_: 100)
    pane.shuffle.click()
    pane.shuffle.click()
    qtbot.waitUntil(lambda: pane.view.canvas._slide.state() == QAbstractAnimation.State.Stopped)
    assert _button(pane, "mask", "wave").y() == mask_y
    monkeypatch.setattr("fpvs_studio.gui.review_timeline.widget_animation_duration", lambda *_: 0)
    pane.shuffle.click()
    assert pane.view.canvas._slide.state() == QAbstractAnimation.State.Stopped
    assert any(b.accent for b in pane.view.canvas.buttons)
    assert document.project.model_dump_json() == before
    assert document.last_session_plan is None
    calls = []
    monkeypatch.setattr(wizard.condition_setup_step, "open_review_screen",
                        lambda key, **kwargs: calls.append((key, kwargs)))
    qtbot.mouseClick(_button(pane, "memory", "grid"), Qt.MouseButton.LeftButton)
    assert calls[-1][0] == "memory"
    assert calls[-1][1]["page"].phase == TaskPhase.POST_CONDITION
    _choose(monkeypatch, "Rating scale")
    for side, phase in (("before", TaskPhase.PRE_CONDITION), ("after", TaskPhase.POST_CONDITION)):
        joint = _button(pane, "easy", "wave", side)
        qtbot.keyClick(joint, Qt.Key.Key_Return)
        assert calls[-1] == ("easy", {"action": "rating", "phase": phase})
    assert document.project.model_dump_json() == before
    qtbot.mouseClick(_button(pane, "counting", "wave"), Qt.MouseButton.LeftButton)
    assert wizard._current_step_key() == "conditions"
    assert wizard.condition_setup_step.selected_condition_id() == "counting"


def test_context_removal_cancel_undo_and_stale_edit(review, qtbot, monkeypatch):
    wizard, document = review
    wizard.open_wizard(step_key="review")
    pane = wizard.review_pane
    original = document.project.model_dump_json()
    _choose(monkeypatch, "Remove linked activity")
    answers = iter([QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Yes,
                    QMessageBox.StandardButton.Yes])
    monkeypatch.setattr(QMessageBox, "question", lambda *args: next(answers))

    def remove():
        button = _button(pane, "memory", "images")
        QApplication.sendEvent(button, QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse, button.rect().center(),
            button.mapToGlobal(button.rect().center()),
        ))
        QApplication.processEvents()

    remove()
    assert document.project.model_dump_json() == original and not pane.undo.isVisible()
    remove()
    assert pane.undo.isVisible()
    assert not document.get_condition("memory").post_task_bindings
    qtbot.mouseClick(pane.undo, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert document.project.model_dump_json() == original
    remove()
    document.update_condition("easy", name="A newer edit")
    QApplication.processEvents()
    assert not pane.undo.isVisible()
    assert _button(pane, "easy", "wave").node.label == "A newer edit"


def test_review_save_and_reopen_question(qtbot, tmp_path, monkeypatch):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Flow question")
    key = document.create_condition(name="Views")
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.show()
    wizard.open_wizard(step_key="review")
    pane = wizard.review_pane
    prompt = "How confident are you that all four images appeared in the original set?"
    _choose(monkeypatch, "Rating scale")

    def answer(editor):
        editor.editor.question_prompt_edit.setPlainText(prompt)
        editor.accept()
        return editor.result()

    def apply(workspace):
        workspace.show()
        qtbot.waitUntil(lambda: bool(workspace._page.question), timeout=3000)
        document.apply_condition_modifier_project(workspace._build_project())
        workspace.hide()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(PostQuestionsDialog, "exec", answer)
    monkeypatch.setattr(ConditionModifierDialog, "exec", apply)
    qtbot.mouseClick(_button(pane, key, "wave", "after"), Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: any(b.node.label == prompt for b in pane.view.canvas.buttons))
    assert prompt in _button(pane, key, "rating").toolTip()
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert build_flow(reopened.project).groups[0].rows[0].after[0].label == prompt


@pytest.mark.parametrize("initial", ["light", "dark"])
def test_flow_follows_native_setup_theme(
    controller, qtbot, qapp, tmp_path, initial, sample_project, sample_project_root,
):
    previous = qapp.property("studioThemeMode") or "auto"
    try:
        controller.set_theme_mode(initial)
        document, window = open_created_project(controller, qtbot, tmp_path, "Mixed tasks")
        project = mixed_project(sample_project, sample_project_root)
        project.meta = document.project.meta
        document.apply_condition_modifier_project(project)
        window.show_setup_wizard(step_key="review")
        pane = window.setup_wizard_page.review_pane
        frames = []
        for theme in (initial, "dark" if initial == "light" else "light", initial):
            controller.set_theme_mode(theme)
            QApplication.processEvents()
            button = _button(pane, "memory", "images")
            assert button.isVisible()
            assert pane.view.verticalScrollBar().maximum() == 0
            assert pane.view.horizontalScrollBar().maximum() == 0
            assert all(pane.view.canvas.rect().contains(b.geometry())
                       for b in pane.view.canvas.buttons)
            image = button.grab().toImage()
            frames.append(image.pixelColor(image.width() - 16, image.height() // 2))
            dark = resolve_studio_theme(window.palette()).scheme == StudioColorScheme.DARK
            assert (frames[-1].lightness() < 128) == dark
        if sys.platform == "win32":
            assert frames[0] != frames[1]
            assert frames[0] == frames[2]
    finally:
        controller.set_theme_mode(previous)


def test_flow_long_label_and_scroll_to_later_conditions(review, qtbot):
    wizard, document = review
    label = "Unfamiliar objects with matched luminance and a delayed recognition probe"
    document.update_condition("easy", name=label)
    document.update_condition_timing(presentation_counts={"easy": 3, "counting": 3, "memory": 3})
    wizard.resize(1120, 720)
    wizard.open_wizard(step_key="review")
    pane = wizard.review_pane
    qtbot.waitUntil(lambda: pane.view.verticalScrollBar().maximum() > 0)
    assert label in _button(pane, "easy", "wave").toolTip()
    assert pane.view.horizontalScrollBar().maximum() == 0
    last = pane.view.canvas.buttons[-1]
    wizard.activateWindow()
    qtbot.waitUntil(wizard.isActiveWindow)
    last.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    assert pane.view.verticalScrollBar().value() > 0
    assert wizard.review_save_button.isVisible()
