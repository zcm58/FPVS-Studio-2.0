"""Project recording preferences and Recorder launch-check guidance."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, cast

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QHideEvent, QIntValidator, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.brainproducts import (
    AMPLIFIER_LABELS,
    minimum_pulse_width_ms,
    supported_sampling_rates_hz,
)
from fpvs_studio.core.models import ProjectRecordingSettings
from fpvs_studio.core.recording_hardware import recording_montage_choices
from fpvs_studio.gui.biosemi_port_selector import BioSemiPortSelector
from fpvs_studio.gui.components import (
    DialogHeader,
    apply_dialog_theme,
    mark_form_field_action,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.parallel_port_selector import ParallelPortSelector
from fpvs_studio.gui.update_lifecycle import UpdateJob, UpdateTaskResult, update_lifecycle
from fpvs_studio.gui.window_helpers import _show_error_dialog
from fpvs_studio.runtime.recording import (
    UNICORN_VALIDATION_NOTE,
    recording_backend_label,
    validate_recording_configuration,
)
from fpvs_studio.triggers.brainproducts_discovery import (
    TriggerBoxDiscoveryError,
    TriggerBoxPortCandidate,
    discover_triggerbox_ports,
)
from fpvs_studio.triggers.brainproducts_errors import (
    triggerbox_failure_reason,
    triggerbox_port_error_message,
)
from fpvs_studio.triggers.serial_backend import resolve_serial_port
from fpvs_studio.triggers.serial_port_access import SerialPortAccessError

if TYPE_CHECKING:
    from fpvs_studio.gui.document import ProjectDocument

_LOGGER = logging.getLogger(__name__)

RECORDING_HARDWARE_CHOICES = (
    ("BioSemi ActiveTwo", "serial"),
    ("BioSemi ActiveThree", "biosemi_active_three"),
    ("Brain Products / BrainVision (TriggerBox/Plus)", "brainproducts_triggerbox"),
    ("Brain Products / BrainVision (Parallel port)", "brainproducts_parallel"),
    ("Unicorn Hybrid Black", "unicorn_udp"),
    ("EGI Net Amps 400 (wired DIN)", "egi_din"),
    ("ANT Neuro eego mylab (8-bit wired TTL)", "ant_mylab_ttl"),
)


def _add_trigger_support(
    form: QFormLayout, device: QComboBox, *, compact: bool = False,
) -> QLabel:
    status = QLabel(device.parentWidget())
    status.setWordWrap(True)
    mark_text_role(status, "supporting")
    status.setToolTip("Check the recorded markers and their timing on your equipment.")
    form.addRow("Trigger support", status)

    def update_status() -> None:
        backend = device.currentData()
        if backend in (
            "serial", "biosemi_active_three", "brainproducts_triggerbox",
            "brainproducts_parallel", "unicorn_udp",
        ):
            text = "Verified" if compact else "Verified Trigger Support"
        elif backend in ("egi_din", "ant_mylab_ttl"):
            text = (
                "Software verified. Hardware verification pending."
                if compact else "Software Verified; Hardware Verification Pending"
            )
        else:
            text = ""
        status.setText(text)
        device.setAccessibleDescription(f"Trigger support: {text}" if text else "")
        form.setRowVisible(status, bool(text))

    device.currentIndexChanged.connect(update_status)
    update_status()
    return status


class _ElectrodeMontageCombo(QComboBox):
    """Offer the selected recorder's cap layouts without guessing variable wiring."""

    def set_recording(
        self, backend: str | None, saved: object = None, *, show_invalid: bool = False,
    ) -> None:
        choices = recording_montage_choices(backend or "")
        self.blockSignals(True)
        try:
            self.clear()
            if len(choices) != 1:
                self.addItem("Not specified", None)
            for montage_id, label in choices:
                self.addItem(label, montage_id)
            index = self.findData(saved)
            if saved is not None and index < 0 and show_invalid:
                self.addItem("Invalid saved montage — choose again", saved)
                index = self.count() - 1
            self.setCurrentIndex(max(0, index))
            self.setEnabled(len(choices) > 1 or self.count() > 1)
        finally:
            self.blockSignals(False)


class DefaultRecordingHardwareDialog(QDialog):
    """Choose this computer's hardware before Welcome, at 640x300."""

    def __init__(self, parent: QWidget | None = None, *, error_message: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Default EEG Hardware")
        self.setMinimumSize(640, 300)
        self.resize(self.minimumSize())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)
        layout.addWidget(DialogHeader(
            "Default EEG hardware",
            "Please select your default EEG hardware. You can change this choice later.",
            parent=self,
        ))
        self.hardware_combo = QComboBox(self)
        self.hardware_combo.setAccessibleName("Default EEG hardware")
        self.hardware_combo.addItem("Select EEG hardware", None)
        for label, backend in RECORDING_HARDWARE_CHOICES:
            self.hardware_combo.addItem(label, backend)
        layout.addWidget(self.hardware_combo)
        self.montage_combo = _ElectrodeMontageCombo(self)
        self.montage_combo.setAccessibleName("Default electrode montage")
        self.montage_combo.set_recording(None)
        form = QFormLayout()
        self.trigger_support_label = _add_trigger_support(form, self.hardware_combo)
        form.addRow("Electrode montage", self.montage_combo)
        layout.addLayout(form)
        self.error_label = QLabel(error_message, self)
        self.error_label.setWordWrap(True)
        self.error_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.error_label)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.exit_button = QPushButton("Exit FPVS Studio", self)
        self.exit_button.setAutoDefault(False)
        mark_secondary_action(self.exit_button)
        self.exit_button.clicked.connect(self.reject)
        buttons.addWidget(self.exit_button)
        self.continue_button = QPushButton("Continue", self)
        mark_primary_action(self.continue_button)
        self.continue_button.setEnabled(False)
        self.continue_button.clicked.connect(self.accept)
        buttons.addWidget(self.continue_button)
        layout.addLayout(buttons)
        self.hardware_combo.currentIndexChanged.connect(self._recording_changed)
        apply_dialog_theme(self)

    @property
    def selected_backend(self) -> str | None:
        value = self.hardware_combo.currentData()
        return value if (
            isinstance(value, str)
            and value in {backend for _, backend in RECORDING_HARDWARE_CHOICES}
        ) else None

    def _recording_changed(self) -> None:
        self.montage_combo.set_recording(self.selected_backend, self.montage_combo.currentData())
        self.continue_button.setEnabled(self.selected_backend is not None)

    @property
    def selected_montage(self) -> str | None:
        return cast(str | None, self.montage_combo.currentData())

    def accept(self) -> None:
        if self.selected_backend is not None:
            super().accept()


