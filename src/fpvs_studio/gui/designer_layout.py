"""Map a task draft to editable reference boxes and a read-only participant preview.

The designer uses authored order. Realization, scoring, clocks and submission
policies remain with the task runner. No designer action imports or copies media.
"""

from __future__ import annotations

import re
from hashlib import sha256
from itertools import pairwise
from math import ceil, isfinite
from typing import Literal

from fpvs_studio.core.participant_design import ElementLayout, ParticipantStyle, ScreenDesign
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
Positions = dict[str, tuple[float, float, float, float]]


def scene_style(
    defaults: ParticipantStyle | None, background_rgb: tuple[float, float, float] | None,
) -> ParticipantStyle | None:
    """An authored masking surround outranks the general project background."""
    if background_rgb is None:
        return defaults
    return ParticipantStyle(
        background=task_color(background_rgb).name(),
        style=defaults.style if defaults else Style(),
    )


def default_design(
    step: TaskStepDraft, design: ScreenDesign | None = None,
    defaults: ParticipantStyle | None = None,
) -> ScreenDesign:
    """Resolve the canvas and style without writing inherited values to the draft."""
    if design is None:
        design = ScreenDesign(background=defaults.background) if (
            defaults and defaults.background
        ) else ScreenDesign()
    if defaults is None and design.style.family:
        return design
    values = {"family": step.font_family}
    if defaults is not None:
        values.update(defaults.style.model_dump(exclude_none=True))
    values.update(design.style.model_dump(exclude_none=True))
    return design.model_copy(update={"style": Style.model_validate(values)})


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


def _ticks(question: TaskQuestionDraft) -> list[TaskOptionDraft]:
    """Use the same tick IDs, alignment tolerance and captions as Studio's task runner."""
    step = question.step_value or 1.0
    count = (question.maximum_value - question.minimum_value) / step
    if (step <= 0 or not isfinite(count) or not 1 <= round(count) <= 99
            or abs(count - round(count)) > 1e-9):
        raise ValueError("Choose an aligned rating scale with 2 to 100 values.")
    return [
        TaskOptionDraft(f"rating-{i + 1}", f"{round(question.minimum_value + i * step, 10):g}")
        for i in range(round(count) + 1)
    ]


