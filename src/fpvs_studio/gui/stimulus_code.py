"""Trigger authoring controls used only by Studio experiment editors."""

from PySide6.QtWidgets import QSpinBox, QWidget

from fpvs_studio.core.trigger_codes import RESERVED_CODE_MESSAGE, RESERVED_TRIGGER_CODES


class StimulusCodeSpinBox(QSpinBox):
    """Allow old codes to be displayed and corrected. Skip them when stepping."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setRange(1, 255)
        self.setKeyboardTracking(False)
        self.setToolTip(RESERVED_CODE_MESSAGE)
        self.unavailable_codes: set[int] = set()

    def stepBy(self, steps: int) -> None:  # noqa: N802
        if not steps:
            return
        direction = 1 if steps > 0 else -1
        target = max(self.minimum(), min(self.maximum(), self.value() + steps))
        while target in RESERVED_TRIGGER_CODES or target in self.unavailable_codes:
            target += direction
        if self.minimum() <= target <= self.maximum():
            super().stepBy(target - self.value())
