"""Authoring-only page designs, task draft isolation and execution parity."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.participant_design import ElementLayout, ScreenDesign
from fpvs_studio.core.participant_screen import Box, Element, Screen, Style
from fpvs_studio.core.post_questions import (
    apply_post_questionnaire,
    make_post_questionnaire,
    make_yes_no_question,
)
from fpvs_studio.core.serialization import load_project_file, model_to_json, save_project_file
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.core.task_models import (
    TaskBinding,
    TaskModule,
    TaskStep,
    TaskStepKind,
    TaskStepSpec,
)
from fpvs_studio.gui.condition_task_drafts import module_from_draft, module_to_draft


def _design() -> ScreenDesign:
    return ScreenDesign(
        background="#102030", style=Style(family="Open Sans", bold=True), columns=2,
        elements={
            "question": ElementLayout(style=Style(size=32, bold=False)),
            "option-yes": ElementLayout(box=Box(x=20, y=20, width=120, height=80), layer=256),
            "backdrop": ElementLayout(
                box=Box(x=10, y=10, width=220, height=100), style=Style(fill="#123456"), layer=-256,
            ),
        },
        panels=("backdrop",),
    )


def _survey() -> TaskModule:
    question = make_yes_no_question("Did you see this picture?", question_id="seen")
    question.randomize_options = True
    return make_post_questionnaire(
        [question, make_yes_no_question("Are you sure?", question_id="sure")],
        task_id="survey",
    )


def test_staged_design_is_detached_in_both_directions() -> None:
    module = _survey()
    original = module.steps[0]
    original.screen_designs = {"seen": _design(), "sure": ScreenDesign()}
    binding = TaskBinding(task_id=module.task_id)
    draft = module_to_draft(module, binding)
    designs = draft.steps[0].screen_designs
    assert designs == original.screen_designs
    designs["seen"].elements["question"] = ElementLayout(style=Style(size=40))
    del designs["sure"]
    assert original.screen_designs == {"seen": _design(), "sure": ScreenDesign()}

    applied = module_from_draft(draft)
    assert applied.steps[0].screen_designs == designs
    designs["seen"].elements.clear()
    designs.clear()
    assert applied.steps[0].screen_designs["seen"].elements["question"].style.size == 40
    applied.steps[0].screen_designs.clear()
    original.screen_designs.clear()
    assert applied == module


def test_design_persists_without_changing_task_content_or_compiled_bytes(
    multi_condition_project: ProjectFile, multi_condition_project_root: Path,
) -> None:
    def compile_plan(project: ProjectFile) -> SessionPlan:
        return compile_session_plan(
            project, project_root=multi_condition_project_root, refresh_hz=60,
            random_seed=311, session_id="participant-design",
        )

    first = multi_condition_project.conditions[0]
    introduction = TaskModule(task_id="intro", name="Instructions", steps=[
        TaskStep(
            step_id="ready", kind=TaskStepKind.INSTRUCTION, text="Ready?", continue_key="space",
        ),
    ])
    first.pre_task_bindings = [TaskBinding(task_id="intro")]
    multi_condition_project.task_modules = [introduction]
    project = apply_post_questionnaire(multi_condition_project, _survey(), [first.condition_id])
    original = model_to_json(project)
    baseline = model_to_json(compile_plan(project))
    assert "screen_designs" not in original
    assert "screen_designs" not in project.task_modules[0].steps[0].model_dump()
    path = multi_condition_project_root / "project.json"
    save_project_file(project, path)
    edited = load_project_file(path)
    assert model_to_json(edited) == original

    edited.task_modules[0].steps[0].screen_designs["step"] = ScreenDesign(style=Style(size=25))
    edited.task_modules[1].steps[0].screen_designs["seen"] = _design()
    save_project_file(edited, path)
    restored = load_project_file(path)
    assert restored == edited
    assert restored.schema_version == project.schema_version
    assert restored.conditions == project.conditions
    assert restored.task_modules[1].steps[0].screen_designs["seen"] == _design()
    plan = compile_plan(restored)
    assert model_to_json(plan) == baseline
    assert "screen_designs" not in baseline
    assert "ScreenDesign" not in SessionPlan.model_json_schema().get("$defs", {})
    entry = next(item for item in plan.ordered_entries() if item.condition_id == first.condition_id)
    assert entry.post_tasks[0].post_question_context is not None
    assert entry.post_tasks[0].steps[0].realized_question_option_orders["seen"]

    for module in restored.task_modules:
        module.steps[0].screen_designs.clear()
    assert model_to_json(restored) == original


def test_compiled_steps_reject_injected_designs_and_omit_the_field() -> None:
    payload = {**_survey().steps[0].model_dump(), "random_seed": 311}
    spec = TaskStepSpec.model_validate(payload)
    assert isinstance(spec, TaskStep)
    assert spec.screen_designs == {}
    assert "screen_designs" not in spec.model_dump()
    assert "screen_designs" not in TaskStepSpec.model_json_schema()["properties"]
    with pytest.raises(ValidationError, match="screen_designs"):
        TaskStepSpec.model_validate({**payload, "screen_designs": {"seen": _design()}})


@pytest.mark.parametrize("page", ["", "../other", "not a slug", "Title", "q--2"])
def test_invalid_page_identifiers_are_rejected(page: str) -> None:
    payload = _survey().steps[0].model_dump()
    with pytest.raises(ValidationError, match="design page"):
        TaskStep.model_validate({**payload, "screen_designs": {page: {}}})


@pytest.mark.parametrize("changes", [
    {"version": 2}, {"version": True}, {"version": 1.0}, {"width": 0}, {"height": "600"},
    {"columns": 0}, {"columns": 257}, {"columns": True}, {"background": "red"},
    {"random_seed": 2}, {"correct": True}, {"presentation_unit": "degrees"},
    {"elements": {"bad/id": {}}}, {"elements": {"item": {"text": "Replace the prompt"}}},
    {"elements": {"item": {"layer": 257}}}, {"elements": {"item": {"layer": -257}}},
    {"elements": {"item": {"layer": False}}}, {"elements": {str(i): {} for i in range(257)}},
    {"panels": ["missing"]}, {"panels": ["panel"], "elements": {"panel": {}}},
    {"panels": ["panel", "panel"]}, {"panels": {"unordered"}},
])
def test_design_rejects_invalid_or_scientific_overrides(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ScreenDesign.model_validate(changes)


@pytest.mark.parametrize("fields", [
    {"text": "Label"}, {"image_key": "picture"}, {"alt": "Picture"}, {"required": True},
    {"multiline": True}, {"enabled": False}, {"layer": -257}, {"layer": 257},
])
def test_decorations_cannot_carry_content_or_interaction(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Element.model_validate({
            "id": "panel", "kind": "panel", "box": Box(x=0, y=0, width=100, height=20), **fields,
        })


def test_only_panels_may_overlap_and_all_elements_must_fit() -> None:
    box = Box(x=100, y=100, width=300, height=80)
    panel = Element(id="panel", kind="panel", box=box, layer=-256)
    submit = Element(id="submit", kind="submit", box=box, text="Continue", layer=256)
    extra = Element(id="stripe", kind="panel", box=box, layer=0)
    screen = Screen(elements=(panel, submit, extra))
    assert screen.elements == (panel, submit, extra)
    with pytest.raises(ValidationError, match="overlap"):
        Screen(elements=(panel, submit, Element(id="label", kind="heading", box=box, text="Hi")))
    with pytest.raises(ValidationError, match="outside"):
        Screen(width=300, elements=(panel, submit))

    layouts = {"panel": ElementLayout(box=box), "submit": ElementLayout(box=box)}
    ScreenDesign(elements=layouts, panels=("panel",))
    with pytest.raises(ValidationError, match="overlap"):
        ScreenDesign(elements=layouts)
    with pytest.raises(ValidationError, match="outside"):
        ScreenDesign(width=300, elements=layouts, panels=("panel",))
