"""Build and preview the ordered participant questionnaire in Setup."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from html import escape
from uuid import uuid4

from pydantic import ValidationError
from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QDropEvent, QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.demographics import (
    DEMOGRAPHICS_OPTION_COUNT_LIMIT,
    DEMOGRAPHICS_OPTION_KINDS,
    DEMOGRAPHICS_OTHER_KINDS,
    DEMOGRAPHICS_PROMPT_LIMIT,
    DemographicsQuestion,
    DemographicsQuestionKind,
    default_demographics_questions,
)
from fpvs_studio.gui.components import (
    MoveFeedbackList,
    mark_compact_action,
    mark_destructive_action,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.demographics_form import DemographicsForm
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.run_page import ParticipantNumberDialog
from fpvs_studio.gui.setup_outline import NAME_ROLE, SUMMARY_ROLE, OutlineDelegate
from fpvs_studio.gui.window_layout import SectionCard

_QUESTION_ROW_HEIGHT = 46

_RESPONSE_TYPES: dict[DemographicsQuestionKind, str] = {
    "text": "Short answer",
    "paragraph": "Paragraph",
    "choice": "Multiple choice",
    "checkboxes": "Checkboxes",
    "dropdown": "Dropdown",
    "scale": "Linear scale",
    "rating": "Rating",
    "date": "Date",
    "time": "Time",
    "age": "Age in years",
    "yes_no": "Yes or no",
}


@dataclass
class _QuestionDraft:
    id: str
    prompt: str = ""
    kind: DemographicsQuestionKind = "text"
    options: list[str] = field(default_factory=list)
    allow_other: bool = False
    required: bool = True
    scale_min: int = 1
    scale_max: int = 5
    scale_min_label: str = ""
    scale_max_label: str = ""

    def validate(self) -> DemographicsQuestion:
        return DemographicsQuestion(
            id=self.id,
            prompt=self.prompt,
            kind=self.kind,
            options=self.options if self.kind in DEMOGRAPHICS_OPTION_KINDS else [],
            allow_other=self.allow_other and self.kind in DEMOGRAPHICS_OTHER_KINDS,
            required=self.required,
            scale_min=self.scale_min if self.kind == "scale" else 1,
            scale_max=self.scale_max if self.kind in {"scale", "rating"} else 5,
            scale_min_label=self.scale_min_label if self.kind == "scale" else "",
            scale_max_label=self.scale_max_label if self.kind == "scale" else "",
        )


class _AnswerPreview(QFrame):
    """Use launch controls for exactly one draft. Never read or store their values."""

    def __init__(self, parent: QWidget, error_label: QLabel) -> None:
        super().__init__(parent)
        self.setObjectName("demographics_preview")
        self.setMinimumWidth(244)
        self._draft: _QuestionDraft | None = None
        self.form: DemographicsForm | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.refresh)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(16, 14, 16, 16)
        self._layout.setSpacing(12)
        title = QLabel("Participant preview", self)
        title.setObjectName("demographics_preview_title")
        mark_text_role(title, "sectionTitle")
        self._layout.addWidget(title)
        self.message = QLabel(self)
        self.message.hide()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        mark_text_role(self.message, "supporting")
        self._layout.addWidget(self.message, 1)
        self._layout.addWidget(error_label, 1, Qt.AlignmentFlag.AlignTop)
        self._error_label = error_label
        self.note = QLabel("Preview answers are never saved.", self)
        self.note.setWordWrap(True)
        mark_text_role(self.note, "metadata")
        self._layout.addWidget(self.note)

    def select(self, draft: _QuestionDraft | None) -> None:
        self._draft = draft
        self.setVisible(draft is not None)
        self._timer.stop()
        if self.isVisible():
            self.refresh()

    def schedule_update(self) -> None:
        # Coalesce typing without queuing work while a different step is open.
        if self.isVisible():
            self._timer.start(90)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._timer.start(0)

    def hideEvent(self, event: QHideEvent) -> None:
        self._timer.stop()
        self._clear()
        super().hideEvent(event)

    def _clear(self) -> None:
        if self.form is not None:
            self._layout.removeWidget(self.form)
            self.form.hide()
            self.form.deleteLater()
            self.form = None

    def refresh(self) -> None:
        self._timer.stop()
        self._clear()
        if self._draft is None or not self.isVisible():
            return
        try:
            question = self._draft.validate()
        except ValidationError as error:
            message, _ = _draft_error(self._draft, error)
            self.message.setText(message)
            self.message.setVisible(self._error_label.isHidden())
            self.note.hide()
            return
        self.message.hide()
        self.form = DemographicsForm([question], self, prompt_width=None)
        self._layout.insertWidget(1, self.form, 1)
        self.note.show()


def _draft_error(
    draft: _QuestionDraft, error: ValidationError,
) -> tuple[str, tuple[str | int, ...]]:
    issue = error.errors()[0]
    location = issue["loc"]
    message = issue["msg"].removeprefix("Value error, ")
    if location and location[0] == "prompt":
        if not draft.prompt.strip():
            message = "Enter the question wording."
        elif len(draft.prompt.strip()) > DEMOGRAPHICS_PROMPT_LIMIT:
            message = f"Keep questions to {DEMOGRAPHICS_PROMPT_LIMIT} characters."
    elif location and location[0] == "options" and len(location) > 1:
        message = f"Option {int(location[1]) + 1}. {message}"
    elif not location and draft.kind in DEMOGRAPHICS_OPTION_KINDS:
        location = ("options",)
    return message, location


class _QuestionOutline(MoveFeedbackList):
    order_changed = Signal(object)

    def set_question_count(self, count: int) -> None:
        self.setMaximumHeight(count * _QUESTION_ROW_HEIGHT)
        self.setVisible(count > 0)

    def confirm_insertion(self) -> None:
        item = self.currentItem()
        if item is not None:
            self.scrollToItem(item)
            super().confirm_move()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        selected = self.selectedItems()
        moved_id = selected[0].data(Qt.ItemDataRole.UserRole) if selected else None
        super().dropEvent(event)
        QTimer.singleShot(0, self, lambda: self.order_changed.emit(moved_id))


class _QuestionEditor(SectionCard):
    changed = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(
            title="Question", object_name="setup_demographics_editor", framed=False, parent=parent,
        )
        self.card_layout.setContentsMargins(16, 14, 16, 14)
        self.body_layout.setSpacing(10)
        mark_text_role(self.title_label, "sectionTitle")
        self._draft: _QuestionDraft | None = None
        self._option_edits: list[QLineEdit] = []

        self.prompt_edit = QLineEdit(self)
        self.prompt_edit.setPlaceholderText("Enter a question")
        self.prompt_edit.setAccessibleName("Question wording")
        self.prompt_edit.textChanged.connect(lambda text: self._set_value("prompt", text))
        self.kind_combo = QComboBox(self)
        self.kind_combo.setAccessibleName("Response type")
        for kind, label in _RESPONSE_TYPES.items():
            self.kind_combo.addItem(label, kind)
        self.kind_combo.currentIndexChanged.connect(self._kind_changed)
        self.required_checkbox = QCheckBox("Required", self)
        self.required_checkbox.toggled.connect(lambda value: self._set_value("required", value))
        self.body_layout.addWidget(self.prompt_edit)
        response = QLabel("Response type", self)
        response.setBuddy(self.kind_combo)
        mark_text_role(response, "subsectionTitle")
        self.body_layout.addWidget(response)
        response_row = QHBoxLayout()
        response_row.setSpacing(12)
        response_row.addWidget(self.kind_combo, 1)
        response_row.addWidget(self.required_checkbox)
        self.body_layout.addLayout(response_row)
        self.fixation_note = QLabel("A Yes answer selects accessible fixation colors.", self)
        self.fixation_note.setWordWrap(True)
        mark_text_role(self.fixation_note, "supporting")
        self.body_layout.addWidget(self.fixation_note)

        self.options_panel = QWidget(self)
        option_layout = QVBoxLayout(self.options_panel)
        option_layout.setContentsMargins(0, 0, 0, 0)
        option_layout.setSpacing(6)
        options_title = QLabel("Answer options", self.options_panel)
        mark_text_role(options_title, "subsectionTitle")
        option_layout.addWidget(options_title)
        self.options_scroll = QScrollArea(self.options_panel)
        self.options_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.options_scroll.setWidgetResizable(True)
        self.options_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.options_scroll.setAccessibleName("Answer options")
        self.options_scroll.setMinimumHeight(70)
        self.options_content = QWidget(self.options_scroll)
        self.options_content.setObjectName("demographics_options")
        self.option_rows = QVBoxLayout(self.options_content)
        self.option_rows.setContentsMargins(0, 0, 0, 0)
        self.option_rows.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.option_rows.setSpacing(6)
        self.option_rows.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.options_scroll.setWidget(self.options_content)
        option_layout.addWidget(self.options_scroll, 1)
        self.body_layout.addWidget(self.options_panel, 1)

        self.range_panel = QWidget(self)
        range_layout = QVBoxLayout(self.range_panel)
        range_layout.setContentsMargins(0, 0, 0, 0)
        range_layout.setSpacing(8)
        range_row = QHBoxLayout()
        self.scale_min_combo = QComboBox(self.range_panel)
        self.scale_min_combo.addItems(["0", "1"])
        self.scale_min_combo.setAccessibleName("Scale minimum")
        self.scale_min_combo.currentIndexChanged.connect(
            lambda index: self._set_value("scale_min", index),
        )
        self.scale_min_title = QLabel("Minimum", self.range_panel)
        self.scale_min_title.setBuddy(self.scale_min_combo)
        mark_text_role(self.scale_min_title, "supporting")
        range_row.addWidget(self.scale_min_title)
        range_row.addWidget(self.scale_min_combo)
        self.scale_max_spin = QSpinBox(self.range_panel)
        self.scale_max_spin.setRange(2, 10)
        self.scale_max_spin.setAccessibleName("Maximum score")
        self.scale_max_spin.valueChanged.connect(lambda value: self._set_value("scale_max", value))
        maximum_title = QLabel("Maximum", self.range_panel)
        maximum_title.setBuddy(self.scale_max_spin)
        mark_text_role(maximum_title, "supporting")
        range_row.addWidget(maximum_title)
        range_row.addWidget(self.scale_max_spin)
        range_row.addStretch(1)
        range_layout.addLayout(range_row)
        self.endpoint_labels = QWidget(self.range_panel)
        endpoint_row = QHBoxLayout(self.endpoint_labels)
        endpoint_row.setContentsMargins(0, 0, 0, 0)
        self.scale_min_label_edit = QLineEdit(self.endpoint_labels)
        self.scale_max_label_edit = QLineEdit(self.endpoint_labels)
        for end, edit in (("Minimum", self.scale_min_label_edit),
                          ("Maximum", self.scale_max_label_edit)):
            edit.setPlaceholderText(f"{end} label (optional)")
            edit.setAccessibleName(f"{end} label")
            endpoint_row.addWidget(edit)
        self.scale_min_label_edit.textChanged.connect(
            lambda text: self._set_value("scale_min_label", text),
        )
        self.scale_max_label_edit.textChanged.connect(
            lambda text: self._set_value("scale_max_label", text),
        )
        range_layout.addWidget(self.endpoint_labels)
        self.body_layout.addWidget(self.range_panel)

        self.body_layout.addStretch()
        self.error_label = QLabel(self)
        self.error_label.setWordWrap(True)
        self.error_label.setTextFormat(Qt.TextFormat.PlainText)
        self.error_label.hide()
        self.error_label.setObjectName("demographics_error")
        mark_text_role(self.error_label, "body")
        self.error_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        self.action_bar = QWidget(parent)
        actions_layout = QHBoxLayout(self.action_bar)
        actions_layout.setContentsMargins(16, 10, 14, 10)
        actions_layout.setSpacing(8)
        self.add_option_button = QPushButton("Add option", self.action_bar)
        self.add_option_button.clicked.connect(self._add_option)
        self.other_button = QPushButton("Add Other", self.action_bar)
        self.other_button.clicked.connect(self._toggle_other)
        self.duplicate_button = QPushButton("Duplicate", self.action_bar)
        self.remove_button = QPushButton("Delete", self.action_bar)
        for button in (
            self.add_option_button, self.other_button, self.duplicate_button, self.remove_button,
        ):
            mark_secondary_action(button)
            mark_compact_action(button)
            actions_layout.addWidget(button)
        mark_destructive_action(self.remove_button)
        actions_layout.insertStretch(2, 1)

    def set_draft(self, draft: _QuestionDraft) -> None:
        self._draft = draft
        with (
            QSignalBlocker(self.prompt_edit),
            QSignalBlocker(self.kind_combo),
            QSignalBlocker(self.required_checkbox),
            QSignalBlocker(self.scale_min_combo),
            QSignalBlocker(self.scale_min_label_edit),
            QSignalBlocker(self.scale_max_label_edit),
        ):
            self.prompt_edit.setText(draft.prompt)
            self.kind_combo.setCurrentIndex(self.kind_combo.findData(draft.kind))
            self.required_checkbox.setChecked(draft.required)
            self.scale_min_combo.setCurrentIndex(draft.scale_min)
            self.scale_min_label_edit.setText(draft.scale_min_label)
            self.scale_max_label_edit.setText(draft.scale_max_label)
        self._refresh_kind_controls()
        self.error_label.hide()

    def show_error(self, message: str, location: tuple[str | int, ...]) -> None:
        self.error_label.setText(message)
        self.error_label.show()
        target: QWidget = self.prompt_edit
        if location and location[0] == "scale_min_label":
            target = self.scale_min_label_edit
        elif location and location[0] == "scale_max_label":
            target = self.scale_max_label_edit
        elif location and location[0] == "options":
            index = int(location[1]) if len(location) > 1 else 0
            target = (
                self._option_edits[index]
                if index < len(self._option_edits) else self.add_option_button
            )
            if target is not self.add_option_button:
                self.options_scroll.ensureWidgetVisible(target)
        target.setFocus()

    def _set_value(self, field_name: str, value: object) -> None:
        if self._draft is not None:
            setattr(self._draft, field_name, value)
            self._mark_changed()

    def _kind_changed(self) -> None:
        draft = self._draft
        if draft is None:
            return
        draft.kind = self.kind_combo.currentData()
        if draft.kind in DEMOGRAPHICS_OPTION_KINDS and not draft.options:
            draft.options = ["", ""]
        if draft.kind == "rating":
            draft.scale_max = max(3, draft.scale_max)
        self._refresh_kind_controls()
        self._mark_changed()

    def _refresh_kind_controls(self) -> None:
        assert self._draft is not None
        kind = self._draft.kind
        has_options = kind in DEMOGRAPHICS_OPTION_KINDS
        self.options_panel.setVisible(has_options)
        self.add_option_button.setVisible(has_options)
        self.other_button.setVisible(kind in DEMOGRAPHICS_OTHER_KINDS)
        self.range_panel.setVisible(kind in {"scale", "rating"})
        self.scale_min_title.setVisible(kind == "scale")
        self.scale_min_combo.setVisible(kind == "scale")
        self.endpoint_labels.setVisible(kind == "scale")
        with QSignalBlocker(self.scale_max_spin):
            self.scale_max_spin.setMinimum(3 if kind == "rating" else 2)
            self.scale_max_spin.setValue(self._draft.scale_max)
        if has_options:
            self._refresh_option_rows()

    def _refresh_option_rows(self) -> None:
        assert self._draft is not None
        while self.option_rows.count():
            item = self.option_rows.takeAt(0)
            assert item is not None
            if widget := item.widget():
                widget.hide()
                widget.deleteLater()
        self._option_edits.clear()
        marker = "□" if self._draft.kind == "checkboxes" else "○"
        previous_control: QWidget = self.required_checkbox
        for index, value in enumerate(self._draft.options):
            row = QWidget(self.options_content)
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            icon = QLabel(marker, row)
            mark_text_role(icon, "supporting")
            layout.addWidget(icon)
            edit = QLineEdit(value, row)
            edit.setPlaceholderText(f"Option {index + 1}")
            edit.setAccessibleName(f"Option {index + 1}")
            edit.setToolTip(f"<p>{escape(value)}</p>" if value else "")
            edit.textChanged.connect(lambda text, pos=index: self._update_option(pos, text))
            layout.addWidget(edit, 1)
            remove = QPushButton("Remove", row)
            remove.setAccessibleName(f"Remove option {index + 1}")
            remove.clicked.connect(lambda _checked=False, pos=index: self._remove_option(pos))
            mark_secondary_action(remove)
            mark_compact_action(remove, inline=True)
            layout.addWidget(remove)
            QWidget.setTabOrder(previous_control, edit)
            QWidget.setTabOrder(edit, remove)
            previous_control = remove
            self._option_edits.append(edit)
            self.option_rows.addWidget(row)
        QWidget.setTabOrder(previous_control, self.add_option_button)
        other_enabled = self._draft.allow_other and self._draft.kind in DEMOGRAPHICS_OTHER_KINDS
        if other_enabled:
            other = QLabel(f"{marker}  Other (free text)", self.options_content)
            mark_text_role(other, "supporting")
            self.option_rows.addWidget(other)
        self.other_button.setText("Remove Other" if other_enabled else "Add Other")
        self.add_option_button.setEnabled(
            len(self._draft.options) < DEMOGRAPHICS_OPTION_COUNT_LIMIT,
        )

    def _add_option(self) -> None:
        assert self._draft is not None
        self._draft.options.append("")
        self._refresh_option_rows()
        editor = self._option_edits[-1]
        editor.setFocus()
        self.options_scroll.ensureWidgetVisible(editor)
        self._mark_changed()

    def _update_option(self, index: int, value: str) -> None:
        assert self._draft is not None
        self._draft.options[index] = value
        self._option_edits[index].setToolTip(f"<p>{escape(value)}</p>" if value else "")
        self._mark_changed()

    def _remove_option(self, index: int) -> None:
        assert self._draft is not None
        self._draft.options.pop(index)
        self._refresh_option_rows()
        if self._option_edits:
            self._option_edits[min(index, len(self._option_edits) - 1)].setFocus()
        else:
            self.add_option_button.setFocus()
        self._mark_changed()

    def _toggle_other(self) -> None:
        assert self._draft is not None
        self._draft.allow_other = not self._draft.allow_other
        self._refresh_option_rows()
        self._mark_changed()

    def _mark_changed(self) -> None:
        self.error_label.hide()
        self.changed.emit()


class DemographicsSetupStep(QWidget):
    """Edit the questionnaire as a draft until normal Setup navigation or save."""

    pending_edits_changed = Signal()

    def __init__(self, document: ProjectDocument, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._document = document
        self._defaults = self._make_drafts(default_demographics_questions())
        self._committed: list[_QuestionDraft] = []
        self._draft: list[_QuestionDraft] = []

        self.setObjectName("demographics_workspace")
        workspace = QGridLayout(self)
        workspace.setContentsMargins(0, 0, 0, 0)
        workspace.setSpacing(0)
        workspace.setColumnStretch(0, 25)
        workspace.setColumnStretch(1, 44)
        workspace.setColumnStretch(2, 31)
        workspace.setRowStretch(1, 1)
        tools = QFrame(self)
        tools.setObjectName("demographics_toolbar")
        toolbar = QHBoxLayout(tools)
        toolbar.setContentsMargins(14, 8, 14, 8)
        toolbar.setSpacing(8)
        self.test_demographics_checkbox = QCheckBox("Show demographics in Test Mode", tools)
        self.test_demographics_checkbox.setObjectName("show_test_demographics")
        self.test_demographics_checkbox.setToolTip(
            "Test Mode skips demographics by default. This setting applies to all projects "
            "on this computer. Turn on Test Mode in Settings."
        )
        self.test_demographics_checkbox.setChecked(document.show_test_demographics)
        self.test_demographics_checkbox.toggled.connect(self._set_test_demographics)
        toolbar.addWidget(self.test_demographics_checkbox)
        toolbar.addStretch(1)
        self.discard_button = QPushButton("Discard draft", self)
        self.discard_button.setToolTip("Discard only changes you haven’t applied.")
        self.restore_defaults_button = QPushButton("Restore defaults", self)
        self.restore_defaults_button.setToolTip("Replace every question with Studio’s defaults.")
        self.preview_button = QPushButton("Preview questionnaire", self)
        self.preview_button.setToolTip("Try the questionnaire without saving answers.")
        for button in (self.discard_button, self.restore_defaults_button, self.preview_button):
            mark_secondary_action(button)
            mark_compact_action(button)
            toolbar.addWidget(button)
        self.discard_button.clicked.connect(self._discard_draft)
        self.restore_defaults_button.clicked.connect(self._restore_defaults)
        self.preview_button.clicked.connect(self._preview)
        workspace.addWidget(tools, 0, 0, 1, 3)

        outline = QFrame(self)
        outline.setObjectName("demographics_outline")
        outline.setMinimumWidth(214)
        outline_layout = QVBoxLayout(outline)
        outline_layout.setContentsMargins(0, 0, 0, 0)
        outline_layout.setSpacing(0)
        self.questions_title = QLabel("Questions", outline)
        self.questions_title.setContentsMargins(14, 14, 14, 8)
        mark_text_role(self.questions_title, "sectionTitle")
        outline_layout.addWidget(self.questions_title)
        self.question_list = _QuestionOutline(outline)
        self.question_list.setObjectName("demographics_questions")
        self.question_list.setItemDelegate(OutlineDelegate(self.question_list))
        self.question_list.setMouseTracking(True)
        self.question_list.setAccessibleName("Questions in presentation order")
        self.question_list.setToolTip("Drag questions to reorder them.")
        self.question_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.question_list.setFrameShape(QFrame.Shape.NoFrame)
        self.question_list.setUniformItemSizes(True)
        self.question_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.question_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.question_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.question_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.question_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.question_list.setDropIndicatorShown(True)
        self.question_list.currentRowChanged.connect(self._select_question)
        self.question_list.order_changed.connect(self._sync_outline_order)
        outline_layout.addWidget(self.question_list, 1)
        outline_actions = QVBoxLayout()
        outline_actions.setContentsMargins(12, 8, 12, 12)
        outline_actions.setSpacing(8)
        self.add_button = QPushButton("Add question", outline)
        self.add_button.setObjectName("demographics_add_question")
        mark_primary_action(self.add_button)
        mark_compact_action(self.add_button)
        self.add_button.clicked.connect(self._add_question)
        outline_actions.addWidget(self.add_button)
        move_buttons = QHBoxLayout()
        move_buttons.setSpacing(8)
        self.move_up_button = QPushButton("Move up", outline)
        self.move_down_button = QPushButton("Move down", outline)
        for button, offset in ((self.move_up_button, -1), (self.move_down_button, 1)):
            mark_secondary_action(button)
            mark_compact_action(button)
            move_buttons.addWidget(button, 1)
            button.clicked.connect(lambda _checked=False, direction=offset: self._move(direction))
        outline_actions.addLayout(move_buttons)
        outline_layout.addLayout(outline_actions)
        outline_layout.addStretch()
        workspace.addWidget(outline, 1, 0, 2, 1)

        footer = QFrame(self)
        footer.setObjectName("demographics_footer")
        workspace.addWidget(footer, 2, 1, 1, 2)

        self.editor = _QuestionEditor(self)
        self.editor.changed.connect(self._question_changed)
        self.editor.remove_button.clicked.connect(self._delete)
        self.editor.duplicate_button.clicked.connect(self._duplicate)
        self.empty_label = QLabel("No demographics questions", self)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.editor_stack = QStackedWidget(self)
        self.editor_stack.addWidget(self.editor)
        self.editor_stack.addWidget(self.empty_label)
        mark_text_role(self.empty_label, "sectionTitle")
        workspace.addWidget(self.editor_stack, 1, 1)
        self.preview = _AnswerPreview(self, self.editor.error_label)
        self.editor.kind_combo.currentIndexChanged.connect(self.preview.refresh)
        workspace.addWidget(self.preview, 1, 2)
        workspace.addWidget(self.editor.action_bar, 2, 1, 1, 2)
        self.setTabOrder(self.question_list, self.add_button)
        self.setTabOrder(self.add_button, self.move_up_button)
        self.setTabOrder(self.move_up_button, self.move_down_button)
        self.setTabOrder(self.move_down_button, self.editor.prompt_edit)
        self._discard_draft()

    @staticmethod
    def _make_drafts(questions: list[DemographicsQuestion]) -> list[_QuestionDraft]:
        return [_QuestionDraft(**question.model_dump()) for question in questions]

    def has_pending_edits(self) -> bool:
        return self._draft != self._committed

    def flush_pending_edits(self) -> bool:
        if not self.has_pending_edits():
            return True
        questions = self._validated_questions()
        if questions is None:
            return False
        self._document.update_demographics_questions(questions)
        self._discard_draft()
        return True

    def refresh(self) -> None:
        if not self.has_pending_edits():
            committed = self._make_drafts(self._document.project.demographics_questions)
            if self._committed != committed:
                self._discard_draft()

    def _discard_draft(self) -> None:
        row = self.question_list.currentRow()
        questions = self._document.project.demographics_questions
        self._committed = self._make_drafts(questions)
        self._draft = self._make_drafts(questions)
        self._rebuild_outline(row)
        self._update_draft_actions()

    def _restore_defaults(self) -> None:
        self._draft = [
            replace(question, options=list(question.options)) for question in self._defaults
        ]
        self._rebuild_outline(0)
        self._update_draft_actions()

    def _rebuild_outline(self, row: int) -> None:
        self.questions_title.setText(f"Questions ({len(self._draft)})")
        self.question_list.set_question_count(len(self._draft))
        self.move_up_button.setVisible(len(self._draft) > 1)
        self.move_down_button.setVisible(len(self._draft) > 1)
        self.question_list.reset_move_feedback()
        with QSignalBlocker(self.question_list):
            self.question_list.clear()
            for index, draft in enumerate(self._draft):
                item = QListWidgetItem()
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
                self._update_item(item, index, draft)
                self.question_list.addItem(item)
            if self._draft:
                self.question_list.setCurrentRow(max(0, min(row, len(self._draft) - 1)))
        self._select_question(self.question_list.currentRow())

    def _update_item(self, item: QListWidgetItem, row: int, draft: _QuestionDraft) -> None:
        prompt = draft.prompt.strip() or "Untitled question"
        label = f"{row + 1}. {prompt}"
        required = "Required" if draft.required else "Optional"
        detail = f"{_RESPONSE_TYPES[draft.kind]} · {required}"
        item.setText(label)
        item.setSizeHint(QSize(0, _QUESTION_ROW_HEIGHT))
        item.setData(Qt.ItemDataRole.UserRole, draft.id)
        item.setData(NAME_ROLE, label)
        item.setData(SUMMARY_ROLE, detail)
        if self._controls_fixation(draft):
            detail += ". A Yes answer selects accessible fixation colors."
        item.setToolTip(f"<p>{escape(label)}<br>{detail}</p>")
        item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{label} {detail}")

    def _controls_fixation(self, draft: _QuestionDraft) -> bool:
        return draft.id == "colorblind" and any(
            question.id == draft.id and question.prompt == draft.prompt.strip()
            and question.kind == draft.kind for question in self._defaults
        )

    def _select_question(self, row: int) -> None:
        self.move_up_button.setEnabled(row > 0)
        self.move_down_button.setEnabled(0 <= row < len(self._draft) - 1)
        self.editor_stack.setCurrentWidget(self.editor if row >= 0 else self.empty_label)
        self.editor.action_bar.setVisible(row >= 0)
        draft = None
        if row >= 0:
            current = self.question_list.item(row).data(Qt.ItemDataRole.UserRole)
            draft = next((question for question in self._draft if question.id == current), None)
            if draft is not None:
                self.editor.title_label.setText(f"Question {row + 1}")
                self.editor.set_draft(draft)
                self.editor.fixation_note.setVisible(self._controls_fixation(draft))
        self.preview.select(draft)

    def _question_changed(self) -> None:
        row = self.question_list.currentRow()
        if row >= 0:
            draft = self._draft[row]
            self._update_item(self.question_list.item(row), row, draft)
            self.editor.fixation_note.setVisible(self._controls_fixation(draft))
            self.preview.schedule_update()
        self._update_draft_actions()

    def _update_draft_actions(self) -> None:
        self.restore_defaults_button.setEnabled(self._draft != self._defaults)
        self.discard_button.setEnabled(self.has_pending_edits())
        self.pending_edits_changed.emit()

    def _add_question(self) -> None:
        self._draft.append(_QuestionDraft(id=uuid4().hex, required=False))
        self._rebuild_outline(len(self._draft) - 1)
        self.question_list.confirm_insertion()
        self.editor.prompt_edit.setFocus()
        self._update_draft_actions()

    def _duplicate(self) -> None:
        row = self.question_list.currentRow()
        draft = self._draft[row]
        duplicate = replace(draft, id=uuid4().hex, options=list(draft.options))
        self._draft.insert(row + 1, duplicate)
        self._rebuild_outline(row + 1)
        self.question_list.confirm_insertion()
        self.editor.prompt_edit.setFocus()
        self.editor.prompt_edit.selectAll()
        self._update_draft_actions()

    def _delete(self) -> None:
        row = self.question_list.currentRow()
        self._draft.pop(row)
        self._rebuild_outline(row)
        if not self._draft:
            self.add_button.setFocus()
        self._update_draft_actions()

    def _move(self, offset: int) -> None:
        row = self.question_list.currentRow()
        target = row + offset
        if row >= 0 and 0 <= target < len(self._draft) and target != row:
            self._draft[target], self._draft[row] = self._draft[row], self._draft[target]
            self._rebuild_outline(target)
            self._update_draft_actions()
            self.question_list.confirm_move()

    def _sync_outline_order(self, moved_id: str | None) -> None:
        drafts = {question.id: question for question in self._draft}
        ids = [self.question_list.item(index).data(Qt.ItemDataRole.UserRole)
               for index in range(self.question_list.count())]
        row = self.question_list.currentRow()
        moved = False
        if len(ids) == len(drafts) and set(ids) == drafts.keys():
            moved = ids != list(drafts) and moved_id in drafts
            if moved:
                row = ids.index(moved_id)
            self._draft = [drafts[question_id] for question_id in ids]
        self._rebuild_outline(row)
        self._update_draft_actions()
        if moved:
            self.question_list.confirm_move()

    def _validated_questions(self) -> list[DemographicsQuestion] | None:
        questions: list[DemographicsQuestion] = []
        for index, draft in enumerate(self._draft):
            try:
                questions.append(draft.validate())
            except ValidationError as error:
                message, location = _draft_error(draft, error)
                self.question_list.setCurrentRow(index)
                self.editor.show_error(message, location)
                self.preview.refresh()
                return None
        return questions

    def _set_test_demographics(self, enabled: bool) -> None:
        save = self._document.save_test_demographics_preference
        if save is not None:
            try:
                save(enabled)
            except OSError as error:
                with QSignalBlocker(self.test_demographics_checkbox):
                    self.test_demographics_checkbox.setChecked(self._document.show_test_demographics)
                QMessageBox.warning(self, "Test Mode", str(error))
                return
        self._document.show_test_demographics = enabled

    def _preview(self) -> None:
        questions = self._validated_questions()
        if questions is None:
            return
        dialog = ParticipantNumberDialog(self, demographics_questions=questions, preview=True)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
