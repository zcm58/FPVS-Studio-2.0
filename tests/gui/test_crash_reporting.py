"""Visible automatic-reporting tests with synthetic delivery and no sign-in."""

from __future__ import annotations

import json
import logging
from threading import Event

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPalette
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel
from tests.gui.helpers import assert_visible_children_within_parent, select_settings_category

from fpvs_studio.gui import crash_report_controller as module
from fpvs_studio.gui.settings_dialog import AppSettingsDialog
from fpvs_studio.gui.update_lifecycle import UpdateTaskResult
from fpvs_studio.support import diagnostics
from fpvs_studio.support.client import (
    SERVICE_ORIGIN,
    ReportCancelled,
    ReportClient,
    ReportServiceError,
)
from fpvs_studio.support.crash_reporting import CrashConsent, CrashSession, CrashStore


def test_welcome_and_project_activity_are_categorical(controller, qtbot, tmp_path, monkeypatch):
    log = diagnostics.DiagnosticLogging(tmp_path)
    monkeypatch.setattr(diagnostics, "_active_logging", log)
    controller.show_welcome()
    assert log.activity == "application"
    assert controller.create_project("Synthetic project", tmp_path) is not None
    qtbot.addWidget(controller.main_window)
    assert log.activity == "project"


class FakeJob(QObject):
    finished = Signal(object)

    def __init__(self, callback):
        super().__init__()
        self.callback = callback
        self.cancel_event = Event()

    def cancel(self):
        self.cancel_event.set()

    def complete(self):
        try:
            value = self.callback(lambda *args: None, self.cancel_event)
            result = UpdateTaskResult(value=value)
        except Exception as error:
            result = UpdateTaskResult(error=error)
        self.finished.emit(result)


class FakeLifecycle(QObject):
    shutdown_started = Signal()
    is_shutting_down = False

    def __init__(self):
        super().__init__()
        self.jobs = []

    def start_task(self, callback, **kwargs):
        job = FakeJob(callback)
        self.jobs.append((job, kwargs))
        return job


@pytest.mark.parametrize("size", [(860, 560), (1000, 680)])
@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"], ids=["light", "dark"])
@pytest.mark.parametrize(
    ("enabled", "message", "busy"),
    [
        (True, "", False),
        (False, "", False),
        (True, "Connecting to the reporting service…", True),
        (True, "Delivery is unavailable. Queued reports stay on this computer and will be retried.",
         False),
        (False, "Access revocation will retry when connected.", False),
        (False, "Could not read or save the setting. No reports will be sent this launch.", False),
    ],
    ids=["enabled", "off", "registering", "delivery-error", "revocation",
         "preference-error"],
)
def test_settings_diagnostics_fit_and_bind(
    qtbot, tmp_path, size, background, enabled, message, busy,
):
    changes = []
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path,
        on_automatic_crash_reports_changed=changes.append,
    )
    qtbot.addWidget(dialog)
    assert dialog.crash_reports_checkbox.isChecked()
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    dialog.setPalette(palette)
    dialog.resize(*size)
    select_settings_category(dialog, "Diagnostics")
    dialog.set_crash_reporting_state(enabled, message, busy)
    dialog.show()
    QApplication.processEvents()
    assert dialog.size().toTuple() == size
    assert dialog.crash_reports_checkbox.toolTip() == message
    assert dialog.crash_reports_checkbox.accessibleDescription() == message
    assert dialog.crash_reports_checkbox.isChecked() == enabled
    assert dialog.crash_reports_checkbox.isEnabled()  # Opt-out never waits for HTTP.
    assert not changes

    page = dialog.pages.currentWidget()
    assert page.findChildren(QCheckBox) == [dialog.crash_reports_checkbox]
    details = page.findChild(QLabel, "automatic_crash_reports_details")
    assert details.isVisible() and details.wordWrap()
    assert details.height() >= details.heightForWidth(details.width())
    assert dialog.crash_reports_status.isVisible() is bool(message)
    assert dialog.crash_reports_status.text() == message
    for term in ("maintainer", "project data", "stimuli", "participant records",
                 "raw error messages", "full logs"):
        assert term in details.text()
    inventory = dialog.report_disclosure._details
    assert not inventory.isVisible()
    assert dialog.crash_reports_checkbox.width() >= dialog.crash_reports_checkbox.sizeHint().width()
    dialog.navigation.setFocus()
    qtbot.keyClick(dialog.navigation, Qt.Key.Key_Tab)
    assert dialog.focusWidget() is dialog.crash_reports_checkbox
    qtbot.keyClick(dialog.crash_reports_checkbox, Qt.Key.Key_Tab)
    assert dialog.focusWidget() is dialog.report_disclosure
    qtbot.keyClick(dialog.report_disclosure, Qt.Key.Key_Space)
    QApplication.processEvents()
    assert inventory.isVisible() and dialog.focusWidget() is dialog.report_disclosure
    text = " ".join(label.text() for label in inventory.findChildren(QLabel))
    for term in ("CPU", "GPU", "memory", "operating system", "software", "operation",
                 "Windows Application Error", "faulting module name and version",
                 "exception code", "fault offset", "time of the incident"):
        assert term in text
    assert not changes
    assert_visible_children_within_parent(dialog)
    assert page.verticalScrollBar().maximum() == 0
    dialog.crash_reports_checkbox.click()
    assert changes == [not enabled]


