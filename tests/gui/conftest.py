"""GUI-test fixtures that keep explicitly enabled Qt runs isolated and non-blocking."""

from __future__ import annotations

from pathlib import Path
from time import monotonic, sleep

import pytest
from PySide6.QtCore import QEvent, QObject, QSettings, Signal
from PySide6.QtWidgets import QFileDialog, QMessageBox
from tests.platform_adapters import set_module_platform

from fpvs_studio.core.models import ProjectRecordingSettings
from fpvs_studio.gui import biosemi_port_selector as biosemi_port_module
from fpvs_studio.gui import controller as controller_module
from fpvs_studio.gui import monitor_selection_dialog, refresh_recommendation_dialog
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.create_project_dialog import CreateProjectDialog
from fpvs_studio.gui.recording_dialog import DefaultRecordingHardwareDialog
from fpvs_studio.gui.run_page import RunPage
from fpvs_studio.updates.models import UpdateCheckResult


class _HeldSerialPortJob(QObject):
    finished = Signal(object)

    def cancel(self) -> None:
        pass


@pytest.fixture(scope="session", autouse=True)
def _close_studio_qt_session(qapp):
    """Drain Studio's workers and pytest-qt's deferred widget deletes before native exit."""
    yield
    lifecycle = getattr(qapp, "_fpvs_update_lifecycle", None)
    if lifecycle is not None and lifecycle.has_active_jobs:
        lifecycle.request_shutdown()
        if lifecycle.has_active_jobs:
            lifecycle.run_event_loop()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture(autouse=True)
def _drain_closed_widgets(qapp):
    """Finish deleting widgets closed by pytest-qt before another test starts."""
    yield
    # Deleting a whole window while a short-lived native worker is still
    # returning can deadlock Shiboken. Drain callbacks first without entering
    # a nested event loop (which would also dispatch the deferred deletes).
    lifecycle = getattr(qapp, "_fpvs_update_lifecycle", None)
    if lifecycle is not None:
        cutoff = monotonic() + 10
        while lifecycle._jobs or any(
            thread.objectName() != "fpvs-studio-presentation-thread"
            for thread in lifecycle._threads
        ):
            if monotonic() >= cutoff:
                pytest.fail("Studio background work did not drain before Qt test cleanup.")
            qapp.processEvents()
            sleep(0.002)
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture(autouse=True)
def _disable_native_monitor_selection(monkeypatch) -> None:
    """Individual GUI tests opt in with fake connected Windows displays."""
    set_module_platform(monkeypatch, monitor_selection_dialog, "test")


@pytest.fixture(autouse=True)
def _disable_native_refresh_recommendation(monkeypatch) -> None:
    """Individual GUI tests opt in with a fake Windows mode probe."""
    set_module_platform(monkeypatch, refresh_recommendation_dialog, "test")


@pytest.fixture(autouse=True)
def _guard_biosemi_serial_ports(monkeypatch) -> None:
    """Existing GUI tests never enumerate/open hardware or start serial workers."""

    from types import SimpleNamespace
    from unittest.mock import Mock

    monkeypatch.setattr(
        biosemi_port_module, "update_lifecycle",
        lambda: SimpleNamespace(start_task=lambda *_args, **_kwargs: _HeldSerialPortJob()),
    )
    for name in ("enumerate_serial_ports", "check_serial_port_access"):
        monkeypatch.setattr(
            biosemi_port_module, name,
            Mock(side_effect=AssertionError("GUI tests must use fake serial services")),
        )


@pytest.fixture
def controller(qtbot, qapp, tmp_path: Path) -> StudioController:
    controller = StudioController(qapp)
    controller.startup_update_checks_enabled = False
    fpvs_root_dir = tmp_path / "fpvs-root"
    fpvs_root_dir.mkdir(parents=True, exist_ok=True)
    # Seed the two synthetic preferences in a single atomic INI write. Replacing
    # the same file twice back-to-back can hit a Windows sharing violation.
    recording = ProjectRecordingSettings.model_validate({"recording_backend": "serial"})
    controller._settings.setValue(
        controller_module._DEFAULT_RECORDING_CONFIGURATION_KEY, recording.model_dump_json(),
    )
    controller.save_fpvs_root_dir(fpvs_root_dir)
    assert controller.load_default_recording_configuration() == recording.model_dump(mode="json")
    controller.show_welcome()
    assert controller.welcome_window is not None
    qtbot.addWidget(controller.welcome_window)
    return controller


