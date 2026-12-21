"""Stage the optional EEG marker codes for one Explicit Detection condition."""

from __future__ import annotations

from pydantic import ValidationError
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.special_conditions import DetectionMarkerCodes, suggest_detection_marker_codes
from fpvs_studio.gui.components import (
    DialogHeader,
    apply_dialog_theme,
    mark_error_text,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)

_CODE_FIELDS = (
    ("trial_start_code", "Trial start"),
    ("base_image_code", "Base image"),
    ("matched_neutral_code", "Matched neutral image"),
)


class DetectionMarkersDialog(QDialog):
    """Edit the codes in a draft owned by the parent condition editor."""

    def __init__(
        self, parent: QWidget, existing: DetectionMarkerCodes | None, *,
        occupied_codes: set[int], condition_code: int | None, target_code: int,
        target_position: int | None,
    ) -> None:
        super().__init__(parent)
        self.setPalette(parent.palette())
        self.setWindowTitle("Detection EEG markers")
        self.setObjectName("detection_markers_dialog")
        self.setMinimumSize(420, 300)
        self.resize(460, 340)
        self.codes: DetectionMarkerCodes | None = existing
        self._occupied_codes = occupied_codes
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(10)
        current = f"Target image {target_code}"
        if condition_code is not None:
            current = f"Condition start {condition_code}  ·  {current}"
        layout.addWidget(DialogHeader("Detection EEG markers", current, parent=self))

        self.every_image = QCheckBox("Send a marker for every image", self)
        self.every_image.setObjectName("detection_mark_every_image")
        self.every_image.setChecked(existing is not None)
        layout.addWidget(self.every_image, alignment=Qt.AlignmentFlag.AlignLeft)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(7)
        self.fields: dict[str, QSpinBox] = {}
        initial = existing or suggest_detection_marker_codes(occupied_codes)
        for key, label in _CODE_FIELDS:
            spin = QSpinBox(self)
            spin.setObjectName("detection_" + key)
            spin.setAccessibleName(f"{label} code")
            spin.setRange(0, 255)
            spin.setSpecialValueText("Unset")
            spin.setValue(getattr(initial, key, 0))
            spin.setFixedWidth(104)
            caption = QLabel(label, self)
            mark_text_role(caption, "body")
            caption.setBuddy(spin)
            form.addRow(caption, spin)
            self.fields[key] = spin
        layout.addLayout(form)

        if target_position == 1:
            copy = "The target or matched neutral code also marks the trial start at image 1."
        elif target_position is not None:
            copy = f"Matched neutral marks image {target_position} in trials without a target."
        else:
            copy = "Matched neutral marks the target position in trials without a target."
        self.hint = QLabel(copy, self)
        self.hint.setWordWrap(True)
        mark_text_role(self.hint, "supporting")
        layout.addWidget(self.hint)
        self.error = QLabel(self)
        self.error.setWordWrap(True)
        self.error.setPalette(self.palette())
        mark_error_text(self.error)
        layout.addWidget(self.error)
        layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel, self,
        )
        self.apply_button = buttons.button(QDialogButtonBox.StandardButton.Apply)
        mark_primary_action(self.apply_button)
        mark_secondary_action(buttons.button(QDialogButtonBox.StandardButton.Cancel))
        self.apply_button.setDefault(True)
        self.apply_button.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.every_image.toggled.connect(self._update)
        for field in self.fields.values():
            field.valueChanged.connect(self._update)
        apply_dialog_theme(self)
        self._update()

    def _update(self) -> None:
        enabled = self.every_image.isChecked()
        for field in self.fields.values():
            field.setEnabled(enabled)
        self.hint.setVisible(enabled)
        self.codes = None
        message = ""
        if enabled:
            values = {name: field.value() for name, field in self.fields.items()}
            if not all(values.values()):
                message = "Choose a code from 1 to 255 for each marker."
            else:
                try:
                    codes = DetectionMarkerCodes.model_validate(values)
                except ValidationError as error:
                    message = error.errors()[0]["msg"].removeprefix("Value error, ")
                else:
                    for value in codes.codes:
                        if value in self._occupied_codes:
                            message = f"Code {value} is already assigned in this experiment."
                            break
                    if not message:
                        self.codes = codes
        self.error.setText(message)
        self.error.setVisible(bool(message))
        self.apply_button.setEnabled(not message)
