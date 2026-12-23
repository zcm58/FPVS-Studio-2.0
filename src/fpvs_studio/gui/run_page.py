"""Run and launch page for the FPVS Studio main window."""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from html import escape

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from fpvs_studio.core.demographics import (
    DemographicsQuestion,
    DemographicsResponseError,
    default_demographics_questions,
)
from fpvs_studio.core.enums import SAVED_ORDERING_POLICIES
from fpvs_studio.core.execution import ParticipantMetadata, collect_demographics
from fpvs_studio.core.models import DisplaySettings, normalize_manual_removed_electrodes
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.gui import folder_actions
from fpvs_studio.gui.components import (
    ActionFeedbackButton,
    DialogHeader,
    NonHomePageShell,
    SectionCard,
    StatusBadgeLabel,
    apply_dialog_theme,
    mark_launch_action,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
    set_action_link_text,
)
from fpvs_studio.gui.demographics_form import DemographicsForm
from fpvs_studio.gui.document import LaunchSummary, ProjectDocument
from fpvs_studio.gui.document_support import DocumentError, format_validation_report
from fpvs_studio.gui.gamepad_check import check_gamepads
from fpvs_studio.gui.monitor_selection_dialog import (
    choose_experiment_display,
    selected_display_options,
)
from fpvs_studio.gui.participant_launch import (
    LaunchTaskResult,
    ParticipantLaunchDetails,
    checked_launch,
    prepare_participant_launch,
)
from fpvs_studio.gui.recording_dialog import configure_brainproducts_for_launch
from fpvs_studio.gui.refresh_recommendation_dialog import check_windows_refresh
from fpvs_studio.gui.run_exports import launch_notice
from fpvs_studio.gui.runtime_settings_page import DisplaySettingsEditor
from fpvs_studio.gui.update_lifecycle import update_lifecycle
from fpvs_studio.gui.window_helpers import (
    LauncherReadinessReport,
    _coerce_exception,
    _configure_read_only_list,
    _launcher_readiness_report,
    _set_list_items,
)
from fpvs_studio.gui.workers import ProgressDialogFactory, ProgressTask
from fpvs_studio.runtime.condition_recovery import gamepad_run_indices

TEST_MODE_PARTICIPANT_NUMBER = "0"
_BRAINVISION_TRIGGER_GUIDE = (
    "https://www.brainproducts.com/download/communication-with-the-trigger-port-a-beginners-guide/#page=4"
)


def _compat_progress_dialog(
    label: str,
    cancel_text: str,
    minimum: int,
    maximum: int,
    parent: QWidget,
) -> QProgressDialog:
    from fpvs_studio.gui import main_window

    return main_window.QProgressDialog(label, cancel_text, minimum, maximum, parent)


def _show_runtime_error_dialog(parent: QWidget, title: str, error: Exception) -> None:
    from fpvs_studio.gui import main_window

    main_window._show_error_dialog(parent, title, error)


@dataclass(frozen=True)
class TestModeLaunchSelection:
    """Accepted per-launch condition scope for Experiment Test Mode."""

    selected_condition_ids: tuple[str, ...] | None = None


class ParticipantSessionConfirmationDialog(QDialog):
    """Confirm a returning participant's next session while preserving earlier data."""

    def __init__(
        self, participant_number: str, session_number: int, parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("participant_session_confirmation_dialog")
        self.setWindowTitle("Returning Participant")
        self.setMinimumSize(600, 260)
        self.resize(600, 260)
        self.header = DialogHeader(
            f"Start Session {session_number}",
            f"Participant {participant_number} already has session data in this project. "
            f"This visit will be recorded as Session {session_number}. "
            "All previous session data will be preserved.",
            parent=self,
        )
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        self.start_button = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        self.start_button.setText(f"Start Session {session_number}")
        mark_launch_action(self.start_button)
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)
        layout.addWidget(self.header)
        layout.addStretch(1)
        layout.addWidget(self.button_box)
        apply_dialog_theme(self)


class ParticipantSessionCheckTask(QObject):
    """Preview runtime-owned visit history in a worker, then confirm on the GUI thread."""

    confirmed = Signal(int)
    failed = Signal(object)
    finished = Signal()

    def __init__(
        self,
        *,
        parent_widget: QWidget,
        participant_number: str,
        allow_repeated_sessions: bool,
        callback: Callable[[], int],
        task_factory: Callable[..., ProgressTask] = ProgressTask,
        dialog_factory: ProgressDialogFactory = QProgressDialog,
    ) -> None:
        super().__init__(parent_widget)
        self._parent_widget = parent_widget
        self._participant_number = participant_number
        self._allow_repeated_sessions = allow_repeated_sessions
        self._session_number: int | None = None
        self._task = task_factory(
            parent_widget=parent_widget,
            label="Checking participant sessions: Please wait",
            callback=callback,
            dialog_factory=dialog_factory,
            window_title="FPVS Studio",
        )
        self._task.succeeded.connect(self._on_succeeded)
        self._task.failed.connect(self.failed)
        self._task.finished.connect(self._on_finished)

    def start(self) -> None:
        self._task.start()

    def _on_succeeded(self, result: object) -> None:
        if not isinstance(result, int) or isinstance(result, bool) or result < 1:
            self.failed.emit(
                DocumentError("Participant history returned an invalid session number.")
            )
            return
        self._session_number = result

    def _on_finished(self) -> None:
        session_number = (
            None if update_lifecycle().is_shutting_down else self._session_number
        )
        if session_number is not None and session_number > 1:
            if not self._allow_repeated_sessions:
                QMessageBox.warning(
                    self._parent_widget,
                    "Participant Already Used",
                    f"Participant {self._participant_number} already has session data. "
                    "Previous data is preserved. To record another visit, enable "
                    "Allow repeat visits in Setup > Session, then launch again.",
                )
                session_number = None
            else:
                dialog = ParticipantSessionConfirmationDialog(
                    self._participant_number, session_number, self._parent_widget,
                )
                if dialog.exec() != int(QDialog.DialogCode.Accepted):
                    session_number = None
        # The modal or either signal handler can process the owner's destruction.
        if not isValid(self):
            return
        self.finished.emit()
        if not isValid(self):
            return
        if session_number is not None and not update_lifecycle().is_shutting_down:
            self.confirmed.emit(session_number)
        if isValid(self):
            self.deleteLater()


