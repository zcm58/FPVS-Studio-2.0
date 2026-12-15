"""Compact visual references for Setup, using the values from the active project."""

from __future__ import annotations

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QWidget

from fpvs_studio.gui.design_system import resolve_studio_theme


class GeometryGuide(QWidget):
    """Compare the constrained dimensions with the calibrated display.

    A single line shows the constrained axis of a natural-aspect stimulus.
    No source image or assumed aspect ratio is needed.
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("calibration_guide")
        self.setFixedHeight(105)
        self.display_size = (1, 1)
        self.stimulus_size: tuple[int | None, int | None] = (None, None)
        self.caption = ""

    def set_geometry(
        self, display: tuple[int, int], stimulus: tuple[int | None, int | None],
    ) -> None:
        self.display_size = display
        self.stimulus_size = stimulus
        width, height = stimulus
        if width and height:
            self.caption = f"{width} × {height} px"
        elif width:
            self.caption = f"{width} px wide"
        elif height:
            self.caption = f"{height} px high"
        else:
            self.caption = ""
        description = f"Scaled reference on a {display[0]} × {display[1]} px display"
        if self.caption:
            description += f", {self.caption}"
        self.setAccessibleName(description)
        self.setToolTip(description)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        theme = resolve_studio_theme(self.palette())
        screen_w, screen_h = self.display_size
        width, height = self.stimulus_size
        split = int(self.width() * 0.52)
        scale = min(
            (split - 16) / max(screen_w, width or 0, 1),
            (self.height() - 18) / max(screen_h, height or 0, 1),
        )
        cx, cy = split / 2, self.height() / 2

        def centered(w: int, h: int) -> QRectF:
            return QRectF(cx - w * scale / 2, cy - h * scale / 2, w * scale, h * scale)

        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.fillRect(self.rect(), QColor(theme.page_background))
            painter.setPen(QPen(QColor(theme.border), 1.0))
            painter.setBrush(QColor(theme.surface))
            painter.drawRoundedRect(centered(screen_w, screen_h), 3, 3)
            painter.setPen(QPen(QColor(theme.primary), 2.0))
            if width and height:
                tint = QColor(theme.primary)
                tint.setAlpha(45)
                painter.setBrush(tint)
                painter.drawRect(centered(width, height))
            elif width or height:
                box = centered(width or 0, height or 0)
                painter.drawLine(box.topLeft(), box.bottomRight())
                for point in (box.topLeft(), box.bottomRight()):
                    painter.drawLine(
                        round(point.x()) - (0 if width else 4),
                        round(point.y()) - (4 if width else 0),
                        round(point.x()) + (0 if width else 4),
                        round(point.y()) + (4 if width else 0),
                    )
            painter.setPen(QColor(theme.text_secondary))
            painter.drawText(split + 6, 32, f"{screen_w} × {screen_h} px")
            if self.caption:
                font = painter.font()
                font.setBold(True)
                painter.setFont(font)
                painter.setPen(QColor(theme.primary))
                painter.drawText(split + 6, 55, self.caption)
            painter.setPen(QColor(theme.text_secondary))
            painter.drawText(split + 6, 79, "Scaled reference")
