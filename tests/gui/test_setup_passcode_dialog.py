"""Registered visible coverage for the six-digit setup passcode dialog."""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QDialog, QLineEdit
from tests.gui.helpers import assert_visible_children_within_parent

from fpvs_studio.gui.components import apply_studio_reduce_motion
from fpvs_studio.gui.setup_passcode_dialog import SetupPasscodeDialog


def test_set_passcode_requires_matching_entries_and_explicit_submit(qtbot):
    save = Mock(return_value=None)
    dialog = SetupPasscodeDialog("Fear detection pilot", on_submit=save)
    qtbot.addWidget(dialog)
    dialog.show()

    assert dialog.entry.echoMode() is QLineEdit.EchoMode.Password
    assert not dialog.submit_button.isEnabled()
    qtbot.keyClicks(dialog.entry, "012345")
    assert dialog.isVisible()
    assert dialog.submit_button.text() == "Continue"
    save.assert_not_called()

    qtbot.keyPress(dialog.entry, Qt.Key.Key_Return)
    assert dialog.prompt.text() == "Confirm passcode"
    assert not dialog.entry.text()
    assert dialog.submit_button.text() == "Set Passcode to Lock This Experiment"
    assert not dialog.submit_button.isEnabled()

    qtbot.keyClicks(dialog.entry, "012346")
    qtbot.mouseClick(dialog.submit_button, Qt.MouseButton.LeftButton)
    assert dialog.error.text() == "Passcodes don’t match. Try again."
    assert not dialog.entry.text()
    save.assert_not_called()

    qtbot.keyClicks(dialog.entry, "012345")
    assert dialog.isVisible()
    save.assert_not_called()
    qtbot.mouseClick(dialog.submit_button, Qt.MouseButton.LeftButton)
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert not dialog.entry.text()
    save.assert_called_once_with("012345")


def test_unlock_keyboard_and_pointer_share_masked_input(qtbot):
    verify = Mock(side_effect=["Incorrect passcode.", None])
    dialog = SetupPasscodeDialog("Fear detection pilot", mode="unlock", verify=verify)
    qtbot.addWidget(dialog)
    dialog.show()

    qtbot.keyClick(dialog.entry, Qt.Key.Key_5, modifier=Qt.KeyboardModifier.KeypadModifier)
    assert dialog.entry.accessibleDescription() == "1 of 6 digits entered"
    assert dialog.key_buttons["5"]._feedback > 0
    qtbot.mouseClick(dialog.key_buttons["0"], Qt.MouseButton.LeftButton)
    assert dialog.entry.text() == "50"
    qtbot.keyPress(dialog.entry, Qt.Key.Key_Backspace)
    assert dialog.entry.text() == "5"
    qtbot.keyClicks(dialog.entry, "abc")
    assert dialog.entry.text() == "5"
    qtbot.keyClicks(dialog.entry, "01234")
    qtbot.keyPress(dialog.entry, Qt.Key.Key_Return)
    assert dialog.isVisible()
    assert dialog.error.text() == "Incorrect passcode."
    assert not dialog.entry.text()
    assert not dialog.submit_button.isEnabled()

    qtbot.keyClicks(dialog.entry, "054321")
    qtbot.mouseClick(dialog.submit_button, Qt.MouseButton.LeftButton)
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.passcode == "054321"


def test_recovery_is_an_explicit_alternative_to_unlock(qtbot):
    verify = Mock(return_value=None)
    dialog = SetupPasscodeDialog(
        "Fear detection pilot", mode="unlock", verify=verify, allow_recovery=True,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.mouseClick(dialog.recovery_button, Qt.MouseButton.LeftButton)
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert dialog.recovery_requested
    assert dialog.passcode is None
    verify.assert_not_called()


@pytest.mark.parametrize("scheme", (Qt.ColorScheme.Light, Qt.ColorScheme.Dark))
@pytest.mark.parametrize("size", ((430, 410), (460, 430)))
def test_confirmation_fits_in_both_themes(qtbot, qapp, scheme, size):
    original_palette = QPalette(qapp.palette())
    original_scheme = qapp.styleHints().colorScheme()
    original_motion = qapp.property("studioReduceMotion")
    try:
        qapp.styleHints().setColorScheme(scheme)
        apply_studio_reduce_motion(qapp, True)
        name = "Explicit Detection " * 12
        dialog = SetupPasscodeDialog(name.strip())
        qtbot.addWidget(dialog)
        dialog.resize(*size)
        dialog.show()
        qtbot.keyClicks(dialog.entry, "000005")
        key = dialog.key_buttons["5"]
        assert key._feedback == 1
        assert key._release.isActive()
        qtbot.keyPress(dialog.entry, Qt.Key.Key_Return)
        qtbot.keyClicks(dialog.entry, "111111")
        qtbot.mouseClick(dialog.submit_button, Qt.MouseButton.LeftButton)
        qapp.processEvents()

        assert dialog.size().toTuple() == size
        assert_visible_children_within_parent(dialog)
        assert dialog.prompt.fontMetrics().horizontalAdvance(dialog.prompt.text()) <= (
            dialog.prompt.width()
        )
        assert dialog.submit_button.fontMetrics().horizontalAdvance(dialog.submit_button.text()) < (
            dialog.submit_button.width()
        )
        assert dialog.error.height() >= dialog.error.fontMetrics().height()
        qtbot.waitUntil(lambda: key._feedback == 0)
    finally:
        qapp.styleHints().setColorScheme(original_scheme)
        qapp.setPalette(original_palette)
        qapp.setProperty("studioReduceMotion", original_motion)
