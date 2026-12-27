"""One-launch bench controls and offline analysis with synthetic inputs and stubbed workers."""

from __future__ import annotations

from contextlib import nullcontext
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QObject, QRect, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QWidget
from tests.gui.helpers import assert_visible_children_within_parent
from tests.platform_adapters import set_module_platform

from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.optical_marker import OpticalSettings
from fpvs_studio.engines import optical_marker
from fpvs_studio.gui import document_runtime, main_window
from fpvs_studio.gui import timing_dialog as ui
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.runtime import launcher
from fpvs_studio.runtime.export_modes import EXPORT_MODE_COMPACT, EXPORT_MODE_FULL

DISPLAY = r"\\.\DISPLAY12"


class _Task(QObject):
    succeeded = Signal(object)
    failed = Signal(object)
    finished = Signal()

    def __init__(self, **kwargs):
        super().__init__()
        self.kwargs = kwargs

    def start(self):
        pass


@pytest.fixture
def parent(monkeypatch, qtbot):
    monkeypatch.setattr(ui, "ProgressTask", _Task)
    monkeypatch.setattr(ui, "BackgroundTask", _Task)
    monkeypatch.setattr(ui, "choose_experiment_display", lambda _w, fn: fn(DISPLAY))
    monkeypatch.setattr(ui, "check_windows_refresh", lambda _w, fn, **_: fn())
    monkeypatch.setattr(ui, "_show_error_dialog", Mock())
    monkeypatch.setattr(optical_marker, "preview_marker", Mock())
    panel = QWidget()
    qtbot.addWidget(panel)
    return panel


def test_pattern_consumed_on_error_cancel_and_review(parent, monkeypatch):
    review = Mock()
    dialog = ui.TimingValidationDialog(parent, review)
    assert dialog.pattern.currentData() == "off" and not dialog.review.isEnabled()
    dialog.pattern.setCurrentIndex(1)
    assert dialog._settings() == OpticalSettings(pattern="oddball")
    dialog.inverted.setChecked(True)
    dialog.condition.setChecked(True)
    assert not dialog._settings().inverted
    dialog.black.setValue(255)
    dialog.review.click()
    assert dialog.pattern.currentData() == "off"
    ui._show_error_dialog.assert_called_once()
    dialog.black.setValue(0)
    with monkeypatch.context() as patch:
        patch.setattr(ui, "choose_experiment_display", Mock())  # dismissed
        dialog.pattern.setCurrentIndex(2)
        dialog.review.click()
        assert dialog.pattern.currentData() == "off"
        review.assert_not_called()
    dialog.pattern.setCurrentIndex(3)
    assert not dialog.pulse.isEnabled() and not dialog.condition.isEnabled()
    dialog.notes["gpu"].setText("  Synthetic graphics  ")
    dialog.review.click()
    review.assert_called_once_with(
        OpticalSettings(pattern="alternation"), {"gpu": "Synthetic graphics"}, DISPLAY,
    )
    assert dialog.pattern.currentData() == "off"


@pytest.mark.parametrize("mode", ["black", "white", "slow"])
def test_preview_stays_on_presentation_worker_without_launch(parent, mode):
    review = Mock()
    dialog = ui.TimingValidationDialog(parent, review)
    dialog.preview_mode.setCurrentIndex(dialog.preview_mode.findData(mode))
    dialog.preview.click()
    task = dialog._job
    assert task.kwargs["persistent_thread"] and not dialog.review.isEnabled()
    task.kwargs["callback"]()
    optical_marker.preview_marker.assert_called_once_with(
        OpticalSettings(), mode, display_device_name=DISPLAY, cancel=dialog._cancel,
    )
    dialog.reject()
    assert dialog._cancel.is_set()
    task.finished.emit()
    assert dialog._job is None and dialog.preview.isEnabled()
    review.assert_not_called()


