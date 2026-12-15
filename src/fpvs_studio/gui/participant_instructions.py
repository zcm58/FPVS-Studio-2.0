"""Condition start text shared by Conditions and the participant sequence."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialogButtonBox, QLabel, QTextEdit, QVBoxLayout, QWidget

from fpvs_studio.gui.components import (
    apply_dialog_theme,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.workspace_dialog import WorkspaceDialog


class ParticipantInstructionsDialog(WorkspaceDialog):
    """Edit only the text that appears on the ordinary condition start screen."""

    def __init__(
        self, *, condition_name: str, instructions: str, parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("participant_instructions_dialog")
        self.setWindowTitle("Participant Instructions")
        self.setMinimumSize(520, 360)
        self.resize(640, 460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        title = QLabel("Condition instructions", self)
        title.setProperty("dialogHeading", "true")
        layout.addWidget(title)
        condition_label = QLabel(condition_name, self)
        condition_label.setTextFormat(Qt.TextFormat.PlainText)
        condition_label.setWordWrap(True)
        mark_text_role(condition_label, "supporting")
        layout.addWidget(condition_label)
        self.text_edit = QTextEdit(self)
        self.text_edit.setObjectName("participant_instructions_text")
        self.text_edit.setAccessibleName("Participant instructions")
        self.text_edit.setAcceptRichText(False)
        self.text_edit.setPlainText(instructions)
        self.text_edit.setPlaceholderText("What should participants know before they start?")
        layout.addWidget(self.text_edit, 1)
        note = QLabel(
            "This text appears on the start screen, unless a task replaces that screen.", self,
        )
        mark_text_role(note, "supporting")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self,
        )
        if isinstance(parent, WorkspaceDialog):
            self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("Back to sequence")
            self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Discard changes")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        mark_primary_action(self.buttons.button(QDialogButtonBox.StandardButton.Save))
        mark_secondary_action(self.buttons.button(QDialogButtonBox.StandardButton.Cancel))
        layout.addWidget(self.buttons)
        apply_dialog_theme(self)