class ParticipantNumberDialog(QDialog):
    """Collect launch details or test the questionnaire from Setup."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        manual_removed_electrodes: Mapping[str, Sequence[str]] | None = None,
        demographics_questions: Sequence[DemographicsQuestion] | None = None,
        preview: bool = False,
        rehearsal: bool = False,
    ) -> None:
        super().__init__(parent)
        self._preview = preview
        self._rehearsal = rehearsal
        self._saved_manual_removed_electrodes = {
            key: tuple(value)
            for key, value in (manual_removed_electrodes or {}).items()
        }
        self.setWindowTitle("Demographics Preview" if preview else "Participant Information")
        if rehearsal:
            self.setWindowTitle("Demographics — Test Mode")
        self.setModal(True)
        self.setMinimumSize(600, 360)
        self.resize(600, 360)
        prompt_width = 200

        self._demographics_questions = tuple(
            question.model_copy(deep=True)
            for question in (
                default_demographics_questions()
                if demographics_questions is None else demographics_questions
            )
        )
        self.participant_number_edit = QLineEdit(self)
        self.participant_number_edit.setObjectName("participant_number_edit")
        self.participant_number_edit.setPlaceholderText("Digits only (for example, 0012)")
        self.participant_number_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.demographics_scroll = DemographicsForm(
            self._demographics_questions, self, prompt_width=prompt_width,
        )
        self.demographics_scroll.setVisible(bool(self._demographics_questions))

        self.demographics_error = QLabel(self)
        self.demographics_error.setObjectName("participant_demographics_error")
        self.demographics_error.setTextFormat(Qt.TextFormat.PlainText)
        self.demographics_error.setWordWrap(True)
        self.demographics_error.setMinimumWidth(1)
        self.demographics_error.hide()
        self.demographics_scroll.changed.connect(self.demographics_error.hide)

        self.manual_removed_electrodes_edit = QLineEdit(self)
        self.manual_removed_electrodes_edit.setObjectName(
            "participant_manual_removed_electrodes_edit"
        )
        self.manual_removed_electrodes_edit.setPlaceholderText(
            "Input manually removed electrodes (optional)"
        )
        placeholder_width = (
            self.manual_removed_electrodes_edit.fontMetrics().horizontalAdvance(
                self.manual_removed_electrodes_edit.placeholderText()
            )
        )
        self.manual_removed_electrodes_edit.setMinimumWidth(placeholder_width + 32)
        self.manual_removed_electrodes_edit.setToolTip(
            "List electrodes removed or unplugged before recording.\n"
            "Separate labels with commas, for example FT7, P9, Oz."
        )
        self.manual_removed_electrodes_edit.setClearButtonEnabled(True)
        self.manual_removed_electrodes_edit.setLayoutDirection(
            Qt.LayoutDirection.LeftToRight
        )

        identity_form = QFormLayout()
        identity_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        participant_number_label = QLabel("Participant Number", self)
        participant_number_label.setFixedWidth(prompt_width)
        participant_number_label.setBuddy(self.participant_number_edit)
        identity_form.addRow(participant_number_label, self.participant_number_edit)
        self.manual_removed_electrodes_label = QLabel(
            "Manually Removed Electrodes",
            self,
        )
        self.manual_removed_electrodes_label.setObjectName(
            "participant_manual_removed_electrodes_label"
        )
        self.manual_removed_electrodes_label.setBuddy(
            self.manual_removed_electrodes_edit
        )

        self.button_box = QDialogButtonBox(parent=self)
        self.button_box.setObjectName("participant_number_button_box")
        if preview:
            self.button_box.setStandardButtons(QDialogButtonBox.StandardButton.Close)
            if self._demographics_questions:
                check = self.button_box.addButton(
                    "Check responses", QDialogButtonBox.ButtonRole.ApplyRole,
                )
                check.setObjectName("demographics_preview_check_button")
                check.clicked.connect(self.accept)
                check.setDefault(True)
                mark_primary_action(check)
        else:
            self.button_box.setStandardButtons(
                QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            )
            if rehearsal:
                launch = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
                launch.setText("Launch Test")
                mark_primary_action(launch)
            self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(identity_form)
        layout.addWidget(self.demographics_scroll, 1)
        layout.addWidget(self.demographics_error)
        layout.addWidget(self.manual_removed_electrodes_label)
        layout.addWidget(self.manual_removed_electrodes_edit)
        if not (preview or rehearsal):
            stop_hint = QLabel("Press Escape during recording to stop. Review Interrupted Sessions "
                               "before continuing.", self)
            stop_hint.setWordWrap(True)
            layout.addWidget(stop_hint)
        layout.addWidget(self.button_box)
        if preview or rehearsal:
            participant_number_label.hide()
            self.participant_number_edit.hide()
            self.manual_removed_electrodes_label.hide()
            self.manual_removed_electrodes_edit.hide()
            if not self._demographics_questions:
                layout.insertWidget(0, QLabel("This questionnaire has no questions.", self))
                layout.insertStretch(1)
        else:
            self.participant_number_edit.setFocus()
        apply_dialog_theme(self)

        self.participant_number_edit.textChanged.connect(
            self._prefill_manual_removed_electrodes
        )

    @property
    def participant_number(self) -> str:
        """Return the trimmed participant number value."""

        return self.participant_number_edit.text().strip()

    @property
    def participant_metadata(self) -> ParticipantMetadata:
        """Return validated launch-time participant metadata."""

        if self._rehearsal:
            raise RuntimeError("Test Mode does not collect participant metadata.")
        return collect_demographics(
            self._demographics_questions,
            self.demographics_scroll.answers(),
            manual_removed_electrodes=self.manual_removed_electrodes,
        )

    @property
    def manual_removed_electrodes(self) -> tuple[str, ...]:
        """Return normalized manually removed electrode labels."""

        return tuple(
            normalize_manual_removed_electrodes(
                self.manual_removed_electrodes_edit.text()
            )
        )

    @property
    def participant_details(self) -> ParticipantLaunchDetails:
        """Return the full participant details captured by the dialog."""

        return ParticipantLaunchDetails(
            participant_number=self.participant_number,
            participant_metadata=self.participant_metadata,
            manual_removed_electrodes=self.manual_removed_electrodes,
        )

    def _prefill_manual_removed_electrodes(self, participant_number: str) -> None:
        saved = self._saved_manual_removed_electrodes.get(participant_number.strip(), ())
        self.manual_removed_electrodes_edit.setText(", ".join(saved))

    def accept(self) -> None:
        if self._rehearsal:
            if self._validate_demographics():
                super().accept()
            return
        if self._preview:
            if self._validate_demographics():
                self.demographics_error.setText("Responses are valid.")
                self.demographics_error.setToolTip("")
                self.demographics_error.show()
            return
        participant_number = self.participant_number
        if not participant_number:
            QMessageBox.warning(
                self,
                "Participant Number Required",
                "Enter a participant number to launch the session.",
            )
            self.participant_number_edit.setFocus()
            return
        if not participant_number.isdigit():
            QMessageBox.warning(
                self,
                "Invalid Participant Number",
                "Participant number must contain digits only.",
            )
            self.participant_number_edit.setFocus()
            self.participant_number_edit.selectAll()
            return
        if not self._validate_demographics():
            return
        signals_were_blocked = self.participant_number_edit.blockSignals(True)
        try:
            self.participant_number_edit.setText(participant_number)
        finally:
            self.participant_number_edit.blockSignals(signals_were_blocked)
        super().accept()

    def _validate_demographics(self) -> bool:
        try:
            if self._rehearsal:
                # Validate in place. Never construct answer snapshots for a test run.
                answers = self.demographics_scroll.answers()
                for question in self._demographics_questions:
                    question.validate_answer(answers.get(question.id))
            else:
                _ = self.participant_metadata
        except DemographicsResponseError as error:
            self.demographics_error.setText(str(error))
            self.demographics_error.setToolTip(f"<p>{escape(str(error))}</p>")
            self.demographics_error.show()
            layout = self.layout()
            assert layout is not None
            layout.activate()
            self.demographics_scroll.focus_answer(error.question_id)
            return False
        return True


class BioSemiRecordingConfirmationDialog(QDialog):
    """Remind the operator to start EEG recording before runtime launch."""

    CONFIRMATION_WORD = "confirmed"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("biosemi_recording_confirmation_dialog")
        self.setWindowTitle("Recording Reminder")
        self.setModal(True)
        self.setMinimumSize(520, 240)
        self.resize(640, 260)

        self.prompt_label = QLabel(
            "Please ensure that you've started recording EEG data before continuing. "
            "Type 'Confirmed' to continue.",
            self,
        )
        self.prompt_label.setObjectName("biosemi_recording_confirmation_prompt")
        self.prompt_label.setWordWrap(True)

        self.confirmation_edit = QLineEdit(self)
        self.confirmation_edit.setObjectName("biosemi_recording_confirmation_edit")
        self.confirmation_edit.setPlaceholderText("Type Confirmed to continue")
        self.confirmation_edit.setFocus()

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        self.button_box.setObjectName("biosemi_recording_confirmation_button_box")
        self.continue_button = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        self.continue_button.setObjectName("biosemi_recording_confirmation_continue_button")
        self.continue_button.setText("Continue")
        self.continue_button.setEnabled(False)
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        self.confirmation_edit.textChanged.connect(self._refresh_continue_enabled)

        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.addWidget(self.prompt_label)
        layout.addWidget(self.confirmation_edit)
        layout.addWidget(self.button_box)

    def accept(self) -> None:
        if not self._confirmation_matches():
            self.confirmation_edit.setFocus()
            return
        super().accept()

    def _refresh_continue_enabled(self) -> None:
        self.continue_button.setEnabled(self._confirmation_matches())

    def _confirmation_matches(self) -> bool:
        return (
            self.confirmation_edit.text().strip().casefold()
            == self.CONFIRMATION_WORD
        )


class BrainVisionRecordingReminderDialog(QDialog):
    """Confirm that the recorder timestamps the start of the trigger pulse."""

    def __init__(
        self, parent: QWidget | None = None, *, uses_usb: bool, uses_recorder_2: bool,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Confirm BrainVision markers")
        self.setModal(True)
        self.setMinimumSize(480, 200)
        self.resize(520, 210)

        recorder = "BrainVision Recorder 2" if uses_recorder_2 else "BrainVision Recorder"
        self.prompt_label = QLabel(
            f"Confirm that {recorder} is set to mark the start of each trigger pulse.",
            self,
        )
        self.prompt_label.setWordWrap(True)
        mark_text_role(self.prompt_label, "body")

        guidance = "Start saving the EEG recording before continuing."
        if uses_usb:
            guidance += " Quit TriggerBox Test IO and Configuration to free the COM port."
        self.recording_note = QLabel(guidance, self)
        self.recording_note.setWordWrap(True)
        mark_text_role(self.recording_note, "supporting")

        self.guide_link = QLabel(self)
        set_action_link_text(
            self.guide_link, "Brain Products trigger setup guide",
            target=_BRAINVISION_TRIGGER_GUIDE,
        )
        self.guide_link.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
        )
        self.guide_link.setOpenExternalLinks(True)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        self.continue_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.continue_button.setText("Confirm and continue")
        self.continue_button.setAutoDefault(False)
        mark_primary_action(self.continue_button)
        self.cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        self.cancel_button.setDefault(True)
        self.cancel_button.setFocus()
        mark_secondary_action(self.cancel_button)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(10)
        layout.addWidget(self.prompt_label)
        layout.addWidget(self.recording_note)
        layout.addWidget(self.guide_link)
        layout.addStretch(1)
        layout.addWidget(buttons)
        apply_dialog_theme(self)


def confirm_brainvision_recording(
    parent: QWidget, backend: str, *, amplifier: object = None,
) -> bool:
    """Prompt only for an effective BrainVision backend, after launch validation."""
    if backend not in ("brainproducts_triggerbox", "brainproducts_parallel"):
        return True
    dialog = BrainVisionRecordingReminderDialog(
        parent,
        uses_usb=backend == "brainproducts_triggerbox",
        uses_recorder_2=backend == "brainproducts_parallel" or amplifier == "actichamp",
    )
    return dialog.exec() == int(QDialog.DialogCode.Accepted)


class TestModeLaunchConfirmationDialog(QDialog):
    """Require explicit acknowledgement of experiment test-mode limitations."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        conditions: Sequence[tuple[str, str]] = (),
        rehearse_demographics: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("test_mode_launch_confirmation_dialog")
        self.setWindowTitle("Confirm Experiment Test Launch")
        self.setModal(True)
        self.setMinimumSize(700, 380)
        self.resize(700, 380)

        prompt = (
            "Experiment Test Mode is enabled. This launch verifies experiment setup "
            "and behavior without lab hardware. Serial-port validation and output, the "
            "recording reminder and connected-display refresh verification are disabled. "
            "The run uses reserved test ID 0. "
            "Fullscreen presentation, compiled timing and asset validation, "
            "runtime timing QC, condition tasks, and normal test outputs remain enabled. "
            "Choose the full session or one condition for this launch."
        )
        if sys.platform == "darwin":
            prompt = (
                "Mac Experiment Test Mode verifies setup and behavior without lab hardware, "
                "using reserved test ID 0. It checks display refresh, compiled timing and "
                "assets, and retains runtime timing QC, condition tasks and test outputs. "
                "Presentation fills the desktop without capturing the display. Keyboard "
                "input is limited to the experiment window and is not acquisition-qualified. "
                "Press Escape to abort; Command+Tab can return to Studio. "
                "Choose the full session or one condition for this launch."
            )
        if not rehearse_demographics and sys.platform != "darwin":
            prompt += " This launch skips participant information collection."
        self.prompt_label = QLabel(prompt, self)
        self.prompt_label.setObjectName("test_mode_launch_confirmation_prompt")
        self.prompt_label.setWordWrap(True)

        self.condition_combo = QComboBox(self)
        self.condition_combo.setObjectName("test_mode_condition_combo")
        self.condition_combo.addItem("All conditions (current behavior)", None)
        for condition_number, (condition_id, condition_name) in enumerate(
            conditions,
            start=1,
        ):
            label = f"Condition {condition_number}: {condition_name}"
            self.condition_combo.addItem(label, condition_id)
            item_index = self.condition_combo.count() - 1
            self.condition_combo.setItemData(
                item_index,
                label,
                Qt.ItemDataRole.ToolTipRole,
            )
        self.condition_combo.currentIndexChanged.connect(
            self._refresh_condition_tooltip
        )
        self._refresh_condition_tooltip(self.condition_combo.currentIndex())

        condition_form = QFormLayout()
        condition_form.setContentsMargins(0, 0, 0, 0)
        condition_form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
        )
        condition_form.addRow("Condition to run", self.condition_combo)

        self.acknowledgement_checkbox = QCheckBox(
            "I understand this is a non-participant test launch.",
            self,
        )
        self.acknowledgement_checkbox.setObjectName("test_mode_launch_acknowledgement_checkbox")

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        self.button_box.setObjectName("test_mode_launch_confirmation_button_box")
        self.launch_button = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        self.launch_button.setObjectName("test_mode_launch_confirmation_continue_button")
        self.launch_button.setText(
            "Continue to questionnaire" if rehearse_demographics else "Launch Test"
        )
        self.launch_button.setEnabled(False)
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        self.acknowledgement_checkbox.toggled.connect(self.launch_button.setEnabled)

        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.addWidget(self.prompt_label)
        layout.addLayout(condition_form)
        layout.addWidget(self.acknowledgement_checkbox)
        layout.addWidget(self.button_box)

    @property
    def selected_condition_ids(self) -> tuple[str, ...] | None:
        """Return the selected condition scope, or ``None`` for the full session."""

        condition_id = self.condition_combo.currentData()
        if condition_id is None:
            return None
        return (str(condition_id),)

    def _refresh_condition_tooltip(self, _index: int) -> None:
        self.condition_combo.setToolTip(self.condition_combo.currentText())

    def accept(self) -> None:
        if not self.acknowledgement_checkbox.isChecked():
            self.acknowledgement_checkbox.setFocus()
            return
        super().accept()


