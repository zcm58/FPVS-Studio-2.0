"""Capture, verify and retain one local controller mapping for participant answers."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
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
from fpvs_studio.gui.gamepad_map import ControllerMap
from fpvs_studio.runtime.gamepad import (
    ButtonPress,
    ContinueMapping,
    ControllerError,
    Gamepad,
    GamepadMapping,
    button_name,
    connected_gamepads,
    is_xinput,
    load_continue,
    optional_mapping,
    save_continue,
    save_mapping,
    xinput_gamepads,
)

_EMPTY = "Connect a controller and select Refresh, or try the other input source."
_MODE_HELP = (
    "Logitech F310/F710 — use X for XInput or D for Windows joystick. "
    "After switching, reconnect and reassign the buttons."
)


def _saved_device() -> ContinueMapping | GamepadMapping | None:
    try:
        return load_continue() or optional_mapping()
    except (OSError, ControllerError):
        return None


class ControllerPicker(QWidget):
    """Show one Windows interface at a time, keeping the saved source on refresh."""

    changed = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.source = QComboBox(self)
        self.source.addItems(["XInput", "Windows joystick"])
        self.source.setAccessibleName("Controller input source")
        self.source.currentIndexChanged.connect(lambda: self.refresh())
        layout.addWidget(self.source)
        self.combo = QComboBox(self)
        self.combo.setAccessibleName("Gamepad")
        self.combo.setPlaceholderText("No controller")
        self.combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.combo.currentIndexChanged.connect(self._selected)
        layout.addWidget(self.combo, 1)
        self.retry = QPushButton("Refresh", self)
        self.retry.clicked.connect(lambda: self.refresh())
        mark_secondary_action(self.retry)
        layout.addWidget(self.retry)
        self.error = ""
        self.devices: list[Gamepad] = []

    @property
    def selected(self) -> Gamepad | None:
        index = self.combo.currentIndex()
        return self.devices[index] if 0 <= index < len(self.devices) else None

    def _selected(self) -> None:
        self.combo.setToolTip(self.combo.currentText())
        self.changed.emit()

    def refresh(self, *, initial: bool = False, preferred: Gamepad | None = None) -> None:
        saved = _saved_device() if initial and not preferred else None
        last = preferred or (None if initial else self.selected)
        identity = last.identity if last else saved.device if saved else None
        slot = last.slot if last else saved.slot if saved else None
        self.devices = []
        self.error = ""
        with QSignalBlocker(self.source), QSignalBlocker(self.combo):
            self.combo.clear()
            if initial and identity:
                self.source.setCurrentIndex(0 if is_xinput(identity) else 1)
            try:
                if self.source.currentIndex() == 0:
                    self.devices = xinput_gamepads()
                    if initial and not identity and not self.devices:
                        self.source.setCurrentIndex(1)
                if self.source.currentIndex() == 1:
                    self.devices = connected_gamepads()
            except (OSError, ControllerError):
                self.error = "Windows could not check controllers. Select Refresh or change source."
            selected = 0
            for index, device in enumerate(self.devices):
                self.combo.addItem(f"Device {device.slot + 1} · {device.name}")
                if (device.slot, device.identity) == (slot, identity):
                    selected = index
            self.combo.setEnabled(bool(self.devices))
            self.combo.setCurrentIndex(selected if self.devices else -1)
        self._selected()


class _BindingLabel(QLabel):
    """Half a track for assignment, a full track for verification."""

    def __init__(self, answer: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.answer = answer
        self.progress = PreviewValue(self)
        mark_text_role(self, "sectionTitle")
        self.setContentsMargins(0, 0, 0, 10)

    def show_button(
        self, button: int | None = None, *, verified: bool = False, identity: str = "",
    ) -> None:
        value = button_name(identity, button) if button else "—"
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
    def __init__(
        self, parent: QWidget, *, navigation: bool = False, preferred: Gamepad | None = None,
    ) -> None:
        self.navigation = navigation
        super().__init__(parent)
        self.setPalette(parent.palette())
        self.setWindowTitle("Continue button" if navigation else "Gamepad setup")
        self.setMinimumWidth(460)
        self.presses: list[int] = []
        self.edge = ButtonPress()
        self.timer = QTimer(self)
        self.timer.setInterval(12)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._poll)
        self.finished.connect(lambda _: self.timer.stop())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        layout.addWidget(DialogHeader(
            self.windowTitle(), "Button assignments are saved on this computer.", parent=self,
        ))
        self.selector = ControllerPicker(self)
        self.picker = self.selector.combo
        self.selector.changed.connect(self._reset)
        layout.addWidget(self.selector)
        self.diagram = ControllerMap(self)
        layout.addWidget(self.diagram)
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
        self.prompt.setMinimumHeight(56)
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
        self.selector.refresh(initial=True, preferred=preferred)

    def _refresh(self) -> None:
        self.selector.refresh()

    def _reset(self) -> None:
        self.save.setEnabled(False)
        self.presses.clear()
        self.edge = ButtonPress()
        self.yes.show_button()
        self.no.show_button()
        self.diagram.attach(self.selector.selected)
        available = self.picker.currentIndex() >= 0
        self.picker.setEnabled(available)
        self.reset.setEnabled(available)
        if not available:
            self.prompt.setText(f"{self.selector.error or _EMPTY} {_MODE_HELP}")
            self.timer.stop()
            return
        self.prompt.setText(
            "Release all buttons, then press the button for Continue." if self.navigation
            else "Release all buttons, then press the button for Yes."
        )
        self.timer.start()

    def _poll(self) -> None:
        if not self.isActiveWindow() or self.picker.currentIndex() < 0:
            if self.diagram.face.pressed_mask:
                self.diagram.clear_press()
            self.edge = ButtonPress()
            return
        device = self.selector.selected
        assert device is not None
        try:
            mask = device.read()
            button = self.edge.poll(mask)
        except (OSError, ControllerError):
            self.timer.stop()
            self.save.setEnabled(False)
            self.diagram.attach(None)
            self.prompt.setText("Controller disconnected. Reconnect and select Refresh.")
            return
        if button and button <= device.buttons:
            self._press(button, device)
        self.diagram.sample(mask)

    def _press(self, button: int, device: Gamepad) -> None:
        if len(self.presses) >= 4:
            return
        index = len(self.presses)
        if index < (1 if self.navigation else 2):
            for role in (("Yes", "No") if self.navigation else ("Continue",)):
                if self.diagram.assignments.get(role) == button:
                    self.prompt.setText(f"That button is assigned to {role}. Choose another.")
                    return
        if self.navigation:
            if index == 0:
                self.presses.append(button)
                self.diagram.bind({**self.diagram.assignments, "Continue": button}, button)
                self.yes.show_button(button, identity=device.identity)
                self.prompt.setText("Release, then press Continue again to verify.")
            elif button == self.presses[0]:
                self.yes.show_button(button, verified=True, identity=device.identity)
                self.diagram.bind(self.diagram.assignments)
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
            name = button_name(device.identity, button)
            self.prompt.setText(f"{name} does not match. Try {expected} again.")
            return
        self.presses.append(button)
        assignments = dict(self.diagram.assignments)
        assignments["Yes"] = self.presses[0]
        if index == 0:
            assignments.pop("No", None)
        else:
            assignments["No"] = self.presses[1]
        self.diagram.bind(assignments, self.presses[index - 1] if index in (1, 2) else None)
        label = self.yes if index % 2 == 0 else self.no
        label.show_button(button, verified=index >= 2, identity=device.identity)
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
        except (OSError, ControllerError):
            self.prompt.setText("Cannot reset Continue. Check access to local settings.")
            return
        self.accept()

    def _save(self) -> None:
        device = self.selector.selected
        if device is None or not self.save.isEnabled():
            return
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
        except OSError:
            self.prompt.setText("Cannot save these buttons. Check access to local settings.")
            return
        except (ControllerError, ValueError) as exc:
            self.prompt.setText(str(exc))
            return
        self.accept()
