"""Questionnaire fields shared by the simple question dialog and advanced step editor."""

from __future__ import annotations

import copy
import csv
import io
from typing import cast
from uuid import uuid4

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.participant_design import ScreenDesign
from fpvs_studio.gui.components import (
    mark_destructive_action,
    mark_secondary_action,
)
from fpvs_studio.gui.condition_task_drafts import (
    QuestionKind,
    TaskOptionDraft,
    TaskQuestionDraft,
    default_question_draft,
    unique_id,
)

_QUESTION_LABELS: tuple[tuple[str, QuestionKind], ...] = (
    ("Single Choice", "single_choice"),
    ("Multiple Choice", "multiple_choice"),
    ("Short Text", "short_text"),
    ("Long Text", "long_text"),
    ("Numeric", "numeric"),
    ("Rating Scale", "rating"),
)


def task_field_row(*fields: tuple[str, QWidget]) -> QWidget:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    for label, widget in fields:
        layout.addWidget(QLabel(label, row))
        layout.addWidget(widget, 1)
    return row


def _option_lines(options: list[TaskOptionDraft]) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter="|", lineterminator="\n")
    for option in options:
        correctness = (
            "correct" if option.correct is True else "incorrect" if option.correct is False else ""
        )
        score = "" if option.score is None else repr(option.score)
        writer.writerow(
            (
                option.option_id,
                option.label,
                "selectable" if option.selectable else "display-only",
                correctness,
                score,
                option.image_path or "",
            )
        )
    return output.getvalue().removesuffix("\n")


def _parse_option_lines(value: str) -> list[TaskOptionDraft]:
    options: list[TaskOptionDraft] = []
    existing: set[str] = set()
    reader = csv.reader(io.StringIO(value, newline=""), delimiter="|")
    for index, raw_parts in enumerate(reader, start=1):
        if not raw_parts or not any(part.strip() for part in raw_parts):
            continue
        parts = list(raw_parts)
        if len(parts) == 1:
            label = parts[0].strip()
            identifier = unique_id(label or f"option-{index}", existing)
            parts = [identifier, label]
        identifier = parts[0].strip()
        label = parts[1] if len(parts) > 1 else identifier
        selectable = len(parts) < 3 or parts[2].strip().lower() not in {
            "display-only",
            "false",
            "no",
            "0",
        }
        correct: bool | None = None
        if len(parts) > 3:
            correctness = parts[3].strip().lower()
            if correctness in {"correct", "true", "yes", "1"}:
                correct = True
            elif correctness in {"incorrect", "false", "no", "0"}:
                correct = False
        score = None
        if len(parts) > 4 and parts[4].strip():
            try:
                score = float(parts[4].strip())
            except ValueError as exc:
                raise ValueError(
                    f"Question option line {index} has an invalid score: '{parts[4].strip()}'."
                ) from exc
        image_path = parts[5].strip() if len(parts) > 5 and parts[5].strip() else None
        options.append(
            TaskOptionDraft(
                option_id=identifier,
                label=label,
                selectable=selectable,
                correct=correct,
                score=score,
                image_path=image_path,
            )
        )
        existing.add(identifier)
    return options


