"""Read-only projection of Setup's authored screens. No assets or session seeds are realized."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from itertools import groupby

from fpvs_studio.core.attentional_blink_presets import RECALL_TASK_ID
from fpvs_studio.core.compiler_conditions import ordered_conditions
from fpvs_studio.core.compiler_tasks import _binding_applies
from fpvs_studio.core.condition_timing import (
    condition_stream_duration_seconds,
    effective_condition_base_hz,
)
from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.masking import condition_masking, is_masking_project
from fpvs_studio.core.models import Condition, ProjectFile
from fpvs_studio.core.randomization import effective_randomization_modes
from fpvs_studio.core.session_ordering import (
    active_saved_condition_order,
    condition_order_blocks,
    condition_presentation_counts,
    constrained_condition_order,
    randomized_condition_blocks,
    session_presentation_count,
)
from fpvs_studio.core.task_models import (
    BackwardCountingRole,
    TaskOccurrence,
    TaskPhase,
    TaskQuestionKind,
    TaskStepKind,
)
from fpvs_studio.gui.gaussian_background_dialog import (
    aperture_name,
    aperture_summary,
    background_name,
    background_summary,
)
from fpvs_studio.gui.participant_sequence import CUSTOM, STREAM, SequencePage, sequence
from fpvs_studio.gui.post_questions_dialog import validate_question_editor_module

# A long visit is a design overview. Avoid creating a widget tree per presentation.
_MAX_EXPANDED = 24


@dataclass(frozen=True)
class Node:
    label: str
    detail: str = ""
    icon: str = "text"
    route: str = ""
    condition_id: str = ""
    page: SequencePage | None = None
    tooltip: str = ""
    pages: tuple[SequencePage, ...] = ()
    stack_detail: bool = False


@dataclass(frozen=True)
class Row:
    condition_id: str
    before: tuple[Node, ...]
    stream: Node
    after: tuple[Node, ...]
    can_add: bool


@dataclass(frozen=True)
class Group:
    title: str
    hint: str
    shuffled: bool
    rows: tuple[Row, ...]
    finish: tuple[Node, ...] = ()


@dataclass(frozen=True)
class Flow:
    start: tuple[Node, ...]
    groups: tuple[Group, ...]
    finish: tuple[Node, ...]
    summary: str


@dataclass(frozen=True)
class _Block:
    title: str
    hint: str
    shuffled: bool
    order: list[str]
    variant: str = ""
    catch_index: int | None = None
    compact: bool = False


def _ordinary(
    project: ProjectFile, ordinary: list[Condition], seed: int, compact: bool,
) -> list[_Block]:
    if not ordinary:
        return []
    session = project.settings.session
    counts = condition_presentation_counts(project, ordinary)
    native = project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
    fixed = not native and effective_randomization_modes(project).condition_order == "fixed"
    if any(binding.occurrence in {TaskOccurrence.FIRST_STREAM_GROUP_ENTRY,
                                  TaskOccurrence.LAST_STREAM_GROUP_ENTRY}
           for item in ordinary for binding in (*item.pre_task_bindings, *item.post_task_bindings)):
        return [_Block("Check task rules", "Stream group rules require masking", False,
                       list(counts), compact=True)]
    if compact:
        title = ("Fixed order" if fixed else
                 "Randomized conditions" if len(counts) > 1 else "Conditions")
        return [_Block(title, "Grouped by condition · repeats shown", False, list(counts),
                       compact=True)]
    orders: list[list[str]]
    try:
        if native:
            rng = random.Random(seed)
            orders = ([list(counts) * session.block_count] if session.randomize_across_blocks
                      else [list(counts) for _ in range(session.block_count)])
            for block in orders:
                rng.shuffle(block)
        else:
            saved = active_saved_condition_order(project) if fixed else None
            if fixed:
                seed = session.session_seed
            if session.condition_ordering == "randomized_blocks":
                orders = (condition_order_blocks(saved, counts) if saved is not None
                          else randomized_condition_blocks(counts, seed=seed))
            else:
                orders = [saved or constrained_condition_order(counts, rng=random.Random(seed))]
    except ValueError as error:
        return [_Block("Check condition order", str(error), False, list(counts), compact=True)]
    # Two unequal counts force a single alternating order when repeats cannot touch.
    forced = not native and len(counts) == 2 and len(set(counts.values())) == 2
    shuffle = not fixed and len(counts) > 1 and not forced
    title = "Randomized conditions" if shuffle else "Fixed order" if fixed else "Conditions"
    hint = ("One possible order" if shuffle else
            "Saved order" if fixed and session.saved_condition_order else "")
    return [
        _Block(title if len(orders) == 1 else f"Block {i}", hint, shuffle, order)
        for i, order in enumerate(orders, 1)
    ]


def _blocks(project: ProjectFile, seed: int, compact: bool) -> list[_Block]:
    ordinary: list[Condition] = []
    variants: dict[str, list[Condition]] = {}
    for condition in ordered_conditions(project):
        masking = condition_masking(project, condition)
        if masking:
            variants.setdefault(masking.variant, []).append(condition)
        else:
            ordinary.append(condition)
    blocks = _ordinary(project, ordinary, seed, compact)
    masks: list[_Block] = []
    rng = random.Random(seed)
    for variant, items in variants.items():
        settings = condition_masking(project, items[0])
        assert settings is not None
        counts = [item.condition_id for item in items if not item.masking_catch]
        catch = next((item.condition_id for item in items if item.masking_catch), None)
        order: list[str] = []
        catch_index = None
        shuffle = len(counts) > 1 or len(variants) > 1 or bool(catch or settings.catch_trial)
        hint = "One possible order" if shuffle else "Fixed final block" if ordinary else ""
        if compact or not counts:
            order = [item.condition_id for item in items]
            hint = "Grouped by condition" + (" · 1 catch" if catch or settings.catch_trial else "")
        else:
            for _ in range(project.settings.session.block_count):
                batch = counts.copy()
                rng.shuffle(batch)
                order.extend(batch)
            if catch or settings.catch_trial:
                target = catch or rng.choice(counts)
                catch_index = rng.randrange(len(order) + 1)
                order.insert(catch_index, target)
        masks.append(_Block(f"{variant.title()} masking", hint, shuffle and not compact, order,
                            variant, catch_index, compact))
    if not compact:
        rng.shuffle(masks)
    return blocks + masks


def _question_ids(project: ProjectFile) -> dict[TaskPhase, set[str]]:
    """Use the editor's exact compatibility check, including shared or specially bound sets."""
    result: dict[TaskPhase, set[str]] = {phase: set() for phase in TaskPhase}
    for module in project.task_modules:
        if not any(step.questions for step in module.steps):
            continue
        phase = (TaskPhase.POST_CONDITION if module.simple_post_questions
                 else TaskPhase.PRE_CONDITION)
        try:
            validate_question_editor_module(project, module, phase)
        except ValueError:
            continue
        result[phase].add(module.task_id)
    return result


