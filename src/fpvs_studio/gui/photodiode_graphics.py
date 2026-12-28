"""Scalable placement diagram and observed detector trace for the guided check."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from fpvs_studio.gui.design_system import (
    FONT_SIZE_META,
    WORKSPACE_ACCENT,
    WORKSPACE_INK,
    StudioTheme,
    resolve_studio_theme,
)
from fpvs_studio.tools.detector_calibration import Calibration

_CENTER = Qt.AlignmentFlag.AlignCenter
_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


class _Diagram(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(320, 116)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def sizeHint(self) -> QSize:
        return QSize(490, 150)

    def paintEvent(self, event: QPaintEvent) -> None:
        theme = resolve_studio_theme(self.palette())
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            font = self.font()
            font.setPixelSize(FONT_SIZE_META)
            painter.setFont(font)
            painter.setBrush(QColor(theme.surface))
            painter.setPen(QPen(QColor(theme.border_soft), 1))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 9, 9)
            self._draw(painter, theme)

    def _draw(self, painter: QPainter, theme: StudioTheme) -> None:
        raise NotImplementedError


class SetupIllustration(_Diagram):
    """Show the default patch location and signal path without prescribing a pinout."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName("Photodiode placement and connections")
        self.setAccessibleDescription(
            "Cover the patch halfway down the right edge of the display with the sensor. "
            "Connect it through a compatible detector interface to the recorder."
        )

    def _draw(self, painter: QPainter, theme: StudioTheme) -> None:
        w, h = self.width(), self.height()
        size = min(0.26 * w, (h - 54) * 16 / 9)
        cy = (h - 32) / 2
        screen = QRectF(0.17 * w - size / 2, cy - size * 9 / 32, size, size * 9 / 16)
        interface = QRectF(0.46 * w, cy - size * 0.14, 0.16 * w, size * 0.28)
        recorder = QRectF(0.74 * w, cy - size * 0.21, 0.21 * w, size * 0.42)
        sensor = QPointF(screen.right() - 9, cy)
        ink = QColor(WORKSPACE_INK)
        accent = QColor(theme.primary)

        # Display, foot and illuminated patch behind the detector.
        painter.setPen(
            QPen(QColor(theme.control_border), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        )
        painter.drawLine(
            QPointF(screen.center().x(), screen.bottom()),
            screen.center() + QPointF(0, screen.height() / 2 + 10),
        )
        painter.drawLine(
            QPointF(screen.center().x() - 15, screen.bottom() + 10),
            QPointF(screen.center().x() + 15, screen.bottom() + 10),
        )
        painter.setBrush(ink)
        painter.setPen(QPen(QColor(theme.control_border), 1))
        painter.drawRoundedRect(screen, 5, 5)
        painter.fillRect(screen.adjusted(4, 4, -4, -4), QColor("#89969e"))
        painter.fillRect(QRectF(sensor.x() - 6, cy - 6, 12, 12), QColor("white"))

        # Lead the cable out of the sensor into the two device housings.
        cable = QPainterPath(sensor)
        cable.cubicTo(screen.right() + 22, cy, interface.left() - 26, cy + 26, interface.left(), cy)
        cable.moveTo(interface.right(), cy)
        cable.lineTo(recorder.left(), cy)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(accent, 2.5))
        painter.drawPath(cable)
        painter.setBrush(ink)
        painter.setPen(QPen(QColor(WORKSPACE_ACCENT), 2))
        painter.drawEllipse(sensor, 8, 8)
        painter.setBrush(QColor(WORKSPACE_ACCENT))
        painter.drawEllipse(sensor, 2, 2)
        painter.setPen(QPen(accent, 1.2))
        painter.drawLine(sensor + QPointF(6, -7), QPointF(screen.right() + 12, cy - 21))
        painter.drawText(
            QRectF(screen.right() + 15, cy - 30, w * 0.23, 18),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            "Sensor",
        )

        painter.setPen(QPen(QColor(theme.control_border), 1.5))
        painter.setBrush(QColor(theme.surface_alt))
        painter.drawRoundedRect(interface, 6, 6)
        painter.setBrush(ink)
        painter.drawRoundedRect(recorder, 6, 6)
        painter.setPen(QPen(accent, 2))
        for delta in (-10, 0, 10):
            height = 8 if delta else 14
            x = interface.center().x() + delta
            painter.drawLine(QPointF(x, cy - height / 2), QPointF(x, cy + height / 2))

        painter.setPen(QPen(QColor(WORKSPACE_ACCENT), 2))
        waveform = QPainterPath()
        for i, level in enumerate((0, 0, 1, 1, 0, 0, 1, 1, 0, 0)):
            point = QPointF(
                recorder.left() + recorder.width() * (0.1 + 0.8 * i / 9),
                cy + (0.5 - level) * recorder.height() * 0.4,
            )
            if i:
                waveform.lineTo(point)
            else:
                waveform.moveTo(point)
        painter.drawPath(waveform)
        painter.setPen(QColor(theme.text_primary))
        for device, label in (
            (screen, "Display"),
            (interface, "Interface"),
            (recorder, "Recorder"),
        ):
            painter.drawText(
                QRectF(device.center().x() - w * 0.14, h - 26, w * 0.28, 20), _CENTER, label
            )


