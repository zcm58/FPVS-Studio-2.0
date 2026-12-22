"""Focused GUI workflow tests split from the former layout dashboard suite."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QToolBar,
    QWidget,
)
from tests.gui.helpers import (
    _assert_visible_children_within_parent,
    _ImmediateProgressTask,
    _open_created_project,
    _prepare_compile_ready_project,
)

from fpvs_studio.core.demographics import DemographicsQuestion
from fpvs_studio.core.enums import ExperimentCategory, RunMode
from fpvs_studio.core.execution import SessionExecutionSummary
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.home_page import HomePage
from fpvs_studio.gui.run_page import (
    TEST_MODE_PARTICIPANT_NUMBER,
    ParticipantLaunchDetails,
    ParticipantNumberDialog,
    TestModeLaunchConfirmationDialog,
    TestModeLaunchSelection,
)
from fpvs_studio.gui.settings_dialog import AppSettingsDialog


def _assert_button_contents_fit(button: QPushButton) -> None:
    option = QStyleOptionButton()
    option.initFrom(button)
    option.text = button.text()
    option.icon = button.icon()
    option.iconSize = button.iconSize()

    contents = button.style().subElementRect(
        QStyle.SubElement.SE_PushButtonContents,
        option,
        button,
    )
    text_width = button.fontMetrics().horizontalAdvance(button.text())
    icon_width = button.iconSize().width() if not button.icon().isNull() else 0
    icon_height = button.iconSize().height() if not button.icon().isNull() else 0
    required_width = text_width + icon_width + (8 if icon_width else 0)
    required_height = max(button.fontMetrics().height(), icon_height)

    assert button.height() >= button.minimumHeight()
    assert contents.width() >= required_width
    assert contents.height() >= required_height
    assert button.rect().contains(contents)


@pytest.mark.parametrize("activation", ["mouse", "return", "keypad-enter"])
def test_home_recording_link_opens_recording_and_menu_still_opens_general(
    qtbot, controller, tmp_path, monkeypatch, activation,
):
    reports = SimpleNamespace(
        enabled=False, status="Reporting disabled for this test.", busy=False,
        changed=Mock(), configure=lambda _enabled: None,
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.crash_report_controller.crash_report_controller", lambda: reports,
    )
    opened_categories = []

    def inspect_settings(dialog):
        qtbot.addWidget(dialog)
        dialog.show()
        QApplication.processEvents()
        category = dialog.navigation.currentItem().text()
        opened_categories.append(category)
        assert dialog.page_title.text() == category
        assert dialog.pages.currentIndex() == dialog.navigation.currentRow()
        if category == "Recording":
            assert dialog.recording_editor.backend_combo.isVisible()
            assert dialog.apply_recording_button.isVisible()
            assert dialog.apply_recording_button.isEnabled()
        dialog.close()
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(AppSettingsDialog, "exec", inspect_settings)
    _, window = _open_created_project(controller, qtbot, tmp_path, "Recording navigation")
    window.resize(1120, 720)
    window.show()
    QApplication.processEvents()
    link = window.home_page.recording_summary
    if activation == "mouse":
        qtbot.mouseClick(link, Qt.MouseButton.LeftButton, pos=link.rect().center())
    else:
        link.setFocus(Qt.FocusReason.TabFocusReason)
        if activation == "return":
            qtbot.keyClick(link, Qt.Key.Key_Return)
        else:
            qtbot.keyClick(link, Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
    assert opened_categories == ["Recording"]

    window.settings_action.trigger()
    assert opened_categories == ["Recording", "General"]


def test_home_recording_link_obeys_disabled_settings_and_launch_busy_guards(
    qtbot, controller, tmp_path, monkeypatch,
):
    opened = Mock()
    monkeypatch.setattr(controller, "show_settings_dialog", opened)
    _, window = _open_created_project(controller, qtbot, tmp_path, "Recording navigation guards")
    link = window.home_page.recording_summary

    window.settings_action.setEnabled(False)
    assert not link.isEnabled()
    link.linkActivated.emit("recording-settings")
    opened.assert_not_called()

    window.settings_action.setEnabled(True)
    assert link.isEnabled()
    monkeypatch.setattr(window, "is_launch_busy", lambda: True)
    link.linkActivated.emit("recording-settings")
    opened.assert_not_called()

    monkeypatch.setattr(window, "is_launch_busy", lambda: False)
    window._launch_after_session_seed_ready = True
    link.linkActivated.emit("recording-settings")
    opened.assert_not_called()

    window._launch_after_session_seed_ready = False
    link.linkActivated.emit("recording-settings")
    opened.assert_called_once_with(initial_category="Recording")


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
@pytest.mark.parametrize("ready", [False, True])
@pytest.mark.parametrize("description", [
    "",
    "An authored description of the familiar object and unfamiliar category conditions "
    "that stays available in full without crowding the Home actions.",
])
def test_home_actions_fit_minimum_and_default_sizes_and_resize_back(
    qtbot, controller, tmp_path, monkeypatch, background, ready, description,
):
    long_blocker = (
        "Assign a target source to condition " + "familiar and unfamiliar exemplars " * 8
        if not ready and description else None
    )
    monkeypatch.setattr(HomePage, "_status_report", lambda _self: SimpleNamespace(
        badge_state="ready" if ready else "warning",
        status_label="Ready to Launch" if ready else "Setup Required",
        status_summary="" if ready else "Choose the image sources for every condition",
        readiness_items=(),
        first_blocker=long_blocker,
    ))
    document, window = _open_created_project(
        controller, qtbot, tmp_path,
        "Familiar objects and unfamiliar semantic category exemplars",
    )
    document.update_project_description(description)
    page = window.home_page
    page.setPalette(QPalette(QColor(background)))
    buttons = (
        page.new_project_button, page.import_project_button,
        page.open_project_button, page.edit_setup_button,
    )
    for size in ((760, 520), (1120, 720), (760, 520)):
        window.resize(*size)
        window.show()
        QApplication.processEvents()
        assert window.size().toTuple() == size
        assert page.current_project_subtitle.isVisible() is bool(description)
        if description:
            subtitle = page.current_project_subtitle
            width = subtitle.contentsRect().width()
            assert subtitle.text() == subtitle.fontMetrics().elidedText(
                description, Qt.TextElideMode.ElideRight, width,
            )
            assert subtitle.fontMetrics().horizontalAdvance(subtitle.text()) <= width
            assert subtitle.toolTip() == description
            assert subtitle.accessibleName() == description
        if long_blocker:
            blocker = page.launch_status_summary
            title = page.current_project_header
            blocker_origin = blocker.mapTo(page, blocker.rect().topLeft())
            title_origin = title.mapTo(page, title.rect().topLeft())
            assert blocker_origin.x() == title_origin.x()
            assert title_origin.y() + title.height() <= blocker_origin.y()
            width = blocker.contentsRect().width()
            assert blocker.text() == blocker.fontMetrics().elidedText(
                long_blocker, Qt.TextElideMode.ElideRight, width,
            )
            assert blocker.toolTip() == blocker.accessibleName() == long_blocker
        assert page.edit_setup_button.text() == ("Edit Setup" if ready else "Complete Setup")
        _assert_visible_children_within_parent(page)
        for button in (*buttons, page.launch_button):
            assert button.isVisible()
            _assert_button_contents_fit(button)
        row_tops = [button.mapTo(page, button.rect().topLeft()).y() for button in buttons]
        if size[0] == 760:
            assert row_tops[0] == row_tops[1] < row_tops[2] == row_tops[3]
        else:
            assert len(set(row_tops)) == 1
    assert document.project.meta.description == description
    assert page.current_project_header.toolTip() == document.project.meta.name


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_home_typical_project_name_stays_complete_at_minimum_size(
    qtbot, controller, tmp_path, background,
):
    document, window = _open_created_project(
        controller, qtbot, tmp_path, "Cognitive Load FPVS",
    )
    page = window.home_page
    page.setPalette(QPalette(QColor(background)))
    window.resize(760, 520)
    window.show()
    QApplication.processEvents()
    title = page.current_project_header
    assert title.text() == document.project.meta.name
    assert title.width() >= title.fontMetrics().horizontalAdvance(title.text())
    _assert_visible_children_within_parent(page)


def test_ab_home_shows_total_bursts_and_recall_tracking(qtbot, tmp_path: Path) -> None:
    document = ProjectDocument.create_new(
        parent_dir=tmp_path,
        project_name="Attentional Blink burst recall",
        experiment_category=ExperimentCategory.ATTENTIONAL_BLINK,
    )
    page = HomePage(document)
    qtbot.addWidget(page)
    page.resize(1120, 720)
    page.show()
    QApplication.processEvents()
    assert page.block_count_label.text() == "Bursts"
    assert page.block_count_value.text() == "72"
    assert page.accuracy_task_value.text() == "T1/T2 recall"
    assert page.fixation_task_value.text() == "Disabled"
    assert "24 bursts per SOA" in page.block_count_value.toolTip()
    document.project.settings.session.block_count = 20
    page.refresh()
    assert page.block_count_value.text() == "60"
    _assert_visible_children_within_parent(page)
    for label in (page.block_count_label, page.block_count_value, page.accuracy_task_value):
        assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_home_counts_exact_unequal_presentations(qtbot, tmp_path, background):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Unequal presentations")
    first = document.create_condition(name="Faces")
    second = document.create_condition(name="Objects")
    document.update_condition_timing(presentation_counts={first: 3, second: 2})
    page = HomePage(document)
    qtbot.addWidget(page)
    page.setPalette(QPalette(QColor(background)))
    page.resize(1120, 820)
    page.show()
    QApplication.processEvents()
    assert page.block_count_label.text() == "Presentations"
    assert page.block_count_value.text() == "5"
    _assert_visible_children_within_parent(page)
    for label in (page.block_count_label, page.block_count_value):
        assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())


def test_ready_project_reopens_to_home_launch_surface(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Ready Home Project")
    _prepare_compile_ready_project(window, tmp_path / "ready-home-assets")
    assert window.save_project() is True

    controller.open_project(window.document.project_root)
    assert controller.main_window is not None
    qtbot.addWidget(controller.main_window)

    reopened = controller.main_window
    assert reopened.main_stack.currentWidget() is reopened.home_page
    assert reopened.home_page.findChild(QPushButton, "home_launch_experiment_button") is not None


def test_ready_project_home_inherits_welcome_window_size(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Welcome Sized Home")
    _prepare_compile_ready_project(window, tmp_path / "welcome-sized-home-assets")
    assert window.save_project() is True
    project_root = window.document.project_root
    assert project_root is not None
    welcome = controller.welcome_window
    assert welcome is not None

    QApplication.processEvents()
    controller.show_welcome()
    QApplication.processEvents()
    assert welcome.isVisible()
    welcome.resize(1110, 700)
    QApplication.processEvents()
    welcome_size = welcome.size()

    controller.open_project(project_root)
    assert controller.main_window is not None
    qtbot.addWidget(controller.main_window)

    reopened = controller.main_window
    assert reopened.main_stack.currentWidget() is reopened.home_page
    assert reopened.isVisible()
    assert welcome.isVisible()
    assert reopened.size() == welcome_size
    QApplication.processEvents()
    qtbot.waitUntil(lambda: not welcome.isVisible())


def test_home_header_updates_when_project_name_changes(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Home Header Project")
    header_label = window.home_page.findChild(QLabel, "home_current_project_header")
    launch_panel = window.home_page.findChild(QWidget, "home_launch_panel")
    home_hero_container = window.home_page.findChild(QWidget, "home_hero_container")
    assert header_label is not None
    assert launch_panel is not None
    assert home_hero_container is not None
    assert header_label.parentWidget().parentWidget() is home_hero_container
    assert header_label.text() == "Home Header Project"

    window.setup_dashboard_page.project_overview_editor.project_name_edit.setText(
        "Renamed Header Project"
    )
    window.setup_dashboard_page.project_overview_editor.project_name_edit.editingFinished.emit()

    qtbot.waitUntil(lambda: header_label.text() == "Renamed Header Project")
    assert window.document.project.meta.name == "Renamed Header Project"


def test_home_open_defers_setup_and_utility_pages_until_requested(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Lazy Home Project")

    assert window.main_stack.currentWidget() is window.home_page
    assert window._setup_wizard_page is None
    assert window._image_resizer_page is None
    assert window._bundle_export_processing_page is None
    assert window._bundle_import_processing_page is None
    assert window.main_stack.count() == 1

    complete_setup_button = window.home_page.findChild(QPushButton, "home_edit_setup_button")
    assert complete_setup_button is not None

    qtbot.mouseClick(complete_setup_button, Qt.MouseButton.LeftButton)

    assert window._setup_wizard_page is not None
    assert window.main_stack.currentWidget() is window.setup_wizard_page
    assert window._image_resizer_page is None


@pytest.mark.parametrize("closed", [False, True])
@pytest.mark.parametrize("shutting_down", [False, True])
def test_queued_home_launch_checks_window_and_shutdown_at_dispatch(
    qtbot, controller, tmp_path, monkeypatch, closed, shutting_down,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Queued Home Launch")
    qtbot.waitUntil(lambda: window._session_seed_ready)
    launches = []
    dispatched = []
    monkeypatch.setattr(window, "launch_session", lambda: launches.append(True))
    monkeypatch.setattr(window, "maybe_save_changes", lambda: True)
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.update_lifecycle",
        lambda: SimpleNamespace(is_shutting_down=shutting_down),
    )
    window._launch_after_session_seed_ready = True
    window._on_deferred_session_seed_finished()
    if closed:
        assert window.close()
    QTimer.singleShot(0, lambda: dispatched.append(True))
    qtbot.waitUntil(lambda: bool(dispatched))
    assert launches == ([True] if not closed and not shutting_down else [])
    assert not window._launch_after_session_seed_ready


def test_ready_home_launch_does_not_construct_setup_wizard(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    controller.save_recording_companion(False, "", "")
    _, window = _open_created_project(controller, qtbot, tmp_path, "Lazy Launch Project")
    _prepare_compile_ready_project(window, tmp_path / "lazy-launch-assets")
    assert window.save_project() is True
    project_root = window.document.project_root

    controller.open_project(project_root)
    assert controller.main_window is not None
    qtbot.addWidget(controller.main_window)
    reopened = controller.main_window
    reopened.document.set_require_biosemi_recording_confirmation(False)
    assert reopened._setup_wizard_page is None
    qtbot.waitUntil(lambda: reopened._session_seed_ready)

    captures: dict[str, object] = {}
    monkeypatch.setattr("fpvs_studio.gui.main_window.ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr(
        reopened,
        "_prompt_participant_number",
        lambda: ParticipantLaunchDetails(participant_number="0007"),
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QMessageBox.information",
        lambda *args, **kwargs: QMessageBox.StandardButton.Ok,
    )

    def _fake_launch(session_plan, **kwargs):
        captures["session_id"] = session_plan.session_id
        captures.update(kwargs)
        return SessionExecutionSummary(
            project_id=session_plan.project_id,
            session_id=session_plan.session_id,
            engine_name="stub",
            run_mode=RunMode.SESSION,
            participant_number=kwargs["participant_number"],
            total_condition_count=session_plan.total_runs,
            completed_condition_count=session_plan.total_runs,
            output_dir=f"runs/{session_plan.session_id}",
        )

    monkeypatch.setattr(reopened.document, "preflight_compiled_session", lambda session_plan: None)
    monkeypatch.setattr(reopened.document, "launch_compiled_session", _fake_launch)

    reopened.launch_action.trigger()

    qtbot.waitUntil(lambda: "participant_number" in captures)
    assert captures["participant_number"] == "0007"
    assert reopened._setup_wizard_page is None


def test_home_test_mode_acknowledgement_replaces_participant_prompt(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Home Test Mode")
    window.document.create_condition(name="Faces")
    selected_condition_id = window.document.create_condition(name="Word Recognition")
    window.document.set_experiment_test_mode_enabled(True)

    def _accept_selected(dialog: TestModeLaunchConfirmationDialog) -> int:
        selected_index = dialog.condition_combo.findData(selected_condition_id)
        assert selected_index > 0
        dialog.condition_combo.setCurrentIndex(selected_index)
        return int(dialog.DialogCode.Accepted)

    monkeypatch.setattr(TestModeLaunchConfirmationDialog, "exec", _accept_selected)
    monkeypatch.setattr(
        window,
        "_prompt_participant_number",
        lambda: (_ for _ in ()).throw(
            AssertionError("Participant dialog must not open in Experiment Test Mode")
        ),
    )

    details = window._collect_launch_participant_details()

    assert details == ParticipantLaunchDetails(
        participant_number=TEST_MODE_PARTICIPANT_NUMBER,
        selected_condition_ids=(selected_condition_id,),
    )


def test_home_test_mode_cancel_stops_before_participant_prompt(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Cancelled Test Mode")
    window.document.set_experiment_test_mode_enabled(True)
    monkeypatch.setattr(
        TestModeLaunchConfirmationDialog,
        "exec",
        lambda dialog: int(dialog.DialogCode.Rejected),
    )
    monkeypatch.setattr(
        window,
        "_prompt_participant_number",
        lambda: (_ for _ in ()).throw(
            AssertionError("Participant dialog must not open in Experiment Test Mode")
        ),
    )

    assert window._collect_launch_participant_details() is None


def test_home_test_mode_launch_compiles_only_the_selected_condition(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Home Selected Test")
    _prepare_compile_ready_project(window, tmp_path / "home-selected-test-first")
    _prepare_compile_ready_project(window, tmp_path / "home-selected-test-second")
    selected_condition_id = window.document.ordered_conditions()[1].condition_id
    window.document.set_experiment_test_mode_enabled(True)
    qtbot.waitUntil(lambda: window._session_seed_ready)

    monkeypatch.setattr("fpvs_studio.gui.main_window.ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr(
        window,
        "_confirm_test_mode_launch",
        lambda: TestModeLaunchSelection(
            selected_condition_ids=(selected_condition_id,)
        ),
    )
    monkeypatch.setattr(window.document, "preflight_compiled_session", lambda _plan: None)
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QMessageBox.information",
        lambda *args, **kwargs: QMessageBox.StandardButton.Ok,
    )
    captures: dict[str, object] = {}

    def _fake_launch(session_plan, **kwargs):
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

    monkeypatch.setattr(window.document, "launch_compiled_session", _fake_launch)

    errors = []
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window._show_error_dialog",
        lambda _parent, _title, error: errors.append(str(error)),
    )
    window.launch_session()
    qtbot.waitUntil(lambda: bool(captures or errors))
    assert not errors

    session_plan = captures["session_plan"]
    assert isinstance(session_plan, SessionPlan)
    assert captures["participant_number"] == TEST_MODE_PARTICIPANT_NUMBER
    selected = window.document.ordered_conditions()[1]
    assert session_plan.total_runs == selected.presentation_count == 1
    assert {
        entry.condition_id for entry in session_plan.ordered_entries()
    } == {selected_condition_id}
    assert all(
        block.condition_order == [selected_condition_id]
        for block in session_plan.blocks
    )


def test_home_quick_action_buttons_present_and_wired(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Home Actions Project")
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.ParticipantNumberDialog.exec",
        lambda self: int(self.DialogCode.Rejected),
    )

    new_button = window.home_page.findChild(QPushButton, "home_create_project_button")
    import_button = window.home_page.findChild(QPushButton, "home_import_project_button")
    open_button = window.home_page.findChild(QPushButton, "home_open_project_button")
    save_button = window.home_page.findChild(QPushButton, "home_save_project_button")
    launch_button = window.home_page.findChild(QPushButton, "home_launch_experiment_button")
    edit_setup_button = window.home_page.findChild(QPushButton, "home_edit_setup_button")
    stimuli_button = window.home_page.findChild(QPushButton, "home_stimuli_manager_button")
    runtime_button = window.home_page.findChild(QPushButton, "home_runtime_settings_button")
    assert new_button is not None
    assert import_button is not None
    assert open_button is not None
    assert save_button is None
    assert launch_button is not None
    assert edit_setup_button is not None
    assert stimuli_button is None
    assert runtime_button is None
    assert launch_button.text() == "Launch Experiment"
    assert window.run_page.launch_button.text() == "Launch Experiment"
    assert window.launch_action.text() == "Launch Experiment"
    assert window.launch_action.statusTip() == (
        "Launch Experiment with fullscreen display verification and timing checks. "
        "Participant details are collected before launch checks run."
    )
    assert (
        "checks the fullscreen display and timing"
        in window.launch_action.toolTip().lower()
    )
    assert launch_button.isEnabled() is False
    assert launch_button.property("launchActionRole") == "primary"
    assert new_button.text() == "Create Project"
    assert import_button.text() == "Import Project Bundle"
    assert open_button.text() == "Open Project"
    assert edit_setup_button.text() == "Complete Setup"
    assert edit_setup_button.property("primaryActionRole") == "true"
    assert edit_setup_button.property("secondaryActionRole") == "false"
    qtbot.waitUntil(lambda: launch_button.width() > 0)
    metric_text = "\n".join(label.text() for label in window.home_page.findChildren(QLabel))
    assert "Fixation Cross" in metric_text
    assert "Accuracy Tracking" in metric_text
    assert "Fixation Task" not in metric_text
    assert "Accuracy Task" not in metric_text

    utility_buttons = (new_button, import_button, open_button, edit_setup_button)
    ordered_buttons = sorted(
        utility_buttons,
        key=lambda button: button.geometry().x(),
    )
    assert [button.objectName() for button in ordered_buttons] == [
        "home_create_project_button",
        "home_import_project_button",
        "home_open_project_button",
        "home_edit_setup_button",
    ]
    button_widths = [button.width() for button in ordered_buttons]
    assert max(button_widths) - min(button_widths) <= 1
    assert {button.minimumWidth() for button in ordered_buttons} == {160}
    assert launch_button.width() > ordered_buttons[0].width()
    assert launch_button.parent() is window.home_page.findChild(QWidget, "home_hero_container")
    launch_panel = window.home_page.findChild(QWidget, "home_launch_panel")
    home_hero_container = window.home_page.findChild(QWidget, "home_hero_container")
    assert launch_panel is not None
    assert home_hero_container is not None
    assert home_hero_container.maximumWidth() == 760
    assert launch_button.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Fixed

    trigger_counts = {"new": 0, "import": 0, "open": 0, "launch": 0}
    window.new_project_action.triggered.connect(
        lambda _checked=False: trigger_counts.__setitem__("new", trigger_counts["new"] + 1)
    )
    window.import_project_bundle_action.triggered.connect(
        lambda _checked=False: trigger_counts.__setitem__("import", trigger_counts["import"] + 1)
    )
    window.open_project_action.triggered.connect(
        lambda _checked=False: trigger_counts.__setitem__("open", trigger_counts["open"] + 1)
    )
    window.launch_action.triggered.connect(
        lambda _checked=False: trigger_counts.__setitem__("launch", trigger_counts["launch"] + 1)
    )

    qtbot.mouseClick(new_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(import_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(open_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(launch_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(edit_setup_button, Qt.MouseButton.LeftButton)
    assert window.main_stack.currentWidget() is window.setup_wizard_page
    assert window.setup_wizard_page.step_stack.currentWidget() is (
        window.setup_wizard_page.conditions_step_surface
    )

    assert trigger_counts == {"new": 1, "import": 1, "open": 1, "launch": 0}


def test_launch_buttons_share_primary_visual_role(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Launch Role Project")
    home_launch_button = window.home_page.findChild(QPushButton, "home_launch_experiment_button")
    run_launch_button = window.run_page.findChild(QPushButton, "launch_session_button")
    assert home_launch_button is not None
    assert run_launch_button is not None
    assert home_launch_button.text() == "Launch Experiment"
    assert run_launch_button.text() == "Launch Experiment"
    assert home_launch_button.property("launchActionRole") == "primary"
    assert home_launch_button.property("homeLaunchHeroAction") == "true"
    assert not home_launch_button.icon().isNull()
    assert run_launch_button.property("launchActionRole") == "primary"


def test_home_launch_button_geometry_keeps_label_and_icon_uncropped(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    controller.save_recording_companion(False, "", "")
    _, window = _open_created_project(controller, qtbot, tmp_path, "Launch Geometry Project")
    window.resize(1110, 700)
    QApplication.processEvents()

    launch_button = window.home_page.findChild(QPushButton, "home_launch_experiment_button")
    assert launch_button is not None
    qtbot.waitUntil(lambda: launch_button.isVisible() and launch_button.height() > 0)

    _assert_button_contents_fit(launch_button)

    _prepare_compile_ready_project(window, tmp_path / "launch-geometry-assets")
    QApplication.processEvents()

    assert launch_button.isEnabled()
    _assert_button_contents_fit(launch_button)


def test_home_sophia_mode_ticker_follows_launch_safety_setting(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "fpvs_studio.gui.home_page.widget_animation_duration", lambda _widget, maximum: maximum,
    )
    _, window = _open_created_project(controller, qtbot, tmp_path, "Sophia Mode Project")

    ticker = window.home_page.findChild(QWidget, "sophia_mode_ticker")
    assert ticker is not None
    ticker_timer = ticker.findChild(QTimer, "sophia_mode_ticker_timer")
    assert ticker_timer is not None
    assert window.document.require_biosemi_recording_confirmation is True
    assert window.document.show_sophia_mode_ticker is False
    assert ticker.isVisible() is False
    assert ticker.property("sophiaModeTickerActive") == "false"
    assert ticker_timer.isActive() is False

    window.document.set_require_biosemi_recording_confirmation(True)
    window.document.set_show_sophia_mode_ticker(True)
    QApplication.processEvents()

    assert ticker.isVisible()
    assert ticker.property("sophiaModeTickerActive") == "true"
    assert "RECORDING REMINDER ENABLED" in str(ticker.property("sophiaModeTickerText"))
    assert ticker.accessibleName() == "Recording reminder enabled"
    assert ticker.toolTip() == "Recording reminder enabled"
    assert ticker_timer.isActive()

    window.document.set_show_sophia_mode_ticker(False)
    QApplication.processEvents()
    assert window.document.require_biosemi_recording_confirmation is True
    assert ticker.isVisible() is False
    assert ticker.property("sophiaModeTickerActive") == "false"
    assert ticker_timer.isActive() is False

    window.document.set_show_sophia_mode_ticker(True)
    QApplication.processEvents()
    assert ticker.isVisible()
    assert ticker.property("sophiaModeTickerActive") == "true"
    assert ticker_timer.isActive()

    window.document.set_require_biosemi_recording_confirmation(False)
    QApplication.processEvents()
    assert ticker.isVisible() is False
    assert ticker.property("sophiaModeTickerActive") == "false"
    assert ticker_timer.isActive() is False

    window.document.set_require_biosemi_recording_confirmation(True)
    QApplication.processEvents()
    assert ticker.isVisible()
    assert ticker.property("sophiaModeTickerActive") == "true"
    assert ticker_timer.isActive()


def test_incomplete_home_launch_state_is_error_and_disabled(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Incomplete Home State")

    status_label = window.home_page.findChild(QLabel, "home_launch_status_indicator")
    status_summary = window.home_page.findChild(QLabel, "home_launch_status_summary")
    home_launch_button = window.home_page.findChild(QPushButton, "home_launch_experiment_button")
    complete_setup_button = window.home_page.findChild(QPushButton, "home_edit_setup_button")
    run_launch_button = window.run_page.findChild(QPushButton, "launch_session_button")

    assert status_label is not None
    assert status_summary is not None
    assert home_launch_button is not None
    assert complete_setup_button is not None
    assert run_launch_button is not None
    assert status_label.text() == "Setup Required"
    assert status_label.property("statusState") == "error"
    assert status_label.alignment() == (Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    assert status_label.minimumWidth() == 0
    assert status_label.width() >= status_label.fontMetrics().horizontalAdvance(status_label.text())
    assert status_label.height() >= status_label.fontMetrics().height()
    assert status_summary.isVisible()
    assert status_summary.alignment() == (
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    )
    assert status_summary.text() == "Add at least one condition."
    assert status_summary.toolTip() == home_launch_button.toolTip()
    assert home_launch_button.isEnabled() is False
    assert home_launch_button.toolTip() == "Add at least one condition."
    assert home_launch_button.statusTip() == home_launch_button.toolTip()
    assert complete_setup_button.text() == "Complete Setup"
    assert complete_setup_button.property("primaryActionRole") == "true"
    assert complete_setup_button.property("secondaryActionRole") == "false"
    assert run_launch_button.isEnabled() is False


def test_complete_setup_jumps_to_earliest_incomplete_step(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Complete Setup Jump")

    window.setup_wizard_page.project_overview_editor.project_description_edit.setPlainText(
        "Project details are complete, but conditions are not."
    )
    window.flush_pending_edits()
    window.show_home()
    QApplication.processEvents()

    complete_setup_button = window.home_page.findChild(QPushButton, "home_edit_setup_button")
    launch_button = window.home_page.findChild(QPushButton, "home_launch_experiment_button")
    assert complete_setup_button is not None
    assert launch_button is not None
    assert complete_setup_button.text() == "Complete Setup"
    assert launch_button.isEnabled() is False

    qtbot.mouseClick(complete_setup_button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()

    assert window.main_stack.currentWidget() is window.setup_wizard_page
    wizard = window.setup_wizard_page
    assert wizard.step_stack.currentWidget() is wizard.conditions_step_surface
    conditions_index = wizard.step_stack.indexOf(wizard.conditions_step_surface)
    indicator = wizard.progress_steps.step_circles[conditions_index]
    assert indicator.property("setupProgressState") == "current"


def test_main_window_no_longer_exposes_top_level_tab_bar(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "No Tabs Project")
    assert not hasattr(window.main_stack, "tabBar")
    assert window.main_stack.indexOf(window.home_page) >= 0
    assert window.main_stack.indexOf(window.setup_wizard_page) >= 0


def test_main_window_buttons_keep_theme_feedback_without_graphics_effects(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Button States Project")
    create_button = window.home_page.findChild(QPushButton, "home_create_project_button")
    run_compile_button = window.run_page.findChild(QPushButton, "compile_session_button")
    run_launch_button = window.run_page.findChild(QPushButton, "launch_session_button")
    assert create_button is not None
    assert run_compile_button is not None
    assert run_launch_button is not None
    assert run_compile_button.text() == "Preview Session Plan"
    assert all(
        button.graphicsEffect() is None
        for button in (create_button, run_compile_button, run_launch_button)
    )
    stylesheet = window.styleSheet()
    assert "QPushButton:hover" in stylesheet
    assert "QPushButton:pressed" in stylesheet
    assert "QPushButton:focus" in stylesheet


def test_run_page_preview_copy_and_home_status_are_compile_agnostic(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Preview Copy Project")

    preview_button = window.run_page.findChild(QPushButton, "compile_session_button")
    readiness_list = window.run_page.findChild(QListWidget, "run_readiness_checklist")
    home_status = window.home_page.findChild(QLabel, "home_launch_status_indicator")

    assert preview_button is not None
    assert readiness_list is not None
    assert home_status is not None

    assert preview_button.text() == "Preview Session Plan"
    assert window.run_page.summary_text.placeholderText() == "No session preview yet."
    assert readiness_list.count() == 0
    assert window.run_page.readiness_summary_value.text() == "Add at least one condition."
    assert "needs compile" not in home_status.text().lower()
    assert "compile" not in home_status.toolTip().lower()


def test_ready_home_launch_state_does_not_keep_blocker_tooltip(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    controller.save_recording_companion(False, "", "")
    _, window = _open_created_project(controller, qtbot, tmp_path, "Ready Tooltip Project")
    _prepare_compile_ready_project(window, tmp_path / "ready-tooltip-assets")

    launch_button = window.home_page.findChild(QPushButton, "home_launch_experiment_button")

    assert launch_button is not None
    assert launch_button.isEnabled()
    assert "Needs setup:" not in launch_button.toolTip()
    assert "checks the fullscreen display and timing" in launch_button.toolTip().lower()


def test_no_standalone_preflight_controls_are_exposed(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "No Preflight Controls")

    assert window.run_page.findChild(QPushButton, "preflight_button") is None
    assert window.home_page.findChild(QPushButton, "home_preflight_button") is None
    assert not hasattr(window, "preflight_action")

    top_menu_labels = [action.text() for action in window.menuBar().actions() if action.text()]
    assert "Run" not in top_menu_labels

    menu_labels = [
        action.text()
        for menu_action in window.menuBar().actions()
        for action in (menu_action.menu().actions() if menu_action.menu() is not None else [])
        if action.text()
    ]
    assert "Settings..." in menu_labels
    assert "Create New Project" not in menu_labels
    assert "Open Project..." not in menu_labels
    assert "Save" in menu_labels
    assert "Launch Experiment" not in menu_labels
    assert "Preflight" not in menu_labels

    toolbar_labels = [
        action.text()
        for toolbar in window.findChildren(QToolBar)
        for action in toolbar.actions()
        if action.text()
    ]
    assert "Create New Project" not in toolbar_labels
    assert "Open Project..." not in toolbar_labels
    assert "Save" not in toolbar_labels
    assert "Launch Experiment" not in toolbar_labels
    assert "Preflight" not in toolbar_labels


def test_window_title_and_status_bar_surface_beta_runtime_designation(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Beta Label Project")
    beta_label = window.findChild(QLabel, "beta_runtime_status_label")

    assert beta_label is None
    assert "FPVS Studio Beta" in window.windowTitle()


def test_home_launch_surface_shows_only_essential_project_session_metadata(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Home Metadata Project")
    window.document.update_fixation_settings(enabled=False, accuracy_task_enabled=False)
    qtbot.mouseClick(window.conditions_page.add_condition_button, Qt.MouseButton.LeftButton)

    window.session_structure_page.block_count_spin.setValue(2)

    condition_count_label = window.home_page.findChild(QLabel, "home_condition_count_value")
    block_count_label = window.home_page.findChild(QLabel, "home_block_count_value")
    fixation_label = window.home_page.findChild(QLabel, "home_fixation_task_value")
    accuracy_label = window.home_page.findChild(QLabel, "home_accuracy_task_value")
    template_label = window.home_page.findChild(QLabel, "home_project_template_value")
    description_label = window.home_page.findChild(QLabel, "home_project_description_value")
    root_path_label = window.home_page.findChild(QLabel, "home_project_root_value")
    status_label = window.home_page.findChild(QLabel, "home_launch_status_indicator")
    launch_panel = window.home_page.findChild(QWidget, "home_launch_panel")
    project_icon = window.home_page.findChild(QLabel, "home_project_icon")
    metrics_panel = window.home_page.findChild(QWidget, "home_metrics_panel")
    readiness_list = window.home_page.findChild(QListWidget, "home_readiness_list")
    subtitle_label = window.home_page.findChild(QLabel, "home_current_project_subtitle")
    assert condition_count_label is not None
    assert block_count_label is not None
    assert fixation_label is not None
    assert accuracy_label is not None
    assert template_label is None
    assert description_label is None
    assert root_path_label is None
    assert readiness_list is None
    assert status_label is not None
    assert launch_panel is not None
    assert project_icon is not None
    assert not project_icon.pixmap().isNull()
    assert metrics_panel is not None
    assert subtitle_label is not None

    project_labels = {
        label.text().strip()
        for label in window.setup_dashboard_page.project_overview_editor.findChildren(QLabel)
        if label.text().strip()
    }
    assert "Protocol Template" not in project_labels
    assert "Template Status" not in project_labels
    assert "Experiment Template" not in project_labels

    assert condition_count_label.text() == "1"
    assert condition_count_label.property("homeValueRole") == "primary"
    assert block_count_label.text() == "2"
    assert block_count_label.property("homeValueRole") == "primary"
    assert fixation_label.text() == "Disabled"
    assert fixation_label.property("homeValueRole") == "secondary"
    assert accuracy_label.text() == "Disabled"
    assert accuracy_label.property("homeValueRole") == "secondary"
    assert status_label.text()
    assert subtitle_label.text() == ""
    assert subtitle_label.isHidden()

    window.setup_dashboard_page.project_overview_editor.project_description_edit.setPlainText(
        "This is the participant-facing project summary."
    )
    window.flush_pending_edits()
    QApplication.processEvents()
    assert subtitle_label.text() == "This is the participant-facing project summary."
    assert subtitle_label.isVisible()

    long_description = " ".join(
        [
            "This FPVS Studio project description is intentionally long enough to test",
            "the bounded Home screen preview without limiting the saved project text.",
            "It should not overlap action buttons, metrics, or the launch control.",
        ]
    )
    window.setup_dashboard_page.project_overview_editor.project_description_edit.setPlainText(
        long_description
    )
    window.flush_pending_edits()
    QApplication.processEvents()

    assert window.document.project.meta.description == long_description
    assert subtitle_label.text() != long_description
    assert subtitle_label.text() == subtitle_label.fontMetrics().elidedText(
        long_description, Qt.TextElideMode.ElideRight, subtitle_label.contentsRect().width(),
    )
    assert subtitle_label.toolTip() == long_description
    assert subtitle_label.accessibleName() == long_description

    window.document.update_project_description(" \t\n ")
    QApplication.processEvents()
    assert subtitle_label.isHidden()
    assert subtitle_label.text() == ""
    assert window.document.project.meta.description == " \t\n "
    _assert_visible_children_within_parent(launch_panel)


@pytest.mark.parametrize("pilot", [False, True])
def test_configured_demographics_reach_both_launch_surfaces(qtbot, tmp_path, monkeypatch, pilot):
    from fpvs_studio.core.project_service import build_starter_project
    from fpvs_studio.gui.main_window import StudioMainWindow
    from fpvs_studio.gui.run_page import RunPage

    project = build_starter_project(
        "Pilot", experiment_category=ExperimentCategory.ATTENTIONAL_BLINK
    )
    project.demographics_questions = [
        DemographicsQuestion(id="language", prompt="First language", kind="text"),
    ]
    document = ProjectDocument(project_root=tmp_path, project=project)
    document.show_test_demographics = True
    document.set_experiment_test_mode_enabled(pilot)
    document.set_attentional_blink_pilot_mode_enabled(pilot)
    window = StudioMainWindow(
        document=document,
        on_request_new_project=lambda: None,
        on_request_open_project=lambda: None,
        on_request_manage_projects=lambda: None,
        on_request_import_project_config=lambda: None,
        on_request_import_project_bundle=lambda: None,
        on_request_settings=lambda: None,
    )

    def _enter_participant_details(dialog):
        qtbot.addWidget(dialog)
        assert ("Pilot Study" in dialog.windowTitle()) is pilot
        dialog.participant_number_edit.setText("0042")
        dialog.findChild(QLineEdit, "participant_language_edit").setText("Polish")
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(ParticipantNumberDialog, "exec", _enter_participant_details)
    for surface in (window, RunPage(document=document)):
        qtbot.addWidget(surface)
        monkeypatch.setattr(
            surface,
            "_confirm_test_mode_launch",
            lambda: pytest.fail("This launch must collect demographics"),
        )
        details = surface._collect_launch_participant_details()
        assert details.participant_number == "0042"
        assert details.participant_metadata.demographics_answers[0].answer == "Polish"


def test_completed_home_offers_results_and_reopens(controller, qtbot, tmp_path, monkeypatch):
    from fpvs_studio.core.study_lifecycle import read_study
    from fpvs_studio.support.website_transfer import website_export

    document, window = _open_created_project(controller, qtbot, tmp_path)
    home = window.home_page
    window.resize(760, 520)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    window.collection_action.trigger()
    assert read_study(document.project_root).collection_complete
    assert home.launch_button.text() == "Review results"
    assert home.launch_button.icon().isNull()
    assert home.edit_setup_button.text() == "Export results"
    home.edit_setup_button.click()
    assert home.export_results_menu.isVisible()
    assert window.export_study_action in home.export_results_menu.actions()
    assert window.export_group_summary_action in home.export_results_menu.actions()
    home.export_results_menu.hide()
    assert window.export_study_action.isEnabled()
    QApplication.processEvents()
    _assert_visible_children_within_parent(home)
    opened = []
    monkeypatch.setattr(window, "show_fixation_cross_data", lambda: opened.append("fixation"))
    home.launch_button.click()
    assert opened == ["fixation"]
    import json

    records = document.project_root / "logs" / ".participant-results"
    records.mkdir(exist_ok=True)
    (records / "synthetic.json").write_text(json.dumps({
        "schema_version": 1, "project_id": document.project.meta.project_id,
        "participant_number": "001", "participant_session_number": 1,
        "session_id": "synthetic-visit", "session_aborted": True,
    }), encoding="utf-8")
    destination = tmp_path / "closed-study.fpvsconfig"
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QFileDialog.getSaveFileName",
        lambda *_: (str(destination), ""),
    )
    monkeypatch.setattr("fpvs_studio.gui.main_window.ProgressTask", _ImmediateProgressTask)
    window.export_study_action.trigger()
    assert destination.is_file()
    with website_export("session report"):
        assert not window.close()
        notice = window.findChild(QMessageBox, "website_export_close_notice")
        assert notice and "session report" in notice.text()
        notice.accept()
    window.collection_action.trigger()
    assert not read_study(document.project_root).collection_complete
    assert home.launch_button.text() == "Launch Experiment"
    assert not home.launch_button.icon().isNull()
    assert not home.export_results_menu.isVisible()
    assert not window.export_study_action.isEnabled()


def test_linked_study_status_and_manual_roster_consent(
    controller, qtbot, tmp_path, monkeypatch,
):
    from uuid import uuid4

    from fpvs_studio.core.data_sharing import SharingProfile, SharingSettings
    from fpvs_studio.core.study_lifecycle import set_collection_complete
    from fpvs_studio.data_sharing.storage import save_settings
    from fpvs_studio.gui import study_collection

    document, window = _open_created_project(controller, qtbot, tmp_path)
    root = document.project_root
    scope = str(uuid4())
    profile = SharingProfile(
        experiment_id="study", experiment_version="1", protocol_sha256="a" * 64,
        title="Linked lab study", device_id="device", project_id=scope,
    )
    set_collection_complete(root, True)
    save_settings(root, SharingSettings(enabled=True, profile=profile))
    dialog = study_collection.LinkedStudyDialog(root, window)
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.confirmed.text() == "Unconfirmed"
    monkeypatch.setattr(study_collection, "refresh_collection_status", lambda *_: "complete")
    dialog.refresh.click()
    qtbot.waitUntil(lambda: "confirmed." in dialog.notice.text())
    assert dialog.confirmed.text() == "Complete"
    calls = []
    monkeypatch.setattr("fpvs_studio.data_sharing.roster.share_study_roster",
                        lambda root, _cancel: calls.append(root) or "a" * 64)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Cancel)
    dialog.share.click()
    assert not calls
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    dialog.share.click()
    qtbot.waitUntil(lambda: "accepted" in dialog.notice.text())
    assert calls == [root]
    urls = []
    monkeypatch.setattr(study_collection.QDesktopServices, "openUrl",
                        lambda url: urls.append(url.toString()) or True)
    monkeypatch.setenv("FPVS_DATA_SHARING_SERVICE_URL", "https://openfpvs.example")
    dialog.website.click()
    qtbot.waitUntil(lambda: bool(urls))
    assert urls == [f"https://openfpvs.example/projects/{scope}#collection"]
    dialog.close()


def test_recording_companion_settings_and_launch_gate(qtbot, controller, tmp_path, monkeypatch):
    assert controller.recording_companion_settings()[0]
    document, window = _open_created_project(controller, qtbot, tmp_path, "Recording gate")
    _prepare_compile_ready_project(window, tmp_path / "stimuli")
    document.set_recording_configuration({"recording_backend": "serial"})
    document.set_experiment_test_mode_enabled(False)
    home = window.home_page
    run = window.run_page
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, initial_category="Experimental",
        recording_configuration=document.recording_configuration,
        on_companion_changed=controller.save_recording_companion,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    enabled = dialog.findChild(QCheckBox, "recording_companion_enabled")
    address = dialog.findChild(QLineEdit, "recording_companion_address")
    key = dialog.findChild(QLineEdit, "recording_companion_key")
    assert enabled.isVisible() and enabled.isChecked() and address.isEnabled()
    enabled.setChecked(False)
    assert not controller.recording_companion_settings()[0]
    assert not address.isVisible() and not key.isVisible()
    from PySide6.QtWidgets import QMessageBox
    for choice in (QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes):
        monkeypatch.setattr(QMessageBox, "question", lambda *_, reply=choice: reply)
        enabled.click()
        assert enabled.isChecked() == (choice == QMessageBox.StandardButton.Yes)
        assert address.isVisible() == key.isVisible() == enabled.isChecked()
    assert not home.launch_button.isEnabled() and not run.launch_button.isEnabled()
    assert not window.launch_action.isEnabled()
    answer = [
        False, "Cannot reach Recording Companion. Open it on the recording PC and check "
        "the address, pairing key and Ethernet connection.",
    ]
    monkeypatch.setattr("fpvs_studio.gui.companion_gate.probe", lambda *_: tuple(answer))
    address.setText("127.0.0.1")
    key.setText("01" * 16)
    key.editingFinished.emit()
    assert controller.recording_companion_settings() == (True, address.text(), key.text())
    document.companion.timer.setInterval(30)
    qtbot.waitUntil(lambda: answer[1] in home.companion_status.text())
    for size in ((760, 520), (1120, 720)):
        window.resize(*size)
        window.show()
        QApplication.processEvents()
        label = home.companion_status
        assert label.y() >= home.launch_button.geometry().bottom()
        assert label.property("studioTextRole") == "sectionTitle"
        assert label.height() >= label.heightForWidth(label.width())
        assert label.parentWidget().rect().contains(label.geometry())
    answer[:] = [True, "participant-01.bdf"]
    qtbot.waitUntil(home.launch_button.isEnabled)
    assert run.launch_button.isEnabled() and window.launch_action.isEnabled()
    assert answer[1] in home.companion_status.text()
    biosemi_visit = document.companion.visit
    answer[:] = [False, "No new EEG samples yet."]
    document.set_recording_configuration({"recording_backend": "brainproducts_triggerbox"})
    assert document.companion.family is None
    assert not window.recording_companion_action.isEnabled()
    assert document.companion.visit != biosemi_visit
    assert home.launch_button.isEnabled() and run.launch_button.isEnabled()
    document.set_recording_configuration({"recording_backend": "serial"})
    answer[:] = [True, "participant-01.bdf"]
    qtbot.waitUntil(home.launch_button.isEnabled)
    previous_visit = document.companion.visit
    with document.companion.acquisition():
        assert not document.companion.timer.isActive()
        answer[:] = [False, "Recording stopped"]
        document.companion.poll()
        assert document.companion.result[1] == "Experiment in progress."
        assert home.companion_status.isHidden() and run.companion_status.isHidden()
        answer[:] = [True, "participant-01.bdf"]
        assert not home.launch_button.isEnabled()
    assert document.companion.visit != previous_visit
    qtbot.waitUntil(home.launch_button.isEnabled)
    answer[:] = [False, "Recording PC disconnected."]
    with pytest.raises(ValueError, match="disconnected"):
        document.companion.verify_launch()
    qtbot.waitUntil(lambda: not home.launch_button.isEnabled())
    assert not run.launch_button.isEnabled()
    document.set_experiment_test_mode_enabled(True)
    assert home.launch_button.isEnabled() and not document.companion.timer.isActive()
    document.set_experiment_test_mode_enabled(False)
    assert not home.launch_button.isEnabled()
    enabled.setChecked(False)
    assert home.launch_button.isEnabled() and not key.isEnabled()
    assert not document.companion.timer.isActive()
