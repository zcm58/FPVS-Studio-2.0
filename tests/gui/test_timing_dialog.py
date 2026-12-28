"""One-launch bench controls and offline analysis with synthetic inputs and stubbed workers."""

from __future__ import annotations

from contextlib import nullcontext
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QObject, QRect, QSize, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QWidget
from tests.gui.helpers import assert_visible_children_within_parent
from tests.platform_adapters import set_module_platform

from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.optical_marker import OpticalSettings
from fpvs_studio.engines import optical_marker
from fpvs_studio.gui import document_runtime, main_window, photodiode_analysis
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
    set_module_platform(monkeypatch, ui, "win32")
    monkeypatch.setattr(photodiode_analysis, "BackgroundTask", _Task)
    monkeypatch.setattr(photodiode_analysis, "_show_error_dialog", Mock())
    monkeypatch.setattr(ui, "choose_experiment_display", lambda _w, fn: fn(DISPLAY))
    monkeypatch.setattr(ui, "check_windows_refresh", lambda _w, fn, **_: fn())
    monkeypatch.setattr(ui, "_show_error_dialog", Mock())
    monkeypatch.setattr(optical_marker, "preview_marker", Mock())
    panel = QWidget()
    qtbot.addWidget(panel)
    return panel


def _manual_dialog(parent, review, **kwargs):
    dialog = ui.PhotodiodeTestDialog(parent, review, **kwargs)
    assert dialog.guided and dialog.tabs.isHidden()
    dialog.guide.advanced.click()
    dialog.guide.manual.click()
    assert not dialog.guided and not dialog.tabs.isHidden()
    return dialog


def test_pattern_consumed_on_error_cancel_and_review(parent, monkeypatch):
    review = Mock()
    dialog = _manual_dialog(parent, review)
    assert dialog._pattern() == "off" and not dialog.review.isEnabled()
    dialog.patterns["oddball"].click()
    assert dialog._settings() == OpticalSettings(pattern="oddball")
    assert dialog.pulse_options.isHidden() and not dialog.adjust_pulse.isHidden()
    dialog.adjust_pulse.click()
    assert not dialog.pulse_options.isHidden()
    dialog.inverted.setChecked(True)
    dialog.condition.setChecked(True)
    assert not dialog._settings().inverted
    assert "condition start" in dialog.adjust_pulse.text()
    dialog.black.setValue(255)
    dialog.review.click()
    assert dialog._pattern() == "off"
    ui._show_error_dialog.assert_called_once()
    dialog.black.setValue(0)
    with monkeypatch.context() as patch:
        patch.setattr(ui, "choose_experiment_display", Mock())  # dismissed
        dialog.patterns["stimulus"].click()
        dialog.review.click()
        assert dialog._pattern() == "off"
        review.assert_not_called()
    dialog.patterns["alternation"].click()
    assert not dialog.pulse.isEnabled() and not dialog.condition.isEnabled()
    assert dialog.pulse_options.isHidden() and dialog.adjust_pulse.isHidden()
    dialog.show_notes.setChecked(True)
    dialog.notes["gpu"].setText("  Synthetic graphics  ")
    dialog.review.click()
    review.assert_called_once_with(
        OpticalSettings(pattern="alternation"), {"gpu": "Synthetic graphics"}, DISPLAY, True,
        standard_cycles=12, standard_hz=None,
    )
    assert dialog._pattern() == "off"


def test_detector_check_completion_and_reset(parent):
    tool = _manual_dialog(parent, Mock())
    tool.display.setCurrentIndex(tool.display.findData("native"))
    tool.adjust_patch.click()
    tool.offset_px.setValue(25)
    tool.black.setValue(20)
    tool.white.setValue(210)
    tool.adjust_patch.click()
    assert "25 px inset" in tool.location.text() and "20–210" in tool.location.text()
    tool.preview.click()
    tool._job.succeeded.emit(True)
    tool._job.finished.emit()
    assert "Check finished" in tool.setup_hint.text() and "Repeat" in tool.preview.text()
    tool.preview.click()
    tool._job.succeeded.emit(False)  # Escape inside the presentation window
    tool._job.finished.emit()
    assert "Check finished" not in tool.setup_hint.text()
    tool.adjust_patch.click()
    tool.preview_mode.setCurrentIndex(tool.preview_mode.findData("slow"))
    tool.reset.click()
    assert tool.preview_mode.currentData() == "auto"
    assert tool._settings(preview=True) == OpticalSettings()


