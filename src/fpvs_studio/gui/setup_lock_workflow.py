"""Desktop workflow for protecting one saved experiment setup."""

from __future__ import annotations

from collections.abc import Callable
from sqlite3 import Error as DatabaseError
from typing import TYPE_CHECKING, TypeVar

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from fpvs_studio.core.setup_lock import (
    authorize_setup_edit,
    lock_setup,
    read_setup_lock,
    recover_setup_passcode,
    rotate_setup_passcode,
)
from fpvs_studio.core.study_versions import current_version, discard_locked_setup
from fpvs_studio.gui.components import apply_dialog_theme, mark_text_role
from fpvs_studio.gui.setup_passcode_dialog import SetupPasscodeDialog

if TYPE_CHECKING:
    from fpvs_studio.gui.main_window import StudioMainWindow

_Result = TypeVar("_Result")


class SetupLockController:
    def __init__(self, window: StudioMainWindow) -> None:
        self.window = window
        self.document = window.document

    def _work(self, callback: Callable[[], _Result]) -> _Result:
        return self.window._study_versions._work(None, callback)

    def _available(self) -> bool:
        return not (
            self.window.update_blocked_by_session()
            or self.window._bundle_import_processing_active
            or self.window._active_bundle_export_task is not None
            or self.window._project_update_reload_failed
            or (
                self.window._setup_wizard_page is not None
                and self.window._setup_wizard_page._condition_image_task_active()
            )
        )

    def save_and_lock(self) -> None:
        if not self._available() or self.document.setup_locked:
            return
        if not self.window.flush_pending_edits():
            return
        if not self.window.setup_wizard_page.is_launch_ready():
            QMessageBox.information(
                self.window, "Complete Setup First", "Complete Setup before locking it.",
            )
            return
        if self.document.needs_project_brainproducts_setup():
            QMessageBox.information(
                self.window, "Complete Recording Setup",
                "Configure the amplifier and Recorder sampling rate before locking this setup.",
            )
            return

        root = self.document.project_root
        version_id: str | None = None

        def save_checkpoint() -> bool:
            nonlocal version_id
            if version_id is None:
                if not self.window.save_project(completed_setup=True):
                    return False
                version = current_version(root)
                if version is None:
                    return False
                version_id = version.version_id
            return True

        if self._set_passcode(
            lambda code: lock_setup(root, code, expected_version_id=version_id),
            prepare=save_checkpoint,
        ):
            self.window.show_home()

    def _set_passcode(
        self,
        persist: Callable[[str], str],
        *,
        action_text: str = "Set Passcode to Lock This Experiment",
        prepare: Callable[[], bool] | None = None,
        verify: Callable[[str], str | None] | None = None,
    ) -> bool:
        recovery = ""

        def submit(passcode: str) -> str | None:
            nonlocal recovery
            try:
                if prepare is not None and not prepare():
                    return "Setup must be saved before it can be locked."
                recovery = self._work(lambda: persist(passcode))
            except (DatabaseError, OSError, RuntimeError, ValueError) as error:
                return str(error)
            return None

        dialog = SetupPasscodeDialog(
            self.document.project.meta.name, on_submit=submit,
            mode="change" if verify is not None else "set", verify=verify,
            action_text=action_text, parent=self.window,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        if recovery:
            self.show_recovery_code(recovery)
        return True

    def show_recovery_code(self, code: str, *, for_transfer: bool = False) -> None:
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Save Recovery Code")
        layout = QVBoxLayout(dialog)
        title = QLabel("Save this recovery code", dialog)
        mark_text_role(title, "dialogTitle")
        layout.addWidget(title)
        text = QLabel(
            "Use this code on the receiving computer to set its passcode."
            if for_transfer else "Use this code if you forget the setup passcode.",
            dialog,
        )
        text.setWordWrap(True)
        layout.addWidget(text)
        value = QLineEdit(code, dialog)
        value.setReadOnly(True)
        value.setAccessibleName("Recovery code")
        value.setMinimumWidth(320)
        layout.addWidget(value)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        apply_dialog_theme(dialog)
        value.selectAll()
        value.setFocus()
        dialog.exec()

    def authorize(self, *, keep_for_edit: bool) -> bool:
        if not self._available():
            return False
        lock = read_setup_lock(self.document.project_root)
        if lock is None:
            return True
        if not lock.has_passcode:
            self.recover()
            return False

        authorization = None

        def verify(passcode: str) -> str | None:
            nonlocal authorization
            try:
                authorization = self._work(
                    lambda: authorize_setup_edit(self.document.project_root, passcode)
                )
            except (DatabaseError, OSError, RuntimeError, ValueError) as error:
                return str(error)
            return None

        dialog = SetupPasscodeDialog(
            self.document.project.meta.name, mode="unlock", verify=verify,
            allow_recovery=True, parent=self.window,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            if dialog.recovery_requested:
                self.recover()
            return False
        if keep_for_edit:
            self.document.setup_edit_authorization = authorization
        return authorization is not None

    def recover(self) -> None:
        code, accepted = QInputDialog.getText(
            self.window, "Use Recovery Code", "Recovery code",
            QLineEdit.EchoMode.Password,
        )
        if accepted and code.strip():
            self._set_passcode(
                lambda passcode: recover_setup_passcode(
                    self.document.project_root, code.strip(), passcode,
                ),
                action_text="Set New Passcode",
            )

    def change_passcode(self) -> None:
        authorization = self.document.setup_edit_authorization
        if authorization is None or not self._available():
            return
        root = self.document.project_root
        updated_authorization = None

        def rotate(passcode: str) -> str:
            nonlocal updated_authorization
            recovery = rotate_setup_passcode(root, authorization, passcode)
            updated_authorization = authorize_setup_edit(root, passcode)
            return recovery

        def verify_current(passcode: str) -> str | None:
            try:
                self._work(lambda: authorize_setup_edit(root, passcode))
            except (DatabaseError, OSError, RuntimeError, ValueError) as error:
                return str(error)
            return None

        if self._set_passcode(rotate, verify=verify_current):
            self.document.setup_edit_authorization = updated_authorization

    def discard_edits(self) -> bool:
        authorization = self.document.setup_edit_authorization
        if authorization is None:
            return True
        try:
            self._work(lambda: discard_locked_setup(self.document.project_root, authorization))
            self.window._study_versions._reload()
        except (DatabaseError, OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self.window, "Setup Needs Review", str(error))
            return False
        self.document.setup_edit_authorization = None
        return True
