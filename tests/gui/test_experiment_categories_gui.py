"""Category-specific Conditions, presentation, and external save behavior."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox
from tests.gui.helpers import ImmediateProgressTask, open_created_project

from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.serialization import load_project_file
from fpvs_studio.gui.condition_setup_step import ConditionSetupStep
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.runtime_settings_page import DisplaySettingsEditor


@pytest.fixture
def ab_document(tmp_path):
    return ProjectDocument.create_new(
        parent_dir=tmp_path, project_name="Letter targets",
        experiment_category=ExperimentCategory.ATTENTIONAL_BLINK,
    )


def test_ab_conditions_hide_oddball_only_choices_and_image_pickers(qtbot, ab_document):
    widget = ConditionSetupStep(ab_document)
    qtbot.addWidget(widget)
    widget.resize(1000, 440)
    widget.show()
    assert widget.modality_combo.isHidden()
    assert widget.presentation_mode_row.isHidden()
    assert widget.all_conditions_section.isHidden()
    assert widget.sources_row.isHidden()
    assert not widget.condition_name_edit.isHidden()
    assert not widget.task_button.isHidden()


def test_legacy_separation_cancel_preserves_document(qtbot, ab_document, monkeypatch):
    legacy = ab_document.project.conditions[0].model_copy(update={
        "condition_id": "old-oddball", "name": "Old oddball",
        "attentional_blink": None, "t2_stimulus_set_id": None,
    }, deep=True)
    ab_document.project.conditions[:] = [ab_document.project.conditions[0], legacy]
    widget = ConditionSetupStep(ab_document)
    qtbot.addWidget(widget)
    widget.resize(1040, 560)
    widget.show()
    QApplication.processEvents()
    assert not widget.separate_conditions_button.isHidden()
    assert widget.add_special_button.isHidden()
    notice = widget.condition_list_hint.text()
    assert "incompatible conditions" in notice
    widget._select_condition(legacy.condition_id)
    QApplication.processEvents()
    assert widget.condition_list_hint.isVisible()
    assert widget.condition_list_hint.text() == notice
    assert widget.condition_list_hint.height() >= widget.condition_list_hint.heightForWidth(
        widget.condition_list_hint.width()
    )
    before = ab_document.project.model_dump()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Cancel)
    monkeypatch.setattr(
        "fpvs_studio.gui.condition_setup_step.separate_legacy_mixed_project",
        lambda *args: pytest.fail("Cancel must not copy or save any files"),
    )
    widget.separate_conditions_button.click()
    assert ab_document.project.model_dump() == before


def test_legacy_separation_adopts_saved_ab_experiment(qtbot, ab_document, monkeypatch):
    legacy = ab_document.project.conditions[0].model_copy(update={
        "condition_id": "old-oddball", "name": "Old oddball",
        "attentional_blink": None, "t2_stimulus_set_id": None,
    }, deep=True)
    ab_document.project.conditions[:] = [ab_document.project.conditions[0], legacy]
    widget = ConditionSetupStep(ab_document)
    qtbot.addWidget(widget)
    widget.show()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(
        "fpvs_studio.gui.condition_setup_step.ProgressTask", ImmediateProgressTask,
    )
    with qtbot.waitSignal(ab_document.saved, timeout=1000):
        widget.separate_conditions_button.click()
    assert widget._active_task is None
    assert not ab_document.dirty
    assert len(ab_document.project.conditions) == 1
    assert ab_document.project.conditions[0].attentional_blink is not None
    assert load_project_file(ab_document.project_file_path) == ab_document.project
    assert widget.separate_conditions_button.isHidden()
    sibling_files = [
        path for path in ab_document.project_root.parent.glob("*/project.json")
        if path != ab_document.project_file_path
    ]
    assert len(sibling_files) == 1
    sibling = load_project_file(sibling_files[0])
    assert sibling.experiment_category == ExperimentCategory.FPVS_ODDBALL


@pytest.mark.parametrize("accept", [False, True])
def test_legacy_oddball_t2_cleanup_requires_explicit_choice(
    qtbot, sample_project, sample_project_root, monkeypatch, accept,
):
    sample_project.conditions[0].t2_stimulus_set_id = (
        sample_project.conditions[0].oddball_stimulus_set_id
    )
    document = ProjectDocument(project_root=sample_project_root, project=sample_project)
    widget = ConditionSetupStep(document)
    qtbot.addWidget(widget)
    widget.show()
    assert widget.separate_conditions_button.text() == "Clear unused T2 assignments..."
    assert not widget.separate_conditions_button.isHidden()
    before = document.project.model_dump()
    monkeypatch.setattr(
        QMessageBox, "question",
        lambda *args: (
            QMessageBox.StandardButton.Yes if accept else QMessageBox.StandardButton.Cancel
        ),
    )
    widget.separate_conditions_button.click()
    expected = before
    if accept:
        expected["conditions"][0]["t2_stimulus_set_id"] = None
        expected["meta"]["updated_at"] = document.project.meta.updated_at
        assert document.dirty
        assert widget.separate_conditions_button.isHidden()
    assert document.project.model_dump() == expected




def test_ab_timing_uses_target_pair_language_and_design_owns_cadence(qtbot, ab_document):
    widget = DisplaySettingsEditor(ab_document)
    qtbot.addWidget(widget)
    widget.show()
    assert widget.base_hz_spin.isHidden()
    assert widget.oddball_every_n_spin.isHidden()
    assert "oddball" not in widget.timing_summary_label.text().casefold()
    assert "10" in widget.timing_summary_label.text()


@pytest.mark.parametrize("worker", ["source_import", "readiness"])
def test_changing_experiments_waits_for_image_workers(
    qtbot, controller, tmp_path, monkeypatch, worker,
):
    _document, window = open_created_project(controller, qtbot, tmp_path, "Worker Guard")
    wizard = window.setup_wizard_page
    notices = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: notices.append(args[2]))
    monkeypatch.setattr(
        QMessageBox, "question",
        lambda *args: pytest.fail("Discard cannot destroy a widget with an active image worker"),
    )
    owner, method = (
        (wizard.condition_setup_step, "is_busy") if worker == "source_import"
        else (wizard, "_condition_image_task_active")
    )
    monkeypatch.setattr(owner, method, lambda: True)
    assert not window.maybe_save_changes()
    assert len(notices) == 1
    monkeypatch.setattr(owner, method, lambda: False)


@pytest.mark.parametrize("size", [(760, 500), (800, 500)])
@pytest.mark.parametrize("dark", [False, True])
def test_creation_separates_blink_from_oddball_and_disabled_standard_fpvs(qtbot, dark, size):
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QApplication
    from tests.gui.helpers import assert_visible_children_within_parent

    from fpvs_studio.gui.create_project_dialog import CreateProjectDialog

    dialog = CreateProjectDialog()
    qtbot.addWidget(dialog)
    dialog.setPalette(QPalette(QColor("#202124" if dark else "#f4f7fb")))
    dialog.resize(*size)
    dialog.show()
    dialog.manual_button.click()
    QApplication.processEvents()
    assert (dialog.width(), dialog.height()) == size
    assert set(dialog.category_buttons) == {
        ExperimentCategory.FPVS, ExperimentCategory.FPVS_ODDBALL,
    }
    standard = dialog.category_buttons[ExperimentCategory.FPVS]
    assert standard.text() == "Standard FPVS\n(Coming Soon)"
    assert not standard.isEnabled()
    oddball = dialog.category_buttons[ExperimentCategory.FPVS_ODDBALL]
    assert oddball.text().splitlines()[0] == "FPVS-Oddball"
    assert oddball.isEnabled()
    assert standard.geometry().right() < oddball.geometry().left()
    assert standard.y() == oddball.y()
    assert standard.height() == oddball.height()
    assert_visible_children_within_parent(dialog)
    for button in dialog.category_buttons.values():
        assert button.isVisible()
        assert button.height() >= button.minimumSizeHint().height()
        assert button.height() >= button.fontMetrics().height() * len(button.text().splitlines())
        assert max(button.fontMetrics().horizontalAdvance(line)
                   for line in button.text().splitlines()) + 12 <= button.width()
    for category in (
        ExperimentCategory.FPVS, ExperimentCategory.ATTENTIONAL_BLINK,
        ExperimentCategory.COGNITIVE_LOAD_FPVS,
    ):
        dialog.select_category(category)
        dialog.accept()
        assert dialog.category_stack.currentWidget() is dialog.category_page
        assert dialog.category_button_group.checkedButton() is None

    assert dialog.specialized_button.isVisible()
    assert dialog.specialized_button.width() >= dialog.specialized_button.sizeHint().width()
    assert dialog.blink_action in dialog.specialized_button.menu().actions()
    dialog.blink_action.trigger()
    assert dialog.category_stack.currentWidget() is dialog.details_page
    assert dialog.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
    assert "Attentional Blink" in dialog.category_summary_label.text()
    dialog.project_name_edit.setText("Letter stream")
    dialog.back_button.click()
    dialog.accept()
    assert dialog.category_stack.currentWidget() is dialog.category_page
    oddball.click()
    dialog.blink_action.trigger()
    dialog.back_button.click()
    assert oddball.isChecked() and dialog.experiment_category == ExperimentCategory.FPVS_ODDBALL
    dialog.accept()
    assert "FPVS-Oddball" in dialog.category_summary_label.text()
    assert dialog.project_name == "Letter stream"
    assert dialog.category_stack.currentWidget() is dialog.details_page
    assert dialog.experiment_category == ExperimentCategory.FPVS_ODDBALL
    assert_visible_children_within_parent(dialog)


def test_cognitive_load_uses_image_design_and_shared_condition_pairs(qtbot, tmp_path):
    from fpvs_studio.gui.design_setup_step import DesignSetupStep
    from fpvs_studio.gui.image_sources_editor import ImageSourcesEditor

    historical = ProjectDocument.create_new(
        parent_dir=tmp_path,
        project_name="Cognitive Load FPVS",
        experiment_category=ExperimentCategory.COGNITIVE_LOAD_FPVS,
    )
    document = ProjectDocument.open_existing(historical.project_root)
    assert document.project.experiment_category == ExperimentCategory.COGNITIVE_LOAD_FPVS
    conditions = ConditionSetupStep(document)
    qtbot.addWidget(conditions)
    conditions.resize(1000, 560)
    conditions.show()
    assert conditions.condition_list.count() == 6
    assert not conditions.task_button.isHidden()
    assert not conditions.modality_combo.isHidden()
    designer = DesignSetupStep(document)
    qtbot.addWidget(designer)
    assert isinstance(designer.editor, ImageSourcesEditor)
    assert designer.category_label.text() == "Cognitive Load FPVS"


def test_blink_shortcut_guards_the_open_project_and_creates_a_separate_stream(
    qtbot, controller, tmp_path, monkeypatch,
):
    from fpvs_studio.gui.create_project_dialog import CreateProjectDialog

    document, window = open_created_project(controller, qtbot, tmp_path, "Main study")
    step = window.setup_wizard_page.condition_setup_step
    project_before = document.project.model_dump_json()
    shortcut, = [action for action in step.add_special_button.menu().actions()
                 if action.isVisible() and action.text().startswith("Attentional Blink")]
    assert "new experiment" in shortcut.text()
    attempts = []

    def choose(dialog):
        attempts.append(dialog.experiment_category)
        assert dialog.category_stack.currentWidget() is dialog.details_page
        dialog.set_parent_directory(tmp_path)
        dialog.project_name_edit.setText("Separate letters")
        if len(attempts) > 1:
            dialog.accept()
        return dialog.result()

    monkeypatch.setattr(CreateProjectDialog, "exec", choose)
    with monkeypatch.context() as guarded:
        guarded.setattr(window, "maybe_save_changes", lambda: False)
        shortcut.trigger()
        assert not attempts
    shortcut.trigger()
    assert controller.main_window is window
    assert attempts == [ExperimentCategory.ATTENTIONAL_BLINK]
    assert document.project.model_dump_json() == project_before
    assert not (tmp_path / "Separate letters").exists()
    shortcut.trigger()
    target = controller.main_window
    assert target is not window
    qtbot.addWidget(target)
    qtbot.waitUntil(lambda: not window.isVisible())
    assert document.project.model_dump_json() == project_before
    assert target.document.project_root != document.project_root
    assert target.document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
    assert [c.attentional_blink.soa_ms for c in target.document.ordered_conditions()] == [
        100, 300, 500,
    ]
    assert target.document.project.settings.session.block_count == 24
    assert target.document.project.settings.protocol.base_hz == 10
    assert target.setup_wizard_page.condition_setup_step.edit_blink_action.isVisible()
