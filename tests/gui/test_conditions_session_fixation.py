"""PySide6 GUI workflow tests for the Phase 5 authoring application."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFormLayout,
    QLabel,
    QMessageBox,
    QWidget,
)
from tests.gui.helpers import (
    _open_created_project,
    _prepare_compile_ready_project,
    assert_visible_children_within_parent,
)
from tests.unit.test_masking import masking_project

from fpvs_studio.core.enums import DutyCycleMode, InterConditionMode, RunMode, StimulusVariant
from fpvs_studio.core.execution import SessionExecutionSummary
from fpvs_studio.core.serialization import load_project_file, write_json_file
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.document import ProjectDocument


def test_project_description_typing_round_trips_without_cursor_reset(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    typed_text = "testing this, why is this happening"
    _, window = _open_created_project(controller, qtbot, tmp_path, "Description Project")

    window.main_stack.setCurrentWidget(window.setup_wizard_page)
    description_edit = window.setup_dashboard_page.project_overview_editor.project_description_edit
    description_edit.setFocus()
    qtbot.waitUntil(description_edit.hasFocus)
    qtbot.keyClicks(description_edit, typed_text)

    cursor = description_edit.textCursor()
    assert description_edit.toPlainText() == typed_text
    assert cursor.position() == len(typed_text)
    assert cursor.anchor() == len(typed_text)

    assert window.save_project() is True
    controller.open_project(window.document.project_root)
    assert controller.main_window is not None
    qtbot.addWidget(controller.main_window)

    reopened_window = controller.main_window
    reopened_project = load_project_file(reopened_window.document.project_file_path)

    assert (
        reopened_window.setup_dashboard_page.project_overview_editor.project_description_edit.toPlainText()
        == typed_text
    )
    assert reopened_project.meta.description == typed_text


def test_condition_editor_round_trip(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Roundtrip Conditions")

    qtbot.mouseClick(window.conditions_page.add_condition_button, Qt.MouseButton.LeftButton)
    window.conditions_page.condition_name_edit.clear()
    window.conditions_page.condition_name_edit.setText("Faces Condition")
    window.conditions_page.condition_name_edit.editingFinished.emit()
    window.conditions_page.instructions_edit.setPlainText("Look at the faces.")
    window.conditions_page.trigger_code_spin.setValue(21)
    window.conditions_page.sequence_count_spin.setValue(2)
    window.conditions_page.variant_combo.setCurrentIndex(
        window.conditions_page.variant_combo.findData(StimulusVariant.GRAYSCALE)
    )
    timing_combo = window.conditions_page.timing_template_combo
    timing_combo.setCurrentIndex(timing_combo.findData(DutyCycleMode.BLANK_50))

    assert window.save_project() is True
    controller.open_project(window.document.project_root)
    assert controller.main_window is not None
    qtbot.addWidget(controller.main_window)

    reopened_project = load_project_file(controller.main_window.document.project_file_path)
    condition = reopened_project.conditions[0]
    assert condition.name == "Faces Condition"
    assert condition.instructions == "Look at the faces."
    assert condition.trigger_code == 21
    assert condition.sequence_count == 2
    assert condition.stimulus_variant == StimulusVariant.GRAYSCALE
    assert condition.duty_cycle_mode == DutyCycleMode.BLANK_50


@pytest.mark.parametrize("background", ["#808080", "#000000", "#2357AB"])
def test_contrast_modulation_and_background_round_trip(
    qtbot, monkeypatch, background,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Contrast Roundtrip")
    guide = window.setup_wizard_page
    guide.open_wizard(step_key="conditions")
    step = guide.condition_setup_step
    qtbot.mouseClick(step.add_condition_button, Qt.MouseButton.LeftButton)
    condition_id = step.selected_condition_id()
    assert isinstance(condition_id, str)

    sinusoidal_index = step.timing_template_combo.findData(DutyCycleMode.SINUSOIDAL)
    assert sinusoidal_index >= 0
    step.timing_template_combo.setCurrentIndex(sinusoidal_index)
    background_combo = guide.runtime_settings_editor.runtime_background_color_combo
    index = background_combo.findData(background)
    if index < 0:
        monkeypatch.setattr(
            "fpvs_studio.gui.runtime_settings_page.QColorDialog.getColor",
            lambda *_args: QColor(background),
        )
        index = background_combo.findText("Custom…")
    assert index >= 0
    background_combo.setCurrentIndex(index)
    QApplication.processEvents()

    assert window.save_project() is True
    controller.open_project(window.document.project_root)
    assert controller.main_window is not None
    qtbot.addWidget(controller.main_window)

    reopened = controller.main_window
    reopened_condition = reopened.document.get_condition(condition_id)
    assert reopened_condition is not None
    assert reopened_condition.duty_cycle_mode == DutyCycleMode.SINUSOIDAL
    assert reopened.document.project.settings.display.background_color == background
    reopened.show_setup_wizard(step_key="conditions")
    reopened_step = reopened.setup_wizard_page.condition_setup_step
    assert reopened_step.timing_template_combo.currentData() == DutyCycleMode.SINUSOIDAL
    reopened.show_setup_wizard(step_key="display")
    reopened_editor = reopened.setup_wizard_page.runtime_settings_editor
    assert reopened_editor.runtime_background_color_combo.currentData() == background
    assert reopened_editor.contrast_background_note_label.isVisible()
    reopened.show_setup_wizard(step_key="fixation")
    fixation = reopened.setup_wizard_page.fixation_settings_editor
    assert fixation.preview_widget.preview_state()[0] == background
    assert reopened.run_page.runtime_background_color_combo.currentData() == background


def test_condition_instructions_strip_bidi_controls_during_edit(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Instruction Sanitization")

    qtbot.mouseClick(window.conditions_page.add_condition_button, Qt.MouseButton.LeftButton)
    window.conditions_page.instructions_edit.setPlainText("\u202eRead this text.\u202c")
    window.flush_pending_edits()

    condition_id = window.conditions_page.selected_condition_id()
    assert condition_id is not None
    condition = window.document.get_condition(condition_id)

    assert condition is not None
    assert condition.instructions == "Read this text."
    assert window.conditions_page.instructions_edit.toPlainText() == "Read this text."


def test_session_and_fixation_settings_round_trip(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Roundtrip Settings")

    session_page = window.session_structure_page
    session_page.block_count_spin.setValue(3)
    assert not hasattr(session_page, "randomize_checkbox")

    fixation_page = window.fixation_cross_settings_page
    tutorial = window.setup_wizard_page.tutorial_setup_step.participant_tutorial_checkbox
    assert tutorial is not None
    tutorial.setChecked(False)
    fixation_page.fixation_enabled_checkbox.setChecked(True)
    fixation_page.changes_per_sequence_spin.setValue(4)
    fixation_page.fixation_accuracy_checkbox.setChecked(True)
    fixation_page.target_count_mode_combo.setCurrentIndex(
        fixation_page.target_count_mode_combo.findData("randomized")
    )
    fixation_page.target_count_min_spin.setValue(2)
    fixation_page.target_count_max_spin.setValue(5)
    fixation_page.no_repeat_count_checkbox.setChecked(True)
    fixation_page.target_duration_spin.setValue(300)
    assert fixation_page.base_color_combo.findData("#0000FF") >= 0
    assert fixation_page.base_color_combo.findData("#FFFFFF") >= 0
    assert fixation_page.target_color_combo.findData("#FF0000") >= 0
    assert fixation_page.base_color_combo.toolTip()
    assert fixation_page.target_color_combo.toolTip()
    fixation_page.base_color_combo.setCurrentIndex(
        fixation_page.base_color_combo.findData("#FFFFFF")
    )
    fixation_page.target_color_combo.setCurrentIndex(
        fixation_page.target_color_combo.findData("#FF0000")
    )
    qtbot.mouseClick(fixation_page.response_key_button, Qt.MouseButton.LeftButton)
    f_key_button = fixation_page.response_key_popover.key_button("f")
    assert f_key_button is not None
    qtbot.mouseClick(f_key_button, Qt.MouseButton.LeftButton)
    fixation_page.response_window_spin.setValue(1.25)
    fixation_page.cross_size_spin.setValue(52)
    fixation_page.line_width_spin.setValue(6)

    assert window.save_project() is True
    controller.open_project(window.document.project_root)
    assert controller.main_window is not None
    qtbot.addWidget(controller.main_window)

    reopened_project = load_project_file(controller.main_window.document.project_file_path)
    session = reopened_project.settings.session
    fixation = reopened_project.settings.fixation_task
    assert session.block_count == 3
    assert session.randomize_conditions_per_block is True
    assert session.inter_condition_mode == InterConditionMode.MANUAL_CONTINUE
    assert session.continue_key == "space"
    assert fixation.enabled is True
    assert fixation.accuracy_task_enabled is True
    assert fixation.participant_tutorial_enabled is False
    assert fixation.target_count_mode == "randomized"
    assert fixation.changes_per_sequence == 4
    assert fixation.target_count_min == 2
    assert fixation.target_count_max == 5
    assert fixation.no_immediate_repeat_count is True
    assert fixation.target_duration_ms == 300
    assert fixation.base_color == "#FFFFFF"
    assert fixation.target_color == "#FF0000"
    assert fixation.response_key == "f"
    assert fixation.response_window_seconds == 1.25
    assert fixation.response_keys == ["f"]
    assert fixation.cross_size_px == 52
    assert fixation.line_width_px == 6


@pytest.mark.parametrize("size", [(1120, 820), (1180, 860)])
def test_custom_fixation_colors_preview_cancel_and_reopen(
    qtbot, controller, tmp_path, monkeypatch, size,
):
    _, window = _open_created_project(controller, qtbot, tmp_path, "Custom fixation")
    window.show_setup_wizard(step_key="fixation")
    window.resize(*size)
    page = window.setup_wizard_page.fixation_settings_editor
    window.document.update_fixation_settings(base_color=(13, 39, 80), target_color="#F0C23F")
    page.refresh()
    page.line_width_spin.setValue(4)
    assert window.document.project.settings.fixation_task.base_color == (13, 39, 80)
    assert page.preview_widget.preview_state()[1:3] == ("#0D2750", "#F0C23F")

    choices = iter([QColor(), QColor("#008675"), QColor("#B42F90")])
    monkeypatch.setattr(
        "fpvs_studio.gui.fixation_settings_page.QColorDialog.getColor",
        lambda *_args: next(choices),
    )
    base, target = page.base_color_combo, page.target_color_combo
    base.setCurrentIndex(base.findText("Custom…"))
    assert base.currentData() == "#0D2750"
    assert window.document.project.settings.fixation_task.base_color == (13, 39, 80)
    for combo in (base, target):
        combo.setCurrentIndex(combo.findText("Custom…"))
        assert combo.currentText() == combo.currentData()
        assert combo.isVisible()
        assert combo.width() >= combo.fontMetrics().horizontalAdvance(combo.currentText()) + 46
    assert page.preview_widget.preview_state()[1:3] == ("#008675", "#B42F90")
    assert window.save_project()
    saved = load_project_file(window.document.project_file_path).settings.fixation_task
    assert (saved.base_color, saved.target_color) == ("#008675", "#B42F90")
    controller.open_project(window.document.project_root)
    reopened = controller.main_window
    qtbot.addWidget(reopened)
    reopened.show_setup_wizard(step_key="fixation")
    after = reopened.setup_wizard_page.fixation_settings_editor
    assert after.preview_widget.preview_state()[1:3] == ("#008675", "#B42F90")


def test_fixation_cross_settings_page_maps_fixed_target_count_mode_to_backend(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Fixed Target Count")

    window.main_stack.setCurrentWidget(window.setup_wizard_page)
    page = window.setup_dashboard_page.fixation_settings_editor
    page.target_count_mode_combo.setCurrentIndex(page.target_count_mode_combo.findData("fixed"))
    page.changes_per_sequence_spin.setValue(7)

    fixation = window.document.project.settings.fixation_task
    assert fixation.target_count_mode == "fixed"
    assert fixation.changes_per_sequence == 7


def test_fixation_cross_settings_page_exposes_accuracy_task_controls(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Fixation Controls")

    window.main_stack.setCurrentWidget(window.setup_wizard_page)
    page = window.setup_dashboard_page.fixation_settings_editor
    assert (
        page.findChild(type(page.fixation_accuracy_checkbox), "fixation_accuracy_checkbox")
        is not None
    )
    assert page.findChild(type(page.target_count_mode_combo), "target_count_mode_combo") is not None
    assert page.findChild(type(page.target_count_min_spin), "target_count_min_spin") is not None
    assert page.findChild(type(page.target_count_max_spin), "target_count_max_spin") is not None
    assert (
        page.findChild(type(page.no_repeat_count_checkbox), "no_immediate_repeat_count_checkbox")
        is not None
    )
    assert page.findChild(type(page.response_key_edit), "response_key_edit") is not None
    assert page.response_key_edit.isReadOnly()
    assert page.findChild(type(page.response_key_button), "response_key_choose_button") is not None
    assert page.response_key_edit.toolTip()
    assert page.response_key_button.toolTip()
    assert (
        page.findChild(type(page.response_window_spin), "response_window_seconds_spin") is not None
    )


def test_session_structure_uses_space_start_without_timed_break_controls(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Session Space Start")

    page = window.setup_dashboard_page.session_structure_editor
    window.setup_wizard_page.open_wizard(step_key="session")
    window.main_stack.setCurrentWidget(window.setup_wizard_page)
    QApplication.processEvents()

    QApplication.processEvents()
    assert page.inter_condition_mode_combo.findData(InterConditionMode.FIXED_BREAK) == -1
    assert not hasattr(page, "randomize_checkbox")
    form_labels = [
        page.session_layout.itemAt(row, QFormLayout.ItemRole.LabelRole).widget().text()
        for row in range(page.session_layout.rowCount())
        if page.session_layout.itemAt(row, QFormLayout.ItemRole.LabelRole) is not None
    ]
    assert "Random order seed" not in form_labels
    assert "Condition order" in form_labels
    assert page.randomization_editor.isVisible()
    assert page.randomization_editor.condition_order_button.isVisible()
    assert len(page.randomization_editor.mode_combos) == 3
    assert all(combo.isVisible() for combo in page.randomization_editor.mode_combos.values())
    assert page.seed_help_label.text() == "Randomized blocks"
    assert not page.block_count_spin.isVisible()
    assert page.presentation_total_label.isVisible()
    assert not page.inter_condition_mode_combo.isVisible()
    assert not page.break_seconds_spin.isVisible()
    assert not page.break_seconds_spin.isEnabled()
    assert page.start_key_label.isVisible()
    assert page.start_key_label.text() == "Space"
    assert page.start_key_label.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_document_new_seed_uses_the_independent_triplet_owner(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "New Seed History")
    project_root = window.document.project_root
    summary = SessionExecutionSummary(
        project_id=window.document.project.meta.project_id,
        session_id="session-0000000101",
        engine_name="stub",
        run_mode=RunMode.SESSION,
        participant_number="0001",
        random_seed=101,
        total_condition_count=2,
        completed_condition_count=2,
        aborted=False,
        output_dir="runs/0001",
    )
    write_json_file(project_root / "runs" / "0001" / "session_summary.json", summary)
    from fpvs_studio.core.randomization import RandomizationSeeds

    monkeypatch.setattr(
        "fpvs_studio.gui.document.generate_randomization_seeds",
        lambda: RandomizationSeeds(condition_order_seed=202, stimulus_seed=303, fixation_seed=404),
    )

    generated_seed = window.document.generate_new_session_seed()

    assert generated_seed == 202
    assert window.document.project.settings.session.session_seed == 202
    assert window.document.project.settings.session.stimulus_seed == 303
    assert window.document.project.settings.session.fixation_seed == 404


def test_fixed_compile_reuses_configured_seed_despite_completed_history(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Compile Seed History")
    _prepare_compile_ready_project(window, tmp_path / "compile-seed-history")
    condition_id = window.document.ordered_conditions()[0].condition_id
    window.document.update_condition_timing(presentation_counts={condition_id: 1})
    project_root = window.document.project_root
    window.document.update_randomization_settings(
        mode="fixed", condition_order_seed=101, stimulus_seed=303, fixation_seed=404,
    )
    summary = SessionExecutionSummary(
        project_id=window.document.project.meta.project_id,
        session_id="session-0000000101",
        engine_name="stub",
        run_mode=RunMode.SESSION,
        participant_number="0001",
        random_seed=101,
        total_condition_count=1,
        completed_condition_count=1,
        aborted=False,
        output_dir="runs/0001",
    )
    write_json_file(project_root / "runs" / "0001" / "session_summary.json", summary)
    monkeypatch.setattr(
        "fpvs_studio.gui.document.generate_randomization_seeds",
        lambda: pytest.fail("Fixed compilation must reuse the configured seeds"),
    )

    plan = window.document.compile_session(refresh_hz=60.0)

    assert plan.random_seed == 101
    assert window.document.project.settings.session.session_seed == 101


def test_masking_recompile_refreshes_seed_without_a_completed_session(qtbot, tmp_path, monkeypatch):
    document = ProjectDocument(project_root=tmp_path, project=masking_project())
    seeds = iter((101, 202))
    monkeypatch.setattr(document, "_generate_unused_session_seed", lambda: next(seeds))

    first = document.compile_session(refresh_hz=60)
    second = document.compile_session(refresh_hz=60)

    assert (first.random_seed, second.random_seed) == (101, 202)
    assert document.project.settings.session.session_seed == 202
    assert not document.dirty
    assert first.ordered_entries()[0].run_spec.random_seed != (
        second.ordered_entries()[0].run_spec.random_seed
    )


def test_fixation_color_change_mode_toggles_relevant_controls(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Fixation Mode Visibility")

    page = window.setup_dashboard_page.fixation_settings_editor
    window.setup_wizard_page.open_wizard(step_key="fixation")
    window.main_stack.setCurrentWidget(window.setup_wizard_page)
    page.fixation_enabled_checkbox.setChecked(True)
    QApplication.processEvents()

    page.target_count_mode_combo.setCurrentIndex(page.target_count_mode_combo.findData("fixed"))
    QApplication.processEvents()
    assert page.changes_per_sequence_spin.isEnabled()
    assert not page.target_count_min_spin.isEnabled()
    assert not page.target_count_max_spin.isEnabled()
    assert not page.no_repeat_count_checkbox.isEnabled()

    page.target_count_mode_combo.setCurrentIndex(
        page.target_count_mode_combo.findData("randomized")
    )
    QApplication.processEvents()
    assert not page.changes_per_sequence_spin.isEnabled()
    assert page.target_count_min_spin.isEnabled()
    assert page.target_count_max_spin.isEnabled()
    assert page.no_repeat_count_checkbox.isEnabled()
    assert page.fixation_behavior_layout.labelForField(page.no_repeat_count_checkbox) is None
    assert page.no_repeat_count_checkbox.text() == "Use different change counts in consecutive runs"


def test_fixation_response_key_picker_updates_model_with_keyboard_buttons(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Response Key Picker")

    page = window.setup_dashboard_page.fixation_settings_editor
    window.show_setup_wizard(step_key="fixation")
    page.fixation_enabled_checkbox.setChecked(True)
    page.fixation_accuracy_checkbox.setChecked(True)
    QApplication.processEvents()

    assert page.response_key_edit.text() == "space"
    assert page.response_key_popover.isVisible() is False
    assert "escape" not in page.response_key_popover.key_values()

    qtbot.mouseClick(page.response_key_button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert page.response_key_popover.isVisible()

    f_key_button = page.response_key_popover.key_button("f")
    g_key_button = page.response_key_popover.key_button("g")
    assert f_key_button is not None
    assert g_key_button is not None
    assert f_key_button.graphicsEffect() is None
    assert g_key_button.graphicsEffect() is None
    assert page.response_key_popover.key_button("left") is None
    assert page.response_key_popover.key_button("right") is None
    assert page.response_key_popover.key_button("up") is None
    assert page.response_key_popover.key_button("down") is None
    assert page.response_key_popover.key_button("f1") is None
    assert page.response_key_popover.key_button("f12") is None

    qtbot.mouseClick(g_key_button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert page.response_key_popover.isVisible() is False
    assert page.response_key_edit.text() == "g"
    assert window.document.project.settings.fixation_task.response_key == "g"
    assert window.document.project.settings.fixation_task.response_keys == ["g"]


def test_fixation_randomized_min_above_max_shows_plain_language_error(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Fixation Range Error")

    page = window.setup_dashboard_page.fixation_settings_editor
    window.setup_wizard_page.open_wizard(step_key="fixation")
    window.main_stack.setCurrentWidget(window.setup_wizard_page)
    page.target_count_mode_combo.setCurrentIndex(
        page.target_count_mode_combo.findData("randomized")
    )
    QApplication.processEvents()

    page.target_count_min_spin.setValue(page.target_count_max_spin.value() + 1)
    QApplication.processEvents()

    fixation = window.document.project.settings.fixation_task
    assert page.target_count_min_spin.value() == page.target_count_max_spin.value()
    assert fixation.target_count_min == fixation.target_count_max
    assert fixation.no_immediate_repeat_count is False


def test_fixation_accuracy_toggle_disables_response_controls_without_reflow(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Fixation Accuracy Visibility")

    page = window.setup_dashboard_page.fixation_settings_editor
    window.show_setup_wizard(step_key="fixation")
    page.fixation_enabled_checkbox.setChecked(True)
    page.fixation_accuracy_checkbox.setChecked(True)
    QApplication.processEvents()
    before_geometry = page.fixation_response_panel.geometry()

    page.fixation_accuracy_checkbox.setChecked(False)
    QApplication.processEvents()
    assert page.fixation_response_panel.geometry() == before_geometry
    assert page.response_key_edit.isVisible()
    assert page.response_key_button.isVisible()
    assert page.response_window_spin.isVisible()
    assert not page.response_key_edit.isEnabled()
    assert not page.response_key_button.isEnabled()
    assert not page.response_window_spin.isEnabled()

    page.fixation_accuracy_checkbox.setChecked(True)
    QApplication.processEvents()
    assert page.fixation_response_panel.geometry() == before_geometry
    assert page.response_key_edit.isVisible()
    assert page.response_key_button.isVisible()
    assert page.response_window_spin.isVisible()
    assert page.response_key_edit.isEnabled()
    assert page.response_key_button.isEnabled()
    assert page.response_window_spin.isEnabled()


def test_fixation_color_changes_are_always_enabled(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Fixation Enablement Visibility")

    schedule_page = window.setup_dashboard_page.fixation_settings_editor
    response_page = window.setup_dashboard_page.fixation_settings_editor
    window.setup_wizard_page.open_wizard(step_key="fixation")
    window.main_stack.setCurrentWidget(window.setup_wizard_page)
    response_page.fixation_accuracy_checkbox.setChecked(True)
    QApplication.processEvents()
    assert not schedule_page.fixation_enabled_checkbox.isVisible()
    assert schedule_page.target_count_mode_combo.isVisible()
    assert schedule_page.target_duration_spin.isVisible()
    window.setup_wizard_page.open_wizard(step_key="fixation")
    QApplication.processEvents()
    assert response_page.base_color_combo.isVisible()
    assert response_page.response_key_edit.isVisible()
    assert response_page.response_key_button.isVisible()
    assert response_page.fixation_accuracy_checkbox.isEnabled()

    schedule_page.fixation_enabled_checkbox.setChecked(False)
    QApplication.processEvents()
    assert window.document.project.settings.fixation_task.enabled is True
    window.setup_wizard_page.open_wizard(step_key="fixation")
    QApplication.processEvents()
    assert schedule_page.target_count_mode_combo.isVisible()
    assert schedule_page.target_duration_spin.isVisible()
    window.setup_wizard_page.open_wizard(step_key="fixation")
    QApplication.processEvents()
    assert response_page.base_color_combo.isVisible()
    assert response_page.response_key_edit.isVisible()
    assert response_page.response_key_button.isVisible()
    assert response_page.fixation_accuracy_checkbox.isEnabled()


def test_cycle_tooltips_and_fixation_feasibility_render_and_update(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Cycle Guidance")

    qtbot.mouseClick(window.conditions_page.add_condition_button, Qt.MouseButton.LeftButton)
    assert (
        window.conditions_page.sequence_count_spin.toolTip()
        == "One cycle includes the base presentations and one oddball."
    )
    assert (
        window.conditions_page.oddball_cycles_spin.toolTip()
        == "One cycle includes the base presentations and one oddball."
    )

    page = window.setup_dashboard_page.fixation_settings_editor
    window.main_stack.setCurrentWidget(window.setup_wizard_page)
    page.target_count_mode_combo.setCurrentIndex(page.target_count_mode_combo.findData("fixed"))
    page.changes_per_sequence_spin.setValue(4)
    QApplication.processEvents()

    guidance_before = page.fixation_feasibility_label.text()
    assert "Recommended maximum changes per condition:" in guidance_before
    assert "Refresh rate:" not in guidance_before
    assert "Per-condition estimated feasible max color changes:" not in guidance_before
    assert (
        page.fixation_feasibility_label.toolTip().startswith(
            "Based on each condition’s duration and fixation timing."
        )
    )
    feasibility_card = page.findChild(QWidget, "fixation_feasibility_card")
    assert feasibility_card is not None
    assert (
        feasibility_card.toolTip().startswith(
            "Based on each condition’s duration and fixation timing."
        )
    )

    condition_id = window.conditions_page.selected_condition_id()
    assert condition_id is not None
    window.document.update_condition(
        condition_id,
        oddball_cycle_repeats_per_sequence=72,
    )
    QApplication.processEvents()
    guidance_after = page.fixation_feasibility_label.text()
    assert guidance_after != guidance_before
    assert "Recommended maximum changes per condition:" in guidance_after


def test_condition_page_stimulus_repeat_guidance_updates_with_target(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Repeat Guidance")
    _prepare_compile_ready_project(window, tmp_path / "repeat-guidance")

    page = window.conditions_page
    QApplication.processEvents()

    assert page.target_repeats_spin.value() == 7
    assert (
        page.base_repeat_guidance_value.text()
        == "Base: 584 presentations, 84 images recommended for <=7 repeats/image; "
        "current 3 gives 194-195 repeats/image."
    )
    assert (
        page.oddball_repeat_guidance_value.text()
        == "Oddball: 146 presentations, 21 images recommended for <=7 repeats/image; "
        "current 3 gives 48-49 repeats/image."
    )

    page.target_repeats_spin.setValue(10)
    QApplication.processEvents()

    assert window.document.project.settings.condition_defaults.target_repeats_per_image == 10
    assert "59 images recommended for <=10 repeats/image" in (
        page.base_repeat_guidance_value.text()
    )
    assert "15 images recommended for <=10 repeats/image" in (
        page.oddball_repeat_guidance_value.text()
    )


def test_fixation_feasibility_shows_single_value_for_uniform_condition_lengths(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Uniform Feasibility")
    qtbot.mouseClick(window.conditions_page.add_condition_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(window.conditions_page.add_condition_button, Qt.MouseButton.LeftButton)

    page = window.setup_dashboard_page.fixation_settings_editor
    window.main_stack.setCurrentWidget(window.setup_wizard_page)
    QApplication.processEvents()

    guidance = page.fixation_feasibility_label.text()
    assert "Recommended maximum changes per condition:" in guidance
    assert "varies by condition" not in guidance
    assert guidance.count("Recommended maximum changes per condition:") == 1
    first = window.document.ordered_conditions()[0]
    assert f"Limited by {first.name} (+1 more)" in guidance


def test_save_preserves_different_condition_stream_durations(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Save Consistency Gate")

    qtbot.mouseClick(window.conditions_page.add_condition_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(window.conditions_page.add_condition_button, Qt.MouseButton.LeftButton)
    ordered_conditions = window.document.ordered_conditions()
    assert len(ordered_conditions) == 2

    window.document.update_display_settings(preferred_refresh_hz=60)
    window.document.update_condition_timing(durations={
        ordered_conditions[0].condition_id: 60,
        ordered_conditions[1].condition_id: 120,
    })

    messages: list[str] = []

    def _capture_exec(dialog: QMessageBox) -> int:
        messages.append(dialog.text())
        return int(QMessageBox.StandardButton.Ok)

    monkeypatch.setattr("fpvs_studio.gui.main_window.QMessageBox.exec", _capture_exec)

    assert window.save_project() is True
    assert window.document.dirty is False
    assert messages == []
    saved = load_project_file(window.document.project_file_path)
    from fpvs_studio.core.condition_timing import resolve_condition_stream_timing

    assert all(c.stream_duration_seconds is None for c in saved.conditions)
    assert [c.oddball_cycle_repeats_per_sequence for c in saved.conditions] == [72, 144]
    assert [
        resolve_condition_stream_timing(saved, c, 60).duration_seconds for c in saved.conditions
    ] == [60, 120]


def test_compile_accepts_different_condition_stream_durations(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Run Consistency Gate")
    _prepare_compile_ready_project(window, tmp_path / "consistency-gate-1")
    _prepare_compile_ready_project(window, tmp_path / "consistency-gate-2")
    ordered_conditions = window.document.ordered_conditions()
    assert len(ordered_conditions) == 2

    window.document.update_display_settings(preferred_refresh_hz=60)
    window.document.update_condition_timing(durations={
        ordered_conditions[0].condition_id: 60,
        ordered_conditions[1].condition_id: 120,
    })
    plan = window.document.compile_session(refresh_hz=60)
    durations = {
        entry.condition_id: entry.run_spec.display.total_frames / entry.run_spec.display.refresh_hz
        for entry in plan.ordered_entries()
    }
    assert durations == {
        ordered_conditions[0].condition_id: 60,
        ordered_conditions[1].condition_id: 120,
    }


def test_new_condition_uses_project_condition_defaults(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Condition Defaults")

    window.document.update_condition_defaults(
        duty_cycle_mode=DutyCycleMode.BLANK_50,
        sequence_count=1,
        oddball_cycle_repeats_per_sequence=146,
    )

    qtbot.mouseClick(window.conditions_page.add_condition_button, Qt.MouseButton.LeftButton)
    condition_id = window.conditions_page.selected_condition_id()
    assert condition_id is not None
    condition = window.document.get_condition(condition_id)
    assert condition is not None

    assert condition.duty_cycle_mode == DutyCycleMode.BLANK_50
    assert condition.sequence_count == 1
    assert condition.oddball_cycle_repeats_per_sequence == 146


def test_switching_existing_blank_project_to_continuous_compiles_without_blank_frames(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Continuous Launch")
    window.document.update_condition_defaults(duty_cycle_mode=DutyCycleMode.BLANK_50)

    _prepare_compile_ready_project(window, tmp_path / "continuous-launch")
    condition_id = window.conditions_page.selected_condition_id()
    assert condition_id is not None
    condition = window.document.get_condition(condition_id)
    assert condition is not None
    assert condition.duty_cycle_mode == DutyCycleMode.BLANK_50

    continuous_timing_index = window.conditions_page.timing_template_combo.findData(
        DutyCycleMode.CONTINUOUS
    )
    assert continuous_timing_index >= 0
    window.conditions_page.timing_template_combo.setCurrentIndex(continuous_timing_index)
    condition = window.document.get_condition(condition_id)
    assert condition is not None
    assert condition.duty_cycle_mode == DutyCycleMode.CONTINUOUS
    session_plan = window.document.compile_session(refresh_hz=60.0)
    run_spec = session_plan.ordered_entries()[0].run_spec
    assert run_spec.display.on_frames == run_spec.display.frames_per_stimulus
    assert run_spec.display.off_frames == 0
    assert all(event.off_frames == 0 for event in run_spec.stimulus_sequence)


def test_short_condition_offers_explicit_fixation_reduction_before_launch(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Fixation Fit Error")
    _prepare_compile_ready_project(window, tmp_path / "fixation-fit-error")
    condition_id = window.conditions_page.selected_condition_id()
    assert condition_id is not None
    window.document.update_condition(
        condition_id,
        oddball_cycle_repeats_per_sequence=2,
        sequence_count=1,
    )

    window.show_setup_wizard(step_key="fixation")
    page = window.setup_wizard_page.fixation_settings_editor
    page.target_count_mode_combo.setCurrentIndex(page.target_count_mode_combo.findData("fixed"))
    page.changes_per_sequence_spin.setValue(4)
    page.target_duration_spin.setValue(230)
    page.min_gap_spin.setValue(1000)
    QApplication.processEvents()

    # This short stream has no room for a new count. A previously authored
    # count must still be shown intact while the researcher decides what to do.
    assert page.changes_per_sequence_spin.maximum() == 0
    assert window.document.project.settings.fixation_task.changes_per_sequence == 0
    window.document.update_fixation_settings(changes_per_sequence=4)
    assert page.changes_per_sequence_spin.value() == 4
    assert "do not fit" in page.fixation_adjustment_label.text()
    assert page.apply_limit_button.text() == "Use 0 per condition"
    page.apply_limit_button.click()
    assert page.changes_per_sequence_spin.maximum() == 0
    assert page.changes_per_sequence_spin.value() == 0
    assert window.document.project.settings.fixation_task.changes_per_sequence == 0


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
@pytest.mark.parametrize("count_mode,show_cross", [("fixed", True), ("randomized", True),
                                                   ("fixed", False)])
def test_setup_fixation_and_response_have_aligned_compact_sections(
    qtbot, controller, tmp_path, qapp, background, count_mode, show_cross,
):
    previous_palette = qapp.palette()
    palette = QPalette(previous_palette)
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    qapp.setPalette(palette)
    try:
        _, window = _open_created_project(controller, qtbot, tmp_path, "Compact fixation forms")
        document = window.document
        identity = document.create_condition(
            name="A long condition name for fixation feasibility and automatic count adjustments",
        )
        document.update_display_settings(preferred_refresh_hz=60)
        document.update_condition_timing(durations={identity: 30})
        document.update_fixation_settings(
            target_count_mode=count_mode, changes_per_sequence=2, target_count_min=2,
            target_count_max=3, no_immediate_repeat_count=False,
            min_gap_ms=2000, target_duration_ms=100, show_cross=show_cross,
            enabled=show_cross, accuracy_task_enabled=show_cross,
            participant_tutorial_enabled=show_cross,
        )
        wizard = window.setup_wizard_page
        window.resize(1120, 820)
        window.show_setup_wizard(step_key="fixation")
        QApplication.processEvents()
        page = wizard.fixation_settings_editor
        panels = (page.fixation_behavior_panel, page.fixation_response_panel)
        assert panels[0].geometry().top() == panels[1].geometry().top()
        assert panels[0].geometry().right() < panels[1].geometry().left()
        guidance = page.findChild(QWidget, "fixation_feasibility_card")
        assert guidance.geometry().top() > max(panel.geometry().bottom() for panel in panels)
        assert_visible_children_within_parent(wizard.fixation_step_surface)
        assert page.target_count_min_spin.isVisible()
        assert page.target_count_max_spin.isVisible()
        assert page.no_repeat_count_checkbox.isVisible()
        assert page.target_count_min_spin.isEnabled() == (show_cross and count_mode == "randomized")
        assert page.changes_per_sequence_spin.isEnabled() == (show_cross and count_mode == "fixed")
        for panel in panels:
            heading = next(label for label in panel.findChildren(QLabel)
                           if label.property("fixationSettingsSectionTitle") == "true")
            assert heading.alignment() & Qt.AlignmentFlag.AlignLeft
            assert heading.width() >= heading.fontMetrics().horizontalAdvance(heading.text())
            body = panel.layout().itemAt(1).widget()
            assert heading.geometry().bottom() < body.geometry().top()
            assert body.geometry().top() - heading.geometry().bottom() <= 12
        for control in (page.changes_per_sequence_spin, page.target_count_min_spin,
                        page.target_count_max_spin, page.target_duration_spin, page.min_gap_spin,
                        page.pre_stream_fixation_spin):
            assert control.width() <= 160

        assert page.fixation_appearance_panel.isVisible()
        assert page.response_window_spin.isVisible()
        assert page.preview_button.isVisible()
        assert page.findChild(QWidget, "participant_tutorial_checkbox") is None
        assert not page.preview_widget.isVisible()
        saved = document.project.model_dump_json()
        page.preview_button.click()
        qtbot.waitUntil(page.preview_widget.isVisible)
        dialog = page.preview_widget.window()
        assert dialog.isModal()
        assert page.preview_widget.show_cross == show_cross
        qtbot.waitUntil(lambda: dialog.windowOpacity() == 1.0)
        assert_visible_children_within_parent(dialog)
        dialog.reject()
        assert document.project.model_dump_json() == saved
        assert_visible_children_within_parent(wizard.fixation_step_surface)
        wizard.open_wizard(step_key="tutorial")
        QApplication.processEvents()
        tutorial_page = wizard.tutorial_setup_step
        tutorial = tutorial_page.participant_tutorial_checkbox
        assert tutorial.isVisible()
        assert tutorial.isEnabled() == show_cross
        assert tutorial_page.editor.isVisible() == show_cross
        assert tutorial.isChecked() == show_cross
        assert_visible_children_within_parent(wizard.tutorial_step_surface)
        wizard.open_wizard(step_key="fixation")
        for label in page.findChildren(QLabel):
            if label.isVisible() and label.text():
                if label.wordWrap():
                    assert label.height() >= label.heightForWidth(label.width())
                else:
                    assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
    finally:
        qapp.setPalette(previous_palette)


@pytest.mark.parametrize("reduce_motion", [False, True])
def test_fixation_preview_uses_shared_entrance_and_reopens(
    qtbot, controller, tmp_path, qapp, monkeypatch, reduce_motion,
):
    from fpvs_studio.gui import components

    _, window = _open_created_project(controller, qtbot, tmp_path, "Fixation Preview")
    original_preference = qapp.property("studioReduceMotion")
    qapp.setProperty("studioReduceMotion", reduce_motion)
    monkeypatch.setattr(components, "_system_motion_enabled", lambda: True)
    try:
        window.show_setup_wizard(step_key="fixation")
        editor = window.setup_wizard_page.fixation_settings_editor
        preview = editor.preview_widget
        assert preview is not None
        dialog = preview.window()
        expect_animation = (
            qapp.platformName() in {"windows", "cocoa"}
            and components.widget_animation_duration(editor.preview_button, 220) > 0
        )
        if reduce_motion:
            assert not expect_animation
        editor.preview_button.click()
        assert dialog.isModal() and preview.isVisible()
        assert (dialog.windowOpacity() < 1.0) == expect_animation
        dialog.reject()
        assert dialog.windowOpacity() == 1.0
        QApplication.processEvents()

        editor.preview_button.click()
        qtbot.waitUntil(lambda: dialog.windowOpacity() == 1.0)
        assert preview.isVisible()
        dialog.reject()
        assert not preview.isVisible()
    finally:
        qapp.setProperty("studioReduceMotion", original_preference)


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("restore", [False, True])
def test_edit_setup_and_review_preserve_compiled_fixation_schedule(
    qtbot, controller, tmp_path, theme, restore,
):
    from fpvs_studio.core.compiler import compile_session_plan

    controller.set_theme_mode(theme)
    doc, window = _open_created_project(controller, qtbot, tmp_path, "Schedule preservation")
    _prepare_compile_ready_project(window, tmp_path / "images")
    first = doc.ordered_conditions()[0].condition_id
    doc.update_display_settings(preferred_refresh_hz=60)
    doc.update_condition(
        first, sequence_count=1, oddball_cycle_repeats_per_sequence=144 if restore else 12,
    )
    doc.update_fixation_settings(
        enabled=True, accuracy_task_enabled=True, target_count_mode="fixed",
        changes_per_sequence=2, target_count_min=8, target_count_max=13,
        no_immediate_repeat_count=True, min_gap_ms=1000, target_duration_ms=250,
    )
    doc.save()

    def schedules():
        project = load_project_file(doc.project_file_path)
        plan = compile_session_plan(
            project, project_root=doc.project_root, refresh_hz=60,
            session_id="check", random_seed=311,
        )
        return (project.settings.fixation_task, [
            (e.run_spec.fixation_events, e.run_spec.stimulus_sequence, e.run_spec.trigger_events)
            for e in plan.ordered_entries()
        ])

    original = schedules()
    assert len(original[1][0][0]) == 2
    window.resize(1120, 820)
    window.show_setup_wizard(step_key="project")
    assert not doc.dirty
    if restore:
        for cycles in (12, 144):
            doc.update_condition(first, oddball_cycle_repeats_per_sequence=cycles)
    window.show_setup_wizard(step_key="review")
    wizard = window.setup_wizard_page
    lines = next(rows for key, _, rows in wizard._review_checklist_sections() if key == "fixation")
    assert "2 per condition" in lines[0]
    doc.save(completed_setup=True)
    assert schedules() == original