def _node(key: str, pages: tuple[SequencePage, ...], variant: str = "") -> Node:
    page = pages[0]
    module, step = page.module, page.step
    label, detail, icon = page.title, "", "text"
    if module and module.backward_counting:
        config = module.backward_counting
        if config.role == BackwardCountingRole.BASELINE:
            label, detail, icon = "Counting baseline", f"{config.duration_seconds:g} s", "timer"
        elif config.role == BackwardCountingRole.LOAD_START:
            label, icon = f"Count back by {config.subtraction_step}", "number"
        else:
            label, icon = "Enter final number", "input"
    elif module and module.image_memory:
        supplied = len(step.items) if step else 0
        if page.phase == TaskPhase.PRE_CONDITION:
            label, icon = "Remember 4 images", "images"
            if supplied != 4:
                label, detail = "Study images", f"{supplied} of 4"
        else:
            label, icon = "Choose 4 of 8", "grid"
            if supplied != 8:
                label, detail = "Recognition images", f"{supplied} of 8"
    elif variant and step and step.step_id == "masking-instructions":
        label = f"{variant.title()} instructions"
        icon = "color" if variant == "color" else "text"
        detail = "+ fixation" if len(pages) > 1 else ""
    elif variant and step and step.step_id == "masking-pas":
        label, detail, icon = "Masking questions", str(len(pages)), "choice"
    elif page.question:
        icon = {
            TaskQuestionKind.NUMERIC: "number", TaskQuestionKind.RATING: "rating",
            TaskQuestionKind.SHORT_TEXT: "input", TaskQuestionKind.LONG_TEXT: "input",
        }.get(page.question.kind, "choice")
    elif step:
        if (page.key == CUSTOM and step.step_id == "break"
                and step.kind == TaskStepKind.INSTRUCTION):
            label, icon = "Break", "pause"
        elif variant and step.step_id in {"masking-break", "masking-break-fixation",
                                          "masking-thanks"}:
            label, icon = {
                "masking-break": ("Break", "pause"), "masking-break-fixation": ("Fixation", "fix"),
                "masking-thanks": ("Thank you", "finish"),
            }[step.step_id]
        elif step.kind == TaskStepKind.STUDY:
            icon = "images"
        elif step.kind == TaskStepKind.CHOICE_GRID:
            icon = "grid"
    tooltip = "\n".join(f"{p.title} · {p.rules}" for p in pages)
    return Node(label, detail, icon, "screen", key, page, tooltip, pages)


