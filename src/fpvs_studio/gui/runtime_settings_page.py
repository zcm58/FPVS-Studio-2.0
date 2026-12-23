"""Focused display settings editor for the FPVS Studio GUI."""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from threading import Event

from PySide6.QtCore import QObject, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen, QScreen, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.attentional_blink_presets import is_attentional_blink_stream_project
from fpvs_studio.core.attentional_blink_stream import preview_attentional_blink_stream
from fpvs_studio.core.condition_timing import (
    effective_condition_base_hz,
    resolve_condition_stream_timing,
)
from fpvs_studio.core.display_geometry import visual_angle_width_cm, visual_angle_width_px
from fpvs_studio.core.enums import (
    DutyCycleMode,
    EngineName,
    ExperimentCategory,
    ImageGeometryMode,
)
from fpvs_studio.core.masking import is_masking_project
from fpvs_studio.core.models import (
    AttentionalBlinkStreamSettings,
    DisplayValidationReport,
    ImageGeometrySettings,
)
from fpvs_studio.core.validation import (
    APPROVED_MONITOR_REFRESH_RATES_HZ,
    approved_monitor_refresh_rate,
    validate_display_refresh,
    validate_mixed_image_refresh_rates,
)
from fpvs_studio.engines.registry import create_engine
from fpvs_studio.gui.components import (
    FiniteDoubleSpinBox,
    SectionCard,
    apply_image_size_preview_dialog_theme,
    configure_setup_form,
    mark_secondary_action,
    mark_text_role,
    refresh_widget_style,
)
from fpvs_studio.gui.components import (
    create_double_spin_box as _image_size_spin_box,
)
from fpvs_studio.gui.components import (
    create_resolution_spin_box as _resolution_spin_box,
)
from fpvs_studio.gui.design_system import WrappedMessageLabel
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.monitor_selection_dialog import (
    choose_experiment_display,
    selected_display_options,
    selected_windows_monitor,
    windows_display_label,
    windows_monitor_screen,
)
from fpvs_studio.gui.presentation_settings_dialog import (
    PresentationSettingsDialog,
    presentation_defaults_summary,
)
from fpvs_studio.gui.refresh_recommendation_dialog import (
    FRACTIONAL_60_TOOLBOX_NOTICE,
    check_windows_refresh,
)
from fpvs_studio.gui.window_helpers import (
    _RUNTIME_BACKGROUND_COLOR_PRESETS,
    _color_text,
    _prefixed_object_name,
    _select_color_combo_value,
    _set_form_row_visible,
    _show_error_dialog,
)
from fpvs_studio.gui.workers import ProgressTask
from fpvs_studio.gui.workspace_icons import color_swatch
from fpvs_studio.runtime.display_refresh import (
    DisplayRefreshVerification,
    verify_primary_display_refresh,
)
from fpvs_studio.runtime.windows_display import FRACTIONAL_60_REFRESH_HZ
from fpvs_studio.support.error_explanations import describe_error

LOGGER = logging.getLogger(__name__)


