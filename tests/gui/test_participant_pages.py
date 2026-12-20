"""Live tasks share the designer layout without changing answer identities."""

from dataclasses import replace

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage
from tests.gui.test_participant_screen import _shown
from tests.unit.test_masking import masking_project

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.participant_design import ElementLayout, ScreenDesign
from fpvs_studio.core.participant_screen import Box, Style
from fpvs_studio.core.task_models import TaskDisplayItem
from fpvs_studio.engines.base import ResolvedTaskItem, ResolvedTaskStep
from fpvs_studio.gui.condition_task_drafts import (
    TaskOptionDraft,
    TaskQuestionDraft,
    TaskStepDraft,
    step_to_draft,
)
from fpvs_studio.gui.designer_layout import build_screen
from fpvs_studio.gui.participant_appearance import collect_appearances
from fpvs_studio.gui.participant_input import TaskView
from fpvs_studio.gui.participant_pages import build_task_page
from fpvs_studio.gui.participant_screen import ScreenFitError, ScreenView
from fpvs_studio.runtime.task_runner import _resolved_step


@pytest.mark.parametrize("size", [QSize(800, 500), QSize(960, 600)])
def test_compiled_masking_retains_choice_colors_and_answers(qtbot, tmp_path, size):
    plan = compile_session_plan(
        masking_project(), project_root=tmp_path, refresh_hz=60, random_seed=311,
    )
    for block in plan.blocks:
        entry = block.entries[0]
        for task in entry.pre_tasks + entry.post_tasks:
            for source in task.steps:
                step = _resolved_step(
                    task, source, run_spec=entry.run_spec,
                    viewport_size_px=(size.width(), size.height()),
                )
                if step.duration_frames:
                    continue
                page = build_task_page(step, tmp_path, None, size)
                assert tuple(page.item_ids.values()) == tuple(i.item_id for i in step.items)
                with _shown(qtbot, page.screen, size=size, images=page.images) as view:
                    assert view.size() == size
                    if step.step_id != "masking-identification":
                        continue
                    frame = view.grabWindow()
                    choices = [e for e in page.screen.elements if e.kind == "choice"]
                    assert len(choices) == 4
                    for cell, item in zip(choices, step.items, strict=True):
                        assert page.item_ids[cell.id] == item.item_id
                        if item.shape == "circle":
                            box = cell.box
                            sx = frame.width() / page.screen.width
                            sy = frame.height() / page.screen.height
                            x = round((box.x + box.width / 2) * sx)
                            y = round((box.y + box.height / 2) * sy)
                            expected = QColor.fromRgbF(*((v + 1) / 2 for v in item.color))
                            assert frame.pixelColor(x, y).name() == expected.name()
                        else:
                            assert cell.text == item.text


def test_partial_masking_edit_preserves_neighbors_and_source_geometry(tmp_path):
    project = masking_project()
    task = next(m for m in project.task_modules if m.task_id == "color-1-after")
    source = next(s for s in task.steps if s.step_id == "masking-identification")
    slot = (task.task_id, source.step_id, "step")
    source.screen_designs["step"] = ScreenDesign(style=Style(bold=True))
    assert not collect_appearances(project)[slot].design.elements

    design = ScreenDesign(elements={
        "option-green": ElementLayout(box=Box(x=540, y=398, width=94, height=84)),
    })
    source.screen_designs["step"] = design
    preview = build_screen(step_to_draft(source), "step", design)
    snapshot = collect_appearances(project)[slot]
    assert list(design.elements) == ["option-green"]
    plan = compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=311)
    entry, compiled = next(
        (e, t) for e in plan.ordered_entries() for t in e.post_tasks if t.task_id == task.task_id
    )
    step = _resolved_step(
        compiled, next(s for s in compiled.steps if s.step_id == source.step_id),
        run_spec=entry.run_spec, viewport_size_px=(1920, 1080),
    )
    page = build_task_page(
        replace(step, authored_item_ids=snapshot.item_ids), tmp_path,
        snapshot.design, QSize(1920, 1080),
    )
    assert {e.box for e in page.screen.elements} == {e.box for e in preview.elements}


def test_key_hint_reuses_preview_button_when_prompt_occupies_footer(qtbot, tmp_path):
    design = ScreenDesign(elements={
        "prompt": ElementLayout(box=Box(x=72, y=492, width=530, height=64)),
    })
    step = ResolvedTaskStep(
        "task", "instructions", "instruction", body="Remember the pictures.",
        response_kind="continue",
    )
    size = QSize(960, 600)
    page = build_task_page(step, tmp_path, design, size)
    view = TaskView(step, page, size)
    try:
        cells = {c.objectName(): c for c in view.rootObject().childItems()}
        assert "submit" not in cells and cells["footer"].x() >= 602
        assert cells["footer"].property("spec") is not None
    finally:
        view.close()
        view.deleteLater()


