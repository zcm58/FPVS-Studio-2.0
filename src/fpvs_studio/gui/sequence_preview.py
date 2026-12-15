"""Non-recording proof of a selected page in the Participant Screens sequence."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, cast

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.condition_modifiers import ModifierDefinition
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.gui.condition_task_drafts import TaskStepDraft, step_to_draft
from fpvs_studio.gui.design_system import resolve_studio_theme
from fpvs_studio.gui.designer_layout import (
    build_screen,
    default_design,
    layout,
    load_pictures,
    scene_style,
)
from fpvs_studio.gui.participant_sequence import STREAM, Caption, SequencePage

if TYPE_CHECKING:
    from fpvs_studio.gui.designer_board import DesignerBoard
    from fpvs_studio.gui.participant_screen import ScreenView


class _CycleStrip(QWidget):
    """Show the configured ordinary oddball cadence without simulating a run."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFixedHeight(84)
        self._count = 0

    def set_cycle(self, count: int) -> None:
        self._count = count
        self.setVisible(2 <= count <= 8)
        label = f"One repeating cycle of {count - 1} base stimuli and one oddball"
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        if not 2 <= self._count <= 8:
            return
        theme = resolve_studio_theme(self.window().palette())
        painter = QPainter(self)
        try:
            gap = 5
            width = (self.width() + gap) / self._count
            for i in range(self._count):
                oddball = i == self._count - 1
                slot = QRect(
                    round(i * width), 8, round((i + 1) * width) - round(i * width) - gap, 62,
                )
                painter.fillRect(slot, QColor(theme.primary if oddball else theme.surface))
                painter.setPen(QColor(theme.selected_text if oddball else theme.text_primary))
                title = "Oddball" if oddball else "Base"
                painter.drawText(slot, Qt.AlignmentFlag.AlignCenter, title)
        finally:
            painter.end()