def recording_preference_summary(configuration: dict[str, object]) -> str:
    """Describe the saved device or indicate that setup is required."""

    try:
        backend = validate_recording_configuration(configuration)
        label = recording_backend_label(configuration)
    except ValueError:
        return "Recording Setup required before recording."
    if backend == "unicorn_udp":
        return f"{label} — Recorder check before launch"
    if configuration.get("recording_backend") is None:
        return f"{label} (legacy project serial settings)"
    return label


class _WiredMarkerFields:
    """Keep separate port and pulse drafts for each parallel marker interface."""

    def __init__(
        self, form: QFormLayout, parent: QWidget, configuration: dict[str, object],
        *, prefix: str, pulse_name: str,
    ) -> None:
        self.form = form
        self.prefix = prefix
        self.address = ParallelPortSelector(
            configuration.get(f"{prefix}_parallel_address"), parent, name_prefix=prefix,
        )
        form.addRow("Parallel I/O address (hex)", self.address)
        self.rate: QLineEdit | None = None
        if prefix == "ant":
            self.rate = self._number_field(parent, configuration, "sampling_rate_hz", 16384)
            self.rate.setAccessibleName("eego Recorder sampling rate in Hz")
            self.rate.setToolTip("Match the sampling rate in eego Recorder.")
            form.addRow("Recorder sampling rate (Hz)", self.rate)
        self.pulse = self._number_field(parent, configuration, "pulse_width_ms", 1000)
        if prefix == "egi":
            self.pulse.setObjectName("egi_din_pulse_width_edit")
        self.pulse.setAccessibleName(f"{pulse_name} pulse width in milliseconds")
        self.pulse.setToolTip("Sets both pulse duration and the shortest gap between pulses.")
        form.addRow(f"{pulse_name} pulse width (ms)", self.pulse)
        self.saved: dict[str, object] = {
            key: configuration[key] for key in self.draft() if configuration.get(key) is not None
        }

    def _number_field(
        self, parent: QWidget, configuration: dict[str, object], suffix: str, maximum: int,
    ) -> QLineEdit:
        key = f"{self.prefix}_{suffix}"
        value = configuration.get(key)
        field = QLineEdit(str(value) if value is not None else "", parent)
        field.setObjectName(f"{key}_edit")
        field.setValidator(QIntValidator(1, maximum, field))
        return field

    def set_visible(self, visible: bool) -> None:
        self.form.setRowVisible(self.address, visible)
        self.form.setRowVisible(self.pulse, visible)
        if self.rate is not None:
            self.form.setRowVisible(self.rate, visible)

    def draft(self) -> dict[str, object]:
        def number(field: QLineEdit) -> int | str:
            value = field.text()
            if len(value) <= 5 and value.isascii() and value.isdecimal():
                return int(value)
            return value

        values: dict[str, object] = {
            f"{self.prefix}_parallel_address": self.address.address,
            f"{self.prefix}_pulse_width_ms": number(self.pulse),
        }
        if self.rate is not None:
            values[f"{self.prefix}_sampling_rate_hz"] = number(self.rate)
        return values