def test_default_numeric_feedback_contrasts_with_masking_background(qtbot, tmp_path):
    step = ResolvedTaskStep(
        "task", "post", "questionnaire", question_id="number", response_kind="numeric",
        prompt="How many did you see?", background_rgb=(0.0, 0.0, 0.0),
    )
    size = QSize(960, 600)
    page = build_task_page(step, tmp_path, None, size)
    assert page.screen.background == "#808080"
    with _shown(qtbot, page.screen, size=size) as view:
        assert view.isVisible()
    # A deliberate low-contrast override must still fail clearly.
    design = ScreenDesign(background="#808080", elements={
        "feedback": ElementLayout(style=Style(color="#888888")),
    })
    with pytest.raises(ScreenFitError, match="feedback.*contrast"):
        TaskView(step, build_task_page(step, tmp_path, design, size), size)


def test_exact_positions_convert_physical_pixels_to_logical_qt_units(tmp_path):
    size = QSize(960, 600)
    item = ResolvedTaskItem(
        "target", shape="circle", size_px=(180, 150), position_px=(150, 75),
        color=(0.1, 0.2, 0.3),
    )
    step = ResolvedTaskStep(
        "memory", "before", "study", items=(item,), response_kind="continue",
        layout_mode="exact",
    )
    page = build_task_page(step, tmp_path, None, size, dpi_scale=1.5)
    circle = next(e for e in page.screen.elements if e.kind == "image")
    assert circle.box == Box(x=520, y=200, width=120, height=100)
    assert any(e.text == "Press Space to continue." for e in page.screen.elements)


def test_shuffled_boxes_follow_slots_and_styles_follow_answers(tmp_path):
    step = ResolvedTaskStep(
        "words", "recall", "choice_grid", items=(
            ResolvedTaskItem("b", text="Île", selectable=True),
            ResolvedTaskItem("a", text="Lake", selectable=False),
        ), response_kind="single_choice", authored_item_ids=("a", "b"),
    )
    left = Box(x=80, y=200, width=320, height=100)
    right = Box(x=560, y=200, width=320, height=100)
    design = ScreenDesign(background="#193149", elements={
        "option-a": ElementLayout(box=left, style=Style(bold=True)),
        "option-b": ElementLayout(box=right),
    })
    page = build_task_page(step, tmp_path, design, QSize(960, 600))
    assert page.screen.background == design.background
    first, second = [e for e in page.screen.elements if e.kind == "choice"]
    assert first.box == left and first.text == "Île" and first.enabled
    assert second.box == right and second.text == "Lake" and second.style.bold
    assert not second.enabled
    assert page.item_ids == {"option-b": "b", "option-a": "a"}
    assert design.elements["option-a"].box == left


def test_caption_and_answer_remain_paired_and_exhausted_repeat_can_skip(tmp_path):
    image_path = "stimuli/task-assets/recall/target.png"
    absolute = tmp_path / image_path
    absolute.parent.mkdir(parents=True)
    image = QImage(20, 20, QImage.Format.Format_RGB32)
    image.fill(QColor("#129644"))
    assert image.save(str(absolute))
    step = ResolvedTaskStep(
        "recall", "report", "questionnaire", response_kind="single_choice",
        question_id="forest", prompt="Which picture did you see?", items=(
            ResolvedTaskItem("first", image_path=image_path, selectable=True),
            ResolvedTaskItem("__fpvs-label-first", text="Tree"),
            ResolvedTaskItem("second", text="Neither"),
        ), minimum_selections=0, required=False,
    )
    page = build_task_page(step, tmp_path, None, QSize(960, 600))
    assert page.item_ids == {"option-first": "first", "option-second": "second"}
    picture, other = [e for e in page.screen.elements if e.kind == "choice"]
    assert picture.text == "Tree" and not other.enabled
    assert page.images[picture.image_key].pixelColor(10, 10).name() == "#129644"
    repeated = replace(step, items=(replace(step.items[0], selectable=False), *step.items[1:]))
    empty = build_task_page(repeated, tmp_path, None, QSize(960, 600))
    assert not any(e.kind == "choice" for e in empty.screen.elements)
    assert empty.screen.min_choices == 0
    with pytest.raises(ValueError, match="task folder"):
        build_task_page(replace(step, task_id="unrelated"), tmp_path, None, QSize(960, 600))


