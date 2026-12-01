"""Install and pair the two-PC recording companion from the project Tools menu."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QPropertyAnimation, QStandardPaths, Qt, Slot
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.companion_installer import COMPANION_VERSION, INSTALLER_NAME, save_installer
from fpvs_studio.gui.components import mark_compact_action, mark_primary_action
from fpvs_studio.gui.update_lifecycle import UpdateLifecycle, UpdateTaskResult
from fpvs_studio.recording_companion import (
    LINK_SUCCESS,
    ConnectionCheck,
    check_connection_details,
    pairing_credentials,
)


def _message(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class ExperimentalRecordingCheckbox(QCheckBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Verify recording before launch (experimental)", parent)

    def nextCheckState(self) -> None:
        if not self.isChecked():
            answer = QMessageBox.question(
                self, "Enable experimental recording verification?",
                "Experimental features have not been extensively tested and may not function "
                "as intended. Please confirm that you want to enable this feature.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        super().nextCheckState()


class RecordingCompanionDialog(QDialog):
    def __init__(
        self, settings: tuple[bool, str, str], save: Callable[[bool, str, str], None],
        lifecycle: UpdateLifecycle, parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Recording Companion")
        self.setMinimumWidth(500)
        self.resize(560, 360)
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
        for page in (install, pairing):
            page.setContentsMargins(16, 14, 16, 14)
            page.setSpacing(8)
        self.address = QLineEdit(settings[1])
        self.key = QLineEdit(settings[2])
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        address_label = QLabel("Shared folder or recording PC address")
        address_label.setBuddy(self.address)
        pairing.addWidget(address_label)
        location = QHBoxLayout()
        location.addWidget(self.address, 1)
        browse = QPushButton("Browse…")
        self.browse = browse
        browse.setAccessibleName("Choose shared folder")
        location.addWidget(browse)

        def choose_folder() -> None:
            folder = QFileDialog.getExistingDirectory(self, "Select the shared lab folder")
            if folder:
                self.address.setText(folder)
        browse.clicked.connect(choose_folder)
        pairing.addLayout(location)
        key_label = QLabel("Pairing key from the recording PC")
        key_label.setBuddy(self.key)
        pairing.addWidget(key_label)
        pairing.addWidget(self.key)
        self.required = ExperimentalRecordingCheckbox()
        self.required.setChecked(settings[0])
        pairing.addWidget(self.required)
        row = QHBoxLayout()
        self.check = QPushButton("Check connection")
        self.check.clicked.connect(self._check)
        row.addWidget(self.check)
        apply = QPushButton("Save settings")
        apply.clicked.connect(self._apply)
        row.addStretch()
        pairing.addLayout(row)
        self.connection_status = _message()
        pairing.addWidget(self.connection_status)
        self.link_progress = QProgressBar()
        self.link_progress.setAccessibleName("Shared-folder connection check")
        self.link_progress.setTextVisible(False)
        self.link_progress.setFixedHeight(5)
        self.link_progress.hide()
        pairing.addWidget(self.link_progress)
        self.finish_motion = QPropertyAnimation(self.link_progress, b"value", self)
        self.finish_motion.setDuration(300)
        self.finish_motion.setStartValue(0)
        self.finish_motion.setEndValue(100)
        for field in (self.address, self.key):
            field.textChanged.connect(self._clear_status)
        self.required.toggled.connect(self._clear_status)
        pairing.addStretch()
        self.tabs.addTab(stimulus, "Stimulus PC")
        self.tabs.setCurrentIndex(1 if settings[1] else 0)

        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.addButton(apply, QDialogButtonBox.ButtonRole.ApplyRole)
        apply.setVisible(self.tabs.currentIndex() == 1)
        self.tabs.currentChanged.connect(lambda index: apply.setVisible(index == 1))
        for button in (self.export, browse, self.check, apply,
                       close.button(QDialogButtonBox.StandardButton.Close)):
            mark_compact_action(button)
        mark_primary_action(self.check)
        close.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(close)

    def _clear_status(self) -> None:
        self.finish_motion.stop()
        self.link_progress.hide()
        self.connection_status.clear()

    def _apply(self) -> None:
        self._clear_status()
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
        self.browse.setEnabled(False)
        self.address.setReadOnly(True)
        self.key.setReadOnly(True)
        self._clear_status()
        self.connection_status.setText("Checking the recording PC…")
        if Path(host).is_absolute() and not self._reduced_motion():
            self.link_progress.setRange(0, 0)
            self.link_progress.show()
        job = self._lifecycle.start_task(
            lambda _progress, _cancel: check_connection_details(host, key)
        )
        job.finished.connect(self._checked)

    @Slot(object)
    def _checked(self, result: UpdateTaskResult) -> None:
        self.check.setEnabled(True)
        self.browse.setEnabled(True)
        self.address.setReadOnly(False)
        self.key.setReadOnly(False)
        check = result.value if isinstance(result.value, ConnectionCheck) else None
        message = "" if result.cancelled else str(result.error or (check.message if check else ""))
        self.connection_status.setText(message)
        if message.startswith(LINK_SUCCESS) and not result.error:
            self.link_progress.setRange(0, 100)
            self.link_progress.show()
            if self._reduced_motion():
                self.link_progress.setValue(100)
            else:
                self.finish_motion.start()
            if check and check.update_available:
                answer = QMessageBox.question(
                    self, "Update Recording Companion?",
                    f"Save the Recording Companion {COMPANION_VERSION} installer to take to "
                    "the recording PC?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer == QMessageBox.StandardButton.Yes:
                    self.tabs.setCurrentIndex(0)
                    self._export()
        else:
            self.link_progress.hide()

    @staticmethod
    def _reduced_motion() -> bool:
        app = QApplication.instance()
        return bool(app and app.property("studioReduceMotion"))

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
