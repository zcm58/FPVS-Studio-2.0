"""Exercise the setup lock through Home, authorization, and saving."""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit, QPushButton
from tests.gui.helpers import (
    assert_visible_children_within_parent,
    open_created_project,
    prepare_compile_ready_project,
)

from fpvs_studio.core.serialization import load_project_file
from fpvs_studio.core.setup_lock import read_setup_lock
from fpvs_studio.gui import main_window as main_window_module
from fpvs_studio.gui.event_markers_dialog import EventMarkersDialog
from fpvs_studio.gui.setup_passcode_dialog import SetupPasscodeDialog


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_home_setup_lock_workflow(qtbot, controller, tmp_path, monkeypatch, background):
    controller.save_recording_companion(False, "", "")
    document, window = open_created_project(controller, qtbot, tmp_path, "Fear detection pilot")
    prepare_compile_ready_project(window, tmp_path / "images")
    assert window.save_project(completed_setup=True)
    qtbot.waitUntil(lambda: window._session_seed_ready)

    home = window.home_page
    home.setPalette(QPalette(QColor(background)))
    window.resize(760, 520)
    window.show()
    QApplication.processEvents()
    assert home.lock_setup_button.isVisible()
    assert_visible_children_within_parent(home)

    # Exercise real checkpoint and credential persistence without a nested progress dialog.
    monkeypatch.setattr(window._study_versions, "_work", lambda _label, work: work())
    recovery = Mock()
    monkeypatch.setattr(window._setup_lock, "show_recovery_code", recovery)
    passcode_prompts = []

    def enter_passcode(dialog):
        passcode_prompts.append(dialog.windowTitle())
        if dialog.windowTitle() == "Lock Setup":
            qtbot.keyClicks(dialog.entry, "012345")
            dialog.submit_button.click()
            assert dialog.submit_button.text() == "Set Passcode to Lock This Experiment"
            qtbot.keyClicks(dialog.entry, "012345")
            dialog.submit_button.click()
        elif len(passcode_prompts) == 2:
            dialog.reject()
        else:
            qtbot.keyClicks(dialog.entry, "012345")
            dialog.submit_button.click()
        return dialog.result()

    monkeypatch.setattr(SetupPasscodeDialog, "exec", enter_passcode)
    qtbot.mouseClick(home.lock_setup_button, Qt.MouseButton.LeftButton)

    lock = read_setup_lock(document.project_root)
    assert lock is not None and lock.has_passcode
    recovery.assert_called_once()
    assert home.setup_lock_label.isVisible()
    assert home.edit_setup_button.text() == "View Setup"
    assert not home.lock_setup_button.isVisible()
    assert home.launch_button.isEnabled()
    for size in ((760, 520), (1120, 720)):
        window.resize(*size)
        QApplication.processEvents()
        assert window.size().toTuple() == size
        assert_visible_children_within_parent(home)

    saved = load_project_file(document.project_file_path)
    original_seed = saved.settings.session.session_seed
    transient_seed = 124 if original_seed == 123 else 123
    document._replace_session_seed_without_dirty(transient_seed)
    document.update_manual_removed_electrodes("0007", ("Cz",))
    document.save()
    after_prefill = load_project_file(document.project_file_path)
    assert after_prefill.manual_removed_electrodes["0007"] == ["CZ"]
    assert after_prefill.settings.session.session_seed == original_seed
    assert document.project.settings.session.session_seed == transient_seed
    assert read_setup_lock(document.project_root) == lock
    excluded = {"meta", "manual_removed_electrodes"}
    assert after_prefill.model_dump(exclude=excluded) == saved.model_dump(exclude=excluded)

    display = Mock()
    launch_error = Mock()
    monkeypatch.setattr(main_window_module, "choose_experiment_display", display)
    monkeypatch.setattr(main_window_module, "_show_error_dialog", launch_error)
    home.launch_button.click()
    display.assert_called_once()
    launch_error.assert_not_called()
    assert passcode_prompts == ["Lock Setup"]

    read_only_views = []

    def review_dialog(dialog):
        assert dialog.windowTitle() == "View Setup"
        summary = dialog.findChild(QPlainTextEdit)
        assert summary is not None and summary.isReadOnly()
        assert summary.toPlainText()
        if not read_only_views:
            opener = dialog.findChild(QPushButton, "locked_setup_event_markers")
            assert opener is not None
            opener.click()
            markers = dialog.findChild(EventMarkersDialog)
            assert markers is not None
            assert markers.editor.discard_button.isHidden()
            assert markers.editor.oddball.isReadOnly()
            assert not markers.editor.every_image.isEnabled()
            assert not markers.editor.fixation_enabled.isEnabled()
            markers.reject()
        read_only_views.append(summary.toPlainText())
        return QDialog.DialogCode.Rejected if len(read_only_views) == 1 else (
            QDialog.DialogCode.Accepted
        )

    monkeypatch.setattr(QDialog, "exec", review_dialog)
    home.edit_setup_button.click()
    assert window.main_stack.currentWidget() is home
    assert document.setup_edit_authorization is None
    assert passcode_prompts == ["Lock Setup"]

    home.edit_setup_button.click()
    assert window.main_stack.currentWidget() is home
    assert document.setup_edit_authorization is None
    assert passcode_prompts == ["Lock Setup", "Unlock Setup"]

    home.edit_setup_button.click()
    assert document.setup_edit_authorization is not None
    wizard = window.setup_wizard_page
    assert window.main_stack.currentWidget() is wizard
    assert passcode_prompts == ["Lock Setup", "Unlock Setup", "Unlock Setup"]

    condition_id = document.project.conditions[0].condition_id
    document.update_condition_timing(presentation_counts={condition_id: 2})
    display.reset_mock()
    window.launch_session()
    display.assert_not_called()
    assert launch_error.call_args.args[1] == "Launch Blocked"
    assert "Save and relock" in str(launch_error.call_args.args[2])

    window.show_setup_wizard(step_key="review")
    assert wizard.review_save_button.text() == "Save and Relock"
    wizard.review_save_button.click()
    assert window.main_stack.currentWidget() is home
    assert document.setup_edit_authorization is None
    saved_lock = read_setup_lock(document.project_root)
    assert saved_lock is not None and saved_lock.version_id != lock.version_id
    assert home.edit_setup_button.text() == "View Setup"
    assert home.launch_button.isEnabled()
    launch_error.reset_mock()
    home.launch_button.click()
    display.assert_called_once()
    launch_error.assert_not_called()
