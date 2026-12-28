"""Visible walkthrough with generated files, isolated settings and no hardware."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QWidget
from tests.gui.helpers import assert_visible_children_within_parent
from tests.platform_adapters import set_module_platform

from fpvs_studio.core.optical_marker import OpticalSettings
from fpvs_studio.gui import guided_recording, photodiode_guide, photodiode_limits
from fpvs_studio.gui import timing_dialog as ui
from fpvs_studio.gui.bench_session import BenchSession
from fpvs_studio.gui.bench_simulation import make_check, make_test
from fpvs_studio.tools.detector_calibration import calibrate
from fpvs_studio.tools.timing_criteria import LabCriteria


@pytest.fixture
def parent(qtbot, tmp_path, monkeypatch):
    set_module_platform(monkeypatch, ui, "win32")
    settings = QSettings(str(tmp_path / "limits.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(photodiode_limits, "_settings", lambda: settings)
    monkeypatch.setattr(guided_recording, "support_directory", lambda: tmp_path / "support")
    monkeypatch.setattr(guided_recording, "history_path", lambda: tmp_path / "history.json")
    monkeypatch.setattr(photodiode_guide.QDesktopServices, "openUrl", Mock(return_value=True))
    monkeypatch.setattr(ui, "choose_experiment_display", Mock())
    monkeypatch.setattr(ui, "check_windows_refresh", lambda _parent, fn, **_: fn())
    monkeypatch.setattr(ui, "_show_error_dialog", Mock())
    monkeypatch.setattr(photodiode_limits.LabLimitsDialog, "open", Mock())
    panel = QWidget()
    qtbot.addWidget(panel)
    return panel


def _view(dialog, qtbot):
    dialog.parentWidget().show()
    dialog.open()
    qtbot.waitUntil(dialog.isVisible)
    assert dialog.guide.isVisible() and not dialog.tabs.isVisible()
    assert not dialog.manual_footer.isVisible()
    return dialog.guide


def _next(guide, qtbot):
    assert guide.next.isEnabled(), guide.status.text()
    guide.next.click()
    qtbot.waitUntil(lambda: guide.job is None, timeout=10000)
    QApplication.processEvents()


@pytest.mark.parametrize("theme,size", [("dark", (620, 460)), ("light", (800, 600))])
def test_practice_is_six_visible_steps_without_devices(
    controller, qtbot, parent, monkeypatch, theme, size, request, tmp_path
):
    previous = controller.load_theme_mode()
    request.addfinalizer(lambda: controller.set_theme_mode(previous))
    controller.set_theme_mode(theme)
    review = Mock()
    tool = ui.PhotodiodeTestDialog(parent, review)
    tool.resize(*size)
    monkeypatch.setattr(tool, "_preview", Mock())
    guide = _view(tool, qtbot)
    assert guide.simulation
    assert not guide.manual.isVisible() and not guide.limits.isVisible()
    for step in range(1, 7):
        assert guide.step == guide.progress.value() == step, guide.status.text()
        assert guide.pages.currentIndex() == step - 1
        assert not tool.live.isVisible()
        assert not guide.channel.isVisible()
        QApplication.processEvents()
        assert tool.size().toTuple() == size
        assert_visible_children_within_parent(tool, allow_scroll_content=True)
        if step == 5:
            assert guide.calibration.ok and guide.calibration.trace
            assert guide.plot.isVisible()
            assert tool.session.calibration is None
        if step < 6:
            _next(guide, qtbot)
    assert guide.result.summary["assessment"]["color"] == "amber"
    assert "Simulation only" in guide.verdict.text()
    assert "12 of 12" in guide.metrics.text()
    assert not (tmp_path / "history.json").exists()
    assert guide.next.text() == "Export PDF"
    _next(guide, qtbot)
    pdf = photodiode_guide.QDesktopServices.openUrl.call_args.args[0].toLocalFile()
    assert Path(pdf).read_bytes().startswith(b"%PDF")
    tool._preview.assert_not_called()
    ui.choose_experiment_display.assert_not_called()
    review.assert_not_called()
    guide.back.click()
    assert guide.step == 5 and guide.result is None
    guide.back.click()
    assert guide.step == 4 and guide.calibration is None
    tool.reject()


def test_practice_state_and_export(parent, qtbot):
    tool = ui.PhotodiodeTestDialog(parent, Mock())
    guide = tool.guide
    for step in range(1, 6):
        assert guide.step == step
        _next(guide, qtbot)
    assert guide.step == 6 and "12 of 12" in guide.metrics.text()
    assert guide.verdict.text() == "Simulation only"
    _next(guide, qtbot)
    pdf = photodiode_guide.QDesktopServices.openUrl.call_args.args[0].toLocalFile()
    assert Path(pdf).read_bytes().startswith(b"%PDF")
    ui.choose_experiment_display.assert_not_called()
    tool.reject()


def test_opt_in_to_settings_and_manual_tools(parent, qtbot):
    session = BenchSession(patch=OpticalSettings(pattern="off", edge="left", offset_px=50))
    tool = ui.PhotodiodeTestDialog(parent, Mock(), session=session, recording_label="BioSemi")
    guide = tool.guide
    assert tool._settings(preview=True) == OpticalSettings(pattern="off")
    assert not guide.simulation
    guide.advanced.click()
    assert guide.limits.isVisibleTo(tool) and guide.manual.isVisibleTo(tool)
    guide.limits.click()
    limits = guide._limits
    limits.delay.setText("-1")
    limits.save.click()
    assert not limits.error.isHidden() and photodiode_limits.load_limits() == LabCriteria()
    limits.delay.setText("12")
    limits.jitter.setText("1.5")
    limits.save.click()
    assert photodiode_limits.load_limits() == LabCriteria(12, 1.5)
    guide.limits.click()
    guide._limits.reset.click()
    guide._limits.cancel.click()
    assert photodiode_limits.load_limits() == LabCriteria(12, 1.5)
    guide.manual.click()
    assert tool.tabs.isVisibleTo(tool) and not guide.isVisibleTo(tool)
    tool.edge.setCurrentIndex(1)
    tool.live.click()
    tool.guided_button.click()
    assert guide.isVisibleTo(tool) and not guide.advanced.isChecked()
    assert not tool.live.isChecked() and tool.edge.currentData() == "right"
    tool.reject()


def test_hardware_check_must_pass_before_opt_in(parent, qtbot, monkeypatch, tmp_path):
    review = Mock()
    tool = ui.PhotodiodeTestDialog(parent, review, recording_label="BioSemi · COM3")
    guide = tool.guide
    monkeypatch.setattr(tool, "_preview", Mock())
    _next(guide, qtbot)
    assert guide.display.isVisibleTo(tool)
    _next(guide, qtbot)
    _next(guide, qtbot)
    tool._preview.assert_called_once()
    guide.preview_finished(False)
    assert guide.step == 3 and "stopped" in guide.status.text()
    _next(guide, qtbot)
    guide.preview_finished(True)
    assert guide.step == 4 and not guide.channel.isVisibleTo(tool)
    tool.patterns["oddball"].click()
    tool.live.setChecked(True)
    tool._choose()
    ui.choose_experiment_display.assert_not_called()
    tool.live.setChecked(False)
    check = make_check(tmp_path)
    flat = tmp_path / "flat.csv"
    flat.write_text("sample,hz,code,light\n" + "".join(f"{i},20,0,0\n" for i in range(220)))
    pick = Mock(side_effect=[(str(flat), ""), (str(check), "")])
    monkeypatch.setattr(photodiode_guide.QFileDialog, "getOpenFileName", pick)
    _next(guide, qtbot)
    assert guide.step == 4 and guide.retry.isVisibleTo(tool) and guide.status.text()
    assert tool.session.calibration is None and guide.calibration is None
    _next(guide, qtbot)
    assert guide.step == 5 and guide.plot.isVisibleTo(tool)
    assert tool.session.calibration is guide.calibration and tool.session.check_file == check
    assert not guide.next.isEnabled() and tool.live.isVisibleTo(tool)
    tool.live.click()
    guide.duration.setCurrentIndex(1)
    _next(guide, qtbot)
    assert not tool.live.isChecked()
    ui.choose_experiment_display.call_args.args[1](r"\\.\DISPLAY5")
    review.assert_called_once_with(
        OpticalSettings(pattern="oddball"),
        {},
        r"\\.\DISPLAY5",
        False,
        standard_cycles=120,
        standard_hz=None,
    )
    assert tool.session.guided


def test_native_chooser_cannot_flash_after_switch_to_simulation(parent, qtbot, monkeypatch):
    tool = ui.PhotodiodeTestDialog(parent, Mock(), recording_label="BioSemi")
    guide = tool.guide
    monkeypatch.setattr(tool, "_preview_on", Mock())
    _next(guide, qtbot)
    tool.display.setCurrentIndex(tool.display.findData("native"))
    _next(guide, qtbot)
    _next(guide, qtbot)
    delayed = ui.choose_experiment_display.call_args.args[1]
    guide.back.click()
    guide.back.click()
    guide.system.setCurrentIndex(1)
    delayed("old monitor")
    tool._preview_on.assert_not_called()
    tool.reject()


@pytest.mark.parametrize("state", ["cancelled", "completed"])
def test_return_from_recording_preserves_measurement_and_requires_new_file(
    parent, qtbot, monkeypatch, tmp_path, state
):
    check = make_check(tmp_path)
    folder, recording = make_test(tmp_path, 12)
    manifest = folder / "timing.json"
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config.update(
        mode="bench", operator_confirmed=True, backend="serial", recording_backend="serial"
    )
    config["runs"][0]["geometry"] = {"width_px": 80}
    manifest.write_text(json.dumps(config), encoding="utf-8")
    session = BenchSession(
        patch=OpticalSettings(pattern="oddball"),
        display=r"\\.\DISPLAY88",
        calibration=calibrate(check),
        check_file=check,
        guided=True,
        result_folder=folder,
    )
    tool = ui.PhotodiodeTestDialog(
        parent,
        Mock(),
        recording_label="BioSemi",
        last_folder=folder,
        last_state=state,
        show_results=True,
        session=session,
    )
    guide = tool.guide
    assert guide.step == 6 and not guide.simulation
    if state == "cancelled":
        assert not guide.next.isEnabled() and "did not finish" in guide.instructions.text()
    else:
        pick = Mock(side_effect=[(str(check), ""), (str(recording), "")])
        monkeypatch.setattr(photodiode_guide.QFileDialog, "getOpenFileName", pick)
        _next(guide, qtbot)
        assert "calibration file" in guide.status.text()
        guide.pick.click()
        qtbot.waitUntil(lambda: guide.job is None)
        assert guide.result, guide.status.text()
        assert guide.verdict.text() == "Review needed"
        guide.result_settings.click()
        guide._edit_limits()
        guide._limits.delay.setText("15")
        guide._limits.jitter.setText("2")
        guide._limits.save.click()
        qtbot.waitUntil(lambda: guide.job is None)
        assert guide.verdict.text() == "Within lab limits"
    guide.back.click()
    assert guide.step == 2  # original display was disconnected
    tool.reject()


def test_display_change_invalidates_check_and_pending_review(parent, qtbot, tmp_path):
    review = Mock()
    port = ui.BioSemiPortSelector("COM3", 115200)
    tool = ui.PhotodiodeTestDialog(parent, review, recording_label="BioSemi", port_selector=port)
    guide = tool.guide
    guide._go(4)
    tool.session.check_file = make_check(tmp_path)
    guide._checked(calibrate(tool.session.check_file))
    assert guide.step == 5
    tool.live.click()
    port.edit.clear()
    assert not guide.next.isEnabled() and "Device Manager" in tool.output_hint.text()
    port.edit.setText("COM5")
    _next(guide, qtbot)
    callback = ui.choose_experiment_display.call_args.args[1]
    tool._displays()
    assert guide.step == 2 and guide.calibration is None
    assert tool.session.calibration is None and tool.session.check_file is None
    assert not tool.live.isChecked()
    assert guide.display.currentIndex() == tool.display.currentIndex()
    callback("old monitor")
    review.assert_not_called()
    tool.reject()


def test_csv_only_recorder_never_offers_bdf_controls(parent, qtbot, monkeypatch):
    document = Mock()
    document.recording_configuration = {"recording_backend": "brainproducts_triggerbox"}
    tool = ui.PhotodiodeTestDialog(parent, Mock(), recording_label="TriggerBox", document=document)
    guide = tool.guide
    guide._go(3)
    assert "sample,hz" in guide.capture_note.text()
    guide.preview_finished(True)
    assert guide.choose_channel.isHidden()
    pick = Mock(return_value=("", ""))
    monkeypatch.setattr(photodiode_guide.QFileDialog, "getOpenFileName", pick)
    _next(guide, qtbot)
    assert "csv" in pick.call_args.args[3] and "bdf" not in pick.call_args.args[3]
    assert guide.step == 4 and guide.job is None
    tool.reject()
