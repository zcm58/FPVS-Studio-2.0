"""Editable condition task drafts, core-model adapters and deferred media copy plans."""

from __future__ import annotations

import copy
import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal

from fpvs_studio.core.enums import PresentationUnit
from fpvs_studio.core.participant_design import ScreenDesign
from fpvs_studio.core.task_models import (
    BackwardCountingConfig,
    ImageMemoryConfig,
    TaskBinding,
    TaskBranchOperator,
    TaskBranchRule,
    TaskDisplayItem,
    TaskFontFamily,
    TaskItemModality,
    TaskLayoutMode,
    TaskModule,
    TaskOccurrence,
    TaskOption,
    TaskQuestion,
    TaskQuestionKind,
    TaskStep,
    TaskSubmissionMode,
)
from fpvs_studio.core.task_models import (
    TaskStepKind as CoreTaskStepKind,
)

if TYPE_CHECKING:
    from fpvs_studio.gui.document import ProjectDocument

TaskStepKind = Literal[
    "instruction",
    "study",
    "choice_grid",
    "questionnaire",
    "raw_key",
    "timed_feedback",
]
QuestionKind = Literal[
    "single_choice",
    "multiple_choice",
    "short_text",
    "long_text",
    "numeric",
    "rating",
]

_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


TASK_IMAGE_SUFFIXES = frozenset({".jpeg", ".jpg", ".png"})


@dataclass
class TaskOptionDraft:
    """One display item or response option in a task step."""

    option_id: str
    label: str = ""
    image_path: str | None = None
    source_path: Path | None = None
    selectable: bool = True
    correct: bool | None = None
    score: float | None = None
    x_degrees: float = 0.0
    y_degrees: float = 0.0
    width_degrees: float | None = None
    height_degrees: float | None = None
    unit: str = "degrees"
    shape: Literal["circle"] | None = None
    color_rgb: tuple[float, float, float] | None = None
    line_color_rgb: tuple[float, float, float] | None = None
    line_width_px: float = 1.0
    circle_edges: int | None = None
    text_alignment: Literal["left", "center", "right"] = "center"


@dataclass
class TaskBranchRuleDraft:
    """One bounded conditional jump retained losslessly by the GUI draft."""

    rule_id: str
    question_id: str
    operator: str = "equals"
    expected_values: list[str] = field(default_factory=list)
    expected_numeric: float | None = None
    next_step_id: str = ""


@dataclass
class TaskQuestionDraft:
    """One neutral questionnaire question."""

    question_id: str
    kind: QuestionKind = "single_choice"
    prompt: str = "Question"
    required: bool = True
    options: list[TaskOptionDraft] = field(default_factory=list)
    minimum_selections: int | None = None
    maximum_selections: int | None = None
    minimum_value: float = 1.0
    maximum_value: float = 5.0
    step_value: float = 1.0
    randomize_options: bool = False
    minimum_label: str = ""
    maximum_label: str = ""
    maximum_text_length: int = 2_000
    correct_text: str | None = None
    branch_operator: str = "equals"
    branch_match_value: str = ""
    branch_target_step_id: str = ""
    branch_rule_id: str = ""
    validation_error: str = ""
    # Keep presentation attached to its row while an author edits a question ID.
    page_design: ScreenDesign | None = field(default=None, compare=False, repr=False)


@dataclass
class TaskStepDraft:
    """GUI-local draft for one ordered task step."""

    step_id: str
    kind: TaskStepKind = "instruction"
    title: str = "Instruction"
    prompt: str = ""
    font_family: str = TaskFontFamily.ARIAL.value
    degree_geometry: Literal["visual_angle", "linear"] = "visual_angle"
    prompt_x: float = 0.0
    prompt_y: float = 0.0
    prompt_unit: str = "degrees"
    prompt_height: float | None = None
    prompt_width: float | None = None
    continue_key: str | None = "space"
    advance_keys: list[str] = field(default_factory=list)
    timeout_seconds: float | None = None
    duration_seconds: float | None = None
    layout_mode: str = "responsive_grid"
    columns: int | None = 4
    repeat_count: int = 1
    maximum_attempts: int = 1
    retry_on_invalid: bool = False
    retry_on_incorrect: bool = False
    complete_after_one_valid_choice: bool = True
    minimum_selections: int = 1
    maximum_selections: int = 1
    allow_duplicate_choices_across_repeats: bool = True
    randomize_options: bool = False
    randomize_positions: bool = False
    submission_mode: str = "immediate"
    submit_label: str = "Submit"
    show_footer: bool = True
    require_response: bool = False
    options: list[TaskOptionDraft] = field(default_factory=list)
    questions: list[TaskQuestionDraft] = field(default_factory=list)
    branch_rules: list[TaskBranchRuleDraft] = field(default_factory=list)
    validation_error: str = ""
    screen_designs: dict[str, ScreenDesign] = field(default_factory=dict)