class DisplaySettingsEditor(QWidget):
    """Reusable display and project-wide FPVS timing editor."""

    refresh_verification_changed = Signal()

    def __init__(
        self,
        document: ProjectDocument,
        *,
        object_name_prefix: str = "",
        editable: bool = True,
        show_heading: bool = False,
        show_scope_label: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._document = document
        self._editable = editable
        self._refresh_probe_task: ProgressTask | None = None
        self._refresh_verification: DisplayRefreshVerification | None = None
        self._refresh_measurement_error: str | None = None

        self.refresh_hz_combo = QComboBox(self)
        self.refresh_hz_combo.setObjectName(
            _prefixed_object_name(object_name_prefix, "refresh_hz_combo")
        )
        self.refresh_hz_combo.setAccessibleName("Monitor refresh rate")
        self.refresh_hz_combo.setPlaceholderText("60 Hz (default)")
        for refresh_hz in APPROVED_MONITOR_REFRESH_RATES_HZ:
            self.refresh_hz_combo.addItem(f"{refresh_hz:g} Hz", userData=refresh_hz)
        self.refresh_hz_combo.setToolTip(
            "Use Check refresh rate to apply the display’s current rate if Studio supports it."
        )
        self.refresh_hz_combo.currentIndexChanged.connect(self._apply_refresh_hz)

        self.detect_refresh_button = QPushButton("Check refresh rate", self)
        self.detect_refresh_button.setObjectName(
            _prefixed_object_name(object_name_prefix, "detect_refresh_button")
        )
        self.detect_refresh_button.setToolTip(
            "Briefly opens a fullscreen test to check the display rate and frame timing."
        )
        self.detect_refresh_button.clicked.connect(self._start_refresh_detection)
        mark_secondary_action(self.detect_refresh_button)

        self.refresh_verification_notice = WrappedMessageLabel(self)
        self.refresh_verification_notice.setText(
            "The fullscreen check will not start the experiment."
        )
        self.refresh_verification_notice.setObjectName(
            _prefixed_object_name(object_name_prefix, "refresh_verification_notice")
        )
        self.refresh_verification_notice.setWordWrap(True)
        self.refresh_verification_notice.setMinimumWidth(0)
        self.refresh_verification_notice.setProperty("setupMetricLabel", "true")

        self.base_hz_spin = QDoubleSpinBox(self)
        self.base_hz_spin.setObjectName(_prefixed_object_name(object_name_prefix, "base_hz_spin"))
        self.base_hz_spin.setRange(0.01, 500.0)
        self.base_hz_spin.setDecimals(3)
        self.base_hz_spin.setSingleStep(0.1)
        self.base_hz_spin.setSuffix(" Hz")
        self.base_hz_spin.valueChanged.connect(self._apply_protocol_settings)

        self.oddball_every_n_spin = QSpinBox(self)
        self.oddball_every_n_spin.setObjectName(
            _prefixed_object_name(object_name_prefix, "oddball_every_n_spin")
        )
        project = document.project
        self._cadence_offset = int(
            project.experiment_category != ExperimentCategory.ATTENTIONAL_BLINK
            and not is_masking_project(project)
        )
        self.oddball_every_n_spin.setRange(1 - self._cadence_offset, 1000 - self._cadence_offset)
        if self._cadence_offset:
            self.oddball_every_n_spin.setKeyboardTracking(False)
        else:
            self.oddball_every_n_spin.setSuffix(" stimuli")
        self.oddball_every_n_spin.valueChanged.connect(self._apply_protocol_settings)

        self.runtime_background_color_combo = QComboBox(self)
        self.runtime_background_color_combo.setObjectName(
            _prefixed_object_name(object_name_prefix, "runtime_background_color_combo")
        )
        for label, background_hex in _RUNTIME_BACKGROUND_COLOR_PRESETS:
            self.runtime_background_color_combo.addItem(
                color_swatch(background_hex), label, userData=background_hex,
            )
        self.runtime_background_color_combo.setProperty(
            "presetCount", len(_RUNTIME_BACKGROUND_COLOR_PRESETS)
        )
        self.runtime_background_color_combo.addItem("Custom…")
        self.runtime_background_color_combo.currentIndexChanged.connect(
            self._apply_runtime_background_color
        )

        self.runtime_background_scope_label = QLabel(
            "Used during FPVS image presentation.",
            self,
        )
        self.runtime_background_scope_label.setObjectName(
            _prefixed_object_name(object_name_prefix, "runtime_background_scope_label")
        )
        self.runtime_background_scope_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred,
        )
        self.runtime_background_scope_label.setWordWrap(True)

        self.contrast_background_note_label = QLabel(
            "Contrast Modulation fades images to this background.",
            self,
        )
        self.contrast_background_note_label.setObjectName(
            _prefixed_object_name(object_name_prefix, "contrast_background_note_label")
        )
        self.contrast_background_note_label.setWordWrap(True)
        self.contrast_background_note_label.setVisible(False)

        self.timing_summary_label = QLabel(self)
        self.timing_summary_label.setObjectName(
            _prefixed_object_name(object_name_prefix, "timing_summary_label")
        )
        self.timing_summary_label.setWordWrap(True)
        self.timing_summary_label.setMinimumWidth(0)

        self.timing_status_label = WrappedMessageLabel(self, minimum_height=34)
        self.timing_status_label.setObjectName(
            _prefixed_object_name(object_name_prefix, "timing_status_label")
        )
        self.timing_status_label.setProperty("statusBadge", "true")

        self.summary_value_labels: dict[str, QLabel] = {}
        self.form_container = QWidget(self)
        self.form_layout = QFormLayout(self.form_container)
        self.form_layout.setContentsMargins(0, 0, 0, 0)
        self.form_layout.setHorizontalSpacing(12)
        self.form_layout.setVerticalSpacing(10)
        self.form_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        refresh_controls = QWidget(self.form_container)
        refresh_controls_layout = QHBoxLayout(refresh_controls)
        refresh_controls_layout.setContentsMargins(0, 0, 0, 0)
        refresh_controls_layout.setSpacing(8)
        refresh_controls_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.refresh_hz_combo.setMaximumWidth(240)
        refresh_controls_layout.addWidget(self.refresh_hz_combo, 1)
        refresh_controls_layout.addWidget(self.detect_refresh_button)
        refresh_controls_layout.addStretch(1)
        self.runtime_background_color_combo.setMinimumWidth(240)
        self.form_layout.addRow("Monitor refresh rate", refresh_controls)
        self.form_layout.addRow(self.refresh_verification_notice)
        self.timing_controls = QWidget(self.form_container)
        self.timing_controls.setObjectName(
            _prefixed_object_name(object_name_prefix, "timing_controls")
        )
        self.timing_form_layout = QFormLayout(self.timing_controls)
        self.timing_form_layout.setContentsMargins(0, 0, 0, 0)
        self.timing_form_layout.addRow("Base rate", self.base_hz_spin)
        self.timing_form_layout.addRow("Oddball every", self.oddball_every_n_spin)
        configure_setup_form(self.timing_form_layout, stacked=True)
        self.form_layout.addRow(self.timing_controls)
        self.form_layout.addRow("Background", self.runtime_background_color_combo)
        self.form_layout.addRow(self.contrast_background_note_label)
        self.timing_summary_label.hide()
        if not editable:
            self.form_layout.addRow(self.timing_status_label)
        if show_scope_label:
            self.form_layout.addRow(self.runtime_background_scope_label)
        else:
            self.runtime_background_scope_label.setText("")
            self.runtime_background_scope_label.setVisible(False)

        configure_setup_form(self.form_layout, stacked=True)

        self.summary_container = QWidget(self)
        self.summary_layout = QFormLayout(self.summary_container)
        self.summary_layout.setContentsMargins(0, 0, 0, 0)
        self.summary_layout.setHorizontalSpacing(12)
        self.summary_layout.setVerticalSpacing(6)
        for key, label_text in (
            ("refresh", "Refresh"),
            ("base", "Base rate"),
            ("oddball", "Oddball"),
            ("background", "Background"),
        ):
            value_label = QLabel(self.summary_container)
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.summary_value_labels[key] = value_label
            self.summary_layout.addRow(label_text, value_label)

        content_parent: QWidget = self
        if show_heading:
            self.card = SectionCard(
                title="Display Settings",
                object_name=_prefixed_object_name(object_name_prefix, "display_settings_card"),
                framed=False,
                parent=self,
            )
            self.card.card_layout.setContentsMargins(0, 0, 0, 0)
            self.card.card_layout.setSpacing(8)
            self.card.body_layout.setSpacing(8)
            content_parent = self.card
        else:
            self.card = None

        target_layout = self.card.body_layout if self.card is not None else QVBoxLayout(self)
        if self.card is None:
            target_layout.setContentsMargins(0, 0, 0, 0)
        target_layout.addWidget(self.form_container)
        if editable:
            # Reserve the actual wrapped height independently of the form's row cache.
            target_layout.addWidget(self.timing_status_label)
        target_layout.addWidget(self.summary_container)

        if self.card is not None:
            self.card.card_layout.addStretch(1)
            layout = QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(content_parent)

        self._document.project_changed.connect(self.refresh)
        self.refresh()

    def current_refresh_hz(self) -> float:
        refresh_hz = self.refresh_hz_combo.currentData()
        return float(refresh_hz) if isinstance(refresh_hz, (int, float)) else 60.0

    def take_timing_controls(self) -> QWidget:
        """Move cadence controls into Setup's Timing step, retaining document bindings."""
        self.form_layout.takeRow(self.timing_controls)
        return self.timing_controls

    def _target_cadence_slots(self) -> int | None:
        protocol = self._document.project.settings.protocol
        cadences = {
            settings.target_interval_slots
            if isinstance(settings := condition.attentional_blink,
                          AttentionalBlinkStreamSettings) and settings.target_count > 1
            else protocol.oddball_every_n
            for condition in self._document.project.conditions
        }
        return cadences.pop() if len(cadences) == 1 else (
            protocol.oddball_every_n if not cadences else None
        )

    def timing_report(self) -> DisplayValidationReport:
        protocol = self._document.project.settings.protocol
        condition_modes = [
            condition.duty_cycle_mode for condition in self._document.project.conditions
        ]
        if not condition_modes:
            condition_modes = [self._document.project.settings.condition_defaults.duty_cycle_mode]
        ordered_modes = [
            mode
            for mode in (
                DutyCycleMode.BLANK_50,
                DutyCycleMode.SINUSOIDAL,
                DutyCycleMode.CONTINUOUS,
            )
            if mode in condition_modes
        ]
        conditions = self._document.project.conditions
        reports = [
            validate_display_refresh(
                self.current_refresh_hz(), duty_cycle_mode=condition.duty_cycle_mode,
                base_hz=effective_condition_base_hz(self._document.project, condition),
                oddball_every_n=self._target_cadence_slots(),
            )
            for condition in conditions
        ] if conditions else [
            validate_display_refresh(
                self.current_refresh_hz(), duty_cycle_mode=mode, base_hz=protocol.base_hz,
                oddball_every_n=self._target_cadence_slots(),
            ) for mode in ordered_modes
        ]
        report = next((report for report in reports if not report.compatible),
                      next((report for report in reports if report.warnings), reports[0]))
        mixed_rate_issues = validate_mixed_image_refresh_rates(
            self._document.project, refresh_hz=self.current_refresh_hz(),
        )
        if mixed_rate_issues:
            return report.model_copy(update={
                "compatible": False, "errors": [issue.message for issue in mixed_rate_issues],
            })
        for condition in self._document.project.conditions:
            settings = condition.attentional_blink
            if (condition.stream_duration_seconds is not None
                    and self._document.project.settings.display.preferred_refresh_hz is not None):
                try:
                    resolve_condition_stream_timing(
                        self._document.project, condition, self.current_refresh_hz(),
                    )
                except ValueError as error:
                    return report.model_copy(update={
                        "compatible": False, "errors": [str(error)],
                        "frames_per_cycle": None, "timing_is_exact": False,
                    })
            if isinstance(settings, AttentionalBlinkStreamSettings):
                try:
                    preview_attentional_blink_stream(
                        refresh_hz=self.current_refresh_hz(), base_hz=protocol.base_hz,
                        cycle_slots=protocol.oddball_every_n, soa_ms=settings.soa_ms,
                        t2_slot_index=settings.t2_slot_index,
                        target_count=settings.target_count,
                        target_interval_slots=settings.target_interval_slots,
                        omit_first_t2=settings.omit_first_t2,
                    )
                except ValueError as error:
                    return report.model_copy(update={
                        "compatible": False, "errors": [str(error)],
                        "frames_per_cycle": None, "timing_is_exact": False,
                    })
        return report

    def timing_is_compatible(self) -> bool:
        return self.timing_report().compatible

    def is_verifying_display(self) -> bool:
        return self._refresh_probe_task is not None

    def refresh_is_verified(self) -> bool:
        """Return whether the current selection matches the verified native mode."""

        if self._refresh_verification is None:
            return False
        verified = self._refresh_verification.display_mode
        if verified.platform_name == "Windows":
            selected = selected_windows_monitor(self)
            if selected is not None:
                if selected.device_name.casefold() != verified.display_name.casefold():
                    return False
                mode = selected.mode
                if mode is not None and (
                    mode.dynamic_refresh_enabled or mode.hz != verified.hz
                    or mode.signal_refresh_hz != verified.signal_refresh_hz
                ):
                    return False
        return self._refresh_verification.compatible_with(self.current_refresh_hz())

    def timing_blocker(self) -> str:
        report = self.timing_report()
        if report.errors:
            return report.errors[0]
        if self._refresh_probe_task is not None:
            return "Wait for display verification to finish"
        return "" if report.compatible else "Set compatible FPVS timing"

    def refresh(self) -> None:
        background_color = self._normalized_background_color()
        preferred_refresh = self._document.project.settings.display.preferred_refresh_hz
        protocol = self._document.project.settings.protocol
        ab = self._document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
        stream = is_attentional_blink_stream_project(self._document.project)
        repeated_targets = stream and any(
            isinstance(condition.attentional_blink, AttentionalBlinkStreamSettings)
            and condition.attentional_blink.target_count > 1
            for condition in self._document.project.conditions
        )
        _set_form_row_visible(self.timing_form_layout, self.base_hz_spin, False)
        _set_form_row_visible(
            self.timing_form_layout, self.oddball_every_n_spin, not stream,
        )
        self.timing_controls.setVisible(self._editable and not stream)
        if self._cadence_offset:
            cadence_text = "Base presentations before each oddball"
            cadence_tip = "Four base presentations and one oddball make a five-stimulus cycle."
        elif ab:
            cadence_text = "Target pair every"
            cadence_tip = ""
        else:
            cadence_text = "Oddball interval"
            cadence_tip = "Includes the oddball slot. An interval of 5 has four base slots."
        cadence_label = self.timing_form_layout.labelForField(self.oddball_every_n_spin)
        if isinstance(cadence_label, QLabel):
            cadence_label.setText(cadence_text)
        self.oddball_every_n_spin.setToolTip(cadence_tip)
        summary_label = self.summary_layout.labelForField(self.summary_value_labels["oddball"])
        if isinstance(summary_label, QLabel):
            summary_label.setText(
                "T1 repetition" if repeated_targets else "Target pair" if ab else "Oddball"
            )
        self._sync_refresh_combo(preferred_refresh)
        with QSignalBlocker(self.base_hz_spin):
            self.base_hz_spin.setValue(protocol.base_hz)
        with QSignalBlocker(self.oddball_every_n_spin):
            self.oddball_every_n_spin.setValue(protocol.oddball_every_n - self._cadence_offset)
        _select_color_combo_value(self.runtime_background_color_combo, background_color)
        condition_modes = [
            condition.duty_cycle_mode for condition in self._document.project.conditions
        ]
        if not condition_modes:
            condition_modes = [
                self._document.project.settings.condition_defaults.duty_cycle_mode
            ]
        has_overrides = any(
            condition.presentation.gaussian_background is not None
            for condition in self._document.project.conditions
        )
        self.contrast_background_note_label.setText(
            "Image backgrounds chosen in Conditions override this color."
            if has_overrides else "Contrast Modulation fades images to this background."
        )
        self.contrast_background_note_label.setVisible(
            has_overrides or DutyCycleMode.SINUSOIDAL in condition_modes
        )

        controls_enabled = self._editable and self._refresh_probe_task is None
        self.refresh_hz_combo.setEnabled(controls_enabled)
        self.detect_refresh_button.setEnabled(controls_enabled)
        self.detect_refresh_button.setVisible(self._editable)
        self.refresh_verification_notice.setVisible(self._editable)
        self.base_hz_spin.setEnabled(self._editable)
        self.oddball_every_n_spin.setEnabled(self._editable)
        self.runtime_background_color_combo.setEnabled(self._editable)
        self.form_container.setVisible(self._editable)
        self.summary_container.setVisible(not self._editable)
        if not self._editable:
            self.summary_value_labels["refresh"].setText(
                "60 Hz (default)" if preferred_refresh is None else f"{preferred_refresh:.2f} Hz"
            )
            rates = {
                effective_condition_base_hz(self._document.project, condition)
                for condition in self._document.project.conditions
            } or {protocol.base_hz}
            self.summary_value_labels["base"].setText(
                ", ".join(f"{rate:g} Hz" for rate in sorted(rates)),
            )
            cadence_slots = self._target_cadence_slots()
            self.summary_value_labels["oddball"].setText(
                f"Every {cadence_slots} stimuli ({next(iter(rates)) / cadence_slots:g} Hz)"
                if cadence_slots is not None and len(rates) == 1 else "Varies by condition"
            )
            self.summary_value_labels["background"].setText(
                self.runtime_background_color_combo.currentText()
            )
        self._refresh_timing_status()

    def _refresh_timing_status(self) -> None:
        report = self.timing_report()
        protocol = self._document.project.settings.protocol
        ab = self._document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
        cadence = "target pair" if ab else "oddball"
        item = "slot" if ab else "stimulus"
        requested_oddball = report.requested_oddball_hz
        requested_oddball_text = (
            f"{requested_oddball:g} Hz" if requested_oddball is not None else "varies by condition"
        )
        if report.frames_per_cycle is None:
            self.timing_summary_label.setText(
                f"Requested: {report.base_hz:g} Hz stream, "
                f"{requested_oddball_text} {cadence}."
            )
        else:
            frames_per_oddball = report.frames_per_cycle * protocol.oddball_every_n
            duration_text = self._condition_duration_text(report.frames_per_cycle)
            self.timing_summary_label.setText(
                f"{report.frames_per_cycle} frames/{item}; "
                f"{frames_per_oddball} frames/{cadence}; "
                f"requested {cadence} {requested_oddball_text}; {duration_text}."
            )
        if len({effective_condition_base_hz(self._document.project, condition)
                for condition in self._document.project.conditions}) > 1:
            self.timing_summary_label.setText(
                "Timing varies by condition. " + self.timing_summary_label.text(),
            )
        if is_attentional_blink_stream_project(self._document.project):
            soas = ", ".join(
                f"{condition.attentional_blink.soa_ms:g} ms"
                for condition in self._document.project.conditions
                if isinstance(condition.attentional_blink, AttentionalBlinkStreamSettings)
            )
            self.timing_summary_label.setText(
                f"{protocol.base_hz:g} Hz character stream · SOAs {soas}. "
                + (f"{report.frames_per_cycle} frames per character at {report.refresh_hz:g} Hz. "
                   if report.frames_per_cycle is not None else "")
                + "The stream uses equal whole-frame character durations."
            )

        self.refresh_hz_combo.setToolTip(self.timing_summary_label.text())
        self.timing_summary_label.hide()
        verification_prefix = self._refresh_verification_prefix()
        if self._refresh_probe_task is not None:
            self.timing_status_label.setProperty("statusState", "info")
            self.timing_status_label.setText(
                "Checking display timing..."
            )
            self.timing_status_label.setVisible(True)
        elif report.errors:
            self.timing_status_label.setProperty("statusState", "error")
            self.timing_status_label.setText(describe_error("Display timing", report.errors[0]))
            self.timing_status_label.setToolTip("\n".join(report.errors))
            self.timing_status_label.setVisible(True)
        elif self._refresh_measurement_error:
            self.timing_status_label.setProperty("statusState", "error")
            self.timing_status_label.setText(
                describe_error("Display verification", self._refresh_measurement_error),
            )
            self.timing_status_label.setToolTip(self._refresh_measurement_error)
            self.timing_status_label.setVisible(True)
        elif report.refresh_hz == FRACTIONAL_60_REFRESH_HZ and not ab:
            self.timing_status_label.setProperty("statusState", "warning")
            prefix = verification_prefix or "60.02 Hz selected. "
            self.timing_status_label.setText(
                f"{prefix}Toolbox uses a 60 Hz FFT basis. Expect a bin offset and "
                "about 40 ms of timing difference over 120 s."
            )
            detail = self.timing_status_label.toolTip()
            notes = [detail, FRACTIONAL_60_TOOLBOX_NOTICE]
            if report.realized_base_hz is not None and report.realized_oddball_hz is not None:
                notes.append(
                    f"Planned rates: {report.realized_base_hz:.6g} Hz stream and "
                    f"{report.realized_oddball_hz:.6g} Hz {cadence}."
                )
            self.timing_status_label.setToolTip("\n".join(filter(None, notes)))
            self.timing_status_label.setVisible(True)
        elif report.warnings:
            self.timing_status_label.setProperty("statusState", "warning")
            realized_base = report.realized_base_hz or report.base_hz
            realized_oddball = report.realized_oddball_hz or protocol.oddball_hz
            self.timing_status_label.setText(
                f"{verification_prefix}Approximate timing: requested {report.base_hz:g} Hz; "
                "whole-frame scheduling realizes "
                f"{realized_base:.6g} Hz stream and {realized_oddball:.6g} Hz {cadence}."
            )
            self.timing_status_label.setVisible(True)
        elif verification_prefix:
            self.timing_status_label.setProperty("statusState", "ready")
            self.timing_status_label.setText(verification_prefix.rstrip())
            self.timing_status_label.setVisible(True)
        else:
            self.timing_status_label.setText("")
            self.timing_status_label.setVisible(False)
        refresh_widget_style(self.timing_status_label)

    def _refresh_verification_prefix(self) -> str:
        self.timing_status_label.setToolTip("")
        if not self.refresh_is_verified() or self._refresh_verification is None:
            return ""
        verification = self._refresh_verification
        display_mode = verification.display_mode
        signal = (
            f"Display signal {display_mode.signal_refresh_hz:.3f} Hz\n"
            if display_mode.signal_refresh_hz is not None
            and display_mode.signal_refresh_hz != display_mode.hz else ""
        )
        self.timing_status_label.setToolTip(
            f"{display_mode.platform_name} mode {display_mode.status_text}\n{signal}PsychoPy "
            f"observed {verification.psychopy_measured_hz:.3f} Hz. Project target "
            f"{self.current_refresh_hz():g} Hz.\nStudio reports dropped or late frames separately."
        )
        if display_mode.platform_name == "Windows":
            display = windows_display_label(display_mode.display_name)
            if display:
                return (
                    f"{display} verified at {verification.approved_hz:g} Hz "
                    f"(measured {verification.psychopy_measured_hz:.3f} Hz). "
                )
        return f"Display verified at {verification.approved_hz:g} Hz. "

    def _sync_refresh_combo(self, preferred_refresh: float | None) -> None:
        with QSignalBlocker(self.refresh_hz_combo):
            unsupported_indices = [
                index
                for index in range(self.refresh_hz_combo.count())
                if approved_monitor_refresh_rate(float(self.refresh_hz_combo.itemData(index)))
                is None
            ]
            for index in reversed(unsupported_indices):
                self.refresh_hz_combo.removeItem(index)
            if preferred_refresh is None:
                self.refresh_hz_combo.setCurrentIndex(-1)
                return
            selected_index = self.refresh_hz_combo.findData(preferred_refresh)
            if selected_index < 0:
                self.refresh_hz_combo.insertItem(
                    0,
                    f"{preferred_refresh:g} Hz (not approved)",
                    userData=preferred_refresh,
                )
                selected_index = 0
            self.refresh_hz_combo.setCurrentIndex(selected_index)

    def _condition_duration_text(self, frames_per_stimulus_value: int) -> str:
        if (self._document.project.experiment_category != ExperimentCategory.ATTENTIONAL_BLINK
                and self._document.project.settings.display.preferred_refresh_hz is None):
            return "condition duration needs a monitor refresh rate"
        protocol = self._document.project.settings.protocol
        refresh_hz = self.current_refresh_hz()
        conditions = self._document.project.conditions
        if conditions:
            try:
                durations = [
                    resolve_condition_stream_timing(
                        self._document.project, condition, refresh_hz,
                    ).duration_seconds
                    for condition in conditions
                ]
            except ValueError:
                return "condition timing needs correction"
        else:
            defaults = self._document.project.settings.condition_defaults
            durations = [
                (
                    defaults.sequence_count
                    * defaults.oddball_cycle_repeats_per_sequence
                    * protocol.oddball_every_n
                    * frames_per_stimulus_value
                    / refresh_hz
                )
            ]
        minimum = min(durations)
        maximum = max(durations)
        # Preserve visible duration differences on fractional refresh modes.
        precision = 3 if refresh_hz % 1 else 1
        if abs(maximum - minimum) < 1e-9:
            return f"condition {minimum:.{precision}f} s"
        return f"conditions {minimum:.{precision}f}-{maximum:.{precision}f} s"

    def _normalized_background_color(self) -> str:
        value = _color_text(self._document.project.settings.display.background_color)
        color = QColor(value)
        return color.name().upper() if color.isValid() else value

    def _apply_refresh_hz(self) -> None:
        self.clear_refresh_verification()
        try:
            self._document.update_display_settings(preferred_refresh_hz=self.current_refresh_hz())
        except Exception as error:
            _show_error_dialog(self, "Refresh Setting Error", error)
            self.refresh()

    def clear_refresh_verification(self) -> None:
        self._refresh_verification = None
        self._refresh_measurement_error = None
        self.refresh_verification_changed.emit()

    def _start_refresh_detection(self) -> None:
        if self._refresh_probe_task is None:
            choose_experiment_display(self, self._check_selected_display_refresh)

    def _check_selected_display_refresh(self, display_device_name: str | None) -> None:
        check_windows_refresh(
            self, lambda: self._measure_refresh(display_device_name),
            display_device_name=display_device_name,
        )

    def _measure_refresh(self, display_device_name: str | None = None) -> None:
        if self._refresh_probe_task is not None:
            return
        self.clear_refresh_verification()

        cancel_event = Event()

        def _measure() -> DisplayRefreshVerification:
            if sys.platform == "darwin":
                from fpvs_studio.runtime.macos_session_process import (
                    verify_macos_primary_display_refresh,
                )

                return verify_macos_primary_display_refresh(
                    cancel_event=cancel_event, **selected_display_options(display_device_name),
                )
            engine = create_engine(EngineName.PSYCHOPY)
            return verify_primary_display_refresh(
                engine, runtime_options={
                    "fullscreen": True, "display_index": None,
                    **selected_display_options(display_device_name),
                },
            )

        task = ProgressTask(
            parent_widget=self,
            label="Measuring the connected display refresh rate...",
            callback=_measure,
            window_title="Check Refresh Rate",
            persistent_thread=True,
            cancel_callback=cancel_event.set if sys.platform == "darwin" else None,
        )
        self._refresh_probe_task = task
        task.succeeded.connect(self._on_refresh_detection_succeeded)
        task.failed.connect(self._on_refresh_detection_failed)
        task.finished.connect(self._on_refresh_detection_finished)
        self.refresh()
        self.refresh_verification_changed.emit()
        task.start()

    def _on_refresh_detection_succeeded(self, result: object) -> None:
        if not isinstance(result, DisplayRefreshVerification):
            self._on_refresh_detection_failed(
                RuntimeError("Display refresh verification returned an invalid result.")
            )
            return

        self._refresh_verification = result
        self._refresh_measurement_error = None
        self._sync_refresh_combo(result.approved_hz)
        try:
            self._document.update_display_settings(preferred_refresh_hz=result.approved_hz)
        except Exception as error:
            self._on_refresh_detection_failed(error)
            return
        self._refresh_timing_status()
        self.refresh_verification_changed.emit()

    def _on_refresh_detection_failed(self, error: object) -> None:
        LOGGER.error("Display refresh detection failed: %s", error)
        self._refresh_verification = None
        self._refresh_measurement_error = str(error)
        self._refresh_timing_status()
        self.refresh_verification_changed.emit()

    def _on_refresh_detection_finished(self) -> None:
        self._refresh_probe_task = None
        self.refresh()
        self.refresh_verification_changed.emit()

    def _apply_protocol_settings(self) -> None:
        try:
            self._document.update_protocol_settings(
                base_hz=(
                    self.base_hz_spin.value()
                    if self._document.project.experiment_category
                    == ExperimentCategory.ATTENTIONAL_BLINK
                    else self._document.project.settings.protocol.base_hz
                ),
                oddball_every_n=self.oddball_every_n_spin.value() + self._cadence_offset,
            )
        except Exception as error:
            _show_error_dialog(self, "FPVS Timing Error", error)
            self.refresh()

    def _apply_runtime_background_color(self) -> None:
        combo = self.runtime_background_color_combo
        if not self._editable or combo.currentIndex() < 0:
            return
        selected_background_color = combo.currentData()
        previous = self._normalized_background_color()
        if selected_background_color is None:
            _select_color_combo_value(combo, previous)
            color = QColorDialog.getColor(
                QColor(previous), self, "Presentation background",
                QColorDialog.ColorDialogOption.DontUseNativeDialog,
            )
            if not color.isValid():
                return
            selected_background_color = color.name().upper()
        if selected_background_color == previous:
            return
        try:
            self._document.update_display_settings(background_color=selected_background_color)
        except Exception as error:
            _show_error_dialog(self, "Display Settings Error", error)
            self.refresh()


