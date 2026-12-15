"""Disposable linked image study and two questions for testing real visit execution."""

from pathlib import Path

from fpvs_studio.core.condition_modifiers import (
    MemoryImage,
    assign_modifier,
    create_image_memory_modifier,
)
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.participant_design import ScreenDesign
from fpvs_studio.core.participant_screen import Style
from fpvs_studio.core.task_models import (
    TaskBinding,
    TaskModule,
    TaskQuestion,
    TaskQuestionKind,
    TaskStep,
    TaskStepKind,
    TaskSubmissionMode,
)

from .fixture import build_project, make_cards


def memory_project(root: Path, *, fullscreen: bool = False) -> ProjectFile:
    project = build_project(root, fullscreen=fullscreen)
    make_cards(root)
    targets, foils = [], []
    for index, image in enumerate(sorted((root / "cards").glob("*.png"))):
        for role in (("study", "recognition") if index < 4 else ("recognition",)):
            path = f"stimuli/task-assets/image-memory-{role}/{image.name}"
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(image.read_bytes())
            item = MemoryImage(image_id=image.stem, image_path=path)
            if role == "study":
                targets.append(item)
            elif index >= 4:
                foils.append(item)
    project = assign_modifier(
        project, create_image_memory_modifier(target_images=targets, foil_images=foils),
        ["shapes"],
    )
    task = TaskModule(
        task_id="review", name="Picture recall",
        steps=[TaskStep(
            step_id="questions", kind=TaskStepKind.QUESTIONNAIRE,
            submission_mode=TaskSubmissionMode.EXPLICIT,
            questions=[
                TaskQuestion(question_id="confidence", kind=TaskQuestionKind.RATING,
                             prompt="How confident are you?", min_value=1, max_value=5,
                             min_label="Unsure", max_label="Certain", step=1),
                TaskQuestion(question_id="word", kind=TaskQuestionKind.SHORT_TEXT,
                             prompt="Name one picture you remember."),
            ],
            screen_designs={
                "confidence": ScreenDesign(
                    background="#202440", style=Style(accent="#bdb5ff"),
                ),
            },
        )],
    )
    project.task_modules.append(task)
    project.conditions[0].post_task_bindings.append(TaskBinding(task_id=task.task_id))
    return ProjectFile.model_validate(project.model_dump())