@dataclass
class TaskModuleDraft:
    """Reusable project task module plus one condition binding's occurrence rule."""

    module_id: str
    title: str
    occurrence: str = "every_entry"
    replaces_condition_start_gate: bool = False
    repeat_count: int = 1
    steps: list[TaskStepDraft] = field(default_factory=list)
    backward_counting: BackwardCountingConfig | None = None
    image_memory: ImageMemoryConfig | None = None
    simple_post_questions: bool = False


@dataclass
class ConditionTaskFlowDraft:
    """GUI-local ordered task flow for one condition."""

    pre_modules: list[TaskModuleDraft] = field(default_factory=list)
    post_modules: list[TaskModuleDraft] = field(default_factory=list)


def _slug_base(value: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or fallback


def unique_id(prefix: str, existing: set[str]) -> str:
    base = _slug_base(prefix, "item")
    candidate = base
    suffix = 2
    while candidate in existing:
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


def split_keys(value: str) -> list[str]:
    return [item.strip().lower() for item in re.split(r"[,;\s]+", value) if item.strip()]


def format_keys(keys: list[str]) -> str:
    return ", ".join(keys)


def _format_branch_values(values: list[str]) -> str:
    output = io.StringIO(newline="")
    csv.writer(output, lineterminator="\n").writerow(values)
    return output.getvalue().removesuffix("\n")


def _parse_branch_values(value: str) -> list[str]:
    if not value:
        return []
    return next(csv.reader(io.StringIO(value, newline="")), [])


def default_question_draft(
    *,
    question_id: str = "question-1",
    kind: QuestionKind = "single_choice",
) -> TaskQuestionDraft:
    options: list[TaskOptionDraft] = []
    if kind in {"single_choice", "multiple_choice"}:
        options = [
            TaskOptionDraft(option_id="option-1", label="Option 1"),
            TaskOptionDraft(option_id="option-2", label="Option 2"),
        ]
    return TaskQuestionDraft(
        question_id=question_id,
        kind=kind,
        prompt="Question",
        options=options,
    )


def new_task_step_draft(
    *,
    step_id: str,
    kind: str,
    title: str,
) -> TaskStepDraft:
    step = TaskStepDraft(
        step_id=step_id,
        kind=kind,  # type: ignore[arg-type]
        title=title,
        continue_key="space" if kind in {"instruction", "study"} else None,
        require_response=kind in {"choice_grid", "questionnaire", "raw_key"},
    )
    if kind == "questionnaire":
        step.questions = [default_question_draft()]
        step.submission_mode = "explicit"
    elif kind == "raw_key":
        step.advance_keys = ["space"]
    elif kind == "timed_feedback":
        step.duration_seconds = 1.0
    return step


@dataclass(frozen=True)
class PendingTaskAssetCopy:
    """One validated source-to-project copy performed only when Apply succeeds."""

    source: Path
    relative_target: str


def condition_task_flow_from_document(
    document: ProjectDocument,
    condition_id: str,
) -> ConditionTaskFlowDraft:
    """Build a detached GUI draft from one condition and project-owned modules."""

    condition = document.get_condition(condition_id)
    if condition is None:
        raise ValueError(f"Unknown condition '{condition_id}'.")
    modules = {module.task_id: module for module in document.project.task_modules}

    def bound_modules(bindings: list[TaskBinding]) -> list[TaskModuleDraft]:
        drafts: list[TaskModuleDraft] = []
        for binding in bindings:
            module = modules.get(binding.task_id)
            if module is None:
                raise ValueError(
                    f"Condition '{condition.name}' references missing task module "
                    f"'{binding.task_id}'."
                )
            drafts.append(module_to_draft(module, binding))
        return drafts

    return ConditionTaskFlowDraft(
        pre_modules=bound_modules(condition.pre_task_bindings),
        post_modules=bound_modules(condition.post_task_bindings),
    )


def module_to_draft(module: TaskModule, binding: TaskBinding) -> TaskModuleDraft:
    return TaskModuleDraft(
        module_id=module.task_id,
        title=module.name,
        occurrence=binding.occurrence.value,
        replaces_condition_start_gate=binding.replaces_condition_start_gate,
        repeat_count=module.repeat_count,
        simple_post_questions=module.simple_post_questions,
        steps=[step_to_draft(step) for step in module.steps],
        backward_counting=(
            module.backward_counting.model_copy(deep=True)
            if module.backward_counting is not None else None
        ),
        image_memory=module.image_memory.model_copy(deep=True) if module.image_memory else None,
    )


def step_to_draft(step: TaskStep) -> TaskStepDraft:
    options = [
        TaskOptionDraft(
            option_id=item.item_id,
            label=item.text or Path(item.image_path or item.item_id).stem,
            image_path=item.image_path,
            selectable=item.selectable,
            correct=item.correct,
            score=item.score,
            x_degrees=item.x,
            y_degrees=item.y,
            width_degrees=item.width,
            height_degrees=item.height,
            unit=item.unit.value,
            shape="circle" if item.modality == TaskItemModality.CIRCLE else None,
            color_rgb=item.color_rgb,
            line_color_rgb=item.line_color_rgb,
            line_width_px=item.line_width_px,
            circle_edges=item.circle_edges,
            text_alignment=item.text_alignment,
        )
        for item in step.items
    ]
    branch_rules = [
        TaskBranchRuleDraft(
            rule_id=rule.rule_id,
            question_id=rule.question_id,
            operator=rule.operator.value,
            expected_values=list(rule.expected_values),
            expected_numeric=rule.expected_numeric,
            next_step_id=rule.next_step_id,
        )
        for rule in step.branch_rules
    ]
    branch_by_question: dict[str, list[TaskBranchRuleDraft]] = {}
    for rule in branch_rules:
        branch_by_question.setdefault(rule.question_id, []).append(rule)
    questions: list[TaskQuestionDraft] = []
    for question in step.questions:
        rules = branch_by_question.get(question.question_id, [])
        primary_rule: TaskBranchRuleDraft | None = rules[0] if rules else None
        branch_value = ""
        branch_target = ""
        branch_operator = "equals"
        if primary_rule is not None:
            branch_target = primary_rule.next_step_id
            branch_operator = primary_rule.operator
            if primary_rule.expected_numeric is not None:
                branch_value = repr(primary_rule.expected_numeric)
            elif primary_rule.expected_values:
                branch_value = _format_branch_values(primary_rule.expected_values)
        questions.append(
            TaskQuestionDraft(
                question_id=question.question_id,
                kind=question.kind.value,
                prompt=question.prompt,
                required=question.required,
                options=[
                    TaskOptionDraft(
                        option_id=option.option_id,
                        label=option.label,
                        image_path=option.image_path,
                        selectable=option.selectable,
                        correct=option.correct,
                        score=option.score,
                    )
                    for option in question.options
                ],
                minimum_selections=question.min_selections,
                maximum_selections=question.max_selections,
                minimum_value=question.min_value if question.min_value is not None else 1.0,
                maximum_value=question.max_value if question.max_value is not None else 5.0,
                step_value=question.step if question.step is not None else 0.0,
                randomize_options=question.randomize_options,
                minimum_label=question.min_label or "",
                maximum_label=question.max_label or "",
                maximum_text_length=question.max_text_length,
                correct_text=question.correct_text,
                branch_operator=branch_operator,
                branch_match_value=branch_value,
                branch_target_step_id=branch_target,
                branch_rule_id=(
                    primary_rule.rule_id if primary_rule is not None else ""
                ),
            )
        )
    return TaskStepDraft(
        step_id=step.step_id,
        kind=step.kind.value,
        title=step.heading,
        prompt=step.text,
        font_family=step.font_family.value,
        degree_geometry=step.degree_geometry,
        prompt_x=step.prompt_x,
        prompt_y=step.prompt_y,
        prompt_unit=step.prompt_unit.value,
        prompt_height=step.prompt_height,
        prompt_width=step.prompt_width,
        continue_key=step.continue_key,
        advance_keys=list(step.allowed_keys),
        timeout_seconds=step.timeout_seconds,
        duration_seconds=step.duration_seconds,
        layout_mode=step.layout_mode.value,
        columns=step.columns,
        repeat_count=step.repeat_count,
        maximum_attempts=step.max_attempts,
        retry_on_invalid=step.retry_on_invalid,
        retry_on_incorrect=step.retry_on_incorrect,
        complete_after_one_valid_choice=(
            step.kind == CoreTaskStepKind.CHOICE_GRID
            and step.min_selections == 1
            and step.max_selections == 1
        ),
        minimum_selections=step.min_selections,
        maximum_selections=step.max_selections,
        allow_duplicate_choices_across_repeats=(step.allow_duplicate_selections_across_repeats),
        randomize_options=step.randomize_options,
        randomize_positions=step.randomize_positions,
        submission_mode=step.submission_mode.value,
        submit_label=step.submit_label,
        show_footer=step.show_footer,
        require_response=step.require_response,
        options=options,
        questions=questions,
        branch_rules=branch_rules,
        screen_designs=copy.deepcopy(step.screen_designs),
    )


def build_condition_task_models(
    draft: ConditionTaskFlowDraft,
    *,
    project_root: Path,
) -> tuple[list[TaskModule], list[TaskBinding], list[TaskBinding], list[PendingTaskAssetCopy]]:
    """Validate a GUI draft and return persisted models plus deferred asset copies."""

    planned = copy.deepcopy(draft)
    copies = _plan_task_assets(planned, project_root=project_root)
    all_modules = [*planned.pre_modules, *planned.post_modules]
    module_by_id: dict[str, TaskModule] = {}
    for module_draft in all_modules:
        model = module_from_draft(module_draft)
        existing = module_by_id.get(model.task_id)
        if existing is not None and existing != model:
            raise ValueError(
                f"Reusable module ID '{model.task_id}' has conflicting definitions. "
                "Use a distinct module ID or make both bindings identical."
            )
        module_by_id[model.task_id] = model
    pre_bindings = [
        TaskBinding(
            task_id=module.module_id,
            occurrence=TaskOccurrence(module.occurrence),
            replaces_condition_start_gate=module.replaces_condition_start_gate,
        )
        for module in planned.pre_modules
    ]
    post_bindings = [
        TaskBinding(
            task_id=module.module_id,
            occurrence=TaskOccurrence(module.occurrence),
            replaces_condition_start_gate=False,
        )
        for module in planned.post_modules
    ]
    return list(module_by_id.values()), pre_bindings, post_bindings, copies


def _plan_task_assets(
    draft: ConditionTaskFlowDraft,
    *,
    project_root: Path,
) -> list[PendingTaskAssetCopy]:
    copies: list[PendingTaskAssetCopy] = []
    reserved: set[str] = set()
    source_targets: dict[tuple[str, Path], str] = {}
    root = project_root.resolve(strict=True)

    def plan_option(module: TaskModuleDraft, option: TaskOptionDraft) -> None:
        if option.source_path is None and option.image_path:
            candidate = root / Path(option.image_path)
            try:
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(root)
            except (OSError, RuntimeError, ValueError) as exc:
                raise ValueError(
                    f"Task image is missing or outside the project: {option.image_path}"
                ) from exc
            if not resolved.is_file():
                raise ValueError(f"Task image is not a file: {option.image_path}")
            parts = PurePosixPath(option.image_path).parts
            if len(parts) < 4 or parts[:3] != (
                "stimuli",
                "task-assets",
                module.module_id,
            ):
                option.source_path = resolved
                option.image_path = None
        if option.source_path is None:
            return
        try:
            source = option.source_path.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"Task image is missing: {option.source_path}") from exc
        if not source.is_file() or source.suffix.lower() not in TASK_IMAGE_SUFFIXES:
            raise ValueError(f"Task image is missing or unsupported: {source}")
        key = (module.module_id, source)
        existing_target = source_targets.get(key)
        if existing_target is None:
            base = Path("stimuli") / "task-assets" / module.module_id
            relative = (base / source.name).as_posix()
            if relative.casefold() in reserved:
                raise ValueError(
                    f"More than one task image would use '{relative}'. Rename one "
                    "source image before importing it."
                )
            existing_target = relative
            source_targets[key] = relative
            reserved.add(relative.casefold())
            target = root / Path(relative)
            if not target.exists() or target.resolve() != source:
                copies.append(
                    PendingTaskAssetCopy(
                        source=source,
                        relative_target=relative,
                    )
                )
        option.image_path = existing_target
        option.source_path = None

    for module in [*draft.pre_modules, *draft.post_modules]:
        if not _ID_RE.fullmatch(module.module_id):
            continue
        for step in module.steps:
            for option in step.options:
                plan_option(module, option)
            for question in step.questions:
                for option in question.options:
                    plan_option(module, option)
    return copies


