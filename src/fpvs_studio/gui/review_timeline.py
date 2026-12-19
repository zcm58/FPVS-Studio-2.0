"""Keyboard-accessible timelines for Review. Only the preview moves during shuffle."""

from __future__ import annotations

from collections import Counter

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QRect,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QResizeEvent,
)
from PySide6.QtWidgets import QAbstractButton, QFrame, QScrollArea, QWidget

from fpvs_studio.gui.components import widget_animation_duration
from fpvs_studio.gui.design_system import StudioColorScheme, resolve_studio_theme
from fpvs_studio.gui.review_flow_model import Flow, Node
from fpvs_studio.gui.workspace_icons import workspace_icon

# Session, preparation, stream, response and break. Keep the role visible without color.
_DARK = (
    ("#2a3039", "#4b5867", "#c1cfdf"), ("#293c54", "#426287", "#a2caff"),
    ("#47c3cb", "#47c3cb", "#0b343a"), ("#3b324f", "#655382", "#d0bafa"),
    ("#44382a", "#795d3d", "#f1c88d"),
)
_LIGHT = (
    ("#e5ebef", "#b3c3cc", "#3e5265"), ("#dcecff", "#a7c6e6", "#23588d"),
    ("#66d3d7", "#369ba4", "#0b3639"), ("#eee5fb", "#c9b7e2", "#654391"),
    ("#ffefd4", "#dec08b", "#845316"),
)
_LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft


def _font(painter: QPainter, size: int, bold: bool = False) -> None:
    font = painter.font()
    font.setPixelSize(size)
    font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    painter.setFont(font)


