"""Session-structure authoring widgets for the FPVS Studio GUI."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.enums import ExperimentCategory, InterConditionMode
from fpvs_studio.core.masking import condition_masking
from fpvs_studio.core.randomization import supports_independent_randomization
from fpvs_studio.core.session_ordering import (
    condition_presentation_counts,
    session_presentation_count,
)
from fpvs_studio.gui.components import (
    NonHomePageShell,
    SectionCard,
    configure_setup_form,
)
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.randomization_editor import SESSION_FORM_LABEL_WIDTH, RandomizationEditor
from fpvs_studio.gui.window_helpers import (
    _mixed_presentation_order,
    _prefixed_object_name,
    _set_form_row_visible,
    _show_error_dialog,
    _transition_label,
)

_REPEAT_PARTICIPANT_SESSIONS_TOOLTIP = (
    "Reuse a participant number for later visits. Each visit has separate\n"
    "results and earlier results stay intact.\n\n"
    "Enable before collection to resume stopped visits in Interrupted Sessions.\n"
    "When off, each number can be used only once per project.\n"
    "Condition repeats are unaffected."
)


class SessionStructureEditor(QWidget):
    """Reusable session-structure editor widget."""

    def __init__(
        self,
        document: ProjectDocument,
        *,
        object_name_prefix: str = "",
        title: str = "Session Structure",
        subtitle: str = "Block order and inter-condition flow.",
        framed: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._document = document

        self.block_count_spin = QSpinBox(self)
        self.block_count_spin.setObjectName(
            _prefixed_object_name(object_name_prefix, "block_count_spin")
        )
        self.block_count_spin.setRange(1, 1000)
        self.block_count_spin.valueChanged.connect(self._apply_session_settings)

        self.randomization_editor = RandomizationEditor(document, self)

        self.seed_help_label = QLabel(
            "Randomized",
            self,
        )
        self.seed_help_label.setObjectName(
            _prefixed_object_name(object_name_prefix, "random_order_seed_help_label")
        )
        self.seed_help_label.setWordWrap(True)
        self.seed_help_label.setToolTip("Studio shuffles conditions at each launch.")

        self.presentation_total_label = QLabel(self)
        self.presentation_total_label.setObjectName(
            _prefixed_object_name(object_name_prefix, "presentation_total_label")
        )
        self.presentation_total_label.setWordWrap(True)

        self.inter_condition_mode_combo = QComboBox(self)
        self.inter_condition_mode_combo.setObjectName(
            _prefixed_object_name(object_name_prefix, "inter_condition_mode_combo")
        )
        self.inter_condition_mode_combo.addItem(
            _transition_label(InterConditionMode.MANUAL_CONTINUE),
            userData=InterConditionMode.MANUAL_CONTINUE,
        )
        self.inter_condition_mode_combo.currentIndexChanged.connect(
            self._on_inter_condition_mode_changed
        )

        self.break_seconds_spin = QDoubleSpinBox(self)
        self.break_seconds_spin.setObjectName(
            _prefixed_object_name(object_name_prefix, "inter_condition_break_seconds_spin")
        )
        self.break_seconds_spin.setRange(0.0, 3600.0)
        self.break_seconds_spin.setDecimals(1)
        self.break_seconds_spin.valueChanged.connect(self._apply_session_settings)

        self.start_key_label = QLabel("Space", self)
        self.start_key_label.setObjectName(
            _prefixed_object_name(object_name_prefix, "session_start_key")
        )
        self.start_key_label.setProperty("setupKey", "true")
        self.start_key_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)

        self.show_condition_title_checkbox = QCheckBox(
            "Keep condition names internal during experiment screens",
            self,
        )
        self.show_condition_title_checkbox.setObjectName(
            _prefixed_object_name(object_name_prefix, "show_condition_title_checkbox")
        )
        self.show_condition_title_checkbox.toggled.connect(self._apply_session_settings)

        self.session_layout = QFormLayout()
        self.session_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.session_layout.setHorizontalSpacing(12)
        self.session_layout.setVerticalSpacing(10)
        self.session_layout.addRow(
            self._form_label("Repeats per condition"),
            self.block_count_spin,
        )
        self.session_layout.addRow(self._form_label("Presentations"), self.presentation_total_label)
        self.session_layout.addRow(self._form_label("Condition order"), self.seed_help_label)
        self.session_layout.addRow(self._form_label("Start key"), self.start_key_label)
        self.session_layout.addRow(
            self._form_label("Condition title"),
            self.show_condition_title_checkbox,
        )

        self.repeat_participant_sessions_checkbox = QCheckBox(
            "Allow repeat visits", self,
        )
        self.repeat_participant_sessions_checkbox.setObjectName(
            _prefixed_object_name(
                object_name_prefix, "allow_repeated_participant_sessions_checkbox",
            ),
        )
        self.repeat_participant_sessions_checkbox.setToolTip(_REPEAT_PARTICIPANT_SESSIONS_TOOLTIP)
        self.repeat_participant_sessions_checkbox.setWhatsThis(_REPEAT_PARTICIPANT_SESSIONS_TOOLTIP)
        self.repeat_participant_sessions_checkbox.setAccessibleDescription(
            _REPEAT_PARTICIPANT_SESSIONS_TOOLTIP,
        )
        self.repeat_participant_sessions_checkbox.toggled.connect(
            self._apply_repeat_participant_sessions,
        )
        self.session_layout.addRow(
            self._form_label("Participant visits"), self.repeat_participant_sessions_checkbox,
        )
        configure_setup_form(self.session_layout)
        self.session_layout.setLabelAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        )
        for field in (
            self.block_count_spin, self.presentation_total_label, self.seed_help_label,
            self.start_key_label, self.show_condition_title_checkbox,
            self.repeat_participant_sessions_checkbox,
        ):
            label = self.session_layout.labelForField(field)
            if isinstance(label, QLabel):
                label.setAlignment(self.session_layout.labelAlignment())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        if framed:
            self.session_card: SectionCard | None = SectionCard(
                title=title,
                subtitle=subtitle,
                object_name=_prefixed_object_name(object_name_prefix, "session_structure_card"),
                parent=self,
            )
            self.session_card.card_layout.setContentsMargins(12, 10, 12, 10)
            self.session_card.card_layout.setSpacing(8)
            self.session_card.body_layout.setSpacing(8)
            body = self.session_card.body_layout
            layout.addWidget(self.session_card)
        else:
            self.session_card = None
            body = layout
        body.addWidget(self.randomization_editor)
        body.addLayout(self.session_layout)

        self._document.project_changed.connect(self.refresh)
        self.refresh()

    @staticmethod
    def _form_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setFixedWidth(SESSION_FORM_LABEL_WIDTH)
        label.setWordWrap(True)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return label

    def refresh(self) -> None:
        project = self._document.project
        session = project.settings.session
        ab = project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
        masking = any(condition_masking(project, condition) is not None
                      for condition in project.conditions)
        total = session_presentation_count(project)
        mixed_order = _mixed_presentation_order(project, total) if masking else ""
        count_label = self.session_layout.labelForField(self.block_count_spin)
        assert isinstance(count_label, QLabel)
        count_label.setText(
            "Bursts per SOA" if ab else "Shared repeats" if mixed_order else "Repeats per condition"
        )
        self.block_count_spin.setToolTip(
            "Applies to Masking and to FPVS conditions without a custom count. "
            "Each variant’s catch runs once." if mixed_order else ""
        )
        self.seed_help_label.setText(
            "All bursts shuffled together" if ab else mixed_order if mixed_order else
            "Variant groups shuffled" if masking else
            "Randomized blocks" if session.condition_ordering == "randomized_blocks" else
            "Pooled shuffle · no adjacent same condition"
        )
        self.seed_help_label.setToolTip(
            "Studio shuffles bursts at each launch." if ab else
            "FPVS runs first, then shuffled Masking groups with catch trials." if mixed_order else
            "Masking keeps its variant groups and catch trials." if masking else
            "Each block includes every remaining condition once."
            if session.condition_ordering == "randomized_blocks" else
            "Studio shuffles all presentations together and avoids consecutive repeats.\n"
            "Set each condition’s total in Timing.",
        )
        if session.condition_ordering == "randomized_blocks" and not (ab or masking):
            blocks = max(condition_presentation_counts(project).values(), default=0)
            block_label = "block" if blocks == 1 else "blocks"
            self.presentation_total_label.setText(f"{blocks} {block_label} · {total} total")
            self.presentation_total_label.setToolTip(
                "Each block includes a condition once until it reaches its total.\n"
                "Later blocks may have fewer conditions."
            )
        else:
            self.presentation_total_label.setText(f"{total} total")
            self.presentation_total_label.setToolTip("")
        with QSignalBlocker(self.block_count_spin):
            self.block_count_spin.setValue(session.block_count)
        with QSignalBlocker(self.inter_condition_mode_combo):
            self.inter_condition_mode_combo.setCurrentIndex(
                self.inter_condition_mode_combo.findData(InterConditionMode.MANUAL_CONTINUE)
            )
        with QSignalBlocker(self.break_seconds_spin):
            self.break_seconds_spin.setValue(session.inter_condition_break_seconds)
        with QSignalBlocker(self.show_condition_title_checkbox):
            self.show_condition_title_checkbox.setChecked(False)
        with QSignalBlocker(self.repeat_participant_sessions_checkbox):
            self.repeat_participant_sessions_checkbox.setChecked(
                project.settings.allow_repeated_participant_sessions,
            )
        self._update_session_visibility_state()

    def _apply_repeat_participant_sessions(self, enabled: bool) -> None:
        try:
            self._document.update_allow_repeated_participant_sessions(enabled)
        except Exception as error:
            _show_error_dialog(self, "Participant Sessions Error", error)
            self.refresh()

    def _update_session_visibility_state(self) -> None:
        project = self._document.project
        ab = project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
        masking = any(condition_masking(project, condition) is not None
                      for condition in project.conditions)
        _set_form_row_visible(self.session_layout, self.block_count_spin, ab or masking)
        _set_form_row_visible(self.session_layout, self.presentation_total_label, not ab)
        _set_form_row_visible(
            self.session_layout, self.seed_help_label,
            not supports_independent_randomization(project),
        )
        _set_form_row_visible(self.session_layout, self.inter_condition_mode_combo, False)
        _set_form_row_visible(self.session_layout, self.break_seconds_spin, False)
        _set_form_row_visible(self.session_layout, self.show_condition_title_checkbox, False)
        self.inter_condition_mode_combo.setEnabled(False)
        self.break_seconds_spin.setEnabled(False)
        self.show_condition_title_checkbox.setEnabled(False)

    def _on_inter_condition_mode_changed(self) -> None:
        self._update_session_visibility_state()
        self._apply_session_settings()

    def _apply_session_settings(self) -> None:
        try:
            self._document.update_session_settings(
                block_count=self.block_count_spin.value(),
                randomize_conditions_per_block=True,
                inter_condition_mode=InterConditionMode.MANUAL_CONTINUE,
                inter_condition_break_seconds=0.0,
                continue_key="space",
                show_condition_title_on_screen=False,
            )
        except Exception as error:
            _show_error_dialog(self, "Session Settings Error", error)
            self.refresh()
            return
        self._update_session_visibility_state()


class SessionStructurePage(QWidget):
    """Session-level settings page."""

    def __init__(self, document: ProjectDocument, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.editor = SessionStructureEditor(document, parent=self)
        self.shell = NonHomePageShell(
            title="Session Structure",
            subtitle="Configure block sequencing and inter-condition transition flow.",
            layout_mode="single_column",
            parent=self,
        )
        self.shell.add_content_widget(self.editor)
        self.shell.add_content_widget(QWidget(self.shell), stretch=1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.shell)

        self.block_count_spin = self.editor.block_count_spin
        self.randomization_editor = self.editor.randomization_editor
        self.seed_help_label = self.editor.seed_help_label
        self.presentation_total_label = self.editor.presentation_total_label
        self.inter_condition_mode_combo = self.editor.inter_condition_mode_combo
        self.break_seconds_spin = self.editor.break_seconds_spin
        self.start_key_label = self.editor.start_key_label
        self.show_condition_title_checkbox = self.editor.show_condition_title_checkbox
        self.session_layout = self.editor.session_layout

    def refresh(self) -> None:
        self.editor.refresh()
