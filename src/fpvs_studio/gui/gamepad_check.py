"""Fresh response-button verification on the GUI thread, before recording."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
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
from fpvs_studio.gui.gamepad_dialog import GamepadDialog
from fpvs_studio.gui.gamepad_map import ControllerMap
from fpvs_studio.runtime.gamepad import (
    ButtonPress,
    ControllerError,
    Gamepad,
    GamepadMapping,
    GamepadVisit,
    matching_device,
    navigation_binding,
    open_gamepad,
)


class GamepadCheckDialog(QDialog):
    """Mapping is read-only here. Reassignment always starts a fresh check."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setPalette(parent.palette())
        self.setWindowTitle("Check gamepad")
        self.setMinimumWidth(460)
        self.timer = QTimer(self)
        self.timer.setInterval(12)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._poll)
        self.finished.connect(lambda _: self.timer.stop())
        self.device: Gamepad | None = None
        self.binding: GamepadMapping | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)
        layout.addWidget(DialogHeader(
            "Check gamepad", "Explicit detection requires both buttons for this visit.",
            parent=self,
        ))
        self.diagram = ControllerMap(self)
        layout.addWidget(self.diagram)
        self.buttons = QLabel(self)
        self.buttons.setWordWrap(True)
        mark_text_role(self.buttons, "sectionTitle")
        layout.addWidget(self.buttons)
        self.prompt = QLabel(self)
        self.prompt.setMinimumHeight(68)
        self.prompt.setTextFormat(Qt.TextFormat.PlainText)
        self.prompt.setWordWrap(True)
        mark_text_role(self.prompt, "body")
        layout.addWidget(self.prompt)
        actions = QHBoxLayout()
        self.setup = QPushButton("Assign buttons…", self)
        self.setup.clicked.connect(self._setup)
        self.refresh = QPushButton("Refresh", self)
        self.refresh.clicked.connect(self._refresh)
        cancel = QPushButton("Cancel", self)
        cancel.clicked.connect(self.reject)
        self.proceed = QPushButton("Continue", self)
        self.proceed.clicked.connect(self.accept)
        for action in (self.setup, self.refresh, cancel, self.proceed):
            if action is cancel:
                actions.addStretch()
            action.setAutoDefault(False)
            if action is self.proceed:
                mark_primary_action(action)
            else:
                mark_secondary_action(action)
            actions.addWidget(action)
        layout.addLayout(actions)
        apply_dialog_theme(self)
        self._refresh()

    def _setup(self) -> None:
        self.timer.stop()
        editor = GamepadDialog(self, preferred=self.device)
        try:
            editor.exec()
        finally:
            editor.deleteLater()
            self._refresh()

    def _block(self, error: Exception) -> None:
        self.timer.stop()
        self.proceed.setEnabled(False)
        self.device = self.binding = None
        self.diagram.attach(None)
        self.buttons.setText("Gamepad check required")
        if isinstance(error, ControllerError):
            self.prompt.setText(str(error))
        else:
            self.prompt.setText("Cannot read the controller. Check Windows and select Refresh.")

    def _refresh(self) -> None:
        self.proceed.setEnabled(False)
        try:
            self.device, self.binding = open_gamepad()
        except (OSError, ControllerError) as error:
            self._block(error)
            return
        self.edge = ButtonPress()
        self.step = 0
        self.diagram.attach(self.device)
        self.diagram.bind(
            {**self.diagram.assignments, "Yes": self.binding.yes, "No": self.binding.no},
            self.binding.yes,
        )
        self.buttons.setText(f"Device {self.device.slot + 1}    {self.diagram.legend()}")
        self.prompt.setText("Release all buttons, then press Yes.")
        self.timer.start()

    def _poll(self) -> None:
        if not self.device or not self.binding:
            return
        if not self.isActiveWindow():
            if self.step or self.diagram.face.pressed_mask:
                self.diagram.clear_press()
                self.diagram.bind(self.diagram.assignments, self.binding.yes)
            self.edge = ButtonPress()
            self.step = 0
            self.proceed.setEnabled(False)
            self.prompt.setText("Release all buttons, then press Yes.")
            return
        try:
            mask = self.device.read()
        except (OSError, ControllerError) as error:
            self._block(error)
            return
        self.diagram.sample(mask)
        button = self.edge.poll(mask)
        if self.step == 2:
            self.proceed.setEnabled(not mask)
            self.prompt.setText(
                "Release all buttons." if mask else "Yes and No verified for this visit."
            )
            return
        expected = ("Yes", "No")[self.step]
        if mask.bit_count() > 1:
            self.prompt.setText(f"Release all buttons, then press only {expected}.")
        elif button is not None:
            if button != (self.binding.yes, self.binding.no)[self.step]:
                self.prompt.setText(
                    f"That button does not match. Release all buttons and try {expected} again."
                )
                return
            self.step += 1
            self.diagram.bind(
                self.diagram.assignments, self.binding.no if self.step == 1 else None,
            )
            self.prompt.setText("Release, then press No." if self.step == 1 else "Release No.")

    def accept(self) -> None:
        if not self.proceed.isEnabled() or not self.binding:
            return
        try:
            device, binding = open_gamepad()
            if binding != self.binding or device.read():
                self._refresh()
                return
        except (OSError, ControllerError) as error:
            self._block(error)
            return
        super().accept()


def _use_keyboard(parent: QWidget, reason: str) -> bool:
    warning = QMessageBox(parent)
    warning.setWindowTitle("Continue controller unavailable")
    warning.setIcon(QMessageBox.Icon.Warning)
    warning.setText(reason)
    warning.setInformativeText(
        "Use the keyboard for Continue throughout this visit, or cancel to fix the mapping "
        "in Settings > Gamepad & Input. Detection answers keep their own controls."
    )
    keyboard = warning.addButton("Use keyboard", QMessageBox.ButtonRole.AcceptRole)
    warning.addButton(QMessageBox.StandardButton.Cancel)
    warning.setDefaultButton(QMessageBox.StandardButton.Cancel)
    warning.exec()
    return warning.clickedButton() is keyboard


def check_gamepads(parent: QWidget, required: bool) -> GamepadVisit | None:
    if sys.platform != "win32":
        return GamepadVisit()
    visit = GamepadVisit()
    if required:
        dialog = GamepadCheckDialog(parent)
        try:
            if not dialog.exec() or not dialog.binding:
                return None
            visit.answers = dialog.binding
        finally:
            dialog.deleteLater()
    try:
        mapping = navigation_binding()
        if mapping:
            matching_device(mapping).read()
            visit.navigation = mapping
    except (ControllerError, OSError) as error:
        reason = str(error) if isinstance(error, ControllerError) else "Cannot read Continue."
        if not _use_keyboard(parent, reason):
            return None
    return visit
