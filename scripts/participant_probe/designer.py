"""Open Studio's screen designer with a disposable participant task."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QApplication

from fpvs_studio.core.masking_presets import create_masking_modifier
from fpvs_studio.gui.condition_task_drafts import (
    TaskOptionDraft,
    TaskQuestionDraft,
    TaskStepDraft,
    step_to_draft,
)
from fpvs_studio.gui.screen_designer import ScreenDesignerDialog


def _questionnaire() -> TaskStepDraft:
    return TaskStepDraft(
        step_id="picture-memory",
        kind="questionnaire",
        title="Picture memory",
        font_family="Open Sans",
        continue_key=None,
        submission_mode="explicit",
        submit_label="Continue",
        questions=[
            TaskQuestionDraft(
                question_id="details",
                kind="multiple_choice",
                prompt="Which details helped you recognize the pictures? Choose up to two.",
                maximum_selections=2,
                options=[
                    TaskOptionDraft(option_id=label.lower(), label=label)
                    for label in ("Color", "Shape", "Texture", "Position")
                ],
            ),
            TaskQuestionDraft(
                question_id="object",
                kind="short_text",
                prompt="Name one object you remember seeing.",
            ),
            TaskQuestionDraft(
                question_id="strategy",
                kind="long_text",
                prompt="How did you try to remember the pictures?",
            ),
        ],
    )


def _masking() -> TaskStepDraft:
    preset = create_masking_modifier(variant="color")
    identification = next(
        step for module in preset.task_modules for step in module.steps
        if step.step_id == "masking-identification"
    )
    return step_to_draft(identification)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--masking", action="store_true", help="Open color identification.")
    args = parser.parse_args()
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("FPVS Studio designer demo")
    with TemporaryDirectory(prefix="studio-designer-") as folder:
        step = _masking() if args.masking else _questionnaire()
        dialog = ScreenDesignerDialog(Path(folder), step)
        dialog.setWindowTitle("Screen designer demo — Changes are discarded on close")
        dialog.exec()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
