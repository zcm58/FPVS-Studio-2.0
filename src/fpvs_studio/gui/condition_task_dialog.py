"""Stage condition task modules and arrange their pre- and post-condition phases."""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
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
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.backward_counting import (
    create_backward_counting_baseline_task,
    create_backward_counting_report_task,
    create_backward_counting_start_task,
)
from fpvs_studio.core.task_models import (
    BackwardCountingRole,
    TaskBinding,
    TaskModule,
    TaskOccurrence,
    TaskPhase,
)
from fpvs_studio.gui.components import (
    DialogHeader,
    apply_dialog_theme,
    mark_destructive_action,
    mark_error_text,
    mark_primary_action,
    mark_secondary_action,
)
from fpvs_studio.gui.condition_task_drafts import (
    ConditionTaskFlowDraft,
    PendingTaskAssetCopy,
    QuestionKind,
    TaskBranchRuleDraft,
    TaskModuleDraft,
    TaskOptionDraft,
    TaskQuestionDraft,
    TaskStepDraft,
    TaskStepKind,
    build_condition_task_models,
    condition_task_flow_from_document,
    module_from_draft,
    module_to_draft,
    new_task_step_draft,
    question_from_draft,
    step_to_draft,
    unique_id,
)
from fpvs_studio.gui.condition_task_fields import NaturalQuestionOptions, QuestionnaireEditor
from fpvs_studio.gui.condition_task_preview import TaskParticipantPreview
from fpvs_studio.gui.condition_task_step_editor import (
    TASK_STEP_CHOICES,
    TaskOptionTable,
    TaskStepEditor,
)
from fpvs_studio.gui.design_system import WORKSPACE_FOREGROUND
from fpvs_studio.gui.workspace_dialog import WorkspaceDialog
from fpvs_studio.gui.workspace_icons import workspace_icon
from fpvs_studio.support.error_explanations import describe_error

if TYPE_CHECKING:
    from fpvs_studio.gui.document import ProjectDocument

# Keep the original task-authoring import surface for existing callers.
__all__ = [
    "ConditionTaskDialog",
    "ConditionTaskFlowDraft",
    "NaturalQuestionOptions",
    "PendingTaskAssetCopy",
    "QuestionKind",
    "QuestionnaireEditor",
    "TaskBranchRuleDraft",
    "TaskModuleDraft",
    "TaskModuleEditor",
    "TaskOptionDraft",
    "TaskOptionTable",
    "TaskParticipantPreview",
    "TaskPhaseEditor",
    "TaskQuestionDraft",
    "TaskStepDraft",
    "TaskStepEditor",
    "TaskStepKind",
    "build_condition_task_models",
    "condition_task_flow_from_document",
]

_module_from_draft = module_from_draft
_module_to_draft = module_to_draft
_question_from_draft = question_from_draft
_step_to_draft = step_to_draft

_OCCURRENCE_LABELS = (
    ("Every condition occurrence", "every_entry"),
    ("First occurrence in the session", "first_occurrence"),
    ("Last occurrence in the session", "last_occurrence"),
    ("First entry of the whole session", "first_session_entry"),
    ("First sequence of this stimulus group", "first_stream_group_entry"),
    ("Last sequence of this stimulus group", "last_stream_group_entry"),
)
_COUNTING_LIBRARY = (
    ("Counting baseline", "baseline", create_backward_counting_baseline_task),
    ("Counting load start", "load_start", create_backward_counting_start_task),
    ("Counting end report", "load_report", create_backward_counting_report_task),
)


