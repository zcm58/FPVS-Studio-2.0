"""Drive participant windows on the GUI thread from Studio's presentation worker.

The worker waits on a single request at a time. The GUI thread never waits for
the worker and never runs a nested event loop. Native playback owns no Qt objects.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from dataclasses import dataclass, replace
from math import ceil
from pathlib import Path
from typing import cast

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QObject,
    QPoint,
    QSize,
    Qt,
    QThread,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QGuiApplication, QKeyEvent, QScreen
from PySide6.QtQuick import QQuickWindow

from fpvs_studio.core.participant_design import ParticipantStyle
from fpvs_studio.engines.base import ResolvedTaskStep, TaskEngineInput
from fpvs_studio.gui.components import widget_animation_duration
from fpvs_studio.gui.monitor_selection_dialog import windows_monitor_screen
from fpvs_studio.gui.participant_appearance import Appearances
from fpvs_studio.gui.participant_input import TaskView, key_name
from fpvs_studio.gui.participant_pages import build_task_page
from fpvs_studio.gui.participant_screen import _register_fonts
from fpvs_studio.gui.participant_transition import TransitionView
from fpvs_studio.gui.update_lifecycle import update_lifecycle
from fpvs_studio.runtime.gamepad import ContinuePress, current_visit
from fpvs_studio.runtime.gamepad_input import ResponsePress


@dataclass(frozen=True)
class _Viewport:
    size: QSize
    physical: tuple[int, int]
    scale: float
    fullscreen: bool
    pointer_fade_ms: int = 0


def _display(options: Mapping[str, object]) -> tuple[QScreen, _Viewport]:
    """Qt may report a friendly monitor model instead of the Windows device name."""
    fullscreen = bool(options.get("fullscreen", True))
    device = options.get("display_device_name")
    screen: QScreen | None
    physical = None
    if sys.platform == "win32":
        from fpvs_studio.runtime.windows_display import query_windows_monitors

        targets = [
            m
            for m in query_windows_monitors()
            if (m.device_name.casefold() == str(device).casefold() if device else m.primary)
        ]
        if len(targets) != 1:
            raise RuntimeError("The requested participant display is no longer available.")
        target = targets[0]
        screen = windows_monitor_screen(target)
        physical = (target.pixel_width, target.pixel_height)
    else:
        screen = QGuiApplication.primaryScreen()
    if screen is None:
        raise RuntimeError("Qt could not identify the requested participant display.")
    scale = screen.devicePixelRatio()
    if fullscreen:
        size = screen.size()
        measured = round(size.width() * scale), round(size.height() * scale)
        if physical is None:
            physical = measured
        elif any(abs(a - b) > 1 for a, b in zip(physical, measured, strict=True)):
            raise RuntimeError(
                "The participant display scaling changed. Check the display settings."
            )
    else:
        physical = cast(tuple[int, int], options.get("windowed_size_px", (1280, 720)))
        size = QSize(round(physical[0] / scale), round(physical[1] / scale))
    fade_ms = widget_animation_duration(None, 110)
    return screen, _Viewport(size, physical, scale, fullscreen, fade_ms)


class _Stage(QObject):
    """One GUI-thread owner, including the inert layer during native handoff."""

    requested = Signal(object, object)
    interrupted = Signal()

    def __init__(self, on_interrupt: Callable[[], None] | None) -> None:
        super().__init__()
        self._on_interrupt = on_interrupt
        self.requested.connect(self._dispatch, Qt.ConnectionType.QueuedConnection)
        self.interrupted.connect(self.abort, Qt.ConnectionType.QueuedConnection)
        self._pending: Future[object] | None = None
        self._view: QQuickWindow | None = None
        self._previous: QQuickWindow | None = None
        self._ready = False
        self._cancelled = False
        self._swapped = False
        self._gamepad_visit = current_visit()
        self._navigation: ContinuePress | None = None
        self._answers: ResponsePress | None = None
        self._buttons = QTimer(self)
        self._buttons.setTimerType(Qt.TimerType.PreciseTimer)
        self._buttons.timeout.connect(self._poll_continue)
        self._deadline = QTimer(self)
        self._deadline.setSingleShot(True)
        self._deadline.setTimerType(Qt.TimerType.PreciseTimer)
        self._deadline.timeout.connect(self._expired)

    @Slot(object, object)
    def _dispatch(self, callback: Callable[[], None], result: Future[object]) -> None:
        if self._pending is not None:
            result.set_exception(RuntimeError("A participant page is still awaiting input."))
            return
        self._pending = result
        try:
            callback()
        except Exception as exc:
            self._fail(str(exc))

    def _finish(self, result: object) -> None:
        pending, self._pending = self._pending, None
        self._ready = False
        self._deadline.stop()
        self._buttons.stop()
        self._navigation = None
        self._answers = None
        if pending is not None:
            pending.set_result(result)

    def _fail(self, message: str) -> None:
        pending, self._pending = self._pending, None
        self._ready = False
        self._deadline.stop()
        self._buttons.stop()
        self._navigation = None
        self._answers = None
        self._clear()
        if pending is not None:
            # Never pass an exception traceback retaining a view to the worker.
            pending.set_exception(RuntimeError(f"Participant display failed. {message}"))

    def initialize(
        self, options: Mapping[str, object], families: frozenset[str] = frozenset(),
    ) -> None:
        lifecycle = update_lifecycle()
        if lifecycle.is_shutting_down:
            raise RuntimeError("Studio is closing.")
        self.setParent(lifecycle)
        lifecycle.shutdown_started.connect(self.abort)
        if families:
            _register_fonts([{"family": family} for family in sorted(families)])
        screen, self._viewport = _display(options)
        # QWindow destruction can invalidate a borrowed QScreen Python wrapper.
        # Keep value data and reacquire the Qt wrapper before every presentation.
        self._origin = screen.geometry().topLeft()
        screen.geometryChanged.connect(self._geometry_changed)
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.screenRemoved.connect(self._removed)
        self._finish(self._viewport)

    @Slot(QScreen)
    def _removed(self, screen: QScreen) -> None:
        if screen.geometry().topLeft() == self._origin:
            self.abort()

    @Slot()
    def _geometry_changed(self) -> None:
        screen = self.sender()
        if isinstance(screen, QScreen) and (
            screen.geometry().topLeft() != self._origin
            or (self._viewport.fullscreen and screen.size() != self._viewport.size)
        ):
            self.abort()

    def present(self, view: QQuickWindow, duration: float | None = None) -> None:
        self._previous, self._view = self._view, view
        self._duration = duration
        self._swapped = False
        if self._cancelled or update_lifecycle().is_shutting_down:
            self.abort()
            return
        size = self._viewport.size
        view.setTitle("FPVS Studio · Participant")
        screens = [s for s in QGuiApplication.screens() if s.geometry().topLeft() == self._origin]
        if len(screens) != 1:
            raise RuntimeError("The participant display is unavailable.")
        screen = screens[0]
        view.setScreen(screen)
        view.setMinimumSize(size)
        view.setMaximumSize(size)
        view.resize(size)
        view.setPosition(screen.geometry().center() - QPoint(size.width() // 2, size.height() // 2))
        view.installEventFilter(self)
        view.frameSwapped.connect(self._frame, Qt.ConnectionType.QueuedConnection)
        view.activeChanged.connect(self._focus)
        if isinstance(view, TaskView):
            view.answered.connect(self._answered)
        self._deadline.start(5000)
        if self._viewport.fullscreen:
            view.setFlags(
                Qt.WindowType.Window
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
            )
            view.setPosition(self._origin)
            view.showFullScreen()
        else:
            view.show()
        view.raise_()
        view.requestActivate()
        view.update()

    def cover(self) -> None:
        curtain = QQuickWindow()
        curtain.setColor(QColor("black"))
        curtain.setCursor(Qt.CursorShape.BlankCursor)
        self.present(curtain)

    @Slot()
    def _frame(self) -> None:
        if self.sender() is self._view and not self._swapped:
            self._swapped = True
            self._arm()

    @Slot()
    def _focus(self) -> None:
        if self.sender() is not self._view:
            return
        if self._ready:
            if self._view and not self._view.isActive():
                self.abort()
        else:
            self._arm()

    def _arm(self) -> None:
        view = self._view
        if not self._swapped or view is None or self._pending is None or self._ready:
            return
        if not view.isExposed():
            return
        if (
            view.screen().geometry().topLeft() != self._origin
            or view.size() != self._viewport.size
            or (view.devicePixelRatio() != self._viewport.scale)
        ):
            self._fail("Check the selected monitor, resolution and scaling before retrying.")
            return
        # A neutral cover need not own focus while the native window is closing.
        if isinstance(view, (TaskView, TransitionView)) and not view.isActive():
            return
        previous, self._previous = self._previous, None
        self._release(previous)
        if not isinstance(view, (TaskView, TransitionView)):
            self._finish(None)
            return
        self._deadline.stop()
        self._ready = True
        try:
            view.start_input()
            if view.allows_controller_continue:
                self._navigation = (
                    ContinuePress.open(self._gamepad_visit) if self._gamepad_visit
                    else ContinuePress.open()
                )
                if self._gamepad_visit and self._gamepad_visit.lost_navigation:
                    self._keyboard_notice()
            elif isinstance(view, TaskView):
                self._answers = ResponsePress.for_task(
                    view.controller_response_keys, self._gamepad_visit,
                )
            if self._answers or self._navigation:
                self._buttons.start(4 if self._answers else 12)
            if self._duration is not None:
                self._deadline.start(ceil(self._duration * 1000))
        except Exception as exc:
            self._fail(str(exc))

    @Slot()
    def _poll_continue(self) -> None:
        view = self._view
        if not (self._ready and view and view.isActive()):
            return
        if self._answers and isinstance(view, TaskView):
            key = self._answers.poll()
            if key:
                view.controller_response(key)
            elif self._answers.visit.lost_responses:
                self._buttons.stop()
            return
        if not self._navigation:
            return
        if self._navigation.poll():
            if isinstance(view, TransitionView):
                self._finish(False)
            elif isinstance(view, TaskView):
                view.controller_continue()
        elif self._navigation.device is None:
            self._buttons.stop()
            self._keyboard_notice()

    def _keyboard_notice(self) -> None:
        if isinstance(self._view, TransitionView):
            self._view.rootObject().setProperty(
                "footer", "Controller disconnected. Use the keyboard. Escape to abort."
            )

    @Slot(object)
    def _answered(self, answer: TaskEngineInput) -> None:
        if self.sender() is self._view and self._ready:
            self._finish(answer)

    @Slot()
    def _expired(self) -> None:
        if not self._ready:
            self._fail("The page did not become visible and active. Check the selected monitor.")
        elif isinstance(self._view, TaskView):
            self._view.expire()
        else:
            self._finish(False)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is not self._view:
            return False
        if event.type() == QEvent.Type.Close:
            self.abort()
            return False
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.key() == Qt.Key.Key_Escape and not event.isAutoRepeat():
                if not self._ready or not isinstance(watched, TaskView):
                    self.abort()
                    return True
            if isinstance(watched, TransitionView):
                if (
                    self._ready
                    and not event.isAutoRepeat()
                    and watched.continue_key
                    and key_name(event) == watched.continue_key
                ):
                    self._finish(False)
                return True
        if event.type() in (
            QEvent.Type.KeyPress,
            QEvent.Type.KeyRelease,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.MouseButtonDblClick,
            QEvent.Type.InputMethod,
        ):
            return not self._ready
        return False

    @Slot()
    def abort(self) -> None:
        if self._on_interrupt is not None and not self._cancelled:
            self._on_interrupt()
        self._cancelled = True
        if self._pending is None:
            return
        if isinstance(self._view, TaskView):
            if self._ready:
                self._view.form.cancel()
            else:
                self._finish(TaskEngineInput(aborted=True))
        elif isinstance(self._view, TransitionView):
            self._finish(True)
        else:
            self._fail("The window was closed or the handoff was interrupted.")

    def _release(self, view: QQuickWindow | None) -> None:
        if view is not None:
            view.removeEventFilter(self)
            view.hide()
            view.deleteLater()

    def _clear(self) -> None:
        current, self._view = self._view, None
        previous, self._previous = self._previous, None
        self._release(previous)
        self._release(current)

    def hide(self) -> None:
        self._clear()
        if self._cancelled:
            raise RuntimeError("Participant handoff interrupted.")
        self._finish(None)

    def shutdown(self) -> None:
        self._on_interrupt = None
        self._clear()
        self._finish(None)
        self.deleteLater()


class QtPresenter:
    """Presentation-thread endpoint. Submit GUI work only at task boundaries."""

    def __init__(
        self, pages: Appearances, *, defaults: ParticipantStyle | None = None,
        families: frozenset[str] = frozenset(),
    ) -> None:
        self._pages = pages
        self._defaults = defaults
        self._families = families
        self._stage: _Stage | None = None

    def _call(self, request: Callable[[_Stage], None]) -> object:
        stage = self._stage
        if stage is None:
            raise RuntimeError("The participant session is closed.")
        if QThread.currentThread() == stage.thread():
            raise RuntimeError("Start participant playback from the presentation worker.")
        result: Future[object] = Future()
        stage.requested.emit(lambda: request(stage), result)
        return result.result()

    def open(
        self,
        runtime_options: Mapping[str, object],
        *,
        on_interrupt: Callable[[], None] | None = None,
    ) -> tuple[int, int]:
        app = QCoreApplication.instance()
        if app is None or app.thread() == QThread.currentThread():
            raise RuntimeError(
                "Participant playback requires Studio's GUI and presentation worker."
            )
        stage = _Stage(on_interrupt)
        stage.moveToThread(app.thread())
        self._stage = stage
        self._viewport = cast(
            _Viewport, self._call(lambda host: host.initialize(runtime_options, self._families)),
        )
        self.pointer_fade_ms = self._viewport.pointer_fade_ms
        return self._viewport.physical

    def show_text(
        self,
        *,
        heading: str,
        body: str | None,
        countdown_seconds: float | None,
        continue_key: str | None,
        continue_prompt: str | None,
    ) -> bool:
        def show(host: _Stage) -> None:
            view = TransitionView(
                self._viewport.size,
                heading=heading,
                body=body,
                countdown_seconds=countdown_seconds,
                continue_key=continue_key,
                continue_prompt=continue_prompt,
                defaults=self._defaults,
            )
            host.present(view, countdown_seconds)

        return cast(bool, self._call(show))

    def show_task(self, step: ResolvedTaskStep, project_root: Path) -> TaskEngineInput:
        appearance = self._pages.get((step.task_id, step.step_id, step.question_id or "step"))
        if appearance:
            step = replace(step, authored_item_ids=appearance.item_ids)
        # Decode contained assets on the worker. QImage is reentrant and passed
        # read-only to the GUI. No window, font or QML objects cross the boundary.
        page = build_task_page(
            step,
            project_root,
            appearance.design if appearance else None,
            self._viewport.size,
            dpi_scale=self._viewport.scale, defaults=self._defaults,
        )
        duration = min(
            (t for t in (step.duration_s, step.timeout_s) if t is not None), default=None
        )
        return cast(
            TaskEngineInput,
            self._call(
                lambda host: host.present(TaskView(step, page, self._viewport.size), duration)
            ),
        )

    def cover(self) -> None:
        self._call(_Stage.cover)

    def hide(self) -> None:
        self._call(_Stage.hide)

    def abort(self) -> None:
        if self._stage is not None:
            self._stage.interrupted.emit()

    def close(self) -> None:
        if self._stage is not None:
            try:
                self._call(_Stage.shutdown)
            finally:
                self._stage = None
