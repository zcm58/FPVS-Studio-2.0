"""Pairing setup stays independent of visits and uses the machine settings."""
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton
from tests.gui.helpers import assert_visible_children_within_parent, open_created_project

from fpvs_studio.gui import recording_companion_dialog as ui


def test_tools_pairing_and_installer(qtbot, controller, tmp_path, monkeypatch):
    _, window = open_created_project(controller, qtbot, tmp_path, "Companion Setup")
    assert window.recording_companion_action in window.tools_menu.actions()
    window.recording_companion_action.trigger()
    dialog = window.findChild(ui.RecordingCompanionDialog)
    assert dialog is not None and dialog.isVisible()
    dialog.tabs.setCurrentIndex(0)
    dialog.resize(dialog.minimumSizeHint())
    QApplication.processEvents()
    assert_visible_children_within_parent(dialog)
    destination = tmp_path / ui.INSTALLER_NAME
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: ("", ""))
    dialog.export.click()
    assert not destination.exists() and not dialog.install_status.text()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(destination), ""))
    dialog.export.click()
    qtbot.waitUntil(dialog.export.isEnabled)
    assert destination.read_bytes().startswith(b"MZ")
    assert str(destination) in dialog.install_status.text()
    dialog.tabs.setCurrentIndex(1)
    dialog.address.setText("incomplete")
    dialog.check.click()
    qtbot.waitUntil(dialog.check.isEnabled)
    assert "IPv4 address" in dialog.connection_status.text()
    dialog.address.setText("192.0.2.1")
    dialog.key.setText("00" * 16)
    dialog.required.setChecked(True)

    def check(host, key):
        assert (host, key) == ("192.0.2.1", "00" * 16)
        return ui.ConnectionCheck("Connected to the recording PC.")

    monkeypatch.setattr(ui, "check_connection_details", check)
    dialog.check.click()
    qtbot.waitUntil(dialog.check.isEnabled)
    assert dialog.connection_status.text() == "Connected to the recording PC."
    def offline(host, key):
        raise ConnectionError("No verified reply. Check the address, key and lab network.")

    monkeypatch.setattr(ui, "check_connection_details", offline)
    dialog.check.click()
    qtbot.waitUntil(dialog.check.isEnabled)
    assert "No verified reply" in dialog.connection_status.text()
    QApplication.processEvents()
    assert_visible_children_within_parent(dialog)
    label = dialog.connection_status
    assert label.height() >= label.heightForWidth(label.width())
    dialog.address.clear()
    assert not dialog.connection_status.text()
    dialog.address.setText("192.0.2.1")
    next(b for b in dialog.findChildren(QPushButton) if b.text() == "Save settings").click()
    assert controller.recording_companion_settings() == (True, "192.0.2.1", "00" * 16)
    assert window.document.companion.settings == controller.recording_companion_settings()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    next(b for b in dialog.findChildren(QPushButton) if b.text() == "Browse…").click()
    next(b for b in dialog.findChildren(QPushButton) if b.text() == "Save settings").click()
    assert window.document.companion.settings == (True, str(tmp_path), "00" * 16)
    current = ui.ConnectionCheck(ui.LINK_SUCCESS)
    monkeypatch.setattr(ui, "check_connection_details", lambda *_: current)
    dialog.check.click()
    qtbot.waitUntil(dialog.check.isEnabled)
    qtbot.waitUntil(lambda: dialog.link_progress.value() == 100)
    assert dialog.connection_status.text() == "Connection Successful"
    assert dialog.link_progress.isVisible()
    legacy = (f"{ui.LINK_SUCCESS}. This companion predates version reporting. "
              "Update the recording PC to 1.3.3. Save the installer from Tools.")
    monkeypatch.setattr(ui, "check_connection_details", lambda *_: ui.ConnectionCheck(legacy, True))
    exports = []
    monkeypatch.setattr(dialog, "_export", lambda: exports.append(True))
    for answer in (ui.QMessageBox.StandardButton.No, ui.QMessageBox.StandardButton.Yes):
        monkeypatch.setattr(ui.QMessageBox, "question", lambda *_, value=answer: value)
        dialog.check.click()
        qtbot.waitUntil(dialog.check.isEnabled)
        assert bool(exports) == (answer == ui.QMessageBox.StandardButton.Yes)
    assert dialog.tabs.currentIndex() == 0
    dialog.address.clear()
    assert not dialog.link_progress.isVisible()
    assert_visible_children_within_parent(dialog)
    dialog.close()
