"""Shared source-anchored entrance for small Studio dialogs."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QPainter, QPaintEvent, QPixmap
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from fpvs_studio.gui.components import widget_animation_duration

_OPEN_DURATION_MS = 220
_OPEN_START_SCALE = 0.84


class _DialogSurface(QWidget):
    """Paint one dialog snapshot without repeatedly laying out live controls."""

    def __init__(self, dialog: QDialog, snapshot: QPixmap, source: QPoint) -> None:
        flags = (
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(dialog, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._snapshot = snapshot
        self._source = source
        self._progress = 0.0

    def set_progress(self, progress: float) -> None:
        self._progress = progress
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        scale = _OPEN_START_SCALE + (1 - _OPEN_START_SCALE) * self._progress
        width, height = self.width() * scale, self.height() * scale
        left = (self.width() - width) * self._source.x() / self.width()
        top = (self.height() - height) * self._source.y() / self.height()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setOpacity(0.68 + self._progress * 0.32)
        painter.drawPixmap(
            QRectF(left, top, width, height), self._snapshot, QRectF(self._snapshot.rect()),
        )


def open_dialog_from(dialog: QDialog, source: QWidget) -> None:
    """Open modally and ease a small visual surface away from the launch action."""
    duration = widget_animation_duration(source, _OPEN_DURATION_MS)
    if (
        not duration or not source.isVisible()
        or QApplication.platformName() not in {"windows", "cocoa"}
    ):
        dialog.open()
        return

    original_opacity = dialog.windowOpacity()
    dialog.setWindowOpacity(0.0)
    dialog.open()
    snapshot = dialog.grab()
    if snapshot.isNull() or not dialog.width() or not dialog.height():
        dialog.setWindowOpacity(original_opacity)
        return

    source_center = dialog.mapFromGlobal(source.mapToGlobal(source.rect().center()))
    anchor = QPoint(
        max(0, min(dialog.width(), source_center.x())),
        max(0, min(dialog.height(), source_center.y())),
    )
    surface = _DialogSurface(dialog, snapshot, anchor)
    surface.resize(dialog.size())
    surface.move(dialog.mapToGlobal(QPoint()))
    animation = QVariantAnimation(dialog)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setDuration(duration)
    animation.setEasingCurve(QEasingCurve.Type.OutQuart)
    animation.valueChanged.connect(surface.set_progress)

    def finish() -> None:
        animation.finished.disconnect(finish)
        dialog.finished.disconnect(finish)
        animation.stop()
        dialog.setWindowOpacity(original_opacity)
        surface.hide()
        surface.deleteLater()
        animation.deleteLater()

    animation.finished.connect(finish)
    dialog.finished.connect(finish)
    surface.show()
    animation.start()
