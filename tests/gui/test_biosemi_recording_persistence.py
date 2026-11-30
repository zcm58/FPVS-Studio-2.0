"""Registered Qt binding checks for project-owned BioSemi serial-port preferences."""

from __future__ import annotations

import json
from unittest.mock import Mock

import pytest
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QDialog
from tests.gui.helpers import (
    assert_visible_children_within_parent,
    open_created_project,
    select_settings_category,
)

from fpvs_studio.core.models import ProjectRecordingSettings
from fpvs_studio.core.serialization import load_project_file
from fpvs_studio.gui import settings_dialog as settings_module
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.settings_dialog import AppSettingsDialog


def _recording(backend="serial"):
    fixed_cap = {"serial": "biosemi64", "unicorn_udp": "unicorn8"}.get(backend)
    return ProjectRecordingSettings(
        recording_backend=backend, electrode_montage=fixed_cap,
    ).model_dump(mode="json")


def _assert_recording_draft(save, backend):
    persisted = _recording(backend)
    save.assert_called_once_with({k: v for k, v in persisted.items() if k != "acquisition_profile"})
    draft = save.call_args.args[0]
    assert ProjectRecordingSettings.model_validate(draft).model_dump(mode="json") == persisted


def _edit_recording(dialog, *, backend="serial", port="COM193"):
    editor = dialog.recording_editor
    editor.backend_combo.setCurrentIndex(editor.backend_combo.findData(backend))
    editor.biosemi_port_selector.combo.setEditText(port)
    return editor


def _document(tmp_path):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="BioSemi project")
    document.update_trigger_settings(
        serial_port="COM7", baudrate=57600, pulse_width_ms=17,
        reset_code=0, reset_delay_ms=9,
    )
    document.save()
    return document


@pytest.mark.parametrize("backend", ["serial", "biosemi_active_three"])
@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_settings_biosemi_apply_updates_only_saved_port_and_device_and_keeps_drafts(
    qapp, qtbot, tmp_path, monkeypatch, backend, background,
):
    document = _document(tmp_path)
    before = load_project_file(document.project_file_path)
    document.update_protocol_settings(base_hz=5.0)
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path,
        recording_configuration=document.recording_configuration,
        biosemi_serial_port="COM7", biosemi_serial_baudrate=57600,
        on_recording_configuration_changed=document.save_recording_configuration,
    )
    qtbot.addWidget(dialog)
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    dialog.setPalette(palette)
    select_settings_category(dialog, "Recording")
    dialog.show()
    editor = _edit_recording(dialog, backend=backend)
    assert editor.biosemi_port_selector.port == "COM193"
    dialog.apply_recording_button.click()
    QApplication.processEvents()

    saved = load_project_file(document.project_file_path)
    expected_triggers = before.settings.triggers.model_dump()
    expected_triggers["serial_port"] = "COM193"
    assert saved.settings.triggers.model_dump() == expected_triggers
    assert saved.settings.recording.recording_backend == backend
    assert saved.settings.protocol == before.settings.protocol
    assert document.project.settings.protocol.base_hz == 5.0 and document.dirty
    assert document.recording_launch_options()["serial_port"] == "COM193"
    assert "serial_port" not in document.recording_configuration
    assert "COM193" in dialog.recording_summary.text()
    assert dialog._biosemi_serial_baudrate == 57600
    assert (dialog.width(), dialog.height()) == (1000, 680)
    assert_visible_children_within_parent(dialog, allow_scroll_content=True)
    assert dialog.recording_summary.height() >= dialog.recording_summary.heightForWidth(
        dialog.recording_summary.width(),
    )
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert reopened.project.settings.triggers.serial_port == "COM193"
    assert reopened.project.settings.triggers.baudrate == 57600


@pytest.mark.parametrize("failure", [False, True])
def test_settings_biosemi_cancel_or_save_failure_retains_port_device_and_context(
    qapp, qtbot, tmp_path, monkeypatch, failure,
):
    document = _document(tmp_path)
    before = document.project_file_path.read_bytes()
    error = OSError("project is read-only")
    save = Mock(side_effect=error)
    popup = Mock()
    monkeypatch.setattr(settings_module, "_show_error_dialog", popup)
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, recording_configuration=document.recording_configuration,
        biosemi_serial_port="COM7", biosemi_serial_baudrate=57600,
        on_recording_configuration_changed=save,
    )
    qtbot.addWidget(dialog)
    initial_summary = dialog.recording_summary.text()
    _edit_recording(dialog)
    if failure:
        dialog.apply_recording_button.click()
    else:
        dialog.reject()
    assert save.call_count == int(failure)
    assert popup.call_count == int(failure)
    if failure:
        popup.assert_called_once_with(dialog, "Save Recording Setup Error", error)
    assert document.project_file_path.read_bytes() == before
    assert dialog._biosemi_serial_port == "COM7"
    assert dialog._recording_configuration == document.recording_configuration
    assert dialog.recording_summary.text() == initial_summary
    assert dialog.recording_editor.biosemi_port_selector.port == "COM193"
    if failure:
        dialog.apply_recording_button.click()
    assert save.call_count == popup.call_count == 2 * int(failure)
    assert dialog.recording_summary.text() == initial_summary


