"""Visible maintenance flows with inert registrations and stubbed external operations."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from fpvs_studio.gui import maintenance_dialog as ui
from fpvs_studio.gui import settings_dialog as settings
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.packaged_smoke import _verification_palette, _visible_layout_issues
from fpvs_studio.gui.update_lifecycle import update_lifecycle
from fpvs_studio.updates import maintenance as m


@pytest.fixture(autouse=True)
def test_palette(qapp, request):
    original = qapp.palette()
    case = getattr(request.node, "callspec", None)
    if case is not None and "dark" in case.params:
        qapp.setPalette(_verification_palette(dark=case.params["dark"]))
    yield
    qapp.setPalette(original)


@pytest.fixture
def review(qtbot, monkeypatch, tmp_path):
    info = m.MaintenanceInfo(
        m.runtime.InstalledApplication(tmp_path, m.__version__),
        102400,
        tmp_path / "unins000.exe",
        "a" * 64,
        tmp_path / "Preview.exe",
        "b" * 64,
    )
    commands = []
    monkeypatch.setattr(m, "inspect_installation", lambda: info)
    monkeypatch.setattr(ui, "IS_PREVIEW", True)
    monkeypatch.setattr(ui, "APP_NAME", "FPVS Studio Preview")

    def run(_info, action, _setup, _cancel):
        commands.append(action)
        return "repaired" if action == "repair" else "uninstall"

    monkeypatch.setattr(m, "apply_local", run)

    def open_dialog(action=None):
        dialog = ui.MaintenanceDialog(action)
        qtbot.addWidget(dialog)
        dialog.show()
        qtbot.waitUntil(lambda: dialog._job is None)
        return dialog

    return open_dialog, commands


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("size", [(580, 390), (660, 430)])
@pytest.mark.parametrize("preview", [True, False])
def test_visible_choices_and_confirmation(qtbot, review, monkeypatch, dark, size, preview):
    monkeypatch.setattr(ui, "IS_PREVIEW", preview)
    open_dialog, commands = review
    dialog = open_dialog()
    dialog.resize(*size)
    qtbot.wait(25)
    assert dialog.update_button.isVisible() is not preview
    assert not _visible_layout_issues(dialog)
    for action in m.ACTIONS:
        dialog.buttons[action].click()
        qtbot.wait(20)
        assert dialog._selection == action
        assert not _visible_layout_issues(dialog)
        assert dialog.cancel.isDefault()
        assert "participant data" in dialog.kept.text()
        assert dialog.pick.isVisible() == (preview and action == "repair")
        if action != "repair":
            assert "100 MB" in dialog.estimate.text()
            assert dialog.remove.isEnabled()
        assert (dialog.width(), dialog.height()) == size
        dialog.back.click()
        assert dialog._selection is None
    assert not commands


@pytest.mark.parametrize("action", m.ACTIONS)
def test_review_needs_an_explicit_confirmation(qtbot, review, action):
    open_dialog, commands = review
    dialog = open_dialog(action)
    qtbot.keyClick(dialog, Qt.Key.Key_Escape)
    assert not commands
    dialog = open_dialog(action)
    (dialog.repair if action == "repair" else dialog.remove).click()
    qtbot.waitUntil(lambda: dialog._job is None)
    assert commands == [action]
    if action == "repair":
        assert dialog.title.text() == "Repair complete"
    else:
        assert not dialog.isVisible()


def test_refusal_remains_actionable(qtbot, monkeypatch, review):
    open_dialog, _ = review
    monkeypatch.setattr(m, "apply_local", Mock(side_effect=m.UpdateError("Close Studio first.")))
    dialog = open_dialog("reset")
    dialog.remove.click()
    qtbot.waitUntil(lambda: dialog._job is None)
    assert dialog.isEnabled() and dialog.isVisible() and dialog.error.isVisible()
    assert "Close Studio" in dialog.error.text()
    dialog.back.click()
    assert dialog.buttons["repair"].isVisible()


def test_production_repair_routes_to_verified_release_flow(review, monkeypatch):
    open_dialog, commands = review
    monkeypatch.setattr(ui, "IS_PREVIEW", False)
    dialog = open_dialog("repair")
    check = Mock()
    monkeypatch.setattr(dialog, "_open_updates", check)
    dialog.repair.click()
    check.assert_called_once_with(repair=True)
    assert not commands


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("size", [(860, 560), (1000, 680)])
def test_advanced_offers_all_three_selections(qtbot, monkeypatch, tmp_path, dark, size):
    monkeypatch.setattr(settings, "sys", SimpleNamespace(platform="win32", frozen=True))
    dlg = settings.AppSettingsDialog(fpvs_root_dir=tmp_path, initial_category="Advanced")
    qtbot.addWidget(dlg)
    dlg.resize(*size)
    actions = []
    dlg.maintenance_requested.connect(actions.append)
    dlg.show()
    qtbot.wait(60)
    for action in m.ACTIONS:
        button = dlg.findChild(QPushButton, f"settings_maintenance_{action}")
        assert button and button.isVisible()
        button.click()
    assert actions == list(m.ACTIONS)
    assert not _visible_layout_issues(dlg, allow_vertical_scroll=True)


@pytest.mark.parametrize("gate", ["busy", "unsaved", "approved"])
def test_studio_stages_only_after_approval(qtbot, tmp_path, monkeypatch, gate):
    launch = Mock()
    monkeypatch.setattr(m, "open_review", launch)
    window = Mock()
    window._allow_project_handoff_during_launch.return_value = gate != "busy"
    window.prepare_project_handoff.return_value = gate != "unsaved"
    controller = SimpleNamespace(main_window=window, _update_lifecycle=update_lifecycle())
    dlg = settings.AppSettingsDialog(fpvs_root_dir=tmp_path)
    qtbot.addWidget(dlg)
    dlg.show()
    StudioController._request_maintenance(controller, dlg, "uninstall")
    qtbot.waitUntil(lambda: not dlg.maintenance_busy)
    if gate == "approved":
        assert launch.call_args.args[0] == "uninstall"
        window.close_for_project_handoff.assert_called_once()
    else:
        launch.assert_not_called()
        window.close_for_project_handoff.assert_not_called()
