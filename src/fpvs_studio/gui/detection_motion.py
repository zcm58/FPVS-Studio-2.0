"""Paint-only transitions for authoring, controller checks and researcher dialogs."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QVariantAnimation
from PySide6.QtWidgets import QWidget

from fpvs_studio.gui.components import widget_animation_duration


class PreviewValue(QVariantAnimation):
    """Retarget from the painted position while the model updates synchronously."""

    def __init__(self, owner: QWidget, *, duration_ms: int = 180) -> None:
        super().__init__(owner)
        self.owner = owner
        self.duration_ms = duration_ms
        self.value = self.target = 0.0
        self.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.valueChanged.connect(self._paint)
        owner.installEventFilter(self)

    def _paint(self, value: float) -> None:
        self.value = value
        self.owner.update()

    def move_to(self, target: float, *, animate: bool) -> None:
        # Qt needs matching numeric types to interpolate fractional progress.
        target = float(target)
        if self.target == target and animate:
            return
        self.stop()
        self.target = target
        duration = widget_animation_duration(self.owner, self.duration_ms) if (
            animate and self.owner.isVisible() and self.value != target
        ) else 0
        if not duration:
            self._paint(target)
            return
        start = self.value
        self.setDuration(duration)
        self.setStartValue(start)
        self.setEndValue(target)
        self.start()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Hide:
            self.move_to(self.target, animate=False)
        return False
