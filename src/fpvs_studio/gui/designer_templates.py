"""Transfer appearance between compatible designer pages without copying content."""

from __future__ import annotations

from typing import cast

from fpvs_studio.core.participant_design import ScreenDesign
from fpvs_studio.core.participant_screen import Element
from fpvs_studio.core.screen_templates import (
    ScreenTemplate,
    TemplateRole,
    panel_keys,
    slot_keys,
)
from fpvs_studio.gui.condition_task_drafts import TaskStepDraft
from fpvs_studio.gui.designer_layout import build_screen, default_design, layout


def _role(item: Element) -> TemplateRole:
    if item.kind == "rating":
        return "rating"
    if item.kind == "input":
        return "paragraph" if item.multiline else "answer"
    if item.id.startswith(("option-", "option_")):
        choice = item.kind == "choice"
        if item.image_key is None:
            return "choice" if choice else "word"
        if item.image_key.startswith("circle-"):
            return "circle-choice" if choice else "circle"
        return "picture-choice" if choice else "picture"
    # The template schema rejects unrecognized fixed roles.
    return cast(TemplateRole, item.id)


def _exact(step: TaskStepDraft) -> bool:
    return step.layout_mode == "exact" and step.kind != "questionnaire"


def _remap(
    design: ScreenDesign, source: tuple[str, ...], target: tuple[str, ...],
) -> ScreenDesign:
    panels = panel_keys(len(design.panels))
    # An old draft can retain overrides for deleted options. Transfer only current slots.
    elements = {
        new: design.elements[old]
        for old, new in zip((*source, *design.panels), (*target, *panels), strict=True)
        if old in design.elements
    }
    return ScreenDesign.model_validate(design.model_copy(update={
        "elements": elements, "panels": panels,
    }))


def capture_template(
    step: TaskStepDraft, page: str, design: ScreenDesign, name: str,
) -> ScreenTemplate:
    """Capture resolved screen defaults and sparse overrides in authored reading order."""
    resolved = default_design(step, ScreenDesign.model_validate(design))
    screen = build_screen(step, page, resolved)
    items = tuple(e for e in screen.elements if e.kind != "panel")
    roles = tuple(_role(item) for item in items)
    slots = slot_keys(roles)
    exact = _exact(step)
    if not exact and resolved.columns is None:
        # A responsive grid can inherit its column count from the source task.
        # Freeze that arrangement without changing the destination task's settings.
        count = sum(key.startswith("option-") for key in slots)
        if count:
            resolved = resolved.model_copy(update={"columns": min(count, step.columns or 4)})
    snapshot = _remap(resolved, tuple(item.id for item in items), slots)
    return ScreenTemplate.create(name, exact=exact, roles=roles, design=snapshot)


def apply_template(
    template: ScreenTemplate, step: TaskStepDraft, page: str, *,
    styles_only: bool = False, current_design: ScreenDesign | None = None,
) -> ScreenDesign:
    """Return a detached candidate. Only the editor commits an undoable change."""
    template = ScreenTemplate.model_validate(template)
    source = template.design
    if styles_only:
        current = current_design or step.screen_designs.get(page) or ScreenDesign()
        candidate = ScreenDesign.model_validate(current.model_copy(update={
            "background": source.background, "style": source.style,
        }))
    else:
        items = layout(step, page, ScreenDesign())
        if template.exact != _exact(step) or tuple(_role(e) for e in items) != template.roles:
            raise ValueError(
                "The controls or placement mode differ. Apply the screen style only "
                "or choose a matching layout."
            )
        candidate = _remap(source, slot_keys(template.roles), tuple(e.id for e in items))
    build_screen(step, page, candidate)
    return candidate
