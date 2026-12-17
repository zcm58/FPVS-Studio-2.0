"""Focused GUI workflow tests split from the former layout dashboard suite."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import (
    QPoint,
    Qt,
)
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QMessageBox,
)
from tests.gui.helpers import (
    _open_created_project,
    _prepare_compile_ready_project,
    _write_image_directory,
    assert_visible_children_within_parent,
)

from fpvs_studio.gui.controller import StudioController


def test_review_actions_share_bottom_navigation_and_switch_with_steps(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Review Footer")
    guide = window.setup_wizard_page
    window.main_stack.setCurrentWidget(guide)
    navigation = guide.setup_wizard_back_button.parentWidget()
    assert navigation is not None
    for size in ((1120, 720), (1180, 760)):
        window.resize(*size)
        guide.open_wizard(step_key="review", allow_step_jumps=True)
        QApplication.processEvents()
        assert not guide.setup_wizard_next_button.isVisible()
        assert not guide.setup_wizard_return_home_button.isVisible()
        assert_visible_children_within_parent(navigation)
        assert_visible_children_within_parent(guide.review_step_surface)
        workspace_bottom = guide.step_workspace.mapTo(
            guide, guide.step_workspace.rect().bottomLeft(),
        ).y()
        buttons = (
            guide.review_return_home_button,
            guide.setup_wizard_back_button,
            guide.review_save_button,
        )
        for button in buttons:
            assert button.isVisible()
            assert button.parentWidget() is navigation
            assert not guide.step_workspace.isAncestorOf(button)
            assert button.mapTo(guide, button.rect().topLeft()).y() > workspace_bottom
            assert button.mapTo(guide, button.rect().bottomLeft()).y() < guide.height()
            assert button.width() >= button.fontMetrics().horizontalAdvance(button.text())
        for left, right in zip(buttons, buttons[1:], strict=False):
            assert left.geometry().right() < right.geometry().left()
        assert len({button.geometry().center().y() for button in buttons}) == 1
        assert guide.shell.page_container.scroll_area.verticalScrollBar().maximum() == 0

        qtbot.mouseClick(guide.setup_wizard_back_button, Qt.MouseButton.LeftButton)
        QApplication.processEvents()
        assert guide.step_stack.currentWidget() is guide.response_step_surface
        assert not guide.review_save_button.isVisible()
        assert not guide.review_return_home_button.isVisible()
        assert guide.setup_wizard_next_button.isVisible()
        assert guide.setup_wizard_return_home_button.isVisible()
        qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
        QApplication.processEvents()
        assert guide.step_stack.currentWidget() is guide.review_step_surface
        assert guide.review_save_button.isVisible()
        assert guide.review_return_home_button.isVisible()


def test_setup_wizard_review_summarizes_actual_settings_and_supports_editing(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Review Checklist Project")
    guide = window.setup_wizard_page
    guide.project_overview_editor.project_description_edit.setPlainText(
        "Review checklist project description."
    )
    guide.project_overview_editor.project_name_edit.setText(
        "Longitudinal face and object discrimination with contrast modulation and response tracking"
    )
    guide.flush_pending_edits()

    for index, condition_name in enumerate(("Faces", "Objects"), start=1):
        window.conditions_page._add_condition()
        condition_id = window.conditions_page.selected_condition_id()
        assert condition_id is not None
        window.document.update_condition(
            condition_id,
            name=condition_name,
            trigger_code=index,
            oddball_cycle_repeats_per_sequence=144,
        )
        window.document.import_condition_stimulus_folder(
            condition_id,
            role="base",
            source_dir=_write_image_directory(tmp_path / f"{condition_name}-base"),
        )
        window.document.import_condition_stimulus_folder(
            condition_id,
            role="oddball",
            source_dir=_write_image_directory(tmp_path / f"{condition_name}-oddball"),
        )

    window.document.update_condition_timing(presentation_counts={
        condition.condition_id: 2 for condition in window.document.ordered_conditions()
    })
    guide.fixation_settings_editor.fixation_enabled_checkbox.setChecked(True)
    guide.fixation_settings_editor.fixation_accuracy_checkbox.setChecked(True)
    guide.fixation_settings_editor._set_response_key("g")
    window.main_stack.setCurrentWidget(guide)
    window.document.update_display_settings(preferred_refresh_hz=None)
    guide.open_wizard(step_key="review")
    QApplication.processEvents()
    assert guide.step_stack.currentWidget() is guide.review_step_surface
    assert guide.review_pane.tabs.currentIndex() == 0
    guide.review_pane.tabs.setCurrentIndex(1)
    window.resize(1120, 820)
    QApplication.processEvents()
    review_card = guide.review_checklist_container
    label_text = "\n".join(
        label.text() for label in review_card.findChildren(QLabel) if label.isVisible()
    )
    assert guide.shell.title_label.text() == "Review"
    assert guide.step_count_label.property("studioTextRole") == "metadata"
    assert all(item.title_label.property("studioTextRole") == "sectionTitle"
               for item in guide._review_summary_widgets)
    assert "2 conditions" in label_text
    assert "2 blocks · 4 presentations" in label_text
    assert "Accuracy tracking: G" in label_text
    assert "response window" in label_text
    assert label_text.count("Accuracy tracking:") == 1
    assert "Participant tutorial: On" in label_text
    assert "Participant tasks:" not in label_text
    assert "Refresh rate: Not set" in label_text
    assert "Display verification required" not in label_text
    assert not [
        label
        for label in review_card.findChildren(QLabel)
        if label.property("reviewCheckIcon") == "true"
    ]
    assert any(item.edit_button.isVisible() for item in guide._review_summary_widgets)
    assert any(item.fixation_edit_button.isVisible() for item in guide._review_summary_widgets)
    assert_visible_children_within_parent(review_card)

    window.document.update_display_settings(preferred_refresh_hz=120)
    guide.open_wizard(step_key="review", allow_step_jumps=True)
    QApplication.processEvents()
    assert any(
        label.isVisible() and label.text() == "Refresh rate: 120 Hz"
        for label in review_card.findChildren(QLabel)
    )
    assert_visible_children_within_parent(guide.review_step_surface)
    assert guide.shell.page_container.scroll_area.verticalScrollBar().maximum() == 0
    for label in review_card.findChildren(QLabel):
        if label.isVisible() and label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()
    fixation_edit = next(
        item.fixation_edit_button
        for item in guide._review_summary_widgets
        if item.fixation_edit_button.isVisible()
    )
    qtbot.mouseClick(fixation_edit, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.fixation_step_surface
    guide.open_wizard(step_key="review", allow_step_jumps=True)
    session_edit = next(
        item.edit_button
        for item in guide._review_summary_widgets
        if item.edit_button.property("reviewStepKey") == "session"
    )
    qtbot.mouseClick(session_edit, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.display_session_step_surface
    assert guide.session_structure_editor.isVisible()
    assert guide.runtime_settings_editor.isVisible()
    for key, surface in (("experiment", guide.experiment_step_surface),
                         ("display", guide.display_session_step_surface)):
        guide.open_wizard(step_key="review", allow_step_jumps=True)
        edit = next(item.edit_button for item in guide._review_summary_widgets
                    if item.edit_button.property("reviewStepKey") == key)
        qtbot.mouseClick(edit, Qt.MouseButton.LeftButton)
        assert guide.step_stack.currentWidget() is surface
        assert guide.runtime_settings_editor.isVisible() == (key == "display")
    window.document.update_condition_timing(presentation_counts={
        condition.condition_id: 3 for condition in window.document.ordered_conditions()
    })
    guide.open_wizard(step_key="review")
    assert any(
        "6 presentations" in label.text() for label in review_card.findChildren(QLabel)
    )

    prompts: list[str] = []
    monkeypatch.setattr(
        "fpvs_studio.gui.setup_wizard_page.QMessageBox.question",
        lambda *args, **kwargs: prompts.append(str(args[2])) or QMessageBox.StandardButton.No,
    )
    qtbot.mouseClick(guide.review_return_home_button, Qt.MouseButton.LeftButton)
    assert window.main_stack.currentWidget() is guide
    assert "without saving to disk" in prompts[0]
    assert "remain in this open project" in prompts[0]

    def _unexpected_save_modal(*_args, **_kwargs):
        raise AssertionError("A successful save should use the existing nonmodal status message.")

    monkeypatch.setattr(
        "fpvs_studio.gui.setup_wizard_page.QMessageBox.information", _unexpected_save_modal
    )
    qtbot.mouseClick(guide.review_save_button, Qt.MouseButton.LeftButton)
    assert window.document.dirty is False
    assert window.main_stack.currentWidget() is window.home_page
    assert window.statusBar().currentMessage() == "Project saved."



@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_review_uses_singular_counts_at_setup_minimum(
    qtbot, controller: StudioController, tmp_path: Path, background,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Review Counts")
    condition_id = document.create_condition(name="Faces")
    document.update_condition_timing(presentation_counts={condition_id: 1})
    guide = window.setup_wizard_page
    palette = guide.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    guide.setPalette(palette)
    window.resize(1120, 820)
    window.show_setup_wizard(step_key="review")
    guide.review_pane.tabs.setCurrentIndex(1)
    QApplication.processEvents()

    checklist_labels = guide.review_checklist_container.findChildren(QLabel)
    labels = [label for label in checklist_labels if label.isVisible()]
    assert any(label.text().startswith("1 condition · ") for label in labels)
    assert any(label.text() == "1 block · 1 presentation" for label in labels)
    assert_visible_children_within_parent(guide.review_step_surface)
    for label in labels:
        if label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_review_aligns_summary_rows_with_session_spanning_size_and_response_at_setup_minimum(
    qtbot, controller: StudioController, tmp_path: Path, background,
):
    document, window = _open_created_project(controller, qtbot, tmp_path, "Review grouping")
    document.update_project_name(
        "Recognition and semantic category responses under matched visual complexity "
        "with controlled emotional salience"
    )
    for name in ("Semantic categories", "Unfamiliar objects", "Emotional faces"):
        document.create_condition(name=name)
    guide = window.setup_wizard_page
    palette = guide.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    guide.setPalette(palette)
    window.resize(1120, 820)
    window.show_setup_wizard(step_key="review", allow_step_jumps=True)
    guide.review_pane.tabs.setCurrentIndex(1)
    QApplication.processEvents()
    assert guide.review_step_surface.content.maximumWidth() == 1040
    assert guide.review_step_surface.content is guide.review_pane
    assert guide.review_checklist_container.isVisible()
    assert not isinstance(guide.review_checklist_container, QFrame)
    assert guide.review_step_surface.content.mapTo(
        guide.review_step_surface, QPoint(0, 0),
    ).y() == 8
    sections = {str(widgets.edit_button.property("reviewStepKey")): widgets.section
                for widgets in guide._review_summary_widgets}
    assert set(sections) == {
        "project", "conditions", "experiment", "display", "session", "image_size", "response",
    }
    for section in sections.values():
        assert section.parentWidget() is guide.review_checklist_container
        assert section.property("reviewSummarySection") == "true"
        assert section.property("sectionCard") != "true"
    for left_key, right_key in (("project", "conditions"), ("experiment", "display")):
        left, right = (sections[key].geometry() for key in (left_key, right_key))
        assert left.top() == right.top()
        assert left.bottom() == right.bottom()
        assert left.right() < right.left()
    session, image_size, response = (sections[key].geometry()
                                     for key in ("session", "image_size", "response"))
    assert session.top() == image_size.top()
    assert session.bottom() == response.bottom()
    assert image_size.bottom() < response.top()
    assert session.right() < image_size.left() == response.left()
    for keys in (("project", "experiment", "session"),
                 ("conditions", "display", "image_size", "response")):
        assert len({sections[key].geometry().left() for key in keys}) == 1
        assert len({sections[key].width() for key in keys}) == 1
    assert sections["project"].geometry().bottom() < sections["experiment"].geometry().top()
    assert sections["experiment"].geometry().bottom() < session.top()
    assert guide.review_checklist_layout.verticalSpacing() == 8
    assert_visible_children_within_parent(guide.review_step_surface)
    for label in guide.review_checklist_container.findChildren(QLabel):
        if label.isVisible() and label.text():
            if label.wordWrap():
                assert label.height() >= label.heightForWidth(label.width()), label.text()
            else:
                assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
    assert guide.shell.page_container.scroll_area.verticalScrollBar().maximum() == 0


def test_setup_review_reports_effective_tutorial_and_response_state(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Review Effective Response")
    guide = window.setup_wizard_page
    guide.project_overview_editor.participant_tutorial_checkbox.setChecked(True)
    guide.fixation_settings_editor.fixation_accuracy_checkbox.setChecked(False)
    window.main_stack.setCurrentWidget(guide)
    window.resize(1120, 720)
    guide.open_wizard(step_key="review", allow_step_jumps=True)
    guide.review_pane.tabs.setCurrentIndex(1)
    QApplication.processEvents()
    labels = guide.review_checklist_container.findChildren(QLabel)
    text = "\n".join(label.text() for label in labels)
    assert "Accuracy tracking: Off" in text
    assert "Response scoring:" not in text
    assert text.count("Accuracy tracking:") == 1
    assert "Participant tutorial: Off (accuracy tracking is off)" in text
    assert "Participant tutorial: On" not in text
    assert_visible_children_within_parent(guide.review_step_surface)
    for label in guide.review_checklist_container.findChildren(QLabel):
        if label.isVisible() and label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()

    project_edit = next(
        item.edit_button
        for item in guide._review_summary_widgets
        if item.edit_button.property("reviewStepKey") == "project"
    )
    qtbot.mouseClick(project_edit, Qt.MouseButton.LeftButton)
    assert guide.project_overview_editor.participant_tutorial_checkbox.isVisible()
    guide.project_overview_editor.participant_tutorial_checkbox.setChecked(False)
    guide.open_wizard(step_key="review", allow_step_jumps=True)
    labels = guide.review_checklist_container.findChildren(QLabel)
    text = "\n".join(label.text() for label in labels)
    assert "Participant tutorial: Off" in text
    assert "accuracy tracking is off" not in text

    response_edit = next(
        item.edit_button
        for item in guide._review_summary_widgets
        if item.edit_button.property("reviewStepKey") == "response"
    )
    qtbot.mouseClick(response_edit, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.response_step_surface


def test_setup_wizard_review_save_failure_stays_on_review(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Review Save Failure")
    guide = window.setup_wizard_page
    window.main_stack.setCurrentWidget(guide)
    guide.open_wizard(step_key="review")
    QApplication.processEvents()
    save_calls = 0
    return_home_calls = 0
    save_confirmations: list[str] = []

    def _save_failure() -> bool:
        nonlocal save_calls
        save_calls += 1
        return False

    def _return_home() -> None:
        nonlocal return_home_calls
        return_home_calls += 1

    monkeypatch.setattr(
        "fpvs_studio.gui.setup_wizard_page.QMessageBox.information",
        lambda *args, **kwargs: save_confirmations.append(str(args[2])),
    )

    guide._on_save_project = _save_failure
    guide._on_return_home = _return_home

    qtbot.mouseClick(guide.review_save_button, Qt.MouseButton.LeftButton)

    assert save_calls == 1
    assert return_home_calls == 0
    assert save_confirmations == []
    assert window.main_stack.currentWidget() is guide


def test_setup_wizard_review_return_without_saving_accepts_confirmation(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Review Return Without Save")
    guide = window.setup_wizard_page
    window.main_stack.setCurrentWidget(guide)
    guide.open_wizard(step_key="review")
    QApplication.processEvents()
    save_calls = 0

    def _unexpected_save() -> bool:
        nonlocal save_calls
        save_calls += 1
        return True

    guide._on_save_project = _unexpected_save
    monkeypatch.setattr(
        "fpvs_studio.gui.setup_wizard_page.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )

    qtbot.mouseClick(guide.review_return_home_button, Qt.MouseButton.LeftButton)

    assert save_calls == 0
    assert window.main_stack.currentWidget() is window.home_page


def test_setup_wizard_return_home_confirms_incomplete_setup(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Incomplete Exit Guard")
    guide = window.setup_wizard_page
    window.main_stack.setCurrentWidget(guide)

    prompts: list[str] = []

    def _decline_return(*args, **_kwargs):
        prompts.append(str(args[2]))
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(
        "fpvs_studio.gui.setup_wizard_page.QMessageBox.question",
        _decline_return,
    )
    qtbot.mouseClick(guide.setup_wizard_return_home_button, Qt.MouseButton.LeftButton)

    assert window.main_stack.currentWidget() is guide
    assert prompts
    assert "not ready to launch" in prompts[0]

    monkeypatch.setattr(
        "fpvs_studio.gui.setup_wizard_page.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    qtbot.mouseClick(guide.setup_wizard_return_home_button, Qt.MouseButton.LeftButton)
    assert window.main_stack.currentWidget() is window.home_page


def test_setup_wizard_ready_project_returns_home_without_confirmation(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Ready Exit Guard")
    _prepare_compile_ready_project(window, tmp_path / "ready-exit-assets")
    assert window.save_project() is True
    guide = window.setup_wizard_page
    window.main_stack.setCurrentWidget(guide)

    def _unexpected_prompt(*_args, **_kwargs):
        raise AssertionError("Ready setup should not ask before returning Home.")

    # The assertion covers returning Home. Closing Studio has its own save prompt.
    with monkeypatch.context() as prompt_check:
        prompt_check.setattr(
            "fpvs_studio.gui.setup_wizard_page.QMessageBox.question",
            _unexpected_prompt,
        )
        qtbot.mouseClick(guide.setup_wizard_return_home_button, Qt.MouseButton.LeftButton)

    assert window.main_stack.currentWidget() is window.home_page


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_review_shows_custom_tutorial(qtbot, controller, tmp_path, background):
    from fpvs_studio.core.models import TutorialCross, TutorialSettings
    from fpvs_studio.gui.components import studio_theme_stylesheet
    from fpvs_studio.gui.review_flow_model import build_flow

    document, window = _open_created_project(controller, qtbot, tmp_path, "Custom tutorial")
    palette = QPalette(window.palette())
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    window.setPalette(palette)
    window.setStyleSheet(studio_theme_stylesheet(palette))
    guide = window.setup_wizard_page
    settings = TutorialSettings(
        instructions="Practice first.", rounds=10, allow_repeat=True,
        cross=TutorialCross(default_color="white", target_color="red",
                            cross_size_px=120, line_width_px=9),
    )
    document.update_fixation_settings(
        enabled=True, accuracy_task_enabled=True, participant_tutorial_enabled=True,
        tutorial=settings,
    )
    assert build_flow(document.project).start[0].detail == settings.summary()
    window.main_stack.setCurrentWidget(guide)
    guide.open_wizard(step_key="review", allow_step_jumps=True)
    guide.review_pane.tabs.setCurrentIndex(1)
    for size in [(1120, 720), (1280, 820)]:
        window.resize(*size)
        QApplication.processEvents()
        labels = guide.review_checklist_container.findChildren(QLabel)
        assert any(settings.summary() in label.text() for label in labels)
        assert_visible_children_within_parent(guide.review_step_surface)
        for label in labels:
            if label.isVisible() and label.wordWrap():
                assert label.height() >= label.heightForWidth(label.width()), label.text()