def _nodes(key: str, pages: list[SequencePage], variant: str) -> list[Node]:
    """Group only related, consecutive masking steps. Preserve each target for editing."""
    def cluster(page: SequencePage) -> str:
        if variant and page.step:
            if page.step.step_id in {"masking-instructions", "masking-start-fixation"}:
                return "intro"
            if page.step.step_id in {"masking-pas", "masking-identification", "masking-frequency"}:
                return "questions"
        if page.module and page.module.backward_counting:
            return page.module.task_id
        return ""

    nodes = []
    for name, members in groupby(pages, cluster):
        if name:
            nodes.append(_node(key, tuple(members), variant))
        else:
            nodes.extend(_node(key, (p,), variant) for p in members)
    return nodes


def _row(
    project: ProjectFile, condition: Condition, pages: list[SequencePage], block: _Block,
    index: int, global_index: int, occurrence: int, total: int, duration: float | None,
) -> Row:
    key = condition.condition_id
    pre, post = TaskPhase.PRE_CONDITION, TaskPhase.POST_CONDITION
    active = {
        (phase, binding.task_id): binding
        for phase, bindings in ((pre, condition.pre_task_bindings),
                                (post, condition.post_task_bindings))
        for binding in bindings if block.compact or _binding_applies(
            binding, block_index=occurrence, block_count=total, global_order_index=global_index,
            stream_group_index=index if block.variant else None,
            stream_group_count=len(block.order) if block.variant else None,
        )
    }
    visible = [p for p in pages if p.key != STREAM and (
        not p.module or (p.phase, p.module.task_id) in active
    )]
    before = _nodes(key, [p for p in visible if p.phase == pre], block.variant)
    after = _nodes(key, [p for p in visible if p.phase == post], block.variant)
    replaced = any(
        phase == pre and binding.replaces_condition_start_gate and (
            not block.compact or binding.occurrence == TaskOccurrence.EVERY_ENTRY
        )
        for (phase, _), binding in active.items()
    )
    if not block.variant and (not replaced or (post, RECALL_TASK_ID) in active):
        before.append(Node(
            "Instructions" if condition.instructions else "Condition start",
            route="instructions", condition_id=key,
            tooltip=condition.instructions or "Press Space to begin.",
        ))
    if block.variant and not block.compact and index + 1 < len(block.order):
        # The compiler moves this cross to the next stream, after any extra post questions.
        # Keep the original condition and page so edits still reach the owning activity.
        for i, node in enumerate(after):
            if node.page and node.page.step and node.page.step.step_id == "masking-break-fixation":
                after.append(after.pop(i))
                break
    recipe = condition.special_condition
    if (recipe is None and not block.variant
            and project.settings.fixation_task.accuracy_task_enabled):
        after.append(Node("Fixation feedback", icon="fix", route="response", condition_id=key,
                          tooltip="Only shown when a fixation result is available."))
    detail = f"{effective_condition_base_hz(project, condition):g} Hz"
    if duration is not None:
        detail += f" · {duration:g} s"
    if block.compact and total > 1:
        detail = f"×{total} · {detail}"
    name = condition.name
    if index == block.catch_index or condition.masking_catch:
        name = f"Catch · {name}"
    tooltip = f"{name} · {detail}"
    if recipe:
        detail = f"{recipe.trials} × {recipe.images_per_trial} images"
        tooltip += (
            f"\n{recipe.target_trials} of {recipe.trials} trials with an oddball at position "
            f"{recipe.oddball_position}. After every trial: {recipe.question}"
        )
    aperture = condition.presentation.aperture
    if aperture is not None:
        detail += f" · {aperture_name(aperture)} aperture"
        tooltip += f"\n{aperture_summary(aperture)}"
    background = condition.presentation.gaussian_background
    if background is not None:
        detail += f" · {background_name(background)}"
        tooltip += f"\n{background_summary(background)}"
    stream = Node(
        name, detail, "wave", "conditions", key, tooltip=tooltip,
        stack_detail=background is not None or aperture is not None,
    )
    return Row(key, tuple(before), stream, tuple(after), not block.variant)


