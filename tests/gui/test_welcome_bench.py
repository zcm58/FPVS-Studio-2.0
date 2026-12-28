"""Diagnostic wizard entry without a saved project. No hardware or playback."""

from __future__ import annotations

from unittest.mock import Mock

from tests.platform_adapters import set_module_platform

from fpvs_studio.gui import main_window, timing_dialog, welcome_bench
from fpvs_studio.gui.data_sharing_controller import DataSharingController


def test_welcome_bench_has_two_presets_and_a_temporary_biosemi_port(controller, monkeypatch):
    for module in (timing_dialog, welcome_bench):
        set_module_platform(monkeypatch, module, "win32")
    monkeypatch.setattr(timing_dialog, "choose_experiment_display", lambda _w, fn: fn("screen"))
    monkeypatch.setattr(timing_dialog, "selected_windows_monitor", lambda _w: None)
    monkeypatch.setattr(timing_dialog, "check_windows_refresh", lambda _w, fn, **kw: fn())
    review = Mock()
    monkeypatch.setattr(main_window, "review_timing_validation", review)
    monkeypatch.setattr(welcome_bench, "_show_error_dialog", Mock())
    welcome = controller.welcome_window
    before = controller.load_recent_project_roots()
    assert welcome.diagnostics_menu is welcome.diagnostics_button.menu()
    assert welcome.photodiode_test_action in welcome.diagnostics_menu.actions()
    welcome.set_import_busy(True)
    assert not welcome.diagnostics_button.isEnabled()
    welcome.set_import_busy(False)
    welcome.photodiode_test_action.trigger()
    dialog = welcome._timing_dialog
    assert dialog.isVisible() and not dialog.live.isChecked()
    assert dialog.guide.isVisible() and dialog.guide.step == 1
    assert not dialog.guide.manual.isVisible() and not dialog.tabs.isVisible()
    dialog.guide.advanced.click()
    assert dialog.guide.manual.isVisible()
    dialog.guide.manual.click()
    assert dialog.tabs.isVisible()
    assert [dialog.protocol.itemData(i) for i in range(dialog.protocol.count())] == [12, 120]
    dialog.tabs.setCurrentIndex(1)
    dialog.protocol.setCurrentIndex(1)
    dialog.live.click()
    assert welcome._bench_port.isVisible()
    assert welcome._bench_port.check_button.isHidden()
    welcome._bench_port.edit.setText("COM14")
    dialog.patterns["oddball"].setChecked(True)
    dialog.review.click()
    review.assert_called_once()
    assert review.call_args.args[3] is False
    assert review.call_args.kwargs["standard_cycles"] == 120
    assert welcome.document.project.settings.triggers.serial_port == "COM14"
    assert not welcome.document.project_root.exists()
    assert controller.main_window is None and controller.load_recent_project_roots() == before
    welcome.photodiode_test_action.trigger()
    assert welcome._timing_dialog.guided and welcome._timing_dialog.guide.step == 1
    assert not welcome._timing_dialog.live.isChecked()
    assert welcome._bench_port.port == "COM3"
    welcome._timing_dialog.reject()


def test_welcome_sharing_waits_for_worker_completion_and_resumes(qapp, tmp_path):
    sharing = DataSharingController(qapp, current_window=lambda: None)
    sharing._job = job = Mock()
    ready, notice = Mock(), Mock()
    sharing._startup_notice = notice
    sharing._startup_source = tmp_path, ()
    sharing._startup_roots = []
    sharing.begin_welcome_bench(ready)
    job.cancel.assert_called_once()
    ready.assert_not_called()
    sharing._job = None
    sharing._run_pending()
    ready.assert_called_once()
    assert not sharing._startup_notified
    sharing.finish_welcome_bench()
    assert sharing._startup_notified
    ready.assert_called_once()