@pytest.fixture(autouse=True)
def _isolate_release_checks(monkeypatch) -> None:
    """Even a controller created outside the fixture must never contact GitHub."""
    def current_release(current_version, **_kwargs):
        return UpdateCheckResult(
            current_version=current_version, latest_version=current_version,
            update_available=False, release_url=None, release_notes_summary="",
            installer_asset=None, is_prerelease=False,
        )

    monkeypatch.setattr(controller_module, "check_app_updates", current_release)
    monkeypatch.setattr("fpvs_studio.gui.update_dialog.check_app_updates", current_release)


@pytest.fixture(autouse=True)
def _disable_unmocked_reporting_service(monkeypatch) -> None:
    """Default-on diagnostics must never register a real installation from a GUI test."""
    monkeypatch.setenv("FPVS_REPORT_SERVICE_URL", "")


@pytest.fixture(autouse=True)
def _disable_launch_interstitial_delay(monkeypatch) -> None:
    monkeypatch.setattr("fpvs_studio.gui.main_window._LAUNCH_INTERSTITIAL_DURATION_MS", 0)


@pytest.fixture(autouse=True)
def _clear_fpvs_root_setting() -> None:
    """Reset app-level root-folder preference between GUI tests."""

    settings = QSettings(
        QSettings.Format.IniFormat,
        QSettings.Scope.UserScope,
        "FPVS Studio",
        "FPVS Studio",
    )
    settings.remove("companion")
    settings.remove("developer/enabled")
    settings.remove("studioUpdates")
    settings.remove("paths/fpvs_root_dir")
    settings.remove(controller_module._DEFAULT_RECORDING_CONFIGURATION_KEY)
    settings.remove(controller_module._BIOSEMI_RECORDING_CONFIRMATION_KEY)
    settings.remove(controller_module._SOPHIA_MODE_TICKER_KEY)
    settings.remove(controller_module._EXPERIMENT_TEST_MODE_KEY)
    settings.remove(controller_module._TEST_DEMOGRAPHICS_KEY)
    settings.remove(controller_module._AB_PILOT_MODE_KEY)
    settings.remove(controller_module._LEGACY_LINUX_DEVELOPMENT_TEST_MODE_KEY)
    settings.remove(controller_module._RUN_EXPORT_MODE_KEY)
    settings.remove(controller_module._THEME_MODE_KEY)
    settings.remove(controller_module._RECENT_PROJECT_ROOTS_KEY)
    settings.sync()
    yield
    settings.remove("companion")
    settings.remove("developer/enabled")
    settings.remove("studioUpdates")
    settings.remove("paths/fpvs_root_dir")
    settings.remove(controller_module._DEFAULT_RECORDING_CONFIGURATION_KEY)
    settings.remove(controller_module._BIOSEMI_RECORDING_CONFIRMATION_KEY)
    settings.remove(controller_module._SOPHIA_MODE_TICKER_KEY)
    settings.remove(controller_module._EXPERIMENT_TEST_MODE_KEY)
    settings.remove(controller_module._TEST_DEMOGRAPHICS_KEY)
    settings.remove(controller_module._AB_PILOT_MODE_KEY)
    settings.remove(controller_module._LEGACY_LINUX_DEVELOPMENT_TEST_MODE_KEY)
    settings.remove(controller_module._RUN_EXPORT_MODE_KEY)
    settings.remove(controller_module._THEME_MODE_KEY)
    settings.remove(controller_module._RECENT_PROJECT_ROOTS_KEY)
    settings.sync()


@pytest.fixture(autouse=True)
def _stub_modal_dialogs(monkeypatch) -> None:
    """Prevent GUI tests from opening real blocking dialogs."""

    def _accept_default_hardware(dialog: DefaultRecordingHardwareDialog) -> int:
        dialog.hardware_combo.setCurrentIndex(dialog.hardware_combo.findData("serial"))
        return int(DefaultRecordingHardwareDialog.DialogCode.Accepted)

    monkeypatch.setattr(DefaultRecordingHardwareDialog, "exec", _accept_default_hardware)

    monkeypatch.setattr(
        CreateProjectDialog,
        "exec",
        lambda self: int(CreateProjectDialog.DialogCode.Rejected),
    )
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args, **kwargs: "")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: ("", ""))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: int(QMessageBox.StandardButton.Ok))
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda *args, **kwargs: QMessageBox.StandardButton.Ok,
    )
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *args, **kwargs: QMessageBox.StandardButton.Ok,
    )
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Discard,
    )
    monkeypatch.setattr(
        RunPage,
        "_confirm_biosemi_recording_started",
        lambda self: True,
    )
