"""Draft-based authoring of complete FPVS condition modifier workflows."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, cast
from uuid import uuid4

from PIL import Image
from pydantic import ValidationError
from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.attentional_blink_presets import RECALL_QUESTION_PHASES, RECALL_TASK_ID
from fpvs_studio.core.backward_counting import (
    backward_counting_steps,
    create_backward_counting_baseline_task,
)
from fpvs_studio.core.condition_modifiers import (
    ConditionModifierKind,
    MemoryImage,
    ModifierDefinition,
    adopt_backward_counting_modifier,
    apply_modifier_draft,
    create_backward_counting_modifier,
    create_image_memory_modifier,
    modifier_condition_ids,
    validate_image_memory_definition,
)
from fpvs_studio.core.condition_timing import effective_condition_base_hz
from fpvs_studio.core.enums import ExperimentCategory, ProjectSchemaVersion
from fpvs_studio.core.masking import (
    MaskingEventTriggers,
    MaskingSettings,
    validate_masking_event_triggers,
)
from fpvs_studio.core.masking_presets import (
    apply_masking_timing_defaults,
    create_masking_modifier,
)
from fpvs_studio.core.models import Condition, ProjectFile
from fpvs_studio.core.modifier_presets import (
    ModifierPreset,
    apply_modifier_project,
    import_modifier_definition,
    list_modifier_presets,
    load_modifier_preset,
    modifier_preset_root,
    modifier_presets_dir,
    save_modifier_preset,
)
from fpvs_studio.core.participant_design import ParticipantStyle
from fpvs_studio.core.paths import filesystem_path
from fpvs_studio.core.post_questions import (
    pre_questionnaires_for_condition,
    remove_post_questionnaire,
    remove_pre_questionnaire,
)
from fpvs_studio.core.task_assets import modifier_image_references, task_image_references
from fpvs_studio.core.task_models import (
    BackwardCountingRole,
    BackwardCountingSpec,
    TaskBinding,
    TaskModule,
    TaskPhase,
)
from fpvs_studio.core.trigger_codes import RESERVED_CODE_MESSAGE, require_available_codes
from fpvs_studio.gui.components import (
    CompactDecimalSpinBox,
    SectionCard,
    apply_condition_modifier_theme,
    mark_destructive_action,
    mark_error_text,
    mark_primary_action,
    mark_secondary_action,
    refresh_widget_style,
)
from fpvs_studio.gui.condition_task_dialog import ConditionTaskDialog
from fpvs_studio.gui.condition_task_drafts import build_condition_task_models, step_to_draft
from fpvs_studio.gui.design_system import WrappedMessageLabel
from fpvs_studio.gui.designer_layout import scene_style
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.folder_actions import open_folder
from fpvs_studio.gui.masking_source_dialog import MaskingSourceDialog
from fpvs_studio.gui.modifier_library_dialog import (
    ModifierLibraryDialog,
    ModifierScopeDialog,
    SaveModifierPresetDialog,
)
from fpvs_studio.gui.participant_instructions import ParticipantInstructionsDialog
from fpvs_studio.gui.participant_sequence import (
    CUSTOM,
    PAGE,
    POST_QUESTIONS,
    PRE_QUESTIONS,
    STREAM,
    Caption,
    SequenceList,
    SequencePage,
    changed_task_conditions,
    sequence,
)
from fpvs_studio.gui.post_questions_dialog import (
    PostQuestionsDialog,
    validate_question_editor_module,
)
from fpvs_studio.gui.project_style_dialog import ProjectStyleDialog
from fpvs_studio.gui.sequence_preview import SequencePreview
from fpvs_studio.gui.stimulus_code import StimulusCodeSpinBox
from fpvs_studio.gui.workers import BackgroundTask
from fpvs_studio.gui.workspace_dialog import WorkspaceDialog
from fpvs_studio.runtime.post_condition_responses import (
    POST_CONDITION_RESPONSES_FILENAME,
    post_condition_responses_path,
    rebuild_post_condition_responses,
)
from fpvs_studio.support.error_explanations import describe_error

_QUESTIONS_KEY = POST_QUESTIONS
_PRE_QUESTIONS_KEY = PRE_QUESTIONS


def _label(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setMinimumWidth(0)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label


def _read_preview_thumbnails(paths: list[Path]) -> dict[str, bytes]:
    """Decode full-size image files only in the background worker."""
    results = {}
    for path in paths:
        with Image.open(filesystem_path(path), formats=("JPEG", "PNG")) as source:
            source.thumbnail((192, 152))
            with BytesIO() as output:
                source.convert("RGBA").save(output, format="PNG")
                results[str(path)] = output.getvalue()
    return results


def add_masking_menu(menu: QMenu, select: Callable[[str], None]) -> QMenu:
    """Use the same Masking choices from Conditions and Participant screens."""
    masking_menu = menu.addMenu("Masking")
    for variant in ("color", "faces", "number"):
        action = masking_menu.addAction(variant.title())
        action.triggered.connect(lambda _checked=False, value=variant: select(value))
    return masking_menu


def condition_modifier_summary(document: ProjectDocument, condition_id: str) -> str:
    """Summarize declared activities without interpreting legacy free text."""
    names = [
        modifier.name
        for modifier in document.project.condition_modifiers
        if condition_id in modifier_condition_ids(document.project, modifier.modifier_id)
    ]
    condition = document.get_condition(condition_id)
    if condition is not None:
        tasks = {task.task_id: task for task in document.project.task_modules}
        names.extend(f"Before: {task.name}" for task in
                     pre_questionnaires_for_condition(document.project, condition_id))
        names.extend(
            f"After: {tasks[binding.task_id].name}" for binding in condition.post_task_bindings
            if binding.task_id in tasks and tasks[binding.task_id].simple_post_questions
        )
    if names:
        return ", ".join(names)
    if condition is not None and (condition.pre_task_bindings or condition.post_task_bindings):
        return "Existing custom tasks"
    return "No added screens"


class _ModifierTabs(QTabWidget):
    """Let the dialog allocate page height without hidden pages enlarging it."""

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return False

    def heightForWidth(self, _width: int) -> int:  # noqa: N802
        return -1


def _merge_task_bindings(
    original: list[TaskBinding], edited: list[TaskBinding], owned: set[str],
    remap: dict[str, str], *, before: bool,
) -> list[TaskBinding]:
    """Preserve the slots of linked screens when the custom editor sees only its own tasks."""
    ids = {binding.task_id for binding in edited}
    retained = {
        remap.get(binding.task_id, binding.task_id) for binding in original
        if binding.task_id not in owned
    } & ids
    result: list[TaskBinding] = []
    index = 0
    for binding in original:
        if binding.task_id in owned:
            if before and not retained:
                result.extend(edited[index:])
                index = len(edited)
            result.append(binding)
        elif remap.get(binding.task_id, binding.task_id) in ids:
            while index < len(edited):
                current = edited[index]
                index += 1
                result.append(current)
                if current.task_id in retained:
                    retained.remove(current.task_id)
                    break
    return result + edited[index:]


class ConditionModifierDialog(WorkspaceDialog):
    """Keep participant instructions, sustained activity and reports together."""

    def __init__(
        self,
        document: ProjectDocument,
        *,
        condition_id: str,
        fpvs_root: Path | None = None,
        start_on_stream: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if document.get_condition(condition_id) is None:
            raise ValueError(f"Unknown condition '{condition_id}'.")
        self.setObjectName("condition_modifier_dialog")
        self.setWindowTitle("Participant Screens")
        self.setMinimumSize(1100, 720)
        available = self.screen().availableGeometry().size() - QSize(24, 56)
        self.resize(QSize(1360, 840).boundedTo(available))
        self._page: SequencePage | None = None
        self._document = document
        self._condition_id = condition_id
        self._fpvs_root = fpvs_root
        self._project = document.project.model_copy(deep=True)
        self.layout_root = fpvs_root
        self.project_style = self._project.participant_style
        self._asset_sources: dict[str, Path] = {}
        self._thumbnail_icons: dict[str, QIcon] = {}
        self._staging = TemporaryDirectory(prefix="fpvs-modifiers-")
        self._active_task: BackgroundTask | None = None
        self._job_result: object = None
        self._job_error: object = None
        self._loading = False
        self._fields_dirty = False
        self._masking_timing_edited = False
        self._selected_id: str | None = None
        self._selected_questions = False
        self._question_phase = TaskPhase.POST_CONDITION
        self._question_affected: set[str] = set()
        self._definitions: dict[str, ModifierDefinition] = {}
        self._scopes: dict[str, list[str]] = {}
        self._target_images: list[MemoryImage] = []
        self._foil_images: list[MemoryImage] = []
        self._recognition_targets: list[MemoryImage] = []
        self._instructions: tuple[str | None, str | None] = (None, None)
        self._baseline_instructions: str | None = None
        self._baseline_endpoint_prompt: str | None = None
        self._loaded_controls: dict[str, int | float] = {}
        self._loaded_instructions: tuple[str | None, str | None] = (None, None)
        for modifier in self._project.condition_modifiers:
            owned = {*modifier.pre_task_ids, *modifier.post_task_ids, modifier.baseline_task_id}
            self._definitions[modifier.modifier_id] = ModifierDefinition(
                modifier=modifier,
                task_modules=[task for task in self._project.task_modules if task.task_id in owned],
            )
            self._scopes[modifier.modifier_id] = modifier_condition_ids(
                self._project,
                modifier.modifier_id,
            )
        self._original_definitions = {
            key: definition.model_copy(deep=True) for key, definition in self._definitions.items()
        }
        self._original_scopes = {key: ids[:] for key, ids in self._scopes.items()}
        self._build_ui()
        self._refresh_list(STREAM if start_on_stream else None)
        apply_condition_modifier_theme(self)

    def _adopt_typed_counting(self) -> None:
        """Recognize typed linked counting only; never infer a task from its text."""
        owned = {
            task_id
            for modifier in self._project.condition_modifiers
            for task_id in [*modifier.pre_task_ids, *modifier.post_task_ids]
        }
        tasks = self._project.task_modules
        baselines = [
            task
            for task in tasks
            if task.backward_counting is not None
            and task.backward_counting.role == BackwardCountingRole.BASELINE
        ]
        for start in tasks:
            config = start.backward_counting
            if start.task_id in owned or config is None:
                continue
            if config.role != BackwardCountingRole.LOAD_START:
                continue
            reports = [
                task
                for task in tasks
                if task.backward_counting is not None
                and task.backward_counting.role == BackwardCountingRole.LOAD_REPORT
                and task.backward_counting.link_id == config.link_id
            ]
            if len(reports) != 1 or len(baselines) > 1:
                continue
            try:
                self._project = adopt_backward_counting_modifier(
                    self._project,
                    start_task_id=start.task_id,
                    report_task_id=reports[0].task_id,
                    baseline_task_id=baselines[0].task_id if baselines else None,
                    modifier_id=f"counting-{uuid4().hex[:8]}",
                )
            except ValueError:
                # Unsupported legacy arrangements remain available in the full task editor.
                continue

    def _build_ui(self) -> None:
        layout = self.workspace_layout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.toolbar = QWidget(self)
        self.toolbar.setObjectName("sequence_toolbar")
        tools = QHBoxLayout(self.toolbar)
        tools.setContentsMargins(18, 12, 18, 12)
        heading = QLabel("Participant Screens", self.toolbar)
        heading.setObjectName("sequence_workspace_title")
        heading.setProperty("dialogTitle", "true")
        tools.addWidget(heading)
        tools.addSpacing(18)
        self.condition_label = Caption(self.toolbar)
        self.condition_label.setText(self._draft_condition().name)
        tools.addWidget(self.condition_label, 1)
        self.style_button = QPushButton("Project style…", self.toolbar)
        self.style_button.clicked.connect(self._edit_project_style)
        tools.addWidget(self.style_button)
        self.custom_button = QPushButton("Custom tasks", self.toolbar)
        self.custom_button.clicked.connect(self._open_advanced)
        tools.addWidget(self.custom_button)
        self.activity_button = QPushButton("Add activity", self.toolbar)
        self.activity_button.setObjectName("sequence_add_activity")
        self.activity_menu = QMenu(self.activity_button)
        self.activity_button.setMenu(self.activity_menu)
        self.activity_menu.addAction("Remember four images", lambda: self._add_common("memory"))
        self.activity_menu.addAction("Backward counting", lambda: self._add_common("counting"))
        add_masking_menu(self.activity_menu, self.select_masking)
        self.activity_menu.addSeparator()
        self.activity_menu.addAction("Library and saved presets…", self._open_library)
        self.convert_button = self.activity_menu.addAction(
            "Convert existing counting…", self._convert_counting,
        )
        self.convert_button.setVisible(
            any(task.backward_counting is not None for task in self._project.task_modules)
            and not self._project.condition_modifiers
        )
        tools.addWidget(self.activity_button)
        layout.addWidget(self.toolbar)
        body = QHBoxLayout()
        body.setSpacing(0)
        sidebar = QWidget(self)
        sidebar.setObjectName("sequence_rail")
        sidebar.setFixedWidth(272)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(0, 0, 0, 0)
        self.modifier_list = SequenceList(sidebar)
        self.modifier_list.currentItemChanged.connect(self._select_item)
        self.modifier_list.itemActivated.connect(lambda _item: self._edit_current())
        self.before_questions_button = self.modifier_list.before_button
        self.questions_button = self.modifier_list.after_button
        for button, phase in (
            (self.before_questions_button, TaskPhase.PRE_CONDITION),
            (self.questions_button, TaskPhase.POST_CONDITION),
        ):
            button.clicked.connect(
                lambda _checked=False, position=phase: self._edit_questions(
                    position, add_question=True,
                ),
            )
            if self._project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK:
                button.setEnabled(False)
                button.setToolTip("Use Custom tasks for attentional blink conditions.")
        side.addWidget(self.modifier_list)
        body.addWidget(sidebar)
        self.detail = QWidget(self)
        detail = QVBoxLayout(self.detail)
        detail.setContentsMargins(18, 14, 18, 12)
        detail.setSpacing(8)
        line = QHBoxLayout()
        self.title_label = Caption(self.detail)
        self.title_label.setObjectName("sequence_page_title")
        self.title_label.setProperty("dialogHeading", "true")
        screen_name = QVBoxLayout()
        screen_name.setSpacing(2)
        screen_name.addWidget(self.title_label)
        self.scope_label = Caption(self.detail)
        screen_name.addWidget(self.scope_label)
        line.addLayout(screen_name, 1)
        self.scope_button = QPushButton("Assignments…", self.detail)
        self.scope_button.clicked.connect(self._choose_conditions)
        self.copy_button = QPushButton("Make independent", self.detail)
        self.copy_button.setToolTip("Copy this activity for this condition only.")
        self.copy_button.clicked.connect(self._copy_for_condition)
        line.addWidget(self.scope_button)
        line.addWidget(self.copy_button)
        self.try_button = QPushButton("Preview", self.detail)
        self.try_button.setToolTip("Try this screen without saving any responses.")
        self.try_button.clicked.connect(self._try_screen)
        line.addWidget(self.try_button)
        self.design_button = QPushButton("Design layout", self.detail)
        self.design_button.clicked.connect(self._design_layout)
        line.addWidget(self.design_button)
        self.edit_questions_button = QPushButton("Edit screen", self.detail)
        self.edit_questions_button.clicked.connect(self._edit_current)
        mark_primary_action(self.edit_questions_button)
        line.addWidget(self.edit_questions_button)
        detail.addLayout(line)
        self.question_flow_label = Caption(self.detail)
        detail.addWidget(self.question_flow_label)
        self.question_flow_label.hide()
        self.tabs = _ModifierTabs(self.detail)
        self.tabs.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.tabs.setObjectName("modifier_editor_tabs")
        page = QWidget(self.tabs)
        sheet = QVBoxLayout(page)
        sheet.setContentsMargins(0, 0, 0, 0)
        self.desk = SequencePreview(page)
        self.desk.return_button.clicked.connect(self.accept)
        self.desk.instructions_button.clicked.connect(self._edit_condition_instructions)
        sheet.addWidget(self.desk, 1)
        self.rule_label = Caption(page)
        self.rule_label.setContentsMargins(10, 1, 10, 7)
        sheet.addWidget(self.rule_label)
        self.tabs.addTab(page, "Screen")
        self.description_label = _label("", self.tabs)
        self.description_label.hide()
        self.tabs.currentChanged.connect(self._tab_changed)
        detail.addWidget(self.tabs, 1)
        body.addWidget(self.detail, 1)
        layout.addLayout(body, 1)
        self.footer = QWidget(self)
        self.footer.setObjectName("sequence_footer")
        bar = QVBoxLayout(self.footer)
        bar.setContentsMargins(16, 8, 16, 10)
        bar.setSpacing(6)
        self.responses_container = QWidget(self)
        self.responses_container.hide()
        responses = QHBoxLayout(self.responses_container)
        responses.setContentsMargins(0, 0, 0, 0)
        path_error = ""
        try:
            response_path = post_condition_responses_path(self._document.project_root)
            path_detail = str(response_path)
        except (ValueError, OSError) as error:
            path_error = describe_error("Open question responses", error)
            path_detail = (
                f"{self._document.project_root / POST_CONDITION_RESPONSES_FILENAME}\n{error}"
            )
        self.open_responses_button = QPushButton("Open Responses Folder", self)
        self.open_responses_button.setToolTip(path_detail)
        self.open_responses_button.setAccessibleDescription(path_detail)
        self.open_responses_button.clicked.connect(self._open_responses_folder)
        mark_secondary_action(self.open_responses_button)
        responses.addWidget(self.open_responses_button)
        self.rebuild_responses_button = QPushButton("Rebuild responses", self)
        self.rebuild_responses_button.setToolTip(
            f"Rebuild {POST_CONDITION_RESPONSES_FILENAME} from saved task responses.\n"
            f"{path_detail}",
        )
        self.rebuild_responses_button.setAccessibleDescription(path_detail)
        self.rebuild_responses_button.clicked.connect(self._rebuild_responses)
        mark_secondary_action(self.rebuild_responses_button)
        responses.addWidget(self.rebuild_responses_button)
        self.status = _label("", self)
        self.status.setObjectName("modifier_status")
        self.status.setMinimumHeight(38)
        self.status.hide()
        if path_error:
            self.status.setText(path_error)
            self.status.setToolTip(path_detail)
            mark_error_text(self.status)
            self.status.show()
        bar.addWidget(self.status)
        footer = QHBoxLayout()
        self.responses_toggle = QPushButton("Responses", self.footer)
        self.responses_toggle.setCheckable(True)
        self.responses_toggle.toggled.connect(self.responses_container.setVisible)
        footer.addWidget(self.responses_toggle)
        footer.addWidget(self.responses_container)
        self.remove_button = QPushButton("Remove from condition", self.footer)
        self.remove_button.clicked.connect(self._remove_selected)
        mark_destructive_action(self.remove_button)
        footer.addWidget(self.remove_button)
        self.save_button = QPushButton("Save preset…", self.footer)
        self.save_button.clicked.connect(self._save_preset)
        footer.addWidget(self.save_button)
        footer.addStretch()
        self.cancel_button = QPushButton("Cancel", self.footer)
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)
        self.apply_button = QPushButton("Apply", self.footer)
        self.apply_button.setToolTip("Changes stay in the draft until Apply. Save in Setup.")
        self.apply_button.clicked.connect(self.accept)
        mark_primary_action(self.apply_button)
        mark_secondary_action(self.cancel_button)
        footer.addWidget(self.apply_button)
        bar.addLayout(footer)
        layout.addWidget(self.footer)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    @staticmethod
    def _flat_section(title: str, parent: QWidget) -> SectionCard:
        section = SectionCard(title=title, framed=False, parent=parent)
        section.setAccessibleName(title)
        section.card_layout.setContentsMargins(0, 0, 0, 0)
        section.card_layout.setSpacing(6)
        section.body_layout.setSpacing(6)
        return section

    def _ensure_activity_tabs(self) -> None:
        """Keep activity controls out of stream and questionnaire-only visits."""
        if self.tabs.count() > 1:
            return
        self._build_settings()
        self._build_preview()
        self._build_masking_catch_settings()
        self.overview = QWidget(self.tabs)
        overview = QVBoxLayout(self.overview)
        overview.addWidget(self.description_label)
        self.workflow_labels: list[QLabel] = []
        flow = QGridLayout()
        flow.setHorizontalSpacing(20)
        flow.setVerticalSpacing(12)
        for index, title in enumerate(
            ("Session baseline", "Before FPVS", "During FPVS", "After FPVS")
        ):
            section = self._flat_section(title, self.overview)
            label = _label("", section)
            section.body_layout.addWidget(label)
            self.workflow_labels.append(label)
            flow.addWidget(section, index // 2, index % 2, Qt.AlignmentFlag.AlignTop)
        overview.addLayout(flow)
        overview.addSpacing(6)
        recorded_section = self._flat_section("Recorded data", self.overview)
        self.recorded_label = WrappedMessageLabel(recorded_section)
        self.recorded_label.setTextFormat(Qt.TextFormat.PlainText)
        self.recorded_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        recorded_section.body_layout.addWidget(self.recorded_label)
        overview.addWidget(recorded_section)
        overview.addStretch(1)
        self.tabs.addTab(self.overview, "Activity summary")
        for button in self.tabs.findChildren(QPushButton):
            button.setAutoDefault(False)

    def _build_settings(self) -> None:
        settings = QWidget(self.tabs)
        layout = QVBoxLayout(settings)
        form = QFormLayout()
        self.name_edit = QLineEdit(settings)
        self.name_edit.setObjectName("modifier_name")
        self.purpose_edit = QLineEdit(settings)
        form.addRow("Name", self.name_edit)
        form.addRow("Purpose", self.purpose_edit)
        layout.addLayout(form)
        self.settings_stack = QStackedWidget(settings)
        self.settings_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        counting = QWidget(settings)
        counting_form = QFormLayout(counting)
        self.step_spin = QSpinBox(counting)
        self.step_spin.setObjectName("modifier_subtraction_step")
        self.step_spin.setRange(1, 999999)
        self.minimum_spin = QSpinBox(counting)
        self.maximum_spin = QSpinBox(counting)
        for spin in (self.minimum_spin, self.maximum_spin):
            spin.setRange(1, 999999999)
        self.baseline_checkbox = QCheckBox("Run once before the selected session", counting)
        self.duration_spin = CompactDecimalSpinBox(counting)
        self.duration_spin.setObjectName("modifier_baseline_duration")
        self.duration_spin.setDecimals(3)
        self.duration_spin.setRange(0.001, 86400)
        self.duration_spin.setSuffix(" s")
        counting_form.addRow("Subtract each time", self.step_spin)
        counting_form.addRow("Lowest starting number", self.minimum_spin)
        counting_form.addRow("Highest starting number", self.maximum_spin)
        counting_form.addRow("Session baseline", self.baseline_checkbox)
        counting_form.addRow("Baseline duration", self.duration_spin)
        counting_form.addRow(
            _label(
                "Counting during FPVS follows each condition's stream duration. "
                "The baseline runs once, even when a no-load condition appears first.",
                counting,
            )
        )
        self.settings_stack.addWidget(counting)
        memory = QWidget(settings)
        memory_layout = QVBoxLayout(memory)
        image_row = QHBoxLayout()
        self.target_list = QListWidget(memory)
        self.foil_list = QListWidget(memory)
        for title, image_list, callback in (
            ("Four target images", self.target_list, lambda: self._choose_images(True)),
            ("Four foil images", self.foil_list, lambda: self._choose_images(False)),
        ):
            section = self._flat_section(title, memory)
            image_list.setIconSize(QSize(34, 34))
            image_list.setMinimumHeight(90)
            image_list.setMaximumHeight(140)
            section.body_layout.addWidget(image_list)
            button = QPushButton("Choose four images…", section)
            button.clicked.connect(callback)
            section.body_layout.addWidget(button)
            image_row.addWidget(section)
        memory_layout.addLayout(image_row)
        timing = QHBoxLayout()
        timing.addWidget(QLabel("Study presentation", memory))
        self.study_mode = QComboBox(memory)
        self.study_mode.addItems(["Self-paced", "Fixed duration"])
        timing.addWidget(self.study_mode, 1)
        self.study_duration = CompactDecimalSpinBox(memory)
        self.study_duration.setDecimals(3)
        self.study_duration.setRange(0.001, 86400)
        self.study_duration.setValue(10)
        self.study_duration.setSuffix(" s")
        timing.addWidget(self.study_duration)
        memory_layout.addLayout(timing)
        memory_layout.addWidget(
            _label(
                "After FPVS: select exactly four of eight images, revise choices, then Submit. "
                "Incorrect choices are recorded; no corrective feedback is shown.",
                memory,
            )
        )
        self.settings_stack.addWidget(memory)
        masking = QWidget(settings)
        masking_form = QFormLayout(masking)
        masking_form.setContentsMargins(0, 0, 0, 0)
        self.masking_timing_spins: dict[str, QDoubleSpinBox] = {}
        for key, title in (
            ("soa_ms", "Target-to-mask SOA"), ("target_duration_ms", "Target duration"),
            ("mask_duration_ms", "Mask duration"), ("base_duration_ms", "Base duration"),
        ):
            timing_spin = CompactDecimalSpinBox(masking)
            timing_spin.setObjectName(f"modifier_masking_{key}")
            timing_spin.setDecimals(9)
            timing_spin.setRange(0.000001, 100000)
            timing_spin.setSuffix(" ms")
            timing_spin.setAccessibleName(title)
            timing_spin.setToolTip(title)
            timing_spin.valueChanged.connect(self._mark_dirty)
            self.masking_timing_spins[key] = timing_spin
        for title, keys in (
            ("SOA / target duration", ("soa_ms", "target_duration_ms")),
            ("Mask / base duration", ("mask_duration_ms", "base_duration_ms")),
        ):
            holder = QWidget(masking)
            row = QHBoxLayout(holder)
            row.setContentsMargins(0, 0, 0, 0)
            for key in keys:
                row.addWidget(self.masking_timing_spins[key])
            masking_form.addRow(title, holder)
        rgb_row = QWidget(masking)
        rgb_layout = QHBoxLayout(rgb_row)
        rgb_layout.setContentsMargins(0, 0, 0, 0)
        self.masking_background_spins: list[QDoubleSpinBox] = []
        for _index in range(3):
            channel_spin = CompactDecimalSpinBox(rgb_row)
            channel_spin.setRange(-1, 1)
            channel_spin.setDecimals(9)
            channel_spin.valueChanged.connect(self._mark_dirty)
            self.masking_background_spins.append(channel_spin)
            rgb_layout.addWidget(channel_spin)
        masking_form.addRow("Background RGB (−1 to 1)", rgb_row)
        markers_row = QWidget(masking)
        markers_layout = QHBoxLayout(markers_row)
        markers_layout.setContentsMargins(0, 0, 0, 0)
        self.masking_event_triggers_checkbox = QCheckBox("Event markers", markers_row)
        self.masking_event_triggers_checkbox.setObjectName("modifier_masking_event_triggers")
        markers_layout.addWidget(self.masking_event_triggers_checkbox)
        self.masking_mask_onset_spin = StimulusCodeSpinBox(markers_row)
        self.masking_catch_slot_onset_spin = StimulusCodeSpinBox(markers_row)
        for title, key, spin, tooltip in (
            ("Mask onset", "mask_onset_code", self.masking_mask_onset_spin,
             "EEG code at mask onset in target slots, including catch sequences."),
            ("Catch slot", "catch_slot_onset_code", self.masking_catch_slot_onset_spin,
             "EEG code at an omitted target's scheduled onset in a catch sequence; "
             "separate from the catch condition's start code."),
        ):
            label = QLabel(title, markers_row)
            label.setBuddy(spin)
            label.setToolTip(tooltip)
            markers_layout.addWidget(label)
            spin.setObjectName(f"modifier_masking_{key}")
            spin.setRange(1, 255)
            spin.setAccessibleName(f"{title} EEG code")
            spin.setToolTip(f"{tooltip} {RESERVED_CODE_MESSAGE}")
            self.masking_event_triggers_checkbox.toggled.connect(spin.setEnabled)
            spin.valueChanged.connect(self._mark_dirty)
            markers_layout.addWidget(spin, 1)
        self.masking_event_triggers_checkbox.toggled.connect(self._mark_dirty)
        masking_form.addRow(markers_row)
        self.masking_sources_label = _label("", masking)
        self.masking_sources_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred,
        )
        self.masking_sources_button = QPushButton("Edit native sources…", masking)
        self.masking_sources_button.clicked.connect(self._edit_masking_sources)
        masking_form.addRow(self.masking_sources_label, self.masking_sources_button)
        timing_row = QWidget(masking)
        timing_layout = QHBoxLayout(timing_row)
        timing_layout.setContentsMargins(0, 0, 0, 0)
        self.masking_timing_label = _label("", timing_row)
        timing_layout.addWidget(self.masking_timing_label, 1)
        self.masking_defaults_button = QPushButton("Use source experiment timing…", timing_row)
        self.masking_defaults_button.clicked.connect(self._apply_masking_defaults)
        timing_layout.addWidget(self.masking_defaults_button)
        masking_form.addRow(timing_row)
        self.settings_stack.addWidget(masking)
        layout.addWidget(self.settings_stack, 1)
        self.instructions_button = QPushButton("Edit participant instructions…", settings)
        self.instructions_button.clicked.connect(self._edit_instructions)
        instruction_actions = QHBoxLayout()
        instruction_actions.addWidget(self.instructions_button)
        self.screens_button = QPushButton("Edit activity screens…", settings)
        self.screens_button.clicked.connect(self._edit_modifier_screens)
        instruction_actions.addWidget(self.screens_button)
        instruction_actions.addStretch()
        layout.addLayout(instruction_actions)
        self.tabs.addTab(settings, "Activity settings")
        self.name_edit.textChanged.connect(self._mark_dirty)
        self.purpose_edit.textChanged.connect(self._mark_dirty)
        for setting_spin in (
            self.step_spin,
            self.minimum_spin,
            self.maximum_spin,
            self.duration_spin,
            self.study_duration,
        ):
            setting_spin.valueChanged.connect(self._mark_dirty)
        self.baseline_checkbox.toggled.connect(self.duration_spin.setEnabled)
        self.baseline_checkbox.toggled.connect(self._mark_dirty)
        self.study_mode.currentIndexChanged.connect(
            lambda index: self.study_duration.setEnabled(index == 1)
        )
        self.study_mode.currentIndexChanged.connect(self._mark_dirty)

    def _build_preview(self) -> None:
        page = QWidget(self.tabs)
        layout = QVBoxLayout(page)
        self.preview_phase = QComboBox(page)
        self.preview_phase.addItems(
            ["Before FPVS", "During FPVS", "After FPVS", "Session baseline"]
        )
        self.preview_phase.currentIndexChanged.connect(self._refresh_preview)
        layout.addWidget(self.preview_phase)
        self.preview_text = _label("", page)
        self.preview_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.preview_text)
        self.preview_grid_widget = QWidget(page)
        self.preview_grid = QGridLayout(self.preview_grid_widget)
        self.preview_images: list[QPushButton] = []
        for index in range(8):
            button = QPushButton(self.preview_grid_widget)
            button.setCheckable(True)
            button.setMinimumHeight(100)
            button.setIconSize(QSize(96, 76))
            button.clicked.connect(self._preview_selection_changed)
            self.preview_grid.addWidget(button, index // 4, index % 4)
            self.preview_images.append(button)
        layout.addWidget(self.preview_grid_widget, 1)
        self.preview_endpoint = QLineEdit(page)
        self.preview_endpoint.setPlaceholderText("Type an example final number")
        layout.addWidget(self.preview_endpoint)
        self.preview_submit = QPushButton("Submit preview response", page)
        self.preview_submit.clicked.connect(self._submit_preview)
        layout.addWidget(self.preview_submit, 0, Qt.AlignmentFlag.AlignHCenter)
        self.preview_result = _label(
            "Preview only. No session seed or participant data is used.", page
        )
        layout.addWidget(self.preview_result)
        self.tabs.addTab(page, "Try activity")

    def _build_masking_catch_settings(self) -> None:
        page = QWidget(self.tabs)
        layout = QVBoxLayout(page)
        self.masking_catch_checkbox = QCheckBox(
            "Add one automatic catch trial per variant block", page,
        )
        self.masking_catch_checkbox.setObjectName("modifier_masking_catch_enabled")
        layout.addWidget(self.masking_catch_checkbox)
        form = QFormLayout()
        self.masking_catch_trigger_spin = StimulusCodeSpinBox(page)
        self.masking_catch_trigger_spin.setObjectName("modifier_masking_catch_trigger")
        self.masking_catch_trigger_spin.setAccessibleName("Catch EEG code")
        form.addRow("Catch EEG code", self.masking_catch_trigger_spin)
        layout.addLayout(form)
        self.masking_catch_help = _label(
            "For a visible catch condition, use Setup → Conditions → Add Catch Condition. "
            "These controls manage automatic extra sequences for existing projects; a visible "
            "catch condition is independent of this checkbox.\n\n"
            "Adds one full-length target-absent sequence at a random position in each variant "
            "block, using a randomly selected SOA from that block. Masks and base stimuli remain."
            "\n\nAll SOAs in the same variant must use matching catch settings and code. "
            "Use a code distinct from ordinary conditions and other variants. Other modifiers "
            "are not changed automatically."
            "\n\nEdit instructions to explain that targets may be absent. Enabling catches "
            "does not rewrite participant instructions. PAS 'No experience' scores a correct "
            "rejection; the four-choice identity response remains unscored on catch trials.", page,
        )
        layout.addWidget(self.masking_catch_help)
        layout.addStretch()
        self.masking_catch_checkbox.toggled.connect(self.masking_catch_trigger_spin.setEnabled)
        self.masking_catch_checkbox.toggled.connect(self._mark_dirty)
        self.masking_catch_trigger_spin.valueChanged.connect(self._mark_dirty)
        self.masking_catch_tab_index = self.tabs.addTab(page, "Catch trials")
        self.tabs.setTabVisible(self.masking_catch_tab_index, False)

    def _mark_dirty(self, *_args: object) -> None:
        if not self._loading:
            self._fields_dirty = True
            self._refresh_apply_target()

    def _save_fields(self) -> bool:
        if self._selected_id is None or not self._fields_dirty:
            return True
        existing = self._definitions[self._selected_id]
        try:
            definition = existing.model_copy(deep=True)
            definition.modifier.name = self.name_edit.text().strip()
            definition.modifier.description = self.purpose_edit.text().strip()
            if existing.modifier.kind == ConditionModifierKind.BACKWARD_COUNTING:
                baseline_id = definition.modifier.baseline_task_id
                new_baseline = self.baseline_checkbox.isChecked() and baseline_id is None
                if self.baseline_checkbox.isChecked() and baseline_id is None:
                    baseline = create_backward_counting_baseline_task(
                        task_id=f"{self._selected_id}-baseline",
                        link_id=f"{self._selected_id}-baseline",
                    )
                    definition.task_modules.append(baseline)
                    definition.modifier.baseline_task_id = baseline.task_id
                elif not self.baseline_checkbox.isChecked() and baseline_id is not None:
                    definition.task_modules = [
                        task for task in definition.task_modules if task.task_id != baseline_id
                    ]
                    definition.modifier.baseline_task_id = None
                for task in definition.task_modules:
                    config = task.backward_counting
                    if config is None:
                        continue
                    for key, attribute, value in (
                        ("step", "subtraction_step", self.step_spin.value()),
                        ("minimum", "start_min", self.minimum_spin.value()),
                        ("maximum", "start_max", self.maximum_spin.value()),
                    ):
                        if value != self._loaded_controls.get(key) or (
                            new_baseline and config.role == BackwardCountingRole.BASELINE
                        ):
                            setattr(config, attribute, value)
                    if config.role == BackwardCountingRole.BASELINE:
                        if (self.duration_spin.value() != self._loaded_controls.get("baseline")
                                or new_baseline):
                            config.duration_seconds = self.duration_spin.value()
                        config.instructions = self._baseline_instructions
                        config.endpoint_prompt = self._baseline_endpoint_prompt
                    else:
                        if self._instructions[0] != self._loaded_instructions[0]:
                            config.instructions = self._instructions[0]
                        if self._instructions[1] != self._loaded_instructions[1]:
                            config.endpoint_prompt = self._instructions[1]
            elif existing.modifier.kind == ConditionModifierKind.MASKING:
                settings = definition.modifier.masking
                assert settings is not None
                values = settings.model_dump()
                for key, spin in self.masking_timing_spins.items():
                    if spin.value() != self._loaded_controls.get(key):
                        values[key] = spin.value()
                for index, spin in enumerate(self.masking_background_spins):
                    if spin.value() != self._loaded_controls.get(f"background_{index}"):
                        background = list(values["background_rgb"])
                        background[index] = spin.value()
                        values["background_rgb"] = tuple(background)
                values["catch_trial"] = (
                    {"trigger_code": self.masking_catch_trigger_spin.value()}
                    if self.masking_catch_checkbox.isChecked() else None
                )
                markers = None
                if self.masking_event_triggers_checkbox.isChecked():
                    try:
                        markers = MaskingEventTriggers(
                            mask_onset_code=self.masking_mask_onset_spin.value(),
                            catch_slot_onset_code=self.masking_catch_slot_onset_spin.value(),
                        )
                    except ValidationError as error:
                        message = error.errors(include_url=False)[0]["msg"]
                        raise ValueError(message.removeprefix("Value error, ")) from error
                values["event_triggers"] = markers
                definition.modifier.masking = MaskingSettings.model_validate(values)
            else:
                kwargs = {}
                if self._instructions[0] is not None:
                    kwargs["study_instructions"] = self._instructions[0]
                if self._instructions[1] is not None:
                    kwargs["recognition_instructions"] = self._instructions[1]
                generated = create_image_memory_modifier(
                    modifier_id=self._selected_id,
                    target_images=self._target_images,
                    foil_images=self._foil_images,
                    recognition_target_images=self._recognition_targets or None,
                    study_duration_seconds=(
                        self.study_duration.value() if self.study_mode.currentIndex() == 1 else None
                    ),
                    **kwargs,
                )
                for task, generated_task in zip(
                    (self._study_module(definition), self._recognition_module(definition)),
                    (self._study_module(generated), self._recognition_module(generated)),
                    strict=True,
                ):
                    if not task.steps:
                        task.steps = generated_task.steps
                        continue
                    if not generated_task.steps:
                        continue
                    original, updated = task.steps[0], generated_task.steps[0]
                    fields: tuple[str, ...] = ("text", "items")
                    if task.task_id in definition.modifier.pre_task_ids:
                        fields += ("kind",)
                        if (self.study_duration.value() != self._loaded_controls.get("study")
                                or self.study_mode.currentIndex()
                                != self._loaded_controls.get("study_mode")):
                            fields += ("continue_key", "duration_seconds")
                    # Keep authored fonts, geometry, submission labels and response settings.
                    item_by_id = {item.item_id: item for item in original.items}
                    updated.items = [
                        item_by_id[item.item_id].model_copy(update={"image_path": item.image_path})
                        if item.item_id in item_by_id
                        else item
                        for item in updated.items
                    ]
                    task.steps[0] = original.model_copy(
                        update={field: getattr(updated, field) for field in fields},
                        deep=True,
                    )
            definitions = dict(self._definitions)
            definitions[self._selected_id] = ModifierDefinition.model_validate(
                definition.model_dump(),
            )
            settings = definition.modifier.masking
            if settings is not None and any(
                value != self._loaded_controls.get(key)
                for key, value in self._masking_marker_controls().items()
            ):
                for key, other in definitions.items():
                    other_settings = other.modifier.masking
                    if other_settings is None or other_settings.variant != settings.variant:
                        continue
                    updated_definition = other.model_copy(deep=True)
                    assert updated_definition.modifier.masking is not None
                    updated_definition.modifier.masking.event_triggers = (
                        settings.event_triggers.model_copy(deep=True)
                        if settings.event_triggers is not None else None
                    )
                    definitions[key] = updated_definition
            self._definitions = definitions
        except ValueError as error:
            self._show_error(error)
            return False
        self._fields_dirty = False
        self._snapshot_controls()
        return True

    def _snapshot_controls(self) -> None:
        self._loaded_controls = {
            "step": self.step_spin.value(), "minimum": self.minimum_spin.value(),
            "maximum": self.maximum_spin.value(), "baseline": self.duration_spin.value(),
            "study": self.study_duration.value(), "study_mode": self.study_mode.currentIndex(),
            **{key: spin.value() for key, spin in self.masking_timing_spins.items()},
            **{f"background_{index}": spin.value()
               for index, spin in enumerate(self.masking_background_spins)},
            **self._masking_marker_controls(),
        }
        self._loaded_instructions = self._instructions

    def _masking_marker_controls(self) -> dict[str, int]:
        return {
            "event_markers_enabled": int(self.masking_event_triggers_checkbox.isChecked()),
            "mask_onset_code": self.masking_mask_onset_spin.value(),
            "catch_slot_onset_code": self.masking_catch_slot_onset_spin.value(),
        }

    def _sequence(self) -> list[SequencePage]:
        questions = {
            phase: {task.task_id for task in self._question_tasks(phase)} for phase in TaskPhase
        }
        try:
            # The opening snapshot is already validated and has no staged changes.
            project = self._project if self._page is None else self._build_project()
        except ValueError as error:
            # A partial activity can still be corrected in its settings.
            self._show_error(error)
            project = self._project
        pages = sequence(project, self._condition_id, questions)
        displayed = {page.key for page in pages}
        for key, definition in self._definitions.items():
            if key in displayed:
                continue
            if self._condition_id in self._scopes[key] or (
                not self._scopes[key] and key not in self._original_definitions
            ):
                pages.append(SequencePage(
                    key, definition.modifier.name,
                    "Review settings" if self._scopes[key] else "Not assigned",
                    TaskPhase.POST_CONDITION,
                ))
        return pages

    def _refresh_list(
        self, selected_id: str | None = None, *, question_id: str | None = None,
        selected_task_id: str | None = None,
    ) -> None:
        pages = self._sequence()
        previous = self._page
        if selected_task_id:
            previous = next(
                (p for p in pages if p.key == selected_id and p.module is not None
                 and p.module.task_id == selected_task_id
                 and (not question_id or p.page_id == question_id)),
                previous,
            )
        with QSignalBlocker(self.modifier_list):
            self.modifier_list.populate(pages, selected_id, previous)
        self._selected_id = None
        self._select_item(self.modifier_list.currentItem(), None)

    def prepare_review(
        self, *, page: SequencePage | None, phase: TaskPhase | None, action: str,
    ) -> None:
        """Resolve the clicked screen against this new draft before opening any child."""
        if action == "screen":
            if page is None:
                return
            for row in range(self.modifier_list.count()):
                item = self.modifier_list.item(row)
                candidate = item.data(PAGE)
                if isinstance(candidate, SequencePage) and candidate.identity == page.identity:
                    self.modifier_list.setCurrentItem(item)
                    return
            self._set_status("This screen has changed. Select a screen in the current sequence.")
            return

        def begin() -> None:
            if not self.isVisible():
                return
            kinds = {
                "yes_no": "yes_no", "text": "short_text", "choice": "multiple_choice",
                "single_choice": "single_choice", "rating": "rating",
            }
            if action == "instructions":
                self._edit_condition_instructions()
            elif action == "library":
                self._open_library()
            elif phase is not None and action in kinds:
                self._edit_questions(phase, add_question=True, kind=kinds[action])
            elif phase is not None and action in {"instruction", "words", "break", "custom"}:
                self._open_advanced(phase=phase, template=action)
            else:
                self._set_status("Choose Before or After to add a screen.")

        # The workspace must own the nested editor, including its cancel and focus paths.
        QTimer.singleShot(0, self, begin)

    def select_recall_question(self) -> None:
        """Focus the first post-stream question when entering from the AB stream editor."""
        if self._active_task is not None:
            self._active_task.finished.connect(self.select_recall_question)
            return
        for row in range(self.modifier_list.count()):
            item = self.modifier_list.item(row)
            page = item.data(PAGE)
            if (isinstance(page, SequencePage) and page.phase == TaskPhase.POST_CONDITION
                    and page.question is not None):
                self.modifier_list.setCurrentItem(item)
                return

    def _design_layout(self) -> None:
        """Edit one linked page without recreating its calibrated items or answers."""
        page, key = self._page, self._selected_id
        if (not page or not key or not page.module or not page.step or page.module.backward_counting
                or not self._save_fields()):
            return
        definition = self._definitions[key].model_copy(deep=True)
        module = next(t for t in definition.task_modules if t.task_id == page.module.task_id)
        step = next(s for s in module.steps if s.step_id == page.step.step_id)
        draft = step_to_draft(step)
        for option in [*draft.options, *(o for q in draft.questions for o in q.options)]:
            if option.image_path in self._asset_sources:
                option.source_path = self._asset_sources[option.image_path]
        try:
            from fpvs_studio.gui.screen_designer import edit_screen

            edited = edit_screen(
                self._document.project_root, draft, self, page=page.page_id, appearance_only=True,
            )
            if edited is None:
                return
            step.screen_designs = edited.screen_designs
            candidate = ModifierDefinition.model_validate(definition.model_dump())
            if candidate.modifier.kind == ConditionModifierKind.IMAGE_MEMORY:
                validate_image_memory_definition(candidate, allow_incomplete=True)
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            self._show_error(error)
            return
        self._definitions[key] = candidate
        self._refresh_list(key)

    def _try_screen(self) -> None:
        try:
            self.desk.preview()
        except (ImportError, ValueError, OSError, RuntimeError) as error:
            self._show_error(error)

    def _edit_current(self) -> None:
        if self._active_task or not self._page:
            return
        page = self._page
        if page.key == STREAM:
            self.desk.return_button.setFocus()
        elif self._selected_questions:
            self._edit_questions(self._question_phase)
        elif self._selected_id is None:
            self._open_advanced()
        elif self._definitions[self._selected_id].modifier.kind == (
            ConditionModifierKind.BACKWARD_COUNTING
        ):
            self._edit_instructions()
            if self._save_fields():
                self._refresh_list(page.key)
        elif page.step is None:
            self.tabs.setCurrentIndex(1)
        else:
            self._edit_modifier_screens()

    def _draft_condition(self) -> Condition:
        return next(c for c in self._project.conditions if c.condition_id == self._condition_id)

    def _edit_condition_instructions(self) -> None:
        condition = self._draft_condition()
        dialog = ParticipantInstructionsDialog(
            condition_name=condition.name, instructions=condition.instructions, parent=self,
        )
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            text = dialog.text_edit.toPlainText()
        finally:
            dialog.deleteLater()
        if condition.instructions != text:
            condition.instructions = text
            self._refresh_apply_target()
            self._present_page()

    def _present_page(self) -> None:
        if self._page is None or self._active_task is not None:
            return
        activity = next((
            self._definitions[key] for key, scope in self._scopes.items()
            if self._condition_id in scope
        ), None)
        if self._page.key == STREAM:
            if activity and activity.modifier.masking:
                hint = "Select a masking screen to edit its sources in Activity settings."
            elif self._draft_condition().attentional_blink:
                hint = "Edit the target sequence in Conditions."
            else:
                hint = "Edit sources in Conditions and presentation rates in Timing."
            self.scope_label.setText(hint)
        self.desk.present(
            self._page, self._project, self._condition_id, activity, self._document.project_root,
            self._asset_sources, partial(self._run_job, image_preview=True), self.try_button,
        )

    def _select_item(
        self, current: QListWidgetItem | None, previous: QListWidgetItem | None
    ) -> None:
        if not current or not isinstance(current.data(PAGE), SequencePage):
            return
        changed = self._fields_dirty
        if not self._save_fields():
            if previous is not None:
                with QSignalBlocker(self.modifier_list):
                    self.modifier_list.setCurrentItem(previous)
            return
        page = cast(SequencePage, current.data(PAGE))
        if changed:
            with QSignalBlocker(self.modifier_list):
                self.modifier_list.populate(self._sequence(), page.key, page)
            page = cast(SequencePage, self.modifier_list.currentItem().data(PAGE))
        self._page = page
        key = page.key
        self._selected_questions = key in {_PRE_QUESTIONS_KEY, _QUESTIONS_KEY}
        self._question_phase = page.phase or TaskPhase.POST_CONDITION
        self._selected_id = key if key in self._definitions else None
        activity = self._selected_id is not None
        stream = key == STREAM
        self.title_label.setText(page.title)
        self.rule_label.setText(page.rules)
        self.rule_label.setVisible(not stream)
        self.edit_questions_button.setVisible(not stream)
        self.edit_questions_button.setText(
            "Edit question" if self._selected_questions else
            "Edit instructions" if page.module and page.module.backward_counting else
            "Edit screen" if page.step else "Activity settings" if activity else "Custom tasks"
        )
        self.try_button.setVisible(page.step is not None)
        self.design_button.setVisible(bool(
            activity and page.step and page.module and not page.module.backward_counting
        ))
        self.copy_button.hide()
        self.scope_button.setVisible(activity)
        self.save_button.setVisible(activity)
        self.save_button.setEnabled(activity and self._fpvs_root is not None)
        self.save_button.setToolTip(
            "" if self._fpvs_root is not None else "Choose an FPVS Studio Root Folder in Settings."
        )
        self.remove_button.setVisible(activity or self._selected_questions)
        self.remove_button.setEnabled(activity or self._selected_questions)
        self.remove_button.setText("Remove question set" if self._selected_questions
                                   else "Remove activity")
        self.remove_button.setToolTip(
            "Remove this complete set from this condition. Edit questions to remove a single item."
            if self._selected_questions else
            "Remove this activity and all its linked screens from this condition."
        )
        self.description_label.hide()
        self.question_flow_label.hide()
        self.question_flow_label.clear()
        with QSignalBlocker(self.tabs):
            if activity:
                self._ensure_activity_tabs()
            self.tabs.setCurrentIndex(0)
            self.tabs.tabBar().setVisible(activity)
        if not activity:
            if page.module:
                before = page.phase == TaskPhase.PRE_CONDITION
                timing = "Before" if before else "After"
                names = [
                    condition.name for condition in self._project.conditions
                    if any(binding.task_id == page.module.task_id for binding in (
                        condition.pre_task_bindings if before else condition.post_task_bindings
                    ))
                ]
                target = names[0] if len(names) == 1 else f"{len(names)} conditions"
                self.scope_label.setText(f"{timing} the stream  ·  {target}")
                self.scope_label.setToolTip(
                    f"{timing}, outside the FPVS stream.\n" + "\n".join(names),
                )
                if page.module.name not in {
                    f"{timing}-condition Questions", "Post-condition Questions",
                }:
                    self.question_flow_label.setText(page.module.name)
                    self.question_flow_label.show()
            elif not stream:
                self.scope_label.setText(page.timing)
            self._refresh_details()
            self._present_page()
            return
        definition = self._definitions[cast(str, self._selected_id)]
        self._loading = True
        with QSignalBlocker(self.preview_phase):
            self.preview_phase.setCurrentIndex(
                3 if page.module and page.module.task_id == definition.modifier.baseline_task_id
                else 2 if page.phase == TaskPhase.POST_CONDITION else 0
            )
        self.name_edit.setText(definition.modifier.name)
        self.purpose_edit.setText(definition.modifier.description)
        self.purpose_edit.setToolTip(definition.modifier.description)
        is_counting = definition.modifier.kind == ConditionModifierKind.BACKWARD_COUNTING
        is_masking = definition.modifier.kind == ConditionModifierKind.MASKING
        self.settings_stack.setCurrentIndex(0 if is_counting else 2 if is_masking else 1)
        self.tabs.setTabVisible(self.masking_catch_tab_index, is_masking)
        self.screens_button.setVisible(not is_counting)
        self.instructions_button.setVisible(not is_masking)
        if is_counting:
            start = next(
                task
                for task in definition.task_modules
                if task.backward_counting
                and task.backward_counting.role == BackwardCountingRole.LOAD_START
            )
            config = start.backward_counting
            assert config is not None
            baseline = next(
                (
                    task.backward_counting
                    for task in definition.task_modules
                    if task.task_id == definition.modifier.baseline_task_id
                ),
                None,
            )
            self.step_spin.setValue(config.subtraction_step)
            self.minimum_spin.setValue(config.start_min)
            self.maximum_spin.setValue(config.start_max)
            self.baseline_checkbox.setChecked(baseline is not None)
            self.duration_spin.setValue(baseline.duration_seconds if baseline else 120)
            self.duration_spin.setEnabled(baseline is not None)
            self._instructions = (config.instructions, config.endpoint_prompt)
            self._baseline_instructions = baseline.instructions if baseline else None
            self._baseline_endpoint_prompt = baseline.endpoint_prompt if baseline else None
        elif is_masking:
            settings = definition.modifier.masking
            assert settings is not None
            for key, spin in self.masking_timing_spins.items():
                spin.setValue(getattr(settings, key))
            for spin, channel in zip(
                self.masking_background_spins, settings.background_rgb, strict=True,
            ):
                spin.setValue(channel)
            catch = settings.catch_trial
            self.masking_catch_trigger_spin.setValue(
                catch.trigger_code if catch is not None
                else {"color": 10, "faces": 11, "number": 12}[settings.variant]
            )
            self.masking_catch_checkbox.setChecked(catch is not None)
            self.masking_catch_trigger_spin.setEnabled(catch is not None)
            markers = settings.event_triggers
            marker_codes = markers if markers is not None else MaskingEventTriggers()
            self.masking_mask_onset_spin.setValue(marker_codes.mask_onset_code)
            self.masking_catch_slot_onset_spin.setValue(marker_codes.catch_slot_onset_code)
            self.masking_event_triggers_checkbox.setChecked(markers is not None)
            self.masking_mask_onset_spin.setEnabled(markers is not None)
            self.masking_catch_slot_onset_spin.setEnabled(markers is not None)
            self.masking_event_triggers_checkbox.setText(
                f"{settings.variant.title()} event markers",
            )
            self.masking_event_triggers_checkbox.setToolTip(
                f"Applies to all {settings.variant.title()} SOAs and catch conditions in this "
                "project. Enables target, mask and omitted-target EEG markers. Target onset "
                "uses the project oddball code "
                f"({self._project.settings.triggers.oddball_trigger_code}). "
                "Other settings and variants are preserved."
            )
            self._refresh_masking_sources(settings)
        else:
            study = self._study_module(definition)
            recognition = self._recognition_module(definition)
            step = study.steps[0]
            self._target_images = [
                MemoryImage(image_id=item.item_id, image_path=item.image_path)
                for item in step.items
                if item.image_path is not None
            ]
            recognition_items = recognition.steps[0].items if recognition.steps else []
            self._recognition_targets = [
                MemoryImage(image_id=item.item_id, image_path=item.image_path)
                for item in recognition_items
                if item.correct and item.image_path is not None
            ]
            self._foil_images = [
                MemoryImage(image_id=item.item_id, image_path=item.image_path)
                for item in recognition_items
                if not item.correct and item.image_path is not None
            ]
            self.study_mode.setCurrentIndex(0 if step.duration_seconds is None else 1)
            self.study_duration.setValue(step.duration_seconds or 10)
            self.study_duration.setEnabled(step.duration_seconds is not None)
            self._instructions = (
                step.text,
                recognition.steps[0].text
                if recognition.steps
                else "Select the four images you studied, then press Submit.",
            )
            self._refresh_image_lists()
        self._loading = False
        self._fields_dirty = False
        self._snapshot_controls()
        self._refresh_details()
        self._present_page()

    @staticmethod
    def _study_module(definition: ModifierDefinition) -> TaskModule:
        return next(
            task
            for task in definition.task_modules
            if task.task_id in definition.modifier.pre_task_ids
        )

    @staticmethod
    def _recognition_module(definition: ModifierDefinition) -> TaskModule:
        return next(
            task
            for task in definition.task_modules
            if task.task_id in definition.modifier.post_task_ids
        )

    def _refresh_apply_target(self) -> None:
        condition = self._draft_condition()
        original = self._document.get_condition(self._condition_id)
        edited = original is not None and condition.instructions != original.instructions
        affected = {self._condition_id} if edited else set()
        affected.update(self._question_affected)
        if (
            self._masking_timing_edited
            or self.project_style != self._document.project.participant_style
        ):
            affected.update(condition.condition_id for condition in self._project.conditions)
        for key in self._original_definitions.keys() | self._definitions.keys():
            before = set(self._original_scopes.get(key, []))
            after = set(self._scopes.get(key, []))
            definition_changed = (
                self._definitions.get(key) != self._original_definitions.get(key)
                or (key == self._selected_id and self._fields_dirty)
            )
            affected.update(before | after if definition_changed else before ^ after)
        self.apply_button.setText(
            f"Apply to {len(affected)} {'condition' if len(affected) == 1 else 'conditions'}"
            if affected else "Apply"
        )
        self.desk.return_button.setText(
            "Apply and return to condition" if affected else "Return to condition"
        )

    def _refresh_details(self) -> None:
        self._refresh_apply_target()
        if self._selected_id is None:
            return
        definition = self._definitions[self._selected_id]
        modifier = definition.modifier
        description = modifier.description
        self.description_label.setText(
            description if len(description) <= 220 else description[:217] + "…"
        )
        self.description_label.setVisible(bool(description))
        self.description_label.setToolTip(description)
        count = len(self._scopes[self._selected_id])
        self.copy_button.setVisible(
            count > 1 and self._condition_id in self._scopes[self._selected_id]
        )
        self.scope_label.setText(
            f"{modifier.name}  ·  Shared by {count} conditions"
            if count > 1 else modifier.name if count else "Not assigned. Choose a condition."
        )
        names = [
            condition.name
            for condition in self._project.conditions
            if condition.condition_id in self._scopes[self._selected_id]
        ]
        self.scope_label.setToolTip("\n".join([modifier.name, *names]))
        step = self._page.step if self._page else None
        timed_scene = (
            modifier.kind == ConditionModifierKind.MASKING and step is not None
            and step.duration_seconds is not None and step.continue_key is None
        )
        self.design_button.setText("Design preview" if timed_scene else "Design layout")
        self.design_button.setToolTip(
            "This timed screen uses its calibrated position during playback. "
            "Use Edit screen to change it." if timed_scene else
            "Change the layout for all assigned conditions. "
            "Use Make independent to edit only this condition."
            if count > 1 else "Edit the layout for this screen."
        )
        if modifier.kind == ConditionModifierKind.BACKWARD_COUNTING:
            phase_copy = (
                f"Count for {self.duration_spin.value():g} seconds, then report the final number. "
                "Once before the first FPVS stream."
                if self.baseline_checkbox.isChecked()
                else "No counting baseline requested.",
                f"Show a random starting number from {self.minimum_spin.value()} to "
                f"{self.maximum_spin.value()}. Subtract {self.step_spin.value()} each time.",
                "Count silently while watching the images. The counting interval ends "
                "when the FPVS images disappear.",
                "Type the final number immediately after the stream, then continue.",
            )
            self.recorded_label.setText(
                "Starting and final numbers, subtraction step, interval duration, "
                "estimated steps and counting rate, and available baseline comparison. "
                "The estimate does not verify arithmetic accuracy."
            )
        elif modifier.kind == ConditionModifierKind.MASKING:
            settings = modifier.masking
            assert settings is not None
            catch_enabled = self.masking_catch_checkbox.isChecked()
            phase_copy = (
                "No separate baseline.",
                "Instructions and two-second fixation before each experiment variant.",
                "Brief target followed by a mask at "
                f"{self.masking_timing_spins['soa_ms'].value():g} ms SOA. "
                "The same target repeats throughout the run. "
                + ("One extra target-absent catch per variant block." if catch_enabled else ""),
                "Visibility → target identity → frequency → self-paced break and fixation.",
            )
            self.recorded_label.setText(
                "Realized frame timing, target identity, selected answers, "
                "identity correctness and response times. "
                + ("Catch trials use PAS to score absence; identity is unscored."
                   if catch_enabled else "Native source properties are retained.")
            )
            self._refresh_masking_sources(settings)
        else:
            study_key = self._study_module(definition).steps[0].continue_key or "space"
            phase_copy = (
                "No session baseline.",
                "Study four target images. "
                + (
                    f"Press {study_key.title()} when ready."
                    if self.study_mode.currentIndex() == 0
                    else f"Shown for {self.study_duration.value():g} seconds."
                ),
                "Keep the four targets in mind while watching the unchanged FPVS stream.",
                "Choose exactly four of eight images and Submit. Choices can be revised.",
            )
            self.recorded_label.setText(
                "Target and foil identities, presentation order, selected images, "
                "response time, target hits out of four and exact-set correctness."
            )
        for label, text in zip(self.workflow_labels, phase_copy, strict=True):
            label.setText(text)
        self._refresh_preview()

    def _refresh_masking_sources(self, settings: MaskingSettings) -> None:
        masks = len(settings.mask_visuals) if settings.mask_visuals else len(settings.base_visuals)
        self.masking_sources_label.setText(
            f"{len(settings.base_visuals)} base · "
            f"{len(settings.target_visuals)} target · {masks} mask"
        )
        assigned = set(self._scopes.get(self._selected_id or "", [])) or {self._condition_id}
        conditions = [item for item in self._project.conditions if item.condition_id in assigned]
        rates = sorted({effective_condition_base_hz(self._project, item) for item in conditions})
        rate_text = (
            f"{rates[0]:g} Hz" if len(rates) == 1 else "frequency varies by condition"
        )
        self.masking_timing_label.setText(
            f"Assigned conditions: {rate_text}; target every "
            f"{self._project.settings.protocol.oddball_every_n} items."
        )
        self.masking_timing_label.setToolTip(
            "Source: 5 Hz, "
            "40 cycles/run, three randomized SOA triplets. Native sources replace "
            "ordinary condition pools while Masking is assigned."
        )

    def _edit_masking_sources(self) -> None:
        if self._selected_id is None or not self._save_fields():
            return
        definition = self._definitions[self._selected_id]
        settings = definition.modifier.masking
        assert settings is not None
        dialog = MaskingSourceDialog(
            settings, project_root=self._document.project_root,
            task_id=definition.modifier.pre_task_ids[0], parent=self,
            answers={item.item_id: item.text or item.item_id
                     for task in definition.task_modules for step in task.steps
                     if step.step_id == "masking-identification" for item in step.items
                     if item.selectable},
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if settings.variant == "color":
            previous_colors = {visual.visual_id: visual.rgb for visual in settings.target_visuals}
            changed_colors = {
                visual.visual_id: visual.rgb for visual in dialog.settings.target_visuals
                if visual.visual_id in previous_colors
                and visual.rgb != previous_colors[visual.visual_id]
            }
            for task in definition.task_modules:
                for step in task.steps:
                    if step.step_id == "masking-identification":
                        for item in step.items:
                            if item.item_id in changed_colors:
                                item.color_rgb = changed_colors[item.item_id]
        definition.modifier.masking = dialog.settings
        self._asset_sources.update(dialog.asset_sources)
        self._refresh_details()
        self._refresh_list(self._selected_id)
        self._set_status(
            "Native sources updated in the draft. Matching color answer swatches follow changed "
            "target colors."
            if settings.variant == "color" else
            "Native sources updated in the draft."
        )

    def _apply_masking_defaults(self) -> None:
        if not self._save_fields():
            return
        answer = QMessageBox.question(
            self, "Use source experiment timing",
            "Set shared timing to 5 Hz, a target every five items and three repeats? "
            "This disables fixation changes across the project. Masking runs use 40 cycles. "
            "Custom frequencies, durations and presentation counts still take priority. "
            "These changes remain pending until Apply.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._project = apply_masking_timing_defaults(self._build_project())
        self._masking_timing_edited = True
        self._refresh_list(self._selected_id)
        self._set_status("Apply to use this timing across the experiment.")

    def _tab_changed(self, *_args: object) -> None:
        if self._loading:
            return
        changed = self._fields_dirty
        if self._save_fields():
            if changed and self._page:
                with QSignalBlocker(self.modifier_list):
                    self.modifier_list.populate(self._sequence(), self._page.key, self._page)
                    self._page = self.modifier_list.currentItem().data(PAGE)
            self._refresh_details()
            if self.tabs.currentIndex() == 0:
                self._present_page()
            elif (
                self.tabs.currentIndex() in (1, 2)
                and self._selected_id is not None
                and self.settings_stack.currentIndex() == 1
            ):
                self._request_thumbnails()

    def _choose_conditions(self) -> None:
        if self._selected_id is None or not self._save_fields():
            return
        conflicts = {
            condition_id: self._definitions[key].modifier.name
            for key, ids in self._scopes.items()
            if key != self._selected_id
            for condition_id in ids
        }
        dialog = ModifierScopeDialog(
            self._project,
            selected_ids=self._scopes[self._selected_id],
            conflicts=conflicts,
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._scopes[self._selected_id] = dialog.condition_ids
            self._refresh_list(self._selected_id)
            self._set_status(
                "Condition assignments changed in this draft. Review and Apply to keep them."
            )

    def _remove_selected(self) -> None:
        if self._selected_questions:
            project = self._project
            remove = (remove_pre_questionnaire if self._question_phase == TaskPhase.PRE_CONDITION
                      else remove_post_questionnaire)
            if self._page is None or self._page.module is None:
                return
            project = remove(project, self._page.module.task_id, [self._condition_id])
            self._project = project
            self._question_affected = changed_task_conditions(
                self._document.project, self._project,
            )
            self._refresh_list()
            self._set_status(
                "Question set removed from this condition.",
            )
            return
        if self._selected_id is None:
            return
        key = self._selected_id
        self._scopes[key] = [
            condition_id for condition_id in self._scopes[key]
            if condition_id != self._condition_id
        ]
        if not self._scopes[key]:
            del self._definitions[key]
            del self._scopes[key]
        self._fields_dirty = False
        self._selected_id = None
        self._refresh_list()
        self._set_status("")

    def _convert_counting(self) -> None:
        answer = QMessageBox.question(
            self,
            "Convert existing counting",
            "Group the existing typed counting tasks into one modifier, preserving their "
            "saved numbers, duration and instructions? The baseline will run once when the "
            "selected session includes a counting condition. A no-load-only test will have "
            "no counting baseline. This conversion remains a draft until Apply.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._adopt_typed_counting()
        for modifier in self._project.condition_modifiers:
            if modifier.modifier_id in self._definitions:
                continue
            owned = {*modifier.pre_task_ids, *modifier.post_task_ids, modifier.baseline_task_id}
            definition = ModifierDefinition(
                modifier=modifier,
                task_modules=[task for task in self._project.task_modules if task.task_id in owned],
            )
            self._definitions[modifier.modifier_id] = definition
            self._scopes[modifier.modifier_id] = modifier_condition_ids(
                self._project,
                modifier.modifier_id,
            )
            self._original_definitions[modifier.modifier_id] = definition.model_copy(deep=True)
            self._original_scopes[modifier.modifier_id] = self._scopes[modifier.modifier_id][:]
        self._refresh_list()
        self.convert_button.setVisible(not self._definitions)
        self._set_status(
            "Existing counting grouped in the draft. Saved settings are retained; Apply commits "
            "the reviewed baseline scope."
            if self._definitions
            else "These counting tasks use a custom arrangement. "
            "Edit them under Existing custom tasks."
        )

    def _copy_for_condition(self) -> None:
        if self._selected_id is None or not self._save_fields():
            return
        original_id = self._selected_id
        definition = self._definitions[original_id].model_copy(deep=True)
        staging = Path(self._staging.name)
        sources = dict(self._asset_sources)
        source_root = self._document.project_root

        def copied(value: object) -> None:
            clone = cast(ModifierDefinition, value)
            clone.modifier.name += " (condition copy)"
            if original_id in self._original_definitions:
                self._definitions[original_id] = self._original_definitions[original_id].model_copy(
                    deep=True,
                )
            for task in clone.task_modules:
                for path in task_image_references(task):
                    self._asset_sources[path] = staging / path
            for path in modifier_image_references(clone.modifier):
                self._asset_sources[path] = staging / path
            self._scopes[original_id] = [
                condition_id
                for condition_id in self._scopes[original_id]
                if condition_id != self._condition_id
            ]
            key = clone.modifier.modifier_id
            self._definitions[key] = clone
            self._scopes[key] = [self._condition_id]
            self._refresh_list(key)
            self._set_status(
                "This condition now has its own draft copy. Other conditions retain the original."
            )

        self._run_job(
            lambda: import_modifier_definition(
                staging, definition, source_root, asset_sources=sources
            ),
            copied,
            "Copying modifier settings and images into the draft…",
        )

    def _open_library(self) -> None:
        if not self._save_fields():
            return
        if self._fpvs_root is None:
            self._show_library([])
        else:
            root = self._fpvs_root
            self._run_job(
                lambda: list_modifier_presets(root),
                self._show_library,
                "Reading local modifier presets…",
            )

    def select_masking(self, variant: str) -> None:
        """Select the bound activity or prepare the same detached draft as Add activity."""
        self._add_common(variant)

    def _add_common(self, kind: str) -> None:
        if not self._save_fields():
            return
        desired = (ConditionModifierKind.BACKWARD_COUNTING if kind == "counting"
                   else ConditionModifierKind.IMAGE_MEMORY if kind == "memory"
                   else ConditionModifierKind.MASKING)
        for key, definition in self._definitions.items():
            if (definition.modifier.kind == desired and self._condition_id in self._scopes[key]
                    and (desired != ConditionModifierKind.MASKING
                         or definition.modifier.masking is not None
                         and definition.modifier.masking.variant == kind)):
                self._refresh_list(key)
                self.tabs.setCurrentIndex(1)
                return
        key = f"modifier-{uuid4().hex[:10]}"
        definition = (create_backward_counting_modifier(modifier_id=key) if kind == "counting"
                      else create_image_memory_modifier(modifier_id=key) if kind == "memory"
                      else create_masking_modifier(
                          modifier_id=key, variant=cast(Literal["color", "faces", "number"], kind),
                      ))
        self._add_definition(definition)
        self.tabs.setCurrentIndex(1)

    def _question_tasks(self, phase: TaskPhase) -> list[TaskModule]:
        if phase == TaskPhase.PRE_CONDITION:
            candidates = pre_questionnaires_for_condition(self._project, self._condition_id)
        else:
            condition = next(item for item in self._project.conditions
                             if item.condition_id == self._condition_id)
            modules = {task.task_id: task for task in self._project.task_modules}
            candidates = [modules[binding.task_id] for binding in condition.post_task_bindings
                          if binding.task_id in modules
                          and modules[binding.task_id].simple_post_questions]
        compatible = []
        for module in candidates:
            try:
                validate_question_editor_module(self._project, module, phase)
            except ValueError:
                continue
            compatible.append(module)
        return compatible

    def _edit_questions(
        self, phase: TaskPhase, *, add_question: bool = False, kind: str = "yes_no",
    ) -> None:
        if not self._save_fields():
            return
        tasks = self._question_tasks(phase)
        task_id = tasks[0].task_id if tasks else None
        page = self._page
        if (page and page.phase == phase and self._selected_questions and page.module
                and any(task.task_id == page.module.task_id for task in tasks)):
            task_id = page.module.task_id
        elif len(tasks) > 1:
            labels = [f"{index}. {task.name}" for index, task in enumerate(tasks, 1)]
            label, accepted = QInputDialog.getItem(
                self, "Before-condition Questions" if phase == TaskPhase.PRE_CONDITION
                else "After-condition Questions", "Question set", labels, 0, False,
            )
            if not accepted:
                return
            task_id = tasks[labels.index(label)].task_id
        try:
            dialog = PostQuestionsDialog(
                self._build_project(), project_root=self._document.project_root,
                condition_id=self._condition_id, task_id=task_id, phase=phase, parent=self,
            )
        except ValueError as error:
            self._show_error(error)
            return
        dialog.prepare_embedded(
            page.page_id if not add_question and page and page.question and page.module
            and page.phase == phase and page.module.task_id == task_id else None,
        )
        if add_question and (task_id is not None or kind != "yes_no"):
            dialog.add_question(kind, replace_initial=task_id is None)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted or dialog.project_result is None:
                return
            question = dialog.editor.question_list.currentItem()
            question_id = question.data(Qt.ItemDataRole.UserRole) if question else None
            question_task_id = dialog.result_task_id
            self._project = dialog.project_result
            self._question_affected = changed_task_conditions(
                self._document.project, self._project,
            )
        finally:
            dialog.deleteLater()
        self._refresh_list(
            _PRE_QUESTIONS_KEY if phase == TaskPhase.PRE_CONDITION else _QUESTIONS_KEY,
            question_id=question_id, selected_task_id=question_task_id,
        )
        self._set_status("")

    def _open_responses_folder(self) -> None:
        try:
            if not open_folder(self._document.project_root):
                raise ValueError("Couldn't open the project folder.")
        except (ValueError, OSError) as error:
            self._show_error(error)

    def _rebuild_responses(self) -> None:
        root = self._document.project_root

        def rebuilt(value: object) -> None:
            self._set_status(
                f"Responses rebuilt: {POST_CONDITION_RESPONSES_FILENAME}"
                if value is not None else "No saved question responses to rebuild.",
            )

        def rebuild() -> Path | None:
            try:
                return rebuild_post_condition_responses(root)
            except (ValueError, OSError, RuntimeError) as error:
                raise ValueError(
                    "Close post_condition_responses.csv in Excel, then rebuild responses. "
                    f"{error}"
                ) from error

        self._run_job(rebuild, rebuilt, "Rebuilding saved question responses…")

    def _show_library(self, value: object) -> None:
        presets = cast(list[ModifierPreset], value)
        dialog = ModifierLibraryDialog(
            presets,
            library_path=modifier_presets_dir(self._fpvs_root)
            if self._fpvs_root is not None
            else None,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.selection is None:
            return
        source, key = dialog.selection
        new_id = f"modifier-{uuid4().hex[:10]}"
        if source == "built-in":
            if key.startswith("masking-"):
                variant = cast(Literal["color", "faces", "number"], key.removeprefix("masking-"))
                self._add_definition(create_masking_modifier(modifier_id=new_id, variant=variant))
                self.tabs.setCurrentIndex(1)
                self._set_status(
                    "Masking added to the draft. Review native sources and use source experiment "
                    "timing when reproducing the original study."
                )
                return
            factory = (
                create_backward_counting_modifier
                if key == "backward-counting"
                else create_image_memory_modifier
            )
            self._add_definition(factory(modifier_id=new_id))
            return
        assert self._fpvs_root is not None
        root = self._fpvs_root
        staging = Path(self._staging.name)

        def import_preset() -> ModifierDefinition:
            preset = load_modifier_preset(root, key)
            definition = preset.definition.model_copy(deep=True)
            definition.modifier.name = preset.name
            definition.modifier.description = preset.description
            return import_modifier_definition(
                staging,
                definition,
                modifier_preset_root(root, key),
                modifier_id=new_id,
            )

        def imported(value: object) -> None:
            definition = cast(ModifierDefinition, value)
            for task in definition.task_modules:
                for path in task_image_references(task):
                    self._asset_sources[path] = staging / path
            for path in modifier_image_references(definition.modifier):
                self._asset_sources[path] = staging / path
            self._add_definition(definition)

        self._run_job(import_preset, imported, "Copying preset into the dialog draft…")

    def _add_definition(self, definition: ModifierDefinition) -> None:
        key = definition.modifier.modifier_id
        self._definitions[key] = definition
        occupied = any(self._condition_id in ids for ids in self._scopes.values())
        self._scopes[key] = [] if occupied else [self._condition_id]
        self._refresh_list(key)
        self._set_status(
            "This condition already has an activity. Choose another assignment or remove it."
            if occupied else ""
        )

    def _choose_images(self, targets: bool) -> None:
        if self._selected_id is None:
            return
        paths, _filter = QFileDialog.getOpenFileNames(
            self,
            "Choose four target images" if targets else "Choose four foil images",
            str(self._document.project_root),
            "Images (*.png *.jpg *.jpeg)",
        )
        if not paths:
            return
        if len(paths) != 4 or len(set(paths)) != 4:
            self._show_error(ValueError("Choose exactly four different image files."))
            return
        other_images = self._foil_images if targets else self._target_images
        other_paths = {self._asset_path(image.image_path).resolve() for image in other_images}
        if any(Path(path).resolve() in other_paths for path in paths):
            self._show_error(ValueError("Target and foil images must use different files."))
            return
        images = []
        recognition_targets = []
        revision = uuid4().hex[:8]
        for index, filename in enumerate(paths, start=1):
            source = Path(filename)
            self._thumbnail_icons.pop(str(source), None)
            image_id = f"{'target' if targets else 'foil'}-{index}"
            modifier = self._definitions[self._selected_id].modifier
            task_id = modifier.pre_task_ids[0] if targets else modifier.post_task_ids[0]
            filename = f"{image_id}-{revision}{source.suffix.lower()}"
            path = f"stimuli/task-assets/{task_id}/{filename}"
            images.append(MemoryImage(image_id=image_id, image_path=path))
            self._asset_sources[path] = source
            if targets:
                recognition_path = f"stimuli/task-assets/{modifier.post_task_ids[0]}/{filename}"
                recognition_targets.append(
                    MemoryImage(image_id=image_id, image_path=recognition_path)
                )
                self._asset_sources[recognition_path] = source
        if targets:
            self._target_images = images
            self._recognition_targets = recognition_targets
        else:
            self._foil_images = images
        self._refresh_image_lists()
        self._mark_dirty()
        self._request_thumbnails()

    def _asset_path(self, relative_path: str) -> Path:
        return self._asset_sources.get(relative_path, self._document.project_root / relative_path)

    def _refresh_image_lists(self) -> None:
        for image_list, images in (
            (self.target_list, self._target_images),
            (self.foil_list, self._foil_images),
        ):
            image_list.clear()
            for image in images:
                path = self._asset_path(image.image_path)
                item = QListWidgetItem(self._thumbnail_icons.get(str(path), QIcon()), path.name)
                item.setToolTip(str(path))
                image_list.addItem(item)

    def _request_thumbnails(self) -> None:
        paths = list(
            dict.fromkeys(
                self._asset_path(image.image_path)
                for image in [*self._target_images, *self._foil_images, *self._recognition_targets]
                if str(self._asset_path(image.image_path)) not in self._thumbnail_icons
            )
        )
        if not paths or self._active_task is not None:
            return

        def ready(value: object) -> None:
            for path, data in cast(dict[str, bytes], value).items():
                pixmap = QPixmap()
                pixmap.loadFromData(data)
                self._thumbnail_icons[path] = QIcon(pixmap)
            self._refresh_image_lists()
            self._refresh_preview()
            self._set_status("")
            if self.tabs.currentIndex() == 0:
                self._present_page()

        self._run_job(lambda: _read_preview_thumbnails(paths), ready, "Preparing image previews…")

    def _edit_instructions(self) -> None:
        dialog = WorkspaceDialog(self)
        dialog.setWindowTitle("Participant instructions")
        dialog.setMinimumSize(680, 440)
        layout = QVBoxLayout(dialog)
        counting = self.settings_stack.currentIndex() == 0
        if counting:
            dialog.setMinimumHeight(600)
        layout.addWidget(
            _label(
                "The starting number and subtraction step are supplied automatically. "
                "Leave blank to use the standard instructions."
                if counting
                else "Edit the study and recognition prompts shown to participants.",
                dialog,
            )
        )
        editors = []
        entries = list(
            zip(
                ("Before FPVS", "Endpoint question" if counting else "After FPVS"),
                self._instructions,
                strict=True,
            )
        )
        if counting:
            entries.extend(
                [
                    ("Baseline instructions", self._baseline_instructions),
                    ("Baseline endpoint question", self._baseline_endpoint_prompt),
                ]
            )
        for title, content in entries:
            layout.addWidget(QLabel(title, dialog))
            editor = QTextEdit(dialog)
            editor.setPlainText(content or "")
            editors.append(editor)
            layout.addWidget(editor, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            dialog,
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        apply_condition_modifier_theme(dialog)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._instructions = (
                editors[0].toPlainText().strip() or None,
                editors[1].toPlainText().strip() or None,
            )
            if counting:
                self._baseline_instructions = editors[2].toPlainText().strip() or None
                self._baseline_endpoint_prompt = editors[3].toPlainText().strip() or None
            self._mark_dirty()

    def _refresh_preview(self, *_args: object) -> None:
        if self._selected_id is None:
            return
        definition = self._definitions[self._selected_id]
        counting = definition.modifier.kind == ConditionModifierKind.BACKWARD_COUNTING
        phase = self.preview_phase.currentIndex()
        if definition.modifier.kind == ConditionModifierKind.MASKING:
            self.preview_grid_widget.hide()
            self.preview_endpoint.hide()
            self.preview_submit.hide()
            self.preview_result.setText(
                "Select a screen in the sequence to see its layout."
            )
            settings = definition.modifier.masking
            assert settings is not None
            catch_preview = (
                "\n\nOne extra sequence per variant block omits every target, retains the masks, "
                "and uses a randomly selected SOA. PAS 'No experience' is a correct rejection; "
                "target identity is unscored."
                if self.masking_catch_checkbox.isChecked() else ""
            )
            self.preview_text.setText((
                "Instructions → Space → two-second red fixation.",
                f"Base presentations start {self.masking_timing_spins['soa_ms'].value():g} ms "
                "into each item slot. On target slots, the target starts immediately and the "
                "mask follows at the selected SOA. Native sources preserve color and geometry."
                + catch_preview,
                "How clearly did you see the brief target stimulus during the sequence?\n\n"
                "Identify the target.\n\n"
                "How often did you see the brief target stimulus during the sequence?\n\n"
                "Take a break, then press Space.",
                "This activity has no separate session baseline.",
            )[phase])
            return
        self.preview_grid_widget.setVisible(not counting and phase in (0, 2))
        self.preview_endpoint.setVisible(counting and phase == 2)
        self.preview_submit.setVisible(phase == 2)
        self.preview_submit.setEnabled(counting)
        self.preview_result.setText("Preview only. No participant data is saved.")
        if counting:
            roles = {
                task.backward_counting.role: task.backward_counting
                for task in definition.task_modules
                if task.backward_counting is not None
            }
            if phase == 1:
                text = "FPVS images play here. Continue counting silently until they disappear."
            else:
                role = (
                    BackwardCountingRole.LOAD_START
                    if phase == 0
                    else BackwardCountingRole.LOAD_REPORT
                    if phase == 2
                    else BackwardCountingRole.BASELINE
                )
                config = roles.get(role)
                if config is None:
                    text = "No baseline is enabled."
                else:
                    number = min(max(1053, config.start_min), config.start_max)
                    screens = backward_counting_steps(
                        BackwardCountingSpec.model_validate(
                            {
                                **config.model_dump(),
                                "start_number": number,
                            }
                        )
                    )
                    text = "\n\n".join(
                        screen.text
                        + ("\n" + screen.questions[0].prompt if screen.questions else "")
                        for screen in screens
                    )
            self.preview_text.setText(text)
            return
        texts = (
            self._instructions[0] or "Remember these four images. Press Space when ready.",
            "FPVS images play here. Keep the four studied images in mind.",
            self._instructions[1] or "Select the four images you studied, then Submit.",
            "This activity has no session baseline.",
        )
        self.preview_text.setText(texts[phase])
        images = (
            self._target_images if phase == 0 else [*self._recognition_targets, *self._foil_images]
        )
        for index, button in enumerate(self.preview_images):
            self.preview_grid.addWidget(
                button, index // (2 if phase == 0 else 4), index % (2 if phase == 0 else 4)
            )
            button.setChecked(False)
            button.setVisible(index < (4 if phase == 0 else 8))
            button.setEnabled(phase == 2 and len(images) == 8)
            if index < len(images):
                path = self._asset_path(images[index].image_path)
                icon = self._thumbnail_icons.get(str(path), QIcon())
                button.setIcon(icon)
                button.setText("" if not icon.isNull() else "Preparing image…")
                button.setToolTip(path.name)
            else:
                button.setIcon(QIcon())
                button.setText("Image required")
        if len(self._target_images) != 4 or len(self._foil_images) != 4:
            self.preview_result.setText(
                "Incomplete: choose four targets and four foils in Settings."
            )

    def _preview_selection_changed(self) -> None:
        selected = [button for button in self.preview_images if button.isChecked()]
        if len(selected) > 4:
            sender = self.sender()
            if isinstance(sender, QPushButton):
                sender.setChecked(False)
            selected = [button for button in self.preview_images if button.isChecked()]
        self.preview_submit.setEnabled(len(selected) == 4)
        self.preview_result.setText(
            f"{len(selected)} of 4 selected. Click again to revise a choice."
        )

    def _submit_preview(self) -> None:
        if self.settings_stack.currentIndex() == 0:
            try:
                endpoint = int(self.preview_endpoint.text().strip())
            except ValueError:
                self.preview_result.setText(
                    "Enter a whole number, including a minus sign if needed."
                )
                return
            start = min(max(1053, self.minimum_spin.value()), self.maximum_spin.value())
            estimate = (start - endpoint) / self.step_spin.value()
            self.preview_result.setText(
                f"Example estimate: {estimate:g} steps. No response is saved."
            )
        else:
            hits = sum(button.isChecked() for button in self.preview_images[:4])
            self.preview_result.setText(
                f"Researcher preview: {hits}/4 targets selected. "
                "Participants receive no accuracy feedback."
            )

    def _build_project(self) -> ProjectFile:
        # Applying a changed modifier normally replaces its bindings. A layout-only edit
        # must keep custom occurrences, start gates and the ordering of neighboring tasks.
        staged = {
            task.task_id: task for definition in self._definitions.values()
            for task in definition.task_modules
        }
        modules = []
        omit = {"steps": {"__all__": {"screen_designs"}}}
        for task in self._project.task_modules:
            edited = staged.get(task.task_id)
            if (
                edited is not None and edited != task
                and edited.model_dump(exclude=omit) == task.model_dump(exclude=omit)
            ):
                modules.append(edited)
            else:
                modules.append(task)
        project = self._project.model_copy(update={"task_modules": modules})
        return apply_modifier_draft(project, self._definitions, self._scopes)

    @property
    def child_style(self) -> ParticipantStyle | None:
        for key, scope in self._scopes.items():
            if self._condition_id in scope:
                masking = self._definitions[key].modifier.masking
                if masking:
                    return scene_style(self.project_style, masking.background_rgb)
        return self.project_style

    def _edit_project_style(self) -> None:
        if self._active_task or not self._save_fields():
            return
        dialog = ProjectStyleDialog(self.project_style, self)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted or dialog.value == self.project_style:
                return
            self.project_style = dialog.value
            self._project = self._project.model_copy(update={"participant_style": dialog.value})
            self._refresh_apply_target()
            self._present_page()
        finally:
            dialog.deleteLater()

    def _open_advanced(self, *, phase: TaskPhase | None = None, template: str = "") -> None:
        if not self._save_fields():
            return
        owned = {
            task_id for modifier in self._project.condition_modifiers
            for task_id in [
                *modifier.pre_task_ids, *modifier.post_task_ids, modifier.baseline_task_id,
            ] if task_id is not None
        }
        custom = self._project.model_copy(deep=True)
        custom = custom.model_copy(
            update={
                "condition_modifiers": [],
                "task_modules": [task for task in custom.task_modules if task.task_id not in owned],
                "conditions": [
                    condition.model_copy(
                        update={
                            "pre_task_bindings": [
                                binding
                                for binding in condition.pre_task_bindings
                                if binding.task_id not in owned
                            ],
                            "post_task_bindings": [
                                binding
                                for binding in condition.post_task_bindings
                                if binding.task_id not in owned
                            ],
                        }
                    )
                    for condition in custom.conditions
                ],
            }
        )
        detached = ProjectDocument(project_root=self._document.project_root, project=custom)
        condition = next(c for c in custom.conditions if c.condition_id == self._condition_id)
        original = {task.task_id: task for task in custom.task_modules}
        shared = {
            binding.task_id
            for other in custom.conditions if other.condition_id != self._condition_id
            for binding in [*other.pre_task_bindings, *other.post_task_bindings]
        }
        recall = any(b.task_id == RECALL_TASK_ID for b in condition.post_task_bindings)
        baseline: dict[str, TaskModule] = {}
        editor_dialog: ConditionTaskDialog | None = None

        def validate(
            modules: list[TaskModule], _pre: list[TaskBinding], _post: list[TaskBinding],
        ) -> None:
            if any(task.task_id in owned for task in modules):
                raise ValueError("This ID belongs to a linked activity. Choose another task ID.")
            if recall and RECALL_TASK_ID in shared and editor_dialog is not None:
                if (not editor_dialog.update_shared_checkbox.isChecked() and any(
                    m.task_id == RECALL_TASK_ID and m != baseline.get(m.task_id) for m in modules
                )):
                    raise ValueError(
                        "Recall scoring needs one shared task. Enable shared edits to change it."
                    )

        dialog = ConditionTaskDialog(
            detached, condition_id=self._condition_id, parent=self, defer_apply=True,
            staged_validator=validate,
        )
        dialog.setWindowTitle("Custom tasks")
        dialog.update_shared_checkbox.setToolTip(
            "Unchecked edits create independent copies of changed shared tasks. "
            "Target recall needs a shared edit to preserve automatic scoring."
        )
        for editor in (dialog.pre_editor, dialog.post_editor):
            drafts = editor.modules()
            for module in drafts:
                for step in module.steps:
                    options = [
                        *step.options,
                        *[option for question in step.questions for option in question.options],
                    ]
                    for option in options:
                        if option.image_path in self._asset_sources:
                            option.source_path = self._asset_sources[option.image_path]
            editor.set_modules(drafts)
        try:
            initial, _, _, _ = build_condition_task_models(
                dialog.draft(), project_root=self._document.project_root,
            )
            baseline = {task.task_id: task for task in initial}
        except ValueError:
            # Keep the editor available for repairing missing assets or invalid drafts.
            baseline = original
        editor_dialog = dialog
        dialog._validate_draft()
        page = self._page if self._page and self._page.key == CUSTOM else None
        selected_task_id = None
        if phase is not None:
            dialog.prepare_embedded(phase)
            if template != "custom":
                editor = (dialog.pre_editor if phase == TaskPhase.PRE_CONDITION
                          else dialog.post_editor)
                editor.add_review_screen(template)
        elif page and page.module:
            dialog.prepare_embedded(
                page.phase, page.module.task_id, page.step.step_id if page.step else None,
                page.page_id if page.question else None,
            )
        else:
            dialog.prepare_embedded()
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted or dialog.staged_result is None:
                return
            modules, pre, post, copies = dialog.staged_result
            if phase is not None:
                current = (dialog.post_editor if dialog.phase_tabs.currentIndex()
                           else dialog.pre_editor)
                selected = current.module_list.currentItem()
                if selected:
                    selected_task_id = selected.data(Qt.ItemDataRole.UserRole)
            shared_edit = dialog.update_shared_checkbox.isChecked()
            changed = {task.task_id for task in modules if task != baseline.get(task.task_id)}
            remap = {
                key: f"{key}-{uuid4().hex[:8]}" for key in shared & changed if not shared_edit
            }
            if remap:
                # Generate asset destinations only after the private task IDs are known.
                draft = dialog.draft()
                for module in [*draft.pre_modules, *draft.post_modules]:
                    module.module_id = remap.get(module.module_id, module.module_id)
                modules, pre, post, assets = build_condition_task_models(
                    draft, project_root=self._document.project_root,
                )
                copies = [(item.source, item.relative_target) for item in assets]
            modules = [
                original[task.task_id] if task == baseline.get(task.task_id) else task
                for task in modules
            ]
            if recall:
                questions = {
                    q.question_id for task in modules if task.task_id == RECALL_TASK_ID
                    for step in task.steps for q in step.questions
                }
                removed = {
                    q.question_id for step in original[RECALL_TASK_ID].steps for q in step.questions
                    if q.question_id in RECALL_QUESTION_PHASES
                } - questions
                if removed or not any(b.task_id == RECALL_TASK_ID for b in post):
                    if QMessageBox.warning(
                        self, "Change target recall?",
                        "Removing or renaming target recall disables automatic scoring for the "
                        "affected answers. Keep this change?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    ) != QMessageBox.StandardButton.Yes:
                        return
            detached.set_condition_task_flow(
                self._condition_id, modules=modules, pre_bindings=pre, post_bindings=post,
                update_shared_modules=shared_edit,
            )
        except (OSError, ValueError, RuntimeError) as error:
            self._show_error(error)
            return
        finally:
            dialog.deleteLater()
        custom_by_id = {task.task_id: task for task in detached.project.task_modules}
        tasks: list[TaskModule] = []
        for task in self._project.task_modules:
            if task.task_id in owned:
                tasks.append(task)
            elif task.task_id in custom_by_id:
                tasks.append(custom_by_id.pop(task.task_id))
        tasks.extend(custom_by_id.values())
        conditions = []
        for item in self._project.conditions:
            if item.condition_id != self._condition_id:
                conditions.append(item)
                continue
            conditions.append(item.model_copy(update={
                "pre_task_bindings": _merge_task_bindings(
                    item.pre_task_bindings, pre, owned, remap, before=True,
                ),
                "post_task_bindings": _merge_task_bindings(
                    item.post_task_bindings, post, owned, remap, before=False,
                ),
            }))
        if tasks == self._project.task_modules and conditions == self._project.conditions:
            return
        # Custom tasks can require a newer schema for aligned text. The detached
        # editor cannot see version requirements from the omitted linked activities.
        version = max(
            self._project.schema_version, detached.project.schema_version,
            key=list(ProjectSchemaVersion).index,
        )
        self._project = self._project.model_copy(update={
            "task_modules": tasks, "conditions": conditions, "schema_version": version,
        })
        self._asset_sources.update({target: source for source, target in copies})
        self._question_affected = changed_task_conditions(self._document.project, self._project)
        self._refresh_list(CUSTOM, selected_task_id=selected_task_id)
        self._set_status("")

    def _edit_modifier_screens(self) -> None:
        if self._selected_id is None or not self._save_fields():
            return
        definition = self._definitions[self._selected_id]
        masking = definition.modifier.kind == ConditionModifierKind.MASKING
        condition = next(
            item for item in self._project.conditions if item.condition_id == self._condition_id
        )
        if masking:
            condition = next(
                item for item in self._build_project().conditions
                if item.condition_id == self._condition_id
            )
        condition = condition.model_copy(
            update={
                "pre_task_bindings": [binding for binding in condition.pre_task_bindings
                                      if binding.task_id in definition.modifier.pre_task_ids]
                if masking else [
                    TaskBinding(task_id=task_id, replaces_condition_start_gate=True)
                    for task_id in definition.modifier.pre_task_ids
                ],
                "post_task_bindings": [binding for binding in condition.post_task_bindings
                                       if binding.task_id in definition.modifier.post_task_ids]
                if masking else [
                    TaskBinding(task_id=task_id) for task_id in definition.modifier.post_task_ids
                ],
            }
        )
        detached = ProjectDocument(
            project_root=self._document.project_root,
            project=self._project.model_copy(
                update={
                    "task_modules": definition.task_modules,
                    "condition_modifiers": [definition.modifier],
                    "conditions": [condition],
                },
                deep=True,
            ),
        )

        def validate_screens(
            modules: list[TaskModule],
            pre: list[TaskBinding],
            post: list[TaskBinding],
        ) -> None:
            if (
                [binding.task_id for binding in pre] != definition.modifier.pre_task_ids
                or [binding.task_id for binding in post] != definition.modifier.post_task_ids
                or pre != condition.pre_task_bindings
                or post != condition.post_task_bindings
            ):
                raise ValueError(
                    "Keep the linked tasks in their original phases and occurrences. "
                    "Use Custom tasks to add other content."
                )
            candidate = ModifierDefinition(modifier=definition.modifier, task_modules=modules)
            if not masking:
                validate_image_memory_definition(candidate, allow_incomplete=True)

        dialog = ConditionTaskDialog(
            detached,
            condition_id=self._condition_id,
            parent=self,
            defer_apply=True,
            staged_validator=validate_screens,
        )
        dialog.setWindowTitle("Edit masking screens" if masking else "Edit image-memory screens")
        dialog.header.subtitle_label.setText(
            "Edit the instructions, visibility, target identity and frequency screens. "
            "Keep target response values consistent with Native sources → Target answer."
            if masking else
            "Edit instructions, fonts and layouts. Keep one study screen and one recognition "
            "screen with four targets, four foils and an explicit four-choice Submit response."
        )
        dialog.update_shared_checkbox.hide()
        for editor in (dialog.pre_editor, dialog.post_editor):
            drafts = editor.modules()
            for module in drafts:
                for step in module.steps:
                    for option in step.options:
                        if option.image_path in self._asset_sources:
                            option.source_path = self._asset_sources[option.image_path]
            editor.set_modules(drafts)
        dialog._validate_draft()
        page = self._page
        dialog.prepare_embedded(
            page.phase if page else None, page.module.task_id if page and page.module else None,
            page.step.step_id if page and page.step else None,
            page.page_id if page and page.question else None,
        )
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted or dialog.staged_result is None:
                return
        finally:
            dialog.deleteLater()
        modules, _pre, _post, copies = dialog.staged_result
        self._definitions[self._selected_id] = ModifierDefinition(
            modifier=definition.modifier,
            task_modules=modules,
        )
        self._asset_sources.update({target: source for source, target in copies})
        self._refresh_list(self._selected_id)
        self._set_status("")

    def _save_preset(self) -> None:
        if self._selected_id is None or self._fpvs_root is None or not self._save_fields():
            return
        definition = self._definitions[self._selected_id].model_copy(deep=True)
        image_count = sum(len(task_image_references(task)) for task in definition.task_modules)
        image_count += len(modifier_image_references(definition.modifier))
        dialog = SaveModifierPresetDialog(
            name=definition.modifier.name,
            description=definition.modifier.description,
            image_count=image_count,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        root = self._fpvs_root
        source_root = self._document.project_root
        sources = dict(self._asset_sources)
        name = dialog.name_edit.text().strip()
        description = dialog.description_edit.toPlainText().strip()
        self._run_job(
            lambda: save_modifier_preset(
                root,
                definition,
                source_root,
                name=name,
                description=description,
                asset_sources=sources,
            ),
            lambda _value: self._set_status("Saved locally; project changes are still pending."),
            "Saving the local preset and its images…",
        )

    def accept(self) -> None:
        if self._active_task is not None or not self._save_fields():
            return
        for key in self._definitions:
            if key not in self._original_definitions and not self._scopes[key]:
                self._refresh_list(key)
                self._set_status(
                    "This new activity has no assignment. Choose Assignments or Remove activity."
                )
                return
        try:
            draft = self._build_project()
            require_available_codes(draft, self._document.project)
            for modifier in draft.condition_modifiers:
                if modifier.masking is not None:
                    validate_masking_event_triggers(draft, modifier.masking)
        except ValueError as error:
            self._show_error(error)
            return
        project_root = self._document.project_root
        sources = dict(self._asset_sources)
        if not sources and draft == self._document.project:
            # Returning from a read-only inspection must keep the current session valid.
            super().accept()
            return

        def applied(value: object) -> None:
            self._document.apply_condition_modifier_project(cast(ProjectFile, value))
            super(ConditionModifierDialog, self).accept()

        self._run_job(
            lambda: apply_modifier_project(project_root, draft, asset_sources=sources),
            applied,
            "Validating screens and copying project images…",
        )

    def _run_job(
        self,
        callback: Callable[[], object],
        completed: Callable[[object], None],
        message: str,
        *,
        image_preview: bool = False,
    ) -> None:
        if self._active_task is not None:
            return
        self._job_result = None
        self._job_error = None
        task = BackgroundTask(parent_widget=self, callback=callback)
        self._active_task = task
        self._set_busy(True)
        self._set_status(message)
        task.succeeded.connect(lambda value: setattr(self, "_job_result", value))
        task.failed.connect(lambda error: setattr(self, "_job_error", error))

        def finished() -> None:
            self._active_task = None
            self._set_busy(False)
            if self._job_error is not None:
                if image_preview:
                    self.desk.message.setText("Could not load the images for this screen.")
                self._show_error(self._job_error)
            else:
                self._set_status("")
                completed(self._job_result)

        task.finished.connect(finished)
        task.start()

    def _set_busy(self, busy: bool) -> None:
        # Disable containers so child actions keep their own eligibility when the job ends.
        for widget in (self.modifier_list, self.detail, self.toolbar, self.footer):
            widget.setEnabled(not busy)

    def done(self, result: int) -> None:
        self.desk.close_view()
        super().done(result)

    def _set_status(self, text: str) -> None:
        self.status.setProperty("errorText", "false")
        refresh_widget_style(self.status)
        self.status.setText(text if len(text) <= 300 else text[:297] + "…")
        self.status.setToolTip(text)
        self.status.setVisible(bool(text))

    def _show_error(self, error: object) -> None:
        message = describe_error("Condition modifiers", error)
        self._set_status(message)
        if str(error) not in message:
            self.status.setToolTip(f"{message}\n\nDetails: {error}")
        mark_error_text(self.status)

    def reject(self) -> None:
        if self._active_task is None:
            super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._active_task is not None:
            event.ignore()
        else:
            super().closeEvent(event)