def test_rating_uses_supplied_ticks_labels_and_forbidden_repeats(tmp_path):
    step = ResolvedTaskStep(
        "survey", "before", "questionnaire", response_kind="rating", question_id="scale",
        prompt="How confident?", items=(
            ResolvedTaskItem("rating-1", text="-0.5", selectable=True),
            ResolvedTaskItem("rating-2", text="0", selectable=False),
            ResolvedTaskItem("rating-3", text="0.5", selectable=True),
            ResolvedTaskItem("__fpvs-label-scale-minimum", text="Not confident"),
            ResolvedTaskItem("__fpvs-label-scale-maximum", text="Certain"),
        ),
    )
    page = build_task_page(step, tmp_path, None, QSize(960, 600))
    assert tuple(page.item_ids) == ("rating-1", "rating-2", "rating-3")
    items = {e.id: e for e in page.screen.elements}
    assert items["minimum"].text == "Not confident"
    assert items["maximum"].text == "Certain"
    assert items["rating-1"].text == "-0.5" and not items["rating-2"].enabled


def test_switching_from_choices_to_rating_previews_the_authored_scale():
    # The draft retains old controls until Apply in case the author switches back.
    question = TaskQuestionDraft(
        "certainty", kind="rating", prompt="How confident?",
        minimum_value=0, maximum_value=2, step_value=1,
        options=[TaskOptionDraft("yes", "Yes"), TaskOptionDraft("no", "No")],
    )
    survey = TaskStepDraft("survey", kind="questionnaire", questions=[question])
    screen = build_screen(survey, "certainty", ScreenDesign())
    assert [e.text for e in screen.elements if e.kind == "rating"] == ["0", "1", "2"]


def test_optional_rating_can_submit_after_every_tick_was_used(tmp_path):
    step = ResolvedTaskStep(
        "survey", "before", "questionnaire", response_kind="rating", question_id="scale",
        prompt="How confident?", required=False, submission_mode="explicit",
        items=(ResolvedTaskItem("rating-1", text="0"), ResolvedTaskItem("rating-2", text="1")),
    )
    page = build_task_page(step, tmp_path, None, QSize(960, 600))
    assert not any(e.kind == "rating" for e in page.screen.elements)
    assert page.screen.min_choices == 0
    assert [e.text for e in page.screen.elements if e.id in page.item_ids] == ["0", "1"]


@pytest.mark.parametrize("size", [QSize(800, 500), QSize(960, 600)])
def test_full_rating_range_fits_with_title_prompt_and_anchors(qtbot, tmp_path, size):
    ticks = tuple(
        ResolvedTaskItem(f"rating-{i + 1}", text=f"{(i - 50) * 0.25:g}", selectable=i != 17)
        for i in range(100)
    )
    step = ResolvedTaskStep(
        "survey", "after", "questionnaire", response_kind="rating", question_id="scale",
        heading="After the task", body="Take your time.", submission_mode="explicit",
        prompt="How much did you enjoy this task?", items=(
            *ticks,
            ResolvedTaskItem("__fpvs-label-scale-minimum", text="Not at all"),
            ResolvedTaskItem("__fpvs-label-scale-maximum", text="Very much"),
        ),
    )
    page = build_task_page(step, tmp_path, None, size)
    assert tuple(page.item_ids.values()) == tuple(i.item_id for i in ticks)
    with _shown(qtbot, page.screen, size=size, images=page.images) as view:
        cells = [i for i in view.rootObject().childItems() if i.objectName().startswith("rating-")]
        assert len(cells) == 100
        assert all(c.isVisible() and min(c.width(), c.height()) >= 32 for c in cells)
        assert not cells[17].isEnabled()


