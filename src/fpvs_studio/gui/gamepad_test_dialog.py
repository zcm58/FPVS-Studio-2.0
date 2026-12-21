"""Optional operator exercise. No writes, session verification or simulated input."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from fpvs_studio.gui.components import (
    apply_dialog_theme,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.gamepad_map import ButtonProgress, ControllerMap
from fpvs_studio.runtime.gamepad import (
    ButtonPress,
    ControllerError,
    Gamepad,
    button_name,
    connected_gamepads,
    is_xinput,
    xinput_gamepads,
)


class ControllerTestDialog(QDialog):
    """Check the selected pad, including an optional observed loss and return."""

    def __init__(self, parent: QWidget, device: Gamepad) -> None:
        super().__init__(parent)
        self.device = device
        self.setPalette(parent.palette())
        self.setWindowTitle("Test controller")
        self.setMinimumWidth(460)
        self.timer = QTimer(self)
        self.timer.setInterval(12)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._poll)
        self.finished.connect(lambda _: self.timer.stop())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        self.stage = ButtonProgress(self)
        layout.addWidget(self.stage)
        self.prompt = QLabel(self)
        self.prompt.setTextFormat(Qt.TextFormat.PlainText)
        self.prompt.setWordWrap(True)
        self.prompt.setMinimumHeight(55)
        mark_text_role(self.prompt, "body")
        layout.addWidget(self.prompt)
        self.diagram = ControllerMap(self)
        layout.addWidget(self.diagram)
        self.legend = QLabel(self)
        self.legend.setWordWrap(True)
        mark_text_role(self.legend, "subsectionTitle")
        layout.addWidget(self.legend)
        layout.addSpacing(6)
        controls = QHBoxLayout()
        self.restart = QPushButton("Start over", self)
        self.restart.clicked.connect(self._start)
        self.reconnect = QPushButton("Test reconnect", self)
        self.reconnect.clicked.connect(self._disconnect)
        close = QPushButton("Close", self)
        close.clicked.connect(self.reject)
        for button in (self.restart, self.reconnect, close):
            if button is self.reconnect:
                controls.addStretch()
            if button is close:
                mark_primary_action(button)
            else:
                mark_secondary_action(button)
            button.setAutoDefault(False)
            controls.addWidget(button)
        layout.addLayout(controls)
        apply_dialog_theme(self)
        self.checked: list[int] = []
        self.pending: int | None = None
        self.expected: int | None = None
        self._start()
        self.resize(540, self.sizeHint().height())

    def _start(self) -> None:
        self.phase = "buttons"
        self.checked.clear()
        self.pending = None
        self.edge = ButtonPress()
        self.reconnect.setEnabled(False)
        self.diagram.attach(self.device, detection=False)
        self.targets = list(self.diagram.assignments.items())
        legend = self.diagram.device_legend()
        self.legend.setToolTip(legend)
        if len(self.targets) > 6:
            legend = f"{len(self.targets)} assigned buttons"
        self.legend.setText(legend)
        self.total = min(max(3, len(self.targets)), self.device.buttons)
        try:
            if not self._present():
                self._lost()
                return
        except (ControllerError, OSError):
            self._lost()
            return
        self._next()
        self.timer.start(12)

    def _next(self) -> None:
        if self.phase == "confirm":
            self.stage.set_step("Controller reconnected", 2, 3)
            self.expected = self.checked[0]
            request = self._name(self.expected)
        else:
            index = len(self.checked)
            self.stage.set_step(f"Button {index + 1} of {self.total}", index, self.total)
            if index < len(self.targets):
                role, self.expected = self.targets[index]
                request = f"{role} ({self._name(self.expected)})"
            else:
                self.expected = None
                request = "a different button" if index else "any button"
        self.diagram.bind(self.diagram.assignments, self.expected)
        if self.phase == "buttons" and self.checked:
            self.prompt.setText(f"Press {request}.")
        else:
            self.prompt.setText(f"Release all buttons, then press {request}.")

    def _name(self, number: int) -> str:
        return button_name(self.device.identity, number)

    def _disconnect(self) -> None:
        if self.phase != "tested":
            return
        self.diagram.clear_press()
        self.phase = "disconnect"
        self.missing = 0
        self.reconnect.setEnabled(False)
        self.stage.set_step("Test reconnect", 0, 3)
        self.prompt.setText("Unplug the controller or turn it off. Wait for the next prompt.")
        self.timer.start(300)

    def _present(self) -> bool:
        devices = (xinput_gamepads() if is_xinput(self.device.identity)
                   else connected_gamepads(check_slot=self.device.slot))
        return self.device in devices

    def _lost(self) -> None:
        self.timer.stop()
        self.phase = "lost"
        self.reconnect.setEnabled(False)
        self.diagram.clear_press()
        self.stage.set_step("Controller unavailable", 0, 0)
        self.prompt.setText(
            "Reconnect and select Start over. If the device number changed, "
            "close this test, refresh and check the assignments."
        )

    def _connection(self) -> None:
        # Require two absent scans. An API error is not evidence of a disconnect.
        try:
            present = self._present()
        except (ControllerError, OSError):
            self._lost()
            return
        if self.phase == "disconnect":
            self.missing = 0 if present else self.missing + 1
            if self.missing == 2:
                self.phase = "reconnect"
                self.diagram.clear_press()
                self.stage.set_step("Controller disconnected", 1, 3)
                self.prompt.setText("Reconnect the same controller using the same port and mode.")
        elif present:
            self.phase = "confirm"
            self.edge = ButtonPress()
            self._next()
            self.timer.start(12)
        else:
            self.prompt.setText(
                "Waiting for the original controller. If its device number changed, "
                "close this test, refresh and check the assignments."
            )

    def _poll(self) -> None:
        if not self.isActiveWindow():
            if self.pending is not None or self.diagram.face.pressed_mask:
                self.pending = None
                self.diagram.clear_press()
                if self.phase in ("buttons", "confirm"):
                    self._next()
            self.edge = ButtonPress()
            self.missing = 0
            return
        if self.phase == "lost":
            return
        if self.phase in ("disconnect", "reconnect"):
            self._connection()
            return
        try:
            mask = self.device.read()
        except (ControllerError, OSError):
            self._lost()
            return
        self.diagram.sample(mask)
        if self.phase not in ("buttons", "confirm"):
            return
        button = self.edge.poll(mask)
        if self.pending is not None:
            if not mask:
                self._released(self.pending)
                self.pending = None
            elif mask != 1 << (self.pending - 1):
                self.pending = None
                self._next()
            return
        if mask.bit_count() > 1:
            self.prompt.setText("Release all buttons and try one at a time.")
        elif button is not None:
            if button > self.device.buttons:
                self.prompt.setText("This button is outside the range reported by Windows.")
            elif self.expected is not None and button != self.expected:
                self.prompt.setText(
                    f"Detected {self._name(button)}. Release and try {self._name(self.expected)}."
                )
            elif self.phase == "buttons" and button in self.checked:
                self.prompt.setText("That button already passed. Try a different one.")
            else:
                self.pending = button
                self.prompt.setText(f"Release {self._name(button)}.")

    def _released(self, button: int) -> None:
        if self.phase == "confirm":
            self.phase = "complete"
            self.stage.set_step("Reconnect check passed", 3, 3)
            self.prompt.setText(f"Device {self.device.slot + 1} responded to {self._name(button)}.")
        else:
            self.checked.append(button)
            if len(self.checked) < self.total:
                self._next()
                return
            self.phase = "tested"
            self.reconnect.setEnabled(True)
            noun = "button" if self.total == 1 else "buttons"
            self.stage.set_step(f"{self.total} {noun} passed", self.total, self.total)
            self.prompt.setText("The reconnect test is optional. Your assignments are unchanged.")
        self.diagram.bind(self.diagram.assignments)
