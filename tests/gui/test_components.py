"""Smoke tests for shared GUI component helpers."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QAbstractAnimation, Qt
from PySide6.QtGui import QColor, QImage, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from tests.gui.helpers import assert_visible_children_within_parent

from fpvs_studio.gui import components
from fpvs_studio.gui.components import (
    ActionFeedbackButton,
    MoveFeedbackList,
    ResultFeedbackLabel,
    SectionCard,
    SetupMetricStrip,
    SetupProgressStepper,
    SetupSourceCard,
    apply_dialog_theme,
    apply_fixation_settings_theme,
    error_text_stylesheet,
    fixation_settings_stylesheet,
    form_controls_stylesheet,
    home_page_stylesheet,
    image_size_preview_dialog_stylesheet,
    mark_error_text,
    mark_launch_action,
    mark_primary_action,
    mark_secondary_action,
    mark_welcome_action,
    section_card_stylesheet,
    setup_wizard_stylesheet,
    studio_theme_stylesheet,
    welcome_window_stylesheet,
)
from fpvs_studio.gui.design_system import (
    DARK_STUDIO_THEME,
    LIGHT_STUDIO_THEME,
    StudioColorScheme,
    contrast_ratio,
    resolve_studio_theme,
)


def _palette_with_window_color(window_color: str) -> QPalette:
    palette = QPalette()
    color = QColor(window_color)
    palette.setColor(QPalette.ColorRole.Window, color)
    palette.setColor(QPalette.ColorRole.Base, color)
    palette.setColor(QPalette.ColorRole.Button, color)
    text_color = QColor("#f3f6fb" if color.lightness() < 128 else "#1f2f44")
    palette.setColor(QPalette.ColorRole.Text, text_color)
    palette.setColor(
        QPalette.ColorRole.WindowText,
        text_color,
    )
    return palette


def test_action_role_helpers_mark_expected_properties(qtbot) -> None:
    primary_button = QPushButton("Primary")
    secondary_button = QPushButton("Secondary")
    launch_button = QPushButton("Launch")
    welcome_button = QPushButton("Welcome")
    for button in (primary_button, secondary_button, launch_button, welcome_button):
        qtbot.addWidget(button)

    mark_primary_action(primary_button)
    mark_secondary_action(secondary_button)
    mark_launch_action(launch_button, home=True)
    mark_welcome_action(welcome_button, "primary")

    assert primary_button.property("primaryActionRole") == "true"
    assert secondary_button.property("secondaryActionRole") == "true"
    assert launch_button.property("launchActionRole") == "primary"
    assert launch_button.property("primaryActionRole") == "true"
    assert launch_button.property("homeActionRole") == "primary"
    assert welcome_button.property("welcomeRole") == "primary"


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"], ids=["light", "dark"])
def test_action_confirmation_paints_then_settles_without_moving_buttons(
    qtbot, monkeypatch, background,
) -> None:
    monkeypatch.setattr(components, "widget_animation_duration", lambda _button, limit: limit)
    dialog = QDialog()
    qtbot.addWidget(dialog)
    dialog.setPalette(_palette_with_window_color(background))
    apply_dialog_theme(dialog)
    layout = QHBoxLayout(dialog)
    copy = ActionFeedbackButton("Copy Folder Path", "Copied", dialog)
    sibling = QPushButton("Open Folder", dialog)
    layout.addWidget(sibling)
    layout.addWidget(copy)
    dialog.show()
    dialog.activateWindow()
    copy.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    initial_geometry = [button.geometry() for button in (sibling, copy)]
    assert dialog.focusWidget() is copy

    def accent_pixel() -> QColor:
        image = QImage(copy.size(), QImage.Format.Format_RGB32)
        copy.render(image)
        return image.pixelColor(copy.width() // 2, copy._ACCENT_INSET)

    normal = accent_pixel()
    copy.confirm()
    animation = copy._accent_animation
    animation.pause()
    QApplication.processEvents()
    assert copy.text() == "Copied"
    assert accent_pixel() != normal
    assert 0 < animation.duration() <= 120
    assert dialog.focusWidget() is copy
    assert [button.geometry() for button in (sibling, copy)] == initial_geometry

    animation.setCurrentTime(animation.duration())
    assert accent_pixel() == normal
    assert copy.text() == "Copied"
    copy._confirmation_timer.setInterval(1)
    qtbot.waitUntil(lambda: copy.text() == "Copy Folder Path")
    assert [button.geometry() for button in (sibling, copy)] == initial_geometry


def test_action_confirmation_reduced_motion_clears_when_disabled_or_hidden(
    qtbot, monkeypatch,
) -> None:
    monkeypatch.setattr(components, "widget_animation_duration", lambda _button, _limit: 0)
    button = ActionFeedbackButton("Save Default Settings", "Saved")
    qtbot.addWidget(button)
    button.show()
    QApplication.processEvents()
    original_size = button.sizeHint()
    button.confirm()
    assert button.text() == "Saved"
    assert button.sizeHint() == original_size
    assert button._accent_animation.state() == QAbstractAnimation.State.Stopped
    assert button._accent_opacity == 0.0
    button.setEnabled(False)
    assert button.text() == "Save Default Settings"
    assert not button._confirmation_timer.isActive()

    button.setEnabled(True)
    button.confirm()
    assert button.text() == "Saved"
    button.hide()
    assert button.text() == "Save Default Settings"
    assert not button._confirmation_timer.isActive()


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"], ids=["light", "dark"])
def test_result_heading_accent_preserves_geometry_and_respects_motion(
    qtbot, monkeypatch, background,
) -> None:
    monkeypatch.setattr(components, "widget_animation_duration", lambda _label, limit: limit)
    heading = ResultFeedbackLabel("Results")
    qtbot.addWidget(heading)
    heading.setPalette(_palette_with_window_color(background))
    heading.resize(240, 32)
    heading.show()
    QApplication.processEvents()
    geometry = heading.geometry()
    text_right = heading.fontMetrics().horizontalAdvance(heading.text())
    line_y = heading.contentsRect().bottom() + heading._ACCENT_HEIGHT

    def accent_pixels() -> tuple[QColor, QColor]:
        target = QImage(heading.size(), QImage.Format.Format_RGB32)
        heading.render(target)
        return target.pixelColor(1, line_y), target.pixelColor(text_right + 8, line_y)

    ordinary = accent_pixels()
    heading.show_feedback()
    animation = heading._accent_animation
    animation.pause()
    accent, untouched = accent_pixels()
    assert accent != ordinary[0]
    assert untouched == ordinary[1]
    assert 0 < animation.duration() <= 150
    assert heading.text() == "Results"
    assert heading.geometry() == geometry

    animation.setCurrentTime(animation.duration())
    assert accent_pixels() == ordinary
    heading.show_feedback()
    heading.hide()
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert heading._accent_opacity == 0

    heading.show()
    monkeypatch.setattr(components, "widget_animation_duration", lambda _label, _limit: 0)
    heading.show_feedback()
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert accent_pixels() == ordinary


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"], ids=["light", "dark"])
def test_move_feedback_outlines_only_the_destination_row(qtbot, monkeypatch, background) -> None:
    monkeypatch.setattr(components, "widget_animation_duration", lambda _list, limit: limit)
    outline = MoveFeedbackList()
    qtbot.addWidget(outline)
    outline.setPalette(_palette_with_window_color(background))
    outline.addItems(["First presentation", "Moved presentation", "Next presentation"])
    outline.resize(360, 140)
    outline.show()
    outline.setCurrentRow(1)
    QApplication.processEvents()
    rows = [outline.visualItemRect(outline.item(index)) for index in range(outline.count())]
    viewport = outline.viewport()

    def row_pixels() -> list[QColor]:
        image = QImage(viewport.size(), QImage.Format.Format_RGB32)
        viewport.render(image)
        return [
            image.pixelColor(row.center().x(), row.top() + outline._ACCENT_INSET)
            for row in rows
        ]

    normal = row_pixels()
    outline.confirm_move()
    animation = outline._accent_animation
    animation.pause()
    assert 0 < animation.duration() <= 150
    first, destination, last = row_pixels()
    assert (first, last) == (normal[0], normal[2])
    assert destination != normal[1]
    assert [outline.visualItemRect(outline.item(index)) for index in range(outline.count())] == rows
    assert outline.currentRow() == 1

    animation.setCurrentTime(animation.duration())
    assert row_pixels() == normal
    outline.confirm_move()
    outline.setCurrentRow(2)
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert outline._accent_opacity == 0.0

    outline.confirm_move()
    outline.hide()
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert outline._accent_opacity == 0.0


def test_move_feedback_leaves_the_selected_row_visible_with_reduced_motion(
    qtbot, monkeypatch,
) -> None:
    monkeypatch.setattr(components, "widget_animation_duration", lambda _list, _limit: 0)
    outline = MoveFeedbackList()
    qtbot.addWidget(outline)
    outline.addItems(["First question", "Moved question"])
    outline.show()
    outline.setCurrentRow(1)
    outline.confirm_move()
    assert outline.currentItem().text() == "Moved question"
    assert outline.currentItem().isSelected()
    assert outline._accent_animation.state() == QAbstractAnimation.State.Stopped
    assert outline._accent_opacity == 0.0


def test_error_text_helper_marks_and_styles_label(qtbot) -> None:
    label = QLabel("Invalid")
    qtbot.addWidget(label)

    mark_error_text(label)

    assert label.property("errorText") == "true"
    assert resolve_studio_theme(label.palette()).error_text in label.styleSheet()


def test_public_section_card_reexport_constructs(qtbot) -> None:
    card = SectionCard(title="Reusable", subtitle="Shared card")
    qtbot.addWidget(card)

    assert card.property("sectionCard") == "true"
    assert card.title_label.text() == "Reusable"


def test_setup_progress_stepper_marks_step_states(qtbot) -> None:
    stepper = SetupProgressStepper(["Project Details", "Conditions", "Review"])
    qtbot.addWidget(stepper)

    stepper.set_active_index(1)

    assert stepper.objectName() == "setup_wizard_progress_steps"
    assert stepper.step_items[0].objectName() == "setup_wizard_step_1_project_details"
    assert stepper.step_items[0].property("setupProgressState") == "complete"
    assert stepper.step_items[1].property("setupProgressState") == "current"
    assert stepper.step_items[2].property("setupProgressState") == "upcoming"
    assert stepper.step_circles[0].text() == "\u2713"
    assert stepper.step_circles[1].text() == "2"

    stepper.set_active_index(2, completed_steps={0})
    assert stepper.step_items[0].property("setupProgressState") == "complete"
    assert stepper.step_items[1].property("setupProgressState") == "upcoming"
    assert stepper.step_circles[1].text() == "2"
    assert stepper.step_items[2].property("setupProgressState") == "current"


def test_setup_progress_stepper_emits_clicks_only_when_navigation_enabled(qtbot) -> None:
    stepper = SetupProgressStepper(["Project", "Conditions", "Review"])
    qtbot.addWidget(stepper)
    requested: list[int] = []
    stepper.step_requested.connect(requested.append)

    qtbot.mouseClick(stepper.step_circles[2], Qt.MouseButton.LeftButton)
    assert requested == []

    stepper.set_navigation_enabled(True)
    qtbot.mouseClick(stepper.step_circles[2], Qt.MouseButton.LeftButton)
    assert requested == [2]


def test_setup_summary_components_construct(qtbot) -> None:
    metric_strip = SetupMetricStrip()
    metric_strip.set_rows([("Base Rate", "6.0 Hz")])
    source_card = SetupSourceCard("Base Images", "Choose Base Images...")
    source_card.set_source_state(
        ready=True,
        folder="stimuli/original-images/condition-1-base",
        image_count="16 images",
        resolution="512 x 512",
        variants="original",
    )
    for widget in (metric_strip, source_card):
        qtbot.addWidget(widget)

    assert metric_strip.property("setupMetricStrip") == "true"
    assert source_card.property("setupSourceCard") == "true"
    assert source_card.status_badge.text() == "Ready"


def test_theme_stylesheet_builders_expose_expected_selectors(qapp) -> None:
    assert "QStackedWidget#main_stack" in studio_theme_stylesheet()
    assert "QWidget#home_page" in home_page_stylesheet(qapp.palette())
    assert 'QWidget[launchSurfaceRoot="true"]' in home_page_stylesheet(qapp.palette())
    assert "QFrame#fixation_feasibility_card" in fixation_settings_stylesheet()
    assert 'QFrame[sectionCard="true"]' in section_card_stylesheet()
    assert 'QFrame[launchSurfaceFrame="true"]' in welcome_window_stylesheet(qapp.palette())
    assert "setupProgressStepper" in studio_theme_stylesheet()
    assert "QDialog#image_size_preview_dialog" in image_size_preview_dialog_stylesheet()
    assert resolve_studio_theme().error_text in error_text_stylesheet()


def test_theme_resolver_maps_light_and_dark_palettes(qapp) -> None:
    assert resolve_studio_theme(_palette_with_window_color("#f4f7fb")).scheme is (
        StudioColorScheme.LIGHT
    )
    assert resolve_studio_theme(_palette_with_window_color("#202124")).scheme is (
        StudioColorScheme.DARK
    )


def test_studio_themes_keep_accessible_text_contrast(qapp) -> None:
    for theme in (LIGHT_STUDIO_THEME, DARK_STUDIO_THEME):
        assert contrast_ratio(theme.text_primary, theme.page_background) >= 4.5
        assert contrast_ratio(theme.text_primary, theme.surface_elevated) >= 4.5
        assert contrast_ratio(theme.text_secondary, theme.surface_elevated) >= 4.5
        assert contrast_ratio(theme.selected_text, theme.primary) >= 4.5
        for text, fill in (
            (theme.success_text, theme.success_bg),
            (theme.warning_text, theme.warning_bg),
            (theme.info_text, theme.info_bg),
            (theme.pending_text, theme.pending_bg),
            (theme.error_text, theme.error_bg),
        ):
            for surface in (fill, theme.page_background, theme.surface_elevated, theme.surface_alt):
                assert contrast_ratio(text, surface) >= 4.5
        for surface in (
            theme.page_background, theme.surface, theme.surface_elevated, theme.surface_alt,
        ):
            assert contrast_ratio(theme.disabled_text, surface) >= 4.5
        assert contrast_ratio(theme.primary_disabled_text, theme.primary_disabled_bg) >= 4.5
        assert theme.error_text in error_text_stylesheet(theme)


@pytest.mark.parametrize("theme", [LIGHT_STUDIO_THEME, DARK_STUDIO_THEME], ids=["light", "dark"])
def test_studio_control_boundaries_and_focus_keep_contrast(theme) -> None:
    fields = form_controls_stylesheet(theme)
    studio = studio_theme_stylesheet(theme)
    welcome = welcome_window_stylesheet(theme)
    actions = components.action_palette_stylesheet(theme)
    modifiers = components.condition_modifier_stylesheet(theme)
    ab_stream = components.attentional_blink_stream_stylesheet(theme)
    designer = components.experiment_designer_stylesheet(theme)
    boundary = f"border: 1px solid {theme.control_border};"
    hover = f"border-color: {theme.text_hint};"
    focus = f"border: 2px solid {theme.focus_ring};"
    filled_focus = f"border-color: {theme.selected_text};"
    focus_color = f"border-color: {theme.focus_ring};"
    disabled_color = f"color: {theme.disabled_text};"
    for stylesheet, selector, declaration in (
        (fields, "QPlainTextEdit", boundary),
        (fields, "QComboBox QAbstractItemView", boundary),
        (fields, "QPlainTextEdit:hover", hover),
        (fields, "QPlainTextEdit:focus", focus_color),
        (fields, "QPlainTextEdit:disabled", disabled_color),
        (actions, "QTreeWidget#action_palette_results", boundary),
        (actions, "QTreeWidget#action_palette_results:focus", focus_color),
        (modifiers, 'QDialog[conditionModifiersDialog="true"] QListWidget', boundary),
        (modifiers, 'QDialog[conditionModifiersDialog="true"] QListWidget:focus', focus_color),
        (ab_stream, "QWidget#ab_stream_designer QTableWidget",
         f"selection-background-color: {theme.primary};"),
        (ab_stream, "QWidget#ab_stream_designer QTableWidget",
         f"selection-color: {theme.selected_text};"),
        (designer, 'QWidget#experiment_designer_widget QPushButton[primaryActionRole="true"]:hover',
         f"background: {theme.primary_hover}; color: {theme.selected_text};"),
        (studio, "QPushButton", boundary),
        (studio, "QPushButton:hover, QPushButton:pressed", hover),
        (studio, "QPushButton:disabled", disabled_color),
        (studio, "QPushButton:focus", focus),
        (studio, 'QPushButton[primaryActionRole="true"]:disabled',
         f"color: {theme.primary_disabled_text};"),
        (studio, 'QPushButton[primaryActionRole="true"]:focus', filled_focus),
        (studio, "QListWidget#run_readiness_checklist", boundary),
        (studio, "QListWidget#run_readiness_checklist:focus", focus_color),
        (studio, "QTableWidget#fixation_cross_data_table", boundary),
        (studio, "QTableWidget#fixation_cross_data_table:focus", focus_color),
        (studio, "QPlainTextEdit#session_summary_text:focus", focus_color),
        (welcome, "QPushButton", boundary),
        (welcome, "QPushButton:focus", focus),
        (welcome, 'QPushButton[welcomeRole="primary"]:focus', filled_focus),
    ):
        rule = stylesheet.split(f"{selector} {{", 1)[1].split("}", 1)[0]
        assert declaration in rule, selector

    for surface in (
        theme.page_background, theme.surface, theme.surface_elevated, theme.surface_alt,
    ):
        assert contrast_ratio(theme.control_border, surface) >= 3
        assert contrast_ratio(theme.text_hint, surface) >= 3
        assert contrast_ratio(theme.focus_ring, surface) >= 3
    for fill in (theme.primary, theme.primary_hover, theme.primary_pressed):
        assert contrast_ratio(theme.selected_text, fill) >= 4.5
    assert contrast_ratio(theme.primary, theme.surface_elevated) >= 3
    assert contrast_ratio(theme.primary, theme.surface_alt) >= 3
    assert contrast_ratio(theme.primary, theme.border_soft) >= 3


def test_dark_theme_stylesheets_use_dark_tokens(qapp) -> None:
    dark_palette = _palette_with_window_color("#202124")
    dark_theme = resolve_studio_theme(dark_palette)

    assert "background-color: #ffffff;" not in home_page_stylesheet(dark_palette)
    assert f"background-color: {dark_theme.page_background};" in home_page_stylesheet(
        dark_palette
    )
    assert f"background-color: {dark_theme.surface};" in welcome_window_stylesheet(
        dark_palette
    )
    card_css = section_card_stylesheet(dark_palette).split('QFrame[sectionCard="true"] {', 1)[1]
    assert f"background-color: {dark_theme.surface};" in card_css.split("}", 1)[0]
    assert f"color: {dark_theme.text_primary};" in setup_wizard_stylesheet(dark_palette)


def test_error_label_follows_palette_changes(qtbot) -> None:
    label = QLabel("Choose a source folder before continuing.")
    qtbot.addWidget(label)
    label.setPalette(_palette_with_window_color("#f4f7fb"))
    mark_error_text(label)
    assert LIGHT_STUDIO_THEME.error_text in label.styleSheet()

    label.setPalette(_palette_with_window_color("#202124"))
    QApplication.processEvents()
    assert DARK_STUDIO_THEME.error_text in label.styleSheet()


def test_fixation_preview_heading_uses_its_local_theme(qtbot) -> None:
    host = QWidget()
    qtbot.addWidget(host)
    host.setStyleSheet(section_card_stylesheet(DARK_STUDIO_THEME))
    outer = QVBoxLayout(host)
    editor = QWidget(host)
    editor.setPalette(_palette_with_window_color("#f4f7fb"))
    outer.addWidget(editor)
    layout = QVBoxLayout(editor)
    panel = QFrame(editor)
    panel.setProperty("fixationPreviewPanel", "true")
    layout.addWidget(panel)
    title = QLabel("Preview", panel)
    title.setProperty("sectionCardRole", "title")
    QVBoxLayout(panel).addWidget(title)
    apply_fixation_settings_theme(editor)
    host.resize(320, 140)
    host.show()
    QApplication.processEvents()
    rendered = title.grab().toImage()
    assert any(
        rendered.pixelColor(x, y).name() == LIGHT_STUDIO_THEME.text_primary
        for x in range(rendered.width()) for y in range(rendered.height())
    )


def test_form_styles_preserve_native_dropdown_arrows(qapp) -> None:
    stylesheet = form_controls_stylesheet()
    assert "QComboBox:focus" in stylesheet
    assert "QAbstractSpinBox:disabled" in stylesheet
    assert "QAbstractSpinBox QLineEdit" in stylesheet
    for subcontrol in ("::down-arrow", "::up-arrow", "QComboBox::drop-down"):
        assert subcontrol not in stylesheet


@pytest.mark.parametrize("theme", [LIGHT_STUDIO_THEME, DARK_STUDIO_THEME], ids=["light", "dark"])
def test_shared_fields_keep_keyboard_editing_and_selection(qtbot, theme) -> None:
    dialog = QDialog()
    qtbot.addWidget(dialog)
    dialog.setPalette(_palette_with_window_color(theme.page_background))
    layout = QFormLayout(dialog)
    name = QLineEdit("Condition", dialog)
    combo = QComboBox(dialog)
    combo.addItems(["Continuous images", "Contrast modulation"])
    repeats = QSpinBox(dialog)
    repeats.setValue(3)
    frequency = QDoubleSpinBox(dialog)
    frequency.setSuffix(" Hz")
    layout.addRow("Name", name)
    layout.addRow("Presentation", combo)
    layout.addRow("Repeats", repeats)
    layout.addRow("Frequency", frequency)
    apply_dialog_theme(dialog)
    dialog.resize(420, 200)
    dialog.show()
    for widget in (name, combo.view()):
        widget.ensurePolished()
        palette = widget.palette()
        assert palette.color(QPalette.ColorRole.Highlight).name() == theme.primary
        assert palette.color(QPalette.ColorRole.HighlightedText).name() == theme.selected_text
    name.setFocus()
    name.selectAll()
    qtbot.keyClicks(name, "Renamed condition")
    combo.setFocus()
    qtbot.keyClick(combo, Qt.Key.Key_Down)
    repeats.setFocus()
    qtbot.keyClick(repeats, Qt.Key.Key_Up)
    QApplication.processEvents()

    assert name.text() == "Renamed condition"
    assert combo.currentText() == "Contrast modulation"
    assert repeats.value() == 4
    for field, text in ((repeats, "61"), (frequency, "10")):
        field.setFocus()
        field.selectAll()
        qtbot.keyClicks(field, text)
        qtbot.keyClick(field, Qt.Key.Key_Tab)
        assert field.value() == int(text)
        # Qt's NoButtons mode can collapse the styled editor to a single pixel.
        # Both former button positions must be part of the text editor.
        editor = field.lineEdit()
        for offset in (10, 35):
            point = field.rect().center()
            point.setX(field.width() - offset)
            assert field.childAt(point) is editor
        assert editor.text().startswith(text) and editor.text().endswith(field.suffix())
    assert_visible_children_within_parent(dialog)


@pytest.mark.parametrize("dark", [False, True])
def test_nine_setup_steps_expose_complete_labels_at_compact_width(qtbot, dark: bool) -> None:
    titles = [
        "Project", "Demographics", "Conditions", "Timing", "Display & Session", "Image Size",
        "Fixation", "Response", "Review",
    ]
    stepper = SetupProgressStepper(titles)
    qtbot.addWidget(stepper)
    stepper.setPalette(QPalette(QColor("#202124" if dark else "#f4f7fb")))
    stepper.setStyleSheet(studio_theme_stylesheet(stepper.palette()))
    stepper.set_active_index(4)
    stepper.resize(1040, stepper.minimumHeight())
    stepper.show()
    QApplication.processEvents()

    assert_visible_children_within_parent(stepper)
    for title, label in zip(titles, stepper.step_labels, strict=True):
        assert label.text() == title or label.toolTip() == title
        assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())


def test_stepper_animates_the_connector_and_can_reverse_without_moving_controls(
    qtbot, monkeypatch,
) -> None:
    monkeypatch.setattr(components, "_system_motion_enabled", lambda: True)
    stepper = SetupProgressStepper(["Project", "Conditions", "Review"])
    qtbot.addWidget(stepper)
    stepper.resize(1040, stepper.minimumHeight())
    stepper.setStyleSheet("* { widget-animation-duration: 150; }")
    stepper.show()
    QApplication.processEvents()

    circles = [circle.mapTo(stepper, circle.rect().center()) for circle in stepper.step_circles]
    left, right = circles[:2]
    quarter, three_quarters = (round(left.x() + (right.x() - left.x()) * t) for t in (0.25, 0.75))
    theme = resolve_studio_theme(stepper.palette())

    def connector_colors() -> tuple[QColor, ...]:
        image = QImage(stepper.size(), QImage.Format.Format_RGB32)
        stepper.render(image)
        return tuple(image.pixelColor(x, left.y() + 1) for x in (quarter, three_quarters))

    assert connector_colors() == (QColor(theme.border_soft),) * 2
    stepper.set_active_index(1)
    assert stepper.step_circles[1].property("setupProgressState") == "current"
    animation = stepper._connector_animation
    animation.pause()
    animation.setCurrentTime(animation.duration() // 8)
    assert connector_colors() == (QColor(theme.primary), QColor(theme.border_soft))

    stepper.set_active_index(0)
    assert connector_colors() == (QColor(theme.primary), QColor(theme.border_soft))
    animation.setCurrentTime(animation.duration())
    assert connector_colors() == (QColor(theme.border_soft),) * 2
    assert [
        circle.mapTo(stepper, circle.rect().center()) for circle in stepper.step_circles
    ] == circles

    monkeypatch.setattr(components, "_system_motion_enabled", lambda: False)
    stepper.set_active_index(1)
    assert animation.state() == QAbstractAnimation.State.Stopped
    assert connector_colors() == (QColor(theme.primary),) * 2


def test_source_details_exposes_and_copies_full_long_path(qtbot) -> None:
    source = SetupSourceCard("Base images", "Choose images", show_details=True)
    qtbot.addWidget(source)
    assert not source.source_details_button.isEnabled()
    path = "C:/Research/" + "Long source folder for stimulus inspection/" * 8
    source.set_source_details(path)
    source.show()
    qtbot.mouseClick(source.source_details_button, Qt.MouseButton.LeftButton)
    dialog = source.findChild(QDialog, "setup_source_card_source_details_dialog")
    assert dialog is not None
    QApplication.processEvents()
    assert not dialog.isModal()
    assert_visible_children_within_parent(dialog)
    path_text = dialog.findChild(QTextEdit, "source_details_path")
    assert path_text is not None
    assert path_text.toPlainText() == path
    copy_button = dialog.findChild(QPushButton, "source_details_copy_path")
    assert copy_button is not None
    qtbot.mouseClick(copy_button, Qt.MouseButton.LeftButton)
    assert QApplication.clipboard().text() == path
    replacement_path = "C:/Research/Another condition/oddball images"
    source.set_source_details(replacement_path)
    assert path_text.toPlainText() == replacement_path
    qtbot.mouseClick(copy_button, Qt.MouseButton.LeftButton)
    assert QApplication.clipboard().text() == replacement_path
    qtbot.mouseClick(source.source_details_button, Qt.MouseButton.LeftButton)
    assert source.findChild(QDialog, "setup_source_card_source_details_dialog") is dialog
    source.set_source_details("")
    assert not source.source_details_button.isEnabled()
    assert not dialog.isVisible()
