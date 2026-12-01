"""Install and pair the two-PC recording companion from the project Tools menu."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.companion_installer import INSTALLER_NAME, save_installer
from fpvs_studio.gui.update_lifecycle import UpdateLifecycle, UpdateTaskResult
from fpvs_studio.recording_companion import check_connection, pairing_credentials


def _message(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class RecordingCompanionDialog(QDialog):
    def __init__(
        self, settings: tuple[bool, str, str], save: Callable[[bool, str, str], None],
        lifecycle: UpdateLifecycle, parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Recording Companion")
        self.setMinimumWidth(500)
        self._save = save
        self._lifecycle = lifecycle
        self.tabs = QTabWidget()

        recorder = QWidget()
        install = QVBoxLayout(recorder)
        install.addWidget(_message(
            "Save the installer to your Desktop or USB drive. Run it on the Windows PC "
            "that records EEG, then open FPVS Recording Companion from Start."
        ))
        self.export = QPushButton("Save Windows installer…")
        self.export.clicked.connect(self._export)
        install.addWidget(self.export, alignment=Qt.AlignmentFlag.AlignLeft)
        self.install_status = _message()
        install.addWidget(self.install_status)
        install.addStretch()
        self.tabs.addTab(recorder, "Recording PC")

        stimulus = QWidget()
        pairing = QVBoxLayout(stimulus)
        pairing.addWidget(_message(
            "Choose the same lab folder on both PCs, or enter the recording PC’s Ethernet "
            "address. Enter the pairing key shown by the companion."
        ))
        self.address = QLineEdit(settings[1])
        self.key = QLineEdit(settings[2])
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        form = QFormLayout()
        form.addRow("Shared folder or IPv4 address", self.address)
        browse = QPushButton("Choose shared folder…")
        def choose_folder() -> None:
            folder = QFileDialog.getExistingDirectory(self, "Select the shared lab folder")
            if folder:
                self.address.setText(folder)
        browse.clicked.connect(choose_folder)
        form.addRow("", browse)
        form.addRow("Pairing key", self.key)
        pairing.addLayout(form)
        self.required = QCheckBox("Verify recording before launch")
        self.required.setChecked(settings[0])
        pairing.addWidget(self.required)
        row = QHBoxLayout()
        self.check = QPushButton("Check connection")
        self.check.clicked.connect(self._check)
        row.addWidget(self.check)
        apply = QPushButton("Save settings")
        apply.clicked.connect(self._apply)
        row.addWidget(apply)
        row.addStretch()
        pairing.addLayout(row)
        self.connection_status = _message()
        pairing.addWidget(self.connection_status)
        for field in (self.address, self.key):
            field.textChanged.connect(self.connection_status.clear)
        self.required.toggled.connect(self.connection_status.clear)
        pairing.addStretch()
        self.tabs.addTab(stimulus, "Stimulus PC")
        self.tabs.setCurrentIndex(1 if settings[1] else 0)

        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(close)

    def _apply(self) -> None:
        host, key = self.address.text().strip(), self.key.text().strip()
        if self.required.isChecked():
            try:
                pairing_credentials(host, key)
            except ValueError as error:
                self.connection_status.setText(str(error))
                return
        self._save(self.required.isChecked(), host, key)
        self.connection_status.setText("Settings saved on this stimulus PC.")

    def _check(self) -> None:
        host, key = self.address.text().strip(), self.key.text().strip()
        self.check.setEnabled(False)
        self.address.setReadOnly(True)
        self.key.setReadOnly(True)
        self.connection_status.setText("Checking the recording PC…")
        job = self._lifecycle.start_task(lambda _progress, _cancel: check_connection(host, key))
        job.finished.connect(self._checked)

    @Slot(object)
    def _checked(self, result: UpdateTaskResult) -> None:
        self.check.setEnabled(True)
        self.address.setReadOnly(False)
        self.key.setReadOnly(False)
        message = "" if result.cancelled else str(result.error or result.value)
        self.connection_status.setText(message)

    def _export(self) -> None:
        desktop = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
        name, _ = QFileDialog.getSaveFileName(
            self, "Save Recording Companion installer", str(Path(desktop) / INSTALLER_NAME),
            "Windows installer (*.exe)",
        )
        if not name:
            return
        destination = Path(name)
        self.install_status.setText("Saving installer…")
        self.export.setEnabled(False)

        def write() -> str:
            save_installer(destination)
            return f"Installer saved to {destination}"

        job = self._lifecycle.start_task(lambda _progress, _cancel: write())
        job.finished.connect(self._exported)

    @Slot(object)
    def _exported(self, result: UpdateTaskResult) -> None:
        self.export.setEnabled(True)
        if result.error:
            self.install_status.setText("Could not save the installer. Check the destination "
                                        "is writable and has space, then try again.")
        else:
            self.install_status.setText("" if result.cancelled else str(result.value))
