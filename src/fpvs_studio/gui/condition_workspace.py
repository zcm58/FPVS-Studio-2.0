"""Display-only controls for the Conditions organizer and inspector."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QSizePolicy,
    QWidget,
)


class ScreenSummaryLabel(QLabel):
    """Constrain an arbitrary list of task names to the available row width."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._summary = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_summary(self, summary: str) -> None:
        self._summary = " ".join(summary.splitlines())
        self.setToolTip(summary)
        self.setAccessibleName(summary)
        self._fit()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        self.setText(self.fontMetrics().elidedText(
            self._summary, Qt.TextElideMode.ElideRight, self.contentsRect().width(),
        ))


class StreamSummary(QFrame):
    """Read-only facts for streams that have no local source pickers."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("setup_conditions_stream_summary")
        self.setProperty("conditionSource", "true")
        layout = QGridLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setVerticalSpacing(8)
        layout.setHorizontalSpacing(12)
        self.title = QLabel(self)
        self.title.setProperty("setupSourceTitle", "true")
        layout.addWidget(self.title, 0, 0, 1, 3)
        self.entries: list[tuple[QLabel, QLabel]] = []
        for column in range(3):
            label = QLabel(self)
            label.setProperty("setupMetricLabel", "true")
            value = QLabel(self)
            value.setProperty("setupMetricValue", "true")
            layout.addWidget(label, 1, column)
            layout.addWidget(value, 2, column)
            layout.setColumnStretch(column, 1)
            self.entries.append((label, value))
        self.hide()

    def set_facts(self, title: str, *facts: tuple[str, str]) -> None:
        self.title.setText(title)
        for (label, value), (key, text) in zip(self.entries, facts, strict=True):
            label.setText(key)
            value.setText(text)
        self.show()


def condition_rule(parent: QWidget) -> QFrame:
    rule = QFrame(parent)
    rule.setProperty("conditionRule", "true")
    rule.setFixedHeight(1)
    return rule
