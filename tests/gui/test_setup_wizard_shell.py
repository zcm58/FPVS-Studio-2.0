"""Focused GUI workflow tests split from the former layout dashboard suite."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import (
    QEvent,
    QPoint,
    Qt,
)
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFormLayout,
    QFrame,
    QHeaderView,
    QLabel,
    QListWidget,
    QPushButton,
    QSizePolicy,
    QWidget,
)
from tests.gui.helpers import (
    _assert_balanced_setup_stepper,
    _assert_setup_wizard_vertical_scrolling_disabled,
    _assert_visible_children_within_parent,
    _open_created_project,
    _prepare_compile_ready_project,
    _write_image_directory,
    record_setup_validation_dialogs,
)

from fpvs_studio.core.demographics import (
    DEMOGRAPHICS_OPTION_COUNT_LIMIT,
    default_demographics_questions,
)
from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.serialization import load_project_file
from fpvs_studio.gui.components import (
    home_page_stylesheet,
    setup_wizard_stylesheet,
    studio_theme_stylesheet,
)
from fpvs_studio.gui.condition_pages import ConditionsPage
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.design_system import resolve_studio_theme
from fpvs_studio.gui.display_preferences import (
    ProjectDisplayDefaults,
    StudioDisplayPreferences,
    preferred_experiment_display,
    studio_screen_key,
)
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.packaged_smoke import _verification_palette
from fpvs_studio.gui.setup_wizard_page import SetupWizardPage


def test_existing_main_window_follows_application_palette_and_keeps_native_chrome(
    qtbot, qapp, controller: StudioController, tmp_path: Path,
) -> None:
    original_palette = qapp.palette()
    style_hints = qapp.styleHints()
    original_color_scheme = style_hints.colorScheme()
    native_dark_mode = None
    if sys.platform == "win32" and sys.getwindowsversion().build >= 22000:
        native_dark_mode = ctypes.WinDLL("dwmapi").DwmGetWindowAttribute
        native_dark_mode.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint,
        ]
        native_dark_mode.restype = ctypes.c_long

    def assert_native_frame(window: QWidget, dark: bool) -> None:
        native_buttons = (
            Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        assert window.windowFlags() & native_buttons == native_buttons
        assert not window.windowFlags() & Qt.WindowType.FramelessWindowHint
        if native_dark_mode is not None:
            enabled = ctypes.c_int32()
            result = native_dark_mode(
                int(window.winId()), 20, ctypes.byref(enabled), ctypes.sizeof(enabled),
            )
            assert result == 0
            assert bool(enabled.value) is dark

    try:
        style_hints.setColorScheme(Qt.ColorScheme.Dark)
        qapp.setPalette(_verification_palette(dark=True))
        _, window = _open_created_project(controller, qtbot, tmp_path, "Theme Switching")
        window.show_setup_wizard(allow_step_jumps=True)
        wizard = window.setup_wizard_page
        window.resize(1120, 820)
        window.show()
        for phase, dark in (("initial dark", True), ("light", False), ("return dark", True)):
            style_hints.setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
            qapp.setPalette(_verification_palette(dark=dark))
            QApplication.processEvents()
            theme = resolve_studio_theme(qapp.palette())
            assert wizard.isVisible()

            def assert_application_theme(current_phase: str = phase) -> None:
                main_matches = window.styleSheet() == studio_theme_stylesheet(qapp.palette())
                setup_matches = wizard.styleSheet() == setup_wizard_stylesheet(qapp.palette())
                heading_matches = wizard.shell.title_label.palette().color(
                    QPalette.ColorRole.WindowText,
                ).name() == resolve_studio_theme(qapp.palette()).text_primary
                assert main_matches, f"{current_phase}: main window stylesheet"
                assert setup_matches, f"{current_phase}: Setup stylesheet"
                assert heading_matches, f"{current_phase}: Setup heading text"

            qtbot.waitUntil(assert_application_theme, timeout=2000)
            window.show_home()
            QApplication.processEvents()
            assert window.home_page.isVisible()
            qtbot.waitUntil(
                lambda: window.home_page.styleSheet() == home_page_stylesheet(qapp.palette()),
                timeout=2000,
            )
            assert window.main_stack.palette().color(QPalette.ColorRole.Window).name() == (
                theme.page_background
            )
            assert window.menuBar().isVisible()
            assert window.menuBar().palette().color(QPalette.ColorRole.Window) == (
                qapp.palette().color(QPalette.ColorRole.Window)
            )
            assert window.menuBar().palette().color(QPalette.ColorRole.WindowText).name() == (
                theme.text_primary
            )
            window.show_setup_wizard(allow_step_jumps=True)
            QApplication.processEvents()
            assert window.setup_wizard_page is wizard
            assert_native_frame(window, dark)
            window.showMaximized()
            qtbot.waitUntil(window.isMaximized)
            QApplication.processEvents()
            assert_native_frame(window, dark)
            window.showNormal()
            qtbot.waitUntil(lambda: not window.isMaximized())
            QApplication.processEvents()
            assert_native_frame(window, dark)
    finally:
        if original_color_scheme == Qt.ColorScheme.Unknown:
            style_hints.unsetColorScheme()
        else:
            style_hints.setColorScheme(original_color_scheme)
        qapp.setPalette(original_palette)


def test_setup_cards_follow_application_theme_after_creation(
    qtbot, qapp, controller: StudioController, tmp_path: Path,
) -> None:
    original_palette = qapp.palette()
    try:
        qapp.setPalette(_verification_palette(dark=True))
        _, window = _open_created_project(controller, qtbot, tmp_path, "Card theme")
        _prepare_compile_ready_project(window, tmp_path / "sources")
        window.show_setup_wizard(allow_step_jumps=True)
        window.show()
        wizard = window.setup_wizard_page
        for dark in (False, True):
            qapp.setPalette(_verification_palette(dark=dark))
            QApplication.processEvents()
            theme = resolve_studio_theme(qapp.palette())
            expected = theme.surface_elevated
            for step, panel in (
                ("fixation", wizard.fixation_settings_editor.fixation_behavior_panel),
            ):
                wizard.open_wizard(step_key=step, allow_step_jumps=True)
                QApplication.processEvents()
                assert wizard._current_step_key() == step
                assert panel.isVisible()
                image = panel.grab().toImage()
                scale = image.devicePixelRatio()
                assert image.pixelColor(
                    round(5 * scale), round((panel.height() // 2) * scale),
                ).name() == expected
            wizard.open_wizard(step_key="review", allow_step_jumps=True)
            QApplication.processEvents()
            wizard.review_pane.tabs.setCurrentIndex(1)
            QApplication.processEvents()
            panel = wizard._review_summary_widgets[0].section
            assert wizard._current_step_key() == "review"
            assert panel.isVisible()
            # Review uses the same working surface as the editing panels.
            point = panel.mapTo(wizard, QPoint(5, 4))
            image = wizard.grab().toImage()
            scale = image.devicePixelRatio()
            assert image.pixelColor(
                round(point.x() * scale), round(point.y() * scale),
            ).name() == theme.surface
    finally:
        qapp.setPalette(original_palette)
        QApplication.processEvents()


def test_edit_setup_does_not_reapply_unchanged_theme(
    qtbot, controller: StudioController, tmp_path: Path, monkeypatch,
) -> None:
    """Opening/reopening Setup must not repeatedly restyle its entire widget tree."""
    _, window = _open_created_project(controller, qtbot, tmp_path, "Setup Styling")
    applied_styles = []
    original = SetupWizardPage.setStyleSheet

    def record_style(page, stylesheet):
        applied_styles.append(stylesheet)
        original(page, stylesheet)

    monkeypatch.setattr(SetupWizardPage, "setStyleSheet", record_style)
    window.show_setup_wizard(allow_step_jumps=True)
    QApplication.processEvents()
    guide = window.setup_wizard_page
    assert guide.parentWidget() is window.main_stack
    assert applied_styles == [guide.styleSheet()]

    QApplication.sendEvent(guide, QEvent(QEvent.Type.PaletteChange))
    window.show_home()
    window.show_setup_wizard(allow_step_jumps=True)
    QApplication.processEvents()
    assert window.setup_wizard_page is guide
    assert applied_styles == [guide.styleSheet()]

    palette = QPalette(guide.palette())
    dark = palette.color(QPalette.ColorRole.Window).lightness() < 128
    palette.setColor(QPalette.ColorRole.Window, QColor("#ffffff" if dark else "#202124"))
    guide.setPalette(palette)
    QApplication.processEvents()
    assert len(applied_styles) == 2
    assert applied_styles[0] != applied_styles[1]
    assert applied_styles[-1] == guide.styleSheet()


def test_main_window_uses_home_and_setup_wizard_stack(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Home Stack Project")

    assert window.main_stack.count() == 1
    assert window.main_stack.indexOf(window.home_page) == 0
    assert window.main_stack.currentWidget() is window.home_page
    assert window._setup_wizard_page is None
    assert window._image_resizer_page is None
    assert window._bundle_export_processing_page is None
    assert window._bundle_import_processing_page is None

    setup_wizard_page = window.setup_wizard_page
    image_resizer_page = window.image_resizer_page
    bundle_export_processing_page = window.bundle_export_processing_page
    bundle_import_processing_page = window.bundle_import_processing_page

    assert window.main_stack.count() == 5
    assert window.main_stack.indexOf(window.home_page) == 0
    assert window.main_stack.indexOf(setup_wizard_page) == 1
    assert window.main_stack.indexOf(image_resizer_page) == 2
    assert window.main_stack.indexOf(bundle_export_processing_page) == 3
    assert window.main_stack.indexOf(bundle_import_processing_page) == 4
    assert window.main_stack.indexOf(window.conditions_page) == -1
    assert window.main_stack.indexOf(window.assets_page) == -1
    assert window.main_stack.indexOf(window.run_page) == -1
    assert window.main_stack.currentWidget() is window.home_page
    assert window.conditions_page.add_condition_button is not None
    assert window.session_structure_page.block_count_spin is not None
    assert window.fixation_cross_settings_page.fixation_enabled_checkbox is not None


def test_setup_wizard_exists_and_uses_single_column_shell_with_steps(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Setup Wizard Shell")

    wizard = window.setup_wizard_page
    window.show_setup_wizard()
    QApplication.processEvents()
    assert window.main_stack.indexOf(wizard) == 1
    _assert_setup_wizard_vertical_scrolling_disabled(wizard)
    assert wizard.shell.layout_mode == "single_column"
    assert wizard.shell.page_container.width_preset == "full"
    assert wizard.shell.title_label.text() == "Project"
    assert wizard.findChild(QListWidget, "setup_wizard_step_list") is None
    assert wizard.findChild(QLabel, "setup_wizard_progress_header") is None
    assert wizard.progress_steps.objectName() == "setup_wizard_progress_steps"
    assert wizard.findChild(QLabel, "setup_wizard_ready_badge") is None
    assert wizard.findChild(QLabel, "setup_wizard_step_title") is None
    assert wizard.findChild(QLabel, "setup_wizard_step_status_label") is None
    assert len(wizard.progress_steps.step_items) == 11
    assert wizard.step_stack.count() == 11
    assert wizard.project_step_surface.property("setupStepSurface") == "true"
    assert wizard.conditions_step_surface.property("setupStepSurface") == "true"
    assert not hasattr(wizard, "design_step_surface")
    assert not hasattr(wizard, "design_setup_step")
    assert wizard.experiment_step_surface.property("setupStepSurface") == "true"
    assert wizard.display_step_surface.property("setupStepSurface") == "true"
    assert wizard.session_step_surface.property("setupStepSurface") == "true"
    assert wizard.tutorial_step_surface.property("setupStepSurface") == "true"
    assert wizard.fixation_step_surface.property("setupStepSurface") == "true"
    assert wizard.fixation_step_surface.property("setupStepSurface") == "true"
    assert wizard.review_step_surface.property("setupStepSurface") == "true"
    assert wizard.content_stack.currentWidget() is wizard.guided_panel
    assert wizard.advanced_stack.indexOf(wizard.conditions_page) >= 0
    assert wizard.conditions_page.isVisible() is False
    assert wizard.findChild(QPushButton, "setup_wizard_advanced_button") is None
    QApplication.processEvents()
    qtbot.waitUntil(lambda: all(label.text().strip() for label in wizard.progress_step_labels))
    _assert_balanced_setup_stepper(wizard)
    step_text = "\n".join(label.text() for label in wizard.progress_step_labels)
    step_metadata_text = "\n".join(item.toolTip() for item in wizard.progress_steps.step_items)
    assert "[OK]" not in step_text
    assert "[TODO]" not in step_text
    assert "Step 1 of 6" not in "\n".join(label.text() for label in wizard.findChildren(QLabel))
    assert "Project" in step_metadata_text
    assert "Demographics" in step_metadata_text
    assert "Conditions" in step_metadata_text
    assert "Design" not in step_metadata_text
    assert "Timing" in step_metadata_text
    assert "Display" in step_metadata_text
    assert "Image Size" in step_metadata_text
    assert "Session" in step_metadata_text
    assert "Display Settings" not in step_metadata_text
    assert "Session Design" not in step_metadata_text
    assert "Fixation" in step_metadata_text
    assert "Response" not in step_metadata_text
    assert "Review" in step_metadata_text
    assert wizard.findChild(QWidget, "setup_wizard_step_1_project") is not None
    assert wizard.findChild(QWidget, "setup_wizard_step_2_demographics") is not None
    assert wizard.findChild(QWidget, "setup_wizard_step_3_conditions") is not None
    for step, suffix in enumerate(
        ("event_markers", "display", "image_size", "timing", "session", "fixation", "tutorial",
         "review"),
        start=4,
    ):
        assert wizard.findChild(QWidget, f"setup_wizard_step_{step}_{suffix}") is not None
    assert wizard.progress_steps.step_circles[0].property("setupProgressState") == "current"
    messages = record_setup_validation_dialogs(monkeypatch)
    assert wizard.findChild(QPushButton, "setup_wizard_fix_button") is None
    assert not any(
        label.isVisible() and label.text().startswith("To continue:")
        for label in wizard.findChildren(QLabel)
    )
    initial_progress_labels = [label.text() for label in wizard.progress_step_labels]
    for item in wizard.progress_steps.step_items:
        item_right = item.mapTo(
            wizard.progress_steps,
            QPoint(item.width(), 0),
        ).x()
        assert item_right <= wizard.progress_steps.width()
    wizard.project_overview_editor.project_description_edit.setPlainText("First paint smoke.")
    wizard.flush_pending_edits()
    next_button = wizard.findChild(QPushButton, "setup_wizard_next_button")
    back_button = wizard.findChild(QPushButton, "setup_wizard_back_button")
    assert next_button is not None
    assert back_button is not None
    qtbot.waitUntil(lambda: next_button.isEnabled())
    assert messages == []
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert wizard.step_stack.currentWidget() is wizard.demographics_step_surface
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert wizard.step_stack.currentWidget() is wizard.conditions_step_surface
    assert next_button.isEnabled()
    assert messages == []
    qtbot.mouseClick(next_button, Qt.MouseButton.LeftButton)
    assert wizard.step_stack.currentWidget() is wizard.conditions_step_surface
    assert messages == [("Complete this setup step", "Add at least one condition")]
    qtbot.mouseClick(back_button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert wizard.step_stack.currentWidget() is wizard.demographics_step_surface
    assert len(messages) == 1
    assert [label.text() for label in wizard.progress_step_labels] == initial_progress_labels
    _assert_balanced_setup_stepper(wizard)
    label_text = "\n".join(label.text() for label in wizard.findChildren(QLabel))
    assert "Current Step" not in label_text
    assert "Only the controls needed for this setup step are shown." not in label_text
    for step_key, title in (
        ("project", "Project"),
        ("demographics", "Demographics"),
        ("conditions", "Conditions"),
        ("event_markers", "Event Markers"),
        ("display", "Display"),
        ("image_size", "Image Size"),
        ("experiment", "Timing"),
        ("session", "Session"),
        ("fixation", "Fixation"),
        ("tutorial", "Tutorial"),
        ("review", "Review"),
    ):
        wizard.open_wizard(step_key=step_key)
        QApplication.processEvents()
        if step_key in {"display", "tutorial"}:
            scroll = wizard.shell.page_container.scroll_area
            assert scroll.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
            assert scroll.verticalScrollBar().maximum() == 0
        else:
            _assert_setup_wizard_vertical_scrolling_disabled(wizard)
        heading = wizard.shell.title_label
        assert heading.isVisible() and heading.text() == title
        assert heading.contentsRect().width() >= heading.fontMetrics().horizontalAdvance(title)
        _assert_visible_children_within_parent(wizard.step_stack.currentWidget())
        surface = wizard.step_stack.currentWidget()
        assert surface.content.mapTo(surface, QPoint(0, 0)).y() == 8
        for label in surface.findChildren(QLabel):
            if not label.isVisible() or not label.text():
                continue
            if label.wordWrap():
                required = label.heightForWidth(label.width())
                if required >= 0:
                    assert label.height() >= required, label.objectName()
            elif not label.text().lstrip().startswith("<"):
                assert label.contentsRect().width() >= label.fontMetrics().horizontalAdvance(
                    label.text()
                ), label.objectName()
    wizard.open_wizard(step_key="project")
    QApplication.processEvents()
    assert "Complete each setup step once" not in label_text
    assert "Setup Wizard uses the same project document" not in label_text
    assert "Beta: test-mode runtime path only" not in label_text
    assert "Confirm the project name and template." not in label_text
    assert wizard.shell.footer_strip.isVisible() is False
    assert wizard.property("launchSurfaceRoot") == "true"
    assert not isinstance(wizard.step_workspace, QFrame)
    assert wizard.step_workspace.property("launchSurfaceFrame") is None
    assert wizard.step_count_label.text() == "Step 1 of 11"
    assert "QFrame#non_home_shell_content_frame" in wizard.styleSheet()
    assert "QWidget#page_container_scroll_content" in wizard.styleSheet()
    assert wizard.progress_steps.parentWidget() is wizard
    assert wizard.step_workspace.isAncestorOf(wizard.step_content_anchor)
    assert wizard.step_content_anchor.isAncestorOf(wizard.content_stack)
    assert wizard.step_workspace.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Expanding
    assert wizard.step_workspace.maximumHeight() <= wizard.shell.page_container.scroll_area.height()
    assert wizard.progress_steps.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Expanding
    assert wizard.progress_steps.geometry().right() < wizard.shell.x()
    assert wizard.progress_steps.y() == 0
    assert window.conditions_page.shell is None
    assert window.assets_page.shell.footer_strip.isVisible() is False
    assert window.run_page.shell.footer_strip.isVisible() is False


@pytest.mark.parametrize("dark", [False, True])
def test_setup_wizard_compact_steps_do_not_clip_visible_content(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    dark: bool,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Setup No Clip")
    local_palette = QPalette(QColor("#202124" if dark else "#f4f7fb"))
    window.setPalette(local_palette)
    window.setup_wizard_page.setPalette(local_palette)
    base = _write_image_directory(tmp_path / "base")
    oddball = _write_image_directory(tmp_path / "oddball")
    condition_ids = [document.create_condition(name=name) for name in (
        "Semantic Categories - Cognitive Load",
        "Semantic Categories - No Load",
        "Recognition Memory - Cognitive Load",
        "Emotion Identification - High Visual Similarity",
        "Unfamiliar Objects - Low Visual Similarity",
    )]
    for condition_id in condition_ids:
        for role, source in (("base", base), ("oddball", oddball)):
            document.import_condition_stimulus_folder(
                condition_id, role=role, source_dir=source,
            )
    document.update_display_settings(preferred_refresh_hz=60)
    document.update_condition_timing(
        overrides={condition_ids[0]: 5.0, condition_ids[2]: 7.5},
        durations=dict.fromkeys(condition_ids, 10.0),
        presentation_counts=dict.fromkeys(condition_ids, 2),
    )
    wizard = window.setup_wizard_page
    window.resize(1120, 820)
    window.show_setup_wizard()
    QApplication.processEvents()
    # On a short desktop Setup reserves room for window chrome above the taskbar.
    area = window.screen().availableGeometry()
    chrome = max(44, window.frameGeometry().height() - window.height())
    assert window.size().toTuple() == (1120, min(820, max(640, area.height() - chrome)))
    assert window.frameGeometry().height() <= area.height()

    first_visible_tops: list[int] = []
    workspace_heights: list[int] = []
    workspace_tops: list[int] = []
    progress_tops: list[int] = []
    back_button_lefts: list[int] = []
    for step_key in (
        "project",
        "demographics",
        "conditions",
        "event_markers",
        "display",
        "image_size",
        "experiment",
        "session",
        "fixation",
        "tutorial",
        "review",
    ):
        wizard.open_wizard(step_key=step_key)
        QApplication.processEvents()
        assert wizard.step_count_label.text() == f"Step {wizard._active_step_index + 1} of 11"
        assert wizard.step_count_label.isVisible()
        assert wizard.shell.title_label.alignment() & Qt.AlignmentFlag.AlignLeft
        assert not isinstance(wizard.step_workspace, QFrame)
        scroll = wizard.shell.page_container.scroll_area
        if step_key in {"display", "tutorial"}:
            assert scroll.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
        else:
            _assert_setup_wizard_vertical_scrolling_disabled(wizard)
        tutorial_scrolls = step_key == "tutorial" and scroll.verticalScrollBar().maximum() > 0
        if tutorial_scrolls:
            footer = wizard.navigation_row.geometry()
            apply = wizard.tutorial_setup_step.editor.apply_button
            scroll.ensureWidgetVisible(apply)
            assert scroll.viewport().rect().contains(
                apply.rect().translated(apply.mapTo(scroll.viewport(), QPoint())),
            )
            assert wizard.navigation_row.geometry() == footer
            scroll.verticalScrollBar().setValue(0)
        else:
            assert scroll.verticalScrollBar().maximum() == 0
        _assert_visible_children_within_parent(
            wizard.step_stack.currentWidget(), allow_scroll_content=step_key in {
                "event_markers", "review",
            },
        )
        _assert_balanced_setup_stepper(wizard)
        _assert_visible_children_within_parent(wizard.progress_steps)
        for title, label, item in zip(
            ("Project", "Demographics", "Conditions", "Event Markers", "Display",
             "Image Size", "Timing", "Session", "Fixation", "Tutorial", "Review"),
            wizard.progress_step_labels,
            wizard.progress_steps.step_items,
            strict=True,
        ):
            assert title in item.accessibleName()
            assert label.text() == title
            assert label.contentsRect().width() >= label.fontMetrics().horizontalAdvance(title)
        if step_key == "session":
            checkbox = wizard.session_structure_editor.repeat_participant_sessions_checkbox
            assert checkbox.isVisible()
            assert checkbox.width() >= checkbox.sizeHint().width()
            checkbox.setChecked(True)
            QApplication.processEvents()
            _assert_visible_children_within_parent(wizard.session_step_surface)
            editor = wizard.session_structure_editor.randomization_editor
            assert len({combo.width() for combo in editor.mode_combos.values()}) == 1
            for domain, combo in editor.mode_combos.items():
                assert combo.isVisible()
                text_width = combo.fontMetrics().horizontalAdvance(combo.currentText())
                assert combo.width() >= text_width + 32
                heading = editor.heading_labels[domain]
                assert heading.width() >= heading.fontMetrics().horizontalAdvance(heading.text())
            order_combo = editor.mode_combos["condition_order"]
            gap = editor.condition_order_button.x() - order_combo.geometry().right()
            assert 0 < gap <= 12
        elif step_key == "conditions":
            step = wizard.condition_setup_step
            assert step.add_special_button.isVisible()
            assert step.add_special_button.width() >= step.add_special_button.sizeHint().width()
            assert any(
                a.text().startswith("Attentional Blink") and a.isVisible()
                for a in step.add_special_button.menu().actions()
            )
            form = step.condition_details_section.findChild(QFormLayout)
            assert form is not None
            assert form.labelAlignment() & Qt.AlignmentFlag.AlignLeft
            left_edge = step.condition_scope_label.x()
            for row in range(form.rowCount()):
                item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
                label = item.widget() if item is not None else None
                if isinstance(label, QLabel) and label.isVisible():
                    assert label.mapTo(step.condition_details_section, QPoint()).x() == left_edge
            appearance, modifiers = step.presentation_button, step.task_button
            assert appearance.isVisible() and modifiers.isVisible()
            assert appearance.text().replace("&&", "&") == "Size, Position, & Transforms"
            assert appearance.width() == modifiers.width()
            assert appearance.width() >= max(
                appearance.sizeHint().width(), modifiers.sizeHint().width(),
            )
            assert appearance.mapTo(step, appearance.rect().topRight()).x() == (
                modifiers.mapTo(step, modifiers.rect().topRight()).x()
            )
            assert wizard.condition_setup_step.base_import_button.isVisible()
            assert wizard.condition_setup_step.oddball_import_button.isVisible()
            source_actions = (
                wizard.condition_setup_step.base_import_button,
                wizard.condition_setup_step.oddball_import_button,
            )
            assert source_actions[0].height() == source_actions[1].height()
            assert source_actions[0].height() < wizard.setup_wizard_next_button.height()
        elif step_key == "experiment":
            assert wizard.condition_timing_table.isVisible()
            assert wizard.runtime_settings_editor.timing_controls.isVisible()
            assert not wizard.runtime_settings_editor.isVisible()
            assert not wizard.runtime_settings_editor.detect_refresh_button.isVisible()
            assert not wizard.session_structure_editor.isVisible()
            timing_table = wizard.condition_timing_table.table
            assert timing_table.rowCount() == 5
            assert timing_table.verticalScrollBar().maximum() == 0
            timing = wizard.condition_timing_table
            assert timing.apply_button.height() == timing.discard_button.height()
            assert timing.apply_button.height() < wizard.setup_wizard_next_button.height()
            for row in range(timing_table.rowCount()):
                for column in range(1, timing_table.columnCount()):
                    cell = timing_table.cellWidget(row, column)
                    assert cell is not None
                    bounds = timing_table.visualRect(timing_table.model().index(row, column))
                    assert bounds.contains(cell.geometry()), (row, column, bounds, cell.geometry())
                    assert cell.width() >= cell.minimumWidth()
                    if isinstance(cell, (QPushButton, QLabel)):
                        assert cell.width() >= cell.sizeHint().width()
            assert timing_table.visualItemRect(timing_table.item(4, 0)).bottom() <= (
                timing_table.viewport().rect().bottom()
            )
        elif step_key == "display":
            editor = wizard.runtime_settings_editor
            calibration = wizard.image_display_size_editor.calibration_card
            assert editor.isVisible()
            assert not editor.timing_controls.isVisible()
            assert not wizard.session_settings_card.isVisible()
            for card in (wizard.display_settings_card, calibration):
                assert card.property("sectionCard") == "true"
                assert card.title_label.isVisible()
                assert card.card_layout.contentsMargins().left() == 16
            assert wizard.display_settings_card.width() == calibration.width()
            assert wizard.display_settings_card.geometry().bottom() < calibration.geometry().top()
            assert editor.refresh_hz_combo.width() == editor.runtime_background_color_combo.width()
            assert editor.detect_refresh_button.height() == editor.refresh_hz_combo.height()
        elif step_key == "image_size":
            assert wizard.image_display_size_editor.configure_presentation_button.isVisible()
            assert wizard.image_display_size_editor.presentation_summary_label.isVisible()
            size_editor = wizard.image_display_size_editor
            assert size_editor.size_card.isVisible()
            assert size_editor.size_card.width() == size_editor.width()
            assert not size_editor.calibration_card.isVisible()
        elif step_key == "fixation":
            assert wizard.fixation_settings_editor.pre_stream_fixation_spin.isVisible()
            assert wizard.fixation_settings_editor.pre_stream_fixation_note.isVisible()
        elif step_key == "tutorial":
            tutorial = wizard.tutorial_setup_step
            assert tutorial.editor.instructions.isVisible()
            assert tutorial.editor.preview.isVisible()
            assert tutorial.editor.apply_button.height() < wizard.setup_wizard_next_button.height()
            assert tutorial.findChild(QPushButton, "edit_participant_tutorial") is None

        if step_key == "fixation":
            response_action = wizard.fixation_settings_editor.response_key_button
            assert response_action.height() < wizard.setup_wizard_next_button.height()
        surface = wizard.step_stack.currentWidget()
        assert surface.content.width() == surface.width()
        assert surface.content.mapTo(surface, QPoint()).x() == 0
        left_edge = surface.content.mapTo(wizard, QPoint()).x()
        assert wizard.shell.title_label.mapTo(wizard, QPoint()).x() == left_edge
        if step_key == "review":
            return_action = wizard.review_return_home_button
            next_action = wizard.review_save_button
        else:
            return_action = wizard.setup_wizard_return_home_button
            next_action = wizard.setup_wizard_next_button
        assert return_action.mapTo(wizard, QPoint()).x() == left_edge
        content_right = surface.content.mapTo(wizard, surface.content.rect().topRight()).x()
        scrollbar_width = scroll.width() - scroll.viewport().width()
        assert next_action.mapTo(wizard, next_action.rect().topRight()).x() == (
            content_right + scrollbar_width
        )
        if step_key != "review":
            assert next_action.size() == wizard.setup_wizard_back_button.size()
        if step_key == "review":
            wizard.review_pane.tabs.setCurrentIndex(1)
            QApplication.processEvents()
            _assert_visible_children_within_parent(wizard.review_step_surface)
            for section in wizard._review_summary_widgets:
                for button in (section.edit_button,):
                    if button.isVisible():
                        assert button.height() < wizard.review_save_button.height()
                        assert button.width() >= button.sizeHint().width()
            assert any(item.section.isVisible() for item in wizard._review_summary_widgets)
            first_panel = wizard.review_pane
        else:
            first_panel = {
                "project": wizard.project_overview_editor.project_workspace,
                "demographics": wizard.demographics_setup_step,
                "conditions": wizard.condition_setup_step.condition_details_section,
                "event_markers": wizard.event_markers_editor,
                "experiment": wizard.condition_timing_table,
                "display": wizard.display_settings_card,
                "session": wizard.session_settings_card,
                "image_size": wizard.image_display_size_editor.size_card,
                "fixation": wizard.fixation_settings_editor.fixation_behavior_panel,
                "tutorial": wizard.tutorial_setup_step,
            }[step_key]
        assert first_panel.isVisible()
        panel_top = first_panel.mapTo(surface, first_panel.rect().topLeft()).y()
        assert panel_top == 8, step_key
        first_visible_tops.append(first_panel.mapTo(wizard, first_panel.rect().topLeft()).y())
        assert surface.layout().contentsMargins().top() == 8
        assert surface.layout().contentsMargins().bottom() == 8
        if not tutorial_scrolls:
            workspace_heights.append(wizard.step_workspace.height())
        workspace_tops.append(wizard.step_workspace.mapTo(wizard, QPoint()).y())
        progress_tops.append(wizard.progress_steps.mapTo(wizard, QPoint()).y())
        if step_key != "review":
            back_button_lefts.append(
                wizard.setup_wizard_back_button.mapTo(
                    wizard,
                    wizard.setup_wizard_back_button.rect().topLeft(),
                ).x()
            )
        assert wizard.step_stack.currentWidget().height() <= wizard.content_stack.height()

        for button in (
            wizard.setup_wizard_back_button,
            wizard.setup_wizard_next_button,
            wizard.setup_wizard_return_home_button,
            wizard.review_save_button,
            wizard.review_return_home_button,
        ):
            if button.isVisible():
                bottom = button.mapTo(wizard, button.rect().bottomLeft()).y()
                assert bottom <= wizard.height()

    assert max(first_visible_tops) - min(first_visible_tops) <= 1
    assert len(set(workspace_heights)) == 1
    assert len(set(workspace_tops)) == 1
    assert len(set(progress_tops)) == 1
    assert len(set(back_button_lefts)) == 1
    assert progress_tops[0] <= 12


def test_major_tabs_share_page_container_width_presets(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Shared Page Container")

    assert not hasattr(window.home_page, "page_container")
    assert window.home_page.launch_surface.page_layout.contentsMargins().left() == 32
    assert window.home_page.launch_surface.content_layout.contentsMargins().left() == 44
    assert window.home_page.launch_surface.hero_container.maximumWidth() == 760
    assert window.home_page.launch_surface.property("launchSurfaceRoot") == "true"
    assert 'QWidget[launchSurfaceRoot="true"]' in window.home_page.styleSheet()
    assert window.setup_wizard_page.shell.page_container.width_preset == "full"
    assert window.setup_wizard_page.shell.page_container.max_content_width() == 16_777_215
    assert window.setup_wizard_page.property("launchSurfaceRoot") == "true"
    assert not isinstance(window.setup_wizard_page.step_workspace, QFrame)
    assert window.setup_wizard_page.step_workspace.sizePolicy().verticalPolicy() == (
        QSizePolicy.Policy.Expanding
    )
    assert window.setup_wizard_page.progress_steps.parentWidget() is window.setup_wizard_page
    assert window.conditions_page.embedded is True
    assert window.conditions_page.shell is None
    assert window.assets_page.shell.page_container.width_preset == "full"
    assert window.assets_page.shell.page_container.max_content_width() == 16_777_215
    assert window.run_page.shell.page_container.width_preset == "medium"


def test_page_headers_use_home_left_alignment_and_non_home_center_alignment(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Header Geometry")
    home_launch_panel = window.home_page.findChild(QWidget, "home_launch_panel")
    home_hero_container = window.home_page.findChild(QWidget, "home_hero_container")
    assert home_launch_panel is not None
    assert home_hero_container is not None
    assert (
        window.home_page.current_project_header.parentWidget().parentWidget() is home_hero_container
    )
    assert (
        window.home_page.current_project_subtitle.parentWidget().parentWidget()
        is home_hero_container
    )
    assert window.home_page.current_project_header.alignment() & Qt.AlignmentFlag.AlignLeft
    assert window.home_page.current_project_subtitle.alignment() & Qt.AlignmentFlag.AlignLeft
    assert window.setup_wizard_page.shell.title_label.alignment() & Qt.AlignmentFlag.AlignLeft
    assert window.conditions_page.embedded is True
    assert window.assets_page.shell.title_label.alignment() & Qt.AlignmentFlag.AlignCenter


def test_home_launch_card_is_centered_in_page_viewport(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Home Centered Card")
    _prepare_compile_ready_project(window, tmp_path)
    window.main_stack.setCurrentWidget(window.home_page)
    window.home_page.refresh()
    QApplication.processEvents()

    launch_panel = window.home_page.findChild(QWidget, "home_launch_panel")
    summary_label = window.home_page.findChild(QLabel, "home_launch_status_summary")

    assert launch_panel is not None
    assert summary_label is not None
    assert launch_panel.property("launchSurfaceFrame") == "true"
    assert 'QFrame[launchSurfaceFrame="true"]' in window.home_page.styleSheet()
    qtbot.waitUntil(lambda: launch_panel.width() > 0 and window.home_page.width() > 0)

    panel_center = launch_panel.mapTo(
        window.home_page,
        QPoint(launch_panel.width() // 2, launch_panel.height() // 2),
    )
    assert abs(panel_center.x() - (window.home_page.width() / 2)) < 20
    assert abs(panel_center.y() - (window.home_page.height() / 2)) < 35
    assert summary_label.text() == ""
    assert not summary_label.isVisible()


def test_stimuli_manager_page_uses_table_focused_layout(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Stimuli Manager Layout")
    page = window.assets_page
    header = page.assets_table.horizontalHeader()

    assert page.shell.title_label.text() == "Stimuli Manager"
    assert page.shell.subtitle_label.isVisible() is False
    assert page.assets_table.horizontalHeaderItem(2).text() == "Source Path"
    assert header.sectionResizeMode(0) == QHeaderView.ResizeMode.Interactive
    assert header.sectionResizeMode(1) == QHeaderView.ResizeMode.ResizeToContents
    assert header.sectionResizeMode(2) == QHeaderView.ResizeMode.Stretch
    assert header.sectionResizeMode(5) == QHeaderView.ResizeMode.Interactive
    assert header.stretchLastSection() is False
    assert not page.assets_table.verticalHeader().isVisible()
    assert page.assets_status_text.maximumHeight() == 96
    assert page.shell.page_container.layout().contentsMargins().left() == 24
    assert page.shell.page_container.layout().contentsMargins().right() == 24


@pytest.mark.parametrize("work_height", [688, 826])
def test_scaled_workspace_fits_on_show_and_return(
    qtbot, controller: StudioController, tmp_path: Path, monkeypatch, work_height: int,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Scaled workspace")
    window.hide()
    # Use a short work area inside the desktop, including a taskbar offset.
    area = window.screen().availableGeometry()
    area.setHeight(min(area.height(), work_height))
    area.adjust(0, 8, 0, 0)
    monkeypatch.setattr(window, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    window.resize(1120, 720)
    window.move(area.left(), area.top() + 28)
    window.show()
    QApplication.processEvents()
    assert area.contains(window.frameGeometry())
    home_size = window.size()
    _assert_visible_children_within_parent(window.home_page)

    window.show_setup_wizard(step_key="review")
    QApplication.processEvents()
    assert area.contains(window.frameGeometry())
    wizard = window.setup_wizard_page
    assert wizard.review_save_button.isVisible()
    _assert_visible_children_within_parent(wizard.step_stack.currentWidget())

    window.show_home()
    QApplication.processEvents()
    assert window.size() == home_size
    assert area.contains(window.frameGeometry())
    assert not window.statusBar().isVisible()

    window.resize(1120, 720)
    qtbot.waitUntil(lambda: area.contains(window.frameGeometry()))
    assert window.size() == home_size


def test_setup_preserves_maximized_home_and_restore_size(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Maximized workspace")
    window.resize(850, 601)
    home_size = window.size()
    window.showMaximized()
    qtbot.waitUntil(lambda: window.isMaximized() and window.width() > home_size.width())
    window.show_setup_wizard(step_key="conditions")
    QApplication.processEvents()
    assert window.isMaximized()
    window.show_home()
    QApplication.processEvents()
    assert window.isMaximized()
    window.showNormal()
    qtbot.waitUntil(lambda: not window.isMaximized() and window.size() == home_size)


def test_switching_main_workflow_stack_keeps_outer_window_size_stable(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Workflow Window Size")

    assert window.main_stack.currentWidget() is window.home_page
    assert window.objectName() == "studio_main_window"
    assert "QMainWindow#studio_main_window" in window.styleSheet()
    assert "QStackedWidget#main_stack" in window.styleSheet()
    assert (
        f"background-color: {resolve_studio_theme(window.palette()).page_background};"
        in window.styleSheet()
    )
    assert window.menuBar().isVisible()
    assert not window.statusBar().isVisible()
    assert window.minimumWidth() == 760
    assert window.minimumHeight() == 520
    assert window.width() == 1120
    assert window.height() == 720

    window.show_setup_wizard()
    QApplication.processEvents()

    assert window.main_stack.currentWidget() is window.setup_wizard_page
    assert window.menuBar().isVisible()
    assert window.statusBar().isVisible()
    assert window.minimumWidth() == 1120
    assert window.minimumHeight() == 820
    assert window.width() == 1120
    assert window.height() == 820

    window.show_home()
    QApplication.processEvents()

    assert window.main_stack.currentWidget() is window.home_page
    assert window.menuBar().isVisible()
    assert not window.statusBar().isVisible()
    menu_height = window.menuBar().height() or window.menuBar().sizeHint().height()
    assert window.home_page.launch_surface.page_layout.contentsMargins().top() == max(
        0,
        32 - menu_height,
    )
    assert window.minimumWidth() == 760
    assert window.minimumHeight() == 520
    assert window.width() == 1120
    assert window.height() == 720

    window.resize(1110, 700)
    QApplication.processEvents()
    compact_home_size = window.size()

    window.show_setup_wizard()
    QApplication.processEvents()

    assert window.main_stack.currentWidget() is window.setup_wizard_page
    assert window.menuBar().isVisible()
    assert window.statusBar().isVisible()
    assert window.minimumWidth() == 1120
    assert window.minimumHeight() == 820
    assert window.width() == 1120
    assert window.height() == 820

    window.resize(960, 640)
    QApplication.processEvents()
    assert window.width() == 1120
    assert window.height() == 820

    window.show_home()
    QApplication.processEvents()

    assert window.main_stack.currentWidget() is window.home_page
    assert window.menuBar().isVisible()
    assert not window.statusBar().isVisible()
    assert window.minimumWidth() == 760
    assert window.minimumHeight() == 520
    assert window.size() == compact_home_size

    window.show_setup_wizard()
    QApplication.processEvents()

    window.resize(1500, 950)
    window.show_home()
    QApplication.processEvents()

    assert window.main_stack.currentWidget() is window.home_page
    assert window.menuBar().isVisible()
    assert not window.statusBar().isVisible()
    assert window.minimumWidth() == 760
    assert window.minimumHeight() == 520
    assert window.width() == 1500
    assert window.height() == 950


def test_primary_workflow_surfaces_fit_default_window_with_bounded_page_scrollbars(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "No Scroll Layout")
    _prepare_compile_ready_project(window, tmp_path / "no-scroll-ready")
    window.resize(1200, 860)
    window.show()
    QApplication.processEvents()

    window.main_stack.setCurrentWidget(window.home_page)
    QApplication.processEvents()
    launch_panel = window.home_page.findChild(QWidget, "home_launch_panel")
    assert launch_panel is not None
    assert launch_panel.height() <= window.home_page.height()
    assert launch_panel.width() <= window.home_page.width()

    window.main_stack.setCurrentWidget(window.setup_wizard_page)
    QApplication.processEvents()
    setup_scroll_area = window.setup_wizard_page.shell.page_container.scroll_area
    qtbot.waitUntil(lambda: setup_scroll_area.verticalScrollBar().maximum() <= 0)
    assert setup_scroll_area.verticalScrollBar().maximum() == 0
    _assert_setup_wizard_vertical_scrolling_disabled(window.setup_wizard_page)


def test_conditions_advanced_editor_uses_flat_horizontal_master_detail_layout(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Conditions Shell")

    conditions_page = window.conditions_page
    assert window.main_stack.indexOf(conditions_page) == -1
    assert conditions_page.embedded is True
    assert conditions_page.shell is None
    assert conditions_page.condition_list_card.property("sectionCard") == "false"
    assert conditions_page.condition_editor_card.property("sectionCard") == "false"
    assert conditions_page.stimulus_sources_card.property("sectionCard") == "false"
    assert not hasattr(conditions_page, "duty_cycle_combo")
    assert (
        conditions_page.master_detail_layout.itemAt(0).widget()
        is conditions_page.condition_list_card
    )
    assert (
        conditions_page.master_detail_layout.itemAt(1).widget()
        is conditions_page.condition_detail_stack
    )
    detail_stack_layout = conditions_page.condition_detail_stack.layout()
    assert detail_stack_layout is not None
    assert detail_stack_layout.itemAt(0).widget() is conditions_page.condition_editor_card
    assert detail_stack_layout.itemAt(1).widget() is conditions_page.stimulus_sources_card


def test_first_setup_step_jumps_flush_drafts_and_keep_launch_checks(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Initial Stepper Project")
    guide = window.setup_wizard_page
    window.show_setup_wizard()
    QApplication.processEvents()

    description = guide.project_overview_editor.project_description_edit
    description.setPlainText("Incomplete study draft")
    assert window.document.project.meta.description == ""
    for key in ("fixation", "review", "conditions", "project"):
        index = guide._step_index_for_key(key)
        qtbot.mouseClick(guide.progress_steps.step_items[index], Qt.MouseButton.LeftButton)
        assert guide.step_stack.currentIndex() == index
        assert window.document.project.meta.description == "Incomplete study draft"
        assert not guide.is_launch_ready()
        if key == "review":
            circles = guide.progress_steps.step_circles
            assert circles[0].text() == "\u2713"
            assert circles[guide._step_index_for_key("conditions")].text() == "3"
    assert description.toPlainText() == "Incomplete study draft"

    window.show_incomplete_setup_wizard()
    qtbot.mouseClick(guide.progress_steps.step_items[0], Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.project_step_surface


def test_edit_setup_stepper_can_jump_to_any_step(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Editable Stepper Project")
    _prepare_compile_ready_project(window, tmp_path / "editable-stepper-assets")
    qtbot.waitUntil(lambda: not window.setup_wizard_page.condition_setup_step.is_busy())
    assert window.save_project() is True

    controller.open_project(window.document.project_root)
    assert controller.main_window is not None
    qtbot.addWidget(controller.main_window)
    reopened = controller.main_window
    assert reopened.main_stack.currentWidget() is reopened.home_page

    edit_setup_button = reopened.home_page.findChild(QPushButton, "home_edit_setup_button")
    assert edit_setup_button is not None
    qtbot.mouseClick(edit_setup_button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()

    guide = reopened.setup_wizard_page
    qtbot.mouseClick(
        guide.progress_steps.step_circles[guide._step_index_for_key("fixation")],
        Qt.MouseButton.LeftButton,
    )
    assert guide.step_stack.currentWidget() is guide.fixation_step_surface

    qtbot.mouseClick(
        guide.progress_steps.step_circles[guide._step_index_for_key("conditions")],
        Qt.MouseButton.LeftButton,
    )
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface


def test_setup_wizard_refresh_skips_hidden_heavy_pages(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Refresh Scope")
    condition_id = document.create_condition(name="Original condition")
    window.show_setup_wizard(step_key="conditions")
    QApplication.processEvents()
    guide = window.setup_wizard_page
    assert guide.isVisible()
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface
    assets = window.assets_page
    run = window.run_page
    guided = guide.condition_setup_step
    refresh_assets = assets.refresh
    refresh_run = run.refresh
    condition_status = guided._condition_status_text
    calls = {"assets": 0, "run": 0}
    statuses = []

    def _count_assets_refresh() -> None:
        calls["assets"] += 1
        refresh_assets()

    def _count_run_refresh() -> None:
        calls["run"] += 1
        refresh_run()

    def _count_condition_status(condition, **kwargs):
        statuses.append(condition.name)
        return condition_status(condition, **kwargs)

    monkeypatch.setattr(assets, "refresh", _count_assets_refresh)
    monkeypatch.setattr(run, "refresh", _count_run_refresh)
    monkeypatch.setattr(guided, "_condition_status_text", _count_condition_status)

    guided.condition_name_edit.setText("Updated condition")
    guided.condition_name_edit.editingFinished.emit()
    document.update_condition(condition_id, name="Latest condition")
    QApplication.processEvents()

    assert calls == {"assets": 0, "run": 0}
    assert statuses == ["Updated condition", "Latest condition"]
    assert not assets.isVisible() and not run.isVisible()
    assert assets.assets_table.item(0, 0).text() == "Original condition"

    assets.show()
    assert assets.assets_table.item(0, 0).text() == "Latest condition"
    assets.hide()
    run.show()
    run.hide()
    assert calls == {"assets": 1, "run": 1}


def test_setup_creates_legacy_conditions_only_when_requested_and_flushes_its_draft(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Condition Editors")
    condition_id = document.create_condition(name="First condition")
    window.show_setup_wizard(step_key="conditions")
    guide = window.setup_wizard_page
    document.update_condition(condition_id, name="Current condition")
    assert guide.flush_pending_edits()
    assert guide.findChild(ConditionsPage) is None

    legacy = guide.conditions_page
    assert legacy is window.conditions_page
    assert not legacy.isVisible()
    assert legacy.condition_name_edit.text() == "Current condition"
    instructions = "Read these instructions before recording."
    legacy.instructions_edit.setPlainText(instructions)

    assert guide.flush_pending_edits()
    assert document.project.conditions[0].instructions == instructions
    assert guide.conditions_page is legacy


@pytest.mark.parametrize("condition_name", ["Condition 1", "A"])
def test_conditions_require_image_sources_before_advancing_to_event_markers(
    qtbot, controller: StudioController, tmp_path: Path, monkeypatch, condition_name,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Condition Source Gate")
    guide = window.setup_wizard_page
    guide.project_overview_editor.project_description_edit.setPlainText("Source selection flow")
    condition_id = document.create_condition(name="Object categories")
    document.update_condition(condition_id, trigger_code=10)
    guide.flush_pending_edits()
    window.show_setup_wizard(step_key="conditions")
    QApplication.processEvents()
    messages = record_setup_validation_dialogs(monkeypatch)
    assert guide.setup_wizard_next_button.isEnabled()
    assert guide.first_incomplete_step_key() == "conditions"
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface
    assert messages == []
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface
    assert messages == [
        ("Complete this setup step", "Choose the image sources for every condition"),
    ]
    monkeypatch.setattr(guide, "_ensure_condition_image_prescan_started", lambda: None)
    for role in ("base", "oddball"):
        document.import_condition_stimulus_folder(
            condition_id, role=role,
            source_dir=_write_image_directory(tmp_path / f"condition-{role}-assets"),
        )
    document.update_condition(condition_id, name=condition_name)
    scan = document.scan_condition_image_normalization()
    monkeypatch.setattr(
        guide, "_start_condition_image_readiness_scan",
        lambda: guide._on_condition_image_readiness_scan_succeeded(scan),
    )
    guide.refresh()
    assert guide.setup_wizard_next_button.isEnabled()
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert guide.step_stack.currentWidget() is guide.event_markers_step_surface
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.display_step_surface
    guide._go_back()
    assert guide.step_stack.currentWidget() is guide.event_markers_step_surface
    guide._go_back()
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface


def test_importing_condition_images_blocks_navigation_and_flush(
    qtbot, controller: StudioController, tmp_path: Path, monkeypatch
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Condition Import Gate")
    guide = window.setup_wizard_page
    guide.open_wizard(step_key="conditions", allow_step_jumps=True)
    monkeypatch.setattr(guide.condition_setup_step, "is_busy", lambda: True)
    monkeypatch.setattr(guide.condition_setup_step, "is_importing", lambda: True)
    guide.condition_setup_step.busy_changed.emit(True)
    guide.refresh()
    messages = record_setup_validation_dialogs(monkeypatch)
    assert not guide.setup_wizard_back_button.isEnabled()
    assert not guide.setup_wizard_next_button.isEnabled()
    assert not guide.setup_wizard_return_home_button.isEnabled()
    assert guide.setup_wizard_next_hint_label.text() == "Importing condition images..."
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    guide._go_next()
    assert messages == []
    assert guide.flush_pending_edits() is False
    guide._go_to_step_from_progress(0)
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface
    guide._go_back()
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface
    guide.open_wizard(step_key="review")
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface


@pytest.mark.parametrize(
    "category", [ExperimentCategory.FPVS_ODDBALL, ExperimentCategory.COGNITIVE_LOAD_FPVS,
                 ExperimentCategory.ATTENTIONAL_BLINK],
)
def test_all_categories_use_ten_setup_steps_without_constructing_design(
    qtbot, tmp_path: Path, category, monkeypatch,
) -> None:
    document = ProjectDocument.create_new(
        parent_dir=tmp_path, project_name="Ten setup steps", experiment_category=category,
    )
    protocol = document.project.settings.protocol.model_dump()
    conditions = [condition.model_dump() for condition in document.ordered_conditions()]

    def unexpected_editor(*_args, **_kwargs):
        raise AssertionError("Setup must not construct a separate Design editor")

    monkeypatch.setattr(
        "fpvs_studio.gui.design_setup_step.DesignSetupStep.__init__", unexpected_editor,
    )
    guide = SetupWizardPage(document)
    qtbot.addWidget(guide)
    guide.resize(1120, 820)
    guide.show()
    guide.open_wizard(step_key="design")
    QApplication.processEvents()
    assert guide.step_stack.currentWidget() is guide.conditions_step_surface
    assert guide.step_stack.count() == 11
    assert len(guide.progress_steps.step_items) == 11
    assert guide.step_count_label.text() == "Step 3 of 11"
    assert "Design" not in " ".join(item.toolTip() for item in guide.progress_steps.step_items)
    assert not hasattr(guide, "design_setup_step")
    assert not hasattr(guide, "design_step_surface")
    assert document.project.settings.protocol.model_dump() == protocol
    assert [condition.model_dump() for condition in document.ordered_conditions()] == conditions


def test_demographics_builder_edits_previews_reorders_and_restores(
    qtbot, controller: StudioController, tmp_path: Path, monkeypatch,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Questionnaire")
    window.show_setup_wizard(step_key="project")
    window.resize(1120, 820)
    window.show()
    wizard = window.setup_wizard_page
    click = Qt.MouseButton.LeftButton
    qtbot.mouseClick(wizard.setup_wizard_next_button, click)
    QApplication.processEvents()
    assert wizard.step_stack.currentWidget() is wizard.demographics_step_surface
    assert wizard.step_count_label.text() == "Step 2 of 11"
    step = wizard.demographics_setup_step
    editor = step.editor
    confirmed_moves: list[tuple[int, str]] = []

    def record_move() -> None:
        confirmed_moves.append((step.question_list.currentRow(), editor.prompt_edit.text()))

    monkeypatch.setattr(step.question_list, "confirm_move", record_move)
    outline = step.question_list.parentWidget()
    assert outline is not None and outline.property("sectionCard") != "true"
    assert editor.property("sectionCard") != "true"
    defaults = default_demographics_questions()
    assert document.project.demographics_questions == defaults
    colorblind_row = next(index for index, question in enumerate(defaults)
                          if question.id == "colorblind")
    step.question_list.setCurrentRow(colorblind_row)
    qtbot.mouseClick(editor.required_checkbox, click)
    assert "accessible fixation colors" in step.question_list.item(colorblind_row).toolTip()
    qtbot.mouseClick(editor.required_checkbox, click)
    step.question_list.setCurrentRow(0)
    assert not step.restore_defaults_button.isEnabled()
    step.question_list.setFocus()
    qtbot.keyClick(step.question_list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    assert step.question_list.currentRow() == 0
    assert confirmed_moves == []

    long_prompt = ("Which languages do you use at home, at school, or at work? " * 4).strip()
    qtbot.mouseClick(step.add_button, click)
    assert not editor.required_checkbox.isChecked()
    editor.prompt_edit.setText(long_prompt)
    editor.kind_combo.setCurrentIndex(editor.kind_combo.findData("checkboxes"))
    editor._option_edits[0].setText("English")
    editor._option_edits[1].setText("Spanish")
    qtbot.mouseClick(editor.add_option_button, click)
    editor._option_edits[2].setText("French")
    qtbot.mouseClick(editor.other_button, click)
    qtbot.mouseClick(editor.required_checkbox, click)
    assert editor.required_checkbox.isChecked()
    qtbot.mouseClick(editor.required_checkbox, click)
    QApplication.processEvents()
    assert editor.options_panel.isVisible()
    assert editor.other_button.text() == "Remove Other"
    assert not editor.required_checkbox.isChecked()
    assert step.question_list.currentRow() == len(defaults)
    assert long_prompt in step.question_list.currentItem().toolTip()
    assert document.project.demographics_questions == defaults
    assert wizard.has_pending_edits()
    _assert_visible_children_within_parent(wizard.demographics_step_surface)

    qtbot.mouseClick(editor.duplicate_button, click)
    assert editor.prompt_edit.text() == long_prompt
    assert [edit.text() for edit in editor._option_edits] == ["English", "Spanish", "French"]
    assert editor.other_button.text() == "Remove Other"
    assert not editor.required_checkbox.isChecked()
    assert confirmed_moves == []
    editor.prompt_edit.setText("Which languages do you read?")
    alt = Qt.KeyboardModifier.AltModifier
    step.question_list.setFocus()
    qtbot.keyClick(step.question_list, Qt.Key.Key_Up, alt)
    assert step.question_list.currentRow() == len(defaults)
    qtbot.keyClick(step.question_list, Qt.Key.Key_Down, alt)
    assert step.question_list.currentRow() == len(defaults) + 1
    assert confirmed_moves == [
        (len(defaults), "Which languages do you read?"),
        (len(defaults) + 1, "Which languages do you read?"),
    ]

    # Deliver the list order produced by dropping the duplicate before the defaults.
    item = step.question_list.takeItem(step.question_list.currentRow())
    moved_id = item.data(Qt.ItemDataRole.UserRole)
    step.question_list.insertItem(0, item)
    step.question_list.setCurrentRow(1)
    step.question_list.order_changed.emit(moved_id)
    assert step.question_list.currentRow() == 0
    assert editor.prompt_edit.text() == "Which languages do you read?"
    assert len(confirmed_moves) == 3
    assert confirmed_moves[-1] == (0, "Which languages do you read?")
    step.question_list.order_changed.emit(moved_id)
    assert len(confirmed_moves) == 3
    QApplication.processEvents()
    _assert_visible_children_within_parent(wizard.demographics_step_surface)

    previews = []

    class Preview:
        def __init__(self, _parent, *, demographics_questions, preview):
            assert preview
            previews.append(demographics_questions)

        def exec(self):
            return 0

        def deleteLater(self):
            pass

    monkeypatch.setattr("fpvs_studio.gui.demographics_setup_step.ParticipantNumberDialog", Preview)
    qtbot.mouseClick(step.preview_button, click)
    duplicate, *middle, added = previews[0]
    assert duplicate.id != added.id
    assert middle == defaults
    assert duplicate.prompt == "Which languages do you read?"
    assert added.prompt == long_prompt
    assert added.options == ["English", "Spanish", "French"]
    assert added.allow_other and not added.required
    assert document.project.demographics_questions == defaults

    qtbot.mouseClick(wizard.setup_wizard_next_button, click)
    assert wizard.step_stack.currentWidget() is wizard.conditions_step_surface
    assert not wizard.has_pending_edits()
    document.save()
    saved = ProjectDocument.open_existing(document.project_root).project
    assert saved.demographics_questions == previews[0]

    qtbot.mouseClick(wizard.setup_wizard_back_button, click)
    assert wizard.step_stack.currentWidget() is wizard.demographics_step_surface
    for _ in range(step.question_list.count()):
        qtbot.mouseClick(editor.remove_button, click)
    QApplication.processEvents()
    assert step.empty_label.isVisible()
    qtbot.mouseClick(step.preview_button, click)
    assert previews[-1] == []
    assert step.restore_defaults_button.isEnabled()
    assert wizard.has_pending_edits()
    assert wizard.flush_pending_edits()
    assert document.project.demographics_questions == []
    _assert_visible_children_within_parent(wizard.demographics_step_surface)
    assert step.empty_label.width() >= step.empty_label.fontMetrics().horizontalAdvance(
        step.empty_label.text(),
    )
    _assert_setup_wizard_vertical_scrolling_disabled(wizard)

    qtbot.mouseClick(step.restore_defaults_button, click)
    assert step.question_list.count() == len(defaults)
    assert not step.restore_defaults_button.isEnabled()
    assert wizard.flush_pending_edits()
    assert document.project.demographics_questions == defaults
    document.save()


def test_demographics_builder_validates_drafts_and_keeps_controls_visible(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Question validation")
    window.show_setup_wizard(step_key="demographics")
    window.resize(1120, 820)
    window.show()
    wizard = window.setup_wizard_page
    step = wizard.demographics_setup_step
    editor = step.editor
    click = Qt.MouseButton.LeftButton

    qtbot.mouseClick(step.add_button, click)
    qtbot.mouseClick(wizard.setup_wizard_next_button, click)
    QApplication.processEvents()
    assert wizard.step_stack.currentWidget() is wizard.demographics_step_surface
    assert editor.error_label.isVisible()
    assert "question wording" in editor.error_label.text()
    assert wizard.has_pending_edits()
    assert not document.dirty

    editor.prompt_edit.setText("Which response did you select?")
    editor.kind_combo.setCurrentIndex(editor.kind_combo.findData("choice"))
    editor._option_edits[0].setText("First")
    editor._option_edits[1].setText("first")
    assert not wizard.flush_pending_edits()
    assert "different" in editor.error_label.text()
    QApplication.processEvents()
    _assert_visible_children_within_parent(wizard.demographics_step_surface)
    assert editor.error_label.height() >= editor.error_label.heightForWidth(
        editor.error_label.width(),
    )

    editor._option_edits[1].setText("Second")
    for option in range(2, DEMOGRAPHICS_OPTION_COUNT_LIMIT):
        qtbot.mouseClick(editor.add_option_button, click)
        editor._option_edits[-1].setText(f"Additional option {option + 1}")
    QApplication.processEvents()
    assert len(editor._option_edits) == DEMOGRAPHICS_OPTION_COUNT_LIMIT
    assert not editor.add_option_button.isEnabled()
    assert editor.options_scroll.verticalScrollBar().maximum() > 0
    assert editor.add_option_button.isVisible()
    assert editor.required_checkbox.isVisible()
    assert step.preview_button.isVisible()
    assert wizard.shell.page_container.scroll_area.verticalScrollBar().maximum() == 0

    editor.kind_combo.setCurrentIndex(editor.kind_combo.findData("scale"))
    editor.scale_min_combo.setCurrentIndex(0)
    editor.scale_max_spin.setValue(10)
    editor.scale_min_label_edit.setText("Never")
    editor.scale_max_label_edit.setText("Every day")
    QApplication.processEvents()
    assert editor.range_panel.isVisible()
    assert editor.endpoint_labels.isVisible()
    assert not editor.options_panel.isVisible()
    _assert_visible_children_within_parent(wizard.demographics_step_surface)
    editor.kind_combo.setCurrentIndex(editor.kind_combo.findData("rating"))
    assert editor.scale_max_spin.minimum() == 3
    assert not editor.endpoint_labels.isVisible()

    qtbot.mouseClick(step.discard_button, click)
    assert not wizard.has_pending_edits()
    assert not editor.error_label.isVisible()
    assert document.project.demographics_questions == default_demographics_questions()


@pytest.mark.parametrize("dark", [False, True])
def test_demographics_compact_action_rows_align(qtbot, controller, tmp_path, dark):
    _, window = _open_created_project(controller, qtbot, tmp_path, "Question actions")
    wizard = window.setup_wizard_page
    palette = _verification_palette(dark=dark)
    window.setPalette(palette)
    wizard.setPalette(palette)
    window.show_setup_wizard(step_key="demographics")
    window.resize(1120, 820)
    window.show()

    step = wizard.demographics_setup_step
    editor = step.editor
    editor.kind_combo.setCurrentIndex(editor.kind_combo.findData("choice"))
    editor.prompt_edit.setText("Which languages do you use outside of work or school?")
    assert editor.options_panel.isVisible()
    toolbar = (step.discard_button, step.restore_defaults_button, step.preview_button)

    def assert_aligned(*buttons: QPushButton) -> None:
        QApplication.processEvents()
        assert all(button.isVisible() for button in buttons)
        assert len({button.mapTo(step, QPoint()).y() for button in buttons}) == 1
        assert len({button.height() for button in buttons}) == 1
        for button in buttons:
            assert button.width() >= button.sizeHint().width()
            assert button.height() < wizard.setup_wizard_next_button.height()

    assert_aligned(*toolbar)
    assert_aligned(
        editor.add_option_button, editor.other_button,
        editor.duplicate_button, editor.remove_button,
    )
    assert step.reorder_hint.isVisible()
    assert step.question_list.geometry().bottom() < step.add_button.geometry().top()
    assert {"Move up", "Move down"}.isdisjoint(
        button.text() for button in step.findChildren(QPushButton) if button.isVisible()
    )
    assert editor.prompt_edit.mapTo(step, QPoint()).x() == (
        editor.add_option_button.mapTo(step, QPoint()).x()
    )

    qtbot.mouseClick(editor.other_button, Qt.MouseButton.LeftButton)
    assert editor.other_button.text() == "Remove Other"
    assert_aligned(editor.add_option_button, editor.other_button)
    _assert_visible_children_within_parent(wizard.demographics_step_surface)

    editor.kind_combo.setCurrentIndex(editor.kind_combo.findData("dropdown"))
    assert editor.other_button.isHidden()
    assert_aligned(editor.add_option_button, editor.duplicate_button, editor.remove_button)

    editor.kind_combo.setCurrentIndex(editor.kind_combo.findData("text"))
    assert editor.add_option_button.isHidden()
    assert_aligned(editor.duplicate_button, editor.remove_button)


@pytest.mark.parametrize("screen_width_cm", [None, 53.75])
def test_saved_studio_display_defaults_seed_new_projects_and_restore_only_display_fields(
    qtbot, qapp, controller, tmp_path, screen_width_cm,
):
    empty_preferences = StudioDisplayPreferences()
    controller.save_display_preferences(empty_preferences)
    original, window = _open_created_project(controller, qtbot, tmp_path, "Existing display study")
    initial = original.project.settings.display
    window.show_setup_wizard(step_key="display")
    wizard = window.setup_wizard_page
    assert wizard.restore_display_defaults_button.isHidden()

    defaults = ProjectDisplayDefaults(
        screen_width_px=2560, screen_height_px=1440, preferred_refresh_hz=120.0,
        screen_width_cm=screen_width_cm,
    )
    preferences = StudioDisplayPreferences(
        studio_display=studio_screen_key(qapp.primaryScreen()),
        experiment_display=r"\\.\DISPLAY3",
        project_defaults=defaults,
    )
    controller.save_display_preferences(preferences)
    assert original.project.settings.display == initial
    assert wizard.restore_display_defaults_button.isVisible()
    assert wizard.restore_display_defaults_button.isEnabled()
    assert preferred_experiment_display(wizard) == preferences.experiment_display

    restarted = StudioController(qapp)
    try:
        assert restarted.load_display_preferences() == preferences
    finally:
        restarted.deleteLater()

    original.update_display_settings(
        fullscreen=False, background_color="#202020", screen_width_cm=56.0,
        viewing_distance_cm=72.0, use_current_screen_resolution=True, preferred_refresh_hz=100.0,
    )
    before = original.project.settings.display
    wizard.restore_display_defaults_button.click()
    qtbot.waitUntil(lambda: not wizard.restore_display_defaults_button.isEnabled())
    restored = original.project.settings.display
    assert restored == before.model_copy(update=defaults.updates())
    assert restored.screen_width_cm == (
        before.screen_width_cm if screen_width_cm is None else screen_width_cm
    )
    assert wizard.image_display_size_editor.screen_width_spin.value() == restored.screen_width_cm
    assert wizard.runtime_settings_editor.current_refresh_hz() == 120.0
    assert wizard.image_display_size_editor.screen_width_px_spin.value() == 2560
    assert wizard.image_display_size_editor.screen_height_px_spin.value() == 1440
    assert not wizard.image_display_size_editor.calibration_resolution_label.isVisible()
    assert not wizard.runtime_settings_editor.refresh_is_verified()
    assert load_project_file(original.project_file_path).settings.display == initial
    _assert_visible_children_within_parent(wizard.display_settings_card)
    original.save()
    original_file = original.project_file_path

    new_document, _window = _open_created_project(
        controller, qtbot, tmp_path, "New display study",
    )
    on_disk = load_project_file(new_document.project_file_path)
    assert defaults.matches(on_disk.settings.display)
    assert on_disk.settings.display.monitor_name is None
    assert on_disk.settings.display.background_color == initial.background_color
    assert on_disk.settings.display.viewing_distance_cm == initial.viewing_distance_cm
    assert on_disk.settings.display.screen_width_cm == (
        initial.screen_width_cm if screen_width_cm is None else screen_width_cm
    )
    assert load_project_file(original_file).settings.display == restored
    controller.save_display_preferences(empty_preferences)