def test_recording_document_failure_keeps_port_and_unrelated_drafts(qapp, tmp_path, monkeypatch):
    document = _document(tmp_path)
    before_disk = document.project_file_path.read_bytes()
    document.update_protocol_settings(base_hz=5.0)
    before_live = document.project.model_dump(mode="json")
    monkeypatch.setattr(
        "fpvs_studio.gui.document.save_project_recording_settings",
        Mock(side_effect=PermissionError("locked project")),
    )
    with pytest.raises(PermissionError, match="locked project"):
        document.save_recording_configuration({**_recording(), "serial_port": "COM193"})
    assert document.project_file_path.read_bytes() == before_disk
    assert document.project.model_dump(mode="json") == before_live and document.dirty


def test_other_recording_devices_do_not_include_a_biosemi_port_edit(
    qapp, qtbot, tmp_path, monkeypatch,
):
    save = Mock()
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, recording_configuration=_recording(),
        biosemi_serial_port="COM7", biosemi_serial_baudrate=57600,
        on_recording_configuration_changed=save,
    )
    qtbot.addWidget(dialog)
    _edit_recording(dialog, backend="unicorn_udp")
    dialog.apply_recording_button.click()
    _assert_recording_draft(save, "unicorn_udp")
    assert dialog._biosemi_serial_port == "COM7"


def test_computer_default_changes_and_reset_preserve_project_serial_context(
    qapp, qtbot, tmp_path, monkeypatch,
):
    project_save = Mock()
    default_save = Mock()
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, recording_configuration=_recording(),
        default_recording_configuration=_recording(), recording_uses_default=False,
        biosemi_serial_port="COM7", biosemi_serial_baudrate=57600,
        on_default_recording_configuration_changed=default_save,
        on_recording_configuration_changed=project_save,
        on_use_default_recording_configuration=Mock(),
    )
    qtbot.addWidget(dialog)
    _edit_recording(dialog, backend="biosemi_active_three")
    dialog.save_default_recording_button.click()
    _assert_recording_draft(default_save, "biosemi_active_three")
    project_save.assert_not_called()
    dialog.use_default_recording_button.click()
    assert dialog._biosemi_serial_port == "COM7"
    assert dialog.recording_editor.biosemi_port_selector.port == "COM7"
    assert dialog._biosemi_serial_baudrate == 57600


@pytest.mark.parametrize("backend", ["serial", "biosemi_active_three"])
def test_inline_default_save_does_not_require_or_include_project_serial_port(
    qtbot, tmp_path, monkeypatch, backend,
):
    project_save = Mock()
    default_save = Mock()
    popup = Mock()
    monkeypatch.setattr(settings_module, "_show_error_dialog", popup)
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, recording_configuration=_recording(backend),
        default_recording_configuration=_recording(),
        biosemi_serial_port="COM7",
        on_recording_configuration_changed=project_save,
        on_default_recording_configuration_changed=default_save,
    )
    qtbot.addWidget(dialog)
    _edit_recording(dialog, backend=backend, port="")
    dialog.apply_recording_button.click()
    project_save.assert_not_called()
    popup.assert_called_once()
    assert popup.call_args.args[:2] == (dialog, "Recording Setup Error")
    dialog.save_default_recording_button.click()
    _assert_recording_draft(default_save, backend)
    project_save.assert_not_called()
    assert popup.call_count == 1
    assert dialog._biosemi_serial_port == "COM7"
    assert dialog.recording_editor.biosemi_port_selector.port == ""


def test_controller_forwards_active_project_port_and_baud_to_settings(
    controller, qtbot, tmp_path, monkeypatch,
):
    document, _window = open_created_project(controller, qtbot, tmp_path)
    document.update_trigger_settings(serial_port="COM193", baudrate=57600)
    contexts = []

    def inspect(dialog):
        qtbot.addWidget(dialog)
        contexts.append((dialog._biosemi_serial_port, dialog._biosemi_serial_baudrate))
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(AppSettingsDialog, "exec", inspect)
    controller.show_settings_dialog()
    assert contexts == [("COM193", 57600)]
    assert "serial_port" not in controller.load_default_recording_configuration()
    assert json.loads(document.project_file_path.read_text())["settings"]["triggers"][
        "serial_port"
    ] == "COM3"