def controller(tmp_path, monkeypatch, transport):
    lifecycle = FakeLifecycle()
    monkeypatch.setattr(module, "update_lifecycle", lambda app=None: lifecycle)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: pytest.fail("browser opened"))
    monkeypatch.setattr(
        module, "QMessageBox", lambda *_: pytest.fail("startup opened a prompt"), raising=False,
    )
    value = module.CrashReportController(
        QApplication.instance(),
        root=tmp_path,
        client=ReportClient(SERVICE_ORIGIN, transport=transport),
    )
    return value, lifecycle


def registration(method, url, data, headers):
    assert url.endswith("/v1/crash-installations")
    body = json.loads(data)
    assert set(body) == {"schema_version", "installation_id"}
    return json.dumps({"installation_id": body["installation_id"], "state": "registered"}).encode()


@pytest.mark.parametrize("legacy_preference", [False, True], ids=["fresh", "legacy-default-on"])
def test_default_on_startup_registers_in_background_without_prompt(
    qapp, tmp_path, monkeypatch, legacy_preference,
):
    if legacy_preference:
        CrashStore(tmp_path).save_consent(CrashConsent(enabled=True, expanded_disclosed=False))
    requests = []
    capture = []
    monkeypatch.setattr(
        module, "refresh_automatic_capture", lambda *, enabled: capture.append(enabled),
    )

    def transport(*args):
        requests.append(args)
        return registration(*args)

    value, lifecycle = controller(tmp_path, monkeypatch, transport)
    before = set(qapp.topLevelWidgets())
    value.start()
    assert not value.busy and not capture and not requests
    lifecycle.jobs[-1][0].complete()  # Local preference.
    assert capture == [True]
    assert value.enabled and value.busy
    assert value.status == "Connecting to the reporting service…"
    assert requests == []
    lifecycle.jobs[-1][0].complete()  # Background registration, empty outbox.
    assert set(qapp.topLevelWidgets()) == before
    assert value.enabled and not value.busy
    assert not value.status
    assert CrashStore(tmp_path).consent().registered
    assert len(requests) == 1
    value.start()
    lifecycle.jobs[-1][0].complete()
    lifecycle.jobs[-1][0].complete()
    assert len(requests) == 1
    value.deleteLater()


def test_saved_opt_out_has_no_http_or_capture_on_startup(tmp_path, monkeypatch):
    CrashStore(tmp_path).save_consent(CrashConsent(enabled=False))
    monkeypatch.setattr(
        module, "refresh_automatic_capture", lambda **_: pytest.fail("capture after opt-out"),
    )
    value, lifecycle = controller(
        tmp_path, monkeypatch, lambda *args: pytest.fail("HTTP after opt-out")
    )
    value.start()
    lifecycle.jobs[-1][0].complete()
    assert not value.enabled and not value.busy
    assert not value.status
    assert len(lifecycle.jobs) == 1
    assert not CrashStore(tmp_path).consent().enabled
    value.deleteLater()


