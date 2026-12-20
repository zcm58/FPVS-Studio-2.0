"""Registered visible coverage for native masking authoring and draft boundaries."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QLocale, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QMessageBox
from tests.gui.helpers import assert_visible_children_within_parent

from fpvs_studio.core.condition_modifiers import assign_modifier, create_backward_counting_modifier
from fpvs_studio.core.masking import (
    MaskingCatchTrialSettings,
    MaskingEventTriggers,
    add_masking_catch_condition,
)
from fpvs_studio.core.masking_presets import MASKING_COLORS, create_masking_modifier
from fpvs_studio.core.task_models import TaskOccurrence
from fpvs_studio.gui import condition_modifier_dialog
from fpvs_studio.gui.condition_modifier_dialog import ConditionModifierDialog
from fpvs_studio.gui.condition_pages import ConditionsPage
from fpvs_studio.gui.condition_setup_step import ConditionSetupStep
from fpvs_studio.gui.condition_task_dialog import ConditionTaskDialog
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.masking_source_dialog import MaskingSourceDialog
from fpvs_studio.gui.modifier_library_dialog import ModifierLibraryDialog
from fpvs_studio.gui.participant_sequence import PAGE, STREAM
from fpvs_studio.gui.workspace_dialog import WorkspaceDialog


def _fit(widget) -> None:
    QApplication.processEvents()
    assert_visible_children_within_parent(widget)
    for label in widget.findChildren(QLabel):
        if label.isVisible() and label.text() and label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()


def _document(tmp_path: Path, variant: str = "color"):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Masking authoring")
    condition_id = document.create_condition(name="Masking with precisely authored native sources")
    definition = create_masking_modifier(variant=variant)
    document.apply_condition_modifier_project(
        assign_modifier(document.project, definition, [condition_id])
    )
    return document, condition_id


@pytest.mark.parametrize("variant", ["color", "faces", "number"])
@pytest.mark.parametrize("size", [(1100, 720), (1120, 760)])
@pytest.mark.parametrize("catch_enabled", [False, True])
@pytest.mark.parametrize("markers_enabled", [False, True])
def test_masking_tabs_fit_and_edits_preserve_native_sources(
    qtbot, tmp_path: Path, variant, size, catch_enabled, markers_enabled,
) -> None:
    document, condition_id = _document(tmp_path, variant)
    original = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=condition_id, fpvs_root=tmp_path)
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    dialog.tabs.setCurrentIndex(1)
    assert dialog.settings_stack.currentIndex() == 2
    assert dialog.tabs.tabText(1) == "Activity settings"
    assert dialog.edit_questions_button.isVisible()
    assert dialog.screens_button.isVisible()
    assert dialog.tabs.isVisible()
    assert dialog.scope_button.isVisible()
    assert not dialog.instructions_button.isVisible()
    assert not dialog.masking_catch_checkbox.isChecked()
    assert "automatic" in dialog.masking_catch_checkbox.text()
    assert "Setup → Conditions → Add Catch Condition" in dialog.masking_catch_help.text()
    assert not dialog.masking_catch_trigger_spin.isEnabled()
    assert dialog.masking_catch_trigger_spin.value() == {
        "color": 10, "faces": 11, "number": 12,
    }[variant]
    dialog.masking_catch_checkbox.setChecked(catch_enabled)
    assert dialog.masking_catch_trigger_spin.isEnabled() == catch_enabled
    assert not dialog.masking_event_triggers_checkbox.isChecked()
    assert dialog.masking_mask_onset_spin.value() == 56
    assert dialog.masking_catch_slot_onset_spin.value() == 57
    soa = dialog.masking_timing_spins["soa_ms"]
    assert soa.accessibleName() == "Target-to-mask SOA"
    assert "when the target appears to when the mask appears" in soa.toolTip()
    assert "project oddball code (55)" in dialog.masking_event_triggers_checkbox.toolTip()
    assert dialog.masking_event_triggers_checkbox.text() == f"{variant.title()} event markers"
    assert f"Applies to all {variant.title()} SOAs and catch conditions" in (
        dialog.masking_event_triggers_checkbox.toolTip()
    )
    dialog.masking_event_triggers_checkbox.setChecked(markers_enabled)
    for spin in (dialog.masking_mask_onset_spin, dialog.masking_catch_slot_onset_spin):
        assert spin.isEnabled() == markers_enabled
        assert (spin.minimum(), spin.maximum()) == (1, 255)
    assert "All SOAs in the same variant must use matching catch settings and code" in (
        dialog.masking_catch_help.text()
    )
    before = dialog._definitions[dialog._selected_id].model_copy(deep=True)
    assert "does not rewrite participant instructions" in dialog.masking_catch_help.text()
    for tab in range(dialog.tabs.count()):
        dialog.tabs.setCurrentIndex(tab)
        _fit(dialog)
        assert (dialog.width(), dialog.height()) == size
        if tab == dialog.masking_catch_tab_index:
            assert dialog.masking_catch_checkbox.width() >= (
                dialog.masking_catch_checkbox.sizeHint().width()
            )
        if tab == 1:
            assert dialog.masking_event_triggers_checkbox.width() >= (
                dialog.masking_event_triggers_checkbox.sizeHint().width()
            )
            for label in dialog.masking_mask_onset_spin.parentWidget().findChildren(QLabel):
                assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
    dialog.tabs.setCurrentIndex(2)
    for phase in range(4):
        dialog.preview_phase.setCurrentIndex(phase)
        _fit(dialog)
        assert not dialog.preview_grid_widget.isVisible()
    dialog.masking_timing_spins["soa_ms"].setValue(100)
    assert dialog._save_fields()
    after = dialog._definitions[dialog._selected_id]
    assert after.modifier.masking.soa_ms == 100
    assert after.modifier.masking.target_duration_ms == before.modifier.masking.target_duration_ms
    assert after.modifier.masking.base_visuals == before.modifier.masking.base_visuals
    if catch_enabled:
        assert after.modifier.masking.catch_trial.trigger_code == (
            dialog.masking_catch_trigger_spin.value()
        )
    else:
        assert after.modifier.masking.catch_trial is None
    assert after.modifier.masking.event_triggers == (
        MaskingEventTriggers() if markers_enabled else None
    )
    assert after.task_modules == before.task_modules
    dialog.reject()
    assert document.project.model_dump() == original


@pytest.mark.parametrize("initially_enabled", [False, True])
@pytest.mark.parametrize("enabled", [False, True])
def test_masking_event_markers_apply_save_and_reopen(
    qtbot, tmp_path: Path, initially_enabled, enabled,
) -> None:
    document, condition_id = _document(tmp_path)
    if initially_enabled:
        definition = create_masking_modifier()
        definition.modifier.masking.event_triggers = MaskingEventTriggers()
        document.apply_condition_modifier_project(
            assign_modifier(document.project, definition, [condition_id])
        )
    document.save()
    document = ProjectDocument.open_existing(document.project_root)
    original = document.project.model_dump()
    original_settings = document.project.condition_modifiers[0].masking.model_dump()
    original_tasks = [task.model_dump() for task in document.project.task_modules]
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    assert dialog.masking_event_triggers_checkbox.isChecked() == initially_enabled
    assert dialog.masking_mask_onset_spin.value() == 56
    assert dialog.masking_catch_slot_onset_spin.value() == 57
    dialog.masking_event_triggers_checkbox.setChecked(enabled)
    dialog.name_edit.setText("Masking with authored event markers")
    assert document.project.model_dump() == original
    dialog.accept()
    qtbot.waitUntil(lambda: dialog._active_task is None, timeout=10000)
    assert dialog.result() == QDialog.DialogCode.Accepted
    settings = document.project.condition_modifiers[0].masking
    assert settings.event_triggers == (MaskingEventTriggers() if enabled else None)
    assert {
        key: value for key, value in settings.model_dump().items() if key != "event_triggers"
    } == {
        key: value for key, value in original_settings.items() if key != "event_triggers"
    }
    assert [task.model_dump() for task in document.project.task_modules] == original_tasks
    if enabled:
        assert document.project.schema_version == "1.10.0"
    else:
        assert "event_triggers" not in settings.model_dump()
    document.save()
    reopened_document = ProjectDocument.open_existing(document.project_root)
    reopened = ConditionModifierDialog(reopened_document, condition_id=condition_id)
    qtbot.addWidget(reopened)
    assert reopened.masking_event_triggers_checkbox.isChecked() == enabled
    assert reopened.masking_mask_onset_spin.isEnabled() == enabled
    assert reopened.masking_catch_slot_onset_spin.isEnabled() == enabled
    assert reopened.masking_mask_onset_spin.value() == 56
    assert reopened.masking_catch_slot_onset_spin.value() == 57
    reopened.reject()


def test_masking_event_marker_custom_codes_apply_and_cancel(qtbot, tmp_path: Path) -> None:
    document, condition_id = _document(tmp_path)
    original = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    dialog.masking_event_triggers_checkbox.setChecked(True)
    dialog.masking_mask_onset_spin.setValue(61)
    dialog.masking_catch_slot_onset_spin.setValue(62)
    assert dialog._save_fields()
    assert document.project.model_dump() == original
    dialog.reject()
    assert document.project.model_dump() == original
    applied = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(applied)
    assert not applied.masking_event_triggers_checkbox.isChecked()
    applied.masking_event_triggers_checkbox.setChecked(True)
    applied.masking_mask_onset_spin.setValue(61)
    applied.masking_catch_slot_onset_spin.setValue(62)
    applied.accept()
    qtbot.waitUntil(lambda: applied._active_task is None, timeout=10000)
    assert applied.result() == QDialog.DialogCode.Accepted
    assert document.project.condition_modifiers[0].masking.event_triggers == MaskingEventTriggers(
        mask_onset_code=61, catch_slot_onset_code=62,
    )
    reopened = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(reopened)
    assert reopened.masking_mask_onset_spin.value() == 61
    assert reopened.masking_catch_slot_onset_spin.value() == 62
    reopened.reject()


@pytest.mark.parametrize("size", [(1100, 720), (1120, 760)])
@pytest.mark.parametrize("mask_code,catch_code,error", [
    (56, 56, "Mask and catch-slot onset trigger codes must be distinct"),
    (55, 57, "55 for oddball onset"),
    (58, 57, "58 for early stop"),
    (56, 59, "59 for linked session restart"),
    (1, 57, "distinct from condition-start"),
    (10, 57, "distinct from condition-start"),
])
def test_invalid_masking_event_markers_keep_draft_open_and_document_unchanged(
    qtbot, tmp_path: Path, size, mask_code, catch_code, error,
) -> None:
    document, condition_id = _document(tmp_path)
    original = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    dialog.tabs.setCurrentIndex(1)
    dialog.masking_catch_checkbox.setChecked(True)
    dialog.masking_catch_trigger_spin.setValue(10)
    dialog.masking_event_triggers_checkbox.setChecked(True)
    dialog.masking_mask_onset_spin.setValue(mask_code)
    dialog.masking_catch_slot_onset_spin.setValue(catch_code)
    dialog.accept()
    assert dialog.isVisible()
    assert dialog._active_task is None
    assert dialog.status.toolTip().count(error) == 1
    assert document.project.model_dump() == original
    _fit(dialog)
    assert (dialog.width(), dialog.height()) == size
    dialog.reject()


@pytest.mark.parametrize("cancel", [False, True])
@pytest.mark.parametrize("initially_enabled,codes", [
    (False, (56, 57)), (True, (61, 62)), (True, None),
])
def test_masking_event_markers_update_variant_soa_and_catch_drafts_together(
    qtbot, tmp_path: Path, cancel, initially_enabled, codes,
) -> None:
    document, condition_id = _document(tmp_path)
    for index, soa in enumerate((100, 1000 / 60), start=2):
        other_id = document.create_condition(name=f"Color with {soa:g} ms SOA")
        document.update_condition(other_id, trigger_code=index)
        definition = create_masking_modifier(modifier_id=f"another-soa-{index}")
        definition.modifier.masking.soa_ms = soa
        definition.modifier.masking.background_rgb = (index / 10, 0, 0)
        document.apply_condition_modifier_project(
            assign_modifier(document.project, definition, [other_id])
        )
    other_variant_id = document.create_condition(name="Number with independent markers")
    document.update_condition(other_variant_id, trigger_code=4)
    number = create_masking_modifier(modifier_id="independent-number", variant="number")
    number.modifier.masking.event_triggers = MaskingEventTriggers(
        mask_onset_code=71, catch_slot_onset_code=72,
    )
    document.apply_condition_modifier_project(
        assign_modifier(document.project, number, [other_variant_id])
    )
    project, catch_id = add_masking_catch_condition(document.project, condition_id)
    if initially_enabled:
        for modifier in project.condition_modifiers:
            if modifier.masking.variant == "color":
                modifier.masking.event_triggers = MaskingEventTriggers()
    document.apply_condition_modifier_project(project)
    document.save()
    original = document.project.model_dump()
    saved_project = (document.project_root / "project.json").read_bytes()
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    assert {page.key for page in dialog._sequence()} == {dialog._selected_id, STREAM}
    assert "Applies to all Color SOAs and catch conditions" in (
        dialog.masking_event_triggers_checkbox.toolTip()
    )
    dialog.masking_event_triggers_checkbox.setChecked(codes is not None)
    if codes is not None:
        dialog.masking_mask_onset_spin.setValue(codes[0])
        dialog.masking_catch_slot_onset_spin.setValue(codes[1])
    assert dialog._save_fields()
    expected_markers = (
        MaskingEventTriggers(mask_onset_code=codes[0], catch_slot_onset_code=codes[1])
        if codes is not None else None
    )
    for definition in dialog._definitions.values():
        settings = definition.modifier.masking
        if settings.variant == "color":
            assert settings.event_triggers == expected_markers
        else:
            assert settings.event_triggers == number.modifier.masking.event_triggers
    assert document.project.model_dump() == original
    if cancel:
        dialog.reject()
        assert document.project.model_dump() == original
        assert (document.project_root / "project.json").read_bytes() == saved_project
        return
    dialog.accept()
    qtbot.waitUntil(lambda: dialog._active_task is None, timeout=10000)
    assert dialog.result() == QDialog.DialogCode.Accepted
    updated = document.project.model_dump()
    assert updated["conditions"] == original["conditions"]
    assert {task["task_id"]: task for task in updated["task_modules"]} == {
        task["task_id"]: task for task in original["task_modules"]
    }
    assert updated["settings"] == original["settings"]
    assert document.get_condition(catch_id).masking_catch
    updated_modifiers = {
        item["modifier_id"]: item for item in updated["condition_modifiers"]
    }
    for before in original["condition_modifiers"]:
        if before["masking"]["variant"] == "color":
            if codes is None:
                before["masking"].pop("event_triggers", None)
            else:
                before["masking"]["event_triggers"] = expected_markers.model_dump()
        assert updated_modifiers[before["modifier_id"]] == before


@pytest.mark.parametrize("initially_enabled", [False, True])
def test_masking_catch_apply_reopens_with_enabled_state_and_code(
    qtbot, tmp_path: Path, initially_enabled,
) -> None:
    document, condition_id = _document(tmp_path)
    definition = create_masking_modifier()
    definition.modifier.masking.catch_trial = (
        MaskingCatchTrialSettings(trigger_code=71) if initially_enabled else None
    )
    document.apply_condition_modifier_project(
        assign_modifier(document.project, definition, [condition_id])
    )
    modifier = document.project.condition_modifiers[0]
    before = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    assert dialog.masking_catch_checkbox.isChecked() == initially_enabled
    if initially_enabled:
        assert dialog.masking_catch_trigger_spin.value() == 71
    dialog.masking_catch_checkbox.setChecked(not initially_enabled)
    if not initially_enabled:
        dialog.masking_catch_trigger_spin.setValue(72)
    assert document.project.model_dump() == before
    dialog.accept()
    qtbot.waitUntil(lambda: dialog._active_task is None, timeout=10000)
    assert dialog.result() == QDialog.DialogCode.Accepted
    updated = document.project.condition_modifiers[0].masking
    assert updated.base_visuals == modifier.masking.base_visuals
    assert updated.target_visuals == modifier.masking.target_visuals
    if initially_enabled:
        assert updated.catch_trial is None
        assert "catch_trial" not in updated.model_dump()
    else:
        assert updated.catch_trial.trigger_code == 72
        assert document.project.schema_version == "1.8.0"
    reopened = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(reopened)
    assert reopened.masking_catch_checkbox.isChecked() == (not initially_enabled)
    assert reopened.masking_catch_trigger_spin.isEnabled() == (not initially_enabled)
    if not initially_enabled:
        assert reopened.masking_catch_trigger_spin.value() == 72
    reopened.reject()


def test_masking_catch_copy_keeps_other_condition_and_cancel_unchanged(
    qtbot, tmp_path: Path,
) -> None:
    document, condition_id = _document(tmp_path)
    other_id = document.create_condition(name="Same variant with another SOA")
    definition = create_masking_modifier()
    definition.modifier.masking.catch_trial = MaskingCatchTrialSettings(trigger_code=10)
    document.apply_condition_modifier_project(
        assign_modifier(document.project, definition, [condition_id, other_id])
    )
    before = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    original_id = dialog._selected_id
    dialog._copy_for_condition()
    qtbot.waitUntil(lambda: dialog._active_task is None, timeout=10000)
    assert dialog._selected_id != original_id
    assert dialog.masking_catch_checkbox.isChecked()
    assert dialog.masking_catch_trigger_spin.value() == 10
    dialog.masking_catch_trigger_spin.setValue(73)
    assert dialog._save_fields()
    assert dialog._definitions[dialog._selected_id].modifier.masking.catch_trial.trigger_code == 73
    assert dialog._definitions[original_id].modifier.masking.catch_trial.trigger_code == 10
    assert dialog._scopes[original_id] == [other_id]
    assert document.project.model_dump() == before
    dialog.reject()
    assert document.project.model_dump() == before


def test_catch_tab_is_hidden_for_other_modifier_kinds(qtbot, tmp_path: Path) -> None:
    document, condition_id = _document(tmp_path)
    document.apply_condition_modifier_project(
        assign_modifier(
            document.project, create_backward_counting_modifier(), [condition_id], replace=True,
        )
    )
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    assert not dialog.tabs.isTabVisible(dialog.masking_catch_tab_index)
    dialog.reject()


@pytest.mark.parametrize("variant", ["color", "faces", "number"])
@pytest.mark.parametrize("size", [(940, 660), (1020, 700)])
def test_native_source_roles_fit_and_preserve_exact_fields(
    qtbot, tmp_path: Path, variant, size,
) -> None:
    definition = create_masking_modifier(variant=variant)
    settings = definition.modifier.masking
    original = settings.model_dump()
    dialog = MaskingSourceDialog(settings, project_root=tmp_path, task_id="masking-before")
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    for role in range(5):
        dialog.role_combo.setCurrentIndex(role)
        for tab in range(3):
            dialog.tabs.setCurrentIndex(tab)
            _fit(dialog)
            assert (dialog.width(), dialog.height()) == size
    dialog.accept()
    assert dialog.settings.model_dump() == original
    assert settings.model_dump() == original


def test_native_palette_edit_retains_rgb_precision_and_matching_circle_units(
    qtbot, tmp_path: Path,
) -> None:
    settings = create_masking_modifier().modifier.masking
    dialog = MaskingSourceDialog(settings, project_root=tmp_path, task_id="masking-before")
    qtbot.addWidget(dialog)
    dialog.role_combo.setCurrentIndex(1)
    assert dialog.rgb_spins[0].value() == 0.97
    dialog.rgb_spins[0].setValue(0.971234567)
    dialog.accept()
    result = dialog.settings
    assert result.target_visuals[0].rgb == (0.971234567, 0.36, 0.37)
    assert result.target_visuals[0].edges is None
    assert result.base_visuals[0].units == "deg"
    assert result.target_visuals[0].units == "deg"
    assert result.mask_visuals[0].units == "deg"
    assert settings.target_visuals[0].rgb[0] == 0.97


def test_face_image_intake_is_staged_and_answer_is_explicit(
    qtbot, tmp_path: Path, monkeypatch,
) -> None:
    source = tmp_path / "face.png"
    Image.new("RGB", (25, 25), "white").save(source)
    settings = create_masking_modifier(variant="faces").modifier.masking
    dialog = MaskingSourceDialog(
        settings, project_root=tmp_path, task_id="masking-before", answers={"happy": "Happy"},
    )
    qtbot.addWidget(dialog)
    dialog.role_combo.setCurrentIndex(1)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_args: ([str(source)], ""))
    dialog._import_images()
    assert not (tmp_path / "stimuli").exists()
    assert dialog.answer_combo.currentData() == ""
    dialog.answer_combo.setCurrentIndex(dialog.answer_combo.findData("happy"))
    dialog.accept()
    target = dialog.settings.target_visuals[0]
    assert target.image_path.startswith("stimuli/task-assets/masking-before/")
    assert dialog.asset_sources[target.image_path] == source
    assert dialog.settings.target_answers[target.visual_id] == "happy"
    assert not settings.target_visuals
    assert not (tmp_path / "stimuli").exists()


def test_source_file_picker_cancel_and_dialog_cancel_leave_inputs_untouched(
    qtbot, tmp_path: Path, monkeypatch,
) -> None:
    settings = create_masking_modifier(variant="number").modifier.masking
    before = settings.model_dump()
    dialog = MaskingSourceDialog(settings, project_root=tmp_path, task_id="masking-before")
    qtbot.addWidget(dialog)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_args: ([], ""))
    dialog._import_images()
    dialog.text_edit.setText("Z")
    dialog.reject()
    assert settings.model_dump() == before
    assert not dialog.asset_sources
    assert not (tmp_path / "stimuli").exists()


def test_source_timing_action_is_explicit_and_remains_staged(
    qtbot, tmp_path: Path, monkeypatch,
) -> None:
    document, condition_id = _document(tmp_path)
    before = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.No)
    dialog._apply_masking_defaults()
    assert dialog._project.settings.protocol.base_hz == 6
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    dialog._apply_masking_defaults()
    assert dialog._project.settings.protocol.base_hz == 5
    assert dialog._project.conditions[0].oddball_cycle_repeats_per_sequence == 40
    assert document.project.model_dump() == before
    dialog.reject()
    assert document.project.model_dump() == before


def test_changed_target_rgb_updates_only_matching_answer_fill(
    qtbot, tmp_path: Path, monkeypatch,
) -> None:
    document, condition_id = _document(tmp_path)
    original_project = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    definition = dialog._definitions[dialog._selected_id]
    identity = next(step for task in definition.task_modules for step in task.steps
                    if step.step_id == "masking-identification")
    identity.items.append(identity.items[1].model_copy(update={"item_id": "independent-swatch"}))
    original_choices = [item.model_dump() for item in identity.items]

    class EditedSources:
        def __init__(self, settings, **_kwargs):
            self.settings = settings.model_copy(deep=True)
            self.settings.target_visuals[0].rgb = (0.11, 0.22, 0.33)
            self.asset_sources = {}

        def exec(self):
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(condition_modifier_dialog, "MaskingSourceDialog", EditedSources)
    dialog._edit_masking_sources()
    updated = dialog._definitions[dialog._selected_id]
    identity = next(step for task in updated.task_modules for step in task.steps
                    if step.step_id == "masking-identification")
    assert identity.items[0].color_rgb == (0.11, 0.22, 0.33)
    expected_first = {**original_choices[0], "color_rgb": (0.11, 0.22, 0.33)}
    assert identity.items[0].model_dump() == expected_first
    assert [item.model_dump() for item in identity.items[1:]] == original_choices[1:]
    dialog.reject()
    assert document.project.model_dump() == original_project


def test_masking_color_appearance_applies_without_changing_task_content(
    qtbot, tmp_path: Path, monkeypatch,
) -> None:
    from fpvs_studio.gui.screen_designer import ScreenDesignerDialog

    document, condition_id = _document(tmp_path)
    original = [task.model_dump() for task in document.project.task_modules]
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.tabs.setCurrentIndex(1)

    def style_target(designer: ScreenDesignerDialog) -> None:
        assert designer.window() is dialog and designer.isVisible()
        assert designer.edits.state.step.step_id == "masking-identification"
        assert len(designer.board.pictures) == 4
        designer.select("option-red")
        designer.inspector.style_fields["radius"].setValue(18)
        assert designer.apply.isEnabled(), designer.message.text()
        designer.apply.click()
        assert designer.result() == QDialog.DialogCode.Accepted, designer.message.text()

    def choose_target(tasks: ConditionTaskDialog) -> None:
        assert tasks.window() is dialog and tasks.isVisible()
        tasks.phase_tabs.setCurrentWidget(tasks.post_editor)
        selector = tasks.post_editor.module_editor.step_selector
        index = selector.findData("masking-identification")
        assert index >= 0
        selector.setCurrentIndex(index)
        assert tasks.appearance_button.isVisible() and tasks.appearance_button.isEnabled()
        tasks.appearance_button.click()
        assert not tasks.findChildren(ScreenDesignerDialog)
        assert tasks.apply_button.isEnabled(), tasks.validation_label.text()
        tasks.apply_button.click()
        assert tasks.result() == QDialog.DialogCode.Accepted, tasks.validation_label.text()

    def drive(editor: QDialog) -> int:
        def interact() -> None:
            try:
                if isinstance(editor, ScreenDesignerDialog):
                    style_target(editor)
                else:
                    assert isinstance(editor, ConditionTaskDialog)
                    choose_target(editor)
            finally:
                # Exit the nested modal loop even if an assertion fails.
                if editor.isVisible():
                    editor.reject()

        QTimer.singleShot(0, interact)
        return WorkspaceDialog.exec(editor)

    monkeypatch.setattr(ScreenDesignerDialog, "exec", drive)
    monkeypatch.setattr(ConditionTaskDialog, "exec", drive)
    assert dialog.screens_button.isVisible() and dialog.screens_button.isEnabled()
    dialog.screens_button.click()
    assert [task.model_dump() for task in document.project.task_modules] == original
    dialog.apply_button.click()
    qtbot.waitUntil(lambda: dialog._active_task is None, timeout=10000)
    assert dialog.result() == QDialog.DialogCode.Accepted

    document.save()
    restored = ProjectDocument.open_existing(document.project_root)
    modules = restored.project.task_modules
    target = next(step for task in modules for step in task.steps
                  if step.step_id == "masking-identification")
    assert target.screen_designs["step"].elements["option-red"].style.radius == 18
    assert target.randomize_positions and not target.randomize_options
    assert {item.item_id: item.color_rgb for item in target.items} == MASKING_COLORS
    assert [(item.x, item.y, item.width, item.height) for item in target.items] == [
        (-5, 5, 5, 5), (5, 5, 5, 5), (-5, -5, 5, 5), (5, -5, 5, 5),
    ]
    after = [task.model_dump() for task in modules]
    for task in after:
        for step in task["steps"]:
            if step["step_id"] == "masking-identification":
                step.pop("screen_designs")
    assert after == original


def test_masking_screen_editor_preserves_first_and_last_group_bindings(
    qtbot, tmp_path: Path, monkeypatch,
) -> None:
    document, condition_id = _document(tmp_path)
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    inspected = []

    def inspect_screens(editor):
        condition = editor._document.get_condition(condition_id)
        inspected.append(condition)
        assert condition.pre_task_bindings[0].occurrence.value == "first_stream_group_entry"
        assert [binding.occurrence.value for binding in condition.post_task_bindings] == [
            "every_entry", "last_stream_group_entry",
        ]
        assert editor.pre_editor.modules()[0].occurrence == "first_stream_group_entry"
        assert editor.post_editor.modules()[-1].occurrence == "last_stream_group_entry"
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(ConditionTaskDialog, "exec", inspect_screens)
    dialog._edit_modifier_screens()
    assert len(inspected) == 1
    dialog.reject()


def test_library_exposes_all_three_reusable_masking_variants(qtbot) -> None:
    dialog = ModifierLibraryDialog([], library_path=None)
    qtbot.addWidget(dialog)
    keys = [dialog.built_in_list.item(index).data(256)
            for index in range(dialog.built_in_list.count())]
    assert {"masking-color", "masking-faces", "masking-number"}.issubset(keys)
    dialog.show()
    for index in range(2, 5):
        dialog.built_in_list.setCurrentRow(index)
        assert "SOA" in dialog.details.text()
        _fit(dialog)


def test_conditions_page_does_not_require_ordinary_sources_for_masking(
    qtbot, tmp_path: Path,
) -> None:
    document, _condition_id = _document(tmp_path)
    document.project.stimulus_sets.clear()
    page = ConditionsPage(document)
    qtbot.addWidget(page)
    assert "Masking" in (
        page.base_source_value.toolTip() + page.base_source_value.text()
    )
    assert not page.base_import_button.isEnabled()


def test_setup_opens_masking_at_stream_and_builds_linked_controls_on_selection(qtbot, tmp_path):
    document, condition_id = _document(tmp_path)
    document.save()
    dialog = ConditionModifierDialog(document, condition_id=condition_id, start_on_stream=True)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    assert dialog._page.key == STREAM
    assert dialog.tabs.count() == 1 and dialog.desk.board is None
    assert "Activity settings" in dialog.scope_label.toolTip()
    assert not dialog.desk.instructions_button.isVisible()
    for _ in range(2):
        dialog.modifier_list.setCurrentRow(1)
        assert dialog.tabs.count() == 5 and dialog.desk.board.isVisible()
        assert dialog.tabs.isTabVisible(dialog.masking_catch_tab_index)
        dialog.tabs.setCurrentIndex(1)
        assert dialog.settings_stack.currentIndex() == 2
        dialog.modifier_list.setCurrentRow(3)
        assert dialog._page.key == STREAM and dialog.desk.return_button.isVisible()
    dialog.desk.return_button.click()
    qtbot.waitUntil(lambda: not dialog.isVisible())
    assert not document.dirty


def test_masking_controls_keep_precision_with_compact_locale_values(qtbot, tmp_path):
    document, condition_id = _document(tmp_path)
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    spin = dialog.masking_background_spins[0]
    assert spin.decimals() == 9
    for language, expected in (("en_US", "-0.125"), ("de_DE", "-0,125")):
        spin.setLocale(QLocale(language))
        spin.setValue(-0.125)
        assert spin.cleanText() == expected
        spin.setValue(0.123456789)
        assert spin.valueFromText(spin.text()) == 0.123456789
        spin.setValue(0.0)
        assert spin.cleanText() == "0"


def test_masking_sequence_selects_the_identification_step_in_context(
    qtbot, tmp_path: Path, monkeypatch,
) -> None:
    document, condition_id = _document(tmp_path)
    original = document.project.model_dump_json()
    dialog = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(dialog)
    dialog.show()
    rows = [
        dialog.modifier_list.item(index) for index in range(dialog.modifier_list.count())
        if dialog.modifier_list.item(index).data(PAGE) is not None
    ]
    assert [row.data(PAGE).title for row in rows] == [
        "Instructions", "Start fixation", "Stimulus stream", "Visibility rating",
        "Target identification", "Frequency rating", "Break", "Break fixation", "Completion",
    ]
    assert rows[0].data(PAGE).timing == "Start of each group"
    assert rows[-1].data(PAGE).timing == "End of each group"
    dialog.modifier_list.setCurrentItem(rows[4])
    assert len(dialog.desk.board.pictures) == 4
    assert dialog.try_button.isEnabled()
    assert dialog.edit_questions_button.isEnabled()
    assert "Random positions" in dialog.rule_label.text()
    assert "Selection advances" in dialog.rule_label.text()
    assert "is preview only" in dialog.rule_label.text()
    _fit(dialog)
    dialog.try_button.click()
    preview = dialog.desk._view
    assert preview is not None, dialog.status.toolTip()
    try:
        qtbot.waitUntil(preview.isExposed)
        QTest.keyClick(preview, Qt.Key.Key_Escape)
        qtbot.waitUntil(lambda: dialog.desk._view is None)
    finally:
        dialog.desk.close_view()
    assert document.project.model_dump_json() == original
    inspected = []

    def check_screen(editor: ConditionTaskDialog) -> int:
        assert editor.phase_tabs.currentWidget() is editor.post_editor
        inspected.append(editor.post_editor.module_editor.step_selector.currentData())
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(ConditionTaskDialog, "exec", check_screen)
    dialog.edit_questions_button.click()
    assert inspected == ["masking-identification"]
    dialog.reject()
    assert document.project.model_dump_json() == original


def test_direct_layout_and_task_editors_share_one_surface_and_cancel(
    qtbot, tmp_path: Path, monkeypatch,
) -> None:
    from fpvs_studio.gui.screen_designer import ScreenDesignerDialog

    document, condition_id = _document(tmp_path)
    project = document.project.model_copy(deep=True)
    binding = project.conditions[0].pre_task_bindings[0]
    binding.replaces_condition_start_gate = False
    binding.occurrence = TaskOccurrence.FIRST_OCCURRENCE
    document.apply_condition_modifier_project(project)
    original = document.project.model_dump_json()
    workspace = ConditionModifierDialog(document, condition_id=condition_id)
    qtbot.addWidget(workspace)
    workspace.resize(1100, 720)
    workspace.show()
    items = workspace.modifier_list
    target = next(
        items.item(i) for i in range(items.count())
        if items.item(i).text() == "Target identification"
    )
    items.setCurrentItem(target)
    visited = []

    def exercise(editor):
        def check() -> None:
            try:
                assert editor.window() is workspace and editor.isVisible()
                assert not workspace.modifier_list.isVisible()
                if isinstance(editor, ConditionTaskDialog):
                    visited.append(editor.post_editor.module_editor.step_selector.currentData())
                else:
                    visited.append(editor.edits.state.step.step_id)
                    editor.select("option-green")
                    editor.inspector.style_fields["radius"].setValue(17)
                    if len(visited) == 3:
                        editor.apply.click()
                        return
                qtbot.keyClick(editor, Qt.Key.Key_Escape)
            finally:
                if editor.isVisible():
                    editor.reject()

        QTimer.singleShot(0, check)
        return WorkspaceDialog.exec(editor)

    monkeypatch.setattr(ScreenDesignerDialog, "exec", exercise)
    monkeypatch.setattr(ConditionTaskDialog, "exec", exercise)
    for button in (workspace.edit_questions_button, workspace.design_button):
        button.click()
        assert workspace.modifier_list.isVisible()
        assert workspace._page.title == "Target identification"
        assert workspace._build_project().model_dump_json() == original
    workspace.design_button.click()
    assert visited == ["masking-identification"] * 3
    styled = workspace._page.step.screen_designs["step"]
    assert styled.elements["option-green"].style.radius == 17
    assert workspace._build_project().conditions == project.conditions
    assert document.project.model_dump_json() == original
    workspace.reject()
    assert document.project.model_dump_json() == original


@pytest.mark.parametrize("variant", ["color", "faces", "number"])
def test_specialized_masking_uses_the_same_unapplied_activity_draft(
    qtbot, tmp_path, monkeypatch, variant,
):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Choose Masking")
    step = ConditionSetupStep(document)
    qtbot.addWidget(step)
    assert not step.masking_menu.menuAction().isEnabled()
    condition_id = document.create_condition(name="Ordinary")
    step.refresh()
    assert step.masking_menu.menuAction().isEnabled()
    assert not step.edit_masking_action.isVisible()
    original = document.project.model_dump_json()
    inspected = []

    def inspect(dialog):
        assert dialog._condition_id == condition_id
        assert dialog.tabs.currentIndex() == 1
        assert dialog.settings_stack.currentIndex() == 2
        definition = dialog._definitions[dialog._selected_id]
        inspected.append(definition.modifier.masking.variant)
        assert dialog._scopes[dialog._selected_id] == [condition_id]
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(ConditionModifierDialog, "exec", inspect)
    action, = [a for a in step.masking_menu.actions() if a.text() == variant.title()]
    action.trigger()
    assert inspected == [variant]
    assert document.project.model_dump_json() == original


@pytest.mark.parametrize("selected", ["color-1", "faces-2", "number-3", "number-catch"])
def test_specialized_masking_inspection_preserves_whole_plan_and_existing_route(
    qtbot, tmp_path, monkeypatch, selected,
):
    from tests.unit.test_masking_catch_conditions import explicit_catch_project
    from tests.unit.test_masking_event_markers import enable_markers

    from fpvs_studio.core.compiler import compile_session_plan

    document = ProjectDocument(
        project_root=tmp_path, project=enable_markers(explicit_catch_project()),
    )
    step = ConditionSetupStep(document)
    qtbot.addWidget(step)
    step.show()
    assert step.select_review_condition(selected)
    assert step.edit_masking_action.isVisible()
    assert not step.masking_menu.menuAction().isVisible()

    def plan():
        return compile_session_plan(
            document.project, project_root=tmp_path, refresh_hz=60,
            random_seed=412, session_id="same-masking-study",
        ).model_dump_json()

    baseline = plan()
    project = document.project.model_dump_json()
    opened = []

    def inspect(dialog):
        assert dialog._condition_id == selected
        if not opened:
            assert dialog._page.key == STREAM
            dialog.reject()
        else:
            assert dialog.tabs.currentIndex() == 1
            assert len(dialog._definitions) == len(document.project.condition_modifiers)
            assert selected in dialog._scopes[dialog._selected_id]
            assert dialog.masking_event_triggers_checkbox.isChecked()
            dialog.accept()
            qtbot.waitUntil(lambda: dialog._active_task is None, timeout=10000)
            assert dialog.result() == QDialog.DialogCode.Accepted
        opened.append(selected)
        return dialog.result()

    monkeypatch.setattr(ConditionModifierDialog, "exec", inspect)
    step.task_button.click()
    step.edit_masking_action.trigger()
    assert opened == [selected, selected]
    assert not document.dirty
    assert document.project.model_dump_json() == project
    assert plan() == baseline


def test_specialized_masking_does_not_replace_an_existing_activity(qtbot, tmp_path, monkeypatch):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Counting")
    key = document.create_condition(name="Counting")
    document.apply_condition_modifier_project(
        assign_modifier(document.project, create_backward_counting_modifier(), [key])
    )
    step = ConditionSetupStep(document)
    qtbot.addWidget(step)
    assert not step.masking_menu.menuAction().isEnabled()
    monkeypatch.setattr(
        ConditionModifierDialog, "exec", lambda _: pytest.fail("Must keep the existing activity"),
    )
    step.masking_menu.actions()[0].trigger()
    assert len(document.project.condition_modifiers) == 1
    assert document.project.condition_modifiers[0].masking is None
    free = document.create_condition(name="Free")
    step.refresh()
    assert step.select_review_condition(free)
    assert step.masking_menu.menuAction().isEnabled()
    assert step.masking_menu.title() == "Masking"