RuntimeSettingsEditor = DisplaySettingsEditor


class ImageSizePreview(QWidget):
    """Actual-size presentation box or natural-aspect axis reference."""

    def __init__(self, document: ProjectDocument, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("image_size_preview")
        self._document = document
        self._preview_width_px = 1
        self._preview_height_px = 1
        self._natural_axis_reference = False
        self.setMinimumSize(320, 240)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def refresh(self) -> None:
        display = self._document.project.settings.display
        geometry = self._document.project.settings.presentation.defaults.image_geometry
        self._natural_axis_reference = geometry.mode == ImageGeometryMode.NATURAL_ASPECT
        width_degrees = geometry.width_degrees
        height_degrees = geometry.height_degrees
        if width_degrees is None:
            width_degrees = height_degrees or display.stimulus_width_degrees
        if height_degrees is None:
            height_degrees = width_degrees
        screen_width_px = _display_screen_width_px(display, self)
        self._preview_width_px = visual_angle_width_px(
            degrees=width_degrees,
            viewing_distance_cm=display.viewing_distance_cm,
            screen_width_cm=display.screen_width_cm,
            screen_width_px=screen_width_px,
        )
        self._preview_height_px = visual_angle_width_px(
            degrees=height_degrees,
            viewing_distance_cm=display.viewing_distance_cm,
            screen_width_cm=display.screen_width_cm,
            screen_width_px=screen_width_px,
        )
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#101010"))
        painter.setPen(QPen(QColor("#6b7280"), 1))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))

        available_width = max(1, self.width() - 18)
        available_height = max(1, self.height() - 18)
        pixel_ratio = self.devicePixelRatioF()
        logical_width = self._preview_width_px / pixel_ratio
        logical_height = self._preview_height_px / pixel_ratio
        scale = min(
            1.0,
            available_width / logical_width,
            available_height / logical_height,
        )
        preview_width = max(1, round(logical_width * scale))
        preview_height = max(1, round(logical_height * scale))
        left = (self.width() - preview_width) // 2
        top = (self.height() - preview_height) // 2
        painter.fillRect(left, top, preview_width, preview_height, QColor("#f8fafc"))
        pen = QPen(QColor("#2563eb"), 2)
        if self._natural_axis_reference:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawRect(left, top, preview_width, preview_height)


