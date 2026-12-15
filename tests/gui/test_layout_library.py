"""Native layout preview, application, inheritance and library independence."""

import pytest
from PySide6.QtCore import QPoint, QSize, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QDialog
from tests.unit.test_masking import masking_project

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.participant_design import ElementLayout, ParticipantStyle, ScreenDesign
from fpvs_studio.core.participant_screen import Style
from fpvs_studio.core.screen_templates import list_screen_templates, save_screen_template
from fpvs_studio.engines.base import ResolvedTaskStep
from fpvs_studio.gui.condition_task_drafts import TaskQuestionDraft, TaskStepDraft
from fpvs_studio.gui.condition_task_preview import TaskParticipantPreview
from fpvs_studio.gui.designer_templates import capture_template
from fpvs_studio.gui.layout_library_dialog import LayoutLibraryDialog
from fpvs_studio.gui.participant_appearance import participant_engine_factory
from fpvs_studio.gui.participant_pages import build_task_page
from fpvs_studio.gui.participant_screen import ScreenView
from fpvs_studio.gui.participant_transition import TransitionView
from fpvs_studio.gui.screen_designer import ScreenDesignerDialog
from fpvs_studio.gui.workspace_dialog import WorkspaceDialog
from fpvs_studio.runtime.task_runner import _resolved_step


def _page(prompt="Which picture did you see first?", kind="short_text"):
    return TaskStepDraft(
        "quiz", kind="questionnaire", title="Picture recall",
        questions=[TaskQuestionDraft("recall", kind=kind, prompt=prompt)],
    )


def _library(qtbot, tmp_path, step, design, defaults=None):
    host = QDialog()
    qtbot.addWidget(host)
    dialog = LayoutLibraryDialog(
        tmp_path, step, "recall", design, defaults, {}, QSize(960, 600), host,
    )
    dialog._test_host = host
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.isEnabled() and dialog.windowHandle().isExposed())
    return dialog


@pytest.mark.parametrize("size", [(860, 500), (1000, 575)])
def test_library_save_search_copy_cancel_and_reload(qtbot, tmp_path, size):
    style = ParticipantStyle(style=Style(family="Open Sans", radius=17))
    current = ScreenDesign(background="#234567")
    step = _page()
    dialog = _library(qtbot, tmp_path, step, current, style)
    dialog.resize(*size)
    qtbot.waitUntil(lambda: dialog.size() == QSize(*size))
    for widget in (dialog.save, dialog.name, dialog.board, dialog.apply, dialog.style_only):
        assert widget.isVisible()
        assert dialog.rect().contains(widget.rect().translated(widget.mapTo(dialog, QPoint())))
    assert dialog.entries.count() == 1
    assert not dialog.apply.isEnabled()
    assert not dialog.save.isEnabled()
    dialog.name.setText("Lab blue")
    dialog.save.click()
    dialog.reject()
    assert dialog.isVisible()
    qtbot.waitUntil(dialog.isEnabled)
    assert dialog.entries.count() == 2, dialog.message.text()
    assert dialog.entries.currentItem().text() == "Lab blue"
    assert dialog.save.text() == "Save copy"
    dialog.name.setText("lab BLUE")
    dialog.save.click()
    qtbot.waitUntil(dialog.isEnabled)
    assert "already in use" in dialog.message.text()
    assert dialog.entries.count() == 2
    dialog.name.setText("Alternate")
    dialog.save.click()
    qtbot.waitUntil(dialog.isEnabled)
    assert dialog.entries.count() == 3 and not dialog.message.isVisible()
    dialog.search.setText("BLUE")
    assert dialog.entries.item(1).isHidden() and not dialog.entries.item(2).isHidden()
    assert dialog.entries.currentRow() == 0
    dialog.cancel.click()
    assert dialog.result_design is None
    entries = list_screen_templates(tmp_path).templates
    assert entries[0].template_id != entries[1].template_id
    assert entries[0].design == entries[1].design
    assert entries[0].design.style == style.style
    assert step == _page()
    path = next(tmp_path.rglob("template.json"))
    assert "Picture recall" not in path.read_text()
    path.write_text('{"schema_version":"1000"}')
    reopened = _library(qtbot, tmp_path, step, current)
    assert reopened.warning.isVisible()
    assert reopened.entries.count() == 2
    reopened.reject()


def test_incompatible_layout_can_transfer_only_style(qtbot, tmp_path):
    template = capture_template(
        _page(), "recall", ScreenDesign(background="#0A283B", style=Style(radius=0)), "Blue",
    )
    save_screen_template(tmp_path, template)
    step = _page("How confident are you?", kind="rating")
    original = ScreenDesign(elements={"question": ElementLayout(style=Style(bold=True))})
    dialog = _library(qtbot, tmp_path, step, original)
    dialog.entries.setCurrentRow(1)
    assert not dialog.apply.isEnabled() and "controls" in dialog.message.text()
    dialog.style_only.click()
    assert dialog.apply.isEnabled() and dialog.board.isVisible()
    assert dialog.board.view.rootObject().childItems()[0].property("color") == QColor("#0A283B")
    dialog.apply.click()
    assert dialog.result() == QDialog.DialogCode.Accepted, dialog.message.text()
    assert dialog.result_design.elements == original.elements
    assert dialog.result_design.style.radius == 0
    assert not step.screen_designs