def test_can_disable_offline_and_stay_off_after_restart(tmp_path, monkeypatch):
    def unavailable(*args):
        raise ReportServiceError("Synthetic unavailable service")

    value, lifecycle = controller(tmp_path, monkeypatch, unavailable)
    value.start()
    lifecycle.jobs[-1][0].complete()
    lifecycle.jobs[-1][0].complete()
    assert value.enabled and "unavailable" in value.status
    assert value.store().consent().enabled
    value.configure(False)
    lifecycle.jobs[-1][0].complete()  # Local opt-out precedes remote revocation.
    assert not value.store().consent().enabled
    lifecycle.jobs[-1][0].complete()  # Offline revocation keeps the local choice.
    assert not value.enabled and value.store().consent().revoke_pending
    value.deleteLater()
    restarted, restarted_lifecycle = controller(tmp_path, monkeypatch, unavailable)
    restarted.start()
    restarted_lifecycle.jobs[-1][0].complete()
    restarted_lifecycle.jobs[-1][0].complete()
    assert not restarted.enabled
    restarted.deleteLater()


def test_opt_out_during_registration_cancels_before_request(tmp_path, monkeypatch):
    calls = []

    def transport(method, url, data, headers):
        calls.append(url)
        assert url.endswith("/revoke")
        raise ReportServiceError("Unknown synthetic grant", status=401)

    value, lifecycle = controller(tmp_path, monkeypatch, transport)
    value.start()
    lifecycle.jobs[-1][0].complete()
    network_job = lifecycle.jobs[-1][0]
    value.configure(False)
    assert network_job.cancel_event.is_set()
    network_job.complete()
    lifecycle.jobs[-1][0].complete()
    lifecycle.jobs[-1][0].complete()
    assert not value.store().consent().enabled and not value.enabled
    assert not any(url.endswith("/crash-installations") for url in calls)
    value.deleteLater()


def test_lost_registration_response_keeps_default_on_and_retries_same_identity(
    tmp_path, monkeypatch
):
    calls = []

    def transport(*args):
        calls.append(args)
        if len(calls) == 1:
            raise ReportServiceError("Synthetic lost response")
        return registration(*args)

    value, lifecycle = controller(tmp_path, monkeypatch, transport)
    value.start()
    lifecycle.jobs[-1][0].complete()
    lifecycle.jobs[-1][0].complete()
    assert value.enabled and not value.store().consent().registered
    assert "unavailable" in value.status
    value._upload()
    lifecycle.jobs[-1][0].complete()
    assert calls[0] == calls[1]
    assert value.store().consent().registered and not value.status
    value.deleteLater()


@pytest.mark.parametrize("status", [401, 429, 503])
def test_registration_failure_logs_safe_details_and_keeps_reporting_enabled(
    tmp_path, monkeypatch, caplog, status,
):
    def unavailable(*args):
        raise ReportServiceError("private-response-body synthetic-secret-token", status=status)

    value, lifecycle = controller(tmp_path, monkeypatch, unavailable)
    value.start()
    lifecycle.jobs[-1][0].complete()
    with caplog.at_level(logging.WARNING, logger=module.__name__):
        lifecycle.jobs[-1][0].complete()
    assert value.enabled and value.store().consent().enabled
    assert not value.busy and value._retry.isActive()
    assert "Delivery is unavailable" in value.status
    assert "operation=sync" in caplog.text
    assert "error_type=ReportServiceError" in caplog.text
    assert f"http_status={status}" in caplog.text
    assert "private-response-body" not in caplog.text
    assert "synthetic-secret-token" not in caplog.text
    value.deleteLater()


