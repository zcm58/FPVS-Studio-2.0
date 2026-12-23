"""Send operator-selected test codes through the existing trigger adapters."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, Slot
from PySide6.QtGui import QKeyEvent, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.brainproducts import minimum_pulse_width_ms
from fpvs_studio.core.models import ProjectRecordingSettings, TriggerSettings
from fpvs_studio.gui.components import (
    apply_dialog_theme,
    mark_compact_action,
    mark_secondary_action,
)
from fpvs_studio.gui.window_helpers import _coerce_exception, _show_error_dialog
from fpvs_studio.gui.workers import BackgroundTask
from fpvs_studio.runtime.recording import validate_recording_configuration
from fpvs_studio.triggers.base import TriggerBackend
from fpvs_studio.triggers.biosemi_discovery import (
    biosemi_reconnected_port,
    discover_biosemi_ports,
    enumerate_com_ports,
)
from fpvs_studio.triggers.biosemi_errors import biosemi_port_error_message
from fpvs_studio.triggers.brainproducts_backend import BrainProductsTriggerBoxBackend
from fpvs_studio.triggers.brainproducts_discovery import (
    TriggerBoxDiscoveryError,
    discover_triggerbox_ports,
)
from fpvs_studio.triggers.brainproducts_errors import (
    triggerbox_failure_reason,
    triggerbox_port_error_message,
)
from fpvs_studio.triggers.manual import send_test_trigger
from fpvs_studio.triggers.parallel_backend import (
    AntMylabParallelBackend,
    EgiDinParallelBackend,
    ParallelPortBackend,
)
from fpvs_studio.triggers.serial_backend import SerialBackend, resolve_serial_port
from fpvs_studio.triggers.serial_port_access import SerialPortAccessError, check_serial_port_access
from fpvs_studio.triggers.unicorn_udp_backend import UnicornUDPBackend

LOGGER = logging.getLogger(__name__)

_WIRED_MARKERS = {"egi_din": ("DIN", "Net Station"), "ant_mylab_ttl": ("TTL", "eego Recorder")}


class _PortCheckError(RuntimeError):
    """A connection check with recovery guidance for the operator."""


class _PortMismatchError(_PortCheckError):
    """Driver evidence contradicts a previously selected generic port."""


@dataclass(frozen=True)
class _TestPort:
    port: str
    source: Literal["named", "reconnected", "selected"]


class _PortOperationError(RuntimeError):
    """The selected port was resolved, but opening or using it failed."""

    def __init__(self, target: _TestPort, failure: Exception) -> None:
        super().__init__(str(failure))
        self.target = target
        self.failure = failure


def _resolve_test_port(
    port: str, *, biosemi: bool, automatic: bool, disconnected: frozenset[str] | None,
    reconnected: str | None, checked: _TestPort | None, sending: bool,
) -> _TestPort:
    """Resolve metadata on the worker before opening an output or writing a byte."""
    if disconnected is not None:
        try:
            added = biosemi_reconnected_port(disconnected, enumerate_com_ports())
        except SerialPortAccessError as error:
            raise _PortCheckError(str(error)) from error
        return _TestPort(added, "reconnected")
    device = "BioSemi USB Trigger Interface" if biosemi else "BrainVision TriggerBox"
    try:
        ports = discover_biosemi_ports() if biosemi else tuple(
            candidate.port for candidate in discover_triggerbox_ports()
        )
    except (SerialPortAccessError, TriggerBoxDiscoveryError) as error:
        if sending or reconnected is not None:
            guidance = (
                f"Serial support for the {device} is unavailable. Repair or reinstall Studio."
                if isinstance(error.__cause__, ImportError)
                else f"Couldn’t list ports for the {device}. Check Device Manager and try again."
            )
            raise _PortCheckError(f"{guidance} Details: {error}") from error
        if automatic and not biosemi:
            raise
        LOGGER.warning("Cannot list %s ports: %s", device, error)
        ports = ()

    if checked is not None and checked.source == "named":
        if checked.port.upper() in ports:
            return checked
        raise _PortCheckError(
            f"Windows no longer lists the {device} on {checked.port.upper()}. "
            "Reconnect it and check the connection again."
        )
    if reconnected is not None:
        if ports and reconnected.upper() not in ports:
            raise _PortMismatchError(
                f"Windows lists the {device} on {', '.join(ports)} instead of {reconnected}. "
                "Use Find Port again or choose its current COM port."
            )
        if sending and not ports and checked is None:
            raise _PortCheckError(
                f"Use Find Port again to confirm the {device} is on {reconnected}."
            )
        return _TestPort(reconnected, "named" if ports else "reconnected")
    if automatic:
        if not ports and (not biosemi or sending):
            raise _PortCheckError(
                f"Studio could not find a {device}. Connect it and check again, "
                "or choose its port manually."
            )
        if len(ports) > 1:
            devices = "BioSemi interfaces" if biosemi else "BrainVision TriggerBoxes"
            action = "Use Find Port or choose a port." if biosemi else "Choose a port."
            raise _PortCheckError(
                f"Studio found multiple {devices}. {action} "
                f"Details: Detected ports: {', '.join(ports)}"
            )
        if ports:
            return _TestPort(ports[0], "named")
    elif ports and port.upper() not in ports:
        if len(ports) == 1:
            raise _PortMismatchError(
                f"You selected {port.upper()}. Windows lists the {device} "
                f"on {ports[0]}. Enter {ports[0]} or choose Use Automatic Detection."
            )
        raise _PortMismatchError(
            f"You selected {port.upper()}. Choose a listed {device} port. "
            f"Details: Detected ports: {', '.join(ports)}"
        )
    if sending and not ports and checked is None:
        raise _PortCheckError(
            f"Studio could not identify the {device} on {port}. "
            "Choose Check Port to confirm your selection before sending."
        )
    return _TestPort(port, "named" if ports else "selected")


class TriggerTesterDialog(QDialog):
    """Test a recording output with one operator-selected code at a time."""

    def __init__(
        self,
        configuration: dict[str, object],
        triggers: TriggerSettings,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Trigger Tester")
        self.setMinimumSize(560, 340)
        self.resize(self.minimumSize())
        self.setWindowModality(Qt.WindowModality.WindowModal)

        recording = ProjectRecordingSettings.model_validate(configuration)
        self._ports = {
            "serial": resolve_serial_port(triggers.serial_port),
            "brainproducts_triggerbox": recording.brainproducts_serial_port,
        }
        self._baudrate = triggers.baudrate
        self._pulse_width_ms = recording.brainproducts_pulse_width_ms
        self._brainproducts_amplifier = recording.brainproducts_amplifier
        self._brainproducts_sampling_rate_hz = recording.brainproducts_sampling_rate_hz
        self._parallel_address = recording.brainproducts_parallel_address
        self._wired_ports = {
            "egi_din": (recording.egi_parallel_address, recording.egi_pulse_width_ms),
            "ant_mylab_ttl": (recording.ant_parallel_address, recording.ant_pulse_width_ms),
        }
        self._ant_sampling_rate_hz = recording.ant_sampling_rate_hz
        self._wired_issues: dict[str, str] = {}
        for backend in _WIRED_MARKERS:
            options = recording.model_dump(exclude={"electrode_montage"})
            options["recording_backend"] = backend
            try:
                validate_recording_configuration(options)
            except ValueError as exc:
                self._wired_issues[backend] = str(exc)
        self._unicorn_udp_port = recording.unicorn_udp_port
        self._output = ""
        self._task: BackgroundTask | None = None
        self._resolved_port: _TestPort | None = None
        self._port_check_attempted = False
        self._disconnected_ports: frozenset[str] | None = None
        self._reconnected_port: str | None = None
        self._test_code = 0
        self._connection_notice: str | None = None
        self._pending_error: tuple[str, Exception, str | None] | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        form = QFormLayout()
        self.output_combo = QComboBox(self)
        self.output_combo.setPlaceholderText("Select an output")
        self.output_combo.addItem("BioSemi USB Trigger Interface", "serial")
        self.output_combo.addItem("BrainVision (TriggerBox / Plus)", "brainproducts_triggerbox")
        self.output_combo.addItem("BrainVision (actiCHamp parallel port)", "brainproducts_parallel")
        self.output_combo.addItem("Unicorn Recorder UDP", "unicorn_udp")
        self.output_combo.addItem("EGI Net Amps 400 (wired DIN)", "egi_din")
        self.output_combo.addItem("ANT Neuro eego mylab (8-bit wired TTL)", "ant_mylab_ttl")
        self.output_combo.setAccessibleName("Recording output")
        form.addRow("Recording output", self.output_combo)
        self.port_edit = QLineEdit(self)
        self._port_label = QLabel(self)
        self._port_label.setBuddy(self.port_edit)
        port_row = QHBoxLayout()
        port_row.addWidget(self.port_edit, 1)
        self.check_port_button = QPushButton("Check Port", self)
        self.check_port_button.setAutoDefault(False)
        self.check_port_button.setToolTip("Check the port without sending a trigger.")
        mark_secondary_action(self.check_port_button)
        self.check_port_button.clicked.connect(self._check_port)
        port_row.addWidget(self.check_port_button)
        self.manual_port_button = QPushButton(self)
        self.manual_port_button.setCheckable(True)
        self.manual_port_button.setAutoDefault(False)
        mark_secondary_action(self.manual_port_button)
        self.manual_port_button.toggled.connect(self._manual_port_toggled)
        port_row.addWidget(self.manual_port_button)
        form.addRow(self._port_label, port_row)
        layout.addLayout(form)

        self._digit_hint = QLabel(self)
        layout.addWidget(self._digit_hint)
        codes = QHBoxLayout()
        self.digit_buttons = tuple(QPushButton(str(code), self) for code in range(10))
        for code, button in enumerate(self.digit_buttons):
            button.setAccessibleName(f"Send trigger {code}")
            button.setAutoDefault(False)
            button.setAutoRepeat(False)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            button.setMinimumWidth(36)
            button.clicked.connect(lambda _checked=False, code=code: self._send(code))
            codes.addWidget(button, 1)
        layout.addLayout(codes)

        self.status_label = QLabel(self)
        self.status_label.setAccessibleName("Trigger status")
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.status_label.setMinimumHeight(4 * self.status_label.fontMetrics().lineSpacing())
        layout.addWidget(self.status_label, 1)

        actions = QHBoxLayout()
        self.find_port_button = QPushButton("Find Port…", self)
        self.find_port_button.setCheckable(True)
        self.find_port_button.setAutoDefault(False)
        self.find_port_button.setToolTip("Reconnect the USB cable to identify the BioSemi port.")
        mark_secondary_action(self.find_port_button)
        self.find_port_button.toggled.connect(self._find_port_toggled)
        actions.addWidget(self.find_port_button)
        self.word_code_label = QLabel(self)
        self.word_code_edit = QLineEdit(self)
        self.word_code_label.setBuddy(self.word_code_edit)
        self.word_code_edit.setMaximumWidth(85)
        self.word_code_button = QPushButton("Send code", self)
        self.word_code_button.setAutoDefault(False)
        self.word_code_edit.textChanged.connect(self._refresh_controls)
        self.word_code_edit.returnPressed.connect(self._send_word_code)
        self.word_code_button.clicked.connect(self._send_word_code)
        actions.addWidget(self.word_code_label)
        actions.addWidget(self.word_code_edit)
        actions.addWidget(self.word_code_button)
        actions.addStretch()
        self.close_button = QPushButton("Close", self)
        self.close_button.setAutoDefault(False)
        mark_secondary_action(self.close_button)
        self.close_button.clicked.connect(self.reject)
        actions.addWidget(self.close_button)
        layout.addLayout(actions)

        default_output = recording.recording_backend
        if default_output == "biosemi_active_three":
            default_output = "serial"
        self.output_combo.setCurrentIndex(self.output_combo.findData(default_output))
        self.output_combo.currentIndexChanged.connect(self._select_output)
        self.port_edit.textChanged.connect(self._port_changed)
        self.port_edit.returnPressed.connect(self._check_port)
        self._select_output()
        for button in (
            self.check_port_button, self.manual_port_button, self.find_port_button,
            self.word_code_button, self.close_button, *self.digit_buttons,
        ):
            mark_compact_action(button)
        apply_dialog_theme(self)
        for widget in (
            self, self.output_combo, self.port_edit, self.check_port_button,
            self.manual_port_button, *self.digit_buttons, self.find_port_button, self.close_button,
            self.word_code_edit, self.word_code_button,
        ):
            widget.installEventFilter(self)
        initial_focus: QWidget = self.output_combo
        if self.digit_buttons[1].isEnabled():
            initial_focus = self.digit_buttons[1]
        elif (
            not self._automatic_connection
            and self.port_edit.isEnabled()
            and not self.port_edit.isReadOnly()
        ):
            initial_focus = self.port_edit
        initial_focus.setFocus()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if not event.spontaneous():
            self._check_port()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if isinstance(event, QKeyEvent) and event.type() == QEvent.Type.KeyPress:
            if watched is self.word_code_edit:
                if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.isAutoRepeat():
                    return True
                return super().eventFilter(watched, event)
            code = event.key() - Qt.Key.Key_0
            editing_port = self.port_edit.hasFocus() and not self.port_edit.isReadOnly()
            if (
                0 <= code <= 9 and not editing_port and not self.output_combo.view().isVisible()
                and event.modifiers() in (
                    Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier,
                )
            ):
                if not event.isAutoRepeat():
                    self._send(code)
                return True
        return super().eventFilter(watched, event)

    def reject(self) -> None:
        if self._task is None:
            super().reject()

    @property
    def _automatic_connection(self) -> bool:
        return self._output in self._ports and not self.manual_port_button.isChecked()

    @Slot()
    def _select_output(self) -> None:
        if self._output in self._ports:
            self._ports[self._output] = self.port_edit.text()
        self._output = self.output_combo.currentData() or ""
        if self._output in _WIRED_MARKERS:
            name, _recorder = _WIRED_MARKERS[self._output]
            self.word_code_label.setText(f"{name} code (1–255)")
            self.word_code_edit.setAccessibleName(f"{name} code from 1 to 255")
            self.word_code_button.setAccessibleName(f"Send {name} code")
        for widget in (self.word_code_label, self.word_code_edit, self.word_code_button):
            widget.setVisible(self._output in _WIRED_MARKERS)
        with QSignalBlocker(self.manual_port_button):
            self.manual_port_button.setChecked(False)
        self._stop_finding_port()
        parallel = self._output == "brainproducts_parallel" or self._output in _WIRED_MARKERS
        unicorn = self._output == "unicorn_udp"
        if unicorn:
            label = "UDP endpoint"
            value = f"127.0.0.1:{self._unicorn_udp_port}"
            tip = "Match Recorder’s Trigger UDP Input. Set the port in Settings > Recording."
        elif parallel:
            label = "Parallel address"
            address = self._wired_ports.get(self._output, (self._parallel_address, None))[0]
            value = f"0x{address:X}" if address is not None else ""
            tip = ""
        else:
            label = "COM port"
            value = self._ports.get(self._output, "")
            tip = "Press Enter to check the COM port."
        self._port_label.setText(label)
        self.port_edit.setAccessibleName(label)
        self.port_edit.setReadOnly(parallel or unicorn)
        self.port_edit.setToolTip(tip)
        self.port_edit.setText(value)
        if self._actichamp_pulse_issue():
            digit_hint = "Press 0 to reset the trigger lines."
        elif unicorn:
            digit_hint = "Press 1–9 to send the matching trigger code."
        else:
            digit_hint = "Press 0–9 to send the matching trigger code."
        self._digit_hint.setText(digit_hint)
        self.digit_buttons[0].setToolTip(
            "Use codes 1–9 for Unicorn Recorder UDP tests." if unicorn else
            "0 resets the line to idle and may not appear as a marker."
        )
        self._port_changed()
        if self.isVisible():
            self._check_port()

    def _configuration_issue(self) -> str:
        if not self._output:
            return "Choose a recording output."
        if self._output == "brainproducts_parallel" and self._parallel_address is None:
            return "Set the parallel I/O address in Settings > Recording > Recording Setup."
        if self._output in self._wired_issues:
            return self._wired_issues[self._output]
        if self.find_port_button.isChecked():
            return "Finish finding the BioSemi interface before sending a trigger."
        if self._automatic_connection:
            return "" if self._resolved_port is not None else "Check the device connection."
        if self._output in self._ports:
            port = self.port_edit.text().strip()
            if not port:
                return "Enter the COM port for this output."
            if self._resolved_port is None or self._resolved_port.port != port:
                return "Check the COM port before sending a trigger."
        return ""

    def _actichamp_pulse_issue(self) -> str:
        is_actichamp = self._output == "brainproducts_parallel" or (
            self._output == "brainproducts_triggerbox"
            and self._brainproducts_amplifier == "actichamp"
        )
        rate = self._brainproducts_sampling_rate_hz
        if not is_actichamp or rate is None:
            return ""
        try:
            minimum = minimum_pulse_width_ms("actichamp", rate)
        except ValueError:
            return "Set the actiCHamp EEG sampling rate in Settings > Recording."
        if self._pulse_width_ms >= minimum:
            return ""
        return (
            f"At {rate} Hz, actiCHamp needs at least {minimum:g} ms per trigger. "
            f"Increase the {self._pulse_width_ms} ms pulse in Settings > Recording."
        )

    @Slot()
    def _port_changed(self) -> None:
        self._resolved_port = None
        self._port_check_attempted = False
        status = (
            "Enable Trigger UDP Input in Unicorn Recorder and record to verify markers."
            if self._output == "unicorn_udp"
            else self._configuration_issue() or self._actichamp_pulse_issue()
        )
        if self._output in _WIRED_MARKERS and not status:
            name, recorder = _WIRED_MARKERS[self._output]
            status = f"Start recording in {recorder} to verify the {name} markers."
        self.status_label.setText(status)
        self.status_label.setToolTip("")
        self._refresh_controls()

    @Slot(bool)
    def _manual_port_toggled(self, manual: bool) -> None:
        self._port_changed()
        if manual:
            self.port_edit.setFocus()
        elif self.isVisible():
            self._check_port()

    @Slot(bool)
    def _find_port_toggled(self, finding: bool) -> None:
        self._disconnected_ports = None
        self._port_changed()
        if finding:
            self.status_label.setText(
                "Unplug the BioSemi USB Trigger Interface from this computer, "
                "then choose Scan Unplugged."
            )

    def _stop_finding_port(self) -> None:
        with QSignalBlocker(self.find_port_button):
            self.find_port_button.setChecked(False)
        self._disconnected_ports = None

    def _refresh_controls(self) -> None:
        idle = self._task is None
        automatic = self._automatic_connection
        serial = self._output in self._ports
        finding = self.find_port_button.isChecked()
        self.output_combo.setEnabled(idle)
        self.port_edit.setVisible(not (automatic or finding))
        self.port_edit.setEnabled(idle and bool(self._output))
        if serial:
            self._port_label.setText("Connection" if automatic or finding else "COM port")
        self.manual_port_button.setVisible(serial and not finding)
        self.manual_port_button.setEnabled(idle)
        self.manual_port_button.setText("Choose Port…" if automatic else "Use Automatic Detection")
        self.find_port_button.setVisible(self._output == "serial")
        self.find_port_button.setEnabled(idle)
        self.find_port_button.setText("Cancel Find" if finding else "Find Port…")
        self.check_port_button.setVisible(serial)
        if finding:
            check_label = (
                "Scan Unplugged" if self._disconnected_ports is None else "Find Connected Port"
            )
        else:
            check_label = "Check Connection" if automatic else "Check Port"
        self.check_port_button.setText(check_label)
        self.check_port_button.setEnabled(
            idle and serial and (automatic or finding or bool(self.port_edit.text().strip())),
        )
        self.close_button.setEnabled(idle)
        can_send = idle and (
            (self._port_check_attempted and not finding)
            if serial else not self._configuration_issue()
        )
        self.word_code_edit.setReadOnly(not idle)
        self.word_code_button.setEnabled(
            self._output in _WIRED_MARKERS and can_send and self._entered_word_code() is not None,
        )
        pulse_issue = self._actichamp_pulse_issue()
        for code, button in enumerate(self.digit_buttons):
            button.setEnabled(can_send and (
                not pulse_issue if code else self._output != "unicorn_udp"
            ))

    @Slot()
    def _check_port(self) -> None:
        self._check_or_send_serial(None)

    def _check_or_send_serial(self, code: int | None) -> None:
        output, port = self._output, self.port_edit.text().strip()
        automatic = self._automatic_connection
        finding = self.find_port_button.isChecked()
        if (
            self._task is not None or output not in self._ports
            or not (automatic or finding or port)
        ):
            return
        biosemi = output == "serial"
        device = "BioSemi USB Trigger Interface" if biosemi else "BrainVision TriggerBox"
        baudrate = self._baudrate if biosemi else 2_000_000
        pulse_width_ms = self._pulse_width_ms
        if code is None:
            self._resolved_port = None
        checked = self._resolved_port
        self._port_check_attempted = True
        disconnected = self._disconnected_ports
        reconnected = self._reconnected_port if automatic and biosemi else None
        if finding and disconnected is None:
            self._start_task(
                enumerate_com_ports, "Scanning for serial ports…",
                succeeded=self._remember_disconnected_ports, failed=self._show_reconnect_scan_error,
            )
            return

        def use_port(target: _TestPort) -> None:
            if code is not None:
                backend: TriggerBackend
                if biosemi:
                    backend = SerialBackend(port=target.port, baudrate=baudrate)
                else:
                    backend = BrainProductsTriggerBoxBackend(
                        port=target.port, pulse_width_ms=pulse_width_ms,
                    )
                send_test_trigger(backend, code)
                return

            identified = target.source != "selected"
            try:
                result = check_serial_port_access(target.port, baudrate=baudrate)
            except SerialPortAccessError as error:
                if biosemi and identified:
                    guidance = biosemi_port_error_message(target.port.upper(), error)
                    raise _PortCheckError(f"{guidance} Details: {error}") from error
                raise
            if result.accessible:
                return
            if biosemi and not identified:
                raise RuntimeError(result.access_error)
            port_name = target.port.upper()
            LOGGER.warning(
                "%s access check failed on %s: %s", device, port_name, result.access_error,
            )
            format_error = biosemi_port_error_message if biosemi else triggerbox_port_error_message
            guidance = format_error(port_name, result.access_error)
            if finding:
                guidance = f"Studio found the reconnected interface on {port_name}. {guidance}"
            elif reconnected is not None:
                guidance = f"The reconnect identified the interface on {port_name}. {guidance}"
            elif identified:
                guidance = f"Windows lists the {device} on {port_name}. {guidance}"
            elif triggerbox_failure_reason(result.access_error) == "missing":
                guidance = (
                    f"Windows could not find the selected port {port_name}. Connect the TriggerBox "
                    "and check its port in Device Manager."
                )
            raise _PortCheckError(f"{guidance} Details: {result.access_error}")

        def check_or_send() -> tuple[str, _TestPort]:
            target = _resolve_test_port(
                port, biosemi=biosemi, automatic=automatic, disconnected=disconnected,
                reconnected=reconnected, checked=checked, sending=code is not None,
            )
            try:
                use_port(target)
            except Exception as error:
                raise _PortOperationError(target, error) from error
            return output, target

        status = f"Connecting to the {device}…" if automatic or finding else f"Checking {port}…"
        if code is None:
            self._start_task(
                check_or_send, status,
                succeeded=self._show_port_access_success, failed=self._remember_port_access_error,
            )
        else:
            self._start_task(
                check_or_send, f"Sending trigger {code}…",
                succeeded=self._show_serial_send_success, failed=self._remember_send_error,
            )

    @Slot(object)
    def _remember_disconnected_ports(self, ports: frozenset[str]) -> None:
        self._disconnected_ports = ports
        self.status_label.setText(
            "Reconnect the BioSemi USB Trigger Interface, then choose Find Connected Port."
        )

    @Slot(object)
    def _show_reconnect_scan_error(self, error: object) -> None:
        self.status_label.setText(
            "Studio could not list serial ports. Check Device Manager and retry."
        )
        self.status_label.setToolTip(str(error))
        self._queue_connection_error(_coerce_exception(error))

    def _entered_word_code(self) -> int | None:
        text = self.word_code_edit.text().strip()
        if len(text) > 3 or not text.isascii() or not text.isdecimal():
            return None
        code = int(text)
        return code if 1 <= code <= 255 else None

    @Slot()
    def _send_word_code(self) -> None:
        code = self._entered_word_code()
        if code is not None and self.word_code_button.isEnabled():
            self.word_code_edit.setFocus()
            self._send(code)

    def _send(self, code: int) -> None:
        button = self.digit_buttons[code] if 0 <= code <= 9 else self.word_code_button
        if not button.isEnabled():
            return
        self._test_code = code
        output = self._output
        if output in self._ports:
            self._check_or_send_serial(code)
            return
        address = self._parallel_address
        pulse_width_ms = self._pulse_width_ms
        word_address, word_width = self._wired_ports.get(output, (None, None))
        ant_rate = self._ant_sampling_rate_hz
        unicorn_port = self._unicorn_udp_port

        def send() -> int:
            backend: TriggerBackend
            if output == "brainproducts_parallel" and address is not None:
                backend = ParallelPortBackend(address, pulse_width_ms=pulse_width_ms)
            elif output == "egi_din" and word_address is not None and word_width is not None:
                backend = EgiDinParallelBackend(word_address, pulse_width_ms=word_width)
            elif (output == "ant_mylab_ttl" and word_address is not None
                  and word_width is not None and ant_rate is not None):
                backend = AntMylabParallelBackend(
                    word_address, pulse_width_ms=word_width, sampling_rate_hz=ant_rate,
                )
            elif output == "unicorn_udp":
                backend = UnicornUDPBackend(unicorn_port)
            else:
                raise ValueError("Choose a configured recording output.")
            send_test_trigger(backend, code)
            return code

        self._start_task(
            send, f"Sending trigger {code}…",
            succeeded=self._show_send_success, failed=self._remember_send_error,
        )

    def _start_task(
        self, callback: Callable[[], object], status: str, *,
        succeeded: Callable[..., None], failed: Callable[..., None],
    ) -> None:
        task = BackgroundTask(parent_widget=self, callback=callback)
        self._task = task
        self.status_label.setText(status)
        self.status_label.setToolTip("")
        self._refresh_controls()
        # The worker result and native thread cleanup arrive on separate signal paths.
        self._result_received = False
        self._thread_finished = False
        task.succeeded.connect(succeeded)
        task.succeeded.connect(self._result_ready)
        task.failed.connect(failed)
        task.failed.connect(self._result_ready)
        task.finished.connect(self._thread_ready)
        try:
            task.start()
        except RuntimeError as error:
            LOGGER.warning("Trigger Tester worker could not start: %s", error)
            self.status_label.setText(
                "Studio could not start the operation. Restart Studio and retry."
            )
            self._pending_error = (
                self.output_combo.currentText(), error, self.status_label.text(),
            )
            task.deleteLater()
            self._finish_task()

    @Slot(object)
    def _show_port_access_success(self, endpoint: tuple[str, _TestPort]) -> None:
        output, result = endpoint
        if output != self._output:
            return
        port = result.port
        identified = result.source != "selected"
        recorder = "ActiView" if output == "serial" else "BrainVision Recorder"
        device = self.output_combo.currentText()
        connection = (
            f"Connected to {device} on {port}." if identified
            else f"Studio opened {port}. Check that your {device} is on this port."
        )
        pulse_issue = self._actichamp_pulse_issue()
        next_step = pulse_issue or f"Send a test marker and check {recorder}."
        self._connection_notice = f"{connection} {next_step}"
        if self._automatic_connection or self.find_port_button.isChecked():
            if self.find_port_button.isChecked():
                self._reconnected_port = port
            self._stop_finding_port()
            with QSignalBlocker(self.manual_port_button):
                self.manual_port_button.setChecked(not identified)
            self._resolved_port = result
            if identified:
                device, recorder = (
                    ("BioSemi USB Trigger Interface", "ActiView") if output == "serial"
                    else ("BrainVision TriggerBox", "Recorder")
                )
                self.status_label.setText(
                    pulse_issue or f"FPVS Studio has successfully connected to the {device}."
                )
                self.status_label.setToolTip(
                    "" if pulse_issue else f"Send a test trigger and check for it in {recorder}.",
                )
            else:
                self.status_label.setText(self._configuration_issue() or pulse_issue)
            return
        if port == self.port_edit.text().strip():
            self._resolved_port = result
        self.status_label.setText(self._configuration_issue() or pulse_issue)

    def _queue_connection_error(self, failure: Exception) -> None:
        self._pending_error = (
            f"{self.output_combo.currentText()} connection check",
            failure, self.status_label.text(),
        )

    def _port_failure(self, error: object) -> Exception:
        if isinstance(error, _PortOperationError):
            self._resolved_port = error.target
            return error.failure
        if isinstance(error, _PortMismatchError):
            self._resolved_port = None
        return _coerce_exception(error)

    @Slot(object)
    def _remember_port_access_error(self, error: object) -> None:
        failure = self._port_failure(error)
        if isinstance(failure, (_PortCheckError, TriggerBoxDiscoveryError)):
            message, _, details = str(failure).partition("Details:")
            self.status_label.setText(message.strip())
            self.status_label.setToolTip(details.strip())
            self._queue_connection_error(failure)
            return
        if self._output == "brainproducts_triggerbox" or self.find_port_button.isChecked():
            if isinstance(failure, (ImportError, SerialPortAccessError)):
                self.status_label.setText(
                    "Studio could not check the connection because serial support is "
                    "unavailable. Repair or reinstall Studio, then try again."
                )
            else:
                self.status_label.setText(
                    "Check the USB cable and the port in Device Manager, then retry."
                )
            self.status_label.setToolTip(str(failure))
            self._queue_connection_error(failure)
            return
        with QSignalBlocker(self.manual_port_button):
            self.manual_port_button.setChecked(True)
        port = self.port_edit.text().strip()
        guidance = biosemi_port_error_message(port, failure)
        self.status_label.setText(guidance)
        self.status_label.setToolTip(str(failure))
        self._pending_error = ("BioSemi Serial Port Error", failure, guidance)

    @Slot(object)
    def _show_serial_send_success(self, endpoint: tuple[str, _TestPort]) -> None:
        output, result = endpoint
        if output != self._output:
            return
        self._resolved_port = result
        self._show_send_success(self._test_code)

    @Slot(object)
    def _show_send_success(self, code: object) -> None:
        if self._output in _WIRED_MARKERS:
            name, recorder = _WIRED_MARKERS[self._output]
            self.status_label.setText(
                "Studio wrote 0 (idle)." if code == 0
                else f"Studio sent {name} code {code}. Check the event in {recorder}."
            )
            return
        if self._output == "unicorn_udp":
            self.status_label.setText(
                f"Studio submitted UDP trigger {code}. Verify receipt in Unicorn Recorder."
            )
            return
        recorder = "ActiView" if self._output == "serial" else "BrainVision Recorder"
        if code == 0:
            guidance = self._actichamp_pulse_issue() or "It may not appear as a marker."
            self.status_label.setText(f"Studio wrote 0 (idle). {guidance}")
        else:
            self.status_label.setText(f"Studio sent trigger {code}. Check {recorder}.")

    @Slot(object)
    def _remember_send_error(self, error: object) -> None:
        failure = self._port_failure(error)
        output = self.output_combo.currentText()
        if self._output in self._ports:
            message, _, details = str(failure).partition("Details:")
            self.status_label.setText(message.strip())
            self.status_label.setToolTip(details.strip())
            self._pending_error = (f"{output} trigger {self._test_code}", failure, message.strip())
            return
        if self._output == "unicorn_udp":
            recovery = (
                f"Enable Trigger UDP Input in Unicorn Recorder and check UDP port "
                f"{self._unicorn_udp_port}."
            )
        else:
            address = (self._wired_ports[self._output][0] if self._output in self._wired_ports
                       else self._parallel_address)
            recovery = f"Check the parallel driver, I/O address {address} and trigger cable."
        self.status_label.setText(f"{output} trigger test failed. {recovery}")
        self.status_label.setToolTip(str(failure))
        self._pending_error = (
            f"{output} trigger {self._test_code}", failure, f"{failure}\n\n{recovery}",
        )

    @Slot()
    def _result_ready(self) -> None:
        self._result_received = True
        if self._thread_finished:
            self._finish_task()

    @Slot()
    def _thread_ready(self) -> None:
        self._thread_finished = True
        if self._result_received:
            self._finish_task()

    @Slot()
    def _finish_task(self) -> None:
        self._task = None
        notice, self._connection_notice = self._connection_notice, None
        error, self._pending_error = self._pending_error, None
        self._refresh_controls()
        if self.word_code_edit.hasFocus():
            self.word_code_edit.selectAll()
        elif self.digit_buttons[1].isEnabled():
            self.digit_buttons[1].setFocus()
        elif self.check_port_button.isEnabled():
            self.check_port_button.setFocus()
        if error is not None and self.isVisible():
            title, failure, message = error
            _show_error_dialog(self, title, failure, message=message)
        elif notice and self.isVisible():
            QMessageBox.information(self, "Trigger Tester connection", notice)
