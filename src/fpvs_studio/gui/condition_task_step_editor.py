"""Edit one participant task step, including its display items and response controls."""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from typing import Literal, cast

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.task_models import (
    TaskFontFamily,
)
from fpvs_studio.gui.components import (
    mark_destructive_action,
    mark_secondary_action,
)
from fpvs_studio.gui.condition_task_drafts import (
    TASK_IMAGE_SUFFIXES,
    TaskOptionDraft,
    TaskStepDraft,
    TaskStepKind,
    format_keys,
    split_keys,
    unique_id,
)
from fpvs_studio.gui.condition_task_fields import (
    QuestionnaireEditor,
    task_field_row,
)

TASK_STEP_CHOICES: tuple[tuple[str, TaskStepKind], ...] = (
    ("Instruction / Content", "instruction"),
    ("Study Display", "study"),
    ("Choice Grid", "choice_grid"),
    ("Questionnaire", "questionnaire"),
    ("Raw Key Response", "raw_key"),
    ("Timed Feedback", "timed_feedback"),
)


class TaskOptionTable(QTableWidget):
    """Editable task items with exact-degree geometry and choice metadata."""

    changed = Signal()

    _HEADERS = (
        "ID",
        "Text / Label",
        "Image",
        "Selectable",
        "Correct",
        "Score",
        "X",
        "Y",
        "Width",
        "Height",
        "Units",
        "Text alignment",
    )

    def __init__(self, project_root: Path, parent: QWidget | None = None) -> None:
        super().__init__(0, len(self._HEADERS), parent)
        self.setObjectName("condition_task_option_table")
        self.setHorizontalHeaderLabels(self._HEADERS)
        self.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.setMinimumHeight(190)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setStretchLastSection(False)
        self.setColumnWidth(0, 105)
        self.setColumnWidth(1, 150)
        self.setColumnWidth(2, 145)
        for column in range(3, 10):
            self.setColumnWidth(column, 74)
        self.setColumnWidth(10, 135)
        self.setColumnWidth(11, 115)
        self._project_root = Path(project_root)
        self._syncing = False
        self.itemChanged.connect(self._emit_changed)

    def set_options(self, options: list[TaskOptionDraft]) -> None:
        self._syncing = True
        try:
            self.setRowCount(0)
            for option in options:
                self._append_option(option)
        finally:
            self._syncing = False

    def options(self) -> list[TaskOptionDraft]:
        result: list[TaskOptionDraft] = []
        for row in range(self.rowCount()):
            identifier = self.item(row, 0)
            assert identifier is not None
            source: TaskOptionDraft = identifier.data(Qt.ItemDataRole.UserRole)
            result.append(
                replace(
                    source,
                    option_id=self._text(row, 0),
                    label=self._text(row, 1),
                    image_path=self._image_path(row),
                    source_path=self._source_path(row),
                    selectable=self._checked(row, 3),
                    correct=self._optional_checked(row, 4),
                    score=self._optional_float(row, 5),
                    x_degrees=self._float(row, 6),
                    y_degrees=self._float(row, 7),
                    width_degrees=self._optional_float(row, 8),
                    height_degrees=self._optional_float(row, 9),
                    unit=self._unit(row),
                    text_alignment=self._text_alignment(row),
                )
            )
        return result

    def add_text_option(self) -> None:
        existing = {option.option_id for option in self.options()}
        option_id = unique_id("item", existing)
        with QSignalBlocker(self):
            self._append_option(TaskOptionDraft(option_id=option_id, label="Item"))
        self.selectRow(self.rowCount() - 1)
        self.changed.emit()

    def add_image_option(self, parent: QWidget) -> None:
        filename, _selected_filter = QFileDialog.getOpenFileName(
            parent,
            "Choose Task Image",
            str(self._project_root / "stimuli"),
            "Images (*.png *.jpg *.jpeg)",
        )
        if not filename:
            return
        source = Path(filename)
        if source.suffix.lower() not in TASK_IMAGE_SUFFIXES:
            return
        existing = {option.option_id for option in self.options()}
        option_id = unique_id(source.stem, existing)
        option = TaskOptionDraft(
            option_id=option_id,
            label=source.stem.replace("_", " ").replace("-", " ").title(),
            source_path=source,
        )
        with QSignalBlocker(self):
            self._append_option(option)
        self.selectRow(self.rowCount() - 1)
        self.changed.emit()

    def replace_selected_image(self, parent: QWidget) -> None:
        row = self.currentRow()
        if row < 0:
            return
        filename, _selected_filter = QFileDialog.getOpenFileName(
            parent,
            "Choose Task Image",
            str(self._project_root / "stimuli"),
            "Images (*.png *.jpg *.jpeg)",
        )
        if not filename:
            return
        source = Path(filename)
        if source.suffix.lower() not in TASK_IMAGE_SUFFIXES:
            return
        item = self.item(row, 2)
        if item is None:
            item = QTableWidgetItem()
            self.setItem(row, 2, item)
        item.setText(source.name)
        item.setToolTip(str(source))
        item.setData(Qt.ItemDataRole.UserRole, str(source))
        alignment = self.cellWidget(row, 11)
        if isinstance(alignment, QComboBox):
            alignment.setCurrentIndex(alignment.findData("center"))
            alignment.setEnabled(False)
        self.changed.emit()

    def remove_selected(self) -> None:
        row = self.currentRow()
        if row < 0:
            return
        self.removeRow(row)
        self.changed.emit()

    def move_selected(self, offset: int) -> None:
        row = self.currentRow()
        target = row + offset
        if row < 0 or target < 0 or target >= self.rowCount():
            return
        options = self.options()
        options[row], options[target] = options[target], options[row]
        self.set_options(options)
        self.selectRow(target)
        self.changed.emit()

    def _append_option(self, option: TaskOptionDraft) -> None:
        row = self.rowCount()
        self.insertRow(row)
        values = (
            option.option_id,
            option.label,
            Path(option.image_path).name if option.image_path else "",
            "",
            "",
            "" if option.score is None else repr(option.score),
            repr(option.x_degrees),
            repr(option.y_degrees),
            "" if option.width_degrees is None else repr(option.width_degrees),
            "" if option.height_degrees is None else repr(option.height_degrees),
        )
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column in {3, 4}:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                if column == 4:
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserTristate)
                    state = (
                        Qt.CheckState.Checked
                        if option.correct is True
                        else Qt.CheckState.Unchecked
                        if option.correct is False
                        else Qt.CheckState.PartiallyChecked
                    )
                else:
                    state = Qt.CheckState.Checked if option.selectable else Qt.CheckState.Unchecked
                item.setCheckState(state)
            if column == 2:
                item.setToolTip(option.image_path or str(option.source_path or ""))
                if option.source_path is not None:
                    item.setData(Qt.ItemDataRole.UserRole, str(option.source_path))
                item.setData(Qt.ItemDataRole.UserRole + 1, option.image_path)
            if column == 1:
                item.setToolTip(option.label)
            if column == 0:
                item.setData(Qt.ItemDataRole.UserRole, copy.deepcopy(option))
            self.setItem(row, column, item)
        unit_combo = QComboBox(self)
        unit_combo.addItem("Degrees", "degrees")
        unit_combo.addItem("Window-height fraction", "window_height_fraction")
        unit_combo.setCurrentIndex(max(0, unit_combo.findData(option.unit)))
        unit_combo.currentIndexChanged.connect(self._emit_changed)
        self.setCellWidget(row, 10, unit_combo)
        alignment_combo = QComboBox(self)
        alignment_combo.setAccessibleName(f"Text alignment for {option.option_id}")
        alignment_combo.setToolTip(
            "Align text within the box. X and Y still set the center anchor."
        )
        for value in ("left", "center", "right"):
            alignment_combo.addItem(value.title(), value)
        alignment_combo.setCurrentIndex(alignment_combo.findData(option.text_alignment))
        alignment_combo.setEnabled(
            option.image_path is None and option.source_path is None and option.shape is None,
        )
        alignment_combo.currentIndexChanged.connect(self._emit_changed)
        self.setCellWidget(row, 11, alignment_combo)

    def _text_alignment(self, row: int) -> Literal["left", "center", "right"]:
        combo = self.cellWidget(row, 11)
        assert isinstance(combo, QComboBox)
        return cast(Literal["left", "center", "right"], combo.currentData())

    def _emit_changed(self, *_args: object) -> None:
        if not self._syncing:
            self.changed.emit()

    def _text(self, row: int, column: int) -> str:
        item = self.item(row, column)
        return item.text().strip() if item is not None else ""

    def _checked(self, row: int, column: int) -> bool:
        item = self.item(row, column)
        return item is not None and item.checkState() == Qt.CheckState.Checked

    def _optional_checked(self, row: int, column: int) -> bool | None:
        item = self.item(row, column)
        if item is None or item.checkState() == Qt.CheckState.PartiallyChecked:
            return None
        return item.checkState() == Qt.CheckState.Checked

    def _float(self, row: int, column: int) -> float:
        value = self._text(row, column)
        if not value:
            return 0.0
        try:
            return float(value)
        except ValueError as exc:
            raise self._number_error(row, column, value) from exc

    def _optional_float(self, row: int, column: int) -> float | None:
        value = self._text(row, column)
        if not value:
            return None
        try:
            return float(value)
        except ValueError as exc:
            raise self._number_error(row, column, value) from exc

    def _number_error(self, row: int, column: int, value: str) -> ValueError:
        identifier = self._text(row, 0) or f"row {row + 1}"
        field_name = self._HEADERS[column]
        return ValueError(
            f"Display item '{identifier}' has an invalid {field_name} value: '{value}'."
        )

    def _source_path(self, row: int) -> Path | None:
        item = self.item(row, 2)
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        return Path(value) if isinstance(value, str) and value else None

    def _image_path(self, row: int) -> str | None:
        item = self.item(row, 2)
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole + 1)
        return value if isinstance(value, str) and value else None

    def _unit(self, row: int) -> str:
        widget = self.cellWidget(row, 10)
        if isinstance(widget, QComboBox):
            value = widget.currentData()
            if isinstance(value, str):
                return value
        return "degrees"


