"""Editing gestures in reference pixels over a fitted participant preview."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QWidget

from fpvs_studio.core.participant_screen import Box, Element
from fpvs_studio.gui.design_system import COLOR_PRIMARY_BORDER, COLOR_SIGNAL, COLOR_SURFACE

_GRID = 8
_MARGIN = 32
_HANDLES = {
    "nw": Qt.CursorShape.SizeFDiagCursor, "ne": Qt.CursorShape.SizeBDiagCursor,
    "sw": Qt.CursorShape.SizeBDiagCursor, "se": Qt.CursorShape.SizeFDiagCursor,
    "n": Qt.CursorShape.SizeVerCursor, "s": Qt.CursorShape.SizeVerCursor,
    "e": Qt.CursorShape.SizeHorCursor, "w": Qt.CursorShape.SizeHorCursor,
}
_ARROWS: dict[int, tuple[int, int]] = {
    Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
    Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1),
}
_TABS = (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)


@dataclass
class _Drag:
    element: Element
    origin: QPointF
    handle: str
    box: Box
    started: bool = False


def _axis(
    start: int, length: int, delta: int, limit: int, side: int, minimum: int,
    neighbors: list[tuple[int, int]], tolerance: float,
) -> tuple[int, int, int | None]:
    """Move (-1) leading edge, (+1) trailing edge or (0) both, keeping anchors fixed."""
    if not delta:
        return start, length, None
    end = start + length
    minimum = min(minimum, length)
    low = minimum - length if side == 1 else -start
    high = length - minimum if side == -1 else limit - end
    delta = max(low, min(delta, high))
    guide = None
    if tolerance:
        # Prefer a shared edge or center over a nearby grid intersection.
        edges = [0, limit, _MARGIN, limit - _MARGIN]
        centers = [limit // 2]
        for x, width in neighbors:
            edges.extend((x, x + width))
            centers.append(x + width // 2)
        anchor = end if side == 1 else start
        candidates = [(target - anchor, target) for target in edges]
        if side:
            candidates.extend((target - anchor, target) for target in centers)
        else:
            candidates.extend((target - end, target) for target in edges)
            candidates.extend((target - start - length // 2, target) for target in centers)
        nearest, target = min(
            ((d, t) for d, t in candidates if low <= d <= high),
            key=lambda pair: abs(pair[0] - delta),
        )
        grid = round((anchor + delta) / _GRID) * _GRID - anchor
        if abs(nearest - delta) <= tolerance:
            delta, guide = nearest, target
        elif low <= grid <= high and abs(grid - delta) <= tolerance:
            delta = grid
    if side != 1:
        start += delta
    if side != -1:
        end += delta
    return start, end - start, guide


class DesignerCanvas(QWidget):
    """Transparent overlay. The owner fits this widget exactly to the displayed board."""

    selected = Signal(str)
    changing = Signal(str, object)
    moved = Signal(str, object)
    deleted = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.snap = True
        self.show_grid = False
        self._width = self._height = 1
        self._items: dict[str, Element] = {}
        self._selected = ""
        self._drag: _Drag | None = None
        self._guides: tuple[int | None, int | None] = (None, None)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("Participant screen layout")
        self.setAccessibleDescription(
            "Tab selects an element. Arrow keys move it. Ctrl+Tab leaves the canvas."
        )

    def set_scene(
        self, width: int, height: int, elements: tuple[Element, ...], selected: str | None,
    ) -> None:
        """Refresh from the draft without signaling, including during a live preview."""
        if (width, height, selected) != (self._width, self._height, self._selected):
            self._drag = None
            self._guides = (None, None)
        self._width, self._height = width, height
        layers = sorted(elements, key=lambda item: (item.kind != "panel", item.layer))
        self._items = {item.id: item for item in layers}
        self._selected = selected if selected and selected in self._items else ""
        self.update()

    def _rect(self, box: Box) -> QRectF:
        sx, sy = self.width() / self._width, self.height() / self._height
        left, top = round(box.x * sx), round(box.y * sy)
        return QRectF(left, top, round((box.x + box.width) * sx) - left,
                      round((box.y + box.height) * sy) - top)

    def _handles(self, rect: QRectF) -> dict[str, QPointF]:
        points = {}
        for tag in _HANDLES:
            x = rect.left() if "w" in tag else rect.right() if "e" in tag else rect.center().x()
            y = rect.top() if "n" in tag else rect.bottom() if "s" in tag else rect.center().y()
            points[tag] = QPointF(max(5, min(self.width() - 5, x)),
                                  max(5, min(self.height() - 5, y)))
        return points

    def _hit(self, point: QPointF) -> tuple[str, str]:
        current = self._items.get(self._selected)
        if current:
            rect = self._rect(current.box)
            handles = self._handles(rect)
            nearest = min(handles, key=lambda tag: (point - handles[tag]).manhattanLength())
            diff = point - handles[nearest]
            if max(abs(diff.x()), abs(diff.y())) <= 8 and (
                (point - rect.center()).manhattanLength() > 3
            ):
                return current.id, nearest
        for item in reversed(self._items.values()):
            if self._rect(item.box).contains(point):
                return item.id, ""
        return "", ""

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        sx, sy = self.width() / self._width, self.height() / self._height
        teal, dark = QColor(COLOR_SIGNAL), QColor(COLOR_PRIMARY_BORDER)
        if self.show_grid:
            grid = QColor(teal)
            grid.setAlpha(65)
            painter.setPen(grid)
            stride = _GRID
            while min(sx, sy) * stride < 5:
                stride *= 2
            for x in range(stride, self._width, stride):
                painter.drawLine(round(x * sx), 0, round(x * sx), self.height())
            for y in range(stride, self._height, stride):
                painter.drawLine(0, round(y * sy), self.width(), round(y * sy))
        painter.setPen(QPen(teal, 1, Qt.PenStyle.DashLine))
        gx, gy = self._guides
        if gx is not None:
            line = min(self.width() - 1, round(gx * sx))
            painter.drawLine(line, 0, line, self.height())
        if gy is not None:
            line = min(self.height() - 1, round(gy * sy))
            painter.drawLine(0, line, self.width(), line)
        if self._selected:
            box = self._drag.box if self._drag else self._items[self._selected].box
            rect = self._rect(box)
            painter.setPen(QPen(dark, 3))
            painter.drawRect(rect)
            painter.setPen(QPen(teal, 2))
            painter.drawRect(rect)
            painter.setPen(dark)
            painter.setBrush(QColor(COLOR_SURFACE))
            for center in self._handles(rect).values():
                painter.drawRect(QRectF(center.x() - 4, center.y() - 4, 8, 8))
        elif self.hasFocus():
            painter.drawRect(self.rect().adjusted(1, 1, -2, -2))

    def _select(self, key: str) -> None:
        if self._selected != key:
            self._selected = key
            self.update()
            self.selected.emit(key)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        point = event.position()
        key, handle = self._hit(point)
        self._select(key)
        if key and key == self._selected:
            item = self._items[key]
            self._drag = _Drag(item, point, handle, item.box)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag:
            self._track(event)
            return
        key, handle = self._hit(event.position())
        cursor = Qt.CursorShape.SizeAllCursor if key else Qt.CursorShape.ArrowCursor
        self.setCursor(_HANDLES.get(handle, cursor))

    def _track(self, event: QMouseEvent) -> None:
        drag = self._drag
        if not drag or not self.width() or not self.height():
            return
        offset = event.position() - drag.origin
        if not drag.started and offset.manhattanLength() < 4:
            return
        drag.started = True
        box = drag.element.box
        sx, sy = self.width() / self._width, self.height() / self._height
        dx, dy = round(offset.x() / sx), round(offset.y() / sy)
        handle = drag.handle
        horizontal = int("e" in handle) - int("w" in handle)
        vertical = int("s" in handle) - int("n" in handle)
        snap = self.snap and not (event.modifiers() & Qt.KeyboardModifier.AltModifier)
        boxes = [e.box for e in self._items.values() if e.id != drag.element.id] if snap else []
        minimum = 32 if drag.element.kind in {"choice", "rating", "input", "submit"} else 24
        x, w, gx = _axis(
            box.x, box.width, dx if horizontal or not handle else 0, self._width,
            horizontal, minimum, [(b.x, b.width) for b in boxes], 5 / sx if snap else 0,
        )
        y, h, gy = _axis(
            box.y, box.height, dy if vertical or not handle else 0, self._height,
            vertical, minimum, [(b.y, b.height) for b in boxes], 5 / sy if snap else 0,
        )
        self._guides = gx, gy
        self.update()
        if (x, y, w, h) != (drag.box.x, drag.box.y, drag.box.width, drag.box.height):
            drag.box = Box(x=x, y=y, width=w, height=h)
            self.changing.emit(drag.element.id, drag.box)

    def _commit(self, key: str, box: Box) -> None:
        self._items[key] = self._items[key].model_copy(update={"box": box})
        self.update()
        self.moved.emit(key, box)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._track(event)
        drag, self._drag = self._drag, None
        self._guides = (None, None)
        self.update()
        if drag and drag.box != drag.element.box:
            self._commit(drag.element.id, drag.box)

    def _cancel(self) -> None:
        drag, self._drag = self._drag, None
        self._guides = (None, None)
        self.update()
        if drag and drag.box != drag.element.box:
            self.changing.emit(drag.element.id, drag.element.box)

    def event(self, event: QEvent) -> bool:
        # Intercept Tab before QWidget performs default focus traversal.
        if isinstance(event, QKeyEvent):
            key = event.key()
            if event.type() == QEvent.Type.ShortcutOverride and (
                self._drag or key in _ARROWS or key in _TABS or key == Qt.Key.Key_Delete
            ):
                event.accept()
                return True
            if event.type() == QEvent.Type.KeyPress and key in _TABS:
                previous = key == Qt.Key.Key_Backtab or bool(
                    event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                )
                if self._drag:
                    return True
                if event.modifiers() & Qt.KeyboardModifier.ControlModifier or not self._items:
                    return self.focusNextPrevChild(not previous)
                ids = list(self._items)
                index = ids.index(self._selected) if self._selected else (0 if previous else -1)
                self._select(ids[(index + (-1 if previous else 1)) % len(ids)])
                return True
        if event.type() in (QEvent.Type.FocusOut, QEvent.Type.Hide, QEvent.Type.UngrabMouse):
            self._cancel()
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        current = self._items.get(self._selected)
        if self._drag:
            if key == Qt.Key.Key_Escape:
                self._cancel()
        elif key in _ARROWS and current:
            dx, dy = _ARROWS[key]
            step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            box = current.box
            x = max(0, min(self._width - box.width, box.x + step * dx))
            y = max(0, min(self._height - box.height, box.y + step * dy))
            if (x, y) != (box.x, box.y):
                self._commit(current.id, box.model_copy(update={"x": x, "y": y}))
        elif key == Qt.Key.Key_Delete:
            if current and current.kind == "panel" and not event.isAutoRepeat():
                self.deleted.emit(current.id)
        elif key == Qt.Key.Key_Escape and current:
            self._select("")
        elif key not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            super().keyPressEvent(event)
            return
        event.accept()