class NaturalQuestionOptions(QWidget):
    """Answer rows that retain stable metadata without exposing option syntax."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._syncing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.table = QTableWidget(0, 3, self)
        self.table.setObjectName("simple_question_answer_rows")
        self.table.setHorizontalHeaderLabels(["Answer", "Correct", "Score"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setMinimumHeight(110)
        self.table.setMaximumHeight(150)
        self.table.setColumnWidth(0, 250)
        self.table.setColumnWidth(1, 72)
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        self.add_button = QPushButton("Add answer", self)
        self.remove_button = QPushButton("Remove answer", self)
        self.scoring_checkbox = QCheckBox("Score answers", self)
        self.scoring_checkbox.setToolTip(
            "Optional correctness and scores. Unchecked questions record answers without scoring.",
        )
        mark_secondary_action(self.add_button)
        mark_destructive_action(self.remove_button)
        actions.addWidget(self.add_button)
        actions.addWidget(self.remove_button)
        actions.addStretch(1)
        actions.addWidget(self.scoring_checkbox)
        layout.addLayout(actions)
        self.add_button.clicked.connect(self._add)
        self.remove_button.clicked.connect(self._remove)
        self.table.itemChanged.connect(self._changed)
        self.scoring_checkbox.toggled.connect(self._changed)
        self._changed()

    def _changed(self, *_args: object) -> None:
        scored = self.scoring_checkbox.isChecked()
        self.table.setColumnHidden(1, not scored)
        self.table.setColumnHidden(2, not scored)
        if not self._syncing:
            self._syncing = True
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item is not None:
                    item.setToolTip(item.text())
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, item.text())
            self._syncing = False
            self.changed.emit()

    def set_options(self, options: list[TaskOptionDraft]) -> None:
        self._syncing = True
        self.table.setRowCount(len(options))
        self.scoring_checkbox.setChecked(
            any(option.correct is not None or option.score is not None for option in options),
        )
        for row, option in enumerate(options):
            self._set_option_row(row, option)
        self._syncing = False
        self._changed()

    def _set_option_row(self, row: int, option: TaskOptionDraft) -> None:
        text = QTableWidgetItem(option.label)
        text.setData(Qt.ItemDataRole.UserRole, copy.deepcopy(option))
        text.setToolTip(option.label)
        correct = QTableWidgetItem()
        correct.setFlags(
            correct.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsUserTristate,
        )
        correct.setCheckState(
            Qt.CheckState.PartiallyChecked if option.correct is None
            else Qt.CheckState.Checked if option.correct else Qt.CheckState.Unchecked,
        )
        self.table.setItem(row, 0, text)
        self.table.setItem(row, 1, correct)
        self.table.setItem(row, 2, QTableWidgetItem(
            "" if option.score is None else f"{option.score:g}",
        ))

    def options(self) -> list[TaskOptionDraft]:
        options = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            assert item is not None
            option = copy.deepcopy(cast(TaskOptionDraft, item.data(Qt.ItemDataRole.UserRole)))
            option.label = item.text()
            if self.scoring_checkbox.isChecked():
                correct = self.table.item(row, 1)
                score_item = self.table.item(row, 2)
                assert correct is not None and score_item is not None
                state = correct.checkState()
                option.correct = (None if state == Qt.CheckState.PartiallyChecked
                                  else state == Qt.CheckState.Checked)
                score = score_item.text().strip()
                try:
                    option.score = float(score) if score else None
                except ValueError as error:
                    raise ValueError("Enter a numeric score or leave it blank.") from error
            else:
                option.correct = None
                option.score = None
            options.append(option)
        return options

    def _add(self) -> None:
        row = self.table.rowCount()
        self._syncing = True
        self.table.insertRow(row)
        self._set_option_row(row, TaskOptionDraft(
            option_id=f"answer-{uuid4().hex[:10]}", label="Answer",
        ))
        self._syncing = False
        self._changed()
        self.table.setCurrentCell(row, 0)
        item = self.table.item(row, 0)
        assert item is not None
        self.table.editItem(item)

    def _remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            self.changed.emit()


class QuestionnaireEditor(QWidget):
    """Ordered questionnaire item editor covering all neutral response types."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None, *, simple: bool = False) -> None:
        super().__init__(parent)
        self._simple = simple
        self.setObjectName("condition_task_questionnaire_editor")
        self._questions: list[TaskQuestionDraft] = []
        self._syncing = False

        self.question_list = QListWidget(self)
        self.question_list.setObjectName("condition_task_question_list")
        self.question_list.setFixedHeight(56)
        self.question_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.question_list.currentRowChanged.connect(self._load_selected)

        self.add_kind_combo = QComboBox(self)
        self.add_kind_combo.setObjectName("condition_task_add_question_kind_combo")
        if simple:
            self.add_kind_combo.addItem("Yes / No", "yes_no")
        for label, kind in _QUESTION_LABELS:
            self.add_kind_combo.addItem(label, kind)
        self.add_kind_combo.setMinimumContentsLength(12)
        self.add_kind_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.add_button = QPushButton("Add Question", self)
        self.add_button.setObjectName("condition_task_add_question_button")
        self.add_button.clicked.connect(self._add_question)
        mark_secondary_action(self.add_button)
        self.up_button = QPushButton("Up", self)
        self.up_button.setObjectName("condition_task_question_up_button")
        self.up_button.clicked.connect(lambda: self._move_question(-1))
        mark_secondary_action(self.up_button)
        self.down_button = QPushButton("Down", self)
        self.down_button.setObjectName("condition_task_question_down_button")
        self.down_button.clicked.connect(lambda: self._move_question(1))
        mark_secondary_action(self.down_button)
        self.remove_button = QPushButton("Remove", self)
        self.remove_button.setObjectName("condition_task_remove_question_button")
        self.remove_button.clicked.connect(self._remove_question)
        mark_destructive_action(self.remove_button)

        list_actions = QGridLayout()
        list_actions.setContentsMargins(0, 0, 0, 0)
        list_actions.setSpacing(6)
        if simple:
            list_actions.addWidget(self.add_kind_combo, 0, 0, 1, 3)
            list_actions.addWidget(self.add_button, 1, 0, 1, 3)
        else:
            list_actions.addWidget(self.add_kind_combo, 0, 0, 1, 2)
            list_actions.addWidget(self.add_button, 0, 2)
        action_row = 2 if simple else 1
        list_actions.addWidget(self.up_button, action_row, 0)
        list_actions.addWidget(self.down_button, action_row, 1)
        list_actions.addWidget(self.remove_button, action_row, 2)

        list_column = QWidget(self)
        list_layout = QVBoxLayout(list_column)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.setSpacing(6)
        list_layout.addWidget(self.question_list)
        list_layout.addLayout(list_actions)

        self.question_id_edit = QLineEdit(self)
        self.question_id_edit.setObjectName("condition_task_question_id_edit")
        self.question_kind_combo = QComboBox(self)
        self.question_kind_combo.setObjectName("condition_task_question_kind_combo")
        for label, kind in _QUESTION_LABELS:
            self.question_kind_combo.addItem(label, kind)
        self.question_prompt_edit = QTextEdit(self)
        self.question_prompt_edit.setObjectName("condition_task_question_prompt_edit")
        self.question_prompt_edit.setFixedHeight(64)
        self.required_checkbox = QCheckBox("Response required", self)
        self.required_checkbox.setObjectName("condition_task_question_required_checkbox")
        self.options_edit = QTextEdit(self)
        self.options_edit.setObjectName("condition_task_question_options_edit")
        self.options_edit.setFixedHeight(72)
        self.options_edit.setPlaceholderText(
            "id | label | selectable/display-only | correct | optional score | "
            "optional project image path"
        )
        self.natural_options = NaturalQuestionOptions(self) if simple else None
        self.randomize_question_options_checkbox = QCheckBox(
            "Randomize option order for this question",
            self,
        )
        self.randomize_question_options_checkbox.setObjectName(
            "condition_task_question_randomize_options_checkbox"
        )
        self.minimum_selections_spin = QSpinBox(self)
        self.minimum_selections_spin.setObjectName(
            "condition_task_question_minimum_selections_spin"
        )
        self.minimum_selections_spin.setRange(-1, 1000)
        self.minimum_selections_spin.setSpecialValueText("Default")
        self.maximum_selections_spin = QSpinBox(self)
        self.maximum_selections_spin.setObjectName(
            "condition_task_question_maximum_selections_spin"
        )
        self.maximum_selections_spin.setRange(0, 1000)
        self.maximum_selections_spin.setSpecialValueText("Default")
        self.minimum_value_spin = self._number_spin("condition_task_question_minimum_value_spin")
        self.maximum_value_spin = self._number_spin("condition_task_question_maximum_value_spin")
        self.step_value_spin = self._number_spin(
            "condition_task_question_step_value_spin",
            minimum=0.0,
        )
        self.step_value_spin.setSpecialValueText("Any / default")
        self.step_value_spin.setToolTip(
            "Any increment for numeric answers; a one-unit default for rating scales.",
        )
        self.minimum_label_edit = QLineEdit(self)
        self.minimum_label_edit.setObjectName("condition_task_question_minimum_label_edit")
        self.maximum_label_edit = QLineEdit(self)
        self.maximum_label_edit.setObjectName("condition_task_question_maximum_label_edit")
        self.maximum_text_length_spin = QSpinBox(self)
        self.maximum_text_length_spin.setObjectName(
            "condition_task_question_maximum_text_length_spin"
        )
        self.maximum_text_length_spin.setRange(1, 16_384)
        self.branch_operator_combo = QComboBox(self)
        self.branch_operator_combo.setObjectName("condition_task_question_branch_operator_combo")
        for label, operator in (
            ("Equals", "equals"),
            ("Does not equal", "not_equals"),
            ("Contains", "contains"),
            ("Greater than", "greater_than"),
            ("Less than", "less_than"),
            ("Was answered", "answered"),
        ):
            self.branch_operator_combo.addItem(label, operator)
        self.branch_match_edit = QLineEdit(self)
        self.branch_match_edit.setObjectName("condition_task_question_branch_match_edit")
        self.branch_match_edit.setPlaceholderText("optional option ID or exact value")
        self.branch_target_edit = QLineEdit(self)
        self.branch_target_edit.setObjectName("condition_task_question_branch_target_edit")
        self.branch_target_edit.setPlaceholderText("optional target step ID")

        self.question_tabs = QTabWidget(self)
        self.question_tabs.setObjectName("condition_task_question_tabs")
        question_page = QWidget(self.question_tabs)
        answers_page = QWidget(self.question_tabs)
        rules_page = QWidget(self.question_tabs)
        self.question_form = QFormLayout(question_page)
        answers_form = QFormLayout(answers_page)
        rules_form = QFormLayout(rules_page)
        for form in (self.question_form, answers_form, rules_form):
            form.setContentsMargins(8, 8, 8, 8)
            form.setHorizontalSpacing(10)
            form.setVerticalSpacing(6)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
            form.setFormAlignment(Qt.AlignmentFlag.AlignTop)
        self.question_form.addRow("Response type", self.question_kind_combo)
        self.question_form.addRow("Prompt", self.question_prompt_edit)
        self.question_form.addRow("", self.required_checkbox)
        self.options_label = QLabel("Options", self)
        if self.natural_options is not None:
            answers_form.addRow(self.options_label, self.natural_options)
        else:
            answers_form.addRow(self.options_label, self.options_edit)
        if simple:
            self.options_edit.hide()
        self.options_edit.setToolTip(
            "One option per line: ID | label | selectable or display-only | correct | "
            "optional score | optional project image path"
        )
        answers_form.addRow(self.randomize_question_options_checkbox)
        self.selection_range_row = task_field_row(
            ("Minimum", self.minimum_selections_spin),
            ("Maximum", self.maximum_selections_spin),
        )
        self.selection_range_label = QLabel("Selections", self)
        answers_form.addRow(self.selection_range_label, self.selection_range_row)
        self.value_range_row = task_field_row(
            ("Min", self.minimum_value_spin),
            ("Max", self.maximum_value_spin),
            ("Step", self.step_value_spin),
        )
        self.value_range_label = QLabel("Value range", self)
        answers_form.addRow(self.value_range_label, self.value_range_row)
        self.scale_labels_row = task_field_row(
            ("Minimum", self.minimum_label_edit),
            ("Maximum", self.maximum_label_edit),
        )
        self.scale_labels_label = QLabel("Scale labels", self)
        answers_form.addRow(self.scale_labels_label, self.scale_labels_row)
        self.text_limit_label = QLabel("Maximum characters", self)
        answers_form.addRow(self.text_limit_label, self.maximum_text_length_spin)
        rules_form.addRow("Question ID", self.question_id_edit)
        rules_form.addRow("If answer", self.branch_operator_combo)
        rules_form.addRow("Matches value", self.branch_match_edit)
        rules_form.addRow("Go to step ID", self.branch_target_edit)
        self.branch_target_edit.setToolTip(
            "Leave empty to continue in the usual order. "
            "Enter a step ID to route a matching answer."
        )
        self.question_tabs.addTab(question_page, "Question")
        self.question_tabs.addTab(answers_page, "Answers")
        self.question_tabs.addTab(rules_page, "Rules")
        self.question_tabs.setTabVisible(2, not simple)
        for spin in (
            self.minimum_selections_spin,
            self.maximum_selections_spin,
            self.minimum_value_spin,
            self.maximum_value_spin,
            self.step_value_spin,
        ):
            spin.setMinimumWidth(0)
            spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        content = QHBoxLayout(self) if simple else QVBoxLayout(self)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(8)
        if simple:
            list_column.setFixedWidth(230)
            self.question_list.setMinimumHeight(140)
            self.question_list.setMaximumHeight(16_777_215)
        content.addWidget(list_column)
        content.addWidget(self.question_tabs, 1)

        for widget_signal in (
            self.question_id_edit.textChanged,
            self.question_kind_combo.currentIndexChanged,
            self.question_prompt_edit.textChanged,
            self.required_checkbox.toggled,
            self.options_edit.textChanged,
            self.randomize_question_options_checkbox.toggled,
            self.minimum_selections_spin.valueChanged,
            self.maximum_selections_spin.valueChanged,
            self.minimum_value_spin.valueChanged,
            self.maximum_value_spin.valueChanged,
            self.step_value_spin.valueChanged,
            self.minimum_label_edit.textChanged,
            self.maximum_label_edit.textChanged,
            self.maximum_text_length_spin.valueChanged,
            self.branch_operator_combo.currentIndexChanged,
            self.branch_match_edit.textChanged,
            self.branch_target_edit.textChanged,
        ):
            widget_signal.connect(self._store_selected)
        self.question_kind_combo.currentIndexChanged.connect(self._refresh_type_fields)
        if self.natural_options is not None:
            self.natural_options.changed.connect(self._store_selected)
        self._refresh_type_fields()
        self._set_editor_enabled(False)

    @staticmethod
    def _number_spin(object_name: str, *, minimum: float = -1_000_000.0) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setObjectName(object_name)
        spin.setRange(minimum, 1_000_000.0)
        spin.setDecimals(6)
        spin.setSingleStep(1.0)
        return spin

    def set_questions(self, questions: list[TaskQuestionDraft]) -> None:
        self._questions = copy.deepcopy(questions)
        self._refresh_list(select_row=0 if self._questions else -1)

    def set_page_designs(self, designs: dict[str, ScreenDesign]) -> None:
        for question in self._questions:
            question.page_design = designs.get(question.question_id)

    def questions(self) -> list[TaskQuestionDraft]:
        self._store_selected(emit_changed=False)
        return copy.deepcopy(self._questions)

    def _add_question(self) -> None:
        kind = str(self.add_kind_combo.currentData())
        existing = {question.question_id for question in self._questions}
        question_id = unique_id("question", existing)
        if kind == "yes_no":
            from fpvs_studio.core.post_questions import make_yes_no_question

            model = make_yes_no_question("Question", question_id=question_id)
            question = TaskQuestionDraft(
                question_id=model.question_id, prompt="", kind="single_choice",
                options=[TaskOptionDraft(option_id=option.option_id, label=option.label)
                         for option in model.options],
            )
        else:
            question = default_question_draft(
                question_id=question_id,
                kind=kind,  # type: ignore[arg-type]
            )
        self._questions.append(question)
        self._refresh_list(select_row=len(self._questions) - 1)
        self.changed.emit()

    def _remove_question(self) -> None:
        row = self.question_list.currentRow()
        if row < 0:
            return
        self._questions.pop(row)
        self._refresh_list(select_row=min(row, len(self._questions) - 1))
        self.changed.emit()

    def _move_question(self, offset: int) -> None:
        row = self.question_list.currentRow()
        target = row + offset
        if row < 0 or target < 0 or target >= len(self._questions):
            return
        self._store_selected()
        self._questions[row], self._questions[target] = (
            self._questions[target],
            self._questions[row],
        )
        self._refresh_list(select_row=target)
        self.changed.emit()

    def _refresh_list(self, *, select_row: int) -> None:
        self._syncing = True
        try:
            self.question_list.clear()
            for index, question in enumerate(self._questions):
                label = next(label for label, kind in _QUESTION_LABELS if kind == question.kind)
                prompt = question.prompt or (
                    "New question" if self._simple else question.question_id
                )
                display_prompt = f"{index + 1}. {prompt}" if self._simple else prompt
                item = QListWidgetItem(f"{display_prompt}\n{label}")
                item.setData(Qt.ItemDataRole.UserRole, question.question_id)
                item.setToolTip(f"{prompt}\n{label}")
                self.question_list.addItem(item)
            self.question_list.setCurrentRow(select_row)
        finally:
            self._syncing = False
        self._load_selected(select_row)

    def _load_selected(self, row: int) -> None:
        if self._syncing:
            return
        question = self._questions[row] if 0 <= row < len(self._questions) else None
        self._syncing = True
        try:
            self._set_editor_enabled(question is not None)
            if question is None:
                self.question_id_edit.clear()
                self.question_prompt_edit.clear()
                self.options_edit.clear()
                if self.natural_options is not None:
                    self.natural_options.set_options([])
                return
            self.question_id_edit.setText(question.question_id)
            self.question_kind_combo.setCurrentIndex(
                self.question_kind_combo.findData(question.kind)
            )
            self.question_prompt_edit.setPlainText(question.prompt)
            self.required_checkbox.setChecked(question.required)
            self.options_edit.setPlainText(_option_lines(question.options))
            if self.natural_options is not None:
                self.natural_options.set_options(question.options)
            self.randomize_question_options_checkbox.setChecked(question.randomize_options)
            self.minimum_selections_spin.setValue(
                question.minimum_selections if question.minimum_selections is not None else -1
            )
            self.maximum_selections_spin.setValue(
                question.maximum_selections if question.maximum_selections is not None else 0
            )
            self.minimum_value_spin.setValue(question.minimum_value)
            self.maximum_value_spin.setValue(question.maximum_value)
            self.step_value_spin.setValue(question.step_value)
            self.minimum_label_edit.setText(question.minimum_label)
            self.maximum_label_edit.setText(question.maximum_label)
            self.maximum_text_length_spin.setValue(question.maximum_text_length)
            self.branch_operator_combo.setCurrentIndex(
                self.branch_operator_combo.findData(question.branch_operator)
            )
            self.branch_match_edit.setText(question.branch_match_value)
            self.branch_target_edit.setText(question.branch_target_step_id)
        finally:
            self._syncing = False
        self._refresh_type_fields()

    def _store_selected(
        self,
        *_args: object,
        emit_changed: bool = True,
    ) -> None:
        if self._syncing:
            return
        row = self.question_list.currentRow()
        if row < 0 or row >= len(self._questions):
            return
        question = self._questions[row]
        kind = str(self.question_kind_combo.currentData())
        question.question_id = self.question_id_edit.text().strip()
        question.kind = kind  # type: ignore[assignment]
        question.prompt = self.question_prompt_edit.toPlainText()
        question.required = self.required_checkbox.isChecked()
        try:
            question.options = (self.natural_options.options() if self.natural_options is not None
                                else _parse_option_lines(self.options_edit.toPlainText()))
        except ValueError as error:
            question.validation_error = str(error)
        else:
            question.validation_error = ""
        question.randomize_options = self.randomize_question_options_checkbox.isChecked()
        minimum_selections = self.minimum_selections_spin.value()
        maximum_selections = self.maximum_selections_spin.value()
        question.minimum_selections = None if minimum_selections < 0 else minimum_selections
        question.maximum_selections = None if maximum_selections == 0 else maximum_selections
        question.minimum_value = self.minimum_value_spin.value()
        question.maximum_value = self.maximum_value_spin.value()
        question.step_value = self.step_value_spin.value()
        question.minimum_label = self.minimum_label_edit.text()
        question.maximum_label = self.maximum_label_edit.text()
        question.maximum_text_length = self.maximum_text_length_spin.value()
        question.branch_operator = str(self.branch_operator_combo.currentData())
        question.branch_match_value = self.branch_match_edit.text().strip()
        question.branch_target_step_id = self.branch_target_edit.text().strip()
        item = self.question_list.item(row)
        label = next(label for label, item_kind in _QUESTION_LABELS if item_kind == kind)
        prompt = question.prompt or ("New question" if self._simple else question.question_id)
        display_prompt = f"{row + 1}. {prompt}" if self._simple else prompt
        item.setText(f"{display_prompt}\n{label}")
        item.setToolTip(f"{prompt}\n{label}")
        self._refresh_type_fields()
        if emit_changed:
            self.changed.emit()

    def _refresh_type_fields(self, *_args: object) -> None:
        kind = str(self.question_kind_combo.currentData())
        choice = kind in {"single_choice", "multiple_choice"}
        multiple = kind == "multiple_choice"
        numeric = kind in {"numeric", "rating"}
        rating = kind == "rating"
        text = kind in {"short_text", "long_text"}
        self.options_label.setVisible(choice)
        self.options_edit.setVisible(choice and not self._simple)
        if self.natural_options is not None:
            self.natural_options.setVisible(choice)
        self.randomize_question_options_checkbox.setVisible(choice)
        self.selection_range_label.setVisible(multiple)
        self.selection_range_row.setVisible(multiple)
        self.value_range_label.setVisible(numeric)
        self.value_range_row.setVisible(numeric)
        self.scale_labels_label.setVisible(rating)
        self.scale_labels_row.setVisible(rating)
        self.text_limit_label.setVisible(text)
        self.maximum_text_length_spin.setVisible(text)

    def _set_editor_enabled(self, enabled: bool) -> None:
        self.question_tabs.setEnabled(enabled)
        self.remove_button.setEnabled(enabled)
        row = self.question_list.currentRow()
        self.up_button.setEnabled(enabled and row > 0)
        self.down_button.setEnabled(enabled and row < len(self._questions) - 1)
        for widget in (
            self.question_id_edit,
            self.question_kind_combo,
            self.question_prompt_edit,
            self.required_checkbox,
            self.options_edit,
            self.randomize_question_options_checkbox,
            self.minimum_selections_spin,
            self.maximum_selections_spin,
            self.minimum_value_spin,
            self.maximum_value_spin,
            self.step_value_spin,
            self.minimum_label_edit,
            self.maximum_label_edit,
            self.maximum_text_length_spin,
            self.branch_operator_combo,
            self.branch_match_edit,
            self.branch_target_edit,
        ):
            widget.setEnabled(enabled)