def module_from_draft(module: TaskModuleDraft) -> TaskModule:
    return TaskModule(
        task_id=module.module_id,
        name=module.title,
        repeat_count=module.repeat_count,
        simple_post_questions=module.simple_post_questions,
        steps=[_step_from_draft(step) for step in module.steps],
        backward_counting=(
            BackwardCountingConfig.model_validate(module.backward_counting.model_dump())
            if module.backward_counting is not None else None
        ),
        image_memory=module.image_memory.model_copy(deep=True) if module.image_memory else None,
    )


def _step_from_draft(step: TaskStepDraft) -> TaskStep:
    if step.validation_error:
        raise ValueError(step.validation_error)
    kind = CoreTaskStepKind(step.kind)
    items = [_display_item_from_draft(option) for option in step.options]
    questions = [question_from_draft(question) for question in step.questions]
    branch_rules = _branch_rules_from_draft(step)
    allowed_keys = list(dict.fromkeys(step.advance_keys))
    continue_key = step.continue_key
    minimum = step.minimum_selections
    maximum = step.maximum_selections
    if kind == CoreTaskStepKind.CHOICE_GRID and step.complete_after_one_valid_choice:
        minimum = maximum = 1
    if kind != CoreTaskStepKind.CHOICE_GRID:
        minimum = maximum = 1
    duration = step.duration_seconds
    columns = step.columns if step.layout_mode == "responsive_grid" else None
    return TaskStep(
        step_id=step.step_id,
        kind=kind,
        heading=step.title,
        text=step.prompt,
        font_family=TaskFontFamily(step.font_family),
        degree_geometry=step.degree_geometry,
        prompt_x=step.prompt_x,
        prompt_y=step.prompt_y,
        prompt_unit=PresentationUnit(step.prompt_unit),
        prompt_height=step.prompt_height,
        prompt_width=step.prompt_width,
        layout_mode=TaskLayoutMode(step.layout_mode),
        columns=columns,
        items=items,
        questions=questions if kind == CoreTaskStepKind.QUESTIONNAIRE else [],
        continue_key=continue_key,
        allowed_keys=allowed_keys,
        duration_seconds=duration,
        timeout_seconds=step.timeout_seconds,
        repeat_count=step.repeat_count,
        max_attempts=step.maximum_attempts,
        retry_on_invalid=step.retry_on_invalid,
        retry_on_incorrect=step.retry_on_incorrect,
        randomize_options=step.randomize_options,
        randomize_positions=step.randomize_positions,
        submission_mode=TaskSubmissionMode(step.submission_mode),
        submit_label=step.submit_label,
        show_footer=step.show_footer,
        require_response=step.require_response,
        min_selections=minimum,
        max_selections=maximum,
        allow_duplicate_selections_across_repeats=(step.allow_duplicate_choices_across_repeats),
        branch_rules=branch_rules,
        screen_designs=copy.deepcopy(step.screen_designs),
    )


