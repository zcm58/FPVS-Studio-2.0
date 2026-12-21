"""Exercise Event markers from the Conditions page with synthetic projects."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QSpinBox
from tests.gui.helpers import _assert_visible_children_within_parent, _open_created_project

from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.event_markers_dialog import EventMarkersDialog


def _preview(dialog: EventMarkersDialog) -> list[str]:
    return [
        dialog.findChild(QLabel, f"event_markers_preview_code_{index}").text()
        for index in range(1, 6)
    ]


def _dialog(qtbot, step) -> EventMarkersDialog:
    qtbot.mouseClick(step.event_markers_button, Qt.MouseButton.LeftButton)
    dialog = step.findChild(EventMarkersDialog)
    assert dialog is not None
    qtbot.waitUntil(lambda: dialog.windowOpacity() == 1.0)
    return dialog


def test_event_markers_stage_validate_and_apply_whole_map(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Event marker map")
    first = window.document.create_condition()
    second = window.document.create_condition()
    window.document.update_condition(first, name="Neutral to angry", trigger_code=11)
    window.document.update_condition(second, name="Neutral to happy", trigger_code=13)
    window.document.project.settings.protocol.oddball_every_n = 3
    window.show_setup_wizard(step_key="conditions")
    step = window.setup_wizard_page.condition_setup_step
    step._select_condition(first)
    qtbot.waitUntil(step.event_markers_button.isVisible)
    assert step.trigger_label.text() == "Condition start code"
    assert step.event_markers_row.parentWidget() is step.all_conditions_section

    dialog = _dialog(qtbot, step)
    assert dialog.standard.isChecked()
    assert dialog.table.isColumnHidden(2)
    assert _preview(dialog) == ["11", "—", "55", "—", "—"]

    dialog.every_image.setChecked(True)
    assert not dialog.table.isColumnHidden(2)
    first_base = dialog.findChild(QSpinBox, "event_markers_code_0_2")
    second_base = dialog.findChild(QSpinBox, "event_markers_code_1_2")
    assert first_base is not None and second_base is not None
    assert first_base.value() != second_base.value()
    first_base.setValue(13)
    assert not dialog.apply_button.isEnabled()
    assert "13" in dialog.error.text()
    first_base.setValue(31)
    second_base.setValue(32)
    dialog.oddball.setValue(57)
    assert dialog.apply_button.isEnabled()
    assert _preview(dialog) == ["11", "31", "57", "31", "31"]
    dialog.table.selectRow(1)
    assert _preview(dialog) == ["13", "32", "57", "32", "32"]
    assert window.document.project.settings.triggers.oddball_trigger_code == 55
    assert window.document.project.settings.triggers.marker_mode == "standard"

    qtbot.mouseClick(dialog.apply_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: step.findChild(EventMarkersDialog) is None)
    triggers = window.document.project.settings.triggers
    assert triggers.marker_mode == "every_image"
    assert triggers.oddball_trigger_code == 57
    assert window.document.get_condition(first).base_trigger_code == 31
    assert window.document.get_condition(second).base_trigger_code == 32
    assert step.event_markers_summary.text() == "Every image"

    reopened = _dialog(qtbot, step)
    reopened.oddball.setValue(60)
    qtbot.keyClick(reopened, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: step.findChild(EventMarkersDialog) is None)
    assert window.document.project.settings.triggers.oddball_trigger_code == 57


def test_fixation_marker_uses_an_available_code_and_can_be_disabled(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Fixation marker map")
    first = window.document.create_condition()
    second = window.document.create_condition()
    window.document.update_condition(first, trigger_code=11)
    window.document.update_condition(second, trigger_code=101)
    project = window.document.project
    project.settings.presentation.pre_stream_fixation_seconds = 2
    project.conditions[1].presentation.pre_stream_fixation_seconds = 0
    window.show_setup_wizard(step_key="conditions")
    step = window.setup_wizard_page.condition_setup_step
    step._select_condition(first)

    dialog = _dialog(qtbot, step)
    assert not dialog.fixation_enabled.isChecked()
    assert not dialog.fixation_code.isEnabled()
    assert not dialog.preview_fixation.isVisible()
    dialog.oddball.setValue(100)
    qtbot.mouseClick(dialog.fixation_enabled, Qt.MouseButton.LeftButton)
    assert dialog.fixation_code.isEnabled()
    assert dialog.fixation_code.value() == 102
    assert dialog.preview_fixation_code.text() == "102"
    assert dialog.preview_context.text() == "2 s lead-in · Oddball every 5 stimuli"
    assert _preview(dialog) == ["11", "—", "—", "—", "100"]
    dialog.table.selectRow(1)
    assert not dialog.preview_fixation_code.isVisible()
    assert dialog.preview_context.text().startswith("No visible fixation lead-in")

    dialog.fixation_code.setValue(100)
    assert not dialog.apply_button.isEnabled()
    assert "oddball onset and fixation lead-in" in dialog.error.text()
    dialog.fixation_code.setValue(102)
    assert project.settings.triggers.fixation_lead_in_code is None
    qtbot.mouseClick(dialog.apply_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: step.findChild(EventMarkersDialog) is None)
    assert window.document.project.settings.triggers.fixation_lead_in_code == 102
    assert "Fixation 102" in step.event_markers_summary.text()

    preview = EventMarkersDialog(window.document, editable=False)
    qtbot.addWidget(preview)
    assert preview.fixation_enabled.isChecked()
    assert not preview.fixation_enabled.isEnabled()
    assert preview.fixation_code.isReadOnly()

    dialog = _dialog(qtbot, step)
    assert dialog.fixation_code.value() == 102
    qtbot.mouseClick(dialog.fixation_enabled, Qt.MouseButton.LeftButton)
    assert not dialog.preview_fixation.isVisible()
    qtbot.mouseClick(dialog.apply_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: step.findChild(EventMarkersDialog) is None)
    triggers = window.document.project.settings.triggers
    assert triggers.fixation_lead_in_code is None
    assert triggers.oddball_trigger_code == 100


def test_event_markers_layout_and_reduce_motion(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Event marker layout")
    for index in range(4):
        condition_id = window.document.create_condition()
        name = f"Condition {index} " + "A long name " * 9
        window.document.update_condition(condition_id, name=name)
    window.show_setup_wizard(step_key="conditions")
    step = window.setup_wizard_page.condition_setup_step
    qtbot.waitUntil(step.event_markers_button.isVisible)
    app = QApplication.instance()
    previous = app.property("studioReduceMotion")
    app.setProperty("studioReduceMotion", True)
    try:
        dialog = _dialog(qtbot, step)
        dialog.every_image.setChecked(True)
        dialog.fixation_enabled.setChecked(True)
        for width, height in ((620, 475), (750, 530)):
            dialog.resize(width, height)
            QApplication.processEvents()
            assert dialog.width() == width
            assert dialog.height() == height
            for parent in (
                dialog, dialog.preview_panel, dialog.preview_fixation, dialog.preview_track,
            ):
                _assert_visible_children_within_parent(parent)
        assert dialog.table.item(0, 0).toolTip() == dialog.table.item(0, 0).text()
        dialog.reject()
    finally:
        app.setProperty("studioReduceMotion", previous)


def test_event_markers_can_restore_standard_after_last_image_condition_is_removed(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Empty dense marker draft")
    condition_id = window.document.create_condition()
    window.document.set_event_markers("every_image", 55, {condition_id: (11, 31)})
    window.document.remove_condition(condition_id)
    window.show_setup_wizard(step_key="conditions")
    step = window.setup_wizard_page.condition_setup_step
    qtbot.waitUntil(step.event_markers_button.isVisible)
    dialog = _dialog(qtbot, step)
    assert dialog.every_image.isChecked()
    assert not dialog.every_image.isEnabled()
    assert not dialog.apply_button.isEnabled()
    dialog.standard.setChecked(True)
    assert dialog.apply_button.isEnabled()
    dialog.apply_button.click()
    assert window.document.project.settings.triggers.marker_mode == "standard"