class _Block(QAbstractButton):
    """A real button even when only the small insertion point is painted."""

    def __init__(
        self, parent: _Canvas, node: Node, tone: int, action: str = "open", *, empty: bool = False,
    ) -> None:
        super().__init__(parent)
        self._canvas = parent
        self.node, self.action, self.empty = node, action, empty
        self.tone = 4 if node.icon == "pause" and action == "open" else tone
        self.accent = False
        self._hover = QVariantAnimation(self)
        self._hover.setStartValue(0.0)
        self._hover.setEndValue(1.0)
        self._hover.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover.valueChanged.connect(lambda: self.update())
        self.setObjectName(f"flow_{action}_{node.condition_id}_{node.icon}")
        label = f"Add {action} {node.label}" if action != "open" else (
            " · ".join(filter(None, (node.label, node.detail)))
        )
        self.setText(label)
        self.setAccessibleName(label)
        self.setToolTip(node.tooltip if action == "open" and node.tooltip else label)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if node.route:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        super().focusInEvent(event)
        if event.reason() in {Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason}:
            self._canvas.focused.emit(self)

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Enter and self.action != "open" and not self.empty:
            duration = widget_animation_duration(self, 125)
            if duration:
                self._hover.setDuration(duration)
                self._hover.start()
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        theme = resolve_studio_theme(self.window().palette())
        active = self.hasFocus() or self.underMouse()
        dark = theme.scheme == StudioColorScheme.DARK
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.action != "open" and not self.empty:
                center = self.rect().center()
                p.setPen(QColor(theme.primary if active else theme.text_muted))
                p.drawLine(0, center.y(), self.width(), center.y())
                size = 16
                if active:
                    progress = float(self._hover.currentValue()) if self._hover.state() == (
                        QVariantAnimation.State.Running
                    ) else 1.0
                    radius = 10 + round(progress * 4)
                    p.setBrush(QColor(theme.primary))
                    p.drawEllipse(center, radius, radius)
                    size = radius + 5
                icon = workspace_icon("plus" if active else "right",
                                      theme.selected_text if active else theme.text_muted)
                icon.paint(
                    p, center.x() - size // 2, center.y() - size // 2, size, size,
                )
                return
            fill, edge, accent = (_DARK if dark else _LIGHT)[self.tone]
            if self.empty:
                fill, edge, accent = theme.page_background, theme.border_soft, theme.text_muted
            color = QColor(fill)
            if active:
                color = color.lighter(115) if dark else color.darker(105)
            p.setBrush(color)
            outline = theme.text_primary if self.hasFocus() or self.accent else (
                theme.primary if active else edge
            )
            p.setPen(QPen(QColor(outline), 2 if self.hasFocus() or self.accent else 1))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)
            compact = self.width() < 270 or self.height() < 40
            left = 10 if compact else 14
            icon = workspace_icon("plus" if self.empty else self.node.icon, accent)
            icon.paint(p, left, self.height() // 2 - 9, 18, 18)
            box = self.rect().adjusted(left + 25, 0, -left, 0)
            if self.node.detail and not self.empty:
                p.setPen(QColor(accent))
                _font(p, 12)
                if self.node.stack_detail:
                    # Keep the timing and background together below the condition name.
                    box.adjust(0, 2, 0, -2)
                    lower = box.adjusted(0, box.height() // 2, 0, 0)
                    box.setHeight(box.height() // 2)
                    p.drawText(lower, _LEFT, p.fontMetrics().elidedText(
                        self.node.detail, Qt.TextElideMode.ElideRight, lower.width(),
                    ))
                else:
                    detail = p.fontMetrics().elidedText(
                        self.node.detail, Qt.TextElideMode.ElideRight, box.width() // 2,
                    )
                    right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    p.drawText(box, right, detail)
                    box.adjust(0, 0, -p.fontMetrics().horizontalAdvance(detail) - 8, 0)
            _font(p, 13 if compact else 14, not self.empty)
            p.setPen(QColor(accent if self.tone == 2 or self.empty else theme.text_primary))
            text = "Add screen" if self.empty else self.node.label
            p.drawText(box, _LEFT, p.fontMetrics().elidedText(
                " ".join(text.split()), Qt.TextElideMode.ElideRight, box.width(),
            ))


class _Canvas(QWidget):
    requested = Signal(object, str, QPoint)
    focused = Signal(QWidget)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.buttons: list[_Block] = []
        self._titles: list[tuple[str, str, str, int, int]] = []
        self._columns = 0
        self._numbers: list[int] = []
        self._arrows: list[tuple[int, int]] = []
        self._positions: dict[tuple[str, int], int] = {}
        self._moves: list[tuple[_Block, int, int]] = []
        self._slide = QVariantAnimation(self)
        self._slide.setStartValue(0.0)
        self._slide.setEndValue(1.0)
        self._slide.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._slide.valueChanged.connect(self._move_rows)
        self._mark = QTimer(self)
        self._mark.setSingleShot(True)
        self._mark.timeout.connect(self._clear_accent)
        self._flow: Flow | None = None

    def _clear_accent(self) -> None:
        for button in self.buttons:
            if button.accent:
                button.accent = False
                button.update()

    def _move_rows(self, progress: float) -> None:
        for button, origin, end in self._moves:
            button.move(button.x(), round(origin + (end - origin) * progress))

    def _button(
        self, node: Node, tone: int, action: str = "open", *, empty: bool = False,
    ) -> _Block:
        button = _Block(self, node, tone, action, empty=empty)
        button.clicked.connect(lambda: self.requested.emit(
            node, action, button.mapToGlobal(button.rect().bottomLeft()),
        ))
        if action == "open" and node.route:
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda pos: self.requested.emit(node, "menu", button.mapToGlobal(pos)),
            )
        self.buttons.append(button)
        return button

    def present(self, flow: Flow, *, shuffle: bool) -> None:
        self._slide.stop()
        self._moves.clear()
        old = self._positions
        previous = self.buttons
        for button in previous:
            button.hide()
            button.deleteLater()
        self.buttons = []
        self._flow = flow
        self.arrange(old if shuffle else {})
        if previous and not shuffle:
            known = {(b.node.condition_id, b.node.label, b.node.detail, b.node.tooltip)
                     for b in previous}
            for b in self.buttons:
                key = (b.node.condition_id, b.node.label, b.node.detail, b.node.tooltip)
                b.accent = key not in known
        for button in self.buttons:
            button.show()
        if any(b.accent for b in self.buttons):
            self._mark.start(850)
        self.update()

    def arrange(self, old: dict[tuple[str, int], int]) -> None:
        if self._flow is None:
            return
        self._slide.stop()
        self._moves.clear()
        self._positions = {}
        self._titles.clear()
        self._numbers.clear()
        self._columns = 0
        self._arrows.clear()
        cursor = 0
        order: Counter[str] = Counter()
        viewport = self.parentWidget()
        assert viewport is not None
        pitch = max(52, min(66, (viewport.height() - 118) // 6))
        height = 40 if pitch < 56 else 46
        gutter, gap, lane = self._metrics()
        y = 0

        def take(
            node: Node, tone: int, action: str = "open", *, empty: bool = False,
        ) -> _Block:
            # A resize only repositions controls. A new projection starts with an empty list.
            nonlocal cursor
            if cursor == len(self.buttons):
                self._button(node, tone, action, empty=empty)
            cursor += 1
            return self.buttons[cursor - 1]

        def strip(text: str, icon: str, nodes: tuple[Node, ...]) -> None:
            nonlocal y
            if not nodes:
                return
            self._titles.append((text, icon, "", y, pitch))
            x = 112
            font = self.font()
            font.setPixelSize(13)
            font.setWeight(QFont.Weight.DemiBold)
            metrics = QFontMetrics(font)
            for node in nodes:
                button = take(node, 0)
                width = min((self.width() - 112) // len(nodes) - 32,
                            metrics.horizontalAdvance(button.text()) + 60)
                button.setGeometry(x, y + (pitch - 36) // 2, width, 36)
                x += width + 32
            y += pitch

        strip("Start", "start", self._flow.start)
        for index, group in enumerate(self._flow.groups):
            self._titles.append((group.title, "shuffle" if group.shuffled else "lock",
                                 group.hint, y, 44))
            y += 44
            if index == 0:
                self._columns = y
                y += 23
            for row in group.rows:
                identity = (row.condition_id, order[row.condition_id])
                order[row.condition_id] += 1
                self._positions[identity] = y
                distance = old.get(identity, y) - y
                size = pitch + (max(1, len(row.before), len(row.after)) - 1) * (height + 5)
                mid = y + (size - height) // 2
                self._numbers.append(y + size // 2)

                def place(
                    button: _Block, x: int, top: int, w: int, delta: int = distance,
                ) -> None:
                    button.setGeometry(x, top, w, height)
                    if delta:
                        self._moves.append((button, top + delta, top))

                for side, nodes, tone in (("before", row.before, 1), ("after", row.after, 3)):
                    x = gutter if side == "before" else gutter + 2 * (gap + lane)
                    if side == "after":
                        place(take(row.stream, 2), gutter + lane + gap, mid, lane)
                        if row.can_add:
                            place(take(row.stream, tone, side), x - gap, mid, gap)
                        elif nodes:
                            self._arrows.append((x - gap, mid + height // 2))
                    top = mid - (len(nodes) - 1) * (height + 5) // 2
                    for k, node in enumerate(nodes):
                        place(take(node, tone), x, top + k * (height + 5), lane)
                    if not nodes and row.can_add:
                        place(take(row.stream, tone, side, empty=True), x, mid, lane)
                    if side == "before":
                        if row.can_add:
                            place(take(row.stream, tone, side), x + lane, mid, gap)
                        elif nodes:
                            self._arrows.append((x + lane, mid + height // 2))
                y += size
            strip("Between", "pause", group.finish)
        strip("Finish", "finish", self._flow.finish)
        self.setMinimumHeight(y)
        if self._moves:
            duration = widget_animation_duration(self, 150)
            if duration and len(self._moves) < 60:
                # Keep the longest travelling condition legible while rows cross.
                for button, _, _ in sorted(self._moves, key=lambda move: abs(move[2] - move[1])):
                    button.raise_()
                self._slide.setDuration(duration * 2)
                self._move_rows(0.0)
                self._slide.start()
            else:
                for button, _, _ in self._moves:
                    button.accent = True

    def _metrics(self) -> tuple[int, int, int]:
        gutter, gap = (34, 40) if self.width() < 932 else (44, 62)
        return gutter, gap, (self.width() - gutter - 2 * gap) // 3

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.arrange({})

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        theme = resolve_studio_theme(self.window().palette())
        gutter, gap, lane = self._metrics()
        with QPainter(self) as p:
            for title, icon, hint, top, height in self._titles:
                p.setPen(QColor(theme.border_soft))
                p.drawLine(0, top, self.width(), top)
                workspace_icon(icon, theme.text_secondary).paint(
                    p, 0, top + (height - 18) // 2, 18, 18,
                )
                _font(p, 16, True)
                p.setPen(QColor(theme.text_primary))
                p.drawText(QRect(26, top, self.width()-26, height), _LEFT, title)
                x = 40 + p.fontMetrics().horizontalAdvance(title)
                _font(p, 13)
                p.setPen(QColor(theme.text_muted))
                p.drawText(QRect(x, top, self.width()-x, height), _LEFT, hint)
            _font(p, 13, True)
            p.setPen(QColor(theme.text_muted))
            if self._columns:
                for i, label in enumerate(("Before", "Stimulus", "After")):
                    box = QRect(gutter + i * (lane + gap), self._columns, lane, 20)
                    p.drawText(box, _LEFT, label)
            for i, center in enumerate(self._numbers, 1):
                p.drawText(QRect(0, center - 12, gutter, 24), _LEFT, f"{i:02}")
            for start, mid in self._arrows:
                p.drawLine(start, mid, start + gap, mid)
                workspace_icon("right", theme.text_muted).paint(
                    p, start + gap // 2 - 8, mid - 8, 16, 16,
                )
            for button in self.buttons:
                if button.tone == 0 and button.x() > 112:
                    workspace_icon("right", theme.text_muted).paint(
                        p, button.x()-24, button.y()+10, 16, 16,
                    )


class Timeline(QScrollArea):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("review_flow")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setMinimumHeight(220)
        self.canvas = _Canvas(self.viewport())
        self.setWidget(self.canvas)
        self.canvas.focused.connect(self.ensureWidgetVisible)
        self.canvas.setAutoFillBackground(False)
        self.viewport().setAutoFillBackground(False)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.canvas.arrange({})