def _display_item_from_draft(option: TaskOptionDraft) -> TaskDisplayItem:
    image = option.image_path is not None
    selectable = option.selectable
    return TaskDisplayItem(
        item_id=option.option_id,
        modality=(TaskItemModality.CIRCLE if option.shape == "circle"
                  else TaskItemModality.IMAGE if image else TaskItemModality.TEXT),
        text=None if image or option.shape else option.label,
        image_path=option.image_path if image else None,
        x=option.x_degrees,
        y=option.y_degrees,
        width=option.width_degrees,
        height=option.height_degrees,
        unit=PresentationUnit(option.unit),
        color_rgb=option.color_rgb,
        line_color_rgb=option.line_color_rgb,
        line_width_px=option.line_width_px,
        circle_edges=option.circle_edges,
        text_alignment=option.text_alignment,
        selectable=selectable,
        correct=option.correct if selectable else None,
        score=option.score if selectable else None,
    )


def question_from_draft(question: TaskQuestionDraft) -> TaskQuestion:
    if question.validation_error:
        raise ValueError(question.validation_error)
    kind = TaskQuestionKind(question.kind)
    choice = kind in {
        TaskQuestionKind.SINGLE_CHOICE,
        TaskQuestionKind.MULTIPLE_CHOICE,
    }
    numeric = kind in {TaskQuestionKind.NUMERIC, TaskQuestionKind.RATING}
    options = (
        [
            TaskOption(
                option_id=option.option_id,
                label=option.label,
                image_path=option.image_path,
                selectable=option.selectable,
                correct=option.correct if option.selectable else None,
                score=option.score if option.selectable else None,
            )
            for option in question.options
        ]
        if choice
        else []
    )
    minimum = question.minimum_selections if choice else None
    maximum = question.maximum_selections if choice else None
    if kind == TaskQuestionKind.SINGLE_CHOICE:
        if minimum is not None and minimum > 1:
            raise ValueError("Single-choice minimum selections cannot exceed one.")
        if maximum is not None and maximum != 1:
            raise ValueError("Single-choice maximum selections must be one when set.")
    return TaskQuestion(
        question_id=question.question_id,
        kind=kind,
        prompt=question.prompt,
        required=question.required,
        options=options,
        randomize_options=question.randomize_options,
        min_selections=minimum,
        max_selections=maximum,
        min_value=question.minimum_value if numeric else None,
        max_value=question.maximum_value if numeric else None,
        step=(question.step_value or None) if numeric else None,
        min_label=question.minimum_label or None,
        max_label=question.maximum_label or None,
        max_text_length=question.maximum_text_length,
        correct_text=question.correct_text if kind == TaskQuestionKind.SHORT_TEXT else None,
    )


