"""Registered coverage for direct, asynchronous access to participant results."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QLabel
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


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS runs a separate presentation process")
def test_test_mode_from_both_launch_surfaces_opens_one_combined_workbook(
    qtbot, controller, tmp_path, monkeypatch,
):
    from tests.gui.helpers import ImmediateProgressTask, prepare_compile_ready_project
    from tests.unit.runtime_launcher_helpers import StubEngine, _read_image_order

    from fpvs_studio.gui.run_page import TestModeLaunchSelection
    from fpvs_studio.runtime.launcher import launch_session

    document, window = open_created_project(controller, qtbot, tmp_path, "Image order test")
    qtbot.waitUntil(lambda: not controller.welcome_window.isVisible())
    prepare_compile_ready_project(window, tmp_path / "order-test")
    document.update_randomization_settings(
        mode="fixed", condition_order_seed=22, stimulus_seed=11, fixation_seed=33,
    )
    controller.set_experiment_test_mode_enabled(True)
    qtbot.waitUntil(lambda: window._session_seed_ready)
    assert document.session_export_mode == "compact"
    assert document.experiment_test_mode_enabled
    failures = []
    launches = []
    opened = []

    def launch(root, plan, **kwargs):
        assert kwargs["participant_number"] == "0"
        settings = kwargs["launch_settings"]
        assert settings.experiment_test_mode and not settings.serial_enabled
        # The experimental document supplies the live Qt presenter factory on Windows.
        kwargs.pop("engine_factory", None)
        result = launch_session(root, plan, **kwargs)
        launches.append(result)
        return result

    monkeypatch.setattr("fpvs_studio.runtime.launcher.create_engine", lambda _: StubEngine({}))
    monkeypatch.setattr("fpvs_studio.gui.document.launch_session", launch)
    monkeypatch.setattr("fpvs_studio.gui.main_window.ProgressTask", ImmediateProgressTask)
    monkeypatch.setattr("fpvs_studio.gui.run_page.ProgressTask", ImmediateProgressTask)
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window._show_error_dialog",
        lambda parent, title, error: failures.append(str(error)),
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QDesktopServices.openUrl",
        lambda url: opened.append(Path(url.toLocalFile())) or True,
    )
    for visit, surface in enumerate((window, window.run_page), 1):
        monkeypatch.setattr(surface, "_confirm_test_mode_launch", TestModeLaunchSelection)
        surface.launch_session()
        qtbot.waitUntil(lambda n=visit: bool(failures) or len(launches) == n, timeout=10000)
        assert not failures
        assert not launches[-1].aborted
        qtbot.waitUntil(lambda: not window.is_launch_busy())

    window.image_order_action.trigger()
    qtbot.waitUntil(lambda: window._image_order_task is None)
    report = document.project_root / "logs" / "image_order.xlsx"
    assert opened == [report]
    assert list(document.project_root.rglob("image_order.xlsx")) == [report]
    assert not list(document.project_root.rglob("image_order.csv"))
    rows = _read_image_order(report)
    assert list(rows[0]) == ["Condition", "Position", "Type", "Reference", "Run 2"]
    assert {row["Type"] for row in rows} == {"Base", "Oddball"}
    assert [int(row["Position"]) for row in rows] == list(range(1, len(rows) + 1))
    assert all(row["Reference"] == row["Run 2"] != "" for row in rows)
    assert all(Path(row["Reference"]).name == row["Reference"] for row in rows)


def test_diagnostics_opens_one_report_directly_and_respects_busy_state(
    qtbot, controller, tmp_path, monkeypatch,
):
    document, window = _window(qtbot, controller, tmp_path, monkeypatch)
    assert window.image_order_action in window.diagnostics_menu.actions()
    assert any(
        entry.action is window.image_order_action and "image_order.xlsx" in entry.keywords
        for entry in window._action_palette_entries()
    )
    window._set_bundle_processing_busy(True)
    assert not window.image_order_action.isEnabled()
    window._set_bundle_processing_busy(False)
    opened = []
    calls = []
    path = document.project_root / "logs" / "image_order.xlsx"
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.project_image_order",
        lambda root: calls.append(root) or path,
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QDesktopServices.openUrl",
        lambda url: opened.append(Path(url.toLocalFile())) or True,
    )
    window.image_order_action.trigger()
    assert not window.image_order_action.isEnabled()
    assert calls == opened == []
    window.show_image_order()
    assert len(_DeferredTask.instances) == 1
    _DeferredTask.instances[-1].complete()
    assert calls == [document.project_root]
    assert opened == [path]
    assert window.image_order_action.isEnabled()
    window.image_order_action.trigger()
    window.hide()
    _DeferredTask.instances[-1].complete()
    assert opened == [path]


def test_image_order_no_sessions_shows_automatic_test_mode_guidance(
    qtbot, controller, tmp_path, monkeypatch,
):
    document, window = open_created_project(controller, qtbot, tmp_path, "No exports")
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QDesktopServices.openUrl",
        lambda url: pytest.fail("There is no report to open."),
    )
    window.image_order_action.trigger()
    qtbot.waitUntil(lambda: window._image_order_task is None)
    notice = window._participant_results_notice
    assert notice is not None and notice.isVisible()
    assert "Test Mode" in notice.text()
    assert "automatically" in notice.text()
    assert not list(document.project_root.rglob("image_order.xlsx"))
    assert_visible_children_within_parent(notice)
    notice.close()


def test_image_order_failure_and_unavailable_desktop_handler_allow_retry(
    qtbot, controller, tmp_path, monkeypatch,
):
    document, window = _window(qtbot, controller, tmp_path, monkeypatch)
    path = document.project_root / "logs" / "image_order.xlsx"

    def deny(root):
        raise PermissionError("Spreadsheet is open")

    monkeypatch.setattr("fpvs_studio.gui.main_window.project_image_order", deny)
    window.image_order_action.trigger()
    _DeferredTask.instances[-1].complete()
    assert "Close the workbook" in window._participant_results_notice.text()
    assert window.image_order_action.isEnabled()
    window._participant_results_notice.close()
    monkeypatch.setattr("fpvs_studio.gui.main_window.project_image_order", lambda root: path)
    monkeypatch.setattr("fpvs_studio.gui.main_window.QDesktopServices.openUrl", lambda url: False)
    window.image_order_action.trigger()
    _DeferredTask.instances[-1].complete()
    assert str(path) in window._participant_results_notice.text()
    window._participant_results_notice.close()