@pytest.fixture
def document(sample_project_root, sample_project, monkeypatch):
    set_module_platform(monkeypatch, document_runtime, "win32")
    set_module_platform(monkeypatch, main_window, "win32")
    doc = ProjectDocument(project_root=sample_project_root, project=sample_project)
    doc.set_session_export_mode(EXPORT_MODE_COMPACT)
    return doc


def test_unsupported_project_and_live_transports_are_blocked(document):
    marker = OpticalSettings(pattern="oddball")
    document.set_recording_configuration({"recording_backend": "unicorn_udp"})
    with pytest.raises(ValueError, match="BioSemi"):
        document.timing_launch_settings(marker, {}, DISPLAY)
    document.set_experiment_test_mode_enabled(True)
    assert not document.timing_launch_settings(marker, {}, DISPLAY).serial_enabled
    blink = ProjectDocument(
        project_root=document.project_root,
        project=document.project.model_copy(update={
            "experiment_category": ExperimentCategory.ATTENTIONAL_BLINK,
        }),
    )
    blink.set_attentional_blink_pilot_mode_enabled(True)
    with pytest.raises(ValueError, match="ordinary FPVS"):
        blink.timing_launch_settings(marker, {}, DISPLAY)


def test_preparation_leaves_pending_randomization_and_export_preference(document, monkeypatch):
    launch = Mock(return_value=document.project_root)
    monkeypatch.setattr(launcher, "launch_timing_session", launch)
    monkeypatch.setattr(document, "ensure_unused_session_seed_for_launch", Mock(
        side_effect=AssertionError("bench must not change a visit seed"),
    ))
    document.set_experiment_test_mode_enabled(True)
    before = document.project.model_dump_json()
    pending = document.prepare_participant_randomization("42", 1)
    settings = document.timing_launch_settings(OpticalSettings(pattern="oddball"), {}, DISPLAY)
    assert settings.experiment_test_mode and not settings.serial_enabled
    assert settings.export_mode == EXPORT_MODE_FULL
    document.launch_timing_validation(settings, 120.0)
    launch.assert_called_once()
    assert launch.call_args.kwargs["launch_settings"] == settings
    assert document.prepare_participant_randomization("42", 1) == pending
    assert document._session_export_mode == EXPORT_MODE_COMPACT
    assert document.project.model_dump_json() == before
    assert document.last_session_plan is None
    assert not (document.project_root / "logs").exists()


@pytest.fixture
def bench_window(document, qtbot, monkeypatch):
    class _Host(QWidget):
        # Exercise the real launch handlers independently from the native menu bar.
        _review_timing_validation = main_window.StudioMainWindow._review_timing_validation
        _bench_finished = main_window.StudioMainWindow._bench_finished
        _bench_saved = main_window.StudioMainWindow._bench_saved
        _on_home_launch_failed = main_window.StudioMainWindow._on_home_launch_failed
        _refresh_launch_action = main_window.StudioMainWindow._refresh_launch_action
        _home_launch_refresh_hz = main_window.StudioMainWindow._home_launch_refresh_hz
        _active_launch_task = None
        _active_launch_participant_number = None
        _bundle_import_processing_active = _project_update_reload_failed = False
        _has_unsaved_changes = Mock(return_value=False)
        _confirm_biosemi_recording_started = Mock()
        _notify_session_completed = Mock()

        def is_launch_busy(self):
            return self._active_launch_task is not None

        def _notify_session_started(self, start):
            start()

    window = _Host()
    window.document = document
    window.launch_action = QAction(window)
    qtbot.addWidget(window)
    monkeypatch.setattr(main_window, "ProgressTask", _Task)
    monkeypatch.setattr(main_window, "_show_error_dialog", Mock())
    monkeypatch.setattr(main_window, "check_gamepads", Mock(return_value=Mock(
        activate=Mock(return_value=nullcontext()),
    )))
    return window


