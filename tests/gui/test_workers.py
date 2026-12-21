"""Tests for GUI worker helpers."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from threading import Event

import pytest
from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QProgressDialog, QPushButton, QWidget
from tests.gui.helpers import assert_visible_children_within_parent

from fpvs_studio.gui import workers
from fpvs_studio.gui.thread_completion import ThreadCompletion
from fpvs_studio.gui.update_lifecycle import UpdateLifecycle
from fpvs_studio.gui.workers import BackgroundTask, ProgressTask
from fpvs_studio.support import diagnostics


class _FakeProgressDialog:
    def __init__(self, label, cancel_text, minimum, maximum, parent) -> None:
        self.label = label
        self.cancel_text = cancel_text
        self.minimum = minimum
        self.maximum = maximum
        self.parent = parent
        self.cancel_button = object()
        self.window_modality = None
        self.minimum_duration = None
        self.shown = False
        self.closed = False

    def setWindowTitle(self, title) -> None:  # noqa: N802
        self.window_title = title

    def setCancelButton(self, button) -> None:  # noqa: N802
        self.cancel_button = button

    def setWindowModality(self, modality) -> None:  # noqa: N802
        self.window_modality = modality

    def setMinimumDuration(self, duration_ms) -> None:  # noqa: N802
        self.minimum_duration = duration_ms

    def show(self) -> None:
        self.shown = True

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def worker_lifecycle(qapp, qtbot, monkeypatch):
    quit_requests: list[bool] = []
    # Earlier launch tests can leave an idle presentation worker owned by
    # the original application lifecycle. Drain it before swapping owners,
    # otherwise the shutdown tests would observe a different thread registry.
    if workers._persistent_thread is not None:
        workers._persistent_thread.quit()
        qtbot.waitUntil(lambda: workers._persistent_thread is None, timeout=10000)
    original_auto_quit = qapp.quitOnLastWindowClosed()
    qapp.setQuitOnLastWindowClosed(False)
    lifecycle = UpdateLifecycle(qapp, quit_callback=lambda: quit_requests.append(True))
    monkeypatch.setattr(qapp, "_fpvs_update_lifecycle", lifecycle, raising=False)
    yield lifecycle, quit_requests
    lifecycle.request_shutdown()
    qtbot.waitUntil(lambda: not lifecycle.has_active_jobs, timeout=10000)
    qapp.removeEventFilter(lifecycle)
    qapp.lastWindowClosed.disconnect(lifecycle._last_window_closed)
    qapp.aboutToQuit.disconnect(lifecycle._about_to_quit)
    lifecycle.deleteLater()
    qapp.setQuitOnLastWindowClosed(original_auto_quit)


@pytest.mark.parametrize("persistent", [False, True])
@pytest.mark.parametrize("reason", ["button", "shutdown", "owner_destroyed"])
def test_optional_probe_cancel_drains_worker_without_blocking_gui(
    qtbot, worker_lifecycle, persistent, reason,
):
    lifecycle, _quit_requests = worker_lifecycle
    parent = QWidget()
    qtbot.addWidget(parent)
    parent.show()
    started, canceled, returned = Event(), Event(), Event()
    cancellation_calls = []
    finished = []

    def callback():
        started.set()
        try:
            assert canceled.wait(3), "GUI cancellation must reach the probe worker"
            raise RuntimeError("Display refresh check canceled.")
        finally:
            returned.set()

    def cancel():
        cancellation_calls.append(True)
        canceled.set()

    task = ProgressTask(
        parent_widget=parent, label="Measuring the connected display refresh rate...",
        callback=callback, window_title="Check Refresh Rate", persistent_thread=persistent,
        cancel_callback=cancel,
    )
    task.finished.connect(lambda: finished.append(True))
    task.start()
    qtbot.waitUntil(started.is_set)
    dialog = task._dialog
    assert dialog is not None
    button = dialog.findChild(QPushButton)
    assert button is not None and button.text() == "Cancel" and button.isEnabled()
    assert button.width() >= button.fontMetrics().horizontalAdvance(button.text())
    assert_visible_children_within_parent(dialog)
    if reason == "button":
        button.click()
    elif reason == "shutdown":
        lifecycle.request_shutdown()
    else:
        parent.deleteLater()
    qtbot.waitUntil(returned.is_set)
    if reason != "owner_destroyed":
        qtbot.waitUntil(lambda: bool(finished))
        qtbot.waitUntil(lambda: not parent.findChildren(QProgressDialog))
    assert cancellation_calls == [True]


def test_successful_optional_probe_does_not_cancel_during_dialog_cleanup(
    qtbot, worker_lifecycle,
):
    parent = QWidget()
    qtbot.addWidget(parent)
    canceled = Event()
    results, finished = [], []
    task = ProgressTask(
        parent_widget=parent, label="Synthetic probe", callback=lambda: 60.0,
        persistent_thread=True, cancel_callback=canceled.set,
    )
    task.succeeded.connect(results.append)
    task.finished.connect(lambda: finished.append(True))
    task.start()
    qtbot.waitUntil(lambda: bool(finished))
    qtbot.waitUntil(lambda: not parent.findChildren(QProgressDialog))
    assert results == [60.0]
    assert not canceled.is_set()


def test_persistent_progress_task_runs_on_stable_presentation_thread(
    qtbot, worker_lifecycle
) -> None:
    parent = QWidget()
    qtbot.addWidget(parent)
    thread_names: list[str] = []
    finished_labels: list[str] = []

    def _run_task(label: str) -> None:
        task = ProgressTask(
            parent_widget=parent,
            label=label,
            callback=lambda: QThread.currentThread().objectName(),
            dialog_factory=_FakeProgressDialog,
            persistent_thread=True,
        )
        task.succeeded.connect(thread_names.append)
        task.finished.connect(lambda: finished_labels.append(label))
        task.start()
        qtbot.waitUntil(lambda: label in finished_labels)

    _run_task("first")
    _run_task("second")

    assert thread_names == [
        "fpvs-studio-presentation-thread",
        "fpvs-studio-presentation-thread",
    ]


@pytest.mark.parametrize("first_fails", [False, True])
def test_overlapping_presentation_tasks_deliver_only_their_own_outcomes(
    qtbot, worker_lifecycle, first_fails, monkeypatch, tmp_path,
) -> None:
    log = diagnostics.DiagnosticLogging(tmp_path)
    monkeypatch.setattr(diagnostics, "_active_logging", log)
    diagnostics.record_activity("project")
    parent = QWidget()
    qtbot.addWidget(parent)
    first_started, first_release = Event(), Event()
    second_started, second_release = Event(), Event()
    outcomes: list[tuple[str, object]] = []
    finished: list[str] = []

    def first_callback():
        first_started.set()
        assert first_release.wait(5)
        if first_fails:
            raise RuntimeError("first error")
        return "first result"

    def second_callback():
        second_started.set()
        assert second_release.wait(5)
        return "second result"

    tasks = []
    for label, callback in (("first", first_callback), ("second", second_callback)):
        task = ProgressTask(
            parent_widget=parent, label=label, callback=callback,
            dialog_factory=_FakeProgressDialog, persistent_thread=True,
        )
        task.succeeded.connect(lambda value, label=label: outcomes.append((label, value)))
        task.failed.connect(lambda error, label=label: outcomes.append((label, str(error))))
        task.finished.connect(lambda label=label: finished.append(label))
        tasks.append(task)
    tasks[0].start()
    try:
        qtbot.waitUntil(first_started.is_set)
        assert log.activity == "presentation"
        tasks[1].start()
        second_dialog = tasks[1]._dialog
        first_release.set()
        qtbot.waitUntil(lambda: "first" in finished)
        qtbot.waitUntil(second_started.is_set)
        assert log.activity == "presentation"
        assert outcomes == [("first", "first error" if first_fails else "first result")]
        assert finished == ["first"]
        assert second_dialog is not None and not second_dialog.closed
    finally:
        first_release.set()
        second_release.set()
    qtbot.waitUntil(lambda: "second" in finished)
    assert log.activity == "project"
    assert outcomes[-1] == ("second", "second result")
    assert finished == ["first", "second"]


def test_shutdown_finishes_queued_presentation_but_drains_active_callback(
    qtbot, worker_lifecycle,
) -> None:
    lifecycle, quit_requests = worker_lifecycle
    parent = QWidget()
    qtbot.addWidget(parent)
    started, release = Event(), Event()
    executed: list[str] = []
    finished: list[str] = []

    def callback():
        started.set()
        assert release.wait(5)
        executed.append("active")

    active = ProgressTask(
        parent_widget=parent, label="active", callback=callback,
        dialog_factory=_FakeProgressDialog, persistent_thread=True,
    )
    queued = ProgressTask(
        parent_widget=parent, label="queued", callback=lambda: executed.append("queued"),
        dialog_factory=_FakeProgressDialog, persistent_thread=True,
    )
    active.finished.connect(lambda: finished.append("active"))
    queued.finished.connect(lambda: finished.append("queued"))
    active.start()
    try:
        qtbot.waitUntil(started.is_set)
        queued.start()
        lifecycle.request_shutdown()
        assert finished == ["queued"]
        assert lifecycle.has_active_jobs
        assert not quit_requests
    finally:
        release.set()
    qtbot.waitUntil(lambda: not lifecycle.has_active_jobs)
    qtbot.waitUntil(lambda: "active" in finished)
    assert executed == ["active"]
    assert finished == ["queued", "active"]


def test_destroying_queued_requester_skips_its_presentation(
    qtbot, worker_lifecycle,
) -> None:
    active_parent, queued_parent = QWidget(), QWidget()
    qtbot.addWidget(active_parent)
    qtbot.addWidget(queued_parent)
    started, release, destroyed = Event(), Event(), Event()
    executed: list[str] = []
    finished: list[str] = []

    def callback():
        started.set()
        assert release.wait(5)
        executed.append("active")

    active = ProgressTask(
        parent_widget=active_parent, label="active", callback=callback,
        dialog_factory=_FakeProgressDialog, persistent_thread=True,
    )
    queued = ProgressTask(
        parent_widget=queued_parent, label="queued", callback=lambda: executed.append("queued"),
        dialog_factory=_FakeProgressDialog, persistent_thread=True,
    )
    sentinel = ProgressTask(
        parent_widget=active_parent, label="sentinel",
        callback=lambda: executed.append("sentinel"),
        dialog_factory=_FakeProgressDialog, persistent_thread=True,
    )
    active.finished.connect(lambda: finished.append("active"))
    queued.finished.connect(lambda: finished.append("queued"))
    sentinel.finished.connect(lambda: finished.append("sentinel"))
    queued_parent.destroyed.connect(destroyed.set)
    active.start()
    try:
        qtbot.waitUntil(started.is_set)
        queued.start()
        sentinel.start()
        queued_parent.deleteLater()
        qtbot.waitUntil(destroyed.is_set)
        assert not finished
    finally:
        release.set()
    qtbot.waitUntil(lambda: "sentinel" in finished)
    assert executed == ["active", "sentinel"]
    assert finished == ["active", "sentinel"]
    lifecycle, _quit_requests = worker_lifecycle
    lifecycle.request_shutdown()
    qtbot.waitUntil(lambda: not lifecycle.has_active_jobs)


@pytest.mark.parametrize("kind", ["background", "progress", "presentation"])
@pytest.mark.parametrize("fails", [False, True])
def test_worker_survives_requester_destruction_and_shutdown(
    qtbot, worker_lifecycle, kind, fails
) -> None:
    lifecycle, quit_requests = worker_lifecycle
    parent = QWidget()
    qtbot.addWidget(parent)
    started = Event()
    release = Event()
    outcomes: list[object] = []
    heartbeats: list[bool] = []

    def callback():
        started.set()
        assert release.wait(5)
        if fails:
            raise RuntimeError("Synthetic network failure")
        return "complete"

    if kind == "background":
        task = BackgroundTask(parent_widget=parent, callback=callback)
    else:
        task = ProgressTask(
            parent_widget=parent,
            label="Synthetic task",
            callback=callback,
            persistent_thread=kind == "presentation",
            dialog_factory=_FakeProgressDialog,
        )
    task.succeeded.connect(outcomes.append)
    task.failed.connect(outcomes.append)
    task.finished.connect(lambda: outcomes.append("finished"))
    task.start()
    try:
        qtbot.waitUntil(started.is_set)
        parent.deleteLater()
        qtbot.wait(1)
        lifecycle.request_shutdown()
        QTimer.singleShot(0, lambda: heartbeats.append(True))
        qtbot.waitUntil(lambda: bool(heartbeats))
        assert lifecycle.has_active_jobs
        assert not quit_requests
    finally:
        release.set()
    qtbot.waitUntil(lambda: not lifecycle.has_active_jobs)
    qtbot.waitUntil(lambda: bool(quit_requests))
    assert outcomes == []


def test_online_job_stays_alive_until_native_cleanup_completes(
    qtbot, worker_lifecycle, monkeypatch
) -> None:
    lifecycle, quit_requests = worker_lifecycle
    native_stopped = Event()
    release = Event()
    outcomes: list[object] = []
    heartbeats: list[bool] = []

    def delayed_join(completion):
        completion.worker_thread.wait()
        native_stopped.set()
        release.wait(5)
        completion._joined.emit()

    monkeypatch.setattr(ThreadCompletion, "_join", delayed_join)
    job = lifecycle.start_task(lambda _progress, _cancel: "synthetic network response")
    job.finished.connect(outcomes.append)
    try:
        qtbot.waitUntil(native_stopped.is_set)
        lifecycle.request_shutdown()
        QTimer.singleShot(0, lambda: heartbeats.append(True))
        qtbot.waitUntil(lambda: bool(heartbeats))
        assert lifecycle.has_active_jobs
        assert job.is_running
        assert not outcomes
        assert not quit_requests
    finally:
        release.set()
    qtbot.waitUntil(lambda: not lifecycle.has_active_jobs)
    assert len(outcomes) == 1
    assert outcomes[0].cancelled


@pytest.mark.parametrize("kind", ["background", "progress", "presentation", "online"])
@pytest.mark.parametrize("shutdown", ["quit", "exit"])
def test_native_process_shutdown_drains_worker_threads(kind, shutdown) -> None:
    # A native abort cannot be tested safely in pytest's own QApplication process.
    # The presentation case exceeds the former five-second teardown wait.
    script = textwrap.dedent('''\
        import time
        from PySide6.QtCore import QTimer, qInstallMessageHandler
        from PySide6.QtWidgets import QApplication, QWidget
        from fpvs_studio.gui.update_lifecycle import update_lifecycle
        from fpvs_studio.gui.workers import BackgroundTask, ProgressTask
        qInstallMessageHandler(lambda kind, context, message: print(message, flush=True))
        app = QApplication([])
        window = QWidget()
        window.setWindowTitle("Studio synthetic worker shutdown")
        app.setQuitOnLastWindowClosed(False)
        window.show()
        lifecycle = update_lifecycle(app)
        kind = KIND
        callback = lambda: time.sleep(6 if kind == "presentation" else 0.5)
        if kind == "online":
            task = lifecycle.start_task(lambda _progress, _cancel: callback())
        elif kind == "background":
            task = BackgroundTask(parent_widget=window, callback=callback)
            task.start()
        else:
            task = ProgressTask(parent_widget=window, label="Synthetic task",
                callback=callback, persistent_thread=kind == "presentation")
            task.start()
        QTimer.singleShot(50, window.deleteLater)
        QTimer.singleShot(100, app.quit if SHUTDOWN == "quit" else lambda: app.exit(23))
        assert lifecycle.run_event_loop() == (0 if SHUTDOWN == "quit" else 23)
        assert not lifecycle.has_active_jobs
        del window, task, lifecycle, app
        print("shutdown complete", flush=True)
    ''').replace("KIND", repr(kind)).replace("SHUTDOWN", repr(shutdown))
    result = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "shutdown complete" in result.stdout


@pytest.mark.parametrize("kind", ["background", "presentation", "online", "reported_online"])
def test_native_worker_reuse_and_fast_online_jobs_survive_collection(kind) -> None:
    script = textwrap.dedent('''\
        import gc
        from PySide6.QtCore import QTimer, qInstallMessageHandler
        from PySide6.QtWidgets import QApplication, QWidget
        from fpvs_studio.gui.error_dialogs import install_error_reporting
        from fpvs_studio.gui.update_lifecycle import update_lifecycle
        from fpvs_studio.gui.workers import BackgroundTask, ProgressTask
        qInstallMessageHandler(lambda kind, context, message: print(message, flush=True))
        app = QApplication([])
        window = QWidget()
        window.setWindowTitle("Studio synthetic worker reuse")
        window.show()
        lifecycle = update_lifecycle(app)
        kind = KIND
        if kind == "reported_online":
            install_error_reporting(app)
        count = 0
        def finished(*_args):
            global count
            count += 1
            gc.collect()
            if count == 30:
                lifecycle.request_shutdown()
            else:
                QTimer.singleShot(0, start)
        def start():
            if kind in ("online", "reported_online"):
                task = lifecycle.start_task(lambda _progress, _cancel: "synthetic response")
            elif kind == "background":
                task = BackgroundTask(parent_widget=window, callback=lambda: "synthetic result")
            else:
                task = ProgressTask(parent_widget=window, label="Synthetic presentation",
                    callback=lambda: "synthetic result", persistent_thread=True)
            task.finished.connect(finished)
            if kind not in ("online", "reported_online"):
                task.start()
        QTimer.singleShot(0, start)
        app.exec()
        assert count == 30
        assert not lifecycle.has_active_jobs
        print("reuse complete", flush=True)
    ''').replace("KIND", repr(kind))
    result = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", script],
        capture_output=True, text=True, timeout=20, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "reuse complete" in result.stdout
