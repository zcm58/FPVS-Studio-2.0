"""GUI smoke tests for the in-app update flow."""

from __future__ import annotations

import hashlib
import sys
from collections.abc import Callable
from ctypes import addressof, wintypes
from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from PySide6.QtCore import (
    QAbstractAnimation,
    QByteArray,
    QCoreApplication,
    QEvent,
    QPoint,
    Qt,
    QThread,
    QTimer,
)
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPlainTextEdit, QWidget
from shiboken6 import isValid
from tests.gui.helpers import assert_visible_children_within_parent, open_created_project

from fpvs_studio.gui import application as application_module
from fpvs_studio.gui import controller as controller_module
from fpvs_studio.gui import update_dialog as dialog_module
from fpvs_studio.gui import update_lifecycle as lifecycle_module
from fpvs_studio.gui import update_reminders as reminders_module
from fpvs_studio.gui import updater_window as updater_module
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.update_dialog import UpdateDialog
from fpvs_studio.gui.update_lifecycle import UpdateJob, UpdateLifecycle, UpdateTaskResult
from fpvs_studio.gui.updater_window import ApplyUpdateDialog, UpdaterWindow
from fpvs_studio.updates import helper_client
from fpvs_studio.updates.models import (
    CacheCleanupResult,
    DownloadedInstaller,
    InstallerAsset,
    UpdateCancelled,
    UpdateCheckResult,
    UpdateError,
    UpdateIntegrityError,
    UpdatePhase,
)


@pytest.fixture(autouse=True)
def _packaged_windows_update_context(monkeypatch):
    """Existing installer tests explicitly model the packaged Windows app."""
    monkeypatch.setattr(helper_client, "sys", SimpleNamespace(platform="win32", frozen=True))


def _available_update(_cancel_event: Event | None = None) -> UpdateCheckResult:
    asset = InstallerAsset(
        name="FPVS-Studio-Setup-0.9.0b2.exe",
        download_url=(
            "https://github.com/zcm58/FPVS-Studio-2.0/releases/download/v0.9.0b2/"
            "FPVS-Studio-Setup-0.9.0b2.exe"
        ),
        size_bytes=10,
        sha256=hashlib.sha256(b"installer").hexdigest(),
        version="0.9.0b2",
        asset_id=10,
    )
    return UpdateCheckResult(
        current_version="0.9.0b1",
        latest_version="0.9.0b2",
        update_available=True,
        release_url="https://github.com/zcm58/FPVS-Studio-2.0/releases/tag/v0.9.0b2",
        release_notes_summary="Improved update flow",
        installer_asset=asset,
        is_prerelease=True,
    )


@pytest.mark.parametrize("size", [(760, 520), (1120, 720)])
@pytest.mark.parametrize("theme_mode", ["light", "dark"])
def test_main_window_menu_groups_fit(
    controller,
    qtbot,
    tmp_path: Path,
    size: tuple[int, int],
    theme_mode: str,
    request,
) -> None:
    original_mode = controller.load_theme_mode()
    request.addfinalizer(lambda: controller.set_theme_mode(original_mode))
    controller.set_theme_mode(theme_mode)
    _document, window = open_created_project(controller, qtbot, tmp_path)
    window.resize(*size)
    window.show()
    QApplication.processEvents()
    assert window.size().toTuple() == size
    menu_bar = window.menuBar()
    assert [action.text() for action in menu_bar.actions()] == [
        "File", "View", "Tools", "Diagnostics", "Help",
    ]
    anchor = menu_bar.mapToGlobal(QPoint(0, menu_bar.height()))

    menus = (
        (window.file_menu, [
            "Manage Projects...", "Save", None, "Project", "Import", "Export",
            None, "Find Action...", "Settings...",
        ]),
        (window.project_menu, [
            "Data Collection Complete", None, "Update Project Version...",
            "Experiment version history…",
        ]),
        (window.diagnostics_menu, [
            *(["Display Timing…", "Timing validation (bench only)…"]
              if sys.platform == "win32" else []),
            "Analyze timing…",
            "Open Image Order Workbook",
        ]),
        (window.help_menu, [
            "Tutorials", "Report a Bug...", "Request a Feature...", None, "Check for Updates",
            "Credits", "About",
        ]),
        (window.view_menu, [
            "Experiment Library...", "Open Participant Results Workbook",
            "Fixation Task Accuracy...", "Data Sharing & Comparison...", "Interrupted Sessions…",
        ]),
        (window.tools_menu, [
            "Image Resizer", "Image Equalizer", "Trigger Tester",
            "Recording Companion (experimental)", "Condition Figure", "Stimulus Planning",
        ]),
        (window.import_menu, ["Project Bundle...", "Project Config..."]),
        (window.export_menu, [
            "Project Bundle...", "FPVS Toolbox Config...", "Completed Project Config...",
            "Completed Study for Toolbox…", "Group Summary...", "Upload Project for Review...",
        ]),
    )
    individually_divided = (
        window.view_menu, window.tools_menu, window.import_menu, window.export_menu,
    )
    for menu, labels in menus:
        menu.popup(anchor)
        try:
            qtbot.waitUntil(menu.isVisible)
            QApplication.processEvents()
            rows = [(action, menu.actionGeometry(action)) for action in menu.actions()]
            # Hidden actions and the extra separators they leave have no visible row.
            rows = [(action, rect) for action, rect in rows if not rect.isEmpty()]
            if menu in individually_divided:
                labels = [label for entry in labels for label in (entry, None)][:-1]
            assert [None if action.isSeparator() else action.text() for action, _ in rows] == labels
            for action, rect in rows:
                assert menu.rect().contains(rect)
                if not action.isSeparator():
                    assert rect.width() >= menu.fontMetrics().horizontalAdvance(action.text())
            for (_, above), (_, below) in zip(rows, rows[1:], strict=False):
                assert above.bottom() < below.top()
            first_enabled = next(
                action for action, _rect in rows if action.isEnabled() and not action.isSeparator()
            )
            menu.setActiveAction(first_enabled)
            assert menu.activeAction() is first_enabled
            assert menu.rect().contains(menu.actionGeometry(first_enabled))
        finally:
            menu.hide()


def test_project_submenu_opens_with_keyboard(controller, qtbot, tmp_path, monkeypatch):
    _document, window = open_created_project(controller, qtbot, tmp_path)
    assert not window.linked_collection_action.isVisible()
    monkeypatch.setattr(
        "fpvs_studio.data_sharing.storage.load_settings",
        lambda _root: SimpleNamespace(profile=SimpleNamespace(project_id="linked-test-project")),
    )
    window.show()
    bar = window.menuBar()
    window.file_menu.popup(bar.mapToGlobal(QPoint(0, bar.height())))
    try:
        window.file_menu.setActiveAction(window.project_menu.menuAction())
        qtbot.keyClick(window.file_menu, Qt.Key.Key_Right)
        qtbot.waitUntil(window.project_menu.isVisible)
        assert window.project_menu.activeAction() is window.collection_action
        assert window.linked_collection_action.isVisible()
        qtbot.keyClick(window.project_menu, Qt.Key.Key_Escape)
        assert not window.project_menu.isVisible()
    finally:
        window.file_menu.hide()


def test_main_window_exposes_help_check_for_updates_action(
    controller,
    qtbot,
    tmp_path: Path,
) -> None:
    _document, window = open_created_project(controller, qtbot, tmp_path)

    actions = [action.text() for action in window.help_menu.actions()]

    assert window.check_updates_action.text() == "Check for Updates"
    assert "Check for Updates" in actions


@pytest.mark.parametrize("theme_mode", ["light", "dark"])
def test_help_credits_is_a_separate_modal(controller, qtbot, tmp_path, theme_mode, request):
    from PySide6.QtWidgets import QDialogButtonBox

    from fpvs_studio.gui.about_dialog import AboutDialog, CreditsDialog

    previous = controller.load_theme_mode()
    request.addfinalizer(lambda: controller.set_theme_mode(previous))
    controller.set_theme_mode(theme_mode)
    _document, window = open_created_project(controller, qtbot, tmp_path)
    window.show()
    menu = window.help_menu
    menu.popup(window.menuBar().mapToGlobal(QPoint(0, window.menuBar().height())))
    qtbot.waitUntil(menu.isVisible)
    menu.setActiveAction(window.credits_action)
    qtbot.keyClick(menu, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: isinstance(QApplication.activeModalWidget(), CreditsDialog))
    dialog = window.findChild(CreditsDialog)
    assert dialog is QApplication.activeModalWidget()
    assert dialog.windowModality() == Qt.WindowModality.WindowModal
    assert window.findChild(AboutDialog) is None
    assert dialog.header.title_label.text() == "Developed by Zack Murphy"
    assert dialog.header.subtitle_label.text().splitlines() == [
        "Neural Engineering Research Division", "Mississippi State University",
    ]
    assert dialog.size().toTuple() == (380, 176)
    for size in [(380, 176), (320, 160)]:
        dialog.resize(*size)
        QApplication.processEvents()
        assert dialog.size().toTuple() == size
        assert_visible_children_within_parent(dialog)
        for label in (dialog.header.title_label, dialog.header.subtitle_label):
            assert label.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByKeyboard
            assert label.height() >= label.heightForWidth(label.width())
            for line in label.text().splitlines():
                assert label.width() >= label.fontMetrics().horizontalAdvance(line)
    qtbot.keyClick(dialog, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not isValid(dialog))

    window.show_action_palette()
    palette = window._action_palette
    palette.search_edit.setText("help developer")
    qtbot.keyClick(palette.search_edit, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: isinstance(QApplication.activeModalWidget(), CreditsDialog))
    reopened = window.findChild(CreditsDialog)
    buttons = reopened.findChild(QDialogButtonBox)
    buttons.button(QDialogButtonBox.StandardButton.Close).click()
    qtbot.waitUntil(lambda: not isValid(reopened))


def test_main_window_exposes_help_about_action(controller, qtbot, tmp_path: Path) -> None:
    from fpvs_studio.gui.about_dialog import AboutDialog

    document, window = open_created_project(controller, qtbot, tmp_path)
    assert window.about_action in window.help_menu.actions()
    assert window.about_action.text() == "About"
    window.about_action.trigger()
    dialog = window.findChild(AboutDialog)
    assert dialog.isVisible()
    assert dialog.windowTitle() == "About FPVS Studio"
    assert "FPVS Studio version" in dialog.header.title_label.text()
    assert dialog.header.subtitle_label.isHidden()
    assert not any("Zack Murphy" in label.text() for label in dialog.findChildren(QLabel))
    assert "No conditions" in dialog.assignments.item(0, 1).text()
    qtbot.keyClick(dialog, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not isValid(dialog))
    condition = document.create_condition(name="Familiar faces")
    document.update_condition(condition, trigger_code=253)
    window.about_action.trigger()
    reopened = window.findChild(AboutDialog)
    assert reopened.assignments.item(1, 0).text() == "253"
    assert "Familiar faces" in reopened.assignments.item(1, 1).text()
    reopened.close()


