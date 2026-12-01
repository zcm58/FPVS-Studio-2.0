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
    qtbot.addWidget(dialog)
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
        return "Connected to the recording PC."

    monkeypatch.setattr(ui, "check_connection", check)
    dialog.check.click()
    qtbot.waitUntil(dialog.check.isEnabled)
    assert dialog.connection_status.text() == "Connected to the recording PC."
    def offline(host, key):
        raise ConnectionError("No verified reply. Check the address, key and lab network.")

    monkeypatch.setattr(ui, "check_connection", offline)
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
    monkeypatch.setattr(ui, "check_connection", lambda *_: ui.LINK_SUCCESS)
    dialog.check.click()
    qtbot.waitUntil(dialog.check.isEnabled)
    qtbot.waitUntil(lambda: dialog.link_progress.value() == 100)
    assert dialog.connection_status.text() == "Connection Successful"
    assert dialog.link_progress.isVisible()
    dialog.address.clear()
    assert not dialog.link_progress.isVisible()
    assert_visible_children_within_parent(dialog)
    dialog.close()