def test_real_editor_apply_is_one_undo_and_source_stays_detached(qtbot, tmp_path, monkeypatch):
    source = _page()
    target = _page("What did the picture show?")
    owner = WorkspaceDialog()
    owner.layout_root = tmp_path
    qtbot.addWidget(owner)
    template = capture_template(source, "recall", ScreenDesign(background="#281640"), "Violet")
    save_screen_template(tmp_path, template)
    editor = ScreenDesignerDialog(tmp_path, target, parent=owner)
    qtbot.addWidget(editor)
    editor.show()
    execute = LayoutLibraryDialog.exec

    def drive(dialog):
        def apply_when_ready():
            if not dialog.isEnabled():
                QTimer.singleShot(5, apply_when_ready)
                return
            dialog.entries.setCurrentRow(1)
            dialog.apply.click()
            if dialog.isVisible():
                dialog.reject()

        QTimer.singleShot(0, apply_when_ready)
        return execute(dialog)

    monkeypatch.setattr(LayoutLibraryDialog, "exec", drive)
    editor.layouts.click()
    assert editor.edits.design.background == "#281640"
    assert editor.edits.state.step.questions == target.questions
    assert len(editor.edits.undo) == 1
    editor.undo.click()
    assert not editor.edits.state.step.screen_designs
    editor.redo.click()
    editor.apply.click()
    assert editor.result() == QDialog.DialogCode.Accepted, editor.message.text()
    assert not target.screen_designs
    assert editor.result_step.screen_designs["recall"].background == "#281640"


def test_missing_page_fonts_have_an_explicit_undoable_recovery(qtbot, tmp_path):
    step = _page()
    design = ScreenDesign(
        style=Style(family="Missing QA Font", radius=15),
        elements={"question": ElementLayout(style=Style(family="Other QA Font", bold=True))},
    )
    step.screen_designs["recall"] = design
    dialog = ScreenDesignerDialog(tmp_path, step)
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.portable.isVisible() and not dialog.apply.isEnabled()
    dialog.portable.click()
    assert not dialog.portable.isVisible() and dialog.apply.isEnabled()
    assert dialog.edits.design.style == Style(family="Open Sans", radius=15)
    assert dialog.edits.design.elements["question"].style == Style(family="Open Sans", bold=True)
    dialog.undo.click()
    assert dialog.edits.design == design
    assert step.screen_designs["recall"] == design


def test_missing_project_font_reports_error_instead_of_stale_preview(qtbot, tmp_path):
    view = TaskParticipantPreview(tmp_path)
    qtbot.addWidget(view)
    view.project_style = ParticipantStyle(style=Style(family="Nonexistent FPVS QA Font"))
    view.show()
    view.set_step(_page(), page="recall")
    qtbot.waitUntil(lambda: bool(view._error))
    assert "unavailable" in view._error
    assert not view.board.isVisible()
    assert view.grab().toImage().pixelColor(2, 2) == view.palette().window().color()


def test_runtime_defaults_are_frozen_and_page_overrides_win(qtbot, tmp_path):
    project = masking_project()
    project.participant_style = ParticipantStyle(
        background="#192B37", style=Style(family="Open Sans", accent="#208877", radius=12),
    )
    factory = participant_engine_factory(project, project_root=tmp_path)
    project.participant_style = None
    presenter = factory()._presenter
    assert "Open Sans" in presenter._families
    step = ResolvedTaskStep(
        "task", "before", "questionnaire", response_kind="short_text",
        question_id="explain", prompt="Explain your choice",
    )
    inherited = build_task_page(step, tmp_path, None, QSize(960, 600), defaults=presenter._defaults)
    assert inherited.screen.background == "#192B37"
    assert inherited.screen.style.radius == 12
    design = ScreenDesign(background="#204875", style=Style(radius=0))
    page = build_task_page(step, tmp_path, design, QSize(960, 600), defaults=presenter._defaults)
    assert page.screen.style == Style(family="Open Sans", accent="#208877", radius=0)
    assert page.screen.background == design.background
    assert participant_engine_factory(None)()._presenter._defaults is None


def test_light_project_never_recolors_the_masking_scene(qtbot, tmp_path):
    plan = compile_session_plan(
        masking_project(), project_root=tmp_path, refresh_hz=60, random_seed=311,
    )
    style = ParticipantStyle(background="#FFFFFF", style=Style(accent="#0A465A"))
    seen = set()
    for block in plan.blocks:
        entry = block.entries[0]
        for task in entry.pre_tasks + entry.post_tasks:
            for source in task.steps:
                if source.step_id not in ("masking-instructions", "masking-break"):
                    continue
                step = _resolved_step(
                    task, source, run_spec=entry.run_spec, viewport_size_px=(960, 600),
                )
                page = build_task_page(step, tmp_path, None, QSize(960, 600), defaults=style)
                assert page.screen.background.lower() == "#808080"
                assert page.screen.style.accent == "#0A465A"
                view = ScreenView(page.screen, images=page.images)
                view.deleteLater()
                seen.add(source.step_id)
    assert "masking-instructions" in seen


def test_light_transition_background_does_not_hide_advance_hint(qtbot):
    view = TransitionView(
        QSize(800, 500), heading="Get ready", body="Watch the center of the screen.",
        countdown_seconds=None, continue_key="space", continue_prompt=None,
        defaults=ParticipantStyle(
            background="#ffffff", style=Style(family="Arial", accent="#ffffff"),
        ),
    )
    try:
        view.show()
        qtbot.waitUntil(view.isExposed)
        root = view.rootObject()
        assert root.property("family") == "Arial"
        assert root.property("color").name() == "#ffffff"
        assert root.property("accent").name() == "#101820"
        assert root.property("prompt")
    finally:
        view.close()
        view.deleteLater()
