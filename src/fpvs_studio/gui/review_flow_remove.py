"""Condition-scoped Review edits. Media on disk is never changed by removal or undo."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

from fpvs_studio.core.attentional_blink_presets import RECALL_TASK_ID
from fpvs_studio.core.condition_modifiers import (
    ConditionModifier,
    modifier_condition_ids,
    modifier_task_ids,
    remove_modifier,
)
from fpvs_studio.core.masking import condition_masking
from fpvs_studio.core.models import Condition, ProjectFile
from fpvs_studio.core.task_assets import task_image_references
from fpvs_studio.core.task_models import TaskBinding, TaskPhase

if TYPE_CHECKING:
    from fpvs_studio.gui.document import ProjectDocument
    from fpvs_studio.gui.participant_sequence import SequencePage


@dataclass(frozen=True)
class _Revision:
    """Detect a replaced project as well as in-place edits during confirmation."""

    project: ProjectFile
    snapshot: ProjectFile

    def matches(self, document: ProjectDocument) -> bool:
        return document.project is self.project and self.project == self.snapshot


@dataclass(frozen=True)
class UndoRemoval:
    _before: ProjectFile
    _after: _Revision

    def can_undo(self, document: ProjectDocument) -> bool:
        return self._after.matches(document)

    def undo(self, document: ProjectDocument) -> None:
        if not self.can_undo(document):
            raise ValueError("The project changed. Undo would overwrite newer edits.")
        document.apply_condition_modifier_project(self._before)


@dataclass(frozen=True)
class Removal:
    label: str
    confirmation: str
    _source: _Revision
    _condition_id: str
    _page: SequencePage | None
    _owner: ConditionModifier | None

    def apply(self, document: ProjectDocument) -> UndoRemoval:
        """Publish exactly once, after validating all references in a detached draft."""
        if not self._source.matches(document):
            raise ValueError("The project changed. Select the screen again.")
        source = self._source.project
        if self._owner:
            owner = self._owner
            draft = remove_modifier(source, owner.modifier_id, [self._condition_id])
            if not modifier_condition_ids(draft, owner.modifier_id):
                owned = modifier_task_ids(owner)
                draft.condition_modifiers.remove(owner)
                draft.task_modules = [t for t in draft.task_modules if t.task_id not in owned]
        else:
            draft = source.model_copy(deep=True)
            condition = next(c for c in draft.conditions if c.condition_id == self._condition_id)
            if self._page is None:
                condition.instructions = ""
            else:
                _remove_page(draft, condition, self._page)
        result = ProjectFile.model_validate(draft.model_dump())
        undo = UndoRemoval(self._source.snapshot, _Revision(result, draft))
        document.apply_condition_modifier_project(result)
        return undo


def _bindings(condition: Condition, phase: TaskPhase) -> list[TaskBinding]:
    return (condition.pre_task_bindings if phase == TaskPhase.PRE_CONDITION
            else condition.post_task_bindings)


def _shared(project: ProjectFile, task_id: str) -> bool:
    return sum(
        binding.task_id == task_id for condition in project.conditions
        for phase in TaskPhase for binding in _bindings(condition, phase)
    ) > 1


def _remove_page(draft: ProjectFile, condition: Condition, page: SequencePage) -> None:
    assert page.module and page.phase and page.step
    key = page.module.task_id
    bindings = _bindings(condition, page.phase)
    binding = next(b for b in bindings if b.task_id == key)
    task = next(t for t in draft.task_modules if t.task_id == key)
    step_index = page.module.steps.index(page.step)
    shared = _shared(draft, key)
    if len(task.steps) == 1 and len(page.step.questions) <= 1:
        bindings.remove(binding)
        if not shared:
            draft.task_modules.remove(task)
        return

    if shared:
        # Other conditions (or the opposite phase) retain the original definition.
        task = task.model_copy(deep=True)
        task.task_id = f"{key}-{uuid4().hex[:8]}"
        draft.task_modules.append(task)
        binding.task_id = task.task_id
    step = task.steps[step_index]
    if page.question and len(step.questions) > 1:
        step.questions.remove(page.question)
        step.screen_designs.pop(page.question.question_id, None)
    else:
        task.steps.remove(step)


def removal_for(
    project: ProjectFile, condition_id: str, page: SequencePage | None, *,
    instructions: bool = False,
) -> Removal | None:
    """Offer a menu action only for an unambiguous, independently removable selection."""
    condition = next((c for c in project.conditions if c.condition_id == condition_id), None)
    if condition is None or condition_masking(project, condition):
        return None

    def action(label: str, message: str, owner: ConditionModifier | None = None) -> Removal:
        source = _Revision(project, project.model_copy(deep=True))
        return Removal(label, message, source, condition_id, page, owner)

    if page is None:
        if instructions and condition.instructions.strip():
            return action(
                "Clear instructions",
                f"Clear the instructions for “{condition.name}”? The start prompt stays in place.",
            )
        return None
    module = page.module
    if (module is None or page.phase is None or module.task_id == RECALL_TASK_ID
            or not any(t is module for t in project.task_modules)):
        return None
    key = module.task_id
    binding = next((b for b in _bindings(condition, page.phase) if b.task_id == key), None)
    if binding is None:
        return None  # Includes generated session baselines.
    owner = next((m for m in project.condition_modifiers if key in modifier_task_ids(m)), None)
    if owner:
        message = (f"Remove “{owner.name}” from “{condition.name}”? This removes its linked "
                   "screens before and after the stream.")
        if owner.baseline_task_id:
            shared = len(modifier_condition_ids(project, owner.modifier_id)) > 1
            message += (" Other conditions still use the baseline." if shared else
                        " The session baseline will also be removed.")
        return action("Remove linked activity", message, owner)

    step = page.step
    if (module.backward_counting or module.image_memory or step is None
            or not any(s is step for s in module.steps) or any(s.branch_rules for s in module.steps)
            or bool(step.questions) != bool(page.question)
            or (page.question and not any(q is page.question for q in step.questions))):
        return None
    whole = len(module.steps) == 1 and len(step.questions) <= 1
    noun = "question" if page.question else "screen"
    message = f"Remove this {noun} from “{condition.name}”?"
    if not whole and _shared(project, key):
        if task_image_references(module):
            return None  # A private copy of shared media needs the full editor.
        message += " Other assignments keep the original task."
    if whole and binding.replaces_condition_start_gate:
        message += " The standard start prompt will return."
    return action(f"Remove {noun}", message)
