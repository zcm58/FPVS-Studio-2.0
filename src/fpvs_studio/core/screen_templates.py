"""Independent local copies of participant appearance, without task data or media."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import Field, field_validator, model_validator

from fpvs_studio.core.participant_design import ScreenDesign
from fpvs_studio.core.participant_portability import portable_font_families
from fpvs_studio.core.participant_screen import MAX_SCREEN_ELEMENTS, ScreenData
from fpvs_studio.core.paths import ProjectPathResolver, filesystem_path, templates_dir
from fpvs_studio.core.serialization import atomic_text_write, model_to_json, read_json_file

_LIBRARY = templates_dir(Path(".")) / "participant-screens"
_FILENAME = "template.json"
_MAX_BYTES = 512 * 1024
_PORTABLE_FONTS = {None, *portable_font_families()}

# Roles are in reading order, independent of labels, exact item IDs and z order.
TemplateRole = Literal[
    "heading", "prompt", "question", "answer", "paragraph", "feedback", "submit",
    "minimum", "maximum", "rating", "word", "picture", "circle", "choice",
    "picture-choice", "circle-choice",
]
_OPTION_ROLES = {"word", "picture", "circle", "choice", "picture-choice", "circle-choice"}


def slot_keys(roles: tuple[TemplateRole, ...]) -> tuple[str, ...]:
    """Assign a portable ID to each position without retaining the source task's IDs."""
    keys: list[str] = []
    option = rating = 0
    for role in roles:
        if role in _OPTION_ROLES:
            option += 1
            keys.append(f"option-{option}")
        elif role == "rating":
            rating += 1
            keys.append(f"rating-{rating}")
        else:
            keys.append("answer" if role == "paragraph" else role)
    return tuple(keys)


def panel_keys(count: int) -> tuple[str, ...]:
    return tuple(f"panel-{index + 1}" for index in range(count))


class ScreenTemplate(ScreenData):
    """A versioned, content-free arrangement with fixed and repeated control slots."""

    schema_version: Literal["1.0.0"]
    template_id: str = Field(pattern=r"^[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}$")
    name: str = Field(min_length=1, max_length=100)
    exact: bool
    roles: tuple[TemplateRole, ...] = Field(min_length=1, max_length=MAX_SCREEN_ELEMENTS)
    design: ScreenDesign

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not value.strip() or not value.isprintable():
            raise ValueError("Enter a layout name on one line.")
        return value.strip()

    @model_validator(mode="after")
    def validate_layout(self) -> ScreenTemplate:
        slots = slot_keys(self.roles)
        panels = self.design.panels
        if slots[-1] != "submit" or len(slots) != len(set(slots)):
            raise ValueError("The layout needs unique controls and one final submit slot.")
        if len(slots) + len(panels) > MAX_SCREEN_ELEMENTS:
            raise ValueError("The layout has too many controls and panels.")
        unknown = set(self.design.elements).difference(slots, panels)
        if panels != panel_keys(len(panels)) or unknown:
            raise ValueError("The layout contains an unknown control or panel.")
        styles = [self.design.style, *(item.style for item in self.design.elements.values())]
        if any(style.family not in _PORTABLE_FONTS for style in styles):
            raise ValueError("Choose Arial or Open Sans before saving a reusable layout.")
        return self

    @classmethod
    def create(
        cls, name: str, *, exact: bool, roles: tuple[TemplateRole, ...], design: ScreenDesign,
    ) -> ScreenTemplate:
        return cls(
            schema_version="1.0.0", template_id=uuid4().hex, name=name,
            exact=exact, roles=roles, design=design,
        )


@dataclass(frozen=True)
class TemplateCatalog:
    templates: tuple[ScreenTemplate, ...] = ()
    issues: tuple[str, ...] = ()


def _contained(root: Path, relative: Path) -> Path:
    resolver = ProjectPathResolver(root)
    path = resolver.resolve(relative.as_posix())
    if Path(resolver.relative_posix(path)) != relative:
        raise ValueError("A linked layout path points outside its expected location.")
    return path


def list_screen_templates(fpvs_root: Path) -> TemplateCatalog:
    """List validated copies without creating files or modifying damaged entries."""
    library = _contained(fpvs_root, _LIBRARY)
    if not library.exists():
        return TemplateCatalog()
    templates: list[ScreenTemplate] = []
    issues: list[str] = []
    for folder in library.iterdir():
        if folder.name.startswith("."):
            continue
        try:
            path = _contained(library, Path(folder.name) / _FILENAME)
            if not path.is_file():
                raise ValueError("Missing layout file.")
            template = read_json_file(path, ScreenTemplate, maximum_bytes=_MAX_BYTES)
            if template.template_id != folder.name:
                raise ValueError("Layout identity mismatch.")
        except (OSError, ValueError, RuntimeError):
            issues.append(f"Could not read layout {folder.name}. Check its files or version.")
        else:
            templates.append(template)
    templates.sort(key=lambda t: (t.name.casefold(), t.template_id))
    return TemplateCatalog(tuple(templates), tuple(sorted(issues)))


def save_screen_template(fpvs_root: Path, template: ScreenTemplate) -> ScreenTemplate:
    """Create an independent library item. Never overwrite another layout."""
    template = ScreenTemplate.model_validate(template)
    text = model_to_json(template)
    if len(text.encode("utf-8")) > _MAX_BYTES:
        raise ValueError("This layout is too large to save.")
    if not filesystem_path(fpvs_root).is_dir():
        raise ValueError("Choose an existing FPVS Studio Root Folder in Settings.")
    catalog = list_screen_templates(fpvs_root)
    if any(t.name.casefold() == template.name.casefold() for t in catalog.templates):
        raise ValueError("This layout name is already in use. Enter another name.")
    library = _contained(fpvs_root, _LIBRARY)
    library.mkdir(parents=True, exist_ok=True)
    folder = _contained(library, Path(template.template_id))
    folder.mkdir()  # Exclusive, including when another writer has claimed this UUID.
    try:
        atomic_text_write(folder / _FILENAME, text)
    except BaseException:
        with suppress(OSError):
            folder.rmdir()
        raise
    return template


def copy_screen_template(
    fpvs_root: Path, template: ScreenTemplate, name: str,
) -> ScreenTemplate:
    """Save the selected snapshot under a new name and identity."""
    source = ScreenTemplate.model_validate(template)
    copy = ScreenTemplate.create(name, exact=source.exact, roles=source.roles, design=source.design)
    return save_screen_template(fpvs_root, copy)
