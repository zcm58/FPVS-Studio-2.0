"""Optional, per-user limits for interpreting new photodiode measurements."""

from __future__ import annotations

import json
from dataclasses import asdict
from math import isfinite

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio import APP_NAME
from fpvs_studio.gui.components import (
    DialogHeader,
    apply_dialog_theme,
    mark_error_text,
    mark_primary_action,
)
from fpvs_studio.tools.timing_criteria import LabCriteria

_KEY = "photodiode/lab_limits_v1"
_MAX_COUNT = 2_147_483_647  # QSpinBox holds a signed 32-bit integer.


def _settings() -> QSettings:
    settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, APP_NAME, APP_NAME)
    settings.setFallbacksEnabled(False)
    return settings


def load_limits() -> LabCriteria:
    """Missing or malformed settings leave timing limits unset, requiring review."""
    raw = _settings().value(_KEY)
    if isinstance(raw, str):
        try:
            limits = LabCriteria(**json.loads(raw))
            if max(limits.max_long_frames, limits.max_edge_errors) <= _MAX_COUNT:
                return limits
        except (TypeError, ValueError, OverflowError, RecursionError):
            pass
    return LabCriteria()


def _milliseconds(edit: QLineEdit) -> float | None:
    text = edit.text().strip()
    if not text:
        return None
    try:
        value = float(text)
        if isfinite(value) and value >= 0 and "_" not in text:
            return value
    except ValueError:
        pass
    edit.setFocus()
    edit.selectAll()
    raise ValueError("Enter zero or more milliseconds, or leave the field blank.")


class LabLimitsDialog(QDialog):
    """Edit a local draft. Reset changes only the form until the user saves."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("photodiode_lab_limits_dialog")
        self.setWindowTitle("Photodiode lab limits")
        self.setModal(True)
        self.setMinimumWidth(420)
        self.resize(500, 380)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(
            DialogHeader(
                "Lab limits per run",
                "Use the maximum values your lab accepts. Leave delay or jitter blank "
                "to flag timing for review. Settings apply to new analyses on this computer.",
                parent=self,
            )
        )

        self.delay, self.jitter = QLineEdit(), QLineEdit()
        for edit in (self.delay, self.jitter):
            edit.setPlaceholderText("Unset")
            edit.setClearButtonEnabled(True)
        self.delay.setToolTip("Absolute average time between the trigger and the light change.")
        self.jitter.setToolTip("Sample standard deviation of the measured delays.")
        self.long_frames, self.edge_errors = QSpinBox(), QSpinBox()
        for count in (self.long_frames, self.edge_errors):
            count.setRange(0, _MAX_COUNT)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setVerticalSpacing(8)
        form.setHorizontalSpacing(16)
        form.addRow("Absolute mean delay (ms)", self.delay)
        form.addRow("Jitter (ms)", self.jitter)
        form.addRow("Long frames", self.long_frames)
        form.addRow("Missing + extra light changes", self.edge_errors)
        layout.addLayout(form)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        mark_error_text(self.error)
        layout.addWidget(self.error)
        layout.addStretch()

        buttons = QHBoxLayout()
        self.reset = QPushButton("Reset")
        self.reset.setToolTip("Clear timing limits and set both counts to zero. Save to apply.")
        self.reset.setAutoDefault(False)
        self.reset.clicked.connect(lambda: self._show_values(LabCriteria()))
        self.cancel = QPushButton("Cancel")
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(self.reject)
        self.save = QPushButton("Save limits")
        self.save.setDefault(True)
        self.save.clicked.connect(self.accept)
        mark_primary_action(self.save)
        buttons.addWidget(self.reset)
        buttons.addStretch()
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.save)
        layout.addLayout(buttons)
        self._show_values(load_limits())
        apply_dialog_theme(self)

    def _show_values(self, limits: LabCriteria) -> None:
        for edit, value in ((self.delay, limits.max_delay_ms), (self.jitter, limits.max_jitter_ms)):
            edit.setText("" if value is None else str(value))
        self.long_frames.setValue(limits.max_long_frames)
        self.edge_errors.setValue(limits.max_edge_errors)
        self.error.clear()
        self.error.hide()

    def accept(self) -> None:
        try:
            limits = LabCriteria(
                max_delay_ms=_milliseconds(self.delay),
                max_jitter_ms=_milliseconds(self.jitter),
                max_long_frames=self.long_frames.value(),
                max_edge_errors=self.edge_errors.value(),
            )
        except ValueError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        settings = _settings()
        previous = settings.value(_KEY)
        settings.setValue(_KEY, json.dumps(asdict(limits), allow_nan=False))
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            if previous is None:
                settings.remove(_KEY)
            else:
                settings.setValue(_KEY, previous)
            settings.sync()
            self.error.setText("Could not save limits. Check access to Studio settings and retry.")
            self.error.show()
            return
        super().accept()
