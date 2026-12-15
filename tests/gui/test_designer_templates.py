"""Designer role mapping over detached, synthetic task drafts."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from fpvs_studio.core.participant_design import ElementLayout, ScreenDesign
from fpvs_studio.core.participant_screen import Box, Style
from fpvs_studio.gui.condition_task_drafts import TaskOptionDraft, TaskQuestionDraft, TaskStepDraft
from fpvs_studio.gui.designer_edits import DesignerEdits
from fpvs_studio.gui.designer_layout import build_screen, option_element_id
from fpvs_studio.gui.designer_templates import apply_template, capture_template


def _choice(page, *options):
    return TaskStepDraft(
        "examples", kind="questionnaire", title="Survey",
        questions=[TaskQuestionDraft(
            page, prompt=f"Choose a {page}.", kind="single_choice", randomize_options=True,
            options=[TaskOptionDraft(k, k.title(), correct=i == 0) for i, k in enumerate(options)],
        )],
    )


def test_transfer_uses_slots_and_preserves_question_identity_and_undo():
    source = _choice("flower", "rose", "iris")
    source_layout = ScreenDesign(
        background="#113355", style=Style(family="Open Sans"), panels=("custom-id",),
        elements={
            "custom-id": ElementLayout(box=Box(x=0, y=0, width=300, height=450)),
            "option-iris": ElementLayout(
                box=Box(x=540, y=245, width=290, height=126),
                style=Style(bold=True), layer=2,
            ),
            "option-deleted": ElementLayout(style=Style(size=16)),
        },
    )
    template = capture_template(source, "flower", source_layout, "Blue")
    snapshot = template.model_dump_json()
    assert all(word not in snapshot for word in ("flower", "iris", "rose", "deleted", "custom-id"))
    assert template.design.panels == ("panel-1",)
    assert "option-2" in template.design.elements
    target = _choice("tree", "elm", "oak")
    original = copy.deepcopy(target)
    edits = DesignerEdits(target)
    candidate = apply_template(template, target, "tree")
    edits.save(candidate, "")
    assert target == original and edits.state.step.questions == original.questions
    assert candidate.elements["option-oak"] == source_layout.elements["option-iris"]
    assert set(candidate.elements) == {"panel-1", "option-oak"}
    assert candidate.background == "#113355"
    assert candidate.style.family == "Open Sans"
    assert edits.state.step.screen_designs == {"tree": candidate}
    assert len(edits.undo) == 1
    edits.travel(forward=False)
    assert edits.state.step == original
    edits.travel(forward=True)
    assert edits.design == candidate
    source_layout.elements.clear()
    candidate.elements.clear()
    assert template.model_dump_json() == snapshot


@pytest.mark.parametrize(("columns", "override", "expected"), [
    (2, None, 2), (None, None, 4), (2, 1, 1),
])
def test_layout_captures_source_grid_without_changing_target_task(columns, override, expected):
    source = _choice("flower", "rose", "iris", "lily", "tulip")
    source.columns = columns
    design = ScreenDesign(columns=override)
    template = capture_template(source, "flower", design, "Grid")
    target = _choice("tree", "elm", "oak", "birch", "pine")
    target.columns = 3
    candidate = apply_template(template, target, "tree")
    before = build_screen(source, "flower", design)
    after = build_screen(target, "tree", candidate)
    assert candidate.columns == expected
    assert [e.box for e in before.elements] == [e.box for e in after.elements]
    assert target.columns == 3 and design.columns == override
    assert apply_template(template, target, "tree", styles_only=True).columns is None


def test_apply_styles_only_preserves_incompatible_controls_and_overrides():
    source = _choice("a", "red", "green")
    template = capture_template(
        source, "a", ScreenDesign(background="#123456", style=Style(size=20)), "Sea",
    )
    target = _choice("b", "one", "two", "three")
    original = ScreenDesign(columns=2, elements={"option-two": ElementLayout(style=Style(size=16))})
    target.screen_designs["b"] = original
    with pytest.raises(ValueError, match="style only"):
        apply_template(template, target, "b")
    candidate = apply_template(template, target, "b", styles_only=True)
    assert candidate.columns == 2 and candidate.elements == original.elements
    assert candidate.style.size == 20 and candidate.background == "#123456"
    assert target.screen_designs["b"] == original
    assert candidate.elements is not original.elements


def test_template_does_not_copy_staged_media_or_long_hashed_ids():
    def study(key, name):
        return TaskStepDraft("study", kind="study", options=[
            TaskOptionDraft(key, name, source_path=Path(name), selectable=False),
        ])

    source = study("picture-" + "x" * 150, "original.png")
    target = study("different", "other.png")
    source_key = option_element_id(source.options[0])
    assert source_key.startswith("option_")
    template = capture_template(source, "step", ScreenDesign(
        elements={source_key: ElementLayout(layer=4)},
    ), "Photo")
    assert "original.png" not in template.model_dump_json()
    assert source_key not in template.model_dump_json()
    applied = apply_template(template, target, "step")
    assert applied.elements["option-different"].layer == 4
    assert target.options[0].source_path == Path("other.png")
    target.options[0].source_path = None
    with pytest.raises(ValueError, match="differ"):
        apply_template(template, target, "step")


def test_placement_mode_and_multiline_are_part_of_compatibility():
    step = TaskStepDraft("welcome", prompt="Begin", title="")
    template = capture_template(step, "step", ScreenDesign(), "Welcome")
    step.layout_mode = "exact"
    with pytest.raises(ValueError, match="placement"):
        apply_template(template, step, "step")
    target = TaskStepDraft("responses", kind="questionnaire", questions=[
        TaskQuestionDraft("note", kind="short_text"),
        TaskQuestionDraft("details", kind="long_text"),
    ])
    template = capture_template(target, "note", ScreenDesign(), "Short")
    with pytest.raises(ValueError, match="controls"):
        apply_template(template, target, "details")


def test_apply_rechecks_automatic_boxes_with_the_destination_content():
    source = _choice("a", "yes", "no")
    layout = ScreenDesign(elements={"question": ElementLayout(
        box=Box(x=72, y=110, width=816, height=72),
    )})
    template = capture_template(source, "a", layout, "Small heading")
    target = _choice("b", "left", "right")
    target.title = "A heading whose words require a second line to fit"
    with pytest.raises(ValueError, match="overlap"):
        apply_template(template, target, "b")
    assert not target.screen_designs


def test_rating_template_maps_ticks_without_changing_the_scale():
    step = TaskStepDraft("responses", kind="questionnaire", questions=[
        TaskQuestionDraft("count", kind="rating"),
        TaskQuestionDraft("certainty", kind="rating", minimum_value=0, maximum_value=4),
    ])
    source = ScreenDesign(elements={"rating-2": ElementLayout(style=Style(bold=False))})
    template = capture_template(step, "count", source, "Scale")
    assert template.design.columns is None
    applied = apply_template(template, step, "certainty")
    screen = build_screen(step, "certainty", applied)
    second = next(item for item in screen.elements if item.id == "rating-2")
    assert second.style.bold is False and second.text == "1"
