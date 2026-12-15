"""Detached designer edits. Each completed gesture creates a single undo entry."""

from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from pathlib import Path

from fpvs_studio.core.participant_design import ElementLayout, ParticipantStyle, ScreenDesign
from fpvs_studio.core.participant_portability import portable_font_families
from fpvs_studio.core.participant_screen import Box, Element, Style
from fpvs_studio.gui.condition_task_drafts import TaskOptionDraft, TaskStepDraft, unique_id
from fpvs_studio.gui.designer_layout import layout, option_element_id, page_names


@dataclass(frozen=True)
class Snapshot:
    step: TaskStepDraft
    page: str
    selected: str = ""


class DesignerEdits:
    """Share unchanged drafts and style objects across history without mutating them."""

    def __init__(self, step: TaskStepDraft, defaults: ParticipantStyle | None = None) -> None:
        self._background = defaults.background if defaults else None
        self.pages = page_names(step)
        self.state = Snapshot(copy.deepcopy(step), next(iter(self.pages)))
        self.undo: list[Snapshot] = []
        self.redo: list[Snapshot] = []

    @property
    def design(self) -> ScreenDesign:
        s = self.state
        return s.step.screen_designs.get(s.page) or (
            ScreenDesign(background=self._background) if self._background else ScreenDesign()
        )

    def select(self, key: str) -> None:
        self.state = replace(self.state, selected=key)

    def select_page(self, page: str) -> None:
        self.state = Snapshot(self.state.step, page)

    def travel(self, *, forward: bool) -> None:
        source, target = (self.redo, self.undo) if forward else (self.undo, self.redo)
        if source:
            target.append(self.state)
            self.state = source.pop()
            self.pages = page_names(self.state.step)

    def _push(self, step: TaskStepDraft, selected: str | None = None) -> None:
        if step != self.state.step:
            self.undo.append(self.state)
            del self.undo[:-80]
            self.redo.clear()
        self.pages = page_names(step)
        self.state = replace(
            self.state, step=step, selected=self.state.selected if selected is None else selected,
        )

    def save(self, design: ScreenDesign | None, selected: str | None = None) -> None:
        s = self.state
        designs = dict(s.step.screen_designs)
        if design is None or (not self._background and design == ScreenDesign()):
            designs.pop(s.page, None)
        else:
            designs[s.page] = design
        self._push(replace(s.step, screen_designs=designs), selected)

    def replace_local_fonts(self) -> None:
        """Replace explicit page and element families without altering other overrides."""
        portable = portable_font_families()

        def replace_family(style: Style) -> Style:
            if not style.family or style.family in portable:
                return style
            return style.model_copy(update={"family": "Open Sans"})

        design = self.design
        elements = {
            key: item.model_copy(update={"style": replace_family(item.style)})
            for key, item in design.elements.items()
        }
        self.save(design.model_copy(update={
            "style": replace_family(design.style), "elements": elements,
        }))

    def change_element(self, key: str, **changes: object) -> None:
        design = self.design
        values = dict(design.elements)
        values[key] = values.get(key, ElementLayout()).model_copy(update=changes)
        if values[key] == ElementLayout():
            values.pop(key)
        self.save(design.model_copy(update={"elements": values}), key)

    def edit_style(self, name: str, value: object) -> None:
        design, key = self.design, self.state.selected
        style = design.elements.get(key, ElementLayout()).style if key else design.style
        updated = Style.model_validate({**style.model_dump(), name: value})
        if key:
            self.change_element(key, style=updated)
        else:
            self.save(design.model_copy(update={"style": updated}))

    def move_layer(self, direction: int) -> None:
        design, key = self.design, self.state.selected
        layers = sorted(
            (e for e in layout(self.state.step, self.state.page, design)
             if (e.kind == "panel") == (key in design.panels)),
            key=lambda item: item.layer,
        )
        index = next(i for i, item in enumerate(layers) if item.id == key)
        other = index + direction
        if not 0 <= other < len(layers):
            return
        layers[index], layers[other] = layers[other], layers[index]
        values = dict(design.elements)
        for position, item in enumerate(layers):
            values[item.id] = values.get(item.id, ElementLayout()).model_copy(
                update={"layer": position},
            )
        self.save(design.model_copy(update={"elements": values}))

    def add_panel(self) -> None:
        design = self.design
        key = unique_id("panel", set(design.elements))
        box = Box(x=design.width // 4, y=design.height // 4, width=design.width // 2,
                  height=design.height // 2)
        item = ElementLayout(box=box, style=Style(fill="#284657", radius=16))
        self.save(design.model_copy(update={
            "panels": (*design.panels, key), "elements": {**design.elements, key: item},
        }), key)

    def delete_panel(self, key: str) -> None:
        design = self.design
        if key in design.panels:
            self.save(design.model_copy(update={
                "panels": tuple(k for k in design.panels if k != key),
                "elements": {k: v for k, v in design.elements.items() if k != key},
            }), "")

    def add_image(self, source: Path) -> None:
        step = self.state.step
        key = unique_id(source.stem, {o.option_id for o in step.options})
        option = TaskOptionDraft(option_id=key, source_path=source, selectable=False)
        self._push(replace(step, options=[*step.options, option]), option_element_id(option))

    def edit_text(self, value: str) -> None:
        s = self.state
        if s.selected == "heading":
            self._push(replace(s.step, title=value))
        elif s.selected == "prompt":
            self._push(replace(s.step, prompt=value))
        elif s.selected == "submit":
            self._push(replace(s.step, submit_label=value))
        elif s.selected in {"question", "answer"}:
            self._push(replace(s.step, questions=[
                replace(q, prompt=value) if q.question_id == s.page else q
                for q in s.step.questions
            ]))


def align_box(item: Element, action: str, design: ScreenDesign) -> Box:
    box = item.box
    dx = design.width - box.width
    dy = design.height - box.height
    values = {"left": ("x", 0), "center": ("x", dx // 2), "right": ("x", dx),
              "top": ("y", 0), "middle": ("y", dy // 2), "bottom": ("y", dy)}
    field, value = values[action]
    return box.model_copy(update={field: value})