def confirm_test_mode_launch(
    parent: QWidget, document: ProjectDocument,
) -> TestModeLaunchSelection | None:
    """Return only the test scope, even when rehearsing the questionnaire."""
    questions = document.project.demographics_questions if document.show_test_demographics else []
    confirmation = TestModeLaunchConfirmationDialog(
        parent,
        conditions=[(c.condition_id, c.name) for c in document.ordered_conditions()],
        rehearse_demographics=bool(questions),
    )
    try:
        if confirmation.exec() != int(QDialog.DialogCode.Accepted):
            return None
        selection = TestModeLaunchSelection(confirmation.selected_condition_ids)
    finally:
        confirmation.deleteLater()

    if questions:
        rehearsal = ParticipantNumberDialog(
            parent, demographics_questions=questions, rehearsal=True,
        )
        try:
            if rehearsal.exec() != int(QDialog.DialogCode.Accepted):
                return None
        finally:
            rehearsal.deleteLater()
    return selection


def _coerce_participant_launch_details(
    value: str | ParticipantLaunchDetails | None,
) -> ParticipantLaunchDetails | None:
    if value is None:
        return None
    if isinstance(value, ParticipantLaunchDetails):
        return value
    return ParticipantLaunchDetails(participant_number=value.strip())


def _participant_metadata_summary_lines(metadata: ParticipantMetadata) -> list[str]:
    if metadata.is_empty:
        return []
    lines: list[str] = []
    if metadata.age is not None:
        lines.append(f"Participant Age: {metadata.age}")
    if metadata.sex is not None:
        lines.append(f"Participant Sex: {metadata.sex}")
    if metadata.handedness is not None:
        lines.append(f"Participant Handedness: {metadata.handedness}")
    if metadata.colorblind is not None:
        colorblind_label = "Yes" if metadata.colorblind else "No"
        lines.append(f"Participant Colorblind: {colorblind_label}")
    return lines