class RecordingSetupEditor(QWidget):
    """Edit a recording draft without choosing where or when it is saved."""

    draft_changed = Signal()

    def __init__(
        self, configuration: dict[str, object], parent: QWidget | None = None,
        *, computer_default: bool = False, biosemi_serial_port: str | None = "COM3",
        biosemi_serial_baudrate: int = 115200, in_settings: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("recording_setup_editor")
        self._computer_default = computer_default
        self._in_settings = in_settings
        self._port_detection_job: UpdateJob | None = None
        self._detection_started = False
        self._discovery_dismissed = False
        self._port_detection_candidates: tuple[TriggerBoxPortCandidate, ...] | None = None
        self._port_access_checked = False
        # First-time setup uses COM3 as a placeholder. Once timing has been saved,
        # COM3 is a selected port just like any other value.
        self._keep_triggerbox_port = (
            configuration.get("brainproducts_serial_port", "COM3") != "COM3"
            or (configuration.get("brainproducts_amplifier") is not None
                and configuration.get("brainproducts_sampling_rate_hz") is not None)
        )
        # Inactive invalid edits remain visible when returning to that device, but
        # cannot corrupt an otherwise valid recording choice when applying another.
        udp_port = configuration.get("unicorn_udp_port", 1000)
        self._valid_udp_port = (
            udp_port if type(udp_port) is int and 1 <= udp_port <= 65535 else 1000
        )
        triggerbox_port = configuration.get("brainproducts_serial_port", "COM3")
        self._valid_triggerbox_port = (
            triggerbox_port.strip()
            if isinstance(triggerbox_port, str) and triggerbox_port.strip() else "COM3"
        )
        parallel_address = configuration.get("brainproducts_parallel_address")
        self._valid_parallel_address = (
            parallel_address
            if type(parallel_address) is int and 1 <= parallel_address <= 65535 else None
        )
        pulse_width = configuration.get("brainproducts_pulse_width_ms", 10)
        self._valid_pulse_width = (
            pulse_width if type(pulse_width) is int and 1 <= pulse_width <= 1000 else 10
        )
        self._valid_amplifier = configuration.get("brainproducts_amplifier")
        self._valid_sampling_rate = configuration.get("brainproducts_sampling_rate_hz")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.backend_combo = QComboBox(self)
        self.backend_combo.setObjectName("recording_backend_combo")
        self.backend_combo.addItem("BioSemi ActiveTwo (serial)", "serial")
        self.backend_combo.addItem("BioSemi ActiveThree", "biosemi_active_three")
        self.backend_combo.addItem(
            "Brain Products / BrainVision (TriggerBox/Plus)", "brainproducts_triggerbox",
        )
        self.backend_combo.addItem(
            "Brain Products / BrainVision (Parallel port)", "brainproducts_parallel",
        )
        self.backend_combo.addItem("Unicorn Recorder UDP", "unicorn_udp")
        self.backend_combo.addItem("EGI Net Amps 400 (wired DIN)", "egi_din")
        self.backend_combo.addItem("ANT Neuro eego mylab (8-bit wired TTL)", "ant_mylab_ttl")
        backend = configuration.get("recording_backend")
        if backend is None:
            backend = "serial"
        index = self.backend_combo.findData(backend)
        if index < 0:
            self.backend_combo.addItem("Invalid saved choice — select a recording device", backend)
            index = self.backend_combo.count() - 1
        self.backend_combo.setCurrentIndex(index)
        self.montage_combo = _ElectrodeMontageCombo(self)
        self.montage_combo.setAccessibleName("Electrode montage")
        self.montage_combo.set_recording(
            str(backend), configuration.get("electrode_montage"), show_invalid=True,
        )
        self.port_edit = QLineEdit(str(configuration.get("unicorn_udp_port", 1000)), self)
        self.port_edit.setObjectName("unicorn_udp_port_edit")
        self.port_edit.setValidator(QIntValidator(1, 65535, self.port_edit))
        self.port_edit.setAccessibleName("Unicorn Recorder UDP port")
        self.port_edit.setToolTip(
            "Match Recorder’s UDP input port. Enter a whole number from 1 to 65535."
        )
        self.biosemi_port_selector = BioSemiPortSelector(
            biosemi_serial_port, biosemi_serial_baudrate, self,
        )
        self.parallel_port_selector = ParallelPortSelector(parallel_address, self)
        self.brainproducts_parallel_combo = self.parallel_port_selector.combo
        self.brainproducts_parallel_edit = self.parallel_port_selector.edit
        self.detect_parallel_ports_button = self.parallel_port_selector.detect_button
        self.brainproducts_port_combo = QComboBox(self)
        self.brainproducts_port_combo.setEditable(True)
        self.brainproducts_port_combo.setAccessibleName("Brain Products TriggerBox COM port")
        self.brainproducts_port_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.brainproducts_port_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon,
        )
        self.brainproducts_port_combo.setMinimumContentsLength(8)
        self.brainproducts_port_combo.setEditText(
            str(configuration.get("brainproducts_serial_port", "COM3")),
        )
        self.brainproducts_port_edit = cast(QLineEdit, self.brainproducts_port_combo.lineEdit())
        self.brainproducts_port_edit.setObjectName("brainproducts_serial_port_edit")
        self.brainproducts_port_edit.setAccessibleName("Brain Products TriggerBox COM port")
        self.brainproducts_port_edit.setToolTip(
            "Choose a port or enter the COM port from Device Manager.\n"
            "Install the TriggerBox driver and close other apps using the port.\n"
            "Studio uses 2,000,000 baud.",
        )
        self.brainproducts_port_row = QWidget(self)
        port_layout = QHBoxLayout(self.brainproducts_port_row)
        port_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        port_layout.setContentsMargins(0, 0, 0, 0)
        port_layout.addWidget(self.brainproducts_port_combo, 1)
        self.detect_ports_button = QPushButton("Detect", self.brainproducts_port_row)
        self.detect_ports_button.setAutoDefault(False)
        self.detect_ports_button.setAccessibleName("Detect TriggerBox COM ports")
        self.detect_ports_button.setToolTip(
            "Checks access by opening and closing detected TriggerBox ports\n"
            "and your manually selected COM port. No marker bytes are sent.",
        )
        mark_form_field_action(self.detect_ports_button)
        port_layout.addWidget(self.detect_ports_button)
        self.brainproducts_amplifier_combo = QComboBox(self)
        self.brainproducts_amplifier_combo.setAccessibleName("Brain Products EEG amplifier")
        self.brainproducts_amplifier_combo.addItem("Choose amplifier", None)
        for value, label in AMPLIFIER_LABELS.items():
            self.brainproducts_amplifier_combo.addItem(
                "LiveAmp (wired 8-bit STE)" if value == "liveamp" else label, value,
            )
        amplifier = configuration.get("brainproducts_amplifier")
        amplifier_index = self.brainproducts_amplifier_combo.findData(amplifier)
        if amplifier_index < 0:
            self.brainproducts_amplifier_combo.addItem(
                "Invalid saved amplifier — choose again", amplifier,
            )
            amplifier_index = self.brainproducts_amplifier_combo.count() - 1
        self.brainproducts_amplifier_combo.setCurrentIndex(amplifier_index)
        self.brainproducts_sampling_rate_combo = QComboBox(self)
        self.brainproducts_sampling_rate_combo.setAccessibleName("EEG sampling rate in Hz")
        self.brainproducts_sampling_rate_combo.setToolTip(
            "Match the EEG sampling rate in BrainVision Recorder.\n"
            "Display refresh and image rates are separate.",
        )
        self._populate_sampling_rates(configuration.get("brainproducts_sampling_rate_hz"))
        self.brainproducts_pulse_edit = QLineEdit(
            str(configuration.get("brainproducts_pulse_width_ms", 10)), self,
        )
        self.brainproducts_pulse_edit.setObjectName("brainproducts_pulse_width_edit")
        self.brainproducts_pulse_edit.setValidator(
            QIntValidator(1, 1000, self.brainproducts_pulse_edit),
        )
        self.brainproducts_pulse_edit.setAccessibleName("Brain Products trigger pulse width in ms")
        self.brainproducts_pulse_edit.setToolTip(
            "Use 1–1000 ms. Allow at least this long at zero between pulses.\n"
            "Events must be more than twice the pulse width apart.\n\n"
            "At 250 Hz, allow at least 8 ms for actiCHamp or LiveAmp.\n"
            "At 100 Hz, allow at least 20 ms for actiCHamp.\n"
            "Check markers and timing on your amplifier.",
        )
        self.endpoint_label = QLabel("Host: 127.0.0.1 (this computer only)", self)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setSpacing(10)
        form.addRow("Recording device", self.backend_combo)
        self.trigger_support_label = _add_trigger_support(
            form, self.backend_combo, compact=self._in_settings,
        )
        form.addRow("Electrode montage", self.montage_combo)
        self.unicorn_port_label = QLabel("Unicorn UDP port", self)
        form.addRow(self.unicorn_port_label, self.port_edit)
        self.biosemi_port_label = QLabel("BioSemi serial port", self)
        self.biosemi_port_label.setBuddy(self.biosemi_port_selector.combo)
        form.addRow(self.biosemi_port_label, self.biosemi_port_selector)
        self.brainproducts_port_label = QLabel("TriggerBox COM port", self)
        self.brainproducts_parallel_label = QLabel("Parallel I/O address (hex)", self)
        self.brainproducts_parallel_label.setBuddy(self.brainproducts_parallel_edit)
        self.brainproducts_pulse_label = QLabel("Trigger pulse width (ms)", self)
        self.brainproducts_amplifier_label = QLabel("EEG amplifier", self)
        self.brainproducts_sampling_rate_label = QLabel("EEG sampling rate (Hz)", self)
        form.addRow(self.brainproducts_port_label, self.brainproducts_port_row)
        form.addRow(self.brainproducts_parallel_label, self.parallel_port_selector)
        self.wired_fields = {
            "egi_din": _WiredMarkerFields(
                form, self, configuration, prefix="egi", pulse_name="DIN",
            ),
            "ant_mylab_ttl": _WiredMarkerFields(
                form, self, configuration, prefix="ant", pulse_name="TTL",
            ),
        }
        form.addRow(self.brainproducts_amplifier_label, self.brainproducts_amplifier_combo)
        form.addRow(self.brainproducts_sampling_rate_label, self.brainproducts_sampling_rate_combo)
        form.addRow(self.brainproducts_pulse_label, self.brainproducts_pulse_edit)
        if in_settings:
            for row in range(form.rowCount()):
                item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
                if item is not None and isinstance(caption := item.widget(), QLabel):
                    mark_text_role(caption, "body")
        layout.addLayout(form)
        layout.addWidget(self.endpoint_label)
        self.detection_status_label = QLabel(self)
        self.detection_status_label.setWordWrap(True)
        self.detection_status_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.detection_status_label)
        self.pulse_requirement_label = QLabel(self)
        self.pulse_requirement_label.setWordWrap(True)
        self.pulse_requirement_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.pulse_requirement_label)
        self.guidance_label = QLabel(self)
        self.guidance_label.setWordWrap(True)
        self.guidance_label.setTextFormat(Qt.TextFormat.PlainText)
        self.guidance_label.setObjectName("recording_setup_guidance")
        if in_settings:
            for detail in (
                self.endpoint_label, self.pulse_requirement_label, self.guidance_label,
                self.biosemi_port_selector.status_label,
            ):
                mark_text_role(detail, "supporting")
        layout.addWidget(self.guidance_label)
        self.backend_combo.currentIndexChanged.connect(self._backend_changed)
        self.montage_combo.currentIndexChanged.connect(self._refresh)
        self.port_edit.textChanged.connect(self._refresh)
        self.biosemi_port_selector.port_changed.connect(self._refresh)
        self.parallel_port_selector.address_changed.connect(self._refresh)
        for fields in self.wired_fields.values():
            fields.address.address_changed.connect(self._refresh)
            fields.pulse.textChanged.connect(self._refresh)
            if fields.rate is not None:
                fields.rate.textChanged.connect(self._refresh)
        self.brainproducts_port_edit.textChanged.connect(self._refresh)
        self.brainproducts_port_edit.textChanged.connect(self._refresh_port_detection_status)
        self.brainproducts_pulse_edit.textChanged.connect(self._refresh)
        self.brainproducts_amplifier_combo.currentIndexChanged.connect(self._amplifier_changed)
        self.brainproducts_sampling_rate_combo.currentIndexChanged.connect(self._refresh)
        self.detect_ports_button.clicked.connect(self._detect_ports)
        self.brainproducts_port_edit.textEdited.connect(self._manual_port_edited)
        self.brainproducts_port_combo.activated.connect(self._port_selected)
        self._refresh()
        if not in_settings:
            apply_dialog_theme(self)
        self.brainproducts_port_combo.ensurePolished()
        self.detect_ports_button.setFixedHeight(self.brainproducts_port_combo.sizeHint().height())

    def _populate_sampling_rates(self, selected: object = None) -> None:
        amplifier = self._selected_amplifier()
        self.brainproducts_sampling_rate_combo.blockSignals(True)
        self.brainproducts_sampling_rate_combo.clear()
        self.brainproducts_sampling_rate_combo.addItem("Choose sampling rate", None)
        if amplifier is not None and amplifier in AMPLIFIER_LABELS:
            for rate in supported_sampling_rates_hz(amplifier):
                self.brainproducts_sampling_rate_combo.addItem(str(rate), rate)
        index = self.brainproducts_sampling_rate_combo.findData(selected)
        if index < 0:
            self.brainproducts_sampling_rate_combo.addItem(
                "Invalid saved rate — choose again", selected,
            )
            index = self.brainproducts_sampling_rate_combo.count() - 1
        self.brainproducts_sampling_rate_combo.setCurrentIndex(index)
        self.brainproducts_sampling_rate_combo.blockSignals(False)

    def _selected_amplifier(self) -> str | None:
        if self.backend_combo.currentData() == "brainproducts_parallel":
            return "actichamp"
        return cast(str | None, self.brainproducts_amplifier_combo.currentData())

    def _backend_changed(self) -> None:
        self.montage_combo.set_recording(
            self.backend_combo.currentData(), self.montage_combo.currentData(),
        )
        self._populate_sampling_rates(self.brainproducts_sampling_rate_combo.currentData())
        self._refresh()

    def _amplifier_changed(self) -> None:
        rate = self.brainproducts_sampling_rate_combo.currentData()
        amplifier = self._selected_amplifier()
        rates = (supported_sampling_rates_hz(amplifier)
                 if amplifier is not None and amplifier in AMPLIFIER_LABELS else ())
        self._populate_sampling_rates(rate if rate in rates else None)
        self._refresh()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._discovery_dismissed = False
        self._maybe_detect_ports()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self.cancel()
        super().hideEvent(event)

    def _maybe_detect_ports(self) -> None:
        if (self.isVisible() and not self._detection_started
                and self.backend_combo.currentData() == "brainproducts_triggerbox"):
            self._start_port_detection(check_access=False)

    def _manual_port_edited(self, _value: object = None) -> None:
        self._keep_triggerbox_port = True
        self._refresh_port_detection_status()

    def _port_selected(self, _index: int) -> None:
        self._keep_triggerbox_port = True
        self._refresh_port_detection_status(report_errors=True)

    def _detect_ports(self) -> None:
        self._start_port_detection(check_access=True)

    def _start_port_detection(self, *, check_access: bool) -> None:
        if self._port_detection_job is not None or self._discovery_dismissed:
            return
        draft_port = self.brainproducts_port_edit.text()
        selected_port = (
            draft_port.strip() or None
        ) if check_access and self._keep_triggerbox_port else None
        self._detection_started = True
        for index, candidate in enumerate(self._port_detection_candidates or ()):
            self.brainproducts_port_combo.setItemData(
                index, candidate.description, Qt.ItemDataRole.ToolTipRole,
            )
        # Updating the selected row's tooltip can replace a newer manual edit.
        self.brainproducts_port_combo.setEditText(draft_port)
        self._port_detection_candidates = None
        self._port_access_checked = check_access
        self.detect_ports_button.setEnabled(False)
        self._show_port_detection_status(
            "Checking TriggerBox port access…" if check_access else "Detecting TriggerBox ports…",
        )
        try:
            lifecycle = update_lifecycle()
            self._port_detection_job = lifecycle.start_task(
                lambda _progress, cancel: (
                    discover_triggerbox_ports(
                        check_access=True, cancel_event=cancel, selected_port=selected_port,
                    ) if check_access else discover_triggerbox_ports(
                        check_access=False, cancel_event=cancel,
                    )
                ),
            )
        except RuntimeError as exc:
            _LOGGER.warning("TriggerBox port detection could not start: %s", exc)
            self.detect_ports_button.setEnabled(True)
            self._show_port_detection_error(
                exc,
                "Studio could not start TriggerBox detection. Restart Studio and try again.",
            )
            return
        self._port_detection_job.finished.connect(self._port_detection_finished)

    def _show_port_detection_status(self, text: str, *, details: str = "") -> None:
        label = self.detection_status_label
        label.setText(text)
        label.setToolTip(details)
        label.setAccessibleDescription(details)
        label.setVisible(
            bool(text) and self.backend_combo.currentData() == "brainproducts_triggerbox",
        )

    def _show_port_detection_error(self, error: Exception, message: str) -> None:
        self._show_port_detection_status("")
        if self.isVisible() and self.backend_combo.currentData() == "brainproducts_triggerbox":
            _show_error_dialog(self.window(), "TriggerBox Detection Error", error, message=message)

    @Slot(object)
    def _port_detection_finished(self, value: object) -> None:
        if self._port_detection_job is None or self.sender() is not self._port_detection_job:
            return
        self._port_detection_job = None
        if self._discovery_dismissed:
            return
        self.detect_ports_button.setEnabled(True)
        result = cast(UpdateTaskResult, value)
        if result.cancelled:
            self._show_port_detection_status("Detection cancelled. Enter a COM port or retry.")
            return
        if result.error is not None:
            _LOGGER.warning("TriggerBox port detection failed: %s", result.error)
            if (isinstance(result.error, SerialPortAccessError)
                    and "pyserial is required" in str(result.error).lower()):
                text = (
                    "Studio could not check TriggerBox ports because its serial support is "
                    "unavailable. Repair or reinstall Studio, then try Detect again."
                )
            elif isinstance(result.error, TriggerBoxDiscoveryError):
                text = str(result.error).partition("Details:")[0].strip()
            else:
                text = "Unable to list TriggerBox ports. Retry or check Device Manager."
            self._show_port_detection_error(result.error, text)
            return
        candidates = cast(tuple[TriggerBoxPortCandidate, ...], result.value)
        self._port_detection_candidates = candidates
        previous = self.brainproducts_port_edit.text()
        self.brainproducts_port_combo.blockSignals(True)
        self.brainproducts_port_edit.blockSignals(True)
        self.brainproducts_port_combo.clear()
        for candidate in candidates:
            self.brainproducts_port_combo.addItem(candidate.port)
            self.brainproducts_port_combo.setItemData(
                self.brainproducts_port_combo.count() - 1, self._port_candidate_details(candidate),
                Qt.ItemDataRole.ToolTipRole,
            )
        port = previous
        if not self._keep_triggerbox_port:
            if len(candidates) == 1:
                port = candidates[0].port
            elif len(candidates) > 1:
                port = ""
        # Tooltip/model updates restore the selected row's text. Manual values
        # absent from the list must have no selected row to preserve their text.
        self.brainproducts_port_combo.setCurrentIndex(
            self.brainproducts_port_combo.findText(port),
        )
        self.brainproducts_port_combo.setEditText(port)
        self.brainproducts_port_edit.blockSignals(False)
        self.brainproducts_port_combo.blockSignals(False)
        self._refresh()
        self._refresh_port_detection_status(report_errors=True)

    @staticmethod
    def _port_candidate_details(candidate: TriggerBoxPortCandidate) -> str:
        details = candidate.description
        if candidate.accessible is True:
            details += "\nPort accessible when checked; access may change before launch."
        elif candidate.accessible is False:
            details += f"\n{triggerbox_port_error_message(candidate.port, candidate.access_error)}"
            if triggerbox_failure_reason(candidate.access_error) == "busy":
                details += (
                    "\nOnly one application can use this COM port at a time. "
                    "Selecting a port manually cannot release it from another application."
                )
            if candidate.access_error:
                details += f"\n{candidate.access_error}"
        details += (
            "\nA listed port does not prove the TriggerBox is plugged in; rev.02 ports "
            "can remain listed when unplugged. Port access does not verify the amplifier "
            "connection, recording or marker receipt."
        )
        return details

    def _refresh_port_detection_status(self, *, report_errors: bool = False) -> None:
        candidates = self._port_detection_candidates
        if candidates is None or self._discovery_dismissed:
            return
        details = "\n".join(
            f"{item.port}: {self._port_candidate_details(item)}" for item in candidates
        )
        port = self.brainproducts_port_edit.text().strip().upper()
        selected = next((item for item in candidates if item.port.upper() == port), None)
        error = False
        if self._port_access_checked:
            if not candidates:
                text = (
                    "No TriggerBox COM port found. Connect the TriggerBox and install its "
                    "software and driver if needed. If Device Manager lists it as a USB "
                    "Serial Port, enter its COM number and click Detect again."
                )
                error = True
            elif selected is not None:
                if selected.accessible is True:
                    text = f"{selected.port}: Port accessible when checked."
                elif selected.accessible is False:
                    text = triggerbox_port_error_message(selected.port, selected.access_error)
                    alternatives = [item.port for item in candidates if item.accessible is True]
                    if len(alternatives) == 1:
                        text += f" Choose {alternatives[0]} if it is your TriggerBox port."
                    elif alternatives:
                        text += " Other ports opened. Choose your TriggerBox port from the list."
                    error = True
                else:
                    text = f"{selected.port}: Access was not checked."
            elif port:
                text = "Selected port was not checked. Click Detect to check it."
            else:
                accessible = sum(item.accessible is True for item in candidates)
                unavailable = sum(item.accessible is False for item in candidates)
                text = (
                    f"{len(candidates)} ports checked: {accessible} accessible, "
                    f"{unavailable} unavailable. Choose a port."
                )
                if unavailable == len(candidates):
                    text = "No checked port could be opened. Select a port for recovery steps."
                    error = True
        elif len(candidates) == 1:
            text = f"TriggerBox port listed: {candidates[0].port}. Access not checked."
            if self._keep_triggerbox_port and port != candidates[0].port:
                text += " Selected port retained. Detect can check it."
        elif candidates:
            text = "Several TriggerBox ports listed. Choose a port or enter one."
        else:
            text = (
                "No TriggerBox port listed. Connect it; install TriggerBox software/drivers "
                "if needed. "
            ) + (
                "Detect can check your entered COM port."
                if self._keep_triggerbox_port and port else
                "Detect again or enter its actual COM port."
            )
        if error:
            self._show_port_detection_status("")
            if report_errors:
                self._show_port_detection_error(ValueError(details or text), text)
        else:
            self._show_port_detection_status(text, details=details)

    def cancel(self, _result: int = 0) -> None:
        """Detach app-owned discovery jobs before hiding or replacing this editor."""

        # Qt can hide the widget after PySide has released its Python state.
        if not hasattr(self, "wired_fields"):
            return
        self._discovery_dismissed = True
        if self._port_detection_job is not None:
            self._port_detection_job.finished.disconnect(self._port_detection_finished)
            self._port_detection_job.cancel()
            self._port_detection_job = None
            self._detection_started = False
            self.detect_ports_button.setEnabled(True)
        self.biosemi_port_selector.cancel()
        self.parallel_port_selector.cancel()
        for fields in self.wired_fields.values():
            fields.address.cancel()

    @property
    def biosemi_serial_port(self) -> str:
        """Return the current project-port draft; validation belongs to the save action."""

        return self.biosemi_port_selector.port

    def _draft(self) -> dict[str, object]:
        selected = self.backend_combo.currentData()
        brainproducts = selected in ("brainproducts_triggerbox", "brainproducts_parallel")
        montage = self.montage_combo.currentData()
        text = self.port_edit.text()
        # Parse decimal digits only; preserve malformed saved text for validation.
        port: object = int(text) if len(text) <= 5 and text.isascii() and text.isdecimal() else text
        pulse_text = self.brainproducts_pulse_edit.text()
        pulse: object = (
            int(pulse_text)
            if len(pulse_text) <= 4 and pulse_text.isascii() and pulse_text.isdecimal()
            else pulse_text
        )
        wired: dict[str, object] = {}
        for backend, fields in self.wired_fields.items():
            wired.update(fields.draft() if selected == backend else fields.saved)
        return {
            **wired,
            "recording_backend": selected,
            **({"electrode_montage": montage} if montage is not None else {}),
            "unicorn_udp_port": port if selected == "unicorn_udp" else self._valid_udp_port,
            "brainproducts_serial_port": (
                self.brainproducts_port_edit.text().strip()
                if selected == "brainproducts_triggerbox" else self._valid_triggerbox_port
            ),
            "brainproducts_parallel_address": (
                self.parallel_port_selector.address
                if selected == "brainproducts_parallel" else self._valid_parallel_address
            ),
            "brainproducts_pulse_width_ms": (
                pulse if brainproducts else self._valid_pulse_width
            ),
            "brainproducts_amplifier": (
                self._selected_amplifier() if brainproducts else self._valid_amplifier
            ),
            "brainproducts_sampling_rate_hz": (
                self.brainproducts_sampling_rate_combo.currentData()
                if brainproducts else self._valid_sampling_rate
            ),
        }

    def _refresh(self) -> None:
        selected = self.backend_combo.currentData()
        unicorn = selected == "unicorn_udp"
        triggerbox = selected == "brainproducts_triggerbox"
        parallel = selected == "brainproducts_parallel"
        brainproducts = triggerbox or parallel
        biosemi = selected in ("serial", "biosemi_active_three")
        self.port_edit.setEnabled(unicorn)
        self.unicorn_port_label.setVisible(unicorn)
        self.port_edit.setVisible(unicorn)
        self.biosemi_port_label.setVisible(biosemi and not self._computer_default)
        self.biosemi_port_selector.setVisible(biosemi and not self._computer_default)
        self.endpoint_label.setVisible(unicorn)
        for widget in (
            self.brainproducts_port_label, self.brainproducts_port_row,
            self.brainproducts_amplifier_label, self.brainproducts_amplifier_combo,
        ):
            widget.setVisible(triggerbox)
        self.detection_status_label.setVisible(
            triggerbox and bool(self.detection_status_label.text()),
        )
        self.brainproducts_parallel_label.setVisible(parallel)
        self.parallel_port_selector.setVisible(parallel)
        for backend, fields in self.wired_fields.items():
            fields.set_visible(selected == backend)
        for widget in (
            self.brainproducts_sampling_rate_label, self.brainproducts_sampling_rate_combo,
            self.brainproducts_pulse_label, self.brainproducts_pulse_edit,
            self.pulse_requirement_label,
        ):
            widget.setVisible(brainproducts)
        # Only unresolved choices need the original ID to diagnose an imported setting.
        known = any(selected == key for _, key in RECORDING_HARDWARE_CHOICES)
        self.backend_combo.setToolTip("" if known else f"Unknown recording device: {selected}")
        if unicorn:
            guidance = (
                "Before launch, start Unicorn Recorder with real electrodes, raw BDF or BDF+ "
                "logging and matching UDP input. Studio checks that recording is active. "
                f"{UNICORN_VALIDATION_NOTE} Test and Pilot modes never send markers."
                if self._in_settings else
                "Launch checks that Unicorn Recorder is open and recording before the "
                "experiment starts. Start recording in Recorder first.\n\n"
                "Select real electrodes and raw BDF or BDF+ logging in Recorder, with "
                "matching UDP input. These remain operator responsibilities.\n\n"
                f"{UNICORN_VALIDATION_NOTE}\n\n"
                "Test and Pilot modes never send markers."
            )
            detail = UNICORN_VALIDATION_NOTE
        elif selected == "egi_din":
            guidance = (
                "Use a verified parallel-to-DIN cable and pulse width. Start recording in "
                "Net Station and check the received codes before collecting data."
            )
            detail = (
                "The Windows parallel port sends eight bits, then resets to zero.\n"
                "Verify the cable pinout, DIN mode, polarity and timing.\n"
                "Test and Pilot modes send no markers."
            )
        elif selected == "ant_mylab_ttl":
            guidance = (
                "Use the eego trigger-to-DB25 adapter with the 8-bit mylab input. "
                "Start recording in eego Recorder and check the received codes."
            )
            detail = (
                "With the Windows parallel port, allow at least three samples each for\n"
                "the pulse and idle gap at your eego Recorder rate. Verify timing before use."
            )
        elif brainproducts:
            amplifier = self._selected_amplifier()
            liveamp = triggerbox and amplifier == "liveamp"
            recorder = {
                "actichamp": "BrainVision Recorder 1 or 2",
                "liveamp": "BrainVision Recorder 1",
                "brainamp": "BrainVision Recorder 1",
            }.get(amplifier or "", "BrainVision Recorder")
            guidance = (
                "Install TriggerBox software/drivers on this PC. Fully exit Configuration/Test IO "
                "before launch; keep them closed. Stop can leave the COM port occupied. "
                f"Start recording in {recorder}; keep it recording. "
                "Test and Pilot modes never send markers."
                if triggerbox else
                f"Start recording in {recorder} before launch. "
                "Verify received markers and timing on your equipment. "
                "Test and Pilot modes never send markers."
            )
            if liveamp:
                guidance += " LiveAmp requires the wired eight-bit STE or STE compact input."
            marker_setup = (
                "Use the wired eight-bit STE or STE compact input.\n"
                "The LiveAmp jack can’t carry all codes. In Recorder 1, group the eight\n"
                "STE inputs as Stimulus and exclude the native jack inputs.\n"
                "Check the row labels because positions vary. Set polarity to ignore\n"
                "idle zero and preserve sent codes.\n\n"
                "STE compact needs wired input enabled, LiveAmp revision 04+,\n"
                "firmware 4.77+ and Recorder 1.27.0001+. Check wireless timing separately."
                if liveamp else
                "Enable the lower eight bits as high-active Stimulus inputs.\n"
                "In Recorder 2, use the Workspace Editor’s marker settings."
            )
            detail = (
                "For actiCHamp or actiCHamp Plus, use a compatible trigger cable and\n"
                "the I/O start address from Device Manager > Resources. Keep a compatible\n"
                "InpOut driver installed and running. Detection lists Windows ports only.\n"
                "It can’t test the driver or amplifier.\n\n"
                "Enable high-active Stimulus inputs in Recorder. Check codes, repeated\n"
                "markers and physical timing in a recording before collecting data."
                if parallel else
                "Connect TriggerBox by USB. Use the vendor cable for your amplifier.\n"
                "On TriggerBox Plus, set the lower eight output switches to PC.\n"
                "Studio opens the COM port directly. The USB driver stays available\n"
                "after you exit Configuration and Test IO.\n\n"
                f"{marker_setup}\n\n"
                "Disable Recorder Debouncing unless validated. It can suppress close markers.\n"
                "Studio can’t verify that EEG is recording. Match pulse width to sample rate.\n"
                "Before collecting data, check all codes, repeated markers and physical\n"
                "timing in a recording.\n\n"
                "TriggerBox Plus specifies USB delay/jitter <1 ms.\n"
                "Studio applies no fixed timing correction."
            )
        elif biosemi:
            guidance = ""
            if self._computer_default:
                guidance = (
                    "Configure the trigger-interface port in each project's Recording Setup. "
                )
            elif not self._in_settings:
                guidance = "Start recording in ActiView before launch; keep it recording. "
            guidance += (
                "Close other apps using the trigger port. " if self._in_settings else
                "Fully exit serial test tools or other Studio windows using the trigger port. "
            )
            guidance += "Test and Pilot modes never send markers."
            detail = (
                "The USB Trigger Interface on the stimulus PC is\n"
                "separate from the EEG receiver and ActiView.\n"
                "Match the project’s port and baud rate to the interface in Device Manager.\n"
                "Exit serial test tools to release the port.\n"
                "Stopping output alone may leave it open.\n\n"
                "Studio sends markers. ActiView records EEG. Check wiring, recorded\n"
                "codes and physical timing on your system."
            )
        else:
            guidance = "Select a recording device to replace the unrecognized saved choice."
            detail = ""
        self.guidance_label.setText(guidance)
        self.guidance_label.setToolTip(detail)
        self.guidance_label.setAccessibleDescription(detail)
        self.pulse_requirement_label.clear()
        if brainproducts:
            amplifier = self._selected_amplifier()
            rate = self.brainproducts_sampling_rate_combo.currentData()
            if (amplifier is not None and amplifier in AMPLIFIER_LABELS
                    and rate in supported_sampling_rates_hz(amplifier)):
                minimum = minimum_pulse_width_ms(amplifier, rate)
                self.pulse_requirement_label.setText(
                    f"Minimum pulse: {minimum:g} ms. Launch checks spacing between markers.",
                )
        try:
            validated = self._validate_draft(self._draft())
        except ValueError:
            pass  # Report validation only when the operator clicks Apply.
        else:
            if selected in self.wired_fields:
                fields = self.wired_fields[selected]
                fields.saved = fields.draft()
            self._valid_udp_port = validated.unicorn_udp_port
            self._valid_triggerbox_port = validated.brainproducts_serial_port
            self._valid_parallel_address = validated.brainproducts_parallel_address
            self._valid_pulse_width = validated.brainproducts_pulse_width_ms
            self._valid_amplifier = validated.brainproducts_amplifier
            self._valid_sampling_rate = validated.brainproducts_sampling_rate_hz
        self._maybe_detect_ports()
        self.draft_changed.emit()

    def _validate_draft(
        self, draft: dict[str, object], *, computer_default: bool | None = None,
    ) -> ProjectRecordingSettings:
        save_default = self._computer_default if computer_default is None else computer_default
        if (draft["recording_backend"] in ("serial", "biosemi_active_three")
                and not save_default and not self.biosemi_port_selector.port):
            raise ValueError("Enter the BioSemi trigger-interface serial port.")
        validate_recording_configuration(draft)
        return ProjectRecordingSettings.model_validate(draft)

    def validated_configuration(
        self, *, computer_default: bool | None = None,
    ) -> dict[str, object]:
        """Return a valid current draft, raising without changing accepted settings."""

        draft = self._draft()
        self._validate_draft(draft, computer_default=computer_default)
        return draft

    def retain_reviewed_selection(self) -> None:
        """Keep the saved TriggerBox port when pending discovery results arrive."""

        if self.backend_combo.currentData() == "brainproducts_triggerbox":
            self._keep_triggerbox_port = True


