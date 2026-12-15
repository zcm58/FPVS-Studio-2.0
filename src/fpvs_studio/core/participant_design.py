"""Opt-in appearance overrides for authoring participant screens.

The page supplies the content, control semantics and reading order. Designs can
position and style those elements or add noninteractive background panels.
"""

from __future__ import annotations

from pydantic import Field, field_validator, model_validator

from fpvs_studio.core.participant_screen import (
    MAX_SCREEN_ELEMENTS,
    Box,
    ElementLayer,
    ScreenCanvas,
    ScreenData,
    ScreenKey,
    Style,
)


class ParticipantStyle(ScreenData):
    """Project-wide participant defaults. Missing values follow the task's own theme."""

    background: str | None = Field(default=None, pattern=r"^#[A-Fa-f0-9]{6}$")
    style: Style = Style()


class ElementLayout(ScreenData):
    """A missing box inherits the generated position for this page."""

    box: Box | None = None
    style: Style = Style()
    layer: ElementLayer = 0


class ScreenDesign(ScreenCanvas):
    """Appearance and explicit placements, keyed by stable element identity."""

    columns: int | None = Field(default=None, ge=1, le=MAX_SCREEN_ELEMENTS)
    elements: dict[ScreenKey, ElementLayout] = Field(
        default_factory=dict, max_length=MAX_SCREEN_ELEMENTS,
    )
    panels: tuple[ScreenKey, ...] = Field(default=(), max_length=MAX_SCREEN_ELEMENTS)

    @field_validator("panels", mode="before")
    @classmethod
    def preserve_panel_order(cls, value: object) -> object:
        # Project migration passes decoded JSON arrays to model_validate.
        return tuple(value) if isinstance(value, list) else value

    @model_validator(mode="after")
    def validate_design(self) -> ScreenDesign:
        panels = set(self.panels)
        if len(panels) != len(self.panels):
            raise ValueError("Panel IDs must be unique.")
        for key in self.panels:
            if key not in self.elements or self.elements[key].box is None:
                raise ValueError(f"Panel '{key}' requires an explicit box.")
        self.check_boxes(
            (key, layout.box, layout.style, key in panels)
            for key, layout in self.elements.items() if layout.box is not None
        )
        return self
