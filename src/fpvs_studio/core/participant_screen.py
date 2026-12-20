"""Version 1 participant layouts, independent of saved projects and timed runs.

Coordinates and font sizes use reference pixels. Elements retain reading and
keyboard order. The renderer resolves unspecified style properties and checks
font metrics and image fit against the actual display before presentation.
"""

from __future__ import annotations

from collections.abc import Iterable
from itertools import combinations
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_TASK_TEXT_CHARS = 16_384
MAX_SCREEN_ELEMENTS = 256

ScreenKey = Annotated[str, Field(max_length=128, pattern=r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")]
_Color = Annotated[str, Field(pattern=r"^#[A-Fa-f0-9]{6}$")]
_Length = Annotated[int, Field(ge=1, le=16_384)]
_Text = Annotated[str, Field(max_length=MAX_TASK_TEXT_CHARS, pattern=r"^[^\x00]*$")]
ElementLayer = Annotated[int, Field(ge=-256, le=256)]


class ScreenData(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, allow_inf_nan=False, validate_default=True,
        revalidate_instances="always",
    )


class Style(ScreenData):
    """Optional screen or element overrides. Zero and False are explicit values."""

    family: str | None = Field(
        default=None, max_length=128, pattern=r"^[^\x00\r\n]*[^\s\x00][^\x00\r\n]*$",
    )
    size: int | None = Field(default=None, ge=1, le=1024)
    bold: bool | None = None
    color: _Color | None = None
    fill: _Color | None = None
    accent: _Color | None = None
    align: Literal["left", "center", "right"] | None = None
    padding: int | None = Field(default=None, ge=0, le=8192)
    radius: int | None = Field(default=None, ge=0, le=8192)
    line_height: float | None = Field(default=None, ge=0.5, le=4.0)


class Box(ScreenData):
    """A rectangle measured from the top left. Adjacent edges may touch."""

    x: int = Field(ge=0, lt=16_384)
    y: int = Field(ge=0, lt=16_384)
    width: _Length
    height: _Length

    def overlaps(self, other: Box) -> bool:
        return (
            self.x < other.x + other.width and other.x < self.x + self.width
            and self.y < other.y + other.height and other.y < self.y + self.height
        )


class Element(ScreenData):
    """A participant-facing item. Image keys resolve through a supplied asset map."""

    id: ScreenKey
    kind: Literal[
        "heading", "instructions", "image", "choice", "rating", "input", "submit", "feedback",
        "panel", "fixation",
    ]
    box: Box
    text: _Text = ""
    image_key: ScreenKey | None = None
    alt: _Text = ""
    style: Style = Style()
    required: bool = False
    multiline: bool = False
    enabled: bool = True
    # Some recognition tasks show distractors alongside valid responses.
    # Their visual and keyboard treatment must not reveal the answer key.
    conceal_eligibility: bool = Field(default=False, exclude_if=lambda value: not value)
    layer: ElementLayer = 0

    @model_validator(mode="after")
    def validate_content(self) -> Element:
        if self.kind == "fixation" and self.text != "+":
            raise ValueError("A fixation cue requires a single plus sign.")
        if self.kind == "image" and self.image_key is None:
            raise ValueError("An image requires an image key.")
        if self.image_key is not None and self.kind not in {"image", "choice"}:
            raise ValueError("Only images and choices may reference an image.")
        if self.alt and (self.image_key is None or not self.alt.strip()):
            raise ValueError("Alternative text must name an image.")
        if self.kind in {"image", "feedback", "panel"}:
            if self.text:
                raise ValueError(f"{self.kind} cannot have authored text.")
        elif self.text or self.image_key is None:
            if not self.text.strip():
                raise ValueError(f"{self.kind} requires nonblank text.")
        if self.multiline and self.kind != "input":
            raise ValueError("Only text inputs may be multiline.")
        if self.required and self.kind not in {"input", "rating"}:
            raise ValueError("Only inputs and rating groups may be required.")
        if self.conceal_eligibility and self.kind != "choice":
            raise ValueError("Only choices can conceal response eligibility.")
        if not self.enabled:
            if self.kind not in {"input", "rating", "choice"}:
                raise ValueError(f"{self.kind} must be enabled.")
            if self.kind == "input" and self.required:
                raise ValueError("A required input cannot be disabled.")
        return self


class ScreenCanvas(ScreenData):
    """Reference dimensions and style shared by saved designs and resolved screens."""

    version: Literal[1] = 1
    width: _Length = 960
    height: _Length = 600
    background: _Color = "#122333"
    style: Style = Style()

    @field_validator("version", mode="before")
    @classmethod
    def validate_version_type(cls, value: object) -> object:
        # Literal[1] also accepts True and 1.0 by equality.
        if type(value) is not int:
            raise ValueError("Screen version must be an integer.")
        return value

    def check_boxes(self, boxes: Iterable[tuple[str, Box, Style, bool]]) -> None:
        """Validate placed elements. Decorative panels may sit behind any content."""
        content: dict[str, Box] = {}
        seen: set[str] = set()
        for key, box, style, is_panel in boxes:
            if key in seen:
                raise ValueError(f"Duplicate element ID '{key}'.")
            seen.add(key)
            if box.x + box.width > self.width or box.y + box.height > self.height:
                raise ValueError(f"Element '{key}' extends outside the screen.")
            if is_panel:
                continue
            padding = style.padding if style.padding is not None else self.style.padding or 0
            if 2 * padding >= min(box.width, box.height):
                raise ValueError(f"Padding leaves no content area in '{key}'.")
            content[key] = box
        for first, second in combinations(content, 2):
            if content[first].overlaps(content[second]):
                raise ValueError(f"Elements '{first}' and '{second}' overlap.")


class Screen(ScreenCanvas):
    """One submit action, up to one choice group and one independent rating group."""

    elements: tuple[Element, ...] = Field(min_length=1, max_length=MAX_SCREEN_ELEMENTS)
    min_choices: int = Field(default=0, ge=0, le=MAX_SCREEN_ELEMENTS)
    max_choices: int = Field(default=1, ge=1, le=MAX_SCREEN_ELEMENTS)

    @field_validator("elements", mode="before")
    @classmethod
    def preserve_order(cls, value: object) -> object:
        # Accept JSON arrays supplied as Python data, but reject unordered containers.
        return tuple(value) if isinstance(value, list) else value

    @model_validator(mode="after")
    def validate_layout(self) -> Screen:
        self.check_boxes(
            (item.id, item.box, item.style, item.kind == "panel") for item in self.elements
        )
        return self

    @model_validator(mode="after")
    def validate_controls(self) -> Screen:
        if sum(item.kind == "submit" for item in self.elements) != 1:
            raise ValueError("A screen requires exactly one enabled submit button.")
        if sum(item.kind == "feedback" for item in self.elements) > 1:
            raise ValueError("A screen can have only one feedback region.")

        choices = [item for item in self.elements if item.kind == "choice"]
        if choices:
            if not self.min_choices <= self.max_choices <= sum(item.enabled for item in choices):
                raise ValueError("Choice limits must be ordered and fit the enabled choices.")
        elif (self.min_choices, self.max_choices) != (0, 1):
            raise ValueError("A screen without choices must use the default choice limits.")

        ratings = [item for item in self.elements if item.kind == "rating"]
        if ratings:
            if not any(item.enabled for item in ratings):
                raise ValueError("A rating group needs at least one enabled rating.")
            if len({item.required for item in ratings}) != 1:
                raise ValueError("All ratings must agree on whether the group is required.")
        return self