def test_switching_pattern_preserves_only_compatible_options(parent):
    tool = _manual_dialog(parent, Mock())
    tool.tabs.setCurrentIndex(1)
    tool.patterns["oddball"].click()
    tool.adjust_pulse.click()
    tool.pulse.setValue(3)
    tool.inverted.click()
    assert tool._settings().inverted
    assert "3-frame dark pulse" in tool.adjust_pulse.text()
    tool.patterns["stimulus"].click()
    assert not tool.adjust_pulse.isHidden() and tool.inverted.isHidden()
    assert tool._settings() == OpticalSettings(pattern="stimulus", pulse_frames=3)
    tool.patterns["alternation"].click()
    assert tool._settings() == OpticalSettings(pattern="alternation")
    assert tool.adjust_pulse.isHidden() and tool.pulse_options.isHidden()
    assert tool.live.isHidden() and not tool.live.isEnabled()


@pytest.mark.parametrize("mode", ["auto", "black", "white", "slow"])
def test_preview_stays_on_presentation_worker_without_launch(parent, mode):
    review = Mock()
    dialog = _manual_dialog(parent, review)
    dialog.display.setCurrentIndex(dialog.display.findData("native"))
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


def test_timing_setup_preserves_device_options_and_rejects_unsupported_project(document):
    marker = OpticalSettings(pattern="oddball")
    triggerbox = {
        "recording_backend": "brainproducts_triggerbox", "brainproducts_serial_port": "COM22",
        "brainproducts_amplifier": "actichamp", "brainproducts_sampling_rate_hz": 500,
        "brainproducts_pulse_width_ms": 17,
    }
    document.set_default_recording_configuration(triggerbox)
    with pytest.raises(ValueError, match="Confirm this project's Brain Products"):
        document.timing_launch_settings(marker, {}, DISPLAY)
    test = document.timing_launch_settings(marker, {}, DISPLAY, software_only=True)
    assert test.experiment_test_mode and not test.serial_enabled
    assert not document.experiment_test_mode_enabled
    for config in (
        {"recording_backend": "serial"},
        {"recording_backend": "biosemi_active_three"},
        {"recording_backend": "unicorn_udp", "unicorn_udp_port": 2432},
        triggerbox,
        dict(triggerbox, recording_backend="brainproducts_parallel",
             brainproducts_parallel_address=0xD120),
        {"recording_backend": "egi_din", "egi_parallel_address": 0xD130, "egi_pulse_width_ms": 11},
        {"recording_backend": "ant_mylab_ttl", "ant_parallel_address": 0xD140,
         "ant_pulse_width_ms": 12, "ant_sampling_rate_hz": 512},
    ):
        document.set_recording_configuration(config)
        live = document.timing_launch_settings(marker, {}, DISPLAY)
        assert live.serial_enabled and not live.recording_operator_confirmed
        assert live.recording_selection_source == "project_settings"
        for key, value in config.items():
            assert getattr(live, key) == value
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


