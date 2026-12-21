"""Capture, verify and retain one local controller mapping for participant answers."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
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
from fpvs_studio.gui.gamepad_map import ButtonProgress, ControllerMap
from fpvs_studio.runtime.gamepad import (
    ButtonPress,
    ContinueMapping,
    ControllerError,
    Gamepad,
    GamepadMapping,
    ResponseBindings,
    button_name,
    connected_gamepads,
    is_xinput,
    load_continue,
    load_responses,
    optional_mapping,
    save_continue,
    save_mapping,
    set_response_button,
    xinput_gamepads,
)

_EMPTY = "Connect a controller and select Refresh, or switch input sources."


def _saved_device(
    detection: bool,
) -> ContinueMapping | GamepadMapping | ResponseBindings | None:
    try:
        if detection and (pair := optional_mapping()):
            return pair
        return load_responses() or load_continue() or optional_mapping()
    except (OSError, ControllerError):
        return None


class ControllerPicker(QWidget):
    """Show one Windows interface at a time, keeping the saved source on refresh."""

    changed = Signal()

    def __init__(self, parent: QWidget, *, detection: bool = False) -> None:
        super().__init__(parent)
        self.detection = detection
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.source = QComboBox(self)
        self.source.addItems(["XInput", "Windows joystick"])
        self.source.setAccessibleName("Controller input source")
        self.source.setToolTip(
            "Match the switch on your Logitech F310 or F710.\n"
            "X uses XInput. D uses Windows joystick.\n"
            "After switching, reconnect and reassign the buttons."
        )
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
        saved = _saved_device(self.detection) if initial and not preferred else None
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
                label = f"Device {device.slot + 1}"
                if device.name and device.name != self.source.currentText():
                    label += f" · {device.name}"
                self.combo.addItem(label)
                if (device.slot, device.identity) == (slot, identity):
                    selected = index
            self.combo.setEnabled(bool(self.devices))
            self.combo.setCurrentIndex(selected if self.devices else -1)
        self._selected()


class _BindingLabel(ButtonProgress):
    """Half a track for assignment, a full track for verification."""

    def __init__(self, answer: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.answer = answer
        mark_text_role(self, "sectionTitle")

    def show_button(
        self, button: int | None = None, *, verified: bool = False, identity: str = "",
    ) -> None:
        value = button_name(identity, button) if button else "—"
        completed = 2 if verified else 1 if button else 0
        self.set_step(f"{self.answer}   {value}", completed, 2)
        status = "verified" if verified else ("assigned" if button else "unassigned")
        self.setAccessibleName(f"{self.answer}, {value}, {status}")


class GamepadDialog(QDialog):
    def __init__(
        self, parent: QWidget, *, navigation: bool = False, preferred: Gamepad | None = None,
        fixation: bool = False, task_key: str | None = None,
    ) -> None:
        self.navigation = navigation
        self.task_key = task_key
        self.single = navigation or fixation or task_key is not None
        self.cleared = False
        role = ("Continue" if navigation else "Fixation" if fixation else
                f"Key {task_key.upper()}" if task_key else "Yes")
        super().__init__(parent)
        self.setPalette(parent.palette())
        self.setWindowTitle(f"{role} button" if self.single else "Explicit Detection buttons")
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
            f"Assign {role}" if self.single else "Assign Yes and No", parent=self,
        ))
        self.selector = ControllerPicker(self, detection=not self.single)
        self.picker = self.selector.combo
        self.selector.changed.connect(self._reset)
        layout.addWidget(self.selector)
        self.diagram = ControllerMap(self)
        layout.addWidget(self.diagram)
        bindings = QHBoxLayout()
        bindings.setSpacing(16)
        self.yes = _BindingLabel(role, self)
        self.no = _BindingLabel("No", self)
        bindings.addWidget(self.yes, 1)
        if self.single:
            self.no.hide()
        else:
            bindings.addWidget(self.no, 1)
        layout.addLayout(bindings)
        self.prompt = QLabel(self)
        self.prompt.setMinimumHeight(56)
        self.prompt.setWordWrap(True)
        mark_text_role(self.prompt, "body")
        layout.addWidget(self.prompt)
        if fixation:
            timing = QLabel(
                "Reaction times include controller and Windows delays.", self,
            )
            timing.setWordWrap(True)
            timing.setToolTip(
                "Studio times the first observed press after the target appears.\n"
                "Windows does not report the physical press time."
            )
            mark_text_role(timing, "supporting")
            layout.addWidget(timing)
        actions = QHBoxLayout()
        self.reset = QPushButton("Start over", self)
        mark_secondary_action(self.reset)
        self.reset.clicked.connect(self._reset)
        actions.addWidget(self.reset)
        if not self.single:
            self.clear_answers = QPushButton("Clear buttons", self)
            mark_secondary_action(self.clear_answers)
            self.clear_answers.clicked.connect(self._clear_answers)
            actions.addWidget(self.clear_answers)
            try:
                self.clear_answers.setVisible(optional_mapping() is not None)
            except (OSError, ControllerError):
                self.clear_answers.show()
        actions.addStretch()
        cancel = QPushButton("Cancel", self)
        mark_secondary_action(cancel)
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.save = QPushButton("Save" if self.single else "Save buttons", self)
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
        self.diagram.attach(self.selector.selected, detection=not self.single)
        available = self.picker.currentIndex() >= 0
        self.picker.setEnabled(available)
        self.reset.setEnabled(available)
        if not available:
            self.prompt.setText(self.selector.error or _EMPTY)
            self.timer.stop()
            return
        self.prompt.setText(
            "Release all buttons, then press the one you want to use." if self.single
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
        if index < (1 if self.single else 2):
            for role, number in self.diagram.assignments.items():
                if number != button:
                    continue
                if (role == self.yes.answer if self.single else role in ("Yes", "No")):
                    continue
                self.prompt.setText(f"That button is assigned to {role}. Choose another.")
                return
            try:
                if self.single:
                    pair = optional_mapping()
                    if (pair and (pair.slot, pair.device) == (device.slot, device.identity)
                            and button in (pair.yes, pair.no)):
                        self.prompt.setText(
                            "Explicit Detection uses this button. Choose another or change "
                            "the assignments in Specialized Paradigms."
                        )
                        return
                else:
                    saved = load_responses()
                    if (saved and (saved.slot, saved.device) == (device.slot, device.identity)
                            and button in saved.buttons()):
                        self.prompt.setText(
                            "This button is assigned in Gamepad & Input. Choose another."
                        )
                        return
            except (ControllerError, OSError) as error:
                self.prompt.setText(str(error))
                return
        if self.single:
            role = self.yes.answer
            if index == 0:
                self.presses.append(button)
                self.diagram.bind({**self.diagram.assignments, role: button}, button)
                self.yes.show_button(button, identity=device.identity)
                self.prompt.setText("Release, then press the same button again to verify.")
            elif button == self.presses[0]:
                self.yes.show_button(button, verified=True, identity=device.identity)
                self.diagram.bind(self.diagram.assignments)
                self.save.setEnabled(True)
                self.prompt.setText(f"{role} verified.")
            else:
                self.save.setEnabled(False)
                self.prompt.setText("Press the first button again or select Start over.")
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
            "Release, then choose a different button for No.",
            "Press Yes again to verify.",
            "Press No again to verify.",
            "Both buttons verified.",
        )[index])
        self.save.setEnabled(index == 3)

    def _clear_answers(self) -> None:
        if QMessageBox.question(
            self, "Clear detection buttons?",
            "Other detection studies on this PC will also need new buttons.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            save_mapping(None)
        except (OSError, ControllerError):
            self.prompt.setText("Could not clear the buttons. Check access to local settings.")
            return
        self.cleared = True
        self.accept()

    def _save(self) -> None:
        device = self.selector.selected
        if device is None or not self.save.isEnabled():
            return
        try:
            device.read()
            if self.single and not self.navigation:
                set_response_button(task_key=self.task_key, device=device, button=self.presses[0])
                self.accept()
                return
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
