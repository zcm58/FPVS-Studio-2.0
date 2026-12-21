"""Small Qt worker helpers for GUI-triggered backend tasks."""

from __future__ import annotations

from collections.abc import Callable
from threading import Event

from PySide6.QtCore import QObject, Qt, QThread, Signal, SignalInstance, Slot
from PySide6.QtWidgets import QLabel, QProgressDialog, QWidget
from shiboken6 import isValid

from fpvs_studio.gui.components import apply_dialog_theme, mark_text_role
from fpvs_studio.gui.update_lifecycle import update_lifecycle
from fpvs_studio.gui.update_progress import UpdateProgressBar
from fpvs_studio.support.diagnostics import presentation_activity, record_internal_error

ProgressDialogFactory = Callable[[str, str, int, int, QWidget], QProgressDialog]


class ProgressSignalBridge(QObject):
    """Carry string progress updates safely across Qt threads."""

    stage_changed = Signal(str)


class GuiTaskWorker(QObject):
    """Run one backend callback away from the UI thread."""

    succeeded = Signal(object)
    failed = Signal(object)
    finished = Signal()

    def __init__(self, callback: Callable[[], object]) -> None:
        super().__init__()
        self._callback = callback

    @Slot()
    def run(self) -> None:
        try:
            result = self._callback()
        except Exception as error:
            record_internal_error(error, "application")
            self.failed.emit(error)
        else:
            self.succeeded.emit(result)
        finally:
            self.finished.emit()


class _PresentationRequest:
    """Identify one callback and cancel it only while it is still queued."""

    def __init__(self, callback: Callable[[], object]) -> None:
        self.callback = callback
        self.started = Event()
        self.cancelled = Event()