@pytest.mark.parametrize("software_only", [False, True])
def test_preparation_leaves_pending_randomization_and_export_preference(
    document, monkeypatch, software_only,
):
    launch = Mock(return_value=document.project_root)
    monkeypatch.setattr(launcher, "launch_timing_session", launch)
    monkeypatch.setattr(document, "ensure_unused_session_seed_for_launch", Mock(
        side_effect=AssertionError("bench must not change a visit seed"),
    ))
    document.set_experiment_test_mode_enabled(not software_only)
    companion = Mock(settings=(True, "offline", "fake"))
    monkeypatch.setattr(document, "companion", companion)
    assert document.companion_required is software_only
    before = document.project.model_dump_json()
    pending = document.prepare_participant_randomization("42", 1)
    settings = document.timing_launch_settings(
        OpticalSettings(pattern="oddball"), {}, DISPLAY, software_only=software_only,
    )
    assert settings.experiment_test_mode and not settings.serial_enabled
    assert settings.export_mode == EXPORT_MODE_FULL
    document.launch_timing_validation(settings, 120.0)
    launch.assert_called_once()
    companion.acquisition.assert_not_called()
    assert launch.call_args.kwargs["launch_settings"] == settings
    assert document.prepare_participant_randomization("42", 1) == pending
    assert document._session_export_mode == EXPORT_MODE_COMPACT
    assert document.experiment_test_mode_enabled is not software_only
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
        _pending_bench_result = _last_bench_result = None
        _closing_for_handoff = False
        show_photodiode_test = main_window.StudioMainWindow.show_photodiode_test
        _timing_closed = main_window.StudioMainWindow._timing_closed
        _trigger_tester = _display_timing = _timing_dialog = None
        _launch_after_session_seed_ready = False
        isVisible = Mock(return_value=True)
        _bundle_import_processing_active = _project_update_reload_failed = False
        _has_unsaved_changes = Mock(return_value=False)
        _confirm_biosemi_recording_started = Mock()
        _notify_session_completed = Mock()

        def is_launch_busy(self):
            return self._active_launch_task is not None or self._timing_dialog is not None

        def _notify_session_started(self, start):
            start()

    window = _Host()
    window.document = document
    window.launch_action = QAction(window)
    qtbot.addWidget(window)
    monkeypatch.setattr(ui.PhotodiodeTestDialog, "open", Mock())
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
    bench_window._review_timing_validation(
        OpticalSettings(pattern="oddball"), {}, DISPLAY, software_only=False,
    )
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
    window._review_timing_validation(settings, {}, DISPLAY, software_only=False)
    assert not window.is_launch_busy()
    hardware.assert_not_called()
    message = confirm.call_args.args[2]
    assert DISPLAY in message and "stimulus" in message
    assert ("Real markers OFF" if test_mode else "Real markers ON") in message
    if not test_mode:
        assert "COM3" in message and "BioSemi" in message
    confirm.return_value = QMessageBox.StandardButton.Ok
    window._review_timing_validation(settings, {}, DISPLAY, software_only=False)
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
        window._review_timing_validation(settings, {}, DISPLAY, software_only=False)
        assert not window.is_launch_busy()
        hardware.return_value = True

    folder = document.project_root.parent / "synthetic-bench"
    folder.mkdir()
    (folder / "timing.json").write_text('{"state":"cancelled"}', encoding="utf-8")
    launch.side_effect = None
    launch.return_value = folder
    window._review_timing_validation(settings, {}, DISPLAY, software_only=False)
    job = window._active_launch_task
    job.succeeded.emit(job.kwargs["callback"]())
    assert window._timing_dialog is None
    job.finished.emit()
    assert window._last_bench_result == (folder, "cancelled")
    assert window._pending_bench_result is None
    results = window._timing_dialog
    assert not results.guided
    assert results.tabs.currentIndex() == 2
    assert results.analysis.source.text() == str(folder)
    assert "incomplete (cancelled)" in results.analysis.status.text()
    assert window.is_launch_busy() and not window.launch_action.isEnabled()
    results.finished.emit(0)
    assert not window.is_launch_busy() and window.launch_action.isEnabled()

    # Opening the tool normally starts at setup, even with a previous result.
    action = QAction(window)
    action.triggered.connect(window.show_photodiode_test)
    action.trigger()
    assert window._timing_dialog.guided and window._timing_dialog.guide.step == 1
    assert window._timing_dialog.tabs.isHidden()
    assert window._timing_dialog.analysis.source.text() == str(folder)
    assert window._timing_dialog._pattern() == "off"
    assert not window._timing_dialog.live.isChecked()
    window._timing_dialog.finished.emit(0)


def test_analysis_maps_only_selected_inputs_and_retries(parent, tmp_path, monkeypatch):
    analyze = Mock(return_value=(tmp_path / "report.html", "Results available"))
    monkeypatch.setattr(photodiode_analysis, "_analyze", analyze)
    tool = _manual_dialog(parent, Mock())
    tool.tabs.setCurrentIndex(2)
    dialog = tool.analysis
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
        code_mask=255, detector_mask=1024,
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
    assert not dialog.advanced.isChecked()
    dialog.bdf.clear()
    assert dialog.advanced.isChecked() and "Custom" in dialog.advanced.text()
    dialog.output.setText(str(tmp_path))
    dialog.analyze.click()
    task = dialog._job
    task.succeeded.emit(task.kwargs["callback"]())
    task.finished.emit()
    assert analyze.call_args.kwargs["output"] == tmp_path / "timing-analysis"
    assert analyze.call_args.kwargs["start_sample"] == 0
    assert analyze.call_args.kwargs["stop_sample"] is None
    assert dialog.open_output.isEnabled() and dialog.status.toolTip().endswith("report.html")


