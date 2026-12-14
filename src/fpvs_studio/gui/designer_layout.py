"""Map a task draft to editable reference boxes and a read-only participant preview.

The designer uses authored order. Realization, scoring, clocks and submission
policies remain with the task runner. No designer action imports or copies media.
"""

from __future__ import annotations

import re
from hashlib import sha256
from math import ceil, isfinite
from typing import Literal

from fpvs_studio.core.participant_design import ElementLayout, ScreenDesign
from fpvs_studio.core.participant_screen import Box, Element, Screen, Style
from fpvs_studio.gui.condition_task_drafts import (
    TaskOptionDraft,
    TaskQuestionDraft,
    TaskStepDraft,
)
from fpvs_studio.gui.designer_media import load_pictures as load_pictures
from fpvs_studio.gui.designer_media import picture_key, task_color, task_pages

_CHOICES = {"single_choice", "multiple_choice"}
_INPUTS = {"short_text", "long_text", "numeric"}
_Rect = tuple[int, int, int, int]
_Placements = dict[str, tuple[_Rect, Style]]


def default_design(step: TaskStepDraft, design: ScreenDesign | None = None) -> ScreenDesign:
    """Resolve inherited task settings without freezing them in the saved override."""
    design = design or ScreenDesign()
    if design.style.family:
        return design
    return design.model_copy(update={
        "style": design.style.model_copy(update={"family": step.font_family}),
    })


def page_names(step: TaskStepDraft) -> dict[str, str]:
    names = {}
    for index, (key, question) in enumerate(task_pages(step).items(), 1):
        if question is None:
            names[key] = step.title.strip() or step.kind.replace("_", " ").capitalize()
        else:
            names[key] = f"{index}. {question.prompt.strip() or key}"
    return names


def _question(step: TaskStepDraft, page: str) -> TaskQuestionDraft | None:
    try:
        return task_pages(step)[page]
    except KeyError as exc:
        raise ValueError(f"Unknown participant page {page!r}.") from exc


def option_element_id(option: TaskOptionDraft) -> str:
    # Task slugs have no length cap. Long or unfinished IDs must fit ScreenKey.
    if re.fullmatch(r"[A-Za-z0-9_-]{1,121}", option.option_id):
        return "option-" + option.option_id
    return "option_" + sha256(option.option_id.encode()).hexdigest()


def _limits(step: TaskStepDraft, question: TaskQuestionDraft | None) -> tuple[int, int]:
    if step.kind == "choice_grid":
        if step.complete_after_one_valid_choice:
            return 1, 1
        return step.minimum_selections, step.maximum_selections
    if question and question.kind in _CHOICES:
        minimum = question.minimum_selections
        maximum = question.maximum_selections
        if question.kind == "single_choice":
            maximum = 1
        elif maximum is None:
            maximum = sum(option.selectable for option in question.options)
        return int(question.required) if minimum is None else minimum, maximum
    return 0, 1


def _ticks(question: TaskQuestionDraft) -> list[str]:
    """Use the same tick IDs, alignment tolerance and captions as Studio's task runner."""
    step = question.step_value or 1.0
    count = (question.maximum_value - question.minimum_value) / step
    if (step <= 0 or not isfinite(count) or not 1 <= round(count) <= 99
            or abs(count - round(count)) > 1e-9):
        raise ValueError("Choose an aligned rating scale with 2 to 100 values.")
    return [f"{round(question.minimum_value + i * step, 10):g}" for i in range(round(count) + 1)]


