"""Designer geometry, answer semantics and read-only asset selection."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from fpvs_studio.core.masking_presets import MASKING_COLORS, create_masking_modifier
from fpvs_studio.core.participant_design import ElementLayout, ScreenDesign
from fpvs_studio.core.participant_screen import Box, Style
from fpvs_studio.gui.condition_task_drafts import (
    TaskOptionDraft,
    TaskQuestionDraft,
    TaskStepDraft,
    step_to_draft,
)
from fpvs_studio.gui.designer_layout import (
    build_screen,
    default_design,
    layout,
    load_pictures,
    page_names,
)
from fpvs_studio.gui.participant_screen import ScreenView


def _words() -> list[TaskOptionDraft]:
    return [TaskOptionDraft(f"id-{i}", word) for i, word in enumerate(
        ("Lake", "  Île  ", "Oak", "橋", "Coast", "Forest"),
    )]


def _survey(*questions: TaskQuestionDraft) -> TaskStepDraft:
    return TaskStepDraft(
        "survey", kind="questionnaire", questions=list(questions), title="After the task",
        prompt="Take your time.", submission_mode="explicit", submit_label="Save answer",
    )


def test_grid_reflows_without_moving_authored_overrides_or_changing_answers() -> None:
    step = TaskStepDraft(
        "remember", kind="choice_grid", title="Recall", prompt="Pick two words.",
        options=_words(), complete_after_one_valid_choice=False,
        minimum_selections=2, maximum_selections=2, randomize_options=True,
    )
    step.options[0].selectable = False
    step.options[1].score = 4.75
    original = deepcopy(step)
    design = default_design(step).model_copy(update={"columns": 3})
    screen = build_screen(step, "step", design)
    assert page_names(step) == {"step": "Recall"}
    assert screen.style.family == step.font_family
    assert (screen.min_choices, screen.max_choices) == (2, 2)
    cells = [e for e in screen.elements if e.kind == "choice"]
    assert [c.text for c in cells] == [o.label for o in step.options]
    assert not cells[0].enabled and cells[1].enabled
    assert cells[0].box.y == cells[2].box.y < cells[3].box.y
    assert any(e.kind == "feedback" for e in screen.elements)
    assert step == original
    step.options.reverse()
    override = ElementLayout(style=Style(size=27), layer=2)
    changed = design.model_copy(update={"elements": {"option-id-1": override}})
    updated = build_screen(step, "step", changed)
    match = next(e for e in updated.elements if e.text == "  Île  ")
    assert match.id == "option-id-1" and match.style.size == 27 and match.layer == 2
    step.complete_after_one_valid_choice = True
    single = build_screen(step, "step", changed)
    assert (single.min_choices, single.max_choices) == (1, 1)


def test_study_inherits_styles_and_keeps_panel_behind_words() -> None:
    step = TaskStepDraft("study", kind="study", options=_words(), title="Read these words")
    panel = Box(x=16, y=16, width=928, height=560)
    design = ScreenDesign(
        columns=3, style=Style(size=22, align="left", bold=False), panels=("paper",),
        elements={
            "paper": ElementLayout(box=panel, style=Style(fill="#385672")),
            "option-id-2": ElementLayout(style=Style(bold=True)),
        },
    )
    screen = build_screen(step, "step", design)
    items = {e.id: e for e in screen.elements}
    assert items["paper"].kind == "panel" and items["paper"].box == panel
    assert items["option-id-2"].style.bold is True
    assert items["option-id-0"].style == Style()
    assert all(e.kind == "instructions" for e in items.values() if e.id.startswith("option-"))
    assert screen.style == design.style.model_copy(update={"family": step.font_family})
    step.font_family = "Open Sans"
    assert build_screen(step, "step", design).style.family == "Open Sans"
    assert design.style.family is None


def test_one_stable_page_per_question_with_original_limits_and_content() -> None:
    step = _survey(
        TaskQuestionDraft("optional", "single_choice", "Pick one.", False, _words()),
        TaskQuestionDraft("many", "multiple_choice", options=_words(), minimum_selections=2),
        TaskQuestionDraft("sure", "rating", "Certain?", False, minimum_value=-1,
                          maximum_value=1, step_value=0.5, minimum_label="No", maximum_label="Yes"),
    )
    step.questions[1].options[0].selectable = False
    assert list(page_names(step)) == ["optional", "many", "sure"]
    one = build_screen(step, "optional", ScreenDesign())
    many = build_screen(step, "many", ScreenDesign())
    assert (one.min_choices, one.max_choices) == (0, 1)
    assert (many.min_choices, many.max_choices) == (2, 5)
    rating = build_screen(step, "sure", ScreenDesign())
    items = {e.id: e for e in rating.elements}
    assert items["heading"].text == step.title and items["prompt"].text == step.prompt
    assert items["question"].text == "Certain?"
    assert items["minimum"].text == "No" and items["maximum"].text == "Yes"
    assert items["submit"].text == "Save answer"
    ticks = [e for e in items.values() if e.kind == "rating"]
    assert [e.text for e in ticks] == ["-1", "-0.5", "0", "0.5", "1"]
    assert ticks[0].id == "rating-1" and all(not e.required for e in ticks)
    step.questions[2].step_value = 0.6
    with pytest.raises(ValueError, match="aligned"):
        layout(step, "sure", ScreenDesign())


def test_inputs_use_question_prompt_once_and_preserve_required_flags() -> None:
    step = _survey(
        TaskQuestionDraft("short", "short_text", "First word?"),
        TaskQuestionDraft("long", "long_text", "Explain.", False),
        TaskQuestionDraft("number", "numeric", "How many?"),
    )
    for question in step.questions:
        screen = build_screen(step, question.question_id, default_design(step))
        answer, = [e for e in screen.elements if e.text == question.prompt]
        assert answer.id == "answer" and answer.kind == "input"
        assert answer.multiline is (question.kind == "long_text")
        assert answer.required == question.required


def test_editor_can_repair_incomplete_or_overlapping_drafts_before_preview() -> None:
    step = _survey(TaskQuestionDraft("note", "long_text", ""))
    design = default_design(step)
    assert next(e for e in layout(step, "note", design) if e.id == "answer").text == ""
    with pytest.raises(ValueError, match="nonblank"):
        build_screen(step, "note", design)
    step.questions[0].prompt = "What did you notice?"
    override = ElementLayout(box=Box(x=72, y=32, width=816, height=120))
    changed = design.model_copy(update={"elements": {"answer": override}})
    assert next(e for e in layout(step, "note", changed) if e.id == "answer").box == override.box
    with pytest.raises(ValueError, match="overlap"):
        build_screen(step, "note", changed)
    with pytest.raises(ValueError, match="Unknown"):
        build_screen(step, "missing", design)


def _image(path: Path, color: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = QImage(50, 50, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))


def test_draft_picture_cache_tracks_changes_and_releases_previous_pages(tmp_path: Path) -> None:
    source = tmp_path / "other.png"
    _image(source, "#125879")
    draft = TaskStepDraft(
        "study", kind="study", options=[TaskOptionDraft("sample", "Scene", source_path=source)],
    )
    cache = {}
    first = next(iter(load_pictures(tmp_path, draft, cache=cache).values()))
    draft.prompt = "Remember this scene."
    same = next(iter(load_pictures(tmp_path, draft, cache=cache).values()))
    assert first.cacheKey() == same.cacheKey()
    image = QImage(15, 10, QImage.Format.Format_RGB32)
    image.fill(QColor("#ac362a"))
    assert image.save(str(source))
    changed = next(iter(load_pictures(tmp_path, draft, cache=cache).values()))
    assert changed.size() == image.size()
    assert changed.pixelColor(0, 0).name() == "#ac362a"
    assert len(cache) == 1
    draft.options.clear()
    assert load_pictures(tmp_path, draft, cache=cache) == {}
    assert cache == {}


def test_pictures_are_page_scoped_and_pending_images_stay_outside_project(tmp_path: Path) -> None:
    root = tmp_path / "project"
    saved = "stimuli/task-assets/memory/a.png"
    pending = tmp_path / "other.png"
    _image(root / saved, "#125879")
    _image(pending, "#bbbbbb")
    step = _survey(
        TaskQuestionDraft("left", options=[TaskOptionDraft("same", "First", image_path=saved)]),
        TaskQuestionDraft("right", options=[
            TaskOptionDraft("same", "Second", source_path=pending),
        ]),
    )
    original = deepcopy(step)
    before = set(root.rglob("*"))
    images = load_pictures(root, step)
    assert len(images) == 2
    for question, color in zip(step.questions, ("#125879", "#bbbbbb"), strict=True):
        screen = build_screen(step, question.question_id, ScreenDesign())
        card = next(e for e in screen.elements if e.kind == "choice")
        assert card.text == question.options[0].label and card.image_key
        assert images[card.image_key].pixelColor(0, 0).name() == color
    study = TaskStepDraft("study", kind="study", options=step.questions[0].options)
    card = next(e for e in build_screen(study, "step", ScreenDesign()).elements
                if e.kind == "image")
    assert card.text == "" and card.alt == "First"
    assert step == original and set(root.rglob("*")) == before


@pytest.mark.parametrize("path", [
    "stimuli/task-assets/memory/../../../outside.png", "stimuli/other.png",
    "C:/private/image.png", "stimuli/task-assets/memory/missing.png",
    "stimuli/task-assets/memory/bad.png",
])
def test_unsafe_missing_or_unreadable_pictures_fail(tmp_path: Path, path: str) -> None:
    broken = tmp_path / "stimuli/task-assets/memory/bad.png"
    broken.parent.mkdir(parents=True)
    broken.write_bytes(b"invalid")
    _image(tmp_path / "stimuli/other.png", "#125879")
    step = TaskStepDraft("study", kind="study", options=[TaskOptionDraft("id", image_path=path)])
    with pytest.raises(ValueError, match="Task picture"):
        load_pictures(tmp_path, step)


def test_linked_picture_cannot_escape_its_task_folder(tmp_path: Path) -> None:
    root = tmp_path / "project"
    source = root / "other.png"
    _image(source, "#125879")
    relative = "stimuli/task-assets/memory/link.png"
    link = root / relative
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(source)
    except OSError:
        pytest.skip("This account cannot create file links.")
    step = TaskStepDraft("study", options=[TaskOptionDraft("pic", image_path=relative)])
    with pytest.raises(ValueError, match="task folder"):
        load_pictures(root, step)


@pytest.mark.parametrize("size", [QSize(800, 500), QSize(960, 600)])
def test_original_masking_pages_fit_and_retain_color_choices(
    qtbot: Any, tmp_path: Path, size: QSize,
) -> None:
    definition = create_masking_modifier(variant="color")
    for task in definition.task_modules:
        for original in task.steps:
            step = step_to_draft(original)
            before = deepcopy(step)
            screen = build_screen(step, "step", default_design(step))
            images = load_pictures(tmp_path, step)
            assert step == before
            view = ScreenView(screen, size=size, images=images)
            try:
                view.show()
                qtbot.waitUntil(view.isExposed)
                if step.step_id != "masking-identification":
                    assert not images
                    continue
                frame = view.grabWindow()
                choices = [e for e in screen.elements if e.kind == "choice"]
                assert len(choices) == len(images) == 4
                assert choices[0].box.x < choices[1].box.x
                assert choices[0].box.y < choices[2].box.y
                for choice, (key, rgb) in zip(choices, MASKING_COLORS.items(), strict=True):
                    assert choice.id == f"option-{key}" and choice.text == "" and choice.image_key
                    image = images[choice.image_key]
                    assert image.pixelColor(0, 0).alpha() == 0
                    expected = QColor.fromRgbF(*((value + 1) / 2 for value in rgb))
                    box = choice.box
                    x = round((box.x + box.width / 2) * frame.width() / screen.width)
                    y = round((box.y + box.height / 2) * frame.height() / screen.height)
                    assert frame.pixelColor(x, y).name() == expected.name()
            finally:
                view.close()
                view.deleteLater()


def test_exact_study_handles_colored_shapes_and_aligned_labels(tmp_path: Path) -> None:
    step = TaskStepDraft("study", kind="study", title="", layout_mode="exact", options=[
        TaskOptionDraft("blue", shape="circle", circle_edges=4, color_rgb=(-1, -1, 1),
                        line_color_rgb=(1, 1, 1), line_width_px=4,
                        x_degrees=-5, y_degrees=1, width_degrees=4, height_degrees=4),
        TaskOptionDraft("label", "Blue", x_degrees=5, y_degrees=1,
                        width_degrees=5, height_degrees=1, text_alignment="left"),
    ])
    screen = build_screen(step, "step", default_design(step))
    shape, label, _ = screen.elements
    assert shape.kind == "image" and shape.image_key and shape.box.x < label.box.x
    assert label.kind == "instructions" and label.text == "Blue" and label.style.align == "left"
    image = load_pictures(tmp_path, step)[shape.image_key]
    assert image.pixelColor(image.width() // 2, image.height() // 2).name() == "#0000ff"
    # A four-edge regular polygon has a top vertex and transparent corners.
    assert image.pixelColor(72, 72).alpha() == 0
    assert image.pixelColor(image.width() // 2, 3).red() > 200