class SequencePreview(QWidget):
    """Share the design canvas and explicit participant preview without an editable overlay."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("sequence_desk")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.stack = QStackedLayout(self)
        self.stack.setContentsMargins(16, 16, 16, 16)
        self.message = QLabel(self)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.message)
        self.stream = QWidget(self)
        stream_layout = QVBoxLayout(self.stream)
        stream_layout.setContentsMargins(32, 16, 32, 16)
        stream_layout.addStretch()
        self.cycle = _CycleStrip(self.stream)
        stream_layout.addWidget(self.cycle)
        self.sources = QFormLayout()
        self.sources.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.sources.setVerticalSpacing(15)
        self.sources.setHorizontalSpacing(30)
        stream_layout.addLayout(self.sources)
        stream_layout.addSpacing(20)
        actions = QHBoxLayout()
        self.instructions_button = QPushButton("Edit instructions…", self.stream)
        self.return_button = QPushButton("Return to condition", self.stream)
        actions.addWidget(self.instructions_button)
        actions.addWidget(self.return_button)
        actions.addStretch()
        stream_layout.addLayout(actions)
        stream_layout.addStretch()
        self.stack.addWidget(self.stream)
        self.board: DesignerBoard | None = None
        self._view: ScreenView | None = None
        self._draft: TaskStepDraft | None = None
        self._key = ""

    def _show_stream(
        self, project: ProjectFile, condition_id: str, page: SequencePage,
        activity: ModifierDefinition | None,
    ) -> None:
        while self.sources.rowCount():
            self.sources.removeRow(0)
        condition = next(c for c in project.conditions if c.condition_id == condition_id)
        sets = {source.set_id: source.name for source in project.stimulus_sets}
        values = {"Presentation rate": page.timing}
        self.cycle.hide()
        if activity and activity.modifier.masking:
            settings = activity.modifier.masking
            values["Masking"] = settings.variant.title()
            values["Target-to-mask SOA"] = f"{settings.soa_ms:g} ms"
            values["Target duration"] = f"{settings.target_duration_ms:g} ms"
            values["Mask duration"] = f"{settings.mask_duration_ms:g} ms"
        elif condition.attentional_blink:
            values["Task"] = "Attentional blink"
            if condition.attentional_blink.layout == "letter_stream":
                values["SOA"] = f"{condition.attentional_blink.soa_ms:g} ms"
            else:
                values["T1 duration"] = f"{condition.attentional_blink.t1_duration_ms:g} ms"
                values["Interstimulus interval"] = f"{condition.attentional_blink.isi_ms:g} ms"
        else:
            values["Base stimuli"] = sets.get(condition.base_stimulus_set_id, "Not assigned")
            values["Oddball stimuli"] = sets.get(condition.oddball_stimulus_set_id, "Not assigned")
            count = project.settings.protocol.oddball_every_n
            self.cycle.set_cycle(count)
            values["Items per cycle"] = str(count)
        masking = activity is not None and activity.modifier.masking is not None
        self.instructions_button.setVisible(not masking)
        if condition.instructions and not masking:
            values["Condition instructions"] = condition.instructions
        for name, text in values.items():
            value = Caption(self.stream)
            value.setProperty("dialogHeading", "true")
            value.setText(text)
            self.sources.addRow(name, value)
        self.stack.setCurrentWidget(self.stream)

    def _note(self, text: str) -> None:
        self.message.setText(text)
        self.stack.setCurrentWidget(self.message)

    def present(
        self, page: SequencePage, project: ProjectFile, condition_id: str,
        activity: ModifierDefinition | None, project_root: Path, staged: dict[str, Path],
        run_job: Callable[[Callable[[], object], Callable[[object], None], str], None],
        preview_button: QPushButton,
    ) -> None:
        self._draft = None
        preview_button.setEnabled(False)
        if page.key == STREAM:
            self._show_stream(project, condition_id, page, activity)
            return
        if page.module and page.module.image_memory and (not page.step or not page.step.items):
            self._note("Choose four targets and four foils in Activity settings.")
            return
        if not page.step:
            if activity:
                self._note("Choose Assignments to add this activity to a condition."
                           if page.timing == "Not assigned"
                           else "Check Activity settings to preview this screen.")
            else:
                self._note("Add a step in the task editor to preview this screen.")
            return
        draft = step_to_draft(page.step)
        key = page.page_id
        if page.question:
            draft.questions = [q for q in draft.questions if q.question_id == key]
        pictures = [*draft.options, *(opt for q in draft.questions for opt in q.options)]
        for option in pictures:
            if option.image_path and option.image_path in staged:
                option.source_path = staged[option.image_path]
        masking = activity.modifier.masking if activity else None
        style = scene_style(project.participant_style, masking.background_rgb if masking else None)
        design = default_design(draft, draft.screen_designs.get(key), style)

        def display(result: object) -> None:
            try:
                if self.board is None:
                    from fpvs_studio.gui.designer_board import DesignerBoard

                    self.board = DesignerBoard(self)
                    self.board.canvas.hide()
                    self.stack.addWidget(self.board)
                self.board.pictures.clear()
                self.board.pictures.update(cast(dict[str, QImage], result))
                self.board.show_page(design, layout(draft, key, design), None)
                self.stack.setCurrentWidget(self.board)
                self._draft = draft
                self._design = design
                self._key = key
                preview_button.setEnabled(True)
            except (ImportError, OSError, RuntimeError, ValueError) as error:
                self._note(f"Cannot show this layout. Edit the screen to correct it.\n{error}")

        if any(option.image_path for option in pictures):
            self._note("Preparing images…")
            run_job(lambda: load_pictures(project_root, draft), display, "Preparing images…")
        else:
            try:
                display(load_pictures(project_root, draft))
            except (OSError, ValueError) as error:
                self._note(str(error))

    def preview(self) -> None:
        if self._view or self._draft is None or self.board is None:
            return
        from fpvs_studio.gui.participant_screen import ScreenView

        design = self._design
        screen = build_screen(self._draft, self._key, design)
        available = self.screen().availableGeometry().size()
        size = QSize(design.width, design.height)
        if size.height() + 60 > available.height() or size.width() > available.width():
            size.scale(available - QSize(20, 60), Qt.AspectRatioMode.KeepAspectRatio)
        view = ScreenView(screen, size=size, images=self.board.pictures)
        self._view = view
        view.setTransientParent(self.window().windowHandle())
        view.setModality(Qt.WindowModality.WindowModal)
        view.submitted.connect(self._complete)
        view.cancelled.connect(self._complete)
        view.show()
        view.requestActivate()

    def _complete(self) -> None:
        QTimer.singleShot(0, self.close_view)

    def close_view(self) -> None:
        if self._view:
            view, self._view = self._view, None
            view.close()
            view.deleteLater()
