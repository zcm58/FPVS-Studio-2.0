"""Focused GUI workflow tests split from the former layout dashboard suite."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from tests.gui.helpers import (
    _ImmediateProgressTask,
    _open_created_project,
    _write_image_directory,
    assert_setup_wizard_vertical_scrolling_disabled,
    assert_visible_children_within_parent,
    record_setup_validation_dialogs,
)

from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.gui.components import studio_theme_stylesheet
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.design_system import contrast_ratio
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.runtime.display_mode import NativeDisplayMode
from fpvs_studio.runtime.display_refresh import DisplayRefreshVerification


def test_setup_wizard_surfaces_steps_and_keeps_shared_editors_available(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Setup Guide Content")
    dashboard = window.setup_wizard_page
    window.main_stack.setCurrentWidget(dashboard)
    QApplication.processEvents()

    project_editor = dashboard.project_overview_editor
    session_editor = dashboard.session_structure_editor
    fixation_editor = dashboard.fixation_settings_editor
    tutorial_editor = dashboard.tutorial_setup_step
    runtime_editor = dashboard.runtime_settings_editor

    assert project_editor.project_name_edit is not None
    description = project_editor.project_description_edit
    assert description.placeholderText() == (
        "Enter a brief description of your project here for internal use."
    )
    label = next(
        label for label in project_editor.findChildren(QLabel)
        if label.buddy() is description
    )
    assert label.text() == "Internal description (optional)"
    assert project_editor.project_root_value is not None
    assert tutorial_editor.participant_tutorial_checkbox is not None
    assert tutorial_editor.participant_tutorial_checkbox.text() == "Enable participant tutorial"
    assert tutorial_editor.participant_tutorial_checkbox.toolTip()
    assert project_editor.project_workspace.width() == project_editor.width()
    setup_icon = project_editor.findChild(QLabel, "setup_project_icon")
    assert setup_icon is None
    assert project_editor.findChild(QLabel, "project_overview_title") is None
    assert project_editor.findChild(QLabel, "project_overview_step_badge") is None
    assert project_editor.findChild(QWidget, "project_overview_checklist") is None
    assert project_editor.findChild(QWidget, "project_condition_profile_combo") is None
    assert project_editor.findChild(QPushButton, "project_manage_templates_button") is None
    assert project_editor.findChild(QPushButton, "apply_profile_to_conditions_button") is None
    assert dashboard.shell.title_label.text() == "Project"
    assert project_editor.project_root_value.wordWrap() is False
    assert project_editor.project_root_value.maximumHeight() <= 34
    assert str(window.document.project_root) in {
        project_editor.project_root_value.text(),
        project_editor.project_root_value.toolTip(),
    }

    assert session_editor.block_count_spin is not None
    assert session_editor.inter_condition_mode_combo is not None

    assert fixation_editor.fixation_enabled_checkbox is not None
    assert not fixation_editor.fixation_enabled_checkbox.isVisible()
    assert fixation_editor.target_count_mode_combo is not None
    assert "Recommended maximum changes per condition:" in (
        fixation_editor.fixation_feasibility_label.text()
    )

    assert runtime_editor.refresh_hz_combo is not None
    assert runtime_editor.detect_refresh_button is not None
    assert runtime_editor.runtime_background_color_combo is not None
    assert not hasattr(runtime_editor, "serial_port_edit")
    assert not hasattr(runtime_editor, "serial_baudrate_spin")
    assert not hasattr(runtime_editor, "fullscreen_checkbox")
    assert not hasattr(runtime_editor, "test_mode_checkbox")

    assert dashboard.conditions_page is window.conditions_page
    assert dashboard.condition_setup_step.condition_name_edit is not None
    assert dashboard.event_markers_editor.table is not None
    assert dashboard.condition_setup_step.instructions_button is not None
    assert dashboard.condition_setup_step.base_import_button is not None
    assert dashboard.condition_setup_step.oddball_import_button is not None
    assert not hasattr(dashboard.condition_setup_step, "sequence_count_spin")
    assert not hasattr(dashboard.condition_setup_step, "duty_cycle_combo")
    assert not hasattr(dashboard.condition_setup_step, "variant_combo")
    assert dashboard.assets_page is window.assets_page
    assert dashboard.run_page is window.run_page
    assert len(dashboard.progress_steps.step_items) == 11
    step_metadata_text = "\n".join(item.toolTip() for item in dashboard.progress_steps.step_items)
    assert "Project" in step_metadata_text
    assert "Demographics" in step_metadata_text
    assert "Conditions" in step_metadata_text
    assert "Display" in step_metadata_text
    assert "Timing" in step_metadata_text
    assert "Image Size" in step_metadata_text
    assert "Session" in step_metadata_text
    assert "Fixation" in step_metadata_text
    assert "Tutorial" in step_metadata_text
    assert "Response" not in step_metadata_text
    assert "Review" in step_metadata_text


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"], ids=["light", "dark"])
@pytest.mark.parametrize("has_conditions", [False, True], ids=["empty", "with-conditions"])
def test_project_details_controls_fit_at_setup_minimum_and_default_size(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    background: str,
    has_conditions: bool,
) -> None:
    _, window = _open_created_project(
        controller,
        qtbot,
        tmp_path,
        "Longitudinal Visual Recognition at the Cognitive Neuroscience Laboratory",
    )
    palette = QPalette(window.palette())
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    window.setPalette(palette)
    window.setStyleSheet(studio_theme_stylesheet(palette))
    guide = window.setup_wizard_page
    editor = guide.project_overview_editor
    window.document.update_fixation_settings(show_cross=True)
    if has_conditions:
        window.document.create_condition()
    description = (
        "A longitudinal assessment comparing emotional image processing over multiple "
        "participant visits. The project uses a shared set of images while retaining "
        "separate results for each visit.\n\n"
        "This longer description must remain editable without displacing the experiment "
        "category or the project folder."
    )
    editor.project_description_edit.setPlainText(description)

    window.resize(1120, 820)
    window.show_setup_wizard(step_key="project")
    window.show()
    QApplication.processEvents()

    assert window.width() == 1120
    assert window.height() == window.minimumHeight()
    assert 640 <= window.height() <= 820
    assert editor.findChild(QWidget, "project_overview_checklist") is None
    workspace = editor.project_workspace
    assert workspace.width() <= 640
    assert workspace.x() == 0
    assert not isinstance(workspace, QFrame)
    assert editor.project_name_error.isHidden()
    assert editor.project_description_edit.height() >= 100
    description_palette = editor.project_description_edit.palette()
    placeholder = description_palette.color(QPalette.ColorRole.PlaceholderText)
    field_background = description_palette.color(QPalette.ColorRole.Base)
    assert placeholder.alpha() == 255
    assert contrast_ratio(placeholder.name(), field_background.name()) >= 4.5
    controls = (
        editor.project_name_edit,
        editor.project_description_edit,
        editor.experiment_category_value,
        editor.project_root_value,
    )
    assert all(control.parentWidget() is workspace for control in controls)
    assert {control.x() for control in controls} == {0}
    for first, second in zip(controls, controls[1:], strict=False):
        assert first.geometry().bottom() < second.geometry().top()
    assert editor.project_description_edit.toPlainText() == description
    # The folder is intentionally shortened; its tooltip retains the complete path.
    project_path = str(window.document.project_root)
    assert len(project_path) > 92
    folder_label = editor.project_root_value
    assert folder_label.toolTip() == project_path
    assert folder_label.accessibleDescription() == project_path
    available_width = folder_label.contentsRect().width() - 2 * folder_label.margin()
    assert available_width > 0
    assert folder_label.text()
    assert folder_label.fontMetrics().horizontalAdvance(folder_label.text()) <= available_width
    for label in workspace.findChildren(QLabel):
        if label.isVisible() and label is not folder_label:
            assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
    # Native activation may still be pending after a theme or window change.
    window.activateWindow()
    editor.project_name_edit.setFocus()
    qtbot.waitUntil(editor.project_name_edit.hasFocus)
    qtbot.keyClick(editor.project_name_edit, Qt.Key.Key_Tab)
    assert editor.project_description_edit.hasFocus()
    assert_visible_children_within_parent(workspace)
    assert_setup_wizard_vertical_scrolling_disabled(guide)


def test_setup_wizard_navigation_has_no_conditions_advanced_editor(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Setup Guide Actions")
    guide = window.setup_wizard_page
    window.main_stack.setCurrentWidget(guide)
    guide.project_overview_editor.project_description_edit.setPlainText(
        "Required setup description."
    )
    guide.flush_pending_edits()
    guide.refresh()

    back_button = guide.findChild(QPushButton, "setup_wizard_back_button")
    next_button = guide.findChild(QPushButton, "setup_wizard_next_button")
    return_home_button = guide.findChild(QPushButton, "setup_wizard_return_home_button")
    assert back_button is not None
    assert next_button is not None
    assert guide.findChild(QPushButton, "setup_wizard_advanced_button") is None
    assert return_home_button is not None

    assert guide.step_stack.currentIndex() == 0
    assert next_button.isEnabled()
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentIndex() == 1
    assert guide.step_stack.currentWidget() is guide.demographics_step_surface
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentIndex() == 2
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface
    assert guide.conditions_step_surface.content is guide.condition_setup_step
    assert guide.content_stack.currentWidget() is guide.guided_panel
    assert next_button.isEnabled()
    assert guide.findChild(QListWidget, "setup_wizard_condition_list") is not None
    assert guide.findChild(QWidget, "setup_conditions_left_panel") is not None
    assert guide.findChild(QWidget, "setup_conditions_main_panel") is not None
    assert guide.findChild(QWidget, "setup_conditions_details_section") is not None
    assert guide.findChild(QPushButton, "setup_conditions_edit_advanced_timing_button") is None
    label_text = "\n".join(
        label.text() for label in guide.condition_setup_step.findChildren(QLabel)
    )
    assert "Condition List" not in label_text
    assert "Selected Condition" not in label_text
    assert "Base Images" in label_text
    assert "Oddball Images" in label_text
    assert "Stimulus Variant" not in label_text
    assert "Cycles / Repeat" not in label_text

    information_prompts: list[str] = []
    monkeypatch.setattr(
        "fpvs_studio.gui.setup_wizard_page.QMessageBox.information",
        lambda *args, **kwargs: information_prompts.append(str(args[2])),
    )
    qtbot.mouseClick(guide.add_condition_button, Qt.MouseButton.LeftButton)
    assert information_prompts == []
    assert next_button.isEnabled()

    condition_id = guide.condition_setup_step.selected_condition_id()
    assert isinstance(condition_id, str)
    assert guide._document.get_condition(condition_id).name == "Condition 1"
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface
    assert next_button.isEnabled()
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface
    assert information_prompts == ["Choose the image sources for every condition"]
    assert guide.condition_setup_step.selected_condition_id() == condition_id

    base_dir = _write_image_directory(tmp_path / "wizard-condition-base")
    oddball_dir = _write_image_directory(tmp_path / "wizard-condition-oddball")
    guide._document.import_condition_stimulus_folder(
        condition_id,
        role="base",
        source_dir=base_dir,
    )
    QApplication.processEvents()
    assert next_button.isEnabled()
    guide._document.import_condition_stimulus_folder(
        condition_id,
        role="oddball",
        source_dir=oddball_dir,
    )
    guide._document.update_condition_timing(presentation_counts={condition_id: 1})
    qtbot.waitUntil(next_button.isEnabled)

    monkeypatch.setattr("fpvs_studio.gui.setup_wizard_page.ProgressTask", _ImmediateProgressTask)
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: guide.step_stack.currentWidget() is guide.event_markers_step_surface)
    qtbot.waitUntil(next_button.isEnabled)
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.display_step_surface
    assert guide.runtime_settings_editor.isVisible()
    assert not guide.session_structure_editor.isVisible()
    assert guide.display_settings_card.isAncestorOf(guide.runtime_settings_editor)
    assert guide.session_settings_card.isAncestorOf(guide.session_structure_editor)
    assert not guide.display_settings_card.isAncestorOf(guide.session_structure_editor)
    assert guide.content_stack.currentWidget() is guide.guided_panel

    guide.runtime_settings_editor._on_refresh_detection_succeeded(
        DisplayRefreshVerification(
            display_mode=NativeDisplayMode(
                platform_name="Windows",
                display_name=r"\\.\DISPLAY1",
                refresh_hz=60.0,
                source_name="QueryDisplayConfig",
                exact_refresh=True,
                mode_reference="60/1",
            ),
            psychopy_measured_hz=60.0,
            approved_hz=60.0,
        )
    )
    QApplication.processEvents()
    assert next_button.isEnabled()
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.image_size_step_surface
    assert guide.step_count_label.text() == "Step 6 of 11"
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.experiment_step_surface
    assert guide.shell.title_label.text() == "Timing"
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.session_step_surface
    assert not guide.runtime_settings_editor.isVisible()
    assert guide.session_structure_editor.isVisible()
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.fixation_step_surface
    assert guide.fixation_step_surface.content is guide.fixation_settings_editor
    assert guide.shell.title_label.text() == "Fixation"
    assert guide.fixation_settings_editor.preview_widget is not None
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.tutorial_step_surface
    assert guide.tutorial_setup_step.participant_tutorial_checkbox.isVisible()
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.review_step_surface

    guide.review_pane.tabs.setCurrentIndex(1)
    tutorial_edit = next(
        row.edit_button for row in guide._review_summary_widgets
        if row.edit_button.property("reviewStepKey") == "tutorial"
    )
    qtbot.waitUntil(tutorial_edit.isVisible)
    qtbot.mouseClick(tutorial_edit, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.tutorial_step_surface
    assert next_button.text() == "Back to Review"
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.review_step_surface
    assert guide.review_pane.tabs.currentIndex() == 1

    marker_edit = next(
        row.edit_button for row in guide._review_summary_widgets
        if row.edit_button.property("reviewStepKey") == "event_markers"
    )
    qtbot.mouseClick(marker_edit, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.event_markers_step_surface
    assert next_button.text() == "Back to Review"
    guide.event_markers_editor.oddball.setValue(100)
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.review_step_surface
    assert guide._document.project.settings.triggers.oddball_trigger_code == 100

    qtbot.mouseClick(back_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.tutorial_step_surface
    qtbot.mouseClick(back_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.fixation_step_surface
    qtbot.mouseClick(back_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.session_step_surface
    qtbot.mouseClick(back_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.experiment_step_surface
    qtbot.mouseClick(back_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.image_size_step_surface
    qtbot.mouseClick(back_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.display_step_surface
    qtbot.mouseClick(back_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.event_markers_step_surface
    qtbot.mouseClick(back_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface
    assert guide.step_stack.currentIndex() == 2
    assert guide.content_stack.currentWidget() is guide.guided_panel

    monkeypatch.setattr(
        "fpvs_studio.gui.setup_wizard_page.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    qtbot.mouseClick(return_home_button, Qt.MouseButton.LeftButton)
    assert window.main_stack.currentWidget() is window.home_page


@pytest.mark.parametrize("description", ["", " \t\n "])
def test_project_details_step_accepts_optional_description_unchanged(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
    description,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Description Gate")
    guide = window.setup_wizard_page
    window.main_stack.setCurrentWidget(guide)

    next_button = guide.findChild(QPushButton, "setup_wizard_next_button")
    description_edit = guide.project_overview_editor.project_description_edit
    assert next_button is not None

    messages = record_setup_validation_dialogs(monkeypatch)
    description_edit.setPlainText(description)
    assert guide.step_stack.currentIndex() == 0
    assert next_button.isEnabled()
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentIndex() == 1
    assert window.document.project.meta.description == description
    window.document.save()
    reopened = ProjectDocument.open_existing(window.document.project_root)
    assert reopened.project.meta.description == description
    assert messages == []


def test_project_description_typing_commits_once_after_debounce(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Description Debounce")
    guide = window.setup_wizard_page
    description_edit = guide.project_overview_editor.project_description_edit
    project_changes = 0

    def _count_project_change() -> None:
        nonlocal project_changes
        project_changes += 1

    window.document.project_changed.connect(_count_project_change)
    description_edit.setPlainText("Debounced project description.")

    assert window.document.project.meta.description == ""
    assert project_changes == 0

    qtbot.waitUntil(
        lambda: window.document.project.meta.description == "Debounced project description.",
        timeout=1000,
    )
    assert project_changes <= 1


def test_pending_text_edits_flush_before_setup_navigation(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Navigation Flush")
    guide = window.setup_wizard_page
    next_button = guide.findChild(QPushButton, "setup_wizard_next_button")
    assert next_button is not None

    guide.project_overview_editor.project_description_edit.setPlainText(
        "Navigation should commit this description."
    )
    QApplication.processEvents()
    qtbot.waitUntil(next_button.isEnabled)
    assert window.document.project.meta.description == ""
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)

    assert window.document.project.meta.description == "Navigation should commit this description."
    assert guide.step_stack.currentIndex() == 1


def test_project_description_typing_reduces_validation_churn(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Validation Churn")
    guide = window.setup_wizard_page
    validation_calls = 0
    original_validation_report = window.document.validation_report

    def _count_validation_report(*args, **kwargs):
        nonlocal validation_calls
        validation_calls += 1
        return original_validation_report(*args, **kwargs)

    monkeypatch.setattr(window.document, "validation_report", _count_validation_report)
    guide.project_overview_editor.project_description_edit.setPlainText("Validation debounce.")

    qtbot.waitUntil(
        lambda: window.document.project.meta.description == "Validation debounce.",
        timeout=1000,
    )
    assert validation_calls <= 8


@pytest.mark.parametrize("missing", ["name", "root"])
def test_project_next_explains_missing_required_field_on_click(
    qtbot, controller: StudioController, tmp_path: Path, monkeypatch, missing,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Required Project Field")
    guide = window.setup_wizard_page
    messages = record_setup_validation_dialogs(monkeypatch)
    window.show_setup_wizard(step_key="project")
    saved_name = document.project.meta.name
    saved_root = document.project_root
    editor = guide.project_overview_editor
    name_edit = editor.project_name_edit
    assert editor.project_name_error.isHidden()
    if missing == "name":
        name_edit.setFocus()
        name_edit.selectAll()
        qtbot.keyClick(name_edit, Qt.Key.Key_Backspace)
        description_edit = guide.project_overview_editor.project_description_edit
        description_edit.setFocus()
        qtbot.keyClicks(description_edit, "Description edited while the project name is blank.")
        qtbot.waitUntil(
            lambda: document.project.meta.description == (
                "Description edited while the project name is blank."
            ),
            timeout=2000,
        )
        assert name_edit.text() == ""
        assert document.project.meta.name == saved_name
    else:
        monkeypatch.setattr(document, "_project_root", None)
    assert guide.setup_wizard_next_button.isEnabled()
    assert messages == []
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert guide.step_stack.currentWidget() is guide.project_step_surface
    assert document.project.meta.name == saved_name
    if missing == "name":
        assert messages == []
        assert name_edit.text() == ""
        assert name_edit.hasFocus()
        assert editor.project_name_error.isVisible()
        assert editor.project_name_error.text() == "Enter a project name."
        assert name_edit.accessibleDescription() == editor.project_name_error.text()
        assert name_edit.geometry().bottom() < editor.project_name_error.geometry().top()
        guide.open_wizard(step_key="review")
        assert not window.save_project()
        assert guide.step_stack.currentWidget() is guide.project_step_surface
        assert name_edit.hasFocus()
        qtbot.keyClicks(name_edit, "Recovered project name")
        assert editor.project_name_error.isHidden()
        assert name_edit.accessibleDescription() == ""
    else:
        assert editor.project_name_error.isHidden()
        assert messages == [("Complete this setup step", "Choose a project folder")]
        monkeypatch.setattr(document, "_project_root", saved_root)
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.demographics_step_surface
    assert len(messages) == (1 if missing == "root" else 0)
    assert document.project.meta.name == (
        "Recovered project name" if missing == "name" else saved_name
    )


@pytest.mark.parametrize(
    "missing", ["images", "base_words", "oddball_words", "category"],
)
def test_conditions_next_explains_missing_requirement_only_on_click(
    qtbot, controller: StudioController, tmp_path: Path, monkeypatch, missing,
) -> None:
    from fpvs_studio.core.enums import StimulusModality

    document, window = _open_created_project(controller, qtbot, tmp_path, "Condition Requirements")
    guide = window.setup_wizard_page
    messages = record_setup_validation_dialogs(monkeypatch)
    monkeypatch.setattr(guide, "_ensure_condition_image_prescan_started", lambda: None)
    long_name = "Familiar animal words and unfamiliar semantic category exemplars"
    condition_id = document.create_condition(name=long_name)
    document.update_condition(condition_id, trigger_code=10)
    if missing in {"base_words", "oddball_words"}:
        document.set_condition_stimulus_modality(condition_id, modality=StimulusModality.WORD)
        if missing == "oddball_words":
            document.update_condition_words(condition_id, role="base", words=["cat", "dog"])
        expected = f"Add {missing.removesuffix('_words')} words to {long_name}"
    elif missing == "category":
        condition = document.get_condition(condition_id)
        condition.t2_stimulus_set_id = condition.base_stimulus_set_id
        expected = "Separate oddball conditions into another experiment"
    else:
        expected = "Choose the image sources for every condition"
    window.resize(1120, 820)
    window.show_setup_wizard(step_key="conditions")
    QApplication.processEvents()
    before = document.project.model_copy(deep=True)
    assert guide.findChild(QPushButton, "setup_wizard_fix_button") is None
    assert not any(
        label.isVisible() and label.text().startswith("To continue:")
        for label in guide.findChildren(QLabel)
    )
    assert guide.setup_wizard_next_button.isEnabled()
    assert messages == []
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface
    assert document.project == before
    assert messages == [("Complete this setup step", expected)]
    assert_setup_wizard_vertical_scrolling_disabled(guide)


def test_attentional_blink_project_shows_locked_category(
    qtbot, controller: StudioController, tmp_path: Path
) -> None:
    document = controller.create_project(
        parent_dir=tmp_path,
        project_name="Attentional Blink Setup",
        experiment_category=ExperimentCategory.ATTENTIONAL_BLINK,
    )
    assert document is not None
    assert controller.main_window is not None
    window = controller.main_window
    qtbot.addWidget(window)
    window.resize(1120, 820)
    window.show_setup_wizard(step_key="project")
    QApplication.processEvents()
    editor = window.setup_wizard_page.project_overview_editor
    assert isinstance(editor.experiment_category_value, QLabel)
    assert editor.experiment_category_value.text() == "Attentional-Blink"
    assert "fixed" in editor.experiment_category_value.toolTip().lower()
    assert document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
    assert_visible_children_within_parent(editor)



def test_repeat_participant_sessions_setting_persists_and_fits_setup(qtbot, controller, tmp_path):
    from fpvs_studio.core.serialization import load_project_file

    _, window = _open_created_project(
        controller, qtbot, tmp_path,
        "Cognitive Decline Longitudinal Participant Follow-up Assessment Project",
    )
    window.resize(1120, 820)
    window.show_setup_wizard(step_key="session")
    wizard = window.setup_wizard_page
    checkbox = wizard.session_structure_editor.repeat_participant_sessions_checkbox
    assert not checkbox.isChecked()
    assert checkbox.text() == "Allow repeat visits"
    checkbox.setChecked(True)
    window.document.save()
    saved = load_project_file(window.document.project_root / "project.json")
    assert saved.settings.allow_repeated_participant_sessions
    QApplication.processEvents()
    assert window.width() == 1120
    assert 640 <= window.height() <= 820
    assert checkbox.isVisible()
    assert checkbox.width() >= checkbox.sizeHint().width()
    assert any(label.text() == "Participant visits" and label.isVisible()
               for label in wizard.session_structure_editor.findChildren(QLabel))
    help_text = " ".join(checkbox.toolTip().split())
    assert "Reuse a participant number for later visits" in help_text
    assert "Each visit has separate results" in help_text
    assert "earlier results stay intact" in help_text
    assert "Enable before collection" in help_text and "Interrupted Sessions" in help_text
    assert "When off, each number can be used only once per project" in help_text
    assert "Condition repeats are unaffected" in help_text
    assert checkbox.accessibleDescription() == checkbox.toolTip()
    assert checkbox.whatsThis() == checkbox.toolTip()
    assert_visible_children_within_parent(wizard.session_step_surface)
    assert_setup_wizard_vertical_scrolling_disabled(wizard)
    window.document.update_allow_repeated_participant_sessions(False)
    assert not checkbox.isChecked()
    window.document.save()
    saved = load_project_file(window.document.project_root / "project.json")
    assert not saved.settings.allow_repeated_participant_sessions


@pytest.mark.parametrize("background", ["#ffffff", "#151515"])
def test_tutorial_edit_apply_and_cancel(qtbot, tmp_path, background):
    from fpvs_studio.gui.design_system import contrast_ratio
    from fpvs_studio.gui.tutorial_editor import TutorialEditor

    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Tutorial")
    parent = QWidget()
    qtbot.addWidget(parent)
    palette = QPalette(parent.palette())
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    parent.setPalette(palette)
    parent.setStyleSheet(studio_theme_stylesheet(palette))
    layout = QVBoxLayout(parent)
    editor = TutorialEditor(document, parent)
    layout.addWidget(editor)
    parent.show()
    assert editor.inherit.isChecked()
    assert editor.count.text() == "0 / 600"
    assert not editor.practice_images.isChecked()
    editor.practice_images.click()
    editor.inherit.setChecked(False)
    editor.size_px.setValue(70)
    editor.rounds.setValue(2)
    editor.repeat.setChecked(True)
    editor.instructions.setPlainText("Watch carefully. " * 40)
    assert not editor.apply_pending_edits()
    assert editor.introduction_error.isVisible()
    for size in [(880, 560), (1100, 620)]:
        parent.resize(*size)
        QApplication.processEvents()
        assert_visible_children_within_parent(editor)
        for control in [editor.repeat, editor.inherit, editor.practice_images]:
            assert control.width() >= control.sizeHint().width()
        assert editor.preview.cross_size_px == 70
    field = editor.instructions.palette()
    hint = field.placeholderText().color()
    assert hint.alpha() == 255
    assert contrast_ratio(hint.name(), field.base().color().name()) >= 4.5
    assert editor.count.text() == "679 / 600"
    editor.instructions.setPlainText("x" * 600 + " ")
    assert editor.count.text() == "600 / 600" and not editor.introduction_error.isVisible()
    editor.instructions.setPlainText("Watch carefully.")
    assert editor.apply_pending_edits()
    assert not editor.has_pending_edits()
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    fixation = reopened.project.settings.fixation_task
    assert fixation.cross_size_px != 70
    assert fixation.tutorial.cross.cross_size_px == 70
    assert fixation.tutorial.allow_repeat and fixation.tutorial.rounds == 2
    editor.hide()
    again = TutorialEditor(reopened, parent)
    layout.addWidget(again)
    again.show()
    assert fixation.tutorial.use_condition_images and again.practice_images.isChecked()
    again.practice_images.click()
    again.width_px.setValue(9)
    again.base.setCurrentIndex(1)
    again.base.activated.emit(again.base.currentIndex())
    custom = again.preview.preview_state()
    again.inherit.setChecked(True)
    assert not again.fields.isEnabled()
    assert again.preview.cross_size_px == again.size_px.value() == fixation.cross_size_px
    assert again.preview.line_width_px == again.width_px.value() == fixation.line_width_px
    assert again.preview.base_color == again.base.currentData()
    again.inherit.setChecked(False)
    assert again.fields.isEnabled()
    assert again.preview.preview_state() == custom
    assert again.base.currentData() == custom[1]
    assert again.has_pending_edits()
    again.discard_button.click()
    assert not again.has_pending_edits()
    assert again.practice_images.isChecked()
    assert reopened.project.settings.fixation_task.tutorial == fixation.tutorial


def test_tutorial_draft_validates_on_next_and_applies_inline(qtbot, tmp_path, monkeypatch):
    from fpvs_studio.gui.setup_wizard_page import SetupWizardPage

    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Inline tutorial")
    messages = record_setup_validation_dialogs(monkeypatch)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.resize(1120, 640)
    wizard.show()
    wizard.open_wizard(step_key="tutorial", allow_step_jumps=True)
    editor = wizard.tutorial_setup_step.editor
    assert editor.isVisible() and not editor.isWindow()
    assert editor.preview.isVisible()

    editor.instructions.setPlainText("x" * 601)
    assert wizard.has_pending_edits()
    wizard.setup_wizard_next_button.click()
    assert wizard.step_stack.currentWidget() is wizard.tutorial_step_surface
    assert editor.introduction_error.isVisible()
    assert document.project.settings.fixation_task.tutorial is None
    assert not messages

    editor.instructions.setPlainText("Keep looking at the fixation cross.")
    editor.rounds.setValue(3)
    wizard.setup_wizard_next_button.click()
    assert wizard.step_stack.currentWidget() is wizard.review_step_surface
    assert not wizard.has_pending_edits()
    assert document.project.settings.fixation_task.tutorial.rounds == 3
    assert not messages


def test_long_tutorial_response_key_keeps_full_name(qtbot, tmp_path):
    from fpvs_studio.gui.tutorial_editor import TutorialEditor

    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Key")
    key = "custom_device_response_" * 5
    document.project.settings.fixation_task.response_key = key
    parent = QWidget()
    qtbot.addWidget(parent)
    layout = QVBoxLayout(parent)
    editor = TutorialEditor(document, parent)
    layout.addWidget(editor)
    parent.resize(900, 600)
    parent.show()
    QApplication.processEvents()
    label = editor.prompt
    assert key.title() in label.accessibleName()
    assert label.toolTip() == label.accessibleName()
    assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
    assert not editor.isWindow()
    assert_visible_children_within_parent(editor)
