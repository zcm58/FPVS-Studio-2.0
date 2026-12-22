"""Condition organizer, stimulus assignments and participant settings for Setup."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import cast

from PySide6.QtCore import QEvent, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.attentional_blink_stream import describe_attentional_blink_stream
from fpvs_studio.core.enums import (
    DutyCycleMode,
    ExperimentCategory,
    StimulusModality,
)
from fpvs_studio.core.experiment_categories import category_conflict_condition_ids
from fpvs_studio.core.masking import (
    MaskingSettings,
    condition_masking,
    masking_catch_condition_block_reason,
)
from fpvs_studio.core.models import (
    AttentionalBlinkStreamSettings,
    Condition,
    ConditionPresentationSettings,
    StimulusSet,
)
from fpvs_studio.core.paths import stimuli_dir
from fpvs_studio.core.project_separation import SeparatedProjects, separate_legacy_mixed_project
from fpvs_studio.core.randomization import effective_randomization_modes
from fpvs_studio.core.task_models import TaskPhase
from fpvs_studio.core.trigger_codes import (
    RESERVED_TRIGGER_CODES,
    assigned_event_marker_codes,
    start_code_conflicts,
    supports_every_image_markers,
)
from fpvs_studio.core.validation import (
    StimulusRepeatRoleGuidance,
    condition_stimulus_repeat_guidance,
)
from fpvs_studio.gui.attentional_blink_stream_designer import (
    AttentionalBlinkDialog,
    is_letter_stream_project,
)
from fpvs_studio.gui.components import (
    PAGE_SECTION_GAP,
    SetupSourceCard,
    mark_compact_action,
    mark_compact_info_action,
    mark_destructive_action,
    mark_primary_action,
    mark_secondary_action,
)
from fpvs_studio.gui.condition_modifier_dialog import (
    ConditionModifierDialog,
    add_masking_menu,
    condition_modifier_summary,
)
from fpvs_studio.gui.condition_workspace import (
    ScreenSummaryLabel,
    StreamSummary,
    condition_rule,
)
from fpvs_studio.gui.design_system import resolve_studio_theme
from fpvs_studio.gui.designer_sources import import_designer_source
from fpvs_studio.gui.dialog_motion import open_dialog_from
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.document_support import StimulusTypeChangeRequiresConfirmation
from fpvs_studio.gui.event_markers_dialog import EventMarkersDialog
from fpvs_studio.gui.gaussian_background_dialog import (
    aperture_name,
    aperture_summary,
    background_name,
    background_summary,
)
from fpvs_studio.gui.image_aperture_dialog import ImageApertureDialog
from fpvs_studio.gui.participant_instructions import ParticipantInstructionsDialog
from fpvs_studio.gui.participant_sequence import SequencePage
from fpvs_studio.gui.presentation_settings_dialog import (
    PresentationSettingsDialog,
    condition_presentation_summary,
)
from fpvs_studio.gui.setup_outline import (
    NAME_ROLE,
    SUMMARY_ROLE,
    TRAILING_ROLE,
    WARNING_ROLE,
    OutlineDelegate,
)
from fpvs_studio.gui.special_condition_dialog import ExplicitDetectionDialog
from fpvs_studio.gui.stimulus_code import StimulusCodeSpinBox
from fpvs_studio.gui.window_helpers import (
    DebouncedTextCommitter,
    _coerce_exception,
    _masking_sources_ready,
    _resolution_text,
    _show_error_dialog,
    _sync_text_editor_contents,
    _sync_timing_template_combo,
    _timing_template_label,
)
from fpvs_studio.gui.workers import BackgroundTask, ProgressTask
from fpvs_studio.gui.workspace_icons import workspace_icon
from fpvs_studio.preprocessing.models import StimulusSetInspectionSummary

_SOURCE_CARD_MIN_WIDTH = 210
_SOURCE_CARD_HEIGHT = 148
_SOURCE_HEADER_HEIGHT = 30
_SOURCE_METRICS_HEIGHT = 48
_CONDITION_STEP_MIN_WIDTH = 840


def is_guided_trigger_code(value: int) -> bool:
    """Return whether a trigger code is acceptable in guided setup."""

    return 1 <= value <= 255 and value not in RESERVED_TRIGGER_CODES


def _repeat_range_text(row: StimulusRepeatRoleGuidance) -> str:
    if row.min_repeats_per_image == row.max_repeats_per_image:
        return str(row.min_repeats_per_image)
    return f"{row.min_repeats_per_image}-{row.max_repeats_per_image}"


def _configure_guided_source_card(card: SetupSourceCard) -> None:
    """Pin compact source headings high and reserve legible metric-row height."""

    header = card.title_label.parentWidget()
    if header is not None:
        header.setFixedHeight(_SOURCE_HEADER_HEIGHT)
    card.title_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    card.metrics.setFixedHeight(_SOURCE_METRICS_HEIGHT)
    metrics_layout = card.metrics.layout()
    if isinstance(metrics_layout, QGridLayout):
        metrics_layout.setColumnStretch(0, 1)
        metrics_layout.setContentsMargins(0, 2, 0, 2)


class RepeatCalculatorDialog(QDialog):
    """Read-only stimulus repeat planning dialog for the guided Conditions step."""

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


class ConditionSetupStep(QWidget):
    """Focused wizard step for condition identity and linked image sources."""

    busy_changed = Signal(bool)

    def __init__(
        self,
        document: ProjectDocument,
        parent: QWidget | None = None,
        *,
        load_fpvs_root_dir: Callable[[], Path | None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setMinimumWidth(_CONDITION_STEP_MIN_WIDTH)
        self._document = document
        self._load_fpvs_root_dir = load_fpvs_root_dir
        self._pending_base_words_condition_id: str | None = None
        self._pending_oddball_words_condition_id: str | None = None
        self._active_task: ProgressTask | BackgroundTask | None = None
        self._import_role: str | None = None

        self.condition_list = QListWidget(self)
        self.condition_list.setObjectName("setup_wizard_condition_list")
        self.condition_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.condition_list.setItemDelegate(OutlineDelegate(self.condition_list))
        self.condition_list.setMouseTracking(True)
        self.condition_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.condition_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.condition_list.setAccessibleName("Conditions")
        self.condition_list.currentItemChanged.connect(self._handle_current_condition_changed)

        self.condition_search_edit = QLineEdit(self)
        self.condition_search_edit.setObjectName("setup_conditions_search_edit")
        self.condition_search_edit.setPlaceholderText("Search name or trigger")
        self.condition_search_edit.setAccessibleName("Search conditions by name or trigger")
        self.condition_search_edit.setClearButtonEnabled(True)
        self._search_action = self.condition_search_edit.addAction(
            workspace_icon("search", resolve_studio_theme(self.palette()).text_muted),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.condition_search_edit.setToolTip(
            "Search by name or trigger code. The selected condition stays visible."
        )
        self.condition_search_edit.textChanged.connect(self._apply_condition_search)
        self.condition_search_status = QLabel(self)
        self.condition_search_status.setObjectName("setup_conditions_search_status")
        self.condition_search_status.setProperty("setupMetricLabel", "true")
        self.condition_search_status.setWordWrap(True)
        self.condition_search_status.setMinimumWidth(0)
        self.condition_search_status.hide()

        self.add_condition_button = QPushButton("Add condition", self)
        self.add_condition_button.setObjectName("setup_wizard_add_condition_button")
        self.add_condition_button.clicked.connect(self._add_condition)
        mark_primary_action(self.add_condition_button)
        self.add_special_button = QPushButton("Specialized Paradigms", self)
        self.add_special_button.setObjectName("setup_add_special_condition")
        mark_secondary_action(self.add_special_button)
        mark_compact_action(self.add_special_button)
        special_menu = QMenu(self.add_special_button)
        self.add_detection_action = special_menu.addAction("Explicit detection…")
        self.add_detection_action.triggered.connect(lambda: self._edit_detection(create=True))
        self.masking_menu = add_masking_menu(special_menu, self._open_masking)
        self.edit_masking_action = special_menu.addAction("Masking…")
        self.edit_masking_action.triggered.connect(lambda: self._open_masking())
        self.edit_blink_action = special_menu.addAction("Attentional Blink…")
        self.edit_blink_action.triggered.connect(self._edit_blink)
        self.recall_action = special_menu.addAction("Recall questions…")
        self.recall_action.triggered.connect(self._open_recall)
        self.add_special_button.setMenu(special_menu)
        self.duplicate_condition_button = QPushButton("Duplicate", self)
        self.duplicate_condition_button.setObjectName("setup_wizard_duplicate_condition_button")
        self.duplicate_condition_button.clicked.connect(self._duplicate_condition)
        mark_secondary_action(self.duplicate_condition_button)
        self.add_catch_condition_button = QPushButton("Add Catch Condition", self)
        self.add_catch_condition_button.setObjectName("setup_wizard_add_catch_condition_button")
        self.add_catch_condition_button.clicked.connect(self._add_catch_condition)
        mark_secondary_action(self.add_catch_condition_button)
        mark_compact_action(self.add_catch_condition_button)
        self.remove_condition_button = QPushButton("Remove", self)
        self.remove_condition_button.setObjectName("setup_wizard_remove_condition_button")
        self.remove_condition_button.clicked.connect(self._remove_condition)
        mark_destructive_action(self.remove_condition_button)
        for button in (
            self.add_condition_button,
            self.duplicate_condition_button,
            self.remove_condition_button,
        ):
            mark_compact_action(button)

        list_panel = QWidget(self)
        list_panel.setObjectName("setup_conditions_left_panel")
        list_panel.setProperty("conditionOrganizer", "true")
        list_layout = QVBoxLayout(list_panel)
        list_layout.setContentsMargins(12, 14, 12, 14)
        list_layout.setSpacing(8)
        self.condition_list_hint = QLabel(list_panel)
        self.condition_list_hint.setObjectName("setup_conditions_list_hint")
        self.condition_list_hint.setProperty("setupMetricLabel", "true")
        self.condition_list_hint.setWordWrap(True)
        list_layout.addWidget(self.condition_search_edit)
        list_layout.addWidget(self.condition_search_status)
        list_layout.addWidget(self.condition_list, 1)
        list_layout.addWidget(self.condition_list_hint)
        QWidget.setTabOrder(self.condition_search_edit, self.condition_list)
        action_grid = QGridLayout()
        action_grid.setContentsMargins(0, 0, 0, 0)
        action_grid.setHorizontalSpacing(8)
        action_grid.setVerticalSpacing(8)
        action_grid.addWidget(self.add_condition_button, 0, 0, 1, 2)
        action_grid.addWidget(self.add_special_button, 1, 0, 1, 2)
        action_grid.addWidget(self.add_catch_condition_button, 2, 0, 1, 2)
        action_grid.addWidget(self.duplicate_condition_button, 3, 0)
        action_grid.addWidget(self.remove_condition_button, 3, 1)
        self.separate_conditions_button = QPushButton("Separate oddball conditions...", self)
        self.separate_conditions_button.setObjectName("setup_separate_conditions_button")
        mark_secondary_action(self.separate_conditions_button)
        mark_compact_action(self.separate_conditions_button)
        self.separate_conditions_button.clicked.connect(self._separate_conditions)
        action_grid.addWidget(self.separate_conditions_button, 4, 0, 1, 2)
        action_grid.setColumnStretch(0, 1)
        action_grid.setColumnStretch(1, 1)
        list_layout.addLayout(action_grid)

        self.name_check_status = QLabel("Missing", self)
        self.name_check_status.setObjectName("setup_wizard_condition_name_check")
        self.trigger_check_status = QLabel("Missing", self)
        self.trigger_check_status.setObjectName("setup_wizard_condition_trigger_check")
        self.base_check_status = QLabel("Missing", self)
        self.base_check_status.setObjectName("setup_wizard_condition_base_check")
        self.oddball_check_status = QLabel("Missing", self)
        self.oddball_check_status.setObjectName("setup_wizard_condition_oddball_check")
        # These compatibility values are read by callers/tests, not laid out controls.
        # Unmanaged visible labels would paint over the upper-left condition hint.
        for status in (
            self.name_check_status,
            self.trigger_check_status,
            self.base_check_status,
            self.oddball_check_status,
        ):
            status.hide()

        self.condition_name_edit = QLineEdit(self)
        self.condition_name_edit.setObjectName("setup_wizard_condition_name_edit")
        self.condition_name_edit.setPlaceholderText("Condition name")
        self.condition_name_edit.editingFinished.connect(self._apply_name)
        self.trigger_code_spin = StimulusCodeSpinBox(self)
        self.trigger_code_spin.setObjectName("setup_wizard_condition_trigger_code_spin")
        self.trigger_code_spin.valueChanged.connect(self._apply_trigger_code)
        self.modality_combo = QComboBox(self)
        self.modality_combo.setObjectName("setup_wizard_condition_modality_combo")
        self.modality_combo.addItem("Images", StimulusModality.IMAGE.value)
        self.modality_combo.addItem("Words", StimulusModality.WORD.value)
        self.modality_combo.currentIndexChanged.connect(self._apply_modality)
        self.identity_row = QWidget(self)
        self.identity_row.setObjectName("setup_conditions_identity_row")
        identity_layout = QGridLayout(self.identity_row)
        identity_layout.setContentsMargins(0, 0, 0, 0)
        identity_layout.setHorizontalSpacing(12)
        identity_layout.setVerticalSpacing(5)
        self.trigger_code_spin.setMaximumWidth(150)
        self.trigger_label = QLabel("Condition start code", self.identity_row)
        self.modality_label = QLabel("Stimulus type", self.identity_row)
        self.modality_label.setObjectName("setup_conditions_modality_label")
        for column, (label, field) in enumerate((
            (QLabel("Condition name", self.identity_row), self.condition_name_edit),
            (self.trigger_label, self.trigger_code_spin),
            (self.modality_label, self.modality_combo),
        )):
            label.setBuddy(field)
            label.setProperty("setupMetricValue", "true")
            identity_layout.addWidget(label, 0, column)
            identity_layout.addWidget(field, 1, column)
        identity_layout.setColumnStretch(0, 1)
        self.presentation_summary_label = QLabel(self)
        self.presentation_summary_label.setObjectName("setup_wizard_condition_presentation_summary")
        self.presentation_summary_label.setWordWrap(True)
        self.presentation_summary_label.setMinimumWidth(0)
        self.presentation_button = QPushButton("Size, Position, && Transforms", self)
        self.presentation_button.setObjectName("setup_wizard_condition_presentation_button")
        self.presentation_button.setToolTip(
            "Override display settings for this condition, Base or Oddball."
        )
        self.presentation_button.clicked.connect(self._open_presentation_settings)
        mark_secondary_action(self.presentation_button)
        presentation_row = QWidget(self)
        presentation_row_layout = QHBoxLayout(presentation_row)
        presentation_row_layout.setContentsMargins(0, 0, 0, 0)
        presentation_row_layout.setSpacing(8)
        presentation_row_layout.addWidget(self.presentation_summary_label, 1)
        presentation_row_layout.addWidget(self.presentation_button)
        self.appearance_row = presentation_row
        self.task_summary_label = ScreenSummaryLabel(self)
        self.task_summary_label.setObjectName("setup_wizard_condition_task_summary")
        self.task_button = QPushButton("Participant screens…", self)
        self.task_button.setObjectName("setup_wizard_condition_task_button")
        self.task_button.clicked.connect(self._open_task_settings)
        mark_secondary_action(self.task_button)
        task_row = QWidget(self)
        task_row_layout = QHBoxLayout(task_row)
        task_row_layout.setContentsMargins(0, 0, 0, 0)
        task_row_layout.setSpacing(8)
        task_row_layout.addWidget(self.task_summary_label, 1)
        task_row_layout.addWidget(self.task_button)
        self.timing_template_combo = QComboBox(self)
        self.timing_template_combo.setObjectName("setup_wizard_condition_timing_template_combo")
        _sync_timing_template_combo(
            self.timing_template_combo,
            modality=StimulusModality.IMAGE,
            selected_mode=DutyCycleMode.CONTINUOUS,
        )
        self.timing_template_combo.currentIndexChanged.connect(self._apply_timing_template)
        self.presentation_mode_help = QLabel(self)
        self.presentation_mode_help.setObjectName("setup_conditions_presentation_mode_help")
        self.presentation_mode_help.setProperty("setupMetricLabel", "true")
        self.presentation_mode_help.setWordWrap(True)
        self.presentation_mode_help.setMinimumWidth(0)
        mode_row = QWidget(self)
        self.presentation_mode_row = mode_row
        mode_layout = QVBoxLayout(mode_row)
        mode_layout.setContentsMargins(0, 0, 0, 0)
        mode_layout.setSpacing(2)
        mode_row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        mode_layout.addWidget(self.timing_template_combo)
        mode_layout.addWidget(self.presentation_mode_help)
        self.target_repeats_spin = QSpinBox(self)
        self.target_repeats_spin.setObjectName("setup_wizard_target_repeats_per_image_spin")
        self.target_repeats_spin.setRange(1, 10000)
        self.target_repeats_spin.setToolTip(
            "All conditions use this suggested limit per stimulus.\n"
            "Changing it won’t affect timing."
        )
        self.target_repeats_spin.valueChanged.connect(self._apply_target_repeats)
        self.repeat_calculator_button = QPushButton("i", self)
        self.repeat_calculator_button.setObjectName("setup_wizard_repeat_calculator_button")
        self.repeat_calculator_button.setToolTip("See how Studio calculates repeats.")
        self.repeat_calculator_button.setAccessibleName("Target repeat information")
        self.repeat_calculator_button.setAccessibleDescription(
            "Open the calculator explaining target stimulus repeat requirements."
        )
        self.repeat_calculator_button.clicked.connect(self._open_repeat_calculator)
        mark_compact_info_action(self.repeat_calculator_button)
        self.instructions_button = QPushButton("Edit instructions…", self)
        self.instructions_button.setObjectName("setup_wizard_condition_instructions_button")
        self.instructions_button.clicked.connect(self._open_instructions)
        mark_secondary_action(self.instructions_button)
        mark_compact_action(self.instructions_button, inline=True)
        self.instructions_summary = QLabel(self)
        self.instructions_row = QWidget(self)
        instructions_row = QHBoxLayout(self.instructions_row)
        instructions_row.setContentsMargins(0, 0, 0, 0)
        instructions_row.setSpacing(8)
        instructions_row.addWidget(self.instructions_summary, 1)
        instructions_row.addWidget(self.instructions_button)

        self.condition_details_section = QWidget(self)
        self.condition_details_section.setObjectName("setup_conditions_details_section")
        self.condition_details_section.setProperty("conditionInspector", "true")
        details_section_layout = QVBoxLayout(self.condition_details_section)
        self._details_layout = details_section_layout
        self.condition_scope_label = QLabel(self.condition_details_section)
        self.condition_scope_label.setObjectName("setup_conditions_scope_label")
        self.condition_scope_label.setProperty("setupSourceTitle", "true")
        details_section_layout.addWidget(self.condition_scope_label)
        self.first_condition_help = QLabel(
            "Each condition has its own trigger, stimulus sources and participant screens.",
            self,
        )
        self.first_condition_help.setProperty("setupMetricLabel", "true")
        self.first_condition_help.setWordWrap(True)
        details_section_layout.addWidget(self.first_condition_help)
        details_section_layout.addWidget(self.identity_row)
        self.stream_summary = StreamSummary(self)
        details_section_layout.addWidget(self.stream_summary)
        self.inspector = QWidget(self)
        self.inspector.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        form = QFormLayout(self.inspector)
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(14)
        self._properties_form = form
        self._fit_inspector(compact=True)
        # Keep each editor at its styled height while Qt processes queued relayouts.
        for controls in (
            form, task_row_layout, instructions_row, presentation_row_layout, mode_layout,
        ):
            controls.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.target_repeats_label = QLabel("Target repeats", self)
        self.target_repeats_label.setObjectName("setup_conditions_target_repeats_label")
        self.instructions_label = QLabel("Instructions", self)
        self.instructions_label.setObjectName("setup_conditions_instructions_label")
        self.appearance_label = QLabel("Appearance", self)
        self.appearance_label.setBuddy(self.presentation_button)
        self.catch_schedule_title = QLabel("Catch schedule", self)
        self.catch_schedule_summary = QLabel(self)
        self.catch_schedule_summary.setObjectName("setup_conditions_catch_schedule_summary")
        self.catch_schedule_summary.setWordWrap(True)
        self.catch_schedule_summary.setMinimumWidth(0)
        catch_summary_policy = self.catch_schedule_summary.sizePolicy()
        catch_summary_policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
        self.catch_schedule_summary.setSizePolicy(catch_summary_policy)
        form.addRow(self.catch_schedule_title, self.catch_schedule_summary)
        self.detection_label = QLabel("Trial design", self)
        self.edit_detection_button = QPushButton("Edit trials…", self)
        self.edit_detection_button.setObjectName("setup_edit_detection")
        self.detection_label.setBuddy(self.edit_detection_button)
        self.edit_detection_button.clicked.connect(lambda: self._edit_detection(create=False))
        mark_secondary_action(self.edit_detection_button)
        mark_compact_action(self.edit_detection_button, inline=True)
        form.addRow(self.detection_label, self.edit_detection_button)
        self.presentation_mode_label = QLabel("Presentation mode", self)
        self.presentation_mode_label.setBuddy(self.timing_template_combo)
        form.addRow(self.presentation_mode_label, mode_row)
        self.aperture_label = QLabel("Image aperture", self)
        self.aperture_button = QPushButton("None…", self)
        self.aperture_button.setObjectName("condition_image_aperture")
        self.aperture_label.setBuddy(self.aperture_button)
        self.aperture_button.clicked.connect(self._open_image_aperture)
        mark_secondary_action(self.aperture_button)
        mark_compact_action(self.aperture_button, inline=True)
        form.addRow(self.aperture_label, self.aperture_button)
        form.addRow(self.appearance_label, presentation_row)
        task_label = QLabel("Before and after", self)
        task_label.setBuddy(self.task_button)
        form.addRow(task_label, task_row)
        self.instructions_label.setBuddy(self.instructions_button)
        form.addRow(self.instructions_label, self.instructions_row)
        for label in (
            self.catch_schedule_title, self.presentation_mode_label, self.appearance_label,
            self.aperture_label,
            task_label, self.instructions_label,
        ):
            label.setProperty("setupMetricValue", "true")
        for summary in (
            self.task_summary_label, self.presentation_summary_label, self.instructions_summary,
        ):
            summary.setProperty("setupMetricLabel", "true")
        self.ab_stream_summary = QLabel(self)
        self.ab_stream_summary.setObjectName("setup_ab_stream_summary")
        self.ab_stream_summary.setWordWrap(True)
        self.ab_stream_summary.hide()

        self.all_conditions_section = QWidget(list_panel)
        self.all_conditions_section.setObjectName("setup_conditions_all_conditions_section")
        all_conditions_layout = QVBoxLayout(self.all_conditions_section)
        all_conditions_layout.setContentsMargins(0, 4, 0, 0)
        all_conditions_layout.setSpacing(6)
        self.all_conditions_label = QLabel("All conditions", self.all_conditions_section)
        self.all_conditions_label.setProperty("setupSourceTitle", "true")
        all_conditions_layout.addWidget(self.all_conditions_label)
        repeats_row = QHBoxLayout()
        repeats_row.setSpacing(6)
        self.target_repeats_label.setBuddy(self.target_repeats_spin)
        repeats_row.addWidget(self.target_repeats_label)
        repeats_row.addWidget(self.target_repeats_spin, 1)
        repeats_row.addWidget(self.repeat_calculator_button)
        all_conditions_layout.addLayout(repeats_row)
        self.event_markers_row = QWidget(self.all_conditions_section)
        markers_layout = QHBoxLayout(self.event_markers_row)
        markers_layout.setContentsMargins(0, 0, 0, 0)
        markers_layout.setSpacing(8)
        self.event_markers_button = QPushButton("Event markers…", self.event_markers_row)
        self.event_markers_button.setObjectName("setup_event_markers_button")
        mark_secondary_action(self.event_markers_button)
        self.event_markers_button.clicked.connect(self.open_event_markers)
        markers_layout.addWidget(self.event_markers_button)
        self.event_markers_summary = QLabel(self.event_markers_row)
        self.event_markers_summary.setObjectName("setup_event_markers_summary")
        self.event_markers_summary.setProperty("setupMetricLabel", "true")
        self.event_markers_summary.setWordWrap(True)
        markers_layout.addWidget(self.event_markers_summary, 1)
        all_conditions_layout.addWidget(self.event_markers_row)
        self.repeats_rule = condition_rule(list_panel)
        list_layout.addWidget(self.repeats_rule)
        list_layout.addWidget(self.all_conditions_section)

        self.base_source_card, self.base_count_value, self.base_resolution_value = (
            self._make_source_card("base")
        )
        self.base_source_value = self.base_source_card.folder_value
        self.base_import_button = self.base_source_card.choose_button
        self.oddball_source_card, self.oddball_count_value, self.oddball_resolution_value = (
            self._make_source_card("oddball")
        )
        self.oddball_source_value = self.oddball_source_card.folder_value
        self.oddball_import_button = self.oddball_source_card.choose_button

        self.sources_row = QWidget(self)
        self.sources_row.setObjectName("setup_conditions_sources_row")
        self.sources_row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        source_layout = QHBoxLayout(self.sources_row)
        source_layout.setContentsMargins(0, 0, 0, 0)
        source_layout.setSpacing(PAGE_SECTION_GAP)
        source_layout.addWidget(self.base_source_card, 1)
        source_layout.addWidget(self.oddball_source_card, 1)

        self.words_panel = QFrame(self)
        self.words_panel.setObjectName("setup_conditions_words_panel")
        self.words_panel.setMinimumHeight(_SOURCE_CARD_HEIGHT)
        words_layout = QHBoxLayout(self.words_panel)
        words_layout.setContentsMargins(0, 0, 0, 0)
        words_layout.setSpacing(PAGE_SECTION_GAP)
        self.base_words_edit = QTextEdit(self.words_panel)
        self.base_words_edit.setObjectName("setup_wizard_base_words_edit")
        self.base_words_edit.setMinimumHeight(96)
        self.base_words_edit.setPlaceholderText("One base word or short phrase per line")
        self.base_words_count = QLabel("0 words", self.words_panel)
        self.base_words_count.setObjectName("setup_wizard_base_words_count")
        self.oddball_words_edit = QTextEdit(self.words_panel)
        self.oddball_words_edit.setObjectName("setup_wizard_oddball_words_edit")
        self.oddball_words_edit.setMinimumHeight(96)
        self.oddball_words_edit.setPlaceholderText("One oddball word or short phrase per line")
        self.oddball_words_count = QLabel("0 words", self.words_panel)
        self.oddball_words_count.setObjectName("setup_wizard_oddball_words_count")
        self._base_words_committer = DebouncedTextCommitter(
            self.base_words_edit,
            self._apply_base_words,
        )
        self._oddball_words_committer = DebouncedTextCommitter(
            self.oddball_words_edit,
            self._apply_oddball_words,
        )
        self.base_words_edit.textChanged.connect(self._schedule_base_words_commit)
        self.oddball_words_edit.textChanged.connect(self._schedule_oddball_words_commit)
        words_layout.addWidget(
            self._word_editor_column("Base words", self.base_words_edit, self.base_words_count),
            1,
        )
        words_layout.addWidget(
            self._word_editor_column(
                "Oddball words",
                self.oddball_words_edit,
                self.oddball_words_count,
            ),
            1,
        )

        details_section_layout.addWidget(self.sources_row)
        details_section_layout.addWidget(self.words_panel, 1)
        self.inspector_rule = condition_rule(self)
        details_section_layout.addWidget(self.inspector_rule)
        details_section_layout.addWidget(self.inspector)
        details_section_layout.addStretch(0)

        detail_panel = QWidget(self)
        detail_panel.setObjectName("setup_conditions_main_panel")
        detail_layout = QVBoxLayout(detail_panel)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.addWidget(self.condition_details_section)
        workspace = QWidget(self)
        workspace.setObjectName("setup_conditions_workspace")
        workspace_layout = QHBoxLayout(workspace)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(PAGE_SECTION_GAP)
        list_panel.setMinimumWidth(268)
        list_panel.setMaximumWidth(334)
        workspace_layout.addWidget(list_panel, 3)
        workspace_layout.addWidget(detail_panel, 8)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(workspace, 1)

        # Source imports update the project before separately announcing the manifest.
        self._document.project_changed.connect(self.refresh)
        self._update_icons()
        self.refresh()

    def _fit_inspector(self, *, compact: bool) -> None:
        self._details_layout.setContentsMargins(18, 8 if compact else 14, 18, 8 if compact else 16)
        self._details_layout.setSpacing(6 if compact else 14)
        self._properties_form.setVerticalSpacing(6 if compact else 12)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        compact = event.size().height() < 510
        if compact != (event.oldSize().height() < 510):
            self._fit_inspector(compact=compact)
            # Resolve the new form height before allocating spare space to word lists.
            self._properties_form.activate()
            self._details_layout.activate()

    def _update_icons(self) -> None:
        theme = resolve_studio_theme(self.palette())
        self._search_action.setIcon(workspace_icon("search", theme.text_muted))
        self.add_condition_button.setIcon(workspace_icon("plus", theme.selected_text))
        for button in (self.base_import_button, self.oddball_import_button):
            button.setIcon(workspace_icon("folder", theme.primary))
        self.edit_detection_button.setIcon(workspace_icon("edit", theme.primary))
        self.task_button.setIcon(workspace_icon("screens", theme.primary))
        self.presentation_button.setIcon(workspace_icon("size", theme.primary))
        self.instructions_button.setIcon(workspace_icon("edit", theme.primary))

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "oddball_import_button"):
            self._update_icons()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_detail_field_widths()

    def _make_source_card(self, role: str) -> tuple[SetupSourceCard, QLabel, QLabel]:
        title = role.capitalize()
        card = SetupSourceCard(
            f"{title} images",
            f"Choose {role} images…",
            object_name=f"setup_conditions_{role}_source_card",
            compact=True,
            show_variants=False,
            show_folder=False,
            show_details=True,
            center_title=False,
            center_content=False,
            parent=self,
        )
        card.setProperty("conditionSource", "true")
        card.status_badge.setVisible(False)
        card.setMinimumSize(_SOURCE_CARD_MIN_WIDTH, _SOURCE_CARD_HEIGHT)
        card.folder_value.setObjectName(f"setup_wizard_{role}_source_value")
        count = QLabel(self)
        count.setObjectName(f"setup_wizard_{role}_count_value")
        resolution = QLabel(self)
        resolution.setObjectName(f"setup_wizard_{role}_resolution_value")
        count.hide()
        resolution.hide()
        _configure_guided_source_card(card)
        mark_compact_action(card.choose_button, inline=True)
        card.choose_button.setObjectName(f"setup_wizard_import_{role}_folder_button")
        card.choose_requested.connect(lambda: self._import_stimulus_folder(role))
        return card, count, resolution

    def selected_condition_id(self) -> str | None:
        item = self.condition_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        return value if isinstance(value, str) else None

    def _word_editor_column(
        self,
        title: str,
        editor: QTextEdit,
        count_label: QLabel,
    ) -> QWidget:
        column = QWidget(self.words_panel)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        title_label = QLabel(title, column)
        title_label.setObjectName(f"{editor.objectName()}_label")
        title_label.setProperty("setupMetricValue", "true")
        title_label.setBuddy(editor)
        editor.setToolTip("Enter one word or short phrase per line.")
        count_label.setProperty("setupMetricLabel", "true")
        heading = QHBoxLayout()
        heading.addWidget(title_label, 1)
        heading.addWidget(count_label)
        layout.addLayout(heading)
        layout.addWidget(editor, 1)
        return column

    def _sync_detail_field_widths(self) -> None:
        buttons = (self.presentation_button, self.task_button, self.instructions_button)
        for button in buttons:
            button.ensurePolished()
        width = max(button.sizeHint().width() for button in buttons)
        for button in buttons:
            button.setFixedWidth(width)

    def refresh(self) -> None:
        project = self._document.project
        conflicts = set(category_conflict_condition_ids(project))
        self._trigger_conflicts = start_code_conflicts(project)
        stimulus_sets = {stimulus.set_id: stimulus for stimulus in project.stimulus_sets}
        selected_condition_id = self.selected_condition_id()
        with QSignalBlocker(self.condition_list):
            self.condition_list.clear()
            for condition in self._document.ordered_conditions():
                settings = condition.attentional_blink
                masking = condition_masking(project, condition)
                status = self._condition_status_text(
                    condition,
                    has_conflict=condition.condition_id in conflicts,
                    masking=masking,
                    stimulus_sets=stimulus_sets,
                )
                timing_label = (
                    f"Catch · EEG {condition.trigger_code} · random SOA"
                    if condition.masking_catch else
                    f"Masking · {masking.soa_ms:g} ms SOA" if masking is not None else
                    f"{project.settings.protocol.base_hz:g} Hz character stream"
                    if isinstance(settings, AttentionalBlinkStreamSettings)
                    else _timing_template_label(condition.duty_cycle_mode)
                )
                detail_text = (
                    timing_label if condition.masking_catch else
                    ("" if isinstance(settings, AttentionalBlinkStreamSettings)
                     else f"{timing_label} - ") +
                    status
                )
                item = QListWidgetItem(f"{condition.name}\n{detail_text}")
                item.setToolTip(
                    f"{condition.name}\nTrigger {condition.trigger_code}\n{timing_label}\n{status}"
                )
                warning = status not in {"Ready", "Masking configured"}
                if condition.masking_catch:
                    summary = "Catch · random SOA"
                elif masking:
                    summary = f"{masking.variant.title()} · {masking.soa_ms:g} ms SOA"
                elif isinstance(settings, AttentionalBlinkStreamSettings):
                    summary = f"{timing_label} · {settings.soa_ms:g} ms SOA"
                else:
                    summary = f"{status} · {timing_label}"
                if condition.special_condition is not None:
                    summary = f"{condition.special_condition.trials} trials · {status}"
                    item.setToolTip(f"{condition.name}\n{summary}\n{status}")
                if masking and warning:
                    summary = f"{status} · {summary}"
                item.setSizeHint(QSize(0, 52))
                item.setData(NAME_ROLE, condition.name)
                item.setData(TRAILING_ROLE, f"EEG {condition.trigger_code}")
                item.setData(SUMMARY_ROLE, summary)
                item.setData(WARNING_ROLE, warning)
                item.setData(Qt.ItemDataRole.UserRole, condition.condition_id)
                item.setData(
                    Qt.ItemDataRole.UserRole + 1,
                    f"{condition.name} {condition.trigger_code}".casefold(),
                )
                item.setData(Qt.ItemDataRole.AccessibleTextRole, item.toolTip())
                self.condition_list.addItem(item)
                if condition.condition_id == selected_condition_id:
                    self.condition_list.setCurrentItem(item)
            if self.condition_list.currentItem() is None and self.condition_list.count() > 0:
                first_match = next(
                    (
                        self.condition_list.item(index)
                        for index in range(self.condition_list.count())
                        if self._matches_condition_search(self.condition_list.item(index))
                    ),
                    self.condition_list.item(0),
                )
                self.condition_list.setCurrentItem(first_match)
        self._apply_condition_search()
        self._refresh_editor(has_legacy_conflicts=bool(conflicts))
        self._sync_detail_field_widths()

    def _refresh_legacy_condition_actions(self, *, has_conflicts: bool) -> None:
        can_separate = (
            self._document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
            and has_conflicts
            and any(
                item.attentional_blink is not None for item in self._document.project.conditions
            )
        )
        can_clear_unused_t2 = (
            self._document.project.experiment_category == ExperimentCategory.FPVS_ODDBALL
            and has_conflicts
            and all(item.attentional_blink is None for item in self._document.project.conditions)
        )
        self.separate_conditions_button.setText(
            "Clear unused T2 assignments..." if can_clear_unused_t2
            else "Separate oddball conditions..."
        )
        self.separate_conditions_button.setVisible(can_separate or can_clear_unused_t2)
        self.separate_conditions_button.setEnabled(self._active_task is None)
        if has_conflicts:
            self.condition_list_hint.setText(
                "This older oddball experiment retains unused T2 assignments. "
                "Clear them to continue."
                if can_clear_unused_t2 else
                "This older experiment contains incompatible conditions. "
                "Separate them into their own experiment to continue."
            )
        else:
            self.condition_list_hint.clear()
        self.condition_list_hint.setVisible(has_conflicts)

    def flush_pending_edits(self) -> None:
        self._base_words_committer.flush()
        self._oddball_words_committer.flush()

    def has_pending_edits(self) -> bool:
        condition = self._current_condition()
        pending_name = condition is not None and self.condition_name_edit.text() != condition.name
        return pending_name or any(committer.pending for committer in (
            self._base_words_committer, self._oddball_words_committer,
        ))

    def is_busy(self) -> bool:
        return self._active_task is not None

    def is_importing(self) -> bool:
        return self.is_busy() and self._import_role is not None

    def focus_setup_blocker(self) -> None:
        """Select the first incomplete condition and focus its missing field."""

        self.flush_pending_edits()
        for condition in self._document.ordered_conditions():
            if not self._trigger_ready(condition.trigger_code):
                self._select_condition(condition.condition_id)
                self.trigger_code_spin.setFocus()
                return
            masking = condition_masking(self._document.project, condition)
            if masking is not None:
                if not _masking_sources_ready(masking):
                    self._select_condition(condition.condition_id)
                    self.task_button.setFocus()
                    return
                continue
            for role in ("base", "oddball"):
                stimulus_set = self._document.get_stimulus_set(
                    condition.base_stimulus_set_id if role == "base"
                    else condition.oddball_stimulus_set_id
                )
                if stimulus_set is None:
                    self._select_condition(condition.condition_id)
                    self.task_button.setFocus()
                    return
                if self._stimulus_ready(stimulus_set):
                    continue
                self._select_condition(condition.condition_id)
                field: QWidget
                if stimulus_set.modality == StimulusModality.WORD:
                    field = self.base_words_edit if role == "base" else self.oddball_words_edit
                else:
                    field = (
                        self.base_import_button if role == "base" else self.oddball_import_button
                    )
                field.setFocus()
                return
        if not self._document.ordered_conditions():
            self.add_condition_button.setFocus()

    def _handle_current_condition_changed(self, *_args: object) -> None:
        self.flush_pending_edits()
        self._apply_condition_search()
        self._refresh_editor()

    def _matches_condition_search(self, item: QListWidgetItem) -> bool:
        terms = self.condition_search_edit.text().casefold().split()
        searchable_text = str(item.data(Qt.ItemDataRole.UserRole + 1))
        return all(term in searchable_text for term in terms)

    def _apply_condition_search(self, *_args: object) -> None:
        """Filter navigation without changing the selected condition or its draft."""

        current_item = self.condition_list.currentItem()
        matches = 0
        selected_outside_search = False
        with QSignalBlocker(self.condition_list):
            for index in range(self.condition_list.count()):
                item = self.condition_list.item(index)
                matched = self._matches_condition_search(item)
                matches += int(matched)
                selected = item is current_item
                selected_outside_search |= selected and not matched
                item.setHidden(not matched and not selected)
        if not self.condition_search_edit.text().strip():
            self.condition_search_status.clear()
            self.condition_search_status.hide()
            return
        result_text = (
            "No matches." if matches == 0 else
            "1 match." if matches == 1 else f"{matches} matches."
        )
        if selected_outside_search:
            result_text += " Selected condition kept visible."
        self.condition_search_status.setText(result_text)
        self.condition_search_status.show()

    def _trigger_ready(self, code: int) -> bool:
        return is_guided_trigger_code(code) and code not in self._trigger_conflicts

    def _condition_status_text(
        self,
        condition: Condition,
        *,
        has_conflict: bool,
        masking: MaskingSettings | None,
        stimulus_sets: dict[str, StimulusSet],
    ) -> str:
        if has_conflict:
            return "Needs separation"
        if not self._trigger_ready(condition.trigger_code):
            return "Needs trigger"
        if masking is not None:
            return ("Masking configured" if _masking_sources_ready(masking)
                    else "Configure masking sources")
        base_set = stimulus_sets.get(condition.base_stimulus_set_id)
        oddball_set = stimulus_sets.get(condition.oddball_stimulus_set_id)
        if base_set is None or oddball_set is None:
            return "Missing stimulus sources"
        if base_set.modality == StimulusModality.IMAGE:
            return "Ready" if (
                self._stimulus_ready(base_set) and self._stimulus_ready(oddball_set)
                and (
                    condition.attentional_blink is None
                    or condition.t2_stimulus_set_id is not None
                    and self._stimulus_ready(
                        self._document.get_condition_stimulus_set(condition.condition_id, "t2")
                    )
                )
            ) else "Needs images"
        elif self._stimulus_ready(base_set) and self._stimulus_ready(oddball_set):
            return "Ready"
        else:
            return "Needs words" if base_set.modality == StimulusModality.WORD else "Needs images"

    def _current_condition(self) -> Condition | None:
        condition_id = self.selected_condition_id()
        return self._document.get_condition(condition_id) if condition_id else None

    def _refresh_paradigms(
        self, condition: Condition | None, masking: MaskingSettings | None, has_conflicts: bool,
    ) -> None:
        project = self._document.project
        oddball = project.experiment_category == ExperimentCategory.FPVS_ODDBALL
        native_blink = (
            project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
            and not has_conflicts and is_letter_stream_project(self._document)
        )
        self.add_special_button.setVisible(oddball or native_blink)
        self.add_special_button.setEnabled(
            not self.is_busy() and (oddball or condition is not None)
        )
        self.edit_blink_action.setVisible(native_blink)
        self.recall_action.setVisible(native_blink)
        self.add_detection_action.setVisible(oddball)
        self.edit_masking_action.setVisible(oddball and masking is not None)
        self.edit_masking_action.setEnabled(not has_conflicts)
        self.masking_menu.menuAction().setVisible(oddball and masking is None)
        if not oddball or masking is not None:
            return
        reason = ""
        if has_conflicts:
            reason = "resolve legacy assignments first"
        elif condition is None:
            reason = "add a condition first"
        elif condition.special_condition is not None:
            reason = "select an ordinary condition"
        elif project.condition_modifiers:
            bindings = (*condition.pre_task_bindings, *condition.post_task_bindings)
            bound = {binding.task_id for binding in bindings}
            if any(
                bound.intersection(modifier.pre_task_ids)
                or bound.intersection(modifier.post_task_ids)
                for modifier in project.condition_modifiers
            ):
                reason = "select a condition without an activity"
        self.masking_menu.setTitle(f"Masking ({reason})" if reason else "Masking")
        self.masking_menu.menuAction().setEnabled(not reason)

    def _refresh_editor(self, *, has_legacy_conflicts: bool | None = None) -> None:
        condition = self._current_condition()
        if has_legacy_conflicts is None:
            has_legacy_conflicts = bool(category_conflict_condition_ids(self._document.project))
        self._refresh_legacy_condition_actions(has_conflicts=has_legacy_conflicts)
        enabled = condition is not None and not self.is_busy()
        self.condition_list.setEnabled(not self.is_busy())
        self.condition_search_edit.setEnabled(not self.is_busy())
        self.add_condition_button.setEnabled(not self.is_busy())
        recipe = condition.special_condition if condition else None
        self.detection_label.setVisible(recipe is not None)
        self.edit_detection_button.setVisible(recipe is not None)
        self.edit_detection_button.setEnabled(enabled)
        if recipe is not None:
            self.edit_detection_button.setText(
                f"{recipe.trials} trials × {recipe.images_per_trial} images · Edit…"
            )
            self.edit_detection_button.setToolTip(
                f"{recipe.target_trials} trials with an oddball at image "
                f"{recipe.oddball_position}. {recipe.question}"
            )
        ab = self._document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
        stream = condition is not None and isinstance(
            condition.attentional_blink, AttentionalBlinkStreamSettings,
        )
        masking = condition_masking(self._document.project, condition) if condition else None
        if not stream:
            self.task_button.setToolTip("Set up tasks before or after this condition.")
        self._refresh_paradigms(condition, masking, has_legacy_conflicts)
        self.first_condition_help.setVisible(condition is None)
        self.identity_row.setVisible(condition is not None)
        self.inspector.setVisible(condition is not None)
        self.inspector_rule.setVisible(condition is not None)
        self.stream_summary.hide()
        self.ab_stream_summary.hide()
        self.appearance_row.setVisible(not stream and masking is None)
        self.appearance_label.setVisible(not stream and masking is None)
        self.trigger_label.setText(
            "T1 trigger code" if stream else "Trigger code"
            if ab or masking is not None or recipe is not None else "Condition start code"
        )
        self.add_catch_condition_button.setVisible(masking is not None)
        self.catch_schedule_title.setVisible(masking is not None)
        self.catch_schedule_summary.setVisible(masking is not None)
        catch_block_reason = (
            masking_catch_condition_block_reason(self._document.project, condition.condition_id)
            if masking is not None and condition is not None else "Select a Masking condition."
        )
        self.add_catch_condition_button.setEnabled(
            catch_block_reason is None and self._active_task is None
        )
        self.add_catch_condition_button.setToolTip(
            catch_block_reason or "Add one target-absent condition to this variant block."
        )
        self.sources_row.hide()
        self.modality_label.setVisible(not ab and masking is None and recipe is None)
        self.modality_combo.setVisible(not ab and masking is None and recipe is None)
        self.presentation_mode_label.setVisible(not ab and masking is None)
        self.presentation_mode_row.setVisible(not ab and masking is None)
        self.aperture_label.hide()
        self.aperture_button.hide()
        show_repeats = not ab and masking is None and recipe is None
        project = self._document.project
        show_markers = project.settings.triggers.marker_mode == "every_image" or (
            not ab and bool(project.conditions) and (
                show_repeats or any(
                    supports_every_image_markers(project, row) for row in project.conditions
                )
            )
        )
        self.all_conditions_section.setVisible(show_repeats or show_markers)
        self.repeats_rule.setVisible(show_repeats or show_markers)
        self.target_repeats_label.setVisible(show_repeats)
        self.target_repeats_spin.setVisible(show_repeats)
        self.repeat_calculator_button.setVisible(show_repeats)
        self.event_markers_row.setVisible(show_markers)
        self.event_markers_button.setEnabled(not self.is_busy())
        triggers = project.settings.triggers
        marker_summary = (
            "Every image" if triggers.marker_mode == "every_image" else "Starts + oddballs"
        )
        if triggers.fixation_lead_in_code is not None:
            marker_summary += f" · Fixation {triggers.fixation_lead_in_code}"
        self.event_markers_summary.setText(marker_summary)
        self.event_markers_button.setAccessibleDescription(
            f"{marker_summary}. Oddball code {triggers.oddball_trigger_code}."
        )
        self.instructions_label.setVisible(masking is None)
        self.instructions_row.setVisible(masking is None)
        self.duplicate_condition_button.setToolTip(
            "The copy shares masking settings. To change only its stimuli or questions,\n"
            "choose Make independent in Participant screens." if masking is not None else ""
        )
        for widget in (
            self.condition_name_edit,
            self.trigger_code_spin,
            self.modality_combo,
            self.presentation_button,
            self.task_button,
            self.timing_template_combo,
            self.aperture_button,
            self.repeat_calculator_button,
            self.instructions_button,
            self.base_words_edit,
            self.oddball_words_edit,
            self.duplicate_condition_button,
            self.remove_condition_button,
            self.base_import_button,
            self.oddball_import_button,
        ):
            widget.setEnabled(enabled)
        if condition is not None and condition.masking_catch:
            self.duplicate_condition_button.setEnabled(False)
            self.duplicate_condition_button.setToolTip(
                "Each variant allows one catch. To add another, select a regular\n"
                "Masking condition in a different variant."
            )
        if condition is None:
            self.condition_scope_label.setText("Add your first condition")
            self.condition_scope_label.setToolTip("")
            self.condition_scope_label.setAccessibleDescription("")
            self.presentation_mode_help.setText("")
            self.presentation_mode_help.hide()
            with QSignalBlocker(self.condition_name_edit):
                self.condition_name_edit.clear()
                self.condition_name_edit.setToolTip("")
            with QSignalBlocker(self.trigger_code_spin):
                self.trigger_code_spin.setValue(1)
            with QSignalBlocker(self.modality_combo):
                self.modality_combo.setCurrentIndex(0)
            _sync_timing_template_combo(
                self.timing_template_combo,
                modality=StimulusModality.IMAGE,
                selected_mode=None,
            )
            with QSignalBlocker(self.target_repeats_spin):
                self.target_repeats_spin.setValue(
                    self._document.project.settings.condition_defaults.target_repeats_per_image
                )
            with QSignalBlocker(self.base_words_edit):
                self.base_words_edit.clear()
            with QSignalBlocker(self.oddball_words_edit):
                self.oddball_words_edit.clear()
            self.base_words_count.setText("0 words")
            self.oddball_words_count.setText("0 words")
            self.sources_row.hide()
            self.words_panel.setVisible(False)
            self.presentation_summary_label.setText("No selection")
            self.task_summary_label.set_summary("No selection")
            self._set_checklist_statuses(False, False, False, False)
            self._set_source_summary(None, role="base")
            self._set_source_summary(None, role="oddball")
            return

        self.condition_scope_label.setText(
            "Explicit detection" if recipe else
            f"Condition {self.condition_list.currentRow() + 1} of {self.condition_list.count()}"
        )
        self.condition_scope_label.setToolTip(condition.name)
        self.condition_scope_label.setAccessibleDescription(f"Editing {condition.name}")
        self.task_summary_label.set_summary(
            condition_modifier_summary(self._document, condition.condition_id)
        )
        self.instructions_summary.setText("Included" if condition.instructions else "None")
        with QSignalBlocker(self.condition_name_edit):
            self.condition_name_edit.setText(condition.name)
            self.condition_name_edit.setToolTip(condition.name)
        with QSignalBlocker(self.trigger_code_spin):
            self.trigger_code_spin.unavailable_codes = self._document.unavailable_start_codes()
            self.trigger_code_spin.setValue(condition.trigger_code)
        base_set = self._document.get_stimulus_set(condition.base_stimulus_set_id)
        oddball_set = self._document.get_stimulus_set(condition.oddball_stimulus_set_id)
        if masking is not None or base_set is None or oddball_set is None:
            self.words_panel.hide()
            if masking is not None:
                self.stream_summary.set_facts(
                    f"{masking.variant.title()} masking",
                    ("Base visuals", str(len(masking.base_visuals))),
                    ("Target visuals", "Absent" if condition.masking_catch
                     else str(len(masking.target_visuals))),
                    ("SOA", "Random" if condition.masking_catch else f"{masking.soa_ms:g} ms"),
                )
                self.catch_schedule_summary.setText(
                    f"No target is shown. Runs once per {masking.variant.title()} block at a "
                    "random position, using an SOA sampled from the selected ordinary conditions "
                    "of that variant. When launched alone, it samples from all ordinary "
                    "conditions of that variant in this project."
                    if condition.masking_catch else catch_block_reason or
                    "Add a catch condition for one extra target-absent sequence in this variant "
                    "block. Its position and SOA are randomized."
                )
            if not has_legacy_conflicts:
                self.condition_list_hint.setText(
                    f"{masking.variant.title()} catch · once per variant block. "
                    "Its EEG marker is the condition's Trigger Code."
                    if masking is not None and condition.masking_catch else
                    "Edit sources, colors and questions in Participant screens."
                    if masking is not None else
                    "This condition has no stimulus sources. Add a condition modifier "
                    "or create a condition with image or word sources."
                )
                self.condition_list_hint.show()
            self.presentation_button.setEnabled(False)
            self.modality_combo.setEnabled(False)
            return
        modality = base_set.modality
        trigger_ready = self._trigger_ready(condition.trigger_code)
        base_ready = self._stimulus_ready(base_set)
        oddball_ready = self._stimulus_ready(oddball_set)
        modulated = condition.duty_cycle_mode == DutyCycleMode.SINUSOIDAL
        show_aperture = (
            modality == StimulusModality.IMAGE and not ab
            and masking is None and not condition.masking_catch
        )
        self.aperture_label.setVisible(show_aperture)
        self.aperture_button.setVisible(show_aperture)
        background = condition.presentation.gaussian_background
        aperture = condition.presentation.aperture
        name = background_name(background) if background else aperture_name(aperture)
        self.aperture_button.setText(f"{name}…")
        hint = (
            background_summary(background) if background else aperture_summary(aperture)
            if aperture else "Fade the edges of base and oddball images toward the display color."
        )
        self.aperture_button.setToolTip(hint)
        self.aperture_button.setAccessibleDescription(hint)
        fade_hint = (
            "Fades to the background set in Display & Session." if background is None
            else "Fades to this condition’s image background."
        )
        self.presentation_mode_help.setText(fade_hint if modulated else "")
        self.presentation_mode_help.setVisible(modulated)
        if modulated:
            self.presentation_mode_help.setMinimumHeight(
                self.presentation_mode_help.fontMetrics().height()
            )
        with QSignalBlocker(self.modality_combo):
            self.modality_combo.setCurrentIndex(self.modality_combo.findData(modality.value))
        _sync_timing_template_combo(
            self.timing_template_combo,
            modality=modality,
            selected_mode=condition.duty_cycle_mode,
        )
        with QSignalBlocker(self.target_repeats_spin):
            self.target_repeats_spin.setValue(
                self._document.project.settings.condition_defaults.target_repeats_per_image
            )
        if not self._base_words_committer.pending and not self.base_words_edit.hasFocus():
            _sync_text_editor_contents(self.base_words_edit, "\n".join(base_set.words))
        if not self._oddball_words_committer.pending and not self.oddball_words_edit.hasFocus():
            _sync_text_editor_contents(self.oddball_words_edit, "\n".join(oddball_set.words))
        self.base_words_count.setText(f"{base_set.word_count} words")
        self.oddball_words_count.setText(f"{oddball_set.word_count} words")
        word_mode = modality == StimulusModality.WORD
        self.sources_row.setVisible(not word_mode and not stream)
        self.words_panel.setVisible(word_mode and not stream)
        self.base_import_button.setEnabled(enabled and not word_mode)
        self.oddball_import_button.setEnabled(enabled and not word_mode)
        for role, button in (
            ("base", self.base_import_button), ("oddball", self.oddball_import_button),
        ):
            button.setText(
                "Importing…" if self._import_role == role
                else f"Choose {role} images…"
            )
        presentation_summary = condition_presentation_summary(
            self._document, condition.condition_id
        )
        self.presentation_summary_label.setText(
            "Project defaults"
            if condition.presentation == ConditionPresentationSettings(
                gaussian_background=background, aperture=aperture,
            )
            else "Custom settings"
        )
        self.presentation_summary_label.setToolTip(presentation_summary)
        self.presentation_button.setToolTip(presentation_summary)
        self.presentation_button.setAccessibleDescription(presentation_summary)
        self._set_checklist_statuses(True, trigger_ready, base_ready, oddball_ready)
        self._set_source_summary(base_set, role="base")
        self._set_source_summary(oddball_set, role="oddball")
        if stream:
            settings = condition.attentional_blink
            assert isinstance(settings, AttentionalBlinkStreamSettings)
            protocol = self._document.project.settings.protocol
            description = describe_attentional_blink_stream(
                base_hz=protocol.base_hz, cycle_slots=protocol.oddball_every_n,
                soa_ms=settings.soa_ms, t2_slot_index=settings.t2_slot_index,
            )
            recall_help = (
                "Two questions after each burst record and score T1 and T2 recall separately."
                if any(item.task_id == "ab-recall" for item in condition.post_task_bindings)
                else "The saved participant questions are preserved for this condition."
            )
            self.stream_summary.set_facts(
                "Character stream",
                ("SOA", f"{description.soa_ms:g} ms"),
                ("Intervening distractors", str(description.intervening_digits)),
                ("Character duration", f"{description.item_ms:g} ms"),
            )
            self.ab_stream_summary.setText(
                f"SOA {description.soa_ms:g} ms · {description.intervening_digits} distractors "
                f"between T1 and T2 · {description.item_ms:g} ms per character.\n\n"
                + recall_help
            )
            self.task_button.setToolTip(recall_help)

    def _set_checklist_statuses(
        self,
        named: bool,
        trigger_ready: bool,
        base_ready: bool,
        oddball_ready: bool,
    ) -> None:
        name_status = "Complete" if named else ""
        trigger_status = "Complete" if trigger_ready else "Use a trigger code of 1 or higher"
        condition = self._current_condition()
        if condition is not None and condition.trigger_code in RESERVED_TRIGGER_CODES:
            trigger_status = "Reserved by Studio"
        elif condition is not None and condition.trigger_code in self._trigger_conflicts:
            trigger_status = "Already in use"
        self.trigger_check_status.setToolTip(
            self._trigger_conflicts.get(condition.trigger_code, "") if condition else ""
        )
        modality = None
        if condition is not None:
            modality = self._document.get_condition_stimulus_set(
                condition.condition_id,
                "base",
            ).modality
        if modality == StimulusModality.WORD:
            base_missing = "Base Words Not Configured"
            oddball_missing = "Oddball Words Not Configured"
        else:
            base_missing = "Base Images Not Selected"
            oddball_missing = "Oddball Images Not Selected"
        base_status = "Complete" if base_ready else base_missing
        oddball_status = "Complete" if oddball_ready else oddball_missing
        self.name_check_status.setText(name_status)
        self.trigger_check_status.setText(trigger_status)
        self.base_check_status.setText(base_status)
        self.oddball_check_status.setText(oddball_status)

    def _set_source_summary(self, stimulus_set: StimulusSet | None, *, role: str) -> None:
        source_value = self.base_source_value if role == "base" else self.oddball_source_value
        count_value = self.base_count_value if role == "base" else self.oddball_count_value
        resolution_value = (
            self.base_resolution_value if role == "base" else self.oddball_resolution_value
        )
        source_card = self.base_source_card if role == "base" else self.oddball_source_card
        source_card.set_source_details(
            str(self._document.project_root / stimulus_set.source_dir)
            if stimulus_set is not None
            and stimulus_set.modality == StimulusModality.IMAGE
            and stimulus_set.source_dir
            and stimulus_set.image_count > 0
            else ""
        )
        if stimulus_set is None:
            folder = "Not configured"
            count = "0 images"
            resolution = "Not imported"
            variants = "original"
        elif stimulus_set.modality == StimulusModality.WORD:
            folder = "Word list"
            count = f"{stimulus_set.word_count} words"
            resolution = "Text"
            variants = "word"
        else:
            folder = stimulus_set.source_dir or "Not configured"
            count = f"{stimulus_set.image_count} images"
            resolution = _resolution_text(stimulus_set.resolution)
            variants = ", ".join(item.value for item in stimulus_set.available_variants)
        source_value.set_path_text(folder, max_length=86)
        count_value.setText(count)
        resolution_value.setText(resolution)
        source_card.set_source_state(
            ready=stimulus_set is not None and self._stimulus_ready(stimulus_set),
            folder=folder,
            image_count=count,
            resolution=resolution,
            variants=variants,
        )

    def _add_condition(self) -> None:
        self.flush_pending_edits()
        try:
            condition_id = self._document.create_condition()
        except Exception as error:
            _show_error_dialog(self, "Condition Error", error)
            return
        self._select_condition(condition_id)

    def enable_new_blink(self, request: Callable[[], None]) -> None:
        """Only a host with a guarded new-project handoff can offer this shortcut."""
        if self._document.project.experiment_category == ExperimentCategory.FPVS_ODDBALL:
            menu = self.add_special_button.menu()
            menu.addSeparator()
            menu.addAction("Attentional Blink (new experiment)…", request)

    def _edit_blink(self) -> None:
        condition_id = self.selected_condition_id()
        if self.is_busy() or condition_id is None or not is_letter_stream_project(self._document):
            return
        self.flush_pending_edits()
        dialog = AttentionalBlinkDialog(self._document, condition_id=condition_id, parent=self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.refresh()
                self._select_condition(dialog.editor.selected_condition_id)
        finally:
            dialog.deleteLater()

    def _open_recall(self) -> None:
        condition_id = self.selected_condition_id()
        if condition_id is not None and is_letter_stream_project(self._document):
            self.open_review_screen(condition_id, action="recall")

    def _open_masking(self, variant: str | None = None) -> None:
        condition = self._current_condition()
        if condition is None or condition.special_condition is not None or self.is_busy():
            return
        settings = condition_masking(self._document.project, condition)
        if settings is not None:
            if not self.edit_masking_action.isEnabled():
                return
            variant = settings.variant
        elif not self.masking_menu.menuAction().isEnabled():
            return
        if variant is not None:
            self.open_review_screen(condition.condition_id, masking_variant=variant)

    def _edit_detection(self, *, create: bool) -> None:
        if self.is_busy():
            return
        self.flush_pending_edits()
        current = None if create else self._current_condition()
        if not create and (current is None or current.special_condition is None):
            return
        project = self._document.project
        dialog = ExplicitDetectionDialog(
            self, current.special_condition if current else None,
            project_image_mode=effective_randomization_modes(project).stimulus,
            occupied_marker_codes=assigned_event_marker_codes(
                project, omit_detection_for=current.condition_id if current else None,
            ),
            condition_code=current.trigger_code if current else None,
            target_code=project.settings.triggers.oddball_trigger_code,
        )
        try:
            if not dialog.exec() or dialog.design is None:
                return
            if current is None:
                condition_id = self._document.create_condition(special=dialog.design)
            else:
                condition_id = current.condition_id
                self._document.update_condition(condition_id, special_condition=dialog.design)
        except Exception as error:
            _show_error_dialog(self, "Explicit detection", error)
            return
        finally:
            dialog.deleteLater()
        self.condition_search_edit.clear()
        self.refresh()
        self._select_condition(condition_id)

    def _duplicate_condition(self) -> None:
        self.flush_pending_edits()
        condition_id = self.selected_condition_id()
        if condition_id is None:
            return
        try:
            duplicated_id = self._document.duplicate_condition(condition_id)
        except Exception as error:
            _show_error_dialog(self, "Condition Error", error)
            return
        self._select_condition(duplicated_id)

    def _add_catch_condition(self) -> None:
        self.flush_pending_edits()
        source_id = self.selected_condition_id()
        if source_id is None:
            return
        try:
            condition_id = self._document.add_masking_catch_condition(source_id)
        except Exception as error:
            _show_error_dialog(self, "Catch Condition Error", error)
            return
        self._select_condition(condition_id)

    def _remove_condition(self) -> None:
        self.flush_pending_edits()
        condition_id = self.selected_condition_id()
        if condition_id is None:
            return
        try:
            self._document.remove_condition(condition_id)
        except Exception as error:
            _show_error_dialog(self, "Condition Error", error)
            return

    def _apply_name(self) -> None:
        condition_id = self.selected_condition_id()
        if condition_id is None:
            return
        current = self._document.get_condition(condition_id)
        if current is not None and current.name == self.condition_name_edit.text():
            return
        try:
            self._document.update_condition(condition_id, name=self.condition_name_edit.text())
        except Exception as error:
            _show_error_dialog(self, "Condition Error", error)
            self.refresh()

    def _apply_trigger_code(self) -> None:
        condition_id = self.selected_condition_id()
        if condition_id is None:
            return
        try:
            self._document.update_condition(
                condition_id,
                trigger_code=self.trigger_code_spin.value(),
            )
        except Exception as error:
            _show_error_dialog(self, "Condition Error", error)
            self.refresh()

    def open_event_markers(self) -> None:
        project = self._document.project
        if self.is_busy() or (
            not project.conditions and project.settings.triggers.marker_mode != "every_image"
        ):
            return
        if existing := self.findChild(EventMarkersDialog):
            existing.raise_()
            existing.activateWindow()
            return
        dialog = EventMarkersDialog(
            self._document,
            selected_condition_id=self.selected_condition_id(),
            editable=(
                not self._document.setup_locked
                or self._document.setup_edit_authorization is not None
            ),
            parent=self,
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        open_dialog_from(dialog, self.event_markers_button)

    def _apply_target_repeats(self) -> None:
        try:
            self._document.update_condition_defaults(
                target_repeats_per_image=self.target_repeats_spin.value(),
            )
        except Exception as error:
            _show_error_dialog(self, "Condition Defaults Error", error)
            self.refresh()

    def _apply_timing_template(self) -> None:
        condition_id = self.selected_condition_id()
        if condition_id is None:
            return
        try:
            mode = DutyCycleMode(str(self.timing_template_combo.currentData()))
            self._document.update_condition_timing_template(condition_id, mode)
        except Exception as error:
            _show_error_dialog(self, "Condition Timing Error", error)
            self.refresh()

    def _open_repeat_calculator(self) -> None:
        condition_id = self.selected_condition_id()
        condition = self._current_condition()
        if condition_id is None or condition is None:
            return
        rows = [
            row
            for row in condition_stimulus_repeat_guidance(
                self._document.project,
                refresh_hz=self._document.project.settings.display.preferred_refresh_hz,
            )
            if row.condition_id == condition_id
        ]
        base_row = next((row for row in rows if row.role == "base"), None)
        oddball_row = next((row for row in rows if row.role == "oddball"), None)
        if base_row is None or oddball_row is None:
            return
        dialog = RepeatCalculatorDialog(
            condition_name=condition.name,
            base_row=base_row,
            oddball_row=oddball_row,
            parent=self,
        )
        dialog.exec()

    def _open_instructions(self) -> None:
        condition = self._current_condition()
        if condition is None or self.is_busy():
            return
        dialog = ParticipantInstructionsDialog(
            condition_name=condition.name, instructions=condition.instructions, parent=self,
        )
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            instructions = dialog.text_edit.toPlainText()
        finally:
            dialog.deleteLater()
        if instructions == condition.instructions:
            return
        try:
            self._document.update_condition(condition.condition_id, instructions=instructions)
        except Exception as error:
            _show_error_dialog(self, "Condition Error", error)
            self.refresh()

    def _open_image_aperture(self) -> None:
        condition_id = self.selected_condition_id()
        condition = self._document.get_condition(condition_id) if condition_id else None
        if condition is None or self.is_busy():
            return
        dialog = ImageApertureDialog(self._document, condition, parent=self)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            selected = dialog.selection()
        finally:
            # Release the decoded sample as soon as this editor closes.
            dialog.deleteLater()
        if selected != condition.presentation:
            try:
                self._document.set_condition_presentation(condition.condition_id, selected)
            except Exception as error:
                _show_error_dialog(self, "Image Aperture Error", error)
                self.refresh()

    def _open_presentation_settings(self) -> None:
        condition_id = self.selected_condition_id()
        if condition_id is None:
            return
        dialog = PresentationSettingsDialog(
            self._document,
            condition_id=condition_id,
            parent=self,
        )
        dialog.exec()

    def _open_task_settings(self) -> None:
        condition_id = self.selected_condition_id()
        if condition_id is not None:
            self.open_review_screen(condition_id)

    def select_review_condition(self, condition_id: str) -> bool:
        """Select by saved identity, retaining any active search filter."""
        if self.is_busy() or self._document.get_condition(condition_id) is None:
            return False
        self.flush_pending_edits()
        self._select_condition(condition_id)
        return self.selected_condition_id() == condition_id

    def open_review_screen(
        self, condition_id: str, *, page: SequencePage | None = None,
        phase: TaskPhase | None = None, action: str = "screen",
        masking_variant: str | None = None,
    ) -> None:
        """Use the same detached workspace from Conditions and Review."""
        if self.is_busy() or self._document.get_condition(condition_id) is None:
            return
        self.flush_pending_edits()
        dialog = ConditionModifierDialog(
            self._document,
            condition_id=condition_id,
            fpvs_root=self._load_fpvs_root_dir() if self._load_fpvs_root_dir else None,
            start_on_stream=True,
            parent=self,
        )
        try:
            if masking_variant is not None:
                dialog.select_masking(masking_variant)
            elif action == "recall":
                dialog.select_recall_question()
            elif page is not None or action != "screen":
                dialog.prepare_review(page=page, phase=phase, action=action)
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _separate_conditions(self) -> None:
        if self._active_task is not None:
            return
        self.flush_pending_edits()
        if self._document.project.experiment_category == ExperimentCategory.FPVS_ODDBALL:
            answer = QMessageBox.question(
                self, "Clear unused T2 assignments",
                "Remove unused T2 assignments from this FPVS Oddball Paradigm experiment? "
                "The image files and all ordinary oddball settings will be preserved. "
                "Save the experiment to keep this change.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Yes:
                for condition in self._document.ordered_conditions():
                    if (condition.t2_stimulus_set_id is not None
                            or condition.isi_stimulus_set_id is not None):
                        self._document.update_condition(
                            condition.condition_id,
                            t2_stimulus_set_id=None, isi_stimulus_set_id=None,
                        )
            return
        answer = QMessageBox.question(
            self, "Separate experiment types",
            "Create a separate FPVS Oddball Paradigm experiment with copies of the "
            "oddball conditions "
            "and image files, and save this experiment with only its Attentional-Blink conditions? "
            "Existing images and previous run records will be preserved.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        snapshot = self._document.project.model_copy(deep=True)
        manifest = self._document.manifest
        manifest = manifest.model_copy(deep=True) if manifest is not None else None
        project_root = self._document.project_root
        self._active_task = ProgressTask(
            parent_widget=self,
            label="Separating experiment conditions and preserving image files...",
            callback=lambda: separate_legacy_mixed_project(project_root, snapshot, manifest),
        )
        self._active_task.succeeded.connect(self._on_separation_succeeded)
        self._active_task.failed.connect(self._on_separation_failed)
        self._active_task.finished.connect(self._on_condition_task_finished)
        self._refresh_editor()
        self.busy_changed.emit(True)
        self._active_task.start()

    def _on_separation_failed(self, error: object) -> None:
        _show_error_dialog(
            self, "Could not separate experiments",
            _coerce_exception(error),
        )

    def _on_separation_succeeded(self, result: object) -> None:
        if not isinstance(result, SeparatedProjects):
            raise TypeError("Unexpected experiment separation result.")
        self._document.accept_separated_project(result.attentional_blink)
        QMessageBox.information(
            self, "Experiments separated",
            "This experiment now contains only Attentional-Blink conditions. "
            f"The FPVS Oddball Paradigm experiment is saved at:\n{result.oddball_root}",
        )

    def _apply_modality(self) -> None:
        condition_id = self.selected_condition_id()
        if condition_id is None:
            return
        modality_value = self.modality_combo.currentData()
        try:
            modality = StimulusModality(str(modality_value))
            self.flush_pending_edits()
            try:
                self._document.set_condition_stimulus_modality(condition_id, modality=modality)
            except StimulusTypeChangeRequiresConfirmation:
                previous = self._document.get_condition_stimulus_set(condition_id, "base").modality
                labels = {StimulusModality.IMAGE: "images", StimulusModality.WORD: "words"}
                answer = QMessageBox.warning(
                    self,
                    "Change Stimulus Type",
                    f"Warning: changing your stimuli type from {labels[previous]} to "
                    f"{labels[modality]} will clear previous selections for this condition. "
                    "Are you sure you want to continue?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    self.refresh()
                    return
                self._document.set_condition_stimulus_modality(
                    condition_id, modality=modality, clear_existing=True,
                )
        except Exception as error:
            _show_error_dialog(self, "Condition Error", error)
            self.refresh()

    def _schedule_base_words_commit(self) -> None:
        self._pending_base_words_condition_id = self.selected_condition_id()
        self._base_words_committer.schedule()

    def _schedule_oddball_words_commit(self) -> None:
        self._pending_oddball_words_condition_id = self.selected_condition_id()
        self._oddball_words_committer.schedule()

    def _apply_base_words(self) -> None:
        self._apply_words(role="base")

    def _apply_oddball_words(self) -> None:
        self._apply_words(role="oddball")

    def _apply_words(self, *, role: str) -> None:
        condition_id = (
            self._pending_base_words_condition_id
            if role == "base"
            else self._pending_oddball_words_condition_id
        ) or self.selected_condition_id()
        if role == "base":
            self._pending_base_words_condition_id = None
            text = self.base_words_edit.toPlainText()
        else:
            self._pending_oddball_words_condition_id = None
            text = self.oddball_words_edit.toPlainText()
        if condition_id is None:
            return
        words = [line.strip() for line in text.splitlines() if line.strip()]
        try:
            self._document.update_condition_words(condition_id, role=role, words=words)
        except Exception as error:
            _show_error_dialog(self, "Word Stimulus Error", error)
            self.refresh()

    def _import_stimulus_folder(self, role: str) -> None:
        condition_id = self.selected_condition_id()
        if condition_id is None or self.is_busy():
            return
        directory = QFileDialog.getExistingDirectory(
            self,
            f"Choose {role.title()} Stimulus Folder",
            str(self._stimulus_dialog_start_dir()),
        )
        if not directory:
            return
        root, source_dir = self._document.project_root, Path(directory)
        task = BackgroundTask(
            parent_widget=self,
            callback=lambda: import_designer_source(root, condition_id, role, source_dir),
        )
        self._active_task = task
        self._import_role = role
        task.succeeded.connect(lambda result: self._on_source_imported(condition_id, role, result))
        task.failed.connect(self._on_source_import_failed)
        task.finished.connect(self._on_condition_task_finished)
        self._refresh_editor()
        self.busy_changed.emit(True)
        task.start()

    def _on_source_imported(self, condition_id: str, role: str, result: object) -> None:
        summary, source = cast(tuple[StimulusSetInspectionSummary, StimulusSet], result)
        try:
            self._document.apply_designer_source(
                condition_id, role=role, stimulus_set=source, summary=summary,
            )
        except Exception as error:
            _show_error_dialog(self, "Stimulus Import Error", error)

    def _on_source_import_failed(self, error: object) -> None:
        _show_error_dialog(self, "Stimulus Import Error", _coerce_exception(error))

    def _stimulus_dialog_start_dir(self) -> Path:
        project_stimuli_dir = stimuli_dir(self._document.project_root)
        return project_stimuli_dir if project_stimuli_dir.exists() else self._document.project_root

    def _on_condition_task_finished(self) -> None:
        self._active_task = None
        self._import_role = None
        self._refresh_editor()
        self.busy_changed.emit(False)

    def _select_condition(self, condition_id: str) -> None:
        for index in range(self.condition_list.count()):
            item = self.condition_list.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == condition_id:
                self.condition_list.setCurrentItem(item)
                break

    @staticmethod
    def _stimulus_ready(stimulus_set: StimulusSet) -> bool:
        if stimulus_set.modality == StimulusModality.IMAGE:
            return stimulus_set.image_count > 0
        if stimulus_set.modality == StimulusModality.WORD:
            return stimulus_set.word_count > 0
        return False
