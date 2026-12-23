"""Stimulus repeat guidance for the Timing step."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.enums import StimulusModality
from fpvs_studio.core.masking import condition_masking
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.validation import (
    StimulusRepeatRoleGuidance,
    condition_stimulus_repeat_guidance,
)
from fpvs_studio.gui.components import mark_compact_action, mark_secondary_action, mark_text_role
from fpvs_studio.gui.dialog_motion import open_dialog_from
from fpvs_studio.gui.window_helpers import _show_error_dialog

if TYPE_CHECKING:
    from fpvs_studio.gui.document import ProjectDocument


def _repeat_range_text(row: StimulusRepeatRoleGuidance) -> str:
    if row.min_repeats_per_image == row.max_repeats_per_image:
        return str(row.min_repeats_per_image)
    return f"{row.min_repeats_per_image}-{row.max_repeats_per_image}"


class RepeatCalculatorDialog(QDialog):
    """Read-only stimulus repeat calculator."""

    def __init__(
        self,
        *,
        condition_name: str,
        base_row: StimulusRepeatRoleGuidance,
        oddball_row: StimulusRepeatRoleGuidance,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("setup_wizard_repeat_calculator_dialog")
        self.setWindowTitle("Repeat Calculator")
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        title_label = QLabel(condition_name, self)
        title_label.setObjectName("repeat_calculator_condition_name_label")
        title_label.setProperty("setupSourceTitle", "true")
        layout.addWidget(title_label)

        summary_label = QLabel(_planning_summary_text(condition_name, base_row, oddball_row), self)
        summary_label.setObjectName("repeat_calculator_summary_label")
        summary_label.setProperty("setupMetricValue", "true")
        summary_label.setWordWrap(True)
        summary_label.setMinimumWidth(360)
        layout.addWidget(summary_label)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        item_title = "Image" if base_row.modality == StimulusModality.IMAGE else "Word"
        self._add_readonly_row(
            form,
            "Condition Length",
            _condition_length_text(base_row, oddball_row),
            "repeat_calculator_condition_length_value",
        )
        self._add_readonly_row(
            form,
            "Base Presentations",
            str(base_row.presentation_count),
            "repeat_calculator_base_presentations_value",
        )
        self._add_readonly_row(
            form,
            "Oddball Presentations",
            str(oddball_row.presentation_count),
            "repeat_calculator_oddball_presentations_value",
        )
        self._add_readonly_row(
            form,
            "Target Stimulus Repeats",
            f"{base_row.target_repeats_per_image}x",
            "repeat_calculator_target_value",
        )
        self._add_readonly_row(
            form,
            f"Required Base {item_title}s",
            f"{base_row.recommended_minimum_images} {item_title.lower()}s",
            "repeat_calculator_required_base_value",
        )
        self._add_readonly_row(
            form,
            f"Required Oddball {item_title}s",
            f"{oddball_row.recommended_minimum_images} {item_title.lower()}s",
            "repeat_calculator_required_oddball_value",
        )
        self._add_readonly_row(
            form,
            f"Current Base {item_title}s",
            _current_images_text(base_row),
            "repeat_calculator_current_base_value",
        )
        self._add_readonly_row(
            form,
            f"Current Oddball {item_title}s",
            _current_images_text(oddball_row),
            "repeat_calculator_current_oddball_value",
        )
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.setObjectName("repeat_calculator_buttons")
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        close_button = buttons.button(QDialogButtonBox.StandardButton.Close)
        if close_button is not None:
            mark_secondary_action(close_button)
        layout.addWidget(buttons)

    def _add_readonly_row(
        self,
        form: QFormLayout,
        label: str,
        value: str,
        object_name: str,
    ) -> None:
        value_label = QLabel(value, self)
        value_label.setObjectName(object_name)
        value_label.setProperty("setupMetricValue", "true")
        value_label.setWordWrap(True)
        value_label.setMinimumWidth(220)
        form.addRow(label, value_label)


def _condition_length_text(
    base_row: StimulusRepeatRoleGuidance,
    oddball_row: StimulusRepeatRoleGuidance,
) -> str:
    total_presentations = base_row.presentation_count + oddball_row.presentation_count
    return f"{oddball_row.presentation_count} oddball cycles, {total_presentations} stimuli"


def _planning_summary_text(
    condition_name: str,
    base_row: StimulusRepeatRoleGuidance,
    oddball_row: StimulusRepeatRoleGuidance,
) -> str:
    item_label = "image" if base_row.modality == StimulusModality.IMAGE else "word"
    base_items = "base images" if base_row.modality == StimulusModality.IMAGE else "base words"
    oddball_items = (
        "oddball images" if oddball_row.modality == StimulusModality.IMAGE else "oddball words"
    )
    location_label = (
        "in each folder" if base_row.modality == StimulusModality.IMAGE else "in each list"
    )
    return (
        f"Your {condition_name} condition is {oddball_row.presentation_count} oddball cycles "
        f"long. This means you will display {base_row.presentation_count} {base_items} and "
        f"{oddball_row.presentation_count} {oddball_items}. "
        f"If you want each {item_label} to repeat "
        f"{base_row.target_repeats_per_image} times, then you will need at least "
        f"{base_row.recommended_minimum_images} {base_items} and "
        f"{oddball_row.recommended_minimum_images} {oddball_items} {location_label}."
    )


def _current_images_text(row: StimulusRepeatRoleGuidance) -> str:
    item_label = "images" if row.modality == StimulusModality.IMAGE else "words"
    if row.image_count <= 0:
        return f"No {item_label} selected"
    return f"{row.image_count} {item_label}, about {_repeat_range_text(row)}x each"


class StimulusPlanning(QFrame):
    """Show the planning target and per-condition calculator when needed."""

    expanded_changed = Signal(bool)

    def __init__(
        self, document: ProjectDocument, timing_project: Callable[[], ProjectFile], parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self._document = document
        self._timing_project = timing_project
        self._project: ProjectFile | None = None
        self.setObjectName("timing_stimulus_planning")
        self.setProperty("setupCalibrationRow", "true")
        self.setVisible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(8)
        heading = QHBoxLayout()
        self.disclosure = QToolButton(self)
        self.disclosure.setObjectName("timing_stimulus_planning_toggle")
        self.disclosure.setProperty("setupDisclosure", "true")
        self.disclosure.setText("Stimulus planning")
        self.disclosure.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.disclosure.setArrowType(Qt.ArrowType.RightArrow)
        self.disclosure.setCheckable(True)
        self.disclosure.toggled.connect(self._toggle)
        heading.addWidget(self.disclosure)
        heading.addStretch()
        self.summary = QLabel(self)
        mark_text_role(self.summary, "metadata")
        heading.addWidget(self.summary)
        layout.addLayout(heading)

        self.details = QWidget(self)
        self.details.hide()
        controls = QHBoxLayout(self.details)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(10)
        target_label = QLabel("Target repeats", self.details)
        self.target_repeats_spin = QSpinBox(self.details)
        self.target_repeats_spin.setObjectName("setup_wizard_target_repeats_per_image_spin")
        self.target_repeats_spin.setRange(1, 10000)
        self.target_repeats_spin.setToolTip(
            "Suggested repeats per stimulus for estimating source counts."
        )
        self.target_repeats_spin.valueChanged.connect(self._apply_target_repeats)
        target_label.setBuddy(self.target_repeats_spin)
        controls.addWidget(target_label)
        controls.addWidget(self.target_repeats_spin)
        controls.addSpacing(12)

        condition_label = QLabel("Condition", self.details)
        self.condition_combo = QComboBox(self.details)
        self.condition_combo.setObjectName("timing_stimulus_planning_condition")
        self.condition_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.condition_combo.setMinimumContentsLength(12)
        condition_label.setBuddy(self.condition_combo)
        self.condition_combo.currentTextChanged.connect(self._update_condition_tooltip)
        controls.addWidget(condition_label)
        controls.addWidget(self.condition_combo, 1)

        self.repeat_calculator_button = QPushButton("Repeat calculator…", self.details)
        self.repeat_calculator_button.setObjectName("setup_wizard_repeat_calculator_button")
        mark_secondary_action(self.repeat_calculator_button)
        mark_compact_action(self.repeat_calculator_button)
        self.repeat_calculator_button.clicked.connect(self._open_repeat_calculator)
        controls.addWidget(self.repeat_calculator_button)
        layout.addWidget(self.details)

    def _toggle(self, expanded: bool) -> None:
        self.disclosure.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self.details.setVisible(expanded)
        self.expanded_changed.emit(expanded)

    def refresh(self, preferred_condition_id: str | None = None) -> None:
        project = self._document.project
        if self._project is project:
            return
        self._project = project
        condition_id = self.condition_combo.currentData() or preferred_condition_id
        with QSignalBlocker(self.target_repeats_spin), QSignalBlocker(self.condition_combo):
            target = project.settings.condition_defaults.target_repeats_per_image
            self.target_repeats_spin.setValue(target)
            self.condition_combo.clear()
            for condition in self._document.ordered_conditions():
                if (
                    condition.attentional_blink is None and condition.special_condition is None
                    and not condition.masking_catch
                    and condition_masking(project, condition) is None
                ):
                    self.condition_combo.addItem(condition.name, condition.condition_id)
            selected = self.condition_combo.findData(condition_id)
            self.condition_combo.setCurrentIndex(max(0, selected))
        self._update_condition_tooltip(self.condition_combo.currentText())
        self.setVisible(bool(self.condition_combo.count()))
        self.summary.setText(f"{target} per stimulus")

    def _update_condition_tooltip(self, name: str) -> None:
        self.condition_combo.setToolTip(name)

    def _apply_target_repeats(self, value: int) -> None:
        try:
            self._document.update_condition_defaults(target_repeats_per_image=value)
        except (ValueError, OSError) as error:
            _show_error_dialog(self, "Target repeats", error)
            self._project = None
        self.refresh()

    def _open_repeat_calculator(self) -> None:
        project = self._timing_project()
        condition_id = self.condition_combo.currentData()
        rows = {
            row.role: row for row in condition_stimulus_repeat_guidance(project)
            if row.condition_id == condition_id
        }
        if "base" not in rows or "oddball" not in rows:
            _show_error_dialog(
                self, "Repeat calculator",
                ValueError("Set a valid display rate and condition length."),
            )
            return
        dialog = RepeatCalculatorDialog(
            condition_name=self.condition_combo.currentText(), base_row=rows["base"],
            oddball_row=rows["oddball"], parent=self,
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        open_dialog_from(dialog, self.repeat_calculator_button)
