"""Project stimulus repeat estimates in the Tools menu."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QLabel,
    QSpinBox,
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
from fpvs_studio.gui.components import apply_dialog_theme, mark_text_role
from fpvs_studio.gui.window_helpers import _show_error_dialog

if TYPE_CHECKING:
    from fpvs_studio.gui.document import ProjectDocument


def _current_count(row: StimulusRepeatRoleGuidance) -> str:
    if row.image_count <= 0:
        return "None selected"
    repeats = str(row.min_repeats_per_image)
    if row.min_repeats_per_image != row.max_repeats_per_image:
        repeats += f"–{row.max_repeats_per_image}"
    return f"{row.image_count:,} (about {repeats}× each)"


class StimulusPlanningDialog(QDialog):
    """Estimate source requirements while keeping the current Setup timing draft."""

    def __init__(
        self,
        document: ProjectDocument,
        *,
        timing_project: Callable[[], ProjectFile] | None = None,
        preferred_condition_id: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._document = document
        self._timing_project = timing_project
        self.setObjectName("stimulus_planning_dialog")
        self.setWindowTitle("Stimulus Planning")
        self.setModal(True)
        self.setMinimumWidth(480)
        self.resize(540, 310)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.condition_combo = QComboBox(self)
        self.condition_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon,
        )
        self.condition_combo.setMinimumContentsLength(18)
        for condition in document.ordered_conditions():
            if (condition.attentional_blink is None and condition.special_condition is None
                    and not condition.masking_catch
                    and condition_masking(document.project, condition) is None):
                self.condition_combo.addItem(condition.name, condition.condition_id)
                index = self.condition_combo.count() - 1
                self.condition_combo.setItemData(index, condition.name, Qt.ItemDataRole.ToolTipRole)
        if (selected := self.condition_combo.findData(preferred_condition_id)) >= 0:
            self.condition_combo.setCurrentIndex(selected)
        self.condition_combo.setEnabled(self.condition_combo.count() > 0)
        form.addRow("Condition", self.condition_combo)

        self.target_repeats_spin = QSpinBox(self)
        self.target_repeats_spin.setRange(1, 10000)
        self.target_repeats_spin.setKeyboardTracking(False)
        self.target_repeats_spin.setFixedWidth(112)
        self.target_repeats_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.target_repeats_spin.setSuffix("×")
        form.addRow("Target repeats per stimulus", self.target_repeats_spin)
        layout.addLayout(form)

        self.status = QLabel(self)
        self.status.setWordWrap(True)
        mark_text_role(self.status, "supporting")
        layout.addWidget(self.status)

        self.results = QWidget(self)
        grid = QGridLayout(self.results)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        for column, title in enumerate(("Base", "Oddball"), 1):
            heading = QLabel(title, self.results)
            mark_text_role(heading, "subsectionTitle")
            grid.addWidget(heading, 0, column)
            grid.setColumnStretch(column, 1)
        self.source_label = QLabel(self.results)
        self.values: list[tuple[QLabel, QLabel]] = []
        headings = ("Presentations", "Suggested sources", "In this condition")
        for index, title in enumerate(headings, 1):
            label = self.source_label if index == 2 else QLabel(title, self.results)
            grid.addWidget(label, index, 0)
            values = QLabel(self.results), QLabel(self.results)
            for column, value in enumerate(values, 1):
                value.setWordWrap(True)
                grid.addWidget(value, index, column)
            self.values.append(values)
        layout.addWidget(self.results)
        layout.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.condition_combo.currentIndexChanged.connect(self.refresh)
        self.target_repeats_spin.valueChanged.connect(self._apply_target_repeats)
        document.project_changed.connect(self.refresh)
        apply_dialog_theme(self)
        self.refresh()

    def refresh(self) -> None:
        document = self._document
        with QSignalBlocker(self.target_repeats_spin):
            self.target_repeats_spin.setValue(
                document.project.settings.condition_defaults.target_repeats_per_image,
            )
        self.condition_combo.setToolTip(self.condition_combo.currentText())
        condition_id = self.condition_combo.currentData()
        locked = document.setup_locked and document.setup_edit_authorization is None
        self.target_repeats_spin.setEnabled(condition_id is not None and not locked)
        self.target_repeats_spin.setToolTip("Unlock Setup to edit the target." if locked else
                                            "Used to estimate how many source stimuli you need.")
        self.results.hide()
        if condition_id is None:
            self.status.setText("Add an FPVS image or word condition to estimate source counts.")
            return
        project = self._timing_project() if self._timing_project is not None else document.project
        rows = {
            row.role: row for row in condition_stimulus_repeat_guidance(project)
            if row.condition_id == condition_id
        }
        if "base" not in rows or "oddball" not in rows:
            self.status.setText("Set a valid display rate and condition length in Setup.")
            return
        base, oddball = rows["base"], rows["oddball"]
        self.status.setText(
            f"{oddball.presentation_count:,} oddball cycles · "
            f"{base.presentation_count + oddball.presentation_count:,} stimuli per presentation",
        )
        self.source_label.setText("Suggested images" if base.modality == StimulusModality.IMAGE
                                  else "Suggested words")
        for column, row in enumerate((base, oddball)):
            self.values[0][column].setText(f"{row.presentation_count:,}")
            self.values[1][column].setText(f"{row.recommended_minimum_images:,}")
            self.values[2][column].setText(_current_count(row))
        self.results.show()

    def _apply_target_repeats(self, value: int) -> None:
        try:
            self._document.update_condition_defaults(target_repeats_per_image=value)
        except (ValueError, OSError) as error:
            _show_error_dialog(self, "Target repeats", error)
            self.refresh()