class PersistentThreadTaskWorker(QObject):
    """Run callbacks on one long-lived worker thread.

    PsychoPy's pyglet backend binds its Win32 event loop to the thread that imports it,
    so presentation callbacks must reuse one thread across launches.
    """

    task_requested = Signal(object)
    succeeded = Signal(object, object)
    failed = Signal(object, object)
    finished = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._busy = False
        self.task_requested.connect(self._run_task, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _run_task(self, request: _PresentationRequest) -> None:
        # Mark entry before checking cancellation: GUI shutdown can then finish a
        # not-yet-started request even when QThread.quit discards its queued call.
        request.started.set()
        if request.cancelled.is_set():
            self.finished.emit(request)
            return
        if self._busy:
            self.failed.emit(request, RuntimeError("A presentation task is already running."))
            self.finished.emit(request)
            return
        self._busy = True
        try:
            with presentation_activity():
                result = request.callback()
        except Exception as error:
            record_internal_error(error, "presentation")
            self.failed.emit(request, error)
        else:
            self.succeeded.emit(request, result)
        finally:
            self._busy = False
            self.finished.emit(request)


_persistent_thread: QThread | None = None
_persistent_worker: PersistentThreadTaskWorker | None = None


def _presentation_worker() -> PersistentThreadTaskWorker:
    """Return the app-wide presentation worker, creating it if needed."""

    global _persistent_thread
    global _persistent_worker

    if (
        _persistent_thread is not None
        and _persistent_thread.isRunning()
        and _persistent_worker is not None
    ):
        return _persistent_worker

    lifecycle = update_lifecycle()
    thread = QThread(lifecycle)
    thread.setObjectName("fpvs-studio-presentation-thread")
    worker = PersistentThreadTaskWorker()
    worker.moveToThread(thread)
    thread.finished.connect(worker.deleteLater)
    lifecycle.track_thread(thread, on_finished=_presentation_thread_finished)

    _persistent_thread = thread
    _persistent_worker = worker
    thread.start()
    return worker


def _presentation_thread_finished() -> None:
    """Release presentation wrappers only after the native thread has stopped."""

    global _persistent_thread
    global _persistent_worker

    _persistent_thread = None
    _persistent_worker = None


def _configure_presentation_dialog(
    dialog: QProgressDialog, bar: UpdateProgressBar, message: str,
) -> None:
    dialog.setAutoReset(False)
    dialog.setAutoClose(False)
    label = QLabel(message, dialog)
    label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    mark_text_role(label, "body")
    dialog.setLabel(label)
    dialog.setMinimumSize(390, 114)
    apply_dialog_theme(dialog)
    bar.setTextVisible(False)
    # No animated busy indicator behind a timed participant stream.
    dialog.setRange(0, 1)
    bar.hide()


class ProgressTask(QObject):
    """Own progress and a worker; optional cancellation must only signal the worker."""

    succeeded = Signal(object)
    failed = Signal(object)
    finished = Signal()

    def __init__(
        self,
        *,
        parent_widget: QWidget,
        label: str,
        callback: Callable[[], object],
        dialog_factory: ProgressDialogFactory = QProgressDialog,
        window_title: str | None = None,
        persistent_thread: bool = False,
        image_progress: SignalInstance | None = None,
        cancel_callback: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(update_lifecycle())
        self._parent_widget = parent_widget
        self._owner_alive = True
        parent_widget.destroyed.connect(self._owner_destroyed)
        self._label = label
        self._callback = callback
        self._dialog_factory = dialog_factory
        self._window_title = window_title
        self._persistent_thread = persistent_thread
        self._cancel_callback = cancel_callback
        self._cancel_requested = False
        self._thread: QThread | None = None
        self._worker: GuiTaskWorker | None = None
        self._persistent_worker: PersistentThreadTaskWorker | None = None
        self._persistent_request: _PresentationRequest | None = None
        self._dialog: QProgressDialog | None = None
        self._bar: UpdateProgressBar | None = None
        self._image_progress = image_progress

    @Slot(int, int, object)
    def show_image_progress(self, index: int, total: int, progress: object) -> None:
        """Update the existing launch surface without activation or modal event pumping."""
        from fpvs_studio.engines.psychopy_preload import PreparationProgress

        dialog, bar = self._dialog, self._bar
        if (not self._persistent_thread or not self._owner_alive or dialog is None
                or bar is None or not isValid(dialog) or not isValid(bar)
                or not isinstance(progress, PreparationProgress)):
            return
        if progress.phase == "images":
            heading = f"Condition {index} of {total}" if index else "Preparing condition"
            bar.setRange(0, max(1, progress.total))
            bar.setValue(progress.prepared)
            bar.show()
            dialog.setLabelText(
                f'<h3 style="margin-top: 12px; margin-bottom: 14px">{heading}</h3>'
                '<table width="100%" cellspacing="0" cellpadding="0"><tr>'
                '<td>Preparing images</td><td align="right">'
                f"<b>{progress.prepared} of {progress.total}</b></td></tr></table>"
            )
        else:
            bar.hide()
            dialog.setLabelText(
                "Checking the display" if progress.phase == "checks" else "Presentation in progress"
            )

    def start(self) -> None:
        dialog = self._dialog_factory(
            self._label, "Cancel" if self._cancel_callback is not None else "",
            0, 0, self._parent_widget,
        )
        if isinstance(dialog, QProgressDialog):
            self._bar = UpdateProgressBar(dialog)
            dialog.setBar(self._bar)
            if self._image_progress is not None:
                _configure_presentation_dialog(dialog, self._bar, self._label)
                self._image_progress.connect(
                    self.show_image_progress, Qt.ConnectionType.QueuedConnection,
                )
            else:
                dialog.setRange(0, 0)
        if self._window_title is not None:
            dialog.setWindowTitle(self._window_title)
        if self._cancel_callback is None:
            dialog.setCancelButton(None)
        else:
            dialog.canceled.connect(self._cancel_pending_presentation)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.show()

        if self._cancel_callback is not None and not self._persistent_thread:
            update_lifecycle().shutdown_started.connect(self._cancel_pending_presentation)

        if self._persistent_thread:
            request = _PresentationRequest(self._callback)
            self._dialog = dialog
            self._persistent_request = request
            lifecycle = update_lifecycle()
            lifecycle.shutdown_started.connect(self._cancel_pending_presentation)
            if lifecycle.is_shutting_down:
                self._cancel_pending_presentation()
                return
            persistent_worker = _presentation_worker()
            persistent_worker.succeeded.connect(self._handle_persistent_succeeded)
            persistent_worker.failed.connect(self._handle_persistent_failed)
            persistent_worker.finished.connect(self._handle_persistent_task_finished)

            self._persistent_worker = persistent_worker
            persistent_worker.task_requested.emit(request)
            return

        thread = QThread(update_lifecycle())
        gui_worker = GuiTaskWorker(self._callback)
        gui_worker.moveToThread(thread)

        thread.started.connect(gui_worker.run)
        gui_worker.succeeded.connect(self._handle_succeeded)
        gui_worker.failed.connect(self._handle_failed)
        gui_worker.finished.connect(self._handle_worker_finished)
        gui_worker.finished.connect(thread.quit, Qt.ConnectionType.DirectConnection)
        gui_worker.finished.connect(gui_worker.deleteLater)
        completion = update_lifecycle().track_thread(thread)
        completion.finished.connect(self._handle_thread_finished)

        self._dialog = dialog
        self._thread = thread
        self._worker = gui_worker
        thread.start()

    @Slot(object)
    def _handle_succeeded(self, result: object) -> None:
        if (self._owner_alive and not self._cancel_requested
                and not update_lifecycle().is_shutting_down):
            self.succeeded.emit(result)

    @Slot(object)
    def _handle_failed(self, error: object) -> None:
        if self._owner_alive and not update_lifecycle().is_shutting_down:
            self.failed.emit(error)

    @Slot()
    def _owner_destroyed(self) -> None:
        self._owner_alive = False
        self._dialog = None
        self._cancel_pending_presentation()

    @Slot()
    def _handle_worker_finished(self) -> None:
        if self._dialog is not None:
            if self._cancel_callback is not None:
                self._dialog.canceled.disconnect(self._cancel_pending_presentation)
            self._dialog.close()
            if isinstance(self._dialog, QProgressDialog):
                # Repeated checks can share an owner for the whole Studio session.
                self._dialog.deleteLater()

    @Slot(object, object)
    def _handle_persistent_succeeded(self, request: object, result: object) -> None:
        if request is self._persistent_request:
            self._handle_succeeded(result)

    @Slot(object, object)
    def _handle_persistent_failed(self, request: object, error: object) -> None:
        if request is self._persistent_request:
            self._handle_failed(error)

    @Slot()
    def _cancel_pending_presentation(self) -> None:
        if self._cancel_callback is not None and not self._cancel_requested:
            self._cancel_requested = True
            self._cancel_callback()
        request = self._persistent_request
        if request is None:
            return
        request.cancelled.set()
        if not request.started.is_set():
            self._handle_persistent_task_finished(request)

    @Slot(object)
    def _handle_persistent_task_finished(self, request: object) -> None:
        if request is not self._persistent_request:
            return
        self._handle_worker_finished()
        worker = self._persistent_worker
        if worker is not None and isValid(worker):
            worker.succeeded.disconnect(self._handle_persistent_succeeded)
            worker.failed.disconnect(self._handle_persistent_failed)
            worker.finished.disconnect(self._handle_persistent_task_finished)
        update_lifecycle().shutdown_started.disconnect(self._cancel_pending_presentation)
        self._persistent_worker = None
        self._persistent_request = None
        self._dialog = None
        self._detach_owner()
        if self._owner_alive:
            self.finished.emit()
        self.deleteLater()

    @Slot()
    def _handle_thread_finished(self) -> None:
        self._thread = None
        self._worker = None
        self._dialog = None
        if self._cancel_callback is not None:
            update_lifecycle().shutdown_started.disconnect(self._cancel_pending_presentation)
        self._detach_owner()
        if self._owner_alive:
            self.finished.emit()
        self.deleteLater()

    def _detach_owner(self) -> None:
        # The wrapper can release its last widget reference during its own native
        # destruction. Do not call back into that partially destroyed receiver.
        if self._owner_alive and isValid(self._parent_widget):
            self._parent_widget.destroyed.disconnect(self._owner_destroyed)


class BackgroundTask(QObject):
    """Run one backend callback on a disposable worker thread without UI chrome."""

    succeeded = Signal(object)
    failed = Signal(object)
    finished = Signal()

    def __init__(
        self,
        *,
        parent_widget: QWidget,
        callback: Callable[[], object],
    ) -> None:
        super().__init__(update_lifecycle())
        self._owner_alive = True
        parent_widget.destroyed.connect(self._owner_destroyed)
        self._callback = callback
        self._thread: QThread | None = None
        self._worker: GuiTaskWorker | None = None

    def start(self) -> None:
        thread = QThread(update_lifecycle())
        gui_worker = GuiTaskWorker(self._callback)
        gui_worker.moveToThread(thread)

        thread.started.connect(gui_worker.run)
        gui_worker.succeeded.connect(self._handle_succeeded)
        gui_worker.failed.connect(self._handle_failed)
        gui_worker.finished.connect(thread.quit, Qt.ConnectionType.DirectConnection)
        gui_worker.finished.connect(gui_worker.deleteLater)
        completion = update_lifecycle().track_thread(thread)
        completion.finished.connect(self._handle_thread_finished)

        self._thread = thread
        self._worker = gui_worker
        thread.start()

    @Slot()
    def _owner_destroyed(self) -> None:
        self._owner_alive = False

    @Slot(object)
    def _handle_succeeded(self, result: object) -> None:
        if self._owner_alive and not update_lifecycle().is_shutting_down:
            self.succeeded.emit(result)

    @Slot(object)
    def _handle_failed(self, error: object) -> None:
        if self._owner_alive and not update_lifecycle().is_shutting_down:
            self.failed.emit(error)

    @Slot()
    def _handle_thread_finished(self) -> None:
        self._thread = None
        self._worker = None
        if self._owner_alive:
            self.finished.emit()
        self.deleteLater()
