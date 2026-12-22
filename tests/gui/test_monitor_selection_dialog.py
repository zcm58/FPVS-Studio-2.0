"""Registered visible smoke for transient experiment-monitor selection."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QObject, QRect, Qt, Signal
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from tests.gui.helpers import assert_visible_children_within_parent
from tests.platform_adapters import set_module_platform

from fpvs_studio.gui import monitor_selection_dialog as selection
from fpvs_studio.gui.display_preferences import (
    StudioDisplayPreferences,
    set_preferred_experiment_display,
)
from fpvs_studio.runtime.macos_display import MacOSMonitor
from fpvs_studio.runtime.windows_display import WindowsDisplayMode, WindowsMonitor


def _monitors() -> tuple[WindowsMonitor, ...]:
    return (
        WindowsMonitor(
            r"\\.\DISPLAY3", False, 3840, 2160, -3840, 0,
            WindowsDisplayMode(r"\\.\DISPLAY3", 100, 1),
        ),
        WindowsMonitor(
            r"\\.\DISPLAY12", True, 7680, 4320, 0, 0,
            WindowsDisplayMode(r"\\.\DISPLAY12", 240, 1),
        ),
    )


def _mac_monitors() -> tuple[MacOSMonitor, ...]:
    return (
        MacOSMonitor(73, False, 3840, 2160),
        MacOSMonitor(4294967295, True, 7680, 4320),
    )


class _ImmediateTask(QObject):
    succeeded = Signal(object)
    failed = Signal(object)
    finished = Signal()

    def __init__(self, *, parent_widget, callback):
        super().__init__(parent_widget)
        self.callback = callback

    def start(self):
        try:
            result = self.callback()
        except Exception as error:
            self.failed.emit(error)
        else:
            self.succeeded.emit(result)
        self.finished.emit()


@pytest.fixture
def display_gate(qtbot, monkeypatch):
    set_module_platform(monkeypatch, selection, "win32")
    monkeypatch.setattr(selection, "BackgroundTask", _ImmediateTask)
    parent = QWidget()
    qtbot.addWidget(parent)
    parent.show()
    probe = Mock(return_value=_monitors())
    monkeypatch.setattr(selection, "query_windows_monitor_choices", probe)
    error_dialog = Mock()
    monkeypatch.setattr(selection, "_show_error_dialog", error_dialog)
    return parent, probe, error_dialog


@pytest.mark.parametrize("size", [(520, 220), (560, 240)])
@pytest.mark.parametrize("platform_name", ["win32", "darwin"])
def test_primary_default_labels_actions_and_fit(qtbot, size, platform_name):
    parent = QWidget()
    qtbot.addWidget(parent)
    parent.show()
    monitors = _monitors() if platform_name == "win32" else _mac_monitors()
    dialog = selection.MonitorSelectionDialog(monitors, parent)
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.open()
    qtbot.waitUntil(dialog.isVisible)
    QApplication.processEvents()

    assert dialog.size().toTuple() == size
    assert dialog.selected_device_name == monitors[1].device_name
    number = 12 if platform_name == "win32" else 2
    rate = " · 240 Hz" if platform_name == "win32" else ""
    assert dialog.monitor_combo.currentText() == f"Display {number} · 7680 × 4320{rate} (Primary)"
    if platform_name == "win32":
        assert dialog.monitor_combo.itemText(0) == "Display 3 · 3840 × 2160 · 100 Hz"
    assert dialog.monitor_combo.toolTip() == monitors[1].device_name
    assert dialog.monitor_combo.itemData(0, Qt.ItemDataRole.ToolTipRole) == monitors[0].device_name
    assert_visible_children_within_parent(dialog)
    for label in dialog.findChildren(QLabel):
        if not label.isVisible():
            continue
        rect = label.contentsRect()
        required = label.fontMetrics().boundingRect(
            QRect(0, 0, rect.width(), 1000), Qt.TextFlag.TextWordWrap, label.text(),
        )
        assert rect.height() >= required.height()
    longest = max(
        dialog.monitor_combo.fontMetrics().horizontalAdvance(dialog.monitor_combo.itemText(index))
        for index in range(dialog.monitor_combo.count())
    )
    assert dialog.monitor_combo.width() >= longest + 40
    for button in (dialog.continue_button, dialog.cancel_button):
        assert button.width() >= button.fontMetrics().horizontalAdvance(button.text())
    dialog.monitor_combo.setCurrentIndex(0)
    assert dialog.selected_device_name == monitors[0].device_name
    assert dialog.monitor_combo.toolTip() == monitors[0].device_name
    with qtbot.waitSignal(dialog.accepted):
        dialog.continue_button.click()


@pytest.mark.parametrize("choice", ["primary", "secondary", "cancel"])
def test_multi_monitor_prompt_and_choice(display_gate, choice):
    parent, probe, errors = display_gate
    proceed = Mock()
    selection.choose_experiment_display(parent, proceed)
    dialog = parent.findChild(selection.MonitorSelectionDialog)
    assert dialog is not None and dialog.isModal()
    assert dialog.selected_device_name == r"\\.\DISPLAY12"
    selection.choose_experiment_display(parent, proceed)
    probe.assert_called_once_with()
    proceed.assert_not_called()
    if choice == "secondary":
        dialog.monitor_combo.setCurrentIndex(0)
    if choice == "cancel":
        dialog.cancel_button.click()
        proceed.assert_not_called()
    else:
        dialog.continue_button.click()
        proceed.assert_called_once_with(
            r"\\.\DISPLAY3" if choice == "secondary" else r"\\.\DISPLAY12",
        )
    assert parent.property("experimentDisplaySelectionPending") is False
    errors.assert_not_called()


def test_import_uses_secondary_native_mode_and_preserves_edited_width(
    display_gate, qtbot, monkeypatch,
):
    from fpvs_studio.core.models import DisplaySettings
    from fpvs_studio.gui import import_display_settings_dialog as imports

    parent, _probe, errors = display_gate
    set_module_platform(monkeypatch, imports, "win32")
    dialog = imports.ImportDisplaySettingsDialog(DisplaySettings(preferred_refresh_hz=240))
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.screen_width_cm_spin.setValue(55.0)
    dialog.detect_button.click()
    picker = dialog.findChild(selection.MonitorSelectionDialog)
    picker.monitor_combo.setCurrentIndex(0)
    picker.continue_button.click()
    assert dialog.detected_header.text() == "Display 3"
    assert dialog.display_updates()["preferred_refresh_hz"] == 100.0
    assert dialog.display_updates()["screen_width_px"] == 3840
    assert dialog.display_updates()["screen_height_px"] == 2160
    assert dialog.display_updates()["screen_width_cm"] == 55.0
    for size in ((720, 640), (780, 660)):
        dialog.resize(*size)
        QApplication.processEvents()
        assert_visible_children_within_parent(dialog)
        for control in (dialog.detected_header, dialog.detect_button):
            assert control.width() >= control.fontMetrics().horizontalAdvance(control.text())
    assert selection.selected_windows_monitor(parent) is None
    errors.assert_not_called()


def test_preview_uses_secondary_origin_and_physical_size_at_150_percent(
    display_gate, monkeypatch, qtbot, controller, tmp_path,
):
    from tests.gui.helpers import open_created_project

    from fpvs_studio.gui import runtime_settings_page as settings

    _, _probe, errors = display_gate
    set_module_platform(monkeypatch, settings, "win32")
    document, window = open_created_project(controller, qtbot, tmp_path, "Mixed displays")
    window.show_setup_wizard(step_key="image_size")
    editor = window.setup_wizard_page.image_display_size_editor
    editor.use_current_resolution_checkbox.setChecked(True)
    original = document.project.settings.display.model_dump()
    screen = Mock()
    rect = QRect(-3840, 0, 2560, 1440)
    screen.geometry.return_value = rect
    screen.size.return_value = rect.size()
    screen.devicePixelRatio.return_value = 1.5
    preview = Mock()
    preview.windowState.return_value = Qt.WindowState.WindowNoState
    monkeypatch.setattr(selection.QGuiApplication, "screens", lambda: [screen])
    monkeypatch.setattr(settings, "ImageSizePreviewDialog", lambda *_: preview)
    editor.full_screen_preview_button.click()
    picker = window.findChild(selection.MonitorSelectionDialog)
    picker.monitor_combo.setCurrentIndex(0)
    picker.continue_button.click()
    preview.setScreen.assert_called_once_with(screen)
    preview.setGeometry.assert_called_once_with(rect)
    preview.exec.assert_called_once()
    assert settings._display_screen_width_px(document.project.settings.display, editor) == 3840
    assert settings.display_pixel_size(document.project.settings.display, editor) == (3840, 2160)
    review = window.setup_wizard_page._review_checklist_sections()
    rows = next(lines for key, _, lines in review if key == "image_size")
    assert any("Estimated display 3840 × 2160 px" in line for line in rows)
    assert document.project.settings.display.model_dump() == original
    errors.assert_not_called()


def test_single_monitor_continues_without_prompt(display_gate):
    parent, probe, errors = display_gate
    probe.return_value = (_monitors()[1],)
    proceed = Mock()
    selection.choose_experiment_display(parent, proceed)
    assert parent.findChild(selection.MonitorSelectionDialog) is None
    proceed.assert_called_once_with(r"\\.\DISPLAY12")
    errors.assert_not_called()


@pytest.mark.parametrize("result", [(), None, (object(),), (_monitors()[0],)])
def test_missing_or_invalid_displays_block_with_actionable_error(display_gate, result):
    parent, probe, errors = display_gate
    probe.return_value = result
    proceed = Mock()
    selection.choose_experiment_display(parent, proceed)
    proceed.assert_not_called()
    assert parent.findChild(selection.MonitorSelectionDialog) is None
    errors.assert_called_once()
    assert "Windows Settings > System > Display" in errors.call_args.kwargs["message"]
    assert parent.property("experimentDisplaySelectionPending") is False


def test_probe_failure_blocks_and_allows_retry(display_gate):
    parent, probe, errors = display_gate
    probe.side_effect = RuntimeError("Display enumeration failed")
    proceed = Mock()
    selection.choose_experiment_display(parent, proceed)
    proceed.assert_not_called()
    errors.assert_called_once()
    probe.side_effect = None
    probe.return_value = (_monitors()[1],)
    selection.choose_experiment_display(parent, proceed)
    proceed.assert_called_once_with(r"\\.\DISPLAY12")


def test_linux_keeps_existing_launch_path(qtbot, monkeypatch):
    set_module_platform(monkeypatch, selection, "linux")
    parent = QWidget()
    qtbot.addWidget(parent)
    probe = Mock()
    monkeypatch.setattr(selection, "query_windows_monitor_choices", probe)
    proceed = Mock()
    selection.choose_experiment_display(parent, proceed)
    proceed.assert_called_once_with(None)
    probe.assert_not_called()


def test_existing_refresh_check_suppresses_new_selection(display_gate):
    parent, probe, errors = display_gate
    parent.setProperty("windowsRefreshRecommendationPending", True)
    proceed = Mock()
    selection.choose_experiment_display(parent, proceed)
    probe.assert_not_called()
    proceed.assert_not_called()
    errors.assert_not_called()


@pytest.mark.parametrize("state", ["hidden", "destroyed", "shutdown"])
def test_completed_probe_does_not_resume_inactive_owner(display_gate, monkeypatch, state):
    parent, probe, errors = display_gate
    if state == "destroyed":
        # Destroy the launch window explicitly. qtbot still owns its outer fixture.
        parent = QWidget(parent, Qt.WindowType.Window)
        parent.show()
    held_tasks = []

    class HeldTask(_ImmediateTask):
        def start(self):
            held_tasks.append(self)

    monkeypatch.setattr(selection, "BackgroundTask", HeldTask)
    proceed = Mock()
    selection.choose_experiment_display(parent, proceed)
    selection.choose_experiment_display(parent, proceed)
    assert len(held_tasks) == 1
    task = held_tasks[0]
    if state == "hidden":
        parent.hide()
    elif state == "destroyed":
        # Keep the fake worker alive independently, as the real lifecycle does.
        task.setParent(None)
        from shiboken6 import delete

        delete(parent)
    else:
        monkeypatch.setattr(selection, "update_lifecycle", lambda: SimpleNamespace(
            is_shutting_down=True,
        ))
    task.succeeded.emit(_monitors())
    task.finished.emit()
    proceed.assert_not_called()
    errors.assert_not_called()


def test_recheck_remembers_accepted_windows_choice_and_cancel_preserves_it(display_gate, qtbot):
    parent, probe, _errors = display_gate
    proceed = Mock()
    selection.choose_experiment_display(parent, proceed)
    first = parent.findChild(selection.MonitorSelectionDialog)
    first.monitor_combo.setCurrentIndex(0)
    first.continue_button.click()
    qtbot.waitUntil(lambda: parent.findChild(selection.MonitorSelectionDialog) is None)
    selection.choose_experiment_display(parent, proceed)
    second = parent.findChild(selection.MonitorSelectionDialog)
    assert second.selected_device_name == r"\\.\DISPLAY3"
    second.monitor_combo.setCurrentIndex(1)
    assert probe.call_count == 2
    second.reject()
    qtbot.waitUntil(lambda: parent.findChild(selection.MonitorSelectionDialog) is None)
    probe.return_value = (
        WindowsMonitor(r"\\.\DISPLAY12", True, 7680, 4320),
        WindowsMonitor(r"\\.\DISPLAY3", False, 3840, 2160),
    )
    selection.choose_experiment_display(parent, proceed)
    third = parent.findChild(selection.MonitorSelectionDialog)
    assert third.selected_device_name == r"\\.\DISPLAY3"
    assert probe.call_count == 3
    third.reject()


def test_removed_preference_needs_deliberate_replacement_even_with_one_monitor(
    display_gate, qtbot,
):
    owner, probe, errors = display_gate
    setup = QWidget(owner)
    setup.show()
    proceed = Mock()
    selection.choose_experiment_display(setup, proceed)
    first = owner.findChild(selection.MonitorSelectionDialog)
    first.monitor_combo.setCurrentIndex(0)
    first.continue_button.click()
    qtbot.waitUntil(lambda: owner.findChild(selection.MonitorSelectionDialog) is None)
    proceed.assert_called_once_with(r"\\.\DISPLAY3")
    probe.return_value = (_monitors()[1],)
    proceed.reset_mock()
    selection.choose_experiment_display(owner, proceed)
    replacement = owner.findChild(selection.MonitorSelectionDialog)
    assert replacement.monitor_combo.currentIndex() == -1
    assert "unavailable" in replacement.monitor_combo.placeholderText()
    assert not replacement.continue_button.isEnabled()
    proceed.assert_not_called()
    replacement.monitor_combo.setCurrentIndex(0)
    replacement.continue_button.click()
    proceed.assert_called_once_with(r"\\.\DISPLAY12")
    errors.assert_not_called()


@pytest.mark.parametrize("choice", ["primary", "secondary", "cancel", "single"])
def test_mac_selector_uses_native_primary_and_prompts_only_for_multiple(
    display_gate, monkeypatch, choice,
):
    parent, windows_probe, errors = display_gate
    set_module_platform(monkeypatch, selection, "darwin")
    monitors = _mac_monitors()
    probe = Mock(return_value=(monitors[1],) if choice == "single" else monitors)
    monkeypatch.setattr(selection, "query_macos_monitors", probe)
    proceed = Mock()
    selection.choose_experiment_display(parent, proceed)
    windows_probe.assert_not_called()
    probe.assert_called_once_with()
    dialog = parent.findChild(selection.MonitorSelectionDialog)
    if choice == "single":
        assert dialog is None
        proceed.assert_called_once_with(monitors[1].device_name)
    else:
        assert dialog is not None and dialog.isModal()
        assert dialog.selected_device_name == monitors[1].device_name
        proceed.assert_not_called()
        if choice == "secondary":
            dialog.monitor_combo.setCurrentIndex(0)
        if choice == "cancel":
            dialog.reject()
            proceed.assert_not_called()
        else:
            dialog.continue_button.click()
            proceed.assert_called_once_with(
                monitors[0 if choice == "secondary" else 1].device_name,
            )
    errors.assert_not_called()


def test_mac_detection_failure_blocks_and_retry_uses_changed_primary(display_gate, monkeypatch):
    parent, windows_probe, errors = display_gate
    set_module_platform(monkeypatch, selection, "darwin")
    probe = Mock(side_effect=RuntimeError("Display disconnected"))
    monkeypatch.setattr(selection, "query_macos_monitors", probe)
    proceed = Mock()
    selection.choose_experiment_display(parent, proceed)
    proceed.assert_not_called()
    assert "macOS System Settings > Displays" in errors.call_args.kwargs["message"]
    probe.side_effect = None
    probe.return_value = (
        MacOSMonitor(73, True, 3840, 2160), MacOSMonitor(4294967295, False, 7680, 4320),
    )
    selection.choose_experiment_display(parent, proceed)
    dialog = parent.findChild(selection.MonitorSelectionDialog)
    assert dialog.selected_device_name == "macos:73"
    dialog.accept()
    proceed.assert_called_once_with("macos:73")
    windows_probe.assert_not_called()


def test_saved_experiment_display_confirms_current_mode_and_requires_missing_replacement(
    display_gate, qtbot,
):
    parent, probe, errors = display_gate
    proceed = Mock()
    preferred, primary = _monitors()
    set_preferred_experiment_display(
        parent, StudioDisplayPreferences(experiment_display=preferred.device_name),
    )
    selection.choose_experiment_display(parent, proceed)
    dialog = parent.findChild(selection.MonitorSelectionDialog)
    assert dialog.selected_device_name == preferred.device_name
    proceed.assert_not_called()
    dialog.continue_button.click()
    proceed.assert_called_once_with(preferred.device_name)
    qtbot.waitUntil(lambda: parent.findChild(selection.MonitorSelectionDialog) is None)

    probe.return_value = (primary,)
    selection.choose_experiment_display(parent, proceed)
    dialog = parent.findChild(selection.MonitorSelectionDialog)
    assert not dialog.continue_button.isEnabled()
    assert "unavailable" in dialog.monitor_combo.placeholderText()
    dialog.monitor_combo.setCurrentIndex(0)
    dialog.continue_button.click()
    assert proceed.call_count == 2
    assert proceed.call_args.args == (primary.device_name,)
    errors.assert_not_called()