@pytest.mark.parametrize("change", ["test_mode", "dirty", "modal", "port"])
def test_deferred_live_request_requires_current_review(
    bench_window, document, monkeypatch, change,
):
    gate = Mock()
    monkeypatch.setattr(bench_window, "_notify_session_started", gate)
    monkeypatch.setattr(bench_window, "_confirm_biosemi_recording_started", Mock(return_value=True))
    monkeypatch.setattr(_Task, "start", Mock())
    bench_window._review_timing_validation(OpticalSettings(pattern="oddball"), {}, DISPLAY)
    gate.assert_called_once()
    resume = gate.call_args.args[0]
    if change == "test_mode":
        document.set_experiment_test_mode_enabled(True)
    elif change == "port":
        document.set_recording_configuration({"recording_backend": "serial", "serial_port": "COM9"})
    elif change == "dirty":
        bench_window._has_unsaved_changes.return_value = True
    else:
        monkeypatch.setattr(QApplication, "activeModalWidget", Mock(return_value=bench_window))
    resume()
    resume()  # A stale callback cannot revive the rejected request.
    _Task.start.assert_not_called()
    main_window._show_error_dialog.assert_called_once()
    assert not bench_window.is_launch_busy() and bench_window.launch_action.isEnabled()


@pytest.mark.parametrize("test_mode", [True, False])
def test_launch_confirmation_and_worker_cleanup(document, bench_window, monkeypatch, test_mode):
    window = bench_window
    document.set_experiment_test_mode_enabled(test_mode)
    confirm = Mock(return_value=QMessageBox.StandardButton.Cancel)
    monkeypatch.setattr(QMessageBox, "warning", confirm)
    hardware = Mock(return_value=True)
    monkeypatch.setattr(window, "_confirm_biosemi_recording_started", hardware)
    launch = Mock(side_effect=ValueError("synthetic preflight failure"))
    monkeypatch.setattr(document, "launch_timing_validation", launch)
    settings = OpticalSettings(pattern="stimulus")
    window._review_timing_validation(settings, {}, DISPLAY)
    assert not window.is_launch_busy()
    hardware.assert_not_called()
    message = confirm.call_args.args[2]
    assert DISPLAY in message and "stimulus" in message
    assert ("Real markers OFF" if test_mode else "Real markers ON") in message
    if not test_mode:
        assert "COM3" in message and "BioSemi" in message
    confirm.return_value = QMessageBox.StandardButton.Ok
    window._review_timing_validation(settings, {}, DISPLAY)
    assert hardware.call_count == int(not test_mode)
    job = window._active_launch_task
    assert job is not None and window.is_launch_busy()
    with pytest.raises(ValueError, match="synthetic preflight"):
        job.kwargs["callback"]()
    assert launch.call_args.args[0].recording_operator_confirmed is not test_mode
    job.failed.emit(ValueError("synthetic preflight failure"))
    job.finished.emit()
    assert not window.is_launch_busy() and window._active_launch_participant_number is None
    assert window.launch_action.isEnabled()
    if not test_mode:
        hardware.return_value = False
        window._review_timing_validation(settings, {}, DISPLAY)
        assert not window.is_launch_busy()
        hardware.return_value = True

    folder = document.project_root.parent / "synthetic-bench"
    folder.mkdir()
    (folder / "timing.json").write_text('{"state":"cancelled"}', encoding="utf-8")
    launch.side_effect = None
    launch.return_value = folder
    window._review_timing_validation(settings, {}, DISPLAY)
    job = window._active_launch_task
    job.succeeded.emit(job.kwargs["callback"]())
    job.finished.emit()
    assert window._last_bench_folder == folder
    assert "cancelled" in confirm.call_args.args[2]
    assert not window.is_launch_busy()