@pytest.mark.parametrize("background", ["#ffffff", "#151515"])
def test_trigger_reference_layout_and_project_overrides(qtbot, tmp_path, background):
    from fpvs_studio.gui.about_dialog import AboutDialog
    from fpvs_studio.gui.components import studio_theme_stylesheet
    from fpvs_studio.gui.document import ProjectDocument

    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Codes")
    name = "Repeated faces & objects " * 6
    document.create_condition(name=name.strip())
    project = document.project.model_copy(deep=True)
    project.settings.triggers.allow_nonstandard_oddball_trigger_code = True
    project.settings.triggers.oddball_trigger_code = 121
    original = project.model_dump_json()
    parent = QWidget()
    qtbot.addWidget(parent)
    palette = QPalette(parent.palette())
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    parent.setPalette(palette)
    parent.setStyleSheet(studio_theme_stylesheet(palette))
    dialog = AboutDialog(project, parent)
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.tabs.tabText(0) == "Reserved codes"
    assert [
        (dialog.reserved.item(i, 0).text(), dialog.reserved.item(i, 1).text())
        for i in range(dialog.reserved.rowCount())
    ] == [
        ("0", "Idle or reset"), ("55", "Oddball onset"),
        ("58", "Early stop"), ("59", "Linked session restart"),
    ]
    assert dialog.assignments.item(1, 0).text() == "121"
    assert dialog.assignments.item(1, 1).text() == "Oddball onset"
    assert "Standalone reruns" in dialog.recovery.text()
    assert "Repeated faces &amp; objects" in dialog.assignments.item(0, 1).toolTip()
    for size in [(640, 480), (740, 540)]:
        dialog.resize(*size)
        for index, table in enumerate([dialog.reserved, dialog.assignments]):
            dialog.tabs.setCurrentIndex(index)
            QApplication.processEvents()
            assert_visible_children_within_parent(dialog)
            assert table.editTriggers() == table.EditTrigger.NoEditTriggers
            assert dialog.tabs.currentWidget() is table and dialog.recovery.isVisible()
            assert dialog.size().toTuple() == size
            if table is dialog.reserved:
                assert table.verticalScrollBar().maximum() == 0
                last = table.rowCount() - 1
                last_row = table.visualItemRect(table.item(last, 0))
                assert last_row.bottom() < table.viewport().height()
            assert dialog.recovery.property("studioTextRole") == "supporting"
            for label in dialog.findChildren(QLabel):
                if label.isVisible() and label.wordWrap():
                    assert label.height() >= label.heightForWidth(label.width()), label.text()
            for row in range(table.rowCount()):
                for col in range(2):
                    item = table.item(row, col)
                    if table is dialog.assignments and row == 0 and col == 1:
                        assert item.toolTip().count("Repeated faces") == 6
                    else:
                        assert table.columnWidth(col) >= table.fontMetrics().horizontalAdvance(
                            item.text()
                        ), item.text()
    assert project.model_dump_json() == original


