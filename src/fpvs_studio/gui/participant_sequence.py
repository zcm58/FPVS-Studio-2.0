"""Read-only navigation through the pages of one staged condition."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QResizeEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from fpvs_studio.core.backward_counting import backward_counting_steps
from fpvs_studio.core.condition_timing import effective_condition_base_hz
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.task_models import (
    BackwardCountingRole,
    BackwardCountingSpec,
    TaskBinding,
    TaskModule,
    TaskOccurrence,
    TaskPhase,
    TaskQuestion,
    TaskQuestionKind,
    TaskStep,
    TaskStepKind,
    TaskSubmissionMode,
)
from fpvs_studio.gui.design_system import (
    WORKSPACE_ACCENT,
    WORKSPACE_ACTIVE,
    WORKSPACE_FOREGROUND,
    WORKSPACE_HOVER,
    WORKSPACE_INK,
    WORKSPACE_MUTED,
)

PRE_QUESTIONS = "__pre-condition-questions__"
POST_QUESTIONS = "__post-condition-questions__"
STREAM = "__stream__"
CUSTOM = "__custom__"
PAGE = int(Qt.ItemDataRole.UserRole) + 1
_OCCURRENCES = {
    TaskOccurrence.EVERY_ENTRY: "Every presentation",
    TaskOccurrence.FIRST_OCCURRENCE: "First presentation",
    TaskOccurrence.LAST_OCCURRENCE: "Last presentation",
    TaskOccurrence.FIRST_SESSION_ENTRY: "Once per session",
    TaskOccurrence.FIRST_STREAM_GROUP_ENTRY: "Start of each group",
    TaskOccurrence.LAST_STREAM_GROUP_ENTRY: "End of each group",
}
_MASKING_NAMES = {
    "masking-instructions": "Instructions",
    "masking-start-fixation": "Start fixation",
    "masking-pas": "Visibility rating",
    "masking-identification": "Target identification",
    "masking-frequency": "Frequency rating",
    "masking-break": "Break",
    "masking-break-fixation": "Break fixation",
    "masking-thanks": "Completion",
}


@dataclass(frozen=True)
class SequencePage:
    """Identity belongs to bindings, steps and questions, never their display text."""

    key: str
    title: str
    timing: str
    phase: TaskPhase | None = None
    module: TaskModule | None = None
    step: TaskStep | None = None
    question: TaskQuestion | None = None

    @property
    def page_id(self) -> str:
        return self.question.question_id if self.question else "step"

    @property
    def identity(self) -> tuple[TaskPhase | None, str, str, str]:
        return (self.phase, self.module.task_id if self.module else "",
                self.step.step_id if self.step else "", self.page_id)

    @property
    def rules(self) -> str:
        if self.step is None:
            return self.timing
        step = self.step
        parts = [self.timing]
        if self.question:
            parts.append(self.question.kind.value.replace("_", " ").capitalize())
            parts.append("Required" if self.question.required else "Optional")
        elif step.kind == TaskStepKind.CHOICE_GRID:
            low, high = step.min_selections, step.max_selections
            parts.append(f"Choose {low}" if low == high else f"Choose {low} to {high}")
            if step.repeat_count > 1 or (self.module and self.module.repeat_count > 1):
                parts.append(
                    "Repeat choices allowed" if step.allow_duplicate_selections_across_repeats
                    else "No repeat choices"
                )
        key_or_timed = step.kind in {
            TaskStepKind.INSTRUCTION, TaskStepKind.STUDY, TaskStepKind.TIMED_FEEDBACK,
        }
        immediate = step.submission_mode == TaskSubmissionMode.IMMEDIATE and (
            step.kind == TaskStepKind.CHOICE_GRID or self.question and self.question.kind in {
                TaskQuestionKind.SINGLE_CHOICE, TaskQuestionKind.MULTIPLE_CHOICE,
                TaskQuestionKind.RATING,
            }
        )
        if step.kind == TaskStepKind.RAW_KEY or (key_or_timed and step.continue_key):
            keys = step.allowed_keys or [step.continue_key or "space"]
            parts.append("Press " + " or ".join(key.title() for key in keys))
        if step.duration_seconds:
            parts.append(f"Auto-advance after {step.duration_seconds:g} s")
        if immediate:
            parts.append("Selection advances")
        if step.timeout_seconds:
            parts.append(f"Timeout {step.timeout_seconds:g} s")
        if step.randomize_positions:
            parts.append("Random positions")
        if step.randomize_options or (self.question and self.question.randomize_options):
            parts.append("Random order")
        if key_or_timed or immediate or step.kind == TaskStepKind.RAW_KEY:
            parts.append(f"“{step.submit_label}” is preview only")
        if any(self.question and r.question_id == self.page_id for r in step.branch_rules):
            parts.append("Branching")
        if step.retry_on_invalid or step.retry_on_incorrect:
            parts.append(f"Up to {step.max_attempts} attempts")
        if step.repeat_count > 1:
            parts.append(f"Repeats {step.repeat_count} times")
        if self.module and self.module.repeat_count > 1:
            parts.append(f"Task repeats {self.module.repeat_count} times")
        return "  ·  ".join(parts)


def _pages(
    module: TaskModule, binding: TaskBinding, key: str, phase: TaskPhase, *, masking: bool,
) -> list[SequencePage]:
    timing = _OCCURRENCES[binding.occurrence]
    steps = module.steps
    if module.backward_counting:
        config = module.backward_counting
        steps = backward_counting_steps(BackwardCountingSpec(
            **config.model_dump(), start_number=min(max(1053, config.start_min), config.start_max),
        ))
    if not steps:
        return [SequencePage(key, module.name, timing, phase, module)]
    rows = []
    destinations = {rule.next_step_id for step in steps for rule in step.branch_rules}
    for step in steps:
        timing = _OCCURRENCES[binding.occurrence]
        if step.step_id in destinations:
            timing += "  ·  Branch target"
        name = step.heading or step.text or step.kind.value.replace("_", " ").capitalize()
        if masking:
            name = _MASKING_NAMES.get(step.step_id, name)
        if module.image_memory:
            name = "Study images" if phase == TaskPhase.PRE_CONDITION else "Recognition"
        if module.backward_counting:
            role = module.backward_counting.role
            if role == BackwardCountingRole.BASELINE:
                name = {"instruction": "Baseline instructions", "timed_feedback": "Baseline",
                        "questionnaire": "Baseline answer"}[step.kind.value]
            else:
                name = "Starting number" if role == BackwardCountingRole.LOAD_START else "Answer"
        if step.questions:
            for question in step.questions:
                title = name if module.backward_counting or masking else question.prompt
                rows.append(SequencePage(key, title, timing, phase, module, step, question))
        else:
            rows.append(SequencePage(key, name, timing, phase, module, step))
    return rows


def changed_task_conditions(original: ProjectFile, draft: ProjectFile) -> set[str]:
    """Count the net effect of shared content, private copies and assignments."""
    tasks = {module.task_id: module for module in original.task_modules}
    changed = {
        module.task_id for module in draft.task_modules if tasks.get(module.task_id) != module
    }
    previous = {condition.condition_id: condition for condition in original.conditions}
    affected: set[str] = set()
    for condition in draft.conditions:
        before = previous.get(condition.condition_id)
        if (
            before is None
            or before.pre_task_bindings != condition.pre_task_bindings
            or before.post_task_bindings != condition.post_task_bindings
            or any(binding.task_id in changed for binding in (
                *condition.pre_task_bindings, *condition.post_task_bindings,
            ))
        ):
            affected.add(condition.condition_id)
    return affected


def sequence(
    project: ProjectFile, condition_id: str, questions: dict[TaskPhase, set[str]],
) -> list[SequencePage]:
    """List the authored order without realizing branches, targets or session seeds."""
    condition = next(item for item in project.conditions if item.condition_id == condition_id)
    modules = {module.task_id: module for module in project.task_modules}
    linked = {
        task_id: modifier for modifier in project.condition_modifiers
        for task_id in [*modifier.pre_task_ids, *modifier.post_task_ids, modifier.baseline_task_id]
        if task_id
    }
    before = list(condition.pre_task_bindings)
    for binding in condition.pre_task_bindings:
        modifier = linked.get(binding.task_id)
        if modifier and modifier.baseline_task_id and not any(
            entry.task_id == modifier.baseline_task_id for entry in before
        ):
            before.insert(0, TaskBinding(
                task_id=modifier.baseline_task_id, occurrence=TaskOccurrence.FIRST_SESSION_ENTRY,
            ))
    rows: list[SequencePage] = []
    for phase, bindings, question_key in (
        (TaskPhase.PRE_CONDITION, before, PRE_QUESTIONS),
        (TaskPhase.POST_CONDITION, condition.post_task_bindings, POST_QUESTIONS),
    ):
        if phase == TaskPhase.POST_CONDITION:
            hz = effective_condition_base_hz(project, condition)
            rows.append(SequencePage(STREAM, "Stimulus stream", f"{hz:g} Hz"))
        for binding in bindings:
            module = modules.get(binding.task_id)
            if module is None:
                rows.append(SequencePage(CUSTOM, binding.task_id, "Missing task", phase))
                continue
            owner = linked.get(binding.task_id)
            key = owner.modifier_id if owner else (
                question_key if binding.task_id in questions[phase] else CUSTOM
            )
            rows.extend(_pages(
                module, binding, key, phase, masking=bool(owner and owner.masking),
            ))
    return rows


class _PageRows(QStyledItemDelegate):
    """Number the actual presentation order and keep timing visible on each row."""

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        page = index.data(PAGE)
        if not isinstance(page, SequencePage):
            return
        active = bool(option.state & QStyle.StateFlag.State_Selected)
        hovering = bool(option.state & QStyle.StateFlag.State_MouseOver)
        background = WORKSPACE_ACTIVE if active else WORKSPACE_HOVER if hovering else WORKSPACE_INK
        painter.save()
        try:
            rect = option.rect
            painter.fillRect(rect, QColor(background))
            if option.state & QStyle.StateFlag.State_HasFocus:
                painter.setPen(QColor(WORKSPACE_ACCENT))
                painter.drawRect(rect.adjusted(1, 1, -2, -2))
            font = QFont(option.font)
            font.setPixelSize(13)
            font.setWeight(QFont.Weight.DemiBold)
            align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            painter.setFont(font)
            painter.setPen(QColor(WORKSPACE_ACCENT if active else WORKSPACE_MUTED))
            if page.key == STREAM:
                x, y = rect.left() + 15, rect.center().y()
                for dx, length in enumerate((5, 11, 7, 15, 9, 5)):
                    painter.fillRect(
                        QRect(x + dx * 3, y - length // 2, 2, length), QColor(WORKSPACE_ACCENT),
                    )
            else:
                painter.drawText(rect.adjusted(15, 0, 0, 0), align, str(index.data(PAGE + 1)))
            text = " ".join(page.title.split())
            text_rect = rect.adjusted(47, 0, -10, 0)
            painter.setPen(QColor(WORKSPACE_FOREGROUND))
            painter.drawText(
                text_rect.translated(0, -9), align,
                QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, text_rect.width()),
            )
            font.setPixelSize(12)
            font.setWeight(QFont.Weight.Normal)
            painter.setFont(font)
            painter.setPen(QColor(WORKSPACE_ACCENT if active else WORKSPACE_MUTED))
            painter.drawText(
                text_rect.translated(0, 9), align,
                QFontMetrics(font).elidedText(page.timing, Qt.TextElideMode.ElideRight,
                                              text_rect.width()),
            )
        finally:
            painter.restore()


class SequenceList(QListWidget):
    """Persistent section controls survive selection changes and draft refreshes."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("modifier_added_list")
        self.setAccessibleName("Participant screens in order")
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setItemDelegate(_PageRows(self))
        self.before_button = self._header("Before")
        self.after_button = self._header("After")

    def _header(self, name: str) -> QPushButton:
        band = QWidget(self)
        band.setObjectName("sequence_band")
        line = QHBoxLayout(band)
        line.setContentsMargins(15, 2, 10, 2)
        label = QLabel(name, band)
        label.setObjectName("sequence_group")
        line.addWidget(label, 1)
        button = QPushButton("Add question", band)
        button.setAutoDefault(False)
        button.setObjectName(f"{'pre' if name == 'Before' else 'post'}_condition_questions_button")
        button.setProperty("sequenceAdd", "true")
        button.setAccessibleName(f"Add a question {name.lower()} the stream")
        line.addWidget(button)
        item = QListWidgetItem()
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        item.setSizeHint(QSize(0, 52))
        self.addItem(item)
        self.setItemWidget(item, band)
        return button

    def populate(
        self, pages: list[SequencePage], key: str | None, previous: SequencePage | None,
    ) -> None:
        for row in reversed(range(self.count())):
            if self.item(row).data(PAGE) is not None:
                self.takeItem(row)
        selected = fallback = first = None
        number = 0
        for page in pages:
            item = QListWidgetItem(page.title)
            item.setData(Qt.ItemDataRole.UserRole, page.key)
            item.setData(PAGE, page)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{page.title}. {page.timing}")
            item.setToolTip(f"{page.title}\n{page.rules}")
            if page.key != STREAM:
                number += 1
                item.setData(PAGE + 1, f"{number:02}")
            item.setSizeHint(QSize(0, 46 if page.key != STREAM else 54))
            after = page.phase == TaskPhase.POST_CONDITION
            self.insertItem(self.count() if after else self.count() - 1, item)
            if first is None and page.key != STREAM:
                first = item
            if page.key == key:
                if fallback is None:
                    fallback = item
                if previous and page.identity == previous.identity:
                    selected = item
        self.setCurrentItem(selected or fallback or first or self.item(1))


class Caption(QLabel):
    """Keep one line of real content visible and expose the full value to keyboard users."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._full = ""

    def setText(self, text: str) -> None:  # noqa: N802
        self._full = text
        self.setAccessibleName(text)
        self.setToolTip(text)
        self._render()

    def _render(self) -> None:
        super().setText(self.fontMetrics().elidedText(
            " ".join(self._full.split()), Qt.TextElideMode.ElideRight, self.contentsRect().width(),
        ))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._render()