def _grid(
    count: int, columns: int, top: int, bottom: int, max_height: int,
    *, max_gap: int = 16, span: int = 816,
) -> list[_Rect]:
    """Center the grid and any partial final row in a 960 × 600 reference space."""
    if not count:
        return []
    columns = max(1, min(count, columns))
    rows = ceil(count / columns)
    gap = min(max_gap, 400 // columns, (bottom - top) // (2 * rows))
    width = (span + gap) // columns - gap
    height = min(max_height, (bottom - top + gap) // rows - gap)
    start = (top + bottom - rows * (height + gap) + gap) // 2
    boxes = []
    for index in range(count):
        row, column = divmod(index, columns)
        in_row = min(columns, count - row * columns)
        left = (960 - in_row * (width + gap) + gap) // 2
        boxes.append((left + column * (width + gap), start + row * (height + gap), width, height))
    return boxes


def _preview_positions(step: TaskStepDraft, originals: dict[str, TaskOptionDraft]) -> Positions:
    # Centers and nominal sizes in reference pixels before fitting the content.
    positions: Positions = {}
    if step.prompt:
        unit = 600 if step.prompt_unit == "window_height_fraction" else 26
        positions["prompt"] = (
            step.prompt_x * unit, -step.prompt_y * unit,
            step.prompt_width * unit if step.prompt_width else 816,
            step.prompt_height * unit if step.prompt_height else 24,
        )
    for key, option in originals.items():
        unit = 600 if option.unit == "window_height_fraction" else 26
        positions[key] = (
            option.x_degrees * unit, -option.y_degrees * unit,
            option.width_degrees * unit if option.width_degrees else 320,
            option.height_degrees * unit if option.height_degrees else 24,
        )

    return positions


def _fixation_cue(step: TaskStepDraft) -> bool:
    """Recognize only the single mark on a passive, native masking page."""
    return (
        step.step_id in {"masking-start-fixation", "masking-break-fixation"}
        and step.kind == "instruction" and step.layout_mode == "exact"
        and step.duration_seconds is not None and not step.continue_key
        and not step.advance_keys and not step.prompt
        and len(step.options) == 1 and step.options[0].label == "+"
    )


def _top_caption(
    step: TaskStepDraft, positions: Positions, options: dict[str, TaskOptionDraft],
) -> str | None:
    """Some early word and picture grids stored the prompt as a stationary text item."""
    if step.kind not in {"study", "choice_grid"} or len(positions) < 2:
        return None
    key = min(positions, key=lambda k: positions[k][1])
    x, y, _, _ = positions[key]
    if x or any(oy <= y for k, (_, oy, _, _) in positions.items() if k != key):
        return None
    if key == "prompt":
        return key
    option = options[key]
    if step.prompt or option.selectable or picture_key("step", option):
        return None
    # Only a standalone caption above a row of items. A disabled foil or a
    # previous response inside the grid keeps its original slot and role.
    rows = [oy for _, oy, _, _ in positions.values()]
    return key if len(set(rows)) < len(rows) else None


# The reference canvas has 816 px of usable width. Leave room for a
# ten-letter word and the selection badge, or a line of text and focus rings.
_WORD_PITCH = 176
_ROW_PITCH = 50


def _grid_scale(positions: Positions, caption: str) -> float:
    """Keep text controls legible when calibrated distances are smaller than Qt buttons."""
    cells = [pos for key, pos in positions.items() if key != caption]
    scale = 1.0
    # Preserve calibrated spacing unless neighboring labels or the selection
    # indicator would consume the room needed for the response itself.
    for values, gap in (
        ({x for x, _, _, _ in cells}, _WORD_PITCH),
        ({y for _, y, _, _ in cells}, _ROW_PITCH),
    ):
        for left, right in pairwise(sorted(values)):
            scale = max(scale, gap / (right - left))
    return scale


def _place_caption(
    result: _Placements, key: str, text: str, top: int, center: float,
    option: TaskOptionDraft | None,
) -> None:
    # A legacy height measures letters, not the whole paragraph. Use the
    # available area above the first row, leaving calibrated pictures alone.
    limit = min(box[1] for box, _ in result.values()) - 6
    height = max(1, min(limit - top, max(76, 34 * len(text.splitlines()))))
    y = max(top, min(limit - height, round(center - height / 2)))
    style = Style(
        size=22, bold=True, padding=0, line_height=1.0,
        align=option.text_alignment if option else "center",
        color=task_color(option.color_rgb).name() if option and option.color_rgb else None,
    )
    result[key] = ((72, y, 816, height), style)


def _project(
    step: TaskStepDraft, top: int, bottom: int, calibrated: Positions | None,
) -> tuple[_Placements, str | None]:
    """Project centered, y-up task coordinates onto the available task canvas.

    One reference scale preserves relative target spacing. A height fraction uses
    the canvas height, and degrees use a representative field of view because
    the authoring computer has no participant monitor calibration. Text width
    is a wrapping limit in the legacy renderer, so neighboring labels can
    share that nominal span. Give each a disjoint box for editing and input.
    """
    originals = {option_element_id(o): o for o in step.options}
    positions = calibrated if calibrated is not None else _preview_positions(step, originals)
    # An acquired display has a known center. Reserve any free space above
    # it independently of the lower area occupied by the response controls.
    middle = 300 if calibrated is not None or _fixation_cue(step) else (top + bottom) / 2
    caption = _top_caption(step, positions, originals)
    pictures = {key for key, option in originals.items() if picture_key("step", option)}
    text_only = not pictures
    instructions = text_only and step.kind == "instruction" and len(positions) > 1
    text_grid = text_only and caption is not None
    scale = _grid_scale(positions, caption) if text_only and caption else 1.0
    columns = {pos[0] for key, pos in positions.items() if key != caption}
    word_grid = text_grid and len(columns) >= 3
    column_scale = 1.0
    for key, (x, y, width, height) in positions.items():
        room = middle - top if y < 0 else bottom - middle
        if instructions:
            # Independent columns of prose need their wrap widths even on
            # a short canvas. Only the row spacing needs to contract.
            column_scale = min(column_scale, 408 / (abs(x) + width / 2))
        if text_grid and key == caption:
            continue
        if text_grid and x:
            # Label width is a wrap limit. Bound the center, leaving equal
            # space for the outside cells of a row.
            scale = min(scale, (408 - _WORD_PITCH / 2) / abs(x))
        else:
            if calibrated is not None and key == "prompt":
                # A prompt wrap limit can exceed the display width. Fit it
                # without shrinking every calibrated response target.
                width = min(width, max(72, 816 - 2 * abs(x)))
            scale = min(scale, 408 / (abs(x) + width / 2))
        scale = min(scale, room / (abs(y) + max(36, height / 2)))
        if calibrated is not None and y and key not in pictures:
            # Font and pointer minima do not shrink with nominal geometry.
            reserve = 38 if key == "prompt" else 30
            scale = min(scale, (room - reserve) / abs(y))
    result: _Placements = {}
    sx = column_scale if instructions else scale
    for key, (x, y, width, height) in positions.items():
        if key == caption:
            continue
        cx, cy = 480 + x * sx, middle + y * scale
        w, h = width * sx, height * scale
        color = None
        alignment: Literal["center", "left", "right"] = "center"
        prompt = key == "prompt"
        option_item = originals.get(key)
        if key in pictures:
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
                h = 2 * min(cy - top, bottom - cy)
            else:
                font_size = 22 if prompt else min(26, max(16, round(h * 0.72)))
                h = 76 if prompt else max(50, min(82, h * 1.65))
                if word_grid:
                    # Reserve a second line for a long word at fractional scaling.
                    font_size = min(font_size, 17)
                    h = max(h, 72)
                # Keep labels inside adjacent columns and rows.
                for ox, oy, _, _ in positions.values():
                    if oy == y and ox != x:
                        w = min(w, abs(ox - x) * sx - 12)
                    if oy != y and (ox == x or prompt or ox == 0):
                        h = min(h, abs(oy - y) * scale - (2 if instructions else 6))
            padding = 0 if instructions else 6 if text_grid else 8
            style = Style(size=font_size, align=alignment, color=color, padding=padding,
                          bold=prompt, line_height=1.0)
        w = min(w, 2 * min(cx - 72, 888 - cx))
        h = min(h, 2 * min(cy - top, bottom - cy))
        result[key] = ((round(cx - w / 2), round(cy - h / 2),
                        max(1, round(w)), max(1, round(h))), style)
    if caption:
        option = originals.get(caption)
        _place_caption(
            result, caption, option.label if option else step.prompt,
            top, middle + positions[caption][1] * scale, option,
        )
    return result, caption


class _Layout:
    """Assemble controls in focus order, applying the same overrides to every kind."""

    def __init__(self, design: ScreenDesign) -> None:
        self.design = design
        self.items: list[Element] = []

    def add(
        self, key: str, kind: str, rect: _Rect, text: str = "",
        *, defaults: Style | None = None, image_key: str | None = None, alt: str = "",
        required: bool = False, multiline: bool = False, enabled: bool = True,
        conceal_eligibility: bool = False,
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
            conceal_eligibility=conceal_eligibility,
        ))

    def text_response(self, question: TaskQuestionDraft, y: int) -> None:
        multiline = question.kind == "long_text"
        self.add(
            "answer", "input", (72, y + 24, 816, 434 - y if multiline else 150),
            question.prompt, required=question.required, multiline=multiline,
            defaults=Style(padding=20),
        )

    def rating(
        self, question: TaskQuestionDraft, ticks: list[TaskOptionDraft], y: int, dense: bool,
    ) -> None:
        anchors = bool(question.minimum_label or question.maximum_label)
        if dense:
            # Keep all ticks visible in reading order. Ten columns give a
            # 1 to 100 scale familiar row breaks when only the prompt is present.
            rows = max(1, (480 - y + 3) // 42)
            columns = self.design.columns or max(10, ceil(len(ticks) / rows))
            boxes = _grid(len(ticks), columns, y, 480, 64, max_gap=3, span=936)
            style = Style(size=15, padding=8, line_height=1.0)
        else:
            boxes = _grid(len(ticks), self.design.columns or 7, y, 386 if anchors else 458, 88)
            style = Style(size=22, bold=True)
        for tick, rect in zip(ticks, boxes, strict=True):
            self.add(
                tick.option_id, "rating", rect, tick.label, required=question.required,
                enabled=tick.selectable, defaults=style,
            )
        if question.minimum_label:
            box = (72, 492, 268, 64) if dense else (72, 394, 395, 64)
            self.add("minimum", "instructions", box, question.minimum_label)
        if question.maximum_label:
            box = (620, 492, 268, 64) if dense else (493, 394, 395, 64)
            self.add(
                "maximum", "instructions", box, question.maximum_label,
                defaults=Style(align="right"),
            )

    def options(
        self, step: TaskStepDraft, page: str, question: TaskQuestionDraft | None, y: int,
        positions: _Placements, caption: str | None,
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
            elif not photo and option.color_rgb is not None:
                default = Style(
                    color=task_color(option.color_rgb).name(), align=option.text_alignment,
                    size=None if choice else 24, bold=None if choice else True,
                )
            # Saved display images have a filename-derived draft label. Only
            # questionnaire options use that label as a visible image caption.
            label = option.label if not photo or question else ""
            if choice and key != caption and not (option.shape and not option.selectable):
                self.add(
                    key, "choice", rect, label, image_key=photo, enabled=option.selectable,
                    conceal_eligibility=step.kind == "choice_grid" and step.layout_mode == "exact",
                    alt=option.label if photo else "", defaults=default,
                )
            elif photo:
                self.add(key, "image", rect, image_key=photo, alt=option.label, defaults=default)
            else:
                self.add(
                    key, "fixation" if _fixation_cue(step) else "instructions", rect, label,
                    defaults=default or Style(align=option.text_alignment, size=24, bold=True),
                )
        if choice and 1 < _limits(step, question)[1] < sum(o.selectable for o in options):
            self.add("feedback", "feedback", (72, 492, 530, 64))


def layout(
    step: TaskStepDraft, page: str, design: ScreenDesign, *,
    calibrated: Positions | None = None, footer: str = "",
    resolved_ticks: list[TaskOptionDraft] | None = None,
) -> tuple[Element, ...]:
    """Keep temporary overlaps and unfinished prompts editable until preview or Apply."""
    question = _question(step, page)
    result = _Layout(design)
    for panel in design.panels:
        placement = design.elements.get(panel)
        if placement is None or placement.box is None:
            raise ValueError(f"Panel {panel!r} needs a position and size.")
        result.add(panel, "panel", (0, 0, 0, 0))

    # Live pages carry the exact realized ticks and their repeat exclusions.
    ticks = []
    if question and question.kind == "rating":
        ticks = _ticks(question) if resolved_ticks is None else resolved_ticks
    dense = len(ticks) > 28 or (len(ticks) > 14 and bool(step.prompt or step.title))
    body_only = not step.options and question is None
    exact = step.layout_mode == "exact" and question is None
    y = 16 if dense else 84 if body_only and not exact else 32
    if step.title:
        height = 96 if len(step.title) > 40 or "\n" in step.title else 60
        if dense and height == 60:
            height = 36
        result.add("heading", "heading", (72, y, 816, height), step.title,
                   defaults=Style(size=24) if dense else None)
        y += height + 8
    # An exact passive or immediate page has no visible submit control.
    # Shift its reserved slot down rather than squeezing calibrated choices.
    extend = exact and calibrated is not None and not footer and (
        step.submission_mode != "explicit"
    )
    bottom = 520 if extend else 484 if calibrated is not None else 462
    positions, caption = _project(step, y, bottom, calibrated) if exact else ({}, None)
    if "prompt" in positions:
        prompt_rect, prompt_style = positions["prompt"]
        result.add("prompt", "instructions", prompt_rect, step.prompt, defaults=prompt_style)
    elif step.prompt:
        height = 458 - y if body_only else 86 if len(step.prompt) > 70 else 54
        if dense and height == 54:
            height = 32
        result.add("prompt", "instructions", (72, y, 816, height), step.prompt)
        y += height + 12
    if question and question.kind not in _INPUTS:
        short = dense and len(question.prompt) <= 65 and "\n" not in question.prompt
        height = 34 if short else 76
        result.add(
            "question", "instructions", (72, y, 816, height), question.prompt,
            defaults=Style(size=20 if dense else 24, bold=True),
        )
        y += height + (6 if dense else 14)

    if question and question.kind in _INPUTS:
        result.text_response(question, y)
    elif question and question.kind == "rating":
        result.rating(question, ticks, y, dense)
    else:
        result.options(step, page, question, y, positions, caption)

    if question and question.kind == "numeric":
        result.add("feedback", "feedback", (72, 492, 530, 64))
    submit_x = 360 if dense and question and (
        question.minimum_label or question.maximum_label
    ) else 648
    # A keyboard hint replaces the preview button. Never claim a second area
    # that Setup let the author use for another element.
    result.add(
        "submit", "submit", (submit_x, 528 if extend else 492, 240, 64),
        footer or step.submit_label,
    )
    if footer and not design.elements.get("submit", ElementLayout()).box:
        button = result.items[-1]
        wide = button.box.model_copy(update={
            "x": round(design.width * 0.075), "width": round(design.width * 0.85),
        })
        if not any(e.kind != "panel" and wide.overlaps(e.box) for e in result.items[:-1]):
            result.items[-1] = button.model_copy(update={"box": wide})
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