def test_opt_in_is_consumed_and_cannot_persist_across_reviews(parent, monkeypatch):
    review = Mock()
    tool = _manual_dialog(parent, review, recording_label="BioSemi · COM3")
    assert tool.tabs.count() == 3
    assert tool.windowTitle() == "Photodiode Test"
    assert not tool.live.isChecked()
    tool.tabs.setCurrentIndex(1)
    tool.patterns["oddball"].click()
    tool.live.setChecked(True)
    assert "COM3" in tool.output_hint.text()
    with monkeypatch.context() as patch:
        patch.setattr(ui, "choose_experiment_display", Mock())
        tool.review.click()
    assert not tool.live.isChecked() and tool._pattern() == "off"
    review.assert_not_called()
    tool.patterns["oddball"].click()
    tool.live.setChecked(True)
    tool.review.click()
    review.assert_called_once_with(
        OpticalSettings(pattern="oddball"), {}, DISPLAY, False,
        standard_cycles=12, standard_hz=None,
    )
    assert not tool.live.isChecked()


def test_software_only_is_default_even_with_configured_live_device(
    document, bench_window, monkeypatch,
):
    confirm = Mock(return_value=QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "warning", confirm)
    blocker = Mock(return_value="Offline")
    monkeypatch.setattr(document, "companion_blocker", blocker)
    launch = Mock(side_effect=RuntimeError("fake worker"))
    monkeypatch.setattr(document, "launch_timing_validation", launch)
    bench_window._review_timing_validation(OpticalSettings(pattern="stimulus"), {}, DISPLAY)
    assert "Real markers OFF" in confirm.call_args.args[2]
    bench_window._confirm_biosemi_recording_started.assert_not_called()
    job = bench_window._active_launch_task
    with pytest.raises(RuntimeError, match="fake worker"):
        job.kwargs["callback"]()
    assert launch.call_args.args[0].experiment_test_mode
    assert not launch.call_args.args[0].serial_enabled
    blocker.assert_not_called()
    job.finished.emit()


@pytest.mark.parametrize("platform", ["darwin", "linux", "win32"])
def test_detector_and_analysis_do_not_require_windows_or_compatible_project(
    parent, monkeypatch, tmp_path, platform,
):
    set_module_platform(monkeypatch, ui, platform)
    (tmp_path / "analysis").mkdir()
    (tmp_path / "analysis" / "report.html").write_text("Synthetic", encoding="utf-8")
    tool = _manual_dialog(
        parent, Mock(), last_folder=tmp_path, bench_blocker="Unsupported project",
    )
    assert tool.tabs.isTabEnabled(0) and tool.tabs.isTabEnabled(2)
    tool.patterns["oddball"].click()
    tool.tabs.setCurrentIndex(1)
    assert tool.bench_controls.isHidden() == (platform != "win32")
    assert tool.review.isHidden() == (platform != "win32")
    assert tool.review.isEnabled() == (platform == "win32")
    assert tool.protocol.count() == 2
    tool.tabs.setCurrentIndex(0)
    tool.width_px.setValue(104)
    tool.reset.click()
    assert tool._settings(preview=True) == OpticalSettings()
    assert tool.analysis.source.text() == str(tmp_path)
    assert tool.analysis.open_report.isEnabled()
    tool.analysis.bdf.setText("adc.csv")
    assert not tool.analysis.open_report.isEnabled()
    tool.analysis.cutoff.setText("0.125")
    assert tool.analysis._parameters()["detector_threshold"] == 0.125
    tool.analysis.cutoff.setText("nan")
    tool.analysis.analyze.click()
    assert tool.analysis._job is None and tool.analysis.advanced.isChecked()
    tool.analysis.bdf.setText("raw.bdf")
    assert "detector_threshold" not in tool.analysis._parameters()


