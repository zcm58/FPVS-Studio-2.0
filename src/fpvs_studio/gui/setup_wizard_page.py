"""Guided setup wizard for FPVS Studio projects."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from math import ceil
from pathlib import Path

from PySide6.QtCore import QEvent, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.attentional_blink_stream import describe_attentional_blink_stream
from fpvs_studio.core.compiler_masking import validate_masking_settings
from fpvs_studio.core.condition_timing import effective_condition_base_hz
from fpvs_studio.core.enums import ExperimentCategory, PresentationUnit, StimulusModality
from fpvs_studio.core.experiment_categories import category_conflict_condition_ids
from fpvs_studio.core.image_layout import image_layout
from fpvs_studio.core.masking import condition_masking, is_masking_project
from fpvs_studio.core.models import (
    AttentionalBlinkStreamSettings,
    Condition,
    ProjectFile,
)
from fpvs_studio.core.presentation import PresentationRole, resolve_role_presentation
from fpvs_studio.core.randomization import (
    effective_randomization_modes,
    supports_independent_randomization,
)
from fpvs_studio.core.session_ordering import (
    condition_presentation_counts,
    session_presentation_count,
)
from fpvs_studio.core.trigger_codes import (
    reserved_assignments,
    reserved_code_message,
    start_code_conflicts,
)
from fpvs_studio.core.validation import condition_fixation_guidance
from fpvs_studio.gui.assets_pages import AssetsPage
from fpvs_studio.gui.attentional_blink_character_size import AttentionalBlinkCharacterSizeEditor
from fpvs_studio.gui.attentional_blink_stream_designer import is_letter_stream_project
from fpvs_studio.gui.components import (
    PAGE_SECTION_GAP,
    NonHomePageShell,
    SectionCard,
    apply_setup_wizard_theme,
    configure_setup_form,
    mark_compact_action,
    mark_form_field_action,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.condition_pages import ConditionsPage
from fpvs_studio.gui.condition_setup_step import (
    ConditionSetupStep,
    is_guided_trigger_code,
)
from fpvs_studio.gui.condition_timing_table import ConditionTimingTable
from fpvs_studio.gui.demographics_setup_step import DemographicsSetupStep
from fpvs_studio.gui.design_system import resolve_studio_theme
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.document_stimuli import condition_image_set_requires_normalization
from fpvs_studio.gui.fixation_settings_page import fixation_review
from fpvs_studio.gui.gaussian_background_dialog import aperture_name, background_name
from fpvs_studio.gui.image_normalization_dialog import ImageNormalizationDialog
from fpvs_studio.gui.presentation_settings_dialog import presentation_defaults_summary
from fpvs_studio.gui.project_overview_page import ProjectOverviewEditor
from fpvs_studio.gui.review_flow import ReviewPane
from fpvs_studio.gui.run_page import RunPage
from fpvs_studio.gui.runtime_settings_page import (
    DisplaySettingsEditor,
    ImageDisplaySizeEditor,
    display_pixel_size,
)
from fpvs_studio.gui.session_pages import FixationSettingsEditor, SessionStructureEditor
from fpvs_studio.gui.setup_navigation import SetupNavigation
from fpvs_studio.gui.window_helpers import (
    LauncherReadinessReport,
    _coerce_exception,
    _color_text,
    _first_missing_sources,
    _launcher_readiness_report,
    _mixed_presentation_order,
    _show_error_dialog,
    _source_guidance,
    _timing_template_label,
)
from fpvs_studio.gui.workers import BackgroundTask, ProgressTask
from fpvs_studio.gui.workspace_icons import workspace_icon
from fpvs_studio.preprocessing.normalization import ImageNormalizationScan
from fpvs_studio.support.error_explanations import describe_error

_WIZARD_STEPS: tuple[tuple[str, str], ...] = (
    ("project", "Project"),
    ("demographics", "Demographics"),
    ("conditions", "Conditions"),
    ("experiment", "Timing"),
    ("session", "Display & Session"),
    ("image_size", "Image Size"),
    ("fixation", "Fixation"),
    ("response", "Response"),
    ("review", "Review"),
)
_ESTIMATED_INTER_CONDITION_BREAK_SECONDS = 30
_SETUP_STEP_SURFACE_MAX_WIDTH = 880
_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH = 1040
_SETUP_STEP_SURFACE_MIN_HEIGHT = 360
_SETUP_STEP_WORKSPACE_MAX_HEIGHT = 552


@dataclass
class _ReviewSummaryWidgets:
    section: QFrame
    title_label: QLabel
    body: QWidget
    body_layout: QVBoxLayout
    rows: list[tuple[QFrame, QLabel]]
    edit_button: QPushButton
    fixation_edit_button: QPushButton


def _image_size_rows(
    project: ProjectFile, conditions: list[Condition], screen_width: int,
) -> tuple[str, ...]:
    """Show the largest enlargements first without reading project images in Qt."""
    sets = {item.set_id: item for item in project.stimulus_sets}
    rows: dict[str, float] = {}
    roles: tuple[PresentationRole, ...] = ("base", "oddball")
    for condition in conditions:
        for role in roles:
            set_id = (condition.base_stimulus_set_id if role == "base"
                      else condition.oddball_stimulus_set_id)
            source = sets.get(set_id)
            if (source is None or source.modality != StimulusModality.IMAGE
                    or source.resolution is None):
                continue
            geometry = resolve_role_presentation(
                project.settings.presentation, condition.presentation, role,
            ).image_geometry
            size = source.resolution.as_tuple()
            layout = image_layout(project.settings.display, geometry, size, screen_width)
            w, h = layout.effective_source(size)
            width, height = layout.size
            ratio = max(width / w, height / h)
            label = "Crop" if (w, h) != size else "Source"
            line = f"{label} {w} × {h} → {width} × {height} px"
            if ratio > 1:
                line += " · Enlarged, may look soft"
            rows[line] = ratio
    ordered = sorted(rows, key=rows.__getitem__, reverse=True)
    if len(ordered) > 2:
        return (*ordered[:2], f"{len(ordered) - 2} more image sizes")
    return tuple(ordered)


def _scan_requires_setup_normalization(scan: ImageNormalizationScan) -> bool:
    """Return whether Setup must rewrite images before compilation.

    Uniform rectangular inputs are valid presentation sources now that geometry is
    explicit. Within-set mixed dimensions and genuinely unsupported files still use
    the existing normalization path; supported file types may remain mixed.
    """

    return any(condition_image_set_requires_normalization(item) for item in scan.sets)


class _CurrentWidgetStack(QStackedWidget):
    """Stacked widget whose size hint follows only the active page."""

    def sizeHint(self) -> QSize:
        widget = self.currentWidget()
        return widget.sizeHint() if widget is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        widget = self.currentWidget()
        return widget.minimumSizeHint() if widget is not None else super().minimumSizeHint()


class _NaturalSizePanel(QWidget):
    """Widget whose size hint follows its layout instead of its expanded geometry."""

    def sizeHint(self) -> QSize:
        layout = self.layout()
        return layout.sizeHint() if layout is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        layout = self.layout()
        return layout.minimumSize() if layout is not None else super().minimumSizeHint()


class _SetupStepSurface(_NaturalSizePanel):
    """Shared sizing and alignment surface for compact setup wizard steps."""

    def __init__(
        self,
        content: QWidget,
        *,
        object_name: str,
        max_width: int = _SETUP_STEP_SURFACE_MAX_WIDTH,
        expand_vertical: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setProperty("setupStepSurface", "true")
        self.content = content
        self.setMinimumHeight(_SETUP_STEP_SURFACE_MIN_HEIGHT)
        vertical_policy = (
            QSizePolicy.Policy.Expanding if expand_vertical else QSizePolicy.Policy.Preferred
        )
        self.setSizePolicy(QSizePolicy.Policy.Expanding, vertical_policy)
        content.setMaximumWidth(max_width)
        content.setSizePolicy(QSizePolicy.Policy.Expanding, vertical_policy)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        row = QWidget(self)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(0)
        row_layout.addStretch(1)
        row_layout.addWidget(content, 10000)
        row_layout.addStretch(1)
        layout.setContentsMargins(0, 8, 0, 8)
        if expand_vertical:
            layout.addWidget(row, 1)
        else:
            layout.addWidget(row, 0, Qt.AlignmentFlag.AlignTop)
            layout.addStretch(1)

    def refresh(self) -> None:
        refresh = getattr(self.content, "refresh", None)
        if callable(refresh):
            refresh()


class SetupWizardPage(QWidget):
    """In-window guided setup flow backed by the shared project document."""

    pending_edits_changed = Signal()

    def __init__(
        self,
        document: ProjectDocument,
        *,
        load_fpvs_root_dir: Callable[[], Path | None] | None = None,
        on_return_home: Callable[[], None] | None = None,
        on_save_project: Callable[[], bool] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("setup_wizard_page")
        self.setProperty("launchSurfaceRoot", "true")
        self._document = document
        self._on_return_home = on_return_home
        self._on_save_project = on_save_project
        self._active_step_index = 0
        self._completed_steps: set[int] = set()
        self._readiness_cache: tuple[tuple[int, float, bool], LauncherReadinessReport] | None = None
        self._step_jump_enabled = True
        self._active_image_readiness_task: ProgressTask | None = None
        self._active_image_prescan_task: BackgroundTask | None = None
        self._active_image_prescan_key: tuple[object, ...] | None = None
        self._image_prescan_pending_advance = False
        self._active_normalization_task: ProgressTask | None = None
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(0)
        self._refresh_timer.timeout.connect(self.refresh)

        self._conditions_page: ConditionsPage | None = None
        self.demographics_setup_step = DemographicsSetupStep(document, self)
        self.demographics_setup_step.pending_edits_changed.connect(self.pending_edits_changed)
        self.condition_setup_step = ConditionSetupStep(
            document, self, load_fpvs_root_dir=load_fpvs_root_dir,
        )
        self.condition_setup_step.busy_changed.connect(self.schedule_refresh)
        self.add_condition_button = self.condition_setup_step.add_condition_button
        # Compatibility pages have no guided step. Keep their show-time refreshes
        # dormant until a caller explicitly shows them.
        self.assets_page = AssetsPage(document, self)
        self.assets_page.importing_changed.connect(self.schedule_refresh)
        self.assets_page.hide()
        self.run_page = RunPage(document, parent=self)
        self.run_page.hide()
        self.project_overview_editor = ProjectOverviewEditor(document, parent=self)
        self.project_overview_editor.project_description_edit.textChanged.connect(
            self.schedule_refresh
        )
        self.runtime_settings_editor = DisplaySettingsEditor(
            document,
            show_scope_label=False,
            parent=self,
        )
        mark_form_field_action(self.runtime_settings_editor.detect_refresh_button)
        self.runtime_settings_editor.refresh_verification_changed.connect(self.schedule_refresh)
        self.image_display_size_editor = (
            AttentionalBlinkCharacterSizeEditor(document, parent=self)
            if is_letter_stream_project(document)
            else ImageDisplaySizeEditor(document, parent=self)
        )
        if isinstance(self.image_display_size_editor, AttentionalBlinkCharacterSizeEditor):
            self.image_display_size_editor.draft_changed.connect(self.schedule_refresh)
        self.session_structure_editor = SessionStructureEditor(
            document,
            framed=False,
            parent=self,
        )
        randomization = self.session_structure_editor.randomization_editor
        for button in (randomization.condition_order_button, randomization.clear_saved_order_button,
                       randomization.reset_patterns_button):
            mark_compact_action(button)
        self.session_structure_page = self.session_structure_editor
        self.session_structure_editor.randomization_editor.draft_changed.connect(
            self.pending_edits_changed,
        )
        self.fixation_schedule_editor = FixationSettingsEditor(
            document,
            schedule_row_behavior="disable",
            layout_mode="grid",
            title="Fixation Cross",
            subtitle=None,
            compact=True,
            framed=False,
            section_mode="fixation",
            show_preview=False,
            parent=self,
        )
        self.fixation_response_editor = FixationSettingsEditor(
            document,
            schedule_row_behavior="disable",
            layout_mode="grid",
            title="Response and Appearance",
            subtitle=None,
            compact=True,
            framed=False,
            section_mode="response",
            show_preview=True,
            parent=self,
        )
        mark_form_field_action(self.fixation_response_editor.response_key_button)
        self.fixation_settings_editor = self.fixation_response_editor
        self.fixation_cross_settings_page = self.fixation_settings_editor
        self.shell = NonHomePageShell(
            title="Setup Wizard",
            subtitle="",
            layout_mode="single_column",
            width_preset="full",
            parent=self,
        )
        self.shell.page_container.scroll_area.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.shell.page_container.scroll_area.verticalScrollBar().setEnabled(False)
        self.shell.set_page_margins(18, 14, 18, 8)
        self.shell.set_content_spacing(8)
        heading = QWidget(self)
        heading.setMaximumWidth(_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH)
        title_row = QHBoxLayout(heading)
        title_row.setContentsMargins(0, 0, 0, 0)
        self.shell.page_container.header_layout.removeWidget(self.shell.title_label)
        title_row.addWidget(self.shell.title_label, 1)
        self.project_context = QLabel(self)
        self.project_context.setTextFormat(Qt.TextFormat.PlainText)
        self.project_context.setObjectName("workspace_project_name")
        self.project_context.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        title_row.addWidget(self.project_context)
        title_row.addSpacing(14)
        self.step_count_label = QLabel(self)
        self.step_count_label.setObjectName("setup_wizard_step_count")
        mark_text_role(self.step_count_label, "metadata")
        title_row.addWidget(self.step_count_label)
        header = QHBoxLayout()
        header.setSpacing(0)
        header.addStretch(1)
        header.addWidget(heading, 10000)
        header.addStretch(1)
        self.shell.page_container.header_layout.insertLayout(0, header)

        self.progress_steps = SetupNavigation(
            tuple(
                "Display Geometry" if key == "image_size" and is_masking_project(document.project)
                else "Character Size" if key == "image_size" and is_letter_stream_project(document)
                else title for key, title in _WIZARD_STEPS
            ),
            parent=self,
        )
        self.progress_steps.step_requested.connect(self._go_to_step_from_progress)
        self.progress_step_labels = self.progress_steps.step_labels

        self.progress_steps.screens_requested.connect(self._open_participant_screens)
        self.condition_setup_step.condition_list.currentItemChanged.connect(
            self._refresh_screen_shortcut,
        )

        self.step_stack = _CurrentWidgetStack(self)
        self.step_stack.setObjectName("setup_wizard_step_stack")
        self.step_stack.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        self._build_step_pages()

        self.guided_panel = _NaturalSizePanel(self)
        self.guided_panel.setMinimumHeight(0)
        self.guided_panel.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        guided_layout = QVBoxLayout(self.guided_panel)
        guided_layout.setContentsMargins(0, 0, 0, 0)
        guided_layout.addWidget(self.step_stack)

        self.step_workspace = QWidget(self)
        self.step_workspace.setObjectName("setup_wizard_step_workspace")
        self.step_workspace.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        self.step_workspace_layout = QVBoxLayout(self.step_workspace)
        self.step_workspace_layout.setContentsMargins(0, 0, 0, 0)
        self.step_workspace_layout.setSpacing(8)

        self.advanced_stack = _CurrentWidgetStack(self)
        self.advanced_stack.setObjectName("setup_wizard_advanced_stack")
        self.advanced_stack.addWidget(QWidget(self))

        self.content_stack = _CurrentWidgetStack(self)
        self.content_stack.setObjectName("setup_wizard_content_stack")
        self.content_stack.setMinimumHeight(0)
        self.content_stack.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        self.content_stack.addWidget(self.guided_panel)
        self.content_stack.addWidget(self.advanced_stack)

        self.step_content_anchor = QWidget(self)
        self.step_content_anchor.setObjectName("setup_wizard_content_anchor")
        self.step_content_anchor.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        step_content_layout = QVBoxLayout(self.step_content_anchor)
        step_content_layout.setContentsMargins(0, 0, 0, 0)
        step_content_layout.setSpacing(0)
        step_content_layout.addWidget(self.content_stack, 1)

        self.step_workspace_layout.addWidget(self.step_content_anchor, 1)

        self.setup_wizard_back_button = QPushButton("Back", self)
        self.setup_wizard_back_button.setObjectName("setup_wizard_back_button")
        self.setup_wizard_back_button.clicked.connect(self._go_back)
        self.setup_wizard_next_button = QPushButton("Next", self)
        self.setup_wizard_next_button.setObjectName("setup_wizard_next_button")
        self.setup_wizard_next_button.clicked.connect(self._go_next)
        mark_primary_action(self.setup_wizard_next_button)
        self.setup_wizard_return_home_button = QPushButton("Return Home", self)
        self.setup_wizard_return_home_button.setObjectName("setup_wizard_return_home_button")
        self.setup_wizard_return_home_button.clicked.connect(self._return_home)
        self.review_save_button = QPushButton("Save and Return Home", self)
        self.review_save_button.setObjectName("setup_wizard_review_save_button")
        self.review_save_button.clicked.connect(self._save_from_review)
        mark_primary_action(self.review_save_button)
        self.review_return_home_button = QPushButton("Return Home Without Saving", self)
        self.review_return_home_button.setObjectName("setup_wizard_review_return_home_button")
        self.review_return_home_button.clicked.connect(self._return_home)
        mark_secondary_action(self.review_return_home_button)
        self.setup_wizard_next_hint_label = QLabel(self)
        self.setup_wizard_next_hint_label.setObjectName("setup_wizard_next_hint_label")
        mark_text_role(self.setup_wizard_next_hint_label, "metadata")
        self.setup_wizard_next_hint_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.setup_wizard_next_hint_label.setWordWrap(True)
        self.setup_wizard_next_hint_label.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        self.setup_wizard_next_hint_container = QWidget(self)
        self.setup_wizard_next_hint_container.setObjectName("setup_wizard_next_hint_container")
        next_hint_layout = QHBoxLayout(self.setup_wizard_next_hint_container)
        next_hint_layout.setContentsMargins(0, 0, 0, 0)
        next_hint_layout.addWidget(self.setup_wizard_next_hint_label)

        button_row = QWidget(self)
        button_row.setObjectName("setup_wizard_navigation_row")
        self.navigation_row = button_row
        button_layout = QHBoxLayout(button_row)
        button_layout.setContentsMargins(18, 10, 18, 10)
        button_layout.setSpacing(PAGE_SECTION_GAP)
        button_layout.addWidget(self.setup_wizard_return_home_button)
        button_layout.addWidget(self.review_return_home_button)
        button_layout.addWidget(self.setup_wizard_next_hint_container, 1)
        button_layout.addWidget(self.setup_wizard_back_button)
        button_layout.addWidget(self.setup_wizard_next_button)
        button_layout.addWidget(self.review_save_button)

        self.shell.add_content_widget(self.step_workspace, stretch=1)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.progress_steps)
        body = QVBoxLayout()
        body.setSpacing(0)
        body.addWidget(self.shell, 1)
        body.addWidget(button_row)
        body.addWidget(self.shell.footer_strip)
        layout.addLayout(body, 1)

        self._document.project_changed.connect(self.schedule_refresh)
        self._document.manifest_changed.connect(self.schedule_refresh)
        self._document.session_plan_changed.connect(self.schedule_refresh)
        self.condition_timing_table.draft_changed.connect(self.pending_edits_changed)
        self.project_overview_editor.project_name_edit.textEdited.connect(self.pending_edits_changed)
        self.condition_setup_step.condition_name_edit.textEdited.connect(self.pending_edits_changed)
        for editor in (
            self.project_overview_editor.project_description_edit,
            self.condition_setup_step.base_words_edit,
            self.condition_setup_step.oddball_words_edit,
        ):
            editor.textChanged.connect(self.pending_edits_changed)
        apply_setup_wizard_theme(self)
        self.refresh()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        # Recover space on short work areas without changing form geometry or focus order.
        compact = event.size().height() < 660
        if compact != (event.oldSize().height() < 660) or not event.oldSize().isValid():
            self.shell.set_page_margins(18, 5 if compact else 14, 18, 0 if compact else 8)
            footer = self.navigation_row.layout()
            assert footer is not None
            inset = 5 if compact else 10
            footer.setContentsMargins(18, inset, 18, inset)
        self._sync_guided_panel_height()
        QTimer.singleShot(0, self, self._sync_guided_panel_height)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            if getattr(self, "_theme_refreshing", False):
                return
            self._theme_refreshing = True
            try:
                apply_setup_wizard_theme(self)
            finally:
                self._theme_refreshing = False

    def is_launch_ready(self) -> bool:
        return self._readiness_report().badge_state == "ready"

    @property
    def conditions_page(self) -> ConditionsPage:
        if self._conditions_page is None:
            page = ConditionsPage(self._document, embedded=True, parent=self.advanced_stack)
            self.advanced_stack.addWidget(page)
            self._conditions_page = page
        return self._conditions_page

    def first_incomplete_step_key(self) -> str:
        for index, (step_key, _title) in enumerate(_WIZARD_STEPS):
            if not self._step_valid(index):
                return step_key
        return "review"

    def open_wizard(
        self,
        *,
        step_key: str | None = None,
        allow_step_jumps: bool | None = None,
    ) -> None:
        if step_key is not None:
            target_index = self._step_index_for_key(step_key)
        else:
            target_index = self._active_step_index
        if not self.flush_pending_edits(
            defer_timing=target_index == self._step_index_for_key("display"),
        ):
            return
        if allow_step_jumps is not None:
            self._step_jump_enabled = allow_step_jumps
        if step_key is not None:
            self._select_step(self._step_index_for_key(step_key))
        self.refresh()

    def pending_name_blocker(self) -> str | None:
        """Check drafts before a focus change can restore the old name."""
        for editor, label in (
            (self.project_overview_editor.project_name_edit, "project"),
            (self.condition_setup_step.condition_name_edit, "condition"),
        ):
            if editor.isModified() and not editor.text().strip():
                editor.setFocus()
                return f"Enter a {label} name."
        return None

    def has_pending_edits(self) -> bool:
        return (
            self.project_overview_editor.has_pending_edits()
            or self.demographics_setup_step.has_pending_edits()
            or self.condition_setup_step.has_pending_edits()
            or self.condition_timing_table.has_pending_edits()
            or self.session_structure_editor.randomization_editor.has_pending_edits()
        )

    def flush_pending_edits(self, *, defer_timing: bool = False) -> bool:
        if self._next_navigation_busy():
            return False
        if not self.session_structure_editor.randomization_editor.apply_pending_edits():
            self._active_step_index = self._step_index_for_key("session")
            self.refresh()
            return False
        if not defer_timing and not self.condition_timing_table.apply_pending_edits():
            order_blocker = self.condition_timing_table.saved_order_blocker()
            self._active_step_index = self._step_index_for_key(
                "session" if order_blocker else "experiment",
            )
            self.refresh()
            return False
        if not self.demographics_setup_step.flush_pending_edits():
            self._select_step(self._step_index_for_key("demographics"))
            self.refresh()
            return False
        self.project_overview_editor.flush_pending_edits()
        self.condition_setup_step.flush_pending_edits()
        if self._conditions_page is not None:
            self._conditions_page.flush_pending_edits()
        return True

    def _select_step(self, index: int) -> None:
        self._completed_steps.discard(index)
        self._active_step_index = index

    def schedule_refresh(self) -> None:
        self._readiness_cache = None
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _build_step_pages(self) -> None:
        self.project_step_surface = _SetupStepSurface(
            self.project_overview_editor,
            object_name="setup_wizard_project_surface",
            max_width=_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH,
            parent=self,
        )
        self.demographics_step_surface = _SetupStepSurface(
            self.demographics_setup_step,
            object_name="setup_wizard_demographics_surface",
            max_width=_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH,
            expand_vertical=True,
            parent=self,
        )
        self.conditions_step_surface = _SetupStepSurface(
            self.condition_setup_step,
            object_name="setup_wizard_conditions_surface",
            max_width=_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH,
            expand_vertical=True,
            parent=self,
        )
        self.experiment_step_surface = _SetupStepSurface(
            self._experiment_settings_step_page(),
            object_name="setup_wizard_experiment_surface",
            expand_vertical=(
                self._document.project.experiment_category != ExperimentCategory.ATTENTIONAL_BLINK
            ),
            max_width=(
                880
                if (
                    self._document.project.experiment_category
                    == ExperimentCategory.ATTENTIONAL_BLINK
                )
                else _SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH
            ),
            parent=self,
        )
        self.display_settings_card = self._settings_step_card(
            self.runtime_settings_editor,
            title="Display",
            object_name="setup_wizard_display_settings_card",
        )
        self.runtime_settings_editor.refresh_hz_combo.setMinimumWidth(120)
        self.session_settings_card = self._settings_step_card(
            self.session_structure_editor,
            title="Session",
            object_name="setup_wizard_session_settings_card",
        )
        configure_setup_form(self.session_structure_editor.session_layout, stacked=True)
        session_layout = self.session_structure_editor.layout()
        assert session_layout is not None
        session_layout.setSpacing(16)
        self.session_structure_editor.block_count_spin.setFixedWidth(240)
        self.session_structure_editor.seed_help_label.setMinimumHeight(30)
        for heading in self.session_structure_editor.randomization_editor.heading_labels.values():
            heading.setProperty("sectionCardRole", None)
            heading.setProperty("setupMetricValue", "true")
        display_session_page = QWidget(self)
        display_session_page.setObjectName("setup_wizard_display_session_page")
        columns = QHBoxLayout(display_session_page)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(PAGE_SECTION_GAP * 2)
        columns.setAlignment(Qt.AlignmentFlag.AlignTop)
        calibration_dialog = QDialog(self)
        calibration_dialog.setWindowTitle("Display calibration")
        calibration_dialog.setMinimumWidth(420)
        calibration_layout = QVBoxLayout(calibration_dialog)
        calibration_layout.setContentsMargins(20, 16, 20, 16)
        calibration = self.image_display_size_editor.calibration_card
        calibration_layout.addWidget(calibration)
        calibration.show()
        calibration_close = QPushButton("Close", calibration_dialog)
        calibration_close.clicked.connect(calibration_dialog.accept)
        calibration_layout.addWidget(calibration_close, alignment=Qt.AlignmentFlag.AlignRight)
        self.display_calibration_button = QPushButton("Display calibration…", self)
        mark_secondary_action(self.display_calibration_button)
        self.display_calibration_button.clicked.connect(calibration_dialog.open)
        self.display_settings_card.body_layout.addWidget(
            self.display_calibration_button, alignment=Qt.AlignmentFlag.AlignLeft,
        )
        columns.addWidget(self.display_settings_card, 2)
        columns.addWidget(self.session_settings_card, 3)
        QWidget.setTabOrder(
            self.runtime_settings_editor.runtime_background_color_combo,
            self.display_calibration_button,
        )
        QWidget.setTabOrder(
            self.display_calibration_button,
            self.session_structure_editor.block_count_spin,
        )
        self.display_session_step_surface = _SetupStepSurface(
            display_session_page,
            object_name="setup_wizard_display_session_surface",
            max_width=_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH,
            parent=self,
        )
        self.image_size_step_surface = _SetupStepSurface(
            self.image_display_size_editor,
            object_name="setup_wizard_image_size_surface",
            max_width=(760 if is_letter_stream_project(self._document)
                       else _SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH),
            parent=self,
        )
        self.fixation_step_surface = _SetupStepSurface(
            self.fixation_schedule_editor,
            object_name="setup_wizard_fixation_surface",
            max_width=_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH,
            parent=self,
        )
        self.response_step_surface = _SetupStepSurface(
            self.fixation_response_editor,
            object_name="setup_wizard_response_surface",
            max_width=_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH,
            parent=self,
        )
        self.review_step_surface = _SetupStepSurface(
            self._review_step_page(),
            object_name="setup_wizard_review_surface",
            expand_vertical=True,
            max_width=_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH,
            parent=self,
        )
        self.step_stack.addWidget(self.project_step_surface)
        self.step_stack.addWidget(self.demographics_step_surface)
        self.step_stack.addWidget(self.conditions_step_surface)
        self.step_stack.addWidget(self.experiment_step_surface)
        self.step_stack.addWidget(self.display_session_step_surface)
        self.step_stack.addWidget(self.image_size_step_surface)
        self.step_stack.addWidget(self.fixation_step_surface)
        self.step_stack.addWidget(self.response_step_surface)
        self.step_stack.addWidget(self.review_step_surface)

    def _settings_step_card(
        self, editor: QWidget, *, title: str, object_name: str
    ) -> SectionCard:
        card = SectionCard(title=title, object_name=object_name, parent=self)
        card.setMaximumWidth(_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH)
        card.setMinimumWidth(0)
        card.card_layout.setContentsMargins(16, 16, 16, 16)
        card.card_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        card.body_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        card.body_layout.addWidget(editor)
        return card

    def _experiment_settings_step_page(self) -> QWidget:
        page = QWidget(self)
        page.setObjectName("setup_wizard_experiment_settings_page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        ab = self._document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
        refresh_group = QWidget(page)
        refresh_label = QLabel("Display refresh rate", refresh_group)
        refresh_label.setProperty("setupMetricValue", "true")
        self.timing_refresh_hz_combo = QComboBox(page)
        self.timing_refresh_hz_combo.setObjectName("timing_refresh_hz_combo")
        self.timing_refresh_hz_combo.setAccessibleName("Display refresh rate")
        self.timing_refresh_hz_combo.setPlaceholderText("Select display rate")
        self.timing_refresh_hz_combo.setMaximumWidth(200)
        self.timing_refresh_hz_combo.setToolTip(
            "Changing this rate updates all conditions and Display & Session.",
        )
        refresh_label.setBuddy(self.timing_refresh_hz_combo)
        refresh_controls = QVBoxLayout(refresh_group)
        refresh_controls.setContentsMargins(0, 0, 0, 0)
        refresh_controls.setSpacing(8)
        refresh_controls.addWidget(refresh_label)
        refresh_controls.addWidget(self.timing_refresh_hz_combo)
        if ab:
            layout.addWidget(refresh_group)
        self.timing_refresh_hz_combo.currentIndexChanged.connect(self._apply_timing_refresh_hz)
        timing_controls = self.runtime_settings_editor.take_timing_controls()
        self.condition_timing_table = ConditionTimingTable(
            self._document, page, cadence_controls=None if ab else timing_controls,
            refresh_controls=None if ab else refresh_group, defer_hidden_refresh=True,
        )
        QWidget.setTabOrder(
            self.timing_refresh_hz_combo, self.condition_timing_table.shared_frequency_spin,
        )
        if not ab:
            QWidget.setTabOrder(
                self.condition_timing_table.shared_frequency_spin,
                self.runtime_settings_editor.oddball_every_n_spin,
            )
            QWidget.setTabOrder(
                self.runtime_settings_editor.oddball_every_n_spin,
                self.condition_timing_table.discard_button,
            )
        self.session_structure_editor.randomization_editor.set_timing_table(
            self.condition_timing_table,
        )
        layout.addWidget(self.condition_timing_table)
        self.native_timing_summary_label = QLabel(page)
        self.native_timing_summary_label.setObjectName("native_ab_timing_summary")
        self.native_timing_summary_label.setProperty("setupMetricValue", "true")
        self.native_timing_summary_label.setWordWrap(True)
        self.native_timing_summary_label.hide()
        layout.addWidget(self.native_timing_summary_label)
        if ab:
            layout.addWidget(timing_controls)
        return page

    def _apply_timing_refresh_hz(self) -> None:
        refresh_hz = self.timing_refresh_hz_combo.currentData()
        if refresh_hz is not None:
            self.runtime_settings_editor.select_refresh_hz(float(refresh_hz))
            self._sync_timing_refresh_hz()

    def _sync_timing_refresh_hz(self) -> None:
        display_combo = self.runtime_settings_editor.refresh_hz_combo
        with QSignalBlocker(self.timing_refresh_hz_combo):
            self.timing_refresh_hz_combo.clear()
            for index in range(display_combo.count()):
                self.timing_refresh_hz_combo.addItem(
                    display_combo.itemText(index), display_combo.itemData(index),
                )
            self.timing_refresh_hz_combo.setCurrentIndex(self.timing_refresh_hz_combo.findData(
                self._document.project.settings.display.preferred_refresh_hz,
            ))
        self.timing_refresh_hz_combo.setEnabled(
            not self.runtime_settings_editor.is_verifying_display(),
        )

    def _review_step_page(self) -> QWidget:
        self.review_checklist_container = QWidget(self)
        self.review_checklist_container.setObjectName("setup_wizard_review_checklist")
        self.review_checklist_container.setMinimumWidth(700)
        self.review_checklist_layout = QGridLayout(self.review_checklist_container)
        self.review_checklist_layout.setContentsMargins(0, 0, 0, 0)
        self.review_checklist_layout.setHorizontalSpacing(12)
        self.review_checklist_layout.setVerticalSpacing(8)
        self.review_checklist_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        for column_index in range(2):
            self.review_checklist_layout.setColumnStretch(column_index, 1)
        self._review_summary_widgets: list[_ReviewSummaryWidgets] = []
        self.review_pane = ReviewPane(
            self._document, self.review_checklist_container, self.condition_setup_step,
            self.flush_pending_edits, self._review_target,
        )
        self.review_pane.tabs.currentChanged.connect(self._review_view_changed)
        return self.review_pane

    def _review_view_changed(self, index: int) -> None:
        if index == 1:
            self._refresh_review_summary()

    def _review_target(self, step: str, condition_id: str) -> None:
        """Return to a completed step. Guided projects still validate on every Next."""
        if self._current_step_key() != "review" or self._next_navigation_busy():
            return
        target = self._step_index_for_key(step)
        if step == "conditions" and condition_id:
            if not self.condition_setup_step.select_review_condition(condition_id):
                return
        self._select_step(target)
        self.refresh()
        if step == "project":
            self.project_overview_editor.participant_tutorial_checkbox.setFocus()

    def _go_back(self) -> None:
        if not self.flush_pending_edits(defer_timing=self._current_step_key() == "session"):
            return
        if self._active_step_index > 0:
            self._select_step(self._active_step_index - 1)
            self.refresh()

    def _go_next(self) -> None:
        if self._next_navigation_busy():
            return
        if (self._current_step_key() == "session"
                and self._document.project.settings.display.preferred_refresh_hz is None):
            self._document.update_display_settings(
                preferred_refresh_hz=self.runtime_settings_editor.current_refresh_hz(),
            )
        if self._current_step_key() == "project" and not self._project_details_ready():
            self._show_step_blocker(self._project_details_blocker())
            return
        if not self.flush_pending_edits(defer_timing=self._current_step_key() == "experiment"):
            if self._current_step_key() == "demographics":
                return
            error_label = (
                self.session_structure_editor.randomization_editor.error_label
                if self._current_step_key() == "session"
                else self.condition_timing_table.error_label
            )
            if not error_label.isHidden() and error_label.text():
                self._show_step_blocker(error_label.text())
            return
        if not self._current_step_valid():
            self._show_step_blocker(self._current_step_blocker())
            return
        if self._active_step_index == len(_WIZARD_STEPS) - 1:
            self._return_home()
            return
        if self._current_step_key() == "conditions":
            self._start_condition_image_readiness_scan()
            return
        self._advance_to_next_step()

    def _show_step_blocker(self, message: str) -> None:
        QMessageBox.information(self, "Complete this setup step", message)
        self._focus_step_blocker()

    def _advance_to_next_step(self) -> None:
        self._completed_steps.add(self._active_step_index)
        self._select_step(self._active_step_index + 1)
        self.refresh()

    def _go_to_step_from_progress(self, step_index: int) -> None:
        if not self._step_jump_enabled or self._next_navigation_busy():
            return
        if not self.flush_pending_edits(
            defer_timing=step_index == self._step_index_for_key("display"),
        ):
            return
        # Mark just the step we left, never the steps we jumped over.
        if step_index > self._active_step_index and self._current_step_valid():
            self._completed_steps.add(self._active_step_index)
        self._select_step(max(0, min(step_index, len(_WIZARD_STEPS) - 1)))
        self.refresh()

    def _open_participant_screens(self) -> None:
        if self._next_navigation_busy():
            return
        target = self._step_index_for_key("conditions")
        if self._active_step_index != target:
            self._go_to_step_from_progress(target)
        if self._active_step_index == target:
            self.condition_setup_step.task_button.click()

    def _condition_image_task_active(self) -> bool:
        return (
            self._active_image_readiness_task is not None
            or self._active_normalization_task is not None
            or self._image_prescan_pending_advance
            or self.condition_setup_step.is_busy()
            or self.assets_page.is_importing()
        )

    def _next_navigation_busy(self) -> bool:
        return (self._condition_image_task_active()
                or self.runtime_settings_editor.is_verifying_display())

    def _active_condition_image_task_hint(self) -> str:
        if self._active_image_readiness_task is not None or self._image_prescan_pending_advance:
            return "Checking image readiness..."
        if self._active_normalization_task is not None:
            return "Normalizing condition images..."
        if self.condition_setup_step.is_importing() or self.assets_page.is_importing():
            return "Importing condition images..."
        return ""

    def _start_condition_image_readiness_scan(self) -> None:
        if self._active_image_readiness_task is not None:
            return
        cache_key = self._document.condition_image_normalization_scan_key()
        cached_scan = self._document.cached_condition_image_normalization_scan(
            cache_key=cache_key,
        )
        if cached_scan is not None:
            self._on_condition_image_readiness_scan_succeeded(cached_scan)
            return
        if (
            self._active_image_prescan_task is not None
            and self._active_image_prescan_key == cache_key
        ):
            self._image_prescan_pending_advance = True
            self.refresh()
            return
        task = ProgressTask(
            parent_widget=self,
            label="Checking condition image readiness...",
            callback=self._document.scan_condition_image_normalization,
            window_title="Checking Images",
        )
        self._active_image_readiness_task = task
        self.refresh()
        task.succeeded.connect(self._on_condition_image_readiness_scan_succeeded)
        task.failed.connect(self._on_condition_image_readiness_scan_failed)
        task.finished.connect(self._on_condition_image_readiness_scan_finished)
        task.start()

    def _on_condition_image_readiness_scan_succeeded(
        self,
        scan: ImageNormalizationScan,
    ) -> None:
        if not _scan_requires_setup_normalization(scan):
            self._advance_to_next_step()
            return
        if not scan.can_normalize:
            _show_error_dialog(
                self,
                "Image Readiness Error",
                RuntimeError("Selected image folders cannot be normalized automatically."),
            )
            return
        dialog = ImageNormalizationDialog(scan, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self._start_condition_image_normalization(dialog.target_size())

    def _on_condition_image_readiness_scan_failed(self, error: object) -> None:
        _show_error_dialog(self, "Image Readiness Error", _coerce_exception(error))

    def _on_condition_image_readiness_scan_finished(self) -> None:
        self._active_image_readiness_task = None
        self.refresh()

    def _ensure_condition_image_prescan_started(self) -> None:
        if self._current_step_key() != "conditions":
            return
        if (
            self._active_image_readiness_task is not None
            or self._active_normalization_task is not None
            or self.condition_setup_step.is_busy()
            or self.assets_page.is_importing()
        ):
            return
        if not self._current_step_valid():
            return
        cache_key = self._document.condition_image_normalization_scan_key()
        if (
            self._document.cached_condition_image_normalization_scan(cache_key=cache_key)
            is not None
        ):
            return
        if self._active_image_prescan_task is not None:
            return

        task = BackgroundTask(
            parent_widget=self,
            callback=self._document.scan_condition_image_normalization,
        )
        self._active_image_prescan_task = task
        self._active_image_prescan_key = cache_key
        task.succeeded.connect(self._on_condition_image_prescan_succeeded)
        task.failed.connect(self._on_condition_image_prescan_failed)
        task.finished.connect(self._on_condition_image_prescan_finished)
        task.start()

    def _on_condition_image_prescan_succeeded(self, scan: ImageNormalizationScan) -> None:
        current_key = self._document.condition_image_normalization_scan_key()
        if not self._image_prescan_pending_advance:
            return
        self._image_prescan_pending_advance = False
        if self._active_image_prescan_key == current_key:
            self._on_condition_image_readiness_scan_succeeded(scan)

    def _on_condition_image_prescan_failed(self, error: object) -> None:
        if not self._image_prescan_pending_advance:
            return
        self._image_prescan_pending_advance = False
        self._on_condition_image_readiness_scan_failed(error)

    def _on_condition_image_prescan_finished(self) -> None:
        self._active_image_prescan_task = None
        self._active_image_prescan_key = None
        self.refresh()

    def _start_condition_image_normalization(self, target_size: int) -> None:
        task = ProgressTask(
            parent_widget=self,
            label="Normalizing condition images...",
            callback=lambda: self._document.normalize_condition_images(target_size=target_size),
            window_title="Normalizing Images",
        )
        self._active_normalization_task = task
        self.refresh()
        task.succeeded.connect(lambda _result: self._advance_to_next_step())
        task.failed.connect(self._on_condition_image_normalization_failed)
        task.finished.connect(self._on_condition_image_normalization_finished)
        task.start()

    def _on_condition_image_normalization_failed(self, error: object) -> None:
        _show_error_dialog(self, "Image Normalization Error", _coerce_exception(error))

    def _on_condition_image_normalization_finished(self) -> None:
        self._active_normalization_task = None
        self.refresh()

    def _return_home(self) -> None:
        if self._next_navigation_busy():
            return
        if not self.condition_timing_table.apply_pending_edits():
            self._active_step_index = self._step_index_for_key("experiment")
            self.refresh()
            return
        if not self.flush_pending_edits():
            return
        if self._current_step_key() == "review":
            answer = QMessageBox.question(
                self,
                "Unsaved Changes",
                "Return Home without saving to disk?\n\n"
                "Your edits remain in this open project until you close it. "
                "Save the project to keep them for your next session.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        if not self.is_launch_ready():
            answer = QMessageBox.question(
                self,
                "Setup Incomplete",
                "This project is not ready to launch yet. Return Home anyway?\n\n"
                "Your setup changes are kept, but the experiment cannot launch until "
                "setup is complete.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        if self._on_return_home is not None:
            self._on_return_home()

    def _save_from_review(self) -> None:
        if not self.flush_pending_edits():
            return
        if self._on_save_project is not None:
            saved = self._on_save_project()
            if saved and self._on_return_home is not None:
                self._on_return_home()

    def refresh(self) -> None:
        self._readiness_cache = None
        self._active_step_index = max(
            0,
            min(self._active_step_index, len(_WIZARD_STEPS) - 1),
        )
        step_key, title = _WIZARD_STEPS[self._active_step_index]
        self.step_stack.setCurrentIndex(self._active_step_index)
        self.advanced_stack.setCurrentIndex(0)
        self.content_stack.setCurrentWidget(self.guided_panel)
        if step_key != "conditions":
            self._refresh_current_editor_page()
        if step_key == "session":
            self.session_structure_editor.randomization_editor.refresh()
        self._sync_timing_refresh_hz()
        ab = self._document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
        self.native_timing_summary_label.setVisible(ab)
        if ab and step_key == "experiment":
            timing_lines = next(lines for key, _title, lines in self._review_checklist_sections()
                                if key == "experiment")
            self.native_timing_summary_label.setText("\n".join(timing_lines))

        self._refresh_progress_steps()
        if step_key == "image_size":
            if is_masking_project(self._document.project):
                title = "Display Geometry"
            elif is_letter_stream_project(self._document):
                title = "Character Size"
        elif step_key == "response":
            title = "Response and Appearance"
        name = self._document.project.meta.name
        self.project_context.setToolTip(str(self._document.project_root))
        self.project_context.setText(
            self.project_context.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 260)
        )
        self.project_context.setVisible(step_key != "project")
        self.shell.title_label.setText(title)
        self.shell.title_label.setAlignment(
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        )
        self.step_count_label.setText(f"Step {self._active_step_index + 1} of {len(_WIZARD_STEPS)}")
        page_layout = self.shell.page_container.layout()
        assert page_layout is not None
        page_layout.setSpacing(8)
        if step_key == "review" and self.review_pane.tabs.currentIndex() == 1:
            self._refresh_review_summary()

        navigation_busy = self._next_navigation_busy()
        self.setup_wizard_back_button.setEnabled(
            self._active_step_index > 0 and not navigation_busy
        )
        self.setup_wizard_next_button.setEnabled(not self._next_navigation_busy())
        self.setup_wizard_next_button.setText("Next")
        self.setup_wizard_next_button.setVisible(step_key != "review")
        self.setup_wizard_return_home_button.setEnabled(not navigation_busy)
        self.setup_wizard_return_home_button.setVisible(step_key != "review")
        self.review_save_button.setVisible(step_key == "review")
        self.review_return_home_button.setVisible(step_key == "review")
        self.review_save_button.setEnabled(not navigation_busy)
        self.review_return_home_button.setEnabled(not navigation_busy)
        hint_text = (
            self._active_condition_image_task_hint()
            if self._condition_image_task_active()
            else ""
        )
        self.setup_wizard_next_hint_label.setText(hint_text)
        self.setup_wizard_next_hint_label.setToolTip(hint_text)
        self.setup_wizard_next_hint_label.setVisible(bool(hint_text))
        self._sync_guided_panel_height()
        QTimer.singleShot(0, self, self._sync_guided_panel_height)
        self._ensure_condition_image_prescan_started()

    def _sync_guided_panel_height(self) -> None:
        viewport_height = self.shell.page_container.scroll_area.viewport().height()
        if viewport_height <= 0:
            return
        maximum = _SETUP_STEP_WORKSPACE_MAX_HEIGHT + 100 + max(0, self.height() - 800)
        viewport_height = min(viewport_height, maximum)

        workspace_margins = self.step_workspace_layout.contentsMargins()
        content_height = max(0, viewport_height - workspace_margins.top()
                             - workspace_margins.bottom())
        self.step_workspace.setMaximumHeight(viewport_height)
        self.step_content_anchor.setMaximumHeight(content_height)
        self.content_stack.setMaximumHeight(content_height)
        self.guided_panel.setMaximumHeight(content_height)

    def _refresh_current_editor_page(self) -> None:
        current_guided_widget = self.step_stack.currentWidget()
        refresh = getattr(current_guided_widget, "refresh", None)
        if callable(refresh):
            refresh()

    def _readiness_report(self) -> LauncherReadinessReport:
        refresh_hz = self.runtime_settings_editor.current_refresh_hz()
        cache_key = (
            id(self._document.project),
            refresh_hz,
            self._document.last_session_plan is not None,
        )
        if self._readiness_cache is not None and self._readiness_cache[0] == cache_key:
            return self._readiness_cache[1]
        report = _launcher_readiness_report(self._document, refresh_hz=refresh_hz)
        self._readiness_cache = (cache_key, report)
        return report

    def _refresh_review_summary(self) -> None:
        sections = self._review_checklist_sections()
        while len(self._review_summary_widgets) < len(sections):
            index = len(self._review_summary_widgets)
            widgets = self._create_review_summary_section()
            self._review_summary_widgets.append(widgets)
            step_key = sections[index][0]
            row, column, row_span = {
                "project": (0, 0, 1), "conditions": (0, 1, 1),
                "experiment": (1, 0, 1), "display": (1, 1, 1),
                "session": (2, 0, 2), "image_size": (2, 1, 1),
                "response": (3, 1, 1),
            }[step_key]
            self.review_checklist_layout.addWidget(widgets.section, row, column, row_span, 1)

        edit_icon = workspace_icon("edit", resolve_studio_theme(self.palette()).primary)
        for widgets, (step_key, section_title, lines) in zip(
            self._review_summary_widgets,
            sections,
            strict=False,
        ):
            widgets.section.setVisible(True)
            widgets.title_label.setText(section_title)
            widgets.edit_button.setProperty("reviewStepKey", step_key)
            widgets.edit_button.setToolTip(f"Edit {section_title}")
            widgets.edit_button.setIcon(edit_icon)
            widgets.fixation_edit_button.setIcon(edit_icon)
            widgets.edit_button.setText("Response" if step_key == "response" else "Edit")
            widgets.edit_button.setAccessibleName(
                "Edit Response" if step_key == "response" else f"Edit {section_title}"
            )
            widgets.edit_button.setVisible(self._step_jump_enabled)
            widgets.edit_button.setEnabled(not self._condition_image_task_active())
            widgets.fixation_edit_button.setVisible(
                self._step_jump_enabled and step_key == "response"
            )
            widgets.fixation_edit_button.setEnabled(not self._condition_image_task_active())
            while len(widgets.rows) < len(lines):
                row_widgets = self._review_checklist_row(parent=widgets.body)
                widgets.rows.append(row_widgets)
                widgets.body_layout.insertWidget(
                    widgets.body_layout.count() - 1,
                    row_widgets[0],
                )
            for (row_frame, label), text in zip(widgets.rows, lines, strict=False):
                label.setText(text)
                label.setToolTip(text)
                row_frame.setVisible(True)
            for row_frame, _label in widgets.rows[len(lines) :]:
                row_frame.setVisible(False)

        for widgets in self._review_summary_widgets[len(sections) :]:
            widgets.section.setVisible(False)

    def _create_review_summary_section(self) -> _ReviewSummaryWidgets:
        section = QFrame(self.review_checklist_container)
        section.setProperty("reviewSummarySection", "true")
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(14, 6, 10, 7)
        section_layout.setSpacing(3)

        title_label = QLabel(section)
        mark_text_role(title_label, "sectionTitle")
        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(title_label, 1)
        fixation_edit_button = QPushButton("Fixation", section)
        fixation_edit_button.setAccessibleName("Edit Fixation")
        mark_secondary_action(fixation_edit_button)
        mark_compact_action(fixation_edit_button, inline=True)
        fixation_edit_button.clicked.connect(
            lambda: self._go_to_step_from_progress(self._step_index_for_key("fixation"))
        )
        header.addWidget(fixation_edit_button)
        edit_button = QPushButton("Edit", section)
        for action in (edit_button, fixation_edit_button):
            action.setProperty("reviewAction", "true")
        mark_secondary_action(edit_button)
        mark_compact_action(edit_button, inline=True)
        edit_button.clicked.connect(
            lambda: self._go_to_step_from_progress(
                self._step_index_for_key(str(edit_button.property("reviewStepKey")))
            )
        )
        header.addWidget(edit_button)
        section_layout.addLayout(header)

        body = QWidget(section)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(3)
        body_layout.addStretch(1)
        section_layout.addWidget(body, 1)
        return _ReviewSummaryWidgets(
            section=section,
            title_label=title_label,
            body=body,
            body_layout=body_layout,
            rows=[],
            edit_button=edit_button,
            fixation_edit_button=fixation_edit_button,
        )

    def _review_checklist_row(self, *, parent: QWidget) -> tuple[QFrame, QLabel]:
        row = QFrame(parent)
        row.setProperty("reviewChecklistRow", "true")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 1, 0, 1)
        row_layout.setSpacing(6)

        label = QLabel(row)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        mark_text_role(label, "body")
        row_layout.addWidget(label, 1, Qt.AlignmentFlag.AlignVCenter)
        return row, label

    def _review_checklist_sections(self) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
        project = self._document.project
        conditions = self._document.ordered_conditions()
        session = project.settings.session
        display = project.settings.display
        protocol = project.settings.protocol
        is_ab = project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
        letter_stream = is_letter_stream_project(self._document)
        masking_project = is_masking_project(project)
        cadence_summary = (
            f"{protocol.base_hz:g} slots/s · target pair every {protocol.oddball_every_n} "
            f"({protocol.oddball_hz:g} Hz)"
            if is_ab
            else f"{protocol.base_hz:g} Hz base · oddball every {protocol.oddball_every_n} "
            f"({protocol.oddball_hz:g} Hz)"
        )
        if not is_ab and any(condition.base_hz is not None for condition in conditions):
            rates = sorted({effective_condition_base_hz(project, item) for item in conditions})
            cadence_summary = (
                f"{rates[0]:g} Hz stimulus frequency · oddball every {protocol.oddball_every_n} "
                f"({rates[0] / protocol.oddball_every_n:g} Hz)"
                if len(rates) == 1 else
                "Stimulus frequency varies by condition · "
                f"oddball every {protocol.oddball_every_n} stimuli"
            )
        if letter_stream:
            cadence_summary = (
                f"{protocol.base_hz:g} Hz · 5 s bursts · one T1/T2 pair per burst"
                if session.randomize_across_blocks else
                f"{protocol.base_hz:g} Hz character stream · "
                f"{protocol.oddball_hz:g} Hz target repetition"
            )
            if any(
                isinstance(condition.attentional_blink, AttentionalBlinkStreamSettings)
                and condition.attentional_blink.target_count > 1
                for condition in conditions
            ):
                try:
                    target_summaries = set()
                    for condition in conditions:
                        settings = condition.attentional_blink
                        assert isinstance(settings, AttentionalBlinkStreamSettings)
                        description = describe_attentional_blink_stream(
                            base_hz=protocol.base_hz,
                            cycle_slots=protocol.oddball_every_n,
                            soa_ms=settings.soa_ms,
                            t2_slot_index=settings.t2_slot_index,
                            target_count=settings.target_count,
                            target_interval_slots=settings.target_interval_slots,
                            omit_first_t2=settings.omit_first_t2,
                        )
                        target_summaries.add(
                            f"{description.cycle_ms / 1000:g} s bursts · "
                            f"T1 {description.pair_hz:g} Hz · "
                            f"{description.roles.count('t1')} T1 / "
                            f"{description.roles.count('t2')} T2"
                        )
                    cadence_summary = f"{protocol.base_hz:g} Hz · " + (
                        target_summaries.pop() if len(target_summaries) == 1
                        else "Target timing varies by condition"
                    )
                except ValueError:
                    cadence_summary = "Stream timing needs correction"
        fixation = project.settings.fixation_task
        max_changes = (
            fixation.target_count_max if fixation.target_count_mode == "randomized"
            else fixation.color_changes_per_condition
        )
        count = str(max_changes)
        if fixation.target_count_mode == "randomized" and fixation.target_count_min != max_changes:
            count = f"{fixation.target_count_min}–{max_changes}"
        color_changes = (
            f"{count} per condition" if fixation.enabled and max_changes > 0 else "Off"
        )
        default_lead_in = project.settings.presentation.pre_stream_fixation_seconds
        apertures = sorted({
            aperture_name(item.presentation.aperture)
            for item in conditions if item.presentation.aperture is not None
        })
        backgrounds = sorted({
            background_name(item.presentation.gaussian_background)
            for item in conditions if item.presentation.gaussian_background is not None
        })
        modes = sorted({_timing_template_label(item.duty_cycle_mode) for item in conditions})
        mode_summary = modes[0] if len(modes) == 1 else f"Mixed presentation ({len(modes)} modes)"
        screen_w, screen_h = display_pixel_size(display, self)
        screen_label = "Estimated display " if display.use_current_screen_resolution else ""
        image_sizes = (
            () if masking_project or letter_stream
            else _image_size_rows(project, conditions, screen_w)
        )
        size_summary = presentation_defaults_summary(project.settings.presentation.defaults)
        if masking_project:
            mode_summary = "Native masking stimuli and participant questions"
            size_summary = "Exact appearance is configured in each masking modifier"
        if letter_stream:
            mode_summary = (
                "Letter distractors and target digits" if session.randomize_across_blocks
                else "Character distractors and targets"
            )
            height = project.settings.presentation.defaults.text_height
            unit = (
                "visual degrees" if height.unit == PresentationUnit.DEGREES
                else "of screen height"
            )
            size_summary = f"Character height: {height.values[0]:g} {unit}"
        pre_count = sum(len(item.pre_task_bindings) for item in conditions)
        post_count = sum(len(item.post_task_bindings) for item in conditions)
        refresh_summary = "Refresh rate: Not set"
        if display.preferred_refresh_hz is not None:
            refresh_summary = f"Refresh rate: {display.preferred_refresh_hz:g} Hz"
            if self.runtime_settings_editor.refresh_is_verified():
                refresh_summary += " · Checked"
        response = (
            f"Accuracy tracking: {fixation.response_key.upper()} · "
            f"{fixation.response_window_seconds:g} s response window"
            if fixation.accuracy_task_enabled
            else "Accuracy tracking: Off"
        )
        tutorial = (
            "Off (accuracy tracking is off)"
            if not fixation.accuracy_task_enabled and fixation.participant_tutorial_enabled
            else "On"
            if fixation.participant_tutorial_enabled
            else "Off"
        )
        if tutorial == "On" and fixation.tutorial:
            tutorial = fixation.tutorial.summary(include_cross=fixation.peripheral is None)
        if conditions and all(condition.special_condition for condition in conditions):
            tutorial = "Off (detection only)"
        if masking_project:
            tutorial = "Off (masking uses its own instructions)"
            response = "Accuracy tracking: Off for native masking"
        condition_count = len(conditions)
        condition_label = "condition" if condition_count == 1 else "conditions"
        presentation_total = session_presentation_count(project, conditions)
        presentation_label = "presentation" if presentation_total == 1 else "presentations"
        presentation_summary = f"{presentation_total} {presentation_label}"
        mixed_order = _mixed_presentation_order(project, presentation_total)
        block_prefix = ""
        if session.condition_ordering == "randomized_blocks":
            block_count = max(condition_presentation_counts(project).values(), default=0)
            block_label = "block" if block_count == 1 else "blocks"
            block_prefix = f"{block_count} {block_label} · "
        if letter_stream and session.randomize_across_blocks:
            burst_label = "burst" if session.block_count == 1 else "bursts"
            session_count_summary = (
                f"{session.block_count} {burst_label} per SOA · {presentation_total} total · "
                "all shuffled together"
            )
        elif mixed_order:
            session_count_summary = f"{presentation_summary} · {mixed_order}"
        elif masking_project or letter_stream:
            repeat_label = "group repeat" if session.block_count == 1 else "group repeats"
            session_count_summary = f"{session.block_count} {repeat_label} · {presentation_summary}"
        elif block_prefix:
            session_count_summary = f"{block_prefix}{presentation_summary}"
        else:
            session_count_summary = f"{presentation_summary} · shuffled without adjacent repeats"
        seed_summary: tuple[str, ...] = ()
        if supports_independent_randomization(project):
            reuse_modes = effective_randomization_modes(project)
            order_descriptions = {
                "fixed": "same for every participant",
                "new": "new for each participant",
                "sequential": "sequential (filename or list order)",
            }
            fixation_order = (
                "Fixation timing and patterns" if fixation.peripheral
                else "Fixation cross color change timing"
            )
            seed_summary = tuple(
                f"{label}: {order_descriptions[getattr(reuse_modes, domain)]}"
                for domain, label in (("stimulus", "Image / word order"),
                                      ("condition_order", "Condition order"),
                                      ("fixation", fixation_order))
            )
            if session.saved_condition_order is not None:
                if reuse_modes.condition_order == "fixed":
                    session_count_summary = f"{block_prefix}{presentation_summary} · saved order"
                else:
                    session_count_summary = (
                        f"{block_prefix}{presentation_summary} · new order (saved order inactive)"
                    )
        return (
            ("project", "Project", (project.meta.name, f"Participant tutorial: {tutorial}")),
            (
                "conditions",
                "Conditions",
                (
                    f"{condition_count} {condition_label} · {mode_summary}"
                    if conditions
                    else "No conditions",
                    *(
                        (f"Participant tasks: {pre_count} before conditions, {post_count} after",)
                        if pre_count or post_count else ()
                    ),
                    *(
                        ("SOA: " + ", ".join(
                            f"{item.attentional_blink.soa_ms:g} ms" for item in conditions
                            if isinstance(item.attentional_blink, AttentionalBlinkStreamSettings)
                        ),)
                        if letter_stream else ()
                    ),
                ),
            ),
            (
                "experiment",
                "Timing",
                (cadence_summary,),
            ),
            (
                "display",
                "Display",
                (
                    refresh_summary,
                    ("Default · " if backgrounds else "")
                    + self._display_background_label(_color_text(display.background_color)),
                    *(("Image apertures · " + ", ".join(apertures),) if apertures else ()),
                    *(("Image backgrounds · " + ", ".join(backgrounds),) if backgrounds else ()),
                ),
            ),
            (
                "session",
                "Session",
                (
                    session_count_summary,
                    *seed_summary,
                    *self._review_timing_estimate_lines(),
                ),
            ),
            (
                "image_size",
                "Display Geometry" if masking_project else "Character Size" if letter_stream
                else "Image Size",
                (
                    size_summary,
                    f"Viewing distance: {display.viewing_distance_cm:g} cm · "
                    f"{screen_label}{screen_w} × {screen_h} px",
                    *image_sizes,
                ),
            ),
            (
                "response",
                "Fixation and Response",
                (
                    (
                        f"Color changes: {color_changes} · "
                        f"default lead-in {default_lead_in:g} s"
                        if fixation.show_cross else
                        f"Fixation cross: Off · blank lead-in {default_lead_in:g} s"
                    ),
                    *((fixation_review(fixation),)
                      if fixation.peripheral and fixation.show_cross and not masking_project
                      and (not conditions or any(not c.special_condition for c in conditions))
                      else ()),
                    response,
                ),
            ),
        )

    def _review_timing_estimate_lines(self) -> tuple[str, ...]:
        conditions = self._document.ordered_conditions()
        if not conditions:
            return ("Estimated run time: unavailable",)
        if (self._document.project.experiment_category != ExperimentCategory.ATTENTIONAL_BLINK
                and self._document.project.settings.display.preferred_refresh_hz is None):
            return ("Select a monitor refresh rate to estimate stimulation and run time.",)

        try:
            guidance = condition_fixation_guidance(
                self._document.project,
                refresh_hz=self.runtime_settings_editor.current_refresh_hz(),
            )
        except ValueError:
            return ("Estimated run time: unavailable for current refresh rate",)
        condition_ids = {condition.condition_id for condition in conditions}
        ordered_guidance = [row for row in guidance if row.condition_id in condition_ids]
        if len(ordered_guidance) != len(conditions):
            return ("Estimated run time: unavailable for current condition timing",)
        counts = condition_presentation_counts(self._document.project, conditions)
        total_condition_runs = session_presentation_count(self._document.project, conditions)
        break_count = max(0, total_condition_runs - 1)
        break_seconds = break_count * _ESTIMATED_INTER_CONDITION_BREAK_SECONDS
        stimulation_seconds = sum(
            row.condition_duration_seconds * counts[row.condition_id] for row in ordered_guidance
        )
        durations = {row.condition_id: row.condition_duration_seconds for row in ordered_guidance}
        masking_groups: dict[str, list[Condition]] = {}
        for condition in conditions:
            settings = condition_masking(self._document.project, condition)
            if settings is not None:
                masking_groups.setdefault(settings.variant, []).append(condition)
        for group in masking_groups.values():
            if not any(condition.masking_catch for condition in group) and any(
                (settings := condition_masking(self._document.project, condition)) is not None
                and settings.catch_trial is not None for condition in group
            ):
                stimulation_seconds += durations[group[0].condition_id]
        total_seconds = stimulation_seconds + break_seconds
        estimated_minutes = max(1, ceil(total_seconds / 60))
        minute_word = "minute" if estimated_minutes == 1 else "minutes"
        return (
            f"Stimulation total: {stimulation_seconds:g} seconds",
            f"Estimated run time: {estimated_minutes} {minute_word}",
        )

    @staticmethod
    def _display_background_label(background_color: str) -> str:
        return {
            "#000000": "Black background",
            "#101010": "Dark gray background",
            "#808080": "Neutral gray background",
        }.get(background_color, background_color)

    def _current_step_valid(self) -> bool:
        return self._step_valid(self._active_step_index)

    def _step_valid(self, index: int) -> bool:
        step_key = _WIZARD_STEPS[index][0]
        if step_key == "project":
            return self._project_details_ready()
        if step_key == "conditions":
            return not self._condition_setup_blocker()
        if step_key == "experiment":
            return not self.condition_timing_table.presentation_count_blocker(
                include_saved_order=False,
            )
        if step_key == "session":
            return (not self.condition_timing_table.saved_order_blocker()
                    and self.runtime_settings_editor.timing_is_compatible())
        if step_key == "image_size" and isinstance(
            self.image_display_size_editor, AttentionalBlinkCharacterSizeEditor,
        ):
            return not self.image_display_size_editor.validation_message()
        if step_key in {"demographics", "image_size", "fixation", "response"}:
            return True
        if step_key == "review":
            return self.is_launch_ready()
        return False

    def _current_step_blocker(self) -> str:
        step_key = _WIZARD_STEPS[self._active_step_index][0]
        if step_key == "project":
            return self._project_details_blocker()
        if step_key == "conditions":
            return self._condition_setup_blocker()
        if step_key == "experiment":
            return (self.condition_timing_table.presentation_count_blocker(
                include_saved_order=False,
            ) or self.runtime_settings_editor.timing_blocker())
        if step_key == "session":
            return (self.condition_timing_table.saved_order_blocker()
                    or self.runtime_settings_editor.timing_blocker())
        if step_key == "image_size" and isinstance(
            self.image_display_size_editor, AttentionalBlinkCharacterSizeEditor,
        ):
            return self.image_display_size_editor.validation_message()
        if step_key == "review":
            return self._readiness_report().status_label
        return "Step needs attention"

    def _condition_setup_blocker(self) -> str:
        if category_conflict_condition_ids(self._document.project):
            return "Separate oddball conditions into another experiment"
        conditions = self._document.ordered_conditions()
        if not conditions:
            return "Add at least one condition"
        sets = {item.set_id: item for item in self._document.project.stimulus_sets}
        for condition in conditions:
            if not is_guided_trigger_code(condition.trigger_code):
                if condition.trigger_code < 1:
                    return f"Set a trigger code above 0 for {condition.name}"
                if condition.trigger_code > 255:
                    return f"Set a trigger code up to 255 for {condition.name}"
                return reserved_code_message(condition.trigger_code, condition.name)
        if conflicts := reserved_assignments(self._document.project):
            field, code = next(iter(conflicts.items()))
            return reserved_code_message(code, field)
        if shared := start_code_conflicts(self._document.project):
            return next(iter(shared.values()))
        missing = _first_missing_sources(self._document, conditions)
        for condition in conditions:
            masking = condition_masking(self._document.project, condition)
            if masking is not None:
                if condition is missing:
                    break
                try:
                    validate_masking_settings(
                        self._document.project, condition, masking,
                        self._document.project.settings.display.preferred_refresh_hz or 60.0,
                    )
                except ValueError as error:
                    return describe_error("Masking settings", error)
                continue
            for role, set_id in (
                ("base", condition.base_stimulus_set_id),
                ("oddball", condition.oddball_stimulus_set_id),
            ):
                stimulus_set = sets.get(set_id)
                if stimulus_set is not None and stimulus_set.modality == StimulusModality.WORD:
                    if not stimulus_set.word_count:
                        return f"Add {role} words to {condition.name}"
            if condition is missing:
                break
        if missing is not None:
            return _source_guidance(
                self._document, missing, default="Choose the image sources for every condition",
            )
        return ""

    def _focus_step_blocker(self) -> None:
        if self._current_step_key() == "conditions":
            if category_conflict_condition_ids(self._document.project):
                self.condition_setup_step.separate_conditions_button.setFocus(
                    Qt.FocusReason.OtherFocusReason
                )
            else:
                self.condition_setup_step.focus_setup_blocker()
        elif self._current_step_key() == "project":
            editor = self.project_overview_editor
            target = (
                editor.project_name_edit
                if not editor.project_name_edit.text().strip()
                else editor.project_root_value
            )
            target.setFocus(Qt.FocusReason.OtherFocusReason)
        elif self._current_step_key() == "session":
            randomization = self.session_structure_editor.randomization_editor
            if self.condition_timing_table.saved_order_blocker():
                focus_control: QWidget = randomization.condition_order_button
            elif randomization.error_label.isVisible():
                focus_control = (randomization.reset_patterns_button
                                 if randomization.reset_patterns_button.isVisible()
                                 else randomization.mode_combos["stimulus"])
            else:
                focus_control = self.runtime_settings_editor.refresh_hz_combo
            focus_control.setFocus(Qt.FocusReason.OtherFocusReason)

    def _project_details_ready(self) -> bool:
        return bool(
            self.project_overview_editor.project_name_edit.text().strip()
            and self._document.project_root
        )

    def _project_details_blocker(self) -> str:
        if not self.project_overview_editor.project_name_edit.text().strip():
            return "Enter a project name"
        if not self._document.project_root:
            return "Choose a project folder"
        return "Project details needed"

    def _refresh_progress_steps(self) -> None:
        current = self._active_step_index
        self.progress_steps.set_navigation_enabled(
            self._step_jump_enabled and not self._next_navigation_busy()
        )
        self.progress_steps.set_active_index(current, completed_steps=self._completed_steps)
        self._refresh_screen_shortcut()

    def _refresh_screen_shortcut(self, *_args: object) -> None:
        shortcut = self.progress_steps.screens
        here = self._current_step_key() == "conditions"
        condition_id = self.condition_setup_step.selected_condition_id()
        condition = self._document.get_condition(condition_id) if condition_id else None
        if not here and not self._step_jump_enabled:
            shortcut.setToolTip("Open Conditions to use this shortcut.")
            shortcut.setEnabled(False)
        elif self._next_navigation_busy():
            shortcut.setToolTip("Wait for the current check to finish.")
            shortcut.setEnabled(False)
        elif condition is None:
            shortcut.setToolTip("Select a condition to edit its participant screens.")
            shortcut.setEnabled(not here)
        else:
            shortcut.setToolTip(f"Edit participant screens for {condition.name}")
            shortcut.setEnabled(True)

    def _step_index_for_key(self, step_key: str) -> int:
        aliases = {
            "display": "session",
            "runtime": "session",
            "display_session": "session",
            "timing": "experiment",
            "geometry": "image_size",
            "design": "conditions",
            "images": "conditions",
            "stimuli": "conditions",
            "assets": "conditions",
            "fixation_cross": "fixation",
            "accuracy": "response",
            "appearance": "response",
        }
        step_key = aliases.get(step_key, step_key)
        for index, (candidate, _title) in enumerate(_WIZARD_STEPS):
            if candidate == step_key:
                return index
        return 0

    def _current_step_key(self) -> str:
        return _WIZARD_STEPS[self._active_step_index][0]
