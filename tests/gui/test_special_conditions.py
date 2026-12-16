"""Special conditions use the normal Setup document and remain safe to edit."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from tests.gui.helpers import assert_visible_children_within_parent

from fpvs_studio.core.special_conditions import ExplicitDetection, detection_trials
from fpvs_studio.gui.condition_timing_table import ConditionTimingTable
from fpvs_studio.gui.design_system import contrast_ratio, resolve_studio_theme
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.review_flow_model import build_flow
from fpvs_studio.gui.setup_wizard_page import SetupWizardPage
from fpvs_studio.gui.special_condition_dialog import ExplicitDetectionDialog
from fpvs_studio.gui.window_helpers import _launcher_readiness_report


@pytest.mark.parametrize("size", [(720, 520), (810, 610)])
@pytest.mark.parametrize("color", ["#f3f6f8", "#202124"])
def test_editor_bounds_and_recovery(qtbot, color, size):
    parent = QWidget()
    qtbot.addWidget(parent)
    palette = QPalette(parent.palette())
    palette.setColor(QPalette.ColorRole.Window, QColor(color))
    parent.setPalette(palette)
    dialog = ExplicitDetectionDialog(parent)
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    QApplication.processEvents()
    assert (dialog.palette().color(QPalette.ColorRole.Window).lightness() < 128) == (
        color == "#202124"
    )
    theme = resolve_studio_theme(dialog.palette())
    caption = next(item for item in dialog.findChildren(QLabel) if item.text() == "Total trials")
    assert contrast_ratio(caption.palette().windowText().color().name(), color) >= 4.5
    image = dialog.preview.grab().toImage()
    scale = image.devicePixelRatio()
    assert any(
        image.pixelColor(x, int(26 * scale)).name() == theme.surface_alt.lower()
        for x in range(image.width())
    )
    assert dialog.design == ExplicitDetection(trial_seed=dialog.design.trial_seed)
    assert "340 base" in dialog.summary.text()
    assert dialog.preview.isVisible()
    assert dialog.width() == size[0] and dialog.height() == size[1]
    assert_visible_children_within_parent(dialog)
    dialog.numbers["trials"].setValue(41)
    assert dialog.design.target_trials == 20
    assert dialog.order_preview.next.isVisible()
    dialog.numbers["trials"].setValue(19)
    assert not dialog.apply.isEnabled()
    QApplication.processEvents()
    assert "cannot exceed" in dialog.error.text()
    assert contrast_ratio(dialog.error.palette().windowText().color().name(), color) >= 4.5
    assert dialog.preview.isVisible() and dialog.order_preview.hint.isVisible()
    assert "19" in dialog.order_preview.hint.text()
    dialog.numbers["trials"].setValue(20)
    dialog.numbers["images_per_trial"].setValue(3)
    assert not dialog.apply.isEnabled()
    assert dialog.position_hint.isVisible()
    assert "3" in dialog.position_hint.text()
    assert len(dialog.order_preview.order) == 20
    dialog.numbers["oddball_position"].setValue(2)
    dialog.options["keyboard"].setChecked(False)
    dialog.options["mouse"].setChecked(False)
    assert not dialog.apply.isEnabled()
    dialog.options["gamepad"].setChecked(True)
    before = dialog.order_preview.order
    dialog.question.setText("   ")
    assert not dialog.apply.isEnabled()
    assert dialog.preview.isVisible() and dialog.order_preview.order == before
    assert dialog.design is None and not dialog.order_preview.shuffle.isEnabled()
    dialog.question.setText("Did you see the target?")
    assert dialog.design.gamepad and dialog.apply.isEnabled()
    assert_visible_children_within_parent(dialog)


def test_numbered_order_matches_planner_and_retains_shuffle(qtbot, monkeypatch):
    parent = QWidget()
    qtbot.addWidget(parent)
    initial = ExplicitDetection(trials=43, target_trials=11, trial_seed=389)
    dialog = ExplicitDetectionDialog(parent, initial)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    preview = dialog.order_preview
    assert preview.order == initial.trial_order()
    assert preview.next.isEnabled() and not preview.previous.isEnabled()
    plan = list(detection_trials(initial, ["base"], ["fear"], image_seed=8))
    for start in (0, 40):
        for cell, trial in zip(preview.cells, plan[start:], strict=False):
            assert int(cell.text()) == trial.number
            role = "With oddball" if trial.oddball_position else "All base"
            assert cell.property("trialRole") == ("oddball" if trial.oddball_position else "base")
            assert cell.accessibleName() == f"Trial {trial.number} · {role}"
        if not start:
            preview.next.click()
    assert not preview.next.isEnabled()
    assert preview.cells[3].property("trialRole") is None
    assert not preview.cells[3].text() and not preview.cells[3].toolTip()
    preview.previous.click()
    assert preview.cells[0].text() == "1"

    monkeypatch.setattr("fpvs_studio.gui.special_condition_dialog.randbelow", lambda _: 389)
    preview.shuffle.click()
    changed = preview.order
    assert changed != initial.trial_order() and sum(changed) == 11
    dialog.options["shuffle_images"].click()
    dialog.question.setText("Was there a fearful face?")
    assert preview.order == changed
    dialog.options["shuffle_trials"].click()
    assert not preview.shuffle.isEnabled()
    assert preview.order == initial.model_copy(update={"shuffle_trials": False}).trial_order()
    dialog.options["shuffle_trials"].click()
    assert preview.order == changed
    restored = ExplicitDetection.model_validate_json(dialog.design.model_dump_json())
    assert restored.trial_order() == changed
    dialog.cancel.click()
    assert initial.trial_seed == 389


def test_trial_order_extremes_and_last_page(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = ExplicitDetectionDialog(parent, ExplicitDetection(trials=1000, target_trials=0))
    qtbot.addWidget(dialog)
    dialog.resize(720, 520)
    dialog.show()
    QApplication.processEvents()
    preview = dialog.order_preview
    assert not any(preview.order) and not preview.shuffle.isEnabled()
    for _ in range(24):
        preview.next.click()
    QApplication.processEvents()
    assert preview.cells[-1].text() == "1000"
    assert preview.range_label.text() == "961–1000"
    for widget in (preview.range_label, preview.shuffle, dialog.options["shuffle_trials"]):
        assert widget.width() >= widget.sizeHint().width(), widget.text()
    assert preview.cells[-1].width() >= preview.cells[-1].fontMetrics().horizontalAdvance("1000")
    dialog.numbers["target_trials"].setValue(1000)
    assert all(preview.order) and not preview.shuffle.isEnabled()
    assert preview.cells[-1].accessibleName() == "Trial 1000 · With oddball"
    assert_visible_children_within_parent(dialog)
    dialog.numbers["target_trials"].setValue(7)
    dialog.numbers["trials"].setValue(31)
    assert sum(preview.order) == 7 and len(preview.order) == 31
    assert not preview.next.isVisible() and preview.cells[0].text() == "1"
    assert preview.shuffle.isEnabled()


def test_tab_order_and_reshuffle_in_long_study(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    initial = ExplicitDetection(trials=83, question="Was the target present? " * 16)
    dialog = ExplicitDetectionDialog(parent, initial)
    qtbot.addWidget(dialog)
    dialog.resize(720, 520)
    dialog.show()
    QApplication.processEvents()
    preview = dialog.order_preview
    preview.next.click()
    assert dialog.question.toolTip() == initial.question
    assert dialog.question.cursorPosition() == 0
    controls = [
        *dialog.numbers.values(), dialog.options["shuffle_images"],
        dialog.options["show_fixation"], preview.previous, preview.next,
        dialog.options["shuffle_trials"], preview.shuffle, dialog.question,
        dialog.options["keyboard"], dialog.options["mouse"], dialog.options["gamepad"],
        dialog.cancel, dialog.apply,
    ]
    controls[0].setFocus()
    for current, following in zip(controls, controls[1:], strict=False):
        qtbot.keyClick(current, Qt.Key.Key_Tab)
        assert dialog.focusWidget() is following
    before = preview.order
    qtbot.keyClick(preview.shuffle, Qt.Key.Key_Space)
    assert preview.order != before and preview.start == 40
    assert dialog.design.question == initial.question
    assert_visible_children_within_parent(dialog)


@pytest.mark.parametrize("mixed", [False, True])
def test_add_edit_cancel_and_reopen(qtbot, tmp_path, monkeypatch, mixed):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Detection")
    document.update_display_settings(preferred_refresh_hz=60)
    document.update_fixation_settings(show_cross=True)
    if mixed:
        ordinary = document.create_condition(name="Ordinary images")
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.resize(1120, 820)
    wizard.show()
    wizard.open_wizard(step_key="conditions", allow_step_jumps=True)
    step = wizard.condition_setup_step
    assert step.add_special_button.isVisible()
    monkeypatch.setattr(ExplicitDetectionDialog, "exec", lambda self: 0)
    step.add_detection_action.trigger()
    assert len(document.project.conditions) == int(mixed)
    monkeypatch.setattr(ExplicitDetectionDialog, "exec", lambda self: 1)
    step.add_detection_action.trigger()
    QApplication.processEvents()
    key = step.selected_condition_id()
    assert key
    recipe = document.get_condition(key).special_condition
    assert recipe == ExplicitDetection(trial_seed=recipe.trial_seed)
    assert not step.modality_combo.isVisible()
    assert step.edit_detection_button.isVisible()
    assert_visible_children_within_parent(step)
    assert document.project.settings.fixation_task.show_cross
    edited = ExplicitDetection(trials=20, target_trials=5, images_per_trial=7, trial_seed=23,
                               oddball_position=4, show_fixation=True, gamepad=True,
                               question="Was a face smiling?", shuffle_images=False)

    def apply_edit(dialog):
        dialog.design = edited
        return 1

    monkeypatch.setattr(ExplicitDetectionDialog, "exec", apply_edit)
    step.edit_detection_button.click()
    assert document.get_condition(key).special_condition == edited
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert reopened.get_condition(key).special_condition == edited
    assert reopened.project.schema_version.value == "1.18.0"
    assert _launcher_readiness_report(reopened, refresh_hz=60).status_label == "Setup only"
    table = ConditionTimingTable(reopened)
    qtbot.addWidget(table)
    assert table.cycle_spins[key].text() == "20 trials"
    assert not table.cycle_spins[key].isEnabled()
    assert table.duration_labels[key].text() == "23.333333 s"
    if mixed:
        assert reopened.get_condition(ordinary).special_condition is None
        assert table.cycle_spins[ordinary].isEnabled()
    flow = build_flow(reopened.project)
    rows = [row for group in flow.groups for row in group.rows if row.condition_id == key]
    assert len(rows) == 1
    assert "20 × 7" in rows[0].stream.detail
    assert edited.question in rows[0].stream.tooltip
    clone = reopened.duplicate_condition(key)
    assert reopened.get_condition(clone).special_condition == edited