def test_expected_registration_cancellation_is_not_logged_as_failure(
    tmp_path, monkeypatch, caplog,
):
    def cancelled(*args):
        raise ReportCancelled("private cancellation message")

    value, lifecycle = controller(tmp_path, monkeypatch, cancelled)
    value.start()
    lifecycle.jobs[-1][0].complete()
    with caplog.at_level(logging.INFO, logger=module.__name__):
        lifecycle.jobs[-1][0].complete()
    assert value.enabled and "Delivery is unavailable" in value.status
    assert value._retry.isActive()
    assert "canceled (operation=sync)" in caplog.text
    assert not any(record.levelno >= logging.WARNING for record in caplog.records)
    assert "private cancellation message" not in caplog.text
    value.deleteLater()


def test_reenable_revokes_old_access_before_registering_new_generation(tmp_path, monkeypatch):
    store = CrashStore(tmp_path)
    first = store.consent()
    store.disable()
    requests = []

    def transport(method, url, data, headers):
        requests.append(url)
        return (
            b'{"state":"revoked"}'
            if url.endswith("/revoke")
            else registration(method, url, data, headers)
        )

    value, lifecycle = controller(tmp_path, monkeypatch, transport)
    value.configure(True)
    lifecycle.jobs[-1][0].complete()
    lifecycle.jobs[-1][0].complete()
    assert requests[0].endswith("/revoke") and requests[1].endswith("/crash-installations")
    assert value.store().consent().installation_id != first.installation_id
    assert value.enabled and value.store().consent().registered
    value.deleteLater()


def test_reenable_saves_while_revocation_is_in_flight(tmp_path, monkeypatch):
    store = CrashStore(tmp_path)
    disabled = store.disable()
    requests = []

    def transport(method, url, data, headers):
        requests.append(url)
        if url.endswith("/revoke"):
            return b'{"state":"revoked"}'
        return registration(method, url, data, headers)

    value, lifecycle = controller(tmp_path, monkeypatch, transport)
    value.start()
    lifecycle.jobs[-1][0].complete()
    revoke_work = lifecycle.jobs[-1][0]
    value.configure(True)
    assert revoke_work.cancel_event.is_set()
    assert lifecycle.jobs[-1][0] is not revoke_work
    lifecycle.jobs[-1][0].complete()  # Local preference never waits for the network worker.
    assert store.consent().enabled and store.consent().revoke_pending
    assert not requests
    revoke_work.complete()
    lifecycle.jobs[-1][0].complete()
    active = store.consent()
    assert active.enabled and active.registered and not active.revoke_pending
    assert active.installation_id != disabled.installation_id
    assert [path.rsplit("/", 1)[-1] for path in requests] == ["revoke", "crash-installations"]
    value.deleteLater()


def test_shutdown_during_registration_preserves_preference(tmp_path, monkeypatch):
    value, lifecycle = controller(tmp_path, monkeypatch, lambda *args: pytest.fail("HTTP"))
    value.start()
    lifecycle.jobs[-1][0].complete()
    network_job = lifecycle.jobs[-1][0]
    lifecycle.is_shutting_down = True
    lifecycle.shutdown_started.emit()
    assert network_job.cancel_event.is_set()
    assert len(lifecycle.jobs) == 2
    assert value.store().consent().enabled
    value.deleteLater()


def test_shutdown_flushes_pending_opt_out_without_http(tmp_path, monkeypatch):
    value, lifecycle = controller(tmp_path, monkeypatch, lambda *args: pytest.fail("HTTP"))
    value.start()
    lifecycle.jobs[-1][0].complete()
    value.configure(False)
    lifecycle.is_shutting_down = True
    lifecycle.shutdown_started.emit()
    job, options = lifecycle.jobs[-1]
    assert options["finish_on_shutdown"]
    job.complete()
    assert not value.store().consent().enabled
    value.deleteLater()


def test_bad_local_preference_disables_delivery_without_http(tmp_path, monkeypatch):
    (CrashStore(tmp_path).folder() / "consent.json").write_text("invalid")
    value, lifecycle = controller(tmp_path, monkeypatch, lambda *args: pytest.fail("HTTP"))
    value.start()
    lifecycle.jobs[-1][0].complete()
    assert not value.enabled and "No reports will be sent" in value.status
    assert len(lifecycle.jobs) == 1 and not value._retry.isActive()
    value.deleteLater()


