"""Show the same participant layout while editing tasks and in Setup."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QFileSystemWatcher, QSize, Qt, QTimer
from PySide6.QtWidgets import QLabel, QStackedLayout, QWidget

from fpvs_studio.core.participant_design import ParticipantStyle
from fpvs_studio.gui.condition_task_drafts import TaskStepDraft

if TYPE_CHECKING:
    from fpvs_studio.gui.designer_board import DesignerBoard
    from fpvs_studio.gui.designer_media import PictureCache


class TaskParticipantPreview(QWidget):
    """Read-only view of the current draft, including unsaved pictures."""

    def __init__(self, project_root: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("condition_task_participant_preview")
        self._project_root = Path(project_root)
        self._step: TaskStepDraft | None = None
        self.setMinimumSize(250, 260)
        self.board: DesignerBoard | None = None
        self.project_style: ParticipantStyle | None = None
        self._designed_images: PictureCache = {}
        self._page = "step"
        self._error = ""
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._note = QLabel(self)
        self._note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._note.setTextFormat(Qt.TextFormat.PlainText)
        self._note.setWordWrap(True)
        self._note.setMargin(8)
        self._stack.addWidget(self._note)
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.setInterval(90)
        self._refresh.timeout.connect(self._render_design)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(lambda _path: self._refresh.start())

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(300, 400)

    def set_step(self, step: TaskStepDraft | None, *, page: str | None = None) -> None:
        draft = deepcopy(step)
        if draft and draft.kind == "questionnaire" and draft.questions:
            page = page or draft.questions[0].question_id
            draft.questions = [q for q in draft.questions if q.question_id == page]
        key = page or "step"
        if not draft or not self._step or (self._step.step_id, self._page) != (draft.step_id, key):
            self._stack.setCurrentWidget(self._note)
        self._step, self._page = draft, key
        self._error = ""
        self._note.clear()
        self._refresh.stop()
        if draft:
            self._refresh.start()
        else:
            self._designed_images.clear()
            self._watch_images()
            if self.board is not None:
                self.board.pictures.clear()

    def _watch_images(self) -> None:
        # Watch only the validated sources on this page. No I/O on paint or resize.
        previous = set(self._watcher.files())
        current = {str(stamp[0]) for stamp in self._designed_images}
        if previous - current:
            self._watcher.removePaths(sorted(previous - current))
        if current - previous:
            self._watcher.addPaths(sorted(current - previous))

    def _render_design(self) -> None:
        """Coalesce edits, keeping unfinished pages editable without compiling a run."""
        step = self._step
        if step is None:
            return
        try:
            from fpvs_studio.gui.designer_board import DesignerBoard
            from fpvs_studio.gui.designer_layout import default_design, layout, load_pictures

            if self.board is None:
                self.board = DesignerBoard(self)
                self.board.canvas.hide()
                self._stack.addWidget(self.board)
            design = default_design(step, step.screen_designs.get(self._page), self.project_style)
            elements = layout(step, self._page, design)
            pictures = load_pictures(self._project_root, step, cache=self._designed_images)
            self._watch_images()
            self.board.pictures.clear()
            self.board.pictures.update(pictures)
            self.board.show_page(design, elements, None)
            self._error = ""
            self._stack.setCurrentWidget(self.board)
        except (ImportError, RuntimeError, OSError, ValueError) as error:
            self._designed_images.clear()
            self._watch_images()
            if self.board is not None:
                self.board.pictures.clear()
            self._error = str(error)
            self._note.setText(self._error)
            self._stack.setCurrentWidget(self._note)