class _ImageSizeControls:
    """Shared calibration controls; each host retains its layout and signal receiver."""

    def __init__(
        self,
        document: ProjectDocument,
        parent: QWidget,
        *,
        object_name_prefix: str,
        on_changed: Callable[[], None],
        on_refresh: Callable[[], None],
    ) -> None:
        self._document = document
        self._parent = parent
        self._on_refresh = on_refresh
        self.geometry_mode_combo = QComboBox(parent)
        self.geometry_mode_combo.setObjectName(f"{object_name_prefix}image_geometry_mode_combo")
        for label, key in (
            ("Width, keep proportions", "natural_width"),
            ("Height, keep proportions", "natural_height"),
            ("Stretch to width and height", ImageGeometryMode.EXACT_BOX.value),
            ("Fit within width and height", ImageGeometryMode.CONTAIN.value),
            ("Crop to width and height", ImageGeometryMode.COVER.value),
        ):
            self.geometry_mode_combo.addItem(label, key)
        self.geometry_mode_combo.setToolTip(
            "Keep proportions sets one angle and calculates the other.\n"
            "Stretch uses both angles. Fit shows the whole image.\n"
            "Crop fills the box and trims the edges."
        )
        self.geometry_mode_combo.setAccessibleName("Image sizing")
        self.width_degrees_spin = FiniteDoubleSpinBox(minimum=0.0, parent=parent)
        self.height_degrees_spin = FiniteDoubleSpinBox(minimum=0.0, parent=parent)
        for axis, spin in (
            ("width", self.width_degrees_spin), ("height", self.height_degrees_spin),
        ):
            spin.setObjectName(f"{object_name_prefix}stimulus_{axis}_degrees_spin")
            spin.setSuffix(" deg")
            spin.setSingleStep(0.5)
            spin.setKeyboardTracking(False)
            spin.setSpecialValueText("From image")
            spin.setAccessibleName(f"Image {axis} in visual degrees")
        self.viewing_distance_spin = _image_size_spin_box(
            parent=parent,
            object_name=f"{object_name_prefix}viewing_distance_cm_spin",
            minimum=1.0,
            maximum=500.0,
            decimals=1,
            step=5.0,
            suffix=" cm",
        )
        self.screen_width_spin = _image_size_spin_box(
            parent=parent,
            object_name=f"{object_name_prefix}screen_width_cm_spin",
            minimum=1.0,
            maximum=500.0,
            decimals=2,
            step=0.25,
            suffix=" cm",
        )
        self.use_current_resolution_checkbox = QCheckBox(
            "Use experiment display resolution", parent,
        )
        self.use_current_resolution_checkbox.setObjectName(
            f"{object_name_prefix}use_current_screen_resolution_checkbox"
        )
        self.screen_width_px_spin = _resolution_spin_box(
            parent=parent, object_name=f"{object_name_prefix}screen_width_px_spin",
        )
        self.screen_height_px_spin = _resolution_spin_box(
            parent=parent, object_name=f"{object_name_prefix}screen_height_px_spin",
        )
        self.geometry_mode_combo.currentIndexChanged.connect(on_changed)
        self.width_degrees_spin.valueChanged.connect(on_changed)
        self.height_degrees_spin.valueChanged.connect(on_changed)
        self.viewing_distance_spin.valueChanged.connect(on_changed)
        self.screen_width_spin.valueChanged.connect(on_changed)
        self.use_current_resolution_checkbox.toggled.connect(on_changed)
        self.screen_width_px_spin.valueChanged.connect(on_changed)
        self.screen_height_px_spin.valueChanged.connect(on_changed)

    def refresh(self) -> None:
        display = self._document.project.settings.display
        geometry = self._document.project.settings.presentation.defaults.image_geometry
        sizing = geometry.mode.value
        if geometry.mode == ImageGeometryMode.NATURAL_ASPECT:
            sizing = "natural_width" if geometry.width_degrees is not None else "natural_height"
        with QSignalBlocker(self.geometry_mode_combo):
            self.geometry_mode_combo.setCurrentIndex(self.geometry_mode_combo.findData(sizing))
        with QSignalBlocker(self.width_degrees_spin):
            self.width_degrees_spin.setValue(geometry.width_degrees or 0.0)
        with QSignalBlocker(self.height_degrees_spin):
            self.height_degrees_spin.setValue(geometry.height_degrees or 0.0)
        self.width_degrees_spin.setEnabled(geometry.width_degrees is not None)
        self.height_degrees_spin.setEnabled(geometry.height_degrees is not None)
        self.width_degrees_spin.setToolTip(
            "Horizontal visual angle of the image or box." if geometry.width_degrees is not None
            else "Width follows each image’s proportions. Change Image sizing to set it yourself."
        )
        self.height_degrees_spin.setToolTip(
            "Vertical visual angle of the image or box." if geometry.height_degrees is not None
            else "Height follows each image’s proportions. Change Image sizing to set it yourself."
        )
        with QSignalBlocker(self.viewing_distance_spin):
            self.viewing_distance_spin.setValue(display.viewing_distance_cm)
        with QSignalBlocker(self.screen_width_spin):
            self.screen_width_spin.setValue(display.screen_width_cm)
        with QSignalBlocker(self.use_current_resolution_checkbox):
            self.use_current_resolution_checkbox.setChecked(display.use_current_screen_resolution)
        with QSignalBlocker(self.screen_width_px_spin):
            self.screen_width_px_spin.setValue(display.screen_width_px)
        with QSignalBlocker(self.screen_height_px_spin):
            self.screen_height_px_spin.setValue(display.screen_height_px)
        self.screen_width_px_spin.setEnabled(not display.use_current_screen_resolution)
        self.screen_height_px_spin.setEnabled(not display.use_current_screen_resolution)

    def apply(self, sender: QObject | None) -> None:
        try:
            if sender in (
                self.geometry_mode_combo, self.width_degrees_spin, self.height_degrees_spin,
            ):
                self._apply_geometry(sender)
                return
            updates = {
                "viewing_distance_cm": self.viewing_distance_spin.value(),
                "screen_width_cm": self.screen_width_spin.value(),
                "screen_width_px": self.screen_width_px_spin.value(),
                "screen_height_px": self.screen_height_px_spin.value(),
                "use_current_screen_resolution": self.use_current_resolution_checkbox.isChecked(),
            }
            self._document.update_display_settings(**updates)
        except Exception as error:
            _show_error_dialog(self._parent, "Image Size Error", error)
            self._on_refresh()

    def _apply_geometry(self, sender: QObject | None) -> None:
        presentation = self._document.project.settings.presentation.model_copy(deep=True)
        geometry = presentation.defaults.image_geometry
        width = geometry.width_degrees
        height = geometry.height_degrees
        mode = geometry.mode
        if sender is self.geometry_mode_combo:
            sizing = self.geometry_mode_combo.currentData()
            reference = (
                width or height or self._document.project.settings.display.stimulus_width_degrees
            )
            if sizing == "natural_width":
                mode, width, height = ImageGeometryMode.NATURAL_ASPECT, width or reference, None
            elif sizing == "natural_height":
                mode, width, height = ImageGeometryMode.NATURAL_ASPECT, None, height or reference
            else:
                mode = ImageGeometryMode(sizing)
                width, height = width or reference, height or reference
        elif sender is self.width_degrees_spin and width is not None:
            width = self.width_degrees_spin.value()
        elif sender is self.height_degrees_spin and height is not None:
            height = self.height_degrees_spin.value()
        else:
            self._on_refresh()
            return
        presentation.defaults.image_geometry = ImageGeometrySettings(
            mode=mode, width_degrees=width, height_degrees=height,
        )
        self._document.set_project_presentation(presentation)