def test_disabled_service_pauses_default_on_without_network(tmp_path, monkeypatch):
    value, lifecycle = controller(tmp_path, monkeypatch, lambda *args: pytest.fail("HTTP"))
    value.client = ReportClient()
    value.start()
    lifecycle.jobs[-1][0].complete()
    assert value.enabled and "paused" in value.status
    assert len(lifecycle.jobs) == 1
    value.deleteLater()


def test_expired_grant_is_registered_again_without_browser_or_losing_reports(tmp_path, monkeypatch):
    from uuid import uuid4

    monkeypatch.setattr("fpvs_studio.support.crash_reporting.process_alive", lambda pid: False)
    store = CrashStore(tmp_path)
    consent = store.consent()
    store.mark_registered(consent.installation_id, Event())
    store.save_session(
        CrashSession(
            session_id=uuid4(),
            pid=123456,
            os_version="test",
            os_family="Windows",
            installation_id=consent.installation_id,
            generation=consent.workflow_generation,
        )
    )
    requests = []

    def transport(method, url, data, headers):
        requests.append(url)
        if url.endswith("/crash-reports"):
            raise ReportServiceError("Synthetic expired grant", status=401)
        return registration(method, url, data, headers)

    value, lifecycle = controller(tmp_path, monkeypatch, transport)
    value.start()
    lifecycle.jobs[-1][0].complete()
    lifecycle.jobs[-1][0].complete()
    assert value.enabled and not value.store().consent().registered
    assert len(value.store().pending()) == 1
    value._upload()
    lifecycle.jobs[-1][0].complete()
    assert requests == [
        SERVICE_ORIGIN + "/v1/crash-reports",
        SERVICE_ORIGIN + "/v1/crash-installations",
    ]
    assert value.store().consent().installation_id == consent.installation_id
    assert len(value.store().pending()) == 1 and not value.status
    value.deleteLater()


