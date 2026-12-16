"""Capture, verify and retain one local controller mapping for participant answers."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.gui.components import (
    DialogHeader,
    apply_dialog_theme,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.design_system import resolve_studio_theme
from fpvs_studio.gui.detection_motion import PreviewValue
from fpvs_studio.runtime.gamepad import (
    ButtonPress,
    ContinueMapping,
    ControllerError,
    Gamepad,
    GamepadMapping,
    connected_gamepads,
    save_continue,
    save_mapping,
)


class _BindingLabel(QLabel):
    """Half a track for assignment, a full track for verification."""

    def __init__(self, answer: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.answer = answer
        self.progress = PreviewValue(self)
        mark_text_role(self, "sectionTitle")
        self.setContentsMargins(0, 0, 0, 10)

    def show_button(self, button: int | None = None, *, verified: bool = False) -> None:
        value = f"Button {button}" if button else "—"
        self.setText(f"{self.answer}   {value}")
        status = "verified" if verified else ("assigned" if button else "unassigned")
        self.setAccessibleName(f"{self.answer}, {value}, {status}")
        self.progress.move_to(1.0 if verified else 0.5 if button else 0, animate=bool(button))

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        theme = resolve_studio_theme(self.window().palette())
        painter = QPainter(self)
        track = QRectF(0, self.height() - 3, self.width(), 3)
        painter.fillRect(track, QColor(theme.border))
        track.setWidth(self.width() * self.progress.value)
        painter.fillRect(track, QColor(theme.primary))
        painter.end()


class GamepadDialog(QDialog):
    def __init__(self, parent: QWidget, *, navigation: bool = False) -> None:
        self.navigation = navigation
        super().__init__(parent)
        self.setPalette(parent.palette())
        self.setWindowTitle("Continue button" if navigation else "Gamepad setup")
        self.setMinimumWidth(460)
        self.devices: list[Gamepad] = []
        self.presses: list[int] = []
        self.edge = ButtonPress()
        self.timer = QTimer(self)
        self.timer.setInterval(12)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._poll)
        self.finished.connect(lambda _: self.timer.stop())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)
        layout.addWidget(DialogHeader(
            self.windowTitle(), "Button assignments are saved on this computer.", parent=self,
        ))
        devices = QHBoxLayout()
        self.picker = QComboBox(self)
        self.picker.setAccessibleName("Gamepad")
        self.picker.setPlaceholderText("No gamepad detected")
        self.picker.currentIndexChanged.connect(self._reset)
        devices.addWidget(self.picker, 1)
        retry = QPushButton("Refresh", self)
        retry.clicked.connect(self._refresh)
        mark_secondary_action(retry)
        devices.addWidget(retry)
        layout.addLayout(devices)
        bindings = QHBoxLayout()
        bindings.setSpacing(16)
        self.yes = _BindingLabel("Continue" if navigation else "Yes", self)
        self.no = _BindingLabel("No", self)
        bindings.addWidget(self.yes, 1)
        if navigation:
            self.no.hide()
        else:
            bindings.addWidget(self.no, 1)
        layout.addLayout(bindings)
        self.prompt = QLabel(self)
        self.prompt.setMinimumHeight(44)
        self.prompt.setWordWrap(True)
        mark_text_role(self.prompt, "body")
        layout.addWidget(self.prompt)
        actions = QHBoxLayout()
        self.reset = QPushButton("Start over", self)
        mark_secondary_action(self.reset)
        self.reset.clicked.connect(self._reset)
        actions.addWidget(self.reset)
        if navigation:
            clear = QPushButton("Keyboard only", self)
            mark_secondary_action(clear)
            clear.clicked.connect(self._clear_navigation)
            actions.addWidget(clear)
        actions.addStretch()
        cancel = QPushButton("Cancel", self)
        mark_secondary_action(cancel)
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.save = QPushButton("Save" if navigation else "Save buttons", self)
        mark_primary_action(self.save)
        self.save.clicked.connect(self._save)
        actions.addWidget(self.save)
        layout.addLayout(actions)
        apply_dialog_theme(self)
        self._refresh()

    def _refresh(self) -> None:
        self.timer.stop()
        self.picker.clear()
        self.devices = []
        try:
            self.devices = connected_gamepads()
        except (OSError, ControllerError) as exc:
            self._reset()
            self.prompt.setText(str(exc))
            return
        for device in self.devices:
            self.picker.addItem(f"{device.name} · Device {device.slot + 1}")
        if self.devices:
            self.picker.setCurrentIndex(0)
        self._reset()

    def _reset(self) -> None:
        self.save.setEnabled(False)
        self.presses.clear()
        self.edge = ButtonPress()
        self.yes.show_button()
        self.no.show_button()
        available = self.picker.currentIndex() >= 0
        self.picker.setEnabled(available)
        self.reset.setEnabled(available)
        if not available:
            self.prompt.setText("Connect a gamepad, then select Refresh.")
            self.timer.stop()
            return
        self.prompt.setText(
            "Release all buttons, then press the button for Continue." if self.navigation
            else "Release all buttons, then press the button for Yes."
        )
        self.timer.start()

    def _poll(self) -> None:
        if not self.isActiveWindow() or self.picker.currentIndex() < 0:
            self.edge = ButtonPress()
            return
        device = self.devices[self.picker.currentIndex()]
        try:
            button = self.edge.poll(device.read())
        except (OSError, ControllerError) as exc:
            self.timer.stop()
            self.save.setEnabled(False)
            self.prompt.setText(str(exc))
            return
        if not button or button > device.buttons or len(self.presses) >= 4:
            return
        index = len(self.presses)
        if self.navigation:
            if index == 0:
                self.presses.append(button)
                self.yes.show_button(button)
                self.prompt.setText("Release, then press Continue again to verify.")
            elif button == self.presses[0]:
                self.yes.show_button(button, verified=True)
                self.save.setEnabled(True)
                self.prompt.setText("Continue verified. Keyboard controls stay available.")
            else:
                self.save.setEnabled(False)
                self.prompt.setText("Button does not match. Try Continue again.")
            return
        if index == 1 and button == self.presses[0]:
            self.prompt.setText("Choose a different button for No.")
            return
        if index >= 2 and button != self.presses[index - 2]:
            expected = "Yes" if index == 2 else "No"
            self.prompt.setText(f"Button {button} does not match. Try {expected} again.")
            return
        self.presses.append(button)
        label = self.yes if index % 2 == 0 else self.no
        label.show_button(button, verified=index >= 2)
        self.prompt.setText((
            "Release, then press the button for No.",
            "Check the mapping. Press Yes again.",
            "Now press No again.",
            "Both buttons verified.",
        )[index])
        self.save.setEnabled(index == 3)

    def _clear_navigation(self) -> None:
        try:
            save_continue(None)
        except (OSError, ControllerError) as exc:
            self.prompt.setText(str(exc))
            return
        self.accept()

    def _save(self) -> None:
        device = self.devices[self.picker.currentIndex()]
        try:
            device.read()
            if self.navigation:
                save_continue(ContinueMapping(
                    slot=device.slot, device=device.identity, button=self.presses[0],
                ))
                self.accept()
                return
            save_mapping(GamepadMapping(
                slot=device.slot, device=device.identity, yes=self.presses[0], no=self.presses[1],
            ))
        except (OSError, ControllerError, ValueError) as exc:
            self.prompt.setText(str(exc))
            return
        self.accept()
