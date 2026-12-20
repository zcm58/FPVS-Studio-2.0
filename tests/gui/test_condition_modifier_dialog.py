"""Visible, registered coverage of staged complete modifier authoring."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QMessageBox
from tests.gui.helpers import assert_visible_children_within_parent

from fpvs_studio.core.backward_counting import (
    create_backward_counting_baseline_task,
    create_backward_counting_report_task,
    create_backward_counting_start_task,
)
from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.condition_modifiers import (
    assign_modifier,
    create_backward_counting_modifier,
    create_image_memory_modifier,
    modifier_condition_ids,
)
from fpvs_studio.core.enums import ExperimentCategory, ProjectSchemaVersion
from fpvs_studio.core.modifier_presets import list_modifier_presets
from fpvs_studio.core.participant_design import ParticipantStyle
from fpvs_studio.core.participant_screen import Style
from fpvs_studio.core.post_questions import (
    apply_post_questionnaire,
    make_post_questionnaire,
    make_yes_no_question,
)
from fpvs_studio.core.task_models import (
    TaskBinding,
    TaskDisplayItem,
    TaskFontFamily,
    TaskModule,
    TaskOccurrence,
    TaskStep,
    TaskStepKind,
)
from fpvs_studio.gui.components import SectionCard
from fpvs_studio.gui.condition_modifier_dialog import (
    ConditionModifierDialog,
    _read_preview_thumbnails,
)
from fpvs_studio.gui.condition_task_dialog import ConditionTaskDialog
from fpvs_studio.gui.condition_task_drafts import TaskModuleDraft, TaskOptionDraft, TaskStepDraft
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.modifier_library_dialog import (
    ModifierLibraryDialog,
    ModifierScopeDialog,
    SaveModifierPresetDialog,
)
from fpvs_studio.gui.participant_sequence import PAGE, STREAM, SequencePage
from fpvs_studio.gui.post_questions_dialog import PostQuestionsDialog
from fpvs_studio.gui.project_style_dialog import ProjectStyleDialog
from fpvs_studio.gui.screen_designer import ScreenDesignerDialog


def _document(tmp_path: Path) -> tuple[ProjectDocument, str, str]:
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Modifier authoring")
    first = document.create_condition(name="Familiar objects — cognitive load")
    second = document.create_condition(name="Novel objects — cognitive load")
    return document, first, second


def _screens(dialog: ConditionModifierDialog) -> list[SequencePage]:
    return [
        page for row in range(dialog.modifier_list.count())
        if (page := dialog.modifier_list.item(row).data(PAGE)) is not None
    ]


def _wait(dialog: ConditionModifierDialog, qtbot) -> None:
    qtbot.waitUntil(lambda: dialog._active_task is None, timeout=10000)
    QApplication.processEvents()


def _fit(dialog: QDialog, *, size: tuple[int, int] | None = None) -> None:
    QApplication.processEvents()
    if size is not None:
        assert (dialog.width(), dialog.height()) == size
    assert_visible_children_within_parent(dialog)
    for label in dialog.findChildren(QLabel):
        if label.isVisible() and label.text() and label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()


def _theme(dialog: QDialog, dark: bool) -> None:
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#202124" if dark else "#ffffff"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#f1f3f4" if dark else "#202124"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#f1f3f4" if dark else "#202124"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#303134" if dark else "#ffffff"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#f1f3f4" if dark else "#202124"))
    dialog.setPalette(palette)


def _drive_visible_editor(monkeypatch, kind, visit):
    """Exercise the real modal loop and unwind it even if an assertion fails."""
    execute = kind.exec

    def drive(editor):
        def interact():
            try:
                assert editor.isVisible()
                visit(editor)
            finally:
                if editor.isVisible():
                    editor.reject()

        QTimer.singleShot(0, interact)
        return execute(editor)

    monkeypatch.setattr(kind, "exec", drive)


@pytest.mark.parametrize("cancel_at", ["style", "workspace"])
def test_project_style_cancellation_keeps_the_saved_study(
    qtbot, tmp_path: Path, monkeypatch, cancel_at,
) -> None:
    document, first, _ = _document(tmp_path)
    document.save()
    original = document.project.model_dump()
    saved = document.project_file_path.read_bytes()
    workspace = ConditionModifierDialog(document, condition_id=first)
    qtbot.addWidget(workspace)
    workspace.resize(1100, 720)
    workspace.show()
    assert workspace.style_button.isVisible()
    visited = []

    def edit(editor: ProjectStyleDialog):
        visited.append(editor.value)
        editor.resize(editor.minimumSize())
        editor.background.set_color("#263546")
        editor.radius.setValue(0)
        assert editor.board.isVisible() and editor.apply.isEnabled(), editor.message.text()
        assert editor.value == ParticipantStyle(background="#263546", style=Style(radius=0))
        _fit(editor)
        if cancel_at == "style":
            qtbot.keyClick(editor, Qt.Key.Key_Escape)
        else:
            editor.apply.click()

    _drive_visible_editor(monkeypatch, ProjectStyleDialog, edit)
    workspace.style_button.click()
    assert visited == [None]
    if cancel_at == "style":
        assert workspace._build_project().model_dump() == original
        assert workspace.apply_button.text() == "Apply"
    else:
        assert workspace._build_project().participant_style.style.radius == 0
        assert workspace.apply_button.text() == "Apply to 2 conditions"
    _fit(workspace, size=(1100, 720))
    workspace.cancel_button.click()
    assert workspace.result() == QDialog.DialogCode.Rejected
    assert document.project.model_dump() == original
    assert document.project_file_path.read_bytes() == saved


def test_project_style_reaches_nested_question_designer_and_survives_save(
    qtbot, tmp_path: Path, monkeypatch,
) -> None:
    document, first, second = _document(tmp_path)
    module = make_post_questionnaire([
        make_yes_no_question("Was this familiar?", question_id="seen"),
    ], task_id="survey")
    document.apply_condition_modifier_project(
        apply_post_questionnaire(document.project, module, [first]),
    )
    document.save()
    original = document.project.model_copy(deep=True)
    saved = document.project_file_path.read_bytes()
    defaults = ParticipantStyle(
        background="#182539", style=Style(accent="#FFD677", family="Open Sans", radius=14),
    )
    workspace = ConditionModifierDialog(document, condition_id=first)
    qtbot.addWidget(workspace)
    workspace.show()
    workspace.select_recall_question()
    assert workspace._page.page_id == "seen"

    def edit_style(editor: ProjectStyleDialog):
        if editor.value is None:
            editor.family.setCurrentIndex(editor.family.findData("Open Sans"))
            editor.background.set_color("#182539")
            editor.accent.set_color("#FFD677")
            editor.radius.setValue(14)
            assert editor.value == defaults
        else:
            assert editor.value == defaults
            editor.reset.click()
            assert editor.value is None
        assert editor.board.isVisible() and editor.apply.isEnabled(), editor.message.text()
        _fit(editor)
        editor.apply.click()

    def edit_question(editor: PostQuestionsDialog):
        assert editor.window() is workspace and editor.project_style == defaults
        qtbot.waitUntil(lambda: editor.canvas.board is not None)
        page = editor.canvas.board.view.rootObject().childItems()[0]
        assert page.property("color") == QColor("#182539")
        editor.appearance_button.click()
        assert editor._screen_designs["seen"].style.radius == 6
        editor.apply_button.click()
        assert editor.result() == QDialog.DialogCode.Accepted, editor.status.text()

    def edit_screen(editor: ScreenDesignerDialog):
        assert editor.window() is workspace and editor.project_style == defaults
        assert editor.inspector.background.color_hex() == "#182539"
        fields = editor.inspector.style_fields
        assert fields["family"].currentData() == "Open Sans"
        assert fields["accent"].color_hex() == "#FFD677"
        assert fields["radius"].value() == 14
        fields["radius"].setValue(6)
        editor.apply.click()
        assert editor.result() == QDialog.DialogCode.Accepted, editor.message.text()

    _drive_visible_editor(monkeypatch, ProjectStyleDialog, edit_style)
    _drive_visible_editor(monkeypatch, PostQuestionsDialog, edit_question)
    _drive_visible_editor(monkeypatch, ScreenDesignerDialog, edit_screen)
    workspace.style_button.click()
    assert workspace.apply_button.text() == "Apply to 2 conditions"
    assert workspace.desk._design.background == "#182539"
    workspace.edit_questions_button.click()
    draft = workspace._build_project()
    assert draft.participant_style == defaults
    assert draft.conditions == original.conditions
    step = draft.task_modules[0].steps[0]
    assert step.questions == module.steps[0].questions
    assert step.screen_designs["seen"].style == Style(radius=6)
    assert workspace.apply_button.text() == "Apply to 2 conditions"
    assert document.project == original
    workspace.apply_button.click()
    _wait(workspace, qtbot)
    assert workspace.result() == QDialog.DialogCode.Accepted, workspace.status.toolTip()
    assert document.project.participant_style == defaults
    assert document.project_file_path.read_bytes() == saved
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert reopened.project.participant_style == defaults
    assert reopened.project.task_modules == draft.task_modules
    other = ConditionModifierDialog(reopened, condition_id=second)
    qtbot.addWidget(other)
    other.show()
    assert other.project_style == defaults
    other.style_button.click()
    assert other.apply_button.text() == "Apply to 2 conditions"
    assert other._build_project().participant_style is None
    assert other._build_project().task_modules == draft.task_modules
    other.reject()
    assert reopened.project.participant_style == defaults


def _capture(dialog: QDialog, name: str) -> None:
    output = os.environ.get("FPVS_MODIFIER_SCREENSHOTS")
    if output:
        path = Path(output)
        path.mkdir(parents=True, exist_ok=True)
        assert dialog.grab().save(str(path / f"{name}.png"))


@pytest.mark.parametrize("size", [(1100, 720), (1120, 760)])
@pytest.mark.parametrize("dark", [False, True])
def test_counting_tabs_fit_and_preserve_baseline_fields(qtbot, tmp_path: Path, size, dark) -> None:
    document, first, second = _document(tmp_path)
    definition = create_backward_counting_modifier(
        baseline_duration_seconds=30, baseline_instructions="Baseline practice instructions",
        baseline_endpoint_prompt="Your baseline endpoint?", instructions="Count during images.",
    )
    definition.task_modules[0].backward_counting.start_min = 5000
    definition.task_modules[0].backward_counting.start_max = 6000
    document.apply_condition_modifier_project(assign_modifier(document.project, definition,
                                                               [first, second]))
    before = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=first, fpvs_root=tmp_path)
    qtbot.addWidget(dialog)
    _theme(dialog, dark)
    dialog.resize(*size)
    dialog.show()
    assert dialog.duration_spin.value() == 30
    assert dialog.copy_button.isVisible()
    sections = dialog.overview.findChildren(SectionCard)
    assert [section.title_label.text() for section in sections] == [
        "Session baseline", "Before FPVS", "During FPVS", "After FPVS", "Recorded data",
    ]
    assert dialog.recorded_label.parentWidget() is sections[-1]
    assert "The estimate does not verify arithmetic accuracy." in dialog.recorded_label.text()
    assert all(section.property("sectionCard") == "false" for section in sections)
    for section in sections:
        text_color = section.title_label.palette().color(QPalette.ColorRole.WindowText)
        assert (text_color.lightness() > 128) is dark
    for index in (0, 1, 2, 4):
        dialog.tabs.setCurrentIndex(index)
        _fit(dialog, size=size)
        if size == (1100, 720):
            _capture(dialog, f"counting-{'dark' if dark else 'light'}-{index}")
    dialog.tabs.setCurrentIndex(2)
    for phase in range(4):
        dialog.preview_phase.setCurrentIndex(phase)
        _fit(dialog, size=size)
    assert "5000" in dialog.preview_text.text()
    dialog.tabs.setCurrentIndex(1)
    dialog.name_edit.setText("Backward counting with a retained participant baseline")
    assert dialog._save_fields()
    edited = dialog._definitions[dialog._selected_id]
    baseline = next(task.backward_counting for task in edited.task_modules
                    if task.task_id == edited.modifier.baseline_task_id)
    assert baseline.duration_seconds == 30
    assert baseline.instructions == "Baseline practice instructions"
    assert baseline.endpoint_prompt == "Your baseline endpoint?"
    assert baseline.start_min == 5000
    assert baseline.start_max == 6000
    dialog.reject()
    assert document.project.model_dump() == before


def test_legacy_open_apply_preserves_tasks_and_conversion_is_explicit(
    qtbot, tmp_path: Path, monkeypatch,
) -> None:
    document, first, second = _document(tmp_path)
    baseline = create_backward_counting_baseline_task(duration_seconds=30)
    start = create_backward_counting_start_task()
    report = create_backward_counting_report_task()
    legacy = document.project.model_copy(deep=True)
    legacy.task_modules = [baseline, start, report]
    for condition in legacy.conditions:
        condition.pre_task_bindings = [TaskBinding(
            task_id=baseline.task_id, occurrence=TaskOccurrence.FIRST_SESSION_ENTRY,
        )]
    legacy.conditions[0].pre_task_bindings.append(TaskBinding(
        task_id=start.task_id, replaces_condition_start_gate=True,
    ))
    legacy.conditions[0].post_task_bindings = [TaskBinding(task_id=report.task_id)]
    document.apply_condition_modifier_project(legacy)
    original = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=first)
    qtbot.addWidget(dialog)
    assert dialog._definitions == {}
    assert dialog._build_project().model_dump() == original
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    dialog._convert_counting()
    assert dialog.duration_spin.value() == 30
    assert document.project.model_dump() == original
    converted = dialog._build_project()
    modifier = converted.condition_modifiers[0]
    assert modifier_condition_ids(converted, modifier.modifier_id) == [first]
    assert not converted.conditions[1].pre_task_bindings
    dialog.accept()
    _wait(dialog, qtbot)
    assert document.project.condition_modifiers
    assert second not in modifier_condition_ids(document.project, modifier.modifier_id)


@pytest.mark.parametrize("selected_index", [0, 1])
@pytest.mark.parametrize("replace", [False, True])
def test_remove_and_replace_modifier_only_on_selected_condition(
    qtbot, tmp_path: Path, selected_index, replace,
) -> None:
    document, first, second = _document(tmp_path)
    ids = [first, second]
    current_id, other_id = ids[selected_index], ids[1 - selected_index]
    shared = create_backward_counting_modifier(baseline_duration_seconds=30)
    project = assign_modifier(document.project, shared, ids)
    other = next(
        condition for condition in project.conditions if condition.condition_id == other_id
    )
    other.pre_task_bindings[0].occurrence = TaskOccurrence.FIRST_SESSION_ENTRY
    other.pre_task_bindings[0].replaces_condition_start_gate = False
    document.apply_condition_modifier_project(project)
    original = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=current_id)
    qtbot.addWidget(dialog)
    dialog.show()

    qtbot.mouseClick(dialog.remove_button, Qt.MouseButton.LeftButton)

    assert [page.key for page in _screens(dialog)] == [STREAM]
    assert not dialog.remove_button.isEnabled()
    assert dialog.apply_button.text() == "Apply to 1 condition"
    assert document.project.model_dump() == original
    if replace:
        replacement = create_backward_counting_modifier(
            modifier_id="replacement", subtraction_step=7
        )
        dialog._add_definition(replacement)
        assert len([page for page in _screens(dialog) if page.key != STREAM]) == 5
        assert dialog._scopes["replacement"] == [current_id]
        assert dialog.apply_button.text() == "Apply to 1 condition"
    _fit(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.MouseButton.LeftButton)
    _wait(dialog, qtbot)

    assert dialog.result() == QDialog.DialogCode.Accepted
    assert modifier_condition_ids(document.project, shared.modifier.modifier_id) == [other_id]
    assert document.get_condition(other_id) == other
    if replace:
        assert modifier_condition_ids(document.project, "replacement") == [current_id]
    else:
        assert not document.get_condition(current_id).pre_task_bindings
        assert not document.get_condition(current_id).post_task_bindings
    for condition_id, expected in ((current_id, int(replace)), (other_id, 1)):
        reopened = ConditionModifierDialog(document, condition_id=condition_id)
        qtbot.addWidget(reopened)
        assert len([page for page in _screens(reopened) if page.key != STREAM]) == 5 * expected
        reopened.reject()


def test_cancel_per_condition_removal_preserves_shared_modifier(qtbot, tmp_path: Path) -> None:
    document, first, second = _document(tmp_path)
    shared = create_backward_counting_modifier()
    document.apply_condition_modifier_project(
        assign_modifier(document.project, shared, [first, second])
    )
    original = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=first)
    qtbot.addWidget(dialog)
    dialog._remove_selected()
    assert modifier_condition_ids(dialog._build_project(), shared.modifier.modifier_id) == [second]
    dialog.reject()
    assert document.project.model_dump() == original


def test_add_and_remove_independent_modifiers_per_condition(qtbot, tmp_path: Path) -> None:
    document, first, second = _document(tmp_path)
    first_definition = create_backward_counting_modifier(modifier_id="first-counting")
    document.apply_condition_modifier_project(
        assign_modifier(document.project, first_definition, [first])
    )
    original_first = document.get_condition(first).model_copy(deep=True)
    dialog = ConditionModifierDialog(document, condition_id=second)
    qtbot.addWidget(dialog)
    assert [page.key for page in _screens(dialog)] == [STREAM]
    dialog._add_definition(create_backward_counting_modifier(modifier_id="second-counting"))
    assert dialog._scopes["second-counting"] == [second]
    assert len([page for page in _screens(dialog) if page.key != STREAM]) == 5
    dialog.accept()
    _wait(dialog, qtbot)
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert document.get_condition(first) == original_first

    reopened = ConditionModifierDialog(document, condition_id=second)
    qtbot.addWidget(reopened)
    assert len([page for page in _screens(reopened) if page.key != STREAM]) == 5
    assert reopened._selected_id == "second-counting"
    reopened._remove_selected()
    reopened.accept()
    _wait(reopened, qtbot)
    assert reopened.result() == QDialog.DialogCode.Accepted
    assert document.get_condition(first) == original_first
    assert not document.get_condition(second).pre_task_bindings
    assert document.project.condition_modifiers == [first_definition.modifier]


def test_copy_for_current_condition_keeps_other_original(qtbot, tmp_path: Path) -> None:
    document, first, second = _document(tmp_path)
    definition = create_backward_counting_modifier(baseline_duration_seconds=30)
    document.apply_condition_modifier_project(assign_modifier(document.project, definition,
                                                               [first, second]))
    original = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=first)
    qtbot.addWidget(dialog)
    dialog.step_spin.setValue(7)
    dialog._copy_for_condition()
    _wait(dialog, qtbot)
    copy_id = dialog._selected_id
    assert copy_id != definition.modifier.modifier_id
    assert dialog.step_spin.value() == 7
    assert dialog._save_fields()
    draft = dialog._build_project()
    assert modifier_condition_ids(draft, definition.modifier.modifier_id) == [second]
    assert modifier_condition_ids(draft, copy_id) == [first]
    original_start = next(task.backward_counting for task in draft.task_modules
                          if task.task_id == definition.modifier.pre_task_ids[0])
    assert original_start.subtraction_step == 13
    assert document.project.model_dump() == original
    dialog.reject()


@pytest.mark.parametrize("dark", [False, True])
def test_memory_file_draft_preview_and_custom_layout_survive_name_edit(
    qtbot, tmp_path: Path, monkeypatch, dark,
) -> None:
    document, first, _second = _document(tmp_path)
    dialog = ConditionModifierDialog(document, condition_id=first, fpvs_root=tmp_path)
    qtbot.addWidget(dialog)
    _theme(dialog, dark)
    dialog.resize(1100, 720)
    dialog.show()
    dialog._add_definition(create_image_memory_modifier())
    dialog.tabs.setCurrentIndex(1)
    _fit(dialog, size=(1100, 720))
    _capture(dialog, f"memory-{'dark' if dark else 'light'}-missing")
    paths = []
    for index in range(8):
        path = tmp_path / f"image-{index}.png"
        Image.new("RGB", (160, 160), (index * 30, 20, 200)).save(path)
        paths.append(str(path))
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_args: (paths[:4], ""))
    dialog._choose_images(True)
    _wait(dialog, qtbot)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_args: (paths[4:], ""))
    dialog._choose_images(False)
    _wait(dialog, qtbot)
    assert not list((document.project_root / "stimuli" / "task-assets").rglob("*.png"))
    assert dialog._save_fields()
    def edit_memory_screen(editor: ConditionTaskDialog) -> int:
        modules = editor.pre_editor.modules()
        modules[0].steps[0].font_family = TaskFontFamily.OPEN_SANS.value
        modules[0].steps[0].columns = 4
        modules[0].steps[0].continue_key = "return"
        editor.pre_editor.set_modules(modules)
        editor.accept()
        assert editor.result() == QDialog.DialogCode.Accepted, editor.validation_label.text()
        return int(editor.result())

    monkeypatch.setattr(ConditionTaskDialog, "exec", edit_memory_screen)
    dialog._edit_modifier_screens()
    _wait(dialog, qtbot)
    dialog.name_edit.setText("Retain customized memory layout")
    assert dialog._save_fields()
    study = dialog._study_module(dialog._definitions[dialog._selected_id]).steps[0]
    assert study.font_family == TaskFontFamily.OPEN_SANS
    assert study.columns == 4
    assert study.continue_key == "return"
    _capture(dialog, f"memory-{'dark' if dark else 'light'}-settings")
    dialog.tabs.setCurrentIndex(2)
    dialog.preview_phase.setCurrentIndex(2)
    _fit(dialog, size=(1100, 720))
    _capture(dialog, f"memory-{'dark' if dark else 'light'}-preview")
    for button in dialog.preview_images[:4]:
        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert dialog.preview_submit.isEnabled()
    qtbot.mouseClick(dialog.preview_images[4], Qt.MouseButton.LeftButton)
    assert sum(button.isChecked() for button in dialog.preview_images) == 4
    dialog.accept()
    _wait(dialog, qtbot)
    assert document.project.condition_modifiers
    assert len(list((document.project_root / "stimuli" / "task-assets").rglob("*.png"))) == 12

    def invalid_media(*_args):
        raise ValueError("Cannot read this study image")

    monkeypatch.setattr("fpvs_studio.gui.sequence_preview.load_pictures", invalid_media)
    reopened = ConditionModifierDialog(document, condition_id=first)
    qtbot.addWidget(reopened)
    reopened.show()
    _wait(reopened, qtbot)
    assert "Could not load" in reopened.desk.message.text()
    assert not reopened.try_button.isEnabled()
    assert "Cannot read this study image" in reopened.status.toolTip()


def test_library_and_scope_fit_empty_and_conflicting_states(qtbot, tmp_path: Path) -> None:
    document, first, second = _document(tmp_path)
    library = ModifierLibraryDialog([], library_path=tmp_path, parent=None)
    qtbot.addWidget(library)
    library.show()
    _fit(library)
    library.tabs.setCurrentIndex(1)
    assert "No local presets" in library.details.text()
    assert not library.add_button.isEnabled()
    _fit(library)
    library.reject()
    scope = ModifierScopeDialog(document.project, selected_ids=[first],
                                conflicts={second: "Remember four images"})
    qtbot.addWidget(scope)
    scope.show()
    _fit(scope)
    assert not scope.conditions.item(1).flags() & Qt.ItemFlag.ItemIsEnabled


def test_advanced_dialog_deferred_apply_never_mutates_document(qtbot, tmp_path: Path) -> None:
    document, first, _second = _document(tmp_path)
    original = document.project.model_dump()
    dialog = ConditionTaskDialog(document, condition_id=first, defer_apply=True)
    qtbot.addWidget(dialog)
    dialog.accept()
    assert dialog.staged_result is not None
    assert document.project.model_dump() == original


def test_saved_preset_survives_cancel_and_can_be_loaded_into_an_independent_draft(
    qtbot, tmp_path: Path, monkeypatch,
) -> None:
    document, first, _second = _document(tmp_path)
    original = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=first, fpvs_root=tmp_path)
    qtbot.addWidget(dialog)
    dialog._add_definition(create_backward_counting_modifier(baseline_duration_seconds=30))
    monkeypatch.setattr(SaveModifierPresetDialog, "exec",
                        lambda _dialog: int(QDialog.DialogCode.Accepted))
    dialog._save_preset()
    _wait(dialog, qtbot)
    assert "Saved locally" in dialog.status.text()
    presets = list_modifier_presets(tmp_path)
    assert len(presets) == 1
    dialog.reject()
    assert document.project.model_dump() == original
    second_dialog = ConditionModifierDialog(document, condition_id=first, fpvs_root=tmp_path)
    qtbot.addWidget(second_dialog)

    def choose_preset(library: ModifierLibraryDialog) -> int:
        library.selection = ("preset", presets[0].preset_id)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(ModifierLibraryDialog, "exec", choose_preset)
    second_dialog._show_library(presets)
    _wait(second_dialog, qtbot)
    assert second_dialog.duration_spin.value() == 30
    assert second_dialog._selected_id != presets[0].definition.modifier.modifier_id
    second_dialog.reject()
    assert document.project.model_dump() == original


def test_failed_background_apply_keeps_dialog_and_live_document(qtbot, tmp_path: Path) -> None:
    document, first, _second = _document(tmp_path)
    original = document.project.model_dump()
    dialog = ConditionModifierDialog(document, condition_id=first)
    qtbot.addWidget(dialog)
    dialog.show()

    def fail() -> object:
        raise ValueError("A selected image is missing. Choose its replacement in Settings.")

    dialog._run_job(fail, lambda _value: pytest.fail("Failure called the success handler"),
                    "Validating…")
    dialog.reject()
    assert dialog.isVisible()
    _wait(dialog, qtbot)
    assert "selected image is missing" in dialog.status.text()
    assert dialog.apply_button.isEnabled()
    assert document.project.model_dump() == original
    _fit(dialog, size=dialog.size().toTuple())


@pytest.mark.parametrize("size", [(1100, 720), (1120, 760)])
def test_unsupported_preview_decoder_shows_error_without_changing_project(qtbot, tmp_path, size):
    document, first, _second = _document(tmp_path)
    before = document.project.model_dump()
    disguised = tmp_path / "disguised.png"
    Image.new("RGB", (8, 8)).save(disguised, format="TGA")
    dialog = ConditionModifierDialog(document, condition_id=first)
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    dialog._run_job(
        lambda: _read_preview_thumbnails([disguised]),
        lambda _value: pytest.fail("Unsupported decoder produced a preview"),
        "Preparing image previews…",
    )
    _wait(dialog, qtbot)
    assert "cannot identify image" in dialog.status.toolTip()
    assert "cannot identify image" not in dialog.status.text()
    assert "image" in dialog.status.text().lower()
    assert "import it again" in dialog.status.toolTip()
    assert dialog.isVisible() and dialog.apply_button.isEnabled()
    assert document.project.model_dump() == before
    _fit(dialog, size=size)


def test_long_modifier_description_keeps_full_value_accessible(qtbot, tmp_path: Path) -> None:
    document, first, _second = _document(tmp_path)
    description = (
        "Hold the assigned number in mind while viewing familiar and unfamiliar images. " * 15
    )
    definition = create_backward_counting_modifier(
        name=("Serial subtraction during familiar and unfamiliar image sequences "
              "with baseline assessment"),
        description=description,
    )
    document.apply_condition_modifier_project(
        assign_modifier(document.project, definition, [first])
    )
    dialog = ConditionModifierDialog(document, condition_id=first)
    qtbot.addWidget(dialog)
    dialog.resize(1100, 720)
    dialog.show()
    assert dialog.description_label.toolTip() == description
    assert dialog.description_label.text().endswith("…")
    for tab in (0, 1, 2, 4):
        dialog.tabs.setCurrentIndex(tab)
        _fit(dialog, size=(1100, 720))


@pytest.mark.parametrize("size", [(1100, 720), (1360, 840)])
def test_sequence_opens_current_page_and_exposes_linked_counting_timing(
    qtbot, tmp_path: Path, size: tuple[int, int],
) -> None:
    document, first, second = _document(tmp_path)
    definition = create_backward_counting_modifier()
    document.apply_condition_modifier_project(
        assign_modifier(document.project, definition, [first, second]),
    )
    saved = document.project.model_dump_json()
    dialog = ConditionModifierDialog(document, condition_id=first)
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    pages = _screens(dialog)
    assert [page.title for page in pages] == [
        "Baseline instructions", "Baseline", "Baseline answer", "Starting number",
        "Stimulus stream", "Answer",
    ]
    assert [page.timing for page in pages[:3]] == ["Once per session"] * 3
    assert "Press Space" in dialog.rule_label.text()
    assert "is preview only" in dialog.rule_label.text()
    assert "Up to 3 attempts" in pages[2].rules
    assert dialog.condition_label.toolTip() == document.get_condition(first).name
    assert document.get_condition(second).name in dialog.scope_label.toolTip()
    assert dialog.desk.board.isVisible()
    assert dialog.desk.board.canvas.isHidden()
    assert dialog.tabs.currentIndex() == 0
    dialog.modifier_list.setFocus()
    qtbot.keyClick(dialog.modifier_list, Qt.Key.Key_Down)
    assert dialog._page.title == "Baseline"
    assert "Auto-advance after" in dialog.rule_label.text()
    assert "is preview only" in dialog.rule_label.text()
    assert dialog.edit_questions_button.text() == "Edit instructions"
    _fit(dialog, size=size)
    for row in range(dialog.modifier_list.count()):
        item = dialog.modifier_list.item(row)
        if item.data(Qt.ItemDataRole.UserRole) == STREAM:
            dialog.modifier_list.setCurrentItem(item)
            break
    assert dialog.desk.return_button.isVisible()
    assert not dialog.remove_button.isEnabled()
    _fit(dialog, size=size)
    dialog.reject()
    assert document.project.model_dump_json() == saved


@pytest.mark.parametrize("mode", ["unchanged", "shared", "declined", "remove"])
def test_recall_edit_keeps_scoring_ids_and_requires_explicit_consent(
    qtbot, tmp_path, monkeypatch, mode,
):
    document = ProjectDocument.create_new(
        parent_dir=tmp_path, project_name="Recall",
        experiment_category=ExperimentCategory.ATTENTIONAL_BLINK,
    )
    selected = document.project.conditions[0]
    original = document.project.model_copy(deep=True)
    parent = ConditionModifierDialog(document, condition_id=selected.condition_id)
    qtbot.addWidget(parent)
    parent.show()
    parent.modifier_list.setCurrentRow(1)
    parent.select_recall_question()
    assert parent._page.question.question_id == "t1-recall"
    warnings = []

    def warning(*args):
        warnings.append(args[2])
        return (QMessageBox.StandardButton.Yes if mode == "remove"
                else QMessageBox.StandardButton.No)

    def edit(dialog):
        assert not dialog.update_shared_checkbox.isHidden()
        assert not dialog.update_shared_checkbox.isChecked()
        assert dialog.phase_tabs.currentIndex() == 1
        controls = dialog.post_editor.module_editor
        assert controls.module_id_edit.text() == "ab-recall"
        if mode == "shared":
            controls.step_editor.questionnaire_editor.question_prompt_edit.setPlainText(
                "Which green number did you see?"
            )
            dialog._validate_draft()
            assert not dialog.apply_button.isEnabled()
            assert "scoring" in dialog.validation_label.toolTip()
            dialog.update_shared_checkbox.setChecked(True)
        elif mode in {"declined", "remove"}:
            dialog.post_editor.set_modules([])
        dialog.accept()
        assert dialog.staged_result is not None
        return dialog.result()

    monkeypatch.setattr(ConditionTaskDialog, "exec", edit)
    monkeypatch.setattr(QMessageBox, "warning", warning)
    parent._open_advanced()
    assert bool(warnings) == (mode in {"declined", "remove"})
    draft = parent._build_project()
    if mode == "shared":
        assert draft.conditions == original.conditions
        assert [task.task_id for task in draft.task_modules] == ["ab-recall"]
        questions = [q for step in draft.task_modules[0].steps for q in step.questions]
        assert [q.question_id for q in questions] == ["t1-recall", "t2-recall"]
        assert questions[0].prompt == "Which green number did you see?"
        assert parent.apply_button.text() == f"Apply to {len(draft.conditions)} conditions"
        parent.accept()
        _wait(parent, qtbot)
        assert document.project.task_modules == draft.task_modules
        assert document.project.conditions == draft.conditions
        document.save()
        restored = ProjectDocument.open_existing(document.project_root)
        assert restored.project.task_modules == draft.task_modules
        plan = compile_session_plan(
            restored.project, refresh_hz=60, random_seed=311, project_root=restored.project_root,
        )
        entries = plan.ordered_entries()
        assert {entry.condition_id for entry in entries} == {
            condition.condition_id for condition in draft.conditions
        }
        for entry in entries:
            assert entry.show_condition_start_gate
            module = next(m for m in entry.post_tasks if m.task_id == "ab-recall")
            answers = {q.question_id: q.correct_text for s in module.steps for q in s.questions}
            expected = {
                f"{event.phase}-recall": event.text for event in entry.run_spec.stimulus_sequence
                if event.phase in {"t1", "t2"}
            }
            assert len(answers) == 2 and answers == expected
        return
    if mode == "remove":
        assert not draft.conditions[0].post_task_bindings
        assert draft.conditions[1:] == original.conditions[1:]
    else:
        assert draft == original
    parent.reject()
    assert document.project == original


@pytest.mark.parametrize("size", [(1100, 720), (1360, 840)])
@pytest.mark.parametrize("allow", [True, False])
def test_repeated_choice_rule_is_visible_without_editing(
    qtbot, tmp_path, size, allow,
):
    doc, first, _ = _document(tmp_path)
    project = doc.project.model_copy(deep=True)
    project.schema_version = ProjectSchemaVersion.V1_4
    project.task_modules = [TaskModule(
        task_id="recognition", name="Recognition", repeat_count=4, steps=[TaskStep(
            step_id="choose", kind="choice_grid", text="Choose one remembered object.",
            allow_duplicate_selections_across_repeats=allow, require_response=True,
            items=[
                TaskDisplayItem(item_id=name.lower(), modality="text", text=name, selectable=True)
                for name in ("Book", "Glove", "Pen", "Bag")
            ],
        )],
    )]
    project.conditions[0].pre_task_bindings = [TaskBinding(task_id="recognition")]
    doc.apply_condition_modifier_project(project)
    original = doc.project.model_dump_json()
    dialog = ConditionModifierDialog(doc, condition_id=first)
    qtbot.addWidget(dialog)
    _theme(dialog, dark=allow)
    dialog.resize(*size)
    dialog.show()
    _wait(dialog, qtbot)
    _fit(dialog, size=size)
    rule = "Repeat choices allowed" if allow else "No repeat choices"
    assert dialog.rule_label.isVisible() and rule in dialog.rule_label.text()
    assert rule in dialog.rule_label.accessibleName()
    dialog.reject()
    assert doc.project.model_dump_json() == original


@pytest.mark.parametrize("mode", ["unchanged", "private", "shared"])
def test_custom_edit_preserves_other_modules_bindings_and_interleaved_activity(
    qtbot, tmp_path, monkeypatch, mode,
):
    document, first, second = _document(tmp_path)
    project = assign_modifier(document.project, create_backward_counting_modifier(), [first])
    tasks = [TaskModule(
        task_id=key, name=key, steps=[TaskStep(
            step_id="instruction", kind=TaskStepKind.INSTRUCTION, text=key, continue_key="space",
        )],
    ) for key in ("intro", "extra")]
    project.task_modules = [tasks[0], *project.task_modules, tasks[1]]
    for condition in project.conditions:
        condition.pre_task_bindings.insert(0, TaskBinding(
            task_id="intro", occurrence=TaskOccurrence.FIRST_OCCURRENCE,
        ))
        condition.pre_task_bindings.append(TaskBinding(task_id="extra"))
    document.apply_condition_modifier_project(project)
    original = document.project.model_copy(deep=True)
    parent = ConditionModifierDialog(document, condition_id=first)
    qtbot.addWidget(parent)
    parent.show()

    def edit(dialog):
        assert not dialog.update_shared_checkbox.isHidden()
        if mode != "unchanged":
            dialog.pre_editor.module_editor.module_title_edit.setText("Edited intro")
        if mode == "shared":
            dialog.update_shared_checkbox.setChecked(True)
        dialog.accept()
        assert dialog.staged_result is not None
        return dialog.result()

    monkeypatch.setattr(ConditionTaskDialog, "exec", edit)
    parent._open_advanced()
    draft = parent._build_project()
    if mode == "unchanged":
        assert draft == original
    bindings = draft.conditions[0].pre_task_bindings
    assert bindings[1:] == original.conditions[0].pre_task_bindings[1:]
    assert bindings[0].occurrence == TaskOccurrence.FIRST_OCCURRENCE
    assert draft.conditions[1] == original.conditions[1]
    assert draft.conditions[1].condition_id == second
    assert (bindings[0].task_id != "intro") == (mode == "private")
    modules = {task.task_id: task for task in draft.task_modules}
    assert modules["extra"] == tasks[1]
    if mode != "unchanged":
        assert modules[bindings[0].task_id].name == "Edited intro"
        assert parent.apply_button.text() == (
            "Apply to 2 conditions" if mode == "shared" else "Apply to 1 condition"
        )
    parent.reject()
    assert document.project == original


def test_occupied_condition_does_not_silently_discard_new_activity(qtbot, tmp_path):
    document, first, _second = _document(tmp_path)
    initial = assign_modifier(document.project, create_backward_counting_modifier(), [first])
    document.apply_condition_modifier_project(initial)
    parent = ConditionModifierDialog(document, condition_id=first)
    qtbot.addWidget(parent)
    parent.show()
    parent._add_definition(create_backward_counting_modifier(modifier_id="extra-counting"))
    parent.accept()
    assert parent._active_task is None
    assert parent._selected_id == "extra-counting"
    assert "Assignments" in parent.status.toolTip()
    assert parent.scope_button.isVisible()
    parent._remove_selected()
    assert parent._build_project() == initial


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (ProjectSchemaVersion.V1_4, ProjectSchemaVersion.V1_9),
        (ProjectSchemaVersion.V1_5, ProjectSchemaVersion.V1_9),
        (ProjectSchemaVersion.V1_10, ProjectSchemaVersion.V1_10),
        (ProjectSchemaVersion.V1_17, ProjectSchemaVersion.V1_17),
    ],
)
def test_custom_alignment_keeps_the_required_or_newer_project_schema(
    qtbot, tmp_path, monkeypatch, source, expected,
):
    if source == ProjectSchemaVersion.V1_5:
        document = ProjectDocument.create_new(
            parent_dir=tmp_path, project_name="Recall instructions",
            experiment_category=ExperimentCategory.ATTENTIONAL_BLINK,
        )
    else:
        document, _, _ = _document(tmp_path)
        document.project.schema_version = source
    condition = document.project.conditions[0]
    original = document.project.model_copy(deep=True)
    parent = ConditionModifierDialog(document, condition_id=condition.condition_id)
    qtbot.addWidget(parent)
    parent.show()

    def edit(dialog):
        dialog.pre_editor.set_modules([TaskModuleDraft(
            module_id="intro", title="Intro", steps=[TaskStepDraft(
                step_id="ready", prompt="Read the instruction.", options=[TaskOptionDraft(
                    option_id="instruction", label="Press Space.", selectable=False,
                    text_alignment="left",
                )],
            )],
        )])
        dialog.accept()
        assert dialog.staged_result is not None, dialog.validation_label.toolTip()
        return dialog.result()

    monkeypatch.setattr(ConditionTaskDialog, "exec", edit)
    parent._open_advanced()
    draft = parent._build_project()
    assert document.project == original
    assert draft.schema_version == expected
    assert draft.conditions[0].post_task_bindings == condition.post_task_bindings
    intro = next(task for task in draft.task_modules if task.task_id == "intro")
    assert intro.steps[0].items[0].text_alignment == "left"
    parent.reject()
