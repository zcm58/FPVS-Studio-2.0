"""Author the participant practice that runs before a standard FPVS condition."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QWidget

from fpvs_studio.core.masking import is_masking_project
from fpvs_studio.core.models import ProjectFile, TutorialSettings
from fpvs_studio.gui.components import (
    SectionCard,
    mark_compact_action,
    mark_error_text,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.document import ProjectDocument


def tutorial_unavailable_reason(project: ProjectFile) -> str:
    if is_masking_project(project):
        return "Masking uses its own participant instructions."
    if project.conditions and all(condition.special_condition for condition in project.conditions):
        return "Detection trials use their own instructions."
    return ""


def tutorial_review_text(project: ProjectFile) -> str:
    fixation = project.settings.fixation_task
    if reason := tutorial_unavailable_reason(project):
        return reason
    if not fixation.participant_tutorial_enabled:
        return "Off"
    if not fixation.accuracy_task_enabled:
        return "Off · Fixation accuracy tracking is disabled"
    if fixation.tutorial is None:
        return "On · 1 practice round"
    return f"On · {fixation.tutorial.summary(include_cross=fixation.peripheral is None)}"


class TutorialSetupStep(SectionCard):
    """Edit practice settings without altering the fixation task used during collection."""

    def __init__(self, document: ProjectDocument, parent: QWidget | None = None) -> None:
        super().__init__(
            title="Participant practice", object_name="setup_tutorial_card", parent=parent,
        )
        self._document = document
        self.card_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.participant_tutorial_checkbox = QCheckBox("Enable participant tutorial", self)
        self.participant_tutorial_checkbox.setObjectName("participant_tutorial_checkbox")
        self.participant_tutorial_checkbox.setToolTip(
            "Practice runs before the first condition when fixation accuracy tracking is enabled."
        )
        self.participant_tutorial_checkbox.toggled.connect(self._toggle)
        self.edit_tutorial = QPushButton("Edit tutorial…", self)
        self.edit_tutorial.setObjectName("edit_participant_tutorial")
        mark_secondary_action(self.edit_tutorial)
        mark_compact_action(self.edit_tutorial)
        self.edit_tutorial.clicked.connect(self._edit)

        row = QHBoxLayout()
        row.addWidget(self.participant_tutorial_checkbox)
        row.addWidget(self.edit_tutorial)
        row.addStretch(1)
        self.body_layout.addLayout(row)

        self.status = QLabel(self)
        self.status.setObjectName("tutorial_setup_status")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        mark_text_role(self.status, "body")
        self.body_layout.addWidget(self.status)

        self.error = QLabel(self)
        self.error.setWordWrap(True)
        mark_error_text(self.error)
        self.error.hide()
        self.body_layout.addWidget(self.error)
        self.refresh()

    def refresh(self) -> None:
        project = self._document.project
        fixation = project.settings.fixation_task
        unavailable = tutorial_unavailable_reason(project)
        for control in (self.participant_tutorial_checkbox, self.edit_tutorial):
            control.setVisible(not unavailable)
            control.setEnabled(fixation.show_cross)
        with QSignalBlocker(self.participant_tutorial_checkbox):
            self.participant_tutorial_checkbox.setChecked(fixation.participant_tutorial_enabled)

        if unavailable:
            text = unavailable
        elif not fixation.accuracy_task_enabled:
            text = "Enable fixation accuracy tracking on the Fixation step to run the tutorial."
        else:
            settings = fixation.tutorial or TutorialSettings()
            rounds = f"{settings.rounds} practice round" + ("s" if settings.rounds != 1 else "")
            key = fixation.response_key.title()
            text = f"{rounds} · 3 correct responses per round · {key} to respond"
            if settings.use_condition_images:
                text += "\nUses base and oddball images when the first condition supports them."
            if settings.allow_repeat:
                text += "\nParticipants can press R to repeat practice."
        self.status.setText(text)

    def _toggle(self, enabled: bool) -> None:
        try:
            self._document.update_fixation_settings(participant_tutorial_enabled=enabled)
        except (ValueError, RuntimeError) as error:
            self.error.setText(str(error))
            self.error.show()
            self.refresh()
        else:
            self.error.hide()

    def _edit(self) -> None:
        from fpvs_studio.gui.tutorial_dialog import TutorialDialog

        TutorialDialog(self._document, self).exec()
        self.refresh()
