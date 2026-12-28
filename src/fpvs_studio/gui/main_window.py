"""Primary Phase 5 authoring window for FPVS Studio. It binds user actions to backend
document services for project editing, preprocessing, validation, preflight, and test-
mode launch workflows. The window owns top-level composition and honest runtime
messaging, not protocol semantics, RunSpec compilation rules, or execution flow."""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QDesktopServices,
    QKeySequence,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QWidget,
)
from shiboken6 import delete as delete_qobject
from shiboken6 import isValid

from fpvs_studio import APP_NAME, IS_PREVIEW
from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.models import DisplaySettings, ProjectFile
from fpvs_studio.core.optical_marker import OpticalSettings
from fpvs_studio.core.paths import logs_dir
from fpvs_studio.core.project_bundle import (
    PROJECT_BUNDLE_SUFFIX,
    BundleExportStage,
    ProjectBundleManifest,
    export_locked_project_bundle,
    project_bundle_filename,
)
from fpvs_studio.core.project_bundle import (
    export_project_bundle as write_project_bundle,
)
from fpvs_studio.core.project_config_storage import PROJECT_CONFIG_SUFFIX, project_config_filename
from fpvs_studio.gui import folder_actions
from fpvs_studio.gui.about_dialog import AboutDialog, CreditsDialog
from fpvs_studio.gui.action_palette import ActionEntry, ActionPaletteDialog
from fpvs_studio.gui.attentional_blink_data_dialog import AttentionalBlinkDataDialog
from fpvs_studio.gui.bench_session import BenchSession
from fpvs_studio.gui.bundle_export_dialog import BundleExportOptionsDialog
from fpvs_studio.gui.components import StatusBadgeLabel, apply_studio_theme, mark_secondary_action
from fpvs_studio.gui.condition_figure_dialog import ConditionFigureDialog
from fpvs_studio.gui.condition_recovery_dialog import ConditionRecoveryController
from fpvs_studio.gui.display_preferences import ProjectDisplayDefaults
from fpvs_studio.gui.display_timing_dialog import DisplayTimingDialog
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.document_support import DocumentError, format_validation_report
from fpvs_studio.gui.fixation_cross_data_dialog import FixationCrossDataDialog
from fpvs_studio.gui.gamepad_check import check_gamepads
from fpvs_studio.gui.home_page import HomePage
from fpvs_studio.gui.image_equalizer_dialog import ImageEqualizerDialog
from fpvs_studio.gui.image_resizer_page import ImageResizerPage
from fpvs_studio.gui.monitor_selection_dialog import (
    choose_experiment_display,
    selected_display_options,
)
from fpvs_studio.gui.participant_launch import (
    LaunchTaskResult,
    ParticipantLaunchDetails,
    checked_launch,
    prepare_participant_launch,
)
from fpvs_studio.gui.processing_page import (
    BundleExportProcessingPage,
    BundleExportResultPage,
    BundleImportProcessingPage,
    ImportProcessingStage,
)
from fpvs_studio.gui.recording_dialog import configure_brainproducts_for_launch
from fpvs_studio.gui.refresh_recommendation_dialog import check_windows_refresh
from fpvs_studio.gui.run_exports import launch_notice
from fpvs_studio.gui.run_page import (
    TEST_MODE_PARTICIPANT_NUMBER,
    BioSemiRecordingConfirmationDialog,
    ParticipantNumberDialog,
    ParticipantSessionCheckTask,
    TestModeLaunchSelection,
    confirm_brainvision_recording,
    confirm_test_mode_launch,
)
from fpvs_studio.gui.setup_wizard_page import SetupWizardPage
from fpvs_studio.gui.trigger_tester import TriggerTesterDialog
from fpvs_studio.gui.update_dialog import UpdateDialog
from fpvs_studio.gui.update_lifecycle import update_lifecycle, wait_for_website_export
from fpvs_studio.gui.window_helpers import (
    _LAUNCH_INTERSTITIAL_DURATION_MS,
    _coerce_exception,
    _show_error_dialog,
)
from fpvs_studio.gui.workers import BackgroundTask, ProgressSignalBridge, ProgressTask
from fpvs_studio.preprocessing.models import StimulusManifest
from fpvs_studio.runtime.condition_recovery import (
    InterruptedCondition,
    build_continuation_session_plan,
    build_recovery_session_plan,
    build_replacement_session_plan,
    gamepad_run_indices,
)
from fpvs_studio.runtime.image_order_exports import IMAGE_ORDER_FILENAME, project_image_order
from fpvs_studio.runtime.participant_workbooks import (
    GROUP_SUMMARY_XLSX_FILENAME,
    ensure_participant_summary,
)
from fpvs_studio.support.error_explanations import describe_error

__all__ = [
    "ParticipantNumberDialog",
    "QFileDialog",
    "QMessageBox",
    "QProgressDialog",
    "StudioMainWindow",
    "_LAUNCH_INTERSTITIAL_DURATION_MS",
    "_show_error_dialog",
]

_COMPACT_HOME_MINIMUM_SIZE = (760, 520)
_COMPACT_HOME_DEFAULT_SIZE = (1120, 720)
_COMPACT_SETUP_MINIMUM_SIZE = (1120, 820)
_COMPACT_SETUP_DEFAULT_SIZE = (1120, 820)
_UTILITY_MINIMUM_SIZE = (960, 640)
_UTILITY_DEFAULT_SIZE = (1120, 720)
_AUTO_WORKSPACE_SIZE_TOLERANCE = 16
_TUTORIALS_URL = "https://openfpvs.com/software/studio/getting-started"

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class _BundleExportTaskResult:
    path: Path
    manifest: ProjectBundleManifest
    setup_recovery_code: str | None = field(default=None, repr=False)


def _ensure_config_suffix(path: Path) -> Path:
    """Return a path with a `.fpvsconfig` suffix when no explicit suffix was selected."""

    return path if path.suffix else path.with_suffix(PROJECT_CONFIG_SUFFIX)


def _ensure_bundle_suffix(path: Path) -> Path:
    """Return a path with a `.fpvsbundle` suffix when no explicit suffix was selected."""

    return path if path.suffix else path.with_suffix(PROJECT_BUNDLE_SUFFIX)


def _ensure_xlsx_suffix(path: Path) -> Path:
    """Return a path with an `.xlsx` suffix for Excel workbook exports."""

    return path if path.suffix.lower() == ".xlsx" else path.with_suffix(".xlsx")


