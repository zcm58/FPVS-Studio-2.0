"""Registered native Qt coverage. Only synthetic monitors and flip data."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QObject, QRect, Qt, Signal
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget
from tests.gui.helpers import assert_visible_children_within_parent, open_created_project
from tests.platform_adapters import set_module_platform

from fpvs_studio.engines.display_probe import FlipSample
from fpvs_studio.gui import display_timing_dialog as ui
from fpvs_studio.gui import main_window
from fpvs_studio.runtime.display_diagnostics import assess_flips
from fpvs_studio.runtime.windows_adaptive_sync import AdaptiveSync
from fpvs_studio.runtime.windows_display import WindowsDisplayMode, WindowsMonitor

NAME = r"\\.\DISPLAY12"
MODE = WindowsDisplayMode(NAME, 60000, 1001)
PRIMARY = WindowsMonitor(NAME, True, 7680, 4320, mode=MODE)
SECONDARY = WindowsMonitor(
    r"\\.\DISPLAY3", False, 3840, 2160, mode=WindowsDisplayMode(r"\\.\DISPLAY3", 144, 1),
)


def _result(monitor=PRIMARY, *, warning=False, unknown=False):
    mode = monitor.mode
    stamps = tuple((i + (3 if warning and i > 90 else 0)) / mode.hz for i in range(241))
    driver = AdaptiveSync() if unknown else AdaptiveSync("NVIDIA Adaptive Sync", warning)
    sample = FlipSample(stamps, 30, True, True, None if unknown else 0 if warning else 1)
    return assess_flips(mode, (monitor.pixel_width, monitor.pixel_height), driver, sample,
                        datetime.now(UTC))


class _Task(QObject):
    succeeded = Signal(object)
    failed = Signal(object)
    finished = Signal()

    def __init__(self, **kwargs):
        super().__init__()
        self.kwargs = kwargs

    def start(self):
        pass

    def complete(self, result=None, *, error=None):
        if error is not None:
            self.failed.emit(error)
        else:
            self.succeeded.emit(result)
        self.finished.emit()


@pytest.fixture
def fake_tasks(monkeypatch, qtbot):
    monkeypatch.setattr(ui, "BackgroundTask", _Task)
    monkeypatch.setattr(ui, "ProgressTask", _Task)
    monkeypatch.setattr(ui, "query_windows_monitor_choices", lambda: (SECONDARY, PRIMARY))
    monkeypatch.setattr(ui, "check_display", Mock(side_effect=AssertionError("unexpected check")))
    parent = QWidget()
    qtbot.addWidget(parent)
    return parent


def _dialog(qtbot, parent, *, found=True):
    dialog = ui.DisplayTimingDialog(parent)
    parent.show()
    dialog.open()
    qtbot.waitUntil(dialog.isVisible)
    if found:
        dialog._job.complete((SECONDARY, PRIMARY))
    return dialog


def _check_fit(dialog, size):
    QApplication.processEvents()
    assert dialog.size().toTuple() == size
    assert_visible_children_within_parent(dialog)
    for label in dialog.findChildren(QLabel):
        if not label.isVisible() or not label.text():
            continue
        rect = label.contentsRect()
        flags = Qt.TextFlag.TextWordWrap if label.wordWrap() else Qt.TextFlag.TextSingleLine
        needed = label.fontMetrics().boundingRect(
            QRect(0, 0, rect.width(), 2000), flags, label.text(),
        )
        assert needed.height() <= rect.height(), label.text()
        assert needed.width() <= rect.width(), label.text()
    for button in dialog.findChildren(QPushButton):
        assert button.width() >= button.fontMetrics().horizontalAdvance(button.text()) + 12
    combo = dialog.monitors
    assert combo.width() >= max(
        combo.fontMetrics().horizontalAdvance(combo.itemText(i)) for i in range(combo.count())
    ) + 40


@pytest.mark.parametrize("size", [(620, 460), (680, 500)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_display_timing_states_fit(controller, qtbot, request, fake_tasks, size, theme):
    old = controller.load_theme_mode()
    request.addfinalizer(lambda: controller.set_theme_mode(old))
    controller.set_theme_mode(theme)
    dialog = _dialog(qtbot, fake_tasks)
    dialog.resize(*size)
    assert dialog.monitors.currentData() == PRIMARY
    assert dialog.run.isEnabled() and not dialog.export.isEnabled()
    _check_fit(dialog, size)
    dual_mode = replace(MODE, numerator=60, denominator=1, signal_refresh_hz=60.02)
    for result in (_result(), _result(warning=True), _result(unknown=True),
                   _result(replace(PRIMARY, mode=dual_mode), warning=True),
                   _result(replace(PRIMARY, mode=replace(MODE, dynamic_refresh_enabled=True)))):
        dialog.run.click()
        assert not dialog.monitors.isEnabled() and not dialog.refresh.isEnabled()
        assert not dialog.run.isEnabled() and not dialog.export.isEnabled()
        job = dialog._job
        assert job.kwargs["persistent_thread"]
        job.complete(result)
        assert all(state.isVisible() for state in dialog.states)
        assert dialog.export.isEnabled()
        assert dialog.states[0].text() == result.vsync
        assert dialog.states[1].text() == result.variable_refresh
        if result.mode == dual_mode:
            assert "60.020 Hz signal" in dialog.details[0].text()
            assert "60.000 Hz nominal" in dialog.details[0].text()
            assert "G-SYNC" in dialog.details[1].text()
            assert "repeat" in dialog.details[2].text()
        _check_fit(dialog, size)
    dialog.run.click()
    dialog._job.complete(error=RuntimeError("Driver failure " * 100))
    assert not dialog.export.isEnabled() and dialog.run.isEnabled()
    assert "Driver failure" in dialog.note.toolTip()
    _check_fit(dialog, size)
    dialog.reject()


def test_select_refresh_disconnect_cancel_and_retry(qtbot, fake_tasks, monkeypatch):
    dialog = _dialog(qtbot, fake_tasks, found=False)
    assert not dialog.run.isEnabled() and not dialog.export.isEnabled()
    dialog._job.complete(error=OSError("monitor disconnected"))
    assert dialog.refresh.isEnabled() and not dialog.run.isEnabled()
    dialog.refresh.click()
    dialog._job.complete((PRIMARY, SECONDARY))
    dialog.monitors.setCurrentIndex(1)
    check = Mock(return_value=_result(SECONDARY))
    monkeypatch.setattr(ui, "check_display", check)
    dialog.run.click()
    job = dialog._job
    job.complete(job.kwargs["callback"]())
    check.assert_called_once()
    assert check.call_args.args[0] == SECONDARY
    assert dialog.export.isEnabled()
    dialog.monitors.setCurrentIndex(0)
    assert not dialog.export.isEnabled() and dialog._report is None
    dialog.refresh.click()
    dialog._job.complete((SECONDARY, replace(PRIMARY, mode=None)))
    assert not dialog.run.isEnabled()
    dialog.refresh.click()
    dialog._job.complete((SECONDARY,))
    assert dialog.monitors.currentIndex() == -1 and not dialog.run.isEnabled()
    dialog.monitors.setCurrentIndex(0)
    dialog.run.click()
    job = dialog._job
    dialog._measure()
    assert dialog._job is job
    dialog.reject()
    assert dialog.isVisible() and dialog._cancel.is_set()
    job.complete(_result(SECONDARY))
    assert not dialog.export.isEnabled() and dialog._report is None
    dialog.run.click()
    dialog._job.complete(None)
    assert "stopped" in dialog.note.text() and dialog._report is None
    dialog.reject()


def test_csv_requires_explicit_selection_and_allows_retry(qtbot, tmp_path, fake_tasks, monkeypatch):
    class _Picker(QObject):
        fileSelected = Signal(str)
        finished = Signal(int)

        def __init__(self):
            super().__init__()
            self.setAcceptMode = Mock()
            self.setDefaultSuffix = Mock()
            self.selectFile = Mock()
            self.open = Mock()

    picker = _Picker()
    factory = Mock(return_value=picker, AcceptMode=SimpleNamespace(AcceptSave=1))
    monkeypatch.setattr(ui, "QFileDialog", factory)
    dialog = _dialog(qtbot, fake_tasks)
    dialog.run.click()
    dialog._job.complete(_result())
    path = tmp_path / "test.csv"
    dialog.export.click()
    picker.setDefaultSuffix.assert_called_once_with("csv")
    assert picker.selectFile.call_args.args[0].endswith(".csv")
    picker.fileSelected.emit("")
    picker.fileSelected.emit(str(path.with_suffix(".xls")))
    assert dialog._job is None and not path.exists()
    picker.fileSelected.emit(str(path))
    assert not dialog.run.isEnabled() and not dialog.export.isEnabled()
    dialog._job.complete(error=PermissionError("busy"))
    assert dialog.export.isEnabled() and "Excel" in dialog.note.text()
    assert not path.exists()
    picker.fileSelected.emit(str(path))
    job = dialog._job
    job.complete(job.kwargs["callback"]())
    assert path.read_text(encoding="utf-8-sig").count("Cumulative drift ms") == 1
    assert dialog.export.isEnabled()
    dialog.reject()


def test_menu_only_reuses_dialog_and_refuses_active_launch(
    qtbot, tmp_path, controller, fake_tasks, monkeypatch,
):
    set_module_platform(monkeypatch, main_window, "win32")
    _document, window = open_created_project(controller, qtbot, tmp_path)
    action = window.display_timing_action
    assert action in window.diagnostics_menu.actions()
    assert action not in window.tools_menu.actions()
    busy = Mock(return_value=True)
    monkeypatch.setattr(window, "is_launch_busy", busy)
    action.trigger()
    assert window._display_timing is None
    busy.return_value = False
    action.trigger()
    dialog = window._display_timing
    assert dialog is not None
    dialog._job.complete((PRIMARY,))
    action.trigger()
    assert dialog is window._display_timing
    ui.check_display.assert_not_called()
    dialog.reject()
    assert window._display_timing is None
