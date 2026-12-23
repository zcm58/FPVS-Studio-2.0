"""Exercise the setup lock through Home, authorization, and saving."""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QDialog
from tests.gui.helpers import (
    assert_visible_children_within_parent,
    open_created_project,
    prepare_compile_ready_project,
)

from fpvs_studio.core.serialization import load_project_file
from fpvs_studio.core.setup_lock import read_setup_lock
from fpvs_studio.gui import main_window as main_window_module
from fpvs_studio.gui.setup_passcode_dialog import SetupPasscodeDialog


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_home_setup_lock_workflow(qtbot, controller, tmp_path, monkeypatch, background):
    controller.save_recording_companion(False, "", "")
    document, window = open_created_project(controller, qtbot, tmp_path, "Fear detection pilot")
    prepare_compile_ready_project(window, tmp_path / "images")
    qtbot.waitUntil(lambda: window._session_seed_ready)

    home = window.home_page
    home.setPalette(QPalette(QColor(background)))
    window.resize(760, 520)
    window.show()
    QApplication.processEvents()
    assert home.project_icon.isVisible()
    assert home.findChild(QDialog, "setup_passcode_dialog") is None
    assert_visible_children_within_parent(home)

    # Exercise real checkpoint and credential persistence without a nested progress dialog.
    monkeypatch.setattr(window._study_versions, "_work", lambda _label, work: work())
    recovery = Mock()
    monkeypatch.setattr(window._setup_lock, "show_recovery_code", recovery)
    passcode_prompts = []
    cancel_lock = True
    passcode = "012345"

    def enter_passcode(dialog):
        passcode_prompts.append(dialog.windowTitle())
        if dialog.windowTitle() == "Lock Setup":
            if cancel_lock:
                return QDialog.DialogCode.Rejected
            qtbot.keyClicks(dialog.entry, passcode)
            dialog.submit_button.click()
            assert dialog.submit_button.text() == "Set Passcode to Lock This Experiment"
            qtbot.keyClicks(dialog.entry, passcode)
            dialog.submit_button.click()
        elif dialog.windowTitle() == "Change Passcode":
            qtbot.keyClicks(dialog.entry, passcode)
            dialog.submit_button.click()
            qtbot.keyClicks(dialog.entry, "543210")
            dialog.submit_button.click()
            qtbot.keyClicks(dialog.entry, "543210")
            dialog.submit_button.click()
        elif passcode_prompts.count("Unlock Setup") == 1:
            qtbot.keyClicks(dialog.entry, "654321")
            dialog.submit_button.click()
            assert "incorrect" in dialog.error.text()
            dialog.reject()
        else:
            qtbot.keyClicks(dialog.entry, passcode)
            dialog.submit_button.click()
        return dialog.result()

    monkeypatch.setattr(SetupPasscodeDialog, "exec", enter_passcode)
    window.show_setup_wizard(step_key="review")
    wizard = window.setup_wizard_page
    assert wizard.review_lock_button.isVisible()
    assert wizard.review_change_passcode_button.isHidden()
    wizard.review_lock_button.click()
    assert read_setup_lock(document.project_root) is None
    assert window.main_stack.currentWidget() is wizard
    cancel_lock = False
    wizard.review_lock_button.click()

    lock = read_setup_lock(document.project_root)
    assert lock is not None and lock.has_passcode
    recovery.assert_called_once()
    assert home.setup_lock_label.isVisible()
    assert home.edit_setup_button.text() == "Unlock Setup…"
    assert home.project_icon.isVisible()
    assert home.launch_button.isEnabled()
    for size in ((760, 520), (1120, 640)):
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
    assert passcode_prompts == ["Lock Setup", "Lock Setup"]

    home.edit_setup_button.click()
    assert window.main_stack.currentWidget() is home
    assert document.setup_edit_authorization is None
    assert passcode_prompts[-1] == "Unlock Setup"

    home.edit_setup_button.setFocus()
    qtbot.keyClick(home.edit_setup_button, Qt.Key.Key_Space)
    assert window.main_stack.currentWidget() is wizard
    assert document.setup_edit_authorization is not None
    assert passcode_prompts.count("Unlock Setup") == 2
    window.show_setup_wizard(step_key="conditions")
    assert wizard.review_change_passcode_button.isHidden()

    window.show_setup_wizard(step_key="review")
    assert wizard.review_change_passcode_button.isVisible()
    assert wizard.review_lock_button.isHidden()
    assert_visible_children_within_parent(wizard.navigation_row)
    wizard.review_change_passcode_button.click()
    assert passcode_prompts[-1] == "Change Passcode"
    assert document.setup_edit_authorization is not None
    assert recovery.call_count == 2
    passcode = "543210"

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
    assert home.edit_setup_button.text() == "Unlock Setup…"
    assert home.launch_button.isEnabled()
    launch_error.reset_mock()
    home.launch_button.click()
    display.assert_called_once()
    launch_error.assert_not_called()

    home.edit_setup_button.click()
    assert window.main_stack.currentWidget() is wizard
    assert document.setup_edit_authorization is not None
