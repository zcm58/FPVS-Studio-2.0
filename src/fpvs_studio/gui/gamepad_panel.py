"""Windows-only local controller settings and button monitor."""

from __future__ import annotations

import ctypes
from pathlib import Path

from PySide6.QtCore import QProcess, Qt, QTimer, Signal
from PySide6.QtGui import QHideEvent, QPalette, QShowEvent
from PySide6.QtWidgets import (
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
    _MODE_HELP,
    ControllerPicker,
    GamepadDialog,
)
from fpvs_studio.gui.gamepad_test_dialog import ControllerTestDialog
from fpvs_studio.runtime.gamepad import (
    ContinueMapping,
    ControllerError,
    GamepadMapping,
    button_name,
    is_xinput,
    load_continue,
    optional_mapping,
    save_continue,
    save_mapping,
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
    mapping_changed = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.timer = QTimer(self)
        self.timer.setInterval(20)
        self.timer.timeout.connect(self._poll)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.selector = ControllerPicker(self)
        self.selector.changed.connect(self._update)
        layout.addWidget(self.selector)
        self.status = _label(self, role="body")
        layout.addWidget(self.status)
        layout.addSpacing(6)
        layout.addWidget(_label(self, "Assignments on this computer", "sectionTitle"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        self.roles = ("Continue", "Detection Yes", "Detection No")
        self.values: list[QLabel] = []
        self._buttons: dict[int, int] = {}
        for row, role in enumerate(self.roles):
            grid.addWidget(_label(self, role, "body"), row, 0)
            value = _label(self, role="body")
            value.setContentsMargins(6, 4, 6, 4)
            grid.addWidget(value, row, 1)
            self.values.append(value)
        self.change: list[QPushButton] = []
        self.clear: list[QPushButton] = []
        for row, name in enumerate(("Continue", "Yes and No")):
            span = row + 1
            change = _action(self, "Assign…", f"Assign {name}")
            change.clicked.connect(lambda _=False, i=row: self._edit(i))
            grid.addWidget(change, row, 2, span, 1)
            self.change.append(change)
            clear = _action(self, "Clear", f"Clear {name}")
            clear.clicked.connect(lambda _=False, i=row: self._clear(i))
            grid.addWidget(clear, row, 3, span, 1)
            self.clear.append(clear)
        layout.addLayout(grid)
        layout.addWidget(_label(
            self, "Continue also works by keyboard. For gamepad detection, verify Yes "
            "and No before each visit."
        ))
        self.feedback = _label(self, role="body")
        self.feedback.hide()
        layout.addWidget(self.feedback)
        bottom = QHBoxLayout()
        self.test_controller = _action(self, "Test controller…")
        self.test_controller.clicked.connect(self._test_controller)
        bottom.addWidget(self.test_controller)
        self.diagnostics = _action(self, "Windows Game Controllers…")
        self.diagnostics.clicked.connect(self._diagnose)
        bottom.addWidget(self.diagnostics)
        bottom.addStretch(1)
        layout.addLayout(bottom)
        self.mode_help = _label(self, _MODE_HELP)
        layout.addWidget(self.mode_help)
        layout.addStretch(1)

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

    def _edit(self, row: int) -> None:
        editor = GamepadDialog(self, navigation=row == 0, preferred=self.selector.selected)
        try:
            if editor.exec():
                self.mapping_changed.emit()
                self.selector.refresh(initial=True, preferred=editor.selector.selected)
        finally:
            editor.deleteLater()

    def _clear(self, row: int) -> None:
        message = (
            "Switch Continue to keyboard only?" if row == 0 else
            "Clear Yes and No? Gamepad detection will require setup before the next visit."
        )
        if QMessageBox.question(
            self, "Clear local buttons", message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            if row == 0:
                save_continue(None)
            else:
                save_mapping(None)
        except (OSError, ControllerError):
            self.feedback.show()
            self.feedback.setText("Could not clear these buttons. Check access to local settings.")
            return
        self.mapping_changed.emit()
        self._update()

    def _update(self) -> None:
        self.timer.stop()
        self._buttons.clear()
        self._highlight(None)
        self._last_mask: int | None = None
        self._last_press = ""
        self.feedback.hide()
        errors = []
        for row, loader in enumerate((load_continue, optional_mapping)):
            invalid = False
            try:
                mapping = loader()
            except (ControllerError, OSError):
                invalid = True
                mapping = None
                errors.append("Clear or reassign the unreadable buttons.")
            self.clear[row].setEnabled(bool(mapping or invalid))
            title = "Change" if mapping or invalid else "Assign"
            self.change[row].setText(title + "…")
            self.change[row].setAccessibleName(f"{title} {'Yes and No' if row else 'Continue'}")
            for index in ([0] if row == 0 else [1, 2]):
                self._display(index, mapping, invalid)
        if errors:
            self.feedback.setText(errors[0])
            self.feedback.show()
        device = self.selector.selected
        self.mode_help.setVisible(
            not device or not is_xinput(device.identity) or "logitech" in device.name.lower()
        )
        self.test_controller.setEnabled(device is not None)
        if self.selector.selected is None:
            self.status.setText(self.selector.error or _EMPTY)
        else:
            self.status.setText("Connected · Press a button to check its assignment.")
            if self.isVisible():
                self.timer.start()

    def _display(
        self, index: int, mapping: ContinueMapping | GamepadMapping | None, invalid: bool,
    ) -> None:
        value = self.values[index]
        if mapping is None:
            value.setText("Unreadable" if invalid else "Unassigned" if index else "Keyboard only")
            return
        number = (mapping.button if isinstance(mapping, ContinueMapping)
                  else mapping.yes if index == 1 else mapping.no)
        name = button_name(mapping.device, number)
        device = self.selector.selected
        if device and (device.slot, device.identity) == (mapping.slot, mapping.device):
            self._buttons[number] = index
            value.setText(name)
        else:
            source = "XInput" if is_xinput(mapping.device) else "Joystick"
            value.setText(f"{name} · {source} {mapping.slot + 1} (other device)"
                          if device else f"{name} · {source} {mapping.slot + 1} (offline)")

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
            self.mode_help.show()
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
            role = self.roles[index] if index is not None else "Unassigned"
            self._last_press = f"{name} — {role}"
            self.status.setText(f"Pressed {self._last_press}")
        elif self._last_press:
            self.status.setText(f"Connected · Last press   {self._last_press}")
        else:
            self.status.setText("Connected · Press a button to check its assignment.")
