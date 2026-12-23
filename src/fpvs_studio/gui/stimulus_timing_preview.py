"""Visualize the opening and full stream of a periodic FPVS presentation."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from PySide6.QtCore import QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.condition_timing import ConditionStreamTiming
from fpvs_studio.core.models import Condition
from fpvs_studio.gui.components import mark_text_role
from fpvs_studio.gui.design_system import StudioTheme, resolve_studio_theme


@dataclass(frozen=True)
class _PeriodicSchedule:
    timing: ConditionStreamTiming

    @property
    def slots_per_cycle(self) -> int:
        return self.timing.total_stimuli // self.timing.total_oddball_cycles

    def oddball_frame(self, cycle: int) -> int:
        return ((cycle + 1) * self.slots_per_cycle - 1) * self.timing.frames_per_stimulus


class _Timeline(QWidget):
    """Draw a frame-proportional strip without creating a widget per stimulus."""

    def __init__(self, parent: QWidget, *, overview: bool = False) -> None:
        super().__init__(parent)
        self._overview = overview
        self._schedule: _PeriodicSchedule | None = None
        self.setFixedHeight(10 if overview else 28)

    def set_schedule(self, schedule: _PeriodicSchedule) -> None:
        self._schedule = schedule
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        schedule = self._schedule
        if schedule is None or not self.width():
            return
        theme = resolve_studio_theme(self.palette())
        painter = QPainter(self)
        if self._overview:
            self._paint_overview(painter, schedule, theme)
        else:
            self._paint_cycles(painter, schedule, theme)
        painter.end()

    def _paint_overview(
        self, painter: QPainter, schedule: _PeriodicSchedule, theme: StudioTheme,
    ) -> None:
        timing = schedule.timing
        cycles = timing.total_oddball_cycles
        painter.fillRect(self.rect(), QColor(theme.surface_alt))
        if cycles * 3 > self.width():
            # At this density the individual markers cannot be distinguished.
            painter.fillRect(self.rect(), QColor(theme.primary_disabled_bg))
            return
        for cycle in range(cycles):
            left = schedule.oddball_frame(cycle) * self.width() / timing.total_frames
            painter.fillRect(QRectF(left, 0, 2, self.height()), QColor(theme.primary))

    def _paint_cycles(
        self, painter: QPainter, schedule: _PeriodicSchedule, theme: StudioTheme,
    ) -> None:
        cycles = min(2, schedule.timing.total_oddball_cycles)
        slots = schedule.slots_per_cycle
        slot_width = self.width() / (cycles * slots)
        for cycle in range(cycles):
            start = cycle * slots * slot_width
            if slot_width < 13 and slots > 1:
                self._paint_cell(
                    painter, theme, start, (slots - 1) * slot_width, f"Base × {slots - 1:,}",
                )
            else:
                for slot in range(slots - 1):
                    self._paint_cell(painter, theme, start + slot * slot_width, slot_width, "Base")
            self._paint_cell(
                painter, theme, start + (slots - 1) * slot_width, slot_width, "Oddball",
                oddball=True,
            )

    def _paint_cell(
        self, painter: QPainter, theme: StudioTheme, left: float, width: float, label: str,
        *, oddball: bool = False,
    ) -> None:
        rect = QRectF(left, 1, max(1, width - 2), self.height() - 2)
        painter.fillRect(rect, QColor(theme.primary if oddball else theme.surface_alt))
        metrics = painter.fontMetrics()
        if metrics.horizontalAdvance(label) + 8 > rect.width():
            label = label[0]
        if metrics.horizontalAdvance(label) + 4 <= rect.width():
            painter.setPen(QColor(theme.selected_text if oddball else theme.text_primary))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)


class StimulusTimingPreview(QFrame):
    """Read-only schedule for the condition selected in the Timing preview."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("stimulus_timing_preview")
        self.setProperty("timingToolbar", "true")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 12)
        layout.setSpacing(6)
        header = QHBoxLayout()
        title = QLabel("Stimulus preview", self)
        mark_text_role(title, "sectionTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.condition_combo = QComboBox(self)
        self.condition_combo.setObjectName("timing_preview_condition")
        self.condition_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon,
        )
        self.condition_combo.setMinimumContentsLength(22)
        self.condition_combo.setMaximumWidth(360)
        self.condition_combo.setAccessibleName("Condition to preview")
        header.addWidget(self.condition_combo)
        layout.addLayout(header)

        self.message = QLabel(self)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        mark_text_role(self.message, "supporting")
        layout.addWidget(self.message)

        self.details = QWidget(self)
        content = QHBoxLayout(self.details)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(24)
        chart = QVBoxLayout()
        chart.setSpacing(4)
        chart_header = QHBoxLayout()
        self.cycle_title = QLabel(self)
        mark_text_role(self.cycle_title, "subsectionTitle")
        self.rates = QLabel(self)
        mark_text_role(self.rates, "metadata")
        chart_header.addWidget(self.cycle_title)
        chart_header.addStretch(1)
        chart_header.addWidget(self.rates)
        chart.addLayout(chart_header)
        self.opening = _Timeline(self)
        chart.addWidget(self.opening)
        self.onsets = QLabel(self)
        mark_text_role(self.onsets, "metadata")
        chart.addWidget(self.onsets)
        self.overview = _Timeline(self, overview=True)
        chart.addWidget(self.overview)
        axis = QHBoxLayout()
        self.end_time = QLabel(self)
        for label, stretch in ((QLabel("0 s", self), 0), (QLabel("One presentation", self), 1),
                               (self.end_time, 0)):
            mark_text_role(label, "metadata")
            axis.addWidget(label, stretch, Qt.AlignmentFlag.AlignHCenter)
        chart.addLayout(axis)
        content.addLayout(chart, stretch=1)

        totals = QGridLayout()
        totals.setHorizontalSpacing(16)
        totals.setVerticalSpacing(5)
        totals.setColumnStretch(0, 1)
        self.across = QLabel(self)
        for column, label in enumerate((QLabel("Per presentation", self), self.across), 1):
            mark_text_role(label, "metadata")
            totals.addWidget(label, 0, column, Qt.AlignmentFlag.AlignRight)
        self.values: list[tuple[QLabel, QLabel]] = []
        for row, title_text in enumerate(("Base onsets", "Oddball onsets", "Stimulus time"), 1):
            label = QLabel(title_text, self)
            label.setToolTip(
                "Time from the first stimulus. Excludes fixation lead-in, tasks and breaks."
                if row == 3 else "Counts each onset, including repeats of the same stimulus.",
            )
            totals.addWidget(label, row, 0)
            values = QLabel(self), QLabel(self)
            for column, value in enumerate(values, 1):
                totals.addWidget(value, row, column, Qt.AlignmentFlag.AlignRight)
            self.values.append(values)
        content.addLayout(totals)
        layout.addWidget(self.details)

    def set_conditions(self, conditions: Sequence[Condition]) -> None:
        combo = self.condition_combo
        previous = combo.currentData()
        with QSignalBlocker(combo):
            combo.clear()
            for index, condition in enumerate(conditions):
                combo.addItem(condition.name, condition.condition_id)
                combo.setItemData(index, condition.name, Qt.ItemDataRole.ToolTipRole)
            if (selected := combo.findData(previous)) >= 0:
                combo.setCurrentIndex(selected)
        combo.setEnabled(bool(conditions))

    def set_message(self, text: str) -> None:
        self.message.setText(text)
        self.message.show()
        self.details.hide()

    def set_schedule(
        self, timing: ConditionStreamTiming, *, refresh_hz: float, presentations: int,
    ) -> None:
        schedule = _PeriodicSchedule(timing)
        self.opening.set_schedule(schedule)
        self.overview.set_schedule(schedule)
        cycles = timing.total_oddball_cycles
        visible_cycles = min(2, cycles)
        oddball_frames = tuple(schedule.oddball_frame(cycle) for cycle in range(visible_cycles))
        oddball_times = " and ".join(
            f"{frame / refresh_hz:.3f}".rstrip("0").rstrip(".") + " s" for frame in oddball_frames
        )
        effective_hz = refresh_hz / timing.frames_per_stimulus
        self.cycle_title.setText("First two cycles" if visible_cycles == 2 else "First cycle")
        oddball_hz = effective_hz / schedule.slots_per_cycle
        self.rates.setText(f"{effective_hz:.6g} Hz stimuli · {oddball_hz:.6g} Hz oddballs")
        self.rates.setToolTip(
            f"{timing.frames_per_stimulus} frames per stimulus at {refresh_hz:g} Hz.",
        )
        onset_label = "Oddball onset" if visible_cycles == 1 else "Oddball onsets"
        self.onsets.setText(f"{onset_label} at {oddball_times}")
        frames_text = " and ".join(f"{frame:,}" for frame in oddball_frames)
        self.onsets.setToolTip(f"{onset_label} at video frame {frames_text}, counted from frame 0.")
        self.end_time.setText(f"{timing.duration_seconds:.8g} s")
        pattern = f"{schedule.slots_per_cycle - 1:,} base + 1 oddball per cycle."
        self.opening.setAccessibleName(f"{pattern} {self.onsets.text()}.")
        self.opening.setToolTip(self.opening.accessibleName())
        self.overview.setAccessibleName(
            f"One presentation, {cycles:,} oddballs in {self.end_time.text()}.",
        )
        self.overview.setToolTip(self.overview.accessibleName())
        self.across.setText(f"Across {presentations:,}")
        for row, count in zip(self.values, (timing.total_stimuli - cycles, cycles, None),
                              strict=True):
            for label, multiplier in zip(row, (1, presentations), strict=True):
                if count is None:
                    text = f"{timing.duration_seconds * multiplier:.8g} s"
                    full_text = text
                else:
                    total = count * multiplier
                    full_text = f"{total:,}"
                    text = full_text if len(full_text) <= 12 else f"{total:.6g}"
                label.setText(text)
                label.setToolTip(full_text)
        self.message.hide()
        self.details.show()