def test_trigger_tabs_switch_immediately_during_motion(qtbot, sample_project, monkeypatch):
    from fpvs_studio.gui import components
    from fpvs_studio.gui.about_dialog import AboutDialog

    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = AboutDialog(sample_project, parent)
    qtbot.addWidget(dialog)
    dialog.show()
    app = QApplication.instance()
    previous = app.property("studioReduceMotion")
    monkeypatch.setattr(components, "_system_motion_enabled", lambda: True)
    bar = dialog.tabs.tabBar()
    indicator = bar.indicator
    bar.setFocus()
    try:
        components.apply_studio_reduce_motion(app, False)
        qtbot.keyClick(bar, Qt.Key.Key_Right)
        assert dialog.tabs.currentWidget() is dialog.assignments
        assert indicator.target == 1
        if components.widget_animation_duration(bar, 150):
            indicator.setCurrentTime(indicator.duration() // 3)
            position = indicator.value
            assert 0 < position < 1
            qtbot.keyClick(bar, Qt.Key.Key_Left)
            assert dialog.tabs.currentWidget() is dialog.reserved
            assert indicator.value == position and indicator.target == 0
        dialog.hide()
        assert indicator.value == indicator.target
        dialog.show()
        components.apply_studio_reduce_motion(app, True)
        for index in (0, 1, 0):
            dialog.tabs.setCurrentIndex(index)
            assert indicator.value == indicator.target == index
            assert indicator.state() == QAbstractAnimation.State.Stopped
    finally:
        app.setProperty("studioReduceMotion", previous)


def test_trigger_reference_distinguishes_condition_starts_from_oddballs(sample_project):
    from fpvs_studio.gui.about_dialog import _project_codes

    condition = sample_project.conditions[0]
    for code in (55, 56, 57, 58, 59):
        condition.trigger_code = code
        rows = _project_codes(sample_project)
        assert ("55", "Oddball onset") in rows
        prefix = "Reserved — change " if code in (55, 58, 59) else ""
        assert (str(code), f"{prefix}Start — {condition.name}") in rows


def test_trigger_reference_special_conditions(sample_project, sample_project_root):
    from tests.unit.test_compiler_mixed_session import _compile, mixed_project

    from fpvs_studio.core.masking import (
        MaskingCatchTrialSettings,
        MaskingEventTriggers,
        condition_masking,
    )
    from fpvs_studio.core.models import AttentionalBlinkStreamSettings
    from fpvs_studio.gui.about_dialog import _project_codes

    project = mixed_project(sample_project, sample_project_root)
    settings = condition_masking(project, project.conditions[0])
    settings.catch_trial = MaskingCatchTrialSettings(trigger_code=10)
    settings.event_triggers = MaskingEventTriggers(mask_onset_code=62, catch_slot_onset_code=63)
    plan = _compile(project, sample_project_root)
    rows = _project_codes(project)
    assert ("62", f"Mask onset — {project.conditions[0].name}") in rows
    assert ("63", f"Catch slot onset — {project.conditions[0].name}") in rows
    assert {int(code) for code, _ in rows} == {
        event.code for entry in plan.ordered_entries() for event in entry.run_spec.trigger_events
    }
    condition = sample_project.conditions[0]
    condition.attentional_blink = AttentionalBlinkStreamSettings(
        t2_trigger_code=64, distractor_trigger_code=65,
    )
    rows = _project_codes(sample_project)
    assert ("55", "Oddball onset") in rows
    assert ("64", f"Additional target — {condition.name}") in rows
    assert ("65", f"Distractor — {condition.name}") in rows
    condition.attentional_blink.omit_first_t2 = True
    assert all(code != "64" for code, _ in _project_codes(sample_project))


def test_main_window_offers_openfpvs_studio_tutorial(
    controller,
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _document, window = open_created_project(controller, qtbot, tmp_path)
    opened_urls: list[str] = []

    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QDesktopServices.openUrl",
        lambda url: opened_urls.append(url.toString()),
    )

    visible_actions = [
        action.text() for action in window.help_menu.actions() if action.isVisible()
    ]
    assert window.tutorials_action.text() == "Tutorials"
    assert window.tutorials_action in window.help_menu.actions()
    assert window.tutorials_action.isVisible()
    assert "Tutorials" in visible_actions

    window.tutorials_action.trigger()

    assert opened_urls == ["https://openfpvs.com/software/studio/getting-started"]


def test_startup_update_check_prompts_only_when_update_available(
    qapp,
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    controller = StudioController(qapp)
    fpvs_root_dir = tmp_path / "fpvs-root"
    fpvs_root_dir.mkdir(parents=True, exist_ok=True)
    controller.save_fpvs_root_dir(fpvs_root_dir)
    controller._startup_update_check_callback = _available_update
    dialogs: list[UpdateDialog] = []

    def _capture_exec(dialog: UpdateDialog) -> int:
        dialogs.append(dialog)
        return int(dialog.DialogCode.Accepted)

    monkeypatch.setattr("fpvs_studio.gui.controller.UpdateDialog.exec", _capture_exec)

    controller.show_welcome()
    assert controller.welcome_window is not None
    qtbot.addWidget(controller.welcome_window)

    qtbot.waitUntil(lambda: bool(dialogs), timeout=5000)

    dialog = dialogs[0]
    assert dialog.title_label.text() == "Update available"
    assert dialog.status_label.isHidden()
    assert dialog.download_button.isEnabled()
    assert dialog.close_button.text() == "Remind Me Later"


def test_update_dialog_initial_result_is_themed_and_remind_later_dismisses(qtbot) -> None:
    dialog = UpdateDialog(auto_check=False, initial_result=_available_update())
    qtbot.addWidget(dialog)
    dialog.show()

    qtbot.waitUntil(lambda: dialog.close_button.text() == "Remind Me Later")
    assert "QDialog#update_dialog" in dialog.styleSheet()
    assert "QPushButton" in dialog.styleSheet()

    dialog.close_button.click()

    qtbot.waitUntil(lambda: not dialog.isVisible())


def test_startup_update_prompt_remind_later_returns_to_welcome(
    qapp,
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    controller = StudioController(qapp)
    fpvs_root_dir = tmp_path / "fpvs-root"
    fpvs_root_dir.mkdir(parents=True, exist_ok=True)
    controller.save_fpvs_root_dir(fpvs_root_dir)
    controller._startup_update_check_callback = _available_update
    original_exec = UpdateDialog.exec
    dialog_versions: list[str] = []

    def _click_remind_later(dialog: UpdateDialog) -> int:
        dialog_versions.append(dialog.current_version_label.text())
        QTimer.singleShot(0, dialog.close_button.click)
        return original_exec(dialog)

    monkeypatch.setattr(UpdateDialog, "exec", _click_remind_later)

    controller.show_welcome()
    assert controller.welcome_window is not None
    qtbot.addWidget(controller.welcome_window)

    qtbot.waitUntil(lambda: bool(dialog_versions), timeout=5000)
    qtbot.waitUntil(lambda: controller._startup_update_job is None, timeout=5000)

    assert dialog_versions == ["0.9.0b1"]
    assert controller.welcome_window.isVisible()


def test_update_dialog_action_buttons_fit_text_at_compact_width(qtbot) -> None:
    dialog = UpdateDialog(auto_check=False, initial_result=_available_update())
    qtbot.addWidget(dialog)
    dialog.resize(dialog.minimumSizeHint())
    dialog.show()
    qtbot.waitUntil(lambda: dialog.close_button.width() > 0)
    assert dialog.download_button.text() == "Update Now"
    assert not hasattr(dialog, "install_button")

    for button in (
        dialog.check_button,
        dialog.download_button,
        dialog.close_button,
    ):
        required_width = button.fontMetrics().horizontalAdvance(button.text()) + 20
        assert button.width() >= required_width, button.text()


def test_startup_update_check_is_silent_when_no_update_or_error(
    qapp,
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    exec_calls: list[str] = []

    monkeypatch.setattr(
        "fpvs_studio.gui.controller.UpdateDialog.exec",
        lambda _dialog: exec_calls.append("dialog"),
    )

    callbacks: list[Callable[[Event], UpdateCheckResult]] = []
    callback_calls: list[int] = []

    def _no_update(_cancel_event: Event) -> UpdateCheckResult:
        callback_calls.append(0)
        return UpdateCheckResult(
            current_version="0.9.1b4",
            latest_version="0.9.1b4",
            update_available=False,
            release_url=None,
            release_notes_summary="",
            installer_asset=None,
            is_prerelease=True,
        )

    def _update_error(_cancel_event: Event) -> UpdateCheckResult:
        callback_calls.append(1)
        raise RuntimeError("network unavailable")

    callbacks.extend((_no_update, _update_error))
    for index, callback in enumerate(callbacks):
        controller = StudioController(qapp)
        fpvs_root_dir = tmp_path / f"fpvs-root-{index}"
        fpvs_root_dir.mkdir(parents=True, exist_ok=True)
        controller.save_fpvs_root_dir(fpvs_root_dir)
        controller._startup_update_check_callback = callback

        controller.show_welcome()
        assert controller.welcome_window is not None
        qtbot.addWidget(controller.welcome_window)

        qtbot.waitUntil(
            lambda target=controller, expected_index=index: (
                expected_index in callback_calls
                and target._startup_update_check_started
                and target._startup_update_job is None
            ),
            timeout=5000,
        )

    assert exec_calls == []


def test_update_dialog_downloads_then_launches_installer(
    qtbot,
    monkeypatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args: pytest.fail("The combined action needs no prompt"),
    )
    installer_path = tmp_path / "FPVS-Studio-Setup-0.9.0b2.exe"
    installer_path.write_bytes(b"installer")
    launched: list[Path] = []
    quit_calls: list[str] = []
    worker_threads: list[QThread] = []
    gui_threads: list[QThread] = []

    def _download(asset, progress, cancel_event):
        worker_threads.append(QThread.currentThread())
        assert isinstance(cancel_event, Event)
        return _download_with_progress(installer_path, progress, asset)

    def _launch(downloaded, cancel_event):
        worker_threads.append(QThread.currentThread())
        assert isinstance(cancel_event, Event)
        launched.append(downloaded.path)

    def _save() -> bool:
        gui_threads.append(QThread.currentThread())
        return True

    dialog = UpdateDialog(
        auto_check=False,
        check_callback=_available_update,
        download_callback=_download,
        installer_launcher=_launch,
        on_before_install=_save,
        quit_app=lambda: quit_calls.append("quit"),
    )
    qtbot.addWidget(dialog)
    dialog.show()

    dialog.start_update_check()
    qtbot.waitUntil(lambda: dialog.download_button.isEnabled())
    assert dialog.title_label.text() == "Update available"
    assert dialog.status_label.isHidden()
    assert "0.9.0b1" in dialog.current_version_label.text()
    assert "0.9.0b2" in dialog.latest_version_label.text()
    assert dialog.findChild(QPlainTextEdit) is None
    assert dialog.release_notes_button.isEnabled()
    assert dialog.close_button.text() == "Remind Me Later"

    assert dialog.download_button.text() == "Update Now"
    assert not hasattr(dialog, "install_button")
    dialog.download_button.click()

    qtbot.waitUntil(lambda: quit_calls == ["quit"])
    assert launched == [installer_path]
    assert quit_calls == ["quit"]
    assert all(thread is not dialog.thread() for thread in worker_threads)
    assert gui_threads == [dialog.thread()]


def test_update_dialog_reports_no_update(qtbot) -> None:
    dialog = UpdateDialog(
        auto_check=False,
        check_callback=lambda _cancel: UpdateCheckResult(
            current_version="0.9.0b1",
            latest_version="0.9.0b1",
            update_available=False,
            release_url=None,
            release_notes_summary="",
            installer_asset=None,
            is_prerelease=True,
        ),
    )
    qtbot.addWidget(dialog)
    dialog.show()

    dialog.start_update_check()
    qtbot.waitUntil(lambda: dialog.title_label.text() == "Studio is up to date")

    assert dialog.download_button.isEnabled() is False
    assert dialog.close_button.text() == "Close"


def test_update_dialog_reports_manual_server_error(qtbot) -> None:
    dialog = UpdateDialog(
        auto_check=False,
        check_callback=lambda _cancel: (_ for _ in ()).throw(
            ConnectionError("network unavailable"),
        ),
    )
    qtbot.addWidget(dialog)
    dialog.show()

    dialog.start_update_check()
    qtbot.waitUntil(
        lambda: "online service" in dialog.status_label.text()
    )

    assert "internet connection" in dialog.detail_label.text()
    assert "network unavailable" not in dialog.detail_label.text()
    assert "network unavailable" in dialog.detail_label.toolTip()
    assert dialog.download_button.isEnabled() is False
    assert dialog.close_button.text() == "Close"


def _download_with_progress(
    installer_path: Path,
    progress: Callable[[int, int | None], None],
    asset: InstallerAsset,
) -> DownloadedInstaller:
    size = installer_path.stat().st_size
    progress(size // 2, size)
    progress(size, size)
    return DownloadedInstaller(
        path=installer_path,
        size_bytes=size,
        sha256=hashlib.sha256(installer_path.read_bytes()).hexdigest(),
        asset=asset,
    )


_UNSET = object()


class _DeferredUpdateJob(UpdateJob):
    """A deterministic worker double: callback return and thread finish are separate."""

    def start(self) -> None:
        self._started = True
        self._running = True

    def run_callback(self) -> None:
        assert self._started
        try:
            if self.cancel_event.is_set():
                raise UpdateCancelled("Canceled before starting.")
            self._outcome.value = self.callback(self.progress_changed.emit, self.cancel_event)
        except Exception as error:
            self._outcome.error = error

    def finish(self, value: object = _UNSET, error: Exception | None = None) -> None:
        assert self._started
        if value is not _UNSET:
            self._outcome.value = value
        if error is not None:
            self._outcome.error = error
        self._finish()


@pytest.fixture
def deferred_updates(qapp, qtbot, monkeypatch):
    # Drain the previous window before capturing the shared application quit policy.
    qapp.processEvents()
    owner = getattr(qapp, "_fpvs_update_lifecycle", None)
    if owner is not None:
        qtbot.waitUntil(lambda: not owner.has_active_jobs)
    jobs: list[_DeferredUpdateJob] = []
    quit_calls: list[str] = []
    original_auto_quit = qapp.quitOnLastWindowClosed()
    qapp.setQuitOnLastWindowClosed(False)

    def _create_job(*args, **kwargs):
        # A preceding project window can still have queued work on the app lifecycle.
        # The fixture only drains its own jobs. Never strand another owner's worker.
        if kwargs.get("parent") is not lifecycle:
            return UpdateJob(*args, **kwargs)
        job = _DeferredUpdateJob(*args, **kwargs)
        jobs.append(job)
        return job

    monkeypatch.setattr(lifecycle_module, "UpdateJob", _create_job)
    lifecycle = UpdateLifecycle(qapp, quit_callback=lambda: quit_calls.append("quit"))
    monkeypatch.setattr(controller_module, "update_lifecycle", lambda _app: lifecycle)
    yield lifecycle, jobs, quit_calls

    qtbot.waitUntil(lambda: all(job._started for job in lifecycle._jobs))
    for job in tuple(lifecycle._jobs):
        job.cancel()
        job.finish(error=UpdateCancelled("Test teardown cancellation."))
    qtbot.waitUntil(lambda: not lifecycle.has_active_jobs)
    qapp.processEvents()
    qapp.removeEventFilter(lifecycle)
    qapp.lastWindowClosed.disconnect(lifecycle._last_window_closed)
    qapp.aboutToQuit.disconnect(lifecycle._about_to_quit)
    lifecycle.deleteLater()
    qapp.setQuitOnLastWindowClosed(original_auto_quit)


def test_failed_checks_retry_then_return_to_daily_checks(
    qapp, qtbot, monkeypatch, deferred_updates,
) -> None:
    lifecycle, jobs, quit_calls = deferred_updates
    controller = StudioController(qapp)
    updates = controller._updates
    monkeypatch.setattr(UpdateDialog, "exec", lambda _self: pytest.fail("Unexpected prompt"))
    controller._start_startup_update_check()
    for seconds in (300, 1800, 7200, 7200):
        qtbot.waitUntil(lambda: jobs[-1].is_running)
        jobs[-1].finish(error=UpdateError("Could not reach GitHub Releases: private host"))
        assert "internet connection" in updates.status()
        assert "private host" not in updates.status()
        assert updates._timer.isSingleShot() and updates._timer.interval() == seconds * 1000
        updates._timer.stop()
        updates._due()
    qtbot.waitUntil(lambda: jobs[-1].is_running)
    jobs[-1].finish(value=replace(_available_update(), update_available=False))
    assert len(jobs) == 5
    assert "Last successful check" in updates.status()
    assert "retry" not in updates.status()
    assert updates._timer.interval() == 86_400_000
    updates._due()
    qtbot.waitUntil(lambda: jobs[-1].is_running)
    jobs[-1].finish(error=TimeoutError("private host"))
    assert "Last successful check" in updates.status() and "timed out" in updates.status()
    assert updates._timer.interval() == 300_000
    lifecycle.manual_check_requested.emit()
    lifecycle.manual_check_finished.emit(UpdateTaskResult(cancelled=True))
    assert updates._timer.interval() == 300_000 and "timed out" in updates.status()
    assert updates._timestamp("failedAt") > 0
    assert not any(
        "private host" in str(controller._settings.value(key))
        for key in controller._settings.allKeys() if key.startswith("studioUpdates/")
    )
    assert not quit_calls
    lifecycle.request_shutdown()
    updates._due()
    assert not updates._timer.isActive() and len(jobs) == 6


def test_reminder_survives_restart_and_newer_releases_override_it(
    controller, qtbot, monkeypatch,
) -> None:
    clock = [1_800_000_000]
    monkeypatch.setattr(reminders_module, "time", SimpleNamespace(time=lambda: clock[0]))
    result = replace(_available_update(), latest_version="9.0.0")
    prompts = []

    def _later(dialog):
        prompts.append(dialog._result.latest_version)
        dialog.close_button.click()
        return 0

    monkeypatch.setattr(UpdateDialog, "exec", _later)
    updates = controller._updates
    updates.checked(UpdateTaskResult(value=result), automatic=True)
    assert prompts == ["9.0.0"]
    assert controller.welcome_window.update_button.isVisible()
    assert "9.0.0" in controller.welcome_window.update_button.text()
    assert updates._timer.interval() == 86_400_000
    updates.stop()
    controller._settings.sync()
    clock[0] += 3600
    restarted = StudioController(QApplication.instance())
    restarted.startup_update_checks_enabled = False
    restarted.show_welcome()
    qtbot.addWidget(restarted.welcome_window)
    assert restarted.welcome_window.update_button.isVisible()
    resumed = restarted._updates
    resumed.checked(UpdateTaskResult(value=result), automatic=True)
    assert resumed._timer.interval() == 23 * 3600 * 1000
    assert prompts == ["9.0.0"]
    clock[0] += 23 * 3600
    resumed.checked(UpdateTaskResult(value=result), automatic=True)
    assert prompts == ["9.0.0", "9.0.0"]
    newer = replace(result, latest_version="9.0.1")
    resumed.checked(UpdateTaskResult(value=newer), automatic=True)
    assert prompts[-1] == "9.0.1"
    resumed.checked(UpdateTaskResult(error=ConnectionError()))
    assert "9.0.1" in restarted.welcome_window.update_button.text()
    resumed.checked(UpdateTaskResult(value=replace(newer, update_available=False)))
    assert restarted.welcome_window.update_button.isHidden()
    resumed.stop()


def test_session_blocks_pending_checks_and_defers_inflight_results(
    controller, qtbot, tmp_path, monkeypatch,
) -> None:
    _document, window = open_created_project(controller, qtbot, tmp_path)
    qtbot.waitUntil(window.isVisible)
    prompts = []
    monkeypatch.setattr(UpdateDialog, "exec", lambda dialog: prompts.append(dialog))
    monkeypatch.setattr(window, "is_launch_busy", lambda: True)
    updates = controller._updates
    due = []
    updates.check_due.connect(lambda: due.append(True))
    updates._due()
    assert not due and updates._timer.interval() == 15_000
    window.check_updates_action.trigger()
    controller._handle_startup_update_check_finished(UpdateTaskResult(value=_available_update()))
    assert not prompts and not updates.available
    monkeypatch.setattr(window, "is_launch_busy", lambda: False)
    monkeypatch.setattr(window, "_launch_after_session_seed_ready", True)
    updates._due()
    assert not prompts and not due
    monkeypatch.setattr(window, "_launch_after_session_seed_ready", False)
    updates._due()
    assert len(prompts) == 1 and not due
    assert prompts[0]._job is None and prompts[0].parent() is window
    assert "0.9.0b2 available" in window.check_updates_action.text()
    updates.checked(UpdateTaskResult(value=replace(_available_update(), update_available=False)))
    assert window.check_updates_action.text() == "Check for Updates"


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("size", [(760, 520), (1120, 720)])
def test_welcome_and_diagnostics_refresh_after_manual_check(
    qapp, qtbot, tmp_path, monkeypatch, theme, size,
) -> None:
    controller = StudioController(qapp)
    controller.startup_update_checks_enabled = False
    controller.set_theme_mode(theme)
    controller.save_fpvs_root_dir(tmp_path)
    updates = controller._updates
    updates.checked(UpdateTaskResult(value=replace(_available_update(), latest_version="9.0.0")))
    controller.show_welcome()
    welcome = controller.welcome_window
    qtbot.addWidget(welcome)
    welcome.resize(*size)
    qapp.processEvents()
    assert welcome.size().toTuple() == size
    assert welcome.update_button.isVisible()
    assert_visible_children_within_parent(welcome)
    parents = []

    attempts = []

    def _metadata(_progress, _cancel):
        attempts.append(True)
        if len(attempts) == 1:
            raise UpdateError("GitHub update check timed out.")
        return replace(_available_update(), update_available=False)

    def _check(dialog):
        parents.append(dialog.parent())
        dialog.show()
        qtbot.waitUntil(lambda: len(attempts) == len(parents) and dialog._job is None)
        assert not dialog.download_button.isEnabled()
        dialog.close()
        return 0

    def _inspect(settings):
        settings_size = (860, 560) if size == (760, 520) else (1000, 680)
        settings.resize(*settings_size)
        settings.show()
        qapp.processEvents()
        assert settings.size().toTuple() == settings_size
        status = settings.findChild(reminders_module.UpdateStatus)
        assert status.isVisible() and status.check_button.isVisible()
        assert "timed out" in status.details.text()
        assert "Last successful check" in status.details.text()
        assert_visible_children_within_parent(status)
        assert status.details.height() + 1 >= status.details.heightForWidth(status.details.width())
        assert status.check_button.width() >= status.check_button.minimumSizeHint().width()
        status.check_button.click()
        assert parents == [welcome, settings]
        assert "timed out" not in status.details.text()
        assert welcome.update_button.isHidden()
        settings.close()
        return 0

    monkeypatch.setattr(dialog_module, "_check_update", _metadata)
    monkeypatch.setattr(UpdateDialog, "exec", _check)
    monkeypatch.setattr(controller_module.AppSettingsDialog, "exec", _inspect)
    welcome.update_button.click()
    controller.show_settings_dialog(initial_category="Diagnostics")
    assert len(attempts) == len(parents) == 2 and updates._timer.interval() == 86_400_000
    updates.stop()


def test_disabled_channel_and_bad_reminder_state_cannot_start_checks(controller) -> None:
    settings = controller._settings
    prefix = controller._updates._prefix
    settings.setValue(prefix + "available", "not a release")
    settings.setValue(prefix + "until", "broken")
    settings.setValue(prefix + "success", 10**12)
    for enabled in (True, False):
        monitor = reminders_module.UpdateReminders(
            settings, enabled=enabled, busy=lambda: False, parent=controller,
        )
        assert not monitor.available
        if enabled:
            assert "No successful" in monitor.status()
            assert not monitor._timestamp("until")
        else:
            monitor.manual_started()
            monitor.checked(UpdateTaskResult(value=_available_update()), automatic=True)
            monitor._due()
            assert not monitor.available and not monitor._timer.isActive()
            assert "Preview" in monitor.status()


def test_preview_cannot_offer_stable_installer(qapp, qtbot, tmp_path, monkeypatch):
    from fpvs_studio.gui import main_window

    monkeypatch.setattr(controller_module, "IS_PREVIEW", True)
    monkeypatch.setattr(main_window, "IS_PREVIEW", True)
    monkeypatch.setattr(UpdateDialog, "exec", lambda _self: pytest.fail("Stable update prompt"))
    controller = StudioController(qapp)
    controller.save_fpvs_root_dir(tmp_path)
    controller._startup_update_check_callback = lambda _cancel: pytest.fail("Stable lookup")
    controller.show_welcome()
    qtbot.addWidget(controller.welcome_window)
    assert not controller._updates.enabled
    assert controller.welcome_window.update_button.isHidden()
    controller._updates.manual_requested.emit(controller.welcome_window)
    controller._updates._due()
    assert not controller._startup_update_check_started
    assert not controller._updates._timer.isActive()
    status = reminders_module.UpdateStatus(controller._updates, controller.welcome_window)
    assert status.check_button.isHidden() and "Preview" in status.details.text()
    _document, window = open_created_project(controller, qtbot, tmp_path)
    assert not window.check_updates_action.isEnabled()
    window.show_update_dialog()


def _downloaded_fixture(tmp_path: Path) -> DownloadedInstaller:
    asset = _available_update().installer_asset
    assert asset is not None and asset.sha256 is not None
    return DownloadedInstaller(
        path=tmp_path / asset.name,
        size_bytes=9,
        sha256=asset.sha256,
        asset=asset,
    )


def test_shutdown_flushes_bounded_local_persistence(qtbot, deferred_updates) -> None:
    lifecycle, jobs, quit_calls = deferred_updates
    writes = []
    lifecycle.shutdown_started.connect(lambda: lifecycle.start_task(
        lambda _progress, _cancel: writes.append("saved"), finish_on_shutdown=True,
    ))
    lifecycle._about_to_quit()  # Includes direct exit with no earlier jobs.
    assert lifecycle.has_active_jobs
    assert not jobs[0].cancel_event.is_set()
    qtbot.waitUntil(lambda: jobs[0].is_running)
    jobs[0].run_callback()
    assert writes == ["saved"]
    assert quit_calls == []
    jobs[0].finish()
    qtbot.waitUntil(lambda: quit_calls == ["quit"])


@pytest.mark.parametrize("metadata", ["missing-asset", "missing-digest", "invalid-digest"])
def test_new_release_without_trusted_installer_metadata_is_not_reported_as_current(
    qtbot, monkeypatch, metadata,
) -> None:
    result = _available_update()
    assert result.installer_asset is not None
    asset = None if metadata == "missing-asset" else replace(
        result.installer_asset,
        sha256=None if metadata == "missing-digest" else "not-a-valid-digest",
    )
    result = replace(result, installer_asset=asset)
    dialog = UpdateDialog(auto_check=False, initial_result=result)
    qtbot.addWidget(dialog)
    dialog.show()
    opened: list[str] = []
    monkeypatch.setattr(
        "fpvs_studio.gui.update_dialog.QDesktopServices.openUrl",
        lambda url: opened.append(url.toString()),
    )

    assert dialog.title_label.text() == "Update available"
    assert dialog.status_label.text() == (
        "The installer could not be verified. See the release page for details."
    )
    assert dialog.download_size_label.isHidden()
    assert not dialog.download_button.isEnabled()
    assert dialog.release_notes_button.isEnabled()
    dialog.release_notes_button.click()
    assert opened == [result.release_url]


@pytest.mark.parametrize("action", ["button", "window", "escape"])
@pytest.mark.parametrize("operation", ["check", "download", "install"])
def test_close_cancels_but_keeps_dialog_alive_until_worker_finishes(
    qtbot, tmp_path, deferred_updates, action, operation,
) -> None:
    lifecycle, jobs, quit_calls = deferred_updates
    dialog = UpdateDialog(auto_check=False, initial_result=_available_update(), lifecycle=lifecycle)
    qtbot.addWidget(dialog)
    dialog.show()
    if operation == "check":
        dialog.start_update_check()
    elif operation == "download":
        dialog.start_download()
    else:
        dialog._handle_download_result(_downloaded_fixture(tmp_path))
        dialog.install_and_restart()
    job = jobs[-1]
    qtbot.waitUntil(lambda: job.is_running)

    if action == "button":
        dialog.close_button.click()
    elif action == "window":
        dialog.close()
    else:
        qtbot.keyClick(dialog, Qt.Key.Key_Escape)

    assert job.cancel_event.is_set()
    assert dialog.isVisible()
    assert dialog.close_button.text() == "Canceling..."
    assert not dialog.close_button.isEnabled()
    assert lifecycle.has_active_jobs
    assert quit_calls == []

    job.finish(error=UpdateCancelled("Canceled safely."))
    qtbot.waitUntil(lambda: not dialog.isVisible())
    assert not lifecycle.has_active_jobs
    assert dialog._job is None
    assert quit_calls == []


def test_download_result_starts_install_only_after_its_worker_finishes(
    qtbot, tmp_path, deferred_updates,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    events: list[str] = []
    downloaded = _downloaded_fixture(tmp_path)
    dialog = UpdateDialog(
        auto_check=False,
        initial_result=_available_update(),
        lifecycle=lifecycle,
        download_callback=lambda _asset, _progress, _cancel: downloaded,
        installer_launcher=lambda _downloaded, _cancel: events.append("launch"),
        on_before_install=lambda: events.append("save") or True,
        quit_app=lambda: events.append("quit"),
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.start_download()
    job = jobs[-1]
    qtbot.waitUntil(lambda: job.is_running)
    job.run_callback()

    assert not dialog.download_button.isEnabled()
    assert dialog._downloaded_installer is None
    dialog.install_and_restart()
    dialog.start_download()
    assert events == []
    assert len(jobs) == 1

    job.finish()
    assert events == ["save"]
    assert dialog._downloaded_installer is downloaded
    assert len(jobs) == 2
    assert dialog._task_kind == "install"
    install_job = jobs[-1]
    qtbot.waitUntil(lambda: install_job.is_running)
    install_job.run_callback()
    assert events == ["save", "launch"]
    install_job.finish()
    qtbot.waitUntil(lambda: events == ["save", "launch", "quit"])


def test_canceled_save_keeps_the_verified_download_for_single_action_retry(
    qtbot, tmp_path, deferred_updates,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    downloaded = _downloaded_fixture(tmp_path)
    events: list[str] = []

    def download(_asset, _progress, _cancel):
        events.append("download")
        return downloaded

    def save():
        events.append("save")
        dialog.start_download()
        dialog.start_update_check()
        dialog.install_and_restart()
        return events.count("save") == 2

    dialog = UpdateDialog(
        auto_check=False, initial_result=_available_update(), lifecycle=lifecycle,
        download_callback=download,
        installer_launcher=lambda _downloaded, _cancel: events.append("launch"),
        on_before_install=save, quit_app=lambda: events.append("quit"),
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.download_button.click()
    qtbot.waitUntil(lambda: jobs[0].is_running)
    jobs[0].run_callback()
    jobs[0].finish()
    assert events == ["download", "save"]
    assert len(jobs) == 1
    assert dialog._job is None
    assert not dialog._preparing_install
    assert dialog._downloaded_installer is downloaded
    assert dialog.download_button.isEnabled()

    dialog.download_button.click()
    assert events == ["download", "save", "save"]
    assert len(jobs) == 2
    assert dialog._task_kind == "install"
    qtbot.waitUntil(lambda: jobs[1].is_running)
    jobs[1].run_callback()
    assert events == ["download", "save", "save", "launch"]
    jobs[1].finish()
    qtbot.waitUntil(lambda: events == ["download", "save", "save", "launch", "quit"])


def test_cancel_wins_over_a_download_result_not_yet_delivered(
    qtbot, tmp_path, deferred_updates,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    dialog = UpdateDialog(
        auto_check=False,
        initial_result=_available_update(),
        lifecycle=lifecycle,
        download_callback=lambda _asset, _progress, _cancel: _downloaded_fixture(tmp_path),
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.start_download()
    job = jobs[-1]
    qtbot.waitUntil(lambda: job.is_running)
    job.run_callback()
    dialog.reject()
    job.finish()

    assert not dialog.isVisible()
    assert dialog._downloaded_installer is None


def test_launch_success_survives_late_cancel_and_quits_only_after_finish(
    qtbot, tmp_path, deferred_updates,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    events: list[str] = []
    dialog = UpdateDialog(
        auto_check=False,
        initial_result=_available_update(),
        lifecycle=lifecycle,
        installer_launcher=lambda _downloaded, _cancel: events.append("launch"),
        on_before_install=lambda: events.append("save") or True,
        quit_app=lambda: events.append("quit"),
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog._handle_download_result(_downloaded_fixture(tmp_path))
    dialog.install_and_restart()
    assert events == ["save"]
    job = jobs[-1]
    qtbot.waitUntil(lambda: job.is_running)
    job.run_callback()
    assert events == ["save", "launch"]
    dialog.close()
    assert job.cancel_event.is_set()
    assert events == ["save", "launch"]

    job.finish()
    qtbot.waitUntil(lambda: events == ["save", "launch", "quit"])
    assert not dialog.isVisible()
    assert not lifecycle.has_active_jobs


@pytest.mark.parametrize("operation", ["check", "download", "install"])
def test_parent_destruction_cancels_without_destroying_or_orphaning_worker(
    qtbot, tmp_path, deferred_updates, operation,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    parent = QWidget()
    qtbot.addWidget(parent)
    parent.show()
    dialog = UpdateDialog(
        parent=parent, auto_check=False, initial_result=_available_update(), lifecycle=lifecycle
    )
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.show()
    if operation == "check":
        dialog.start_update_check()
    elif operation == "download":
        dialog.start_download()
    else:
        dialog._handle_download_result(_downloaded_fixture(tmp_path))
        dialog.install_and_restart()
    job = jobs[-1]
    qtbot.waitUntil(lambda: job.is_running)
    parent.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    assert not isValid(dialog)
    assert job.cancel_event.is_set()
    assert lifecycle.has_active_jobs
    job.finish(error=UpdateCancelled("Canceled after parent destruction."))
    assert not lifecycle.has_active_jobs


def test_committed_launch_still_quits_when_its_dialog_was_destroyed(
    qtbot, tmp_path, deferred_updates,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    events: list[str] = []
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = UpdateDialog(
        parent=parent,
        auto_check=False,
        initial_result=_available_update(),
        lifecycle=lifecycle,
        installer_launcher=lambda _downloaded, _cancel: events.append("launch"),
        quit_app=lambda: events.append("quit"),
    )
    dialog._handle_download_result(_downloaded_fixture(tmp_path))
    dialog.install_and_restart()
    job = jobs[-1]
    qtbot.waitUntil(lambda: job.is_running)
    job.run_callback()
    parent.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(dialog)
    job.finish()
    qtbot.waitUntil(lambda: events == ["launch", "quit"])
    assert not lifecycle.has_active_jobs


@pytest.mark.parametrize("interruption", ["close", "destroy", "shutdown"])
def test_install_save_interruption_cannot_start_a_hidden_launch(
    qtbot, tmp_path, deferred_updates, interruption,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    parent = QWidget()
    if interruption != "destroy":
        qtbot.addWidget(parent)
    dialog = UpdateDialog(
        parent=parent, auto_check=False, initial_result=_available_update(), lifecycle=lifecycle
    )
    dialog._handle_download_result(_downloaded_fixture(tmp_path))

    def _interrupt() -> None:
        if interruption == "close":
            dialog.reject()
        elif interruption == "destroy":
            parent.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        else:
            lifecycle.request_shutdown()

    def _save() -> bool:
        _interrupt()
        return True

    dialog._on_before_install = _save
    dialog.install_and_restart()
    assert not jobs
    assert not lifecycle.has_active_jobs


def test_large_download_byte_counts_are_scaled_without_qt_integer_overflow(
    qtbot, tmp_path, deferred_updates,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    dialog = UpdateDialog(
        auto_check=False, initial_result=_available_update(), lifecycle=lifecycle,
        on_before_install=lambda: False,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.start_download()
    job = jobs[-1]
    qtbot.waitUntil(lambda: job.is_running)
    total = 4 * 1024**3
    job.progress_changed.emit(3 * 1024**3, total)
    assert dialog.progress_bar.maximum() == 1000
    assert dialog.progress_bar.value() == 750
    assert dialog.progress_bar.isTextVisible()
    assert dialog.progress_bar.text() == "75%"
    job.progress_changed.emit(total + 1, total)
    assert dialog.progress_bar.value() == 1000
    job.progress_changed.emit(total, None)
    assert dialog.progress_bar.maximum() == 0
    job.finish(replace(_downloaded_fixture(tmp_path), size_bytes=total))
    assert dialog.progress_bar.maximum() == dialog.progress_bar.value() == 1000


@pytest.mark.parametrize("motion_enabled", [True, False])
def test_download_motion_respects_preference_and_stops_when_hidden_or_complete(
    qtbot, deferred_updates, monkeypatch, motion_enabled,
) -> None:
    monkeypatch.setattr(
        "fpvs_studio.gui.update_progress.widget_animation_duration",
        lambda _widget, limit: limit if motion_enabled else 0,
    )
    lifecycle, jobs, _ = deferred_updates
    dialog = UpdateDialog(auto_check=False, initial_result=_available_update(), lifecycle=lifecycle)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.start_download()
    assert dialog.status_label.text() == "Downloading the update..."
    qtbot.waitUntil(lambda: jobs[-1].is_running)
    job = jobs[-1]
    bar = dialog.progress_bar
    assert bar.accessibleName() == "Update progress"
    assert bar.isVisible()
    state = QAbstractAnimation.State
    active_state = state.Running if motion_enabled else state.Stopped
    job.progress_changed.emit(25, 100)
    assert bar.text() == "25%"
    assert bar._animation.state() == active_state
    bar.hide()
    assert bar._animation.state() == state.Stopped
    bar.show()
    assert bar._animation.state() == active_state
    job.progress_changed.emit(100, 100)
    assert bar.text() == "100%"
    assert bar._animation.state() == state.Stopped


@pytest.mark.parametrize("source", ["dialog", "startup"])
def test_metadata_callback_receives_the_worker_cancellation_event(
    qapp, qtbot, deferred_updates, source,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    events: list[Event] = []

    def _check(cancel_event: Event) -> UpdateCheckResult:
        events.append(cancel_event)
        return replace(_available_update(), update_available=False)

    if source == "dialog":
        dialog = UpdateDialog(auto_check=False, check_callback=_check, lifecycle=lifecycle)
        qtbot.addWidget(dialog)
        dialog.start_update_check()
    else:
        controller = StudioController(qapp)
        controller._startup_update_check_callback = _check
        controller._start_startup_update_check()
    job = jobs[-1]
    assert job.thread() is qapp.thread()
    assert job.worker_thread is None  # The fake job deliberately creates no native worker.
    qtbot.waitUntil(lambda: job.is_running)
    job.run_callback()
    assert events == [job.cancel_event]
    job.finish()
    assert not lifecycle.has_active_jobs


@pytest.mark.parametrize("shutdown", ["quit_event", "last_window", "about_to_quit"])
def test_application_shutdown_cancels_all_jobs_and_defers_quit(
    qapp, qtbot, deferred_updates, shutdown,
) -> None:
    lifecycle, jobs, quit_calls = deferred_updates
    qapp.setQuitOnLastWindowClosed(True)
    lifecycle.start_task(lambda _progress, _cancel: None)
    lifecycle.start_task(lambda _progress, _cancel: None)
    qtbot.waitUntil(lambda: all(job.is_running for job in jobs))
    assert not qapp.quitOnLastWindowClosed()

    if shutdown == "quit_event":
        QCoreApplication.sendEvent(qapp, QEvent(QEvent.Type.Quit))
    elif shutdown == "last_window":
        qapp.lastWindowClosed.emit()
    else:
        lifecycle._about_to_quit()
    assert lifecycle.is_shutting_down
    assert all(job.cancel_event.is_set() for job in jobs)
    assert quit_calls == []
    with pytest.raises(RuntimeError, match="closing"):
        lifecycle.start_task(lambda _progress, _cancel: None)

    jobs[0].finish()
    qapp.processEvents()
    assert lifecycle.has_active_jobs
    assert quit_calls == []
    jobs[1].finish()
    qtbot.waitUntil(lambda: quit_calls == ["quit"])
    assert not lifecycle.has_active_jobs
    assert qapp.quitOnLastWindowClosed()


def test_root_onboarding_window_transitions_do_not_cancel_startup_work(
    qapp, qtbot, deferred_updates,
) -> None:
    lifecycle, jobs, quit_calls = deferred_updates
    qapp.setQuitOnLastWindowClosed(True)
    lifecycle.begin_startup()
    lifecycle.start_task(lambda _progress, _cancel: None)
    qtbot.waitUntil(lambda: jobs[-1].is_running)
    qapp.lastWindowClosed.emit()
    assert not lifecycle.is_shutting_down
    assert not jobs[-1].cancel_event.is_set()
    jobs[-1].finish()
    assert not qapp.quitOnLastWindowClosed()
    lifecycle.finish_startup()
    assert qapp.quitOnLastWindowClosed()
    assert quit_calls == []


def test_housekeeping_is_offline_once_and_independent_of_root_or_update_check(
    qapp, qtbot, monkeypatch, deferred_updates,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    controller = StudioController(qapp)
    controller.startup_update_checks_enabled = False
    calls: list[tuple[str, Event]] = []

    def _cleanup(version: str, *, cancel_event: Event) -> CacheCleanupResult:
        calls.append((version, cancel_event))
        return CacheCleanupResult()

    controller._startup_cache_cleanup_callback = _cleanup
    monkeypatch.setattr(
        controller, "ensure_fpvs_root_configured", lambda: pytest.fail("Root lookup is not needed")
    )
    controller._startup_update_check_callback = lambda _cancel: pytest.fail("Network is not needed")
    controller.start_update_cache_housekeeping()
    controller.start_update_cache_housekeeping()
    assert len(jobs) == 1
    assert calls == []
    assert not controller._startup_update_check_started
    qtbot.waitUntil(lambda: jobs[0].is_running)
    jobs[0].run_callback()
    assert len(calls) == 1
    assert calls[0][1] is jobs[0].cancel_event
    jobs[0].finish()
    assert controller._startup_cache_job is None
    assert not lifecycle.has_active_jobs


def test_housekeeping_failure_does_not_prompt_or_block_other_startup_work(
    qapp, qtbot, monkeypatch, deferred_updates, caplog,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    controller = StudioController(qapp)
    monkeypatch.setattr(UpdateDialog, "exec", lambda _self: pytest.fail("No cache-error dialog"))
    controller.start_update_cache_housekeeping()
    qtbot.waitUntil(lambda: jobs[0].is_running)
    jobs[0].finish(error=PermissionError("A cache file is locked."))
    assert controller._startup_cache_job is None
    assert not lifecycle.has_active_jobs
    assert "housekeeping could not complete" in caplog.text
    controller._startup_update_check_callback = _available_update
    controller._start_startup_update_check()
    assert controller._startup_update_job is not None


@pytest.mark.parametrize("startup_running", [False, True])
def test_manual_check_supersedes_pending_or_running_startup_scan(
    qapp, qtbot, monkeypatch, deferred_updates, startup_running,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    controller = StudioController(qapp)
    controller._startup_update_check_callback = _available_update
    monkeypatch.setattr(UpdateDialog, "exec", lambda _self: pytest.fail("No duplicate prompt"))
    startup = None
    if startup_running:
        controller._start_startup_update_check()
        startup = jobs[-1]
        qtbot.waitUntil(lambda: startup.is_running)
    dialog = UpdateDialog(auto_check=False, check_callback=_available_update, lifecycle=lifecycle)
    qtbot.addWidget(dialog)
    dialog.start_update_check()
    manual = jobs[-1]
    qtbot.waitUntil(lambda: manual.is_running)
    if startup is not None:
        assert startup.cancel_event.is_set()
        startup.finish(value=_available_update())
    count = len(jobs)
    controller._start_startup_update_check()  # Previously queued startup timer.
    assert len(jobs) == count
    assert not manual.cancel_event.is_set()
    manual.run_callback()
    manual.finish()
    assert dialog.download_button.isEnabled()


def test_canceled_startup_metadata_check_cannot_open_a_late_prompt(
    qapp, qtbot, monkeypatch, deferred_updates,
) -> None:
    lifecycle, jobs, quit_calls = deferred_updates
    controller = StudioController(qapp)
    controller._startup_update_check_callback = _available_update
    monkeypatch.setattr(UpdateDialog, "exec", lambda _self: pytest.fail("No late update dialog"))
    controller._start_startup_update_check()
    job = jobs[-1]
    qtbot.waitUntil(lambda: job.is_running)
    job.run_callback()
    lifecycle.request_shutdown()
    job.finish()
    qtbot.waitUntil(lambda: quit_calls == ["quit"])
    assert controller._startup_update_job is None


@pytest.mark.parametrize("operation", ["download", "install"])
def test_failed_update_stays_recoverable_and_does_not_quit(
    qtbot, tmp_path, deferred_updates, operation,
) -> None:
    lifecycle, jobs, quit_calls = deferred_updates
    dialog = UpdateDialog(auto_check=False, initial_result=_available_update(), lifecycle=lifecycle)
    qtbot.addWidget(dialog)
    dialog.show()
    if operation == "download":
        dialog.start_download()
    else:
        dialog._handle_download_result(_downloaded_fixture(tmp_path))
        dialog.install_and_restart()
    qtbot.waitUntil(lambda: jobs[-1].is_running)
    jobs[-1].finish(error=RuntimeError("The cached installer could not be verified."))
    assert dialog.isVisible()
    assert dialog.download_button.isEnabled()
    assert dialog.check_button.isEnabled()
    assert dialog._downloaded_installer is None
    assert "could not" in dialog.status_label.text()
    assert quit_calls == []


@pytest.mark.parametrize("size", [(600, 270), (620, 280)])
@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_update_dialog_opens_release_notes_without_an_inline_preview(
    qtbot, deferred_updates, monkeypatch, size, background,
) -> None:
    lifecycle, _jobs, _quit_calls = deferred_updates
    notes = (
        "- Simplify the Experiment Library.\n"
        "- Show the current version in restored reports.\n"
        "- Clarify <Space> key prompts in task instructions."
    )
    result = replace(_available_update(), release_notes_summary=notes)
    dialog = UpdateDialog(auto_check=False, initial_result=result, lifecycle=lifecycle)
    qtbot.addWidget(dialog)
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    dialog.setPalette(palette)
    dialog.resize(*size)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.close_button.width() > 0)
    qtbot.wait(1)

    assert dialog.findChild(QPlainTextEdit) is None
    assert dialog.detail_label.isHidden()
    assert dialog.release_notes_button.text() == "Release Notes"
    assert (dialog.width(), dialog.height()) == size
    assert_visible_children_within_parent(dialog)
    opened: list[str] = []
    monkeypatch.setattr(
        "fpvs_studio.gui.update_dialog.QDesktopServices.openUrl",
        lambda url: opened.append(url.toString()),
    )
    assert dialog.release_notes_button.isEnabled()
    dialog.release_notes_button.click()
    assert opened == [result.release_url]


@pytest.mark.parametrize("size", [(600, 270), (620, 280)])
@pytest.mark.parametrize(
    "state",
    [
        "available",
        "patch",
        "full-required",
        "unverifiable",
        "unknown-size",
        "busy",
        "canceling",
        "error",
        "checking-files",
        "download-files",
    ],
)
def test_update_dialog_long_content_fits_minimum_and_default_sizes(
    qtbot,
    tmp_path,
    deferred_updates,
    size,
    state,
) -> None:
    lifecycle, jobs, _quit_calls = deferred_updates
    full_notes = "\n".join([
        "- Improved update integrity and compatible upgrade history.",
        "- Recover interrupted transfers: " + str(tmp_path / ("long-installer-folder-" * 12)),
        "- Preserve installation settings and projects.",
        "- Keep updater recovery actions available.",
        "- Show complete release notes on GitHub.",
        *(f"- Fix display issue {index}." for index in range(24)),
        "- Retain verified hashes for downloaded installers.",
    ])
    result = replace(
        _available_update(),
        current_version="2026.123.456rc987654321",
        latest_version="2027.123.456rc987654321",
        release_notes_summary=full_notes,
    )
    if state == "unverifiable":
        assert result.installer_asset is not None
        result = replace(result, installer_asset=replace(result.installer_asset, sha256=None))
    elif state == "unknown-size":
        assert result.installer_asset is not None
        result = replace(result, installer_asset=replace(result.installer_asset, size_bytes=None))
    elif state == "patch":
        assert result.installer_asset is not None
        result = replace(
            result,
            installer_asset=replace(result.installer_asset, kind="patch", size_bytes=12_500_000),
        )
    elif state == "full-required":
        result = replace(
            result,
            selection_reason=(
                "The installed files do not match the patch. A full update is required."
            ),
        )
    dialog = UpdateDialog(auto_check=False, initial_result=result, lifecycle=lifecycle)
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    if state in {"checking-files", "download-files"}:
        if state == "checking-files":
            dialog.start_update_check()
        else:
            dialog.start_download()
        qtbot.waitUntil(lambda: jobs[-1].is_running)
        status = "Verifying installed files before downloading the patch..."
        jobs[-1].progress_changed.emit(UpdatePhase(status, result), None)
        assert dialog.status_label.text() == status
        assert not dialog.download_button.isEnabled()
        assert dialog.progress_bar.isVisible()
        if state == "checking-files":
            assert dialog.latest_version_label.text() == result.latest_version
    elif state in {"busy", "canceling"}:
        dialog.start_download()
        qtbot.waitUntil(lambda: jobs[-1].is_running)
        if state == "canceling":
            dialog.reject()
        else:
            jobs[-1].progress_changed.emit(37, 100)
            assert dialog.progress_bar.text() == "37%"
    elif state == "error":
        dialog._handle_task_error(RuntimeError(full_notes), "install")
    qtbot.waitUntil(lambda: dialog.close_button.width() > 0)
    # A close request changes wrapped status text after the previous layout.
    # Drain its queued layout request before measuring the new content.
    qtbot.wait(1)

    assert dialog.width() == size[0]
    assert dialog.height() == size[1]
    if state == "patch":
        assert dialog.download_size_label.text() == "12.5 MB"
        assert dialog.download_size_label.isVisible()
        assert dialog.download_button.isEnabled()
    elif state == "full-required":
        assert dialog.download_size_label.isVisible()
        assert dialog.download_size_label.toolTip() == result.selection_reason
        assert dialog.download_button.isEnabled()
    elif state == "unknown-size":
        assert dialog.download_size_heading.isHidden()
        assert dialog.download_size_label.isHidden()
        assert dialog.download_button.isEnabled()
    assert_visible_children_within_parent(dialog)
    for button, height in (
        (dialog.check_button, 32),
        (dialog.download_button, 36),
        (dialog.close_button, 36),
        (dialog.release_notes_button, 32),
    ):
        if button.isVisible():
            assert button.height() == height, button.text()
            assert button.width() >= button.fontMetrics().horizontalAdvance(button.text()) + 20
    for label in dialog.findChildren(QLabel):
        if not label.isVisible():
            continue
        if label.wordWrap():
            assert label.height() + 1 >= label.heightForWidth(label.width()), label.objectName()
        else:
            assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
    assert dialog.findChild(QPlainTextEdit) is None
    if state == "error":
        assert full_notes in dialog.detail_label.toolTip()
        assert full_notes not in dialog.detail_label.text()
        assert any(word in dialog.detail_label.text().lower() for word in ("try", "retry"))
    else:
        assert dialog.detail_label.isHidden()


def test_application_starts_cache_work_before_root_setup_and_drains_on_failure(monkeypatch):
    calls: list[str] = []
    pending: list[Callable[[], None]] = []

    class FakeLifecycle:
        has_active_jobs = True
        run_event_loop = UpdateLifecycle.run_event_loop

        def __init__(self, app):
            self._app = app

        def begin_startup(self):
            calls.append("begin-startup")

        def finish_startup(self):
            calls.append("finish-startup")

        def request_shutdown(self):
            calls.append("cancel")

    class FakeApp:
        def exec(self):
            calls.append("event-loop")
            if pending:
                pending.pop(0)()
            else:
                lifecycle.has_active_jobs = False
            return 0

    class FakeController:
        welcome_window = None
        main_window = None

        def __init__(self, _app):
            pass

        def start_update_cache_housekeeping(self):
            calls.append("cache-worker")

        def show_welcome(self):
            calls.append("root-setup")
            raise RuntimeError("Startup was interrupted.")

    app = FakeApp()
    lifecycle = FakeLifecycle(app)
    monkeypatch.setattr(application_module, "create_application", lambda _args: app)
    monkeypatch.setattr(application_module, "StudioController", FakeController)
    monkeypatch.setattr(application_module, "update_lifecycle", lambda _app: lifecycle)
    monkeypatch.setattr(
        application_module, "crash_report_controller", lambda: SimpleNamespace(start=lambda: None),
    )
    monkeypatch.setattr(
        application_module.QTimer, "singleShot", lambda _delay, call: pending.append(call)
    )
    with pytest.raises(RuntimeError, match="interrupted"):
        application_module.run_gui_app([])
    assert calls.index("cache-worker") < calls.index("root-setup")
    assert calls.count("event-loop") == 2
    assert "cancel" in calls
    assert not lifecycle.has_active_jobs


@pytest.mark.parametrize("size", [(600, 300), (620, 320)])
def test_standalone_repair_uses_registered_version_and_full_installer(
    qtbot, deferred_updates, monkeypatch, size
):
    lifecycle, jobs, _ = deferred_updates
    result = replace(_available_update(), current_version="0.9.0b2")
    checks = []

    def check(**kwargs):
        checks.append(kwargs)
        return result

    monkeypatch.setattr("fpvs_studio.gui.updater_window.check_update", check)
    window = UpdaterWindow(auto_check=False, lifecycle=lifecycle)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    window.start_repair_check()
    qtbot.waitUntil(lambda: bool(jobs) and jobs[-1]._started)
    assert not window.repair_button.isEnabled()
    jobs[-1].run_callback()
    jobs[-1].finish()
    assert checks[-1]["repair"] is True
    assert checks[-1]["force_full"] is True
    assert window.current_version_label.text() == "0.9.0b2"
    assert window.title_label.text() == "Repair available"
    assert window.status_label.text() == "Close all Studio windows before installing."
    assert window.download_button.text() == "Download and Install"
    assert window.download_button.isEnabled()
    assert window.repair_button.isEnabled()
    assert not window.progress_bar.isVisible()
    qtbot.wait(1)
    assert_visible_children_within_parent(window)
    window.start_update_check()
    qtbot.waitUntil(lambda: jobs[-1]._started)
    jobs[-1].run_callback()
    jobs[-1].finish()
    assert checks[-1]["repair"] is False
    assert window.download_button.text() == "Download and Install"


def test_standalone_handoff_does_not_claim_to_be_studio(qtbot, deferred_updates, monkeypatch):
    lifecycle, _, _ = deferred_updates
    calls = []
    monkeypatch.setattr(
        "fpvs_studio.gui.updater_window.HelperClient.launch_install",
        lambda _self, downloaded, **kwargs: calls.append(kwargs),
    )
    window = UpdaterWindow(auto_check=False, lifecycle=lifecycle)
    qtbot.addWidget(window)
    window._installer_launcher(object(), Event())
    assert calls[0]["parent_pid"] is None


@pytest.mark.parametrize("size", [(480, 140), (560, 160)])
def test_apply_progress_is_minimal_and_preserves_target_version(
    qtbot, deferred_updates, monkeypatch, size,
):
    monkeypatch.setattr(
        "fpvs_studio.gui.update_progress.widget_animation_duration", lambda _widget, limit: limit,
    )
    lifecycle, jobs, _ = deferred_updates
    window = ApplyUpdateDialog(lambda _progress, _cancel: None, lifecycle=lifecycle)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    qtbot.waitUntil(lambda: bool(jobs) and jobs[-1]._started)
    version = "2026.12.123rc10"
    window._progress(UpdatePhase("Preparing", target_version=version), None)
    assert window.title_label.isVisible()
    assert window.title_label.text() == "Preparing installation"
    assert window.status_label.text() == f"Version {version}"
    assert window.progress_bar.accessibleName() == "Installation progress"
    window._progress(UpdatePhase("Installing; keep this window open", install_committed=True), None)
    assert window.title_label.text() == f"Installing version {version}"
    assert not window.status_label.text()
    assert not window.details_label.isVisible()
    assert not window.repair_button.isVisible()
    assert not window.close_button.isVisible()
    assert window.progress_bar.isVisible()
    assert window.progress_bar.minimum() == window.progress_bar.maximum() == 0
    assert not window.progress_bar.isTextVisible()
    assert window.progress_bar._animation.state() == QAbstractAnimation.State.Running
    if sys.platform == "win32":
        native = wintypes.MSG()
        native.message = window.INSTALL_PROGRESS_MESSAGE
        native.wParam = 37
        window.nativeEvent(b"windows_generic_MSG", addressof(native))
        assert window.progress_bar.maximum() == 0
        window._committed.set()
        for percent, expected in ((0, 0), (37, 37), (99, 99), (100, 99), (101, 99)):
            native.wParam = percent
            assert window.nativeEvent(QByteArray(b"windows_generic_MSG"), addressof(native)) == (
                True, 0,
            )
            assert window.progress_bar.maximum() == 100
            assert window.progress_bar.value() == expected
            assert window.progress_bar.isTextVisible()
            assert window.progress_bar.text() == f"{expected}%"
            assert window.progress_bar._animation.state() == QAbstractAnimation.State.Stopped
    qtbot.wait(1)
    assert (window.width(), window.height()) == size
    assert window.title_label.width() >= window.title_label.fontMetrics().horizontalAdvance(
        window.title_label.text()
    )
    assert window.title_label.height() >= window.title_label.heightForWidth(
        window.title_label.width()
    )
    assert window.status_label.height() >= window.status_label.heightForWidth(
        window.status_label.width()
    )
    assert_visible_children_within_parent(window)
    jobs[-1].finish()
    assert window.title_label.text() == "Update complete"
    assert window.progress_bar.value() == window.progress_bar.maximum() == 100
    assert window.progress_bar.text() == "100%"
    if sys.platform == "win32":
        native.wParam = 37
        window.nativeEvent(b"windows_generic_MSG", addressof(native))
        assert window.progress_bar.text() == "100%"
    assert not window.details_label.isVisible()


@pytest.mark.parametrize("size", [(480, 140), (560, 160)])
def test_apply_progress_failure_keeps_repair_and_complete_error_accessible(
    qtbot, deferred_updates, size
):
    lifecycle, jobs, _ = deferred_updates
    window = ApplyUpdateDialog(lambda _progress, _cancel: None, lifecycle=lifecycle)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    qtbot.waitUntil(lambda: bool(jobs) and jobs[-1]._started)
    error = "Target verification failed. " + "FPVS-Studio-long-file-name.dll " * 60
    jobs[-1].finish(error=UpdateError(error))
    assert window.title_label.text() == "Update failed"
    assert window.details_label.toPlainText() == error
    assert not window.details_label.isVisible()
    assert window.details_button.isVisible()
    assert error not in window.status_label.text()
    assert window.repair_button.isVisible()
    assert window.close_button.isVisible()
    assert window.close_button.isEnabled()
    assert not window.progress_bar.isVisible()
    qtbot.wait(1)
    assert_visible_children_within_parent(window)
    window.details_button.click()
    qtbot.wait(1)
    assert window.details_label.isVisible()
    assert window.details_button.text() == "Hide Details"
    assert_visible_children_within_parent(window)
    window.details_button.click()
    assert not window.details_label.isVisible()


def test_apply_late_cancel_cannot_hide_installer_failure(qtbot, deferred_updates):
    lifecycle, jobs, _ = deferred_updates

    def apply(progress, cancel):
        # Model setup committing before the GUI sees its queued status signal.
        progress(UpdatePhase("Installing FPVS Studio...", install_committed=True), None)
        cancel.set()
        raise UpdateError("The installer did not complete (exit code 12).")

    window = ApplyUpdateDialog(apply, lifecycle=lifecycle)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: bool(jobs) and jobs[-1]._started)
    jobs[-1].run_callback()
    jobs[-1].finish()
    assert "The installer did not complete (exit code 12)." in window.status_label.text()
    assert "canceled" not in window.status_label.text().lower()
    assert "exit code 12" in window.details_label.toPlainText()
    assert window.repair_button.isVisible()


@pytest.mark.parametrize("size", [(480, 140), (560, 160)])
def test_apply_late_cancel_cannot_hide_handoff_timeout(qtbot, deferred_updates, size):
    lifecycle, jobs, _ = deferred_updates

    def apply(_progress, cancel):
        # Studio closes its pipe after receiving the timeout; EOF can mark the
        # shared event canceled before this worker's failure reaches the GUI.
        cancel.set()
        raise UpdateError("GitHub update check timed out.")

    window = ApplyUpdateDialog(apply, lifecycle=lifecycle)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    qtbot.waitUntil(lambda: bool(jobs) and jobs[-1]._started)
    jobs[-1].run_callback()
    jobs[-1].finish()
    assert not window._committed.is_set()
    assert window.status_label.text() != "GitHub update check timed out."
    assert "try again" in window.status_label.text().lower()
    assert window.details_label.toPlainText() == "GitHub update check timed out."
    assert not window.details_label.isVisible()
    assert window.details_button.isVisible()
    assert window.repair_button.isVisible()
    assert window.repair_button.isEnabled()
    assert window.close_button.isVisible()
    assert window.close_button.isEnabled()
    assert not window.progress_bar.isVisible()
    qtbot.wait(1)
    assert_visible_children_within_parent(window)
    for button in (window.repair_button, window.close_button):
        assert button.width() >= button.fontMetrics().horizontalAdvance(button.text())


def test_apply_close_before_deferred_start_does_not_launch(qtbot, deferred_updates):
    lifecycle, jobs, _ = deferred_updates
    window = ApplyUpdateDialog(
        lambda _progress, _cancel: pytest.fail("A dismissed helper must not install"),
        lifecycle=lifecycle,
    )
    qtbot.addWidget(window)
    window.show()
    window.reject()
    qtbot.wait(10)
    assert not jobs


def test_apply_cancel_waits_for_worker_before_close(qtbot, deferred_updates):
    lifecycle, jobs, _ = deferred_updates
    window = ApplyUpdateDialog(lambda _progress, _cancel: None, lifecycle=lifecycle)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: bool(jobs) and jobs[-1]._started)
    window.close()
    assert window.isVisible()
    assert jobs[-1].cancel_event.is_set()
    jobs[-1].finish(error=UpdateCancelled("Canceled before launch"))
    assert "canceled before installation" in window.status_label.text()
    window.close()
    assert not window.isVisible()


@pytest.mark.parametrize("platform,frozen", [
    ("win32", False), ("darwin", False), ("darwin", True), ("linux", False),
])
@pytest.mark.parametrize("size", [(600, 270), (620, 280)])
@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_source_update_prompt_links_notes_and_has_no_installer_action(
    qtbot, monkeypatch, tmp_path, platform, frozen, size, background,
):
    monkeypatch.setattr(helper_client, "sys", SimpleNamespace(platform=platform, frozen=frozen))
    monkeypatch.setattr(dialog_module, "sys", SimpleNamespace(platform=platform))
    notes = "- Preserve existing recording history.\n- Improve source and macOS update guidance."
    result = replace(
        _available_update(), latest_version="2026.12.123rc10", release_notes_summary=notes,
    )
    dialog = UpdateDialog(
        auto_check=False, initial_result=result,
        download_callback=lambda *_a: pytest.fail("Source updates must not download an installer"),
        installer_launcher=lambda *_a: pytest.fail("Source updates must not launch an installer"),
    )
    qtbot.addWidget(dialog)
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    dialog.setPalette(palette)
    dialog.resize(*size)
    dialog.show()
    qtbot.wait(1)
    assert dialog.size().toTuple() == size
    assert "pull the latest changes from the remote Git repository" in dialog.status_label.text()
    assert "restart Studio" in dialog.status_label.text()
    assert "2026.12.123rc10" in dialog.latest_version_label.text()
    assert dialog.release_notes_button.isVisible()
    assert dialog.download_size_label.isHidden()
    assert dialog.download_button.isHidden() and not dialog.download_button.isEnabled()
    assert dialog.check_button.isVisible() and dialog.check_button.isEnabled()
    assert dialog.close_button.text() == "Remind Me Later"
    assert_visible_children_within_parent(dialog)
    for label in dialog.findChildren(QLabel):
        if label.isVisible() and label.wordWrap():
            assert label.height() + 1 >= label.heightForWidth(label.width())
    for button in (dialog.check_button, dialog.close_button, dialog.release_notes_button):
        assert button.width() >= button.fontMetrics().horizontalAdvance(button.text())
    assert result.installer_asset is not None
    cached = DownloadedInstaller(tmp_path / "stale.exe", 1, "a" * 64, result.installer_asset)
    dialog._downloaded_installer = cached
    dialog.start_download()
    dialog.install_and_restart()
    dialog._handle_download_result(cached)
    assert dialog._job is None and dialog._downloaded_installer is None
    assert not dialog._download_available()
    assert not dialog.download_button.isEnabled()


@pytest.mark.parametrize("platform,frozen", [("win32", False), ("darwin", False), ("darwin", True)])
def test_source_startup_update_prompts_to_pull_without_installer(
    qapp, qtbot, monkeypatch, tmp_path, platform, frozen,
):
    monkeypatch.setattr(helper_client, "sys", SimpleNamespace(platform=platform, frozen=frozen))
    monkeypatch.setattr(dialog_module, "sys", SimpleNamespace(platform=platform))
    controller = StudioController(qapp)
    (tmp_path / "studio").mkdir()
    controller.save_fpvs_root_dir(tmp_path / "studio")
    controller._startup_update_check_callback = _available_update
    dialogs = []
    monkeypatch.setattr(UpdateDialog, "exec", lambda dialog: dialogs.append(dialog) or 0)
    controller.show_welcome()
    qtbot.addWidget(controller.welcome_window)
    qtbot.waitUntil(lambda: bool(dialogs))
    dialog = dialogs[0]
    qtbot.addWidget(dialog)
    assert "pull the latest changes" in dialog.status_label.text()
    assert dialog.download_button.isHidden() and not dialog.download_button.isEnabled()


@pytest.mark.parametrize("platform,frozen", [("win32", False), ("darwin", False), ("darwin", True)])
@pytest.mark.parametrize("size", [(600, 300), (620, 320)])
def test_source_standalone_updates_never_check_registered_install_or_repair(
    qtbot, deferred_updates, monkeypatch, platform, frozen, size,
):
    monkeypatch.setattr(helper_client, "sys", SimpleNamespace(platform=platform, frozen=frozen))
    monkeypatch.setattr(dialog_module, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr("fpvs_studio.gui.updater_window.check_update", lambda **_kw: pytest.fail(
        "Source updates must not inspect a registered Windows installation",
    ))
    lifecycle, jobs, _ = deferred_updates
    window = UpdaterWindow(auto_check=False, lifecycle=lifecycle)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    window.start_repair_check()
    assert not jobs
    assert window.repair_button.isHidden() and not window.repair_button.isEnabled()
    window._check_callback = _available_update
    window.start_update_check()
    qtbot.waitUntil(lambda: bool(jobs) and jobs[-1]._started)
    jobs[-1].run_callback()
    jobs[-1].finish()
    assert "pull the latest changes" in window.status_label.text()
    assert "installer" not in window.status_label.text().lower()
    assert window.download_button.isHidden() and not window.download_button.isEnabled()
    assert not window.repair_button.isEnabled()
    qtbot.wait(1)
    assert window.size().toTuple() == size
    assert_visible_children_within_parent(window)


def test_source_canceled_check_keeps_pull_guidance_without_download_wording(
    qtbot, monkeypatch, deferred_updates,
):
    monkeypatch.setattr(helper_client, "sys", SimpleNamespace(platform="darwin", frozen=False))
    lifecycle, jobs, _ = deferred_updates
    dialog = UpdateDialog(auto_check=False, check_callback=_available_update, lifecycle=lifecycle)
    qtbot.addWidget(dialog)
    dialog.start_update_check()
    qtbot.waitUntil(lambda: bool(jobs) and jobs[-1]._started)
    jobs[-1].finish(error=UpdateCancelled("Canceled metadata request"))
    assert "pull the latest changes" in dialog.status_label.text()
    assert "download" not in dialog.status_label.text().lower()
    assert dialog.download_button.isHidden() and not dialog.download_button.isEnabled()


@pytest.mark.parametrize("platform,frozen", [("win32", False), ("darwin", True)])
def test_source_apply_entry_shows_pull_guidance_without_opening_installer(
    qapp, qtbot, monkeypatch, platform, frozen,
):
    monkeypatch.setattr(helper_client, "sys", SimpleNamespace(platform=platform, frozen=frozen))
    monkeypatch.setattr(updater_module, "QApplication", lambda *_a: qapp)
    monkeypatch.setattr(updater_module, "binary_stdio", lambda: pytest.fail(
        "Source mode must not begin an installer handoff",
    ))
    boxes = []

    def capture(box):
        boxes.append(box)
        qtbot.addWidget(box)
        return 0

    monkeypatch.setattr(QMessageBox, "exec", capture)
    assert updater_module.run_updater_gui(apply_mode=True) == 1
    assert len(boxes) == 1
    assert "pull the latest changes" in boxes[0].informativeText()
    assert "download" not in boxes[0].informativeText().lower()


@pytest.mark.parametrize("error", [
    UpdateError("Could not reach GitHub Releases: connection refused"),
    UpdateIntegrityError("Release metadata could not be verified"),
])
def test_source_failed_check_keeps_pull_guidance_without_installer_advice(
    qtbot, monkeypatch, error,
):
    monkeypatch.setattr(helper_client, "sys", SimpleNamespace(platform="darwin", frozen=False))
    dialog = UpdateDialog(auto_check=False)
    qtbot.addWidget(dialog)
    dialog.resize(600, 270)
    dialog.show()
    dialog._handle_task_error(error, "check")
    qtbot.wait(1)
    assert "pull the latest changes" in dialog.status_label.text()
    assert "Check Again" in dialog.detail_label.text()
    assert "installer" not in dialog.detail_label.text().lower()
    assert "Repair" not in dialog.detail_label.text()
    assert str(error) in dialog.detail_label.toolTip()
    assert not dialog.download_button.isEnabled()
    assert_visible_children_within_parent(dialog)
    assert dialog.status_label.height() + 1 >= dialog.status_label.heightForWidth(
        dialog.status_label.width()
    )


def test_about_marks_both_assignments_in_an_old_trigger_conflict(multi_condition_project):
    from fpvs_studio.gui.about_dialog import _project_codes

    project = multi_condition_project
    project.settings.triggers.allow_nonstandard_oddball_trigger_code = True
    project.settings.triggers.oddball_trigger_code = 201
    for condition, code in zip(project.conditions, (56, 56, 57, 201), strict=True):
        condition.trigger_code = code
    rows = _project_codes(project)
    for number in ("56", "201"):
        conflicts = [text for code, text in rows if code == number]
        assert len(conflicts) == 2
        assert all("conflict" in text for text in conflicts)
    assert ("57", "Start — Condition 3") in rows
