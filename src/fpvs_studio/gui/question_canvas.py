"""Selected-question preview for the Participant Screens workspace."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from fpvs_studio.gui.components import mark_secondary_action, mark_text_role
from fpvs_studio.gui.condition_task_drafts import TaskStepDraft
from fpvs_studio.gui.condition_task_fields import QuestionnaireEditor

if TYPE_CHECKING:
    from fpvs_studio.gui.designer_board import DesignerBoard


class QuestionCanvas(QWidget):
    """Repaint one authored question. Never collect input or create a session."""

    def __init__(self, step: TaskStepDraft, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("question_live_preview")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._step = step
        self._stale = True
        self.editor: QuestionnaireEditor
        self.board: DesignerBoard | None = None
        self._changes = QTimer(self)
        self._changes.setSingleShot(True)
        self._changes.timeout.connect(self.refresh)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(18, 14, 18, 14)
        self._layout.setSpacing(9)
        toolbar = QHBoxLayout()
        self.title = QLabel("Participant preview", self)
        self.title.setObjectName("question_canvas_title")
        mark_text_role(self.title, "sectionTitle")
        toolbar.addWidget(self.title)
        toolbar.addStretch(1)
        self.appearance = QPushButton("Edit appearance…", self)
        self.appearance.setObjectName("question_edit_appearance")
        self.appearance.setToolTip("Adjust the selected question's layout and appearance.")
        self.appearance.setAutoDefault(False)
        mark_secondary_action(self.appearance)
        toolbar.addWidget(self.appearance)
        self._layout.addLayout(toolbar)
        self.message = QLabel(self)
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._layout.addWidget(self.message, 1)
        note = QLabel("Text and answer rules affect playback. Layouts are preview only.", self)
        note.setWordWrap(True)
        mark_text_role(note, "supporting")
        self._layout.addWidget(note)

    def bind(self, editor: QuestionnaireEditor) -> None:
        self.editor = editor
        editor.changed.connect(self._edited)
        editor.question_list.currentRowChanged.connect(self._selected)
        self._selected(editor.question_list.currentRow())

    def _selected(self, row: int) -> None:
        self.appearance.setEnabled(row >= 0)
        self._stale = True
        if self.isVisible():
            self._changes.start(0)

    def _edited(self) -> None:
        self._stale = True
        if self.isVisible():
            self._changes.start(60)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._stale:
            self._changes.start(0)

    def hideEvent(self, event: QHideEvent) -> None:
        self._changes.stop()
        super().hideEvent(event)

    def _show_message(self, text: str) -> None:
        if self.board is not None:
            self.board.hide()
        self.message.setText(text)
        self.message.setToolTip(text)
        self.message.show()

    @Slot()
    def refresh(self) -> None:
        if not isValid(self) or not self.isVisible():
            return
        self._changes.stop()
        if self.board is not None and not isValid(self.board):
            return
        question = self.editor.selected_question()
        if question is None:
            self._show_message("Choose a response type and add a question to begin.")
            return
        if not question.prompt.strip():
            question.prompt = "Your question"
        page = question.question_id
        try:
            from fpvs_studio.gui.designer_board import DesignerBoard
            from fpvs_studio.gui.designer_layout import default_design, layout

            if self.board is None:
                self.board = DesignerBoard(self)
                self.board.canvas.hide()
                self._layout.insertWidget(1, self.board, 1)
            step = replace(self._step, questions=[question])
            design = default_design(step, step.screen_designs.get(page))
            elements = layout(step, page, design)
            self.board.show_page(design, elements, None)
        except (ImportError, RuntimeError, ValueError) as error:
            # Font changes and native window teardown can be processed while Qt
            # is building a scene. Do not update widgets from a closing page.
            if isValid(self) and self.isVisible() and (
                self.board is None or isValid(self.board)
            ):
                self._show_message(str(error))
            return
        self._stale = False
        self.message.hide()
        self.board.show()