class StudioMainWindow(QMainWindow):
    """Main window hosting the Phase 5 authoring tabs."""

    def __init__(
        self,
        *,
        document: ProjectDocument,
        on_request_new_project: Callable[[], None],
        on_request_open_project: Callable[[], None],
        on_request_manage_projects: Callable[[], None],
        on_request_import_project_config: Callable[[], None],
        on_request_import_project_bundle: Callable[[], None],
        on_request_settings: Callable[[], None],
        on_request_new_blink: Callable[[], None] | None = None,
        on_request_recording_settings: Callable[[], None] | None = None,
        on_request_recording_companion: Callable[[], None] | None = None,
        on_load_fpvs_root_dir: Callable[[], Path | None] | None = None,
        load_display_defaults: Callable[[], ProjectDisplayDefaults | None] | None = None,
        on_request_library: Callable[[], None] | None = None,
        on_request_library_publish: Callable[[], None] | None = None,
        on_request_library_submission: Callable[[], None] | None = None,
        on_request_project_update: Callable[[], None] | None = None,
        on_open_study_path: Callable[[Path], object] | None = None,
        on_request_data_sharing: Callable[[], None] | None = None,
        on_session_completed: Callable[[StudioMainWindow], None] | None = None,
        on_session_started: Callable[[StudioMainWindow, Callable[[], None]], None] | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("studio_main_window")
        self.document = document
        from fpvs_studio.gui.setup_lock_workflow import SetupLockController
        from fpvs_studio.gui.study_versions import StudyVersionController

        self._study_versions = StudyVersionController(self, on_open_study_path)
        self._setup_lock = SetupLockController(self)
        self.document.setup_save_handler = self._study_versions.save
        self._on_request_new_project = on_request_new_project
        self._on_request_new_blink = on_request_new_blink
        self._on_request_open_project = on_request_open_project
        self._on_request_manage_projects = on_request_manage_projects
        self._on_request_import_project_config = on_request_import_project_config
        self._on_request_import_project_bundle = on_request_import_project_bundle
        self._on_request_settings = on_request_settings
        self._on_request_recording_settings = on_request_recording_settings or on_request_settings
        self._on_request_recording_companion = on_request_recording_companion
        self._on_request_library = on_request_library
        self._on_request_library_publish = on_request_library_publish
        self._on_request_library_submission = on_request_library_submission
        self._on_request_project_update = on_request_project_update
        self._on_request_data_sharing = on_request_data_sharing
        self._on_session_completed = on_session_completed
        self._on_session_started = on_session_started
        self.setWindowTitle("FPVS Studio Beta")
        self._auto_workspace_sized = False
        self._auto_workspace_return_size: tuple[int, int] | None = None
        self._auto_workspace_size: tuple[int, int] | None = None
        self._active_bundle_export_task: BackgroundTask | None = None
        self._participant_results_task: BackgroundTask | None = None
        self._image_order_task: BackgroundTask | None = None
        self._participant_results_notice: QMessageBox | None = None
        self._bundle_export_previous_widget: QWidget | None = None
        self._bundle_export_progress_bridge: ProgressSignalBridge | None = None
        self._bundle_export_completed_result: _BundleExportTaskResult | None = None
        self._bundle_import_previous_widget: QWidget | None = None
        self._bundle_import_processing_active = False
        self._bundle_import_updating_current = False
        self._project_update_reload_failed = False
        self._setup_wizard_page: SetupWizardPage | None = None
        self._image_resizer_page: ImageResizerPage | None = None
        self._image_equalizer_dialog: ImageEqualizerDialog | None = None
        self._condition_figure_dialog: ConditionFigureDialog | None = None
        self._trigger_tester: TriggerTesterDialog | None = None
        self._display_timing: DisplayTimingDialog | None = None
        self._timing_dialog: QDialog | None = None
        self._last_bench_result: tuple[Path, str] | None = None
        self._pending_bench_result: tuple[Path, str] | None = None
        self._bundle_export_processing_page: BundleExportProcessingPage | None = None
        self._bundle_export_result_page: BundleExportResultPage | None = None
        self._bundle_import_processing_page: BundleImportProcessingPage | None = None
        self._bundle_import_error_close: QPushButton | None = None
        self._fixation_cross_data_dialog: FixationCrossDataDialog | None = None
        self._attentional_blink_data_dialog: AttentionalBlinkDataDialog | None = None
        self._action_palette: ActionPaletteDialog | None = None
        self._on_load_fpvs_root_dir = on_load_fpvs_root_dir
        self._load_display_defaults = load_display_defaults
        self._deferred_open_tasks_started = False
        self._session_seed_ready = False
        self._session_seed_task: BackgroundTask | None = None
        self._session_seed_generation_signature: tuple[object, ...] | None = None
        self._launch_after_session_seed_ready = False
        self._handoff_close_approved = False
        self._closing_for_handoff = False
        self._active_launch_task: ProgressTask | None = None
        self._active_participant_session_check: ParticipantSessionCheckTask | None = None
        self._active_launch_participant_number: str | None = None
        self._condition_recovery = ConditionRecoveryController(
            parent=self, project_root=self.document.project_root,
            is_busy=lambda: (
                self.is_launch_busy()
                or self._bundle_import_processing_active
                or self._project_update_reload_failed
            ),
            rerun=self._launch_recovered_condition,
            continue_session=lambda record: self._launch_recovered_condition(record, resume=True),
            show_error=lambda error: _show_error_dialog(self, "Recovery Check Failed", error),
            current_condition_ids=lambda: frozenset(
                condition.condition_id for condition in self.document.ordered_conditions()
            ),
        )
        self._apply_compact_window_size()

        self.home_page = HomePage(document, parent=self)

        self.main_stack = QStackedWidget(self)
        self.main_stack.setObjectName("main_stack")
        self.main_stack.addWidget(self.home_page)
        self.main_tabs = self.main_stack
        self.setCentralWidget(self.main_stack)
        self._apply_chrome_styles()

        self.setStatusBar(QStatusBar(self))
        self._create_actions()
        self.home_page.bind_quick_actions(
            new_project_action=self.new_project_action,
            import_project_bundle_action=self.import_project_bundle_action,
            open_project_action=self.open_project_action,
            launch_action=self.launch_action,
            review_results_action=self.fixation_cross_data_action,
        )
        self.home_page.bind_navigation_actions(
            edit_setup=lambda: self.show_setup_wizard(allow_step_jumps=True),
            complete_setup=self.show_incomplete_setup_wizard,
        )
        self.home_page.recording_summary.linkActivated.connect(
            lambda _target: self._request_recording_settings(),
        )
        self.settings_action.changed.connect(
            lambda: self.home_page.recording_summary.setEnabled(self.settings_action.isEnabled()),
        )
        self.home_page.recording_summary.setEnabled(self.settings_action.isEnabled())
        self.home_page.project_update_button.clicked.connect(self.project_update_action.trigger)
        self.project_update_action.changed.connect(
            lambda: self.home_page.project_update_button.setEnabled(
                self.project_update_action.isEnabled()
            )
        )
        self.home_page.project_update_button.setEnabled(self.project_update_action.isEnabled())
        self._create_menu_and_toolbar()
        completed_exports = QMenu(self)
        completed_exports.addAction(self.export_group_summary_action)
        completed_exports.addAction(self.export_study_action)
        self.home_page.set_export_menu(completed_exports)
        self.refresh_study_state()
        self._wire_document()
        self._update_window_title()
        self._show_initial_workflow_surface()

    def _wire_document(self) -> None:
        self.document.project_changed.connect(self._invalidate_handoff_approval)
        self.document.manifest_changed.connect(self._invalidate_handoff_approval)
        self.document.project_changed.connect(self._update_window_title)
        self.document.project_changed.connect(self._sync_home_after_document_update)
        self.document.session_plan_changed.connect(self._sync_home_after_document_update)
        self.document.dirty_changed.connect(self._update_window_title)
        self.document.saved.connect(lambda: self.statusBar().showMessage("Project saved.", 3000))
        self.document.saved.connect(self._update_save_state)

    @property
    def setup_wizard_page(self) -> SetupWizardPage:
        if self._setup_wizard_page is None:
            # Assemble off the styled window tree so every layout insertion does not
            # repeat inherited style propagation. The stack takes ownership below.
            page = SetupWizardPage(
                self.document,
                load_fpvs_root_dir=self._on_load_fpvs_root_dir,
                load_display_defaults=self._load_display_defaults,
                on_return_home=self.show_home,
                on_save_project=lambda: self.save_project(completed_setup=True),
                on_save_and_lock=self._setup_lock.save_and_lock,
                on_change_setup_passcode=self._setup_lock.change_passcode,
            )
            self._setup_wizard_page = page
            if self._on_request_new_blink is not None:
                page.condition_setup_step.enable_new_blink(self._request_new_blink)
            page.run_page.session_completed.connect(self._notify_session_completed)
            page.run_page.launch_finished.connect(self._check_condition_recovery)
            page.run_page.launch_finished.connect(self._refresh_launch_action)
            page.run_page.set_launch_gate(self._notify_session_started)
            page.pending_edits_changed.connect(self._update_save_state)
            page.pending_edits_changed.connect(self._invalidate_handoff_approval)
            self.main_stack.addWidget(page)
        return self._setup_wizard_page

    def refresh_display_defaults(self, *, experiment_display_changed: bool) -> None:
        if self._setup_wizard_page is not None:
            if experiment_display_changed:
                self._setup_wizard_page.runtime_settings_editor.clear_refresh_verification()
            self._setup_wizard_page.refresh_display_defaults()

    @property
    def setup_dashboard_page(self) -> SetupWizardPage:
        return self.setup_wizard_page

    @property
    def conditions_page(self) -> QWidget:
        return self.setup_wizard_page.conditions_page

    @property
    def assets_page(self) -> QWidget:
        return self.setup_wizard_page.assets_page

    @property
    def run_page(self) -> QWidget:
        return self.setup_wizard_page.run_page

    @property
    def session_structure_page(self) -> QWidget:
        return self.setup_wizard_page.session_structure_page

    @property
    def fixation_cross_settings_page(self) -> QWidget:
        return self.setup_wizard_page.fixation_cross_settings_page

    @property
    def image_resizer_page(self) -> ImageResizerPage:
        if self._image_resizer_page is None:
            page = ImageResizerPage(on_return_home=self.show_home, parent=self)
            self._image_resizer_page = page
            self.main_stack.addWidget(page)
        return self._image_resizer_page

    @property
    def bundle_export_processing_page(self) -> BundleExportProcessingPage:
        if self._bundle_export_processing_page is None:
            page = BundleExportProcessingPage(parent=self)
            self._bundle_export_processing_page = page
            self.main_stack.addWidget(page)
        return self._bundle_export_processing_page

    @property
    def bundle_export_result_page(self) -> BundleExportResultPage:
        if self._bundle_export_result_page is None:
            page = BundleExportResultPage(parent=self)
            page.done_requested.connect(self._restore_after_bundle_export)
            page.copy_path_requested.connect(self._copy_bundle_export_path)
            page.open_folder_requested.connect(self._open_bundle_export_folder)
            self._bundle_export_result_page = page
            self.main_stack.addWidget(page)
        return self._bundle_export_result_page

    @property
    def bundle_import_processing_page(self) -> BundleImportProcessingPage:
        if self._bundle_import_processing_page is None:
            page = BundleImportProcessingPage(parent=self)
            close_button = QPushButton("Close", page)
            close_button.setObjectName("bundle_import_error_close")
            mark_secondary_action(close_button)
            close_button.hide()
            close_button.clicked.connect(
                lambda: self.finish_bundle_import_processing(restore_previous=True)
            )
            page.footer_layout.addWidget(close_button)
            self._bundle_import_error_close = close_button
            self._bundle_import_processing_page = page
            self.main_stack.addWidget(page)
        return self._bundle_import_processing_page

    def show_home(self) -> None:
        if self._project_update_reload_failed:
            return
        if not self.flush_pending_edits():
            return
        if self.document.setup_edit_authorization is not None:
            if self._has_unsaved_changes():
                answer = QMessageBox.question(
                    self, "Discard Setup Changes?",
                    "Discard these edits and return to the locked setup?",
                    QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                if answer != QMessageBox.StandardButton.Discard:
                    return
            if not self._setup_lock.discard_edits():
                return
        self.home_page.refresh()
        self._set_home_chrome_visible(True, status_visible=False)
        self._apply_compact_window_size()
        self._sync_home_chrome_offset()
        self.main_stack.setCurrentWidget(self.home_page)

    def show_setup_wizard(
        self,
        *,
        step_key: str | None = None,
        allow_step_jumps: bool = True,
        first_incomplete: bool = False,
    ) -> None:
        if self._project_update_reload_failed:
            return
        if self.document.setup_locked and self.document.setup_edit_authorization is None:
            if not self._setup_lock.authorize(keep_for_edit=True):
                return
        setup_wizard_page = self.setup_wizard_page
        setup_wizard_page.set_setup_lock_editing(self.document.setup_edit_authorization is not None)
        self._set_home_chrome_visible(True)
        self._apply_setup_window_size()
        self.main_stack.setCurrentWidget(setup_wizard_page)
        if first_incomplete:
            step_key = setup_wizard_page.first_incomplete_step_key()
        setup_wizard_page.open_wizard(step_key=step_key, allow_step_jumps=allow_step_jumps)

    def show_incomplete_setup_wizard(self) -> None:
        self.show_setup_wizard(first_incomplete=True)

    def show_image_resizer(self) -> None:
        if not self.flush_pending_edits():
            return
        self._set_home_chrome_visible(True)
        self._apply_utility_window_size()
        self.main_stack.setCurrentWidget(self.image_resizer_page)

    def show_image_equalizer(self) -> None:
        if not self.flush_pending_edits():
            return
        if self._image_equalizer_dialog is None:
            self._image_equalizer_dialog = ImageEqualizerDialog(self)
        self._image_equalizer_dialog.show()
        self._image_equalizer_dialog.raise_()
        self._image_equalizer_dialog.activateWindow()

    def show_stimulus_planning(self) -> None:
        from fpvs_studio.gui.stimulus_planning import StimulusPlanningDialog

        if self.is_launch_busy() or self._launch_after_session_seed_ready:
            return
        setup = self._setup_wizard_page
        if setup is not None and setup._condition_image_task_active():
            self.statusBar().showMessage("Wait for the current image operation to finish.", 4000)
            return
        dialog = StimulusPlanningDialog(
            self.document,
            timing_project=(
                setup.condition_timing_table.stimulus_planning_project
                if setup is not None else None
            ),
            preferred_condition_id=(
                setup.condition_setup_step.selected_condition_id() if setup is not None else None
            ),
            parent=self,
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def show_condition_figure(self) -> None:
        if self.is_launch_busy() or self._launch_after_session_seed_ready:
            self.statusBar().showMessage(
                "Finish the current launch before opening Condition Figure.", 4000,
            )
            return
        setup = self._setup_wizard_page
        if setup is not None and setup._condition_image_task_active():
            self.statusBar().showMessage(
                "Wait for the current image operation before opening Condition Figure.", 4000,
            )
            return
        if self._condition_figure_dialog is not None:
            self._condition_figure_dialog.raise_()
            self._condition_figure_dialog.activateWindow()
            return
        dialog = ConditionFigureDialog(self.document.project, self.document.project_root, self)
        self._condition_figure_dialog = dialog
        dialog.finished.connect(self._on_condition_figure_closed)
        dialog.open()

    @Slot(int)
    def _on_condition_figure_closed(self, _result: int) -> None:
        dialog = self._condition_figure_dialog
        self._condition_figure_dialog = None
        if dialog is not None:
            dialog.deleteLater()

    def show_trigger_tester(self) -> None:
        if self.is_launch_busy() or self._launch_after_session_seed_ready:
            self.statusBar().showMessage("Finish the current launch before testing triggers.", 4000)
            return
        if self._trigger_tester is not None:
            self._trigger_tester.raise_()
            self._trigger_tester.activateWindow()
            return
        dialog = TriggerTesterDialog(
            self.document.recording_configuration, self.document.project.settings.triggers, self,
        )
        self._trigger_tester = dialog
        dialog.finished.connect(self._on_trigger_tester_closed)
        dialog.open()

    @Slot(int)
    def _on_trigger_tester_closed(self, _result: int) -> None:
        dialog = self._trigger_tester
        self._trigger_tester = None
        if dialog is not None:
            dialog.deleteLater()

    def _show_initial_workflow_surface(self) -> None:
        self.show_home()

    def flush_pending_edits(self) -> bool:
        if self._setup_wizard_page is not None:
            return self._setup_wizard_page.flush_pending_edits()
        return True

    def _set_home_chrome_visible(
        self,
        visible: bool,
        *,
        status_visible: bool | None = None,
    ) -> None:
        self.menuBar().setVisible(visible)
        if self.statusBar() is not None:
            self.statusBar().setVisible(visible if status_visible is None else status_visible)

    def _sync_home_chrome_offset(self) -> None:
        menu_height = self.menuBar().height() or self.menuBar().sizeHint().height()
        self.home_page.set_top_chrome_offset(menu_height if self.menuBar().isVisible() else 0)

    def _sync_home_after_document_update(self) -> None:
        if self.main_stack.currentWidget() is self.home_page:
            self._sync_home_chrome_offset()

    def _apply_compact_window_size(self) -> None:
        was_below_compact_minimum = (
            self.width() < _COMPACT_HOME_MINIMUM_SIZE[0]
            or self.height() < _COMPACT_HOME_MINIMUM_SIZE[1]
        )
        self.setMinimumSize(*_COMPACT_HOME_MINIMUM_SIZE)
        if self._auto_workspace_sized and self._auto_workspace_return_size is not None:
            if (
                not self.isMaximized() and not self.isFullScreen()
                and self._window_still_at_auto_workspace_size()
            ):
                self.resize(*self._auto_workspace_return_size)
            self._clear_auto_workspace_size()
        elif was_below_compact_minimum:
            self.resize(*_COMPACT_HOME_DEFAULT_SIZE)
        self._fit_workspace_to_screen()

    def _fit_workspace_to_screen(self) -> None:
        """Keep the decorated window inside the current monitor's work area."""
        if not self.isVisible() or self.isMaximized() or self.isFullScreen() or self.isMinimized():
            return
        screen = self.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        frame = self.frameGeometry()
        if area.contains(frame):
            return

        chrome = frame.size() - self.size()
        size = self.size().boundedTo(area.size() - chrome).expandedTo(self.minimumSize())
        if size != self.size():
            self.resize(size)
            frame = self.frameGeometry()
        # Moving only the overflowing edges preserves custom positions and monitor offsets.
        x = max(area.left(), frame.left() - max(0, frame.right() - area.right()))
        y = max(area.top(), frame.top() - max(0, frame.bottom() - area.bottom()))
        if (x, y) != (frame.x(), frame.y()):
            self.move(x, y)

    def _apply_utility_window_size(self) -> None:
        self._apply_expanded_window_size(_UTILITY_MINIMUM_SIZE, _UTILITY_DEFAULT_SIZE)

    def _apply_setup_window_size(self) -> None:
        screen = self.screen()
        minimum, default = _COMPACT_SETUP_MINIMUM_SIZE, _COMPACT_SETUP_DEFAULT_SIZE
        compact = (self.width(), self.height()) == _COMPACT_HOME_DEFAULT_SIZE
        if screen is not None:
            # Keep navigation above the taskbar at higher desktop scaling.
            frame = max(44, self.frameGeometry().height() - self.height())
            available = max(640, screen.availableGeometry().height() - frame)
            minimum = minimum[0], min(available, minimum[1])
            default = default[0], min(available, default[1])
            compact = compact or self.height() > available
        self._apply_expanded_window_size(minimum, default, prefer_default=compact)
        self._fit_workspace_to_screen()

    def _apply_expanded_window_size(
        self,
        minimum_size: tuple[int, int],
        default_size: tuple[int, int],
        *,
        prefer_default: bool = False,
    ) -> None:
        needs_resize = (
            prefer_default or self.width() < minimum_size[0] or self.height() < minimum_size[1]
        )
        compact_return_size = (self.width(), self.height())
        self.setMinimumSize(*minimum_size)
        if needs_resize and not self.isMaximized() and not self.isFullScreen():
            self.resize(*default_size)
            self._auto_workspace_sized = True
            self._auto_workspace_return_size = compact_return_size
            self._auto_workspace_size = (self.width(), self.height())
        else:
            self._clear_auto_workspace_size()

    def _window_still_at_auto_workspace_size(self) -> bool:
        if self._auto_workspace_size is None:
            return True
        auto_width, auto_height = self._auto_workspace_size
        return (
            self.width() <= auto_width + _AUTO_WORKSPACE_SIZE_TOLERANCE
            and self.height() <= auto_height + _AUTO_WORKSPACE_SIZE_TOLERANCE
        )

    def _clear_auto_workspace_size(self) -> None:
        self._auto_workspace_sized = False
        self._auto_workspace_return_size = None
        self._auto_workspace_size = None

    def _apply_chrome_styles(self) -> None:
        apply_studio_theme(self)

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        # Qt resolves application palettes here without calling changeEvent().
        if event.type() == QEvent.Type.ApplicationPaletteChange:
            wizard = getattr(self, "_setup_wizard_page", None)
            if wizard is not None:
                wizard.setPalette(self.palette())
        return handled

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            if getattr(self, "_theme_refreshing", False):
                return
            self._theme_refreshing = True
            try:
                self._apply_chrome_styles()
            finally:
                self._theme_refreshing = False

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        # A restored size can exceed the desktop even after Windows limits it.
        # Defer the correction so it cannot recurse into this resize event.
        screen = self.screen()
        if self.isVisible() and screen is not None:
            frame = self.frameSize()
            if frame.boundedTo(screen.availableGeometry().size()) != frame:
                QTimer.singleShot(0, self._fit_workspace_to_screen)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        # The controller may have copied Welcome's geometry before native chrome existed.
        self._fit_workspace_to_screen()
        if self.main_stack.currentWidget() is self.home_page:
            self._sync_home_chrome_offset()
            QTimer.singleShot(0, self._sync_home_chrome_offset)
        QTimer.singleShot(0, self.start_deferred_open_tasks)

    def start_deferred_open_tasks(self) -> None:
        """Start non-critical project-open work after the Home surface has painted."""

        if self._deferred_open_tasks_started:
            return
        self._deferred_open_tasks_started = True
        self._start_deferred_session_seed_task()
        self._check_condition_recovery()

    def _check_condition_recovery(self) -> None:
        self._condition_recovery.check(automatic=True)

    def _start_deferred_session_seed_task(self) -> None:
        if self.document.uses_independent_randomization:
            self._session_seed_ready = True
            return
        if self._session_seed_ready or self._session_seed_task is not None:
            return
        self._session_seed_generation_signature = self.document.randomization_settings_signature()
        task = BackgroundTask(
            parent_widget=self,
            callback=self.document.generate_session_seed_for_app_launch,
        )
        self._session_seed_task = task
        task.succeeded.connect(self._on_deferred_session_seed_generated)
        task.failed.connect(self._on_deferred_session_seed_failed)
        task.finished.connect(self._on_deferred_session_seed_finished)
        task.start()

    @Slot(object)
    def _on_deferred_session_seed_generated(self, result: object) -> None:
        if type(result) is not int:
            LOGGER.warning(
                "Deferred session seed generation returned unexpected result type: %s",
                type(result).__name__,
            )
            return
        if self._session_seed_generation_signature is None:
            return
        accepted = self.document.apply_session_seed_for_app_launch(
            result, expected_signature=self._session_seed_generation_signature,
        )
        self._session_seed_ready = accepted or self.document.uses_independent_randomization

    @Slot(object)
    def _on_deferred_session_seed_failed(self, error: object) -> None:
        LOGGER.warning("Deferred session seed generation failed: %s", error)

    @Slot()
    def _on_deferred_session_seed_finished(self) -> None:
        self._session_seed_task = None
        self._session_seed_generation_signature = None
        if self._launch_after_session_seed_ready:
            self._launch_after_session_seed_ready = False
            QTimer.singleShot(0, self._resume_deferred_launch)

    def _resume_deferred_launch(self) -> None:
        # A project can close or be handed off before this queued callback runs.
        if self.isVisible() and not update_lifecycle().is_shutting_down:
            self.launch_session()

    def _create_actions(self) -> None:
        def action(text: str, callback: Callable[[], object], name: str = "") -> QAction:
            item = QAction(text, self)
            if name:
                item.setObjectName(name)
            item.triggered.connect(callback)
            return item

        self.new_project_action = action("Create New Project", self._request_new_project)
        self.open_project_action = action("Open Project...", self._request_open_project)
        self.manage_projects_action = action(
            "Manage Projects...", self._request_manage_projects, "manage_projects_action",
        )
        self.import_project_config_action = action(
            "Project Config...", self._request_import_project_config,
            "import_project_config_action",
        )
        self.import_project_bundle_action = action(
            "Project Bundle...", self._request_import_project_bundle,
            "import_project_bundle_action",
        )
        self.export_project_config_action = action(
            "FPVS Toolbox Config...", self.export_project_config, "export_project_config_action",
        )
        self.export_project_bundle_action = action(
            "Project Bundle...", self.export_project_bundle, "export_project_bundle_action",
        )
        self.export_completed_project_config_action = action(
            "Completed Project Config...", self.export_completed_project_config,
            "export_completed_project_config_action",
        )
        self.collection_action = action("Data Collection Complete", self.change_study_collection)
        self.linked_collection_action = action("Linked OpenFPVS Study…", self.show_linked_study)
        self.export_study_action = action("Completed Study for Toolbox…", self.export_study)
        self._study_export_task: ProgressTask | None = None
        self.export_group_summary_action = action(
            "Group Summary...", self.export_group_summary, "export_group_summary_action",
        )
        self.save_project_action = QAction("Save", self)
        self.save_project_action.setShortcut(QKeySequence.StandardKey.Save)
        self.save_project_action.triggered.connect(self.save_project)
        self.settings_action = action("Settings...", self._request_settings, "settings_action")
        self.library_action = action(
            "Experiment Library...", self._request_library, "experiment_library_action",
        )
        self.project_update_action = QAction("Update Project Version...", self)
        self.project_update_action.setObjectName("update_project_version_action")
        self.project_update_action.setEnabled(self._on_request_project_update is not None)
        self.project_update_action.triggered.connect(self._request_project_update)
        self.data_sharing_action = QAction("Data Sharing & Comparison...", self)
        self.data_sharing_action.setObjectName("data_sharing_action")
        self.data_sharing_action.setEnabled(self._on_request_data_sharing is not None)
        self.data_sharing_action.triggered.connect(self._request_data_sharing)
        self.interrupted_sessions_action = action(
            "Interrupted Sessions…", lambda: self._condition_recovery.check(),
            "interrupted_sessions_action",
        )
        self.publish_library_action: QAction | None = None
        self.submit_library_action = action(
            "Upload Project for Review...", self._request_library_submission,
            "request_library_publication_action",
        )
        if self._on_request_library_publish is not None:
            self.publish_library_action = action(
                "Publish to Experiment Library...", self._request_library_publish,
                "publish_experiment_library_action",
            )
        self.check_updates_action = action(
            "Check for Updates", self.show_update_dialog, "check_updates_action",
        )
        self.report_bug_action = action(
            "Report a Bug...", self.show_bug_report, "report_bug_action",
        )
        self.request_feature_action = action(
            "Request a Feature...", self._show_feature_request, "request_feature_action",
        )
        self.tutorials_action = action("Tutorials", self.open_tutorials, "tutorials_action")
        self.credits_action = action("Credits", self.show_credits_dialog, "credits_action")
        self.about_action = action("About", self.show_about_dialog, "about_action")
        self.launch_action = QAction("Launch Experiment", self)
        self.launch_action.setToolTip(
            "Enter participant details first.\n"
            "Studio then checks the fullscreen display and timing."
        )
        self.launch_action.setStatusTip(
            "Launch Experiment with fullscreen display verification and timing checks. "
            "Participant details are collected before launch checks run."
        )
        self.launch_action.triggered.connect(self.launch_session)
        self.document.companion.changed.connect(self._refresh_launch_action)
        self._refresh_launch_action()
        self.image_resizer_action = action(
            "Image Resizer", self.show_image_resizer, "image_resizer_action",
        )
        self.image_equalizer_action = action(
            "Image Equalizer", self.show_image_equalizer, "image_equalizer_action",
        )
        self.trigger_tester_action = action(
            "Trigger Tester", self.show_trigger_tester, "trigger_tester_action",
        )
        self.recording_companion_action = QAction("Recording Companion (experimental)", self)
        self._refresh_companion_action()
        self.document.project_changed.connect(self._refresh_companion_action)
        if self._on_request_recording_companion is not None:
            self.recording_companion_action.triggered.connect(self._on_request_recording_companion)
        self.stimulus_planning_action = action(
            "Stimulus Planning", self.show_stimulus_planning, "stimulus_planning_action",
        )
        self.condition_figure_action = action(
            "Condition Figure", self.show_condition_figure, "condition_figure_action",
        )
        accuracy_label = (
            "T1 and T2 Accuracy..."
            if self.document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
            else "Fixation Task Accuracy..."
        )
        self.fixation_cross_data_action = action(
            accuracy_label, self.show_task_accuracy, "fixation_cross_data_action",
        )
        self.participant_results_action = QAction("Open Participant Results Workbook", self)
        self.participant_results_action.setObjectName("participant_results_action")
        self.participant_results_action.setToolTip(
            "Open demographics, fixation scores, response times and task answers in Excel."
        )
        self.participant_results_action.triggered.connect(self.open_participant_results)
        self.display_timing_action = action(
            "Display Timing…", self.show_display_timing, "display_timing_action",
        )
        self.display_timing_action.setVisible(sys.platform == "win32")
        self.photodiode_test_action = action(
            "Photodiode Test", self.show_photodiode_test, "photodiode_test_action",
        )
        self.photodiode_test_action.setToolTip(
            "Check a detector, review bench playback or analyze saved timing."
        )
        self.image_order_action = QAction("Open Image Order Workbook", self)
        self.image_order_action.setObjectName("image_order_action")
        self.image_order_action.triggered.connect(self.show_image_order)
        self.home_action = action("Home", self._return_home_from_palette)
        self.setup_action = action("Complete Setup", self._open_setup_from_palette)
        self.find_action_action = QAction("Find Action...", self)
        self.find_action_action.setObjectName("find_action_action")
        self.find_action_action.setShortcut(QKeySequence.StandardKey.Find)
        self.find_action_action.triggered.connect(self.show_action_palette)
        self.addAction(self.find_action_action)

    def _action_palette_entries(self) -> tuple[ActionEntry, ...]:
        """Describe existing commands; dispatch still belongs to their QAction handlers."""

        return (
            ActionEntry(self.home_action, "Navigate", "return overview launch"),
            ActionEntry(self.setup_action, "Navigate", "wizard conditions design timing fixation"),
            ActionEntry(self.save_project_action, "File", "save project changes"),
            ActionEntry(self.settings_action, "File", "preferences recording test pilot root"),
            ActionEntry(self.new_project_action, "Home", "create new experiment"),
            ActionEntry(self.open_project_action, "Home", "open existing experiment"),
            ActionEntry(self.collection_action, "File / Project", "complete reopen collection"),
            ActionEntry(
                self.linked_collection_action, "File / Project",
                "collection status roster OpenFPVS",
            ),
            ActionEntry(self.export_study_action, "File / Export", "whole study toolbox handoff"),
            ActionEntry(self.manage_projects_action, "File", "rename projects"),
            ActionEntry(self.import_project_bundle_action, "File / Import", "import fpvsbundle"),
            ActionEntry(self.import_project_config_action, "File / Import", "import fpvsconfig"),
            ActionEntry(self.export_project_bundle_action, "File / Export", "export fpvsbundle"),
            ActionEntry(self.export_project_config_action, "File / Export", "export toolbox"),
            ActionEntry(
                self.export_completed_project_config_action, "File / Export", "export config",
            ),
            ActionEntry(self.export_group_summary_action, "File / Export", "export excel results"),
            ActionEntry(
                self.fixation_cross_data_action, "View", "results accuracy responses t1 t2",
            ),
            ActionEntry(
                self.participant_results_action, "View",
                "results excel demographics fixation accuracy reaction time before after answers",
            ),
            ActionEntry(self.data_sharing_action, "View", "reporting comparison consent"),
            ActionEntry(
                self.interrupted_sessions_action, "View", "crash recovery condition rerun",
            ),
            ActionEntry(self.library_action, "View", "download experiments catalog"),
            ActionEntry(self.project_update_action, "File / Project", "library project version"),
            ActionEntry(self.image_resizer_action, "Tools", "resize images stimuli png"),
            ActionEntry(self.image_equalizer_action, "Tools", "grayscale brightness rms contrast"),
            ActionEntry(self.recording_companion_action, "Tools", "pair EEG PC USB installer"),
            ActionEntry(
                self.trigger_tester_action, "Tools",
                "recording eeg brainvision biosemi egi din ant eego mylab ttl",
            ),
            ActionEntry(self.condition_figure_action, "Tools", "fpvs sequence image 600 dpi png"),
            ActionEntry(self.stimulus_planning_action, "Tools", "repeat calculator base oddball"),
            ActionEntry(
                self.photodiode_test_action, "Diagnostics",
                "timing validation light detector optical marker analyze BDF CSV bench",
            ),
            ActionEntry(
                self.image_order_action, "Diagnostics", "image_order.xlsx excel sequence runs",
            ),
            ActionEntry(self.check_updates_action, "Help", "software version update"),
            ActionEntry(self.tutorials_action, "Help", "help tutorials getting started"),
            ActionEntry(self.report_bug_action, "Help", "help bug support issue"),
            ActionEntry(self.request_feature_action, "Help", "help suggestion feedback"),
            ActionEntry(self.credits_action, "Help", "developer author acknowledgement"),
            ActionEntry(self.about_action, "Help", "version information EEG trigger codes markers"),
        )

    def _action_palette_available(self) -> bool:
        """Inspect active work without constructing the lazy Setup or utility pages."""

        setup = self._setup_wizard_page
        busy = (
            self.is_launch_busy()
            or self._launch_after_session_seed_ready
            or self._active_bundle_export_task is not None
            or self._bundle_import_processing_active
            or self.main_stack.currentWidget() is self._bundle_export_result_page
            or (setup is not None and setup._condition_image_task_active())
            or (self._image_resizer_page is not None
                and self._image_resizer_page._active_task is not None)
            or (self._image_equalizer_dialog is not None
                and self._image_equalizer_dialog._active_task is not None)
        )
        if busy:
            self.statusBar().show()
            self.statusBar().showMessage(
                "Finish the current operation before using Find Action.", 4000,
            )
        return not busy

    def show_action_palette(self) -> None:
        if not self._action_palette_available():
            return
        self.setup_action.setText(self.home_page.edit_setup_button.text())
        if self._action_palette is None:
            self._action_palette = ActionPaletteDialog(
                self._action_palette_entries(), self, can_dispatch=self._action_palette_available,
            )
        self._action_palette.open()

    def _open_setup_from_palette(self) -> None:
        if self.main_stack.currentWidget() is not self._setup_wizard_page:
            # Reuse Home's ready/incomplete decision and earliest-incomplete-step gate.
            self.home_page.edit_setup_button.click()

    def _return_home_from_palette(self) -> None:
        setup = self._setup_wizard_page
        if setup is not None and self.main_stack.currentWidget() is setup:
            setup._return_home()
        else:
            self.show_home()

    def _create_menu_and_toolbar(self) -> None:
        self.file_menu = self.menuBar().addMenu("File")
        self.view_menu = self.menuBar().addMenu("View")
        self.tools_menu = self.menuBar().addMenu("Tools")
        self.diagnostics_menu = self.menuBar().addMenu("Diagnostics")
        self.help_menu = self.menuBar().addMenu("Help")
        self.menuBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.file_menu.addAction(self.manage_projects_action)
        self.file_menu.addAction(self.save_project_action)
        self.file_menu.addSeparator()
        self.project_menu = self.file_menu.addMenu("Project")
        self.project_menu.aboutToShow.connect(self._refresh_linked_study_action)
        self.project_menu.addAction(self.collection_action)
        self.project_menu.addAction(self.linked_collection_action)
        self.project_menu.addSeparator()
        self.project_menu.addAction(self.project_update_action)
        self.project_menu.addAction(
            "Experiment version history…", self.show_experiment_version_history
        )
        self.save_state_label = StatusBadgeLabel(parent=self.menuBar())
        self.save_state_label.setObjectName("project_save_state")
        self.save_state_label.setWordWrap(False)
        self.save_state_label.setAccessibleName("Project save status")
        self.menuBar().setCornerWidget(self.save_state_label)
        self.import_menu = QMenu("Import", self.file_menu)
        self.import_menu.setObjectName("file_import_menu")
        self.import_menu.addAction(self.import_project_bundle_action)
        self.import_menu.addAction(self.import_project_config_action)
        self.file_menu.addMenu(self.import_menu)
        self.export_menu = QMenu("Export", self.file_menu)
        self.export_menu.setObjectName("file_export_menu")
        self.export_menu.addAction(self.export_project_bundle_action)
        export_locked = self.export_menu.addAction(
            "Locked Project Bundle…", lambda: self.export_project_bundle(locked=True),
        )
        def refresh_bundle_actions() -> None:
            locked = self.document.setup_locked
            export_locked.setVisible(locked)
            self.export_project_bundle_action.setText(
                "Editable Project Bundle…" if locked else "Project Bundle..."
            )

        self.export_menu.aboutToShow.connect(refresh_bundle_actions)
        self.export_menu.addAction(self.export_project_config_action)
        self.export_menu.addAction(self.export_completed_project_config_action)
        self.export_menu.addAction(self.export_study_action)
        self.export_menu.addAction(self.export_group_summary_action)
        self.export_menu.addAction(self.submit_library_action)
        if self.publish_library_action is not None:
            self.export_menu.addAction(self.publish_library_action)
        self.file_menu.addMenu(self.export_menu)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.find_action_action)
        self.file_menu.addAction(self.settings_action)
        self.help_menu.addAction(self.tutorials_action)
        self.help_menu.addAction(self.report_bug_action)
        self.help_menu.addAction(self.request_feature_action)
        self.help_menu.addSeparator()
        self.check_updates_action.setEnabled(not IS_PREVIEW)
        self.help_menu.addAction(self.check_updates_action)
        self.help_menu.addAction(self.credits_action)
        self.help_menu.addAction(self.about_action)
        self.view_menu.addAction(self.library_action)
        self.view_menu.addAction(self.participant_results_action)
        self.view_menu.addAction(self.fixation_cross_data_action)
        self.view_menu.addAction(self.data_sharing_action)
        self.view_menu.addAction(self.interrupted_sessions_action)
        self.tools_menu.addAction(self.image_resizer_action)
        self.tools_menu.addAction(self.image_equalizer_action)
        self.tools_menu.addAction(self.trigger_tester_action)
        self.tools_menu.addAction(self.recording_companion_action)
        self.tools_menu.addAction(self.condition_figure_action)
        self.tools_menu.addAction(self.stimulus_planning_action)
        self.diagnostics_menu.addAction(self.display_timing_action)
        self.diagnostics_menu.addAction(self.photodiode_test_action)
        self.diagnostics_menu.addAction(self.image_order_action)

        # Native menus collapse neighboring separators around hidden actions.
        for menu in (
            self.import_menu, self.export_menu, self.view_menu, self.tools_menu,
        ):
            for action in menu.actions()[1:]:
                menu.insertSeparator(action)

    def show_task_accuracy(self) -> None:
        if self.document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK:
            self.show_attentional_blink_data()
        else:
            self.show_fixation_cross_data()

    def show_display_timing(self) -> None:
        if (
            sys.platform != "win32" or self.is_launch_busy()
            or self._launch_after_session_seed_ready or self._trigger_tester is not None
            or self.property("experimentDisplaySelectionPending")
            or self.property("windowsRefreshRecommendationPending")
        ):
            return
        if self._display_timing is not None:
            self._display_timing.raise_()
            self._display_timing.activateWindow()
            return
        dialog = DisplayTimingDialog(self)
        self._display_timing = dialog
        dialog.finished.connect(self._on_display_timing_closed)
        dialog.open()

    @Slot(int)
    def _on_display_timing_closed(self, _result: int) -> None:
        dialog, self._display_timing = self._display_timing, None
        if dialog is not None:
            dialog.deleteLater()

    def show_photodiode_test(self, *, show_results: bool = False) -> None:
        from fpvs_studio.gui.timing_dialog import PhotodiodeTestDialog

        if self._timing_dialog is not None:
            self._timing_dialog.raise_()
            self._timing_dialog.activateWindow()
            return
        if (
            self.is_launch_busy() or self._launch_after_session_seed_ready
            or self._trigger_tester is not None or self._display_timing is not None
            or self._bundle_import_processing_active or self._project_update_reload_failed
            or self.property("experimentDisplaySelectionPending")
            or self.property("windowsRefreshRecommendationPending")
        ):
            return
        project = self.document.project
        blocker = ""
        if project.experiment_category != ExperimentCategory.FPVS_ODDBALL or any(
            condition.special_condition is not None for condition in project.conditions
        ):
            blocker = (
                "Open an ordinary FPVS image project to test your own sequence. "
                "The standard tests are available here."
            )
        elif self._has_unsaved_changes():
            blocker = "Save your project and reopen Photodiode Test to run the saved sequence."
        if not hasattr(self, "_bench_session"):
            self._bench_session = BenchSession()
        folder, state = self._last_bench_result or (None, None)
        if show_results:
            self._bench_session.result_folder = folder
        dialog = PhotodiodeTestDialog(
            self, self._review_timing_validation, last_folder=folder, last_state=state,
            bench_blocker=blocker, show_results=show_results, session=self._bench_session,
            document=self.document,
            recording_label=(
                "" if self.document.local_testing_enabled or sys.platform != "win32"
                else self.document.recording_setup_summary()
            ),
        )
        self._timing_dialog = dialog
        self._refresh_launch_action()
        dialog.finished.connect(self._timing_closed)
        dialog.open()

    @Slot(int)
    def _timing_closed(self, _result: int) -> None:
        dialog, self._timing_dialog = self._timing_dialog, None
        if dialog is not None:
            dialog.deleteLater()
        self._refresh_launch_action()

    def _review_timing_validation(
        self, marker: OpticalSettings, notes: dict[str, str], device_name: str,
        software_only: bool = True, *, standard_cycles: int | None = None,
        standard_hz: float | None = None,
    ) -> None:
        review_timing_validation(
            self, marker, notes, device_name, software_only,
            standard_cycles=standard_cycles, standard_hz=standard_hz,
        )

    @Slot(object)
    def _bench_saved(self, result: tuple[Path, str]) -> None:
        self._pending_bench_result = result

    @Slot()
    def _bench_finished(self) -> None:
        result, self._pending_bench_result = self._pending_bench_result, None
        self._active_launch_task = None
        self._refresh_launch_action()
        self._notify_session_completed()
        if result is not None:
            self._last_bench_result = result
            if (
                self.isVisible() and not self._closing_for_handoff
                and not update_lifecycle().is_shutting_down
            ):
                self.show_photodiode_test(show_results=True)

    def show_image_order(self) -> None:
        """Open one project report, consolidating earlier visit files in a worker."""
        if self.is_launch_busy() or self._launch_after_session_seed_ready:
            self.statusBar().showMessage("Finish the launch before opening Image Order.", 4000)
            return
        if self._image_order_task is not None:
            return
        root = self.document.project_root
        task = BackgroundTask(parent_widget=self, callback=lambda: project_image_order(root))
        self._image_order_task = task
        self.image_order_action.setEnabled(False)
        task.succeeded.connect(self._on_image_order_ready)
        task.failed.connect(self._on_image_order_failed)
        task.finished.connect(self._on_image_order_finished)
        task.start()

    @Slot(object)
    def _on_image_order_ready(self, path: object) -> None:
        if not self.isVisible() or update_lifecycle().is_shutting_down:
            return
        if path is None:
            self._show_participant_results_notice(
                "Image Order",
                "No image orders recorded yet. Run an FPVS image session in Test Mode "
                "or with a participant. Studio saves the comparison automatically.",
            )
            return
        if path != logs_dir(self.document.project_root) / IMAGE_ORDER_FILENAME:
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self._show_participant_results_notice(
                "Image Order", f"Open this file with a spreadsheet app.\n\n{path}",
                warning=True,
            )

    @Slot(object)
    def _on_image_order_failed(self, error: object) -> None:
        if not self.isVisible() or update_lifecycle().is_shutting_down:
            return
        LOGGER.warning("Image order report unavailable (%s)", type(error).__name__)
        self._show_participant_results_notice(
            "Image Order",
            "Could not read the image order report. Close the workbook, check access to the "
            "project folder and try again.",
            warning=True, details=str(error),
        )

    @Slot()
    def _on_image_order_finished(self) -> None:
        self._image_order_task = None
        self.image_order_action.setEnabled(
            self._active_bundle_export_task is None and not self._bundle_import_processing_active
        )

    def open_participant_results(self) -> None:
        """Check the project workbook away from the GUI thread, then open it."""

        if self._participant_results_task is not None:
            return
        root = self.document.project_root
        task = BackgroundTask(
            parent_widget=self,
            callback=lambda: ensure_participant_summary(root),
        )
        self._participant_results_task = task
        self.participant_results_action.setEnabled(False)
        task.succeeded.connect(self._on_participant_results_ready)
        task.failed.connect(self._on_participant_results_failed)
        task.finished.connect(self._on_participant_results_finished)
        task.start()

    @Slot(object)
    def _on_participant_results_ready(self, result: object) -> None:
        if not self.isVisible() or update_lifecycle().is_shutting_down:
            return
        if not isinstance(result, Path):
            self._on_participant_results_failed(
                ValueError("The results workbook was not returned.")
            )
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(result))):
            self._show_participant_results_notice(
                "Open Participant Results Workbook",
                "Choose an application for Excel workbooks, or open this file manually:\n\n"
                f"{result}",
                warning=True,
            )

    @Slot(object)
    def _on_participant_results_failed(self, error: object) -> None:
        if not self.isVisible() or update_lifecycle().is_shutting_down:
            return
        LOGGER.warning("Participant results could not be opened: %s", error)
        message = describe_error("Open Participant Results Workbook", error)
        if isinstance(error, PermissionError):
            message = (
                "Close participant_summary.xlsx in Excel, then choose "
                "View > Open Participant Results Workbook again."
            )
        self._show_participant_results_notice(
            "Participant Results", message, warning=True, details=str(error),
        )

    @Slot()
    def _on_participant_results_finished(self) -> None:
        self._participant_results_task = None
        self.participant_results_action.setEnabled(
            self._active_bundle_export_task is None and not self._bundle_import_processing_active
        )

    def _show_participant_results_notice(
        self, title: str, text: str, *, warning: bool = False, details: str = "",
    ) -> None:
        if self._participant_results_notice is not None:
            self._participant_results_notice.close()
        notice = QMessageBox(self)
        notice.setObjectName("participant_results_notice")
        notice.setWindowTitle(title)
        notice.setTextFormat(Qt.TextFormat.PlainText)
        notice.setIcon(QMessageBox.Icon.Warning if warning else QMessageBox.Icon.Information)
        notice.setText(text)
        if details:
            notice.setDetailedText(details)
        notice.setStandardButtons(QMessageBox.StandardButton.Close)
        notice.setWindowModality(Qt.WindowModality.NonModal)
        self._participant_results_notice = notice
        notice.show()

    def show_attentional_blink_data(self) -> None:
        dialog = self._attentional_blink_data_dialog
        if dialog is None:
            dialog = AttentionalBlinkDataDialog(
                project_root=self.document.project_root, parent=self,
            )
            self._attentional_blink_data_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        dialog.start_loading()

    def show_fixation_cross_data(self) -> None:
        dialog = self._fixation_cross_data_dialog
        if dialog is None:
            dialog = FixationCrossDataDialog(
                project_root=self.document.project_root,
                parent=self,
            )
            self._fixation_cross_data_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        dialog.start_loading()

    def _allow_project_handoff_during_fixation_load(self) -> bool:
        ab_dialog = self._attentional_blink_data_dialog
        if ab_dialog is not None and ab_dialog.is_busy:
            QMessageBox.information(
                self, "T1 and T2 Accuracy",
                "Wait for the accuracy data load or Excel export to finish before "
                "closing or changing projects.",
            )
            ab_dialog.show()
            ab_dialog.raise_()
            ab_dialog.activateWindow()
            return False
        dialog = self._fixation_cross_data_dialog
        if dialog is None or not dialog.is_busy:
            return True
        if dialog.is_exporting:
            title = "Fixation Accuracy Export"
            message = (
                "FPVS Studio is still exporting fixation task accuracy. Please wait "
                "for the workbook to finish before closing or opening another project."
            )
        else:
            title = "Fixation Accuracy Loading"
            message = (
                "FPVS Studio is still loading fixation task accuracy. Please wait for "
                "the view to finish before closing or opening another project."
            )
        QMessageBox.information(
            self,
            title,
            message,
        )
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return False

    def show_update_dialog(self) -> None:
        if IS_PREVIEW:
            return
        if self.update_blocked_by_session():
            return
        dialog = UpdateDialog(parent=self, on_before_install=self.maybe_save_changes)
        dialog.exec()

    def _show_feature_request(self) -> None:
        from fpvs_studio.gui.bug_report_controller import show_feature_request

        show_feature_request()

    def show_bug_report(self) -> None:
        from fpvs_studio.gui.bug_report_controller import show_bug_report

        show_bug_report()

    def open_tutorials(self) -> None:
        QDesktopServices.openUrl(QUrl(_TUTORIALS_URL))

    def show_credits_dialog(self) -> None:
        dialog = CreditsDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def show_about_dialog(self) -> None:
        dialog = AboutDialog(self.document.project, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def show_experiment_version_history(self) -> None:
        self._study_versions.show_history()

    def save_project(self, *, completed_setup: bool = False) -> bool:
        if self._project_update_reload_failed or self._bundle_import_processing_active:
            return False
        if self._setup_wizard_page is not None:
            blocker = self._setup_wizard_page.pending_name_blocker()
            if blocker:
                self._set_save_feedback("error", "Save blocked", blocker)
                return False
        # Ctrl+S does not move focus like clicking Save. Commit editingFinished
        # fields first so the name currently being typed is included in the save.
        focused = self.focusWidget()
        if isinstance(focused, QLineEdit):
            focused.clearFocus()
            focused.setFocus()
        if not self.flush_pending_edits():
            self._set_save_feedback("error", "Save blocked",
                "Finish or correct the highlighted setup fields, then save.",
            )
            return False
        locking = self.document.setup_edit_authorization is not None
        try:
            if completed_setup or locking:
                self.document.save(completed_setup=True)
            else:
                self.document.save()
        except Exception as error:
            from fpvs_studio.gui.study_versions import ProtocolReviewCancelled
            if isinstance(error, ProtocolReviewCancelled):
                return False
            self._set_save_feedback(
                "error", "Save failed",
                "Your edits are still open. " + describe_error("Save Error", error),
            )
            _show_error_dialog(self, "Save Error", error)
            return False
        if locking:
            self.document.setup_edit_authorization = None
            self.show_home()
        return True

    def _refresh_companion_action(self) -> None:
        self.recording_companion_action.setEnabled(
            self.document.companion_family is not None and not self.is_launch_busy()
            and not self._bundle_import_processing_active and not self._project_update_reload_failed
            and self._on_request_recording_companion is not None
        )

    def _refresh_launch_action(self) -> None:
        self.launch_action.setEnabled(
            not self._bundle_import_processing_active and not self._project_update_reload_failed
            and not self.is_launch_busy() and not self.document.companion_blocker()
        )

    def launch_session(self) -> None:
        if self._project_update_reload_failed or self._bundle_import_processing_active:
            return
        if (
            self.is_launch_busy() or self._trigger_tester is not None
            or self._display_timing is not None
        ):
            return
        blocker = self.document.companion_blocker()
        if blocker:
            QMessageBox.warning(self, "Recording not verified", blocker)
            return
        try:
            self.document.check_setup_lock_for_launch()
            self.document.check_collection_open()
            if not configure_brainproducts_for_launch(self, self.document):
                return
            self.document.validate_recording_launch()
        except Exception as error:
            _show_error_dialog(self, "Launch Blocked", error)
            return
        if not self._ensure_session_seed_ready_for_launch():
            return
        if not self.flush_pending_edits():
            return
        choose_experiment_display(self, self._check_launch_display_refresh)

    def _check_launch_display_refresh(self, display_device_name: str | None) -> None:
        check_windows_refresh(
            self, lambda: self._launch_after_refresh_check(display_device_name),
            display_device_name=display_device_name,
        )

    def _launch_after_refresh_check(self, display_device_name: str | None = None) -> None:
        if self._project_update_reload_failed or self._bundle_import_processing_active:
            return
        if (
            self.is_launch_busy() or self._trigger_tester is not None
            or self._display_timing is not None
        ):
            return
        try:
            refresh_hz = self._home_launch_refresh_hz()
            local_display = None
            if sys.platform == "darwin":
                from fpvs_studio.gui.local_test_display_dialog import confirm_local_test_display

                local_display = confirm_local_test_display(
                    self.document, self, **selected_display_options(display_device_name),
                )
                if local_display is None:
                    return
                assert local_display.preferred_refresh_hz is not None
                refresh_hz = float(local_display.preferred_refresh_hz)
            if local_display is None:
                validation = self.document.validation_report(refresh_hz=refresh_hz)
                if not validation.is_valid:
                    raise DocumentError(format_validation_report(validation))
        except Exception as error:
            _show_error_dialog(self, "Launch Blocked", error)
            return

        participant_details = self._collect_launch_participant_details()
        if participant_details is None:
            return
        if self.document.experiment_test_mode_enabled:
            self._launch_participant_session(
                participant_details, refresh_hz, None,
                **({} if local_display is None else {"local_display": local_display}),
                **selected_display_options(display_device_name),
            )
            return
        participant_number = participant_details.participant_number
        check = ParticipantSessionCheckTask(
            parent_widget=self,
            participant_number=participant_number,
            allow_repeated_sessions=self.document.project.settings.allow_repeated_participant_sessions,
            callback=lambda: self.document.next_participant_session_number(participant_number),
            task_factory=ProgressTask,
        )
        self._active_participant_session_check = check
        self.launch_action.setEnabled(False)
        check.failed.connect(
            lambda error: _show_error_dialog(self, "Launch Blocked", _coerce_exception(error))
        )
        check.finished.connect(self._on_participant_session_check_finished)
        check.confirmed.connect(
            lambda number: self._launch_participant_session(
                participant_details, refresh_hz, number,
                **({} if local_display is None else {"local_display": local_display}),
                **selected_display_options(display_device_name),
            )
        )
        check.start()

    def _on_participant_session_check_finished(self) -> None:
        self._active_participant_session_check = None
        self._refresh_launch_action()

    def _launch_participant_session(
        self, participant_details: ParticipantLaunchDetails, refresh_hz: float,
        participant_session_number: int | None,
        *, local_display: DisplaySettings | None = None,
        display_device_name: str | None = None,
    ) -> None:
        try:
            prepared = prepare_participant_launch(
                self.document, participant_details, refresh_hz, participant_session_number,
                local_display=local_display, display_device_name=display_device_name,
                owner_alive=lambda: isValid(self),
            )
            plan = prepared.session_plan
            visit = check_gamepads(self, bool(plan and gamepad_run_indices(plan)))
            if visit is None or not isValid(self):
                return
        except Exception as error:
            if isValid(self):
                _show_error_dialog(self, "Launch Blocked", error)
            return
        if (
            self.document.require_biosemi_recording_confirmation
            and not self._confirm_biosemi_recording_started()
        ):
            return
        if not confirm_brainvision_recording(
            self, prepared.recording_backend,
            amplifier=self.document.recording_configuration.get("brainproducts_amplifier"),
        ):
            return

        self._active_launch_participant_number = participant_details.participant_number
        task = ProgressTask(
            parent_widget=self,
            label="Launching experiment: Please wait",
            callback=checked_launch(prepared.launch, visit),
            window_title="FPVS Studio",
            persistent_thread=True,
            image_progress=self.document.image_preparation_progress,
        )
        self._active_launch_task = task
        self.launch_action.setEnabled(False)
        task.succeeded.connect(self._on_home_launch_succeeded)
        task.failed.connect(self._on_home_launch_failed)
        task.finished.connect(self._on_home_launch_finished)
        self._notify_session_started(task.start)

    def _home_launch_refresh_hz(self) -> float:
        preferred_refresh = self.document.project.settings.display.preferred_refresh_hz
        return float(preferred_refresh if preferred_refresh is not None else 60.0)

    def _launch_recovered_condition(
        self, record: InterruptedCondition, *, resume: bool = False,
    ) -> None:
        """Choose the recording display for a rerun or linked continuation."""
        if (
            not self.isVisible() or self.is_launch_busy()
            or self._bundle_import_processing_active or self._project_update_reload_failed
            or self._trigger_tester is not None or self._display_timing is not None
        ):
            return
        if resume:
            if not record.can_continue or record.resume_index is None:
                return
            if QMessageBox.question(
                self, "Continue Session",
                f"Start a new recording for participant {record.participant_number} linked to "
                f"session {record.participant_session_number}?\n\n"
                f"{record.total_runs - record.resume_index} conditions remain. An unfinished "
                "condition repeats from the beginning, including any completed tasks and "
                "stimulus playback. Keep the previous recording and start a separate file.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            ) != QMessageBox.StandardButton.Yes:
                return

        def proceed(name: str | None) -> None:
            if resume:
                self._launch_recovered_condition_on_display(record, name, resume=True)
            else:
                self._launch_recovered_condition_on_display(record, name)

        choose_experiment_display(
            self, lambda name: check_windows_refresh(
                self, lambda: proceed(name),
                display_device_name=name,
            ),
        )

    def _launch_recovered_condition_on_display(
        self, record: InterruptedCondition, display_device_name: str | None,
        *, resume: bool = False,
    ) -> None:
        if (
            not self.isVisible() or self.is_launch_busy()
            or self._bundle_import_processing_active or self._project_update_reload_failed
            or self._trigger_tester is not None or self._display_timing is not None
        ):
            return
        try:
            if resume:
                if not record.can_continue:
                    raise DocumentError("Reopen Interrupted Sessions to check the remaining order.")
                if blocker := self.document.companion_blocker():
                    raise DocumentError(blocker)
            if self.document.local_testing_enabled:
                raise DocumentError(
                    "Turn off Experiment Test Mode and Pilot Study Mode before re-running "
                    "an interrupted participant condition."
                )
            if not self.document.project.settings.allow_repeated_participant_sessions:
                if resume:
                    raise DocumentError(
                        "A linked visit requires Allow repeat visits in the "
                        "original protocol. Editing the protocol invalidates frozen recovery."
                    )
                raise DocumentError(
                    "Enable Allow repeat visits in Setup > Session to save "
                    "the re-run as a new visit. The interrupted visit will be preserved."
                )
            self.document.check_collection_open()
            if not configure_brainproducts_for_launch(self, self.document):
                return
            backend = self.document.validate_recording_launch()
        except Exception as error:
            _show_error_dialog(self, "Re-run Blocked", error)
            return
        if not self.flush_pending_edits():
            return
        if not record.can_rerun:
            if QMessageBox.question(
                self, "Re-run with Current Setup",
                f"The original schedule or protocol for {record.condition_name} is unavailable.\n\n"
                "Create a replacement presentation using the current project settings and "
                "seed policy? This will not reproduce the unavailable original schedule. "
                "Review Setup first if settings have changed. "
                "The original visit and completed outputs will be preserved.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            ) != QMessageBox.StandardButton.Yes:
                return
            if not self._session_seed_ready:
                self._start_deferred_session_seed_task()
                if not self._session_seed_ready:
                    QMessageBox.information(
                        self, "Preparing Re-run",
                        "The new random order is still being prepared. "
                        "Try Re-run again in a moment.",
                    )
                    return
        dialog = ParticipantNumberDialog(
            self, manual_removed_electrodes=self.document.project.manual_removed_electrodes,
            demographics_questions=self.document.project.demographics_questions,
        )
        dialog.setWindowTitle(
            "Continue Session — Confirm Participant Details" if resume
            else "Re-run Condition — Confirm Participant Details"
        )
        dialog.participant_number_edit.setText(record.participant_number)
        dialog.participant_number_edit.setReadOnly(True)
        if dialog.exec() != int(dialog.DialogCode.Accepted):
            return
        details = dialog.participant_details
        try:
            if resume and (
                details.participant_number != record.participant_number
                or bool(details.participant_metadata and details.participant_metadata.colorblind)
                != record.accessible_colors
            ):
                raise DocumentError(
                    "Confirm the original participant and color vision setting before continuing."
                )
            required = record.needs_gamepad(resume=resume) if record.can_rerun else any(
                condition.special_condition and condition.special_condition.gamepad
                for condition in self.document.project.conditions
                if condition.condition_id == record.condition_id
            )
            visit = check_gamepads(self, required)
            if visit is None:
                return
            self.document.update_manual_removed_electrodes(
                details.participant_number, details.manual_removed_electrodes,
            )
            self.document.save()
        except Exception as error:
            _show_error_dialog(self, "Re-run Blocked", error)
            return
        if (self.document.require_biosemi_recording_confirmation
                and not self._confirm_biosemi_recording_started()):
            return
        if not confirm_brainvision_recording(
            self, backend,
            amplifier=self.document.recording_configuration.get("brainproducts_amplifier"),
        ):
            return

        def launch() -> LaunchTaskResult:
            ordinal = self.document.next_participant_session_number(details.participant_number)
            replacement_source = None
            if resume:
                plan = build_continuation_session_plan(self.document.project_root, record)
            elif record.can_rerun:
                plan = build_recovery_session_plan(
                    self.document.project_root, record,
                    allow_unverified=record.status == "unverified",
                )
            else:
                seeds = self.document.prepare_participant_randomization(
                    details.participant_number, ordinal
                )
                replacement_source = self.document.compile_session(
                    refresh_hz=self._home_launch_refresh_hz(), resolved_seeds=seeds
                )
                plan = build_replacement_session_plan(replacement_source, record.condition_id)
            summary = self.document.launch_compiled_session(
                plan, participant_number=details.participant_number,
                participant_metadata=details.participant_metadata,
                participant_session_number=ordinal,
                replacement_source=replacement_source,
                frozen_record=record if record.can_rerun else None,
                display_index=None, fullscreen=True,
                **selected_display_options(display_device_name),
            )
            return LaunchTaskResult(session_plan=plan, summary=summary)

        self._condition_recovery.close_dialog()
        self._active_launch_participant_number = details.participant_number
        task = ProgressTask(
            parent_widget=self, label=(
                "Preparing remaining conditions…" if resume
                else f"Preparing re-run: {record.condition_name}"
            ),
            callback=checked_launch(launch, visit),
            window_title="FPVS Studio", persistent_thread=True,
            image_progress=self.document.image_preparation_progress,
        )
        self._active_launch_task = task
        self.launch_action.setEnabled(False)
        task.succeeded.connect(self._on_home_launch_succeeded)
        task.failed.connect(self._on_home_launch_failed)
        task.finished.connect(self._on_home_launch_finished)
        self._notify_session_started(task.start)

    def _prompt_participant_number(self) -> ParticipantLaunchDetails | None:
        dialog = ParticipantNumberDialog(
            self, manual_removed_electrodes=self.document.project.manual_removed_electrodes,
            demographics_questions=self.document.project.demographics_questions,
        )
        if self.document.attentional_blink_pilot_mode_enabled:
            dialog.setWindowTitle("Pilot Study — Participant Details (No EEG Hardware)")
        if dialog.exec() != int(dialog.DialogCode.Accepted):
            return None
        return dialog.participant_details

    def _confirm_biosemi_recording_started(self) -> bool:
        dialog = BioSemiRecordingConfirmationDialog(self)
        return dialog.exec() == int(dialog.DialogCode.Accepted)

    def _confirm_test_mode_launch(self) -> TestModeLaunchSelection | None:
        return confirm_test_mode_launch(self, self.document)

    def _collect_launch_participant_details(self) -> ParticipantLaunchDetails | None:
        if self.document.experiment_test_mode_enabled:
            selection = self._confirm_test_mode_launch()
            if selection is None:
                return None
            return ParticipantLaunchDetails(
                participant_number=TEST_MODE_PARTICIPANT_NUMBER,
                selected_condition_ids=selection.selected_condition_ids,
            )
        return self._prompt_participant_number()

    def _ensure_session_seed_ready_for_launch(self) -> bool:
        if self.document.uses_independent_randomization:
            self._session_seed_ready = True
            return True
        if self._session_seed_ready:
            return True
        if self._session_seed_task is not None:
            self._launch_after_session_seed_ready = True
            self.statusBar().showMessage("Preparing random order seed for launch...", 3000)
            return False
        try:
            self.document.randomize_session_seed_for_app_launch()
        except Exception as error:
            _show_error_dialog(self, "Launch Blocked", error)
            return False
        self._session_seed_ready = True
        return True

    @Slot(object)
    def _on_home_launch_succeeded(self, result: object) -> None:
        if not isinstance(result, LaunchTaskResult):
            _show_error_dialog(
                self,
                "Launch Error",
                RuntimeError("Runtime launch returned an unexpected result."),
            )
            return
        participant_number = self._active_launch_participant_number
        if participant_number is None:
            return
        if (result.session_plan.continuation is None
                and result.session_plan.randomization_seeds is not None):
            self.document.finish_participant_randomization(
                participant_number=participant_number,
                resolved_seeds=result.session_plan.randomization_seeds,
            )
        self._show_home_launch_summary(participant_number, result)
        self._notify_session_completed()

    def _notify_session_completed(self) -> None:
        if self._on_session_completed is not None:
            callback = self._on_session_completed
            QTimer.singleShot(0, lambda: callback(self))

    def _notify_session_started(self, on_ready: Callable[[], None]) -> None:
        if self._on_session_started is None:
            on_ready()
            return
        self.statusBar().showMessage("Waiting for data sharing to stop before launch…")

        def start() -> None:
            self.statusBar().clearMessage()
            on_ready()

        self._on_session_started(self, start)

    @Slot(object)
    def _on_home_launch_failed(self, error: object) -> None:
        _show_error_dialog(self, "Launch Error", _coerce_exception(error))

    @Slot()
    def _on_home_launch_finished(self) -> None:
        self._active_launch_task = None
        self._active_launch_participant_number = None
        self._refresh_launch_action()
        self.home_page.refresh()

        self._check_condition_recovery()

    def _show_home_launch_summary(
        self,
        participant_number: str,
        result: LaunchTaskResult,
    ) -> None:
        summary = result.summary
        pending = launch_notice(summary.warnings)
        output_line = (
            f"Output Dir: {summary.output_dir}"
            if summary.output_dir
            else "Results: logs/participant_summary.xlsx"
        )
        participant_value = summary.participant_number or participant_number
        session_label = f"Session {summary.participant_session_number}"
        session_line = (
            "" if self.document.experiment_test_mode_enabled
            else f"Participant {participant_value}, {session_label}\n\n"
        )
        if link := result.session_plan.continuation:
            session_line += (
                f"Continued from session {link.parent_visit}, starting at original run "
                f"{link.original_offset + 1}. Earlier recordings remain separate.\n\n"
            )
        if summary.aborted:
            if not self.document.experiment_test_mode_enabled:
                session_line += "Review remaining conditions in View > Interrupted Sessions.\n\n"
            abort_reason = summary.abort_reason or "No abort reason was provided."
            QMessageBox.warning(
                self,
                "Launch Aborted",
                session_line + "The experiment aborted.\n\n"
                f"Reason: {abort_reason}\n"
                "Completed Conditions: "
                f"{summary.completed_condition_count}/{summary.total_condition_count}\n"
                f"{output_line}\n\n"
                + "Review saved results with View > Open Participant Results Workbook."
                + pending,
            )
            self.statusBar().showMessage(
                (
                    "Experiment test launch aborted."
                    if self.document.experiment_test_mode_enabled
                    else f"{session_label} aborted for participant {participant_value}."
                ),
                5000,
            )
            return
        QMessageBox.information(
            self,
            "Launch Complete",
            session_line + "The experiment finished. "
            "Choose View > Open Participant Results Workbook for demographics, "
            "fixation accuracy, reaction times and task answers." + pending,
        )
        self.statusBar().showMessage(
            (
                "Experiment test launch completed."
                if self.document.experiment_test_mode_enabled
                else f"{session_label} completed for participant {participant_value}."
            ),
            5000,
        )

    def export_project_config(self) -> bool:
        return self._export_config(include_completed=False)

    def export_completed_project_config(self) -> bool:
        return self._export_config(include_completed=True)

    def export_project_bundle(
        self, *, bundle_project_name: str | None = None, locked: bool = False,
    ) -> bool:
        if self._active_bundle_export_task is not None:
            self.statusBar().showMessage("Project bundle export is already running.", 3000)
            return False
        if not self.flush_pending_edits():
            return False
        if locked:
            if self._has_unsaved_changes() or self.document.setup_edit_authorization is not None:
                QMessageBox.information(
                    self, "Save Setup First", "Save and relock before exporting.",
                )
                return False
            if not self.document.setup_locked or not self._setup_lock.authorize(
                keep_for_edit=False,
            ):
                return False
            bundle_project_name = self.document.project.meta.name
        if bundle_project_name is None:
            options_dialog = BundleExportOptionsDialog(
                current_project_name=self.document.project.meta.name,
                parent=self,
            )
            if options_dialog.exec() != int(options_dialog.DialogCode.Accepted):
                return False
            bundle_project_name = options_dialog.export_project_name
        default_name = project_bundle_filename(bundle_project_name)
        if locked:
            default_name = f"{Path(default_name).stem}-locked{PROJECT_BUNDLE_SUFFIX}"
        selected_path, _selected_filter = QFileDialog.getSaveFileName(
            self,
            "Export Locked Project Bundle (Studio 4.0)" if locked else "Export FPVS Project Bundle",
            str(self.document.project_root / default_name),
            "FPVS Project Bundles (*.fpvsbundle);;All Files (*)",
        )
        if not selected_path:
            return False
        path = _ensure_bundle_suffix(Path(selected_path))
        if locked:
            self._start_bundle_export(path, project_name=bundle_project_name, locked=True)
        else:
            try:
                self.document.save()
            except Exception as error:
                _show_error_dialog(self, "Export Project Bundle Error", error)
                return False
            self._start_bundle_export(path, project_name=bundle_project_name)
        return True

    def _start_bundle_export(self, path: Path, *, project_name: str, locked: bool = False) -> None:
        project_root = self.document.project_root
        progress_bridge = ProgressSignalBridge(self)
        progress_bridge.stage_changed.connect(self._on_bundle_export_stage_changed)
        self._bundle_export_progress_bridge = progress_bridge

        def _write_bundle() -> _BundleExportTaskResult:
            if locked:
                manifest, code = export_locked_project_bundle(
                    project_root, path, progress_callback=progress_bridge.stage_changed.emit,
                )
                return _BundleExportTaskResult(
                    path=path, manifest=manifest, setup_recovery_code=code,
                )
            manifest = write_project_bundle(
                project_root,
                path,
                project_name=project_name,
                progress_callback=progress_bridge.stage_changed.emit,
            )
            return _BundleExportTaskResult(path=path, manifest=manifest)

        self._bundle_export_previous_widget = self.main_stack.currentWidget()
        self._bundle_export_completed_result = None
        self.bundle_export_processing_page.reset_steps()
        self.bundle_export_processing_page.set_transfer_context(
            title=f"Exporting {project_name}",
            source_label="Project folder",
            source_path=project_root,
            destination_label="Bundle file",
            destination_path=path,
        )
        self.bundle_export_processing_page.set_stage("validate")
        self.bundle_export_processing_page.start()
        self._set_home_chrome_visible(True, status_visible=True)
        self.main_stack.setCurrentWidget(self.bundle_export_processing_page)
        self.statusBar().showMessage("Exporting project bundle...")
        self._set_bundle_processing_busy(True)

        task = BackgroundTask(
            parent_widget=self,
            callback=_write_bundle,
        )
        self._active_bundle_export_task = task
        task.succeeded.connect(self._on_bundle_export_succeeded)
        task.failed.connect(self._on_bundle_export_failed)
        task.finished.connect(self._on_bundle_export_finished)
        task.start()

    def start_bundle_import_processing(
        self,
        *,
        project_name: str,
        bundle_path: Path,
        root_dir: Path,
        updating_current: bool = False,
    ) -> None:
        self._bundle_import_previous_widget = self.main_stack.currentWidget()
        self._bundle_import_processing_active = True
        self._bundle_import_updating_current = updating_current
        self._condition_recovery.close_dialog()
        page = self.bundle_import_processing_page
        page.set_update_mode(updating_current)
        page.reset_steps()
        page.set_transfer_context(
            title=f"Updating {project_name}" if updating_current else f"Importing {project_name}",
            source_label="Experiment file",
            source_path=bundle_path,
            destination_label="Current project" if updating_current else "Destination root",
            destination_path=root_dir,
        )
        if not updating_current:
            page.set_stage("verify")
        page.start()
        self._set_home_chrome_visible(True, status_visible=True)
        self.main_stack.setCurrentWidget(page)
        self.statusBar().clearMessage()
        self._set_bundle_processing_busy(True)

    def set_bundle_import_stage(self, stage: ImportProcessingStage) -> None:
        self.bundle_import_processing_page.set_stage(stage)

    def show_bundle_import_error(
        self, message: str, show_details: Callable[[QWidget], None],
    ) -> None:
        self.bundle_import_processing_page.set_error(message, show_details)
        assert self._bundle_import_error_close is not None
        self._bundle_import_error_close.show()
        self._bundle_import_error_close.setFocus()

    def finish_bundle_import_processing(self, *, restore_previous: bool) -> None:
        self.bundle_import_processing_page.stop()
        if self._bundle_import_error_close is not None:
            self._bundle_import_error_close.hide()
        self._bundle_import_processing_active = False
        self._bundle_import_updating_current = False
        self._set_bundle_processing_busy(False)
        if restore_previous:
            self._restore_after_bundle_import()
        else:
            self._bundle_import_previous_widget = None

    def accept_library_project_update(
        self, project: ProjectFile, manifest: StimulusManifest,
    ) -> None:
        """Replace the document and discard editor drafts from the previous version."""
        previous_setup = self._setup_wizard_page
        if previous_setup is not None:
            previous_setup.setEnabled(False)
            self.main_stack.removeWidget(previous_setup)
            self._setup_wizard_page = None
            # Old document receivers must be gone before project_changed: some
            # refresh slots flush debounced edits from their previous condition.
            delete_qobject(previous_setup)
        self.document.accept_library_project_update(project, manifest)

    def fail_library_project_update(self) -> None:
        """Allow closing, but never save or launch a model that may no longer match disk."""
        self._project_update_reload_failed = True
        self.bundle_import_processing_page.stop()
        self._set_bundle_processing_busy(True)
        self.statusBar().showMessage("Close and reopen this project before continuing.")

    def _set_bundle_processing_busy(self, busy: bool) -> None:
        actions = (
            self.new_project_action,
            self.open_project_action,
            self.manage_projects_action,
            self.collection_action,
            self.linked_collection_action,
            self.export_study_action,
            self.import_project_bundle_action,
            self.import_project_config_action,
            self.export_project_bundle_action,
            self.export_project_config_action,
            self.export_completed_project_config_action,
            self.export_group_summary_action,
            self.save_project_action,
            self.settings_action,
            self.library_action,
            self.project_update_action,
            self.fixation_cross_data_action,
            self.participant_results_action,
            self.image_order_action,
            self.display_timing_action,
            self.photodiode_test_action,
            self.interrupted_sessions_action,
            self.data_sharing_action,
            self.image_resizer_action,
            self.image_equalizer_action,
            self.trigger_tester_action,
            self.condition_figure_action,
            self.stimulus_planning_action,
            self.launch_action,
        )
        for action in actions:
            action.setEnabled(not busy)
        self._refresh_companion_action()
        if not busy:
            self._refresh_launch_action()
            self.refresh_study_state()
        if self.publish_library_action is not None:
            self.publish_library_action.setEnabled(not busy)
        self.project_update_action.setEnabled(
            not busy and self._on_request_project_update is not None
        )
        self.data_sharing_action.setEnabled(
            not busy and self._on_request_data_sharing is not None
        )

    @Slot(object)
    def _on_bundle_export_succeeded(self, result: object) -> None:
        if not isinstance(result, _BundleExportTaskResult):
            _show_error_dialog(
                self,
                "Export Project Bundle Error",
                RuntimeError("FPVS Studio received an unexpected bundle export result."),
            )
            return
        self._bundle_export_completed_result = _BundleExportTaskResult(result.path, result.manifest)
        self.statusBar().showMessage(f"Project bundle exported: {result.path}")
        if result.setup_recovery_code:
            self._setup_lock.show_recovery_code(result.setup_recovery_code, for_transfer=True)

    @Slot(object)
    def _on_bundle_export_failed(self, error: object) -> None:
        _show_error_dialog(
            self,
            "Export Project Bundle Error",
            _coerce_exception(error),
        )

    @Slot(str)
    def _on_bundle_export_stage_changed(self, stage: str) -> None:
        if stage not in {"validate", "stimuli", "write", "complete"}:
            return
        self.bundle_export_processing_page.set_stage(cast(BundleExportStage, stage))

    @Slot()
    def _on_bundle_export_finished(self) -> None:
        self.bundle_export_processing_page.stop()
        self._active_bundle_export_task = None
        progress_bridge = self._bundle_export_progress_bridge
        if progress_bridge is not None:
            progress_bridge.stage_changed.disconnect(self._on_bundle_export_stage_changed)
            progress_bridge.deleteLater()
        self._bundle_export_progress_bridge = None
        self._set_bundle_processing_busy(False)
        completed_result = self._bundle_export_completed_result
        if completed_result is not None:
            self.bundle_export_result_page.set_result(
                project_name=completed_result.manifest.project.name,
                bundle_path=completed_result.path,
                packaged_file_count=len(completed_result.manifest.files),
            )
            self._set_home_chrome_visible(True, status_visible=True)
            self._apply_compact_window_size()
            self.main_stack.setCurrentWidget(self.bundle_export_result_page)
            return
        self._restore_after_bundle_export()

    @Slot(str)
    def _copy_bundle_export_path(self, path: str) -> None:
        QApplication.clipboard().setText(path)
        self.statusBar().showMessage("Project bundle path copied.", 3000)

    @Slot(object)
    def _open_bundle_export_folder(self, path: object) -> None:
        if isinstance(path, (str, Path)):
            folder_actions.open_folder(Path(path))

    def _restore_after_bundle_export(self) -> None:
        previous_widget = self._bundle_export_previous_widget
        self._bundle_export_previous_widget = None
        self._bundle_export_completed_result = None
        self._restore_after_bundle_processing(previous_widget)

    def _restore_after_bundle_import(self) -> None:
        previous_widget = self._bundle_import_previous_widget
        self._bundle_import_previous_widget = None
        self._restore_after_bundle_processing(previous_widget)

    def _restore_after_bundle_processing(self, previous_widget: QWidget | None) -> None:
        if previous_widget is self.home_page:
            self.home_page.refresh()
            self._set_home_chrome_visible(True, status_visible=False)
            self._apply_compact_window_size()
            self._sync_home_chrome_offset()
            self.main_stack.setCurrentWidget(self.home_page)
            return
        if self._setup_wizard_page is not None and previous_widget is self._setup_wizard_page:
            self._set_home_chrome_visible(True)
            self._apply_setup_window_size()
            self.main_stack.setCurrentWidget(self._setup_wizard_page)
            return
        if self._image_resizer_page is not None and previous_widget is self._image_resizer_page:
            self._set_home_chrome_visible(True)
            self._apply_utility_window_size()
            self.main_stack.setCurrentWidget(self._image_resizer_page)
            return
        self.show_home()

    def refresh_study_state(self) -> None:
        from fpvs_studio.core.study_lifecycle import read_study
        root = self.document.project_root
        state = read_study(root)
        complete = bool(state and state.collection_complete)
        label = "Reopen Collection" if complete else "Data Collection Complete"
        self.collection_action.setText(label)
        archived = bool(state and state.archived)
        self.collection_action.setEnabled(not archived)
        self.collection_action.setToolTip(
            "Restore this project in Manage Projects to change collection status."
            if archived else ""
        )
        self.export_study_action.setEnabled(complete and self._study_export_task is None)
        self._refresh_linked_study_action()
        self.home_page.set_collection_state(complete, state.created_from if state else None)

    def _refresh_linked_study_action(self) -> None:
        from fpvs_studio.data_sharing.storage import load_settings

        try:
            profile = load_settings(self.document.project_root).profile
        except Exception as error:
            LOGGER.warning("Could not read linked study settings: %s", error)
            profile = None
        self.linked_collection_action.setVisible(bool(profile and profile.project_id))

    def change_study_collection(self) -> None:
        from fpvs_studio.core.study_lifecycle import read_study
        from fpvs_studio.gui.study_collection import change_collection

        if self.is_launch_busy() or not self.flush_pending_edits():
            return
        try:
            state = read_study(self.document.project_root)
            if state and state.archived:
                return
            complete = not (state and state.collection_complete)
            if change_collection(self, self.document.project_root, complete):
                self.refresh_study_state()
                if self.linked_collection_action.isVisible():
                    self.statusBar().showMessage(
                        "Local status saved. See File > Project > Linked OpenFPVS Study "
                        "for website status.",
                        8000,
                    )
        except Exception as error:
            _show_error_dialog(self, "Project Status", error)

    def show_linked_study(self) -> None:
        from fpvs_studio.gui.study_collection import LinkedStudyDialog

        if self.is_launch_busy():
            return
        try:
            dialog = LinkedStudyDialog(self.document.project_root, self)
        except Exception as error:
            _show_error_dialog(self, "Linked OpenFPVS Study", error)
            return
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def export_study(self) -> None:
        from fpvs_studio.runtime.study_handoff import export_study_handoff

        if self._study_export_task is not None or not self.flush_pending_edits():
            return
        root = self.document.project_root
        selected, _ = QFileDialog.getSaveFileName(
            self, "Export Completed Study for Toolbox",
            str(root / f"{root.name}-completed-study.fpvsconfig"), "FPVS Study (*.fpvsconfig)",
        )
        if not selected:
            return
        destination = _ensure_config_suffix(Path(selected))
        self._start_study_export(
            lambda: export_study_handoff(root, destination),
            label="Preparing completed study…", title="Study Export", status="Study",
        )

    def _start_study_export(
        self, callback: Callable[[], Path], *, label: str, title: str, status: str,
    ) -> None:
        task = ProgressTask(
            parent_widget=self, label=label, window_title=title, callback=callback,
        )
        self._study_export_task = task
        self.export_study_action.setEnabled(False)
        self.export_completed_project_config_action.setEnabled(False)
        task.succeeded.connect(
            lambda path: self.statusBar().showMessage(f"{status} exported to {path}", 8000)
        )
        task.failed.connect(
            lambda error: _show_error_dialog(self, title, _coerce_exception(error))
        )
        task.finished.connect(self._finish_study_export)
        task.start()

    def _finish_study_export(self) -> None:
        self._study_export_task = None
        self.export_completed_project_config_action.setEnabled(True)
        self.refresh_study_state()

    def export_group_summary(self) -> bool:
        if not self.flush_pending_edits():
            return False
        default_dir = logs_dir(self.document.project_root)
        if not default_dir.exists():
            default_dir = self.document.project_root
        selected_path, _selected_filter = QFileDialog.getSaveFileName(
            self,
            "Export Group Summary",
            str(default_dir / GROUP_SUMMARY_XLSX_FILENAME),
            "Excel Workbooks (*.xlsx);;All Files (*)",
        )
        if not selected_path:
            return False
        path = _ensure_xlsx_suffix(Path(selected_path))
        try:
            exported_path = self.document.export_group_summary_file(path)
        except Exception as error:
            _show_error_dialog(self, "Export Group Summary Error", error)
            return False
        self.statusBar().showMessage(f"Group summary exported: {exported_path}", 3000)
        return True

    def _export_config(self, *, include_completed: bool) -> bool:
        if self._study_export_task is not None or not self.flush_pending_edits():
            return False
        default_name = project_config_filename(
            self.document.project.meta.name,
            completed=include_completed,
        )
        dialog_title = (
            "Export Completed Project Config"
            if include_completed
            else "Export FPVS Toolbox Config"
        )
        error_title = (
            "Export Completed Project Config Error"
            if include_completed
            else "Export FPVS Toolbox Config Error"
        )
        selected_path, _selected_filter = QFileDialog.getSaveFileName(
            self,
            dialog_title,
            str(self.document.project_root / default_name),
            (
                "FPVS Config Files (*.fpvsconfig);;"
                "Legacy Config Files (*.config);;"
                "JSON Files (*.json);;"
                "All Files (*)"
            ),
        )
        if not selected_path:
            return False
        path = _ensure_config_suffix(Path(selected_path))
        try:
            if include_completed:
                self._start_study_export(
                    self.document.config_export_job(path, include_completed=True),
                    label="Checking completed visits…", title=dialog_title,
                    status="Completed project config",
                )
                return True
            self.document.export_config_file(path)
        except Exception as error:
            _show_error_dialog(self, error_title, error)
            return False
        self.statusBar().showMessage(f"FPVS Toolbox config exported: {path}", 3000)
        return True

    def _invalidate_handoff_approval(self) -> None:
        self._handoff_close_approved = False

    def prepare_project_handoff(self) -> bool:
        """Approve this draft once without discarding it before a successful read."""
        self._handoff_close_approved = False
        if not self.maybe_save_changes():
            return False
        self._handoff_close_approved = True
        return True

    def close_for_project_handoff(self) -> bool:
        """Consume approval for this close only; ordinary Quit still checks edits."""
        self._closing_for_handoff = self._handoff_close_approved
        try:
            return self.close()
        finally:
            self._closing_for_handoff = False
            self._handoff_close_approved = False

    def maybe_save_changes(self) -> bool:
        if self._project_update_reload_failed:
            return True
        figure_dialog = self._condition_figure_dialog
        if figure_dialog is not None and figure_dialog.has_active_task:
            figure_dialog.raise_()
            return False
        if not self._allow_project_handoff_during_launch():
            return False
        if (self._setup_wizard_page is not None
                and self._setup_wizard_page._condition_image_task_active()):
            QMessageBox.information(
                self, "Images are still loading",
                "Wait for the image operation to finish before closing or changing experiments.",
            )
            return False
        if self._closing_for_handoff:
            return True
        flushed = self.flush_pending_edits()
        if flushed and not self._has_unsaved_changes():
            return self._setup_lock.discard_edits()
        result = QMessageBox.question(
            self,
            "Unsaved Changes",
            "Save changes to the current project before continuing?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if result == QMessageBox.StandardButton.Save:
            return self.save_project()
        if result == QMessageBox.StandardButton.Cancel:
            return False
        return self._setup_lock.discard_edits()

    def update_blocked_by_session(self) -> bool:
        """Keep checks and prompts out of participant preparation and playback."""
        return self._launch_after_session_seed_ready or self.is_launch_busy()

    def is_launch_busy(self) -> bool:
        """Inspect existing launch surfaces without constructing Setup or Run."""

        return (
            self._active_launch_task is not None
            or self._timing_dialog is not None
            or self._active_participant_session_check is not None
            or (
                self._setup_wizard_page is not None
                and self._setup_wizard_page.run_page.is_launch_busy()
            )
        )

    def _allow_project_handoff_during_launch(self) -> bool:
        if not self.is_launch_busy():
            return True
        QMessageBox.information(
            self, "Launch In Progress",
            "Wait for the participant session check or experiment launch to finish "
            "before closing or changing projects.",
        )
        return False

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._closing_for_handoff and wait_for_website_export(self):
            event.ignore()
            return
        if self._study_export_task is not None:
            self.statusBar().showMessage("Wait for the completed study export to finish.", 4000)
            event.ignore()
            return
        if self._project_update_reload_failed:
            self.document.companion.timer.stop()
            self._condition_recovery.deactivate()
            event.accept()
            return
        if not self._allow_project_handoff_during_launch():
            event.ignore()
            return
        if self._active_bundle_export_task is not None:
            QMessageBox.information(
                self,
                "Export In Progress",
                (
                    "FPVS Studio is still compiling your project bundle. "
                    "Please wait for the export to finish before closing."
                ),
            )
            event.ignore()
            return
        if self._bundle_import_processing_active:
            close_button = self._bundle_import_error_close
            if close_button is not None and close_button.isVisible():
                self.finish_bundle_import_processing(restore_previous=True)
            else:
                QMessageBox.information(
                    self,
                    "Project Update In Progress" if self._bundle_import_updating_current else
                    "Import In Progress",
                    (
                        "Wait for the current project update to finish before closing."
                        if self._bundle_import_updating_current else
                        "Wait for the project import to finish before closing."
                    ),
                )
                event.ignore()
                return
        if not self._allow_project_handoff_during_fixation_load():
            event.ignore()
            return
        if self.maybe_save_changes():
            self.document.companion.timer.stop()
            self._condition_recovery.deactivate()
            event.accept()
        else:
            event.ignore()

    def _prepare_project_change(self) -> bool:
        return self._allow_project_handoff_during_fixation_load() and self.prepare_project_handoff()

    def _request_new_project(self) -> None:
        if self._prepare_project_change():
            self._on_request_new_project()

    def _request_new_blink(self) -> None:
        if self._on_request_new_blink is not None and self._prepare_project_change():
            self._on_request_new_blink()

    def _request_open_project(self) -> None:
        if self._prepare_project_change():
            self._on_request_open_project()

    def _request_manage_projects(self) -> None:
        if not self._allow_project_handoff_during_launch():
            return
        if not self._allow_project_handoff_during_fixation_load():
            return
        self._on_request_manage_projects()

    def _request_import_project_config(self) -> None:
        if self._prepare_project_change():
            self._on_request_import_project_config()

    def _request_import_project_bundle(self) -> None:
        if self._prepare_project_change():
            self._on_request_import_project_bundle()

    def _request_settings(self) -> None:
        self._on_request_settings()

    def _request_recording_settings(self) -> None:
        if (
            self.settings_action.isEnabled()
            and not self.is_launch_busy()
            and not self._launch_after_session_seed_ready
        ):
            self._on_request_recording_settings()

    def _request_library(self) -> None:
        if self._on_request_library is not None and self._allow_project_handoff_during_launch():
            self._on_request_library()

    def _request_data_sharing(self) -> None:
        if self._on_request_data_sharing is not None and not self.is_launch_busy():
            self._on_request_data_sharing()

    def set_project_update_notice(self, message: str) -> None:
        """Display a passive library notice without changing the active page."""
        self.home_page.set_project_update_notice(message)

    def _allow_library_change(self) -> bool:
        return (
            self._active_bundle_export_task is None
            and not self._bundle_import_processing_active
            and self._allow_project_handoff_during_launch()
            and self._allow_project_handoff_during_fixation_load()
        )

    def _request_project_update(self) -> None:
        if self._on_request_project_update is not None and self._allow_library_change():
            self._on_request_project_update()

    def _request_library_publish(self) -> None:
        if self._on_request_library_publish is not None and self._allow_library_change():
            self._on_request_library_publish()

    def _request_library_submission(self) -> None:
        if self._on_request_library_submission is not None and self._allow_library_change():
            self._on_request_library_submission()

    def _update_window_title(self, *_args: object) -> None:
        dirty_prefix = "*" if self.document.dirty else ""
        title = APP_NAME if IS_PREVIEW else "FPVS Studio Beta"
        self.setWindowTitle(f"{dirty_prefix}{self.document.project.meta.name} - {title}")
        self._update_save_state()

    def _has_unsaved_changes(self) -> bool:
        # A native close can arrive before the focused editor emits editingFinished.
        return self.document.dirty or (
            self._setup_wizard_page is not None
            and self._setup_wizard_page.has_pending_edits()
        )

    def _update_save_state(self) -> None:
        dirty = self._has_unsaved_changes()
        if dirty and self.statusBar().currentMessage() == "Project saved.":
            self.statusBar().clearMessage()
        text = "Unsaved changes" if dirty else "Saved"
        save_shortcut = self.save_project_action.shortcut().toString(
            QKeySequence.SequenceFormat.NativeText,
        )
        self._set_save_feedback("warning" if dirty else "ready", text,
            f"Save your project with File > Save or {save_shortcut}."
            if dirty else "All current project changes are saved."
        )

    def _set_save_feedback(self, state: str, text: str, tooltip: str) -> None:
        if self.save_state_label.text() != text:
            self.save_state_label.set_state(state, text)
            # QMenuBar retains its corner widget geometry when only the text changes.
            self.menuBar().setCornerWidget(self.save_state_label)
        self.save_state_label.setToolTip(tooltip)
        self.save_state_label.setVisible(state != "ready")


def review_timing_validation(
    self: Any,
    marker: OpticalSettings,
    notes: dict[str, str],
    device_name: str,
    software_only: bool = True,
    *,
    standard_cycles: int | None = None,
    standard_hz: float | None = None,
) -> None:
    from fpvs_studio.gui.timing_dialog import PATTERN_NAMES
    from fpvs_studio.tools.timing_workstation import changes, workstation

    if self.is_launch_busy() or sys.platform != "win32":
        return
    try:
        if standard_cycles is None and self._has_unsaved_changes():
            raise DocumentError("Save your project before running timing validation.")
        document = self.document
        project = document.project
        settings = document.timing_launch_settings(
            marker,
            notes,
            device_name,
            software_only=software_only,
            standard_cycles=standard_cycles,
        )
        refresh_hz = (standard_hz or 60.0) if standard_cycles else self._home_launch_refresh_hz()
        station = workstation(device_name)
        station["refresh"] = f"{refresh_hz:g}"
        changed = changes(station)
        protocol = (
            "Saved experiment"
            if standard_cycles is None
            else f"6 Hz · {standard_cycles} oddballs · {standard_cycles * 5 / 6:g} s target"
        )
        if changed:
            protocol += (
                "\nChanged since last recorded validation: "
                + ", ".join(changed)
                + ". Repeat validation."
            )
        live = settings.serial_enabled
        if live:
            blocker = document.companion_blocker()
            if blocker:
                raise DocumentError(blocker)
        companion = document.companion.result[1] if live and document.companion_required else ""
        if live and software_only:
            raise DocumentError("The software-only request cannot open a recording device.")
        device = (
            self.document.recording_setup_summary()
            if live
            else "Software only · No device or port opens"
        )
        if live and settings.recording_backend == "unicorn_udp":
            device += "\nConfirm that Unicorn Recorder is saving the raw BDF."
        question = (
            "BENCH ONLY · No participant\n\n"
            f"{protocol}\n{device}\nDisplay {device_name} · {refresh_hz:g} Hz requested\n"
            f"{PATTERN_NAMES[marker.pattern]} · {marker.width_px} × {marker.height_px} px "
            f"at {marker.edge} edge\n"
            f"Real markers {'ON' if live else 'OFF'} · one session only\n\n"
            "Detailed timing is saved separately. Start this bench session?"
        )
        buttons = QMessageBox.StandardButton
        if (
            QMessageBox.warning(
                self,
                "Confirm Photodiode Test",
                question,
                buttons.Ok | buttons.Cancel,
                buttons.Cancel,
            )
            != buttons.Ok
        ):
            return
        if (
            live
            and self.document.require_biosemi_recording_confirmation
            and not self._confirm_biosemi_recording_started()
        ):
            return
        if live and not confirm_brainvision_recording(
            self,
            settings.recording_backend or "serial",
            amplifier=settings.brainproducts_amplifier,
        ):
            return
        visit = check_gamepads(self, False)
        if visit is None or not isValid(self):
            return
        confirmed = replace(settings, recording_operator_confirmed=live)

        def launch() -> tuple[Path, str]:
            with visit.activate():
                folder = document.launch_timing_validation(
                    confirmed, refresh_hz, standard_cycles=standard_cycles
                )
            evidence = json.loads((folder / "timing.json").read_text(encoding="utf-8"))
            return folder, str(evidence["state"])

        task = ProgressTask(
            parent_widget=self,
            label="Preparing bench playback…",
            callback=launch,
            window_title="Photodiode Test",
            persistent_thread=True,
        )
        self._active_launch_task = task
        self.launch_action.setEnabled(False)
        task.succeeded.connect(self._bench_saved)
        task.failed.connect(self._on_home_launch_failed)
        task.finished.connect(self._bench_finished)

        def start() -> None:
            # The sharing gate may defer dispatch while the user can still change
            # Test Mode, the serial port or the project. Never reuse a stale review.
            if not isValid(self) or self._active_launch_task is not task:
                return
            try:
                if (
                    QApplication.activeModalWidget() is not None
                    or self.document is not document
                    or document.project is not project
                    or (standard_cycles is None and self._has_unsaved_changes())
                    or (standard_cycles is None and self._home_launch_refresh_hz() != refresh_hz)
                    or (
                        live
                        and companion
                        != (document.companion.result[1] if document.companion_required else "")
                    )
                    or (live and document.companion_blocker())
                    or document.timing_launch_settings(
                        marker,
                        notes,
                        device_name,
                        software_only=software_only,
                        standard_cycles=standard_cycles,
                    )
                    != settings
                ):
                    raise DocumentError(
                        "Setup changed or another dialog is open. Review the bench setup again."
                    )
                if not hasattr(self, "_bench_session"):
                    self._bench_session = BenchSession()
                self._bench_session.begin(
                    companion, document.companion.settings[1], device_name, marker, live=live
                )
                task.start()
            except Exception as error:
                task.deleteLater()
                self._bench_finished()
                _show_error_dialog(self, "Bench launch blocked", error)

        self._notify_session_started(start)
    except Exception as error:
        if isValid(self):
            if self._active_launch_task is not None:
                self._bench_finished()
            _show_error_dialog(self, "Bench launch blocked", error)
