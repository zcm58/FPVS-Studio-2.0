"""Exercise the Event Markers setup step with synthetic projects."""

from pathlib import Path

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QSpinBox
from tests.gui.helpers import _assert_visible_children_within_parent, _open_created_project

from fpvs_studio.core.special_conditions import ExplicitDetection
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.detection_markers_dialog import DetectionMarkersDialog


def _preview(editor) -> list[str]:
    return [
        editor.findChild(QLabel, f"event_markers_preview_code_{index}").text()
        for index in range(1, 6)
    ]


def test_event_markers_stage_validate_and_apply_whole_map(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Event marker map")
    first = document.create_condition(name="Neutral to angry")
    second = document.create_condition(name="Neutral to happy")
    document.update_condition(first, trigger_code=11)
    document.update_condition(second, trigger_code=13)
    document.project.settings.protocol.oddball_every_n = 3
    window.show_setup_wizard(step_key="conditions")
    wizard = window.setup_wizard_page
    step = wizard.condition_setup_step
    step._select_condition(second)
    assert step.findChild(QPushButton, "setup_event_markers_button") is None
    assert step.findChild(QSpinBox, "setup_wizard_target_repeats_per_image_spin") is None

    index = wizard._step_index_for_key("event_markers")
    assert index == wizard._step_index_for_key("conditions") + 1
    assert index + 1 == wizard._step_index_for_key("display")
    wizard.progress_steps.step_items[index].click()
    editor = wizard.event_markers_editor
    assert editor.isVisible()
    assert editor.table.currentRow() == 1
    editor.table.selectRow(0)
    assert editor.standard.isChecked()
    assert editor.table.isColumnHidden(2)
    assert _preview(editor) == ["11", "—", "55", "—", "—"]

    editor.every_image.setChecked(True)
    assert not editor.table.isColumnHidden(2)
    first_base = editor.findChild(QSpinBox, "event_markers_code_0_2")
    second_base = editor.findChild(QSpinBox, "event_markers_code_1_2")
    assert first_base.value() != second_base.value()
    first_base.setValue(13)
    wizard.setup_wizard_next_button.click()
    assert editor.isVisible()
    assert "13" in editor.error.text()
    assert document.project.settings.triggers.marker_mode == "standard"

    editor.findChild(QSpinBox, "event_markers_code_0_1").setValue(13)
    editor.findChild(QSpinBox, "event_markers_code_1_1").setValue(11)
    first_base.setValue(31)
    second_base.setValue(32)
    editor.oddball.setValue(57)
    assert not editor.error.text()
    assert _preview(editor) == ["13", "31", "57", "31", "31"]
    editor.table.selectRow(1)
    assert _preview(editor) == ["11", "32", "57", "32", "32"]
    assert document.get_condition(first).trigger_code == 11
    assert wizard.has_pending_edits()

    wizard.setup_wizard_next_button.click()
    assert wizard._current_step_key() == "display"
    triggers = document.project.settings.triggers
    assert (triggers.marker_mode, triggers.oddball_trigger_code) == ("every_image", 57)
    assert document.get_condition(first).trigger_code == 13
    assert document.get_condition(first).base_trigger_code == 31
    assert document.get_condition(second).base_trigger_code == 32
    assert not wizard.has_pending_edits()

    wizard.setup_wizard_back_button.click()
    editor.oddball.setValue(60)
    editor.discard_button.click()
    assert editor.oddball.value() == 57
    assert not wizard.has_pending_edits()


def test_fixation_marker_uses_an_available_code_and_can_be_disabled(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Fixation marker map")
    first = document.create_condition()
    second = document.create_condition()
    document.update_condition(first, trigger_code=11)
    document.update_condition(second, trigger_code=101)
    document.project.settings.presentation.pre_stream_fixation_seconds = 2
    document.project.conditions[1].presentation.pre_stream_fixation_seconds = 0
    window.show_setup_wizard(step_key="event_markers")
    wizard = window.setup_wizard_page
    editor = wizard.event_markers_editor
    assert not editor.fixation_code.isEnabled()
    assert not editor.preview_fixation.isVisible()
    editor.oddball.setValue(100)
    editor.fixation_enabled.click()
    assert editor.fixation_code.value() == 102
    assert editor.preview_fixation_code.text() == "102"
    assert editor.preview_context.text() == "2 s lead-in · First oddball at image 5"
    assert _preview(editor) == ["11", "—", "—", "—", "100"]
    editor.table.selectRow(1)
    assert not editor.preview_fixation_code.isVisible()
    assert editor.preview_context.text().startswith("No visible fixation lead-in")

    editor.fixation_code.setValue(100)
    assert not wizard.flush_pending_edits()
    assert "oddball onset and fixation lead-in" in editor.error.text()
    assert document.project.settings.triggers.fixation_lead_in_code is None
    editor.fixation_code.setValue(102)
    assert wizard.flush_pending_edits()
    assert document.project.settings.triggers.fixation_lead_in_code == 102
    editor.fixation_enabled.click()
    assert not editor.preview_fixation.isVisible()
    assert wizard.flush_pending_edits()
    assert document.project.settings.triggers.fixation_lead_in_code is None
    assert document.project.settings.triggers.oddball_trigger_code == 100


def test_event_markers_layout_and_first_oddball_at_long_interval(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Event marker layout")
    for index in range(8):
        document.create_condition(name=f"Condition {index} " + "A long name " * 9)
    document.project.settings.protocol.oddball_every_n = 17
    window.resize(1120, 820)
    window.show_setup_wizard(step_key="event_markers")
    editor = window.setup_wizard_page.event_markers_editor
    editor.every_image.setChecked(True)
    editor.fixation_enabled.setChecked(True)
    QApplication.processEvents()

    assert editor.preview_context.text().endswith("First oddball at image 17")
    assert _preview(editor)[-2:] == ["…", "55"]
    assert editor.table.item(0, 0).toolTip() == editor.table.item(0, 0).text()
    _assert_visible_children_within_parent(editor, allow_scroll_content=True)
    assert editor.table.horizontalScrollBar().maximum() == 0
    editor.table.scrollToBottom()
    editor.table.selectRow(editor.table.rowCount() - 1)
    assert _preview(editor)[-1] == "55"


def test_event_markers_can_restore_standard_after_last_image_condition_is_removed(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Empty marker draft")
    condition = document.create_condition()
    document.set_event_markers("every_image", 55, {condition: (11, 31)})
    document.remove_condition(condition)
    window.show_setup_wizard(step_key="event_markers")
    wizard = window.setup_wizard_page
    editor = wizard.event_markers_editor
    assert editor.every_image.isChecked()
    assert not editor.every_image.isEnabled()
    assert editor.error.text()
    assert "Add a condition" in editor.preview_message.text()
    editor.standard.setChecked(True)
    assert not editor.error.text()
    assert wizard.flush_pending_edits()
    assert document.project.settings.triggers.marker_mode == "standard"


def test_missing_legacy_start_code_must_be_corrected_in_event_markers(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Missing start code")
    condition_id = document.create_condition(name="Familiar semantic category exemplars")
    document.get_condition(condition_id).trigger_code = 0
    window.show_setup_wizard(step_key="event_markers")
    wizard = window.setup_wizard_page
    editor = wizard.event_markers_editor
    start = editor.table.cellWidget(0, 1).findChild(QSpinBox)
    assert start.text() == "Unset"
    assert document.get_condition(condition_id).name in editor.error.text()
    wizard.setup_wizard_next_button.click()
    assert editor.isVisible()
    assert document.get_condition(condition_id).trigger_code == 0

    start.setValue(11)
    wizard.setup_wizard_next_button.click()
    assert wizard._current_step_key() == "display"
    assert document.get_condition(condition_id).trigger_code == 11


def test_detection_codes_share_the_marker_map_draft(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Detection marker map")
    condition = document.create_condition(special=ExplicitDetection(trial_seed=123))
    window.show_setup_wizard(step_key="event_markers")
    wizard = window.setup_wizard_page
    editor = wizard.event_markers_editor
    button = editor.findChild(QPushButton, "event_markers_detection_0")
    assert not editor.every_image.isEnabled()
    assert button is not None and button.isVisible()
    button.click()
    dialog = editor.findChild(DetectionMarkersDialog)
    assert dialog is not None
    dialog.every_image.setChecked(True)
    codes = dialog.codes
    assert codes is not None
    dialog.apply_button.click()
    qtbot.waitUntil(lambda: editor.findChild(DetectionMarkersDialog) is None)

    assert document.get_condition(condition).special_condition.event_markers is None
    assert str(codes.trial_start_code) in editor.preview_message.text()
    editor.oddball.setValue(codes.trial_start_code)
    assert not wizard.flush_pending_edits()
    assert document.get_condition(condition).special_condition.event_markers is None
    assert document.project.settings.triggers.oddball_trigger_code == 55
    editor.oddball.setValue(100)
    assert wizard.flush_pending_edits()
    assert document.get_condition(condition).special_condition.event_markers == codes
    assert document.project.settings.triggers.oddball_trigger_code == 100