class RecordingSetupDialog(QDialog):
    """Confirm a staged recording draft before a launch can continue."""

    def __init__(
        self, configuration: dict[str, object], parent: QWidget | None = None,
        *, computer_default: bool = False, biosemi_serial_port: str | None = "COM3",
        biosemi_serial_baudrate: int = 115200,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("recording_setup_dialog")
        self.setWindowTitle("Default Recording Setup" if computer_default else "Recording Setup")
        self.setMinimumSize(700, 640)
        self.resize(self.minimumSize())
        self._configuration = dict(configuration)
        self._computer_default = computer_default
        self._accepted_biosemi_serial_port = resolve_serial_port(biosemi_serial_port)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(DialogHeader(
            "Default Recording Setup" if computer_default else "Recording Setup",
            ("For this computer. Projects can override this choice." if computer_default
             else "For this project. Apply saves the selection."),
            parent=self,
        ))
        self.editor = RecordingSetupEditor(
            configuration, self, computer_default=computer_default,
            biosemi_serial_port=biosemi_serial_port,
            biosemi_serial_baudrate=biosemi_serial_baudrate,
        )
        layout.addWidget(self.editor)
        layout.addStretch(1)
        # Preserve the established dialog controls for launch callers and smoke coverage.
        self.backend_combo = self.editor.backend_combo
        self.port_edit = self.editor.port_edit
        self.biosemi_port_selector = self.editor.biosemi_port_selector
        self.parallel_port_selector = self.editor.parallel_port_selector
        self.brainproducts_parallel_combo = self.editor.brainproducts_parallel_combo
        self.brainproducts_parallel_edit = self.editor.brainproducts_parallel_edit
        self.detect_parallel_ports_button = self.editor.detect_parallel_ports_button
        self.brainproducts_port_combo = self.editor.brainproducts_port_combo
        self.brainproducts_port_edit = self.editor.brainproducts_port_edit
        self.brainproducts_port_row = self.editor.brainproducts_port_row
        self.detect_ports_button = self.editor.detect_ports_button
        self.brainproducts_amplifier_combo = self.editor.brainproducts_amplifier_combo
        self.brainproducts_sampling_rate_combo = self.editor.brainproducts_sampling_rate_combo
        self.brainproducts_pulse_edit = self.editor.brainproducts_pulse_edit
        self.unicorn_port_label = self.editor.unicorn_port_label
        self.biosemi_port_label = self.editor.biosemi_port_label
        self.brainproducts_port_label = self.editor.brainproducts_port_label
        self.brainproducts_parallel_label = self.editor.brainproducts_parallel_label
        self.brainproducts_pulse_label = self.editor.brainproducts_pulse_label
        self.brainproducts_amplifier_label = self.editor.brainproducts_amplifier_label
        self.brainproducts_sampling_rate_label = self.editor.brainproducts_sampling_rate_label
        self.endpoint_label = self.editor.endpoint_label
        self.detection_status_label = self.editor.detection_status_label
        self.pulse_requirement_label = self.editor.pulse_requirement_label
        self.guidance_label = self.editor.guidance_label
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        self.apply_button = self.button_box.button(QDialogButtonBox.StandardButton.Apply)
        mark_primary_action(self.apply_button)
        mark_secondary_action(self.button_box.button(QDialogButtonBox.StandardButton.Cancel))
        self.apply_button.clicked.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)
        self.finished.connect(self.editor.cancel)
        apply_dialog_theme(self)

    @property
    def configuration(self) -> dict[str, object]:
        """Return only the accepted preference draft."""

        return dict(self._configuration)

    @property
    def biosemi_serial_port(self) -> str:
        """Return the accepted project port, retaining the original on Cancel."""

        return self._accepted_biosemi_serial_port

    def accept(self) -> None:
        try:
            draft = self.editor.validated_configuration()
        except ValueError as exc:
            _show_error_dialog(self, "Recording Setup Error", exc)
            return
        self._configuration = draft
        if (not self._computer_default
                and self.backend_combo.currentData() in ("serial", "biosemi_active_three")):
            self._accepted_biosemi_serial_port = self.biosemi_port_selector.port
        super().accept()


def configure_brainproducts_for_launch(parent: QWidget, document: ProjectDocument) -> bool:
    """Review and save project recording settings before continuing a normal launch."""

    if not document.needs_project_brainproducts_setup():
        return True
    if document.setup_locked:
        raise ValueError("Ask the study lead to configure and relock the recording setup.")
    dialog = RecordingSetupDialog(
        document.recording_configuration, parent,
        biosemi_serial_port=document.project.settings.triggers.serial_port,
        biosemi_serial_baudrate=document.project.settings.triggers.baudrate,
    )
    if dialog.exec() != int(QDialog.DialogCode.Accepted):
        return False
    configuration = dialog.configuration
    if configuration["recording_backend"] in ("serial", "biosemi_active_three"):
        configuration["serial_port"] = dialog.biosemi_serial_port
    document.save_recording_configuration(configuration)
    return True