@pytest.mark.parametrize("size", [QSize(800, 500), QSize(960, 600)])
def test_positioned_masking_copy_in_preview_and_compiled_page(qtbot, tmp_path, size):
    project = masking_project(("number",))
    # Imported masking studies have many separate labels in two columns.
    # The original height is a letter height, even on a multiline instruction.
    rows = [
        (0, .365, 1.28, .056, "Spot the target"),
        (0, .265, 1.28, .032, "Look for one of the four symbols in the sequence."),
        (0, .207, 1.28, .03125, "Some sequences will have no target at all."),
        (-.38, .095, .52, .036, "During the sequence"),
        (-.38, .018, .52, .03125, "Keep looking at the +."),
        (-.38, -.045, .52, .03125, "Look straight ahead."),
        (-.38, -.15, .52, .03125, "Rest while answering\nthe questions."),
        (.31, .095, .66, .036, "After the sequence"),
        (.31, -.005, .66, .03125, "1. Choose a rating.\nUse the first option if you saw nothing."),
        (.31, -.145, .66, .03125, "2. Choose the symbol.\nGuess if you are uncertain."),
        (.31, -.255, .66, .03125, "3. Estimate how often it appeared."),
        (0, -.39, 1.28, .032, "Press Space when ready"),
    ]
    for task in project.task_modules:
        for source in task.steps:
            if source.step_id == "masking-instructions":
                source.items = [
                    TaskDisplayItem(
                        item_id=f"line-{i}", modality="text", text=text, text_alignment="left",
                        unit="window_height_fraction", x=x, y=y, width=width, height=height,
                    )
                    for i, (x, y, width, height, text) in enumerate(rows)
                ]
    before = project.model_dump_json()
    plan = compile_session_plan(
        project, project_root=tmp_path, refresh_hz=60, random_seed=121, session_id="migration",
    )
    entry = next(iter(plan.ordered_entries()))
    module = entry.pre_tasks[0]
    source = module.steps[0]
    draft = step_to_draft(source)
    preview = build_screen(draft, "step", ScreenDesign())
    step = _resolved_step(
        module, source, run_spec=entry.run_spec, viewport_size_px=(size.width(), size.height()),
    )
    page = build_task_page(step, tmp_path, None, size)
    for screen in (preview, page.screen):
        assert [e.text for e in screen.elements[:-1]] == [row[-1] for row in rows]
        assert all(e.style.align == "left" for e in screen.elements[:-1])
        with _shown(qtbot, screen, size=size) as view:
            assert view.isExposed()
    assert project.model_dump_json() == before
    assert step.continue_key == "space" and step.duration_frames is None


@pytest.mark.parametrize("scale", [1, 1.25, 1.5, 2])
def test_exact_memory_study_and_recognition_preserve_slots_across_scales(qapp, tmp_path, scale):
    size = QSize(round(1920 / scale), round(1080 / scale))
    words = ("Microscope", "Headphones", "Pencil", "Violin", "Calculator", "Boat", "Brush", "Cup")
    items = tuple(
        ResolvedTaskItem(
            f"word-{i}", text=word, text_height_px=44, selectable=i < 4,
            position_px=((-10 + i % 4 * 6) * 44, -220 * (i // 4)),
        )
        for i, word in enumerate(words)
    )
    study = ResolvedTaskStep(
        "memory", "names", "study", layout_mode="exact", font_family="Open Sans",
        body="Please remember the following items.\n(Press Space to continue.)\n\n",
        prompt_position_px=(0, 264), response_kind="continue", show_footer=False, items=items[:4],
    )
    recognition = replace(
        study, kind="choice_grid", response_kind="single_choice", body="Which items did you see?",
        items=tuple(reversed(items)),
    )
    for step in (study, recognition):
        page = build_task_page(step, tmp_path, None, size, dpi_scale=scale)
        assert tuple(page.item_ids.values()) == tuple(item.item_id for item in step.items)
        assert page.screen.elements[0].text == step.body
        assert [e.text for e in page.screen.elements[1:-1]] == [item.text for item in step.items]
        view = TaskView(step, page, size)
        try:
            assert view.rootObject() is not None
        finally:
            view.close()
            view.deleteLater()

    # A manually sized, unusable area must still fail the real QML fit check.
    pinned = ScreenDesign(elements={
        "prompt": ElementLayout(box=Box(x=74, y=45, width=290, height=32)),
    })
    explicit = build_task_page(study, tmp_path, pinned, size, dpi_scale=scale)
    with pytest.raises(ScreenFitError, match="prompt"):
        TaskView(study, explicit, size)


def test_only_passive_masking_mark_previews_in_red_against_gray(qtbot):
    project = masking_project(("color",))
    for step_id in ("masking-start-fixation", "masking-break-fixation"):
        source = next(s for m in project.task_modules for s in m.steps if s.step_id == step_id)
        draft = step_to_draft(source)
        design = ScreenDesign(background="#808080")
        screen = build_screen(draft, "step", design)
        mark = screen.elements[0]
        assert mark.kind == "fixation" and mark.style.color == "#ff0000"
        assert mark.box.y + mark.box.height / 2 == screen.height / 2
        with _shown(qtbot, screen, mode="preview") as view:
            frame = view.grabWindow()
            assert frame.pixelColor(1, 1).name() == "#808080"
            cx, cy = frame.width() // 2, frame.height() // 2
            assert any(
                frame.pixelColor(x, y).red() > 180 and frame.pixelColor(x, y).green() < 90
                for x in range(cx - 10, cx + 11) for y in range(cy - 10, cy + 11)
            )
        with pytest.raises(ScreenFitError, match="contrast"):
            ScreenView(screen, mode="participant")
        draft.options[0].label = "Read this"
        with pytest.raises(ScreenFitError, match="contrast"):
            ScreenView(build_screen(draft, "step", design))
        assert source.items[0].text == "+" and source.duration_seconds == 2