def test_analysis_maps_only_selected_inputs_and_retries(parent, tmp_path, monkeypatch):
    from fpvs_studio.tools import timing_analysis

    analyze = Mock(return_value=tmp_path / "report.html")
    monkeypatch.setattr(timing_analysis, "analyze_timing", analyze)
    dialog = ui.AnalyzeTimingDialog(parent)
    assert not dialog.analyze.isEnabled()
    dialog.source.setText(str(tmp_path))
    dialog.bdf.setText(str(tmp_path / "recording.bdf"))
    dialog.start_sample.setText("-1")
    dialog.analyze.click()
    assert dialog._job is None
    dialog.run_id.setText("run-02")
    dialog.start_sample.setText("256")
    dialog.stop_sample.setText("4096")
    dialog.active_low.setChecked(False)
    dialog.analyze.click()
    task = dialog._job
    assert not dialog.analyze.isEnabled()
    task.kwargs["callback"]()
    analyze.assert_called_once_with(
        tmp_path, bdf=tmp_path / "recording.bdf", mapping=None, output=None, run_id="run-02",
        start_sample=256, stop_sample=4096, threshold=1.5, active_low=False,
    )
    task.failed.emit(PermissionError("synthetic read error"))
    task.finished.emit()
    assert dialog.analyze.isEnabled() and not dialog.open_output.isEnabled()
    dialog.bdf.setText(str(tmp_path / "runs.json"))
    assert not dialog.run_id.isEnabled() and not dialog.start_sample.isEnabled()
    dialog.analyze.click()
    task = dialog._job
    task.succeeded.emit(task.kwargs["callback"]())
    task.finished.emit()
    assert analyze.call_args.kwargs["mapping"] == tmp_path / "runs.json"
    assert analyze.call_args.kwargs["bdf"] is analyze.call_args.kwargs["run_id"] is None
    dialog.bdf.clear()
    dialog.output.setText(str(tmp_path))
    dialog.analyze.click()
    task = dialog._job
    task.succeeded.emit(task.kwargs["callback"]())
    task.finished.emit()
    assert analyze.call_args.kwargs["output"] == tmp_path / "timing-analysis"
    assert analyze.call_args.kwargs["start_sample"] == 0
    assert analyze.call_args.kwargs["stop_sample"] is None
    assert dialog.open_output.isEnabled() and dialog.status.toolTip().endswith("report.html")


@pytest.mark.parametrize("size", [(620, 460), (680, 520)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_visible_dialog_layout(controller, parent, qtbot, size, theme, request):
    old = controller.load_theme_mode()
    request.addfinalizer(lambda: controller.set_theme_mode(old))
    controller.set_theme_mode(theme)
    bench = ui.TimingValidationDialog(parent, Mock())
    audit = ui.AnalyzeTimingDialog(parent)
    parent.show()
    for dialog in (bench, audit):
        dialog.resize(*size)
        dialog.open()
        qtbot.waitUntil(dialog.isVisible)
        for phase in range(3):
            if phase == 1:
                bench.pattern.setCurrentIndex(1)
                audit.source.setText("a very long folder name " * 20)
                audit.bdf.setText("a long file name " * 20 + ".bdf")
                assert audit.bdf.toolTip() == audit.bdf.text()
            if phase == 2:
                bench.tabs.setCurrentIndex(1)
                bench.notes["monitor"].setText("Long simulated monitor model " * 4)
            QApplication.processEvents()
            assert dialog.size().toTuple() == size
            assert_visible_children_within_parent(dialog)
            for label in dialog.findChildren(QLabel):
                if not label.isVisible() or not label.text():
                    continue
                rect = label.contentsRect()
                flags = Qt.TextFlag.TextWordWrap if label.wordWrap() else Qt.TextFlag.TextSingleLine
                bounds = label.fontMetrics().boundingRect(
                    QRect(0, 0, rect.width(), 2000), flags, label.text(),
                )
                assert bounds.height() <= rect.height() and bounds.width() <= rect.width()
            for button in dialog.findChildren(QPushButton):
                if button.isVisible():
                    assert button.width() >= button.fontMetrics().horizontalAdvance(
                        button.text(),
                    ) + 12
        dialog.reject()
