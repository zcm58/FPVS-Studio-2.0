"""Registered Qt coverage for the shared Settings composition and save semantics."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QAbstractAnimation, QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPalette, QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialogButtonBox,
    QFrame,
    QLabel,
    QPushButton,
    QScrollArea,
    QWidget,
)
from tests.gui.helpers import assert_visible_children_within_parent, select_settings_category

from fpvs_studio.gui import display_settings_page
from fpvs_studio.gui.components import SectionCard, apply_studio_reduce_motion
from fpvs_studio.gui.design_system import contrast_ratio, resolve_studio_theme
from fpvs_studio.gui.display_preferences import ProjectDisplayDefaults, StudioDisplayPreferences
from fpvs_studio.gui.settings_dialog import AppSettingsDialog


def _assert_visible_settings_text_fits(dialog: AppSettingsDialog) -> None:
    assert_visible_children_within_parent(dialog, allow_scroll_content=True)
    for label in dialog.findChildren(QLabel):
        if not label.isVisible() or not label.text():
            continue
        context = f"{label.objectName() or label.text()}: {label.size().toTuple()}"
        if label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), context
        else:
            assert label.width() >= label.fontMetrics().horizontalAdvance(label.text()), context
        if label.property("studioTextRole") in ("sectionTitle", "subsectionTitle"):
            assert label.alignment() & Qt.AlignmentFlag.AlignLeft, context
    for control_type in (QCheckBox, QPushButton):
        for control in dialog.findChildren(control_type):
            if control.isVisible():
                assert control.width() >= control.sizeHint().width(), control.text()


def _assert_category_indicator_aligned(dialog: AppSettingsDialog) -> None:
    navigation = dialog.navigation
    indicator = navigation._indicator_rect()
    assert not indicator.isEmpty()
    assert QRectF(navigation.viewport().rect()).contains(indicator)
    assert QRectF(navigation.visualItemRect(navigation.currentItem())).contains(indicator)


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"], ids=["light", "dark"])
@pytest.mark.parametrize("size", [(860, 560), (1000, 680)], ids=["minimum", "default"])
def test_account_opens_openfpvs_and_shows_browser_failure_inline(
    qtbot, tmp_path, monkeypatch, background, size,
):
    targets = []

    def open_url(url):
        targets.append(url.toString())
        return len(targets) > 1

    monkeypatch.setattr(QDesktopServices, "openUrl", open_url)
    dialog = AppSettingsDialog(fpvs_root_dir=tmp_path, initial_category="Account")
    qtbot.addWidget(dialog)
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    dialog.setPalette(palette)
    dialog.resize(*size)
    dialog.show()
    QApplication.processEvents()
    assert not dialog.findChild(QWidget, "settings_account_library").isVisible()
    _assert_visible_settings_text_fits(dialog)
    qtbot.mouseClick(dialog.manage_account_button, Qt.MouseButton.LeftButton)
    account_url = "https://openfpvs.com/account"
    assert targets == [account_url]
    assert dialog.account_status.isVisible()
    dialog.manage_account_button.setFocus()
    qtbot.keyClick(dialog.manage_account_button, Qt.Key.Key_Tab)
    assert dialog.focusWidget() is dialog.account_status
    address_start = dialog.account_status.text().index(account_url)
    dialog.account_status.setSelection(address_start, len(account_url))
    assert dialog.account_status.selectedText() == account_url
    _assert_visible_settings_text_fits(dialog)
    qtbot.mouseClick(dialog.manage_account_button, Qt.MouseButton.LeftButton)
    assert targets == [account_url] * 2
    assert not dialog.account_status.isVisible()


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"], ids=["light", "dark"])
@pytest.mark.parametrize("size", [(860, 560), (1000, 680)], ids=["minimum", "default"])
def test_account_opens_the_studio_connection_dialog(qtbot, tmp_path, background, size):
    opened = []
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path,
        initial_category="Account",
        on_show_library=lambda: opened.append(True),
    )
    qtbot.addWidget(dialog)
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    dialog.setPalette(palette)
    dialog.resize(*size)
    dialog.show()
    QApplication.processEvents()
    _assert_visible_settings_text_fits(dialog)
    browser, connection = dialog.manage_account_button, dialog.account_connection_button
    assert browser.size() == connection.size()
    assert connection.text() == "Manage Studio Connection"
    assert browser.mapTo(dialog, browser.rect().topRight()).x() == (
        connection.mapTo(dialog, connection.rect().topRight()).x()
    )
    assert browser.mapTo(dialog, browser.rect().bottomLeft()).y() < (
        connection.mapTo(dialog, connection.rect().topLeft()).y()
    )
    dialog.navigation.setFocus()
    qtbot.keyClick(dialog.navigation, Qt.Key.Key_Tab)
    assert dialog.focusWidget() is browser
    qtbot.keyClick(browser, Qt.Key.Key_Tab)
    assert dialog.focusWidget() is connection
    qtbot.keyClick(connection, Qt.Key.Key_Space)
    assert opened == [True]
    assert not dialog.isVisible()


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"], ids=["light", "dark"])
@pytest.mark.parametrize("size", [(860, 560), (1000, 680)], ids=["minimum", "default"])
def test_settings_can_open_directly_to_recording(qtbot, tmp_path, background, size) -> None:
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path,
        initial_category="Recording",
        on_recording_configuration_changed=lambda _configuration: None,
    )
    qtbot.addWidget(dialog)
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    dialog.setPalette(palette)
    dialog.resize(*size)
    dialog.show()
    QApplication.processEvents()

    selector = dialog.recording_editor.biosemi_port_selector
    # The initial port discovery shows a status row and posts a nested layout request.
    qtbot.waitUntil(lambda: selector.height() >= selector.minimumSizeHint().height())
    assert dialog.size().toTuple() == size
    assert dialog.navigation.currentItem().text() == "Recording"
    assert dialog.page_title.text() == "Recording"
    assert dialog.pages.currentIndex() == dialog.navigation.currentRow()
    assert dialog.recording_editor.backend_combo.isVisible()
    assert dialog.apply_recording_button.isVisible()
    assert dialog.apply_recording_button.isEnabled()
    assert dialog.findChild(QPushButton, "settings_recording_setup") is None
    assert dialog.findChild(QPushButton, "settings_default_recording_setup") is None
    _assert_category_indicator_aligned(dialog)
    viewport = dialog.navigation.viewport()
    image = QImage(viewport.size(), QImage.Format.Format_RGB32)
    viewport.render(image)
    marker_center = dialog.navigation._indicator_rect().center().toPoint()
    assert image.pixelColor(marker_center) == QColor(resolve_studio_theme(palette).primary)
    _assert_visible_settings_text_fits(dialog)


@pytest.mark.parametrize(
    ("test_mode", "pilot_mode", "library"),
    [(False, False, False), (True, False, False), (True, True, True)],
    ids=["ordinary", "test-mode", "pilot-and-library"],
)
@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"], ids=["light", "dark"])
@pytest.mark.parametrize("size", [(860, 560), (1000, 680)], ids=["minimum", "default"])
def test_settings_categories_fit_minimum_and_default_sizes(
    qtbot, tmp_path, monkeypatch, test_mode, pilot_mode, library, background, size,
) -> None:
    monkeypatch.setattr(
        "fpvs_studio.gui.settings_dialog.widget_animation_duration", lambda _widget, _limit: 0,
    )
    root_path = tmp_path / ("Long research project root " * 5)
    dialog = AppSettingsDialog(
        fpvs_root_dir=root_path,
        theme_mode="auto",
        experiment_test_mode_available=test_mode,
        attentional_blink_pilot_mode_available=pilot_mode,
        on_show_library=(lambda: None) if library else None,
        on_show_root_folder_setup=lambda _: None,
        automatic_crash_reports_status=(
            "Crash reporting is enabled. The last report could not be sent while this "
            "computer was offline. It will be retried when a connection is available."
        ),
    )
    qtbot.addWidget(dialog)
    assert dialog.minimumSize().toTuple() == (860, 560)
    assert dialog.size().toTuple() == (1000, 680)
    dialog.resize(*size)
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    dialog.setPalette(palette)
    dialog.show()
    QApplication.processEvents()

    assert [dialog.navigation.item(index).text() for index in range(dialog.navigation.count())] == [
        "General", "Recording", "Display", "Appearance", "Workspace",
        *(["Gamepad & Input"] if sys.platform == "win32" else []),
        "Diagnostics", "Advanced", "Experimental", "Account",
    ]
    assert dialog.navigation.currentRow() == dialog.pages.currentIndex() == 0
    assert dialog.page_title.text() == "General"
    assert 0 < dialog.navigation.sizeHintForColumn(0) <= dialog.navigation.viewport().width()
    assert dialog.navigation.mapTo(dialog, dialog.navigation.rect().topRight()).x() < (
        dialog.pages.mapTo(dialog, dialog.pages.rect().topLeft()).x()
    )
    section_names = [
        "settings_appearance_section", "settings_workspace_section", "settings_participant_section",
    ]
    if test_mode:
        section_names.append("settings_developer_section")
    for name in section_names:
        section = dialog.findChild(QWidget, name)
        assert section is not None, name
        assert not isinstance(section, QFrame), name
        assert section.property("sectionCard") not in (True, "true"), name
        ancestor = section.parentWidget()
        while ancestor is not None:
            assert not isinstance(ancestor, SectionCard), name
            ancestor = ancestor.parentWidget()

    assert dialog.root_folder_value.toolTip() == str(root_path)
    assert root_path.name not in dialog.root_folder_value.text()
    assert str(root_path) in dialog.root_folder_value.accessibleName()
    assert not dialog.detailed_run_exports_checkbox.isChecked()
    assert "participant_summary.xlsx" in dialog.detailed_run_exports_checkbox.toolTip()
    assert "always saved" in dialog.detailed_run_exports_checkbox.toolTip()
    for index in range(dialog.navigation.count()):
        category = dialog.navigation.item(index).text()
        select_settings_category(dialog, category)
        assert dialog.pages.currentIndex() == index
        assert dialog.size().toTuple() == size, category
        assert dialog.navigation._indicator_animation.state() == QAbstractAnimation.State.Stopped
        _assert_category_indicator_aligned(dialog)
        _assert_visible_settings_text_fits(dialog)
        page = dialog.pages.currentWidget()
        assert isinstance(page, QScrollArea)
        assert page.horizontalScrollBar().maximum() == 0, category
        titles = [
            label for label in page.findChildren(QLabel)
            if label.isVisible() and label.property("studioTextRole") == "sectionTitle"
        ]
        if category != "Diagnostics":
            assert titles, category
            assert dialog.page_title.font().pixelSize() > titles[0].font().pixelSize()
        for label in page.findChildren(QLabel):
            if label.isVisible() and label.property("studioTextRole") == "subsectionTitle":
                assert label.font().pixelSize() < titles[0].font().pixelSize()
        if category == "General":
            reminder = dialog.sophia_mode_checkbox
            ticker = dialog.sophia_mode_ticker_checkbox
            offset = ticker.mapTo(page, QPoint()).x() - reminder.mapTo(page, QPoint()).x()
            assert 16 <= offset <= 32
        if category == "Workspace":
            expected = ["Studio root folder"]
            if library:
                expected.append("Experiment Library")
            assert [label.text() for label in titles] == expected
            assert dialog.root_folder_value.isVisible()
            assert dialog.library_button.isVisible() is library
            assert dialog.library_button.text() == "Manage Library Access…"
            assert page.findChild(QPushButton, "manage_condition_templates_button") is None
        if category == "Gamepad & Input":
            assert [label.text() for label in titles] == ["Controller", "Button assignments"]
        if category == "Recording":
            device = next(label for label in page.findChildren(QLabel)
                          if label.text() == "Recording device")
            assert device.property("studioTextRole") == "body"
            theme = resolve_studio_theme(palette)
            assert contrast_ratio(
                device.palette().windowText().color().name(), theme.page_background,
            ) >= 4.5
        if category == "Diagnostics":
            assert [label.text() for label in titles] == ["Crash reporting"]
            assert dialog.crash_reports_checkbox.isVisible()
            assert not dialog.report_disclosure.isChecked()
            dialog.report_disclosure.click()
            QApplication.processEvents()
            _assert_visible_settings_text_fits(dialog)
            assert page.findChild(QLabel, "automatic_crash_reports_details").isVisible()
        title_left_edges = {label.mapTo(page, label.rect().topLeft()).x() for label in titles}
        assert len(title_left_edges) <= 1, category
        page.verticalScrollBar().setValue(page.verticalScrollBar().maximum())
        QApplication.processEvents()
        _assert_visible_settings_text_fits(dialog)
        assert page.widget().mapTo(page.viewport(), page.widget().rect().bottomRight()).y() <= (
            page.viewport().height()
        ), category


@pytest.mark.parametrize("initial_mode", ["light", "dark", "auto"])
def test_theme_choices_are_exclusive_and_apply_immediately(qtbot, tmp_path, initial_mode) -> None:
    changes: list[str] = []
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, theme_mode=initial_mode, on_theme_mode_changed=changes.append,
    )
    qtbot.addWidget(dialog)
    select_settings_category(dialog, "Appearance")
    dialog.show()
    QApplication.processEvents()

    assert set(dialog.theme_buttons) == {"light", "dark", "auto"}
    assert all(isinstance(button, QPushButton) for button in dialog.theme_buttons.values())
    assert all(button.isCheckable() for button in dialog.theme_buttons.values())
    assert dialog.theme_button_group.exclusive()
    assert dialog.theme_buttons[initial_mode].isChecked()
    assert "system" in dialog.theme_buttons["auto"].toolTip().lower()
    assert not dialog.theme_buttons["dark"].toolTip()
    assert not dialog.theme_buttons["light"].toolTip()
    assert any(label.text() == "Appearance" for label in dialog.findChildren(QLabel))
    assert changes == []

    modes = [mode for mode in ("light", "dark", "auto") if mode != initial_mode]
    modes.append(initial_mode)
    for index, mode in enumerate(modes, start=1):
        button = dialog.theme_buttons[mode]
        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
        assert changes == modes[:index]
        assert [key for key, value in dialog.theme_buttons.items() if value.isChecked()] == [mode]
        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
        assert button.isChecked()
        assert changes == modes[:index]
        assert not dialog.theme_status.isVisible()
    _assert_visible_settings_text_fits(dialog)
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Close),
        Qt.MouseButton.LeftButton,
    )
    assert changes == modes
    assert dialog.theme_buttons[initial_mode].isChecked()


@pytest.mark.parametrize("failure_type", [ValueError, OSError])
def test_theme_save_failure_restores_selection_and_can_retry(
    qtbot, tmp_path, failure_type,
) -> None:
    attempts: list[str] = []

    def save(mode: str) -> None:
        attempts.append(mode)
        if len(attempts) == 1:
            raise failure_type("Synthetic preference save failure")

    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, theme_mode="auto", on_theme_mode_changed=save,
    )
    qtbot.addWidget(dialog)
    select_settings_category(dialog, "Appearance")
    dialog.show()
    qtbot.mouseClick(dialog.theme_buttons["dark"], Qt.MouseButton.LeftButton)
    assert attempts == ["dark"]
    assert dialog.theme_buttons["auto"].isChecked()
    assert not dialog.theme_buttons["dark"].isChecked()
    assert dialog.theme_status.isVisible()
    assert dialog.theme_selector._position == 2
    assert "Try again" in dialog.theme_status.text()
    QApplication.processEvents()
    assert dialog.size().toTuple() == (1000, 680)
    _assert_visible_settings_text_fits(dialog)

    dialog.theme_buttons["dark"].setFocus()
    qtbot.keyClick(dialog.theme_buttons["dark"], Qt.Key.Key_Space)
    assert attempts == ["dark", "dark"]
    assert dialog.theme_buttons["dark"].isChecked()
    assert not dialog.theme_buttons["auto"].isChecked()
    assert not dialog.theme_status.isVisible()


def test_theme_selector_glides_retargets_and_respects_reduce_motion(
    qtbot, qapp, tmp_path, monkeypatch,
) -> None:
    monkeypatch.setattr("fpvs_studio.gui.components._system_motion_enabled", lambda: True)
    previous = qapp.property("studioReduceMotion")
    apply_studio_reduce_motion(qapp, False)
    dialog = AppSettingsDialog(fpvs_root_dir=tmp_path, initial_category="Appearance")
    qtbot.addWidget(dialog)
    dialog.show()
    selector = dialog.theme_selector
    animation = selector._animation
    try:
        assert selector._position == 2
        dialog.theme_buttons["light"].click()
        assert dialog.theme_buttons["light"].isChecked()
        assert animation.state() == QAbstractAnimation.State.Running
        animation.pause()
        animation.setCurrentTime(animation.duration() // 8)
        current = selector._position
        assert 0 < current < 2
        dialog.theme_buttons["dark"].click()
        assert animation.startValue() == pytest.approx(current)
        apply_studio_reduce_motion(qapp, True)
        assert animation.state() == QAbstractAnimation.State.Stopped
        assert selector._position == 1
        dialog.theme_buttons["auto"].click()
        assert selector._position == 2
        assert animation.state() == QAbstractAnimation.State.Stopped
    finally:
        qapp.setProperty("studioReduceMotion", previous)


def test_settings_changes_are_immediate_and_close_keeps_them(qtbot, tmp_path) -> None:
    changes: list[bool] = []
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path,
        detailed_run_exports_enabled=False,
        on_detailed_run_exports_changed=changes.append,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.mouseClick(dialog.detailed_run_exports_checkbox, Qt.MouseButton.LeftButton)
    assert changes == [True]
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Close),
        Qt.MouseButton.LeftButton,
    )
    assert changes == [True]


def test_settings_root_details_follow_new_root_selection(qtbot, tmp_path) -> None:
    updated_root = tmp_path / "New research root"
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path,
        on_show_root_folder_setup=lambda _: updated_root,
    )
    qtbot.addWidget(dialog)
    select_settings_category(dialog, "Workspace")
    dialog.show()
    assert str(tmp_path) in dialog.root_folder_value.accessibleName()
    qtbot.mouseClick(dialog.root_folder_setup_button, Qt.MouseButton.LeftButton)
    assert dialog.root_folder_value.text().endswith(updated_root.name)
    assert str(updated_root) in dialog.root_folder_value.accessibleName()


def test_reduce_motion_restores_checkbox_when_preference_cannot_be_saved(qtbot, tmp_path):
    def save(enabled: bool) -> None:
        if enabled:
            raise OSError("Could not save the preference")

    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, initial_category="Appearance", on_reduce_motion_changed=save,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.reduce_motion_checkbox.click()
    assert not dialog.reduce_motion_checkbox.isChecked()
    assert dialog.motion_status.isVisible()
    assert "could not be saved" in dialog.motion_status.text()


def test_settings_navigation_supports_mouse_keyboard_and_keeps_saved_choices(qtbot, tmp_path):
    export_changes = []
    theme_changes = []
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path,
        on_detailed_run_exports_changed=export_changes.append,
        on_theme_mode_changed=theme_changes.append,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    qtbot.mouseClick(dialog.detailed_run_exports_checkbox, Qt.MouseButton.LeftButton)
    appearance = dialog.navigation.findItems("Appearance", Qt.MatchFlag.MatchExactly)[0]
    qtbot.mouseClick(
        dialog.navigation.viewport(), Qt.MouseButton.LeftButton,
        pos=dialog.navigation.visualItemRect(appearance).center(),
    )
    assert dialog.page_title.text() == "Appearance"
    qtbot.mouseClick(dialog.theme_buttons["dark"], Qt.MouseButton.LeftButton)
    dialog.navigation.setFocus()
    qtbot.keyClick(dialog.navigation, Qt.Key.Key_Up)
    assert dialog.page_title.text() == "Display"
    qtbot.keyClick(dialog.navigation, Qt.Key.Key_Up)
    assert dialog.page_title.text() == "Recording"
    qtbot.keyClick(dialog.navigation, Qt.Key.Key_Up)
    assert dialog.page_title.text() == "General"
    assert dialog.pages.currentIndex() == 0
    assert dialog.detailed_run_exports_checkbox.isChecked()
    qtbot.keyClick(dialog.navigation, Qt.Key.Key_Down)
    qtbot.keyClick(dialog.navigation, Qt.Key.Key_Down)
    qtbot.keyClick(dialog.navigation, Qt.Key.Key_Down)
    assert dialog.page_title.text() == "Appearance"
    assert dialog.theme_buttons["dark"].isChecked()
    assert export_changes == [True]
    assert theme_changes == ["dark"]
    qtbot.keyClick(dialog.navigation, Qt.Key.Key_Tab)
    page = dialog.pages.currentWidget()
    assert page is dialog.focusWidget() or page.isAncestorOf(dialog.focusWidget())
    qtbot.keyClick(dialog, Qt.Key.Key_Escape)
    assert not dialog.isVisible()
    assert export_changes == [True]
    assert theme_changes == ["dark"]


def test_settings_tab_order_keeps_close_after_controls_and_reloaded_editor(qtbot, tmp_path):
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path,
        on_show_root_folder_setup=lambda _: None,
        on_show_library=lambda: None,
        on_automatic_crash_reports_changed=lambda _: None,
        on_recording_configuration_changed=lambda _: None,
        default_recording_configuration={"recording_backend": "unicorn_udp"},
        on_use_default_recording_configuration=lambda: None,
    )
    qtbot.addWidget(dialog)
    dialog.show()

    def sequence(name, controls):
        select_settings_category(dialog, name)
        dialog.navigation.setFocus()
        for control in controls:
            qtbot.keyClick(dialog.focusWidget(), Qt.Key.Key_Tab)
            assert dialog.focusWidget() is control

    sequence("Workspace", [
        dialog.root_folder_setup_button, dialog.library_button, dialog._close_button,
    ])
    sequence("Diagnostics", [
        dialog.crash_reports_checkbox, dialog.report_disclosure, dialog._close_button,
    ])
    select_settings_category(dialog, "Recording")
    dialog.use_default_recording_button.click()
    editor = dialog.recording_editor
    sequence("Recording", [editor.backend_combo, editor.port_edit, dialog.apply_recording_button])
    sequence("Workspace", [
        dialog.root_folder_setup_button, dialog.library_button, dialog._close_button,
    ])


def test_account_stays_at_bottom_with_one_keyboard_list(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "fpvs_studio.gui.settings_dialog.widget_animation_duration", lambda _widget, _limit: 0,
    )
    dialog = AppSettingsDialog(fpvs_root_dir=tmp_path, initial_category="Experimental")
    qtbot.addWidget(dialog)
    dialog.show()
    nav = dialog.navigation
    nav.setFocus()
    account = nav.item(nav.count() - 1)
    experimental = nav.item(nav.count() - 2)
    assert account.textAlignment() == Qt.AlignmentFlag.AlignCenter
    assert dialog.version_value.alignment() & Qt.AlignmentFlag.AlignHCenter
    for size in ((860, 560), (1000, 680), (860, 560)):
        dialog.resize(*size)
        qtbot.waitUntil(
            lambda: nav.visualItemRect(account).bottom() == nav.viewport().rect().bottom(),
        )
        rect = nav.visualItemRect(account)
        previous = nav.visualItemRect(experimental)
        assert rect.height() == previous.height()
        assert rect.top() - previous.bottom() >= 16
        assert nav.verticalScrollBar().maximum() == 0
        gap = QPoint(rect.center().x(), rect.top() - 8)
        assert nav.itemAt(gap) is None
        qtbot.mouseClick(nav.viewport(), Qt.MouseButton.LeftButton, pos=gap)
        assert nav.currentItem() is experimental
        qtbot.keyClick(nav, Qt.Key.Key_Down)
        assert nav.currentItem() is account
        assert dialog.page_title.text() == "Account"
        _assert_category_indicator_aligned(dialog)
        qtbot.keyClick(nav, Qt.Key.Key_Up)
        assert nav.currentItem() is experimental
        qtbot.mouseClick(nav.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        assert dialog.page_title.text() == "Account"
        qtbot.keyClick(nav, Qt.Key.Key_Up)


def test_report_disclosure_reverses_and_honors_motion_preferences(
    qtbot, tmp_path, monkeypatch, qapp,
):
    monkeypatch.setattr("fpvs_studio.gui.components._system_motion_enabled", lambda: True)
    previous = qapp.property("studioReduceMotion")
    apply_studio_reduce_motion(qapp, False)
    changes = []
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, initial_category="Diagnostics",
        on_automatic_crash_reports_changed=changes.append,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    button = dialog.report_disclosure
    animation = button._animation
    fixed = [dialog.crash_reports_checkbox, button, dialog._close_button]
    geometry = [control.geometry() for control in fixed]
    try:
        button.setFocus()
        button.click()
        assert animation.state() == QAbstractAnimation.State.Running
        assert 0 < animation.duration() <= 160
        animation.pause()
        animation.setCurrentTime(animation.duration() // 4)
        opacity = button._fade.opacity()
        assert 0 < opacity < 1
        button.click()
        assert animation.startValue() == pytest.approx(opacity)
        assert button._fade.opacity() == pytest.approx(opacity)
        apply_studio_reduce_motion(qapp, True)
        assert animation.state() == QAbstractAnimation.State.Stopped
        assert not button._details.isVisible()
        button.click()
        QApplication.processEvents()
        assert animation.state() == QAbstractAnimation.State.Stopped
        assert button._details.isVisible() and button._fade.opacity() == 1
        assert dialog.focusWidget() is button
        assert [control.geometry() for control in fixed] == geometry
        for _ in range(2):
            button.click()
            QApplication.processEvents()
            assert [control.geometry() for control in fixed] == geometry
        apply_studio_reduce_motion(qapp, False)
        button.click()
        select_settings_category(dialog, "General")
        assert animation.state() == QAbstractAnimation.State.Stopped
        select_settings_category(dialog, "Diagnostics")
        assert not button.isChecked() and not button._details.isVisible()
        monkeypatch.setattr("fpvs_studio.gui.components._system_motion_enabled", lambda: False)
        button.click()
        assert animation.state() == QAbstractAnimation.State.Stopped
        assert button._details.isVisible()
        assert not changes
    finally:
        qapp.setProperty("studioReduceMotion", previous)


def test_settings_category_indicator_can_reverse_and_stops_on_close(
    qtbot, tmp_path, monkeypatch,
) -> None:
    monkeypatch.setattr(
        "fpvs_studio.gui.settings_dialog.widget_animation_duration", lambda _widget, limit: limit,
    )
    dialog = AppSettingsDialog(fpvs_root_dir=tmp_path)
    qtbot.addWidget(dialog)
    dialog.resize(860, 560)
    dialog.show()
    QApplication.processEvents()

    navigation = dialog.navigation
    animation = navigation._indicator_animation
    _assert_category_indicator_aligned(dialog)
    start = navigation._indicator_rect().center().y()
    diagnostics_row = navigation.row(
        navigation.findItems("Diagnostics", Qt.MatchFlag.MatchExactly)[0],
    )
    navigation.setCurrentRow(diagnostics_row)
    assert dialog.pages.currentIndex() == diagnostics_row
    assert dialog.page_title.text() == "Diagnostics"
    assert animation.state() == QAbstractAnimation.State.Running
    assert 0 < animation.duration() <= 150
    animation.pause()
    animation.setCurrentTime(animation.duration() // 8)
    in_flight = navigation._indicator_rect()
    destination = navigation.visualItemRect(navigation.currentItem())
    assert start < in_flight.center().y() < destination.top()
    assert QRectF(navigation.viewport().rect()).contains(in_flight)

    navigation.setCurrentRow(0)
    assert dialog.pages.currentIndex() == 0
    assert dialog.page_title.text() == "General"
    assert navigation._indicator_rect().center().y() == pytest.approx(in_flight.center().y())
    animation.setCurrentTime(animation.duration())
    _assert_category_indicator_aligned(dialog)

    navigation.setCurrentRow(diagnostics_row)
    assert animation.state() == QAbstractAnimation.State.Running
    dialog.reject()
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert navigation._indicator_row == diagnostics_row


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_settings_long_page_scrolls_with_wheel_while_navigation_and_close_stay_fixed(
    qtbot, tmp_path, background,
):
    dialog = AppSettingsDialog(fpvs_root_dir=tmp_path)
    qtbot.addWidget(dialog)
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    dialog.setPalette(palette)
    dialog.resize(860, 560)
    select_settings_category(dialog, "General")
    page = dialog.pages.currentWidget()
    assert isinstance(page, QScrollArea)
    note = QLabel("\n".join(f"Example note {index}" for index in range(30)), page.widget())
    page.widget().layout().addWidget(note)
    dialog.show()
    QApplication.processEvents()
    scrollbar = page.verticalScrollBar()
    assert scrollbar.maximum() > 0
    assert page.horizontalScrollBar().maximum() == 0
    assert scrollbar.value() == 0
    sidebar = dialog.navigation.parentWidget()
    close_button = dialog.button_box.button(QDialogButtonBox.StandardButton.Close)
    fixed_widgets = (sidebar, dialog.navigation, dialog.page_title, close_button)
    fixed_geometry = [widget.geometry() for widget in fixed_widgets]
    viewport = page.viewport()
    position = viewport.rect().center()
    wheel = QWheelEvent(
        QPointF(position), QPointF(viewport.mapToGlobal(position)),
        QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    QApplication.sendEvent(viewport, wheel)
    qtbot.waitUntil(lambda: scrollbar.value() > 0)
    scrollbar.setValue(scrollbar.maximum())
    QApplication.processEvents()
    status_bottom = note.mapTo(viewport, note.rect().bottomRight())
    assert 0 <= status_bottom.y() < viewport.height()
    assert dialog.page_title.text() == dialog.navigation.currentItem().text() == "General"
    assert [widget.geometry() for widget in fixed_widgets] == fixed_geometry
    for widget in fixed_widgets:
        assert widget.isVisible()
        assert dialog.rect().contains(widget.mapTo(dialog, widget.rect().topLeft()))
        assert dialog.rect().contains(widget.mapTo(dialog, widget.rect().bottomRight()))
    assert_visible_children_within_parent(sidebar)
    assert_visible_children_within_parent(dialog.button_box)
    select_settings_category(dialog, "Diagnostics")
    select_settings_category(dialog, "General")
    assert scrollbar.value() == scrollbar.maximum()
    qtbot.mouseClick(close_button, Qt.MouseButton.LeftButton)
    assert not dialog.isVisible()


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
@pytest.mark.parametrize("state", ["off", "password", "wrong", "pending", "active", "disabling"])
def test_advanced_developer_mode_geometry_and_password(qtbot, tmp_path, background, state):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QLineEdit

    from fpvs_studio.developer.mode import DeveloperMode

    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    if state in {"active", "disabling"}:
        settings.setValue("developer/enabled", True)
    mode = DeveloperMode(settings)
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, developer_mode_active=mode.active,
        developer_mode_requested=mode.requested, on_developer_mode_changed=mode.configure,
    )
    qtbot.addWidget(dialog)
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    dialog.setPalette(palette)
    select_settings_category(dialog, "Advanced")
    dialog.show()
    if state in {"password", "wrong", "pending"}:
        dialog.developer_mode_checkbox.click()
        assert not mode.requested
        assert dialog.developer_password.echoMode() == QLineEdit.EchoMode.Password
    if state in {"wrong", "pending"}:
        dialog.developer_password.setText("wrong" if state == "wrong" else "developer")
        dialog.developer_enable_button.click()
        assert not dialog.developer_password.text()
    if state == "wrong":
        assert "Incorrect" in dialog.developer_status.text()
        assert not mode.requested
        dialog.developer_cancel_button.click()
        assert not dialog.developer_mode_checkbox.isChecked()
    if state == "disabling":
        dialog.developer_mode_checkbox.click()
    if state in {"pending", "disabling"}:
        assert "Restart required" in dialog.developer_status.text()
        assert mode.restart_required
    QApplication.processEvents()
    assert_visible_children_within_parent(dialog)
    for checkbox in dialog.findChildren(QCheckBox):
        if checkbox.isVisible():
            assert checkbox.width() >= checkbox.sizeHint().width()
    dialog.close()
    assert settings.value("developer/enabled", False, type=bool) == (state in {"pending", "active"})


def test_password_enter_enables_once_without_closing_settings(qtbot, tmp_path):
    calls = []
    def enable(enabled, password):
        calls.append((enabled, password))
        return password == "developer"
    dialog = AppSettingsDialog(fpvs_root_dir=tmp_path, on_developer_mode_changed=enable)
    qtbot.addWidget(dialog)
    select_settings_category(dialog, "Advanced")
    dialog.show()
    dialog.developer_mode_checkbox.click()
    qtbot.keyClicks(dialog.developer_password, "developer")
    qtbot.keyClick(dialog.developer_password, Qt.Key.Key_Return)
    assert calls == [(True, "developer")]
    assert dialog.isVisible()
    assert "Restart required" in dialog.developer_status.text()


@pytest.mark.parametrize("backend", ["biosemi_active_three", "brainproducts_triggerbox", None])
def test_companion_unavailable_preserves_saved_preference(qtbot, tmp_path, backend):
    saves = []
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, initial_category="Experimental",
        recording_configuration={"recording_backend": backend},
        companion_settings=(True, "", ""),
        on_companion_changed=lambda *values: saves.append(values),
    )
    qtbot.addWidget(dialog)
    checkbox = dialog.findChild(QCheckBox, "recording_companion_enabled")
    assert not checkbox.isEnabled() and not checkbox.isChecked()
    dialog.accept()
    assert not saves


@pytest.mark.parametrize("size", [(860, 560), (1000, 680)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_display_settings_detect_save_and_reopen(qtbot, qapp, tmp_path, monkeypatch, size, theme):
    displays = (
        display_settings_page.DetectedDisplay(r"\\.\DISPLAY1", "Display 1", 1920, 1080, 59.94,
                                             primary=True),
        display_settings_page.DetectedDisplay(r"\\.\DISPLAY3", "Display 3", 3840, 2160, 120.0),
        display_settings_page.DetectedDisplay(r"\\.\DISPLAY4", "Display 4", 2560, 1440, 144.0,
                                             variable=True),
    )
    monkeypatch.setattr(display_settings_page, "detect_displays", lambda: displays)
    saves = []
    studio_key = display_settings_page.studio_screen_key(qapp.primaryScreen())
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, initial_category="Display",
        on_save_display_preferences=saves.append,
    )
    qtbot.addWidget(dialog)
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#202124" if theme == "dark" else "#f4f7fb"))
    dialog.setPalette(palette)
    dialog.resize(*size)
    dialog.show()
    page = dialog.display_page
    qtbot.waitUntil(lambda: page.displays.rowCount() == 3 and page.detect_button.isEnabled())
    assert page.displays.item(1, 1).text() == "3,840 × 2,160 px"
    assert page.displays.item(1, 2).text() == "120 Hz"
    assert page.displays.item(2, 2).text() == "144 Hz (dynamic)"
    _assert_visible_settings_text_fits(dialog)
    for column in range(page.displays.columnCount()):
        header = page.displays.horizontalHeaderItem(column).text()
        assert page.displays.columnWidth(column) > page.displays.fontMetrics().horizontalAdvance(
            header,
        )
    assert not page.save_button.isEnabled()
    assert page.save_button.isVisible()
    buttons = (
        page.detect_button, page.identify_button, page.use_detected_button,
        page.save_button, dialog._close_button,
    )
    assert len({widget.size().toTuple() for widget in buttons if widget.isVisible()}) == 1
    fields = (page.width_spin, page.height_spin, page.refresh_combo, page.screen_width_edit)
    assert len({field.size().toTuple() for field in fields}) == 1
    assert page.studio_combo.size() == page.experiment_combo.size()
    assert page.studio_combo.height() == page.width_spin.height()
    assert page.refresh_combo.geometry().right() < page.use_detected_button.geometry().left()
    assert page.save_button.mapTo(dialog, page.save_button.rect().center()).y() == (
        dialog._close_button.mapTo(dialog, dialog._close_button.rect().center()).y()
    )

    studio_index = next(
        i for i in range(page.studio_combo.count()) if page.studio_combo.itemData(i) == studio_key
    )
    page.studio_combo.setCurrentIndex(studio_index)
    page.experiment_combo.setCurrentIndex(page.experiment_combo.findData(displays[2].device))
    page.use_defaults.setChecked(True)
    page.use_detected_button.click()
    assert page.width_spin.value() == 2560
    assert page.refresh_combo.currentData() is None
    assert "fixed refresh rate" in page.save_status.text()
    width_text = page._width_validator.locale().toString(54.25, "f", 2)
    page.screen_width_edit.setText("0")
    assert not page.save_button.isEnabled()
    assert "1 to 500 cm" in page.save_status.text()
    page.screen_width_edit.setText(width_text)

    page.experiment_combo.setCurrentIndex(page.experiment_combo.findData(displays[1].device))
    page.use_detected_button.click()
    assert page.width_spin.value() == 3840
    assert page.height_spin.value() == 2160
    assert page.refresh_combo.currentData() == 120.0
    assert page.screen_width_edit.text() == width_text
    assert not saves
    page.use_detected_button.setFocus()
    qtbot.keyClick(page.use_detected_button, Qt.Key.Key_Tab)
    assert dialog.focusWidget() is page.screen_width_edit
    qtbot.keyClick(page.screen_width_edit, Qt.Key.Key_Tab)
    assert dialog.focusWidget() is page.save_button
    qtbot.keyClick(page.save_button, Qt.Key.Key_Tab)
    assert dialog.focusWidget() is dialog._close_button
    page.save_button.click()
    assert saves == [StudioDisplayPreferences(
        studio_display=studio_key,
        experiment_display=displays[1].device,
        project_defaults=ProjectDisplayDefaults(
            screen_width_px=3840, screen_height_px=2160, preferred_refresh_hz=120.0,
            screen_width_cm=54.25,
        ),
    )]
    assert not page.save_button.isEnabled()
    dialog.close()

    monkeypatch.setattr(display_settings_page, "detect_displays", lambda: displays[:1])
    reopened = AppSettingsDialog(
        fpvs_root_dir=tmp_path, initial_category="Display", display_preferences=saves[0],
        on_save_display_preferences=saves.append,
    )
    qtbot.addWidget(reopened)
    reopened.show()
    page = reopened.display_page
    qtbot.waitUntil(lambda: page.displays.rowCount() == 1 and page.detect_button.isEnabled())
    assert page.studio_combo.currentData() == studio_key
    assert page.experiment_combo.currentData() == displays[1].device
    assert page.experiment_combo.currentText() == "Display 3 (Disconnected)"
    assert page.screen_width_edit.text() == width_text
    assert not page.use_detected_button.isEnabled()
    assert not page.save_button.isEnabled()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Display settings shortcut")
def test_display_identification_opens_windows_system_display(qtbot, tmp_path, monkeypatch):
    urls = []
    monkeypatch.setattr(display_settings_page, "detect_displays", lambda: ())
    def unavailable(url):
        urls.append(url.toString())
        return False

    monkeypatch.setattr(QDesktopServices, "openUrl", unavailable)
    dialog = AppSettingsDialog(fpvs_root_dir=tmp_path, initial_category="Display")
    qtbot.addWidget(dialog)
    dialog.show()
    page = dialog.display_page
    qtbot.waitUntil(page.detect_button.isEnabled)
    page.identify_button.click()
    assert urls == ["ms-settings:display"]
    assert "System > Display" in page.detection_status.text()


def test_display_preview_follows_draft_selection_and_hides_when_display_goes_away(
    qtbot, qapp, tmp_path, monkeypatch,
):
    area = qapp.primaryScreen().availableGeometry()
    first_key = ("Display one", "", "", "")
    second_key = ("Display two", "", "", "")
    left_half = QRect(area.left(), area.top(), area.width() // 2, area.height())
    screens = {
        first_key: SimpleNamespace(availableGeometry=lambda: left_half),
        second_key: SimpleNamespace(availableGeometry=lambda: area),
    }
    monkeypatch.setattr(display_settings_page, "detect_displays", lambda: ())
    monkeypatch.setattr(display_settings_page, "resolve_studio_screen", screens.get)
    monkeypatch.setattr(
        display_settings_page.DisplaySettingsPage, "_studio_displays",
        lambda _page: (("Display one", first_key), ("Display two", second_key)),
    )
    saves = []
    dialog = AppSettingsDialog(
        fpvs_root_dir=tmp_path, initial_category="Display",
        on_save_display_preferences=saves.append,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    page = dialog.display_page
    qtbot.waitUntil(page.detect_button.isEnabled)
    page.studio_combo.setCurrentIndex(1)
    page.preview_toggle.click()
    preview = page._preview
    assert preview is not None and preview.isVisible()
    assert preview.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert not preview.isFullScreen()
    first_position = preview.pos()

    page.studio_combo.setCurrentIndex(2)
    assert page._preview is preview and preview.isVisible()
    assert preview.pos().x() - first_position.x() == area.right() - left_half.right()
    assert preview.display_name.text() == "Display two"
    assert not saves

    del screens[second_key]
    page._schedule_topology_refresh(None)
    qtbot.waitUntil(lambda: not preview.isVisible())
    assert not page.preview_toggle.isEnabled()
    assert not page.preview_toggle.isChecked()

    page.studio_combo.setCurrentIndex(1)
    page.preview_toggle.click()
    assert preview.isVisible()
    select_settings_category(dialog, "General")
    assert not preview.isVisible()
    assert not page.preview_toggle.isChecked()
    assert not saves
