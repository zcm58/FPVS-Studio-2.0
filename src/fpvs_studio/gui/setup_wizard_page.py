"""Guided setup wizard for FPVS Studio projects."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from math import ceil
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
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
from fpvs_studio.gui.condition_setup_step import ConditionSetupStep
from fpvs_studio.gui.condition_timing_table import ConditionTimingTable
from fpvs_studio.gui.demographics_setup_step import DemographicsSetupStep
from fpvs_studio.gui.design_system import resolve_studio_theme
from fpvs_studio.gui.display_preferences import ProjectDisplayDefaults
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.document_stimuli import condition_image_set_requires_normalization
from fpvs_studio.gui.document_support import DocumentError
from fpvs_studio.gui.event_markers_dialog import EventMarkersEditor, marker_map_error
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
from fpvs_studio.gui.stimulus_planning import StimulusPlanning
from fpvs_studio.gui.tutorial_setup_step import TutorialSetupStep, tutorial_review_text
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
    ("event_markers", "Event Markers"),
    ("display", "Display"),
    ("image_size", "Image Size"),
    ("experiment", "Timing"),
    ("session", "Session"),
    ("fixation", "Fixation"),
    ("tutorial", "Tutorial"),
    ("review", "Review"),
)
_ESTIMATED_INTER_CONDITION_BREAK_SECONDS = 30
_SETUP_STEP_SURFACE_MAX_WIDTH = 880
_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH = 1040
_SETUP_DISPLAY_WIDTH = 680
_SETUP_SESSION_WIDTH = 760
_SETUP_TUTORIAL_WIDTH = 640
_SETUP_STEP_SURFACE_MIN_HEIGHT = 360
_SETUP_STEP_WORKSPACE_MAX_HEIGHT = 552


@dataclass
class _ReviewSummaryWidgets:
    section: QFrame
    title_label: QLabel
    body_layout: QVBoxLayout
    rows: list[QLabel]
    edit_button: QPushButton
    details_button: QToolButton | None = None
    details_label: QLabel | None = None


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
        align_left: bool = False,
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
        if not align_left:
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
        load_display_defaults: Callable[[], ProjectDisplayDefaults | None] | None = None,
        on_return_home: Callable[[], None] | None = None,
        on_save_project: Callable[[], bool] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("setup_wizard_page")
        self.setProperty("launchSurfaceRoot", "true")
        self._document = document
        self._on_return_home = on_return_home
        self._load_display_defaults = load_display_defaults
        self._on_save_project = on_save_project
        self._active_step_index = 0
        self._completed_steps: set[int] = set()
        self._readiness_cache: tuple[tuple[int, float, bool], LauncherReadinessReport] | None = None
        self._step_jump_enabled = True
        self._editing_from_review = False
        self._return_to_timing = False
        self._review_return_focus: QWidget | None = None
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
        self.event_markers_editor = EventMarkersEditor(document, parent=self)
        self.event_markers_editor.draft_changed.connect(self.pending_edits_changed)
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
        for button in (randomization.clear_saved_order_button, randomization.reset_patterns_button):
            mark_compact_action(button)
        self.session_structure_page = self.session_structure_editor
        self.session_structure_editor.randomization_editor.draft_changed.connect(
            self.pending_edits_changed,
        )
        self.fixation_settings_editor = FixationSettingsEditor(
            document,
            schedule_row_behavior="disable",
            layout_mode="grid",
            title="Fixation",
            subtitle=None,
            compact=True,
            framed=False,
            show_preview=True,
            preview_dialog=True,
            parent=self,
        )
        mark_form_field_action(self.fixation_settings_editor.response_key_button)
        self.fixation_cross_settings_page = self.fixation_settings_editor
        self.tutorial_setup_step = TutorialSetupStep(document, self)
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
            defer_timing=target_index in (
                self._step_index_for_key("display"), self._step_index_for_key("image_size"),
                self._step_index_for_key("session"),
            ),
        ):
            return
        self._editing_from_review = False
        self._return_to_timing = False
        self._review_return_focus = None
        if allow_step_jumps is not None:
            self._step_jump_enabled = allow_step_jumps
        if step_key is not None:
            self._select_step(self._step_index_for_key(step_key))
        self.refresh()

    def pending_name_blocker(self) -> str | None:
        """Check drafts before a focus change can restore the old name."""
        project = self.project_overview_editor
        if project.project_name_edit.isModified() and not project.project_name_edit.text().strip():
            if self._current_step_key() != "project":
                self._select_step(self._step_index_for_key("project"))
                self.refresh()
            project.validate_name()
            return project.project_name_error.text()
        condition_name = self.condition_setup_step.condition_name_edit
        if condition_name.isModified() and not condition_name.text().strip():
            condition_name.setFocus()
            return "Enter a condition name."
        return None

    def has_pending_edits(self) -> bool:
        return (
            self.project_overview_editor.has_pending_edits()
            or self.demographics_setup_step.has_pending_edits()
            or self.condition_setup_step.has_pending_edits()
            or self.event_markers_editor.has_pending_edits()
            or self.condition_timing_table.has_pending_edits()
            or self.session_structure_editor.randomization_editor.has_pending_edits()
        )

    def flush_pending_edits(self, *, defer_timing: bool = False) -> bool:
        if self._next_navigation_busy():
            return False
        if not self.event_markers_editor.flush_pending_edits():
            self._select_step(self._step_index_for_key("event_markers"))
            self.refresh()
            self.event_markers_editor.focus_error()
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
        if self._current_step_key() == "conditions" and _WIZARD_STEPS[index][0] == "event_markers":
            self.event_markers_editor.refresh(self.condition_setup_step.selected_condition_id())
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
        self.event_markers_step_surface = _SetupStepSurface(
            self.event_markers_editor,
            object_name="setup_wizard_event_markers_surface",
            max_width=_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH,
            expand_vertical=True,
            align_left=True,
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
        self.display_step_surface = _SetupStepSurface(
            self._display_step_page(),
            object_name="setup_wizard_display_surface",
            max_width=_SETUP_DISPLAY_WIDTH,
            align_left=True,
            parent=self,
        )
        self.session_settings_card = self._settings_step_card(
            self.session_structure_editor,
            title="Order and visits",
            object_name="setup_wizard_session_settings_card",
        )
        self.session_structure_editor.block_count_spin.setMaximumWidth(140)
        self.session_step_surface = _SetupStepSurface(
            self.session_settings_card,
            object_name="setup_wizard_session_surface",
            max_width=_SETUP_SESSION_WIDTH,
            align_left=True,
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
            self.fixation_settings_editor,
            object_name="setup_wizard_fixation_surface",
            max_width=_SETUP_STEP_WORKBENCH_SURFACE_MAX_WIDTH,
            parent=self,
        )
        self.tutorial_step_surface = _SetupStepSurface(
            self.tutorial_setup_step,
            object_name="setup_wizard_tutorial_surface",
            max_width=_SETUP_TUTORIAL_WIDTH,
            align_left=True,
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
        self.step_stack.addWidget(self.event_markers_step_surface)
        self.step_stack.addWidget(self.display_step_surface)
        self.step_stack.addWidget(self.image_size_step_surface)
        self.step_stack.addWidget(self.experiment_step_surface)
        self.step_stack.addWidget(self.session_step_surface)
        self.step_stack.addWidget(self.fixation_step_surface)
        self.step_stack.addWidget(self.tutorial_step_surface)
        self.step_stack.addWidget(self.review_step_surface)

    def _display_step_page(self) -> SectionCard:
        editor = self.runtime_settings_editor
        editor.form_layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        configure_setup_form(editor.form_layout)
        editor.form_layout.setLabelAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        )
        for row in range(editor.form_layout.rowCount()):
            item = editor.form_layout.itemAt(row, QFormLayout.ItemRole.LabelRole)
            label = item.widget() if item is not None else None
            if isinstance(label, QLabel):
                label.setAlignment(editor.form_layout.labelAlignment())
        editor.refresh_hz_combo.setMinimumWidth(110)
        editor.refresh_hz_combo.setMaximumWidth(144)
        editor.runtime_background_color_combo.setMaximumWidth(300)

        card = self._settings_step_card(
            editor, title="Monitor and background",
            object_name="setup_wizard_display_settings_card",
        )
        self.display_settings_card = card
        self.restore_display_defaults_button = QPushButton("Restore Studio defaults", card)
        self.restore_display_defaults_button.setObjectName("restore_studio_display_defaults")
        self.restore_display_defaults_button.setToolTip(
            "Apply the resolution, refresh rate and any screen width saved in Settings > Display."
        )
        mark_secondary_action(self.restore_display_defaults_button)
        self.restore_display_defaults_button.clicked.connect(self._restore_display_defaults)
        self.restore_display_defaults_button.hide()
        calibration = self.image_display_size_editor.calibration_card
        calibration.title_label.hide()
        self.display_calibration_button = QToolButton(self)
        self.display_calibration_button.setProperty("setupDisclosure", "true")
        self.display_calibration_button.setText("Display calibration")
        self.display_calibration_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon,
        )
        self.display_calibration_button.setArrowType(Qt.ArrowType.RightArrow)
        self.display_calibration_button.setCheckable(True)
        self.display_calibration_button.toggled.connect(self._toggle_display_calibration)
        self.display_calibration_summary = QLabel(self)
        mark_text_role(self.display_calibration_summary, "metadata")
        header = QFrame(card)
        header.setProperty("setupCalibrationRow", "true")
        calibration_line = QHBoxLayout(header)
        calibration_line.setContentsMargins(0, 6, 0, 0)
        calibration_line.addWidget(self.display_calibration_button)
        calibration_line.addStretch()
        calibration_line.addWidget(self.display_calibration_summary)
        card.body_layout.addWidget(header)
        card.body_layout.addWidget(calibration)
        restore_row = QHBoxLayout()
        restore_row.addStretch(1)
        restore_row.addWidget(self.restore_display_defaults_button)
        card.body_layout.addLayout(restore_row)
        QWidget.setTabOrder(editor.runtime_background_color_combo, self.display_calibration_button)
        QWidget.setTabOrder(
            self.display_calibration_button,
            self.image_display_size_editor.use_current_resolution_checkbox,
        )
        QWidget.setTabOrder(
            self.image_display_size_editor.use_current_resolution_checkbox,
            self.restore_display_defaults_button,
        )
        return card

    def refresh_display_defaults(self) -> None:
        defaults = self._load_display_defaults() if self._load_display_defaults else None
        self.restore_display_defaults_button.setVisible(defaults is not None)
        self.restore_display_defaults_button.setEnabled(
            defaults is not None and not defaults.matches(self._document.project.settings.display)
            and not self.runtime_settings_editor.is_verifying_display(),
        )

    def _restore_display_defaults(self) -> None:
        defaults = self._load_display_defaults() if self._load_display_defaults else None
        if defaults is not None and not defaults.matches(self._document.project.settings.display):
            try:
                self._document.update_display_settings(**defaults.updates())
            except DocumentError as error:
                self._show_step_blocker(str(error))
            else:
                self.runtime_settings_editor.clear_refresh_verification()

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
        layout.setSpacing(10)
        self.timing_display_notice = QWidget(page)
        self.timing_display_notice.setObjectName("timing_display_notice")
        notice = QHBoxLayout(self.timing_display_notice)
        notice.setContentsMargins(0, 0, 0, 0)
        text = QLabel("Set the display refresh rate to calculate durations.", page)
        mark_text_role(text, "supporting")
        notice.addWidget(text)
        self.timing_display_button = QPushButton("Open Display", page)
        self.timing_display_button.setObjectName("timing_open_display")
        self.timing_display_button.clicked.connect(self._open_display_from_timing)
        mark_secondary_action(self.timing_display_button)
        mark_compact_action(self.timing_display_button)
        notice.addWidget(self.timing_display_button)
        notice.addStretch()
        layout.addWidget(self.timing_display_notice)
        ab = self._document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
        timing_controls = self.runtime_settings_editor.take_timing_controls()
        self.condition_timing_table = ConditionTimingTable(
            self._document, page, cadence_controls=None if ab else timing_controls,
            defer_hidden_refresh=True,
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
        self.stimulus_planning = StimulusPlanning(
            self._document, self.condition_timing_table.stimulus_planning_project, page,
        )
        self.stimulus_planning.expanded_changed.connect(self._sync_guided_panel_height)
        layout.addWidget(self.stimulus_planning)
        self.native_timing_summary_label = QLabel(page)
        self.native_timing_summary_label.setObjectName("native_ab_timing_summary")
        self.native_timing_summary_label.setProperty("setupMetricValue", "true")
        self.native_timing_summary_label.setWordWrap(True)
        self.native_timing_summary_label.hide()
        layout.addWidget(self.native_timing_summary_label)
        if ab:
            layout.addWidget(timing_controls)
        return page

    def _review_step_page(self) -> QWidget:
        self.review_checklist_container = QFrame(self)
        self.review_checklist_container.setObjectName("setup_wizard_review_checklist")
        self.review_checklist_container.setProperty("reviewSummaryPanel", "true")
        self.review_checklist_layout = QVBoxLayout(self.review_checklist_container)
        self.review_checklist_layout.setContentsMargins(1, 1, 1, 1)
        self.review_checklist_layout.setSpacing(0)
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

    def _can_review_edit(self, target: int) -> bool:
        return self._step_jump_enabled or target in self._completed_steps

    def _review_target(self, step: str, condition_id: str = "") -> None:
        """Edit a completed step and keep the current Review tab as the return point."""
        if self._current_step_key() != "review" or self._next_navigation_busy():
            return
        target = self._step_index_for_key(step)
        if not self._can_review_edit(target):
            return
        if not self.flush_pending_edits(defer_timing=step in {"display", "session"}):
            return
        if step == "conditions" and condition_id:
            if not self.condition_setup_step.select_review_condition(condition_id):
                return
        self._editing_from_review = True
        focused = self.focusWidget()
        self._review_return_focus = (
            focused if focused is not None and self.review_pane.isAncestorOf(focused) else None
        )
        self._select_step(target)
        self.refresh()
        if step == "event_markers":
            self.event_markers_editor.standard.setFocus()
        elif step == "display":
            self.runtime_settings_editor.refresh_hz_combo.setFocus()
        elif step == "session":
            self.session_structure_editor.repeat_participant_sessions_checkbox.setFocus()
        elif step == "tutorial":
            self.tutorial_setup_step.participant_tutorial_checkbox.setFocus()

    def _open_display_from_timing(self) -> None:
        if self._current_step_key() != "experiment":
            return
        if not self.flush_pending_edits(defer_timing=True):
            return
        self.condition_timing_table.error_label.hide()
        self._return_to_timing = True
        self._select_step(self._step_index_for_key("display"))
        self.refresh()
        self.runtime_settings_editor.refresh_hz_combo.setFocus()

    def _go_back(self) -> None:
        defer_timing = self._current_step_key() in {"image_size", "experiment", "session"}
        if not self.flush_pending_edits(defer_timing=defer_timing):
            return
        if self._active_step_index > 0:
            self._select_step(self._active_step_index - 1)
            self.refresh()

    def _go_next(self) -> None:
        if self._next_navigation_busy():
            return
        step = self._current_step_key()
        if self._document.project.settings.display.preferred_refresh_hz is None:
            if step == "experiment":
                self._open_display_from_timing()
                return
            if step == "display":
                self._document.update_display_settings(
                    preferred_refresh_hz=self.runtime_settings_editor.current_refresh_hz(),
                )
        if step == "project":
            if not self.project_overview_editor.validate_name():
                return
            if not self._document.project_root:
                self._show_step_blocker(self._project_details_blocker())
                return
        # A researcher can pass through Image Size while correcting the refresh rate.
        defer_timing = step == "display" or (
            step == "image_size" and not self._editing_from_review
        ) or (
            step == "experiment"
            and (
                not self._editing_from_review
                or bool(self.condition_timing_table.saved_order_blocker())
            )
        )
        if not self.flush_pending_edits(defer_timing=defer_timing):
            if self._current_step_key() in {"demographics", "event_markers"}:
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
            if step == "event_markers":
                self.event_markers_editor.focus_error()
            else:
                self._show_step_blocker(self._current_step_blocker())
            return
        if (step == "experiment" and self._editing_from_review and not defer_timing
                and not self.runtime_settings_editor.timing_is_compatible()):
            self._show_step_blocker(self.runtime_settings_editor.timing_blocker())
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
        following = self._active_step_index + 1
        restore_focus = None
        if self._current_step_key() == "display" and (
            self._return_to_timing or (
                self._editing_from_review and (
                    self.condition_timing_table.has_pending_edits()
                    or not self.runtime_settings_editor.timing_is_compatible()
                )
            )
        ):
            following = self._step_index_for_key("experiment")
            self._return_to_timing = False
        elif self._editing_from_review:
            if self.condition_timing_table.saved_order_blocker():
                following = self._step_index_for_key("session")
            else:
                following = self._step_index_for_key("review")
                self._editing_from_review = False
                restore_focus, self._review_return_focus = self._review_return_focus, None
        self._select_step(following)
        self.refresh()
        if restore_focus is not None and restore_focus.isVisible():
            restore_focus.setFocus()

    def _go_to_step_from_progress(self, step_index: int) -> None:
        if not self._step_jump_enabled or self._next_navigation_busy():
            return
        if not self.flush_pending_edits(
            defer_timing=step_index in (
                self._step_index_for_key("display"), self._step_index_for_key("image_size"),
                self._step_index_for_key("session"),
            ),
        ):
            return
        if step_index != self._active_step_index:
            self._editing_from_review = False
            self._return_to_timing = False
            self._review_return_focus = None
        # Mark just the step we left, never the steps we jumped over.
        if step_index > self._active_step_index and self._current_step_valid():
            self._completed_steps.add(self._active_step_index)
        self._select_step(max(0, min(step_index, len(_WIZARD_STEPS) - 1)))
        self.refresh()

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

    def set_setup_lock_editing(self, editing: bool) -> None:
        self.review_save_button.setText("Save and Relock" if editing else "Save and Return Home")
        self.review_return_home_button.setText(
            "Discard Changes and Relock" if editing else "Return Home Without Saving"
        )

    def _return_home(self) -> None:
        if self._next_navigation_busy():
            return
        if not self.condition_timing_table.apply_pending_edits():
            self._active_step_index = self._step_index_for_key("experiment")
            self.refresh()
            return
        if not self.flush_pending_edits():
            return
        if self._document.setup_edit_authorization is not None:
            if self._on_return_home is not None:
                self._on_return_home()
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
        if step_key == "display":
            self.refresh_display_defaults()
            display = self._document.project.settings.display
            editor = self.runtime_settings_editor
            check_opens_fullscreen = "The refresh check opens fullscreen."
            editor.refresh_verification_notice.setText(
                check_opens_fullscreen if editor.refresh_is_verified()
                else f"Not checked on this display. {check_opens_fullscreen}"
            )
            size = display_pixel_size(display, self)
            summary = f"{display.viewing_distance_cm:g} cm · {size[0]:,} × {size[1]:,} px"
            self.display_calibration_summary.setText(summary)
            self.display_calibration_button.setAccessibleDescription(
                f"Viewing distance {display.viewing_distance_cm:g} cm. "
                f"Resolution {size[0]} by {size[1]} pixels."
            )
        elif step_key == "experiment":
            self.stimulus_planning.refresh(self.condition_setup_step.selected_condition_id())
            self.timing_display_notice.setVisible(
                self._document.project.settings.display.preferred_refresh_hz is None,
            )
        elif step_key == "session":
            self.session_structure_editor.randomization_editor.refresh()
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
        next_title = "Next"
        if step_key == "display" and self._return_to_timing:
            next_title = "Back to Timing"
        elif self._editing_from_review:
            next_title = "Back to Review"
        self.setup_wizard_next_button.setText(next_title)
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

    def _toggle_display_calibration(self, expanded: bool) -> None:
        self.display_calibration_button.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow,
        )
        self.image_display_size_editor.calibration_card.setVisible(expanded)
        self.display_calibration_summary.setVisible(not expanded)
        self._sync_guided_panel_height()

    def _sync_guided_panel_height(self) -> None:
        scroll = self.shell.page_container.scroll_area
        step = self._current_step_key()
        allow_overflow = (
            (step == "display" and self.display_calibration_button.isChecked())
            or (step == "experiment" and not self.stimulus_planning.isHidden()
                and self.stimulus_planning.disclosure.isChecked())
        )
        scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if allow_overflow
            else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        scroll.verticalScrollBar().setEnabled(allow_overflow)
        if allow_overflow:
            for widget in (self.step_workspace, self.step_content_anchor, self.content_stack,
                           self.guided_panel):
                widget.setMaximumHeight(16777215)
            return
        viewport_height = scroll.viewport().height()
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
            row_number = len(self._review_summary_widgets)
            step_key = sections[row_number][0]
            widgets = self._create_review_summary_section(step_key)
            previous: QWidget
            if row_number:
                widgets.section.setProperty("reviewSummarySection", "true")
                previous = self._review_summary_widgets[-1].edit_button
            else:
                previous = self.review_pane.tabs
            QWidget.setTabOrder(previous, widgets.details_button or widgets.edit_button)
            if widgets.details_button is not None:
                QWidget.setTabOrder(widgets.details_button, widgets.edit_button)
            self._review_summary_widgets.append(widgets)
            self.review_checklist_layout.addWidget(widgets.section)
        if self._review_summary_widgets:
            QWidget.setTabOrder(
                self._review_summary_widgets[-1].edit_button, self.review_save_button,
            )

        edit_icon = workspace_icon("edit", resolve_studio_theme(self.palette()).primary)
        for widgets, (step_key, section_title, lines) in zip(
            self._review_summary_widgets, sections, strict=True,
        ):
            widgets.title_label.setText(section_title)
            widgets.edit_button.setToolTip(f"Edit {section_title}")
            widgets.edit_button.setIcon(edit_icon)
            widgets.edit_button.setAccessibleName(f"Edit {section_title}")
            widgets.edit_button.setVisible(self._can_review_edit(self._step_index_for_key(step_key)))
            widgets.edit_button.setEnabled(not self._next_navigation_busy())
            while len(widgets.rows) < len(lines):
                label = self._review_label(widgets.section)
                widgets.body_layout.insertWidget(len(widgets.rows), label)
                widgets.rows.append(label)
            for label, text in zip(widgets.rows, lines, strict=False):
                label.setText(text)
                label.show()
            for label in widgets.rows[len(lines):]:
                label.hide()
            if widgets.details_button is not None and widgets.details_label is not None:
                details = self._review_order_details()
                widgets.details_button.setVisible(bool(details))
                widgets.details_label.setText(details)
                widgets.details_label.setVisible(
                    bool(details) and widgets.details_button.isChecked(),
                )

    def _create_review_summary_section(self, step_key: str) -> _ReviewSummaryWidgets:
        section = QFrame(self.review_checklist_container)
        section_layout = QHBoxLayout(section)
        section_layout.setContentsMargins(12, 5, 10, 5)
        section_layout.setSpacing(12)
        top = Qt.AlignmentFlag.AlignTop

        title_label = QLabel(section)
        title_label.setFixedWidth(134)
        title_label.setWordWrap(True)
        mark_text_role(title_label, "subsectionTitle")
        section_layout.addWidget(title_label, 0, top)

        body_layout = QVBoxLayout()
        body_layout.setSpacing(2)
        section_layout.addLayout(body_layout, 1)

        edit_button = QPushButton("Edit", section)
        edit_button.setProperty("reviewAction", "true")
        edit_button.setProperty("reviewStepKey", step_key)
        mark_secondary_action(edit_button)
        mark_compact_action(edit_button, inline=True)
        edit_button.clicked.connect(lambda: self._review_target(step_key))
        section_layout.addWidget(edit_button, 0, top)

        details_button: QToolButton | None = None
        details_label: QLabel | None = None
        if step_key == "session":
            details_button = QToolButton(section)
            details_button.setProperty("setupDisclosure", "true")
            details_button.setText("Order details")
            details_button.setObjectName("review_order_details")
            details_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            details_button.setArrowType(Qt.ArrowType.RightArrow)
            details_button.setCheckable(True)
            details_label = self._review_label(section)
            mark_text_role(details_label, "metadata")

            def show_details(visible: bool) -> None:
                assert details_button is not None and details_label is not None
                details_button.setArrowType(
                    Qt.ArrowType.DownArrow if visible else Qt.ArrowType.RightArrow,
                )
                details_label.setVisible(visible)

            details_button.toggled.connect(show_details)
            body_layout.addWidget(details_button, alignment=Qt.AlignmentFlag.AlignLeft)
            body_layout.addWidget(details_label)
            details_label.hide()

        return _ReviewSummaryWidgets(
            section, title_label, body_layout, [], edit_button, details_button, details_label,
        )

    @staticmethod
    def _review_label(parent: QWidget) -> QLabel:
        label = QLabel(parent)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        mark_text_role(label, "body")
        return label

    def _review_order_details(self) -> str:
        project = self._document.project
        if not supports_independent_randomization(project):
            return ""
        modes = effective_randomization_modes(project)
        descriptions = {
            "fixed": "same for every participant",
            "new": "new for each participant",
            "sequential": "sequential (filename or list order)",
        }
        fixation = (
            "Fixation timing and patterns" if project.settings.fixation_task.peripheral
            else "Fixation cross color change timing"
        )
        return "\n".join(
            f"{label}: {descriptions[getattr(modes, domain)]}"
            for domain, label in (("stimulus", "Image / word order"),
                                  ("condition_order", "Condition order"),
                                  ("fixation", fixation))
        )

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
        refresh_summary = "Refresh rate not set"
        if display.preferred_refresh_hz is not None:
            checked = self.runtime_settings_editor.refresh_is_verified()
            check = "Checked" if checked else "Not checked"
            refresh_summary = f"{display.preferred_refresh_hz:g} Hz configured · {check}"
        response = (
            f"Accuracy tracking: {fixation.response_key.upper()} · "
            f"{fixation.response_window_seconds:g} s response window"
            if fixation.accuracy_task_enabled
            else "Accuracy tracking: Off"
        )
        if masking_project:
            response = "Accuracy tracking: Off for native masking"
        presentation_total = session_presentation_count(project, conditions)
        mixed_order = _mixed_presentation_order(project, presentation_total)
        block_summary = ""
        if session.condition_ordering == "randomized_blocks":
            block_count = max(condition_presentation_counts(project).values(), default=0)
            block_label = "block" if block_count == 1 else "blocks"
            block_summary = f"{block_count} {block_label}"
        if letter_stream and session.randomize_across_blocks:
            burst_label = "burst" if session.block_count == 1 else "bursts"
            session_order = f"{session.block_count} {burst_label} per SOA · All shuffled together"
        elif mixed_order:
            session_order = mixed_order
        elif masking_project or letter_stream:
            repeat_label = "group repeat" if session.block_count == 1 else "group repeats"
            session_order = f"{session.block_count} {repeat_label}"
        elif block_summary:
            session_order = f"{block_summary} · Shuffled within blocks"
        else:
            session_order = "Shuffled without adjacent repeats"
        if (session.saved_condition_order is not None
                and supports_independent_randomization(project)):
            fixed = effective_randomization_modes(project).condition_order == "fixed"
            saved_note = "Saved order" if fixed else "New order (saved order inactive)"
            session_order = f"{block_summary} · {saved_note}" if block_summary else saved_note
        visits = "on" if project.settings.allow_repeated_participant_sessions else "off"
        default_background = self._display_background_label(_color_text(display.background_color))
        if backgrounds:
            default_background = f"Default {default_background.lower()}"
        triggers = project.settings.triggers
        marker_mode = (
            "Every image" if triggers.marker_mode == "every_image" else "Starts + oddballs"
        )
        marker_summary = f"{marker_mode} · Shared oddball {triggers.oddball_trigger_code}"
        if triggers.fixation_lead_in_code is not None:
            marker_summary += f" · Fixation lead-in {triggers.fixation_lead_in_code}"
        return (
            ("project", "Project", (project.meta.name,)),
            (
                "conditions",
                "Conditions",
                (
                    mode_summary if conditions else "No conditions",
                    *(
                        ("SOA: " + ", ".join(
                            f"{item.attentional_blink.soa_ms:g} ms" for item in conditions
                            if isinstance(item.attentional_blink, AttentionalBlinkStreamSettings)
                        ),)
                        if letter_stream else ()
                    ),
                ),
            ),
            ("event_markers", "Event Markers", (marker_summary,)),
            (
                "display",
                "Display",
                (
                    f"{refresh_summary} · {default_background}",
                    *(("Image apertures · " + ", ".join(apertures),) if apertures else ()),
                    *(("Image backgrounds · " + ", ".join(backgrounds),) if backgrounds else ()),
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
            ("experiment", "Timing", (cadence_summary,)),
            (
                "session",
                "Session",
                (
                    f"{session_order} · Repeat visits {visits}",
                    *self._review_timing_estimate_lines(),
                ),
            ),
            (
                "fixation",
                "Fixation",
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
            ("tutorial", "Tutorial", (tutorial_review_text(project),)),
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
        if step_key == "event_markers":
            return not marker_map_error(self._document.project)
        if step_key == "display":
            return self._document.project.settings.display.preferred_refresh_hz is not None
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
        if step_key in {"demographics", "image_size", "fixation", "tutorial"}:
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
        if step_key == "event_markers":
            return marker_map_error(self._document.project)
        if step_key == "display":
            return "Select a monitor refresh rate."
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
        elif self._current_step_key() == "experiment":
            self.condition_timing_table.shared_frequency_spin.setFocus(Qt.FocusReason.OtherFocusReason)
        elif self._current_step_key() == "session":
            randomization = self.session_structure_editor.randomization_editor
            if self.condition_timing_table.saved_order_blocker():
                focus_control: QWidget = randomization.condition_order_button
            elif randomization.error_label.isVisible():
                focus_control = (randomization.reset_patterns_button
                                 if randomization.reset_patterns_button.isVisible()
                                 else randomization.mode_combos["stimulus"])
            else:
                focus_control = self.setup_wizard_back_button
            focus_control.setFocus(Qt.FocusReason.OtherFocusReason)

    def _project_details_ready(self) -> bool:
        return bool(
            self.project_overview_editor.project_name_edit.text().strip()
            and self._document.project_root
        )

    def _project_details_blocker(self) -> str:
        if not self.project_overview_editor.project_name_edit.text().strip():
            return self.project_overview_editor.project_name_error.text()
        if not self._document.project_root:
            return "Choose a project folder"
        return "Project details needed"

    def _refresh_progress_steps(self) -> None:
        current = self._active_step_index
        self.progress_steps.set_navigation_enabled(
            self._step_jump_enabled and not self._next_navigation_busy()
        )
        self.progress_steps.set_active_index(current, completed_steps=self._completed_steps)

    def _step_index_for_key(self, step_key: str) -> int:
        aliases = {
            "runtime": "display",
            "display_session": "display",
            "timing": "experiment",
            "geometry": "image_size",
            "design": "conditions",
            "images": "conditions",
            "stimuli": "conditions",
            "assets": "conditions",
            "fixation_cross": "fixation",
            "response": "fixation",
            "accuracy": "fixation",
            "appearance": "fixation",
        }
        step_key = aliases.get(step_key, step_key)
        for index, (candidate, _title) in enumerate(_WIZARD_STEPS):
            if candidate == step_key:
                return index
        return 0

    def _current_step_key(self) -> str:
        return _WIZARD_STEPS[self._active_step_index][0]