def test_desktop_preview_targets_selected_screen_without_a_recorder(parent, monkeypatch):
    class Screen:
        def __init__(self, label):
            self.name = lambda: label

    first, second = Screen("Laptop"), Screen("Lab monitor")

    class Desktop:
        screens = staticmethod(lambda: [first, second])
        primaryScreen = staticmethod(lambda: first)
        instance = staticmethod(lambda: None)

    class Preview(QObject):
        finished = Signal(int)
        error_message = None
        show_requested = False

        def open(self):
            self.show_requested = True

        def reject(self):
            self.finished.emit(0)

    set_module_platform(monkeypatch, ui, "darwin")
    preview = Preview()
    make_window = Mock(return_value=preview)
    monkeypatch.setattr(ui, "QGuiApplication", Desktop)
    monkeypatch.setattr(ui, "QScreen", Screen)
    monkeypatch.setattr(ui, "screen_size_px", lambda s: QSize(2560, 1440))
    monkeypatch.setattr(ui, "DetectorPreview", make_window)
    review = Mock()
    tool = _manual_dialog(parent, review)
    assert tool.display.currentData() is first
    assert tool.preview_mode.currentData() == "auto" and tool.patch_options.isHidden()
    assert tool.tabs.currentIndex() == 0 and not tool.preview.isHidden()
    tool.preview.click()
    make_window.assert_called_once_with(tool, first, OpticalSettings(), "auto")
    preview.finished.emit(1)
    assert tool.tabs.isEnabled() and "Check finished" in tool.setup_hint.text()
    assert "Repeat" in tool.preview.text()
    make_window.reset_mock()
    preview.show_requested = False
    tool.adjust_patch.click()
    assert not tool.patch_options.isHidden()
    tool.display.setCurrentIndex(1)
    assert "Start" in tool.preview.text()
    tool.width_px.setValue(2600)
    assert not tool.preview.isEnabled() and "clips" in tool.setup_hint.text()
    tool.reset.click()
    tool.preview_mode.setCurrentIndex(tool.preview_mode.findData("white"))
    tool.preview.click()
    make_window.assert_called_once_with(tool, second, OpticalSettings(), "white")
    assert preview.show_requested and not tool.tabs.isEnabled()
    tool.reject()
    assert tool._fullscreen is None and tool.tabs.isEnabled()
    assert "Check finished" not in tool.setup_hint.text()
    optical_marker.preview_marker.assert_not_called()
    review.assert_not_called()


def test_brainvision_refusal_stops_the_worker(bench_window, document, monkeypatch):
    document.set_recording_configuration({
        "recording_backend": "brainproducts_triggerbox", "brainproducts_serial_port": "COM22",
        "brainproducts_amplifier": "actichamp", "brainproducts_sampling_rate_hz": 500,
        "brainproducts_pulse_width_ms": 17,
    })
    confirm = Mock(return_value=QMessageBox.StandardButton.Ok)
    hardware = Mock(return_value=False)
    monkeypatch.setattr(QMessageBox, "warning", confirm)
    monkeypatch.setattr(main_window, "confirm_brainvision_recording", hardware)
    bench_window._review_timing_validation(
        OpticalSettings(pattern="stimulus"), {}, DISPLAY, software_only=False,
    )
    assert "COM22" in confirm.call_args.args[2]
    hardware.assert_called_once_with(
        bench_window, "brainproducts_triggerbox", amplifier="actichamp",
    )
    assert bench_window._active_launch_task is None


def test_analysis_summary_and_report_actions(parent, monkeypatch, tmp_path):
    from tests.unit.timing_examples import synthetic

    source = tmp_path / "bench"
    recording = synthetic(source)
    tool = _manual_dialog(parent, Mock())
    tool.tabs.setCurrentIndex(2)
    panel = tool.analysis
    assert panel.options.isHidden()
    assert panel.open_report.isHidden() and panel.open_output.isHidden()
    assert not panel.analyze.isHidden() and panel.analyze_again.isHidden()
    panel.source.setText(str(source))
    panel.bdf.setText(str(recording))
    panel.analyze.click()
    job = panel._job
    assert job is not None and not tool.tabs.isEnabled()
    job.succeeded.emit(job.kwargs["callback"]())
    job.finished.emit()
    assert tool.tabs.isEnabled() and "Synthetic" in panel.status.text()
    assert "3 pairs, mean 4.883 ms" in panel.status.text()
    assert not panel.open_report.isHidden() and not panel.open_output.isHidden()
    assert panel.analyze.isHidden() and not panel.analyze_again.isHidden()
    open_url = Mock(return_value=True)
    monkeypatch.setattr(photodiode_analysis.QDesktopServices, "openUrl", open_url)
    panel.open_report.click()
    assert open_url.call_args.args[0].toLocalFile().endswith("report.html")
    panel.threshold.setValue(1.6)
    assert not panel.open_report.isEnabled()
    assert panel.open_report.isHidden() and not panel.analyze.isHidden()