class TaskModuleEditor(QWidget):
    """Edit one reusable module and its ordered sequence of participant steps."""

    changed = Signal(object)
    selection_changed = Signal(object)

    def __init__(
        self,
        project_root: Path,
        *,
        allow_replaces_start_gate: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("condition_task_module_editor")
        self._module: TaskModuleDraft | None = None
        self._syncing = False
        self._allow_replaces_start_gate = allow_replaces_start_gate

        self.module_id_edit = QLineEdit(self)
        self.module_id_edit.setObjectName("condition_task_module_id_edit")
        self.module_title_edit = QLineEdit(self)
        self.module_title_edit.setObjectName("condition_task_module_title_edit")
        self.occurrence_combo = QComboBox(self)
        self.occurrence_combo.setObjectName("condition_task_occurrence_combo")
        for label, occurrence in _OCCURRENCE_LABELS:
            self.occurrence_combo.addItem(label, occurrence)
        self.module_repeat_count_spin = QSpinBox(self)
        self.module_repeat_count_spin.setObjectName("condition_task_module_repeat_count_spin")
        self.module_repeat_count_spin.setRange(1, 1000)
        self.module_repeat_count_spin.setToolTip(
            "Repeat the complete ordered step group. For example, a choice followed by "
            "feedback repeated four times runs [choice, feedback] four times."
        )
        self.replaces_start_gate_checkbox = QCheckBox(
            "Replace the standard condition start screen",
            self,
        )
        self.replaces_start_gate_checkbox.setObjectName(
            "condition_task_replaces_start_gate_checkbox"
        )
        self.replaces_start_gate_checkbox.setToolTip(
            "Use when this pre-condition module already provides the participant's "
            "ready/reminder screen, avoiding a duplicate standard transition."
        )
        self.replaces_start_gate_checkbox.setVisible(allow_replaces_start_gate)
        module_form = QFormLayout()
        module_form.setContentsMargins(0, 0, 0, 0)
        module_form.setHorizontalSpacing(10)
        module_form.setVerticalSpacing(6)
        module_form.addRow("Reusable module ID", self.module_id_edit)
        module_form.addRow("Module name", self.module_title_edit)
        module_form.addRow("Run this module", self.occurrence_combo)
        module_form.addRow("Repeat module", self.module_repeat_count_spin)
        module_form.addRow(self.replaces_start_gate_checkbox)

        module_group = QWidget(self)
        module_group.setObjectName("condition_task_module_binding_group")
        module_group.setLayout(module_form)

        self.counting_group = QWidget(self)
        self.counting_group.setObjectName("condition_task_counting_group")
        counting_form = QFormLayout(self.counting_group)
        counting_form.setContentsMargins(0, 0, 0, 0)
        counting_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.counting_description = QLabel(self.counting_group)
        self.counting_description.setWordWrap(True)
        counting_form.addRow(self.counting_description)
        self.counting_link_edit = QLineEdit(self.counting_group)
        self.counting_link_edit.setObjectName("condition_task_counting_link")
        self.counting_link_edit.setToolTip(
            "Use the same counting link for a load start and its end report."
        )
        counting_form.addRow("Counting link", self.counting_link_edit)
        self.counting_step_spin = QDoubleSpinBox(self.counting_group)
        self.counting_step_spin.setObjectName("condition_task_counting_step")
        self.counting_step_spin.setDecimals(0)
        self.counting_step_spin.setRange(1, 2**53 - 1)
        counting_form.addRow("Subtract each time", self.counting_step_spin)
        self.counting_duration_spin = QDoubleSpinBox(self.counting_group)
        self.counting_duration_spin.setObjectName("condition_task_counting_duration")
        self.counting_duration_spin.setRange(0.001, 86_400.0)
        self.counting_duration_spin.setDecimals(3)
        self.counting_duration_spin.setSuffix(" s")
        counting_form.addRow("Baseline duration", self.counting_duration_spin)
        self.counting_duration_label = counting_form.labelForField(self.counting_duration_spin)
        self.counting_min_spin = QDoubleSpinBox(self.counting_group)
        self.counting_min_spin.setObjectName("condition_task_counting_min")
        self.counting_min_spin.setDecimals(0)
        self.counting_min_spin.setRange(1, 2**53 - 1)
        self.counting_max_spin = QDoubleSpinBox(self.counting_group)
        self.counting_max_spin.setObjectName("condition_task_counting_max")
        self.counting_max_spin.setDecimals(0)
        self.counting_max_spin.setRange(1, 2**53 - 1)
        counting_form.addRow("Lowest start number", self.counting_min_spin)
        counting_form.addRow("Highest start number", self.counting_max_spin)
        self.counting_settings_fields = (
            self.counting_step_spin, self.counting_min_spin, self.counting_max_spin,
        )
        self.counting_form = counting_form
        self.counting_group.hide()

        self.step_list = QListWidget(self)
        self.step_list.setObjectName("condition_task_module_step_list")
        self.step_list.setMinimumHeight(90)
        self.step_list.currentRowChanged.connect(self._load_selected_step)
        self.add_step_kind_combo = QComboBox(self)
        self.add_step_kind_combo.setObjectName("condition_task_add_step_kind_combo")
        for label, kind in TASK_STEP_CHOICES:
            self.add_step_kind_combo.addItem(label, kind)
        self.add_step_button = QPushButton("Add Step", self)
        self.add_step_button.setObjectName("condition_task_add_step_button")
        self.add_step_button.clicked.connect(self._add_step)
        mark_secondary_action(self.add_step_button)
        self.step_up_button = QPushButton("Up", self)
        self.step_up_button.setObjectName("condition_task_step_up_button")
        self.step_up_button.clicked.connect(lambda: self._move_step(-1))
        mark_secondary_action(self.step_up_button)
        self.step_down_button = QPushButton("Down", self)
        self.step_down_button.setObjectName("condition_task_step_down_button")
        self.step_down_button.clicked.connect(lambda: self._move_step(1))
        mark_secondary_action(self.step_down_button)
        self.duplicate_step_button = QPushButton("Duplicate", self)
        self.duplicate_step_button.setObjectName("condition_task_duplicate_step_button")
        self.duplicate_step_button.clicked.connect(self._duplicate_step)
        mark_secondary_action(self.duplicate_step_button)
        self.remove_step_button = QPushButton("Remove", self)
        self.remove_step_button.setObjectName("condition_task_remove_step_button")
        self.remove_step_button.clicked.connect(self._remove_step)
        mark_destructive_action(self.remove_step_button)
        step_actions = QGridLayout()
        step_actions.setContentsMargins(0, 0, 0, 0)
        step_actions.setSpacing(6)
        step_actions.addWidget(self.add_step_kind_combo, 0, 0, 1, 2)
        step_actions.addWidget(self.add_step_button, 0, 2)
        step_actions.addWidget(self.duplicate_step_button, 1, 0)
        step_actions.addWidget(self.step_up_button, 1, 1)
        step_actions.addWidget(self.step_down_button, 1, 2)
        step_actions.addWidget(self.remove_step_button, 1, 3)

        steps_group = QWidget(self)
        self.steps_group = steps_group
        steps_group.setObjectName("condition_task_module_steps_group")
        steps_layout = QVBoxLayout(steps_group)
        steps_layout.setContentsMargins(8, 8, 8, 8)
        steps_layout.setSpacing(6)
        steps_layout.addWidget(QLabel("Ordered steps", steps_group))
        steps_layout.addWidget(self.step_list)
        steps_layout.addLayout(step_actions)

        self.step_editor = TaskStepEditor(project_root, self)
        self.step_editor.changed.connect(self._store_selected_step)

        self.step_selector = QComboBox(self)
        self.step_selector.setObjectName("condition_task_step_selector")
        self.step_selector.setMinimumContentsLength(15)
        self.step_selector.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.step_selector.currentIndexChanged.connect(self.step_list.setCurrentRow)
        self.module_settings_button = QPushButton("Module settings", self)
        self.module_settings_button.setObjectName("condition_task_module_settings_button")
        self.module_settings_button.setCheckable(True)
        mark_secondary_action(self.module_settings_button)
        self.module_settings_button.toggled.connect(self._show_module_settings)
        navigation = QHBoxLayout()
        self.step_label = QLabel("Step", self)
        navigation.addWidget(self.step_label)
        navigation.addWidget(self.step_selector, 1)
        navigation.addWidget(self.module_settings_button)
        self.module_pages = QStackedWidget(self)
        self.module_pages.setObjectName("condition_task_module_pages")
        self.edit_step_page = self.step_editor
        self.settings_page = QWidget(self)
        settings_layout = QVBoxLayout(self.settings_page)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        settings_layout.setSpacing(8)
        settings_layout.addWidget(module_group)
        settings_layout.addWidget(self.counting_group)
        settings_layout.addWidget(steps_group, 1)
        self.module_pages.addWidget(self.edit_step_page)
        self.module_pages.addWidget(self.settings_page)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(navigation)
        layout.addWidget(self.module_pages, 1)

        for signal in (
            self.module_id_edit.textChanged,
            self.module_title_edit.textChanged,
            self.occurrence_combo.currentIndexChanged,
            self.module_repeat_count_spin.valueChanged,
            self.replaces_start_gate_checkbox.toggled,
            self.counting_link_edit.textChanged,
            self.counting_step_spin.valueChanged,
            self.counting_duration_spin.valueChanged,
            self.counting_min_spin.valueChanged,
            self.counting_max_spin.valueChanged,
        ):
            signal.connect(self._store_module_header)
        self.setEnabled(False)

    def _show_module_settings(self, checked: bool) -> None:
        if self._module is not None and self._module.backward_counting is not None:
            checked = True
        self.module_pages.setCurrentIndex(1 if checked else 0)
        self.module_settings_button.setText("Back to step" if checked else "Module settings")
        self.step_selector.setEnabled(not checked)

    def set_module(self, module: TaskModuleDraft | None) -> None:
        self._module = copy.deepcopy(module) if module is not None else None
        self._syncing = True
        try:
            self.setEnabled(module is not None)
            if module is None:
                self.module_id_edit.clear()
                self.module_title_edit.clear()
                self.step_list.clear()
                self.step_selector.clear()
                self.step_editor.set_step(None)
                return
            self.module_id_edit.setText(module.module_id)
            self.module_title_edit.setText(module.title)
            self.occurrence_combo.setCurrentIndex(self.occurrence_combo.findData(module.occurrence))
            self.module_repeat_count_spin.setValue(module.repeat_count)
            self.replaces_start_gate_checkbox.setChecked(
                module.replaces_condition_start_gate if self._allow_replaces_start_gate else False
            )
            counting = module.backward_counting
            self.counting_group.setVisible(counting is not None)
            self.steps_group.setVisible(counting is None)
            self.module_repeat_count_spin.setEnabled(counting is None)
            self.step_label.setVisible(counting is None)
            self.step_selector.setVisible(counting is None)
            self.module_settings_button.setVisible(counting is None)
            if counting is not None:
                baseline = counting.role == BackwardCountingRole.BASELINE
                report = counting.role == BackwardCountingRole.LOAD_REPORT
                self.counting_link_edit.setText(counting.link_id)
                self.counting_step_spin.setMaximum(max(2**53 - 1, counting.subtraction_step))
                self.counting_step_spin.setValue(counting.subtraction_step)
                self.counting_duration_spin.setMaximum(max(86_400.0, counting.duration_seconds))
                self.counting_duration_spin.setValue(counting.duration_seconds)
                self.counting_min_spin.setValue(counting.start_min)
                self.counting_max_spin.setValue(counting.start_max)
                self.counting_duration_spin.setVisible(baseline)
                self.counting_duration_label.setVisible(baseline)
                for field in self.counting_settings_fields:
                    field.setVisible(not report)
                    self.counting_form.labelForField(field).setVisible(not report)
                description = {
                    BackwardCountingRole.BASELINE: (
                        "Show a random starting number, run a timed baseline, then ask for "
                        "the final number. Attach this module before every condition so it "
                        "runs before the first randomized entry."
                    ),
                    BackwardCountingRole.LOAD_START: (
                        "Show a random starting number before FPVS. Counting lasts for the "
                        "condition's duration. Add a matching Counting end report after it."
                    ),
                    BackwardCountingRole.LOAD_REPORT: (
                        "Ask for the final number immediately after FPVS. The matching "
                        "start supplies the starting number and subtraction step."
                    ),
                }
                self.counting_description.setText(description[counting.role])
                self.module_settings_button.setChecked(True)
                self._show_module_settings(True)
            else:
                self._show_module_settings(self.module_settings_button.isChecked())
        finally:
            self._syncing = False
        self._refresh_step_list(select_row=0 if module and module.steps else -1)

    def module(self) -> TaskModuleDraft | None:
        self._store_module_header(emit_changed=False)
        row = self.step_list.currentRow()
        selected = self.step_editor.step()
        if self._module is not None and selected is not None and 0 <= row < len(self._module.steps):
            self._module.steps[row] = selected
        return copy.deepcopy(self._module)

    def _store_module_header(
        self,
        *_args: object,
        emit_changed: bool = True,
    ) -> None:
        if self._syncing or self._module is None:
            return
        self._module.module_id = self.module_id_edit.text().strip()
        self._module.title = self.module_title_edit.text()
        self._module.occurrence = str(self.occurrence_combo.currentData())
        self._module.repeat_count = self.module_repeat_count_spin.value()
        self._module.replaces_condition_start_gate = (
            self._allow_replaces_start_gate and self.replaces_start_gate_checkbox.isChecked()
        )
        if self._module.backward_counting is not None:
            self._module.backward_counting = self._module.backward_counting.model_copy(
                update={
                    "link_id": self.counting_link_edit.text().strip(),
                    "subtraction_step": int(self.counting_step_spin.value()),
                    "duration_seconds": self.counting_duration_spin.value(),
                    "start_min": int(self.counting_min_spin.value()),
                    "start_max": int(self.counting_max_spin.value()),
                },
                deep=True,
            )
        if emit_changed:
            self.changed.emit(copy.deepcopy(self._module))

    def _add_step(self) -> None:
        if self._module is None:
            return
        self._capture_selected_step()
        kind = str(self.add_step_kind_combo.currentData())
        existing = {step.step_id for step in self._module.steps}
        step_id = unique_id(kind.replace("_", "-"), existing)
        title = next(label for label, item_kind in TASK_STEP_CHOICES if item_kind == kind)
        step = new_task_step_draft(step_id=step_id, kind=kind, title=title)
        self._module.steps.append(step)
        self._refresh_step_list(select_row=len(self._module.steps) - 1)
        self.changed.emit(copy.deepcopy(self._module))

    def _duplicate_step(self) -> None:
        if self._module is None:
            return
        row = self.step_list.currentRow()
        if row < 0:
            return
        self._capture_selected_step()
        duplicate = copy.deepcopy(self._module.steps[row])
        duplicate.step_id = unique_id(
            f"{duplicate.step_id}-copy",
            {step.step_id for step in self._module.steps},
        )
        duplicate.title = f"{duplicate.title} Copy"
        self._module.steps.insert(row + 1, duplicate)
        self._refresh_step_list(select_row=row + 1)
        self.changed.emit(copy.deepcopy(self._module))

    def _remove_step(self) -> None:
        if self._module is None:
            return
        row = self.step_list.currentRow()
        if row < 0:
            return
        self._module.steps.pop(row)
        self._refresh_step_list(select_row=min(row, len(self._module.steps) - 1))
        self.changed.emit(copy.deepcopy(self._module))

    def _move_step(self, offset: int) -> None:
        if self._module is None:
            return
        row = self.step_list.currentRow()
        target = row + offset
        if row < 0 or target < 0 or target >= len(self._module.steps):
            return
        self._capture_selected_step()
        self._module.steps[row], self._module.steps[target] = (
            self._module.steps[target],
            self._module.steps[row],
        )
        self._refresh_step_list(select_row=target)
        self.changed.emit(copy.deepcopy(self._module))

    def _capture_selected_step(self) -> None:
        if self._module is None:
            return
        row = self.step_list.currentRow()
        selected = self.step_editor.step()
        if selected is not None and 0 <= row < len(self._module.steps):
            self._module.steps[row] = selected

    def _refresh_step_list(self, *, select_row: int) -> None:
        self._syncing = True
        try:
            self.step_list.clear()
            with QSignalBlocker(self.step_selector):
                self.step_selector.clear()
            for index, step in enumerate(self._module.steps if self._module is not None else []):
                label = next(label for label, kind in TASK_STEP_CHOICES if kind == step.kind)
                item = QListWidgetItem(f"{step.title or step.step_id}\n{label}")
                item.setData(Qt.ItemDataRole.UserRole, step.step_id)
                item.setToolTip(f"{step.title or step.step_id}\nStable ID: {step.step_id}")
                self.step_list.addItem(item)
                with QSignalBlocker(self.step_selector):
                    self.step_selector.addItem(f"{index + 1}. {step.title or label}", step.step_id)
            self.step_list.setCurrentRow(select_row)
        finally:
            self._syncing = False
        self._load_selected_step(select_row)

    def _load_selected_step(self, row: int) -> None:
        if self._syncing:
            return
        step = (
            self._module.steps[row]
            if self._module is not None and 0 <= row < len(self._module.steps)
            else None
        )
        with QSignalBlocker(self.step_selector):
            self.step_selector.setCurrentIndex(row)
        self.step_selector.setToolTip(step.title or step.step_id if step else "Select a step")
        self.step_editor.set_step(step)
        self.selection_changed.emit(copy.deepcopy(step))

    def _store_selected_step(self, step: TaskStepDraft) -> None:
        if self._syncing or self._module is None:
            return
        row = self.step_list.currentRow()
        if row < 0 or row >= len(self._module.steps):
            return
        self._module.steps[row] = copy.deepcopy(step)
        item = self.step_list.item(row)
        label = next(label for label, kind in TASK_STEP_CHOICES if kind == step.kind)
        item.setText(f"{step.title or step.step_id}\n{label}")
        item.setData(Qt.ItemDataRole.UserRole, step.step_id)
        item.setToolTip(f"{step.title or step.step_id}\nStable ID: {step.step_id}")
        self.step_selector.setItemText(row, f"{row + 1}. {step.title or label}")
        self.step_selector.setToolTip(step.title or step.step_id)
        self.selection_changed.emit(copy.deepcopy(step))
        self.changed.emit(copy.deepcopy(self._module))


class TaskPhaseEditor(QWidget):
    """Ordered reusable-module bindings for one condition phase."""

    changed = Signal()
    selection_changed = Signal(object)

    def __init__(
        self,
        project_root: Path,
        *,
        phase_label: str,
        reserved_module_ids: set[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        prefix = phase_label.lower()
        self.setObjectName(f"condition_task_{prefix}_phase_editor")
        self._modules: list[TaskModuleDraft] = []
        self._syncing = False
        self._reserved_module_ids = set(reserved_module_ids or ())

        self.module_list = QListWidget(self)
        self.module_list.setObjectName(f"condition_task_{prefix}_module_list")
        self.module_list.setMinimumWidth(0)
        self.module_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.module_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.module_list.currentRowChanged.connect(self._load_selected)
        self.add_kind_combo = QComboBox(self)
        self.add_kind_combo.setObjectName(f"condition_task_{prefix}_add_kind_combo")
        for label, kind in TASK_STEP_CHOICES:
            self.add_kind_combo.addItem(label, kind)
        self.add_kind_combo.insertSeparator(self.add_kind_combo.count())
        for label, role, _factory in _COUNTING_LIBRARY:
            if (prefix == "post") == (role == "load_report"):
                self.add_kind_combo.addItem(label, f"counting:{role}")
        self.add_button = QPushButton("Add Module", self)
        self.add_button.setObjectName(f"condition_task_{prefix}_add_button")
        self.add_button.clicked.connect(self._add_module)
        mark_secondary_action(self.add_button)
        self.duplicate_button = QPushButton("Duplicate", self)
        self.duplicate_button.setObjectName(f"condition_task_{prefix}_duplicate_button")
        self.duplicate_button.clicked.connect(self._duplicate_module)
        mark_secondary_action(self.duplicate_button)
        self.up_button = QPushButton("Up", self)
        self.up_button.setObjectName(f"condition_task_{prefix}_up_button")
        self.up_button.clicked.connect(lambda: self._move_module(-1))
        mark_secondary_action(self.up_button)
        self.down_button = QPushButton("Down", self)
        self.down_button.setObjectName(f"condition_task_{prefix}_down_button")
        self.down_button.clicked.connect(lambda: self._move_module(1))
        mark_secondary_action(self.down_button)
        self.remove_button = QPushButton("Remove", self)
        self.remove_button.setObjectName(f"condition_task_{prefix}_remove_button")
        self.remove_button.clicked.connect(self._remove_module)
        mark_destructive_action(self.remove_button)

        actions = QGridLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        actions.addWidget(self.add_kind_combo, 0, 0, 1, 2)
        actions.addWidget(self.add_button, 1, 0, 1, 2)
        actions.addWidget(self.duplicate_button, 2, 0)
        actions.addWidget(self.remove_button, 2, 1)
        actions.addWidget(self.up_button, 3, 0)
        actions.addWidget(self.down_button, 3, 1)

        list_panel = QWidget(self)
        list_panel.setObjectName("task_modules_rail")
        list_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        list_panel.setFixedWidth(218)
        self.add_button.setIcon(workspace_icon("plus", WORKSPACE_FOREGROUND))
        list_layout = QVBoxLayout(list_panel)
        list_layout.setContentsMargins(10, 12, 10, 12)
        list_layout.setSpacing(6)
        module_heading = QLabel("Modules", list_panel)
        module_heading.setProperty("settingsSectionTitle", "true")
        list_layout.addWidget(module_heading)
        list_layout.addWidget(self.module_list, 1)
        list_layout.addLayout(actions)

        self.module_editor = TaskModuleEditor(
            project_root,
            allow_replaces_start_gate=phase_label.casefold() == "pre",
            parent=self,
        )
        self.module_editor.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        self.module_editor.changed.connect(self._store_selected)
        self.module_editor.selection_changed.connect(self.selection_changed)
        self.editor_pages = QStackedWidget(self)
        self.editor_pages.setObjectName(f"condition_task_{prefix}_editor_pages")
        self.empty_panel = QWidget(self)
        empty_layout = QVBoxLayout(self.empty_panel)
        empty_layout.addStretch(1)
        empty_header = DialogHeader(
            f"No {prefix}-condition tasks yet",
            "Choose a task type on the left and select Add Module. "
            "You can add instructions, questions, or other participant responses.",
            parent=self.empty_panel,
        )
        empty_layout.addWidget(empty_header)
        empty_layout.addStretch(1)
        self.editor_pages.addWidget(self.empty_panel)
        self.editor_pages.addWidget(self.module_editor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(10)
        self.editor_pages.setContentsMargins(0, 8, 0, 8)
        layout.addWidget(list_panel)
        layout.addWidget(self.editor_pages, 1)

    def set_modules(self, modules: list[TaskModuleDraft]) -> None:
        self._modules = copy.deepcopy(modules)
        self._refresh_list(select_row=0 if self._modules else -1)

    def modules(self) -> list[TaskModuleDraft]:
        self._capture_editor()
        return copy.deepcopy(self._modules)

    def add_review_screen(self, template: str) -> None:
        """Seed the normal editor with editable content and a phase-local module ID."""
        kind = "study" if template == "words" else "instruction"
        self.add_kind_combo.setCurrentIndex(self.add_kind_combo.findData(kind))
        self._add_module(template=template)
        step = self.module_editor.step_editor
        if template == "words":
            step.option_table.setCurrentCell(0, 1)
            step.option_table.setFocus()
        else:
            step.prompt_edit.setFocus()

    def _add_module(self, *, template: str = "") -> None:
        kind = str(self.add_kind_combo.currentData())
        existing = {
            *self._reserved_module_ids,
            *(module.module_id for module in self._modules),
        }
        module_id = unique_id(
            f"{self.objectName().removeprefix('condition_task_').removesuffix('_phase_editor')}-"
            f"{(template or kind).replace('_', '-')}-module",
            existing,
        )
        if kind.startswith("counting:"):
            role = kind.removeprefix("counting:")
            factory = next(factory for _label, value, factory in _COUNTING_LIBRARY if value == role)
            core_module = factory(task_id=module_id)
            binding = TaskBinding(
                task_id=module_id,
                occurrence=(
                    TaskOccurrence.FIRST_SESSION_ENTRY
                    if role == "baseline" else TaskOccurrence.EVERY_ENTRY
                ),
                replaces_condition_start_gate=role == "load_start",
            )
            module = module_to_draft(core_module, binding)
        else:
            step_id = unique_id((template or kind).replace("_", "-"), set())
            label = next(label for label, item_kind in TASK_STEP_CHOICES if item_kind == kind)
            label = {"words": "Study words", "break": "Break", "instruction": "Instructions"}.get(
                template, label,
            )
            step = new_task_step_draft(step_id=step_id, kind=kind, title=label)
            if template == "break":
                step.prompt = "Take a break. Press Space when you are ready to continue."
            elif template == "words":
                step.prompt = "Remember these words."
                step.options = [TaskOptionDraft(option_id=f"word-{i}", selectable=False)
                                for i in range(1, 5)]
            module = TaskModuleDraft(module_id=module_id, title=label, steps=[step])
        self._modules.append(module)
        self._refresh_list(select_row=len(self._modules) - 1)
        self.module_editor.module_settings_button.setChecked(module.backward_counting is not None)
        self.changed.emit()

    def _duplicate_module(self) -> None:
        row = self.module_list.currentRow()
        if row < 0:
            return
        self._capture_editor()
        duplicate = copy.deepcopy(self._modules[row])
        duplicate.module_id = unique_id(
            f"{duplicate.module_id}-copy",
            {
                *self._reserved_module_ids,
                *(module.module_id for module in self._modules),
            },
        )
        duplicate.title = f"{duplicate.title} Copy"
        self._modules.insert(row + 1, duplicate)
        self._refresh_list(select_row=row + 1)
        self.changed.emit()

    def _remove_module(self) -> None:
        row = self.module_list.currentRow()
        if row < 0:
            return
        self._modules.pop(row)
        self._refresh_list(select_row=min(row, len(self._modules) - 1))
        self.changed.emit()

    def _move_module(self, offset: int) -> None:
        row = self.module_list.currentRow()
        target = row + offset
        if row < 0 or target < 0 or target >= len(self._modules):
            return
        self._capture_editor()
        self._modules[row], self._modules[target] = (
            self._modules[target],
            self._modules[row],
        )
        self._refresh_list(select_row=target)
        self.changed.emit()

    def _capture_editor(self) -> None:
        row = self.module_list.currentRow()
        module = self.module_editor.module()
        if module is not None and 0 <= row < len(self._modules):
            self._modules[row] = module

    def _refresh_list(self, *, select_row: int) -> None:
        self._syncing = True
        try:
            self.module_list.clear()
            for module in self._modules:
                suffix = "step" if len(module.steps) == 1 else "steps"
                item = QListWidgetItem(
                    f"{module.title or module.module_id}\n"
                    + ("Backward counting" if module.backward_counting is not None
                       else f"{module.repeat_count}x · {len(module.steps)} {suffix}")
                )
                item.setData(Qt.ItemDataRole.UserRole, module.module_id)
                item.setToolTip(
                    f"{module.title or module.module_id}\nReusable module ID: {module.module_id}"
                )
                self.module_list.addItem(item)
            self.module_list.setCurrentRow(select_row)
        finally:
            self._syncing = False
        self._load_selected(select_row)

    def _load_selected(self, row: int) -> None:
        if self._syncing:
            return
        module = self._modules[row] if 0 <= row < len(self._modules) else None
        self.editor_pages.setCurrentWidget(self.module_editor if module else self.empty_panel)
        self.duplicate_button.setEnabled(module is not None)
        self.remove_button.setEnabled(module is not None)
        self.up_button.setEnabled(row > 0)
        self.down_button.setEnabled(0 <= row < len(self._modules) - 1)
        self.module_editor.set_module(module)
        step = module.steps[0] if module is not None and module.steps else None
        self.selection_changed.emit(copy.deepcopy(step))

    def _store_selected(self, module: TaskModuleDraft) -> None:
        if self._syncing:
            return
        row = self.module_list.currentRow()
        if row < 0 or row >= len(self._modules):
            return
        self._modules[row] = copy.deepcopy(module)
        suffix = "step" if len(module.steps) == 1 else "steps"
        item = self.module_list.item(row)
        item.setText(
            f"{module.title or module.module_id}\n"
            + ("Backward counting" if module.backward_counting is not None
               else f"{module.repeat_count}x · {len(module.steps)} {suffix}")
        )
        item.setData(Qt.ItemDataRole.UserRole, module.module_id)
        item.setToolTip(
            f"{module.title or module.module_id}\nReusable module ID: {module.module_id}"
        )
        self.changed.emit()


class ConditionTaskDialog(WorkspaceDialog):
    """Reusable pre/post task authoring dialog for one selected condition."""

    def __init__(
        self,
        document: ProjectDocument,
        *,
        condition_id: str,
        parent: QWidget | None = None,
        defer_apply: bool = False,
        staged_validator: Callable[[list[TaskModule], list[TaskBinding], list[TaskBinding]], None]
        | None = None,
    ) -> None:
        super().__init__(parent)
        condition = document.get_condition(condition_id)
        if condition is None:
            raise ValueError(f"Unknown condition '{condition_id}'.")
        self.setObjectName("condition_task_dialog")
        self.setWindowTitle(f"Pre/Post Tasks - {condition.name}")
        self.setModal(True)
        self.resize(1120, 760)
        self.setMinimumSize(1100, 720)
        self._document = document
        self._condition_id = condition_id
        self._defer_apply = defer_apply
        self._staged_validator = staged_validator
        self.staged_result: tuple[
            list[TaskModule], list[TaskBinding], list[TaskBinding], list[tuple[Path, str]]
        ] | None = None
        initial = condition_task_flow_from_document(document, condition_id)
        bound_ids = {module.module_id for module in [*initial.pre_modules, *initial.post_modules]}
        other_bound_ids = {
            binding.task_id
            for other in document.project.conditions
            if other.condition_id != condition_id
            for binding in [*other.pre_task_bindings, *other.post_task_bindings]
        }
        self.update_shared_checkbox = QCheckBox(
            "Apply shared module edits to all bound conditions", self
        )
        self.update_shared_checkbox.setObjectName("condition_task_update_shared")
        self.update_shared_checkbox.setToolTip(
            "A reusable module has one shared definition. Enable this to update its "
            "settings everywhere it is used. Condition bindings keep their own order."
        )
        self.update_shared_checkbox.setVisible(bool(bound_ids & other_bound_ids))

        self.header = DialogHeader(
            "Participant tasks",
            condition.name,
            parent=self,
        )
        self.header.title_label.setObjectName("condition_task_dialog_header")
        self.header.subtitle_label.setObjectName("condition_task_dialog_helper")
        self.header.setToolTip(
            "Task timing stays separate from the FPVS stream. Exact layouts use degrees "
            "of visual angle; responsive grids adapt to the participant display."
        )

        self.phase_tabs = QTabWidget(self)
        self.phase_tabs.setObjectName("condition_task_phase_tabs")
        self.pre_editor = TaskPhaseEditor(
            document.project_root,
            phase_label="Pre",
            reserved_module_ids={module.task_id for module in document.project.task_modules},
            parent=self.phase_tabs,
        )
        self.post_editor = TaskPhaseEditor(
            document.project_root,
            phase_label="Post",
            reserved_module_ids={module.task_id for module in document.project.task_modules},
            parent=self.phase_tabs,
        )
        self.pre_editor.set_modules(initial.pre_modules)
        self.post_editor.set_modules(initial.post_modules)
        self.phase_tabs.addTab(self.pre_editor, "Pre-condition")
        self.phase_tabs.addTab(self.post_editor, "Post-condition")

        preview_group = QWidget(self)
        preview_group.setObjectName("condition_task_preview_group")
        preview_group.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        preview_group.setFixedWidth(280)
        preview_layout = QVBoxLayout(preview_group)
        preview_layout.setContentsMargins(12, 12, 12, 12)
        preview_layout.setSpacing(6)
        self.preview = TaskParticipantPreview(document.project_root, preview_group)
        if not isinstance(parent, WorkspaceDialog):
            self.project_style = document.project.participant_style
        self.preview.project_style = self.project_style
        self.preview_summary = QLabel(
            "Select a module step to preview its participant-facing content.",
            preview_group,
        )
        self.preview_summary.setObjectName("condition_task_preview_summary")
        self.preview_summary.setWordWrap(True)
        preview_heading = QLabel("Participant preview", preview_group)
        preview_heading.setProperty("settingsSectionTitle", "true")
        preview_layout.addWidget(preview_heading)
        preview_layout.addWidget(self.preview, 1)
        preview_layout.addWidget(self.preview_summary)
        self.appearance_button = QPushButton("Edit appearance…", preview_group)
        self.appearance_button.setObjectName("condition_task_appearance")
        self.appearance_button.setAutoDefault(False)
        mark_secondary_action(self.appearance_button)
        self.appearance_button.clicked.connect(self._edit_appearance)
        preview_layout.addWidget(self.appearance_button)

        content = QHBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(8)
        content.addWidget(self.phase_tabs, 1)
        content.addWidget(preview_group)

        self.validation_label = QLabel(self)
        self.validation_label.setObjectName("condition_task_validation_label")
        self.validation_label.setWordWrap(True)
        mark_error_text(self.validation_label)
        self.validation_label.setVisible(False)
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.setObjectName("condition_task_button_box")
        self.apply_button = self.button_box.button(QDialogButtonBox.StandardButton.Apply)
        self.apply_button.setText("Apply Tasks")
        mark_primary_action(self.apply_button)
        mark_secondary_action(self.button_box.button(QDialogButtonBox.StandardButton.Cancel))
        # QDialogButtonBox classifies StandardButton.Apply as ApplyRole, so it does
        # not emit accepted(). Connect the authored Apply action directly.
        self.apply_button.clicked.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        bar = QWidget(self)
        bar.setObjectName("task_toolbar")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(16, 8, 16, 8)
        bar_layout.addWidget(self.header, 1)
        bar_layout.addWidget(self.update_shared_checkbox)
        actions = QWidget(self)
        actions.setObjectName("task_footer")
        footer = QHBoxLayout(actions)
        footer_hint = QLabel("Changes are kept only when you select Apply Tasks.", actions)
        footer_hint.setProperty("dialogHelp", "true")
        footer.setContentsMargins(16, 8, 16, 8)
        footer.addWidget(footer_hint, 1)
        footer.addWidget(self.button_box)

        layout = self.workspace_layout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(bar)
        layout.addLayout(content, 1)
        self.validation_label.setContentsMargins(16, 6, 16, 6)
        layout.addWidget(self.validation_label)
        layout.addWidget(actions)

        for editor in (self.pre_editor, self.post_editor):
            editor.selection_changed.connect(self._refresh_preview)
            questions = editor.module_editor.step_editor.questionnaire_editor.question_list
            questions.currentRowChanged.connect(self._refresh_active_preview)
            editor.changed.connect(self._validate_draft)
        self.update_shared_checkbox.toggled.connect(self._validate_draft)
        self.phase_tabs.currentChanged.connect(self._refresh_active_preview)
        apply_dialog_theme(self)
        self._refresh_active_preview()
        self._validate_draft()

    def prepare_embedded(
        self, phase: TaskPhase | None = None, task_id: str | None = None,
        step_id: str | None = None, question_id: str | None = None,
    ) -> None:
        """Open at the screen selected in the condition sequence, using stable IDs."""
        if phase is not None:
            self.phase_tabs.setCurrentIndex(int(phase == TaskPhase.POST_CONDITION))
        editor = self.post_editor if self.phase_tabs.currentIndex() else self.pre_editor

        def select(items: QListWidget, key: str | None) -> None:
            if key:
                for row in range(items.count()):
                    if items.item(row).data(Qt.ItemDataRole.UserRole) == key:
                        items.setCurrentRow(row)
                        return

        select(editor.module_list, task_id)
        select(editor.module_editor.step_list, step_id)
        select(editor.module_editor.step_editor.questionnaire_editor.question_list, question_id)
        self._refresh_active_preview()

    def draft(self) -> ConditionTaskFlowDraft:
        """Return the current detached editor state."""

        return ConditionTaskFlowDraft(
            pre_modules=self.pre_editor.modules(),
            post_modules=self.post_editor.modules(),
        )

    def accept(self) -> None:
        """Validate, import assets, and atomically update the selected condition."""

        try:
            modules, pre_bindings, post_bindings, asset_copies = build_condition_task_models(
                self.draft(),
                project_root=self._document.project_root,
            )
            if self._defer_apply:
                if self._staged_validator is not None:
                    self._staged_validator(modules, pre_bindings, post_bindings)
                self.staged_result = (
                    modules, pre_bindings, post_bindings,
                    [(item.source, item.relative_target) for item in asset_copies],
                )
                super().accept()
                return
            self._document.set_condition_task_flow(
                self._condition_id,
                modules=modules,
                pre_bindings=pre_bindings,
                post_bindings=post_bindings,
                update_shared_modules=self.update_shared_checkbox.isChecked(),
                asset_copies=[
                    (copy_item.source, copy_item.relative_target) for copy_item in asset_copies
                ],
            )
        except Exception as error:
            self.validation_label.setText(describe_error("Save condition tasks", error))
            self.validation_label.setToolTip(str(error))
            self.validation_label.setVisible(True)
            self.apply_button.setEnabled(False)
            return
        super().accept()

    def _validate_draft(self, *_args: object) -> None:
        try:
            modules, pre_bindings, post_bindings, _copies = build_condition_task_models(
                self.draft(),
                project_root=self._document.project_root,
            )
            if self._staged_validator is not None:
                self._staged_validator(modules, pre_bindings, post_bindings)
        except Exception as error:
            self.validation_label.setText(describe_error("Condition tasks", error))
            self.validation_label.setToolTip(str(error))
            self.validation_label.setVisible(True)
            self.apply_button.setEnabled(False)
        else:
            self.validation_label.clear()
            self.validation_label.setToolTip("")
            self.validation_label.setVisible(False)
            self.apply_button.setEnabled(True)

    def _edit_appearance(self) -> None:
        editor = self.pre_editor if self.phase_tabs.currentIndex() == 0 else self.post_editor
        controls = editor.module_editor.step_editor
        step = controls.step()
        if step is None:
            return
        try:
            from fpvs_studio.gui.screen_designer import edit_screen

            result = edit_screen(self._document.project_root, step, self, page=self._page(step))
        except (ImportError, OSError, ValueError, RuntimeError) as error:
            self.preview_summary.setText(str(error))
            return
        if result is not None and result != step:
            controls.apply_design(result)

    def _refresh_active_preview(self, *_args: object) -> None:
        editor = self.pre_editor if self.phase_tabs.currentIndex() == 0 else self.post_editor
        module = editor.module_editor.module()
        step = None
        if module is not None:
            row = editor.module_editor.step_list.currentRow()
            if 0 <= row < len(module.steps):
                step = module.steps[row]
        self._refresh_preview(step)

    def _page(self, step: TaskStepDraft | None) -> str | None:
        if step is None or step.kind != "questionnaire":
            return None
        editor = self.pre_editor if self.phase_tabs.currentIndex() == 0 else self.post_editor
        row = editor.module_editor.step_editor.questionnaire_editor.question_list.currentRow()
        return step.questions[row].question_id if 0 <= row < len(step.questions) else None

    def _refresh_preview(self, step: TaskStepDraft | None) -> None:
        page = self._page(step)
        self.preview.set_step(step, page=page)
        self.appearance_button.setEnabled(step is not None and not step.validation_error)
        if step is None:
            editor = self.pre_editor if self.phase_tabs.currentIndex() == 0 else self.post_editor
            module = editor.module_editor.module()
            if module is not None and module.backward_counting is not None:
                self.preview_summary.setText(
                    "Counting screens are prepared for each session. Starting numbers "
                    "are drawn from the configured range; the final-number response "
                    "is saved with its matching start."
                )
                return
            self.preview_summary.setText(
                "Select a module step to preview its participant-facing content."
            )
            return
        details = [step.kind.replace("_", " ").title()]
        if step.kind in {"study", "choice_grid"} or (step.kind == "instruction" and step.options):
            details.append("exact geometry" if step.layout_mode == "exact" else "responsive grid")
            details.append(f"{len(step.options)} items")
        elif step.kind == "questionnaire":
            count = len(step.questions)
            details.append(f"{count} {'question' if count == 1 else 'questions'}")
        if (page or "step") in step.screen_designs:
            details.append("Custom layout")
        self.preview_summary.setText(" · ".join(details))
