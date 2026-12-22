"""Desktop workflow for protecting one saved experiment setup."""

from __future__ import annotations

from collections.abc import Callable
from sqlite3 import Error as DatabaseError
from typing import TYPE_CHECKING, TypeVar

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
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
from fpvs_studio.core.trigger_codes import supports_every_image_markers
from fpvs_studio.gui.components import apply_dialog_theme, mark_secondary_action, mark_text_role
from fpvs_studio.gui.dialog_motion import open_dialog_from
from fpvs_studio.gui.event_markers_dialog import EventMarkersDialog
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

    def lock_current(self) -> None:
        if not self._available() or self.document.setup_locked:
            return
        if not self.window.flush_pending_edits() or self.window._has_unsaved_changes():
            QMessageBox.information(
                self.window, "Save Setup First", "Save the setup from Review before locking it.",
            )
            return
        if not self.window.setup_wizard_page.is_launch_ready():
            QMessageBox.information(
                self.window, "Complete Setup First", "Complete and save Setup before locking it.",
            )
            return
        if self.document.needs_project_brainproducts_setup():
            QMessageBox.information(
                self.window, "Complete Recording Setup",
                "Configure the amplifier and Recorder sampling rate before locking this setup.",
            )
            return
        root = self.document.project_root
        version = current_version(root)
        if self._set_passcode(lambda code: lock_setup(
            root, code, expected_version_id=version.version_id if version is not None else None,
        )):
            self.window.show_home()

    def _set_passcode(
        self,
        persist: Callable[[str], str],
        *,
        action_text: str = "Set Passcode to Lock This Experiment",
    ) -> bool:
        recovery = ""

        def submit(passcode: str) -> str | None:
            nonlocal recovery
            try:
                recovery = self._work(lambda: persist(passcode))
            except (DatabaseError, OSError, RuntimeError, ValueError) as error:
                return str(error)
            return None

        dialog = SetupPasscodeDialog(
            self.document.project.meta.name, on_submit=submit,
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
        if self.document.setup_edit_authorization is not None:
            return
        if not self.authorize(keep_for_edit=True):
            return
        authorization = self.document.setup_edit_authorization
        self.document.setup_edit_authorization = None
        if authorization is not None:
            self._set_passcode(
                lambda passcode: rotate_setup_passcode(
                    self.document.project_root, authorization, passcode,
                ),
                action_text="Set New Passcode",
            )

    def view_setup(self) -> bool:
        """Return whether the operator chose and authorized editing."""
        if not self._available():
            return False
        dialog = QDialog(self.window)
        dialog.setWindowTitle("View Setup")
        layout = QVBoxLayout(dialog)
        title = QLabel(self.document.project.meta.name, dialog)
        title.setWordWrap(True)
        mark_text_role(title, "dialogTitle")
        layout.addWidget(title)
        summary = QPlainTextEdit(dialog)
        summary.setReadOnly(True)
        summary.setAccessibleName("Setup summary")
        sections = self.window.setup_wizard_page._review_checklist_sections()
        summary.setPlainText("\n\n".join(
            "\n".join((heading, *lines)) for _, heading, lines in sections
        ))
        summary.setMinimumHeight(220)
        layout.addWidget(summary)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
        buttons.addButton("Unlock Setup…", QDialogButtonBox.ButtonRole.AcceptRole)
        project = self.document.project
        if project.settings.triggers.marker_mode == "every_image" or any(
            supports_every_image_markers(project, condition) for condition in project.conditions
        ):
            markers = buttons.addButton("Event markers…", QDialogButtonBox.ButtonRole.ActionRole)
            markers.setObjectName("locked_setup_event_markers")
            mark_secondary_action(markers)

            def view_markers() -> None:
                if dialog.findChild(EventMarkersDialog) is not None:
                    return
                editor = EventMarkersDialog(self.document, editable=False, parent=dialog)
                editor.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
                open_dialog_from(editor, markers)

            markers.clicked.connect(view_markers)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(510, 420)
        apply_dialog_theme(dialog)
        return (
            dialog.exec() == QDialog.DialogCode.Accepted
            and self.authorize(keep_for_edit=True)
        )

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
