"""Project one resolved task onto the designer's Qt Quick controls.

Runtime supplies one already ordered and calibrated page. The temporary draft
adapts those display values to the same layout code used in Setup. It never
includes answers, seeds, branch rules or references to an editable project.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from pathlib import Path, PurePosixPath
from typing import cast

from PySide6.QtCore import QSize
from PySide6.QtGui import QImage

from fpvs_studio.core.participant_design import ElementLayout, ParticipantStyle, ScreenDesign
from fpvs_studio.core.participant_screen import Element, Screen
from fpvs_studio.engines.base import ResolvedTaskItem, ResolvedTaskStep
from fpvs_studio.gui.condition_task_drafts import (
    QuestionKind,
    TaskOptionDraft,
    TaskQuestionDraft,
    TaskStepDraft,
)
from fpvs_studio.gui.designer_layout import (
    Positions,
    default_design,
    layout,
    load_pictures,
    option_element_id,
    scene_style,
)


@dataclass(frozen=True)
class TaskPage:
    screen: Screen
    images: dict[str, QImage]
    item_ids: dict[str, str]
    has_hint: bool


def _option(
    task_id: str, item: ResolvedTaskItem, labels: dict[str, str],
) -> TaskOptionDraft:
    if item.image_path and PurePosixPath(item.image_path).parts[:3] != (
        "stimuli", "task-assets", task_id,
    ):
        raise ValueError(f"Choose an image from the task folder for {task_id!r}.")
    width, height = item.size_px or (None, None)
    return TaskOptionDraft(
        option_id=item.item_id, label=labels.get(item.item_id, item.text or ""),
        image_path=item.image_path, selectable=item.selectable,
        shape=item.shape, color_rgb=item.color if isinstance(item.color, tuple) else None,
        width_degrees=width, height_degrees=height, text_alignment=item.text_alignment,
        line_color_rgb=item.line_color_rgb, line_width_px=item.line_width_px,
        circle_edges=item.circle_edges,
    )


def _draft(
    step: ResolvedTaskStep, options: list[TaskOptionDraft], labels: dict[str, str],
) -> TaskStepDraft:
    enabled = sum(o.selectable for o in options)
    maximum = min(step.maximum_selections or enabled, enabled)
    draft = TaskStepDraft(
        step.step_id, kind=step.kind, title=step.heading or "", prompt=step.body or "",
        font_family=step.font_family, columns=step.columns, layout_mode=step.layout_mode,
        minimum_selections=step.minimum_selections, maximum_selections=maximum,
        complete_after_one_valid_choice=False, submit_label=step.submit_label,
        submission_mode=step.submission_mode,
    )
    if step.kind == "questionnaire":
        if not step.question_id or not step.prompt:
            raise ValueError("A questionnaire page requires a question ID and prompt.")
        draft.questions.append(TaskQuestionDraft(
            step.question_id, kind=cast(QuestionKind, step.response_kind), prompt=step.prompt,
            options=[] if step.response_kind == "rating" else options, required=step.required,
            minimum_selections=step.minimum_selections, maximum_selections=maximum,
            minimum_label=labels.get(f"{step.question_id}-minimum", ""),
            maximum_label=labels.get(f"{step.question_id}-maximum", ""),
        ))
    else:
        draft.options = options
    return draft


def _place_shuffled_boxes(
    design: ScreenDesign, step: ResolvedTaskStep, options: list[TaskOptionDraft],
) -> ScreenDesign:
    """Keep manually moved boxes attached to slots, never undo a compiled shuffle."""
    if not step.authored_item_ids or not design.elements:
        return design
    by_id = {o.option_id: option_element_id(o) for o in options}
    if set(step.authored_item_ids) != by_id.keys() or len(step.authored_item_ids) != len(by_id):
        raise ValueError("The participant layout no longer matches the task options.")
    elements = design.elements.copy()
    empty = ElementLayout()
    for original, realized in zip(step.authored_item_ids, options, strict=True):
        source, key = by_id[original], by_id[realized.option_id]
        if source != key and (source in elements or key in elements):
            slot = design.elements.get(source, empty)
            elements[key] = design.elements.get(key, empty).model_copy(update={"box": slot.box})
    return design.model_copy(update={"elements": elements})


def _positions(
    step: ResolvedTaskStep, items: dict[str, ResolvedTaskItem],
    design: ScreenDesign, size: QSize, dpi_scale: float,
) -> Positions:
    """Convert physical, centered, y-up pixels to the designer's 960 × 600 grid."""
    scale = dpi_scale * min(size.width() / design.width, size.height() / design.height)
    sx = 960 / (design.width * scale)
    sy = 600 / (design.height * scale)
    result: Positions = {}
    if step.body:
        x, y = step.prompt_position_px or (0.0, 0.0)
        result["prompt"] = (
            x * sx, -y * sy, step.prompt_width_px * sx if step.prompt_width_px else 816,
            step.prompt_height_px * sy if step.prompt_height_px else 24,
        )
    for key, item in items.items():
        x, y = item.position_px
        width, height = item.size_px or (320 / sx, item.text_height_px)
        result[key] = (x * sx, -y * sy, width * sx, height * sy)
    return result