def _grid(
    count: int, columns: int, top: int, bottom: int, max_height: int,
) -> list[_Rect]:
    """Center the grid and any partial final row in a 960 × 600 reference space."""
    if not count:
        return []
    columns = max(1, min(count, columns))
    rows = ceil(count / columns)
    gap = min(16, 400 // columns, (bottom - top) // (2 * rows))
    width = (816 + gap) // columns - gap
    height = min(max_height, (bottom - top + gap) // rows - gap)
    start = (top + bottom - rows * (height + gap) + gap) // 2
    boxes = []
    for index in range(count):
        row, column = divmod(index, columns)
        in_row = min(columns, count - row * columns)
        left = (960 - in_row * (width + gap) + gap) // 2
        boxes.append((left + column * (width + gap), start + row * (height + gap), width, height))
    return boxes


def _project(
    step: TaskStepDraft, top: int,
) -> _Placements:
    """Project centered, y-up task coordinates into the untimed preview.

    One reference scale preserves relative distances. A height fraction uses
    the canvas height, and degrees use a representative field of view because
    the authoring computer has no participant monitor calibration. Text width
    is a wrapping limit in the legacy renderer, so neighboring labels can
    share that nominal span. Give each a disjoint box for editing and input.
    """
    # Centers and nominal sizes in reference pixels before fitting the content.
    positions: dict[str, tuple[float, float, float, float]] = {}
    if step.prompt:
        unit = 600 if step.prompt_unit == "window_height_fraction" else 26
        positions["prompt"] = (
            step.prompt_x * unit, -step.prompt_y * unit,
            step.prompt_width * unit if step.prompt_width else 816,
            step.prompt_height * unit if step.prompt_height else 24,
        )
    originals = {option_element_id(o): o for o in step.options}
    for key, option in originals.items():
        unit = 600 if option.unit == "window_height_fraction" else 26
        positions[key] = (
            option.x_degrees * unit, -option.y_degrees * unit,
            option.width_degrees * unit if option.width_degrees else 320,
            option.height_degrees * unit if option.height_degrees else 24,
        )

    middle = (top + 462) / 2
    scale = 1.0
    for x, y, width, height in positions.values():
        scale = min(scale, 408 / (abs(x) + width / 2),
                    (middle - top) / (abs(y) + max(36, height / 2)))
    result = {}
    for key, (x, y, width, height) in positions.items():
        cx, cy = 480 + x * scale, middle + y * scale
        w, h = width * scale, height * scale
        color = None
        alignment: Literal["center", "left", "right"] = "center"
        prompt = key == "prompt"
        option_item = originals.get(key)
        if option_item is not None and picture_key("step", option_item):
            style = Style(padding=0)
        else:
            if option_item is not None:
                alignment = option_item.text_alignment
                color = task_color(option_item.color_rgb).name() if option_item.color_rgb else None
            if len(positions) == 1:
                # A single message may be a full page of instructions. Its
                # authored height describes the letters rather than the page.
                text = step.prompt if prompt else step.options[0].label
                if len(text) > 120:
                    w = max(w, 816)
                font_size = 16 if len(text) > 300 else min(30, max(16, round(h)))
                h = 2 * min(cy - top, 462 - cy)
            else:
                font_size = 22 if prompt else min(26, max(16, round(h * 0.72)))
                h = 76 if prompt else max(50, min(82, h * 1.65))
                # Keep labels inside adjacent columns and rows.
                for ox, oy, _, _ in positions.values():
                    if oy == y and ox != x:
                        w = min(w, abs(ox - x) * scale - 12)
                    if oy != y and (ox == x or prompt or ox == 0):
                        h = min(h, abs(oy - y) * scale - 6)
            style = Style(size=font_size, align=alignment, color=color, padding=8,
                          bold=prompt, line_height=1.0)
        w = min(w, 2 * min(cx - 72, 888 - cx))
        h = min(h, 2 * min(cy - top, 462 - cy))
        result[key] = ((round(cx - w / 2), round(cy - h / 2),
                        max(1, round(w)), max(1, round(h))), style)
    return result


class _Layout:
    """Assemble controls in focus order, applying the same overrides to every kind."""

    def __init__(self, design: ScreenDesign) -> None:
        self.design = design
        self.items: list[Element] = []

    def add(
        self, key: str, kind: str, rect: _Rect, text: str = "",
        *, defaults: Style | None = None, image_key: str | None = None, alt: str = "",
        required: bool = False, multiline: bool = False, enabled: bool = True,
    ) -> None:
        design = self.design
        override = design.elements.get(key, ElementLayout())
        box = override.box
        if box is None:
            x, y, w, h = rect
            sx, sy = design.width / 960, design.height / 600
            left, top = round(x * sx), round(y * sy)
            box = Box(x=left, y=top, width=max(1, round((x + w) * sx) - left),
                      height=max(1, round((y + h) * sy) - top))
        style = override.style
        if defaults:
            inherited = {
                name: value for name, value in defaults.model_dump(exclude_none=True).items()
                if getattr(design.style, name) is None and getattr(style, name) is None
            }
            style = style.model_copy(update=inherited)
        self.items.append(Element.model_construct(
            id=key, kind=kind, text=text, box=box, style=style, layer=override.layer,
            image_key=image_key, alt=alt, required=required, multiline=multiline, enabled=enabled,
        ))

    def text_response(self, question: TaskQuestionDraft, y: int) -> None:
        multiline = question.kind == "long_text"
        self.add(
            "answer", "input", (72, y + 24, 816, 434 - y if multiline else 150),
            question.prompt, required=question.required, multiline=multiline,
            defaults=Style(padding=20),
        )

    def rating(self, question: TaskQuestionDraft, y: int) -> None:
        ticks = _ticks(question)
        anchors = bool(question.minimum_label or question.maximum_label)
        boxes = _grid(len(ticks), self.design.columns or 7, y, 386 if anchors else 458, 88)
        for index, (text, rect) in enumerate(zip(ticks, boxes, strict=True), 1):
            self.add(
                f"rating-{index}", "rating", rect, text, required=question.required,
                defaults=Style(size=22, bold=True),
            )
        if question.minimum_label:
            self.add("minimum", "instructions", (72, 394, 395, 64), question.minimum_label)
        if question.maximum_label:
            self.add(
                "maximum", "instructions", (493, 394, 395, 64), question.maximum_label,
                defaults=Style(align="right"),
            )

    def options(
        self, step: TaskStepDraft, page: str, question: TaskQuestionDraft | None, y: int,
        positions: _Placements,
    ) -> None:
        options = question.options if question else step.options
        choice = step.kind == "choice_grid" or question is not None
        images = any(picture_key(page, o) for o in options)
        columns = self.design.columns or step.columns or 4
        boxes = _grid(len(options), columns, y, 458, 224 if images else 92)
        for option, rect in zip(options, boxes, strict=True):
            key = option_element_id(option)
            photo = picture_key(page, option)
            default = None
            if key in positions:
                rect, default = positions[key]
            # Saved display images have a filename-derived draft label. Only
            # questionnaire options use that label as a visible image caption.
            label = option.label if not photo or question else ""
            if choice and not (option.shape and not option.selectable):
                self.add(
                    key, "choice", rect, label, image_key=photo, enabled=option.selectable,
                    alt=option.label if photo else "", defaults=default,
                )
            elif photo:
                self.add(key, "image", rect, image_key=photo, alt=option.label, defaults=default)
            else:
                self.add(key, "instructions", rect, label, defaults=default or Style(
                    align=option.text_alignment, size=24, bold=True,
                ))
        if choice and 1 < _limits(step, question)[1] < sum(o.selectable for o in options):
            self.add("feedback", "feedback", (72, 492, 530, 64))


def layout(step: TaskStepDraft, page: str, design: ScreenDesign) -> tuple[Element, ...]:
    """Keep temporary overlaps and unfinished prompts editable until preview or Apply."""
    question = _question(step, page)
    result = _Layout(design)
    for panel in design.panels:
        placement = design.elements.get(panel)
        if placement is None or placement.box is None:
            raise ValueError(f"Panel {panel!r} needs a position and size.")
        result.add(panel, "panel", (0, 0, 0, 0))

    body_only = not step.options and question is None
    exact = step.layout_mode == "exact" and question is None
    y = 84 if body_only and not exact else 32
    if step.title:
        height = 96 if len(step.title) > 40 or "\n" in step.title else 60
        result.add("heading", "heading", (72, y, 816, height), step.title)
        y += height + 8
    positions = _project(step, y) if exact else {}
    if "prompt" in positions:
        prompt_rect, prompt_style = positions["prompt"]
        result.add("prompt", "instructions", prompt_rect, step.prompt, defaults=prompt_style)
    elif step.prompt:
        height = 458 - y if body_only else 86 if len(step.prompt) > 70 else 54
        result.add("prompt", "instructions", (72, y, 816, height), step.prompt)
        y += height + 12
    if question and question.kind not in _INPUTS:
        result.add(
            "question", "instructions", (72, y, 816, 76), question.prompt,
            defaults=Style(size=24, bold=True),
        )
        y += 90

    if question and question.kind in _INPUTS:
        result.text_response(question, y)
    elif question and question.kind == "rating":
        result.rating(question, y)
    else:
        result.options(step, page, question, y, positions)

    result.add("submit", "submit", (648, 492, 240, 64), step.submit_label)
    return tuple(result.items)


def build_screen(step: TaskStepDraft, page: str, design: ScreenDesign) -> Screen:
    """Require complete content, valid selections and disjoint controls for preview."""
    design = default_design(step, ScreenDesign.model_validate(design))
    question = _question(step, page)
    if step.kind in {"choice_grid", "study"} and not step.options:
        raise ValueError("Add items to the task before previewing this page.")
    if question and question.kind in _CHOICES and not question.options:
        raise ValueError("Add options before previewing this question.")
    minimum, maximum = _limits(step, question)
    return Screen(
        width=design.width, height=design.height, background=design.background, style=design.style,
        elements=layout(step, page, design), min_choices=minimum, max_choices=maximum,
    )