@pytest.mark.parametrize("state", ["completed", "cancelled"])
@pytest.mark.parametrize("available", [True, False])
def test_return_to_results_after_bench(parent, tmp_path, state, available):
    if available:
        (tmp_path / "analysis").mkdir()
        (tmp_path / "analysis" / "report.html").write_text("Synthetic", encoding="utf-8")
    tool = ui.PhotodiodeTestDialog(
        parent, Mock(), last_folder=tmp_path, last_state=state, show_results=True,
    )
    assert not tool.guided and not tool.tabs.isHidden()
    panel = tool.analysis
    assert tool.tabs.currentIndex() == 2 and tool.preview.isHidden() and tool.review.isHidden()
    assert panel.source.text() == str(tmp_path) and state in panel.status.text()
    assert ("incomplete" in panel.status.text()) == (state == "cancelled")
    assert panel.report_ready is available
    assert panel.open_report.isHidden() is not available
    assert panel.analyze.isHidden() is available
    if available:
        assert "Software timing only" in panel.status.text()
        panel.advanced.click()
        panel.analyze_again.click()
        assert panel._job is not None
        panel._job.finished.emit()
        assert not panel.analyze.isHidden()


@pytest.mark.parametrize("size", [(620, 460), (800, 600)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_visible_dialog_layout(controller, parent, qtbot, size, theme, request):
    old = controller.load_theme_mode()
    request.addfinalizer(lambda: controller.set_theme_mode(old))
    controller.set_theme_mode(theme)
    dialog = _manual_dialog(parent, Mock(), recording_label="BioSemi · COM3")
    parent.show()
    dialog.resize(*size)
    dialog.open()
    qtbot.waitUntil(dialog.isVisible)
    dialog.patterns["oddball"].click()
    dialog.adjust_patch.setChecked(True)
    dialog.adjust_pulse.setChecked(True)
    dialog.show_notes.setChecked(True)
    dialog.notes["monitor"].setText("Long simulated monitor model " * 4)
    audit = dialog.analysis
    audit.source.setText("a very long folder name " * 20)
    audit.bdf.setText("a long file name " * 20 + ".csv")
    assert audit.bdf.toolTip() == audit.bdf.text()
    audit.advanced.setChecked(True)
    for phase in range(3):
        dialog.tabs.setCurrentIndex(phase)
        QApplication.processEvents()
        assert dialog.size().toTuple() == size
        assert_visible_children_within_parent(dialog, allow_scroll_content=True)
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

def test_guided_calibration_reaches_analysis_and_revokes_after_edits(parent, monkeypatch):
    tool = _manual_dialog(parent, Mock())
    monkeypatch.setattr(ui.QFileDialog, "getOpenFileName", lambda *_: ("check.bdf", ""))
    tool.calibrate.click()
    job = tool._calibrating
    assert not tool.tabs.isEnabled()
    job.succeeded.emit(ui.Calibration(
        True, "Sensor found", 2048, active_low=False, detector_threshold=1.25,
        channel="Erg1", dark_level=0.5, white_level=2.0,
    ))
    job.finished.emit()
    assert "Sensor found" in tool.setup_hint.text()
    tool.next_step.click()
    assert tool.tabs.currentIndex() == 1 and tool._pattern() == "oddball"
    assert not tool.live.isChecked()
    tool.analysis.bdf.setText("run.bdf")
    options = tool.analysis._parameters()
    assert options["channel"] == "Erg1" and options["detector_threshold"] == 1.25
    assert options["white_level"] == 2.0 and options["dark_level"] == 0.5
    assert not options["active_low"]
    tool.analysis.cutoff.setText("1")
    assert "dark_level" not in tool.analysis._parameters()
    assert not tool.session.calibration
    tool.calibrate.click()
    job = tool._calibrating
    job.succeeded.emit(ui.Calibration(False, "Flat signal", 2048))
    job.finished.emit()
    assert tool.next_step.isHidden() and "Flat signal" in tool.setup_hint.text()
    assert "detector_threshold" not in tool.analysis._parameters()


def test_companion_readiness_waits_in_open_wizard(parent, document, monkeypatch):
    review = Mock()
    monkeypatch.setattr(type(document), "companion_required", property(lambda _: True))
    blocker = Mock(return_value="Waiting for a file")
    monkeypatch.setattr(document, "companion_blocker", blocker)
    tool = _manual_dialog(parent, review, document=document, recording_label="BioSemi")
    tool.tabs.setCurrentIndex(1)
    tool.protocol.setCurrentIndex(2)
    tool.patterns["oddball"].click()
    tool.live.click()
    assert not tool.review.isEnabled() and "Waiting for a file" in tool.output_hint.text()
    blocker.return_value = ""
    document.companion.result = True, "timed.bdf"
    document.companion.changed.emit()
    assert tool.review.isEnabled() and "timed.bdf" in tool.output_hint.text()
    tool.review.click()
    review.assert_called_once_with(OpticalSettings(pattern="oddball"), {}, DISPLAY, False)
