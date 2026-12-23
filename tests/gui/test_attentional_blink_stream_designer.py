"""Native AB sources, onset separation, shared edits and default-size layout."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QColorDialog, QFrame, QLabel, QSpinBox
from tests.gui.helpers import assert_visible_children_within_parent

from fpvs_studio.core.attentional_blink_stream import iter_attentional_blink_stream_cycles
from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.gui.attentional_blink_character_size import AttentionalBlinkCharacterSizeEditor
from fpvs_studio.gui.attentional_blink_stream_designer import (
    AttentionalBlinkDialog,
    AttentionalBlinkStreamDesigner,
)
from fpvs_studio.gui.components import studio_theme_stylesheet
from fpvs_studio.gui.condition_setup_step import ConditionSetupStep
from fpvs_studio.gui.design_setup_step import DesignSetupStep
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.runtime_settings_page import DisplaySettingsEditor


@pytest.fixture
def stream_document(tmp_path):
    return ProjectDocument.create_new(
        parent_dir=tmp_path,
        project_name="Digit and letter attentional blink",
        experiment_category=ExperimentCategory.ATTENTIONAL_BLINK,
    )


def _use_repeated_targets(document):
    document.project.settings.protocol.oddball_every_n = 90
    for condition in document.project.conditions:
        settings = condition.attentional_blink
        settings.target_count = 6
        settings.target_interval_slots = 10
        settings.omit_first_t2 = True
        settings.t2_slot_index = 21 + round(settings.soa_ms / 100)


@pytest.fixture
def repeated_stream_document(stream_document):
    _use_repeated_targets(stream_document)
    return stream_document


@pytest.fixture
def legacy_stream_document(stream_document):
    project = stream_document.project
    project.settings.session.randomize_across_blocks = False
    project.settings.protocol.oddball_every_n = 20
    for condition in project.conditions:
        condition.post_task_bindings = []
        condition.attentional_blink.t2_slot_index = 15
    stream_document.apply_attentional_blink_stream_design(
        list("23456789"), list("ABCDEFG"), list("ABCDEFG"),
        {item.condition_id: item.attentional_blink.soa_ms for item in project.conditions},
        t1_color="#FF0000", t2_color="#FFFFFF",
    )
    return stream_document


def _editor(qtbot, document):
    step = DesignSetupStep(document)
    qtbot.addWidget(step)
    step.resize(1000, 590)
    step.show()
    QApplication.processEvents()
    assert isinstance(step.editor, AttentionalBlinkStreamDesigner)
    return step, step.editor


def test_burst_count_is_atomic_configurable_and_persists(qtbot, stream_document):
    step, editor = _editor(qtbot, stream_document)
    before = stream_document.project.model_dump(mode="json")
    editor.bursts_per_soa_spin.setValue(20)
    assert editor.burst_summary.text() == "100 s EEG per SOA · 60 total bursts"
    assert stream_document.project.model_dump(mode="json") == before
    soa = next(iter(editor.soa_edits.values()))
    soa.setText("250")
    assert not step.apply_pending_design()
    assert stream_document.project.model_dump(mode="json") == before
    soa.setText("100")
    assert step.apply_pending_design()
    assert stream_document.project.settings.session.block_count == 20
    assert stream_document.project.settings.session.randomize_across_blocks
    stream_document.save()
    reopened = ProjectDocument.open_existing(stream_document.project_root)
    _, restored = _editor(qtbot, reopened)
    assert restored.bursts_per_soa_spin.value() == 20
    assert restored.burst_summary.text() == "100 s EEG per SOA · 60 total bursts"


def test_burst_rate_preserves_five_seconds_and_rejects_partial_character_grid(
    qtbot, stream_document,
):
    step, editor = _editor(qtbot, stream_document)
    editor.rate_edit.setText("20")
    assert editor.timeline.description.cycle_ms == 5000
    assert editor.timeline.description.t2_slot_index == 60
    assert editor.timeline.description.cycle_slots == 100
    assert step.apply_pending_design()
    assert stream_document.project.settings.protocol.oddball_every_n == 100
    before = stream_document.project.model_dump(mode="json")
    editor.rate_edit.setText("7.5")
    assert "character boundaries" in editor.validation_message()
    assert not step.apply_pending_design()
    assert stream_document.project.model_dump(mode="json") == before


def test_repeated_burst_preview_shows_counts_and_first_complete_pair(
    qtbot, repeated_stream_document,
):
    _step, editor = _editor(qtbot, repeated_stream_document)
    assert editor.cycle_summary.text() == "90 characters · 9 s · 6 T1 / 5 T2"
    assert editor.burst_summary.text() == "216 s EEG per SOA · 72 total bursts"
    assert "five-second" not in editor.bursts_per_soa_spin.toolTip()
    assert "A burst is one short stream" in editor.bursts_per_soa_spin.toolTip()
    header = editor.condition_table.horizontalHeaderItem(1)
    assert header.text() == "SOA (ms)"
    assert "start of the first target" in header.toolTip()
    assert "start of the second" in header.toolTip()
    assert all(edit.toolTip() == header.toolTip() for edit in editor.soa_edits.values())
    assert "random seed" in editor.shuffle_button.toolTip()
    assert "starting number" in editor.shuffle_button.toolTip()
    for row, lag in enumerate((1, 3, 5)):
        editor.condition_table.selectRow(row)
        description = editor.timeline.description
        assert description.cycle_ms == 9000
        assert description.t1_slot_index == 21
        assert description.roles.count("t1") == 6
        assert description.roles.count("t2") == 5
        assert description.roles[21 + lag] == "base"
        assert editor.timeline.target_pair_slots() == (31, 31 + lag)
        assert all(index in editor.timeline.visible_slots()
                   for index in editor.timeline.target_pair_slots())
        assert "No T2 follows the first T1" in editor.timeline.accessibleName()
        assert "same T1 and T2 repeat" in editor.timeline.accessibleName()
        for role in ("t1", "t2"):
            symbols = {symbol for symbol, slot_role in
                       zip(editor.timeline.symbols, description.roles, strict=True)
                       if slot_role == role}
            assert len(symbols) == 1
        editor._preview_index = description.t2_slot_index - 1
        editor._advance_preview()
        assert "Distractor" in editor.preview_caption.text()


def test_repeated_burst_edits_preserve_duration_first_t1_and_recall(
    qtbot, repeated_stream_document,
):
    document = repeated_stream_document
    step, editor = _editor(qtbot, document)
    bindings = [condition.post_task_bindings for condition in document.ordered_conditions()]
    editor.base_edit.setText("ABCD")
    first = document.ordered_conditions()[0]
    editor.soa_edits[first.condition_id].setText("200")
    assert editor.timeline.description.t1_slot_index == 21
    assert editor.timeline.description.t2_slot_index == 23
    assert step.apply_pending_design()
    assert document.project.settings.protocol.oddball_every_n == 90
    assert document.project.settings.session.block_count == 24
    assert [condition.post_task_bindings for condition in document.ordered_conditions()] == bindings
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    _, restored = _editor(qtbot, reopened)
    assert restored.cycle_summary.text() == "90 characters · 9 s · 6 T1 / 5 T2"
    for condition in reopened.ordered_conditions():
        settings = condition.attentional_blink
        assert settings.target_count == 6
        assert settings.target_interval_slots == 10
        assert settings.omit_first_t2
        assert settings.t2_slot_index - round(settings.soa_ms / 100) == 21
    assert not restored.has_pending_design()


def test_repeated_burst_rate_preserves_onsets_and_rejects_partial_grid(
    qtbot, repeated_stream_document,
):
    document = repeated_stream_document
    step, editor = _editor(qtbot, document)
    editor.rate_edit.setText("20")
    assert not editor.validation_message()
    description = editor.timeline.description
    assert description.cycle_slots == 180
    assert description.cycle_ms == 9000
    assert description.t1_slot_index == 42
    assert description.target_interval_slots == 20
    assert description.roles.count("t1") == 6
    assert description.roles.count("t2") == 5
    assert step.apply_pending_design()
    assert document.project.settings.protocol.oddball_every_n == 180
    assert all(condition.attentional_blink.target_interval_slots == 20
               for condition in document.ordered_conditions())
    before = document.project.model_dump(mode="json")
    editor.rate_edit.setText("7.5")
    for edit, lag in zip(editor.soa_edits.values(), (1, 3, 5), strict=True):
        edit.setText(str(lag * 1000 / 7.5))
    assert "character boundaries" in editor.validation_message()
    assert not editor.preview_button.isEnabled()
    assert not step.apply_pending_design()
    assert document.project.model_dump(mode="json") == before


@pytest.mark.parametrize("document_fixture", ["stream_document", "repeated_stream_document"])
def test_design_edits_and_save_preserve_all_character_markers(qtbot, request, document_fixture):
    document = request.getfixturevalue(document_fixture)
    for condition in document.ordered_conditions():
        condition.attentional_blink.distractor_trigger_code = 57
        condition.attentional_blink.t2_trigger_code = 76
    condition_markers = [condition.trigger_code for condition in document.ordered_conditions()]
    step, editor = _editor(qtbot, document)
    editor.rate_edit.setText("20")
    editor.base_edit.setText("ABCD")
    first = document.ordered_conditions()[0]
    editor.soa_edits[first.condition_id].setText("200")
    assert not editor.validation_message()
    assert step.apply_pending_design()
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert [condition.trigger_code for condition in reopened.ordered_conditions()] == (
        condition_markers
    )
    assert reopened.project.settings.triggers.oddball_trigger_code == 55
    for condition in reopened.ordered_conditions():
        assert condition.attentional_blink.t2_trigger_code == 76
        assert condition.attentional_blink.distractor_trigger_code == 57


@pytest.mark.parametrize("duplicate", [False, True])
def test_new_stream_condition_marker_reserves_distractor_code(stream_document, duplicate):
    for condition in stream_document.ordered_conditions():
        condition.attentional_blink.distractor_trigger_code = 2
    first = stream_document.ordered_conditions()[0]
    new_id = (
        stream_document.duplicate_condition(first.condition_id)
        if duplicate else stream_document.create_condition()
    )
    new_condition = stream_document.get_condition(new_id)
    assert new_condition.trigger_code == 4
    assert new_condition.attentional_blink.distractor_trigger_code == 2


def test_three_soas_show_core_target_positions_and_intervening_digits(qtbot, stream_document):
    step, editor = _editor(qtbot, stream_document)
    assert not step.condition_combo.isVisible()
    assert editor.findChildren(QSpinBox) == [editor.bursts_per_soa_spin]
    assert editor.bursts_per_soa_spin.value() == 24
    assert editor.burst_summary.text() == "120 s EEG per SOA · 72 total bursts"
    assert editor.condition_table.rowCount() == 3
    assert editor.condition_table.columnCount() == 3
    for row, (soa, t1, count) in enumerate(((100, 29, 0), (300, 27, 2), (500, 25, 4))):
        editor.condition_table.selectRow(row)
        assert editor.timeline.description.soa_ms == soa
        assert editor.timeline.description.t1_slot_index == t1
        assert editor.timeline.description.t2_slot_index == 30
        assert editor.timeline.description.intervening_digits == count
        assert editor.condition_table.item(row, 2).text() == str(count)
        assert f"{count} distractors between targets" in editor.separation_label.text()
        assert f"{count} distractors between T1 and T2" in editor.timeline.accessibleName()
        assert len(editor.timeline.symbols) == 50
        assert all(symbol.isalpha() for symbol in editor.timeline.symbols[31:])
        assert editor.timeline.symbols[t1].isdigit()
        assert editor.timeline.symbols[30].isdigit()
        assert editor.timeline.symbols[t1] != editor.timeline.symbols[30]
        assert (
            step.selected_condition_id() == stream_document.ordered_conditions()[row].condition_id
        )


@pytest.mark.parametrize("repeated_targets", [False, True])
def test_preview_reuses_descriptions_and_digit_cells_within_each_edit(
    qtbot, stream_document, monkeypatch, repeated_targets,
):
    if repeated_targets:
        _use_repeated_targets(stream_document)
    _, editor = _editor(qtbot, stream_document)
    condition_ids = list(editor.soa_edits)
    original_description = editor._description
    calls = []

    def counted_description(condition_id):
        calls.append(condition_id)
        return original_description(condition_id)

    monkeypatch.setattr(editor, "_description", counted_description)
    digit_items = [editor.condition_table.item(row, 2) for row in range(3)]
    before = stream_document.project.model_dump(mode="json")

    for rate in ("20", "10.0"):
        calls.clear()
        editor.rate_edit.setText(rate)
        assert calls == condition_ids
        assert not editor.validation_label.text()
        assert editor.timeline.description.base_hz == float(rate)
        for row, condition_id in enumerate(condition_ids):
            item = editor.condition_table.item(row, 2)
            assert item is digit_items[row]
            assert item.text() == str(original_description(condition_id).intervening_digits)

    # An unrelated burst-count draft retains the unchanged derived table values too.
    calls.clear()
    editor.bursts_per_soa_spin.setValue(20)
    assert calls == condition_ids
    assert all(editor.condition_table.item(row, 2) is item
               for row, item in enumerate(digit_items))
    assert stream_document.project.model_dump(mode="json") == before


@pytest.mark.parametrize("invalid_soa", ["250", "", "nan"])
def test_preview_reuses_failed_descriptions_and_recovers_on_the_next_edit(
    qtbot, stream_document, monkeypatch, invalid_soa,
):
    _, editor = _editor(qtbot, stream_document)
    condition_ids = list(editor.soa_edits)
    original_description = editor._description
    calls = []

    def counted_description(condition_id):
        calls.append(condition_id)
        return original_description(condition_id)

    monkeypatch.setattr(editor, "_description", counted_description)
    soa_edit = editor.soa_edits[condition_ids[0]]
    soa_edit.setText(invalid_soa)
    assert calls == condition_ids
    assert editor.validation_label.text() == editor.validation_message()
    assert editor.validation_label.text()
    assert not editor.preview_button.isEnabled()
    assert not editor.timeline.isEnabled()
    assert [editor.condition_table.item(row, 2).text() for row in range(3)] == ["—", "2", "4"]

    calls.clear()
    soa_edit.setText("200")
    assert calls == condition_ids
    assert not editor.validation_label.text()
    assert editor.preview_button.isEnabled()
    assert editor.timeline.isEnabled()
    assert editor.timeline.description.soa_ms == 200
    assert [editor.condition_table.item(row, 2).text() for row in range(3)] == ["1", "2", "4"]


def test_preview_preserves_symbol_error_priority_over_condition_timing(qtbot, stream_document):
    _, editor = _editor(qtbot, stream_document)
    condition_id = next(iter(editor.soa_edits))
    editor.soa_edits[condition_id].setText("250")
    timing_error = editor.validation_label.text()
    assert "whole multiple of 100 ms" in timing_error

    editor.base_edit.setText("A")
    symbol_error = "The base stream needs at least two different single letters or digits."
    assert editor.validation_label.toolTip() == symbol_error
    assert editor.validation_label.text() == symbol_error
    assert editor.validation_label.text() == editor.validation_message()
    assert editor.condition_table.item(0, 2).text() == "—"
    editor.base_edit.setText("ABCD")
    assert editor.validation_label.text() == timing_error


def test_shared_edits_stay_drafts_until_next_and_invalid_soa_is_blocked(qtbot, stream_document):
    step, editor = _editor(qtbot, stream_document)
    before = stream_document.project.model_dump(mode="json")
    condition = stream_document.ordered_conditions()[1]
    editor.soa_edits[condition.condition_id].setText("250")
    editor.base_edit.setText("A B C D")
    assert "whole multiple of 100 ms" in editor.validation_message()
    assert not editor.preview_button.isEnabled()
    assert not step.apply_pending_design()
    assert stream_document.project.model_dump(mode="json") == before
    editor.soa_edits[condition.condition_id].setText("300")
    editor.condition_table.selectRow(2)
    assert step.has_pending_design()
    assert step.apply_pending_design()
    for item in stream_document.ordered_conditions():
        assert stream_document.get_condition_stimulus_set(item.condition_id, "base").words == list(
            "ABCD"
        )
    assert not step.has_pending_design()
    stream_document.save()
    reopened = ProjectDocument.open_existing(stream_document.project_root)
    assert [item.attentional_blink.soa_ms for item in reopened.ordered_conditions()] == [
        100,
        300,
        500,
    ]


def test_rate_edit_updates_preview_and_applies_without_changing_soas(qtbot, stream_document):
    step, editor = _editor(qtbot, stream_document)
    before = stream_document.project.model_dump(mode="json")
    soa_text = {key: edit.text() for key, edit in editor.soa_edits.items()}
    editor.preview_button.setChecked(True)
    editor.rate_edit.setText("20")
    assert not editor.preview_timer.isActive()
    assert not editor.validation_message()
    assert editor.has_pending_design()
    assert stream_document.project.model_dump(mode="json") == before
    editor.refresh()
    assert editor.rate_edit.text() == "20"
    assert {key: edit.text() for key, edit in editor.soa_edits.items()} == soa_text
    assert editor.timeline.description.base_hz == 20
    assert editor.rate_label.text() == "50 ms per character"
    assert "20 Hz" in editor.timeline.accessibleName()
    assert "100 characters · 5 s" in editor.cycle_summary.text()
    editor.preview_button.setChecked(True)
    assert editor.preview_timer.interval() == 200
    editor.preview_button.setChecked(False)
    assert step.apply_pending_design()
    assert stream_document.project.settings.protocol.base_hz == 20
    assert not editor.has_pending_design()
    assert [item.attentional_blink.soa_ms for item in stream_document.ordered_conditions()] == [
        100, 300, 500,
    ]
    stream_document.save()
    reopened = ProjectDocument.open_existing(stream_document.project_root)
    _, restored_editor = _editor(qtbot, reopened)
    assert float(restored_editor.rate_edit.text()) == 20
    assert restored_editor.timeline.description.base_hz == 20


def test_fractional_rate_and_soas_reopen_without_precision_loss(qtbot, legacy_stream_document):
    stream_document = legacy_stream_document
    step, editor = _editor(qtbot, stream_document)
    editor.rate_edit.setText("7.5")
    assert "whole multiple" in editor.validation_message()
    for edit, lag in zip(editor.soa_edits.values(), (1, 3, 5), strict=True):
        edit.setText(str(lag * 1000 / 7.5))
    assert not editor.validation_message()
    assert step.apply_pending_design()
    stream_document.save()
    reopened = ProjectDocument.open_existing(stream_document.project_root)
    _, restored_editor = _editor(qtbot, reopened)
    assert float(restored_editor.rate_edit.text()) == 7.5
    assert not restored_editor.validation_message()
    assert not restored_editor.has_pending_design()
    for condition in reopened.ordered_conditions():
        assert float(restored_editor.soa_edits[condition.condition_id].text()) == (
            condition.attentional_blink.soa_ms
        )


@pytest.mark.parametrize("text", ["", "letters", "0", "-1", "nan", "inf", "7.5"])
def test_invalid_rate_draft_cannot_apply_or_start_preview(qtbot, stream_document, text):
    step, editor = _editor(qtbot, stream_document)
    before = stream_document.project.model_dump(mode="json")
    editor.rate_edit.setText(text)
    assert editor.validation_message()
    assert not editor.preview_button.isEnabled()
    assert not editor.timeline.isEnabled()
    assert not step.apply_pending_design()
    assert stream_document.project.model_dump(mode="json") == before
    editor.rate_edit.setText("10.0")
    assert not editor.validation_message()
    assert not editor.has_pending_design()


@pytest.mark.parametrize("rate", [1e-6, 1e4, 1e-305])
def test_extreme_rate_keeps_static_timeline_without_unsafe_animation(
    qtbot, legacy_stream_document, rate,
):
    stream_document = legacy_stream_document
    _, editor = _editor(qtbot, stream_document)
    editor.rate_edit.setText(str(rate))
    for edit in editor.soa_edits.values():
        edit.setText(str(1000 / rate))
    assert not editor.validation_message()
    assert editor.timeline.isEnabled()
    assert not editor.preview_button.isEnabled()
    assert "outside the animated preview" in editor.preview_caption.text()
    editor.preview_button.setChecked(True)
    assert not editor.preview_timer.isActive()
    assert not editor.preview_button.isChecked()


@pytest.mark.parametrize(
    ("role", "initial", "selected"),
    [("t1", "#00FF00", "#12ABCD"), ("t2", "#FFFFFF", "#76CD12")],
)
def test_visual_target_color_picker_preserves_drafts_and_saves_all_conditions(
    qtbot, monkeypatch, stream_document, role, initial, selected,
):
    step, editor = _editor(qtbot, stream_document)
    button = getattr(editor, f"{role}_color_button")
    before = stream_document.project.model_dump(mode="json")
    choices = iter((QColor(), QColor(selected), QColor()))
    opened = []

    def choose_color(color, parent, title, options):
        opened.append((color.name().upper(), parent, title, options))
        return next(choices)

    monkeypatch.setattr(QColorDialog, "getColor", choose_color)
    assert button.color_hex() == initial
    assert not button.icon().isNull()
    initial_icon = button.icon().cacheKey()
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert button.color_hex() == initial
    assert button.icon().cacheKey() == initial_icon
    assert not step.has_pending_design()
    assert stream_document.project.model_dump(mode="json") == before

    button.setFocus()
    qtbot.keyClick(button, Qt.Key.Key_Space)
    assert button.color_hex() == selected
    assert selected in button.text()
    assert selected in button.accessibleDescription()
    swatch = button.icon().pixmap(button.iconSize()).toImage()
    assert swatch.pixelColor(swatch.width() // 2, swatch.height() // 2) == QColor(selected)
    assert getattr(editor.timeline, f"{role}_color") == selected
    assert step.has_pending_design()
    assert stream_document.project.model_dump(mode="json") == before

    selected_snapshot = editor._snapshot()
    selected_icon = button.icon().cacheKey()
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert editor._snapshot() == selected_snapshot
    assert button.icon().cacheKey() == selected_icon
    assert step.has_pending_design()
    assert stream_document.project.model_dump(mode="json") == before
    assert [entry[0] for entry in opened] == [initial, initial, selected]
    for _color, parent, title, options in opened:
        assert parent is button
        assert title == f"Choose {role.upper()} color"
        assert options & QColorDialog.ColorDialogOption.DontUseNativeDialog
        assert not options & QColorDialog.ColorDialogOption.ShowAlphaChannel

    assert step.apply_pending_design()
    assert not step.has_pending_design()
    stream_document.save()
    reopened = ProjectDocument.open_existing(stream_document.project_root)
    expected = {"t1": "#00FF00", "t2": "#FFFFFF", role: selected}
    for condition in reopened.ordered_conditions():
        assert condition.attentional_blink.t1_color == expected["t1"]
        assert condition.attentional_blink.t2_color == expected["t2"]
    assert [condition.attentional_blink.soa_ms for condition in reopened.ordered_conditions()] == [
        100, 300, 500,
    ]


def test_preview_tracks_roles_and_stops_when_design_is_hidden(qtbot, stream_document):
    step, editor = _editor(qtbot, stream_document)
    editor.preview_button.setChecked(True)
    assert editor.preview_timer.isActive()
    editor._preview_index = editor.timeline.description.t1_slot_index - 1
    editor._advance_preview()
    assert "T1" in editor.preview_caption.text()
    assert editor.timeline.t1_color in editor.preview_symbol.text()
    step.hide()
    QApplication.processEvents()
    assert not editor.preview_timer.isActive()


def test_randomized_examples_use_playback_rules_without_editing_project(qtbot, stream_document):
    _step, editor = _editor(qtbot, stream_document)
    editor.base_edit.setText("DCBA")
    snapshot = editor._snapshot()
    project = stream_document.project.model_dump(mode="json")
    description = editor.timeline.description
    expected = next(iter_attentional_blink_stream_cycles(
        description,
        base_words=list("DCBA"),
        t1_words=list(editor.t1_edit.text()),
        t2_words=list(editor.t2_edit.text()),
        random_seed=0,
    ))
    original = editor.timeline.symbols
    assert original == expected
    assert "Random order" in editor.base_order_label.text()
    assert "in any order" in editor.base_edit.toolTip()
    assert "Random order" in editor.base_order_label.text()
    assert "no immediate repeats" in editor.base_order_label.text()
    base_positions = [index for index, role in enumerate(description.roles) if role == "base"]
    assert all(original[index] in "DCBA" for index in base_positions)
    assert [original[index] for index in base_positions] != [
        "DCBA"[index % 4] for index in base_positions
    ]
    editor.preview_button.setChecked(True)
    qtbot.mouseClick(editor.shuffle_button, Qt.MouseButton.LeftButton)
    assert not editor.preview_timer.isActive()
    assert not editor.preview_button.isChecked()
    assert editor.timeline.symbols != original
    assert editor.timeline.description == description
    assert editor._snapshot() == snapshot
    assert stream_document.project.model_dump(mode="json") == project
    editor.base_edit.setText("2")
    assert not editor.shuffle_button.isEnabled()


def test_preview_draws_new_cycles_without_adjacent_digit_repeats(qtbot, stream_document):
    _step, editor = _editor(qtbot, stream_document)
    before = stream_document.project.model_dump(mode="json")
    editor.preview_button.setChecked(True)
    editor.preview_timer.stop()
    first_cycle = editor.timeline.symbols
    for _ in range(len(first_cycle)):
        editor._advance_preview()
    second_cycle = editor.timeline.symbols
    assert editor._preview_index == 0
    assert second_cycle != first_cycle
    combined = first_cycle + second_cycle
    for first, second in zip(combined, combined[1:], strict=False):
        if first.isdigit() and second.isdigit():
            assert first != second
    assert not editor.has_pending_design()
    assert stream_document.project.model_dump(mode="json") == before


def test_question_button_opens_participant_screens_at_recall(qtbot, monkeypatch, stream_document):
    from fpvs_studio.gui import attentional_blink_stream_designer as module

    _step, editor = _editor(qtbot, stream_document)
    opened = []

    def inspect(dialog):
        opened.append((dialog._document, dialog._condition_id, dialog.parentWidget()))
        assert dialog._page.question is not None
        assert dialog._page.phase.value == "post_condition"
        return 0

    monkeypatch.setattr(module.ConditionModifierDialog, "exec", inspect)
    editor.condition_table.selectRow(1)
    editor.question_button.click()
    assert opened == [
        (stream_document, stream_document.ordered_conditions()[1].condition_id, editor),
    ]


def test_removing_all_conditions_returns_to_empty_design_state(qtbot, stream_document):
    step, _editor_widget = _editor(qtbot, stream_document)
    for condition in list(stream_document.ordered_conditions()):
        stream_document.remove_condition(condition.condition_id)
    assert step.editor is None
    assert "Add a condition" in step.status_label.text()


def test_conditions_hide_oddball_word_editors_and_keep_questionnaire(qtbot, stream_document):
    step = ConditionSetupStep(stream_document)
    qtbot.addWidget(step)
    step.resize(1000, 560)
    step.show()
    QApplication.processEvents()
    assert not step.words_panel.isVisible()
    assert not step.modality_combo.isVisible()
    assert not step.presentation_button.isVisible()
    assert step.task_button.isVisible()
    assert not step.condition_list_hint.isVisible()
    assert "SOA 100 ms" in step.ab_stream_summary.text()
    assert step.stream_summary.entries[1][0].text() == "Intervening distractors"
    assert not step.ab_stream_summary.isVisible()
    assert "score T1 and T2 recall separately" in step.task_button.toolTip()
    assert not isinstance(step.condition_details_section, QFrame)
    assert step.add_condition_button.width() > step.duplicate_condition_button.width()
    assert step.duplicate_condition_button.y() == step.remove_condition_button.y()
    assert_visible_children_within_parent(step)


def test_character_height_updates_native_text_not_image_width(qtbot, stream_document):
    editor = AttentionalBlinkCharacterSizeEditor(stream_document)
    qtbot.addWidget(editor)
    editor.show()
    previous_image = stream_document.project.settings.presentation.defaults.image_geometry
    editor.character_height_edit.setText("1.4")
    editor.character_height_edit.editingFinished.emit()
    assert stream_document.project.settings.presentation.defaults.text_height.values == [1.4]
    assert stream_document.project.settings.presentation.defaults.image_geometry == previous_image
    assert not editor.width_degrees_spin.isVisible()
    assert not editor.full_screen_preview_button.isVisible()


def test_timing_rejects_rounded_character_intervals(qtbot, stream_document):
    editor = DisplaySettingsEditor(stream_document)
    qtbot.addWidget(editor)
    stream_document.update_display_settings(preferred_refresh_hz=144)
    report = editor.timing_report()
    assert not report.compatible
    assert report.errors
    stream_document.update_display_settings(preferred_refresh_hz=60)
    assert editor.timing_report().compatible
    assert not editor.base_hz_spin.isVisible()
    assert not editor.oddball_every_n_spin.isVisible()


def test_repeated_burst_timing_reports_t1_cadence_and_preserves_duration(
    qtbot, repeated_stream_document,
):
    editor = DisplaySettingsEditor(repeated_stream_document, editable=False)
    qtbot.addWidget(editor)
    editor.resize(1000, 590)
    editor.show()
    QApplication.processEvents()
    report = editor.timing_report()
    assert report.compatible
    assert report.oddball_every_n == 10
    assert report.requested_oddball_hz == 1
    assert report.realized_oddball_hz == 1
    assert editor._condition_duration_text(report.frames_per_cycle) == "condition 9.0 s"
    assert editor.summary_value_labels["oddball"].text() == "Every 10 stimuli (1 Hz)"
    label = editor.summary_layout.labelForField(editor.summary_value_labels["oddball"])
    assert label.text() == "T1 repetition"
    assert_visible_children_within_parent(editor)
    value = editor.summary_value_labels["oddball"]
    assert value.width() >= value.fontMetrics().horizontalAdvance(value.text())

    settings = repeated_stream_document.project.conditions[0].attentional_blink
    settings.target_interval_slots = 8
    editor.refresh()
    assert editor.timing_report().compatible
    assert editor.timing_report().requested_oddball_hz is None
    assert editor.summary_value_labels["oddball"].text() == "Varies by condition"
    settings.target_interval_slots = 20
    assert not editor.timing_report().compatible


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("size", [(1000, 590), (1328, 856)])
@pytest.mark.parametrize("repeated", [False, True])
def test_stream_design_fits_standalone_content_in_both_themes(
    qtbot,
    qapp,
    stream_document,
    dark,
    size,
    repeated,
):
    previous_palette = qapp.palette()
    qapp.setPalette(QPalette(QColor("#202124" if dark else "#f4f7fb")))
    try:
        if repeated:
            _use_repeated_targets(stream_document)
        step, editor = _editor(qtbot, stream_document)
        step.resize(*size)
        QApplication.processEvents()
        assert isinstance(editor, AttentionalBlinkStreamDesigner)
        assert (step.width(), step.height()) == size
        assert_visible_children_within_parent(step)
        assert editor.condition_table.horizontalScrollBar().maximum() == 0
        assert editor.condition_table.verticalScrollBar().maximum() == 0
        for row, condition in enumerate(stream_document.ordered_conditions()):
            field = editor.soa_edits[condition.condition_id]
            cell_rect = editor.condition_table.visualRect(
                editor.condition_table.model().index(row, 1)
            )
            field_rect = field.rect().translated(
                field.mapTo(editor.condition_table.viewport(), QPoint(0, 0))
            )
            assert cell_rect.contains(field_rect)
            assert abs(field_rect.center().y() - cell_rect.center().y()) <= 1
            assert field_rect.top() >= cell_rect.top() + 2
            assert field_rect.bottom() <= cell_rect.bottom() - 2
            assert field.height() >= field.minimumSizeHint().height()
        visible = editor.timeline.visible_slots()
        assert editor.timeline.slot_rect(visible.stop - 1).right() <= editor.timeline.width()
        assert all(index in visible for index in editor.timeline.target_pair_slots())
        for label in (
            editor.rate_caption, editor.rate_label, editor.cycle_summary, editor.separation_label,
            editor.base_order_label, editor.timeline_title, editor.burst_count_label,
        ):
            assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
        assert editor.shuffle_button.isVisible()
        assert editor.shuffle_button.width() >= editor.shuffle_button.sizeHint().width()
        for button in (editor.t1_color_button, editor.t2_color_button):
            assert button.isVisible()
            assert button.width() >= button.sizeHint().width()
            assert button.height() >= button.minimumSizeHint().height()
            assert not button.icon().isNull()
        assert editor.preview_caption.height() >= editor.preview_caption.heightForWidth(
            editor.preview_caption.width()
        )
        assert editor.rate_edit.isVisible()
        assert editor.rate_edit.height() >= editor.rate_edit.minimumSizeHint().height()
        for rate in (10, 20):
            editor.rate_edit.setText(str(rate))
            for edit, lag in zip(editor.soa_edits.values(), (1, 3, 5), strict=True):
                edit.setText(str(lag * 1000 / rate))
            QApplication.processEvents()
            assert not editor.validation_message()
            assert_visible_children_within_parent(step)
            for label in (editor.rate_caption, editor.rate_label, editor.cycle_summary,
                          editor.separation_label):
                assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
        editor.base_edit.setText("2")
        QApplication.processEvents()
        assert editor.validation_label.isVisible()
        assert_visible_children_within_parent(step)
        assert not step.apply_pending_design()
        qtbot.keyClick(editor.base_edit, Qt.Key.Key_Tab)
    finally:
        qapp.setPalette(previous_palette)


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("show_cross", [True, False])
@pytest.mark.parametrize("repeated", [False, True])
def test_all_stream_setup_steps_fit_default_window(
    qtbot, controller, stream_document, dark, show_cross, repeated,
):
    if repeated:
        _use_repeated_targets(stream_document)
    stream_document.update_fixation_settings(show_cross=show_cross)
    stream_document.save()
    controller.open_project(stream_document.project_root)
    window = controller.main_window
    qtbot.addWidget(window)
    palette = QPalette(window.palette())
    palette.setColor(QPalette.ColorRole.Window, QColor("#202124" if dark else "#f4f7fb"))
    window.setPalette(palette)
    # This is layout coverage; application-wide palette propagation is tested separately.
    window.setStyleSheet(studio_theme_stylesheet(palette))
    window.resize(1120, 820)
    window.show_setup_wizard(step_key="project")
    window.show()
    wizard = window.setup_wizard_page
    for step_key in (
        "project", "demographics", "conditions", "event_markers", "display",
        "image_size", "experiment", "session", "fixation", "tutorial", "review",
    ):
        wizard.open_wizard(step_key=step_key, allow_step_jumps=True)
        QApplication.processEvents()
        assert wizard._current_step_key() == step_key
        assert window.width() == 1120 and window.height() <= 820, step_key
        assert wizard.step_count_label.text() == f"Step {wizard._active_step_index + 1} of 11"
        assert wizard.step_count_label.isVisible()
        assert wizard.shell.title_label.alignment() & Qt.AlignmentFlag.AlignLeft
        assert not isinstance(wizard.step_workspace, QFrame)
        assert not isinstance(wizard.project_overview_editor.project_workspace, QFrame)
        assert wizard.image_size_step_surface.content is wizard.image_display_size_editor
        for card in (wizard.display_settings_card, wizard.session_settings_card):
            assert card.property("sectionCard") == "true"
            if card.isVisible():
                assert card.title_label.isVisible()
        surface = wizard.step_stack.currentWidget()
        if step_key == "experiment":
            assert wizard.native_timing_summary_label.isVisible()
            assert wizard.native_timing_summary_label.text()
            assert not wizard.runtime_settings_editor.isVisible()
        elif step_key == "display":
            assert wizard.runtime_settings_editor.isVisible()
            assert wizard.image_display_size_editor.calibration_card.isVisible()
            assert not wizard.runtime_settings_editor.timing_controls.isVisible()
        elif step_key == "session":
            assert wizard.session_structure_editor.isVisible()
            assert not wizard.runtime_settings_editor.isVisible()
        content = surface.content
        assert abs(content.mapTo(surface, content.rect().center()).x()
                   - surface.rect().center().x()) <= 2, step_key
        assert content.mapTo(surface, content.rect().topLeft()).y() == 8, step_key
        scroll = wizard.shell.page_container.scroll_area
        assert scroll.verticalScrollBar().maximum() == 0, step_key
        assert scroll.horizontalScrollBar().maximum() == 0, step_key
        assert_visible_children_within_parent(
            surface, allow_scroll_content=step_key in {"event_markers", "review"},
        )
        if step_key == "image_size":
            size_index = wizard._step_index_for_key("image_size")
            assert wizard.progress_step_labels[size_index].text() == "Character Size"
            assert surface.content.width() == surface.width()
            editor = wizard.image_display_size_editor
            assert editor.character_height_edit.isVisible()
            assert not editor.width_degrees_spin.isVisible()
            height_row = editor.character_height_edit.parentWidget()
            label = editor.form_layout.labelForField(height_row)
            assert isinstance(label, QLabel)
            assert label.alignment() & Qt.AlignmentFlag.AlignLeft
            assert editor.form_layout.labelForField(editor.viewing_distance_spin) is None
            assert not editor.viewing_distance_spin.isVisible()
        if step_key == "review":
            sections = {
                key: lines for key, _title, lines in wizard._review_checklist_sections()
            }
            assert "Letter distractors and target digits" in sections["conditions"][0]
            height = stream_document.project.settings.presentation.defaults.text_height
            assert sections["image_size"][0] == (
                f"Character height: {height.values[0]:g} visual degrees"
            )
            if repeated:
                assert sections["experiment"] == (
                    "10 Hz · 9 s bursts · T1 1 Hz · 6 T1 / 5 T2",
                )
            for label in wizard.review_checklist_container.findChildren(QLabel):
                if label.isVisible() and label.wordWrap():
                    assert label.height() >= label.heightForWidth(label.width()), label.text()


@pytest.mark.parametrize("minimum", [False, True])
@pytest.mark.parametrize("dark", [False, True])
def test_specialized_blink_dialog_fits_and_preserves_cancelled_stream(
    qtbot, qapp, stream_document, dark, minimum,
):
    original = stream_document.project.model_dump_json()
    palette = qapp.palette()
    qapp.setPalette(QPalette(QColor("#202124" if dark else "#f4f7fb")))
    try:
        step = ConditionSetupStep(stream_document)
        qtbot.addWidget(step)
        dialog = AttentionalBlinkDialog(
            stream_document, condition_id=step.selected_condition_id(), parent=step,
        )
        if minimum:
            dialog.resize(1024, 620)
        expected = (1024, 620) if minimum else (
            1080, min(720, step.screen().availableGeometry().height() - 44),
        )
        dialog.show()
        qtbot.waitExposed(dialog)
        assert (dialog.width(), dialog.height()) == expected
        assert dialog.frameGeometry().height() <= dialog.screen().availableGeometry().height()
        editor = dialog.editor
        assert not editor.question_button.isVisible()
        assert_visible_children_within_parent(dialog)
        assert editor.condition_table.horizontalScrollBar().maximum() == 0
        assert editor.condition_table.verticalScrollBar().maximum() == 0
        first_soa = next(iter(editor.soa_edits.values()))
        first_soa.setText("250")
        dialog.accept()
        QApplication.processEvents()
        assert editor.validation_label.isVisible() and dialog.buttons.isVisible()
        assert_visible_children_within_parent(dialog)
        first_soa.setText("100")
        editor.bursts_per_soa_spin.setValue(21)
        editor.preview_button.click()
        assert editor.preview_timer.isActive()
        dialog.reject()
        assert not editor.preview_timer.isActive()
        assert stream_document.project.model_dump_json() == original
    finally:
        qapp.setPalette(palette)


def test_specialized_blink_design_validates_applies_and_opens_selected_recall(
    qtbot, stream_document, monkeypatch,
):
    from fpvs_studio.gui.condition_modifier_dialog import ConditionModifierDialog

    step = ConditionSetupStep(stream_document)
    qtbot.addWidget(step)
    step.resize(1000, 560)
    step.show()
    QApplication.processEvents()
    assert step.add_special_button.isVisible()
    assert [a for a in step.add_special_button.menu().actions() if a.isVisible()] == [
        step.edit_blink_action, step.recall_action,
    ]
    second = stream_document.ordered_conditions()[1].condition_id
    initial = stream_document.project.model_dump_json()

    def design(dialog):
        editor = dialog.editor
        assert editor.selected_condition_id == step.selected_condition_id()
        editor.condition_table.selectRow(1)
        editor.bursts_per_soa_spin.setValue(21)
        editor.soa_edits[second].setText("250")
        dialog.accept()
        assert not dialog.result() and editor.validation_message()
        assert stream_document.project.model_dump_json() == initial
        editor.soa_edits[second].setText("200")
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(AttentionalBlinkDialog, "exec", design)
    step.edit_blink_action.trigger()
    assert step.selected_condition_id() == second
    assert stream_document.project.settings.session.block_count == 21
    stream_document.save()
    reopened = ProjectDocument.open_existing(stream_document.project_root)
    assert reopened.get_condition(second).attentional_blink.soa_ms == 200
    assert reopened.project.settings.session.block_count == 21
    opened = []

    def questions(dialog):
        opened.append((dialog._condition_id, dialog._page.question is not None))
        return 0

    monkeypatch.setattr(ConditionModifierDialog, "exec", questions)
    step.recall_action.trigger()
    assert opened == [(second, True)]
