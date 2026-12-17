"""The standalone Maintenance window. Opening an action never authorizes a change."""

from __future__ import annotations

from functools import partial
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio import APP_NAME, IS_PREVIEW, __version__
from fpvs_studio.gui.components import (
    apply_dialog_theme,
    mark_destructive_action,
    mark_error_text,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.update_lifecycle import UpdateJob, UpdateTaskResult, update_lifecycle
from fpvs_studio.updates import maintenance

_LABELS = {"repair": "Repair", "uninstall": "Uninstall", "reset": "Uninstall and reset"}


def _label(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _button(text: str, parent: QWidget) -> QPushButton:
    button = QPushButton(text, parent)
    button.setAutoDefault(False)
    mark_secondary_action(button)
    return button


class MaintenanceDialog(QDialog):
    def __init__(self, review: str | None = None) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} Maintenance")
        self.setObjectName("studio_maintenance")
        self.setMinimumSize(580, 390)
        self.resize(660, 430)
        self._job: UpdateJob | None = None
        self._info: maintenance.MaintenanceInfo | None = None
        self._setup: Path | None = None
        self._selection: str | None = None
        self._updates: QDialog | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)
        product = _label(f"{APP_NAME}   {__version__}", self)
        mark_text_role(product, "supporting")
        layout.addWidget(product)
        self.title = _label("Maintenance", self)
        mark_text_role(self.title, "dialogTitle")
        layout.addWidget(self.title)
        self.action_panel = QWidget(self)
        grid = QGridLayout(self.action_panel)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(10)
        self.buttons: dict[str, QPushButton] = {}
        descriptions = [
            "Restore missing or damaged files and keep your settings.",
            "Remove this installation and keep your settings for next time.",
            "Remove this installation and clear its settings for this Windows account.",
        ]
        for row, action in enumerate(maintenance.ACTIONS):
            button = _button(_LABELS[action] + "…", self.action_panel)
            button.setObjectName(f"maintenance_{action}")
            button.clicked.connect(partial(self._select, action))
            self.buttons[action] = button
            grid.addWidget(button, row, 0)
            grid.addWidget(_label(descriptions[row], self.action_panel), row, 1)
        layout.addWidget(self.action_panel)
        self.detail = _label("", self)
        layout.addWidget(self.detail)
        self.estimate = _label("", self)
        mark_text_role(self.estimate, "subsectionTitle")
        layout.addWidget(self.estimate)
        self.pick = _button("Locate original installer…", self)
        self.pick.clicked.connect(self._locate)
        layout.addWidget(self.pick, 0, Qt.AlignmentFlag.AlignLeft)
        self.kept = _label(
            "Experiments, stimuli, participant data and results stay on this PC.", self
        )
        mark_text_role(self.kept, "supporting")
        layout.addWidget(self.kept)
        self.error = _label("", self)
        mark_error_text(self.error)
        layout.addWidget(self.error)
        layout.addStretch()
        footer = QHBoxLayout()
        self.update_button = _button("Check for updates…", self)
        self.update_button.clicked.connect(lambda: self._open_updates())
        self.back = _button("Back", self)
        self.back.clicked.connect(self._home)
        footer.addWidget(self.update_button)
        footer.addWidget(self.back)
        footer.addStretch()
        self.cancel = _button("Close", self)
        self.cancel.setDefault(True)
        self.cancel.clicked.connect(self.reject)
        footer.addWidget(self.cancel)
        self.repair = _button("Repair", self)
        mark_primary_action(self.repair)
        self.remove = _button("Uninstall", self)
        mark_destructive_action(self.remove)
        for confirm in (self.repair, self.remove):
            confirm.clicked.connect(self._confirm)
            footer.addWidget(confirm)
        layout.addLayout(footer)
        apply_dialog_theme(self)
        self._home()
        if review in maintenance.ACTIONS:
            self._select(str(review))
        self._job = update_lifecycle().start_task(
            lambda _progress, _cancel: maintenance.inspect_installation()
        )
        self._job.finished.connect(self._loaded)

    def _loaded(self, result: UpdateTaskResult) -> None:
        self._job = None
        if result.error or not isinstance(result.value, maintenance.MaintenanceInfo):
            self._problem(str(result.error or "Could not identify this installation."))
            return
        self._info = result.value
        self._setup = self._setup or self._info.setup
        if self._selection:
            self._select(self._selection)

    def _problem(self, message: str) -> None:
        self.error.setText(message)
        self.error.show()

    def _home(self) -> None:
        self._selection = None
        self.title.setText("Maintenance")
        for item in (self.back, self.detail, self.estimate, self.pick, self.remove, self.repair):
            item.hide()
        if self._info:
            self.error.hide()
        else:
            self.error.setVisible(bool(self.error.text()))
        self.action_panel.show()
        self.update_button.setVisible(not IS_PREVIEW)
        self.cancel.setText("Close")

    def _select(self, action: str) -> None:
        self._home()
        self._selection = action
        self.title.setText(f"{_LABELS[action]} {APP_NAME}?")
        self.action_panel.hide()
        self.update_button.hide()
        self.back.show()
        self.cancel.setText("Cancel")
        self.cancel.setFocus()
        self.detail.show()
        if action == "repair":
            self.title.setText(f"Repair {APP_NAME}")
            self.detail.setText(
                "Restore this build from its original installer. Your settings will be kept."
                if IS_PREVIEW
                else "Check for a verified full installer and review the version before download."
            )
            self.repair.setText("Repair" if IS_PREVIEW else "Check for repair")
            self.repair.setEnabled(self._info is not None)
            self.repair.show()
            if IS_PREVIEW:
                self._refresh_setup()
            return
        self.detail.setText(
            "Remove the app and clear its settings, including the root folder preference, "
            "recent project list, recording defaults and controller assignments. "
            "You cannot undo the reset."
            if action == "reset"
            else "Remove the app and its shortcuts. Keep your settings for next time."
        )
        size = self._info.size_kib if self._info else None
        self.estimate.setText(
            f"Estimated space recovered   {size / 1024:,.0f} MB"
            if size
            else "Space estimate unavailable"
        )
        self.estimate.show()
        self.remove.setText(_LABELS[action])
        self.remove.show()
        self.remove.setEnabled(
            bool(self._info and self._info.uninstaller and self._info.uninstaller_hash)
        )
        if self._info and not self.remove.isEnabled():
            self._problem(
                "Cannot verify the uninstaller. Use Windows Settings > Apps or repair first."
            )

    def _refresh_setup(self) -> None:
        self.pick.show()
        self.estimate.show()
        self.estimate.setText(self._setup.name if self._setup else "Select the original installer.")
        self.estimate.setToolTip(str(self._setup or ""))
        self.repair.setEnabled(bool(self._info and self._info.setup_hash and self._setup))
        if self._info and not self._info.setup_hash:
            self._problem(
                "No installer fingerprint was recorded. Run the original setup file again."
            )

    def _locate(self) -> None:
        name, _ = QFileDialog.getOpenFileName(
            self,
            "Locate the original Preview installer",
            "",
            "Windows installers (*.exe)",
        )
        if name:
            self._setup = Path(name)
            self.error.hide()
            self._refresh_setup()

    def _open_updates(self, *, repair: bool = False) -> None:
        if IS_PREVIEW or self._updates is not None:
            return
        from fpvs_studio.gui.updater_window import UpdaterWindow

        dialog = UpdaterWindow(auto_check=not repair)
        self._updates = dialog
        dialog.finished.connect(self._updates_closed)
        dialog.show()
        self.hide()
        if repair:
            dialog.start_repair_check()

    def _updates_closed(self) -> None:
        self._updates = None
        if not update_lifecycle().is_shutting_down:
            self._home()
            self.show()

    def _confirm(self) -> None:
        info, action, setup = self._info, self._selection, self._setup
        if self._job or not info or not action:
            return
        if action == "repair" and not IS_PREVIEW:
            self._open_updates(repair=True)
            return
        self.error.hide()
        self.setEnabled(False)
        self.title.setText("Verifying installer…" if action == "repair" else "Preparing removal…")
        self._job = update_lifecycle().start_task(
            lambda _progress, cancel: maintenance.apply_local(info, action, setup, cancel),
            keep_success_on_cancel=True,
        )
        self._job.finished.connect(self._finished)

    def _finished(self, result: UpdateTaskResult) -> None:
        self._job = None
        self.setEnabled(True)
        if result.value == "uninstall":
            self.accept()
        elif result.value == "repaired":
            self._home()
            self.title.setText("Repair complete")
        elif self._selection:
            self._select(self._selection)
            self._problem(str(result.error or "Maintenance was cancelled."))

    def reject(self) -> None:
        if not self._job:
            super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._job:
            event.ignore()
        else:
            super().closeEvent(event)