class CalibrationPlot(_Diagram):
    """Draw the measured samples in their original polarity on the 10-second grid."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName("Detector signal during the 10-second check")
        self.set_result(None)

    def set_result(self, result: Calibration | None) -> None:
        self._result = result
        description = "No detector signal to display yet."
        if result is not None:
            description = result.message
            if result.trace:
                direction = "falls" if result.active_low else "rises"
                description += f" The signal {direction} in light."
                if result.detector_threshold is not None:
                    description += (
                        f" Dark {result.dark_level}, bright {result.white_level}, "
                        f"cutoff {result.detector_threshold} {result.units or 'recorded units'}."
                    )
        self.setAccessibleDescription(description)
        self.setToolTip(description)
        self.update()

    def _draw(self, painter: QPainter, theme: StudioTheme) -> None:
        result = self._result
        painter.setPen(QColor(theme.text_secondary))
        if not result or not result.trace:
            painter.drawText(self.rect(), _CENTER, "No measured trace available")
            return

        dark = (
            result.dark_level if result.dark_level is not None else float(bool(result.active_low))
        )
        bright = result.white_level if result.white_level is not None else 1 - dark
        values = [value for _, value in result.trace] + [dark, bright]
        lower, upper = min(values), max(values)
        span = upper - lower or 1.0
        cutoff = result.detector_threshold
        direction = "Signal falls in light" if result.active_low else "Signal rises in light"
        painter.drawText(
            QRectF(12, 5, self.width() - 24, 20),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            direction,
        )
        if cutoff is not None:
            message = f"Cutoff {cutoff:.4g} {result.units or ''}".strip()
            available = self.width() - painter.fontMetrics().horizontalAdvance(direction) - 60
            message = painter.fontMetrics().elidedText(
                message, Qt.TextElideMode.ElideRight, available
            )
            painter.drawText(QRectF(0, 5, self.width() - 14, 20), _RIGHT, message)
            end = self.width() - 20 - painter.fontMetrics().horizontalAdvance(message)
            painter.setPen(QPen(QColor(theme.warning_text), 1.4, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(end - 22, 15), QPointF(end, 15))

        labels = {dark: f"Dark  {dark:.4g}", bright: f"Bright  {bright:.4g}"}
        left = max(painter.fontMetrics().horizontalAdvance(t) for t in labels.values()) + 24
        plot = QRectF(left, 35, self.width() - left - 24, self.height() - 68)

        def y(value: float) -> float:
            return plot.bottom() - plot.height() * (value - lower) / span

        for second in range(0, 11, 2):
            x = plot.left() + plot.width() * second / 10
            painter.setPen(QPen(QColor(theme.border_soft), 1))
            painter.drawLine(QPointF(x, plot.top() - 4), QPointF(x, plot.bottom() + 4))
            painter.setPen(QColor(theme.text_muted))
            painter.drawText(QRectF(x - 20, plot.bottom() + 8, 40, 20), _CENTER, f"{second} s")
        # Keep reference captions apart when a single excursion expands the raw range.
        positions = {level: y(level) for level in labels}
        if abs(y(dark) - y(bright)) < 20:
            middle = max(plot.top() + 10, min(plot.bottom() - 10, (y(dark) + y(bright)) / 2))
            positions[max(labels)] = middle - 10
            positions[min(labels)] = middle + 10
        for level, label in labels.items():
            pos = y(level)
            painter.setPen(QPen(QColor(theme.border_soft), 1))
            painter.drawLine(QPointF(plot.left(), pos), QPointF(plot.right(), pos))
            painter.drawLine(QPointF(left - 7, positions[level]), QPointF(left, pos))
            painter.setPen(QColor(theme.text_primary))
            painter.drawText(QRectF(4, positions[level] - 10, left - 14, 20), _RIGHT, label)
        if cutoff is not None:
            painter.setPen(QPen(QColor(theme.warning_text), 1.4, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(plot.left(), y(cutoff)), QPointF(plot.right(), y(cutoff)))
        path = QPainterPath()
        for i, (t, value) in enumerate(result.trace):
            point = QPointF(plot.left() + t * plot.width() / 10, y(value))
            if i == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(theme.primary), 2))
        painter.drawPath(path)
