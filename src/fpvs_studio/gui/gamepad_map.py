"""Operator-only controller diagram. Paint samples already read by the active dialog."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from fpvs_studio.gui.components import mark_text_role
from fpvs_studio.gui.design_system import StudioTheme, resolve_studio_theme
from fpvs_studio.gui.detection_motion import PreviewValue
from fpvs_studio.runtime.gamepad import (
    ControllerError,
    Gamepad,
    button_name,
    is_xinput,
    load_continue,
    load_responses,
    optional_mapping,
)


def assigned_buttons(device: Gamepad, *, detection: bool = True) -> dict[str, int]:
    """Only assignments on this exact device. The launch gate validates separately."""
    assigned: dict[str, int] = {}
    try:
        nav = load_continue()
        if nav and (nav.slot, nav.device) == (device.slot, device.identity):
            assigned["Continue"] = nav.button
    except (ControllerError, OSError):
        pass
    if not detection:
        try:
            responses = load_responses()
            if responses and (responses.slot, responses.device) == (device.slot, device.identity):
                if responses.fixation:
                    assigned["Fixation"] = responses.fixation
                for key, number in responses.tasks.items():
                    assigned[f"Key {key.upper()}"] = number
        except (ControllerError, OSError):
            pass
        return assigned
    try:
        pair = optional_mapping()
        if pair and (pair.slot, pair.device) == (device.slot, device.identity):
            assigned.update(Yes=pair.yes, No=pair.no)
    except (ControllerError, OSError):
        pass
    return assigned


_XBOX = "Xbox layout"
_WIRED = "Logitech F310"
_WIRELESS = "Logitech F710"
_SONY = "DUALSHOCK 4"
_GENERIC = "Generic gamepad"

# Physical controls are identified by position in this tuple, in XInput order
# followed by LT, RT, system and touch pad. Zero means no digital input.
_STANDARD = (*range(1, 15), 0, 0, 0, 0)
_JOYSTICK_10 = (1, 2, 3, 4, 0, 0, 0, 0, 8, 7, 9, 10, 5, 6, 0, 0, 0, 0)
_JOYSTICK_12 = (2, 3, 1, 4, 0, 0, 0, 0, 10, 9, 11, 12, 5, 6, 7, 8, 0, 0)
_JOYSTICK_14 = (*_JOYSTICK_12[:16], 13, 14)

# A view preference for this Studio process only. Never change a saved mapping.
_layouts: dict[tuple[int, str], str] = {}


def _choices(device: Gamepad) -> tuple[str, ...]:
    if is_xinput(device.identity):
        return _GENERIC, _XBOX, _WIRED, _WIRELESS
    extra = {10: (_XBOX, _WIRED, _WIRELESS), 12: (_WIRED, _WIRELESS), 14: (_SONY,)}
    return (_GENERIC, *extra.get(device.buttons, ()))


# Accept explicit model names only. A source, button count or generic
# "Wireless Controller" name alone cannot identify the physical controller.
_MODELS = {
    "xbox controller": _XBOX,
    "xbox wireless controller": _XBOX,
    "xbox one controller": _XBOX,
    "xbox 360 controller": _XBOX,
    "xbox 360 controller for windows": _XBOX,
    "logitech f310": _WIRED,
    "logitech gamepad f310": _WIRED,
    "logitech f710": _WIRELESS,
    "logitech gamepad f710": _WIRELESS,
    "logitech wireless gamepad f710": _WIRELESS,
    "dualshock 4": _SONY,
    "dualshock 4 wireless controller": _SONY,
}


def _initial_layout(device: Gamepad, choices: tuple[str, ...]) -> str:
    preferred = _layouts.get((device.slot, device.identity))
    if preferred is None:
        preferred = _MODELS.get(" ".join(device.name.casefold().split()), _GENERIC)
    return preferred if preferred in choices else _GENERIC


def _outline(model: str) -> QPainterPath:
    path = QPainterPath()
    if model == _XBOX:
        path.moveTo(210, 16)
        path.lineTo(262, 16)
        path.cubicTo(290, 14, 344, 27, 361, 47)
        path.cubicTo(374, 62, 417, 198, 413, 229)
        path.cubicTo(411, 259, 401, 275, 371, 279)
        path.cubicTo(363, 280, 325, 237, 305, 220)
        path.quadTo(294, 209, 272, 209)
        path.lineTo(148, 209)
        path.quadTo(126, 209, 115, 220)
        path.cubicTo(95, 237, 57, 280, 49, 279)
        path.cubicTo(19, 275, 9, 259, 7, 229)
        path.cubicTo(3, 198, 46, 62, 59, 47)
        path.cubicTo(76, 27, 130, 14, 158, 16)
    elif model == _SONY:
        path.moveTo(210, 36)
        path.lineTo(329, 36)
        path.cubicTo(373, 36, 392, 65, 402, 131)
        path.cubicTo(417, 208, 425, 271, 389, 275)
        path.cubicTo(355, 280, 341, 226, 320, 191)
        path.quadTo(303, 177, 286, 183)
        path.lineTo(134, 183)
        path.quadTo(117, 177, 100, 191)
        path.cubicTo(79, 226, 65, 280, 31, 275)
        path.cubicTo(-5, 271, 3, 208, 18, 131)
        path.cubicTo(28, 65, 47, 36, 91, 36)
    else:
        path.moveTo(210, 52)
        path.cubicTo(260, 52, 284, 40, 331, 40)
        path.cubicTo(387, 40, 404, 104, 410, 181)
        path.cubicTo(419, 252, 393, 286, 358, 270)
        path.cubicTo(336, 261, 324, 213, 303, 195)
        path.quadTo(276, 180, 251, 181)
        path.lineTo(169, 181)
        path.quadTo(144, 180, 117, 195)
        path.cubicTo(96, 213, 84, 261, 62, 270)
        path.cubicTo(27, 286, 1, 252, 10, 181)
        path.cubicTo(16, 104, 33, 40, 89, 40)
        path.cubicTo(136, 40, 160, 52, 210, 52)
    path.closeSubpath()
    return path


def _guide(p: QPainter, theme: StudioTheme) -> None:
    """Inset central panel and the inactive system key on the supplied schematic."""
    panel = QPainterPath(QPointF(154, 16))
    panel.lineTo(171, 57)
    panel.quadTo(174, 66, 186, 66)
    panel.lineTo(234, 66)
    panel.quadTo(246, 66, 249, 57)
    panel.lineTo(266, 16)
    panel.closeSubpath()
    p.setBrush(QColor(theme.border_soft))
    p.setPen(QPen(QColor(theme.border), 1.3))
    p.drawPath(panel)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(theme.surface_elevated))
    p.drawEllipse(QPointF(210, 41), 18, 18)
    seam = QPainterPath(QPointF(199, 26))
    seam.quadTo(204, 25, 210, 30)
    seam.quadTo(216, 25, 221, 26)
    seam.quadTo(216, 30, 214, 34)
    seam.quadTo(224, 45, 224, 52)
    seam.quadTo(216, 41, 210, 38)
    seam.quadTo(204, 41, 196, 52)
    seam.quadTo(196, 45, 206, 34)
    seam.quadTo(204, 30, 199, 26)
    p.setBrush(QColor(theme.border))
    p.drawPath(seam)


def _shell() -> QPainterPath:
    outline = QPainterPath(QPointF(200, 29))
    outline.cubicTo(157, 29, 131, 21, 88, 21)
    outline.cubicTo(53, 21, 40, 42, 31, 77)
    outline.cubicTo(20, 119, 1, 187, 34, 194)
    outline.cubicTo(63, 201, 83, 153, 113, 153)
    outline.cubicTo(151, 153, 166, 148, 200, 148)
    outline.cubicTo(234, 148, 249, 153, 287, 153)
    outline.cubicTo(317, 153, 337, 201, 366, 194)
    outline.cubicTo(399, 187, 380, 119, 369, 77)
    outline.cubicTo(360, 42, 347, 21, 312, 21)
    outline.cubicTo(269, 21, 243, 29, 200, 29)
    outline.closeSubpath()
    return outline


class _ControllerFace(QWidget):
    """Paint key travel in device coordinates, indexed by Windows button number."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setMinimumHeight(216)
        self.setMaximumHeight(260)
        self.generic_shell = _shell()
        self.shell = _outline(_XBOX)
        self.model = _GENERIC
        self.channels = _STANDARD
        self.xinput = False
        self.count = 0
        self.pressed_mask = 0
        self.assigned: set[int] = set()
        self.expected: int | None = None
        self.travel: dict[int, PreviewValue] = {}

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(406, 244)

    def sample(self, mask: int, *, settle: bool = False) -> None:
        changed = self.pressed_mask ^ mask
        self.pressed_mask = mask
        if settle:
            for number, motion in self.travel.items():
                motion.move_to(float(bool(mask & (1 << (number - 1)))), animate=False)
        while changed:
            number = changed.bit_length()
            bit = 1 << (number - 1)
            changed ^= bit
            if number not in self.travel:
                self.travel[number] = PreviewValue(self, duration_ms=110)
            self.travel[number].move_to(float(bool(mask & bit)), animate=not settle)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        theme = resolve_studio_theme(self.window().palette())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        generic = self.model == _GENERIC
        w, h = (400, 204) if generic else (420, 286)
        scale = min(self.width() / w, self.height() / h)
        p.translate((self.width() - w * scale) / 2, (self.height() - h * scale) / 2)
        p.scale(scale, scale)
        try:
            if generic:
                self._body(p, theme)
                if self.xinput:
                    self._generic_controls(p, theme)
                else:
                    self._numbered(p, theme)
            else:
                self._standard(p, theme)
        finally:
            p.end()

    def _body(self, p: QPainter, theme: StudioTheme) -> None:
        # Controller edge, grip seams and a fine stipple on each handle.
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.border))
        p.drawPath(self.generic_shell.translated(0, 3))
        shell = QLinearGradient(0, 22, 0, 194)
        shell.setColorAt(0, QColor(theme.surface_elevated))
        shell.setColorAt(1, QColor(theme.border_soft))
        p.setBrush(shell)
        p.setPen(QPen(QColor(theme.border), 1.2))
        p.drawPath(self.generic_shell)
        for mirror in (False, True):
            p.save()
            if mirror:
                p.translate(400, 0)
                p.scale(-1, 1)
            p.setClipPath(self.generic_shell)
            grip = QPainterPath(QPointF(26, 86))
            grip.cubicTo(35, 113, 66, 144, 111, 153)
            grip.lineTo(61, 206)
            grip.lineTo(0, 206)
            grip.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.border_soft))
            p.drawPath(grip)
            p.setBrush(QColor(theme.border))
            for row in range(6):
                for col in range(6 - abs(3 - row)):
                    p.drawEllipse(QPointF(31 + 6 * col, 139 + 6 * row), 0.85, 0.85)
            p.restore()

    def _generic_controls(self, p: QPainter, theme: StudioTheme) -> None:
        # XInput supplies button meanings even when Windows omits the model.
        self._cap(p, theme, 13, 93, 21, "LB", 35, 11, rounding=9)
        self._cap(p, theme, 14, 307, 21, "RB", 35, 11, rounding=9)
        self._cap(p, theme, 10, 169, 61, "Back", 23, 11)
        self._cap(p, theme, 9, 231, 61, "Start", 23, 11)
        self._controls(p, theme, ((150, 113), (250, 113)), (82, 78), (318, 78))

    def _standard(self, p: QPainter, theme: StudioTheme) -> None:
        xbox = self.model == _XBOX
        sony = self.model == _SONY
        # Trigger caps recede behind the shoulders. Only digital lines light up.
        for side, x in enumerate((103, 317) if xbox else (88, 332)):
            p.save()
            p.translate(x, 14 if xbox else 12)
            p.rotate((-1 if not side else 1) * (16 if xbox else 5))
            self._cap(p, theme, 15 + side, 0, 0,
                      "" if xbox else ("L2", "R2")[side] if sony else ("LT", "RT")[side],
                      27, 8, rounding=9)
            p.restore()
        if self.model == _WIRED:
            p.setPen(QPen(QColor(theme.border), 6))
            p.drawLine(210, 0, 210, 54)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.border))
        p.drawPath(self.shell.translated(0, 3))
        finish = QLinearGradient(0, 24, 0, 276)
        finish.setColorAt(0, QColor(theme.surface_elevated))
        finish.setColorAt(1, QColor(theme.border_soft))
        p.setBrush(finish)
        p.setPen(QPen(QColor(theme.border), 1.6))
        p.drawPath(self.shell)
        for side, x in enumerate((103, 317) if xbox else (88, 332)):
            p.save()
            p.translate(x, 28 if xbox else 33)
            p.rotate((-1 if not side else 1) * (16 if xbox else 5))
            self._cap(p, theme, 13 + side, 0, 0, ("L1", "R1")[side] if sony else
                      ("LB", "RB")[side], 36, 10, rounding=10)
            p.restore()
        if xbox:
            _guide(p, theme)
            self._cap(p, theme, 10, 180, 89, "", 11, 11)
            self._cap(p, theme, 9, 240, 89, "", 11, 11)
        elif sony:
            self._cap(p, theme, 18, 210, 75, "", 59, 34, rounding=8)
            self._cap(p, theme, 10, 132, 66, "", 7, 14)
            self._cap(p, theme, 9, 288, 66, "", 7, 14)
            self._cap(p, theme, 17, 210, 152, "PS", 14, 14)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.border))
            for i in range(5):
                for j in range(2):
                    p.drawEllipse(QPointF(200 + 5 * i, 121 + 6 * j), 1.7, 1.7)
        else:
            p.setBrush(QColor(theme.border_soft))
            p.drawRoundedRect(QRectF(125, 60, 170, 79), 37, 37)
            p.setBrush(QColor(theme.surface_elevated))
            p.drawEllipse(QPointF(210, 87), 20, 20)
            self._cap(p, theme, 10, 161, 86, "Back", 23, 11)
            self._cap(p, theme, 9, 259, 86, "Start", 23, 11)
            p.setBrush(QColor(theme.border))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(164, 116, 30, 11), 5, 5)
            p.drawEllipse(QPointF(201, 122), 2.8, 2.8)
            if self.model == _WIRELESS:
                p.drawRoundedRect(QRectF(225, 116, 30, 11), 5, 5)
        if xbox:
            self._controls(p, theme, ((107, 89), (263, 151)), (157, 155), (315, 89))
        else:
            self._controls(p, theme, ((151, 166), (269, 166)), (79, 103), (341, 103))

    def _controls(
        self, p: QPainter, theme: StudioTheme, sticks: tuple[tuple[int, int], ...],
        dpad: tuple[int, int], face: tuple[int, int],
    ) -> None:
        for i, (x, y) in enumerate(sticks, 11):
            p.setBrush(QColor(theme.border_soft))
            p.setPen(QPen(QColor(theme.border), 1.5))
            p.drawEllipse(QPointF(x, y), 33, 33)
            self._cap(p, theme, i, x, y, "LS" if i == 11 else "RS", 23, 23)
        x, y = dpad
        p.setBrush(QColor(theme.border_soft))
        p.setPen(QPen(QColor(theme.border), 1))
        p.drawEllipse(QPointF(x, y), 35, 35)
        p.setBrush(QColor(theme.surface_elevated))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(QRectF(x - 10, y - 10, 20, 20))
        for i, (dx, dy) in enumerate(((0, -20), (0, 20), (-20, 0), (20, 0)), 5):
            self._cap(p, theme, i, x + dx, y + dy, "", 10, 10, rounding=4)
        x, y = face
        for i, (dx, dy) in enumerate(((0, 28), (28, 0), (-28, 0), (0, -28)), 1):
            self._cap(p, theme, i, x + dx, y + dy, "ABXY"[i - 1], 14, 14)

    def _numbered(self, p: QPainter, theme: StudioTheme) -> None:
        # WinMM has no physical button positions. Use a centered numbered bank.
        count = self.count
        columns = min(count, 8 if count > 18 else 6)
        if not columns:
            return
        rows = (count + columns - 1) // columns
        for index in range(count):
            row, col = divmod(index, columns)
            length = min(columns, count - row * columns)
            x = 200 + (col - (length - 1) / 2) * (32 if columns == 8 else 39)
            y = 87 + (row - (rows - 1) / 2) * (28 if rows == 4 else 35)
            r = 11 if rows == 4 else 13
            self._cap(p, theme, index + 1, x, y, str(index + 1), r, r)

    def _cap(
        self, p: QPainter, theme: StudioTheme, number: int, x: float, y: float,
        text: str, w: float, h: float, *, rounding: float | None = None,
    ) -> None:
        p.save()
        p.translate(x, y)
        physical = number
        if self.model != _GENERIC:
            number = self.channels[physical - 1]
        motion = self.travel.get(number)
        depth = motion.value if motion else 0.0
        held = bool(number and self.pressed_mask & (1 << (number - 1)))
        bound = number in self.assigned
        rect = QRectF(-w, -h, 2 * w, 2 * h)
        radius = h if rounding is None else rounding
        if number and self.expected == number:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(theme.focus_ring), 1.7, Qt.PenStyle.DashLine))
            p.drawRoundedRect(rect.adjusted(-4, -4, 4, 4), radius + 4, radius + 4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.primary_border if held else theme.border))
        if number:
            p.drawRoundedRect(rect.translated(0, 2.2), radius, radius)
        p.translate(0, 2.2 * depth)
        p.scale(1 - 0.08 * depth, 1 - 0.08 * depth)
        fill = theme.primary if held else theme.surface_alt if bound else theme.surface_elevated
        p.setBrush(QColor(fill if number else theme.border_soft))
        p.setPen(QPen(QColor(theme.primary if bound or held else theme.border),
                      2.4 if bound or held else 1.2))
        p.drawRoundedRect(rect, radius, radius)
        ink = QColor(theme.selected_text if held else theme.text_primary)
        face_button = (self.xinput or self.model != _GENERIC) and physical <= 4
        if face_button and not held and self.model != _GENERIC:
            dark = QColor(fill).lightness() < 128
            colors = (("#8dda7b", "#ff9284", "#82bdff", "#ffd873") if dark else
                      ("#317519", "#b32924", "#254eb2", "#8a5900"))
            if self.model == _SONY:
                colors = (("#82bdff", "#ff9284", "#fca0d1", "#68e2be") if dark else
                          ("#254eb2", "#b32924", "#a4226b", "#157455"))
            ink = QColor(colors[physical - 1])
        p.setPen(QPen(ink if number else QColor(theme.text_secondary), 1.6))
        if self.model == _SONY and physical in (9, 10):
            pass  # Narrow Options and Share keys. No Xbox icons.
        elif face_button and self.model == _SONY:
            p.setBrush(Qt.BrushStyle.NoBrush)
            if physical == 1:
                p.drawLine(-5, -5, 5, 5)
                p.drawLine(5, -5, -5, 5)
            elif physical == 2:
                p.drawEllipse(QPointF(0, 0), 6, 6)
            elif physical == 3:
                p.drawRect(QRectF(-5, -5, 10, 10))
            else:
                p.drawPolygon(QPolygonF([QPointF(0, -6), QPointF(-6, 5), QPointF(6, 5)]))
        elif text:
            font = p.font()
            font.setPixelSize(16 if face_button else 12)
            font.setBold(True)
            p.setFont(font)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        elif 5 <= physical <= 8:
            p.rotate((0, 180, 270, 90)[physical - 5])
            p.setBrush(ink if number else QColor(theme.text_secondary))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPolygon(QPolygonF([QPointF(0, -4), QPointF(-4, 3), QPointF(4, 3)]))
        elif physical == 9:
            for dy in (-4, 0, 4):
                p.drawLine(-6, dy, 6, dy)
        elif physical == 10:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(-6, -5, 8, 7))
            p.drawRect(QRectF(-2, -2, 8, 7))
        p.restore()


