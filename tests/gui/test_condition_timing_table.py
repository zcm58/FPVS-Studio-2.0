"""Registered timing drafts, confirmation and compact Timing checks."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QVBoxLayout, QWidget
from tests.gui.helpers import assert_visible_children_within_parent, record_setup_validation_dialogs

from fpvs_studio.core.condition_timing import resolve_condition_stream_timing
from fpvs_studio.core.enums import DutyCycleMode, StimulusModality
from fpvs_studio.core.paths import project_json_path
from fpvs_studio.core.serialization import save_project_file
from fpvs_studio.core.session_ordering import effective_condition_presentation_count
from fpvs_studio.core.special_conditions import ExplicitDetection
from fpvs_studio.gui.components import apply_studio_theme
from fpvs_studio.gui.condition_timing_table import FREQUENCY_OVERRIDE_WARNING, ConditionTimingTable
from fpvs_studio.gui.document import DocumentError, ProjectDocument
from fpvs_studio.gui.experiment_designer_dialog import ExperimentDesignerWidget
from fpvs_studio.gui.setup_wizard_page import SetupWizardPage


def _document(tmp_path):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Condition frequencies")
    document.update_display_settings(preferred_refresh_hz=60)
    first = document.create_condition(name="Image presentation")
    second = document.create_condition(name="Word presentation")
    document.set_condition_stimulus_modality(second, modality=StimulusModality.WORD)
    document.update_condition_words(second, role="base", words=["house", "tree"])
    document.update_condition_words(second, role="oddball", words=["fear", "anger"])
    for condition_id in (first, second):
        document.update_condition(
            condition_id, sequence_count=1, oddball_cycle_repeats_per_sequence=12,
        )
    return document, first, second


def test_timing_compact_display_preserves_frequency_and_duration_precision(qtbot, tmp_path):
    document, first, _ = _document(tmp_path)
    before = document.project.model_dump()
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)
    editor.resize(870, 480)
    editor.show()
    QApplication.processEvents()

    frequency = editor.frequency_spins[first]
    assert frequency.isHidden()
    assert editor.duration_labels[first].text() == "10 s"
    editor.custom_frequency_checks[first].click()
    assert frequency.isVisible()
    assert frequency.cleanText() == "6"
    frequency.setValue(5.1234)
    assert frequency.decimals() == 4
    assert frequency.valueFromText(frequency.text()) == frequency.value()
    assert editor.duration_labels[first].text() == "12 s"
    assert editor.has_pending_edits()
    assert document.project.model_dump() == before
    editor.discard_pending_edits()
    assert not editor.has_pending_edits()
    assert document.project.model_dump() == before


def test_guided_timing_refreshes_on_entry_and_preserves_hidden_drafts(
    qtbot, monkeypatch, tmp_path,
):
    document, first, second = _document(tmp_path)
    messages = record_setup_validation_dialogs(monkeypatch)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.resize(1120, 820)
    wizard.show()
    wizard.open_wizard(step_key="conditions", allow_step_jumps=True)
    timing = wizard.condition_timing_table
    assert timing.table.rowCount() == 0

    calls = []
    refresh = timing.refresh

    def record_refresh():
        calls.append(timing.isVisible())
        refresh()

    monkeypatch.setattr(timing, "refresh", record_refresh)
    document.update_condition(first, name="Renamed image presentation")
    document.update_condition(second, name="Renamed word presentation")
    QApplication.processEvents()
    assert calls == []

    wizard.open_wizard(step_key="timing")
    QApplication.processEvents()
    assert calls == [True]
    assert [timing.table.item(row, 0).text() for row in range(timing.table.rowCount())] == [
        condition.name for condition in document.ordered_conditions()
    ]
    timing.presentation_count_spins[first].setValue(3)
    wizard._go_next()
    assert messages == []
    assert wizard.step_stack.currentWidget() is wizard.session_step_surface
    document.update_display_settings(preferred_refresh_hz=120)
    QApplication.processEvents()
    assert calls == [True]
    assert timing.pending_presentation_counts() == {first: 3}

    wizard._go_back()
    QApplication.processEvents()
    assert calls == [True, True]
    assert timing.presentation_count_spins[first].value() == 3
    assert timing.apply_pending_edits()
    condition = document.get_condition(first)
    assert effective_condition_presentation_count(document.project, condition) == 3


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
@pytest.mark.parametrize("initial_refresh", [None, 60.0, 75.0])
def test_display_rate_resolves_legacy_durations_and_preserves_timing_drafts(
    qtbot, monkeypatch, tmp_path, qapp, background, initial_refresh,
):
    previous_palette = qapp.palette()
    palette = QPalette(previous_palette)
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    qapp.setPalette(palette)
    try:
        document, first, _second = _document(tmp_path)
        document.update_display_settings(preferred_refresh_hz=initial_refresh)
        wizard = SetupWizardPage(document)
        qtbot.addWidget(wizard)
        wizard.resize(1120, 820)
        wizard.show()
        wizard.open_wizard(step_key="timing", allow_step_jumps=True)
        QApplication.processEvents()
        table = wizard.condition_timing_table
        display = wizard.runtime_settings_editor
        combo = display.refresh_hz_combo
        assert not combo.isVisible()
        assert combo.currentData() == initial_refresh
        assert document.project.settings.display.preferred_refresh_hz == initial_refresh
        assert not display.isVisible()
        if initial_refresh is None:
            assert combo.currentIndex() == -1
            assert display.refresh_hz_combo.currentIndex() == -1
            assert display.refresh_hz_combo.placeholderText() == "60 Hz (default)"
            assert display.current_refresh_hz() == 60.0
            assert not table.duration_labels[first].isEnabled()
            assert table.total_stimulation_labels[first].text() == "Unresolved"
        elif initial_refresh == 75.0:
            assert "not approved" in combo.currentText()

        if initial_refresh is None:
            assert wizard.timing_display_notice.isVisible()
            table.shared_frequency_spin.setValue(5.0)
            assert not table.apply_pending_edits()
            assert table.error_label.isVisible()
            wizard.timing_display_button.click()
            assert wizard.setup_wizard_next_button.text() == "Back to Timing"
        else:
            wizard._go_back()
            assert wizard.step_stack.currentWidget() is wizard.image_size_step_surface
            wizard._go_back()
        assert wizard.step_stack.currentWidget() is wizard.display_step_surface
        assert combo.isVisible()
        assert display.detect_refresh_button.isVisible()
        combo.setCurrentIndex(combo.findData(60.0))
        wizard._go_next()
        if initial_refresh is not None:
            assert wizard.step_stack.currentWidget() is wizard.image_size_step_surface
            wizard._go_next()
        assert wizard.step_stack.currentWidget() is wizard.experiment_step_surface
        QApplication.processEvents()
        assert not wizard.timing_display_notice.isVisible()
        assert not table.error_label.isVisible()
        assert document.project.settings.display.preferred_refresh_hz == 60.0
        assert display.refresh_hz_combo.currentData() == 60.0
        assert table.duration_labels[first].isEnabled()
        assert table.total_stimulation_labels[first].text() != "Unresolved"
        table.presentation_count_spins[first].setValue(3)
        table.shared_frequency_spin.setValue(5.0)
        display._refresh_measurement_error = "Previous check failed"
        combo.setCurrentIndex(combo.findData(120.0))
        QApplication.processEvents()
        assert document.project.settings.display.preferred_refresh_hz == 120.0
        assert table.has_pending_edits()
        assert table.presentation_count_spins[first].value() == 3
        assert table.shared_frequency_spin.value() == 5.0
        assert display._refresh_measurement_error is None
        assert_visible_children_within_parent(wizard.experiment_step_surface)
        assert combo.width() >= combo.fontMetrics().horizontalAdvance(combo.currentText()) + 32
        for label in wizard.experiment_step_surface.findChildren(QLabel):
            if label.isVisible() and label.text() and not label.wordWrap():
                assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())

        wizard._go_back()
        assert wizard.step_stack.currentWidget() is wizard.image_size_step_surface
        wizard._go_back()
        assert wizard.step_stack.currentWidget() is wizard.display_step_surface
        assert display.refresh_hz_combo.currentData() == 120.0
        display.refresh_hz_combo.setCurrentIndex(display.refresh_hz_combo.findData(240.0))
        wizard._go_next()
        assert wizard.step_stack.currentWidget() is wizard.image_size_step_surface
        wizard._go_next()
        assert wizard.step_stack.currentWidget() is wizard.experiment_step_surface
        QApplication.processEvents()
        assert combo.currentData() == 240.0
        assert table.has_pending_edits()
        assert table.presentation_count_spins[first].value() == 3
        assert table.shared_frequency_spin.value() == 5.0
        assert not display.refresh_is_verified()
        document.save()
        reopened = ProjectDocument.open_existing(document.project_root)
        assert reopened.project.settings.display.preferred_refresh_hz == 240.0

        errors = []
        monkeypatch.setattr(
            "fpvs_studio.gui.runtime_settings_page._show_error_dialog",
            lambda _parent, title, error: errors.append((title, str(error))),
        )

        def fail_save(**_updates):
            raise DocumentError("The display setting could not be saved.")

        monkeypatch.setattr(document, "update_display_settings", fail_save)
        combo.setCurrentIndex(combo.findData(144.0))
        QApplication.processEvents()
        assert errors == [("Refresh Setting Error", "The display setting could not be saved.")]
        assert combo.currentData() == display.refresh_hz_combo.currentData() == 240.0
        assert document.project.settings.display.preferred_refresh_hz == 240.0
        assert table.has_pending_edits()
    finally:
        qapp.setPalette(previous_palette)


@pytest.mark.parametrize("answer", [QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No])
@pytest.mark.parametrize("condition_index", [0, 1])
def test_frequency_override_requires_exact_warning_and_preserves_other_conditions(
    qtbot, monkeypatch, tmp_path, answer, condition_index,
):
    document, first, second = _document(tmp_path)
    target = (first, second)[condition_index]
    original = document.project.model_copy(deep=True)
    prompts = []

    def confirm(*args):
        prompts.append(args)
        return answer

    monkeypatch.setattr(QMessageBox, "question", confirm)
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)
    editor.resize(880, 240)
    editor.show()
    editor.custom_frequency_checks[target].click()
    editor.frequency_spins[target].setValue(4)
    assert document.project == original
    assert editor.apply_pending_edits() == (answer == QMessageBox.StandardButton.Yes)
    assert prompts[0][2] == FREQUENCY_OVERRIDE_WARNING
    assert prompts[0][3] == QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
    assert prompts[0][4] == QMessageBox.StandardButton.No
    if answer == QMessageBox.StandardButton.Yes:
        changed = document.get_condition(target)
        assert changed.base_hz == 4
        assert changed.oddball_cycle_repeats_per_sequence == 12
        assert editor.duration_labels[target].text() == "15 s"
        assert editor.custom_frequency_checks[target].isChecked()
        other = second if target == first else first
        assert document.get_condition(other) == next(
            item for item in original.conditions if item.condition_id == other
        )
    else:
        assert document.project == original
        assert not editor.custom_frequency_checks[target].isChecked()
        assert editor.frequency_spins[target].isHidden()
        assert not editor.has_pending_edits()


def test_shared_frequency_preserves_custom_values_and_reset_restores_inheritance(
    qtbot, monkeypatch, tmp_path,
):
    document, first, second = _document(tmp_path)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)
    editor.custom_frequency_checks[first].click()
    editor.frequency_spins[first].setValue(4)
    assert editor.apply_pending_edits()
    editor.shared_frequency_spin.setValue(3)
    assert editor.apply_pending_edits()
    assert document.project.settings.protocol.base_hz == 3
    assert document.get_condition(first).base_hz == 4
    assert document.get_condition(first).oddball_cycle_repeats_per_sequence == 12
    assert document.get_condition(second).base_hz is None
    assert document.get_condition(second).oddball_cycle_repeats_per_sequence == 12
    editor.custom_frequency_checks[first].click()
    assert editor.apply_pending_edits()
    assert document.get_condition(first).base_hz is None
    assert document.get_condition(first).oddball_cycle_repeats_per_sequence == 12
    assert editor.frequency_spins[first].isHidden()


def test_custom_toggle_can_pin_the_default_without_a_rate_change_warning(
    qtbot, monkeypatch, tmp_path,
):
    document, first, second = _document(tmp_path)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: pytest.fail("Rate did not change"))
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)

    editor.custom_frequency_checks[first].click()
    assert editor.frequency_spins[first].value() == 6
    assert editor.apply_pending_edits()
    assert document.get_condition(first).base_hz == 6
    editor.shared_frequency_spin.setValue(3)
    assert editor.apply_pending_edits()
    assert editor.frequency_spins[first].value() == 6
    assert editor.frequency_spins[second].isHidden()
    assert editor.duration_labels[first].text() == "10 s"
    assert editor.duration_labels[second].text() == "20 s"

    editor.custom_frequency_checks[first].click()
    editor.custom_frequency_checks[first].click()
    assert not editor.has_pending_edits()
    assert editor.frequency_spins[first].value() == 6


def test_invalid_frequency_draft_has_no_partial_edits_and_can_be_discarded(
    qtbot, monkeypatch, tmp_path,
):
    document, first, _second = _document(tmp_path)
    original = document.project.model_copy(deep=True)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: pytest.fail("Draft is invalid"))
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)
    editor.shared_frequency_spin.setValue(120)
    editor.frequency_spins[first].setValue(3)
    assert not editor.apply_pending_edits()
    assert document.project == original
    assert editor.error_label.text()
    editor.discard_button.click()
    assert not editor.has_pending_edits()
    assert editor.shared_frequency_spin.value() == 6
    assert editor.frequency_spins[first].value() == 6


def test_frequency_change_requires_an_explicit_display_rate(qtbot, tmp_path):
    document, first, _second = _document(tmp_path)
    document.update_display_settings(preferred_refresh_hz=None)
    original = document.project.model_copy(deep=True)
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)
    assert not editor.duration_labels[first].isEnabled()
    assert editor.duration_labels[first].text() == "—"
    editor.shared_frequency_spin.setValue(4)
    assert not editor.apply_pending_edits()
    assert "Select a monitor refresh rate" in editor.error_label.text()
    assert document.project == original
    document.update_display_settings(preferred_refresh_hz=60)
    assert editor.duration_labels[first].isEnabled()
    assert editor.duration_labels[first].text() == "15 s"
    assert document.get_condition(first).stream_duration_seconds is None


def test_image_and_word_durations_apply_together_without_changing_exposure_targets(qtbot, tmp_path):
    document, first, second = _document(tmp_path)
    exposure_target = document.project.settings.condition_defaults.target_repeats_per_image
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)
    assert editor.apply_button.text() == "Apply timing"
    editor.cycle_spins[first].setValue(24)
    editor.cycle_spins[second].setValue(36)
    assert document.get_condition(first).stream_duration_seconds is None
    assert editor.apply_pending_edits()
    assert document.get_condition(first).stream_duration_seconds is None
    assert document.get_condition(second).stream_duration_seconds is None
    for condition_id, expected in ((first, 20), (second, 30)):
        timing = resolve_condition_stream_timing(
            document.project, document.get_condition(condition_id), 60,
        )
        assert timing.duration_seconds == expected
    assert document.project.settings.condition_defaults.target_repeats_per_image == exposure_target
    assert "Excludes lead-in" in editor.duration_labels[first].toolTip()


def test_cycles_replace_legacy_continuous_count_divisibility(qtbot, tmp_path):
    document, first, _second = _document(tmp_path)
    document.update_condition(first, sequence_count=2)
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)
    assert editor.duration_labels[first].text() == "20 s"
    editor.cycle_spins[first].setValue(21)
    assert editor.apply_pending_edits()
    timing = resolve_condition_stream_timing(document.project, document.get_condition(first), 60)
    assert timing.duration_seconds == 17.5
    assert timing.total_oddball_cycles == 21


def test_frequency_and_seconds_are_one_atomic_draft(qtbot, monkeypatch, tmp_path):
    document, first, second = _document(tmp_path)
    original = document.project.model_copy(deep=True)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)
    editor.frequency_spins[first].setValue(7)
    editor.cycle_spins[first].setValue(14)
    editor.frequency_spins[second].setValue(120)
    assert not editor.apply_pending_edits()
    assert document.project == original
    assert editor.frequency_spins[first].value() == 7
    assert editor.duration_labels[first].text() == "10.5 s"
    editor.custom_frequency_checks[second].click()
    assert editor.apply_pending_edits()
    assert document.get_condition(first).base_hz == 7
    assert document.get_condition(first).stream_duration_seconds is None
    assert document.get_condition(second) == original.conditions[1]


def test_fractional_display_uses_whole_frames_for_read_only_seconds(qtbot, tmp_path):
    document, first, _ = _document(tmp_path)
    document.update_display_settings(preferred_refresh_hz=59.94)
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)
    editor.cycle_spins[first].setValue(146)
    assert isinstance(editor.duration_labels[first], QLabel)
    assert float(editor.duration_labels[first].text().split()[0]) == pytest.approx(7300 / 59.94)
    assert editor.apply_pending_edits()
    timing = resolve_condition_stream_timing(document.project, document.get_condition(first), 59.94)
    assert timing.total_stimuli == 730
    assert timing.total_frames == 7300
    assert document.get_condition(first).stream_duration_seconds is None


def test_old_project_converts_on_open_and_normal_save_only(qtbot, tmp_path):
    from fpvs_studio.core.serialization import load_project_file, save_project_file

    document, first, second = _document(tmp_path)
    legacy = document.project.model_copy(deep=True)
    legacy.conditions[0].stream_duration_seconds = 20
    legacy.conditions[1].stream_duration_seconds = 30
    save_project_file(legacy, document.project_file_path)
    original = document.project_file_path.read_bytes()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert document.project_file_path.read_bytes() == original
    editor = ConditionTimingTable(reopened)
    qtbot.addWidget(editor)
    assert editor.cycle_spins[first].value() == 24
    assert editor.cycle_spins[second].value() == 36
    assert not editor.has_pending_edits()
    reopened.save()
    saved = load_project_file(document.project_file_path)
    assert [c.oddball_cycle_repeats_per_sequence for c in saved.conditions] == [24, 36]
    assert all(c.stream_duration_seconds is None for c in saved.conditions)


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
@pytest.mark.parametrize("state", [
    "shared", "custom", "invalid", "duration_invalid", "unresolved", "counts", "count_invalid",
])
def test_timing_frequency_table_fits_wizard_and_reports_mixed_review_rates(
    qtbot, monkeypatch, tmp_path, background, state,
):
    document, first, second = _document(tmp_path)
    document.update_condition(
        first, name="Semantic categories with low visual similarity and high emotional salience",
    )
    monkeypatch.setattr(ExperimentDesignerWidget, "_load_thumbnails", lambda _self: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    if state == "custom":
        document.update_condition_frequencies(overrides={first: 4})
    elif state == "counts":
        document.update_condition_timing(presentation_counts={first: 3, second: 2})
    elif state == "unresolved":
        document.update_display_settings(preferred_refresh_hz=None)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    palette = wizard.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    wizard.setPalette(palette)
    wizard.resize(1120, 820)
    wizard.show()
    wizard.open_wizard(step_key="experiment", allow_step_jumps=True)
    table = wizard.condition_timing_table
    if state == "invalid":
        table.shared_frequency_spin.setValue(120)
        assert not wizard.flush_pending_edits()
    elif state == "duration_invalid":
        table.cycle_spins[first].setValue(1)
        table.shared_frequency_spin.setValue(120)
        assert not wizard.flush_pending_edits()
        assert table.cycle_spins[first].value() == 1
    elif state == "count_invalid":
        table.presentation_count_spins[first].setValue(3)
        table.presentation_count_spins[second].setValue(1)
        assert not wizard.flush_pending_edits()
        assert table.error_label.isVisible()
    if state in {"invalid", "duration_invalid", "count_invalid"}:
        # Display choices can repair timing drafts; opening that step preserves them.
        wizard.open_wizard(step_key="display", allow_step_jumps=True)
        assert wizard.step_stack.currentWidget() is wizard.display_step_surface
        assert wizard.has_pending_edits()
        wizard._go_next()
        assert wizard.step_stack.currentWidget() is wizard.image_size_step_surface
        assert wizard.has_pending_edits()
        wizard._go_next()
        assert wizard.step_stack.currentWidget() is wizard.experiment_step_surface
        assert wizard.has_pending_edits()
    QApplication.processEvents()
    assert wizard.width() == 1120 and 640 <= wizard.height() <= 820
    assert table.width() == wizard.experiment_step_surface.width()
    assert table.isVisible()
    assert not wizard.runtime_settings_editor.base_hz_spin.isVisible()
    assert not wizard.runtime_settings_editor.isVisible()
    assert wizard.runtime_settings_editor.timing_controls.isVisible()
    assert_visible_children_within_parent(wizard.experiment_step_surface)
    for label in table.findChildren(QLabel):
        if label.isVisible() and label.text():
            if label.wordWrap():
                assert label.height() >= label.heightForWidth(label.width())
            else:
                assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
    assert table.table.item(0, 0).toolTip() == document.get_condition(first).name
    assert table.frequency_spins[second].isHidden()
    assert table.table.columnCount() == 6
    assert not wizard.session_structure_editor.block_count_spin.isVisible()
    assert table.table.horizontalScrollBar().maximum() == 0
    for column in range(table.table.columnCount()):
        text = table.table.horizontalHeaderItem(column).text()
        assert table.table.columnWidth(column) >= table.fontMetrics().horizontalAdvance(text) + 8
    for spin in table.presentation_count_spins.values():
        assert spin.minimum() == 1
        assert spin.isVisible()
        assert spin.width() >= spin.sizeHint().width()
    if state == "counts":
        assert table.presentation_count_spins[first].value() == 3
        assert table.total_stimulation_labels[first].text() == "30 s"
        assert wizard.session_structure_editor.presentation_total_label.text() == "5 total"
    if state == "unresolved":
        assert not table.duration_labels[first].isEnabled()
        assert all("Stimulation total:" not in line
                   for line in wizard._review_timing_estimate_lines())
    if state == "custom":
        review = " ".join(line for _name, _title, lines in wizard._review_checklist_sections()
                          for line in lines)
        assert "Stimulus frequency varies by condition" in review


def test_hidden_display_rate_control_cannot_round_a_saved_rate_during_cadence_edit(
    qtbot, monkeypatch, tmp_path,
):
    document, _first, _second = _document(tmp_path)
    document.update_protocol_settings(base_hz=6.123456)
    monkeypatch.setattr(ExperimentDesignerWidget, "_load_thumbnails", lambda _self: None)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.runtime_settings_editor.oddball_every_n_spin.setValue(5)
    assert document.project.settings.protocol.base_hz == 6.123456
    assert document.project.settings.protocol.oddball_every_n == 6
    assert not wizard.condition_timing_table.has_pending_edits()


def test_live_timing_preview_follows_condition_and_unsaved_edits(qtbot, tmp_path) -> None:
    document, first, second = _document(tmp_path)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.resize(1120, 820)
    wizard.show()
    wizard.open_wizard(step_key="experiment", allow_step_jumps=True)
    table = wizard.condition_timing_table
    preview = table.preview
    assert preview is not None
    before = document.project.model_dump()
    assert preview.condition_combo.currentData() == first
    assert preview.rates.text() == "6 Hz stimuli · 1.2 Hz oddballs"
    assert preview.onsets.text() == "Oddball onsets at 0.667 s and 1.5 s"
    assert [row[0].text() for row in preview.values] == ["48", "12", "10 s"]

    table.custom_frequency_checks[second].setChecked(True)
    table.frequency_spins[second].setValue(5)
    preview.condition_combo.setCurrentIndex(preview.condition_combo.findData(second))
    assert preview.rates.text() == "5 Hz stimuli · 1 Hz oddballs"
    assert preview.end_time.text() == "12 s"
    table.cycle_spins[second].setValue(1)
    table.presentation_count_spins[second].setValue(3)
    assert preview.onsets.text() == "Oddball onset at 0.8 s"
    assert [row[1].text() for row in preview.values] == ["12", "3", "3 s"]
    assert document.project.model_dump() == before

    cadence = wizard.runtime_settings_editor.oddball_every_n_spin
    cadence.setValue(5)
    assert document.project.settings.protocol.oddball_every_n == 6
    assert preview.condition_combo.currentData() == second
    assert [row[1].text() for row in preview.values] == ["15", "3", "3.6 s"]
    table.discard_pending_edits()
    assert preview.condition_combo.currentData() == second
    assert [row[0].text() for row in preview.values] == ["60", "12", "12 s"]
    table.shared_frequency_spin.setValue(5)
    assert preview.end_time.text() == "14.4 s"

    cadence.setValue(0)
    assert preview.onsets.text() == "Oddball onsets at 0 s and 0.2 s"
    assert preview.values[0][0].text() == "0"
    cadence.setValue(999)
    assert preview.onsets.text() == "Oddball onsets at 199.8 s and 399.8 s"
    assert preview.values[0][0].text() == "11,988"


def test_live_timing_preview_matches_compiled_frame_schedule(qtbot, tmp_path) -> None:
    document, first, second = _document(tmp_path)
    document.remove_condition(first)
    refresh = 59.94
    document.update_display_settings(preferred_refresh_hz=refresh)
    document.update_condition_timing(presentation_counts={second: 3})
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.show()
    wizard.open_wizard(step_key="experiment", allow_step_jumps=True)
    preview = wizard.condition_timing_table.preview
    assert preview is not None

    entries = document.compile_session(refresh_hz=refresh).ordered_entries()
    assert len(entries) == 3
    run = entries[0].run_spec
    oddballs = [event.on_start_frame for event in run.stimulus_sequence if event.role == "oddball"]
    bases = sum(event.role == "base" for event in run.stimulus_sequence)
    duration = run.display.total_frames / refresh
    assert preview.rates.text() == "5.994 Hz stimuli · 1.1988 Hz oddballs"
    assert preview.onsets.text() == "Oddball onsets at 0.667 s and 1.502 s"
    assert preview.onsets.toolTip() == (
        f"Oddball onsets at video frame {oddballs[0]} and {oddballs[1]}, counted from frame 0."
    )
    assert [row[0].text() for row in preview.values] == [
        str(bases), str(len(oddballs)), f"{duration:.8g} s",
    ]
    assert [row[1].text() for row in preview.values] == [
        str(3 * bases), str(3 * len(oddballs)),
        f"{sum(entry.run_spec.display.total_frames for entry in entries) / refresh:.8g} s",
    ]


def test_live_timing_preview_handles_unavailable_schedules(qtbot, tmp_path) -> None:
    document, first, second = _document(tmp_path)
    document.remove_condition(first)
    document.update_display_settings(preferred_refresh_hz=None)
    document.update_condition_timing_template(second, DutyCycleMode.BLANK_50)
    special = document.create_condition(special=ExplicitDetection())
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.show()
    wizard.open_wizard(step_key="experiment", allow_step_jumps=True)
    table = wizard.condition_timing_table
    preview = table.preview
    assert preview is not None
    preview.condition_combo.setCurrentIndex(preview.condition_combo.findData(second))
    assert not preview.details.isVisible()
    assert "Select a refresh rate in Display" in preview.message.text()
    preview.condition_combo.setCurrentIndex(preview.condition_combo.findData(special))
    assert "Explicit Detection" in preview.message.text()
    document.update_display_settings(preferred_refresh_hz=60)
    preview.condition_combo.setCurrentIndex(preview.condition_combo.findData(second))
    assert preview.details.isVisible()
    table.shared_frequency_spin.setValue(7)
    assert not preview.details.isVisible()
    assert "even number of frames" in preview.message.text()
    table.discard_pending_edits()
    assert preview.details.isVisible()


def test_timing_frequency_changes_refresh_readonly_design_without_creating_a_draft(
    qtbot, monkeypatch, tmp_path,
):
    document, first, _second = _document(tmp_path)
    monkeypatch.setattr(ExperimentDesignerWidget, "_load_thumbnails", lambda _self: None)
    designer = ExperimentDesignerWidget(document, condition_id=first, embedded=True)
    qtbot.addWidget(designer)
    assert designer.rate_spin.isReadOnly()
    assert not designer.has_pending_design()
    document.update_condition_frequencies(overrides={first: 4})
    designer.refresh()
    assert designer.rate_spin.value() == 4
    assert not designer.has_pending_design()
    designer.cycle_canvas.add_role("base")
    roles = designer.cycle_canvas.roles()
    document.update_condition_frequencies(overrides={first: 3})
    designer.refresh()
    assert designer.rate_spin.value() == 3
    assert designer.cycle_canvas.roles() == roles
    assert designer.has_pending_design()


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
@pytest.mark.parametrize("row_count", [3, 5])
def test_populated_timing_rows_fit_on_first_themed_show(
    qtbot, tmp_path, background, row_count,
):
    document, first, second = _document(tmp_path)
    document.update_condition(
        first, name="Semantic categories with low visual similarity and high emotional salience",
    )
    document.update_condition(
        second, name="Written words with matched lexical frequency and perceptual properties",
    )
    document.create_condition(
        name="Unfamiliar natural objects with carefully matched stimulus characteristics",
    )
    for index in range(3, row_count):
        document.create_condition(
            name=f"Additional condition {index + 1} with matched image characteristics",
        )
    document.update_condition_frequencies(overrides={second: 4})
    window = QWidget()
    qtbot.addWidget(window)
    layout = QVBoxLayout(window)
    layout.setContentsMargins(0, 0, 0, 0)
    wizard = SetupWizardPage(document)
    layout.addWidget(wizard)
    palette = window.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    window.setPalette(palette)
    apply_studio_theme(window)
    window.resize(1120, 820)
    wizard.open_wizard(step_key="experiment", allow_step_jumps=True)
    window.show()
    QApplication.processEvents()

    timing = wizard.condition_timing_table
    QApplication.processEvents()
    table = timing.table
    assert wizard.width() == 1120 and 640 <= wizard.height() <= 820
    assert table.rowCount() == row_count
    assert not table.wordWrap()
    assert table.columnWidth(0) >= table.fontMetrics().horizontalAdvance("Natural scenes") + 16
    assert table.verticalScrollBar().maximum() == 0
    assert table.horizontalScrollBar().maximum() == 0
    for row, condition in enumerate(document.ordered_conditions()):
        item = table.item(row, 0)
        assert item.toolTip() == condition.name
        assert item.data(Qt.ItemDataRole.AccessibleTextRole) == condition.name
        key = condition.condition_id
        toggle = timing.custom_frequency_checks[key]
        spin = timing.frequency_spins[key]
        assert toggle.isVisible()
        assert toggle.isChecked() == spin.isVisible() == (condition.base_hz is not None)
        assert toggle.height() >= toggle.sizeHint().height()
        if spin.isVisible():
            assert spin.width() >= spin.minimumWidth()
        for control in (toggle, spin):
            if control.isVisible():
                bounds = control.rect().translated(control.mapTo(table.viewport(), QPoint()))
                assert table.visualRect(table.model().index(row, 1)).contains(bounds)
        assert table.visualItemRect(item).bottom() <= table.viewport().rect().bottom()

    preview = timing.preview
    assert preview is not None
    preview.condition_combo.setCurrentIndex(preview.condition_combo.findData(second))
    assert preview.condition_combo.toolTip() == document.get_condition(second).name
    fields = (
        (timing.shared_frequency_spin, 499.9999),
        (wizard.runtime_settings_editor.oddball_every_n_spin, 999),
        (timing.frequency_spins[second], 499.9999),
        (timing.cycle_spins[first], 2_147_483_647),
        (timing.presentation_count_spins[first], 2_147_483_647),
    )
    for size in ((1180, 860), (1120, 640)):
        window.resize(*size)
        QApplication.processEvents()
        assert preview.details.isVisible()
        assert len({field.width() for field, _value in fields}) == 1
        assert timing.shared_frequency_spin.width() <= 112
        for field, value in fields:
            assert field.alignment() & Qt.AlignmentFlag.AlignHCenter
            line_edit = field.lineEdit()
            text = field.textFromValue(value) + field.suffix()
            required = line_edit.fontMetrics().horizontalAdvance(text) + 4
            assert line_edit.contentsRect().width() >= required
        rate_width = preview.rates.fontMetrics().horizontalAdvance(preview.rates.text())
        assert preview.rates.contentsRect().width() >= rate_width
        assert_visible_children_within_parent(preview)
        scrolls = table.verticalScrollBar().maximum() > 0
        assert_visible_children_within_parent(
            wizard.experiment_step_surface, allow_scroll_content=scrolls,
        )
        assert wizard.shell.page_container.scroll_area.verticalScrollBar().maximum() == 0
        if scrolls:
            assert table.verticalScrollBar().isVisible()
            table.scrollToBottom()
            last_row = table.visualItemRect(table.item(row_count - 1, 0))
            assert table.viewport().rect().contains(last_row)


def test_authored_seconds_disable_legacy_count_editing_and_update_stimulation_total(
    qtbot, monkeypatch, tmp_path,
):
    document, first, second = _document(tmp_path)
    document.update_condition_timing(durations={first: 20, second: 30})
    monkeypatch.setattr(ExperimentDesignerWidget, "_load_thumbnails", lambda _self: None)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.conditions_page.condition_list.setCurrentRow(0)
    wizard.conditions_page.refresh()
    assert not wizard.conditions_page.sequence_count_spin.isEnabled()
    assert not wizard.conditions_page.oddball_cycles_spin.isEnabled()
    assert "Timing" in wizard.conditions_page.sequence_count_spin.toolTip()
    assert wizard._review_timing_estimate_lines()[0] == "Stimulation total: 100 seconds"


def test_design_cadence_change_validates_authored_seconds_before_commit(qtbot, tmp_path):
    document, first, _second = _document(tmp_path)
    document.update_condition_timing(durations={first: 10})
    assert document.project.settings.protocol.base_hz == 6
    assert document.project.settings.protocol.oddball_every_n == 5
    assert document.get_condition(first).stream_duration_seconds == 10
    assert document.get_condition(first).oddball_cycle_repeats_per_sequence == 12
    original = document.project.model_copy(deep=True)
    with pytest.raises(DocumentError, match="Valid durations"):
        document.apply_experiment_design(first, base_hz=6, slot_count=7, attentional_blink=None)
    assert document.project == original
    document.apply_experiment_design(first, base_hz=6, slot_count=6, attentional_blink=None)
    assert document.project.settings.protocol.oddball_every_n == 6
    assert document.get_condition(first).stream_duration_seconds == 10
    assert document.get_condition(first).sequence_count == 1
    assert document.get_condition(first).oddball_cycle_repeats_per_sequence == 10
    timing = resolve_condition_stream_timing(document.project, document.get_condition(first), 60)
    assert timing.duration_seconds == 10
    assert timing.total_oddball_cycles == 10


def test_new_condition_inherits_authored_duration_defaults_without_a_display_guess(qtbot, tmp_path):
    document, _first, _second = _document(tmp_path)
    document.update_display_settings(preferred_refresh_hz=None)
    document.update_condition_defaults(stream_duration_seconds=120)
    condition_id = document.create_condition(name="New duration template condition")
    assert document.get_condition(condition_id).stream_duration_seconds == 120
    assert document.project.settings.display.preferred_refresh_hz is None
    document.set_condition_stimulus_modality(condition_id, modality=StimulusModality.WORD)
    assert document.get_condition(condition_id).stream_duration_seconds == 120


def test_changed_display_rate_surfaces_incompatible_authored_duration(qtbot, monkeypatch, tmp_path):
    document, first, _second = _document(tmp_path)
    document.update_condition_timing(durations={first: 10})
    monkeypatch.setattr(ExperimentDesignerWidget, "_load_thumbnails", lambda _self: None)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    document.update_display_settings(preferred_refresh_hz=59.94)
    report = wizard.runtime_settings_editor.timing_report()
    assert not report.compatible
    assert "Valid durations" in report.errors[0]
    assert "Valid durations" in wizard.runtime_settings_editor.timing_blocker()


def test_word_cadence_edit_preserves_authored_seconds_atomically(tmp_path):
    from fpvs_studio.gui.document import DocumentError

    document, _first, second = _document(tmp_path)
    document.update_condition_timing(durations={second: 10})
    before = document.project.model_copy(deep=True)
    with pytest.raises(DocumentError, match="Valid durations"):
        document.update_protocol_settings(oddball_every_n=7)
    assert document.project == before
    document.update_protocol_settings(oddball_every_n=6)
    assert document.get_condition(second).stream_duration_seconds == 10
    assert document.get_condition(second).oddball_cycle_repeats_per_sequence == 10


def test_total_presentation_counts_apply_with_frequency_and_duration_atomically(qtbot, tmp_path):
    document, first, second = _document(tmp_path)
    original = document.project.model_copy(deep=True)
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)
    editor.show()
    editor.shared_frequency_spin.setValue(3)
    editor.cycle_spins[first].setValue(12)
    editor.cycle_spins[second].setValue(18)
    editor.presentation_count_spins[first].setValue(3)
    editor.presentation_count_spins[second].setValue(1)
    assert editor.total_stimulation_labels[first].text() == "60 s"
    assert not editor.apply_pending_edits()
    assert document.project == original
    assert editor.has_pending_edits()
    assert editor.shared_frequency_spin.value() == 3
    assert editor.duration_labels[first].text() == "20 s"
    assert editor.presentation_count_spins[first].value() == 3
    assert "Image presentation" in editor.error_label.text()

    editor.presentation_count_spins[second].setValue(2)
    assert editor.apply_pending_edits()
    assert document.project.settings.protocol.base_hz == 3
    assert document.get_condition(first).stream_duration_seconds is None
    assert document.get_condition(second).stream_duration_seconds is None
    assert document.get_condition(first).presentation_count == 3
    assert effective_condition_presentation_count(
        document.project, document.get_condition(second),
    ) == 2
    assert document.project.settings.session.block_count == original.settings.session.block_count
    assert not editor.has_pending_edits()


def test_count_only_edit_keeps_unresolved_legacy_stream_and_supports_discard(qtbot, tmp_path):
    document, first, second = _document(tmp_path)
    document.update_display_settings(preferred_refresh_hz=None)
    before = {item.condition_id: item.model_copy(deep=True) for item in document.project.conditions}
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)
    assert editor.presentation_count_spins[first].value() == 2
    assert not editor.duration_labels[first].isEnabled()
    editor.presentation_count_spins[first].setValue(3)
    editor.discard_button.click()
    assert editor.presentation_count_spins[first].value() == 2
    assert not editor.has_pending_edits()
    editor.presentation_count_spins[first].setValue(3)
    assert editor.apply_pending_edits()
    assert document.project.settings.display.preferred_refresh_hz is None
    for condition in document.project.conditions:
        previous = before[condition.condition_id]
        assert condition.stream_duration_seconds is None
        assert condition.sequence_count == previous.sequence_count
        assert condition.oddball_cycle_repeats_per_sequence == (
            previous.oddball_cycle_repeats_per_sequence
        )
    assert document.get_condition(first).presentation_count == 3
    assert document.get_condition(second) == before[second]
    assert editor.total_stimulation_labels[first].text() == "Unresolved"


def test_three_total_presentations_compile_as_three_separate_streams_after_reload(qtbot, tmp_path):
    document, first, second = _document(tmp_path)
    document.set_condition_stimulus_modality(first, modality=StimulusModality.WORD)
    document.update_condition_words(first, role="base", words=["chair", "desk"])
    document.update_condition_words(first, role="oddball", words=["fear", "anger"])
    editor = ConditionTimingTable(document)
    qtbot.addWidget(editor)
    for condition_id in (first, second):
        editor.cycle_spins[condition_id].setValue(72)
    editor.presentation_count_spins[first].setValue(3)
    editor.presentation_count_spins[second].setValue(2)
    editor.apply_button.click()
    assert not editor.has_pending_edits()
    assert editor.total_stimulation_labels[first].text() == "180 s"
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    plan = reopened.compile_session(refresh_hz=60)
    entries = plan.ordered_entries()
    assert [entry.condition_id for entry in entries] == [first, second, first, second, first]
    assert len({entry.run_id for entry in entries}) == 5
    assert all(entry.run_spec.display.total_frames == 3600 for entry in entries)
    assert all(entry.run_spec.condition.requested_duration_seconds is None for entry in entries)


def test_single_condition_repeats_apply_and_advance_to_session(
    qtbot, monkeypatch, tmp_path,
):
    document, first, second = _document(tmp_path)
    document.remove_condition(second)
    monkeypatch.setattr(ExperimentDesignerWidget, "_load_thumbnails", lambda _self: None)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    monkeypatch.setattr(wizard.runtime_settings_editor, "timing_is_compatible", lambda: True)
    wizard.resize(1120, 820)
    wizard.show()
    wizard.open_wizard(step_key="experiment", allow_step_jumps=True)
    table = wizard.condition_timing_table
    assert table.presentation_count_spins[first].value() == 2
    assert not table.error_label.isVisible()
    assert wizard._step_valid(wizard._step_index_for_key("experiment"))
    messages = record_setup_validation_dialogs(monkeypatch)
    assert effective_condition_presentation_count(
        document.project, document.get_condition(first),
    ) == 2
    table.presentation_count_spins[first].setValue(4)
    assert wizard.flush_pending_edits()
    assert not table.presentation_count_blocker()
    assert not table.error_label.isVisible()
    assert wizard._step_valid(wizard._step_index_for_key("experiment"))
    qtbot.mouseClick(wizard.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert wizard.step_stack.currentWidget() is wizard.session_step_surface
    assert not messages
    assert effective_condition_presentation_count(
        document.project, document.get_condition(first),
    ) == 4
    assert wizard.session_structure_editor.presentation_total_label.text() == "4 total"
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert effective_condition_presentation_count(
        reopened.project, reopened.get_condition(first),
    ) == 4


def test_next_reports_invalid_duration_draft_once_and_preserves_it(
    qtbot, monkeypatch, tmp_path,
):
    document, first, _second = _document(tmp_path)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.resize(1120, 820)
    wizard.show()
    wizard.open_wizard(step_key="experiment", allow_step_jumps=True)
    table = wizard.condition_timing_table
    before = document.project.model_copy(deep=True)
    messages = record_setup_validation_dialogs(monkeypatch)
    table.cycle_spins[first].setValue(1)
    table.shared_frequency_spin.setValue(120)
    QApplication.processEvents()
    assert wizard.setup_wizard_next_button.isEnabled()
    assert messages == []
    qtbot.mouseClick(wizard.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert wizard.step_stack.currentWidget() is wizard.session_step_surface
    assert table.has_pending_edits()
    qtbot.mouseClick(wizard.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert wizard.step_stack.currentWidget() is wizard.experiment_step_surface
    assert document.project == before
    assert table.cycle_spins[first].value() == 1
    assert table.has_pending_edits()
    assert table.error_label.text()
    assert messages == [("Complete this setup step", table.error_label.text())]


def test_new_condition_uses_template_total_presentations_for_image_and_word(qtbot, tmp_path):
    document, _first, _second = _document(tmp_path)
    document.update_condition_defaults(presentation_count=3)
    condition_id = document.create_condition(name="Template presentations")
    assert document.get_condition(condition_id).presentation_count == 3
    document.set_condition_stimulus_modality(condition_id, modality=StimulusModality.WORD)
    assert document.get_condition(condition_id).presentation_count == 3


def test_timing_draft_survives_display_navigation_and_applies_at_the_selected_rate(qtbot, tmp_path):
    document, _first, _second = _document(tmp_path)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.resize(1120, 820)
    wizard.show()
    wizard.open_wizard(step_key="timing", allow_step_jumps=True)
    table = wizard.condition_timing_table
    table.shared_frequency_spin.setValue(120)
    original_frequency = document.project.settings.protocol.base_hz
    wizard._go_back()
    assert wizard.step_stack.currentWidget() is wizard.image_size_step_surface
    assert table.has_pending_edits()
    wizard._go_back()
    assert wizard.step_stack.currentWidget() is wizard.display_step_surface
    assert table.has_pending_edits()
    assert document.project.settings.protocol.base_hz == original_frequency
    editor = wizard.runtime_settings_editor
    editor.refresh_hz_combo.setCurrentIndex(editor.refresh_hz_combo.findData(240.0))
    wizard._go_next()
    assert wizard.step_stack.currentWidget() is wizard.image_size_step_surface
    assert table.has_pending_edits()
    assert document.project.settings.protocol.base_hz == original_frequency
    wizard._go_next()
    assert wizard.step_stack.currentWidget() is wizard.experiment_step_surface
    assert table.shared_frequency_spin.value() == 120
    assert table.has_pending_edits()
    wizard._go_next()
    assert wizard.step_stack.currentWidget() is wizard.session_step_surface
    wizard._go_next()
    assert wizard.step_stack.currentWidget() is wizard.fixation_step_surface
    assert wizard.step_count_label.text() == "Step 9 of 11"
    assert document.project.settings.protocol.base_hz == 120
    assert document.project.settings.display.preferred_refresh_hz == 240
    assert not table.has_pending_edits()
    assert not editor.refresh_is_verified()
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert reopened.project.settings.protocol.base_hz == 120
    assert reopened.project.settings.display.preferred_refresh_hz == 240


def test_display_step_checks_every_image_rate_against_its_refresh_target(
    qtbot, monkeypatch, multi_condition_project, multi_condition_project_root,
):
    save_project_file(multi_condition_project, project_json_path(multi_condition_project_root))
    document = ProjectDocument.open_existing(multi_condition_project_root)
    incompatible = document.project.conditions[-1]
    incompatible.base_hz = 7.5
    document.update_display_settings(preferred_refresh_hz=144)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.resize(1120, 820)
    wizard.show()
    wizard.open_wizard(step_key="display", allow_step_jumps=True)
    editor = wizard.runtime_settings_editor
    assert not editor.timing_is_compatible()
    assert incompatible.name in editor.timing_status_label.text()
    wizard._go_next()
    assert wizard.step_stack.currentWidget() is wizard.image_size_step_surface
    wizard._go_next()
    assert wizard.step_stack.currentWidget() is wizard.experiment_step_surface
    wizard._go_next()
    assert wizard.step_stack.currentWidget() is wizard.session_step_surface
    messages = record_setup_validation_dialogs(monkeypatch)
    wizard._go_next()
    assert wizard.step_stack.currentWidget() is wizard.session_step_surface
    assert messages == [("Complete this setup step", editor.timing_blocker())]
    wizard.open_wizard(step_key="display")
    editor.refresh_hz_combo.setCurrentIndex(editor.refresh_hz_combo.findData(120.0))
    assert editor.timing_is_compatible()
    wizard._go_next()
    assert wizard.step_stack.currentWidget() is wizard.image_size_step_surface
    wizard._go_next()
    wizard._go_next()
    wizard._go_next()
    assert wizard.step_stack.currentWidget() is wizard.fixation_step_surface
    assert not editor.refresh_is_verified()


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_masking_keeps_group_repeat_control_and_disables_independent_counts(
    qtbot, monkeypatch, tmp_path, background,
):
    from tests.unit.test_masking import masking_project

    document, _first, _second = _document(tmp_path)
    project = masking_project(("color",))
    project.meta = document.project.meta.model_copy(deep=True)
    project.settings.display.preferred_refresh_hz = 60
    document.apply_condition_modifier_project(project)
    catch_id = document.add_masking_catch_condition("color-1")
    monkeypatch.setattr(ExperimentDesignerWidget, "_load_thumbnails", lambda _self: None)
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    palette = wizard.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    wizard.setPalette(palette)
    wizard.resize(1120, 820)
    wizard.show()
    wizard.open_wizard(step_key="timing", allow_step_jumps=True)
    QApplication.processEvents()
    table = wizard.condition_timing_table
    assert all(not spin.isEnabled() for spin in table.presentation_count_spins.values())
    assert table.presentation_count_spins[catch_id].value() == 1
    assert "variant and catch grouping" in table.presentation_count_spins[catch_id].toolTip()
    duration_draft = table.cycle_spins["color-1"].value() + 1
    table.cycle_spins["color-1"].setValue(duration_draft)

    wizard.open_wizard(step_key="session", allow_step_jumps=True)
    QApplication.processEvents()
    editor = wizard.session_structure_editor
    assert not editor.randomization_editor.isVisible()
    assert editor.block_count_spin.isVisible()
    assert editor.session_layout.labelForField(editor.block_count_spin).text() == (
        "Repeats per condition"
    )
    editor.block_count_spin.setValue(4)
    assert document.project.settings.session.block_count == 4
    assert editor.presentation_total_label.text() == "13 total"
    assert wizard.step_stack.currentWidget() is wizard.session_step_surface
    assert editor.isVisible()
    assert not table.isVisible()
    assert_visible_children_within_parent(wizard.session_step_surface)
    wizard._go_back()
    QApplication.processEvents()
    assert table.isVisible()
    assert table.presentation_count_spins["color-1"].value() == 4
    assert table.presentation_count_spins[catch_id].value() == 1
    assert table.cycle_spins["color-1"].value() == duration_draft
