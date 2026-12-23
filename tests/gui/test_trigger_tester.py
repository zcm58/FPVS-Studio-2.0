"""Registered keyboard and worker smoke checks for Trigger Tester."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox
from tests.gui.helpers import assert_visible_children_within_parent, open_created_project

from fpvs_studio.core.models import TriggerSettings
from fpvs_studio.gui import trigger_tester as tester_module
from fpvs_studio.gui.trigger_tester import TriggerTesterDialog
from fpvs_studio.triggers.biosemi_errors import biosemi_port_error_message
from fpvs_studio.triggers.brainproducts_discovery import (
    TriggerBoxDiscoveryError,
    TriggerBoxPortCandidate,
)
from fpvs_studio.triggers.manual import send_test_trigger
from fpvs_studio.triggers.serial_backend import SerialBackendError
from fpvs_studio.triggers.serial_port_access import SerialPortAccessError, SerialPortAccessResult


class _HeldTask(QObject):
    succeeded = Signal(object)
    failed = Signal(object)
    finished = Signal()

    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def start(self) -> None:
        pass

    def deliver_result(self) -> None:
        try:
            result = self.callback()
        except Exception as error:
            self.failed.emit(error)
        else:
            self.succeeded.emit(result)

    def complete(self) -> None:
        self.deliver_result()
        self.finished.emit()


@pytest.fixture
def hardware(monkeypatch):
    tasks = []

    def task(*, callback, **_kwargs):
        held = _HeldTask(callback)
        tasks.append(held)
        return held

    send = Mock()
    serial = Mock(return_value=object())
    triggerbox = Mock(return_value=object())
    parallel = Mock(return_value=object())
    egi = Mock(return_value=object())
    ant = Mock(return_value=object())
    unicorn = Mock(return_value=object())
    check = Mock(side_effect=lambda port, **_: SerialPortAccessResult(port, True))
    discover = Mock(return_value=(
        TriggerBoxPortCandidate("COM42", "Brain Products GmbH TriggerBox Plus Virtual Serial Port"),
    ))
    discover_biosemi = Mock(return_value=())
    enumerate_ports = Mock(return_value=frozenset())
    popup = Mock()
    info = Mock()
    monkeypatch.setattr(tester_module.QMessageBox, "information", info)
    monkeypatch.setattr(tester_module, "BackgroundTask", task)
    monkeypatch.setattr(tester_module, "send_test_trigger", send)
    monkeypatch.setattr(tester_module, "SerialBackend", serial)
    monkeypatch.setattr(tester_module, "BrainProductsTriggerBoxBackend", triggerbox)
    monkeypatch.setattr(tester_module, "ParallelPortBackend", parallel)
    monkeypatch.setattr(tester_module, "EgiDinParallelBackend", egi)
    monkeypatch.setattr(tester_module, "AntMylabParallelBackend", ant)
    monkeypatch.setattr(tester_module, "UnicornUDPBackend", unicorn)
    monkeypatch.setattr(tester_module, "check_serial_port_access", check)
    monkeypatch.setattr(tester_module, "discover_triggerbox_ports", discover)
    monkeypatch.setattr(tester_module, "discover_biosemi_ports", discover_biosemi)
    monkeypatch.setattr(tester_module, "enumerate_com_ports", enumerate_ports)
    monkeypatch.setattr(tester_module, "_show_error_dialog", popup)
    return SimpleNamespace(
        tasks=tasks, send=send, serial=serial, triggerbox=triggerbox, parallel=parallel,
        unicorn=unicorn, egi=egi, ant=ant,
        check=check, discover=discover, discover_biosemi=discover_biosemi,
        enumerate_ports=enumerate_ports, popup=popup, info=info,
    )


def _open_tester(qtbot, *, output="serial", address=None, udp_port=None, **configuration_values):
    configuration = {
        "recording_backend": output,
        "brainproducts_serial_port": "COM1234567890",
        "brainproducts_parallel_address": address,
        **configuration_values,
    }
    if udp_port is not None:
        configuration["unicorn_udp_port"] = udp_port
    dialog = TriggerTesterDialog(
        configuration, TriggerSettings(serial_port="COM193", baudrate=57600),
    )
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    return dialog


def _select_output(dialog, output):
    index = dialog.output_combo.findData(output)
    assert index >= 0
    dialog.output_combo.setCurrentIndex(index)


def _assert_dialog_geometry(qtbot, dialog) -> None:
    QApplication.processEvents()
    assert dialog.minimumSize().toTuple() == (560, 340)
    assert dialog.size().toTuple() == (560, 340)
    labels = [label for label in dialog.findChildren(QLabel) if label.isVisible()]
    qtbot.waitUntil(lambda: all(
        label.height() >= label.heightForWidth(label.width())
        for label in labels if label.wordWrap()
    ))
    assert_visible_children_within_parent(dialog)
    for label in labels:
        if not label.wordWrap():
            assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
    for action in (
        dialog.check_port_button, dialog.manual_port_button, dialog.find_port_button,
        dialog.close_button, dialog.word_code_button, *dialog.digit_buttons,
    ):
        assert action.property("compactAction") == "standard"
        if action.isVisible():
            assert action.fontMetrics().height() <= action.height() <= 36
    output = dialog.output_combo
    assert output.width() >= output.fontMetrics().horizontalAdvance(output.currentText()) + 32
    port = dialog.port_edit
    if port.isVisible():
        assert port.width() >= port.fontMetrics().horizontalAdvance(port.text()) + 16
    for button in (dialog.check_port_button, dialog.manual_port_button, dialog.find_port_button):
        if button.isVisible():
            assert button.width() >= button.sizeHint().width()
            if port.isVisible() and port.parentWidget() == button.parentWidget():
                assert not port.geometry().intersects(button.geometry())


@pytest.mark.parametrize(
    ("output", "adapter", "modifier", "port", "baudrate"),
    [
        ("biosemi_active_three", "serial", Qt.KeyboardModifier.NoModifier, "COM193", 57600),
        ("brainproducts_triggerbox", "triggerbox", Qt.KeyboardModifier.KeypadModifier,
         "COM42", 2_000_000),
    ],
)
def test_startup_checks_access_before_sending_exact_digits(
    qtbot, hardware, output, adapter, modifier, port, baudrate,
):
    dialog = _open_tester(qtbot, output=output)
    qtbot.waitUntil(lambda: len(hardware.tasks) == 1)
    assert not any(button.isEnabled() for button in dialog.digit_buttons)
    qtbot.keyClick(dialog, Qt.Key.Key_4, modifier)
    assert len(hardware.tasks) == 1
    assert not dialog.port_edit.isVisible()
    assert dialog.check_port_button.text() == "Check Connection"
    hardware.discover.assert_not_called()
    hardware.discover_biosemi.assert_not_called()
    hardware.check.assert_not_called()
    _assert_dialog_geometry(qtbot, dialog)
    hardware.tasks[0].complete()
    hardware.info.assert_called_once()
    notice = hardware.info.call_args.args[2]
    assert port in notice
    assert ("Connected to" if adapter == "triggerbox" else "Studio opened") in notice
    recorder = "BrainVision Recorder" if adapter == "triggerbox" else "ActiView"
    assert recorder in notice
    hardware.check.assert_called_once_with(port, baudrate=baudrate)
    hardware.send.assert_not_called()
    getattr(hardware, adapter).assert_not_called()
    if adapter == "triggerbox":
        hardware.discover.assert_called_once()
        hardware.discover_biosemi.assert_not_called()
        assert not hardware.discover.call_args.kwargs.get("check_access", False)
        assert hardware.discover.call_args.kwargs.get("selected_port") is None
        assert dialog.status_label.text() == (
            "FPVS Studio has successfully connected to the BrainVision TriggerBox."
        )
    else:
        hardware.discover.assert_not_called()
        hardware.discover_biosemi.assert_called_once()
        assert dialog.port_edit.isVisible()
        assert dialog.port_edit.text() == port
        assert not dialog.status_label.text()
    assert all(button.isEnabled() for button in dialog.digit_buttons)
    _assert_dialog_geometry(qtbot, dialog)

    for digit in range(10):
        key = Qt.Key(Qt.Key.Key_0 + digit)
        qtbot.keyClick(dialog.digit_buttons[1], key, modifier)
        assert len(hardware.tasks) == digit + 2
        assert hardware.send.call_count == digit
        hardware.tasks[-1].complete()
        hardware.send.assert_called_with(getattr(hardware, adapter).return_value, digit)
        expected = (
            "Studio wrote 0 (idle). It may not appear as a marker."
            if digit == 0 else f"Studio sent trigger {digit}. Check {recorder}."
        )
        assert dialog.status_label.text() == expected
    assert getattr(hardware, adapter).call_args.kwargs["port"] == port
    if adapter == "serial":
        assert hardware.serial.call_args.kwargs["baudrate"] == baudrate
    hardware.check.assert_called_once_with(port, baudrate=baudrate)
    _assert_dialog_geometry(qtbot, dialog)


@pytest.mark.parametrize(
    ("raw_error", "recovery"),
    [
        ("[WinError 5] Access is denied", "Fully exit serial test tools"),
        ("[WinError 2] File not found", "Reconnect the USB Trigger Interface"),
    ],
)
def test_startup_access_failure_shows_vendor_modal_and_allows_correcting_port(
    qtbot, hardware, raw_error, recovery,
):
    hardware.check.side_effect = lambda port, **_: SerialPortAccessResult(port, False, raw_error)
    dialog = _open_tester(qtbot)
    qtbot.waitUntil(lambda: len(hardware.tasks) == 1)
    port = dialog.port_edit.text()
    hardware.tasks[0].deliver_result()
    hardware.popup.assert_not_called()
    hardware.tasks[0].finished.emit()

    hardware.popup.assert_called_once()
    assert hardware.popup.call_args.args[:2] == (dialog, "BioSemi Serial Port Error")
    assert raw_error in str(hardware.popup.call_args.args[2])
    assert port in hardware.popup.call_args.kwargs["message"]
    assert recovery in hardware.popup.call_args.kwargs["message"]
    assert dialog.port_edit.text() == port
    assert dialog.port_edit.isEnabled()
    assert dialog.check_port_button.isEnabled()
    assert all(button.isEnabled() for button in dialog.digit_buttons)
    hardware.send.assert_not_called()
    _assert_dialog_geometry(qtbot, dialog)

    backend = Mock(backend_name="serial", emits_external_markers=True, emits_hardware_triggers=True)
    backend.connect.side_effect = SerialBackendError(biosemi_port_error_message(port, raw_error))
    hardware.serial.return_value = backend
    hardware.send.side_effect = send_test_trigger
    qtbot.mouseClick(dialog.digit_buttons[6], Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    qtbot.keyClick(dialog.digit_buttons[1], Qt.Key.Key_6)
    hardware.tasks[-1].complete()
    assert hardware.popup.call_count == 3
    for popup in hardware.popup.call_args_list[1:]:
        assert "BioSemi" in popup.args[1] and "6" in popup.args[1]
        assert recovery in popup.kwargs["message"]
    backend.send_trigger.assert_not_called()

    hardware.check.side_effect = lambda port, **_: SerialPortAccessResult(port, True)
    dialog.port_edit.setText("COM42")
    qtbot.mouseClick(dialog.check_port_button, Qt.MouseButton.LeftButton)
    assert len(hardware.tasks) == 4
    hardware.tasks[-1].complete()
    assert hardware.check.call_args.args == ("COM42",)
    assert all(button.isEnabled() for button in dialog.digit_buttons)
    assert hardware.popup.call_count == 3
    backend.send_trigger.assert_not_called()


def test_named_biosemi_port_uses_project_baudrate_and_reports_selection_errors(qtbot, hardware):
    hardware.discover_biosemi.return_value = ("COM12",)
    dialog = _open_tester(qtbot, output="biosemi_active_three")
    hardware.tasks[0].complete()

    hardware.check.assert_called_once_with("COM12", baudrate=57600)
    hardware.send.assert_not_called()
    assert not dialog.port_edit.isVisible()
    assert dialog.status_label.text() == (
        "FPVS Studio has successfully connected to the BioSemi USB Trigger Interface."
    )
    _assert_dialog_geometry(qtbot, dialog)

    qtbot.mouseClick(dialog.digit_buttons[5], Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    hardware.serial.assert_called_once_with(port="COM12", baudrate=57600)
    hardware.send.assert_called_once_with(hardware.serial.return_value, 5)

    qtbot.mouseClick(dialog.manual_port_button, Qt.MouseButton.LeftButton)
    assert dialog.port_edit.text() == "COM193"
    hardware.check.reset_mock()
    qtbot.mouseClick(dialog.check_port_button, Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    hardware.check.assert_not_called()
    assert "You selected COM193." in dialog.status_label.text()
    assert "COM12" in dialog.status_label.text()

    denied = "[WinError 5] Access is denied"
    hardware.check.side_effect = lambda port, **_: SerialPortAccessResult(port, False, denied)
    dialog.port_edit.setText("com12")
    qtbot.mouseClick(dialog.check_port_button, Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    assert hardware.check.call_args.args[0].upper() == "COM12"
    assert "access was denied" in dialog.status_label.text()
    assert denied in dialog.status_label.toolTip()
    assert all(button.isEnabled() for button in dialog.digit_buttons)
    assert hardware.popup.called
    _assert_dialog_geometry(qtbot, dialog)


@pytest.mark.parametrize("output,device", [
    ("biosemi_active_three", "BioSemi"),
    ("brainproducts_triggerbox", "TriggerBox"),
])
def test_named_device_must_still_be_on_checked_port_for_each_send(qtbot, hardware, output, device):
    def named_ports(*ports):
        if output == "biosemi_active_three":
            hardware.discover_biosemi.return_value = ports
        else:
            hardware.discover.return_value = tuple(
                TriggerBoxPortCandidate(port, device) for port in ports
            )

    named_ports("COM42")
    dialog = _open_tester(qtbot, output=output)
    hardware.tasks[0].complete()
    hardware.info.assert_called_once()

    # Even if Windows could still open COM42, its named device has disappeared.
    for attempt, available in enumerate([(), ("COM77",)], start=1):
        named_ports(*available)
        qtbot.mouseClick(dialog.digit_buttons[0], Qt.MouseButton.LeftButton)
        hardware.tasks[-1].complete()
        assert hardware.popup.call_count == attempt
        assert device in hardware.popup.call_args.kwargs["message"]
        assert "COM42" in hardware.popup.call_args.kwargs["message"]
        hardware.serial.assert_not_called()
        hardware.triggerbox.assert_not_called()
        hardware.send.assert_not_called()
        _assert_dialog_geometry(qtbot, dialog)

    named_ports("COM42")
    qtbot.keyClick(dialog.digit_buttons[1], Qt.Key.Key_5)
    hardware.tasks[-1].complete()
    adapter = hardware.serial if output == "biosemi_active_three" else hardware.triggerbox
    assert adapter.call_args.kwargs["port"] == "COM42"
    hardware.send.assert_called_once_with(adapter.return_value, 5)
    hardware.info.assert_called_once()
    assert hardware.popup.call_count == 2


@pytest.mark.parametrize("new_ports", [{"COM17"}, {"COM17", "COM18"}])
def test_biosemi_find_port_requires_one_port_added_after_reconnecting(qtbot, hardware, new_ports):
    dialog = _open_tester(qtbot)
    hardware.tasks[0].complete()
    hardware.check.reset_mock()
    hardware.enumerate_ports.side_effect = (
        frozenset({"COM3", "COM193"}), frozenset({"COM3", "COM193"} | new_ports),
    )

    qtbot.mouseClick(dialog.find_port_button, Qt.MouseButton.LeftButton)
    assert dialog.check_port_button.text() == "Scan Unplugged"
    assert not any(button.isEnabled() for button in dialog.digit_buttons)
    _assert_dialog_geometry(qtbot, dialog)
    qtbot.mouseClick(dialog.check_port_button, Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    hardware.check.assert_not_called()
    assert dialog.check_port_button.text() == "Find Connected Port"
    _assert_dialog_geometry(qtbot, dialog)
    qtbot.mouseClick(dialog.check_port_button, Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    assert hardware.enumerate_ports.call_count == 2
    hardware.send.assert_not_called()
    assert hardware.popup.called == (len(new_ports) != 1)

    if len(new_ports) == 1:
        hardware.check.assert_called_once_with("COM17", baudrate=57600)
        assert dialog.status_label.text() == (
            "FPVS Studio has successfully connected to the BioSemi USB Trigger Interface."
        )
        assert all(button.isEnabled() for button in dialog.digit_buttons)
        assert not dialog.port_edit.isVisible()
        qtbot.mouseClick(dialog.check_port_button, Qt.MouseButton.LeftButton)
        hardware.tasks[-1].complete()
        assert hardware.check.call_count == 2
        hardware.check.assert_called_with("COM17", baudrate=57600)
        assert not dialog.port_edit.isVisible()
        assert dialog.port_edit.text() == "COM193"

        hardware.enumerate_ports.side_effect = None
        hardware.enumerate_ports.return_value = frozenset({"COM3", "COM17", "COM193"})
        qtbot.mouseClick(dialog.digit_buttons[5], Qt.MouseButton.LeftButton)
        hardware.tasks[-1].complete()
        hardware.serial.assert_called_once_with(port="COM17", baudrate=57600)
        hardware.send.assert_called_once_with(hardware.serial.return_value, 5)
        hardware.popup.assert_not_called()

        hardware.discover_biosemi.return_value = ("COM77",)
        qtbot.mouseClick(dialog.digit_buttons[0], Qt.MouseButton.LeftButton)
        hardware.tasks[-1].complete()
        hardware.popup.assert_called_once()
        assert "BioSemi" in hardware.popup.call_args.args[1]
        assert hardware.check.call_count == 2
        hardware.serial.assert_called_once_with(port="COM17", baudrate=57600)
        hardware.send.assert_called_once_with(hardware.serial.return_value, 5)

        hardware.discover_biosemi.return_value = ()
        qtbot.mouseClick(dialog.digit_buttons[0], Qt.MouseButton.LeftButton)
        hardware.tasks[-1].complete()
        assert hardware.popup.call_count == 2
        assert "Find Port" in hardware.popup.call_args.kwargs["message"]
        hardware.send.assert_called_once_with(hardware.serial.return_value, 5)
    else:
        hardware.check.assert_not_called()
        assert "Other serial ports changed" in dialog.status_label.text()
        assert not any(button.isEnabled() for button in dialog.digit_buttons)
        qtbot.mouseClick(dialog.find_port_button, Qt.MouseButton.LeftButton)
        assert dialog.port_edit.isVisible()
        assert dialog.port_edit.text() == "COM193"
    _assert_dialog_geometry(qtbot, dialog)


@pytest.mark.parametrize("candidate_ports", [(), ("COM42", "COM198")])
def test_triggerbox_requires_one_named_candidate_and_supports_manual_retry(
    qtbot, hardware, candidate_ports,
):
    hardware.discover.return_value = tuple(
        TriggerBoxPortCandidate(port, f"Brain Products GmbH TriggerBox Plus ({port})")
        for port in candidate_ports
    )
    dialog = _open_tester(qtbot, output="brainproducts_triggerbox")
    qtbot.waitUntil(lambda: len(hardware.tasks) == 1)
    hardware.tasks[0].complete()

    hardware.discover.assert_called_once()
    hardware.check.assert_not_called()
    assert hardware.popup.called
    assert not dialog.port_edit.isVisible()
    assert dialog.check_port_button.isEnabled()
    assert all(button.isEnabled() for button in dialog.digit_buttons)
    message = dialog.status_label.text()
    assert "TriggerBox" in message
    for port in candidate_ports:
        assert port in dialog.status_label.toolTip()
    _assert_dialog_geometry(qtbot, dialog)

    qtbot.mouseClick(dialog.digit_buttons[3], Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    assert hardware.popup.call_count == 2
    assert "TriggerBox" in hardware.popup.call_args.kwargs["message"]
    hardware.triggerbox.assert_not_called()
    hardware.send.assert_not_called()

    qtbot.mouseClick(dialog.manual_port_button, Qt.MouseButton.LeftButton)
    assert dialog.port_edit.isVisible()
    selected_port = candidate_ports[0] if candidate_ports else "COM1234567891"
    dialog.port_edit.setText(selected_port)
    assert len(hardware.tasks) == 2
    hardware.check.assert_not_called()
    _assert_dialog_geometry(qtbot, dialog)

    qtbot.mouseClick(dialog.check_port_button, Qt.MouseButton.LeftButton)
    assert len(hardware.tasks) == 3
    hardware.tasks[-1].complete()
    assert hardware.discover.call_count == 3
    hardware.check.assert_called_once_with(selected_port, baudrate=2_000_000)
    hardware.send.assert_not_called()
    assert all(button.isEnabled() for button in dialog.digit_buttons)
    _assert_dialog_geometry(qtbot, dialog)

    qtbot.mouseClick(dialog.digit_buttons[3], Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    assert hardware.triggerbox.call_args.kwargs["port"] == selected_port
    hardware.send.assert_called_once_with(hardware.triggerbox.return_value, 3)

    checks_before_switch = hardware.discover.call_count
    _select_output(dialog, "brainproducts_parallel")
    _select_output(dialog, "brainproducts_triggerbox")
    assert not dialog.port_edit.isVisible()
    assert len(hardware.tasks) == 5
    hardware.tasks[-1].complete()
    assert hardware.discover.call_count == checks_before_switch + 1
    assert hardware.check.call_count == 1
    assert all(button.isEnabled() for button in dialog.digit_buttons)


def test_triggerbox_access_failure_is_inline_and_recheck_rediscovers(qtbot, hardware):
    raw_error = "[WinError 5] Access is denied"
    hardware.check.side_effect = lambda port, **_: SerialPortAccessResult(
        port, False, raw_error,
    )
    dialog = _open_tester(qtbot, output="brainproducts_triggerbox")
    qtbot.waitUntil(lambda: len(hardware.tasks) == 1)
    hardware.tasks[0].complete()

    hardware.check.assert_called_once_with("COM42", baudrate=2_000_000)
    assert hardware.popup.called
    message = dialog.status_label.text()
    assert message.startswith("Windows lists the BrainVision TriggerBox on COM42.")
    assert "access was denied" in message
    assert raw_error in dialog.status_label.toolTip()
    assert not dialog.port_edit.isVisible()
    assert all(button.isEnabled() for button in dialog.digit_buttons)
    hardware.send.assert_not_called()
    _assert_dialog_geometry(qtbot, dialog)

    hardware.discover.return_value = (TriggerBoxPortCandidate("COM77", "TriggerBox rev.02"),)
    hardware.check.side_effect = lambda port, **_: SerialPortAccessResult(port, True)
    qtbot.mouseClick(dialog.check_port_button, Qt.MouseButton.LeftButton)
    assert len(hardware.tasks) == 2
    hardware.tasks[-1].complete()
    assert hardware.discover.call_count == 2
    hardware.check.assert_called_with("COM77", baudrate=2_000_000)
    hardware.send.assert_not_called()
    assert all(button.isEnabled() for button in dialog.digit_buttons)
    assert dialog.status_label.text() == (
        "FPVS Studio has successfully connected to the BrainVision TriggerBox."
    )


def test_manual_triggerbox_distinguishes_wrong_port_from_denied_access(qtbot, hardware):
    hardware.discover.return_value = (TriggerBoxPortCandidate("COM4", "TriggerBox rev.02"),)
    dialog = _open_tester(qtbot, output="brainproducts_triggerbox")
    hardware.tasks[0].complete()
    hardware.check.reset_mock()

    qtbot.mouseClick(dialog.manual_port_button, Qt.MouseButton.LeftButton)
    dialog.port_edit.setText("COM3")
    qtbot.mouseClick(dialog.check_port_button, Qt.MouseButton.LeftButton)
    assert len(hardware.tasks) == 2
    hardware.tasks[-1].complete()

    message = dialog.status_label.text()
    assert "COM3" in message
    assert "COM4" in message
    assert "Automatic Detection" in message
    hardware.check.assert_not_called()
    assert all(button.isEnabled() for button in dialog.digit_buttons)
    _assert_dialog_geometry(qtbot, dialog)

    qtbot.mouseClick(dialog.digit_buttons[9], Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    assert hardware.popup.call_count == 2
    mismatch = hardware.popup.call_args.kwargs["message"]
    assert "COM3" in mismatch and "COM4" in mismatch
    hardware.check.assert_not_called()
    hardware.triggerbox.assert_not_called()
    hardware.send.assert_not_called()

    # Losing access to the driver metadata cannot clear the earlier COM3 mismatch.
    hardware.discover.side_effect = ((), TriggerBoxDiscoveryError("Cannot list serial ports"))
    for expected_count in (3, 4):
        qtbot.mouseClick(dialog.digit_buttons[9], Qt.MouseButton.LeftButton)
        hardware.tasks[-1].complete()
        assert hardware.popup.call_count == expected_count
        assert "BrainVision" in hardware.popup.call_args.args[1]
        hardware.check.assert_not_called()
        hardware.triggerbox.assert_not_called()
        hardware.send.assert_not_called()
    hardware.discover.side_effect = None

    raw_error = "[WinError 5] Access is denied"
    hardware.check.side_effect = lambda port, **_: SerialPortAccessResult(port, False, raw_error)
    dialog.port_edit.setText("com4")
    qtbot.mouseClick(dialog.check_port_button, Qt.MouseButton.LeftButton)
    assert len(hardware.tasks) == 6
    hardware.tasks[-1].complete()

    assert hardware.check.call_count == 1
    assert hardware.check.call_args.args[0].upper() == "COM4"
    assert hardware.check.call_args.kwargs["baudrate"] == 2_000_000
    message = dialog.status_label.text()
    assert message.startswith("Windows lists the BrainVision TriggerBox on COM4.")
    assert "access was denied" in message
    assert raw_error in dialog.status_label.toolTip()
    assert all(button.isEnabled() for button in dialog.digit_buttons)
    _assert_dialog_geometry(qtbot, dialog)

    hardware.check.side_effect = lambda port, **_: SerialPortAccessResult(port, True)
    qtbot.mouseClick(dialog.check_port_button, Qt.MouseButton.LeftButton)
    assert len(hardware.tasks) == 7
    hardware.tasks[-1].complete()
    assert hardware.discover.call_count == 7
    assert all(button.isEnabled() for button in dialog.digit_buttons)
    hardware.send.assert_not_called()
    qtbot.mouseClick(dialog.digit_buttons[9], Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    assert hardware.triggerbox.call_args.kwargs["port"].upper() == "COM4"
    hardware.send.assert_called_once_with(hardware.triggerbox.return_value, 9)


def test_manual_triggerbox_missing_port_reports_unidentified_selection(qtbot, hardware):
    raw_error = "[WinError 2] File not found"
    hardware.discover.return_value = ()
    hardware.check.side_effect = lambda port, **_: SerialPortAccessResult(port, False, raw_error)
    dialog = _open_tester(qtbot, output="brainproducts_triggerbox")
    hardware.tasks[0].complete()

    qtbot.mouseClick(dialog.manual_port_button, Qt.MouseButton.LeftButton)
    dialog.port_edit.setText("COM3")
    qtbot.mouseClick(dialog.check_port_button, Qt.MouseButton.LeftButton)
    assert len(hardware.tasks) == 2
    hardware.tasks[-1].complete()

    hardware.check.assert_called_once_with("COM3", baudrate=2_000_000)
    message = dialog.status_label.text()
    assert message.startswith("Windows could not find the selected port COM3.")
    assert "Device Manager" in message
    assert raw_error in dialog.status_label.toolTip()
    assert all(button.isEnabled() for button in dialog.digit_buttons)
    hardware.send.assert_not_called()
    assert hardware.popup.called
    _assert_dialog_geometry(qtbot, dialog)


def test_generic_biosemi_send_waits_for_port_metadata_after_enumeration_error(qtbot, hardware):
    dialog = _open_tester(qtbot)
    hardware.tasks[0].complete()
    assert dialog.port_edit.isVisible()

    hardware.discover_biosemi.side_effect = SerialPortAccessError("Cannot list serial ports")
    qtbot.mouseClick(dialog.digit_buttons[5], Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    assert "BioSemi" in hardware.popup.call_args.args[1]
    hardware.check.assert_called_once_with("COM193", baudrate=57600)
    hardware.serial.assert_not_called()
    hardware.send.assert_not_called()

    hardware.discover_biosemi.side_effect = None
    qtbot.mouseClick(dialog.digit_buttons[5], Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    hardware.serial.assert_called_once_with(port="COM193", baudrate=57600)
    hardware.send.assert_called_once_with(hardware.serial.return_value, 5)
    hardware.popup.assert_called_once()


def test_busy_send_blocks_close_and_reenables_controls_after_failure(qtbot, hardware):
    dialog = _open_tester(qtbot)
    qtbot.waitUntil(lambda: len(hardware.tasks) == 1)
    hardware.tasks[0].complete()
    message = biosemi_port_error_message("COM1234567890", PermissionError("Access is denied"))
    hardware.send.side_effect = SerialBackendError(message)
    qtbot.mouseClick(dialog.digit_buttons[3], Qt.MouseButton.LeftButton)

    for control in (
        *dialog.digit_buttons, dialog.output_combo, dialog.port_edit, dialog.close_button,
        dialog.check_port_button,
    ):
        assert not control.isEnabled()
    qtbot.keyClick(dialog, Qt.Key.Key_9)
    qtbot.keyClick(dialog, Qt.Key.Key_Escape)
    dialog.close()
    assert len(hardware.tasks) == 2
    assert dialog.isVisible()
    _assert_dialog_geometry(qtbot, dialog)

    hardware.tasks[-1].complete()
    hardware.popup.assert_called_once()
    assert dialog.output_combo.currentText() in hardware.popup.call_args.args[1]
    assert str(hardware.popup.call_args.args[2]) == message
    _assert_dialog_geometry(qtbot, dialog)
    assert dialog.close_button.isEnabled()
    assert dialog.check_port_button.isEnabled()
    assert all(button.isEnabled() for button in dialog.digit_buttons)

    qtbot.keyClick(dialog.digit_buttons[1], Qt.Key.Key_3)
    assert len(hardware.tasks) == 3
    hardware.tasks[-1].complete()
    assert hardware.popup.call_count == 2
    assert "BioSemi" in hardware.popup.call_args.args[1]
    assert "access was denied" in hardware.popup.call_args.kwargs["message"]

    hardware.send.side_effect = None
    qtbot.mouseClick(dialog.digit_buttons[3], Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    assert hardware.popup.call_count == 2
    assert dialog.status_label.text() == "Studio sent trigger 3. Check ActiView."
    qtbot.mouseClick(dialog.close_button, Qt.MouseButton.LeftButton)
    assert not dialog.isVisible()


def test_editing_port_and_holding_a_key_do_not_send(qtbot, hardware):
    dialog = _open_tester(qtbot)
    qtbot.waitUntil(lambda: len(hardware.tasks) == 1)
    hardware.tasks[0].complete()
    assert dialog.port_edit.text() == "COM193"
    dialog.port_edit.clear()
    assert not any(button.isEnabled() for button in dialog.digit_buttons)
    dialog.port_edit.setFocus()
    qtbot.waitUntil(dialog.port_edit.hasFocus)
    qtbot.keyClicks(dialog.port_edit, "COM42")
    assert dialog.port_edit.text() == "COM42"
    assert not any(button.isEnabled() for button in dialog.digit_buttons)
    assert len(hardware.tasks) == 1
    qtbot.keyClick(dialog.port_edit, Qt.Key.Key_Return)
    assert len(hardware.tasks) == 2
    hardware.tasks[-1].complete()
    qtbot.waitUntil(dialog.digit_buttons[1].hasFocus)
    hardware.check.assert_called_with("COM42", baudrate=57600)
    hardware.send.assert_not_called()

    _select_output(dialog, "brainproducts_triggerbox")
    assert not dialog.port_edit.isVisible()
    qtbot.waitUntil(lambda: len(hardware.tasks) == 3)
    hardware.tasks[-1].complete()
    hardware.discover.assert_called_once()
    hardware.check.assert_called_with("COM42", baudrate=2_000_000)
    _select_output(dialog, "serial")
    assert dialog.port_edit.text() == "COM42"
    qtbot.waitUntil(lambda: len(hardware.tasks) == 4)
    hardware.tasks[-1].complete()
    dialog.close_button.setFocus()
    repeat = QKeyEvent(
        QEvent.Type.KeyPress, Qt.Key.Key_4, Qt.KeyboardModifier.NoModifier, "4", True,
    )
    QApplication.sendEvent(dialog, repeat)
    qtbot.keyClick(dialog, Qt.Key.Key_4, Qt.KeyboardModifier.ControlModifier)
    assert len(hardware.tasks) == 4
    hardware.send.assert_not_called()


@pytest.mark.parametrize("address", [None, 0xD010])
def test_parallel_uses_configured_address(qtbot, hardware, address):
    dialog = _open_tester(qtbot, output="brainproducts_parallel", address=address)
    assert dialog.port_edit.isReadOnly()
    assert not dialog.check_port_button.isVisible()
    assert not dialog.manual_port_button.isVisible()
    assert not dialog.find_port_button.isVisible()
    assert not hardware.tasks
    assert all(button.isEnabled() == (address is not None) for button in dialog.digit_buttons)
    _assert_dialog_geometry(qtbot, dialog)

    dialog.close_button.setFocus()
    qtbot.keyClick(dialog, Qt.Key.Key_8)
    if address is None:
        assert not hardware.tasks
        return
    assert len(hardware.tasks) == 1
    hardware.tasks[0].complete()
    assert hardware.parallel.call_args.args == (address,)
    hardware.send.assert_called_once_with(hardware.parallel.return_value, 8)
    hardware.discover.assert_not_called()


@pytest.mark.parametrize("output", ["brainproducts_triggerbox", "brainproducts_parallel"])
@pytest.mark.parametrize("pulse", [10, 20])
def test_actichamp_tester_honors_known_pulse_minimum(qtbot, hardware, output, pulse):
    dialog = _open_tester(
        qtbot, output=output, address=0x378, brainproducts_amplifier="actichamp",
        brainproducts_sampling_rate_hz=100, brainproducts_pulse_width_ms=pulse,
    )
    if output == "brainproducts_triggerbox":
        qtbot.waitUntil(lambda: len(hardware.tasks) == 1)
        hardware.tasks[0].complete()
        hardware.check.assert_called_once_with("COM42", baudrate=2_000_000)
    tasks_before = len(hardware.tasks)
    assert dialog.digit_buttons[0].isEnabled()
    if pulse == 10:
        assert not dialog.digit_buttons[7].isEnabled()
        assert dialog._digit_hint.text() == "Press 0 to reset the trigger lines."
        assert "20 ms" in dialog.status_label.text() and "100 Hz" in dialog.status_label.text()
        qtbot.keyClick(dialog, Qt.Key.Key_7)
        hardware.send.assert_not_called()
        assert len(hardware.tasks) == tasks_before

    code = 0 if pulse == 10 else 7
    assert dialog.digit_buttons[code].isEnabled()
    qtbot.keyClick(dialog, Qt.Key.Key_0 if code == 0 else Qt.Key.Key_7)
    assert len(hardware.tasks) == tasks_before + 1
    hardware.tasks[-1].complete()
    if output == "brainproducts_triggerbox":
        hardware.triggerbox.assert_called_once_with(port="COM42", pulse_width_ms=pulse)
        hardware.send.assert_called_once_with(hardware.triggerbox.return_value, code)
    else:
        hardware.parallel.assert_called_once_with(0x378, pulse_width_ms=pulse)
        hardware.send.assert_called_once_with(hardware.parallel.return_value, code)
    if pulse == 10:
        assert "20 ms" in dialog.status_label.text()
    _assert_dialog_geometry(qtbot, dialog)


@pytest.mark.parametrize("address,width", [(None, None), (0xD010, None), (None, 7)])
def test_egi_requires_its_own_address_and_pulse_width(qtbot, hardware, address, width):
    dialog = _open_tester(
        qtbot, output="egi_din", address=0x378, egi_parallel_address=address,
        egi_pulse_width_ms=width,
    )
    assert dialog.port_edit.isReadOnly()
    assert not dialog.check_port_button.isVisible()
    assert not any(button.isEnabled() for button in dialog.digit_buttons)
    required = "address" if address is None else "pulse width"
    assert required in dialog.status_label.text()
    dialog.word_code_edit.setText("55")
    assert not dialog.word_code_button.isEnabled()
    qtbot.keyClick(dialog.word_code_edit, Qt.Key.Key_Return)
    qtbot.keyClick(dialog, Qt.Key.Key_5)
    assert not hardware.tasks
    hardware.send.assert_not_called()
    _assert_dialog_geometry(qtbot, dialog)


def test_egi_uses_saved_transport_for_repeated_codes_idle_and_retry(qtbot, hardware):
    dialog = _open_tester(
        qtbot, output="brainproducts_parallel", address=0x378,
        egi_parallel_address=0xD010, egi_pulse_width_ms=7,
    )
    _select_output(dialog, "egi_din")
    assert dialog.port_edit.text() == "0xD010"
    assert "Net Station" in dialog.status_label.text()
    assert not hardware.tasks
    for digit in (5, 5, 0):
        qtbot.mouseClick(dialog.digit_buttons[digit], Qt.MouseButton.LeftButton)
        assert not dialog.digit_buttons[digit].isEnabled()
        hardware.tasks[-1].complete()
        hardware.egi.assert_called_with(0xD010, pulse_width_ms=7)
        hardware.send.assert_called_with(hardware.egi.return_value, digit)
        assert ("Net Station" if digit else "idle") in dialog.status_label.text()
    assert hardware.send.call_count == 3
    failure = OSError("Parallel driver unavailable")
    hardware.send.side_effect = failure
    qtbot.keyClick(dialog, Qt.Key.Key_1)
    hardware.tasks[-1].complete()
    assert hardware.popup.call_args.args == (
        dialog, f"{dialog.output_combo.currentText()} trigger 1", failure,
    )
    assert "failed" in dialog.status_label.text()
    assert str(failure) in dialog.status_label.toolTip()
    hardware.send.side_effect = None
    qtbot.keyClick(dialog, Qt.Key.Key_1)
    hardware.tasks[-1].complete()
    assert "DIN code 1" in dialog.status_label.text()
    hardware.parallel.assert_not_called()
    hardware.check.assert_not_called()
    hardware.discover.assert_not_called()
    _assert_dialog_geometry(qtbot, dialog)


@pytest.mark.parametrize("backend", ["egi_din", "ant_mylab_ttl"])
def test_wired_tester_sends_exact_byte_only_after_explicit_submit(qtbot, hardware, backend):
    dialog = _open_tester(
        qtbot, output=backend, egi_parallel_address=0xD010, egi_pulse_width_ms=7,
        ant_parallel_address=0xD030, ant_pulse_width_ms=6, ant_sampling_rate_hz=500,
    )
    transport = hardware.ant if backend == "ant_mylab_ttl" else hardware.egi
    field = dialog.word_code_edit
    field.setFocus()
    qtbot.waitUntil(field.hasFocus)
    for invalid in ("", "0", "256", "1280", "-1", "x55"):
        field.setText(invalid)
        qtbot.keyClick(field, Qt.Key.Key_Return)
        assert not dialog.word_code_button.isEnabled()
        assert not hardware.tasks
    field.clear()
    for index, code in enumerate((55, 55, 128, 255)):
        qtbot.keyClicks(field, str(code))
        assert field.text() == str(code)
        assert len(hardware.tasks) == index
        assert dialog.word_code_button.isEnabled()
        if index % 2:
            qtbot.mouseClick(dialog.word_code_button, Qt.MouseButton.LeftButton)
        else:
            qtbot.keyClick(field, Qt.Key.Key_Return)
        assert not dialog.word_code_button.isEnabled()
        qtbot.keyClick(field, Qt.Key.Key_Return)
        assert len(hardware.tasks) == index + 1
        hardware.tasks[-1].complete()
        hardware.send.assert_called_with(transport.return_value, code)
        if backend == "ant_mylab_ttl":
            transport.assert_called_with(0xD030, pulse_width_ms=6, sampling_rate_hz=500)
            assert "eego Recorder" in dialog.status_label.text()
        assert field.selectedText() == str(code)
        assert hardware.send.call_count == index + 1
    _assert_dialog_geometry(qtbot, dialog)
    _select_output(dialog, "unicorn_udp")
    assert not field.isVisible()
    assert not dialog.word_code_button.isVisible()
    assert not dialog.word_code_button.isEnabled()


@pytest.mark.parametrize("width,rate,required", [(6, None, "sampling rate"), (5, 500, "6 ms")])
def test_ant_tester_requires_matching_recorder_timing(qtbot, hardware, width, rate, required):
    dialog = _open_tester(
        qtbot, output="ant_mylab_ttl", ant_parallel_address=0xD030, ant_pulse_width_ms=width,
        ant_sampling_rate_hz=rate, egi_parallel_address=0xD010, egi_pulse_width_ms=7,
    )
    assert required in dialog.status_label.text()
    assert not dialog.digit_buttons[1].isEnabled()
    dialog.word_code_edit.setText("55")
    qtbot.keyClick(dialog.word_code_edit, Qt.Key.Key_Return)
    assert not dialog.word_code_button.isEnabled() and not hardware.tasks
    _assert_dialog_geometry(qtbot, dialog)


def test_ant_tester_reports_send_failure_and_allows_idle_reset(qtbot, hardware):
    dialog = _open_tester(
        qtbot, output="ant_mylab_ttl", ant_parallel_address=0xD030, ant_pulse_width_ms=6,
        ant_sampling_rate_hz=500,
    )
    error = OSError("Parallel driver unavailable")
    hardware.send.side_effect = error
    qtbot.keyClick(dialog, Qt.Key.Key_1)
    hardware.tasks[-1].complete()
    assert str(error) in dialog.status_label.toolTip()
    assert "failed" in dialog.status_label.text()
    assert hardware.popup.call_args.args[2] is error
    hardware.send.side_effect = None
    qtbot.mouseClick(dialog.digit_buttons[0], Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    hardware.send.assert_called_with(hardware.ant.return_value, 0)
    assert "idle" in dialog.status_label.text()


def test_tools_action_opens_tester_without_sending(qtbot, controller, tmp_path, hardware):
    document, window = open_created_project(controller, qtbot, tmp_path, "Trigger Tester Menu")
    saved_port = document.project.settings.triggers.serial_port
    assert window.trigger_tester_action in window.tools_menu.actions()
    assert window.trigger_tester_action.text() == "Trigger Tester"
    window.trigger_tester_action.trigger()

    dialog = window.findChild(TriggerTesterDialog)
    assert dialog is not None
    assert dialog.isVisible()
    qtbot.waitUntil(lambda: len(hardware.tasks) == 1)
    hardware.tasks[0].complete()
    hardware.send.assert_not_called()
    dialog.port_edit.setText("COM42")
    dialog.close()
    assert document.project.settings.triggers.serial_port == saved_port
    assert window.main_stack.currentWidget() is window.home_page


@pytest.mark.parametrize("udp_port", [None, 65535])
def test_unicorn_uses_saved_udp_endpoint_and_accepts_nonzero_digits(qtbot, hardware, udp_port):
    dialog = _open_tester(qtbot, output="unicorn_udp", udp_port=udp_port)
    expected_port = 1000 if udp_port is None else udp_port

    assert dialog.output_combo.currentText() == "Unicorn Recorder UDP"
    assert dialog.port_edit.isVisible() and dialog.port_edit.isReadOnly()
    assert dialog.port_edit.text() == f"127.0.0.1:{expected_port}"
    assert dialog.port_edit.accessibleName() == "UDP endpoint"
    assert not dialog.check_port_button.isVisible()
    assert not dialog.manual_port_button.isVisible()
    assert not dialog.find_port_button.isVisible()
    assert "Enable Trigger UDP Input" in dialog.status_label.text()
    assert not dialog.digit_buttons[0].isEnabled()
    assert all(button.isEnabled() for button in dialog.digit_buttons[1:])
    _assert_dialog_geometry(qtbot, dialog)

    qtbot.keyClick(dialog, Qt.Key.Key_0, Qt.KeyboardModifier.KeypadModifier)
    assert not hardware.tasks
    hardware.send.assert_not_called()

    qtbot.keyClick(dialog, Qt.Key.Key_9, Qt.KeyboardModifier.KeypadModifier)
    assert len(hardware.tasks) == 1
    assert not any(button.isEnabled() for button in dialog.digit_buttons)
    _assert_dialog_geometry(qtbot, dialog)
    hardware.tasks[-1].complete()

    hardware.unicorn.assert_called_once_with(expected_port)
    hardware.send.assert_called_once_with(hardware.unicorn.return_value, 9)
    hardware.check.assert_not_called()
    hardware.discover.assert_not_called()
    hardware.discover_biosemi.assert_not_called()
    assert dialog.status_label.text() == (
        "Studio submitted UDP trigger 9. Verify receipt in Unicorn Recorder."
    )
    _assert_dialog_geometry(qtbot, dialog)


def test_unicorn_reports_failure_inline_and_can_retry_or_switch_output(qtbot, hardware):
    dialog = _open_tester(qtbot, output="brainproducts_parallel", address=0xD010)
    assert dialog.digit_buttons[0].isEnabled()
    _select_output(dialog, "unicorn_udp")
    assert not hardware.tasks
    hardware.send.side_effect = OSError("UDP socket rejected the datagram")

    qtbot.mouseClick(dialog.digit_buttons[5], Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    assert "Unicorn Recorder UDP trigger test failed" in dialog.status_label.text()
    assert "UDP socket rejected the datagram" in dialog.status_label.toolTip()
    assert dialog.digit_buttons[5].isEnabled()
    assert not dialog.digit_buttons[0].isEnabled()
    assert hardware.popup.called
    _assert_dialog_geometry(qtbot, dialog)

    hardware.send.side_effect = None
    qtbot.mouseClick(dialog.digit_buttons[5], Qt.MouseButton.LeftButton)
    hardware.tasks[-1].complete()
    assert "Studio submitted UDP trigger 5" in dialog.status_label.text()
    assert dialog.status_label.toolTip() == ""
    _select_output(dialog, "brainproducts_parallel")
    assert dialog.port_edit.text() == "0xD010"
    assert dialog.digit_buttons[0].isEnabled()
    _assert_dialog_geometry(qtbot, dialog)


@pytest.mark.parametrize("delivery", ["worker", "result_first", "cleanup_first"])
def test_brainvision_missing_device_modal(qtbot, hardware, monkeypatch, delivery):
    from fpvs_studio.gui.window_helpers import _show_error_dialog
    from fpvs_studio.gui.workers import BackgroundTask

    hardware.discover.return_value = ()
    monkeypatch.setattr(tester_module, "_show_error_dialog", _show_error_dialog)
    observed = []

    def inspect_modal(box):
        def dismiss():
            active = QApplication.activeModalWidget() is box
            observed.append((active, box.windowTitle(), box.text()))
            box.accept()

        QTimer.singleShot(0, dismiss)
        box.setOption(QMessageBox.Option.DontUseNativeDialog, True)
        return QDialog.exec(box)

    monkeypatch.setattr(QMessageBox, "exec", inspect_modal)
    if delivery == "worker":
        monkeypatch.setattr(tester_module, "BackgroundTask", BackgroundTask)
    dialog = _open_tester(qtbot, output="brainproducts_triggerbox")

    def finish_attempt(expected_count):
        if delivery == "worker":
            qtbot.waitUntil(lambda: len(observed) == expected_count)
        else:
            task = hardware.tasks[-1]
            if delivery == "cleanup_first":
                task.finished.emit()
                assert not dialog.check_port_button.isEnabled()
                task.deliver_result()
            else:
                task.deliver_result()
                assert len(observed) == expected_count - 1
                task.finished.emit()
        assert len(observed) == expected_count
        assert dialog.check_port_button.isEnabled()
        assert dialog.digit_buttons[1].isEnabled()

    finish_attempt(1)
    assert observed[0][:2] == (True, "BrainVision (TriggerBox / Plus) connection check")
    assert "could not find a BrainVision TriggerBox" in dialog.status_label.text()
    qtbot.keyClick(dialog, Qt.Key.Key_5, Qt.KeyboardModifier.KeypadModifier)
    finish_attempt(2)
    qtbot.mouseClick(dialog.digit_buttons[5], Qt.MouseButton.LeftButton)
    finish_attempt(3)
    assert all(
        modal and "BrainVision" in title and "5" in title
        and "could not find a BrainVision TriggerBox" in message and "Connect it" in message
        for modal, title, message in observed[1:]
    )
    assert hardware.discover.call_count == 3
    hardware.check.assert_not_called()
    hardware.triggerbox.assert_not_called()
    hardware.send.assert_not_called()

    hardware.discover.return_value = (TriggerBoxPortCandidate("COM77", "TriggerBox Plus"),)
    qtbot.mouseClick(dialog.digit_buttons[5], Qt.MouseButton.LeftButton)
    if delivery != "worker":
        hardware.tasks[-1].complete()
    qtbot.waitUntil(lambda: dialog.status_label.text() == (
        "Studio sent trigger 5. Check BrainVision Recorder."
    ))
    assert len(observed) == 3
    hardware.info.assert_not_called()
    assert hardware.triggerbox.call_args.kwargs["port"] == "COM77"
    hardware.send.assert_called_once_with(hardware.triggerbox.return_value, 5)
