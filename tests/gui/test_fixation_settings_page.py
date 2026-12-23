"""Focused pytest-qt smoke tests for fixation settings widgets."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication, QLabel
from tests.gui.helpers import configure_fixation_task

from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.fixation_settings_page import FixationSettingsEditor


def _build_editor(
    qtbot,
    tmp_path: Path,
    *,
    schedule_row_behavior: str = "hide",
) -> tuple[ProjectDocument, FixationSettingsEditor]:
    document = ProjectDocument.create_new(
        parent_dir=tmp_path,
        project_name="Focused Fixation Project",
    )
    editor = FixationSettingsEditor(
        document,
        schedule_row_behavior=schedule_row_behavior,
    )
    qtbot.addWidget(editor)
    editor.show()
    QApplication.processEvents()
    return document, editor


def test_fixation_settings_editor_uses_current_option_defaults(qtbot, tmp_path: Path) -> None:
    document, editor = _build_editor(qtbot, tmp_path)

    fixation = document.project.settings.fixation_task
    assert fixation.target_count_min == 8
    assert fixation.target_count_max == 13
    assert fixation.target_duration_ms == 300
    assert editor.target_count_min_spin.value() == 8
    assert editor.target_count_max_spin.value() == 13
    assert editor.target_duration_spin.value() == 300
    assert editor.show_cross_checkbox.isHidden()


def test_ab_cross_can_be_hidden_saved_and_shown_again(qtbot, tmp_path):
    document = ProjectDocument.create_new(
        parent_dir=tmp_path, project_name="Optional fixation",
        experiment_category=ExperimentCategory.ATTENTIONAL_BLINK,
    )
    assert not document.project.settings.fixation_task.show_cross
    document.update_fixation_settings(
        show_cross=True, enabled=True, accuracy_task_enabled=True, participant_tutorial_enabled=True
    )
    editor = FixationSettingsEditor(document, show_preview=True)
    qtbot.addWidget(editor)
    editor.show()
    QApplication.processEvents()
    assert editor.show_cross_checkbox.isVisible()
    assert editor.show_cross_checkbox.isChecked()
    editor.show_cross_checkbox.click()
    fixation = document.project.settings.fixation_task
    assert not fixation.show_cross
    assert not fixation.enabled
    assert not fixation.accuracy_task_enabled
    assert not fixation.participant_tutorial_enabled
    assert not editor.fixation_accuracy_checkbox.isEnabled()
    assert not editor.fixation_behavior_panel.isEnabled()
    assert not editor.cross_size_spin.isEnabled()
    assert not editor.preview_widget.show_cross
    assert editor.findChild(QLabel, "fixation_cross_hidden_note") is None
    assert editor.pre_stream_fixation_spin.isEnabled()
    assert "blank screen" in editor.pre_stream_fixation_note.text()
    assert "The first stimulus and condition marker normally start on frame zero." in (
        editor.pre_stream_fixation_note.toolTip()
    )
    assert "With distractor markers enabled" in editor.pre_stream_fixation_note.toolTip()
    assert "neutral flip immediately before frame zero" in editor.pre_stream_fixation_note.toolTip()
    editor.pre_stream_fixation_spin.setValue(0.5)
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert not reopened.project.settings.fixation_task.show_cross
    assert reopened.project.settings.presentation.pre_stream_fixation_seconds == 0.5
    editor.show_cross_checkbox.click()
    assert document.project.settings.fixation_task.show_cross
    assert editor.cross_size_spin.isEnabled()
    assert editor.preview_widget.show_cross
    editor.fixation_accuracy_checkbox.setChecked(True)
    assert document.project.settings.fixation_task.enabled
    assert document.project.settings.fixation_task.accuracy_task_enabled
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert reopened.project.settings.fixation_task.show_cross


def test_fixation_settings_editor_persists_fixed_mode_values(qtbot, tmp_path: Path) -> None:
    document, editor = _build_editor(qtbot, tmp_path)

    configure_fixation_task(
        editor,
        enabled=True,
        accuracy_enabled=True,
        target_count_mode="fixed",
        changes_per_sequence=7,
        response_key="return",
        response_window_seconds=1.5,
    )
    QApplication.processEvents()

    fixation = document.project.settings.fixation_task
    assert fixation.enabled is True
    assert fixation.accuracy_task_enabled is True
    assert fixation.participant_tutorial_enabled is True
    assert fixation.target_count_mode == "fixed"
    assert fixation.changes_per_sequence == 7
    assert fixation.response_key == "return"
    assert fixation.response_keys == ["return"]
    assert fixation.response_window_seconds == 1.5


def test_fixation_settings_editor_does_not_expose_maximum_gap(qtbot, tmp_path: Path) -> None:
    _, editor = _build_editor(qtbot, tmp_path)

    assert editor.max_gap_spin.isHidden()
    assert all(
        "Maximum gap" not in label.text()
        for label in editor.findChildren(QLabel)
    )


def test_fixation_settings_editor_toggles_fixed_and_randomized_rows(
    qtbot,
    tmp_path: Path,
) -> None:
    _, editor = _build_editor(qtbot, tmp_path, schedule_row_behavior="disable")

    configure_fixation_task(editor, enabled=True, target_count_mode="fixed")
    QApplication.processEvents()

    assert editor.changes_per_sequence_spin.isEnabled()
    assert not editor.target_count_min_spin.isEnabled()
    assert not editor.target_count_max_spin.isEnabled()
    assert not editor.no_repeat_count_checkbox.isEnabled()

    configure_fixation_task(
        editor,
        enabled=True,
        target_count_mode="randomized",
        target_count_min=2,
        target_count_max=6,
        no_immediate_repeat_count=True,
    )
    QApplication.processEvents()

    assert not editor.changes_per_sequence_spin.isEnabled()
    assert editor.target_count_min_spin.isEnabled()
    assert editor.target_count_max_spin.isEnabled()
    assert editor.no_repeat_count_checkbox.isEnabled()


def test_fixation_settings_editor_caps_counts_from_condition_duration(
    qtbot,
    tmp_path: Path,
) -> None:
    document, editor = _build_editor(qtbot, tmp_path, schedule_row_behavior="disable")
    condition_id = document.create_condition(name="Sixty Seconds")
    document.update_condition(
        condition_id,
        sequence_count=1,
        oddball_cycle_repeats_per_sequence=72,
    )
    QApplication.processEvents()

    assert editor.changes_per_sequence_spin.maximum() == 7
    assert editor.target_count_max_spin.maximum() == 13
    assert editor.fixation_feasibility_label.text() == (
        "Recommended maximum changes per condition: 7\nLimited by Sixty Seconds (60 s)."
    )

    editor.target_count_mode_combo.setCurrentIndex(
        editor.target_count_mode_combo.findData("fixed")
    )
    editor.changes_per_sequence_spin.setValue(99)
    QApplication.processEvents()
    assert editor.changes_per_sequence_spin.value() == 7
    assert document.project.settings.fixation_task.changes_per_sequence == 7

    editor.target_count_mode_combo.setCurrentIndex(
        editor.target_count_mode_combo.findData("randomized")
    )
    assert editor.apply_limit_button.isVisible()
    editor.apply_limit_button.click()
    assert not editor.apply_limit_button.isVisible()
    editor.target_count_min_spin.setValue(9)
    editor.target_count_max_spin.setValue(99)
    QApplication.processEvents()
    fixation = document.project.settings.fixation_task
    assert editor.target_count_min_spin.value() == 7
    assert editor.target_count_max_spin.value() == 7
    assert fixation.target_count_min == 7
    assert fixation.target_count_max == 7
    assert fixation.no_immediate_repeat_count is False


def test_fixation_settings_editor_caps_roughly_120_seconds_at_fifteen(
    qtbot,
    tmp_path: Path,
) -> None:
    document, editor = _build_editor(qtbot, tmp_path)
    condition_id = document.create_condition(name="Two Minutes")
    document.update_condition(
        condition_id,
        sequence_count=1,
        oddball_cycle_repeats_per_sequence=144,
    )
    QApplication.processEvents()

    assert editor.changes_per_sequence_spin.maximum() == 15
    assert editor.target_count_max_spin.maximum() == 15
    assert editor.fixation_feasibility_label.text() == (
        "Recommended maximum changes per condition: 15\nLimited by Two Minutes (120 s)."
    )


def test_fixation_settings_editor_refresh_does_not_enable_color_changes(
    qtbot,
    tmp_path: Path,
) -> None:
    document, editor = _build_editor(qtbot, tmp_path)

    document.update_fixation_settings(enabled=False, accuracy_task_enabled=False)
    QApplication.processEvents()

    fixation = document.project.settings.fixation_task
    assert fixation.enabled is False
    assert not editor.fixation_enabled_checkbox.isVisible()
    assert editor.fixation_accuracy_checkbox.isEnabled()

    editor.fixation_accuracy_checkbox.setChecked(True)
    QApplication.processEvents()

    fixation = document.project.settings.fixation_task
    assert fixation.enabled is True
    assert fixation.accuracy_task_enabled is True


def test_fixation_settings_editor_shows_feasibility_without_conditions(
    qtbot,
    tmp_path: Path,
) -> None:
    _, editor = _build_editor(qtbot, tmp_path)

    assert (
        editor.fixation_feasibility_label.text()
        == "Recommended maximum changes per condition: unavailable (add a condition)."
    )
    assert (
        editor.fixation_feasibility_label.toolTip()
        == "Based on each condition’s duration and fixation timing."
    )
    assert not editor.fixation_adjustment_label.isVisible()


def test_fixation_guidance_names_the_condition_that_sets_the_effective_limit(
    qtbot,
    tmp_path: Path,
) -> None:
    document, editor = _build_editor(qtbot, tmp_path)
    long_id = document.create_condition(name="Two Minutes")
    document.update_condition(
        long_id, sequence_count=1, oddball_cycle_repeats_per_sequence=144
    )
    short_id = document.create_condition(name="Sixty Seconds")
    document.update_condition(
        short_id, sequence_count=1, oddball_cycle_repeats_per_sequence=72
    )
    QApplication.processEvents()

    assert editor.target_count_max_spin.maximum() == 13
    assert editor.fixation_feasibility_label.text() == (
        "Recommended maximum changes per condition: 7\nLimited by Sixty Seconds (60 s)."
    )
    assert "lowest limit sets the project recommendation" in (
        editor.fixation_feasibility_label.toolTip()
    )
    assert "Two Minutes: 15 changes (120 s)" in editor.fixation_feasibility_label.toolTip()
    assert "Sixty Seconds: 7 changes (60 s)" in editor.fixation_feasibility_label.toolTip()
    assert "7-15" not in editor.fixation_feasibility_label.text()


def test_fixed_count_reduction_requires_explicit_choice(
    qtbot,
    tmp_path: Path,
) -> None:
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Cap Persistence")
    condition_id = document.create_condition(name="Two Minutes")
    document.update_condition(
        condition_id, sequence_count=1, oddball_cycle_repeats_per_sequence=144
    )
    document.update_fixation_settings(
        enabled=False,
        accuracy_task_enabled=False,
        changes_per_sequence=50,
        target_count_min=2,
        target_count_max=3,
        no_immediate_repeat_count=False,
    )
    editor = FixationSettingsEditor(document)
    qtbot.addWidget(editor)
    editor.show()
    QApplication.processEvents()

    assert editor.changes_per_sequence_spin.value() == 50
    assert document.project.settings.fixation_task.changes_per_sequence == 50
    assert editor.fixation_adjustment_label.isVisible()
    assert "50" in editor.fixation_adjustment_label.text()
    assert editor.apply_limit_button.text() == "Use 15 per condition"
    editor.apply_limit_button.click()
    fixation = document.project.settings.fixation_task
    assert fixation.changes_per_sequence == 15
    assert editor.changes_per_sequence_spin.value() == 15
    assert fixation.target_count_min == 2
    assert fixation.target_count_max == 3
    assert fixation.enabled is False
    assert fixation.accuracy_task_enabled is False
    assert not editor.fixation_adjustment_label.isVisible()
    editor.refresh()
    assert not editor.apply_limit_button.isVisible()

    document.update_fixation_settings(changes_per_sequence=12)
    QApplication.processEvents()
    assert not editor.fixation_adjustment_label.isVisible()


def test_randomized_limit_requires_explicit_choice_and_explains_repeats(
    qtbot,
    tmp_path: Path,
) -> None:
    document, editor = _build_editor(qtbot, tmp_path)
    document.update_fixation_settings(
        target_count_mode="randomized",
        target_count_min=8,
        target_count_max=13,
        no_immediate_repeat_count=True,
    )
    condition_id = document.create_condition(name="Sixty Seconds")
    document.update_condition(
        condition_id, sequence_count=1, oddball_cycle_repeats_per_sequence=72
    )
    QApplication.processEvents()

    fixation = document.project.settings.fixation_task
    assert (fixation.target_count_min, fixation.target_count_max) == (8, 13)
    assert fixation.no_immediate_repeat_count
    assert "8–13" in editor.fixation_adjustment_label.text()
    assert "allows consecutive repeats" in editor.fixation_adjustment_label.text()
    assert editor.apply_limit_button.text() == "Use 7 per condition"
    editor.apply_limit_button.click()
    updated = document.project.settings.fixation_task
    assert (updated.target_count_min, updated.target_count_max) == (7, 7)
    assert updated.no_immediate_repeat_count is False
    assert not editor.apply_limit_button.isVisible()


def test_saved_fixation_counts_survive_opening_and_restoring_timing(qtbot, tmp_path):
    doc = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Study with short streams")
    first = doc.create_condition(name="Short stream")
    doc.update_condition(first, oddball_cycle_repeats_per_sequence=12, sequence_count=1)
    doc.update_fixation_settings(
        target_count_mode="fixed", changes_per_sequence=2, target_count_min=8,
        target_count_max=13, no_immediate_repeat_count=True,
    )
    doc.save()
    document = ProjectDocument.open_existing(doc.project_root)
    before = document.project.settings.fixation_task.model_copy(deep=True)
    editor = FixationSettingsEditor(document)
    qtbot.addWidget(editor)
    editor.show()
    QApplication.processEvents()
    assert not document.dirty
    assert editor.changes_per_sequence_spin.value() == 2
    assert document.project.settings.fixation_task == before
    for cycles in (144, 12, 144):
        document.update_condition(first, oddball_cycle_repeats_per_sequence=cycles)
        assert document.project.settings.fixation_task == before
    document.save()
    assert ProjectDocument.open_existing(doc.project_root).project.settings.fixation_task == before


def test_appearance_edit_preserves_disabled_task_and_unrelated_values(qtbot, tmp_path):
    document, editor = _build_editor(qtbot, tmp_path)
    document.update_fixation_settings(
        enabled=False, accuracy_task_enabled=False, participant_tutorial_enabled=False,
        target_count_mode="fixed", changes_per_sequence=2, target_count_min=3,
        target_count_max=3, no_immediate_repeat_count=True, response_keys=["space", "f"],
    )
    before = document.project.settings.fixation_task.model_copy(deep=True)
    editor.cross_size_spin.setValue(39)
    expected = before.model_copy(update={"cross_size_px": 39})
    assert document.project.settings.fixation_task == expected
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert reopened.project.settings.fixation_task == expected
    editor.fixation_accuracy_checkbox.setChecked(True)
    assert document.project.settings.fixation_task.enabled
    assert document.project.settings.fixation_task.accuracy_task_enabled


def test_peripheral_task_choices_preview_and_restore_the_custom_cross(qtbot, tmp_path):
    from fpvs_studio.core.models import TutorialCross, TutorialSettings
    from fpvs_studio.gui.tutorial_editor import TutorialEditor

    document, editor = _build_editor(qtbot, tmp_path)
    original = TutorialSettings(cross=TutorialCross(
        default_color="#000033", target_color="#3399FF", cross_size_px=39, line_width_px=4,
    ))
    document.update_fixation_settings(changes_per_sequence=7, tutorial=original)
    assert editor.task_combo.currentData() == "cross"
    assert editor.rule_combo.isHidden() and editor.thickness.isHidden()
    editor.task_combo.setCurrentIndex(editor.task_combo.findData("vertical_bars"))
    assert editor.rule_combo.currentData() == "both"
    assert editor.cross_size_spin.isHidden() and editor.line_width_spin.isHidden()
    assert editor.thickness.isVisible() and editor.target_share.isVisible()
    assert "4 targets and 3 distractors" in editor.rule_note.text()
    editor.thickness.setValue(26)
    editor.target_share.setValue(30)
    editor.rule_combo.setCurrentIndex(editor.rule_combo.findData("single"))
    editor.task_combo.setCurrentIndex(editor.task_combo.findData("horizontal_bars"))
    fixation = document.project.settings.fixation_task
    assert fixation.peripheral.layout == "horizontal_bars"
    assert fixation.peripheral.rule == "single"
    assert fixation.peripheral.target_percent == 30 and fixation.peripheral.thickness_px == 26
    assert "2 targets and 5 distractors" in editor.rule_note.text()
    tutorial = TutorialEditor(document)
    qtbot.addWidget(tutorial)
    tutorial.show()
    assert tutorial.inherit.isHidden() and tutorial.fields.isHidden()
    assert tutorial.preview.peripheral == fixation.peripheral
    tutorial.rounds.setValue(2)
    assert tutorial.apply_pending_edits()
    editor.rule_combo.setCurrentIndex(editor.rule_combo.findData("any"))
    assert editor.target_share.isHidden()
    editor.task_combo.setCurrentIndex(editor.task_combo.findData("border"))
    assert editor.rule_combo.isHidden() and editor.thickness.isVisible()
    assert document.project.settings.fixation_task.peripheral.rule == "any"
    editor.task_combo.setCurrentIndex(editor.task_combo.findData("cross"))
    assert editor.cross_size_spin.isVisible() and editor.thickness.isHidden()
    expected_tutorial = original.model_copy(update={"rounds": 2})
    assert document.project.settings.fixation_task.tutorial == expected_tutorial
    assert "peripheral" not in document.project.settings.fixation_task.model_dump()
