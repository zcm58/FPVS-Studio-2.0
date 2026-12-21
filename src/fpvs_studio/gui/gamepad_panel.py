"""Windows-only local controller settings and button monitor."""

from __future__ import annotations

import ctypes
from pathlib import Path

from PySide6.QtCore import QProcess, Qt, QTimer
from PySide6.QtGui import QHideEvent, QPalette, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.gui.components import (
    TextRole,
    mark_compact_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.gamepad_dialog import (
    _EMPTY,
    ControllerPicker,
    GamepadDialog,
)
from fpvs_studio.gui.gamepad_test_dialog import ControllerTestDialog
from fpvs_studio.runtime.gamepad import (
    ContinueMapping,
    ControllerError,
    ResponseBindings,
    button_name,
    is_xinput,
    load_continue,
    load_responses,
    optional_mapping,
    save_continue,
    save_responses,
    set_response_button,
    valid_task_key,
)


def _open_windows_controllers() -> None:
    """Use only Windows system files, independent of PATH and the project folder."""
    directory = ctypes.create_unicode_buffer(32768)
    system = ctypes.WinDLL("kernel32", winmode=0x00000800)
    length = system.GetSystemDirectoryW(directory, len(directory))
    if not 0 < length < len(directory):
        raise OSError("Cannot locate the Windows system folder.")
    root = Path(directory.value)
    started, _pid = QProcess.startDetached(str(root / "control.exe"), [str(root / "joy.cpl")])
    if not started:
        raise OSError("Cannot open Windows Game Controllers.")


def _label(parent: QWidget, text: str = "", role: TextRole = "supporting") -> QLabel:
    label = QLabel(text, parent)
    mark_text_role(label, role)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _action(parent: QWidget, text: str, name: str = "") -> QPushButton:
    action = QPushButton(text, parent)
    action.setAutoDefault(False)
    action.setAccessibleName(name or text)
    mark_secondary_action(action)
    mark_compact_action(action)
    return action


class GamepadPanel(QWidget):
    """Manage workstation actions, independent of any one project or detection task."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.timer = QTimer(self)
        self.timer.setInterval(20)
        self.timer.timeout.connect(self._poll)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.selector = ControllerPicker(self)
        self.selector.changed.connect(self._update)
        self.test_controller = _action(self, "Test controller…")
        self.test_controller.clicked.connect(self._test_controller)
        self.diagnostics = _action(self, "Windows Game Controllers…")
        self.diagnostics.clicked.connect(self._diagnose)
        layout.addWidget(_label(self, "Controller", "sectionTitle"))
        layout.addWidget(self.selector)
        self.status = _label(self, role="body")
        layout.addWidget(self.status)
        tools = QHBoxLayout()
        tools.addWidget(self.test_controller)
        tools.addWidget(self.diagnostics)
        tools.addStretch()
        layout.addLayout(tools)
        layout.addSpacing(4)
        layout.addWidget(_label(self, "Button assignments", "sectionTitle"))
        self.grid = QGridLayout()
        self.grid.setColumnStretch(4, 1)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(6)
        layout.addLayout(self.grid)
        self.roles: list[str] = []
        self.values: list[QLabel] = []
        self.change: list[QPushButton] = []
        self.clear: list[QPushButton] = []
        self._keys: list[str] = []
        self._reserved: set[int] = set()
        self._broken = False
        self._buttons: dict[int, int] = {}
        self._last_mask: int | None = None
        self._last_press = ""
        self._row("Continue")
        self._row("Fixation response")
        self.task_label = _label(self, "Task key", "body")
        self.task_label.setWordWrap(False)
        self.key = QComboBox(self)
        self.key.setAccessibleName("Keyboard response used by the task")
        self.key.setEditable(True)
        # Qt accepts None to turn off inline completion (D must not become Down).
        self.key.setCompleter(None)  # type: ignore[arg-type]
        self.key.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.key.addItems([
            "left", "right", "up", "down", "space", "return",
            *"abcdefghijklmnopqrstuvwxyz", *"0123456789",
        ])
        self.key.setCurrentIndex(-1)
        field = self.key.lineEdit()
        assert field is not None
        field.setPlaceholderText("Choose or type a key")
        field.setMaxLength(24)
        self.key.setMinimumWidth(180)
        self.key.setMaxVisibleItems(12)
        self.add = _action(self, "Assign button…", "Assign a controller button to this key")
        self.add.clicked.connect(self._add)
        self.key.currentTextChanged.connect(self._key_changed)
        self.task_label.setBuddy(self.key)
        self._place_key_row()
        task_help = "The button works only on screens that accept this response key."
        for control in (self.task_label, self.key, self.add):
            control.setToolTip(task_help)
        self.feedback = _label(self, role="body")
        self.feedback.hide()
        layout.addWidget(self.feedback)
        layout.addStretch(1)

    def _place_key_row(self) -> None:
        row = len(self.roles)
        self.grid.addWidget(self.task_label, row, 0)
        self.grid.addWidget(self.key, row, 1)
        self.grid.addWidget(self.add, row, 2, 1, 2)

    def _row(self, role: str) -> None:
        row = len(self.roles)
        self.roles.append(role)
        label = _label(self, role, "body")
        label.setWordWrap(False)
        self.grid.addWidget(label, row, 0)
        value = _label(self, role="body")
        value.setContentsMargins(6, 4, 6, 4)
        value.setAccessibleName(role)
        value.setWordWrap(False)
        self.grid.addWidget(value, row, 1, Qt.AlignmentFlag.AlignLeft)
        self.values.append(value)
        change = _action(self, "Assign…", f"Assign {role}")
        label.setBuddy(change)
        change.clicked.connect(lambda _=False, i=row: self._edit(i))
        self.grid.addWidget(change, row, 2)
        self.change.append(change)
        clear = _action(self, "Clear", f"Clear {role}")
        clear.clicked.connect(lambda _=False, i=row: self._clear(i))
        self.grid.addWidget(clear, row, 3)
        self.clear.append(clear)
        hint = (
            "Advance instructions and breaks. Keyboard navigation stays available."
            if row == 0 else
            "Respond to fixation changes during practice and playback.\n"
            "Studio times the first press it sees. Windows and the controller add delay.\n"
            "Detailed exports include the measured gap between reads."
            if row == 1 else "Only active when this task accepts the assigned key."
        )
        # Task keys can be 24 characters. Leave room for offline device names
        # and Clear even when the page also needs a vertical scrollbar.
        if row >= 2:
            label.ensurePolished()
            label.setAccessibleName(role)
            label.setText(label.fontMetrics().elidedText(role, Qt.TextElideMode.ElideMiddle, 144))
            if label.text() != role:
                hint = f"{role}\n{hint}"
                clear.setToolTip(f"Clear {role}")
        for control in (label, value, change):
            control.setToolTip(hint)

    def _task_rows(self, keys: list[str]) -> None:
        if keys == self._keys:
            return
        while len(self.roles) > 2:
            row = len(self.roles) - 1
            for column in range(4):
                item = self.grid.itemAtPosition(row, column)
                if item and (widget := item.widget()):
                    self.grid.removeWidget(widget)
                    widget.hide()
                    widget.deleteLater()
            self.roles.pop()
            self.values.pop()
            self.change.pop()
            self.clear.pop()
        self._keys = keys
        for key in keys:
            self._row(f"Key {key.upper()}")
        self._place_key_row()
        self.order_controls()

    def order_controls(self) -> None:
        """Keep dynamic assignments between the device controls and the next task key."""
        controls: list[QWidget] = [
            self.selector.source, self.selector.combo, self.selector.retry,
            self.test_controller, self.diagnostics,
        ]
        for change, clear in zip(self.change, self.clear, strict=True):
            controls.extend((change, clear))
        controls.extend((self.key, self.add))
        for previous, current in zip(controls, controls[1:], strict=False):
            QWidget.setTabOrder(previous, current)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.selector.refresh(initial=True)

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self.timer.stop()
        super().hideEvent(event)

    def _test_controller(self) -> None:
        device = self.selector.selected
        if device is None:
            return
        self.timer.stop()
        dialog = ControllerTestDialog(self, device)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
            self.selector.refresh(preferred=device)

    def _diagnose(self) -> None:
        try:
            _open_windows_controllers()
        except OSError:
            self.feedback.show()
            self.feedback.setText("Press Windows + R and enter joy.cpl to test in Windows.")

    def _key_changed(self) -> None:
        if not self._broken and self.feedback.isVisible() and self.key.hasFocus():
            self.feedback.hide()
        self.add.setEnabled(
            bool(self.key.currentText().strip()) and self.selector.selected is not None
            and not self._broken and self.test_controller.isEnabled()
        )

    def _add(self) -> None:
        key = self.key.currentText().strip().lower()
        if not valid_task_key(key) or key in self._keys:
            self.feedback.setText(
                "Use Change beside that key to reassign it." if key in self._keys else
                "Enter one task key, such as F or left. Escape is reserved for stopping."
            )
            self.feedback.show()
            self.key.setFocus()
            return
        self._assign(task_key=key)

    def _edit(self, row: int) -> None:
        self._assign(navigation=row == 0, fixation=row == 1,
                     task_key=self._keys[row - 2] if row > 1 else None)

    def _assign(
        self, *, navigation: bool = False, fixation: bool = False, task_key: str | None = None,
    ) -> None:
        self.timer.stop()
        editor = GamepadDialog(
            self, navigation=navigation, fixation=fixation, task_key=task_key,
            preferred=self.selector.selected,
        )
        try:
            if editor.exec() and task_key:
                self.key.setCurrentIndex(-1)
                self.key.clearEditText()
        finally:
            self.selector.refresh(preferred=editor.selector.selected)
            editor.deleteLater()

    def _clear(self, row: int) -> None:
        message = (
            "Clear all unreadable response assignments on this computer?"
            if row == 1 and self._broken else
            f"Remove the {self.roles[row]} assignment on this computer?"
        )
        if QMessageBox.question(
            self, "Clear assignment", message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            if row == 0:
                save_continue(None)
            elif self._broken:
                save_responses(None)
            else:
                set_response_button(task_key=self._keys[row - 2] if row > 1 else None)
        except (OSError, ControllerError):
            self.feedback.setText("Could not clear this button. Check access to local settings.")
            self.feedback.show()
            return
        self._update()

    def _update(self) -> None:
        self.timer.stop()
        self._buttons.clear()
        self._reserved.clear()
        self._highlight(None)
        self._last_mask = None
        self._last_press = ""
        self.feedback.hide()
        bad_continue = False
        self._broken = False
        try:
            navigation = load_continue()
        except (ControllerError, OSError):
            navigation = None
            bad_continue = True
        try:
            responses = load_responses()
        except (ControllerError, OSError):
            self._broken = True
            responses = None
        self._task_rows(sorted(responses.tasks) if responses else [])
        self._display(0, navigation, navigation.button if navigation else None, bad_continue)
        self._display(1, responses, responses.fixation if responses else None, self._broken)
        if responses:
            for row, key in enumerate(self._keys, 2):
                self._display(row, responses, responses.tasks[key], False)
        if self._broken or bad_continue:
            self.feedback.setText("Clear the unreadable assignment before setting new buttons.")
            self.feedback.show()
        device = self.selector.selected
        self.test_controller.setEnabled(device is not None)
        self._key_changed()
        if device is None:
            self.status.setText(self.selector.error or _EMPTY)
        else:
            try:
                pair = optional_mapping()
                if pair and (device.slot, device.identity) == (pair.slot, pair.device):
                    self._reserved.update((pair.yes, pair.no))
            except (ControllerError, OSError):
                pass
            self.status.setText("Connected · Press a button to check its assignment.")
            if self.isVisible():
                self.timer.start()

    def _display(
        self, index: int, mapping: ContinueMapping | ResponseBindings | None, number: int | None,
        invalid: bool,
    ) -> None:
        value = self.values[index]
        self.clear[index].setEnabled(bool(number or invalid))
        title = "Change" if number else "Assign"
        self.change[index].setText(title + "…")
        self.change[index].setEnabled(self.selector.selected is not None and not invalid)
        self.change[index].setAccessibleName(f"{title} {self.roles[index]}")
        if not mapping or not number:
            value.setText("Unreadable" if invalid else "Keyboard only")
            return
        name = button_name(mapping.device, number)
        device = self.selector.selected
        if device and (device.slot, device.identity) == (mapping.slot, mapping.device):
            self._buttons[number] = index
            value.setText(name)
        else:
            source = "XInput" if is_xinput(mapping.device) else "Joystick"
            state = "other device" if device else "offline"
            value.setText(f"{name} · {source} {mapping.slot + 1} ({state})")

    def _highlight(self, index: int | None) -> None:
        for row, value in enumerate(self.values):
            active = row == index
            value.setAutoFillBackground(active)
            value.setBackgroundRole(
                QPalette.ColorRole.Highlight if active else QPalette.ColorRole.Window
            )
            value.setForegroundRole(
                QPalette.ColorRole.HighlightedText if active else QPalette.ColorRole.WindowText
            )

    def _poll(self) -> None:
        device = self.selector.selected
        if not self.window().isActiveWindow() or not device:
            if self._last_mask:
                self._highlight(None)
                self._last_mask = None
                self.status.setText("Press one button at a time to test it.")
            return
        try:
            mask = device.read()
        except (ControllerError, OSError):
            self.timer.stop()
            self._highlight(None)
            self.test_controller.setEnabled(False)
            self.add.setEnabled(False)
            for button in self.change:
                button.setEnabled(False)
            self.status.setText("Controller disconnected. Reconnect and select Refresh.")
            return
        if self._last_mask == mask:
            return
        self._last_mask = mask
        index = self._buttons.get(mask.bit_length()) if mask.bit_count() == 1 else None
        self._highlight(index)
        if mask.bit_count() > 1:
            self.status.setText("Multiple buttons held. Release them and press one button.")
        elif mask:
            name = button_name(device.identity, mask.bit_length())
            other = (
                "Used in Specialized Paradigms" if mask.bit_length() in self._reserved
                else "Unassigned"
            )
            role = self.roles[index] if index is not None else other
            self._last_press = f"{name} — {role}"
            self.status.setText(f"Pressed {self._last_press}")
        elif self._last_press:
            self.status.setText(f"Connected · Last press   {self._last_press}")
        else:
            self.status.setText("Connected · Press a button to check its assignment.")
