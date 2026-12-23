"""Author the participant practice that runs before a standard FPVS condition."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QCheckBox, QLabel, QVBoxLayout, QWidget

from fpvs_studio.core.masking import is_masking_project
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.gui.components import (
    PAGE_SECTION_GAP,
    SectionCard,
    mark_error_text,
    mark_text_role,
)
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.tutorial_editor import TutorialEditor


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


class TutorialSetupStep(QWidget):
    """Offer practice settings directly in Setup when the experiment supports them."""

    def __init__(self, document: ProjectDocument, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._document = document
        practice = SectionCard(
            title="Participant tutorial", object_name="setup_tutorial_card", parent=self,
        )
        self.participant_tutorial_checkbox = QCheckBox("Enable participant tutorial", practice)
        self.participant_tutorial_checkbox.setObjectName("participant_tutorial_checkbox")
        self.participant_tutorial_checkbox.setToolTip(
            "Practice runs before the first condition when fixation accuracy tracking is enabled."
        )
        self.participant_tutorial_checkbox.toggled.connect(self._toggle)
        practice.body_layout.addWidget(self.participant_tutorial_checkbox)
        self.status = QLabel(practice)
        self.status.setObjectName("tutorial_setup_status")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        mark_text_role(self.status, "body")
        practice.body_layout.addWidget(self.status)
        self.error = QLabel(practice)
        self.error.setWordWrap(True)
        mark_error_text(self.error)
        self.error.hide()
        practice.body_layout.addWidget(self.error)

        self.editor = TutorialEditor(document, self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(PAGE_SECTION_GAP)
        layout.addWidget(practice)
        layout.addWidget(self.editor)
        self.refresh()

    def refresh(self) -> None:
        project = self._document.project
        fixation = project.settings.fixation_task
        unavailable = tutorial_unavailable_reason(project)
        self.participant_tutorial_checkbox.setVisible(not unavailable)
        self.participant_tutorial_checkbox.setEnabled(fixation.show_cross)
        with QSignalBlocker(self.participant_tutorial_checkbox):
            self.participant_tutorial_checkbox.setChecked(fixation.participant_tutorial_enabled)
        message = unavailable
        if not message and not fixation.accuracy_task_enabled:
            message = "Enable fixation accuracy tracking on the Fixation step to run the tutorial."
        self.status.setText(message)
        self.status.setVisible(bool(message))
        self.editor.setVisible(not unavailable and fixation.show_cross)
        self.editor.refresh()

    def _toggle(self, enabled: bool) -> None:
        try:
            self._document.update_fixation_settings(participant_tutorial_enabled=enabled)
        except (ValueError, RuntimeError) as error:
            self.error.setText(str(error))
            self.error.show()
            self.refresh()
        else:
            self.error.hide()