def test_native_fatal_is_recovered_for_default_enabled_first_session(tmp_path):
    import subprocess
    import sys

    store = CrashStore(tmp_path)
    script = """
import sys
from pathlib import Path
if sys.platform == "win32":
    import ctypes
    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)
    ctypes.CDLL("ucrtbase")._set_abort_behavior(0, 0x0003)
from fpvs_studio.support.diagnostics import DiagnosticLogging
logging = DiagnosticLogging(Path(sys.argv[1]), capture_native=True)
logging.start()
assert logging.ready.wait(5)
from fpvs_studio.gui.qt_diagnostics import install_qt_diagnostics
from PySide6.QtCore import qFatal
install_qt_diagnostics()
qFatal("Synthetic fatal; private participant detail must not enter automatic reports")
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)], capture_output=True, timeout=15
    )
    assert result.returncode != 0
    events = store.recover()
    assert len(events) == 1 and events[0].report.crash_type == "native_fault"
    assert events[0].report.stack
    assert "private" not in events[0].model_dump_json()
    assert any(
        frame.module == "fpvs_studio/support/diagnostics.py" for frame in events[0].report.stack
    )


def test_real_worker_keeps_gui_responsive_and_retains_opt_out_after_settings_close(
    qapp,
    qtbot,
    tmp_path,
    monkeypatch,
):
    from uuid import uuid4

    from PySide6.QtCore import QThread, QTimer

    from fpvs_studio.gui.update_lifecycle import UpdateLifecycle

    entered, release = Event(), Event()
    requests = []
    original_auto_quit = qapp.quitOnLastWindowClosed()
    qapp.setQuitOnLastWindowClosed(False)
    lifecycle = UpdateLifecycle(qapp, quit_callback=lambda: None)
    monkeypatch.setattr(qapp, "_fpvs_update_lifecycle", lifecycle, raising=False)
    monkeypatch.setattr("fpvs_studio.support.crash_reporting.process_alive", lambda pid: False)
    store = CrashStore(tmp_path)
    consent = store.consent()
    store.save_session(CrashSession(
        session_id=uuid4(), pid=123456, os_version="Synthetic OS",
        installation_id=consent.installation_id,
        os_family="Windows", generation=consent.workflow_generation,
    ))
    assert len(store.recover()) == 1

    def transport(method, url, data, headers):
        assert QThread.currentThread() != qapp.thread()
        requests.append(url)
        if url.endswith("/revoke"):
            return b'{"state":"revoked"}'
        entered.set()
        assert release.wait(5)
        return registration(method, url, data, headers)

    value = module.CrashReportController(
        qapp,
        root=tmp_path,
        client=ReportClient(SERVICE_ORIGIN, transport=transport),
    )
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, on_automatic_crash_reports_changed=value.configure
    )
    qtbot.addWidget(dialog)
    select_settings_category(dialog, "Diagnostics")
    value.changed.connect(dialog.set_crash_reporting_state)
    dialog.show()
    try:
        value.start()
        qtbot.waitUntil(entered.is_set, timeout=5000)
        ticks = []
        QTimer.singleShot(0, lambda: ticks.append(True))
        qtbot.waitUntil(lambda: bool(ticks))
        assert value.busy and dialog.crash_reports_checkbox.isEnabled()
        dialog.crash_reports_checkbox.click()
        assert not value.enabled
        qtbot.waitUntil(lambda: value._preference_job is None, timeout=5000)
        assert not release.is_set()  # The HTTP request is still blocked.
        assert lifecycle.has_active_jobs
        restarted_store = CrashStore(tmp_path)
        assert not restarted_store.consent().enabled
        assert restarted_store.pending() == []
        assert restarted_store.recover() == []  # A crash/restart cannot restore reporting.
        dialog.close()
        release.set()
        qtbot.waitUntil(lambda: not lifecycle.has_active_jobs, timeout=5000)
        assert not value.store().consent().enabled
        assert not value.store().consent().revoke_pending
        assert not any(url.endswith("/crash-reports") for url in requests)
    finally:
        release.set()
        lifecycle.request_shutdown()
        qtbot.waitUntil(lambda: not lifecycle.has_active_jobs, timeout=10000)
        qapp.removeEventFilter(lifecycle)
        qapp.lastWindowClosed.disconnect(lifecycle._last_window_closed)
        qapp.aboutToQuit.disconnect(lifecycle._about_to_quit)
        value.deleteLater()
        lifecycle.deleteLater()
        qapp.setQuitOnLastWindowClosed(original_auto_quit)


def test_shutdown_preserves_latest_choice_while_a_preference_write_is_pending(
    tmp_path, monkeypatch,
):
    value, lifecycle = controller(tmp_path, monkeypatch, lambda *args: pytest.fail("HTTP"))
    value.configure(True)
    first_save = lifecycle.jobs[-1][0]
    value.configure(False)
    assert len(lifecycle.jobs) == 1
    lifecycle.is_shutting_down = True
    lifecycle.shutdown_started.emit()
    first_save.complete()
    last_save, options = lifecycle.jobs[-1]
    assert options["finish_on_shutdown"]
    assert len(lifecycle.jobs) == 2
    last_save.complete()
    assert not CrashStore(tmp_path).consent().enabled
    value.deleteLater()


def test_stale_successful_load_cannot_restore_reporting_after_opt_out(tmp_path, monkeypatch):
    previous = CrashStore(tmp_path).consent()
    value, lifecycle = controller(tmp_path, monkeypatch, lambda *args: pytest.fail("HTTP"))
    value.start()
    load = lifecycle.jobs[-1][0]
    value.configure(False)
    lifecycle.jobs[-1][0].complete()  # Save independently of the old load's completion.
    assert not value.enabled and not CrashStore(tmp_path).consent().enabled
    load.finished.emit(UpdateTaskResult(value=previous))
    assert not value.enabled and not CrashStore(tmp_path).consent().enabled
    value.deleteLater()