class ButtonProgress(QLabel):
    """One segment per step. The label and the input gates never wait for paint."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.progress = PreviewValue(self, duration_ms=150)
        self.steps = 0
        self.setContentsMargins(0, 0, 0, 10)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        mark_text_role(self, "dialogTitle")

    def set_step(self, text: str, completed: int, total: int) -> None:
        self.setText(text)
        self.steps = total
        target = completed / total if total else 0.0
        self.progress.move_to(target, animate=target > 0)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self.steps:
            return
        theme = resolve_studio_theme(self.window().palette())
        painter = QPainter(self)
        gap = 5
        width = (self.width() + gap) / self.steps
        for index in range(self.steps):
            track = QRectF(index * width, self.height() - 3, width - gap, 3)
            painter.fillRect(track, QColor(theme.border))
            fraction = self.progress.value * self.steps - index
            if fraction > 0:
                track.setWidth(track.width() * min(1, fraction))
                painter.fillRect(track, QColor(theme.primary))
        painter.end()


class ControllerMap(QWidget):
    """An illustrative layout and an equivalent text readout for the operator."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.device: Gamepad | None = None
        self.assignments: dict[str, int] = {}
        self.last = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.face = _ControllerFace(self)
        layout.addWidget(self.face)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.layout_choice = QComboBox(self)
        self.layout_choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.layout_choice.setAccessibleName("Illustrated controller layout")
        self.layout_choice.setToolTip(
            "Choose the closest layout. Check which buttons light up before assigning them."
        )
        self.layout_choice.currentTextChanged.connect(self._choose_layout)
        row.addWidget(self.layout_choice)
        self.readout = QLabel(self)
        self.readout.setTextFormat(Qt.TextFormat.PlainText)
        self.readout.setWordWrap(True)
        self.readout.setMinimumHeight(34)
        mark_text_role(self.readout, "body")
        row.addWidget(self.readout, 1)
        layout.addLayout(row)
        self.hide()

    def _choose_layout(self, model: str) -> None:
        if self.device is None or not model:
            return
        _layouts[self.device.slot, self.device.identity] = model
        self._orient(self.device, model)

    def _orient(self, device: Gamepad, model: str) -> None:
        self.face.model = model
        self.face.channels = _STANDARD
        if model != _GENERIC:
            self.face.shell = _outline(model)
            if not self.face.xinput:
                channels = {10: _JOYSTICK_10, 12: _JOYSTICK_12, 14: _JOYSTICK_14}
                self.face.channels = channels[device.buttons]
        self.face.update()
        if not self.last and not self.face.pressed_mask:
            self.readout.setText(
                "Generic gamepad · Windows button numbers"
                if self.layout_choice.count() == 1 else
                "" if self.face.xinput else
                "Button numbers vary by driver."
            )

    def attach(self, device: Gamepad | None, *, detection: bool = True) -> None:
        self.device = device
        self.clear_press()
        self.face.expected = None
        self.setVisible(device is not None)
        if device is None:
            self.bind({})
            return
        self.face.xinput = is_xinput(device.identity)
        self.face.count = device.buttons
        choices = _choices(device)
        model = _initial_layout(device, choices)
        with QSignalBlocker(self.layout_choice):
            self.layout_choice.clear()
            self.layout_choice.addItems(choices)
            self.layout_choice.setCurrentText(model)
        metrics = self.layout_choice.fontMetrics()
        self.layout_choice.setMinimumWidth(max(metrics.horizontalAdvance(s) for s in choices) + 44)
        self.layout_choice.setVisible(len(choices) > 1)
        self._orient(device, model)
        self.bind(assigned_buttons(device, detection=detection))

    def bind(self, assignments: dict[str, int], expected: int | None = None) -> None:
        self.assignments = dict(assignments)
        self.face.assigned = set(assignments.values())
        self.face.expected = expected
        self.face.setAccessibleName(self.legend() or "Unassigned controller buttons")
        self.face.update()

    def legend(self) -> str:
        if self.device is None:
            return ""
        pairs = []
        for role, value in self.assignments.items():
            name = button_name(self.device.identity, value)
            # Keep the action with its device label when a long legend wraps.
            pair = f"{role} = {name}"
            pairs.append(pair.replace(" ", "\u00a0") if " " in name else pair)
        return "    ".join(pairs)

    def device_legend(self) -> str:
        assert self.device is not None
        source = "XInput" if self.face.xinput else "Joystick"
        actions = self.legend() or "No buttons assigned"
        return f"{source} {self.device.slot + 1}    {actions}"

    def clear_press(self) -> None:
        self.face.sample(0, settle=True)
        self.last = ""
        self.readout.clear()

    def sample(self, mask: int) -> None:
        if not self.device or self.face.pressed_mask == mask:
            return
        self.face.sample(mask)
        if not mask:
            self.readout.setText(f"Last press   {self.last}" if self.last else "Released")
        elif mask.bit_count() > 1:
            self.last = ""
            self.readout.setText(f"{mask.bit_count()} buttons held · Use one at a time")
        else:
            number = mask.bit_length()
            name = button_name(self.device.identity, number)
            role = next((k for k, v in self.assignments.items() if v == number), "Unassigned")
            self.last = f"{name} · {role}"
            self.readout.setText(f"Pressed   {self.last}")