class TaskStepEditor(QWidget):
    """Type-specific editor for one task module draft."""

    changed = Signal(object)

    def __init__(self, project_root: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("condition_task_step_editor")
        self._step: TaskStepDraft | None = None
        self._syncing = False

        self.step_id_edit = QLineEdit(self)
        self.step_id_edit.setObjectName("condition_task_step_id_edit")
        self.step_kind_combo = QComboBox(self)
        self.step_kind_combo.setObjectName("condition_task_step_kind_combo")
        for label, kind in TASK_STEP_CHOICES:
            self.step_kind_combo.addItem(label, kind)
        self.title_edit = QLineEdit(self)
        self.title_edit.setObjectName("condition_task_step_title_edit")
        self.font_family_combo = QComboBox(self)
        self.font_family_combo.setObjectName("condition_task_font_family_combo")
        for font_family in TaskFontFamily:
            self.font_family_combo.addItem(font_family.value, font_family.value)
        self.prompt_edit = QTextEdit(self)
        self.prompt_edit.setObjectName("condition_task_prompt_edit")
        self.prompt_edit.setFixedHeight(72)
        self.prompt_geometry_checkbox = QCheckBox(
            "Use exact prompt position and height",
            self,
        )
        self.prompt_geometry_checkbox.setObjectName("condition_task_prompt_geometry_checkbox")
        self.prompt_unit_combo = QComboBox(self)
        self.prompt_unit_combo.setObjectName("condition_task_prompt_unit_combo")
        self.prompt_unit_combo.addItem("Degrees of visual angle", "degrees")
        self.prompt_unit_combo.addItem("Fraction of window height", "window_height_fraction")
        self.prompt_x_spin = self._geometry_spin("condition_task_prompt_x_spin")
        self.prompt_y_spin = self._geometry_spin("condition_task_prompt_y_spin")
        self.prompt_height_spin = self._geometry_spin(
            "condition_task_prompt_height_spin",
            minimum=0.0,
        )
        self.prompt_height_spin.setSpecialValueText("Automatic")
        prompt_geometry_row = task_field_row(
            ("X", self.prompt_x_spin),
            ("Y", self.prompt_y_spin),
            ("Height", self.prompt_height_spin),
        )
        self.prompt_geometry_row = prompt_geometry_row
        self.prompt_geometry_checkbox.toggled.connect(self._refresh_prompt_geometry)

        common_group = QWidget(self)
        common_group.setObjectName("condition_task_common_group")
        common_form = QFormLayout(common_group)
        common_form.setContentsMargins(10, 8, 10, 8)
        common_form.setHorizontalSpacing(10)
        common_form.setVerticalSpacing(6)
        common_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        common_form.addRow("Stable ID", self.step_id_edit)
        common_form.addRow("Step type", self.step_kind_combo)
        common_form.addRow("Display title", self.title_edit)
        common_form.addRow("Font family", self.font_family_combo)
        common_form.addRow("Prompt / content", self.prompt_edit)
        common_form.addRow(self.prompt_geometry_checkbox)
        common_form.addRow("Prompt units", self.prompt_unit_combo)
        common_form.addRow(prompt_geometry_row)

        self.maximum_attempts_spin = QSpinBox(self)
        self.maximum_attempts_spin.setObjectName("condition_task_maximum_attempts_spin")
        self.maximum_attempts_spin.setRange(1, 1000)
        self.retry_invalid_checkbox = QCheckBox("Retry invalid responses", self)
        self.retry_invalid_checkbox.setObjectName("condition_task_retry_invalid_checkbox")
        self.retry_incorrect_checkbox = QCheckBox("Retry incorrect responses", self)
        self.retry_incorrect_checkbox.setObjectName("condition_task_retry_incorrect_checkbox")
        attempt_group = QWidget(self)
        attempt_group.setObjectName("condition_task_attempt_group")
        attempt_form = QFormLayout(attempt_group)
        attempt_form.addRow("Maximum attempts", self.maximum_attempts_spin)
        attempt_form.addRow(self.retry_invalid_checkbox)
        attempt_form.addRow(self.retry_incorrect_checkbox)

        self.type_stack = QStackedWidget(self)
        self.type_stack.setObjectName("condition_task_type_stack")
        self._type_pages: dict[str, QWidget] = {}

        self.continue_key_edit = QLineEdit(self)
        self.continue_key_edit.setObjectName("condition_task_continue_key_edit")
        self.continue_key_edit.setPlaceholderText("space")
        self.advance_keys_edit = QLineEdit(self)
        self.advance_keys_edit.setObjectName("condition_task_advance_keys_edit")
        self.advance_keys_edit.setPlaceholderText("space, y, n, left, right")
        self.timeout_checkbox = QCheckBox("Enable response timeout", self)
        self.timeout_checkbox.setObjectName("condition_task_timeout_checkbox")
        self.timeout_spin = QDoubleSpinBox(self)
        self.timeout_spin.setObjectName("condition_task_timeout_spin")
        self.timeout_spin.setRange(0.001, 86_400.0)
        self.timeout_spin.setDecimals(3)
        self.timeout_spin.setSuffix(" s")
        self.timeout_spin.setEnabled(False)
        self.timeout_checkbox.toggled.connect(self.timeout_spin.setEnabled)
        self.auto_advance_checkbox = QCheckBox("Also allow timed auto-advance", self)
        self.auto_advance_checkbox.setObjectName("condition_task_auto_advance_checkbox")
        self.auto_advance_spin = QDoubleSpinBox(self)
        self.auto_advance_spin.setObjectName("condition_task_auto_advance_spin")
        self.auto_advance_spin.setRange(0.001, 86_400.0)
        self.auto_advance_spin.setDecimals(3)
        self.auto_advance_spin.setSuffix(" s")
        self.auto_advance_spin.setEnabled(False)
        self.auto_advance_checkbox.toggled.connect(self.auto_advance_spin.setEnabled)
        self.advance_group = QWidget(self)
        self.advance_group.setObjectName("condition_task_advance_group")
        advance_form = QFormLayout(self.advance_group)
        advance_form.addRow("Primary continue key", self.continue_key_edit)
        advance_form.addRow("Additional accepted keys", self.advance_keys_edit)
        advance_form.addRow(self.timeout_checkbox)
        advance_form.addRow("Timeout", self.timeout_spin)
        advance_form.addRow(self.auto_advance_checkbox)
        advance_form.addRow("Auto-advance", self.auto_advance_spin)
        self.layout_mode_combo = QComboBox(self)
        self.layout_mode_combo.setObjectName("condition_task_layout_mode_combo")
        self.layout_mode_combo.addItem("Responsive grid", "responsive_grid")
        self.layout_mode_combo.addItem("Exact PsychoPy layout", "exact")
        self.columns_spin = QSpinBox(self)
        self.columns_spin.setObjectName("condition_task_grid_columns_spin")
        self.columns_spin.setRange(0, 12)
        self.columns_spin.setSpecialValueText("Auto")
        self.option_table = TaskOptionTable(project_root, self)
        self.add_text_item_button = QPushButton("Add Text Item", self)
        self.add_text_item_button.setObjectName("condition_task_add_text_item_button")
        self.add_text_item_button.clicked.connect(self.option_table.add_text_option)
        mark_secondary_action(self.add_text_item_button)
        self.add_image_item_button = QPushButton("Add Image...", self)
        self.add_image_item_button.setObjectName("condition_task_add_image_item_button")
        self.add_image_item_button.clicked.connect(lambda: self.option_table.add_image_option(self))
        mark_secondary_action(self.add_image_item_button)
        self.replace_image_button = QPushButton("Replace Image...", self)
        self.replace_image_button.setObjectName("condition_task_replace_image_button")
        self.replace_image_button.clicked.connect(
            lambda: self.option_table.replace_selected_image(self)
        )
        mark_secondary_action(self.replace_image_button)
        self.remove_item_button = QPushButton("Remove Item", self)
        self.remove_item_button.setObjectName("condition_task_remove_item_button")
        self.remove_item_button.clicked.connect(self.option_table.remove_selected)
        mark_destructive_action(self.remove_item_button)
        self.item_up_button = QPushButton("Move Up", self)
        self.item_up_button.setObjectName("condition_task_item_up_button")
        self.item_up_button.clicked.connect(lambda: self.option_table.move_selected(-1))
        mark_secondary_action(self.item_up_button)
        self.item_down_button = QPushButton("Move Down", self)
        self.item_down_button.setObjectName("condition_task_item_down_button")
        self.item_down_button.clicked.connect(lambda: self.option_table.move_selected(1))
        mark_secondary_action(self.item_down_button)
        item_actions = QGridLayout()
        item_actions.setContentsMargins(0, 0, 0, 0)
        item_actions.setSpacing(6)
        item_actions.addWidget(self.add_text_item_button, 0, 0)
        item_actions.addWidget(self.add_image_item_button, 0, 1)
        item_actions.addWidget(self.replace_image_button, 0, 2)
        item_actions.addWidget(self.item_up_button, 1, 0)
        item_actions.addWidget(self.item_down_button, 1, 1)
        item_actions.addWidget(self.remove_item_button, 1, 2)

        self.repeat_count_spin = QSpinBox(self)
        self.repeat_count_spin.setObjectName("condition_task_repeat_count_spin")
        self.repeat_count_spin.setRange(1, 1000)
        self.one_choice_checkbox = QCheckBox(
            "End repetition after one valid choice",
            self,
        )
        self.one_choice_checkbox.setObjectName("condition_task_one_choice_checkbox")
        self.choice_minimum_spin = QSpinBox(self)
        self.choice_minimum_spin.setObjectName("condition_task_choice_minimum_spin")
        self.choice_minimum_spin.setRange(0, 1000)
        self.choice_maximum_spin = QSpinBox(self)
        self.choice_maximum_spin.setObjectName("condition_task_choice_maximum_spin")
        self.choice_maximum_spin.setRange(1, 1000)
        self.duplicate_choices_checkbox = QCheckBox(
            "Allow the same choice across repetitions",
            self,
        )
        self.duplicate_choices_checkbox.setObjectName("condition_task_duplicate_choices_checkbox")
        self.randomize_options_checkbox = QCheckBox("Randomize display-item order", self)
        self.randomize_options_checkbox.setObjectName("condition_task_randomize_options_checkbox")
        self.submission_mode_combo = QComboBox(self)
        self.submission_mode_combo.setObjectName("condition_task_submission_mode_combo")
        self.submission_mode_combo.addItem("Complete immediately", "immediate")
        self.submission_mode_combo.addItem("Require a Submit action", "explicit")
        attempt_form.insertRow(0, "Response completion", self.submission_mode_combo)
        self.submission_mode_label = attempt_form.labelForField(self.submission_mode_combo)
        self.show_footer_checkbox = QCheckBox(
            "Show response-key hints to the participant",
            self,
        )
        self.show_footer_checkbox.setObjectName("condition_task_show_footer_checkbox")
        common_form.addRow(self.show_footer_checkbox)
        choice_behavior = QWidget(self)
        choice_behavior.setObjectName("condition_task_choice_behavior_group")
        choice_form = QFormLayout(choice_behavior)
        choice_form.addRow("Repetitions", self.repeat_count_spin)
        choice_form.addRow(self.one_choice_checkbox)
        choice_form.addRow(
            "Selection limits",
            task_field_row(
                ("Minimum", self.choice_minimum_spin),
                ("Maximum", self.choice_maximum_spin),
            ),
        )
        choice_form.addRow(self.duplicate_choices_checkbox)
        choice_form.addRow(self.randomize_options_checkbox)
        feedback_note = QLabel(
            "Add a Timed Feedback step after this step for unconditional feedback. "
            "Set the module repeat count to repeat the complete choice + feedback group.",
            choice_behavior,
        )
        feedback_note.setObjectName("condition_task_choice_feedback_note")
        feedback_note.setWordWrap(True)
        choice_form.addRow(feedback_note)
        self.choice_behavior_group = choice_behavior

        item_page = QWidget(self)
        item_layout = QVBoxLayout(item_page)
        item_layout.setContentsMargins(0, 0, 0, 0)
        item_layout.setSpacing(6)
        layout_row = QHBoxLayout()
        layout_row.addWidget(QLabel("Layout", item_page))
        layout_row.addWidget(self.layout_mode_combo, 1)
        layout_row.addWidget(QLabel("Columns", item_page))
        layout_row.addWidget(self.columns_spin)
        item_layout.addLayout(layout_row)
        exact_note = QLabel(
            "Exact mode uses center-origin coordinates. Choose degrees of visual angle "
            "or fraction of window height per item; positive Y is above center. Every "
            "item needs a height and every image needs a width.",
            item_page,
        )
        exact_note.setObjectName("condition_task_exact_layout_note")
        exact_note.setWordWrap(True)
        item_layout.addWidget(exact_note)
        item_layout.addWidget(self.option_table)
        item_layout.addLayout(item_actions)
        self._add_type_page("study", item_page)
        self._type_pages["choice_grid"] = item_page
        self._type_pages["instruction"] = item_page

        self.questionnaire_editor = QuestionnaireEditor(self)
        self._add_type_page("questionnaire", self.questionnaire_editor)

        self.raw_keys_edit = QLineEdit(self)
        self.raw_keys_edit.setObjectName("condition_task_raw_keys_edit")
        self.raw_keys_edit.setPlaceholderText("y, n, left, right, space")
        self.raw_timeout_checkbox = QCheckBox("Enable response timeout", self)
        self.raw_timeout_checkbox.setObjectName("condition_task_raw_timeout_checkbox")
        self.raw_timeout_spin = QDoubleSpinBox(self)
        self.raw_timeout_spin.setObjectName("condition_task_raw_timeout_spin")
        self.raw_timeout_spin.setRange(0.001, 86_400.0)
        self.raw_timeout_spin.setDecimals(3)
        self.raw_timeout_spin.setSuffix(" s")
        self.raw_timeout_spin.setEnabled(False)
        self.raw_timeout_checkbox.toggled.connect(self.raw_timeout_spin.setEnabled)
        raw_page = QWidget(self)
        raw_form = QFormLayout(raw_page)
        raw_form.addRow("Accepted keys", self.raw_keys_edit)
        raw_form.addRow("", self.raw_timeout_checkbox)
        raw_form.addRow("Timeout", self.raw_timeout_spin)
        self._add_type_page("raw_key", raw_page)

        self.duration_spin = QDoubleSpinBox(self)
        self.duration_spin.setObjectName("condition_task_duration_spin")
        self.duration_spin.setRange(0.001, 86_400.0)
        self.duration_spin.setDecimals(3)
        self.duration_spin.setSuffix(" s")
        feedback_page = QWidget(self)
        feedback_form = QFormLayout(feedback_page)
        feedback_form.addRow("Fixed duration", self.duration_spin)
        self._add_type_page("timed_feedback", feedback_page)

        response_page = QWidget(self)
        response_layout = QVBoxLayout(response_page)
        response_layout.setContentsMargins(0, 0, 0, 0)
        response_layout.addWidget(attempt_group)
        response_layout.addWidget(self.advance_group)
        response_layout.addStretch(1)
        self.editor_tabs = QTabWidget(self)
        self.editor_tabs.setObjectName("condition_task_step_editor_tabs")
        self.editor_tabs.addTab(self.type_stack, "Content")
        self.editor_tabs.addTab(common_group, "Text && layout")
        self.editor_tabs.addTab(response_page, "Response")
        self.editor_tabs.addTab(choice_behavior, "Choices")
        for form in (common_form, attempt_form, advance_form, choice_form):
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            form.setContentsMargins(10, 8, 10, 8)
            form.setVerticalSpacing(8)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.editor_tabs)

        for widget_signal in (
            self.step_id_edit.textChanged,
            self.step_kind_combo.currentIndexChanged,
            self.title_edit.textChanged,
            self.font_family_combo.currentIndexChanged,
            self.prompt_edit.textChanged,
            self.prompt_geometry_checkbox.toggled,
            self.prompt_unit_combo.currentIndexChanged,
            self.prompt_x_spin.valueChanged,
            self.prompt_y_spin.valueChanged,
            self.prompt_height_spin.valueChanged,
            self.maximum_attempts_spin.valueChanged,
            self.retry_invalid_checkbox.toggled,
            self.retry_incorrect_checkbox.toggled,
            self.advance_keys_edit.textChanged,
            self.continue_key_edit.textChanged,
            self.timeout_checkbox.toggled,
            self.timeout_spin.valueChanged,
            self.auto_advance_checkbox.toggled,
            self.auto_advance_spin.valueChanged,
            self.layout_mode_combo.currentIndexChanged,
            self.columns_spin.valueChanged,
            self.option_table.changed,
            self.repeat_count_spin.valueChanged,
            self.one_choice_checkbox.toggled,
            self.choice_minimum_spin.valueChanged,
            self.choice_maximum_spin.valueChanged,
            self.duplicate_choices_checkbox.toggled,
            self.randomize_options_checkbox.toggled,
            self.submission_mode_combo.currentIndexChanged,
            self.show_footer_checkbox.toggled,
            self.questionnaire_editor.changed,
            self.raw_keys_edit.textChanged,
            self.raw_timeout_checkbox.toggled,
            self.raw_timeout_spin.valueChanged,
            self.duration_spin.valueChanged,
        ):
            widget_signal.connect(self._store)
        self.step_kind_combo.currentIndexChanged.connect(self._refresh_kind_page)
        self.layout_mode_combo.currentIndexChanged.connect(self._refresh_layout_fields)
        self.setEnabled(False)

    def _add_type_page(self, kind: str, page: QWidget) -> None:
        self._type_pages[kind] = page
        self.type_stack.addWidget(page)

    def set_step(self, step: TaskStepDraft | None) -> None:
        self._step = copy.deepcopy(step) if step is not None else None
        self._syncing = True
        try:
            self.setEnabled(step is not None)
            if step is None:
                self.step_id_edit.clear()
                self.title_edit.clear()
                self.prompt_edit.clear()
                self.option_table.set_options([])
                self.questionnaire_editor.set_questions([])
                return
            self.step_id_edit.setText(step.step_id)
            self.step_kind_combo.setCurrentIndex(self.step_kind_combo.findData(step.kind))
            self.title_edit.setText(step.title)
            self.font_family_combo.setCurrentIndex(
                self.font_family_combo.findData(step.font_family)
            )
            self.prompt_edit.setPlainText(step.prompt)
            prompt_exact = (
                step.prompt_height is not None
                or bool(step.prompt_x or step.prompt_y)
                or step.prompt_unit != "degrees"
            )
            self.prompt_geometry_checkbox.setChecked(prompt_exact)
            self.prompt_unit_combo.setCurrentIndex(
                self.prompt_unit_combo.findData(step.prompt_unit)
            )
            self.prompt_x_spin.setValue(step.prompt_x)
            self.prompt_y_spin.setValue(step.prompt_y)
            self.prompt_height_spin.setValue(step.prompt_height or 0.0)
            self.maximum_attempts_spin.setValue(step.maximum_attempts)
            self.retry_invalid_checkbox.setChecked(step.retry_on_invalid)
            self.retry_incorrect_checkbox.setChecked(step.retry_on_incorrect)
            self.continue_key_edit.setText(step.continue_key or "")
            self.advance_keys_edit.setText(format_keys(step.advance_keys))
            self.timeout_checkbox.setChecked(step.timeout_seconds is not None)
            self.timeout_spin.setValue(step.timeout_seconds or 1.0)
            self.auto_advance_checkbox.setChecked(
                step.duration_seconds is not None and step.kind in {"instruction", "study"}
            )
            self.auto_advance_spin.setValue(step.duration_seconds or 1.0)
            self.layout_mode_combo.setCurrentIndex(
                self.layout_mode_combo.findData(step.layout_mode)
            )
            self.columns_spin.setValue(step.columns or 0)
            self.option_table.set_options(step.options)
            self.repeat_count_spin.setValue(step.repeat_count)
            self.one_choice_checkbox.setChecked(step.complete_after_one_valid_choice)
            self.choice_minimum_spin.setValue(step.minimum_selections)
            self.choice_maximum_spin.setValue(step.maximum_selections)
            self.duplicate_choices_checkbox.setChecked(step.allow_duplicate_choices_across_repeats)
            self.randomize_options_checkbox.setChecked(
                step.randomize_options or step.randomize_positions
            )
            self.submission_mode_combo.setCurrentIndex(
                self.submission_mode_combo.findData(step.submission_mode)
            )
            self.show_footer_checkbox.setChecked(step.show_footer)
            self.questionnaire_editor.set_questions(step.questions)
            self.questionnaire_editor.set_page_designs(step.screen_designs)
            self.raw_keys_edit.setText(format_keys(step.advance_keys))
            self.raw_timeout_checkbox.setChecked(step.timeout_seconds is not None)
            self.raw_timeout_spin.setValue(step.timeout_seconds or 1.0)
            self.duration_spin.setValue(step.duration_seconds or 1.0)
        finally:
            self._syncing = False
        self._refresh_kind_page()
        self._refresh_layout_fields()
        self._refresh_prompt_geometry()
        self.editor_tabs.setCurrentIndex(
            0 if step.kind in {"study", "choice_grid", "questionnaire"}
            or (step.kind == "instruction" and step.options) else 1
        )

    def apply_design(self, result: TaskStepDraft) -> None:
        """Appearance-only edits keep the active question, option widgets and selection."""
        if self._step is not None and replace(
            result, screen_designs=self._step.screen_designs,
        ) == self._step:
            self._step.screen_designs = copy.deepcopy(result.screen_designs)
            self.questionnaire_editor.set_page_designs(self._step.screen_designs)
        else:
            self.set_step(result)
        self.changed.emit(result)

    def step(self) -> TaskStepDraft | None:
        self._store(emit_changed=False)
        return copy.deepcopy(self._step)

    def _store(self, *_args: object, emit_changed: bool = True) -> None:
        if self._syncing or self._step is None:
            return
        step = self._step
        kind = str(self.step_kind_combo.currentData())
        previous_kind = step.kind
        step.step_id = self.step_id_edit.text().strip()
        step.kind = kind  # type: ignore[assignment]
        if kind != previous_kind:
            step.screen_designs = {}
            step.require_response = kind in {
                "choice_grid",
                "questionnaire",
                "raw_key",
            }
            step.continue_key = "space" if kind in {"instruction", "study"} else None
        step.title = self.title_edit.text()
        step.font_family = str(self.font_family_combo.currentData())
        step.prompt = self.prompt_edit.toPlainText()
        if self.prompt_geometry_checkbox.isChecked():
            step.prompt_x = self.prompt_x_spin.value()
            step.prompt_y = self.prompt_y_spin.value()
            step.prompt_unit = str(self.prompt_unit_combo.currentData())
            step.prompt_height = self.prompt_height_spin.value() or None
        else:
            step.prompt_x = 0.0
            step.prompt_y = 0.0
            step.prompt_height = None
        step.maximum_attempts = self.maximum_attempts_spin.value()
        step.retry_on_invalid = self.retry_invalid_checkbox.isChecked()
        step.retry_on_incorrect = self.retry_incorrect_checkbox.isChecked()
        if kind == "raw_key":
            step.advance_keys = split_keys(self.raw_keys_edit.text())
            step.timeout_seconds = (
                self.raw_timeout_spin.value() if self.raw_timeout_checkbox.isChecked() else None
            )
        else:
            continue_keys = split_keys(self.continue_key_edit.text())
            step.continue_key = continue_keys[0] if continue_keys else None
            step.advance_keys = split_keys(self.advance_keys_edit.text())
            step.timeout_seconds = (
                self.timeout_spin.value() if self.timeout_checkbox.isChecked() else None
            )
        step.layout_mode = str(self.layout_mode_combo.currentData())
        columns = self.columns_spin.value()
        step.columns = columns or None
        try:
            step.options = self.option_table.options()
        except ValueError as error:
            step.validation_error = str(error)
        else:
            step.validation_error = ""
        step.repeat_count = self.repeat_count_spin.value()
        step.complete_after_one_valid_choice = self.one_choice_checkbox.isChecked()
        step.minimum_selections = self.choice_minimum_spin.value()
        step.maximum_selections = self.choice_maximum_spin.value()
        step.allow_duplicate_choices_across_repeats = self.duplicate_choices_checkbox.isChecked()
        shuffle_positions = step.layout_mode == "exact" and not step.randomize_options
        randomize = self.randomize_options_checkbox.isChecked()
        step.randomize_positions = randomize and shuffle_positions
        step.randomize_options = randomize and not shuffle_positions
        step.submission_mode = str(self.submission_mode_combo.currentData())
        step.show_footer = self.show_footer_checkbox.isChecked()
        step.questions = self.questionnaire_editor.questions()
        if kind == "questionnaire":
            step.screen_designs = {
                q.question_id: q.page_design for q in step.questions if q.page_design is not None
            }
        for question in step.questions:
            question.page_design = None
        if kind == "timed_feedback":
            step.duration_seconds = self.duration_spin.value()
        elif kind in {"instruction", "study"} and self.auto_advance_checkbox.isChecked():
            step.duration_seconds = self.auto_advance_spin.value()
        elif kind in {"instruction", "study"}:
            step.duration_seconds = None
        self._refresh_kind_page()
        self._refresh_layout_fields()
        if emit_changed:
            self.changed.emit(copy.deepcopy(step))

    def _refresh_kind_page(self, *_args: object) -> None:
        kind = str(self.step_kind_combo.currentData())
        page = self._type_pages.get(kind)
        if page is not None:
            self.type_stack.setCurrentWidget(page)
        self.editor_tabs.setTabVisible(3, kind == "choice_grid")
        timed_advance = kind in {"instruction", "study"}
        self.advance_group.setVisible(timed_advance)
        self.retry_incorrect_checkbox.setVisible(kind in {"choice_grid", "questionnaire"})
        has_submission = kind in {"choice_grid", "questionnaire"}
        self.submission_mode_combo.setVisible(has_submission)
        if self.submission_mode_label is not None:
            self.submission_mode_label.setVisible(has_submission)

    def _refresh_layout_fields(self, *_args: object) -> None:
        responsive = self.layout_mode_combo.currentData() == "responsive_grid"
        self.columns_spin.setEnabled(responsive)

    def _refresh_prompt_geometry(self, *_args: object) -> None:
        enabled = self.prompt_geometry_checkbox.isChecked()
        self.prompt_unit_combo.setEnabled(enabled)
        self.prompt_geometry_row.setEnabled(enabled)

    @staticmethod
    def _geometry_spin(
        object_name: str,
        *,
        minimum: float = -1_000_000.0,
    ) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setObjectName(object_name)
        spin.setRange(minimum, 1_000_000.0)
        spin.setDecimals(6)
        spin.setSingleStep(0.25)
        spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        spin.setMinimumWidth(0)
        spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        return spin
