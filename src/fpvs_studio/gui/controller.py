"""Top-level GUI controller for welcome, project-open, and settings flows. It coordinates
windows and document lifecycle by delegating project creation, loading, and authoring
actions into backend-backed GUI objects. This module owns application navigation and
error surfacing, not core protocol semantics or runtime execution internals."""

from __future__ import annotations

import ctypes
import logging
import os
import shutil
import stat
import sys
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from threading import Event
from types import TracebackType
from typing import TYPE_CHECKING, cast

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Slot
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
    QProgressDialog,
    QWidget,
)
from shiboken6 import isValid

from fpvs_studio import APP_NAME, IS_PREVIEW, __version__
from fpvs_studio.core.condition_template_profiles import desktop_starter_condition_profile
from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.library_origin import LibraryProjectOrigin
from fpvs_studio.core.models import ConditionTemplateProfile, ProjectFile, ProjectRecordingSettings
from fpvs_studio.core.paths import filesystem_path, project_json_path
from fpvs_studio.core.project_bundle import (
    PROJECT_BUNDLE_SUFFIX,
    BundleImportStage,
    ProjectBundleCancelled,
    ProjectBundleManifest,
    import_project_bundle,
    read_project_bundle_manifest,
)
from fpvs_studio.core.project_config import create_project_from_config, read_project_config
from fpvs_studio.core.project_service import ProjectScaffold, discover_project_roots, rename_project
from fpvs_studio.core.serialization import load_project_file
from fpvs_studio.developer.mode import DeveloperMode
from fpvs_studio.gui.bundle_import_dialog import (
    BundleImportProgressDialog,
    BundleImportReviewDialog,
)
from fpvs_studio.gui.components import apply_studio_reduce_motion
from fpvs_studio.gui.create_project_dialog import CreateProjectDialog
from fpvs_studio.gui.display_preferences import (
    DISPLAY_PREFERENCES_KEY,
    StudioDisplayPreferences,
    place_studio_window,
    read_display_preferences,
    set_preferred_experiment_display,
)
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.import_display_settings_dialog import ImportDisplaySettingsDialog
from fpvs_studio.gui.main_window import StudioMainWindow
from fpvs_studio.gui.manage_projects_dialog import ManageProjectsDialog, ProjectManagementEntry
from fpvs_studio.gui.recording_dialog import DefaultRecordingHardwareDialog
from fpvs_studio.gui.root_folder_setup_dialog import RootFolderSetupDialog
from fpvs_studio.gui.settings_dialog import AppSettingsDialog
from fpvs_studio.gui.update_dialog import UpdateDialog
from fpvs_studio.gui.update_lifecycle import (
    ProgressReporter,
    UpdateJob,
    UpdateTaskResult,
    update_lifecycle,
)
from fpvs_studio.gui.update_progress import UpdateProgressBar
from fpvs_studio.gui.update_reminders import UpdateReminders
from fpvs_studio.gui.welcome_window import WelcomeWindow
from fpvs_studio.gui.window_helpers import (
    _coerce_exception,
)
from fpvs_studio.gui.window_helpers import (
    _show_error_dialog as _show_error,
)
from fpvs_studio.gui.workers import BackgroundTask, ProgressSignalBridge
from fpvs_studio.preprocessing.models import StimulusManifest
from fpvs_studio.runtime.export_modes import (
    EXPORT_MODE_COMPACT,
    EXPORT_MODE_FULL,
    VALID_EXPORT_MODES,
)
from fpvs_studio.support.diagnostics import record_activity
from fpvs_studio.support.error_explanations import describe_error
from fpvs_studio.updates.downloader import cleanup_update_cache
from fpvs_studio.updates.helper_client import check_app_updates, installer_updates_supported
from fpvs_studio.updates.models import UpdateCheckResult

if TYPE_CHECKING:
    from fpvs_studio.core.project_bundle_update import ProjectBundleUpdateResult
    from fpvs_studio.gui.data_sharing_controller import DataSharingController
    from fpvs_studio.gui.data_sharing_dialog import SavedReportsDialog, StartupReportNotice
    from fpvs_studio.gui.library_access_dialog import LibraryAccessController
    from fpvs_studio.gui.library_controller import LibraryController
    from fpvs_studio.gui.library_publisher_controller import LibraryPublisherController
    from fpvs_studio.gui.library_submission_controller import LibrarySubmissionController
    from fpvs_studio.gui.project_update_controller import ProjectUpdateController

_SETTINGS_ORGANIZATION = APP_NAME
_SETTINGS_APPLICATION = APP_NAME
_FPVS_ROOT_DIR_KEY = "paths/fpvs_root_dir"
_DEFAULT_RECORDING_CONFIGURATION_KEY = "recording/default_configuration"
_RECENT_PROJECT_ROOTS_KEY = "projects/recent_project_roots"
_RUN_EXPORT_MODE_KEY = "exports/run_export_mode"
_THEME_MODE_KEY = "appearance/theme_mode"
_REDUCE_MOTION_KEY = "appearance/reduce_motion"
_THEME_MODES = frozenset({"light", "dark", "auto"})
_BIOSEMI_RECORDING_CONFIRMATION_KEY = "launch/require_biosemi_recording_confirmation"
_SOPHIA_MODE_TICKER_KEY = "launch/show_sophia_mode_ticker"
_EXPERIMENT_TEST_MODE_KEY = "launch/experiment_test_mode"
_TEST_DEMOGRAPHICS_KEY = "launch/show_test_demographics"
_AB_PILOT_MODE_KEY = "launch/attentional_blink_pilot_mode"
_LEGACY_LINUX_DEVELOPMENT_TEST_MODE_KEY = "launch/linux_development_test_mode"
_MAX_RECENT_PROJECTS = 8
_LOGGER = logging.getLogger(__name__)


def _read_project_management_entry(
    project_root: Path, current_root: Path | None,
) -> ProjectManagementEntry:
    """Read display metadata without consulting live document or widget state."""

    from fpvs_studio.core.study_versions import read_study_and_saved_version_count

    is_current = project_root == current_root
    try:
        project = load_project_file(project_json_path(project_root))
        state, saved_versions = read_study_and_saved_version_count(project_root)
    except Exception:
        return ProjectManagementEntry(
            name=project_root.name,
            root=project_root,
            status_text="Invalid Project",
            status_state="warning",
            can_open=False,
            can_delete=False,
            guidance_text=(
                "FPVS Studio could not read this folder as a valid FPVS Studio "
                "project. Double-check that you selected the correct FPVS Studio "
                "Root Folder. If the root is correct, verify that this project was "
                "created or imported by a compatible version of FPVS Studio."
            ),
        )
    return ProjectManagementEntry(
        name=project.meta.name,
        root=project_root,
        status_text="Open Project" if is_current else "Ready",
        status_state="info" if is_current else "ready",
        can_open=not is_current,
        can_delete=not is_current,
        can_rename=True,
        collection_complete=bool(state and state.collection_complete),
        archived=bool(state and state.archived),
        saved_versions=saved_versions,
    )