class ImageSizePreviewDialog(QDialog):
    """Full-screen actual-size stimulus preview."""

    def __init__(self, document: ProjectDocument, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("image_size_preview_dialog")
        self._document = document
        self.setWindowTitle("Image Size Preview")
        self.setModal(True)
        apply_image_size_preview_dialog_theme(self)

        self.preview = ImageSizePreview(document, self)
        self.preview.setObjectName("image_size_full_screen_preview")
        self.preview_value_label = QLabel(self)
        self.preview_value_label.setObjectName("image_size_preview_value_label")
        self.preview_value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_value_label.setWordWrap(True)

        self._image_size_controls = _ImageSizeControls(
            document, self,
            object_name_prefix="preview_",
            on_changed=self._apply_image_display_settings,
            on_refresh=self.refresh,
        )
        self.geometry_mode_combo = self._image_size_controls.geometry_mode_combo
        self.width_degrees_spin = self._image_size_controls.width_degrees_spin
        self.height_degrees_spin = self._image_size_controls.height_degrees_spin
        self.viewing_distance_spin = self._image_size_controls.viewing_distance_spin
        self.screen_width_spin = self._image_size_controls.screen_width_spin
        self.use_current_resolution_checkbox = (
            self._image_size_controls.use_current_resolution_checkbox
        )
        self.screen_width_px_spin = self._image_size_controls.screen_width_px_spin
        self.screen_height_px_spin = self._image_size_controls.screen_height_px_spin

        self.exit_button = QPushButton("Exit Preview", self)
        self.exit_button.setObjectName("image_size_preview_exit_button")
        self.exit_button.clicked.connect(self.accept)
        mark_secondary_action(self.exit_button)

        control_panel = QWidget(self)
        control_panel.setObjectName("image_size_preview_control_panel")
        control_panel.setFixedWidth(340)
        control_panel_layout = QVBoxLayout(control_panel)
        control_panel_layout.setContentsMargins(18, 18, 18, 18)
        control_panel_layout.setSpacing(12)
        title_label = QLabel("Image Size", control_panel)
        title_label.setProperty("sectionCardRole", "title")
        control_panel_layout.addWidget(title_label)
        form_layout = QFormLayout()
        form_layout.setContentsMargins(0, 0, 0, 0)
        form_layout.setHorizontalSpacing(10)
        form_layout.setVerticalSpacing(10)
        form_layout.addRow("Image sizing", self.geometry_mode_combo)
        form_layout.addRow("Image width (deg)", self.width_degrees_spin)
        form_layout.addRow("Image height (deg)", self.height_degrees_spin)
        form_layout.addRow("Viewing distance (cm)", self.viewing_distance_spin)
        form_layout.addRow("Screen width (cm)", self.screen_width_spin)
        form_layout.addRow("Resolution width (px)", self.screen_width_px_spin)
        form_layout.addRow("Resolution height (px)", self.screen_height_px_spin)
        configure_setup_form(form_layout, stacked=True)
        control_panel_layout.addLayout(form_layout)

        checkbox_row = QHBoxLayout()
        checkbox_row.setContentsMargins(0, 0, 0, 0)
        checkbox_row.addWidget(self.use_current_resolution_checkbox)
        checkbox_row.addStretch(1)
        control_panel_layout.addLayout(checkbox_row)

        control_panel_layout.addWidget(self.exit_button)
        control_panel_layout.addStretch(1)

        preview_panel = QWidget(self)
        preview_panel_layout = QVBoxLayout(preview_panel)
        preview_panel_layout.setContentsMargins(0, 0, 0, 0)
        preview_panel_layout.setSpacing(16)
        preview_panel_layout.addWidget(self.preview, 1)
        preview_panel_layout.addWidget(self.preview_value_label)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(0)
        row_layout = QHBoxLayout()
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(18)
        row_layout.addWidget(control_panel)
        row_layout.addWidget(preview_panel, 1)
        layout.addLayout(row_layout)

        self._document.project_changed.connect(self.refresh)
        self.refresh()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.preview.refresh()

    def refresh(self) -> None:
        display = self._document.project.settings.display
        geometry = self._document.project.settings.presentation.defaults.image_geometry
        self._image_size_controls.refresh()
        width_degrees = geometry.width_degrees
        height_degrees = geometry.height_degrees
        reference_degrees = width_degrees or height_degrees or display.stimulus_width_degrees
        physical_width_cm = visual_angle_width_cm(
            degrees=reference_degrees,
            viewing_distance_cm=display.viewing_distance_cm,
        )
        screen_width_px = _display_screen_width_px(display, self)
        preview_width_px = visual_angle_width_px(
            degrees=reference_degrees,
            viewing_distance_cm=display.viewing_distance_cm,
            screen_width_cm=display.screen_width_cm,
            screen_width_px=screen_width_px,
        )
        if geometry.mode == ImageGeometryMode.NATURAL_ASPECT:
            axis = "width" if width_degrees is not None else "height"
            self.preview_value_label.setText(
                f"Natural-aspect {axis} reference: {reference_degrees:g} deg at "
                f"{display.viewing_distance_cm:.1f} cm = {physical_width_cm:.1f} cm, "
                f"about {preview_width_px} px. The other axis follows each source image."
            )
        else:
            authored_width = width_degrees or reference_degrees
            authored_height = height_degrees or reference_degrees
            physical_height_cm = visual_angle_width_cm(
                degrees=authored_height,
                viewing_distance_cm=display.viewing_distance_cm,
            )
            preview_height_px = visual_angle_width_px(
                degrees=authored_height,
                viewing_distance_cm=display.viewing_distance_cm,
                screen_width_cm=display.screen_width_cm,
                screen_width_px=screen_width_px,
            )
            mode_label = geometry.mode.value.replace("_", " ").title()
            self.preview_value_label.setText(
                f"{mode_label}: {authored_width:g} x {authored_height:g} deg = "
                f"{physical_width_cm:.1f} x {physical_height_cm:.1f} cm, about "
                f"{preview_width_px} x {preview_height_px} px."
            )
        self.preview.refresh()

    def _apply_image_display_settings(self) -> None:
        self._image_size_controls.apply(self.sender())


class ImageDisplaySizeEditor(QWidget):
    """Project-wide stimulus display-size controls and preview."""

    def __init__(self, document: ProjectDocument, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("image_display_size_editor")
        self._document = document

        self._image_size_controls = _ImageSizeControls(
            document, self,
            object_name_prefix="",
            on_changed=self._apply_image_display_settings,
            on_refresh=self.refresh,
        )
        self.geometry_mode_combo = self._image_size_controls.geometry_mode_combo
        self.width_degrees_spin = self._image_size_controls.width_degrees_spin
        self.height_degrees_spin = self._image_size_controls.height_degrees_spin
        self.viewing_distance_spin = self._image_size_controls.viewing_distance_spin
        self.screen_width_spin = self._image_size_controls.screen_width_spin
        self.use_current_resolution_checkbox = (
            self._image_size_controls.use_current_resolution_checkbox
        )
        self.screen_width_px_spin = self._image_size_controls.screen_width_px_spin
        self.screen_height_px_spin = self._image_size_controls.screen_height_px_spin

        self.preview_value_label = QLabel(self)
        self.preview_value_label.setObjectName("image_size_preview_value_label")
        self.preview_value_label.setWordWrap(True)
        self.preview_value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.full_screen_preview_button = QPushButton("Full Screen Preview", self)
        self.full_screen_preview_button.setObjectName("image_size_full_screen_preview_button")
        self.full_screen_preview_button.clicked.connect(self._show_full_screen_preview)
        mark_secondary_action(self.full_screen_preview_button)
        self.presentation_summary_label = QLabel(self)
        self.presentation_summary_label.setObjectName("project_presentation_defaults_summary")
        self.presentation_summary_label.setWordWrap(True)
        self.presentation_summary_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.configure_presentation_button = QPushButton("Configure Presentation...", self)
        self.configure_presentation_button.setObjectName("configure_project_presentation_button")
        self.configure_presentation_button.setToolTip(
            "Set default image size, transforms and word appearance."
        )
        self.configure_presentation_button.clicked.connect(self._show_presentation_settings)
        mark_secondary_action(self.configure_presentation_button)

        self.size_card = SectionCard(
            title="Stimulus size", subtitle=None,
            object_name="image_size_geometry_card", parent=self,
        )
        self.calibration_card = SectionCard(
            title="Display calibration", subtitle=None,
            object_name="display_calibration_card", parent=self,
        )
        for card in (self.size_card, self.calibration_card):
            card.card_layout.setContentsMargins(16, 16, 16, 16)
            card.card_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
            card.body_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
            card.body_layout.setSpacing(12)
        self.form_layout = QFormLayout()
        self.form_layout.setContentsMargins(0, 0, 0, 0)
        self.form_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.geometry_mode_combo.setMaximumWidth(220)
        self.form_layout.addRow("Image sizing", self.geometry_mode_combo)
        self.form_layout.addRow("Image width (deg)", self.width_degrees_spin)
        self.form_layout.addRow("Image height (deg)", self.height_degrees_spin)
        configure_setup_form(self.form_layout, stacked=True)
        calibration_fields = QGridLayout()
        calibration_fields.setHorizontalSpacing(16)
        calibration_fields.setVerticalSpacing(12)
        calibration_fields.setColumnStretch(0, 1)
        calibration_fields.setColumnStretch(1, 1)
        for row, column, label, control in (
            (0, 0, "Viewing distance (cm)", self.viewing_distance_spin),
            (0, 1, "Screen width (cm)", self.screen_width_spin),
            (2, 0, "Resolution width (px)", self.screen_width_px_spin),
            (2, 1, "Resolution height (px)", self.screen_height_px_spin),
        ):
            form = QFormLayout()
            form.setContentsMargins(0, 0, 0, 0)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            form.addRow(label, control)
            configure_setup_form(form, stacked=True)
            calibration_fields.addLayout(form, row, column)

        self.calibration_resolution_label = QLabel(self.calibration_card)
        self.calibration_resolution_label.setObjectName("display_calibration_resolution")
        mark_text_role(self.calibration_resolution_label, "metadata")
        self.calibration_resolution_label.hide()
        resolution_mode = QHBoxLayout()
        resolution_mode.setSpacing(12)
        resolution_mode.addWidget(self.use_current_resolution_checkbox)
        resolution_mode.addWidget(self.calibration_resolution_label)
        resolution_mode.addStretch(1)
        calibration_fields.addLayout(resolution_mode, 1, 0, 1, 2)
        for control in (
            self.width_degrees_spin, self.height_degrees_spin, self.viewing_distance_spin,
            self.screen_width_spin, self.screen_width_px_spin, self.screen_height_px_spin,
        ):
            control.setMaximumWidth(220)
        self.preview_value_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.preview_value_label.setProperty("setupMetricValue", "true")
        self.presentation_summary_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.presentation_summary_label.setProperty("setupMetricLabel", "true")
        self.size_card.body_layout.addLayout(self.form_layout)
        self.size_card.body_layout.addWidget(self.preview_value_label)
        self.size_card.body_layout.addWidget(self.presentation_summary_label)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self.full_screen_preview_button)
        actions.addWidget(self.configure_presentation_button)
        actions.addStretch(1)
        self.size_card.body_layout.addLayout(actions)
        self.calibration_card.body_layout.addLayout(calibration_fields)
        QWidget.setTabOrder(self.geometry_mode_combo, self.width_degrees_spin)
        QWidget.setTabOrder(self.width_degrees_spin, self.height_degrees_spin)
        QWidget.setTabOrder(self.height_degrees_spin, self.full_screen_preview_button)
        QWidget.setTabOrder(self.full_screen_preview_button, self.configure_presentation_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.size_card)
        layout.addStretch(1)
        self.calibration_card.hide()

        self._document.project_changed.connect(self.refresh)
        self.refresh()

    def refresh_calibration_resolution(self) -> None:
        display = self._document.project.settings.display
        reading = ""
        if display.use_current_screen_resolution:
            width, height = display_pixel_size(display, self)
            reading = f"Estimated resolution · {width:,} × {height:,} px"
        self.calibration_resolution_label.setText(reading)
        self.calibration_resolution_label.setVisible(bool(reading))
        self.use_current_resolution_checkbox.setAccessibleDescription(reading)

    def refresh(self) -> None:
        display = self._document.project.settings.display
        geometry = self._document.project.settings.presentation.defaults.image_geometry
        masking = is_masking_project(self._document.project)
        self.size_card.title_label.setText("Viewing geometry" if masking else "Stimulus size")
        for control in (
            self.geometry_mode_combo, self.width_degrees_spin, self.height_degrees_spin,
        ):
            _set_form_row_visible(self.form_layout, control, not masking)
        self.full_screen_preview_button.setVisible(not masking)
        self.configure_presentation_button.setVisible(not masking)
        height_driven_natural = (
            geometry.mode == ImageGeometryMode.NATURAL_ASPECT and geometry.width_degrees is None
        )
        self._image_size_controls.refresh()
        screen_width_px = _display_screen_width_px(display, self)
        if masking:
            self.preview_value_label.setText(
                "Set viewing geometry in Display. Each masking modifier preserves its own "
                "stimulus size, position and colors."
            )
            self.presentation_summary_label.setText(
                "Edit native circles, faces, letters and numbers in Condition Modifiers."
            )
            return
        self.full_screen_preview_button.setEnabled(not height_driven_natural)
        self.full_screen_preview_button.setToolTip(
            "Width varies by image at this height. Use the scaled source preview in "
            "Configure Presentation." if height_driven_natural else
            "Preview the sizing box or the width used for natural proportions."
        )

        physical_width_cm = visual_angle_width_cm(
            degrees=display.stimulus_width_degrees,
            viewing_distance_cm=display.viewing_distance_cm,
        )
        preview_width_px = visual_angle_width_px(
            degrees=display.stimulus_width_degrees,
            viewing_distance_cm=display.viewing_distance_cm,
            screen_width_cm=display.screen_width_cm,
            screen_width_px=screen_width_px,
        )
        if height_driven_natural:
            self.preview_value_label.setText(
                f"{geometry.height_degrees:g} deg high; width follows each source image. "
                "Use Configure Presentation for the scaled source preview."
            )
        elif geometry.mode == ImageGeometryMode.NATURAL_ASPECT:
            self.preview_value_label.setText(
                f"{physical_width_cm:.1f} cm wide, about {preview_width_px} px on a "
                f"{screen_width_px} px-wide display; height follows each source image"
            )
        else:
            self.preview_value_label.setText(
                f"{geometry.width_degrees:g} x {geometry.height_degrees:g} deg "
                f"{geometry.mode.value.replace('_', ' ')} box; width is "
                f"{physical_width_cm:.1f} cm (about {preview_width_px} px)"
            )
        self.presentation_summary_label.setText(
            presentation_defaults_summary(self._document.project.settings.presentation.defaults)
        )

    def _apply_image_display_settings(self) -> None:
        self._image_size_controls.apply(self.sender())

    def _show_full_screen_preview(self) -> None:
        if sys.platform == "win32":
            choose_experiment_display(self, self._preview_on_display)
        else:
            self._preview_on_display(None)

    def _preview_on_display(self, device_name: str | None) -> None:
        screen: QScreen | None
        if device_name is not None:
            try:
                target = selected_windows_monitor(self)
                if target is None or target.device_name != device_name:
                    raise RuntimeError("Choose the experiment display again.")
                screen = windows_monitor_screen(target)
                ratio = screen.devicePixelRatio()
                if (
                    abs(round(screen.size().width() * ratio) - target.pixel_width) > 1
                    or abs(round(screen.size().height() * ratio) - target.pixel_height) > 1
                ):
                    raise RuntimeError("Display scaling changed. Choose the display again.")
            except RuntimeError as error:
                _show_error_dialog(self, "Image Size Preview", error)
                return
            self.refresh()
        else:
            screen = QApplication.primaryScreen()
        dialog = ImageSizePreviewDialog(self._document, self)
        if screen is not None:
            if device_name is not None:
                dialog.setScreen(screen)
            dialog.setGeometry(screen.geometry())
        dialog.setWindowState(dialog.windowState() | Qt.WindowState.WindowFullScreen)
        dialog.exec()

    def _show_presentation_settings(self) -> None:
        dialog = PresentationSettingsDialog(self._document, parent=self)
        dialog.exec()
        self.refresh()


def display_pixel_size(display: object, owner: QWidget) -> tuple[int, int]:
    """Estimate the selected drawable in device pixels before the window opens."""
    if bool(getattr(display, "use_current_screen_resolution", False)):
        target = selected_windows_monitor(owner)
        if target is not None:
            return target.pixel_width, target.pixel_height
        screen = QApplication.primaryScreen()
        if screen is not None:
            geometry = screen.geometry()
            dpr = screen.devicePixelRatio()
            return max(1, round(geometry.width() * dpr)), max(1, round(geometry.height() * dpr))
    return (
        max(1, int(getattr(display, "screen_width_px", 1920))),
        max(1, int(getattr(display, "screen_height_px", 1080))),
    )


def _display_screen_width_px(display: object, owner: QWidget) -> int:
    return display_pixel_size(display, owner)[0]
