"""PySide6 application bootstrap and process-level window startup. It creates the
QApplication instance and hands control to the GUI controller that loads project,
preprocessing, and launch workflows. This module owns desktop app initialization only,
not persistent model truth or runtime execution logic."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QStyle

from fpvs_studio import APP_NAME
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.crash_report_controller import crash_report_controller
from fpvs_studio.gui.error_dialogs import install_error_reporting
from fpvs_studio.gui.qt_diagnostics import install_qt_diagnostics
from fpvs_studio.gui.update_lifecycle import update_lifecycle

_APP_ICON_PATH = Path(__file__).resolve().parent.parent / "assets" / "fpvs-studio.ico"


def _ensure_application_icon(app: QApplication) -> None:
    if not app.windowIcon().isNull():
        return
    if _APP_ICON_PATH.is_file():
        app_icon = QIcon(str(_APP_ICON_PATH))
        if not app_icon.isNull():
            app.setWindowIcon(app_icon)
            return
    fallback_icon = app.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
    if not fallback_icon.isNull():
        app.setWindowIcon(fallback_icon)


def create_application(argv: list[str] | None = None) -> QApplication:
    """Create or reuse the shared QApplication instance."""

    install_qt_diagnostics()
    instance = QApplication.instance()
    if isinstance(instance, QApplication):
        app = instance
    else:
        app = QApplication(argv or sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    _ensure_application_icon(app)
    install_error_reporting(app)
    return app


def run_gui_app(argv: list[str] | None = None) -> int:
    """Run the FPVS Studio authoring GUI."""

    from PySide6.QtWidgets import QMessageBox

    from fpvs_studio.updates.maintenance import register_running_studio

    app = create_application(argv)
    if not register_running_studio():
        QMessageBox.information(
            None, APP_NAME, "Wait for maintenance to finish before opening Studio.",
        )
        return 1
    controller = StudioController(app)
    lifecycle = update_lifecycle(app)
    lifecycle.begin_startup()
    crash_report_controller().start()
    startup_errors: list[Exception] = []

    def _show_initial_window() -> None:
        try:
            # This does not depend on a project root, release metadata, or a network
            # check. It runs even if first-run root-folder onboarding is canceled.
            controller.start_update_cache_housekeeping()
            controller.show_welcome()
            controller.prompt_for_library_access()
        except Exception as error:
            startup_errors.append(error)
            lifecycle.request_shutdown()
        finally:
            lifecycle.finish_startup()
        if controller.welcome_window is None and controller.main_window is None:
            lifecycle.request_shutdown()

    QTimer.singleShot(0, _show_initial_window)
    exit_code = lifecycle.run_event_loop()
    if startup_errors:
        raise startup_errors[0]
    return exit_code
