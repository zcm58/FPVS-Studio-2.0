"""Host the same test wizard and confirmed playback from Welcome, without an editor."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Slot
from PySide6.QtWidgets import QDialog, QWidget
from shiboken6 import isValid

from fpvs_studio.gui.bench_session import BenchSession
from fpvs_studio.gui.update_lifecycle import update_lifecycle
from fpvs_studio.gui.window_helpers import _coerce_exception, _show_error_dialog

if TYPE_CHECKING:
    from PySide6.QtGui import QAction

    from fpvs_studio.core.optical_marker import OpticalSettings
    from fpvs_studio.gui.biosemi_port_selector import BioSemiPortSelector
    from fpvs_studio.gui.components import LaunchSurfaceFrame
    from fpvs_studio.gui.data_sharing_controller import DataSharingController
    from fpvs_studio.gui.document import ProjectDocument
    from fpvs_studio.gui.workers import ProgressTask


class WelcomeBenchHost(QWidget):
    """Use an in-memory document only while the wizard or its launch is active."""

    launch_action: QAction
    launch_surface: LaunchSurfaceFrame
    document: ProjectDocument

    def __init__(self) -> None:
        super().__init__()
        self._active_launch_task: ProgressTask | None = None
        self._timing_dialog: QDialog | None = None
        self._bench_session = BenchSession()
        self._last_bench_result: tuple[Path, str] | None = None
        self._pending_bench_result: tuple[Path, str] | None = None
        self._bench_root: Path | None = None
        self._bench_port: BioSemiPortSelector | None = None

    def is_launch_busy(self) -> bool:
        return self._active_launch_task is not None

    def open_bench(self, document: ProjectDocument, sharing: DataSharingController) -> None:
        if self._timing_dialog is not None:
            document.deleteLater()
            self._timing_dialog.raise_()
            self._timing_dialog.activateWindow()
            return
        if self._bench_root != document.project_root:
            self._bench_root = document.project_root
            self._bench_session = BenchSession()
            self._last_bench_result = None
        self.document = document
        document.setParent(self)
        self._sharing = sharing
        try:
            self._show_bench()
        except Exception:
            document.deleteLater()
            raise

    def _show_bench(self, *, show_results: bool = False) -> None:
        from fpvs_studio.gui.biosemi_port_selector import BioSemiPortSelector
        from fpvs_studio.gui.timing_dialog import PhotodiodeTestDialog

        folder, state = self._last_bench_result or (None, None)
        recording = ""
        self._bench_port = None
        if sys.platform == "win32" and not self.document.local_testing_enabled:
            recording = self.document.recording_setup_summary()
            if self.document.recording_configuration["recording_backend"] in (
                "serial", "biosemi_active_three",
            ):
                triggers = self.document.project.settings.triggers
                self._bench_port = BioSemiPortSelector(triggers.serial_port, triggers.baudrate)
                # List ports passively. Never open a port from this dialog.
                self._bench_port.check_button.hide()
                recording = recording.partition(" — ")[0] + " · choose a trigger port"
        dialog = PhotodiodeTestDialog(
            self, self._review_bench, last_folder=folder, last_state=state,
            bench_blocker="Open a project to test a saved sequence.", show_results=show_results,
            document=self.document,
            recording_label=recording, session=self._bench_session, port_selector=self._bench_port,
        )
        self._timing_dialog = dialog
        dialog.finished.connect(self._bench_closed)
        dialog.open()

    @Slot(int)
    def _bench_closed(self, outcome: int) -> None:
        dialog, self._timing_dialog = self._timing_dialog, None
        if dialog is not None:
            dialog.deleteLater()
        if outcome != QDialog.DialogCode.Accepted:
            self.document.deleteLater()

    def _review_bench(
        self, marker: OpticalSettings, notes: dict[str, str], device_name: str,
        software_only: bool = True, *, standard_cycles: int | None = None,
        standard_hz: float | None = None,
    ) -> None:
        from fpvs_studio.gui.main_window import review_timing_validation

        try:
            if standard_cycles is None:
                raise ValueError("Choose Practice or Validation.")
            if not software_only and self._bench_port is not None:
                if not self._bench_port.port:
                    raise ValueError("Choose the USB trigger port shown in Device Manager.")
                self.document.update_trigger_settings(serial_port=self._bench_port.port)
            review_timing_validation(
                self, marker, notes, device_name, software_only,
                standard_cycles=standard_cycles, standard_hz=standard_hz,
            )
        except Exception as error:
            _show_error_dialog(self, "Bench launch blocked", error)
        finally:
            if isValid(self) and not self.is_launch_busy() and isValid(self.document):
                self.document.deleteLater()

    def _confirm_biosemi_recording_started(self) -> bool:
        from fpvs_studio.gui.run_page import BioSemiRecordingConfirmationDialog

        return BioSemiRecordingConfirmationDialog(self).exec() == QDialog.DialogCode.Accepted

    def _notify_session_started(self, on_ready: Callable[[], None]) -> None:
        self.launch_surface.setEnabled(False)
        self._sharing.begin_welcome_bench(on_ready)

    @Slot(object)
    def _on_home_launch_failed(self, error: object) -> None:
        _show_error_dialog(self, "Photodiode Test", _coerce_exception(error))

    @Slot(object)
    def _bench_saved(self, result: tuple[Path, str]) -> None:
        self._pending_bench_result = result

    @Slot()
    def _bench_finished(self) -> None:
        result, self._pending_bench_result = self._pending_bench_result, None
        self._active_launch_task = None
        self.launch_action.setEnabled(True)
        self.launch_surface.setEnabled(True)
        self._sharing.finish_welcome_bench()
        if result is not None and self.isVisible() and not update_lifecycle().is_shutting_down:
            self._last_bench_result = result
            self._bench_session.result_folder = result[0]
            self._show_bench(show_results=True)
        else:
            self.document.deleteLater()