class RunPage(QWidget):
    """Session compile and launch page with detailed runtime diagnostics."""

    session_completed = Signal()
    launch_finished = Signal()

    def __init__(
        self,
        document: ProjectDocument,
        *,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._document = document
        self._launch_gate: Callable[[Callable[[], None]], None] | None = None
        self._active_launch_task: ProgressTask | None = None
        self._active_launch_participant_number: str | None = None
        self._active_participant_session_check: ParticipantSessionCheckTask | None = None
        self._last_run_output_dir: str | None = None

        self.runtime_settings_editor = DisplaySettingsEditor(
            document,
            show_heading=True,
            parent=self,
        )
        self.refresh_hz_combo = self.runtime_settings_editor.refresh_hz_combo
        self.runtime_background_color_combo = (
            self.runtime_settings_editor.runtime_background_color_combo
        )
        self.runtime_background_scope_label = (
            self.runtime_settings_editor.runtime_background_scope_label
        )

        self.launch_button = QPushButton("Launch Experiment", self)
        self.launch_button.setObjectName("launch_session_button")
        mark_launch_action(self.launch_button)
        self.launch_button.setToolTip("Run fullscreen display and timing checks before playback.")
        self.launch_button.setMinimumHeight(42)
        self.launch_button.clicked.connect(self.launch_session)
        self.compile_button = QPushButton("Preview Session Plan", self)
        self.compile_button.setObjectName("compile_session_button")
        self.compile_button.setToolTip("Check the order and timing without starting a session.")
        self.compile_button.clicked.connect(self.compile_session)
        mark_secondary_action(self.compile_button)

        controls_card = SectionCard(
            title="Run Controls",
            object_name="run_controls_card",
            framed=False,
            parent=self,
        )
        controls_card.card_layout.setContentsMargins(0, 0, 0, 0)
        controls_card.card_layout.setSpacing(8)
        controls_card.body_layout.setSpacing(8)
        self.recording_summary = QLabel(self)
        self.recording_summary.setObjectName("run_recording_summary")
        mark_text_role(self.recording_summary, "supporting")
        self.recording_summary.setWordWrap(True)
        controls_card.body_layout.addWidget(self.recording_summary)
        self.companion_status = QLabel(self)
        self.companion_status.setWordWrap(True)
        self.companion_status.setTextFormat(Qt.TextFormat.PlainText)
        self.companion_status.hide()
        self._document.companion.changed.connect(self._refresh_companion)
        controls_card.body_layout.addWidget(self.launch_button)
        controls_card.body_layout.addWidget(self.companion_status)
        controls_card.body_layout.addWidget(self.compile_button)

        self.summary_text = QPlainTextEdit(self)
        self.summary_text.setObjectName("session_summary_text")
        self.summary_text.setAccessibleName("Session details")
        self.summary_text.setReadOnly(True)
        self.summary_text.setMaximumBlockCount(500)
        self.summary_text.setPlaceholderText("No session preview yet.")

        summary_card = SectionCard(
            title="Session Details",
            object_name="run_summary_card",
            framed=False,
            parent=self,
        )
        summary_card.card_layout.setContentsMargins(0, 8, 0, 0)
        summary_card.card_layout.setSpacing(8)
        summary_card.body_layout.setSpacing(8)
        summary_card.body_layout.addWidget(self.summary_text)
        self.open_run_folder_button = QPushButton("Open Folder", summary_card)
        self.open_run_folder_button.setObjectName("run_open_folder_button")
        self.open_run_folder_button.clicked.connect(self._open_run_folder)
        mark_secondary_action(self.open_run_folder_button)
        self.copy_run_folder_button = ActionFeedbackButton(
            "Copy Folder Path", "Copied", summary_card,
        )
        self.copy_run_folder_button.setObjectName("run_copy_folder_button")
        self.copy_run_folder_button.clicked.connect(self._copy_run_folder)
        mark_secondary_action(self.copy_run_folder_button)
        run_action_row = QHBoxLayout()
        run_action_row.addStretch(1)
        run_action_row.addWidget(self.open_run_folder_button)
        run_action_row.addWidget(self.copy_run_folder_button)
        summary_card.body_layout.addLayout(run_action_row)

        self.readiness_badge = StatusBadgeLabel("Setup Required", self, inline=True)
        self.readiness_badge.setObjectName("run_readiness_badge")

        self.readiness_summary_value = QLabel(self)
        self.readiness_summary_value.setObjectName("run_readiness_summary_value")
        mark_text_role(self.readiness_summary_value, "supporting")
        self.readiness_summary_value.setTextFormat(Qt.TextFormat.PlainText)
        self.readiness_summary_value.setWordWrap(True)

        self.readiness_checklist = QListWidget(self)
        self.readiness_checklist.setObjectName("run_readiness_checklist")
        self.readiness_checklist.setAccessibleName("Launch readiness checks")
        _configure_read_only_list(self.readiness_checklist)
        self.readiness_checklist.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        readiness_card = SectionCard(
            title="Launch Readiness",
            object_name="run_readiness_card",
            framed=False,
            parent=self,
        )
        readiness_card.card_layout.setContentsMargins(0, 0, 0, 0)
        readiness_card.card_layout.setSpacing(8)
        readiness_card.body_layout.setSpacing(8)
        readiness_card.body_layout.addWidget(self.readiness_badge)
        readiness_card.body_layout.addWidget(self.readiness_summary_value)
        readiness_card.body_layout.addWidget(self.readiness_checklist, 1)

        self.shell = NonHomePageShell(
            title="Run",
            subtitle="",
            layout_mode="three_column",
            width_preset="medium",
            align_header_to_content=True,
            parent=self,
        )
        self.shell.set_content_spacing(24)
        self.shell.set_column_stretches(4, 3, 3)
        self.shell.add_column_widget(0, self.runtime_settings_editor)
        self.shell.add_column_widget(1, readiness_card, stretch=1)
        self.shell.add_column_widget(2, controls_card)
        self.shell.add_column_widget(2, summary_card, stretch=1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.shell)

        self._refresh_pending = False
        self._document.project_changed.connect(self._refresh_after_document_update)
        self._document.session_plan_changed.connect(self._refresh_summary_after_document_update)
        self._refresh_run_output_actions()
        self.refresh()

    def current_refresh_hz(self) -> float:
        return self.runtime_settings_editor.current_refresh_hz()

    def _status_report(self) -> LauncherReadinessReport:
        return _launcher_readiness_report(
            self._document,
            refresh_hz=self.current_refresh_hz(),
        )

    def _refresh_after_document_update(self) -> None:
        if not self.isVisible():
            self._refresh_pending = True
            return
        self.refresh()

    def _refresh_summary_after_document_update(self) -> None:
        if not self.isVisible():
            self._refresh_pending = True
            return
        self._refresh_summary()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        if self._refresh_pending:
            self.refresh()
        super().showEvent(event)

    def refresh(self) -> None:
        self._refresh_pending = False
        self.runtime_settings_editor.refresh()
        self._refresh_summary()

    def compile_session(self) -> None:
        try:
            session_plan = self._document.compile_session(refresh_hz=self.current_refresh_hz())
        except Exception as error:
            _show_runtime_error_dialog(self, "Compile Error", error)
            return
        self._set_summary(session_plan)

    def preflight_session(self) -> None:
        if not self.is_launch_busy():
            choose_experiment_display(self, self._check_preflight_display_refresh)

    def _check_preflight_display_refresh(self, display_device_name: str | None) -> None:
        check_windows_refresh(
            self, self._preflight_after_refresh_check, display_device_name=display_device_name,
        )

    def _preflight_after_refresh_check(self) -> None:
        try:
            session_plan = self._document.preflight_session(refresh_hz=self.current_refresh_hz())
        except Exception as error:
            _show_runtime_error_dialog(self, "Preflight Error", error)
            return
        status = (
            "Project checks passed. Local testing skips refresh verification."
            if sys.platform == "win32" and self._document.local_testing_enabled
            else "Project checks passed. Display timing is checked at launch."
        )
        self._set_summary(session_plan, extra_lines=[status])

    def launch_session(self) -> None:
        if self.is_launch_busy():
            return
        blocker = self._document.companion_blocker()
        if blocker:
            QMessageBox.warning(self, "Recording not verified", blocker)
            return
        try:
            self._document.check_setup_lock_for_launch()
            self._document.check_collection_open()
        except Exception as error:
            _show_runtime_error_dialog(self, "Launch Blocked", error)
            return
        choose_experiment_display(self, self._check_launch_display_refresh)

    def _check_launch_display_refresh(self, display_device_name: str | None) -> None:
        check_windows_refresh(
            self, lambda: self._launch_after_refresh_check(display_device_name),
            display_device_name=display_device_name,
        )

    def _launch_after_refresh_check(self, display_device_name: str | None = None) -> None:
        if self.is_launch_busy():
            return
        try:
            if not configure_brainproducts_for_launch(self, self._document):
                return
            self._document.validate_recording_launch()
            refresh_hz = self.current_refresh_hz()
            local_display = None
            if sys.platform == "darwin":
                from fpvs_studio.gui.local_test_display_dialog import confirm_local_test_display

                local_display = confirm_local_test_display(
                    self._document, self, **selected_display_options(display_device_name),
                )
                if local_display is None:
                    return
                assert local_display.preferred_refresh_hz is not None
                refresh_hz = float(local_display.preferred_refresh_hz)
            if local_display is None:
                validation = self._document.validation_report(refresh_hz=refresh_hz)
                if not validation.is_valid:
                    raise DocumentError(format_validation_report(validation))
        except Exception as error:
            _show_runtime_error_dialog(self, "Launch Blocked", error)
            return

        participant_details = self._collect_launch_participant_details()
        if participant_details is None:
            return
        if self._document.experiment_test_mode_enabled:
            self._launch_participant_session(
                participant_details, refresh_hz, None, local_display=local_display,
                **selected_display_options(display_device_name),
            )
            return
        participant_number = participant_details.participant_number
        check = ParticipantSessionCheckTask(
            parent_widget=self,
            participant_number=participant_number,
            allow_repeated_sessions=self._document.project.settings.allow_repeated_participant_sessions,
            callback=lambda: self._document.next_participant_session_number(participant_number),
            task_factory=ProgressTask,
            dialog_factory=_compat_progress_dialog,
        )
        self._active_participant_session_check = check
        self._update_launch_buttons()
        check.failed.connect(
            lambda error: _show_runtime_error_dialog(
                self, "Launch Blocked", _coerce_exception(error),
            )
        )
        check.finished.connect(self._on_participant_session_check_finished)
        check.confirmed.connect(
            lambda number: self._launch_participant_session(
                participant_details, refresh_hz, number, local_display=local_display,
                **selected_display_options(display_device_name),
            )
        )
        check.start()

    def _on_participant_session_check_finished(self) -> None:
        self._active_participant_session_check = None
        self._update_launch_buttons()

    def _launch_participant_session(
        self, participant_details: ParticipantLaunchDetails, refresh_hz: float,
        participant_session_number: int | None,
        *, local_display: DisplaySettings | None = None,
        display_device_name: str | None = None,
    ) -> None:
        try:
            prepared = prepare_participant_launch(
                self._document, participant_details, refresh_hz, participant_session_number,
                local_display=local_display, display_device_name=display_device_name,
                owner_alive=lambda: isValid(self),
            )
            plan = prepared.session_plan
            visit = check_gamepads(self, bool(plan and gamepad_run_indices(plan)))
            if visit is None or not isValid(self):
                return
        except Exception as error:
            if isValid(self):
                _show_runtime_error_dialog(self, "Launch Blocked", error)
            return
        if not confirm_brainvision_recording(
            self, prepared.recording_backend,
            amplifier=self._document.recording_configuration.get("brainproducts_amplifier"),
        ):
            return
        if prepared.session_plan is not None:
            self._set_summary(
                prepared.session_plan,
                extra_lines=[
                    "Status: launch checks queued.",
                    *([f"Participant Session: {participant_session_number}"]
                      if participant_session_number is not None else []),
                ],
            )
        if (
            self._document.require_biosemi_recording_confirmation
            and not self._confirm_biosemi_recording_started()
        ):
            return

        self._active_launch_participant_number = participant_details.participant_number
        self._last_run_output_dir = None
        self._refresh_run_output_actions()
        task = ProgressTask(
            parent_widget=self,
            label="Launching experiment: Please wait",
            callback=checked_launch(prepared.launch, visit),
            dialog_factory=_compat_progress_dialog,
            window_title="FPVS Studio",
            persistent_thread=True,
            image_progress=self._document.image_preparation_progress,
        )
        self._active_launch_task = task
        self._update_launch_buttons()
        task.succeeded.connect(self._on_launch_succeeded)
        task.failed.connect(self._on_launch_failed)
        task.finished.connect(self._on_launch_finished)
        if self._launch_gate is None:
            task.start()
        else:
            self._launch_gate(task.start)

    def set_launch_gate(self, callback: Callable[[Callable[[], None]], None]) -> None:
        self._launch_gate = callback

    def _on_launch_succeeded(self, result: object) -> None:
        if not isinstance(result, LaunchTaskResult):
            _show_runtime_error_dialog(
                self,
                "Launch Error",
                RuntimeError("Runtime launch returned an unexpected result."),
            )
            return
        participant_number = self._active_launch_participant_number
        if participant_number is None:
            return
        if result.session_plan.randomization_seeds is not None:
            self._document.finish_participant_randomization(
                participant_number=participant_number,
                resolved_seeds=result.session_plan.randomization_seeds,
            )
        self._apply_launch_summary(result.session_plan, participant_number, result.summary)
        self.session_completed.emit()

    def _on_launch_failed(self, error: object) -> None:
        _show_runtime_error_dialog(self, "Launch Error", _coerce_exception(error))

    def _on_launch_finished(self) -> None:
        self._active_launch_task = None
        self._active_launch_participant_number = None
        self._update_launch_buttons()
        self.launch_finished.emit()

    def _refresh_companion(self) -> None:
        required = self._document.companion_required
        show_status = required and not self._document.companion.playing
        blocker = self._document.companion_blocker() if required else ""
        if hasattr(self, "_base_launch_badge"):
            state, label = self._base_launch_badge
            if show_status and blocker and self._launch_available:
                state, label = "warning", "Waiting for recording"
            self.readiness_badge.set_state(state, label)
        self.companion_status.setVisible(show_status)
        if show_status:
            emphasized = self._document.companion_family == "biosemi" and bool(blocker)
            mark_text_role(self.companion_status, "sectionTitle" if emphasized else "body",
                           refresh=True)
            self.companion_status.setText(self._document.companion_launch_notice(blocker))
        self.launch_button.setEnabled(getattr(self, "_launch_available", False) and not blocker)

    def _update_launch_buttons(
        self,
        status_report: LauncherReadinessReport | None = None,
    ) -> None:
        is_busy = self.is_launch_busy()
        if status_report is None:
            status_report = self._status_report()
        launch_ready = (
            status_report.badge_state == "ready"
            or status_report.status_label == "Check Local Display"
            or status_report.status_label == "Validation Issues"
        )
        self._base_launch_badge = status_report.badge_state, status_report.status_label
        self.compile_button.setEnabled(not is_busy)
        self._launch_available = not is_busy and launch_ready
        self._refresh_companion()

    def is_launch_busy(self) -> bool:
        """Keep the owning window alive during participant checks and playback."""

        return (
            self._active_launch_task is not None
            or self._active_participant_session_check is not None
        )

    def _apply_launch_summary(
        self,
        session_plan: SessionPlan,
        participant_number: str,
        summary: LaunchSummary,
    ) -> None:
        pending = launch_notice(summary.warnings)
        output_line = (
            f"Output Dir: {summary.output_dir}"
            if summary.output_dir
            else "Results: logs/participant_summary.xlsx"
        )
        self._last_run_output_dir = summary.output_dir
        self._refresh_run_output_actions()
        participant_value = summary.participant_number or participant_number
        participant_metadata_lines = _participant_metadata_summary_lines(
            summary.participant_metadata
        )
        identity_line = (
            f"Launch Mode: Experiment Test (reserved ID {participant_value})"
            if self._document.experiment_test_mode_enabled
            else f"Participant Number: {participant_value}"
        )
        if not self._document.experiment_test_mode_enabled:
            identity_line += f"\nParticipant Session: {summary.participant_session_number}"
        if summary.aborted:
            abort_reason = summary.abort_reason or "No abort reason was provided."
            extra_lines = [
                "Status: runtime launch aborted.",
                identity_line,
                *participant_metadata_lines,
                output_line,
                f"Abort Reason: {abort_reason}",
                (
                    "Completed Conditions: "
                    f"{summary.completed_condition_count}/{summary.total_condition_count}"
                ),
            ]
            self._set_summary(session_plan, extra_lines=extra_lines)
            QMessageBox.warning(
                self,
                "Launch Aborted",
                "The experiment aborted.\n\n"
                f"Reason: {abort_reason}\n"
                "Completed Conditions: "
                f"{summary.completed_condition_count}/{summary.total_condition_count}\n"
                f"{output_line}\n\n"
                + ("Review remaining conditions in View > Interrupted Sessions.\n"
                   if not self._document.local_testing_enabled else "")
                + "Review saved results with View > Open Participant Results Workbook."
                + pending,
            )
            return
        extra_lines = [
            "Status: runtime launch completed.",
            identity_line,
            *participant_metadata_lines,
            output_line,
        ]
        self._set_summary(session_plan, extra_lines=extra_lines)
        QMessageBox.information(
            self,
            "Launch Complete",
            "The experiment finished. "
            "Choose View > Open Participant Results Workbook for demographics, "
            "fixation accuracy, reaction times and task answers." + pending,
        )

    def _prompt_participant_number(self) -> str | ParticipantLaunchDetails | None:
        dialog = ParticipantNumberDialog(
            self,
            manual_removed_electrodes=self._document.project.manual_removed_electrodes,
            demographics_questions=self._document.project.demographics_questions,
        )
        if self._document.attentional_blink_pilot_mode_enabled:
            dialog.setWindowTitle("Pilot Study — Participant Details (No EEG Hardware)")
        if dialog.exec() != int(QDialog.DialogCode.Accepted):
            return None
        return dialog.participant_details

    def _confirm_biosemi_recording_started(self) -> bool:
        dialog = BioSemiRecordingConfirmationDialog(self)
        return dialog.exec() == int(QDialog.DialogCode.Accepted)

    def _confirm_test_mode_launch(self) -> TestModeLaunchSelection | None:
        return confirm_test_mode_launch(self, self._document)

    def _collect_launch_participant_details(self) -> ParticipantLaunchDetails | None:
        if self._document.experiment_test_mode_enabled:
            selection = self._confirm_test_mode_launch()
            if selection is None:
                return None
            return ParticipantLaunchDetails(
                participant_number=TEST_MODE_PARTICIPANT_NUMBER,
                selected_condition_ids=selection.selected_condition_ids,
            )
        return _coerce_participant_launch_details(self._prompt_participant_number())

    def _refresh_summary(self) -> None:
        session_plan = self._document.last_session_plan
        if session_plan is not None:
            self._set_summary(session_plan)
            return
        self._refresh_readiness_panel()
        validation = self._document.validation_report(refresh_hz=self.current_refresh_hz())
        self.summary_text.setPlainText("\n".join(
            f"- {issue.message}" for issue in validation.issues
        ))

    def _refresh_readiness_panel(self) -> None:
        self.recording_summary.setText(self._document.recording_setup_summary())
        report = self._status_report()
        self.readiness_badge.set_state(report.badge_state, report.status_label)
        self.readiness_summary_value.setText(report.status_summary)
        self.readiness_summary_value.setVisible(report.badge_state != "ready")
        _set_list_items(self.readiness_checklist, report.readiness_items)
        self.readiness_checklist.setVisible(bool(report.readiness_items))
        self._update_launch_buttons(report)

    def _set_summary(
        self, session_plan: SessionPlan, *, extra_lines: list[str] | None = None
    ) -> None:
        lines = [
            f"Session ID: {session_plan.session_id}",
            f"Random Order Seed: {session_plan.random_seed}",
            f"Block Count: {session_plan.block_count}",
            f"Run Count: {session_plan.total_runs}",
            f"Refresh (Hz): {session_plan.refresh_hz:.2f}",
            "Condition Start: Press Space to begin",
        ]
        if session_plan.ordering_policy is not None:
            lines.insert(2, "Condition Order: " + (
                "Saved arrangement" if session_plan.ordering_policy in SAVED_ORDERING_POLICIES
                else "Generated from the condition-order seed"
            ))
        lines.append("")
        for block in session_plan.blocks:
            lines.append(f"Block {block.block_index + 1}: " + " -> ".join(block.condition_order))
        if extra_lines:
            lines.extend(["", *extra_lines])
        self.summary_text.setPlainText("\n".join(lines))
        self._refresh_readiness_panel()

    def _refresh_run_output_actions(self) -> None:
        self.copy_run_folder_button.reset_confirmation()
        has_output = bool(self._last_run_output_dir)
        self.open_run_folder_button.setEnabled(has_output)
        self.copy_run_folder_button.setEnabled(has_output)
        self.open_run_folder_button.setVisible(has_output)
        self.copy_run_folder_button.setVisible(has_output)

    def _open_run_folder(self) -> None:
        if self._last_run_output_dir:
            folder_actions.open_folder(self._last_run_output_dir)

    def _copy_run_folder(self) -> None:
        if self._last_run_output_dir:
            QApplication.clipboard().setText(self._last_run_output_dir)
            self.copy_run_folder_button.confirm()
