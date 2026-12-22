"""Numeric entry for authorizing changes to a study's setup."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    QRegularExpression,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QRegularExpressionValidator,
)
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.gui.components import (
    PathValueLabel,
    apply_dialog_theme,
    mark_error_text,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
    widget_animation_duration,
)
from fpvs_studio.gui.design_system import resolve_studio_theme

PasscodeDialogMode = Literal["set", "unlock", "change"]
PasscodeCheck = Callable[[str], str | None]

_DIGIT_COUNT = 6
_FEEDBACK_MS = 120
_KEYS = "1234567890"
_SET_PASSCODE = "Set Passcode to Lock This Experiment"


def _is_digit_key(event: QKeyEvent) -> bool:
    text = event.text()
    digit_modifiers = (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier)
    return len(text) == 1 and text in _KEYS and event.modifiers() in digit_modifiers


class _PasscodeEntry(QLineEdit):
    """One accessible secret field, drawn as six fixed masked positions."""

    key_entered = Signal(str)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("setup_passcode_entry")
        self.setEchoMode(QLineEdit.EchoMode.Password)
        self.setMaxLength(_DIGIT_COUNT)
        self.setValidator(QRegularExpressionValidator(QRegularExpression("[0-9]{0,6}"), self))
        self.setInputMethodHints(
            Qt.InputMethodHint.ImhDigitsOnly
            | Qt.InputMethodHint.ImhSensitiveData
            | Qt.InputMethodHint.ImhNoPredictiveText
        )
        self.setFixedSize(214, 38)
        self.setAccessibleName("Six-digit setup passcode")
        self.textChanged.connect(self._refresh_progress)
        self._refresh_progress("")

    def insert_digit(self, digit: str) -> None:
        previous = self.text()
        self.insert(digit)
        if self.text() != previous:
            self.key_entered.emit(digit)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if _is_digit_key(event):
            if not event.isAutoRepeat():
                self.insert_digit(event.text())
            event.accept()
            return
        if event.key() == Qt.Key.Key_Backspace and not event.modifiers():
            previous = self.text()
            self.backspace()
            if self.text() != previous:
                self.key_entered.emit("backspace")
            event.accept()
            return
        super().keyPressEvent(event)

    def _refresh_progress(self, value: str) -> None:
        self.setAccessibleDescription(f"{len(value)} of {_DIGIT_COUNT} digits entered")
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:
        theme = resolve_studio_theme(self.palette())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.hasFocus():
            painter.setPen(QPen(QColor(theme.focus_ring), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)
        length = len(self.text())
        for position in range(_DIGIT_COUNT):
            filled = position < length
            painter.setPen(QPen(QColor(theme.primary if filled else theme.control_border), 1.5))
            if filled:
                painter.setBrush(QColor(theme.primary))
            else:
                painter.setBrush(Qt.BrushStyle.NoBrush)
            x = self.width() / 2 + (position - (_DIGIT_COUNT - 1) / 2) * 26
            painter.drawEllipse(QPointF(x, self.height() / 2), 6, 6)


class _KeyButton(QPushButton):
    """A keypad key with brief tonal feedback for mouse and physical input."""

    def __init__(self, label: str, parent: QWidget) -> None:
        super().__init__(label, parent)
        self.setAutoDefault(False)
        self.setFixedSize(70, 40)
        self._feedback = 0.0
        self._release = QTimer(self)
        self._release.setSingleShot(True)
        self._release.timeout.connect(self._clear_feedback)
        self._fade = QVariantAnimation(self)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.valueChanged.connect(self._change_feedback)

    def flash(self) -> None:
        self._release.stop()
        self._fade.stop()
        self._change_feedback(1.0)
        duration = widget_animation_duration(self, _FEEDBACK_MS)
        if duration:
            self._fade.setDuration(duration)
            self._fade.start()
        else:
            self._release.start(_FEEDBACK_MS)

    def _change_feedback(self, value: float) -> None:
        self._feedback = value
        self.update()

    def _clear_feedback(self) -> None:
        self._change_feedback(0.0)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        theme = resolve_studio_theme(self.palette())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._feedback:
            tint = QColor(theme.primary)
            tint.setAlphaF(0.27 * self._feedback)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tint)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), 5, 5)
        if not self.text():
            painter.translate(self.width() / 2, self.height() / 2)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(theme.text_primary), 1.5))
            points = [(-9, 0), (-4, -5), (9, -5), (9, 5), (-4, 5), (-9, 0)]
            painter.drawPolyline([QPointF(x, y) for x, y in points])
            painter.drawLine(QPointF(0, -2.5), QPointF(5, 2.5))
            painter.drawLine(QPointF(0, 2.5), QPointF(5, -2.5))


class SetupPasscodeDialog(QDialog):
    """Set, verify, or change a project-specific six-digit passcode.

    Checks return a user-facing error to keep the interaction open, or None
    to advance. Credential storage and recovery belong to the caller.
    """

    def __init__(
        self,
        project_name: str,
        *,
        mode: PasscodeDialogMode = "set",
        verify: PasscodeCheck | None = None,
        on_submit: PasscodeCheck | None = None,
        allow_recovery: bool = False,
        action_text: str = _SET_PASSCODE,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if mode == "change" and verify is None:
            raise ValueError("Changing a passcode requires verification")
        self._mode = mode
        self._verify = verify
        self._on_submit = on_submit
        self._action_text = action_text
        self._step = "new" if mode == "set" else "current"
        self._first_passcode = ""
        self.passcode: str | None = None
        self.recovery_requested = False

        title_text = {"set": "Lock Setup", "unlock": "Unlock Setup", "change": "Change Passcode"}
        self.setWindowTitle(title_text[mode])
        self.setObjectName("setup_passcode_dialog")
        self.setModal(True)
        self.setMinimumSize(430, 410)
        self.resize(460, 430)

        title = QLabel(self.windowTitle(), self)
        mark_text_role(title, "dialogTitle")
        project = PathValueLabel(project_name, self, single_line=True)
        project.setProperty("pathValue", "false")
        mark_text_role(project, "metadata")
        self.prompt = QLabel(self)
        mark_text_role(self.prompt, "sectionTitle")
        self.prompt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.entry = _PasscodeEntry(self)

        self.error = QLabel(self)
        self.error.setWordWrap(True)
        self.error.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark_error_text(self.error)

        keys = QGridLayout()
        keys.setSpacing(8)
        self.key_buttons: dict[str, _KeyButton] = {}
        for index, digit in enumerate(_KEYS):
            key = _KeyButton(digit, self)
            key.setObjectName(f"setup_passcode_key_{digit}")
            self.key_buttons[digit] = key
            row, column = (3, 1) if digit == "0" else divmod(index, 3)
            keys.addWidget(key, row, column)
            key.clicked.connect(lambda _checked=False, digit=digit: self.entry.insert_digit(digit))
        backspace = _KeyButton("", self)
        backspace.setObjectName("setup_passcode_key_backspace")
        backspace.setAccessibleName("Backspace")
        backspace.setToolTip("Delete last digit")
        backspace.clicked.connect(self._backspace)
        self.key_buttons["backspace"] = backspace
        keys.addWidget(backspace, 3, 2)

        self.recovery_button = QPushButton("Use Recovery Code", self)
        self.recovery_button.setAutoDefault(False)
        mark_secondary_action(self.recovery_button)
        self.recovery_button.setVisible(allow_recovery and mode == "unlock")
        self.recovery_button.clicked.connect(self._request_recovery)
        self.back_button = QPushButton("Back", self)
        self.back_button.setAutoDefault(False)
        mark_secondary_action(self.back_button)
        self.back_button.clicked.connect(self._back_to_new)
        cancel = QPushButton("Cancel", self)
        cancel.setAutoDefault(False)
        mark_secondary_action(cancel)
        cancel.clicked.connect(self.reject)
        self.submit_button = QPushButton(self)
        mark_primary_action(self.submit_button)
        self.submit_button.setDefault(True)
        self.submit_button.clicked.connect(self._submit)

        buttons = QHBoxLayout()
        buttons.addWidget(self.back_button)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.submit_button)

        content = QVBoxLayout(self)
        content.setContentsMargins(24, 18, 24, 18)
        content.setSpacing(8)
        content.addWidget(title)
        content.addWidget(project)
        content.addSpacing(6)
        content.addWidget(self.prompt)
        content.addWidget(self.entry, alignment=Qt.AlignmentFlag.AlignHCenter)
        content.addWidget(self.error)
        content.addLayout(keys)
        content.setAlignment(keys, Qt.AlignmentFlag.AlignHCenter)
        content.addWidget(self.recovery_button, alignment=Qt.AlignmentFlag.AlignHCenter)
        content.addStretch(1)
        content.addLayout(buttons)

        self.entry.textChanged.connect(self._entry_changed)
        self.entry.key_entered.connect(self._flash_key)
        self.setTabOrder(self.entry, self.submit_button)
        self.setTabOrder(self.submit_button, cancel)
        self._show_step()
        apply_dialog_theme(self)
        self.entry.setFocus()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if _is_digit_key(event):
            self.entry.keyPressEvent(event)
            self.entry.setFocus()
        elif event.key() == Qt.Key.Key_Backspace and not event.modifiers():
            self.entry.keyPressEvent(event)
            self.entry.setFocus()
        else:
            super().keyPressEvent(event)

    def _show_step(self) -> None:
        if self._step == "confirm":
            prompt = "Confirm passcode"
            action = self._action_text if self._mode == "set" else "Change Passcode"
        elif self._step == "new":
            prompt, action = "Create a 6-digit passcode", "Continue"
        elif self._mode == "change":
            prompt, action = "Enter current passcode", "Continue"
        else:
            prompt, action = "Enter 6-digit passcode", "Unlock"
        self.prompt.setText(prompt)
        self.submit_button.setText(action)
        self.back_button.setVisible(self._step == "confirm")
        self.entry.clear()
        self._entry_changed()
        self.entry.setFocus()

    def _entry_changed(self) -> None:
        self.error.clear()
        self.error.hide()
        self.submit_button.setEnabled(len(self.entry.text()) == _DIGIT_COUNT)

    def _flash_key(self, key: str) -> None:
        self.key_buttons[key].flash()

    def _backspace(self) -> None:
        previous = self.entry.text()
        self.entry.backspace()
        if self.entry.text() != previous:
            self._flash_key("backspace")

    def _back_to_new(self) -> None:
        self._first_passcode = ""
        self._step = "new"
        self._show_step()

    def _show_error(self, message: str) -> None:
        self.entry.clear()
        self.error.setText(message)
        self.error.show()
        self.entry.setFocus()

    def _submit(self) -> None:
        passcode = self.entry.text()
        if len(passcode) != _DIGIT_COUNT:
            return
        if self._step == "new":
            self._first_passcode = passcode
            self._step = "confirm"
            self._show_step()
            return
        if self._step == "confirm" and passcode != self._first_passcode:
            self._show_error("Passcodes don’t match. Try again.")
            return
        if self._step == "current" and self._verify is not None:
            error = self._verify(passcode)
            if error:
                self._show_error(error)
                return
            if self._mode == "change":
                self._step = "new"
                self._show_step()
                return
        if self._on_submit is not None:
            error = self._on_submit(passcode)
            if error:
                self._show_error(error)
                return
        else:
            self.passcode = passcode
        self.accept()

    def _request_recovery(self) -> None:
        self.recovery_requested = True
        self.reject()

    def done(self, result: int) -> None:
        self._first_passcode = ""
        self.entry.clear()
        super().done(result)
