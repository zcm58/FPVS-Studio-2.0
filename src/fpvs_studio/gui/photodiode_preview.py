"""Untimed optical detector setup. No project, presentation engine or trigger backend."""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer, Slot
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QHideEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QResizeEvent,
    QScreen,
)
from PySide6.QtWidgets import QDialog, QWidget

from fpvs_studio.core.optical_marker import OpticalSettings, marker_bounds

PreviewMode = Literal["black", "white", "slow"]
_SURROUND = QColor(128, 128, 128)


def screen_size_px(screen: QScreen) -> QSize:
    """Qt's backing size, independent of the display's logical desktop position."""
    return screen.size() * screen.devicePixelRatio()


def patch_rect(size_px: QSize, settings: OpticalSettings) -> QRect:
    return QRect(*marker_bounds(size_px.width(), size_px.height(), settings))


def scaled_patch_rect(viewport: QRectF, size_px: QSize, settings: OpticalSettings) -> QRectF:
    """Map a true-pixel patch to a fitted screen diagram, preserving its inset."""
    patch = patch_rect(size_px, settings)
    sx, sy = viewport.width() / size_px.width(), viewport.height() / size_px.height()
    return QRectF(
        viewport.x() + patch.x() * sx, viewport.y() + patch.y() * sy,
        patch.width() * sx, patch.height() * sy,
    )


def _paint_patch(painter: QPainter, patch: QRect, level: int) -> None:
    """Cancel Qt's logical scaling so the four edges land on device pixels."""
    ratio = painter.device().devicePixelRatioF()
    painter.save()
    painter.scale(1 / ratio, 1 / ratio)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    painter.fillRect(patch, QColor(level, level, level))
    painter.restore()


class DetectorPreview(QDialog):
    """Single-use, nonblocking fullscreen level check on one selected Qt screen."""

    def __init__(
        self, parent: QWidget | None, screen: QScreen, settings: OpticalSettings, mode: PreviewMode,
    ) -> None:
        if mode not in ("black", "white", "slow"):
            raise ValueError("Choose steady black, steady white or slow alternation.")
        if screen not in QGuiApplication.screens():
            raise ValueError("The selected display is no longer available.")
        patch = patch_rect(screen_size_px(screen), settings)
        super().__init__(
            parent, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.error_message: str | None = None
        self._target = screen
        self._geometry = screen.geometry()
        self._ratio = screen.devicePixelRatio()
        self._patch = patch
        self._settings = settings
        self._bright = mode == "white"
        self._slow = mode == "slow"
        self._started = False
        self.setWindowTitle("Photodiode Test")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setCursor(Qt.CursorShape.BlankCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._deadline = QTimer(self)
        self._deadline.setSingleShot(True)
        self._deadline.setTimerType(Qt.TimerType.PreciseTimer)
        self._deadline.timeout.connect(self._timeout)
        self._toggle = QTimer(self)
        self._toggle.setSingleShot(True)
        self._toggle.setTimerType(Qt.TimerType.PreciseTimer)
        self._toggle.timeout.connect(self._switch)
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.screenRemoved.connect(self._removed)
        screen.geometryChanged.connect(self._changed)
        screen.logicalDotsPerInchChanged.connect(self._changed)

    def open(self) -> None:
        # QDialog.open defaults to a window-modal sheet on macOS. Explicitly
        # select the monitor before entering fullscreen on the independent window.
        if self._target not in QGuiApplication.screens():
            raise ValueError("Select a connected display and try again.")
        self.setScreen(self._target)
        self.setGeometry(self._geometry)
        self._deadline.start(3000)  # Bound a failed fullscreen handoff.
        self.showFullScreen()
        self.activateWindow()
        handle = self.windowHandle()
        if handle is not None:
            handle.screenChanged.connect(self._changed)

    def _matches(self) -> bool:
        return (
            self.isFullScreen() and self.screen() is self._target
            and self.size() == self._geometry.size()
            and (not self._started or self.devicePixelRatioF() == self._ratio)
        )

    @Slot(QScreen)
    def _removed(self, screen: QScreen) -> None:
        if screen is self._target:
            self._changed()

    @Slot()
    def _changed(self) -> None:
        if self.isVisible():
            self.error_message = "Check the selected display, resolution and scaling. Try again."
            self.reject()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._started and not self._matches():
            self._changed()

    def hideEvent(self, event: QHideEvent) -> None:
        if not event.spontaneous():
            self._deadline.stop()
            self._toggle.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        event.accept()
        self.reject()  # Escape is handled by QDialog.

    @Slot()
    def _timeout(self) -> None:
        if self._started and self._matches():
            self.accept()
        else:
            self._changed()

    @Slot()
    def _switch(self) -> None:
        self._bright = not self._bright
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as painter:
            painter.fillRect(self.rect(), _SURROUND)
            if not self._matches():
                if self._started:
                    QTimer.singleShot(0, self._changed)
                return
            if not self._started and self.devicePixelRatioF() != self._ratio:
                # Some compositors expose a fractional surface scale distinct
                # from the QScreen scale. The realized backing store wins.
                self._ratio = self.devicePixelRatioF()
                try:
                    self._patch = patch_rect(self.size() * self._ratio, self._settings)
                except ValueError:
                    QTimer.singleShot(0, self._changed)
                    return
            level = self._settings.white if self._bright else self._settings.black
            _paint_patch(painter, self._patch, level)
        if not self._started:
            self._started = True
            self._deadline.start(10_000)
        # Start the next one-second dwell after painting, with no catch-up
        # transitions if the event loop was busy.
        if self._slow and not self._toggle.isActive():
            self._toggle.start(1000)
