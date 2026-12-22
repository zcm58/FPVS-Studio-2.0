"""Visible, isolated gamepad controls. Never open a real OS panel or emit system input."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPushButton, QWidget
from tests.gamepad_simulator import SimulatedPad
from tests.gui.helpers import assert_visible_children_within_parent, select_settings_category
from tests.gui.test_settings_dialog import _assert_visible_settings_text_fits

from fpvs_studio.gui import (
    components,
    gamepad_check,
    gamepad_map,
    gamepad_panel,
    main_window,
    run_page,
)
from fpvs_studio.gui.components import apply_dialog_theme
from fpvs_studio.gui.gamepad_check import GamepadCheckDialog, check_gamepads
from fpvs_studio.gui.gamepad_dialog import GamepadDialog
from fpvs_studio.gui.gamepad_test_dialog import ControllerTestDialog
from fpvs_studio.gui.participant_launch import checked_launch
from fpvs_studio.gui.run_exports import launch_notice
from fpvs_studio.gui.settings_dialog import AppSettingsDialog
from fpvs_studio.runtime import gamepad

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows controller settings")


def test_launch_notice_keeps_image_order_and_keyboard_recovery_together():
    from fpvs_studio.runtime.image_order_exports import IMAGE_ORDER_PENDING

    fallback = gamepad.CONTINUE_WARNING
    assert launch_notice([]) == ""
    assert launch_notice([IMAGE_ORDER_PENDING]) == f"\n\n{IMAGE_ORDER_PENDING}"
    assert launch_notice([fallback]) == f"\n\n{fallback}"
    for warnings in ([fallback, IMAGE_ORDER_PENDING], [IMAGE_ORDER_PENDING, fallback, fallback]):
        assert launch_notice(warnings) == f"\n\n{IMAGE_ORDER_PENDING}\n\n{fallback}"


@pytest.fixture
def pad(monkeypatch, tmp_path):
    monkeypatch.setattr(gamepad_map, "_layouts", {})
    return SimulatedPad(monkeypatch, tmp_path)


def _palette(widget, background):
    colors = widget.palette()
    colors.setColor(QPalette.ColorRole.Window, QColor(background))
    widget.setPalette(colors)
    apply_dialog_theme(widget)


@pytest.mark.parametrize("background", ["#ffffff", "#222222"])
@pytest.mark.parametrize("size", [(860, 560), (1000, 680)])
def test_gamepad_settings_monitor_and_reset(qtbot, pad, monkeypatch, tmp_path, background, size):
    answers, navigation = pad.assign()
    device, = gamepad.xinput_gamepads()
    gamepad.set_response_button(task_key=None, device=device, button=4)
    gamepad.set_response_button(task_key="f", device=device, button=5)
    settings = AppSettingsDialog(fpvs_root_dir=tmp_path)
    qtbot.addWidget(settings)
    _palette(settings, background)
    settings.resize(*size)
    settings.show()
    panel = settings.gamepad_panel
    assert not panel.timer.isActive()
    monkeypatch.setattr(settings, "isActiveWindow", lambda: True)
    select_settings_category(settings, "Gamepad & Input")
    assert panel.timer.isActive()
    assert settings.navigation.verticalScrollBar().maximum() == 0
    assert settings.pages.currentWidget().horizontalScrollBar().maximum() == 0
    assert settings.pages.currentWidget().verticalScrollBar().maximum() == 0
    assert panel.selector.combo.count() == 1 and pad.joystick_reads == 0
    assert [v.text() for v in panel.values] == ["X", "Y", "D-pad up"]
    assert "Connected" in panel.status.text()
    for mask, expected, index in (
        (0x8000, "Fixation response", 1), (0x0001, "Key F", 2),
        (0x4000, "Continue", 0), (0x1000, "Specialized Paradigms", None),
        (0x200, "Unassigned", None),
        (0x5000, "Multiple", None), (0, "Connected", None),
    ):
        pad.mask = mask
        panel._poll()
        assert expected in panel.status.text()
        assert [v.autoFillBackground() for v in panel.values] == [i == index for i in range(3)]
        QApplication.processEvents()
        _assert_visible_settings_text_fits(settings)
    assert gamepad.load_mapping() == answers and gamepad.load_continue() == navigation
    panel.selector.source.setCurrentIndex(1)
    assert panel.selector.combo.count() == 1
    assert "WWWW" in panel.selector.combo.toolTip()
    assert all("other device" in v.text() for v in panel.values)
    QApplication.processEvents()
    _assert_visible_settings_text_fits(settings)
    assert settings.pages.currentWidget().horizontalScrollBar().maximum() == 0
    panel.selector.source.setCurrentIndex(0)
    pad.connected = False
    panel._poll()
    assert "disconnected" in panel.status.text() and not panel.timer.isActive()
    panel.selector.retry.click()
    assert "Connect a controller" in panel.status.text()
    assert "offline" in panel.values[0].text()
    pad.connected = True
    panel.selector.retry.click()
    assert panel.timer.isActive()
    launch = Mock(side_effect=OSError("missing"))
    monkeypatch.setattr(gamepad_panel, "_open_windows_controllers", launch)
    panel.diagnostics.click()
    launch.assert_called_once()
    assert "joy.cpl" in panel.feedback.text()
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Cancel)
    panel.clear[0].click()
    assert gamepad.load_continue() is not None
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    panel.clear[0].click()
    assert "Keyboard only" in panel.values[0].text()
    assert not hasattr(settings, "continue_setup")
    panel.clear[2].click()
    assert gamepad.load_responses().fixation == 4 and len(panel.roles) == 2
    pad.path.with_name("responses.json").write_text("invalid", encoding="utf-8")
    panel.selector.retry.click()
    assert "Unreadable" in panel.values[1].text()
    panel.clear[1].click()
    assert gamepad.load_responses() is gamepad.load_continue() is None
    assert gamepad.load_mapping() == answers
    select_settings_category(settings, "General")
    assert not panel.timer.isActive()


def _press(dialog, pad, *masks):
    for mask in masks:
        pad.mask = mask
        dialog._poll()


@pytest.mark.parametrize("background", ["#ffffff", "#222222"])
def test_gamepad_check_disconnect_and_fresh_verification(qtbot, pad, monkeypatch, background):
    parent = QWidget()
    qtbot.addWidget(parent)
    _palette(parent, background)
    dialog = GamepadCheckDialog(parent)
    qtbot.addWidget(dialog)
    monkeypatch.setattr(dialog, "isActiveWindow", lambda: True)
    dialog.show()
    assert "Yes and No" in dialog.prompt.text() and not dialog.proceed.isEnabled()
    dialog.accept()
    assert not dialog.result()
    answers, _ = pad.assign()
    dialog.refresh.click()
    dialog.timer.stop()
    assert "Yes = A" in dialog.buttons.text() and "No = B" in dialog.buttons.text()
    for width in (460, 540):
        dialog.resize(width, dialog.sizeHint().height())
        QApplication.processEvents()
        assert_visible_children_within_parent(dialog)
        assert dialog.prompt.height() >= dialog.prompt.heightForWidth(dialog.prompt.width())
    _press(dialog, pad, 0x1000, 0, 0x3000, 0x1000, 0, 0x2000)
    assert not dialog.proceed.isEnabled() and "try Yes" in dialog.prompt.text()
    _press(dialog, pad, 0, 0x1000, 0x2000)
    assert dialog.step == 1
    _press(dialog, pad, 0, 0x2000)
    assert not dialog.proceed.isEnabled()
    _press(dialog, pad, 0)
    assert dialog.proceed.isEnabled()
    pad.connected = False
    dialog.proceed.click()
    assert not dialog.proceed.isEnabled() and "unavailable" in dialog.prompt.text()
    pad.connected = True
    dialog.refresh.click()
    dialog.timer.stop()
    _press(dialog, pad, 0, 0x1000, 0, 0x2000, 0)
    gamepad.save_mapping(answers.model_copy(update={"yes": 2, "no": 1}))
    dialog.proceed.click()
    assert not dialog.result() and not dialog.proceed.isEnabled()
    _press(dialog, pad, 0, 0x2000)
    monkeypatch.setattr(dialog, "isActiveWindow", lambda: False)
    _press(dialog, pad, 0)
    assert dialog.step == 0
    monkeypatch.setattr(dialog, "isActiveWindow", lambda: True)
    _press(dialog, pad, 0, 0x2000, 0, 0x1000, 0)
    dialog.proceed.click()
    assert dialog.result() and not dialog.timer.isActive()


def test_gamepad_mapping_to_checked_launch(qtbot, pad, monkeypatch, tmp_path):
    settings = AppSettingsDialog(fpvs_root_dir=tmp_path, initial_category="Gamepad & Input")
    qtbot.addWidget(settings)
    settings.show()
    panel = settings.gamepad_panel
    monkeypatch.setattr(GamepadDialog, "isActiveWindow", lambda _: True)

    def assign():
        dialog = QApplication.activeModalWidget()
        try:
            dialog.timer.stop()
            if dialog.single:
                assert "Yes" not in dialog.diagram.assignments
                mask = 0x4000 if dialog.navigation else 0x0001 if dialog.task_key else 0x8000
                _press(dialog, pad, 0, mask, 0, mask)
            else:
                _press(dialog, pad, 0, 0x1000, 0, 0x2000, 0, 0x1000, 0, 0x2000)
            dialog.save.click()
        finally:
            if dialog.isVisible():
                dialog.reject()

    for row in (0, 1):
        QTimer.singleShot(0, assign)
        panel.change[row].click()
    panel.key.setEditText("escape")
    panel.add.click()
    assert "reserved" in panel.feedback.text()
    panel.key.clearEditText()
    qtbot.keyClicks(panel.key.lineEdit(), "d")
    assert panel.key.currentText() == "d"
    panel.key.setEditText("F")
    QTimer.singleShot(0, assign)
    panel.add.click()
    assert gamepad.optional_mapping() is None
    detection = GamepadDialog(settings)
    QTimer.singleShot(0, assign)
    assert detection.exec()
    assert [v.text() for v in panel.values] == ["X", "Y", "D-pad up"]
    settings.hide()
    monkeypatch.setattr(GamepadCheckDialog, "isActiveWindow", lambda _: True)

    def check():
        dialog = QApplication.activeModalWidget()
        try:
            _press(dialog, pad, 0, 0x1000, 0, 0x2000, 0)
            dialog.proceed.click()
        finally:
            if dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, check)
    visit = check_gamepads(settings, True)
    assert visit.responses.fixation == 4 and visit.responses.tasks == {"f": 5}
    assert visit.answers == gamepad.load_mapping() and visit.navigation == gamepad.load_continue()

    def worker():
        assert gamepad.current_visit() is visit
        gamepad.open_gamepad()
        reader = gamepad.ContinuePress.open()
        pad.connected = False
        assert not reader.poll()
        return SimpleNamespace(summary=SimpleNamespace(warnings=[]))

    result = checked_launch(worker, visit)()
    assert gamepad.current_visit() is None
    assert "Keyboard navigation" in launch_notice(result.summary.warnings)
    fallback = Mock(side_effect=[False, True])
    monkeypatch.setattr(gamepad_check, "_use_keyboard", fallback)
    assert check_gamepads(settings, False) is None
    keyboard = check_gamepads(settings, False)
    assert keyboard.navigation is None
    pad.connected = True
    with keyboard.activate():
        assert gamepad.ContinuePress.open() is None
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().reject())
    assert check_gamepads(settings, True) is None


@pytest.mark.parametrize("module", [main_window, run_page])
def test_gamepad_cancel_before_recording_or_worker(qtbot, monkeypatch, module, pad):
    surface = QWidget()
    qtbot.addWidget(surface)
    surface.document = surface._document = Mock()
    check = Mock(return_value=None)
    task = Mock()
    confirm = Mock()
    entry = SimpleNamespace(run_spec=SimpleNamespace(detection=SimpleNamespace(gamepad=True)))
    prepared = SimpleNamespace(session_plan=SimpleNamespace(ordered_entries=lambda: [entry]))
    monkeypatch.setattr(module, "prepare_participant_launch", lambda *_, **kw: prepared)
    monkeypatch.setattr(module, "check_gamepads", check)
    monkeypatch.setattr(module, "ProgressTask", task)
    monkeypatch.setattr(module, "confirm_brainvision_recording", confirm)
    cls = main_window.StudioMainWindow if module is main_window else run_page.RunPage
    cls._launch_participant_session(surface, Mock(), 60, 1)
    check.assert_called_once_with(surface, True)
    confirm.assert_not_called()
    task.assert_not_called()


def test_gamepad_diagnostics_use_windows_system_files(monkeypatch):
    from pathlib import Path

    start = Mock(return_value=(True, 321))
    monkeypatch.setattr(gamepad_panel, "QProcess", SimpleNamespace(startDetached=start))
    gamepad_panel._open_windows_controllers()
    exe, arguments = start.call_args.args
    control, cpl = Path(exe), Path(arguments[0])
    assert control.is_absolute() and cpl.is_absolute()
    assert control.name == "control.exe" and cpl.name == "joy.cpl"
    assert control.parent == cpl.parent and control.parent.name.lower() == "system32"
    assert control.is_file() and cpl.is_file()


def test_continue_keyboard_choice_is_explicit_and_no_unmapped_probe(qtbot, pad, monkeypatch):
    parent = QWidget()
    qtbot.addWidget(parent)
    assert check_gamepads(parent, False) == gamepad.GamepadVisit()
    assert pad.polls == pad.joystick_reads == 0
    pad.assign()
    pad.connected = False

    def use_keyboard():
        warning = QApplication.activeModalWidget()
        try:
            assert warning.defaultButton() is warning.button(QMessageBox.StandardButton.Cancel)
            next(b for b in warning.buttons() if b.text() == "Use keyboard").click()
        finally:
            if warning.isVisible():
                warning.reject()

    # Use the actual modal loop just for this scripted keyboard choice.
    monkeypatch.setattr(QMessageBox, "exec", lambda box: QDialog.exec(box))
    QTimer.singleShot(0, use_keyboard)
    assert check_gamepads(parent, False) == gamepad.GamepadVisit()


@pytest.mark.parametrize("background,width", [("#ffffff", 460), ("#222222", 540)])
def test_gamepad_diagnostics_follow_assignments_and_confirm_return(
    qtbot, monkeypatch, pad, background, width,
):
    parent = QWidget()
    qtbot.addWidget(parent)
    _palette(parent, background)
    pad.assign()
    original = [f.read_bytes() for f in (pad.path, pad.path.with_name("continue.json"))]
    dialog = ControllerTestDialog(parent, gamepad.xinput_gamepads()[0])
    active = True
    monkeypatch.setattr(dialog, "isActiveWindow", lambda: active)
    dialog.timer.stop()
    dialog.resize(width, dialog.sizeHint().height())
    dialog.show()
    QApplication.processEvents()
    assert_visible_children_within_parent(dialog)
    assert "Continue (X)" in dialog.prompt.text()
    assert not dialog.reconnect.isEnabled()
    assert dialog.diagram.face.expected == 3
    assert dialog.diagram.face.model == "Generic gamepad"
    # Ignore an initial hold, an incorrect press, a chord and a release out of focus.
    _press(dialog, pad, 0x4000, 0, 0x1000, 0, 0x4000, 0x5000, 0, 0x4000)
    assert dialog.pending == 3
    active = False
    _press(dialog, pad, 0)
    active = True
    _press(dialog, pad, 0x4000, 0)
    assert dialog.checked == [] and not dialog.pending
    _press(dialog, pad, 0x4000, 0, 0x1000, 0, 0x2000)
    assert dialog.checked == [3, 1] and not dialog.reconnect.isEnabled()
    _press(dialog, pad, 0)
    assert dialog.checked == [3, 1, 2] and dialog.reconnect.isEnabled()
    dialog.reconnect.click()
    assert dialog.timer.interval() == 300
    dialog.timer.stop()
    pad.connected = False
    dialog._poll()
    pad.connected = True
    dialog._poll()
    assert dialog.phase == "disconnect"
    pad.connected = False
    dialog._poll()
    dialog._poll()
    assert dialog.phase == "reconnect"
    assert dialog.stage.progress.target == pytest.approx(1 / 3)
    pad.connected = True
    pad.slot = 1
    dialog._poll()
    assert dialog.phase == "reconnect" and "original" in dialog.prompt.text()
    pad.slot, pad.subtype = 0, 2
    dialog._poll()
    assert dialog.phase == "reconnect"
    pad.subtype = 1
    dialog._poll()
    assert dialog.phase == "confirm" and dialog.timer.interval() == 12
    assert dialog.stage.progress.target == pytest.approx(2 / 3)
    dialog.timer.stop()
    _press(dialog, pad, 0x4000, 0, 0x1000, 0, 0x4000)
    assert dialog.phase == "confirm"
    _press(dialog, pad, 0)
    assert dialog.phase == "complete" and not dialog.reconnect.isEnabled()
    assert dialog.stage.progress.target == 1
    assert original == [f.read_bytes() for f in (pad.path, pad.path.with_name("continue.json"))]
    assert gamepad.current_visit() is None
    dialog.restart.click()
    assert dialog.phase == "buttons" and not dialog.checked and dialog.timer.isActive()
    assert dialog.stage.progress.value == dialog.stage.progress.target == 0
    pad.connected = False
    dialog._poll()
    assert dialog.phase == "lost" and not dialog.timer.isActive()
    pad.connected, pad.subtype = True, 2
    dialog.restart.click()
    assert dialog.phase == "lost"
    pad.subtype = 1
    dialog.restart.click()
    assert dialog.phase == "buttons" and dialog.timer.isActive()
    dialog.reject()
    assert not dialog.timer.isActive()


@pytest.mark.parametrize("api", ["xinput", "joystick"])
def test_gamepad_unassigned_diagnostics_and_driver_error(qtbot, monkeypatch, pad, api):
    parent = QWidget()
    qtbot.addWidget(parent)
    use_xinput = api == "xinput"
    devices = gamepad.xinput_gamepads if use_xinput else gamepad.connected_gamepads
    dialog = ControllerTestDialog(parent, devices()[0])
    monkeypatch.setattr(dialog, "isActiveWindow", lambda: True)
    dialog.timer.stop()
    dialog.show()
    first, second, third = (0x1000, 0x2000, 0x8000) if use_xinput else (1, 2, 8)
    _press(dialog, pad, 0, first, 0, first, 0)
    assert dialog.checked == [1] and "different" in dialog.prompt.text()
    _press(dialog, pad, second, 0, third, 0)
    assert dialog.phase == "tested" and not pad.path.exists()
    dialog.reconnect.click()
    dialog.timer.stop()
    pad.connected = False
    dialog._poll()
    assert dialog.phase == "disconnect"
    pad.connected = True
    if use_xinput:
        pad.error = 5
    else:
        monkeypatch.setattr(pad, "joyGetPosEx", lambda *_: 11)
    dialog._poll()
    assert dialog.phase == "lost" and not dialog.timer.isActive()
    assert not pad.path.exists()


def test_gamepad_optional_test_only_in_settings(qtbot, tmp_path, pad, monkeypatch):
    pad.assign()
    settings = AppSettingsDialog(fpvs_root_dir=tmp_path, initial_category="Gamepad & Input")
    qtbot.addWidget(settings)
    settings.show()
    panel = settings.gamepad_panel
    assert panel.timer.isActive()

    def cancel_test():
        test = QApplication.activeModalWidget()
        try:
            assert isinstance(test, ControllerTestDialog)
            assert not panel.timer.isActive() and test.timer.isActive()
            assert not test.reconnect.isEnabled()
        finally:
            test.reject()

    QTimer.singleShot(0, cancel_test)
    panel.test_controller.click()
    assert panel.timer.isActive()
    check = GamepadCheckDialog(settings)
    assert not check.findChildren(ControllerTestDialog)
    assert not any("reconnect" in b.text().lower() for b in check.findChildren(QPushButton))
    assert not check.proceed.isEnabled()
    settings.hide()
    assert not panel.timer.isActive()


@pytest.mark.parametrize("navigation", [True, False])
def test_gamepad_prevents_conflicting_assignment_immediately(qtbot, monkeypatch, pad, navigation):
    parent = QWidget()
    qtbot.addWidget(parent)
    pad.assign()
    editor = GamepadDialog(parent, navigation=navigation)
    monkeypatch.setattr(editor, "isActiveWindow", lambda: True)
    editor.timer.stop()
    editor.show()
    assert editor.diagram.face.model == "Generic gamepad"
    _press(editor, pad, 0, 0x1000 if navigation else 0x4000)
    assert ("Explicit Detection" if navigation else "Continue") in editor.prompt.text()
    assert not editor.presses
    assert not editor.save.isEnabled()
    _press(editor, pad, 0, 0x8000)
    assert editor.presses == [4]
    assert ("Continue" if navigation else "Yes") in editor.diagram.readout.text()
    pad.connected = False
    editor._poll()
    assert editor.diagram.isHidden() and not editor.diagram.face.pressed_mask
    assert not editor.timer.isActive() and not editor.save.isEnabled()


def test_gamepad_illustration_tracks_one_sample_and_retargets(qtbot, monkeypatch, pad):
    app = QApplication.instance()
    previous = app.property("studioReduceMotion")
    monkeypatch.setattr(components, "_system_motion_enabled", lambda: True)
    parent = QWidget()
    qtbot.addWidget(parent)
    pad.assign()
    dialog = GamepadCheckDialog(parent)
    monkeypatch.setattr(dialog, "isActiveWindow", lambda: True)
    dialog.timer.stop()
    dialog.show()
    QApplication.processEvents()
    diagram = dialog.diagram
    face = diagram.face
    try:
        components.apply_studio_reduce_motion(app, False)
        _press(dialog, pad, 0)
        before = pad.polls
        initial = face.grab().toImage()
        _press(dialog, pad, 0x1000)
        assert "A · Yes" in diagram.readout.text() and face.expected == 2
        assert dialog.stage.progress.target == 0.5
        assert "No (B)" in dialog.prompt.text()
        assert face.grab().toImage() != initial and pad.polls == before + 1
        assert face.pressed_mask == 1 and face.assigned == {1, 2, 3}
        cap = face.travel[1]
        duration = components.widget_animation_duration(face, 110)
        if duration:
            cap.setCurrentTime(duration // 2)
            halfway = cap.value
            assert 0 < halfway < 1
            _press(dialog, pad, 0)
            assert cap.value == halfway and cap.target == 0
            cap.setCurrentTime(duration // 2)
            assert 0 < cap.value < halfway
        components.apply_studio_reduce_motion(app, True)
        _press(dialog, pad, 0, 0x8000)
        assert "Unassigned" in diagram.readout.text()
        assert face.travel[1].value == 0 and face.travel[4].value == 1
        _press(dialog, pad, 0xA000)
        assert face.pressed_mask == 10 and "2 buttons" in diagram.readout.text()
        _press(dialog, pad, 0x2000, 0)
        assert face.travel[2].value == 0 and "Last press" in diagram.readout.text()
        assert not dialog.proceed.isEnabled()
        monkeypatch.setattr(dialog, "isActiveWindow", lambda: False)
        dialog._poll()
        assert not face.pressed_mask and not diagram.readout.text()
        assert dialog.stage.progress.value == dialog.stage.progress.target == 0
        assert "Yes (A)" in dialog.prompt.text()
    finally:
        app.setProperty("studioReduceMotion", previous)


@pytest.mark.parametrize("source,count,choices", [
    ("xinput:sample", 14, ("Generic gamepad", "Xbox layout", "Logitech F310", "Logitech F710")),
    ("joystick", 10, ("Generic gamepad", "Xbox layout", "Logitech F310", "Logitech F710")),
    ("joystick", 12, ("Generic gamepad", "Logitech F310", "Logitech F710")),
    ("joystick", 14, ("Generic gamepad", "DUALSHOCK 4")),
    ("joystick", 32, ("Generic gamepad",)),
    ("joystick", 2, ("Generic gamepad",)),
])
def test_gamepad_illustrations_preserve_reported_numbers(qtbot, pad, source, count, choices):
    parent = QWidget()
    qtbot.addWidget(parent)
    diagram = gamepad_map.ControllerMap(parent)
    diagram.resize(412, diagram.sizeHint().height())
    device = gamepad.Gamepad(0, "Controller", source, count)
    diagram.attach(device)
    diagram.bind({"Continue": 2, "Yes": 1}, 2)
    parent.show()
    QApplication.processEvents()
    choice = diagram.layout_choice
    assert tuple(choice.itemText(i) for i in range(choice.count())) == choices
    assert choice.isVisible() == (len(choices) > 1)
    assert choice.currentText() == diagram.face.model == "Generic gamepad"
    if len(choices) == 1:
        assert "Generic gamepad" in diagram.readout.text()
    if source == "joystick":
        assert "Continue\u00a0=\u00a0Button\u00a02" in diagram.legend()
    diagram.sample(2)
    for layout in choices:
        choice.setCurrentText(layout)
        QApplication.processEvents()
        assert diagram.face.model == layout
        assert not diagram.grab().isNull()
        if choice.isVisible():
            assert choice.width() >= choice.fontMetrics().horizontalAdvance(layout) + 26
        if layout != "Generic gamepad":
            channels = diagram.face.channels
            assert sorted(n for n in channels if n) == list(range(1, count + 1))
            if source == "joystick":
                assert channels[4:8] == (0, 0, 0, 0)
                assert channels[:4] == ((1, 2, 3, 4) if count == 10 else (2, 3, 1, 4))
                assert channels[12:14] == (5, 6)
                if count == 14:
                    assert channels[14:] == (7, 8, 13, 14)
        assert diagram.face.pressed_mask == 2 and diagram.face.expected == 2
        assert "Continue" in diagram.readout.text()
    diagram.attach(device)
    assert choice.currentText() == choices[-1] and not diagram.face.pressed_mask
    diagram.sample(1 << (count - 1))
    assert gamepad.button_name(source, count) in diagram.readout.text()
    assert not pad.path.exists() and not pad.polls and not pad.joystick_reads


@pytest.mark.parametrize("name,count,expected", [
    ("Xbox Wireless Controller", 10, "Xbox layout"),
    ("Logitech Gamepad F310", 12, "Logitech F310"),
    ("  LOGITECH  Wireless Gamepad F710 ", 12, "Logitech F710"),
    ("DUALSHOCK 4 Wireless Controller", 14, "DUALSHOCK 4"),
    ("Logitech Gamepad F310", 14, "Generic gamepad"),
    ("Xbox Wireless Controller", 8, "Generic gamepad"),
    ("Wireless Controller", 14, "Generic gamepad"),
    ("Adapter for Xbox Controller", 10, "Generic gamepad"),
    ("", 12, "Generic gamepad"),
])
def test_gamepad_generic_fallback_and_explicit_choice(qtbot, pad, name, count, expected):
    parent = QWidget()
    qtbot.addWidget(parent)
    diagram = gamepad_map.ControllerMap(parent)
    device = gamepad.Gamepad(1, name, "joystick", count)
    diagram.attach(device)
    assert diagram.face.model == diagram.layout_choice.currentText() == expected
    choice = diagram.layout_choice
    choice.setCurrentText("Generic gamepad")
    diagram.attach(device)
    assert diagram.face.model == "Generic gamepad"
    # A stale choice cannot silently activate another branded illustration.
    gamepad_map._layouts[device.slot, device.identity] = "Removed layout"
    diagram.attach(device)
    assert diagram.face.model == choice.currentText() == "Generic gamepad"
    assert diagram.face.count == count and not pad.path.exists()


def test_gamepad_generic_xinput_reuses_sample_and_respects_disconnection(qtbot, monkeypatch, pad):
    parent = QWidget()
    qtbot.addWidget(parent)
    pad.assign()
    dialog = GamepadCheckDialog(parent)
    monkeypatch.setattr(dialog, "isActiveWindow", lambda: True)
    dialog.timer.stop()
    dialog.show()
    QApplication.processEvents()
    diagram = dialog.diagram
    assert diagram.face.model == "Generic gamepad"
    before = (pad.path.read_bytes(), pad.path.with_name("continue.json").read_bytes())
    _press(dialog, pad, 0, 0x1000)
    assert "A · Yes" in diagram.readout.text()
    generic = diagram.face.grab().toImage()
    polls = pad.polls
    diagram.layout_choice.setCurrentText("Xbox layout")
    assert diagram.face.grab().toImage() != generic
    diagram.layout_choice.setCurrentText("Generic gamepad")
    assert diagram.face.pressed_mask == 1 and diagram.face.expected == 2
    assert dialog.step == 1 and not dialog.proceed.isEnabled() and pad.polls == polls
    _press(dialog, pad, 0, 0x2000, 0)
    assert dialog.proceed.isEnabled()
    pad.connected = False
    dialog._poll()
    assert diagram.isHidden() and not diagram.face.pressed_mask
    assert not dialog.proceed.isEnabled()
    pad.connected = True
    dialog.refresh.click()
    dialog.timer.stop()
    assert diagram.isVisible() and diagram.face.model == "Generic gamepad"
    assert not dialog.proceed.isEnabled() and dialog.step == 0
    assert before == (pad.path.read_bytes(), pad.path.with_name("continue.json").read_bytes())
    dialog.reject()


@pytest.mark.parametrize("reduced", [False, True])
def test_visit_progress_tracks_input_without_delaying_release(qtbot, pad, monkeypatch, reduced):
    app = QApplication.instance()
    previous = app.property("studioReduceMotion")
    parent = QWidget()
    qtbot.addWidget(parent)
    pad.assign()
    dialog = GamepadCheckDialog(parent)
    monkeypatch.setattr(dialog, "isActiveWindow", lambda: True)
    monkeypatch.setattr(components, "_system_motion_enabled", lambda: True)
    dialog.timer.stop()
    dialog.show()
    QApplication.processEvents()
    progress = dialog.stage.progress
    try:
        components.apply_studio_reduce_motion(app, reduced)
        _press(dialog, pad, 0, 0x1000, 0, 0x2000)
        assert not dialog.proceed.isEnabled() and progress.target == 0.5
        if components.widget_animation_duration(dialog, 150):
            progress.setCurrentTime(progress.duration() // 3)
            assert 0 < progress.value < 0.5
        else:
            assert progress.value == 0.5
        before = progress.value
        polls = pad.polls
        _press(dialog, pad, 0)
        assert dialog.proceed.isEnabled() and progress.target == 1
        assert progress.value == (before if before < 0.5 else 1)
        assert pad.polls == polls + 1
        assert "verified" in dialog.stage.text()
        components.apply_studio_reduce_motion(app, True)
        assert progress.value == 1
        _press(dialog, pad, 0x2000)
        assert not dialog.proceed.isEnabled()
        pad.connected = False
        dialog._poll()
        assert not dialog.timer.isActive()
        assert progress.value == progress.target == 0 and dialog.buttons.isHidden()
        assert dialog.stage.steps == 0
    finally:
        app.setProperty("studioReduceMotion", previous)


def test_specialized_paradigm_can_clear_pair_without_touching_general_keys(
    qtbot, pad, monkeypatch,
):
    from fpvs_studio.gui.special_condition_dialog import ExplicitDetectionDialog

    answers, navigation = pad.assign()
    device, = gamepad.xinput_gamepads()
    gamepad.set_response_button(task_key=None, device=device, button=4)
    parent = QWidget()
    qtbot.addWidget(parent)
    editor = ExplicitDetectionDialog(parent)
    qtbot.addWidget(editor)
    editor.show()
    editor.options["gamepad"].setChecked(True)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)

    def clear():
        dialog = QApplication.activeModalWidget()
        try:
            assert not dialog.single and gamepad.load_mapping() == answers
            assert "Fixation" not in dialog.diagram.assignments
            dialog.clear_answers.click()
        finally:
            if dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, clear)
    editor.gamepad_setup.click()
    assert not editor.options["gamepad"].isChecked()
    assert gamepad.optional_mapping() is None and gamepad.load_continue() == navigation
    assert gamepad.load_responses().fixation == 4


def test_long_task_keys_keep_actions_accessible_when_offline(qtbot, tmp_path, pad):
    pad.assign()
    device, = gamepad.xinput_gamepads()
    longest = "w" * 24
    for button, key in enumerate(("f", "j", "space", "left", "right", "return", longest), 5):
        gamepad.set_response_button(task_key=key, device=device, button=button)
    dialog = AppSettingsDialog(fpvs_root_dir=tmp_path, initial_category="Gamepad & Input")
    qtbot.addWidget(dialog)
    dialog.resize(860, 560)
    dialog.show()
    panel = dialog.gamepad_panel
    page = dialog.pages.currentWidget()
    for online in (True, False, True):
        pad.connected = online
        panel.selector.retry.click()
        qtbot.waitUntil(lambda: page.verticalScrollBar().maximum() > 0)
        QApplication.processEvents()
        page.verticalScrollBar().setValue(page.verticalScrollBar().maximum())
        assert page.horizontalScrollBar().maximum() == 0
        label = panel.grid.itemAtPosition(len(panel.roles) - 1, 0).widget()
        assert longest.upper() in label.toolTip() and longest.upper() in label.accessibleName()
        assert label.text() != label.accessibleName()
        for control in (panel.clear[-1], panel.add):
            corner = control.mapTo(page.viewport(), control.rect().bottomRight())
            assert page.viewport().rect().contains(corner)
        _assert_visible_settings_text_fits(dialog)


def test_gamepad_tab_order_follows_added_assignments(qtbot, tmp_path, pad):
    from PySide6.QtCore import Qt

    pad.assign()
    device, = gamepad.xinput_gamepads()
    gamepad.set_response_button(task_key=None, device=device, button=4)
    dialog = AppSettingsDialog(fpvs_root_dir=tmp_path, initial_category="Gamepad & Input")
    qtbot.addWidget(dialog)
    dialog.resize(860, 560)
    dialog.show()
    panel = dialog.gamepad_panel
    for key, button in [("f", 5), ("j", 6)]:
        gamepad.set_response_button(task_key=key, device=device, button=button)
        panel.selector.retry.click()
        panel.key.setEditText("right")
        panel.selector.source.setFocus()
        QApplication.processEvents()
        expected = [panel.selector.combo, panel.selector.retry, panel.test_controller,
                    panel.diagnostics]
        for change, clear in zip(panel.change, panel.clear, strict=True):
            expected.extend((change, clear))
        expected.extend((panel.key, panel.add, dialog._close_button))
        for control in expected:
            qtbot.keyClick(dialog.focusWidget(), Qt.Key.Key_Tab)
            assert control.hasFocus() or dialog.focusWidget() is control.focusProxy()
        select_settings_category(dialog, "General")
        select_settings_category(dialog, "Gamepad & Input")