def build_flow(project: ProjectFile, *, preview_seed: int = 0) -> Flow:
    """Preview one admissible layout without compiling, loading files or modifying the draft."""
    fixation = project.settings.fixation_task
    # Tutorial and feedback use the actual run's fixation settings. Native scenes disable both.
    masking_only = is_masking_project(project)
    has_standard = not project.conditions or any(
        condition.special_condition is None for condition in project.conditions
    )
    tutorial = (has_standard and not masking_only and fixation.accuracy_task_enabled
                and fixation.participant_tutorial_enabled)
    detail = (
        fixation.tutorial.summary(include_cross=fixation.peripheral is None)
        if tutorial and fixation.tutorial else ""
    )
    start = [Node("Fixation tutorial", detail or ("On" if tutorial else "Off"),
                  "tutorial", "tutorial",
                  tooltip="Masking uses its own instructions." if masking_only else
                  "Detection trials use their own fixation setting." if not has_standard else
                  detail or "The tutorial requires fixation accuracy tracking.")]
    total = session_presentation_count(project)
    if not total:
        return Flow(tuple(start), (), (), "No conditions")
    conditions = {c.condition_id: c for c in project.conditions}
    blocks = _blocks(project, preview_seed, total > _MAX_EXPANDED)
    pages: dict[str, list[SequencePage]] = {}
    durations: dict[str, float | None] = {}
    questions = _question_ids(project)
    baseline_ids = {m.baseline_task_id for m in project.condition_modifiers if m.baseline_task_id}
    for key, condition in conditions.items():
        pages[key] = sequence(project, key, questions)
        if len(start) == 1 and baseline_ids:
            baseline = tuple(p for p in pages[key] if p.module and p.module.task_id in baseline_ids)
            if baseline:
                start.append(_node(key, baseline))
        try:
            durations[key] = condition_stream_duration_seconds(
                project, condition, project.settings.display.preferred_refresh_hz,
            )
        except ValueError:
            durations[key] = None
    counts = condition_presentation_counts(project)
    for block in blocks:
        if block.catch_index is not None:
            catch_key = block.order[block.catch_index]
            if not conditions[catch_key].masking_catch:
                counts[catch_key] += 1
    seen: Counter[str] = Counter()
    groups = []
    finish: tuple[Node, ...] = ()
    native_ab = project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
    position = 0
    for i, block in enumerate(blocks):
        rows = []
        for index, key in enumerate(block.order):
            row = _row(project, conditions[key], pages[key], block, index, position, seen[key],
                       counts[key], durations[key])
            rows.append(row)
            seen[key] += 1
            position += 1
        ending: tuple[Node, ...] = ()
        if block.variant and not block.compact:
            last = rows[-1]
            tail = list(last.after)
            while tail and tail[-1].page and tail[-1].page.step and tail[-1].page.step.step_id in {
                "masking-break", "masking-break-fixation", "masking-thanks",
            }:
                tail.pop()
            ending = last.after[len(tail):]
            rows[-1] = Row(last.condition_id, last.before, last.stream, tuple(tail), False)
        if i == len(blocks) - 1:
            finish = ending if block.variant else (Node("Completion", icon="finish"),)
            ending = ()
        elif native_ab:
            ending = (Node("Block break", icon="pause", route="session"),)
        groups.append(Group(block.title, block.hint, block.shuffled, tuple(rows), ending))
    n = len(conditions)
    summary = f"{n} condition{'s' if n != 1 else ''}"
    if total != n:
        summary += f" · {total} presentations"
    elif all(seconds is not None for seconds in durations.values()):
        seconds = sum(value for value in durations.values() if value is not None)
        summary += f" · {seconds:g} s of stimulation"
    return Flow(tuple(start), tuple(groups), finish, summary)