def _footer(step: ResolvedTaskStep) -> str:
    if not step.show_footer:
        return ""
    if step.response_kind == "raw_key":
        return "Respond with " + ", ".join(k.title() for k in step.allowed_keys) + "."
    if step.response_kind == "continue" or (
        step.response_kind == "none" and step.duration_s is None
    ):
        keys = step.allowed_keys or (step.continue_key,)
        return "Press " + " or ".join(k.title() for k in keys) + " to continue."
    return ""


def _read_only(element: Element) -> Element:
    """An optional no-repeat page can run out of answers and still accept a skip."""
    if element.kind not in {"choice", "rating"}:
        return element
    return element.model_copy(update={
        "kind": "image" if element.image_key else "instructions",
        "text": "" if element.image_key else element.text,
        "enabled": True, "required": False, "conceal_eligibility": False,
    })


def build_task_page(
    step: ResolvedTaskStep, project_root: Path, design: ScreenDesign | None, size: QSize,
    *, dpi_scale: float = 1.0, defaults: ParticipantStyle | None = None,
) -> TaskPage:
    """Use resolved order, response labels and eligibility for one participant screen."""
    if size.isEmpty() or not isfinite(dpi_scale) or dpi_scale <= 0:
        raise ValueError("The participant display needs a positive size and scale.")
    labels = {
        item.item_id.removeprefix("__fpvs-label-"): item.text or ""
        for item in step.items if item.item_id.startswith("__fpvs-label-")
    }
    content = [i for i in step.items if not i.item_id.startswith("__fpvs-label-")]
    options = [_option(step.task_id, item, labels) for item in content]
    draft = _draft(step, options, labels)
    if design is None:
        defaults = scene_style(defaults, step.background_rgb)
    design = _place_shuffled_boxes(default_design(draft, design, defaults), step, options)
    items = {
        item.item_id if step.response_kind == "rating" else option_element_id(option): item
        for item, option in zip(content, options, strict=True)
    }
    positions = (
        _positions(step, items, design, size, dpi_scale) if step.layout_mode == "exact" else None
    )
    footer = _footer(step)
    elements = layout(
        draft, step.question_id or "step", design, calibrated=positions, footer=footer,
        resolved_ticks=options if step.response_kind == "rating" else None,
    )
    minimum, maximum = 0, 1
    if step.response_kind in {"single_choice", "multiple_choice"}:
        minimum, maximum = draft.minimum_selections, draft.maximum_selections
    if not draft.maximum_selections and (
        (step.response_kind == "rating" and not step.required)
        or (step.response_kind in {"single_choice", "multiple_choice"} and minimum == 0)
    ):
        elements = tuple(_read_only(e) for e in elements)
        maximum = 1
    screen = Screen(
        width=design.width, height=design.height, background=design.background, style=design.style,
        elements=elements, min_choices=minimum, max_choices=maximum,
    )
    return TaskPage(
        screen=screen, images=load_pictures(project_root, draft), has_hint=bool(footer),
        item_ids={key: item.item_id for key, item in items.items()},
    )
