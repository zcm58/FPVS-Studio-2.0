"""Data-only participant screen contracts and legacy serialization isolation."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.participant_screen import Box, Element, Screen, Style
from fpvs_studio.core.serialization import model_to_json
from fpvs_studio.core.session_plan import SessionPlan

_SUBMIT = Element(
    id="done", kind="submit", text="Continue", box=Box(x=800, y=540, width=160, height=60),
)


def _item(index: int, kind: str, text: object = "", **options: object) -> Element:
    return Element.model_validate({
        "id": f"item-{index}", "kind": kind, "text": text,
        "box": Box(x=(index % 4) * 240, y=(index // 4) * 120, width=240, height=120),
        **options,
    })


def test_json_round_trip_preserves_order_and_unresolved_overrides() -> None:
    screen = Screen(
        style=Style(family="Open Sans", bold=True, size=30, padding=16, line_height=1.3),
        elements=(
            _item(1, "heading", "Mémoire"),
            _item(
                0, "instructions", "记住这些图片\nتذكّر الصور", style=Style(bold=False, padding=0),
            ),
            _item(2, "image", image_key="picture_1", alt="Blue house"),
            _item(3, "feedback"),
            _SUBMIT,
        ),
    )
    assert (screen.version, screen.width, screen.height) == (1, 960, 600)
    assert screen.background == "#122333"
    assert Screen.model_validate_json(screen.model_dump_json()) == screen
    restored = Screen.model_validate(screen.model_dump(mode="json", exclude_none=True))
    assert restored == screen
    ids = tuple(e.id for e in restored.elements)
    assert ids == ("item-1", "item-0", "item-2", "item-3", "done")
    assert restored.elements[1].style.model_dump(exclude_none=True) == {"bold": False, "padding": 0}
    assert restored.elements[2].alt == "Blue house"
    assert isinstance(restored.elements, tuple)
    for model, field in (
        (restored, "width"), (restored.elements[0], "text"),
        (restored.style, "size"), (restored.elements[0].box, "height"),
    ):
        with pytest.raises(ValidationError, match="frozen"):
            setattr(model, field, None)


def test_one_screen_can_combine_image_choices_ratings_and_multiple_inputs() -> None:
    items = (
        _item(0, "choice", image_key="house", alt="House"),
        _item(1, "choice", "School", image_key="school"),
        _item(2, "choice", "Other"),
        _item(3, "choice", "Unavailable", enabled=False),
        _item(4, "rating", "Unsure", required=True),
        _item(5, "rating", "Certain", required=True),
        _item(6, "input", "Answer", required=True),
        _item(7, "input", "Comments", multiline=True),
        _SUBMIT,
    )
    screen = Screen(elements=items, min_choices=2, max_choices=3)
    assert screen.elements == items


@pytest.mark.parametrize("version", [0, 2, "1", 1.0, True])
def test_version_requires_supported_integer(version: object) -> None:
    with pytest.raises(ValidationError):
        Screen.model_validate({"version": version, "elements": [_SUBMIT]})


@pytest.mark.parametrize("overrides", [
    {"width": 16_385}, {"height": 0}, {"width": 960.0}, {"background": "red"},
    {"script": "alert()"}, {"style": {"fontUrl": "https://example.org/font"}},
    {"style": {"family": "  "}}, {"style": {"bold": 1}}, {"style": {"color": "#ABC"}},
    {"style": {"fill": "#ff0011ff"}}, {"style": {"accent": "#0z1111"}},
    {"style": {"size": 0}}, {"style": {"align": "justify"}}, {"style": {"padding": -1}},
    {"style": {"radius": 8193}}, {"style": {"line_height": float("inf")}},
    {"style": {"line_height": float("nan")}}, {"style": {"line_height": 0.0}},
    {"elements": {_SUBMIT}}, {"min_choices": -1}, {"max_choices": 0},
])
def test_rejects_invalid_layout_and_style_values(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Screen.model_validate({"elements": [_SUBMIT], **overrides})


@pytest.mark.parametrize(
    "key", ["", "a b", "a.b", "../unsafe", r"dir\file", "file:/path", "a" * 129],
)
def test_element_ids_and_image_keys_are_plain_symbols(key: str) -> None:
    with pytest.raises(ValidationError):
        _item(0, "heading", "Hello", id=key)
    with pytest.raises(ValidationError):
        _item(0, "image", image_key=key)


@pytest.mark.parametrize(("kind", "options"), [
    ("heading", {"text": "   "}), ("heading", {"text": "A\x00B"}),
    ("instructions", {}), ("input", {"text": 1}), ("rating", {}),
    ("input", {}), ("choice", {}), ("submit", {}),
    ("choice", {"text": "A", "required": True}), ("choice", {"text": "A", "alt": "No image"}),
    ("heading", {"text": "A", "image_key": "tree"}), ("image", {}),
    ("image", {"image_key": "tree", "text": "Tree"}), ("feedback", {"text": "Fixed"}),
    ("input", {"text": "Why?", "required": True, "enabled": False}),
    ("submit", {"text": "Submit", "enabled": False}),
    ("rating", {"text": "A", "multiline": True}), ("script", {"text": "Hello"}),
    ("instructions", {"text": "Hello", "onClicked": "action()"}),
])
def test_rejects_invalid_element_payload(kind: str, options: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _item(0, kind, **options)


@pytest.mark.parametrize("changes", [
    {"x": -1}, {"y": -1}, {"width": 0}, {"height": 0}, {"x": 3.5}, {"x": True},
    {"x": float("inf")}, {"anchor": "right"},
])
def test_rejects_invalid_reference_pixels(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Box.model_validate({"x": 0, "y": 0, "width": 1, "height": 1, **changes})


def test_box_edges_can_touch_but_must_fit_without_overlap() -> None:
    def beside(x: int, y: int) -> Element:
        return _item(0, "input", "Name", box=Box(x=x, y=y, width=100, height=60))

    Screen(elements=(beside(700, 540), _SUBMIT))
    with pytest.raises(ValidationError, match="overlap"):
        Screen(elements=(beside(701, 540), _SUBMIT))
    for x, y in ((861, 0), (0, 541)):
        with pytest.raises(ValidationError, match="outside"):
            Screen(elements=(beside(x, y), _SUBMIT))
    with pytest.raises(ValidationError, match="Padding"):
        Screen(elements=(_SUBMIT,), style=Style(padding=30))
    button = _SUBMIT.model_copy(update={"style": Style(padding=0)})
    Screen(elements=(button,), style=Style(padding=30))


@pytest.mark.parametrize(("items", "message"), [
    ((_item(0, "heading", "Hello", id="done"),), "Duplicate"),
    ((_item(0, "submit", "Another"),), "exactly one"),
    ((_item(0, "feedback"), _item(1, "feedback")), "only one feedback"),
    ((_item(0, "rating", "A", required=True), _item(1, "rating", "B")), "agree"),
    ((_item(0, "rating", "A", enabled=False),), "enabled rating"),
    ((_item(0, "choice", "A", enabled=False),), "enabled choices"),
])
def test_rejects_ambiguous_or_impossible_controls(items: tuple[Element, ...], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Screen(elements=(*items, _SUBMIT))


def test_submit_and_achievable_choice_limits_are_required() -> None:
    choices = (_item(0, "choice", "A"), _item(1, "choice", "B", enabled=False))
    with pytest.raises(ValidationError, match="exactly one"):
        Screen(elements=choices)
    with pytest.raises(ValidationError, match="without choices"):
        Screen(elements=(_SUBMIT,), min_choices=1)
    for minimum, maximum in ((2, 1), (0, 2)):
        with pytest.raises(ValidationError, match="Choice limits"):
            Screen(elements=(*choices, _SUBMIT), min_choices=minimum, max_choices=maximum)


def test_standalone_screen_leaves_project_and_seeded_session_bytes_unchanged(
    sample_project: ProjectFile, sample_project_root: Path,
) -> None:
    def compile_plan(project: ProjectFile) -> str:
        return model_to_json(compile_session_plan(
            project, project_root=sample_project_root, refresh_hz=60, random_seed=311,
            session_id="screen-isolation",
        ))

    project_json = model_to_json(sample_project)
    plan_json = compile_plan(sample_project)
    standalone = Screen(elements=(_SUBMIT,), style=Style(accent="#d3AB12"))
    assert Screen.model_validate_json(standalone.model_dump_json()) == standalone

    restored = ProjectFile.model_validate_json(project_json)
    assert model_to_json(restored) == project_json
    assert model_to_json(SessionPlan.model_validate_json(plan_json)) == plan_json
    assert compile_plan(restored) == plan_json
    for model in (ProjectFile, SessionPlan):
        assert "Screen" not in model.model_json_schema().get("$defs", {})
