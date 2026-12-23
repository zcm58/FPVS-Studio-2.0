"""Focused GUI workflow tests split from the former layout dashboard suite."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRect, Qt, QThread
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QWidget,
)
from shiboken6 import delete, isValid
from tests.gui.helpers import (
    _assert_visible_children_within_parent,
    _ImmediateProgressTask,
    _list_widget_text,
    _open_created_project,
    _prepare_compile_ready_project,
    build_successful_session_summary,
)
from tests.platform_adapters import set_module_platform

from fpvs_studio.core.demographics import DemographicsQuestion
from fpvs_studio.core.enums import RunMode
from fpvs_studio.core.execution import ParticipantMetadata, SessionExecutionSummary
from fpvs_studio.core.project_service import create_project
from fpvs_studio.core.serialization import (
    load_project_file,
    save_project_file,
)
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.gui import document_runtime, main_window, run_page
from fpvs_studio.gui.components import apply_studio_theme
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.run_page import (
    TEST_MODE_PARTICIPANT_NUMBER,
    BioSemiRecordingConfirmationDialog,
    BrainVisionRecordingReminderDialog,
    ParticipantLaunchDetails,
    ParticipantNumberDialog,
    ParticipantSessionCheckTask,
    ParticipantSessionConfirmationDialog,
    TestModeLaunchConfirmationDialog,
    TestModeLaunchSelection,
)


@pytest.fixture
def controller(controller: StudioController) -> StudioController:
    """These synthetic visits have no paired recording PC."""
    controller.save_recording_companion(False, "", "")
    return controller


def test_participant_dialog_collects_and_prefills_manual_removed_electrodes(
    qtbot,
) -> None:
    dialog = ParticipantNumberDialog(
        manual_removed_electrodes={"0007": ["FT7", "P9"]}
    )
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(dialog.isVisible)

    participant_number_edit = dialog.findChild(QLineEdit, "participant_number_edit")
    manual_removed_edit = dialog.findChild(
        QLineEdit,
        "participant_manual_removed_electrodes_edit",
    )
    assert participant_number_edit is not None
    assert manual_removed_edit is not None
    assert dialog.minimumSize().width() == 600
    assert dialog.minimumSize().height() == 360
    assert manual_removed_edit.placeholderText() == (
        "Input manually removed electrodes (optional)"
    )
    assert manual_removed_edit.fontMetrics().horizontalAdvance(
        manual_removed_edit.placeholderText()
    ) <= manual_removed_edit.contentsRect().width() - 16

    participant_number_edit.setText("0007")
    assert manual_removed_edit.text() == "FT7, P9"

    participant_number_edit.setText(" 0007 ")
    manual_removed_edit.setText(" ft7, P9; Oz\nFT7 ")
    assert dialog.manual_removed_electrodes == ("FT7", "P9", "OZ")
    qtbot.waitUntil(
        lambda: dialog.demographics_scroll.viewport().width()
        == dialog.demographics_scroll.widget().width(),
    )
    _assert_visible_children_within_parent(dialog)

    dialog.findChild(QLineEdit, "participant_age_edit").setText("30")
    dialog.findChild(QRadioButton, "participant_sex_option_0").setChecked(True)
    dialog.findChild(QRadioButton, "participant_handedness_option_0").setChecked(True)
    colorblind = dialog.findChild(QComboBox, "participant_colorblind_combo")
    colorblind.setCurrentIndex(colorblind.findData(False))
    dialog.accept()

    assert dialog.participant_number == "0007"
    assert dialog.manual_removed_electrodes == ("FT7", "P9", "OZ")
    assert dialog.participant_metadata.manual_removed_electrodes == ["FT7", "P9", "OZ"]


def test_configured_demographics_form_fits_and_collects_answers_in_order(qtbot):
    prompt = "Which research site did you visit before joining this experiment in the laboratory?"
    long_option = "The behavioral testing laboratory on the north side of the university campus"
    questions = [
        DemographicsQuestion(
            id="site", prompt=prompt, kind="dropdown", options=[long_option, "Other"],
        ),
        DemographicsQuestion(id="glasses", prompt="Are you wearing glasses?", kind="yes_no"),
        DemographicsQuestion(id="language", prompt="First language", kind="text"),
    ]
    dialog = ParticipantNumberDialog(demographics_questions=questions)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()

    assert dialog.size().toTuple() == (600, 360)
    _assert_visible_children_within_parent(dialog)
    assert not dialog.demographics_scroll.verticalScrollBar().isVisible()
    site_prompt = dialog.findChild(QLabel, "participant_site_prompt")
    assert site_prompt.text() == prompt
    assert prompt in site_prompt.toolTip()
    assert site_prompt.heightForWidth(site_prompt.width()) <= site_prompt.height()
    site = dialog.findChild(QComboBox, "participant_site_combo")
    glasses = dialog.findChild(QComboBox, "participant_glasses_combo")
    language = dialog.findChild(QLineEdit, "participant_language_edit")
    assert site.y() < glasses.y() < language.y()
    assert dialog.findChild(QLineEdit, "participant_age_edit") is None

    dialog.participant_number_edit.setText("0042")
    site.setCurrentIndex(site.findData(long_option))
    glasses.setCurrentIndex(glasses.findData(False))
    language.setText("Polish")
    assert long_option in site.toolTip()
    dialog.accept()
    assert dialog.result() == int(dialog.DialogCode.Accepted)
    metadata = dialog.participant_details.participant_metadata
    assert [answer.prompt for answer in metadata.demographics_answers] == [
        question.prompt for question in questions
    ]
    assert [answer.answer for answer in metadata.demographics_answers] == [
        long_option, False, "Polish",
    ]


def test_empty_demographics_form_needs_only_participant_number(qtbot):
    dialog = ParticipantNumberDialog(demographics_questions=[])
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    assert dialog.demographics_scroll.isHidden()
    assert dialog.manual_removed_electrodes_edit.isVisible()
    _assert_visible_children_within_parent(dialog)

    dialog.participant_number_edit.setText("0042")
    dialog.accept()
    assert dialog.result() == int(dialog.DialogCode.Accepted)
    assert dialog.participant_details.participant_metadata.demographics_answers == []


def test_long_demographics_form_reveals_unanswered_question(qtbot):
    questions = [
        DemographicsQuestion(id=f"custom-{index}", prompt=f"Question {index}", kind="text")
        for index in range(1, 13)
    ]
    dialog = ParticipantNumberDialog(demographics_questions=questions)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    assert dialog.size().toTuple() == (600, 360)
    assert dialog.demographics_scroll.verticalScrollBar().isVisible()
    assert dialog.demographics_scroll.horizontalScrollBar().maximum() == 0

    dialog.participant_number_edit.setText("0042")
    for question in questions[:-1]:
        dialog.findChild(QLineEdit, f"participant_{question.id}_edit").setText("Answer")
    dialog.accept()
    QApplication.processEvents()

    assert dialog.result() != int(dialog.DialogCode.Accepted)
    assert dialog.demographics_error.isVisible()
    assert "Question 12" in dialog.demographics_error.text()
    assert dialog.demographics_error.heightForWidth(
        dialog.demographics_error.width(),
    ) <= dialog.demographics_error.height()
    field = dialog.findChild(QLineEdit, "participant_custom-12_edit")
    assert dialog.focusWidget() is field
    viewport = dialog.demographics_scroll.viewport()
    assert viewport.rect().contains(field.mapTo(viewport, field.rect().center()))
    _assert_visible_children_within_parent(dialog.demographics_scroll.widget())
    assert dialog.rect().contains(dialog.button_box.geometry())

    field.setText("Last answer")
    assert dialog.demographics_error.isHidden()
    dialog.accept()
    assert dialog.result() == int(dialog.DialogCode.Accepted)


def test_form_collects_paragraph_checkboxes_scale_rating_date_and_time(qtbot):
    questions = [
        DemographicsQuestion(id="notes", prompt="Notes", kind="paragraph"),
        DemographicsQuestion(
            id="languages", prompt="Languages spoken", kind="checkboxes",
            options=["English", "French"], allow_other=True,
        ),
        DemographicsQuestion(
            id="ease", prompt="How easy was it?", kind="scale", scale_min=0, scale_max=7,
            scale_min_label="Very difficult", scale_max_label="Very easy",
        ),
        DemographicsQuestion(id="comfort", prompt="Comfort", kind="rating", scale_max=7),
        DemographicsQuestion(id="visit-date", prompt="Visit date", kind="date"),
        DemographicsQuestion(id="visit-time", prompt="Visit time", kind="time", required=False),
    ]
    dialog = ParticipantNumberDialog(demographics_questions=questions)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    assert dialog.size().toTuple() == (600, 360)
    assert dialog.demographics_scroll.horizontalScrollBar().maximum() == 0
    _assert_visible_children_within_parent(dialog.demographics_scroll.widget())
    assert dialog.rect().contains(dialog.button_box.geometry())

    dialog.participant_number_edit.setText("0015")
    dialog.findChild(QPlainTextEdit, "participant_notes_paragraph").setPlainText("Line 1\nLine 2")
    other_option = dialog.findChild(QCheckBox, "participant_languages_other_option")
    other_edit = dialog.findChild(QLineEdit, "participant_languages_other_edit")
    assert not other_edit.isEnabled()
    dialog.findChild(QCheckBox, "participant_languages_option_0").setChecked(True)
    other_option.setChecked(True)
    assert other_edit.isEnabled()
    other_edit.setText("Polish")
    scale = dialog.findChild(QComboBox, "participant_ease_combo")
    assert scale.itemText(scale.findData(0)) == "0 — Very difficult"
    assert scale.itemText(scale.findData(7)) == "7 — Very easy"
    scale.setCurrentIndex(scale.findData(0))
    rating = dialog.findChild(QComboBox, "participant_comfort_combo")
    rating.setCurrentIndex(rating.findData(6))

    date = dialog.findChild(QLineEdit, "participant_visit-date_edit")
    time = dialog.findChild(QLineEdit, "participant_visit-time_edit")
    assert date.text() == time.text() == ""
    date.setText("2026-02-30")
    dialog.accept()
    assert dialog.result() != int(dialog.DialogCode.Accepted)
    assert dialog.demographics_error.isVisible()
    date.setText("2026-11-06")
    dialog.accept()
    assert dialog.result() == int(dialog.DialogCode.Accepted)
    assert [answer.answer for answer in dialog.participant_metadata.demographics_answers] == [
        "Line 1\nLine 2", ["English", "Polish"], 0, 6, "2026-11-06", None,
    ]


def test_preview_uses_real_validation_without_accepting_a_participant(qtbot):
    dialog = ParticipantNumberDialog(
        demographics_questions=[
            DemographicsQuestion(
                id="choice", prompt="Preferred method", kind="choice",
                options=["Email", "Telephone"], required=False, allow_other=True,
            ),
            DemographicsQuestion(id="time", prompt="Best time", kind="time"),
        ],
        preview=True,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    assert dialog.size().toTuple() == (600, 360)
    assert dialog.windowTitle() == "Demographics Preview"
    assert dialog.participant_number_edit.isHidden()
    assert dialog.manual_removed_electrodes_edit.isHidden()
    _assert_visible_children_within_parent(dialog)

    check = dialog.findChild(QPushButton, "demographics_preview_check_button")
    time = dialog.findChild(QLineEdit, "participant_time_edit")
    check.click()
    assert "Best time" in dialog.demographics_error.text()
    time.setText("23:50")
    other = dialog.findChild(QRadioButton, "participant_choice_other_option")
    other.click()
    check.click()
    assert dialog.demographics_error.text() == "Enter the other answer."
    assert dialog.isVisible()

    other_text = dialog.findChild(QLineEdit, "participant_choice_other_edit")
    other_text.setText("x" * 2_001)
    check.click()
    assert "2,000 characters" in dialog.demographics_error.text()
    assert len(other_text.text()) == 2_001

    clear = dialog.findChild(QPushButton, "participant_choice_clear")
    assert clear.isEnabled()
    clear.click()
    assert not other.isChecked()
    check.click()
    assert dialog.demographics_error.text() == "Responses are valid."
    assert dialog.result() != int(dialog.DialogCode.Accepted)
    assert dialog.isVisible()
    assert [answer.answer for answer in dialog.participant_metadata.demographics_answers] == [
        None, "23:50",
    ]


def test_background_color_control_offers_presets_and_custom_color(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Runtime Background Presets")

    assert (
        window.setup_dashboard_page.project_overview_editor.findChild(
            QWidget, "background_color_edit"
        )
        is None
    )

    runtime_background_combo = window.run_page.findChild(
        QComboBox, "runtime_background_color_combo"
    )
    assert runtime_background_combo is not None
    assert runtime_background_combo.count() == 4
    assert runtime_background_combo.itemText(3) == "Custom…"
    assert runtime_background_combo.itemText(0) == "Black"
    assert runtime_background_combo.itemData(0) == "#000000"
    assert runtime_background_combo.itemText(1) == "Dark Gray"
    assert runtime_background_combo.itemData(1) == "#101010"
    assert runtime_background_combo.itemText(2) == "Neutral Gray"
    assert runtime_background_combo.itemData(2) == "#808080"
    assert runtime_background_combo.currentText() == "Black"

    scope_label = window.run_page.findChild(QLabel, "runtime_background_scope_label")
    assert scope_label is not None
    assert scope_label.text() == "Used during FPVS image presentation."


def test_run_page_refresh_preserves_custom_background_without_marking_dirty(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    scaffold = create_project(tmp_path, "Legacy Background Migration")
    project_file_path = scaffold.project_root / "project.json"
    legacy_project = load_project_file(project_file_path)
    assert legacy_project.settings.display.background_color == "#000000"
    legacy_display_settings = legacy_project.settings.display.model_copy(
        update={"background_color": "#123456"}
    )
    legacy_settings = legacy_project.settings.model_copy(
        update={"display": legacy_display_settings}
    )
    save_project_file(
        legacy_project.model_copy(update={"settings": legacy_settings}),
        project_file_path,
    )
    assert load_project_file(project_file_path).settings.display.background_color == "#123456"

    document = controller.open_project(scaffold.project_root)
    assert document is not None
    assert controller.main_window is not None
    qtbot.addWidget(controller.main_window)
    window = controller.main_window

    assert window.document.project.settings.display.background_color == "#123456"
    assert window._setup_wizard_page is None

    run_page = window.run_page

    assert window.document.project.settings.display.background_color == "#123456"
    assert window.document.dirty is False
    assert run_page.runtime_background_color_combo.currentText() == "#123456"


def test_run_page_readiness_and_launch_feedback_is_updated_on_launch(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Home Status Project")
    run_readiness_list = window.run_page.findChild(QListWidget, "run_readiness_checklist")
    run_launch_button = window.run_page.findChild(QPushButton, "launch_session_button")
    run_status_label = window.run_page.findChild(QLabel, "run_readiness_badge")
    assert run_readiness_list is not None
    assert run_launch_button is not None
    assert run_status_label is not None
    readiness_text = _list_widget_text(run_readiness_list)
    assert "[OK]" not in readiness_text
    assert "[TODO]" not in readiness_text
    assert readiness_text == ""
    assert window.run_page.readiness_summary_value.text() == "Add at least one condition."
    assert "display and timing checks" in run_launch_button.toolTip().lower()
    assert run_status_label.text()

    _prepare_compile_ready_project(window, tmp_path / "home-status-preflight")

    captures: dict[str, object] = {}
    monkeypatch.setattr(
        run_page, "_show_runtime_error_dialog",
        lambda parent, title, error: pytest.fail(f"{title} {error}"),
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QMessageBox.information",
        lambda *args, **kwargs: QMessageBox.StandardButton.Ok,
    )
    monkeypatch.setattr("fpvs_studio.gui.run_page.ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr(window.run_page, "_prompt_participant_number", lambda: "7")

    def _fake_launch(
        project_root, session_plan, participant_number, launch_settings,
        participant_session_number=None, engine_factory=None,
    ):
        captures["project_root"] = project_root
        captures["session_id"] = session_plan.session_id
        captures["participant_number"] = participant_number
        return SessionExecutionSummary(
            project_id=session_plan.project_id,
            session_id=session_plan.session_id,
            engine_name="stub",
            run_mode=RunMode.SESSION,
            participant_number=participant_number,
            total_condition_count=session_plan.total_runs,
            completed_condition_count=session_plan.total_runs,
            output_dir=f"runs/{session_plan.session_id}",
        )

    monkeypatch.setattr("fpvs_studio.gui.document.launch_session", _fake_launch)

    window.run_page.launch_session()

    assert window.home_page.findChild(QListWidget, "home_readiness_checklist") is None
    assert window.home_page.findChild(QListWidget, "home_recent_activity_list") is None
    assert window.home_page.findChild(QGroupBox, "home_preflight_card") is None

    qtbot.waitUntil(
        lambda: (
            "status: runtime launch completed"
            in window.run_page.summary_text.toPlainText().lower()
        ),
    )
    assert captures["project_root"] == window.document.project_root


@pytest.mark.parametrize("size", [(960, 640), (1120, 720)])
@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"], ids=["light", "dark"])
def test_run_controls_and_session_details_fit(
    qtbot, controller, tmp_path, monkeypatch, size, background,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Run Layout")
    page = run_page.RunPage(document)
    qtbot.addWidget(page)
    page.setPalette(QPalette(QColor(background)))
    apply_studio_theme(page)
    page.resize(*size)
    page.show()
    _prepare_compile_ready_project(window, tmp_path / "run-layout")
    page.refresh()
    QApplication.processEvents()

    assert page.size().toTuple() == size
    assert page.launch_button.y() < page.compile_button.y()
    card = page.runtime_settings_editor.card
    assert card is not None and card.subtitle_label is None
    assert card.title_label.y() <= card.card_layout.contentsMargins().top() + 2
    title = page.shell.title_label
    workspace = page.shell.content_frame
    assert title.property("studioTextRole") == "pageTitle"
    assert title.alignment() & Qt.AlignmentFlag.AlignLeft
    assert title.mapTo(page, title.rect().topLeft()).x() == workspace.mapTo(
        page, workspace.rect().topLeft(),
    ).x()
    assert page.readiness_badge.property("statusPresentation") == "inline"
    assert page.readiness_badge.contentsRect().width() >= (
        page.readiness_badge.fontMetrics().horizontalAdvance(page.readiness_badge.text())
    )
    for section in (
        card,
        page.launch_button.parentWidget(),
        page.summary_text.parentWidget(),
        page.readiness_checklist.parentWidget(),
    ):
        assert section.property("sectionCard") == "false"
    scope_label = page.runtime_background_scope_label
    assert scope_label.isVisible()
    assert scope_label.contentsRect().width() >= scope_label.fontMetrics().horizontalAdvance(
        scope_label.text(),
    )
    assert page.readiness_checklist.focusPolicy() == Qt.FocusPolicy.StrongFocus
    assert page.readiness_checklist.accessibleName() == "Launch readiness checks"
    assert not page.readiness_summary_value.isVisible()
    assert page.summary_text.accessibleName() == "Session details"
    assert page.summary_text.placeholderText() == "No session preview yet."
    _assert_visible_children_within_parent(page, allow_scroll_content=True)
    for button in (page.launch_button, page.compile_button):
        assert button.width() >= button.fontMetrics().horizontalAdvance(button.text())

    page.compile_button.click()
    assert "Session ID:" in page.summary_text.toPlainText()
    assert "Block 1:" in page.summary_text.toPlainText()

    copied_paths: list[str] = []
    clipboard = SimpleNamespace(setText=copied_paths.append)
    monkeypatch.setattr(QApplication, "clipboard", lambda: clipboard)
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: QMessageBox.StandardButton.Ok)
    plan = document.compile_session(refresh_hz=60.0)
    output_dir = "runs/Detailed participant session results"
    summary = build_successful_session_summary(
        plan, participant_number="0007", output_dir=output_dir,
    )
    page._apply_launch_summary(plan, "0007", summary)
    QApplication.processEvents()

    button = page.copy_run_folder_button
    assert button.isVisible()
    assert button.text() == "Copy Folder Path"
    initial_geometry = button.geometry()
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()

    assert copied_paths == [output_dir]
    assert button.text() == "Copied"
    assert button.geometry() == initial_geometry
    assert button.width() >= button.fontMetrics().horizontalAdvance(button.text())
    _assert_visible_children_within_parent(page, allow_scroll_content=True)

    next_output = "runs/Another participant session"
    page._apply_launch_summary(plan, "0007", summary.model_copy(update={"output_dir": next_output}))
    assert button.text() == "Copy Folder Path"
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert copied_paths == [output_dir, next_output]


def test_run_page_launch_uses_fixed_current_runtime_defaults(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Fixed Runtime Defaults")
    _prepare_compile_ready_project(window, tmp_path / "fixed-runtime-defaults")
    monkeypatch.setattr(
        "fpvs_studio.gui.document.create_engine",
        lambda engine_name: {"engine_name": engine_name},
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.document.preflight_session_plan",
        lambda project_root, session_plan, engine: None,
    )
    monkeypatch.setattr("fpvs_studio.gui.run_page.ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr(
        window.run_page,
        "_prompt_participant_number",
        lambda: ParticipantLaunchDetails(
            participant_number="7",
            participant_metadata=ParticipantMetadata(
                age=71,
                sex="Female",
                handedness="Right handed",
                colorblind=True,
            ),
        ),
    )
    monkeypatch.setattr(window.run_page, "_on_launch_succeeded", lambda result: None)
    captures: dict[str, object] = {}

    def _capture_launch(session_plan, **kwargs):
        captures["session_id"] = session_plan.session_id
        captures.update(kwargs)
        return object()

    monkeypatch.setattr(window.document, "launch_compiled_session", _capture_launch)

    window.run_page.launch_session()

    assert captures["participant_number"] == "7"
    assert captures["participant_metadata"] == ParticipantMetadata(
        age=71,
        sex="Female",
        handedness="Right handed",
        colorblind=True,
    )
    assert captures["display_index"] is None
    assert captures["fullscreen"] is True
    assert window.run_page.findChild(QWidget, "display_index_edit") is None
    assert window.run_page.findChild(QWidget, "engine_name_value") is None


@pytest.mark.parametrize("size", [(520, 240), (640, 260)])
@pytest.mark.parametrize("dark", [False, True])
def test_recording_reminder_requires_confirmed_and_fits(
    qtbot, size, dark,
) -> None:
    dialog = BioSemiRecordingConfirmationDialog()
    qtbot.addWidget(dialog)
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#202124" if dark else "#f4f7fb"))
    dialog.setPalette(palette)
    dialog.resize(*size)
    dialog.show()
    QApplication.processEvents()

    prompt = dialog.findChild(QLabel, "biosemi_recording_confirmation_prompt")
    confirmation_edit = dialog.findChild(QLineEdit, "biosemi_recording_confirmation_edit")
    button_box = dialog.findChild(
        QDialogButtonBox,
        "biosemi_recording_confirmation_button_box",
    )
    assert prompt is not None
    assert confirmation_edit is not None
    assert button_box is not None
    continue_button = button_box.button(QDialogButtonBox.StandardButton.Ok)
    assert continue_button is not None
    assert continue_button.text() == "Continue"
    assert continue_button.isEnabled() is False
    assert dialog.windowTitle() == "Recording Reminder"
    assert prompt.text() == (
        "Please ensure that you've started recording EEG data before continuing. "
        "Type 'Confirmed' to continue."
    )
    assert confirmation_edit.placeholderText() == "Type Confirmed to continue"
    _assert_visible_children_within_parent(dialog)
    required_text = prompt.fontMetrics().boundingRect(
        QRect(0, 0, prompt.width(), 10000), Qt.TextFlag.TextWordWrap, prompt.text(),
    )
    assert prompt.height() >= required_text.height()

    for invalid in ("", "con", "Confirm", "confirmed!"):
        confirmation_edit.setText(invalid)
        assert continue_button.isEnabled() is False
        dialog.accept()
        assert dialog.isVisible()

    for valid in ("Confirmed", "confirmed", " CONFIRMED "):
        confirmation_edit.setText(valid)
        assert continue_button.isEnabled() is True
    qtbot.mouseClick(continue_button, Qt.MouseButton.LeftButton)
    assert dialog.result() == dialog.DialogCode.Accepted


@pytest.mark.parametrize("size", [(480, 200), (520, 210)])
@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize(
    ("uses_usb", "uses_recorder_2"), [(False, True), (True, True), (True, False)],
)
def test_brainvision_recording_reminder_copy_actions_and_fit(
    qtbot, qapp, request, size, dark, uses_usb, uses_recorder_2,
):
    hints = qapp.styleHints()
    original_scheme = hints.colorScheme()
    request.addfinalizer(lambda: hints.setColorScheme(original_scheme))
    hints.setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
    dialog = BrainVisionRecordingReminderDialog(
        uses_usb=uses_usb, uses_recorder_2=uses_recorder_2,
    )
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    QApplication.processEvents()

    assert dialog.isModal()
    assert (dialog.width(), dialog.height()) == size
    assert dialog.windowTitle() == "Confirm BrainVision markers"
    assert dialog.cancel_button.isDefault()
    assert dialog.continue_button.text() == "Confirm and continue"
    prompt = dialog.prompt_label
    assert "mark the start of each trigger pulse" in prompt.text()
    assert ("BrainVision Recorder 2" in prompt.text()) is uses_recorder_2
    note = dialog.recording_note
    assert "Start saving the EEG recording" in note.text()
    assert ("free the COM port" in note.text()) is uses_usb
    assert run_page._BRAINVISION_TRIGGER_GUIDE in dialog.guide_link.text()
    assert dialog.guide_link.openExternalLinks()
    link_flags = dialog.guide_link.textInteractionFlags()
    assert link_flags & Qt.TextInteractionFlag.LinksAccessibleByKeyboard
    assert prompt.height() >= prompt.heightForWidth(prompt.width())
    assert note.height() >= note.heightForWidth(note.width())
    for button in (dialog.cancel_button, dialog.continue_button):
        assert button.width() >= button.sizeHint().width()
    _assert_visible_children_within_parent(dialog)

    qtbot.keyClick(dialog, Qt.Key.Key_Escape)
    assert not dialog.isVisible()
    assert dialog.result() == dialog.DialogCode.Rejected
    dialog.show()
    qtbot.mouseClick(dialog.continue_button, Qt.MouseButton.LeftButton)
    assert dialog.result() == dialog.DialogCode.Accepted


@pytest.mark.parametrize("surface", ["home", "run"])
@pytest.mark.parametrize(
    ("backend", "amplifier", "test_mode", "accepted"),
    [
        ("brainproducts_triggerbox", "actichamp", False, True),
        ("brainproducts_triggerbox", "actichamp", False, False),
        ("brainproducts_parallel", "actichamp", False, True),
        ("brainproducts_parallel", "actichamp", False, False),
        ("brainproducts_triggerbox", "liveamp", False, True),
        ("brainproducts_triggerbox", "actichamp", True, False),
    ],
)
def test_brainvision_reminder_gates_launch_on_both_surfaces(
    qtbot, controller, tmp_path, monkeypatch, surface, backend, amplifier, test_mode, accepted,
):
    for module in (document_runtime, main_window, run_page):
        set_module_platform(monkeypatch, module, "win32")
    document, window = _open_created_project(controller, qtbot, tmp_path, "BrainVision recording")
    _prepare_compile_ready_project(window, tmp_path / "brainvision-assets")
    qtbot.waitUntil(lambda: window._session_seed_ready)
    configuration = {
        "recording_backend": backend,
        "brainproducts_amplifier": amplifier,
        "brainproducts_sampling_rate_hz": 500,
    }
    if backend == "brainproducts_parallel":
        configuration["brainproducts_parallel_address"] = 0x378
    document.set_recording_configuration(configuration)
    document.set_experiment_test_mode_enabled(test_mode)
    page = window if surface == "home" else window.run_page
    events = []
    monkeypatch.setattr(main_window, "ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr(run_page, "ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr(document, "next_participant_session_number", lambda _number: 1)
    monkeypatch.setattr(
        page, "_collect_launch_participant_details",
        lambda: ParticipantLaunchDetails(participant_number="0" if test_mode else "0007"),
    )

    def confirm(dialog):
        events.append("reminder")
        assert ("COM port" in dialog.recording_note.text()) == (
            backend == "brainproducts_triggerbox"
        )
        assert ("BrainVision Recorder 2" in dialog.prompt_label.text()) == (
            amplifier == "actichamp"
        )
        return int(dialog.DialogCode.Accepted if accepted else dialog.DialogCode.Rejected)

    def launch(plan, **kwargs):
        events.append("launch")
        return SessionExecutionSummary(
            project_id=plan.project_id, session_id=plan.session_id,
            engine_name="stub", run_mode=RunMode.SESSION,
            participant_number=kwargs["participant_number"],
            participant_session_number=kwargs["participant_session_number"],
            total_condition_count=plan.total_runs, completed_condition_count=plan.total_runs,
        )

    monkeypatch.setattr(BrainVisionRecordingReminderDialog, "exec", confirm)
    monkeypatch.setattr(document, "launch_compiled_session", launch)
    page.launch_session()
    if test_mode:
        expected_events = ["launch"]
    elif accepted:
        expected_events = ["reminder", "launch"]
    else:
        expected_events = ["reminder"]
    qtbot.waitUntil(lambda: events == expected_events)
    qtbot.waitUntil(lambda: not window.is_launch_busy())


@pytest.mark.parametrize("platform_name", ["win32", "darwin"])
def test_test_mode_launch_confirmation_requires_explicit_acknowledgement(
    qtbot, monkeypatch, platform_name,
) -> None:
    set_module_platform(monkeypatch, run_page, platform_name)
    long_condition_name = (
        "Word Recognition With Pre-Task Encoding and a Deliberately Long Display Name"
    )
    dialog = TestModeLaunchConfirmationDialog(
        conditions=(
            ("faces", "Faces"),
            ("word-recognition", long_condition_name),
        )
    )
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(dialog.isVisible)

    prompt = dialog.findChild(QLabel, "test_mode_launch_confirmation_prompt")
    condition_combo = dialog.findChild(QComboBox, "test_mode_condition_combo")
    acknowledgement = dialog.findChild(
        QCheckBox,
        "test_mode_launch_acknowledgement_checkbox",
    )
    button_box = dialog.findChild(
        QDialogButtonBox,
        "test_mode_launch_confirmation_button_box",
    )
    assert prompt is not None
    assert condition_combo is not None
    assert acknowledgement is not None
    assert button_box is not None
    launch_button = button_box.button(QDialogButtonBox.StandardButton.Ok)
    assert launch_button is not None
    assert dialog.size().width() == 700
    assert dialog.size().height() == 380
    assert dialog.windowTitle() == "Confirm Experiment Test Launch"
    if platform_name == "darwin":
        assert "checks display refresh" in prompt.text()
        assert "without capturing the display" in prompt.text()
        assert "input is limited to the experiment window" in prompt.text()
        assert "not acquisition-qualified" in prompt.text()
        assert "Escape to abort" in prompt.text()
        assert "Command+Tab can return to Studio" in prompt.text()
    else:
        assert "Serial-port validation" in prompt.text()
        assert "participant information collection" in prompt.text()
        assert "connected-display refresh verification" in prompt.text()
        assert "disabled" in prompt.text()
    assert "reserved test ID 0" in prompt.text()
    assert "runtime timing QC" in prompt.text()
    assert condition_combo.count() == 3
    assert "All conditions" in condition_combo.currentText()
    assert dialog.selected_condition_ids is None
    assert launch_button.text() == "Launch Test"
    assert launch_button.isEnabled() is False
    assert acknowledgement.width() >= acknowledgement.fontMetrics().horizontalAdvance(
        acknowledgement.text()
    )
    assert prompt.wordWrap()
    required_text = prompt.fontMetrics().boundingRect(
        QRect(0, 0, prompt.contentsRect().width(), 10000),
        Qt.TextFlag.TextWordWrap,
        prompt.text(),
    )
    assert prompt.contentsRect().height() >= required_text.height()
    _assert_visible_children_within_parent(dialog)

    condition_combo.setCurrentIndex(2)
    QApplication.processEvents()

    assert dialog.selected_condition_ids == ("word-recognition",)
    assert long_condition_name in condition_combo.currentText()
    assert condition_combo.toolTip() == condition_combo.currentText()
    _assert_visible_children_within_parent(dialog)

    acknowledgement.setChecked(True)

    assert launch_button.isEnabled() is True


def test_run_page_test_mode_confirmation_returns_selected_scope_or_cancel(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Test Scope Prompt")
    window.document.create_condition(name="Faces")
    selected_condition_id = window.document.create_condition(name="Word Recognition")

    def _accept_selected(dialog: TestModeLaunchConfirmationDialog) -> int:
        selected_index = dialog.condition_combo.findData(selected_condition_id)
        assert selected_index > 0
        dialog.condition_combo.setCurrentIndex(selected_index)
        return int(dialog.DialogCode.Accepted)

    monkeypatch.setattr(TestModeLaunchConfirmationDialog, "exec", _accept_selected)

    selection = window.run_page._confirm_test_mode_launch()

    assert selection == TestModeLaunchSelection(
        selected_condition_ids=(selected_condition_id,)
    )

    monkeypatch.setattr(
        TestModeLaunchConfirmationDialog,
        "exec",
        lambda dialog: int(dialog.DialogCode.Rejected),
    )

    assert window.run_page._confirm_test_mode_launch() is None


def test_run_page_test_mode_skips_participant_collection_and_uses_reserved_id(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Test Mode Launch")
    # Allow the queued project handoff to register the window with the launch gate.
    qtbot.waitUntil(lambda: not controller.welcome_window.isVisible())
    _prepare_compile_ready_project(window, tmp_path / "test-mode-launch-first")
    _prepare_compile_ready_project(window, tmp_path / "test-mode-launch-second")
    selected = window.document.ordered_conditions()[1]
    selected_condition_id = selected.condition_id
    window.document.set_experiment_test_mode_enabled(True)
    monkeypatch.setattr("fpvs_studio.gui.run_page.ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr(
        window.run_page,
        "_confirm_test_mode_launch",
        lambda: TestModeLaunchSelection(
            selected_condition_ids=(selected_condition_id,)
        ),
    )
    monkeypatch.setattr(
        window.run_page,
        "_prompt_participant_number",
        lambda: (_ for _ in ()).throw(
            AssertionError("Participant dialog must not open in Experiment Test Mode")
        ),
    )
    monkeypatch.setattr(
        window.run_page,
        "_confirm_biosemi_recording_started",
        lambda: (_ for _ in ()).throw(
            AssertionError("BioSemi confirmation must not open in Experiment Test Mode")
        ),
    )
    monkeypatch.setattr(window.document, "preflight_compiled_session", lambda _plan: None)
    captures: dict[str, object] = {}

    def _capture_launch(session_plan, **kwargs):
        captures["session_plan"] = session_plan
        captures.update(kwargs)
        return SessionExecutionSummary(
            project_id=session_plan.project_id,
            session_id=session_plan.session_id,
            engine_name="stub",
            run_mode=RunMode.SESSION,
            participant_number=kwargs["participant_number"],
            total_condition_count=session_plan.total_runs,
            completed_condition_count=session_plan.total_runs,
        )

    monkeypatch.setattr(window.document, "launch_compiled_session", _capture_launch)

    pending = []
    monkeypatch.setattr(window, "_on_session_started", lambda _window, ready: pending.append(ready))
    window.run_page.launch_session()
    assert len(pending) == 1
    assert captures == {}
    pending[0]()

    assert captures["participant_number"] == TEST_MODE_PARTICIPANT_NUMBER
    assert captures["participant_metadata"] is None
    session_plan = captures["session_plan"]
    assert isinstance(session_plan, SessionPlan)
    assert session_plan.total_runs == selected.presentation_count == 1
    assert {
        entry.condition_id for entry in session_plan.ordered_entries()
    } == {selected_condition_id}
    assert all(
        block.condition_order == [selected_condition_id]
        for block in session_plan.blocks
    )
    assert window.document.project.manual_removed_electrodes == {}
    assert (
        "Launch Mode: Experiment Test (reserved ID 0)" in window.run_page.summary_text.toPlainText()
    )


def test_run_page_biosemi_confirmation_cancel_blocks_runtime_launch(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "BioSemi Cancel Project")
    _prepare_compile_ready_project(window, tmp_path / "biosemi-cancel")
    monkeypatch.setattr("fpvs_studio.gui.run_page.ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr(
        "fpvs_studio.gui.document.create_engine",
        lambda engine_name: {"engine_name": engine_name},
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.document.preflight_session_plan",
        lambda project_root, session_plan, engine: None,
    )
    monkeypatch.setattr(
        window.run_page,
        "_prompt_participant_number",
        lambda: ParticipantLaunchDetails(
            participant_number="7",
            participant_metadata=ParticipantMetadata(
                age=71,
                sex="Female",
                handedness="Right handed",
                colorblind=True,
            ),
            manual_removed_electrodes=(" ft7 ", "P9", "FT7"),
        ),
    )
    reminder_checks = []

    def _cancel_reminder():
        reminder_checks.append(True)
        return False

    monkeypatch.setattr(window.run_page, "_confirm_biosemi_recording_started", _cancel_reminder)

    def _unexpected_launch(*_args, **_kwargs):
        raise AssertionError("Runtime launch should not start when BioSemi check is cancelled")

    monkeypatch.setattr(window.document, "launch_compiled_session", _unexpected_launch)

    window.run_page.launch_session()

    assert reminder_checks == [True]
    assert window.run_page._active_participant_session_check is None
    assert window.run_page._active_launch_task is None
    assert "status: launch checks queued" in window.run_page.summary_text.toPlainText().lower()
    assert load_project_file(
        window.document.project_file_path
    ).manual_removed_electrodes == {"7": ["FT7", "P9"]}


def test_run_page_participant_prompt_cancel_does_not_add_electrode_entry(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Participant Cancel")
    _prepare_compile_ready_project(window, tmp_path / "participant-cancel")
    monkeypatch.setattr(window.run_page, "_prompt_participant_number", lambda: None)

    window.run_page.launch_session()

    assert window.run_page._active_launch_task is None
    assert load_project_file(
        window.document.project_file_path
    ).manual_removed_electrodes == {}


def test_run_page_compact_export_completion_points_to_results_workbook(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Compact Export Summary")
    _prepare_compile_ready_project(window, tmp_path / "compact-export-summary")
    session_plan = window.document.compile_session(refresh_hz=60.0)
    messages: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda _parent, _title, message: messages.append(message),
    )

    window.run_page._apply_launch_summary(
        session_plan,
        "0007",
        SessionExecutionSummary(
            project_id=session_plan.project_id,
            session_id=session_plan.session_id,
            engine_name="stub",
            run_mode=RunMode.SESSION,
            participant_number="0007",
            total_condition_count=session_plan.total_runs,
            completed_condition_count=session_plan.total_runs,
            output_dir=None,
        ),
    )

    summary_text = window.run_page.summary_text.toPlainText()
    open_folder_button = window.run_page.findChild(QPushButton, "run_open_folder_button")
    copy_folder_button = window.run_page.findChild(QPushButton, "run_copy_folder_button")

    assert "Results: logs/participant_summary.xlsx" in summary_text
    assert open_folder_button is not None
    assert copy_folder_button is not None
    assert open_folder_button.isHidden()
    assert copy_folder_button.isHidden()
    assert messages == [
        "The experiment finished. "
        "Choose View > Open Participant Results Workbook for demographics, "
        "fixation accuracy, reaction times and task answers."
    ]


def test_run_page_surfaces_blocking_resolution_mismatch_warning(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Resolution Warning")
    _prepare_compile_ready_project(window, tmp_path / "resolution-warning")
    monkeypatch.setattr(
        "fpvs_studio.gui.document.create_engine",
        lambda engine_name: {"engine_name": engine_name},
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.document.preflight_session_plan",
        lambda project_root, session_plan, engine: None,
    )
    monkeypatch.setattr("fpvs_studio.gui.run_page.ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr(window.run_page, "_prompt_participant_number", lambda: "7")
    warning_message = (
        "Warning: this project was configured to be run on a display with "
        "1920x1080 resolution, but this monitor is currently running at "
        "3440x1440 resolution."
    )
    captured_errors: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "fpvs_studio.gui.run_page._show_runtime_error_dialog",
        lambda parent, title, error: captured_errors.append((title, str(error))),
    )

    def _raise_resolution_warning(*_args, **_kwargs):
        raise RuntimeError(warning_message)

    monkeypatch.setattr(window.document, "launch_compiled_session", _raise_resolution_warning)

    window.run_page.launch_session()

    assert captured_errors == [("Launch Error", warning_message)]
    assert window.run_page._active_launch_task is None


@pytest.mark.parametrize("surface", ["home", "run"])
@pytest.mark.parametrize(
    ("next_number", "allow_repeat", "accept_repeat", "expected_number"),
    [(1, False, False, 1), (2, False, False, None),
     (2, True, True, 2), (3, True, False, None)],
)
def test_numbered_participant_sessions_gate_both_launch_surfaces(
    qtbot, controller, tmp_path, monkeypatch,
    surface, next_number, allow_repeat, accept_repeat, expected_number,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Repeat Participant Sessions")
    _prepare_compile_ready_project(window, tmp_path / "repeat-assets")
    window.document.update_allow_repeated_participant_sessions(allow_repeat)
    window.document.set_require_biosemi_recording_confirmation(False)
    qtbot.waitUntil(lambda: window._session_seed_ready)
    page = window if surface == "home" else window.run_page
    captures = []
    confirmations = []
    warnings = []
    monkeypatch.setattr("fpvs_studio.gui.main_window.ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr("fpvs_studio.gui.run_page.ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr(
        page, "_prompt_participant_number",
        lambda: ParticipantLaunchDetails(participant_number="00011"),
    )
    monkeypatch.setattr(
        window.document, "next_participant_session_number", lambda _pid: next_number,
    )
    monkeypatch.setattr(window.document, "preflight_compiled_session", lambda _plan: None)

    def _confirm(dialog):
        confirmations.append(dialog.start_button.text())
        return int(dialog.DialogCode.Accepted if accept_repeat else dialog.DialogCode.Rejected)

    def _launch(plan, **kwargs):
        captures.append(kwargs)
        return SessionExecutionSummary(
            project_id=plan.project_id, session_id=plan.session_id,
            engine_name="stub", run_mode=RunMode.SESSION,
            participant_number=kwargs["participant_number"],
            participant_session_number=kwargs["participant_session_number"],
            total_condition_count=plan.total_runs, completed_condition_count=plan.total_runs,
        )

    monkeypatch.setattr(ParticipantSessionConfirmationDialog, "exec", _confirm)
    monkeypatch.setattr(window.document, "launch_compiled_session", _launch)
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _parent, _title, text: warnings.append(text),
    )
    pending = []
    monkeypatch.setattr(window, "_on_session_started", lambda _window, ready: pending.append(ready))
    page.launch_session()

    assert page._active_participant_session_check is None
    assert captures == []
    if expected_number is None:
        assert pending == []
        assert window.document.project.manual_removed_electrodes == {}
    else:
        assert len(pending) == 1
        pending[0]()
        assert captures[0]["participant_number"] == "00011"
        assert captures[0]["participant_session_number"] == expected_number
        assert window.document.project.manual_removed_electrodes["00011"] == []
        summary = (
            window.statusBar().currentMessage() if surface == "home"
            else page.summary_text.toPlainText()
        )
        assert (f"Session {expected_number}" in summary
                or f"Participant Session: {expected_number}" in summary)
    assert confirmations == (
        [f"Start Session {next_number}"] if next_number > 1 and allow_repeat else []
    )
    if next_number > 1 and not allow_repeat:
        assert len(warnings) == 1
        assert "Setup > Project" in warnings[0]
        assert "Previous data is preserved" in warnings[0]


@pytest.mark.parametrize("session_number", [2, 123])
def test_repeat_session_confirmation_fits_minimum_size(qtbot, session_number) -> None:
    dialog = ParticipantSessionConfirmationDialog("00012345678901234567890", session_number)
    qtbot.addWidget(dialog)
    dialog.resize(600, 260)
    dialog.show()
    QApplication.processEvents()
    assert dialog.size().width() == 600
    assert dialog.size().height() == 260
    _assert_visible_children_within_parent(dialog)
    for label in (dialog.header.title_label, dialog.header.subtitle_label):
        assert label.heightForWidth(label.width()) <= label.height()
    assert dialog.start_button.width() >= dialog.start_button.sizeHint().width()
    assert "All previous session data will be preserved" in dialog.header.subtitle_label.text()


def test_participant_history_lookup_runs_off_gui_thread_and_finishes_before_confirmation(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    confirmed = []
    finished = []
    callback_threads = []

    def _lookup():
        callback_threads.append(QThread.currentThread())
        return 1

    check = ParticipantSessionCheckTask(
        parent_widget=parent, participant_number="0007", allow_repeated_sessions=False,
        callback=_lookup,
    )
    check.finished.connect(lambda: finished.append(True))
    check.confirmed.connect(lambda number: confirmed.append((number, bool(finished))))
    check.start()
    qtbot.waitUntil(lambda: bool(confirmed))
    assert callback_threads[0] is not QApplication.instance().thread()
    assert confirmed == [(1, True)]


@pytest.mark.parametrize("disposal_point", ["dialog", "finished", "confirmed"])
def test_participant_check_stops_when_callback_destroys_owner(qtbot, monkeypatch, disposal_point):
    container = QWidget()
    qtbot.addWidget(container)
    owner = QWidget(container)
    events = []

    def record(stage):
        events.append(stage)
        if stage == disposal_point:
            delete(owner)

    def confirm(_dialog):
        record("dialog")
        return int(ParticipantSessionConfirmationDialog.DialogCode.Accepted)

    monkeypatch.setattr(ParticipantSessionConfirmationDialog, "exec", confirm)
    check = ParticipantSessionCheckTask(
        parent_widget=owner, participant_number="0007", allow_repeated_sessions=True,
        callback=lambda: 2, task_factory=_ImmediateProgressTask,
    )
    # Like the real lifecycle-owned worker, the sender outlives the launch UI.
    check._task.setParent(container)
    check.finished.connect(lambda: record("finished"))
    check.confirmed.connect(lambda _number: record("confirmed"))
    check.start()
    stages = ["dialog", "finished", "confirmed"]
    assert events == stages[:stages.index(disposal_point) + 1]
    assert not isValid(check)


@pytest.mark.parametrize("surface", ["home", "run"])
@pytest.mark.parametrize("save_fails", [False, True])
def test_participant_launch_stops_if_owner_destroyed_during_save(
    qtbot, controller, tmp_path, monkeypatch, surface, save_fails,
):
    document = controller.create_project("Close During Participant Save", tmp_path)
    window = controller.main_window
    qtbot.waitUntil(lambda: window._session_seed_ready)
    page = window if surface == "home" else window.run_page

    def save():
        delete(window)
        if save_fails:
            raise OSError("Visit save interrupted")

    monkeypatch.setattr(document, "save", save)
    monkeypatch.setattr(document, "validate_recording_launch", lambda: "serial")
    monkeypatch.setattr(document, "prepare_participant_randomization",
                        lambda *_: pytest.fail("A closed window cannot continue launch"))
    monkeypatch.setattr(main_window, "_show_error_dialog",
                        lambda *_: pytest.fail("A closed window cannot display an error"))
    page._launch_participant_session(ParticipantLaunchDetails("0007"), 60.0, 1)
    assert not isValid(page)


@pytest.mark.parametrize("session_number", [1, 2])
def test_participant_history_completion_after_shutdown_only_cleans_up(
    qtbot, monkeypatch, session_number,
) -> None:
    parent = QWidget()
    qtbot.addWidget(parent)
    events = []
    tasks = []
    lifecycle = SimpleNamespace(is_shutting_down=False)

    class HeldProgressTask(_ImmediateProgressTask):
        def start(self):
            tasks.append(self)

    monkeypatch.setattr("fpvs_studio.gui.run_page.update_lifecycle", lambda: lifecycle)
    monkeypatch.setattr(
        ParticipantSessionConfirmationDialog, "exec",
        lambda _dialog: pytest.fail("Shutdown must not open a repeat-session confirmation"),
    )
    check = ParticipantSessionCheckTask(
        parent_widget=parent, participant_number="0007", allow_repeated_sessions=True,
        callback=lambda: session_number, task_factory=HeldProgressTask,
    )
    check.finished.connect(lambda: events.append("finished"))
    check.confirmed.connect(lambda number: events.append(("confirmed", number)))
    check.start()
    tasks[0].succeeded.emit(session_number)
    lifecycle.is_shutting_down = True
    tasks[0].finished.emit()
    assert events == ["finished"]


def test_participant_history_failure_stops_launch_and_restores_controls(
    qtbot, controller, tmp_path, monkeypatch,
):
    _, window = _open_created_project(controller, qtbot, tmp_path, "Unreadable Session History")
    _prepare_compile_ready_project(window, tmp_path / "history-error-assets")
    errors = []
    monkeypatch.setattr("fpvs_studio.gui.run_page.ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr(window.run_page, "_prompt_participant_number", lambda: "0007")

    def _fail(_pid):
        raise PermissionError("Session history cannot be read.")

    monkeypatch.setattr(window.document, "next_participant_session_number", _fail)
    monkeypatch.setattr(
        "fpvs_studio.gui.run_page._show_runtime_error_dialog",
        lambda _parent, title, error: errors.append((title, str(error))),
    )
    monkeypatch.setattr(
        window.document, "launch_compiled_session",
        lambda *_args, **_kwargs: pytest.fail("Unreadable history must stop launch"),
    )
    window.run_page.launch_session()
    assert errors == [("Launch Blocked", "Session history cannot be read.")]
    assert window.run_page._active_participant_session_check is None
    assert window.run_page.compile_button.isEnabled()



@pytest.mark.parametrize("surface", ["home", "run"])
def test_pending_participant_check_prevents_close_handoff_and_second_launch(
    qtbot, controller, tmp_path, monkeypatch, surface,
):
    _, window = _open_created_project(controller, qtbot, tmp_path, "Participant Check Lifecycle")
    _prepare_compile_ready_project(window, tmp_path / "check-lifecycle-assets")
    window.document.set_require_biosemi_recording_confirmation(False)
    qtbot.waitUntil(lambda: window._session_seed_ready)
    page = window if surface == "home" else window.run_page
    tasks = []
    handoffs = []

    class HeldProgressTask(_ImmediateProgressTask):
        def start(self):
            tasks.append(self)

    monkeypatch.setattr("fpvs_studio.gui.main_window.ProgressTask", HeldProgressTask)
    monkeypatch.setattr("fpvs_studio.gui.run_page.ProgressTask", HeldProgressTask)
    monkeypatch.setattr(
        page, "_prompt_participant_number",
        lambda: ParticipantLaunchDetails(participant_number="0007"),
    )
    monkeypatch.setattr(window, "_on_request_manage_projects", lambda: handoffs.append("manage"))
    monkeypatch.setattr(window, "_on_request_open_project", lambda: handoffs.append("open"))
    page.launch_session()
    assert window.is_launch_busy()
    assert not window.maybe_save_changes()
    assert not window.close()
    assert window.isVisible()
    window._request_open_project()
    window._request_manage_projects()
    window.launch_session()
    page.launch_session()
    assert len(tasks) == 1
    assert handoffs == []
    tasks[0].failed.emit(PermissionError("History unavailable"))
    tasks[0].finished.emit()
    assert not window.is_launch_busy()
    assert page._active_participant_session_check is None


def test_test_mode_rehearsal_validates_then_discards_every_answer(
    controller, qtbot, tmp_path, monkeypatch,
):
    document, window = _open_created_project(controller, qtbot, tmp_path, "Rehearsal")
    qtbot.waitUntil(lambda: not controller.welcome_window.isVisible())
    condition_id = document.create_condition(name="Chosen")
    document.update_demographics_questions([
        DemographicsQuestion(id="site", prompt="Study site"),
        document.project.demographics_questions[-1],
    ])
    document.set_experiment_test_mode_enabled(True)
    window.setup_wizard_page.demographics_setup_step.test_demographics_checkbox.click()
    original = document.project.model_copy(deep=True)
    attempts = []

    def confirm(dialog):
        assert dialog.launch_button.text() == "Continue to questionnaire"
        dialog.acknowledgement_checkbox.click()
        dialog.condition_combo.setCurrentIndex(dialog.condition_combo.findData(condition_id))
        dialog.launch_button.click()
        return dialog.result()

    def rehearse(dialog):
        dialog.show()
        QApplication.processEvents()
        assert dialog.participant_number_edit.isHidden()
        assert dialog.manual_removed_electrodes_edit.isHidden()
        launch = dialog.button_box.button(QDialogButtonBox.StandardButton.Ok)
        assert launch.text() == "Launch Test"
        field = dialog.findChild(QLineEdit, "participant_site_edit")
        colors = dialog.findChild(QComboBox, "participant_colorblind_combo")
        assert field.text() == "" and colors.currentData() is None
        launch.click()
        assert "Study site" in dialog.demographics_error.text()
        assert dialog.isVisible()
        field.setText("SYNTHETIC-REHEARSAL-ONLY")
        colors.setCurrentIndex(colors.findData(True))
        with pytest.raises(RuntimeError, match="Test Mode"):
            _ = dialog.participant_details
        if not attempts:
            qtbot.keyClick(dialog, Qt.Key.Key_Escape)
        else:
            launch.click()
        attempts.append(dialog.result())
        return dialog.result()

    monkeypatch.setattr(TestModeLaunchConfirmationDialog, "exec", confirm)
    monkeypatch.setattr(ParticipantNumberDialog, "exec", rehearse)
    monkeypatch.setattr(
        run_page, "collect_demographics",
        lambda *_args, **_kwargs: pytest.fail("Test answers must never become metadata"),
    )
    assert window._collect_launch_participant_details() is None
    for surface in (window, window.run_page):
        assert surface._collect_launch_participant_details() == ParticipantLaunchDetails(
            participant_number="0", selected_condition_ids=(condition_id,),
        )
    assert attempts == [0, 1, 1]
    assert document.project == original
    assert b"SYNTHETIC-REHEARSAL-ONLY" not in document.project_file_path.read_bytes()


def test_test_mode_skips_questions_by_default_on_cancel_and_for_empty_forms(
    controller, qtbot, tmp_path, monkeypatch,
):
    document, window = _open_created_project(controller, qtbot, tmp_path, "Test defaults")
    document.set_experiment_test_mode_enabled(True)
    monkeypatch.setattr(
        ParticipantNumberDialog, "exec", lambda _: pytest.fail("Unexpected questionnaire"),
    )
    monkeypatch.setattr(TestModeLaunchConfirmationDialog, "exec", lambda _: 1)
    expected = ParticipantLaunchDetails(participant_number="0")
    assert window._collect_launch_participant_details() == expected
    document.show_test_demographics = True
    monkeypatch.setattr(TestModeLaunchConfirmationDialog, "exec", lambda _: 0)
    assert window.run_page._collect_launch_participant_details() is None
    document.update_demographics_questions([])
    monkeypatch.setattr(TestModeLaunchConfirmationDialog, "exec", lambda _: 1)
    assert window.run_page._collect_launch_participant_details() == expected
