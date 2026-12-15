"""Registered coverage for direct, asynchronous access to participant results."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel
from tests.gui.helpers import assert_visible_children_within_parent, open_created_project


class _DeferredTask(QObject):
    succeeded = Signal(object)
    failed = Signal(object)
    finished = Signal()
    instances: list[_DeferredTask] = []

    def __init__(self, *, parent_widget, callback) -> None:
        super().__init__(parent_widget)
        self.callback = callback
        self.started = False
        self.__class__.instances.append(self)

    def start(self) -> None:
        self.started = True

    def complete(self) -> None:
        try:
            result = self.callback()
        except Exception as error:
            self.failed.emit(error)
        else:
            self.succeeded.emit(result)
        self.finished.emit()


def _window(qtbot, controller, tmp_path, monkeypatch):
    document, window = open_created_project(controller, qtbot, tmp_path, "Participant Results")
    _DeferredTask.instances.clear()
    monkeypatch.setattr("fpvs_studio.gui.main_window.BackgroundTask", _DeferredTask)
    return document, window


def test_results_action_checks_active_project_before_opening_workbook(
    qtbot, controller, tmp_path, monkeypatch,
):
    document, window = _window(qtbot, controller, tmp_path, monkeypatch)
    calls = []
    opened = []
    workbook = document.project_root / "logs" / "participant_summary.xlsx"
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.ensure_participant_summary",
        lambda root: calls.append(root) or workbook,
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QDesktopServices.openUrl",
        lambda url: opened.append(url.toLocalFile()) or True,
    )
    assert window.participant_results_action in window.view_menu.actions()
    entry = next(item for item in window._action_palette_entries()
                 if item.action is window.participant_results_action)
    assert "demographics" in entry.keywords

    window.participant_results_action.trigger()
    assert calls == opened == []
    assert not window.participant_results_action.isEnabled()
    assert _DeferredTask.instances[-1].started
    window.open_participant_results()
    assert len(_DeferredTask.instances) == 1

    _DeferredTask.instances[-1].complete()
    assert calls == [document.project_root]
    assert [Path(path) for path in opened] == [workbook]
    assert window.participant_results_action.isEnabled()
    assert window._participant_results_task is None


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (ValueError("No participant results are available. Run a participant session first."),
         "Run a participant session first"),
        (PermissionError("file is locked"), "Close participant_summary.xlsx in Excel"),
    ],
)
def test_results_errors_are_actionable_and_allow_retry(
    qtbot, controller, tmp_path, monkeypatch, failure, expected,
):
    _, window = _window(qtbot, controller, tmp_path, monkeypatch)
    notices = []

    def fail(*_args, **_kwargs):
        raise failure

    monkeypatch.setattr("fpvs_studio.gui.main_window.ensure_participant_summary", fail)
    monkeypatch.setattr(
        window, "_show_participant_results_notice",
        lambda title, text, **kwargs: notices.append(text),
    )
    window.participant_results_action.trigger()
    _DeferredTask.instances[-1].complete()
    assert expected in notices[-1]
    assert window.participant_results_action.isEnabled()
    window.participant_results_action.trigger()
    assert len(_DeferredTask.instances) == 2
    _DeferredTask.instances[-1].complete()


def test_results_do_not_open_after_window_handoff(qtbot, controller, tmp_path, monkeypatch):
    document, window = _window(qtbot, controller, tmp_path, monkeypatch)
    opened = []
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.ensure_participant_summary",
        lambda *_args, **_kwargs: document.project_root / "logs" / "participant_summary.xlsx",
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QDesktopServices.openUrl",
        lambda url: opened.append(url) or True,
    )
    window.open_participant_results()
    window.hide()
    _DeferredTask.instances[-1].complete()
    assert opened == []


def test_open_failure_notice_is_nonmodal_and_keeps_full_path_accessible(
    qtbot, controller, tmp_path, monkeypatch,
):
    document, window = _window(qtbot, controller, tmp_path, monkeypatch)
    workbook = (document.project_root / "a long research project directory" /
                "logs" / "participant_summary.xlsx")
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.ensure_participant_summary",
        lambda *_args, **_kwargs: workbook,
    )
    monkeypatch.setattr("fpvs_studio.gui.main_window.QDesktopServices.openUrl", lambda _url: False)
    window.open_participant_results()
    _DeferredTask.instances[-1].complete()
    notice = window._participant_results_notice
    assert notice is not None
    qtbot.addWidget(notice)
    QApplication.processEvents()
    assert notice.isVisible()
    assert notice.windowModality() == Qt.WindowModality.NonModal
    assert str(workbook) in notice.text()
    assert "open this file manually" in notice.text()
    assert_visible_children_within_parent(notice)
    for label in notice.findChildren(QLabel):
        if label.isVisible() and label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width())


def _image_order_dialog(window):
    from fpvs_studio.gui.run_exports import ImageOrderDialog

    window.image_order_action.trigger()
    dialog = window.findChild(ImageOrderDialog)
    assert dialog is not None and dialog.isVisible()
    return dialog


def _image_file(project_root, visit):
    path = project_root / "runs" / visit / "image_order.csv"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"sequence_index,role\r\n0,base\r\n")
    return path


def _check_dialog_bounds(dialog):
    QApplication.processEvents()
    assert_visible_children_within_parent(dialog)
    for button in dialog.findChildren(QAbstractButton):
        if button.isVisible():
            assert button.width() >= button.sizeHint().width(), button.text()
    if dialog.message.isVisible():
        assert dialog.message.height() >= dialog.message.heightForWidth(dialog.message.width())


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_image_order_menu_finds_saved_visits_and_opens_selected_file_or_folder(
    qtbot, controller, tmp_path, monkeypatch, request, mode,
):
    previous = controller.load_theme_mode()
    request.addfinalizer(lambda: controller.set_theme_mode(previous))
    controller.set_theme_mode(mode)
    document, window = open_created_project(controller, qtbot, tmp_path, "Image Order")
    assert window.image_order_action in window.diagnostics_menu.actions()
    assert any(
        entry.action is window.image_order_action and "image_order.csv" in entry.keywords
        for entry in window._action_palette_entries()
    )
    first = _image_file(document.project_root, "P007_session01")
    last = _image_file(document.project_root, "P007_session02")
    long_visit = _image_file(document.project_root, "Very long run name " * 5 + "01")
    modified = last.stat().st_mtime
    os.utime(first, (modified - 86400, modified - 86400))
    os.utime(long_visit, (modified - 3600, modified - 3600))
    _image_file(tmp_path / "another-project", "P008_session01")
    opened = []
    monkeypatch.setattr(
        "fpvs_studio.gui.run_exports.QDesktopServices.openUrl",
        lambda url: opened.append(Path(url.toLocalFile())) or True,
    )
    dialog = _image_order_dialog(window)
    qtbot.waitUntil(dialog.refresh_button.isEnabled)
    assert dialog.table.rowCount() == 3
    assert dialog.table.item(0, 0).text() == last.parent.name
    assert dialog.table.item(1, 0).toolTip() == long_visit.parent.name
    assert dialog.path.toolTip() == str(last)
    assert not dialog.exports_checkbox.isChecked()
    assert not opened
    for size in [(520, 320), (640, 400)]:
        dialog.resize(*size)
        _check_dialog_bounds(dialog)
        assert dialog.size().toTuple() == size
        assert dialog.table.columnWidth(1) >= dialog.table.sizeHintForColumn(1)
    qtbot.mouseClick(dialog.open_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(dialog.refresh_button.isEnabled)
    assert opened == [last]
    dialog.table.selectRow(2)
    assert dialog.path.toolTip() == str(first)
    qtbot.mouseClick(dialog.folder_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(dialog.refresh_button.isEnabled)
    assert opened == [last, first.parent]
    dialog.table.setFocus()
    qtbot.keyClick(dialog.table, Qt.Key.Key_Return)
    qtbot.waitUntil(dialog.refresh_button.isEnabled)
    assert opened == [last, first.parent, first]
    dialog.close()


def test_image_order_empty_project_export_choice_and_save_error(
    qtbot, controller, tmp_path, monkeypatch,
):
    document, window = open_created_project(controller, qtbot, tmp_path, "No exports")
    window._set_bundle_processing_busy(True)
    assert not window.image_order_action.isEnabled()
    window._set_bundle_processing_busy(False)
    dialog = _image_order_dialog(window)
    qtbot.waitUntil(dialog.refresh_button.isEnabled)
    assert "No saved image orders" in dialog.message.text()
    assert not dialog.open_button.isEnabled()
    assert not dialog.folder_button.isEnabled()
    dialog.resize(520, 320)
    _check_dialog_bounds(dialog)
    assert document.session_export_mode == "compact"
    dialog.exports_checkbox.click()
    assert controller.detailed_run_exports_enabled()
    assert document.session_export_mode == "full"
    assert not list(document.project_root.rglob("image_order.csv"))
    errors = []

    def refuse(*args):
        raise OSError("Settings are read-only")

    monkeypatch.setattr(controller, "_save_preference", refuse)
    monkeypatch.setattr(
        "fpvs_studio.gui.run_exports._show_error_dialog",
        lambda parent, title, error: errors.append(str(error)),
    )
    dialog.exports_checkbox.click()
    assert errors == ["Settings are read-only"]
    assert dialog.exports_checkbox.isChecked()
    assert document.session_export_mode == "full"
    dialog.close()


def test_image_order_lookup_retry_changed_export_and_close_before_open(
    qtbot, controller, tmp_path, monkeypatch,
):
    from fpvs_studio.gui import run_exports

    document, window = open_created_project(controller, qtbot, tmp_path)
    export = _image_file(document.project_root, "P001_session01")
    opened = []
    _DeferredTask.instances.clear()
    monkeypatch.setattr(run_exports, "BackgroundTask", _DeferredTask)
    monkeypatch.setattr(
        run_exports.QDesktopServices, "openUrl",
        lambda url: opened.append(Path(url.toLocalFile())) or False,
    )

    def denied(root):
        raise PermissionError()

    with monkeypatch.context() as patch:
        patch.setattr(run_exports, "list_image_orders", denied)
        dialog = _image_order_dialog(window)
        assert not dialog.refresh_button.isEnabled()
        assert not dialog.open_button.isEnabled()
        dialog.refresh()
        assert len(_DeferredTask.instances) == 1
        _DeferredTask.instances[-1].complete()
        assert "Check access" in dialog.message.text()
    dialog.refresh_button.click()
    _DeferredTask.instances[-1].complete()
    dialog.open_button.click()
    _DeferredTask.instances[-1].complete()
    assert "Open Folder" in dialog.message.text()
    assert opened == [export]
    export.write_bytes(b"changed")
    dialog.open_button.click()
    _DeferredTask.instances[-1].complete()
    assert "Refresh" in dialog.message.text()
    assert opened == [export]
    dialog.refresh_button.click()
    _DeferredTask.instances[-1].complete()
    dialog.open_button.click()
    dialog.close()
    _DeferredTask.instances[-1].complete()
    assert opened == [export]