def _branch_rules_from_draft(step: TaskStepDraft) -> list[TaskBranchRule]:
    """Merge editable primary routes into the lossless rule collection."""

    rule_drafts = {rule.rule_id: copy.deepcopy(rule) for rule in step.branch_rules}
    rule_order = [rule.rule_id for rule in step.branch_rules]
    for question in step.questions:
        rule_id = question.branch_rule_id
        if not question.branch_target_step_id:
            if rule_id:
                rule_drafts.pop(rule_id, None)
                rule_order = [item for item in rule_order if item != rule_id]
            continue
        if not rule_id:
            rule_id = unique_id(
                f"{question.question_id}-route",
                set(rule_drafts),
            )
            rule_order.append(rule_id)
        operator = TaskBranchOperator(question.branch_operator)
        expected_numeric = None
        expected_values: list[str] = []
        if operator in {
            TaskBranchOperator.GREATER_THAN,
            TaskBranchOperator.LESS_THAN,
        }:
            try:
                expected_numeric = float(question.branch_match_value)
            except ValueError as exc:
                raise ValueError(
                    f"Question '{question.question_id}' needs a numeric branch value."
                ) from exc
        elif operator != TaskBranchOperator.ANSWERED:
            expected_values = _parse_branch_values(question.branch_match_value)
        rule_drafts[rule_id] = TaskBranchRuleDraft(
            rule_id=rule_id,
            question_id=question.question_id,
            operator=operator.value,
            expected_values=expected_values,
            expected_numeric=expected_numeric,
            next_step_id=question.branch_target_step_id,
        )
    return [
        TaskBranchRule(
            rule_id=rule_drafts[rule_id].rule_id,
            question_id=rule_drafts[rule_id].question_id,
            operator=TaskBranchOperator(rule_drafts[rule_id].operator),
            expected_values=rule_drafts[rule_id].expected_values,
            expected_numeric=rule_drafts[rule_id].expected_numeric,
            next_step_id=rule_drafts[rule_id].next_step_id,
        )
        for rule_id in rule_order
        if rule_id in rule_drafts
    ]