def _read_project_management_entries(
    root_dir: Path | None,
    current_root: Path | None,
    *,
    roots: list[Path] | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> list[ProjectManagementEntry]:
    """Discover, validate and sort project metadata from immutable path snapshots."""

    if root_dir is None:
        return []
    normalized_root = root_dir.expanduser().resolve()
    current_root = current_root.expanduser().resolve() if current_root is not None else None
    if roots is None:
        roots = discover_project_roots(root_dir, cancelled=cancelled)
    seen: set[Path] = set()
    entries: list[ProjectManagementEntry] = []
    for root in roots:
        if cancelled():
            raise InterruptedError("Project discovery cancelled.")
        project_root = root.expanduser().resolve()
        if project_root in seen or not project_root.is_relative_to(normalized_root):
            continue
        seen.add(project_root)
        entries.append(_read_project_management_entry(project_root, current_root))
    return sorted(entries, key=lambda entry: entry.name.casefold())


def experiment_test_mode_available() -> bool:
    """Return whether local experiment testing is supported on this host."""

    return (
        sys.platform.startswith(("linux", "win"))
        or (sys.platform == "darwin" and not getattr(sys, "frozen", False))
    )


class StudioController(QObject):
    """Own the top-level FPVS Studio windows and project-opening flows."""

    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self._app = app
        self.welcome_window: WelcomeWindow | None = None
        self.main_window: StudioMainWindow | None = None
        self._settings = QSettings(
            QSettings.Format.IniFormat,
            QSettings.Scope.UserScope,
            _SETTINGS_ORGANIZATION,
            _SETTINGS_APPLICATION,
        )
        self._experiment_test_mode_enabled = False
        self._settings.remove(_EXPERIMENT_TEST_MODE_KEY)
        self._settings.remove(_LEGACY_LINUX_DEVELOPMENT_TEST_MODE_KEY)
        self._settings.sync()
        self._apply_theme_mode(self.load_theme_mode())
        apply_studio_reduce_motion(self._app, self.load_reduce_motion())
        self._developer_mode = DeveloperMode(self._settings)
        self._fpvs_root_dir: Path | None = None
        self._projects_parent_dir = Path.cwd()
        self.startup_update_checks_enabled = not IS_PREVIEW
        self._update_lifecycle = update_lifecycle(app)
        self._startup_cache_cleanup_started = False
        self._startup_cache_job: UpdateJob | None = None
        self._startup_cache_cleanup_callback = cleanup_update_cache
        self._startup_update_check_started = False
        self._startup_update_check_superseded = False
        self._startup_update_job: UpdateJob | None = None
        self._updates = UpdateReminders(
            self._settings, enabled=self.startup_update_checks_enabled,
            busy=self._update_blocked, parent=self,
        )
        self._updates.changed.connect(self._refresh_update_actions)
        self._updates.check_due.connect(self._repeat_update_check)
        self._updates.prompt.connect(self._handle_startup_update_check_result)
        self._updates.manual_requested.connect(self._open_update_dialog)
        self._update_lifecycle.manual_check_requested.connect(self._cancel_startup_update_check)
        self._update_lifecycle.manual_check_requested.connect(self._updates.manual_started)
        self._update_lifecycle.manual_check_finished.connect(self._updates.checked)
        self._update_lifecycle.reminder_requested.connect(self._updates.remind_later)
        self._update_lifecycle.shutdown_started.connect(self._updates.stop)
        self._startup_update_check_callback: Callable[[Event], UpdateCheckResult] = (
            lambda cancel: check_app_updates(__version__, cancel_event=cancel)
        )
        self._active_import_bundle_task: BackgroundTask | None = None
        self._project_open_job: UpdateJob | None = None
        self._project_open_dialog: QProgressDialog | None = None
        self._manage_projects_dialog: ManageProjectsDialog | None = None
        self._manage_projects_job: UpdateJob | None = None
        self._library_import_job: UpdateJob | None = None
        self._library_import_finished: Callable[[Path | None], None] | None = None
        self._library_import_result: Path | None = None
        self._library_controller: LibraryController | None = None
        self._library_access_controller: LibraryAccessController | None = None
        self._project_update_controller: ProjectUpdateController | None = None
        self._data_sharing_controller: DataSharingController | None = None
        self._saved_reports_dialog: SavedReportsDialog | None = None
        self._library_publisher_controller: LibraryPublisherController | None = None
        self._library_submission_controller: LibrarySubmissionController | None = None
        self._import_bundle_progress_bridge: ProgressSignalBridge | None = None
        self._import_bundle_processing_window: StudioMainWindow | None = None
        self._import_bundle_processing_dialog: BundleImportProgressDialog | None = None

    def show_welcome(self) -> None:
        """Show the welcome window."""

        record_activity("application")
        if not self.ensure_fpvs_root_configured():
            return

        if self.welcome_window is None:
            self.welcome_window = WelcomeWindow()
            self.welcome_window.create_requested.connect(self.show_create_project_dialog)
            self.welcome_window.import_project_bundle_requested.connect(
                self.show_import_project_bundle_dialog
            )
            self.welcome_window.project_bundle_dropped.connect(
                self.import_project_bundle_file
            )
            self.welcome_window.manage_projects_requested.connect(
                self.show_manage_projects_dialog
            )
            self.welcome_window.root_folder_setup_requested.connect(
                self.show_root_folder_setup
            )
            self.welcome_window.settings_requested.connect(self.show_settings_dialog)
            self.welcome_window.update_requested.connect(self._open_update_dialog)
            self.welcome_window.photodiode_requested.connect(self._welcome_photodiode_test)
        self._refresh_update_actions()
        self._apply_display_preferences(self.welcome_window)
        self.welcome_window.show()
        self.welcome_window.raise_()
        self.welcome_window.activateWindow()
        self._schedule_startup_update_check()
        assert self._fpvs_root_dir is not None
        self._data_sharing().startup(self._fpvs_root_dir, tuple(self.load_recent_project_roots()))

    @Slot()
    def _welcome_photodiode_test(self) -> None:
        """Use computer preferences without opening, saving or registering a study."""
        from fpvs_studio.gui.standard_bench import standard_project

        welcome = self.welcome_window
        if (
            welcome is None or self.main_window is not None or self._fpvs_root_dir is None
            or not welcome.isVisible() or welcome.is_launch_busy()
            or self._project_open_job or self._update_lifecycle.is_shutting_down
        ):
            return
        try:
            document = ProjectDocument(
                project_root=self._fpvs_root_dir / ".photodiode", project=standard_project(12),
            )
            default = self.load_default_recording_configuration()
            if default is not None:
                document.set_default_recording_configuration(default)
            document.set_experiment_test_mode_enabled(
                default is None or self.experiment_test_mode_enabled(),
            )
            document.set_require_biosemi_recording_confirmation(
                self.require_biosemi_recording_confirmation(),
            )
            document.companion.configure(*self.recording_companion_settings())
            welcome.open_bench(document, self._data_sharing())
        except Exception as error:
            _show_error(welcome, "Photodiode Test", error)

    def _update_blocked(self) -> bool:
        window = self.main_window or self.welcome_window
        return bool(
            (window and not isValid(window))
            or (self.main_window and self.main_window.update_blocked_by_session())
            or (self.welcome_window and self.welcome_window.is_launch_busy())
            or self._startup_update_job or self._project_open_job
            or self._library_import_job or self._manage_projects_job
            or (window and (not window.isVisible() or window.isMinimized()))
            or self._app.activeModalWidget() or self._app.activePopupWidget()
        )

    @Slot()
    def _refresh_update_actions(self) -> None:
        version = self._updates.available
        if self.welcome_window is not None and isValid(self.welcome_window):
            button = self.welcome_window.update_button
            button.setText(f"Studio {version} available" if version else "")
            button.setVisible(bool(version))
        if self.main_window is not None and isValid(self.main_window):
            label = "Check for Updates"
            self.main_window.check_updates_action.setText(
                f"{label} ({version} available)" if version else label
            )

    @Slot()
    @Slot(QWidget)
    def _open_update_dialog(self, parent: QWidget | None = None) -> None:
        if not self._updates.enabled or self._update_lifecycle.is_shutting_down:
            return
        if self.main_window is not None and self.main_window.update_blocked_by_session():
            return
        # Always request fresh release details. A saved version is only a display hint.
        dialog = UpdateDialog(
            parent=parent or self.main_window or self.welcome_window,
            on_before_install=self._maybe_save_current_project,
            lifecycle=self._update_lifecycle,
        )
        dialog.exec()

    @Slot()
    def _repeat_update_check(self) -> None:
        self._startup_update_check_superseded = False
        self._start_startup_update_check()

    def _schedule_startup_update_check(self) -> None:
        if not self.startup_update_checks_enabled or self._startup_update_check_started:
            return
        self._startup_update_check_started = True
        QTimer.singleShot(0, self._start_startup_update_check)

    def _start_startup_update_check(self) -> None:
        if (
            not self.startup_update_checks_enabled
            or self._startup_update_job is not None
            or self._startup_update_check_superseded
            or self._update_lifecycle.is_shutting_down
        ):
            return
        if self._updates.defer_if_busy():
            return
        check_callback = self._startup_update_check_callback
        job = self._update_lifecycle.start_task(lambda _progress, cancel: check_callback(cancel))
        job.finished.connect(self._handle_startup_update_check_finished)
        self.destroyed.connect(job.cancel)
        self._startup_update_job = job

    @Slot()
    def _cancel_startup_update_check(self) -> None:
        # A manual request takes priority over the silent startup scan. Its worker
        # drains through the normal cancellation path and cannot open a second prompt.
        self._startup_update_check_started = True
        self._startup_update_check_superseded = True
        if self._startup_update_job is not None:
            self._startup_update_job.cancel()

    def start_update_cache_housekeeping(self) -> None:
        """Schedule offline, app-cache-only startup work before root-folder onboarding."""

        if IS_PREVIEW or not installer_updates_supported():
            return
        if self._startup_cache_cleanup_started or self._update_lifecycle.is_shutting_down:
            return
        self._startup_cache_cleanup_started = True
        cleanup_callback = self._startup_cache_cleanup_callback
        job = self._update_lifecycle.start_task(
            lambda _progress, cancel: cleanup_callback(__version__, cancel_event=cancel)
        )
        job.finished.connect(self._handle_startup_cache_finished)
        self.destroyed.connect(job.cancel)
        self._startup_cache_job = job

    @Slot(object)
    def _handle_startup_cache_finished(self, outcome: object) -> None:
        self._startup_cache_job = None
        if isinstance(outcome, UpdateTaskResult) and outcome.error is not None:
            if not outcome.cancelled:
                _LOGGER.warning(
                    "Startup update-cache housekeeping could not complete",
                    extra={"error": str(outcome.error)},
                )

    @Slot(object)
    def _handle_startup_update_check_finished(self, outcome: object) -> None:
        self._startup_update_job = None
        if self._startup_update_check_superseded or self._update_lifecycle.is_shutting_down:
            return
        self._updates.checked(outcome, automatic=True)

    @Slot(object)
    def _handle_startup_update_check_result(self, result: object) -> None:
        if not isinstance(result, UpdateCheckResult):
            return
        if not result.update_available or self._update_lifecycle.is_shutting_down:
            return
        parent = self.main_window or self.welcome_window
        dialog = UpdateDialog(
            parent=parent,
            auto_check=False,
            initial_result=result,
            on_before_install=self._maybe_save_current_project,
            lifecycle=self._update_lifecycle,
        )
        dialog.exec()

    def _maybe_save_current_project(self) -> bool:
        if self.main_window is None:
            return True
        return self.main_window.maybe_save_changes()

    def load_recent_project_roots(self) -> list[Path]:
        """Return valid recent project roots, pruning stale settings entries."""

        raw_value = self._settings.value(_RECENT_PROJECT_ROOTS_KEY, [], type=list)
        recent_paths: list[Path] = []
        seen: set[str] = set()
        for raw_path in raw_value if isinstance(raw_value, list) else []:
            if not isinstance(raw_path, str) or not raw_path:
                continue
            project_root = Path(raw_path).expanduser()
            normalized = str(project_root)
            if normalized in seen:
                continue
            if not filesystem_path(project_root / "project.json").is_file():
                continue
            recent_paths.append(project_root)
            seen.add(normalized)
            if len(recent_paths) >= _MAX_RECENT_PROJECTS:
                break
        self._settings.setValue(
            _RECENT_PROJECT_ROOTS_KEY,
            [str(path) for path in recent_paths],
        )
        self._settings.sync()
        return recent_paths

    def record_recent_project_root(self, project_root: Path) -> None:
        """Persist a project root as the most recent launch/open target."""

        normalized_root = Path(project_root).expanduser()
        if not filesystem_path(normalized_root / "project.json").is_file():
            return
        existing = [
            path
            for path in self.load_recent_project_roots()
            if str(path) != str(normalized_root)
        ]
        recent_paths = [normalized_root, *existing][:_MAX_RECENT_PROJECTS]
        self._settings.setValue(
            _RECENT_PROJECT_ROOTS_KEY,
            [str(path) for path in recent_paths],
        )
        self._settings.sync()

    def remove_recent_project_root(self, project_root: Path) -> None:
        """Remove one project root from the recent-project settings list."""

        normalized_root = self._normalize_path(project_root)
        recent_paths = [
            path
            for path in self.load_recent_project_roots()
            if self._normalize_path(path) != normalized_root
        ]
        self._settings.setValue(
            _RECENT_PROJECT_ROOTS_KEY,
            [str(path) for path in recent_paths],
        )
        self._settings.sync()

    def open_recent_project(self, project_root: str) -> None:
        """Open a project selected from the welcome screen recent-project list."""

        self.request_open_project(Path(project_root))

    def load_fpvs_root_dir(self) -> Path | None:
        """Load the persisted FPVS Studio root folder when it still exists."""

        raw_root_dir = self._settings.value(_FPVS_ROOT_DIR_KEY, "", type=str)
        if not isinstance(raw_root_dir, str) or not raw_root_dir:
            self._fpvs_root_dir = None
            return None

        root_dir = Path(raw_root_dir).expanduser()
        if not root_dir.is_absolute():
            self._settings.remove(_FPVS_ROOT_DIR_KEY)
            self._settings.sync()
            self._fpvs_root_dir = None
            return None
        root_dir = root_dir.resolve()
        if filesystem_path(root_dir).is_dir():
            self._fpvs_root_dir = root_dir
            self._projects_parent_dir = root_dir
            return root_dir

        self._settings.remove(_FPVS_ROOT_DIR_KEY)
        self._settings.sync()
        self._fpvs_root_dir = None
        return None

    def save_fpvs_root_dir(self, path: Path) -> None:
        """Persist the FPVS Studio root folder preference."""

        root_dir = Path(path).expanduser().resolve()
        if not filesystem_path(root_dir).is_dir():
            raise ValueError("FPVS Studio Root Folder must be an existing directory.")
        self._save_preference(
            _FPVS_ROOT_DIR_KEY, str(root_dir),
            "Could not save the FPVS Studio root folder. Check Settings access and retry.",
        )
        self._fpvs_root_dir = root_dir
        self._projects_parent_dir = root_dir

    def load_theme_mode(self) -> str:
        """Read the authoring appearance preference; Auto follows the operating system."""
        value = self._settings.value(_THEME_MODE_KEY, "auto", type=str)
        return value if isinstance(value, str) and value in _THEME_MODES else "auto"

    def _apply_theme_mode(self, theme_mode: str) -> None:
        """Let Qt update its native chrome and notify existing palette observers."""
        scheme = {
            "light": Qt.ColorScheme.Light,
            "dark": Qt.ColorScheme.Dark,
            "auto": Qt.ColorScheme.Unknown,
        }[theme_mode]
        self._app.setProperty("studioThemeMode", theme_mode)
        self._app.styleHints().setColorScheme(scheme)

    def set_theme_mode(self, theme_mode: str) -> None:
        """Persist and immediately apply an app-only appearance choice."""
        if not isinstance(theme_mode, str) or theme_mode not in _THEME_MODES:
            raise ValueError("Appearance must be Light, Dark or Auto.")
        self._save_appearance_preference(_THEME_MODE_KEY, theme_mode)
        self._apply_theme_mode(theme_mode)

    def load_display_preferences(self) -> StudioDisplayPreferences:
        return read_display_preferences(self._settings.value(DISPLAY_PREFERENCES_KEY))

    def save_display_preferences(self, preferences: StudioDisplayPreferences) -> None:
        previous = self.load_display_preferences()
        self._save_preference(
            DISPLAY_PREFERENCES_KEY, preferences.model_dump_json(),
            "Could not save the display settings. Check Settings access and try again.",
        )
        for window in (self.welcome_window, self.main_window):
            if window is not None and isValid(window):
                set_preferred_experiment_display(window, preferences)
        if self.main_window is not None and isValid(self.main_window):
            self.main_window.refresh_display_defaults(
                experiment_display_changed=(
                    previous.experiment_display != preferences.experiment_display
                ),
            )

    def _apply_display_preferences(self, window: QWidget) -> None:
        preferences = self.load_display_preferences()
        set_preferred_experiment_display(window, preferences)
        place_studio_window(window, preferences)

    def load_reduce_motion(self) -> bool:
        return bool(self._settings.value(_REDUCE_MOTION_KEY, False, type=bool))

    def set_reduce_motion(self, enabled: bool) -> None:
        self._save_appearance_preference(_REDUCE_MOTION_KEY, enabled)
        apply_studio_reduce_motion(self._app, enabled)

    def _save_appearance_preference(self, key: str, value: str | bool) -> None:
        self._save_preference(
            key, value, "Could not save appearance. Check Settings access and retry.",
        )

    def _save_preference(self, key: str, value: str | bool, error_message: str) -> None:
        # Snapshot the local value before another QSettings opens the file. A
        # failed write must not turn an inherited value into a local override.
        fallbacks = self._settings.fallbacksEnabled()
        self._settings.setFallbacksEnabled(False)
        try:
            had_value = self._settings.contains(key)
            previous = self._settings.value(key)
        finally:
            self._settings.setFallbacksEnabled(fallbacks)
        writer = self._settings
        if writer.status() != QSettings.Status.NoError:
            # QSettings retains the first error on an instance. Retry the same
            # store and group with a fresh status after a previous failure.
            writer = QSettings(self._settings.fileName(), self._settings.format())
            writer.setAtomicSyncRequired(self._settings.isAtomicSyncRequired())
            writer.beginGroup(self._settings.group())
        writer.setValue(key, value)
        writer.sync()
        if writer.status() != QSettings.Status.NoError:
            if not had_value:
                writer.remove(key)
            else:
                writer.setValue(key, previous)
            writer.sync()
            raise OSError(error_message)

    def load_run_export_mode(self) -> str:
        """Load the saved export choice, using compact output for a fresh preference."""

        raw_export_mode = self._settings.value(
            _RUN_EXPORT_MODE_KEY,
            EXPORT_MODE_COMPACT,
            type=str,
        )
        if isinstance(raw_export_mode, str) and raw_export_mode in VALID_EXPORT_MODES:
            return raw_export_mode
        try:
            self.save_run_export_mode(EXPORT_MODE_COMPACT)
        except OSError:
            _LOGGER.warning("Could not reset invalid run export preference")
        return EXPORT_MODE_COMPACT

    def save_run_export_mode(self, export_mode: str) -> None:
        """Persist the app-level run export mode."""

        if export_mode not in VALID_EXPORT_MODES:
            valid_values = "', '".join(sorted(VALID_EXPORT_MODES))
            raise ValueError(f"Run export mode must be one of '{valid_values}'.")
        self._save_preference(
            _RUN_EXPORT_MODE_KEY, export_mode,
            "Could not save the run export preference. Check Settings access and retry.",
        )
        if self.main_window is not None:
            self.main_window.document.set_session_export_mode(export_mode)

    def detailed_run_exports_enabled(self) -> bool:
        """Return whether launched sessions should write detailed run folders."""

        return self.load_run_export_mode() == EXPORT_MODE_FULL

    def load_recording_configuration(self) -> dict[str, object]:
        """Read effective project output, or the computer default without a project."""

        if self.main_window is not None:
            return self.main_window.document.recording_configuration
        return self.load_default_recording_configuration() or ProjectRecordingSettings().model_dump(
            mode="json",
        )

    def load_default_recording_configuration(self) -> dict[str, object] | None:
        """Read the reviewed computer default; obsolete transport keys stay ignored."""

        raw = self._settings.value(_DEFAULT_RECORDING_CONFIGURATION_KEY)
        if raw is None:
            return None
        if not isinstance(raw, str):
            raise ValueError("Saved default EEG hardware is invalid.")
        return ProjectRecordingSettings.model_validate_json(raw).model_dump(mode="json")

    def save_default_recording_configuration(self, configuration: dict[str, object]) -> None:
        """Save this computer's default without overwriting project overrides."""

        recording = ProjectRecordingSettings.model_validate(configuration)
        self._save_preference(
            _DEFAULT_RECORDING_CONFIGURATION_KEY, recording.model_dump_json(),
            "Could not save the default EEG hardware. Check Settings access and retry.",
        )
        if self.main_window is not None:
            self.main_window.document.set_default_recording_configuration(
                recording.model_dump(mode="json"),
            )

    def use_default_recording_configuration(self) -> None:
        """Clear only the open project's recording override."""

        if self.main_window is None:
            raise ValueError("Open a project before changing its recording setup.")
        self.main_window.document.use_default_recording_configuration()

    def ensure_default_recording_configured(self) -> bool:
        """Require an explicit hardware choice after Root Folder setup."""

        if sys.platform == "darwin":
            return True  # Authoring needs no EEG; explicit Test/Pilot is launch-only.
        error_message = ""
        try:
            if self.load_default_recording_configuration() is not None:
                return True
        except ValueError:
            _LOGGER.warning("Saved default recording configuration is invalid")
            error_message = (
                "The saved default could not be read. Please select your EEG hardware again."
            )
        parent = self.main_window if self.main_window is not None else self.welcome_window
        while True:
            dialog = DefaultRecordingHardwareDialog(parent=parent, error_message=error_message)
            if dialog.exec() != dialog.DialogCode.Accepted:
                self._app.quit()
                return False
            try:
                self.save_default_recording_configuration({
                    "recording_backend": dialog.selected_backend,
                    "electrode_montage": dialog.selected_montage,
                })
            except (ValueError, OSError) as exc:
                _LOGGER.warning("Could not save default recording configuration: %s", exc)
                error_message = (
                    "The default could not be saved. Check Settings access and try again."
                )
                continue
            return True

    def save_recording_configuration(self, configuration: dict[str, object]) -> None:
        """Persist the reviewed selection in the currently open project."""

        if self.main_window is None:
            raise ValueError("Open a project before configuring its recording device.")
        self.main_window.document.save_recording_configuration(configuration)

    def set_detailed_run_exports_enabled(self, enabled: bool) -> None:
        """Persist the Settings checkbox value for detailed run folders."""

        self.save_run_export_mode(EXPORT_MODE_FULL if enabled else EXPORT_MODE_COMPACT)

    def require_biosemi_recording_confirmation(self) -> bool:
        """Return whether launches require the BioSemi recording safety check."""

        return bool(
            self._settings.value(
                _BIOSEMI_RECORDING_CONFIRMATION_KEY,
                True,
                type=bool,
            )
        )

    def set_require_biosemi_recording_confirmation(self, required: bool) -> None:
        """Persist the BioSemi recording safety-check preference."""

        self._settings.setValue(_BIOSEMI_RECORDING_CONFIRMATION_KEY, bool(required))
        self._settings.sync()
        if self.main_window is not None:
            self.main_window.document.set_require_biosemi_recording_confirmation(required)

    def recording_companion_settings(self) -> tuple[bool, str, str]:
        return (
            bool(self._settings.value("companion/enabled", True, type=bool)),
            str(self._settings.value("companion/address", "")),
            str(self._settings.value("companion/key", "")),
        )

    def show_recording_companion(self) -> None:
        from fpvs_studio.gui.recording_companion_dialog import RecordingCompanionDialog

        dialog = RecordingCompanionDialog(
            self.recording_companion_settings(), self.save_recording_companion,
            self._update_lifecycle, self.main_window,
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def save_recording_companion(self, enabled: bool, address: str, key: str) -> None:
        for name, value in (("enabled", enabled), ("address", address), ("key", key)):
            self._settings.setValue(f"companion/{name}", value)
        self._settings.sync()
        if self.main_window is not None:
            self.main_window.document.companion.configure(enabled, address, key)

    def show_sophia_mode_ticker(self) -> bool:
        """Return whether Home should show the recording reminder ticker."""

        return bool(
            self._settings.value(
                _SOPHIA_MODE_TICKER_KEY,
                False,
                type=bool,
            )
        )

    def set_show_sophia_mode_ticker(self, enabled: bool) -> None:
        """Persist the recording reminder ticker display preference."""

        self._settings.setValue(_SOPHIA_MODE_TICKER_KEY, bool(enabled))
        self._settings.sync()
        if self.main_window is not None:
            self.main_window.document.set_show_sophia_mode_ticker(enabled)

    def _save_test_demographics(self, enabled: bool) -> None:
        self._save_preference(
            _TEST_DEMOGRAPHICS_KEY, enabled,
            "Could not save the Test Mode preference. Check Settings access and retry.",
        )

    def experiment_test_mode_enabled(self) -> bool:
        """Return the explicit local-testing choice for this app session only."""

        return experiment_test_mode_available() and self._experiment_test_mode_enabled

    def set_experiment_test_mode_enabled(self, enabled: bool) -> None:
        """Enable local testing for this app session and update the open document."""

        enabled = bool(enabled)
        if enabled and not experiment_test_mode_available():
            raise ValueError(
                "Experiment test mode requires a supported source installation."
            )
        self._experiment_test_mode_enabled = enabled
        if self.main_window is not None:
            self.main_window.document.set_experiment_test_mode_enabled(enabled)

    def attentional_blink_pilot_mode_enabled(self) -> bool:
        """Return the app preference for local AB pilots with demographics."""

        return experiment_test_mode_available() and bool(
            self._settings.value(_AB_PILOT_MODE_KEY, False, type=bool)
        )

    def set_attentional_blink_pilot_mode_enabled(self, enabled: bool) -> None:
        """Persist pilot mode and update the open document's effective launch mode."""

        enabled = bool(enabled)
        if enabled and not experiment_test_mode_available():
            raise ValueError("Pilot study mode requires a supported source installation.")
        self._settings.setValue(_AB_PILOT_MODE_KEY, enabled)
        self._settings.sync()
        if self.main_window is not None:
            self.main_window.document.set_attentional_blink_pilot_mode_enabled(enabled)

    def ensure_fpvs_root_configured(self) -> bool:
        """Require a valid FPVS Studio root folder before normal workflows are shown."""

        loaded_root_dir = self.load_fpvs_root_dir()
        if loaded_root_dir is not None:
            return self.ensure_default_recording_configured()

        parent = self.main_window if self.main_window is not None else self.welcome_window
        while True:
            setup_dialog = RootFolderSetupDialog(
                current_root=None,
                first_run=True,
                parent=parent,
            )
            if setup_dialog.exec() != setup_dialog.DialogCode.Accepted:
                self._app.quit()
                return False

            selected_path = self._choose_fpvs_root_dir(parent=parent, initial_dir=Path.home())
            if selected_path is None or not self._save_chosen_root(parent, selected_path):
                continue
            return self.ensure_default_recording_configured()

    def show_root_folder_setup(self, parent: QWidget | None = None) -> Path | None:
        """Show root-folder guidance and optionally choose a different root folder."""

        current_root = self.load_fpvs_root_dir()
        dialog_parent = parent or self.main_window or self.welcome_window
        setup_dialog = RootFolderSetupDialog(
            current_root=current_root,
            first_run=False,
            parent=dialog_parent,
        )
        if setup_dialog.exec() != setup_dialog.DialogCode.Accepted:
            return None

        selected_path = self._choose_fpvs_root_dir(
            parent=dialog_parent,
            initial_dir=current_root or Path.home(),
        )
        if selected_path is None or not self._save_chosen_root(dialog_parent, selected_path):
            return None
        return selected_path

    def _save_chosen_root(self, parent: QWidget | None, path: Path) -> bool:
        try:
            self.save_fpvs_root_dir(path)
        except (ValueError, OSError) as error:
            _show_error(parent, "Save Root Folder Error", error)
            return False
        return True

    def _choose_fpvs_root_dir(
        self,
        *,
        parent: QWidget | None,
        initial_dir: Path,
    ) -> Path | None:
        directory = QFileDialog.getExistingDirectory(
            parent,
            "Choose FPVS Studio Root Folder",
            str(initial_dir),
        )
        if not directory:
            return None
        selected_path = Path(directory).expanduser().resolve()
        if filesystem_path(selected_path).is_dir():
            return selected_path
        QMessageBox.warning(
            parent,
            "Invalid FPVS Studio Root Folder",
            "Choose an existing folder for the FPVS Studio Root Folder.",
        )
        return None

    def show_create_project_dialog(self, *, attentional_blink: bool = False) -> None:
        """Choose manual experiment creation or open the Experiment Library."""

        if not self.ensure_fpvs_root_configured():
            return
        parent = self.main_window if self.main_window is not None else self.welcome_window
        if self._fpvs_root_dir is None:
            return
        dialog = CreateProjectDialog(parent=parent)
        dialog.set_parent_directory(self._projects_parent_dir)
        if attentional_blink:
            dialog.start_attentional_blink()
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        if dialog.from_library:
            self.show_library()
            return
        self.create_project(
            dialog.project_name,
            dialog.parent_directory,
            experiment_category=dialog.experiment_category,
            starter_profile=desktop_starter_condition_profile(dialog.experiment_category),
        )

    def show_open_project_dialog(self) -> None:
        """Open an existing project directory."""

        if not self.ensure_fpvs_root_configured():
            return
        parent = self.main_window if self.main_window is not None else self.welcome_window
        directory = QFileDialog.getExistingDirectory(
            parent,
            "Open FPVS Project Directory",
            str(self._projects_parent_dir),
        )
        if not directory:
            return
        self.request_open_project(Path(directory))

    def show_manage_projects_dialog(self) -> None:
        """Show the project management dialog for known FPVS projects."""

        if self._manage_projects_dialog is not None and isValid(self._manage_projects_dialog):
            self._manage_projects_dialog.raise_()
            self._manage_projects_dialog.activateWindow()
            return
        if not self.ensure_fpvs_root_configured():
            return
        parent = self.main_window if self.main_window is not None else self.welcome_window
        dialog = ManageProjectsDialog(
            entries=[],
            parent=parent,
        )
        dialog.open_requested.connect(lambda root: self._open_managed_project(dialog, root))
        dialog.versions_requested.connect(
            lambda root: self._open_managed_project(dialog, root, show_versions=True)
        )
        dialog.delete_requested.connect(lambda root: self._delete_managed_project(dialog, root))
        dialog.collection_requested.connect(
            lambda root, value: self._change_managed_state(dialog, root, complete=value)
        )
        dialog.archive_requested.connect(
            lambda root, value: self._change_managed_state(dialog, root, archived=value)
        )
        dialog.rename_requested.connect(lambda root: self._rename_managed_project(dialog, root))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        self._refresh_managed_projects(dialog)
        dialog.show()

    def _refresh_managed_projects(
        self, dialog: ManageProjectsDialog, *, selected_root: str | None = None,
    ) -> None:
        """Refresh a visible manager while all filesystem work stays in its owned job."""

        if self._update_lifecycle.is_shutting_down:
            return
        if self._manage_projects_job is not None:
            self._manage_projects_job.cancel()
        if dialog is not self._manage_projects_dialog:
            self._manage_projects_dialog = dialog
            dialog.finished.connect(lambda _result: self._close_managed_projects(dialog))
            dialog.destroyed.connect(lambda: self._close_managed_projects(dialog))
            dialog.retry_requested.connect(lambda: self._refresh_managed_projects(dialog))
        root_dir = self._fpvs_root_dir
        current_root = (
            self.main_window.document.project_root if self.main_window is not None else None
        )
        dialog.set_loading()

        def read_entries(
            _progress: ProgressReporter, cancel: Event,
        ) -> list[ProjectManagementEntry]:
            return _read_project_management_entries(
                root_dir, current_root, cancelled=cancel.is_set,
            )

        job = self._update_lifecycle.start_task(read_entries)
        self._manage_projects_job = job
        job.finished.connect(
            lambda result: self._finish_managed_projects(dialog, job, result, selected_root),
        )

    def _close_managed_projects(self, dialog: ManageProjectsDialog) -> None:
        if dialog is not self._manage_projects_dialog:
            return
        self._manage_projects_dialog = None
        if self._manage_projects_job is not None:
            self._manage_projects_job.cancel()
            self._manage_projects_job = None

    def _finish_managed_projects(
        self, dialog: ManageProjectsDialog, job: UpdateJob, result: UpdateTaskResult,
        selected_root: str | None,
    ) -> None:
        if dialog is not self._manage_projects_dialog or job is not self._manage_projects_job:
            return
        self._manage_projects_job = None
        if result.cancelled or self._update_lifecycle.is_shutting_down or not isValid(dialog):
            return
        if result.error is not None:
            _LOGGER.warning("Could not load managed projects", exc_info=(
                type(result.error), result.error, result.error.__traceback__,
            ))
            dialog.set_load_error(result.error)
            return
        dialog.set_project_entries(
            cast(list[ProjectManagementEntry], result.value), selected_root=selected_root,
        )

    def create_project(
        self,
        project_name: str,
        parent_dir: Path,
        *,
        experiment_category: ExperimentCategory = ExperimentCategory.FPVS_ODDBALL,
        starter_profile: ConditionTemplateProfile | None = None,
    ) -> ProjectDocument | None:
        """Scaffold and open a new project."""

        display_defaults = self.load_display_preferences().project_defaults
        try:
            document = ProjectDocument.create_new(
                parent_dir=Path(parent_dir),
                project_name=project_name,
                condition_template_profile=starter_profile,
                experiment_category=experiment_category,
                randomized_blocks=True,
                display_overrides=display_defaults.updates() if display_defaults else None,
            )
        except Exception as error:
            _show_error(self.main_window or self.welcome_window, "Create Project Error", error)
            return None
        self._open_document(document)
        return document

    def open_project(self, project_location: Path) -> ProjectDocument | None:
        """Open an existing project directory or `project.json` path."""

        try:
            document = ProjectDocument.open_existing(Path(project_location))
        except Exception as error:
            _show_error(self.main_window or self.welcome_window, "Open Project Error", error)
            return None
        self._open_document(document)
        return document

    def request_open_project(
        self, project_location: Path, *, on_opened: Callable[[], None] | None = None,
    ) -> None:
        """Read user-selected project files without blocking the current window."""
        record_activity("project")
        if self._project_open_job is not None:
            self._project_open_job.cancel()
        if self._project_open_dialog is not None:
            self._project_open_dialog.close()
            self._project_open_dialog.deleteLater()
        parent = self.main_window or self.welcome_window
        dialog = QProgressDialog(
            "Reading project settings and stimulus manifest…", "Cancel", 0, 0, parent,
        )
        dialog.setBar(UpdateProgressBar(dialog))
        dialog.setRange(0, 0)
        dialog.setWindowTitle("Open Project")
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setMinimumDuration(350)
        dialog.setMinimumWidth(420)
        dialog.setToolTip(str(project_location))
        self._project_open_dialog = dialog

        def read_project(
            _progress: ProgressReporter, cancel: Event,
        ) -> tuple[Path, ProjectFile, StimulusManifest | None] | None:
            if cancel.is_set():
                return None
            return ProjectDocument.read_existing(Path(project_location))

        job = self._update_lifecycle.start_task(read_project)
        self._project_open_job = job
        dialog.canceled.connect(job.cancel)
        job.finished.connect(lambda result: self._finish_project_open(job, result, on_opened))
        dialog.setValue(0)

    def _finish_project_open(
        self, job: UpdateJob, result: UpdateTaskResult,
        on_opened: Callable[[], None] | None = None,
    ) -> None:
        if job is not self._project_open_job:
            return
        self._project_open_job = None
        dialog = self._project_open_dialog
        self._project_open_dialog = None
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
        if result.cancelled or self._update_lifecycle.is_shutting_down:
            return
        if result.error is not None:
            _show_error(self.main_window or self.welcome_window, "Open Project Error", result.error)
            return
        root, project, manifest = cast(
            tuple[Path, ProjectFile, StimulusManifest | None], result.value,
        )
        document = ProjectDocument(project_root=root, project=project, manifest=manifest)
        self._open_document(document)
        if on_opened is not None:
            def review_opened_document() -> None:
                window = self.main_window
                if (
                    not self._update_lifecycle.is_shutting_down and window is not None
                    and window.document is document
                ):
                    on_opened()

            QTimer.singleShot(0, review_opened_document)

    def show_settings_dialog(self, *, initial_category: str = "General") -> None:
        """Show application-level settings, including the FPVS Studio root folder."""

        if not self.ensure_fpvs_root_configured():
            return
        parent = self.main_window if self.main_window is not None else self.welcome_window
        root_dir = self._fpvs_root_dir
        if root_dir is None:
            return
        from fpvs_studio.gui.crash_report_controller import crash_report_controller

        automatic_reports = crash_report_controller()
        dialog = AppSettingsDialog(
            fpvs_root_dir=root_dir,
            initial_category=initial_category,
            theme_mode=self.load_theme_mode(),
            on_theme_mode_changed=self.set_theme_mode,
            reduce_motion=self.load_reduce_motion(),
            on_reduce_motion_changed=self.set_reduce_motion,
            display_preferences=self.load_display_preferences(),
            on_save_display_preferences=self.save_display_preferences,
            default_recording_configuration=self.load_default_recording_configuration(),
            on_default_recording_configuration_changed=self.save_default_recording_configuration,
            recording_configuration=self.load_recording_configuration(),
            biosemi_serial_port=(
                self.main_window.document.project.settings.triggers.serial_port
                if self.main_window is not None else "COM3"
            ),
            biosemi_serial_baudrate=(
                self.main_window.document.project.settings.triggers.baudrate
                if self.main_window is not None else 115200
            ),
            recording_uses_default=(
                self.main_window is not None
                and self.main_window.document.uses_default_recording_configuration
            ),
            on_use_default_recording_configuration=(
                self.use_default_recording_configuration if self.main_window is not None else None
            ),
            on_recording_configuration_changed=(
                self.save_recording_configuration if self.main_window is not None else None
            ),
            developer_mode_active=self._developer_mode.active,
            developer_mode_requested=self._developer_mode.requested,
            on_developer_mode_changed=self._developer_mode.configure,
            update_reminders=self._updates,
            automatic_crash_reports_enabled=automatic_reports.enabled,
            automatic_crash_reports_status=automatic_reports.status,
            on_automatic_crash_reports_changed=automatic_reports.configure,
            on_show_root_folder_setup=self.show_root_folder_setup,
            on_show_library=self.show_library,
            detailed_run_exports_enabled=self.detailed_run_exports_enabled(),
            on_detailed_run_exports_changed=self.set_detailed_run_exports_enabled,
            companion_settings=self.recording_companion_settings(),
            on_companion_changed=self.save_recording_companion,
            biosemi_recording_confirmation_required=(
                self.require_biosemi_recording_confirmation()
            ),
            on_biosemi_recording_confirmation_required_changed=(
                self.set_require_biosemi_recording_confirmation
            ),
            sophia_mode_ticker_enabled=self.show_sophia_mode_ticker(),
            on_sophia_mode_ticker_enabled_changed=self.set_show_sophia_mode_ticker,
            experiment_test_mode_available=experiment_test_mode_available(),
            experiment_test_mode_enabled=self.experiment_test_mode_enabled(),
            on_experiment_test_mode_changed=self.set_experiment_test_mode_enabled,
            attentional_blink_pilot_mode_available=(
                experiment_test_mode_available()
                and self.main_window is not None
                and self.main_window.document.project.experiment_category
                == ExperimentCategory.ATTENTIONAL_BLINK
            ),
            attentional_blink_pilot_mode_enabled=self.attentional_blink_pilot_mode_enabled(),
            on_attentional_blink_pilot_mode_changed=self.set_attentional_blink_pilot_mode_enabled,
            parent=parent,
        )
        dialog.maintenance_requested.connect(
            lambda action: self._request_maintenance(dialog, action)
        )
        automatic_reports.changed.connect(dialog.set_crash_reporting_state)
        dialog.set_crash_reporting_state(
            automatic_reports.enabled, automatic_reports.status, automatic_reports.busy,
        )
        dialog.exec()
        automatic_reports.changed.disconnect(dialog.set_crash_reporting_state)

    def _request_maintenance(self, dialog: AppSettingsDialog, action: str) -> None:
        """Save the draft before asking the independent utility to open a review."""
        from fpvs_studio.gui.update_lifecycle import wait_for_website_export
        from fpvs_studio.updates.maintenance import open_review

        if dialog.maintenance_busy or self._update_lifecycle.is_shutting_down:
            return
        if wait_for_website_export(dialog):
            return
        window = self.main_window
        if window is not None and (
            not window._allow_project_handoff_during_launch()
            or not window._allow_project_handoff_during_fixation_load()
            or not window.prepare_project_handoff()
        ):
            return
        dialog.maintenance_busy = True
        dialog.setEnabled(False)

        def finished(result: UpdateTaskResult) -> None:
            if not isValid(dialog):
                return
            dialog.maintenance_busy = False
            dialog.setEnabled(True)
            if result.cancelled:
                return
            if result.error:
                _show_error(dialog, "Open Maintenance", result.error)
                return
            dialog.accept()
            if window is not None and self.main_window is window:
                window.close_for_project_handoff()
            elif self.welcome_window is not None:
                self.welcome_window.close()

        job = self._update_lifecycle.start_task(
            lambda _progress, cancel: open_review(action, cancel), keep_success_on_cancel=True,
        )
        job.finished.connect(finished)

    def show_library(self) -> None:
        """Open the app-owned Experiment Library without changing the current project."""
        if self._active_import_bundle_task is not None or self._library_import_job is not None:
            return
        if not self.ensure_fpvs_root_configured():
            return
        if self._library_controller is None:
            from fpvs_studio.gui.library_controller import LibraryController

            self._library_controller = LibraryController(
                self._app, import_bundle=self._import_library_bundle,
                studio_root=self._library_root, review_project=self._review_library_project,
            )
        self._library_controller.show()

    def prompt_for_library_access(self) -> None:
        """Offer lab setup once after startup; offline authoring remains available."""
        if self.welcome_window is None and self.main_window is None:
            return
        if self._library_access_controller is None:
            from fpvs_studio.gui.library_access_dialog import LibraryAccessController

            self._library_access_controller = LibraryAccessController(self._app)
        self._library_access_controller.check()

    def _library_root(self) -> Path:
        assert self._fpvs_root_dir is not None
        return self._fpvs_root_dir

    def _review_library_project(self, root: Path) -> None:
        self._review_project(root, self.show_project_versions)

    def _review_project(self, root: Path, review: Callable[[], None]) -> None:
        if self._update_lifecycle.is_shutting_down:
            return
        window = self.main_window
        if window is not None:
            if not self._can_publish_from(window):
                return
            if window.document.project_root.resolve() == root.resolve():
                review()
                return
            if not window.prepare_project_handoff():
                return
        self.request_open_project(root, on_opened=review)

    def _import_library_bundle(
        self, path: Path, manifest: ProjectBundleManifest, origin: LibraryProjectOrigin,
        finished: Callable[[Path | None], None],
    ) -> None:
        window = self.main_window
        if window is not None and (
            not window._allow_project_handoff_during_launch()
            or not window._allow_project_handoff_during_fixation_load()
            or not window.prepare_project_handoff()
        ):
            finished(None)
            return
        self.import_project_bundle_file(
            path, on_finished=finished, review_manifest=manifest, library_origin=origin,
        )

    def _project_versions(self) -> ProjectUpdateController:
        if self._project_update_controller is None:
            from fpvs_studio.gui.project_update_controller import ProjectUpdateController

            self._project_update_controller = ProjectUpdateController(
                self._app, current_window=lambda: self.main_window,
                import_bundle=self._import_library_bundle,
                apply_update=self._apply_library_project_update,
                link_changed=lambda window: self._data_sharing().library_link_changed(window),
                studio_root=self._library_root,
            )
        return self._project_update_controller

    def _apply_library_project_update(self, result: ProjectBundleUpdateResult) -> None:
        """Open already validated models after the current-project commit."""
        window = self.main_window
        if window is None or window.document.project_root != result.scaffold.project_root:
            raise RuntimeError("The updated project is no longer open.")
        window.accept_library_project_update(result.scaffold.project, result.manifest)

    def show_project_versions(self) -> None:
        window = self.main_window
        if window is not None and self._can_publish_from(window):
            self._project_versions().show(window)

    def _data_sharing(self) -> DataSharingController:
        if self._data_sharing_controller is None:
            from fpvs_studio.gui.data_sharing_controller import DataSharingController

            self._data_sharing_controller = DataSharingController(
                self._app, current_window=lambda: self.main_window,
                startup_notice=self._show_startup_sharing_notice,
                lab_access=self.show_library, review_library_link=self.show_project_versions,
            )
        return self._data_sharing_controller

    def _show_startup_sharing_notice(self, notices: tuple[StartupReportNotice, ...]) -> None:
        from fpvs_studio.gui.data_sharing_dialog import SavedReportsDialog

        if self._update_lifecycle.is_shutting_down or not notices:
            return
        parent: QWidget | None = self.main_window
        if parent is None or not isValid(parent) or not parent.isVisible():
            parent = self.welcome_window
        if parent is None or not isValid(parent) or not parent.isVisible():
            return
        dialog = SavedReportsDialog(notices, parent=parent)
        self._saved_reports_dialog = dialog
        dialog.review_requested.connect(
            lambda root, library: self._review_project(
                root, self.show_project_versions if library else self.show_data_sharing,
            )
        )

        def finished(_result: int) -> None:
            if self._saved_reports_dialog is dialog:
                self._saved_reports_dialog = None
            dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.show()

    def show_data_sharing(self) -> None:
        window = self.main_window
        if window is not None and self._can_publish_from(window):
            self._data_sharing().show(window)

    def show_library_publisher(self) -> None:
        """Show the publisher only when developer mode was active at startup."""
        window = self.main_window
        if window is None or not self._developer_mode.active or not self._can_publish_from(window):
            return
        if self._library_publisher_controller is None:
            from fpvs_studio.developer.library_publisher import PublisherService
            from fpvs_studio.gui.library_publisher_controller import LibraryPublisherController

            service = PublisherService()
            self._library_publisher_controller = LibraryPublisherController(
                self._app, service=service,
            )
        self._library_publisher_controller.show(
            project_root=window.document.project_root,
            title=window.document.project.meta.name,
            item_id=window.document.project.meta.project_id,
            save_project=lambda: self._can_publish_from(window) and window.save_project(),
        )

    def show_library_submission(self) -> None:
        window = self.main_window
        if window is None or not self._can_publish_from(window):
            return
        if self._library_submission_controller is None:
            from fpvs_studio.gui.library_submission_controller import LibrarySubmissionController

            self._library_submission_controller = LibrarySubmissionController(self._app)
        self._library_submission_controller.show(
            project_root=window.document.project_root,
            title=window.document.project.meta.name,
            description=window.document.project.meta.description,
            save_project=lambda: self._can_publish_from(window) and window.save_project(),
        )

    def _can_publish_from(self, window: StudioMainWindow) -> bool:
        return (
            self.main_window is window
            and self._active_import_bundle_task is None
            and self._library_import_job is None
            and window._active_bundle_export_task is None
            and not window._bundle_import_processing_active
            and window._allow_project_handoff_during_launch()
            and window._allow_project_handoff_during_fixation_load()
        )

    def _open_document(self, document: ProjectDocument) -> None:
        record_activity("project")
        default_recording = self.load_default_recording_configuration()
        if default_recording is not None:
            document.set_default_recording_configuration(default_recording)
        document.set_session_export_mode(self.load_run_export_mode())
        document.set_require_biosemi_recording_confirmation(
            self.require_biosemi_recording_confirmation()
        )
        document.set_show_sophia_mode_ticker(self.show_sophia_mode_ticker())
        document.set_experiment_test_mode_enabled(self.experiment_test_mode_enabled())
        document.show_test_demographics = bool(
            self._settings.value(_TEST_DEMOGRAPHICS_KEY, False, type=bool)
        )
        document.save_test_demographics_preference = self._save_test_demographics
        document.set_attentional_blink_pilot_mode_enabled(
            self.attentional_blink_pilot_mode_enabled()
        )
        document.companion.configure(*self.recording_companion_settings())
        self.record_recent_project_root(document.project_root)
        previous_window = self.main_window
        self.main_window = StudioMainWindow(
            document=document,
            on_request_new_project=self.show_create_project_dialog,
            on_request_new_blink=lambda: self.show_create_project_dialog(attentional_blink=True),
            on_request_open_project=self.show_open_project_dialog,
            on_request_manage_projects=self.show_manage_projects_dialog,
            on_request_import_project_config=self.show_import_project_config_dialog,
            on_request_import_project_bundle=self.show_import_project_bundle_dialog,
            on_request_settings=self.show_settings_dialog,
            on_request_recording_settings=lambda: self.show_settings_dialog(
                initial_category="Recording",
            ),
            on_request_library=self.show_library,
            on_request_recording_companion=self.show_recording_companion,
            on_request_library_submission=self.show_library_submission,
            on_request_project_update=self.show_project_versions,
            on_open_study_path=self.request_open_project,
            on_request_data_sharing=self.show_data_sharing,
            on_session_completed=lambda window: self._data_sharing().session_completed(window),
            on_session_started=lambda window, ready: self._data_sharing().session_started(
                window, ready,
            ),
            on_request_library_publish=(
                self.show_library_publisher if self._developer_mode.active else None
            ),
            on_load_fpvs_root_dir=self.load_fpvs_root_dir,
            load_display_defaults=lambda: self.load_display_preferences().project_defaults,
        )
        if (
            self.welcome_window is not None
            and self.main_window.main_stack.currentWidget() is self.main_window.home_page
        ):
            self.main_window.setGeometry(self.welcome_window.geometry())
        self._refresh_update_actions()
        self._show_opened_main_window(previous_window)

    def _show_opened_main_window(self, previous_window: StudioMainWindow | None) -> None:
        target_window = self.main_window
        if target_window is None:
            return
        target_window.ensurePolished()
        target_window.main_stack.ensurePolished()
        self._apply_display_preferences(target_window)
        target_window.show()
        target_window.raise_()
        target_window.activateWindow()
        target_window.repaint()

        QTimer.singleShot(
            0,
            lambda: self._finish_opened_main_window_handoff(
                target_window,
                previous_window,
            ),
        )

    def _finish_opened_main_window_handoff(
        self,
        target_window: StudioMainWindow,
        previous_window: StudioMainWindow | None,
    ) -> None:
        if self.main_window is not target_window:
            return
        if self.welcome_window is not None:
            self.welcome_window.hide()
        if previous_window is not None and previous_window is not target_window:
            if not previous_window.close_for_project_handoff():
                self.main_window = previous_window
                target_window.document.companion.timer.stop()
                target_window.hide()
                target_window.deleteLater()
                previous_window.show()
                previous_window.raise_()
                previous_window.activateWindow()
                return
        self._project_versions().opened(target_window)
        self._data_sharing().opened(target_window)

    def show_import_project_config_dialog(self) -> None:
        """Import a Studio `.fpvsconfig` file as a new project shell."""

        if not self.ensure_fpvs_root_configured():
            return
        root_dir = self._fpvs_root_dir
        if root_dir is None:
            return
        parent = self.main_window if self.main_window is not None else self.welcome_window
        selected_path, _selected_filter = QFileDialog.getOpenFileName(
            parent,
            "Import Project Config",
            str(root_dir),
            (
                "FPVS Config Files (*.fpvsconfig);;"
                "Legacy Config Files (*.config);;"
                "JSON Files (*.json);;"
                "All Files (*)"
            ),
        )
        if not selected_path:
            return
        try:
            config = read_project_config(Path(selected_path))
            scaffold = create_project_from_config(root_dir, config)
            document = ProjectDocument.open_existing(scaffold.project_root)
        except Exception as error:
            _show_error(parent, "Import Project Config Error", error)
            return
        self._open_document(document)

    def show_import_project_bundle_dialog(self) -> None:
        """Import a portable Studio `.fpvsbundle` as a complete project."""

        root_dir, parent = self._prepare_project_bundle_import()
        if root_dir is None:
            return
        while True:
            selected_path, _selected_filter = QFileDialog.getOpenFileName(
                parent,
                "Import FPVS Studio Project Bundle",
                str(root_dir),
                "FPVS Project Bundles (*.fpvsbundle);;All Files (*)",
            )
            if not selected_path:
                return
            bundle_path = Path(selected_path)
            result, manifest = self._show_project_bundle_import_review(
                bundle_path,
                root_dir,
                parent,
            )
            if result == BundleImportReviewDialog.CHOOSE_ANOTHER_RESULT:
                continue
            if result != int(QDialog.DialogCode.Accepted) or manifest is None:
                return
            self._start_project_bundle_import(
                bundle_path,
                root_dir,
                parent,
                reviewed_manifest=manifest,
            )
            return

    def import_project_bundle_file(
        self, bundle_path: object, *, on_finished: Callable[[Path | None], None] | None = None,
        review_manifest: ProjectBundleManifest | None = None,
        library_origin: LibraryProjectOrigin | None = None,
    ) -> None:
        """Import a known `.fpvsbundle` path without opening the file picker."""

        started = False
        try:
            started = self._import_project_bundle_file(
                bundle_path, on_finished=on_finished, review_manifest=review_manifest,
                library_origin=library_origin,
            )
        finally:
            if not started and on_finished is not None:
                on_finished(None)

    def _import_project_bundle_file(
        self, bundle_path: object, *, on_finished: Callable[[Path | None], None] | None,
        review_manifest: ProjectBundleManifest | None,
        library_origin: LibraryProjectOrigin | None = None,
    ) -> bool:
        root_dir, parent = self._prepare_project_bundle_import()
        if root_dir is None:
            return False
        if not isinstance(bundle_path, (str, os.PathLike)):
            QMessageBox.warning(
                parent,
                "Import FPVS Studio Project",
                "Choose a valid local FPVS Studio project bundle.",
            )
            return False
        resolved_bundle_path = Path(bundle_path)
        if resolved_bundle_path.suffix.lower() != PROJECT_BUNDLE_SUFFIX:
            QMessageBox.warning(
                parent,
                "Import FPVS Studio Project",
                "Choose an FPVS Studio project bundle with a .fpvsbundle extension.",
            )
            return False
        result, manifest = self._show_project_bundle_import_review(
            resolved_bundle_path,
            root_dir,
            parent,
            manifest=review_manifest,
        )
        if result == BundleImportReviewDialog.CHOOSE_ANOTHER_RESULT:
            if on_finished is None:
                self.show_import_project_bundle_dialog()
            return False
        if result != int(QDialog.DialogCode.Accepted) or manifest is None:
            return False
        self._start_project_bundle_import(
            resolved_bundle_path,
            root_dir,
            parent,
            reviewed_manifest=manifest,
            on_finished=on_finished,
            library_origin=library_origin,
        )
        return True

    def _show_project_bundle_import_review(
        self,
        bundle_path: Path,
        root_dir: Path,
        parent: QWidget | None,
        *,
        manifest: ProjectBundleManifest | None = None,
    ) -> tuple[int, ProjectBundleManifest | None]:
        if manifest is None:
            try:
                manifest = read_project_bundle_manifest(bundle_path)
            except Exception as error:
                _show_error(parent, "Import FPVS Studio Project Error", error)
                return int(QDialog.DialogCode.Rejected), None
        dialog = BundleImportReviewDialog(
            bundle_path=bundle_path,
            root_dir=root_dir,
            manifest=manifest,
            parent=parent,
        )
        return dialog.exec(), manifest

    def _prepare_project_bundle_import(self) -> tuple[Path | None, QWidget | None]:
        if self._update_lifecycle.is_shutting_down:
            return None, None
        if self._active_import_bundle_task is not None or self._library_import_job is not None:
            if self.main_window is not None:
                self.main_window.statusBar().showMessage(
                    "Project bundle import is already running.",
                    3000,
                )
            return None, None
        if not self.ensure_fpvs_root_configured():
            return None, None
        root_dir = self._fpvs_root_dir
        if root_dir is None:
            return None, None
        parent = self.main_window if self.main_window is not None else self.welcome_window
        return root_dir, parent

    def _start_project_bundle_import(
        self,
        bundle_path: Path,
        root_dir: Path,
        parent: QWidget | None,
        *,
        reviewed_manifest: ProjectBundleManifest,
        on_finished: Callable[[Path | None], None] | None = None,
        library_origin: LibraryProjectOrigin | None = None,
    ) -> None:
        project_name = reviewed_manifest.project.name
        task_parent = parent or self.main_window or self.welcome_window
        if task_parent is None:
            raise RuntimeError("Project bundle import requires an active Studio window.")

        progress_bridge = ProgressSignalBridge(self)
        progress_bridge.stage_changed.connect(self._on_import_project_bundle_stage_changed)
        self._import_bundle_progress_bridge = progress_bridge
        self._import_bundle_processing_window = self.main_window
        if self.main_window is not None:
            self.main_window.start_bundle_import_processing(
                project_name=project_name,
                bundle_path=bundle_path,
                root_dir=root_dir,
            )
        if self.main_window is None or on_finished is not None:
            progress_dialog = BundleImportProgressDialog(
                parent=task_parent,
                on_cancel=self._cancel_library_import if on_finished is not None else None,
            )
            progress_dialog.set_context(
                project_name=project_name,
                bundle_path=bundle_path,
                root_dir=root_dir,
            )
            self._import_bundle_processing_dialog = progress_dialog
            if self.welcome_window is not None:
                self.welcome_window.set_import_busy(True)
            progress_dialog.start()

        if on_finished is not None:
            self._library_import_finished = on_finished
            self._library_import_result = None
            job = self._update_lifecycle.start_task(
                lambda _progress, cancel: import_project_bundle(
                    bundle_path, root_dir,
                    progress_callback=progress_bridge.stage_changed.emit,
                    cancel_event=cancel,
                    library_origin=library_origin,
                    expected_manifest=reviewed_manifest,
                ),
                keep_success_on_cancel=True,
            )
            self._library_import_job = job
            job.finished.connect(self._library_import_done)
            return

        def _import_bundle() -> ProjectScaffold:
            return import_project_bundle(
                bundle_path,
                root_dir,
                progress_callback=progress_bridge.stage_changed.emit,
                library_origin=library_origin,
                expected_manifest=reviewed_manifest,
            )

        task = BackgroundTask(parent_widget=task_parent, callback=_import_bundle)
        self._active_import_bundle_task = task
        task.succeeded.connect(self._on_import_project_bundle_succeeded)
        task.failed.connect(self._on_import_project_bundle_failed)
        task.finished.connect(self._on_import_project_bundle_finished)
        task.start()

    def _cancel_library_import(self) -> None:
        if self._library_import_job is not None:
            self._library_import_job.cancel()

    def _library_import_done(self, result: object) -> None:
        outcome = cast(UpdateTaskResult, result)
        failure_dialog: BundleImportProgressDialog | None = None
        try:
            if self._update_lifecycle.is_shutting_down:
                self._finish_project_bundle_import_processing(restore_previous=True)
                if isinstance(outcome.value, ProjectScaffold) and outcome.error is None:
                    self._library_import_result = outcome.value.project_root
            elif outcome.cancelled or isinstance(outcome.error, ProjectBundleCancelled):
                self._finish_project_bundle_import_processing(restore_previous=True)
            elif outcome.error is not None:
                self._on_import_project_bundle_failed(outcome.error)
                failure_dialog = self._import_bundle_processing_dialog
            else:
                self._on_import_project_bundle_succeeded(outcome.value)
        finally:
            callback = self._library_import_finished
            project_root = self._library_import_result
            self._library_import_job = None
            self._library_import_finished = None
            self._library_import_result = None
            self._on_import_project_bundle_finished()
            if callback is not None:
                if failure_dialog is None:
                    callback(project_root)
                else:
                    # Keep the Library's import handoff behind the visible error screen.
                    failure_dialog.finished.connect(
                        lambda _result: callback(project_root),
                        Qt.ConnectionType.SingleShotConnection,
                    )

    @Slot(str)
    def _on_import_project_bundle_stage_changed(self, stage: str) -> None:
        if stage not in {"verify", "base", "oddball", "project", "complete"}:
            return
        window = self._import_bundle_processing_window
        if window is not None:
            window.set_bundle_import_stage(cast(BundleImportStage, stage))
        progress_dialog = self._import_bundle_processing_dialog
        if progress_dialog is not None:
            progress_dialog.set_stage(stage)

    @Slot(object)
    def _on_import_project_bundle_succeeded(self, result: object) -> None:
        window = self._import_bundle_processing_window
        progress_dialog = self._import_bundle_processing_dialog
        try:
            if not isinstance(result, ProjectScaffold):
                raise TypeError("FPVS Studio received an unexpected bundle import result.")
            if self._library_import_finished is not None:
                self._library_import_result = result.project_root
            if window is not None:
                window.set_bundle_import_stage("complete")
            if progress_dialog is not None:
                progress_dialog.set_stage("complete")
                progress_dialog.finish()
                if self.welcome_window is not None:
                    self.welcome_window.set_import_busy(False)
            from fpvs_studio.core.setup_lock import read_setup_lock

            document = ProjectDocument.open_existing(result.project_root)
            if read_setup_lock(result.project_root) is None and not (
                self._confirm_imported_display_settings(
                    document, parent=window or self.welcome_window,
                )
            ):
                self._finish_project_bundle_import_processing(restore_previous=True)
                return
        except Exception as error:
            self._finish_project_bundle_import_processing(restore_previous=True)
            _show_error(
                window or self.main_window or self.welcome_window,
                "Import FPVS Studio Project Error",
                error,
            )
            return
        if window is not None:
            window.finish_bundle_import_processing(restore_previous=False)
        self._open_document(document)

    @Slot(object)
    def _on_import_project_bundle_failed(self, error: object) -> None:
        window = self._import_bundle_processing_window
        progress_dialog = self._import_bundle_processing_dialog
        failure = _coerce_exception(error)
        message = describe_error("Import project", failure)
        if not isinstance(failure, (ValueError, FileNotFoundError)):
            _LOGGER.error("Project import failed", exc_info=failure)

        def show_details(parent: QWidget) -> None:
            _show_error(parent, "Import Project Error", failure)

        if progress_dialog is not None:
            if window is not None:
                window.finish_bundle_import_processing(restore_previous=True)
            welcome = self.welcome_window
            if welcome is not None:
                progress_dialog.finished.connect(
                    lambda _result: welcome.set_import_busy(False),
                    Qt.ConnectionType.SingleShotConnection,
                )
            progress_dialog.set_error(message, show_details)
        elif window is not None:
            window.show_bundle_import_error(message, show_details)

    @Slot()
    def _on_import_project_bundle_finished(self) -> None:
        progress_bridge = self._import_bundle_progress_bridge
        if progress_bridge is not None:
            progress_bridge.stage_changed.disconnect(self._on_import_project_bundle_stage_changed)
            progress_bridge.deleteLater()
        self._active_import_bundle_task = None
        self._import_bundle_progress_bridge = None
        self._import_bundle_processing_window = None
        self._import_bundle_processing_dialog = None

    def _finish_project_bundle_import_processing(self, *, restore_previous: bool) -> None:
        window = self._import_bundle_processing_window
        if window is not None:
            window.finish_bundle_import_processing(restore_previous=restore_previous)
        progress_dialog = self._import_bundle_processing_dialog
        if progress_dialog is not None:
            progress_dialog.finish()
        if self.welcome_window is not None:
            self.welcome_window.set_import_busy(False)

    def _confirm_imported_display_settings(
        self,
        document: ProjectDocument,
        *,
        parent: QWidget | None,
    ) -> bool:
        dialog = ImportDisplaySettingsDialog(document.project.settings.display, parent=parent)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return False
        if not dialog.should_apply_updates:
            return True
        document.update_display_settings(**dialog.display_updates())
        document.save()
        return True

    def load_manageable_project_entries(self) -> list[ProjectManagementEntry]:
        """Return projects contained by the configured FPVS Studio root."""

        self.load_fpvs_root_dir()
        return _read_project_management_entries(
            self._fpvs_root_dir, self._current_project_root(), roots=self._discover_project_roots(),
        )

    def _discover_project_roots(self) -> list[Path]:
        root_dir = self._fpvs_root_dir
        return discover_project_roots(root_dir) if root_dir is not None else []

    def _open_managed_project(
        self, dialog: ManageProjectsDialog, project_root: str, *, show_versions: bool = False,
    ) -> None:
        root = Path(project_root)
        if show_versions and self.main_window is not None and self._current_project_root() == root:
            dialog.accept()
            self.main_window.show_experiment_version_history()
            return
        if self.main_window is not None and not self.main_window.prepare_project_handoff():
            return
        dialog.accept()
        if show_versions:
            def open_history() -> None:
                if self.main_window is not None:
                    self.main_window.show_experiment_version_history()

            self.request_open_project(root, on_opened=open_history)
        else:
            self.request_open_project(root)

    def _delete_managed_project(self, dialog: ManageProjectsDialog, project_root: str) -> None:
        self.delete_project(Path(project_root), parent=dialog)
        self._refresh_managed_projects(dialog)

    def _change_managed_state(
        self, dialog: ManageProjectsDialog, root: str, *,
        complete: bool | None = None, archived: bool | None = None,
    ) -> None:
        from fpvs_studio.core.study_lifecycle import set_archived
        from fpvs_studio.gui.study_collection import change_collection

        current = self.main_window if self._current_project_root() == Path(root) else None
        if current and (current.is_launch_busy() or not current.flush_pending_edits()):
            return
        try:
            if archived is not None:
                set_archived(Path(root), archived)
            elif complete is not None and not change_collection(dialog, Path(root), complete):
                return
            if current:
                current.refresh_study_state()
        except Exception as error:
            _show_error(dialog, "Project Status", error)
            return
        self._refresh_managed_projects(dialog, selected_root=root)

    def _rename_managed_project(self, dialog: ManageProjectsDialog, project_root: str) -> None:
        root = Path(project_root)
        current = (
            self.main_window if self._current_project_root() == self._normalize_path(root) else None
        )
        if current is not None and not current.flush_pending_edits():
            QMessageBox.information(
                dialog, "Finish the current edit",
                "Finish the current image operation or correct the pending design before renaming.",
            )
            return
        try:
            project = (
                current.document.project if current else load_project_file(project_json_path(root))
            )
            name, accepted = QInputDialog.getText(
                dialog, "Rename Project",
                "Project name (the folder name stays the same):", text=project.meta.name,
            )
            if not accepted:
                return
            if current is not None:
                current.document.rename_saved_project(name)
            else:
                rename_project(root, name, expected_project=project)
        except Exception as error:
            _show_error(dialog, "Rename Project Error", error)
            return
        dialog.filter_edit.clear()
        self._refresh_managed_projects(dialog, selected_root=project_root)

    def delete_project(self, project_root: Path, *, parent: QWidget | None = None) -> bool:
        """Move an existing FPVS project folder to the Recycle Bin after confirmation."""

        normalized_root = self._normalize_path(project_root)
        if self._current_project_root() == normalized_root:
            QMessageBox.warning(
                parent,
                "Delete Project",
                "The currently open project cannot be deleted. Open a different project "
                "before deleting this project folder.",
            )
            return False
        if not project_root.exists():
            self.remove_recent_project_root(project_root)
            QMessageBox.warning(
                parent,
                "Delete Project",
                "This project folder no longer exists. It was removed from Recent Projects.",
            )
            return False
        if not project_root.is_dir() or not project_json_path(project_root).is_file():
            QMessageBox.warning(
                parent,
                "Delete Project",
                "Only folders containing an FPVS Studio project.json file can be deleted.",
            )
            return False

        try:
            project = load_project_file(project_json_path(project_root))
            project_name = project.meta.name
        except Exception as error:
            _show_error(parent, "Delete Project Error", error)
            return False

        trash_name = "Trash" if sys.platform == "darwin" else "Recycle Bin"
        answer = QMessageBox.question(
            parent,
            f"Move Project to {trash_name}",
            f'Are you sure you want to move this project to the {trash_name}?\n\n'
            f'"{project_name}"\n\n'
            f"Folder:\n{project_root}\n\n"
            f"You can restore it from the {trash_name} until it is emptied.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False

        try:
            _move_project_tree_to_recycle_bin(project_root)
            if (os.name == "nt" and project_root.exists()
                    and not project_json_path(project_root).exists()):
                _remove_project_tree(project_root)
            if project_root.exists():
                raise OSError(
                    "The system did not fully move this project folder: "
                    f"{project_root}"
                )
        except Exception as error:
            _show_error(parent, "Delete Project Error", error)
            return False

        self.remove_recent_project_root(project_root)
        return True

    def _current_project_root(self) -> Path | None:
        if self.main_window is None:
            return None
        return self._normalize_path(self.main_window.document.project_root)

    @staticmethod
    def _normalize_path(path: Path) -> Path:
        return Path(path).expanduser().resolve()


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", wintypes.WORD),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def _move_project_tree_to_recycle_bin(project_root: Path) -> None:
    """Move a project tree to the native Recycle Bin/Trash on Windows/macOS."""

    if sys.platform == "darwin":
        from fpvs_studio.gui.native_files import move_to_macos_trash

        move_to_macos_trash(project_root)
        return
    if os.name != "nt":
        _remove_project_tree(project_root)
        return

    file_operation = _SHFILEOPSTRUCTW()
    file_operation.hwnd = None
    file_operation.wFunc = 0x0003  # FO_DELETE
    file_operation.pFrom = f"{project_root.resolve()}\0\0"
    file_operation.pTo = None
    file_operation.fFlags = 0x0040 | 0x0010 | 0x0400 | 0x0004
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        raise OSError("Windows shell APIs are unavailable.")
    result = windll.shell32.SHFileOperationW(ctypes.byref(file_operation))
    if result != 0:
        raise OSError(
            result,
            f"Windows could not move this project to the Recycle Bin: {project_root}",
        )
    if file_operation.fAnyOperationsAborted:
        raise OSError(f"Move to Recycle Bin was canceled for this project: {project_root}")


def _remove_project_tree(project_root: Path) -> None:
    """Remove a project tree, retrying Windows read-only permission failures."""

    def _make_writable_and_retry(
        function: Callable[[str], object],
        path: str,
        exc_info: tuple[type[BaseException], BaseException, TracebackType],
    ) -> None:
        error = exc_info[1]
        if not isinstance(error, PermissionError):
            raise error
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE | stat.S_IEXEC)
        function(path)

    shutil.rmtree(project_root, onerror=_make_writable_and_retry)
