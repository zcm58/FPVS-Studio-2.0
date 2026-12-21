"""Focused GUI workflow tests split from the former layout dashboard suite."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QRect,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QPaintEvent, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QLabel,
    QPushButton,
    QStyle,
    QStyleOptionComboBox,
    QWidget,
)
from tests.gui.helpers import (
    _assert_balanced_setup_stepper,
    _assert_setup_wizard_vertical_scrolling_disabled,
    _assert_visible_children_within_parent,
    _ImmediateProgressTask,
    _open_created_project,
    record_setup_validation_dialogs,
)
from tests.platform_adapters import set_module_platform

from fpvs_studio.core.enums import (
    DutyCycleMode,
    ImageGeometryMode,
    StimulusModality,
    StimulusTransform,
)
from fpvs_studio.core.models import (
    ConditionPresentationSettings,
    ImageGeometrySettings,
    ProjectPresentationSettings,
    StimulusPresentationDefaults,
    StimulusPresentationOverride,
    TextHeightScheduleSettings,
    TextPositionSettings,
)
from fpvs_studio.core.serialization import load_project_file
from fpvs_studio.gui import runtime_settings_page
from fpvs_studio.gui.components import studio_theme_stylesheet
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.runtime_settings_page import (
    ImageDisplaySizeEditor,
    ImageSizePreview,
    ImageSizePreviewDialog,
)
from fpvs_studio.runtime.display_mode import NativeDisplayMode
from fpvs_studio.runtime.display_refresh import DisplayRefreshVerification


@pytest.fixture(autouse=True)
def _windows_refresh_contract(monkeypatch, qapp):
    """Use primary Windows refresh/focus policy without changing Mac OS settings."""
    set_module_platform(monkeypatch, runtime_settings_page, "win32")
    hints = qapp.styleHints()
    original = hints.tabFocusBehavior()
    hints.setTabFocusBehavior(Qt.TabFocusBehavior.TabFocusAllControls)
    yield
    hints.setTabFocusBehavior(original)
    # pytest-qt schedules widget deletion after each case. Dispose the previous
    # wizard tree before the next case changes the native palette and stylesheet.
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_mac_failed_probe_preserves_rate_and_can_be_retried(
    qtbot, controller, tmp_path, monkeypatch,
):
    from fpvs_studio.runtime import macos_session_process

    set_module_platform(monkeypatch, runtime_settings_page, "darwin")
    fail = [True]

    def probe(*, cancel_event):
        assert not cancel_event.is_set()
        if fail[0]:
            raise RuntimeError(
                "Display refresh check timed out after 20 seconds. The fullscreen probe "
                "was stopped. Check macOS System Settings > Displays for a fixed refresh "
                "rate before retrying. No refresh rate was verified."
            )
        return _refresh_verification(60, 1, 60.0, 60.0)

    monkeypatch.setattr(macos_session_process, "verify_macos_primary_display_refresh", probe)
    monkeypatch.setattr(runtime_settings_page, "ProgressTask", _ImmediateProgressTask)
    _, window = _open_created_project(controller, qtbot, tmp_path, "Mac probe recovery")
    window.resize(1120, 820)
    window.show_setup_wizard(step_key="display")
    editor = window.setup_wizard_page.runtime_settings_editor
    saved_rate = window.document.project.settings.display.preferred_refresh_hz
    editor.detect_refresh_button.click()
    QApplication.processEvents()
    assert not editor.refresh_is_verified()
    assert editor.detect_refresh_button.isEnabled()
    assert window.document.project.settings.display.preferred_refresh_hz == saved_rate
    assert "macOS System Settings > Displays" in editor.timing_status_label.text()
    assert "timed out" in editor.timing_status_label.toolTip()
    _assert_visible_children_within_parent(editor)
    window.setup_wizard_page.display_calibration_button.click()
    QApplication.processEvents()
    _assert_visible_children_within_parent(editor)
    calibration = window.setup_wizard_page.image_display_size_editor.calibration_card
    assert calibration.isVisible()
    _assert_visible_children_within_parent(calibration)
    label = editor.timing_status_label
    required = label.fontMetrics().boundingRect(
        QRect(0, 0, max(1, label.contentsRect().width()), 1000),
        Qt.TextFlag.TextWordWrap, label.text(),
    )
    assert label.contentsRect().height() >= required.height()
    window.setup_wizard_page.display_calibration_button.click()
    QApplication.processEvents()
    _assert_setup_wizard_vertical_scrolling_disabled(window.setup_wizard_page)
    fail[0] = False
    editor.detect_refresh_button.click()
    QApplication.processEvents()
    assert editor.refresh_is_verified()
    assert editor.detect_refresh_button.isEnabled()
    assert window.document.project.settings.display.preferred_refresh_hz == 60.0


@pytest.mark.parametrize("ratio", [1.0, 1.25, 1.5, 2.0])
def test_image_size_preview_preserves_physical_pixels(qtbot, monkeypatch, ratio):
    rectangles = []

    class Painter:
        RenderHint = SimpleNamespace(Antialiasing=1)

        def __init__(self, widget):
            pass

        def setRenderHint(self, hint):
            pass

        def setPen(self, pen):
            pass

        def drawRect(self, *args):
            pass

        def fillRect(self, *args):
            if len(args) == 5:
                rectangles.append(args[2:4])

    preview = ImageSizePreview(SimpleNamespace())
    qtbot.addWidget(preview)
    preview.resize(1200, 800)
    preview._preview_width_px = 600
    preview._preview_height_px = 400
    monkeypatch.setattr(ImageSizePreview, "devicePixelRatioF", lambda self: ratio)
    monkeypatch.setattr("fpvs_studio.gui.runtime_settings_page.QPainter", Painter)
    preview.paintEvent(QPaintEvent(preview.rect()))
    assert rectangles == [(round(600 / ratio), round(400 / ratio))]


def _refresh_verification(
    numerator: int,
    denominator: int,
    psychopy_measured_hz: float,
    approved_hz: float,
) -> DisplayRefreshVerification:
    return DisplayRefreshVerification(
        display_mode=NativeDisplayMode(
            platform_name="Windows",
            display_name=r"\\.\DISPLAY1",
            refresh_hz=numerator / denominator,
            source_name="QueryDisplayConfig",
            exact_refresh=True,
            mode_reference=f"{numerator}/{denominator}",
        ),
        psychopy_measured_hz=psychopy_measured_hz,
        approved_hz=approved_hz,
    )


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_setup_wizard_combines_display_and_session_in_two_columns(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    background: str,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Experiment Settings Guided")
    guide = window.setup_wizard_page
    palette = QPalette(QColor(background))
    window.setPalette(palette)
    guide.setPalette(palette)
    window.show_setup_wizard(step_key="experiment")
    editor = guide.runtime_settings_editor
    assert guide.step_stack.currentWidget() is guide.experiment_step_surface
    assert guide.step_count_label.text() == "Step 4 of 9"
    assert not editor.isVisible()
    assert editor.timing_controls.isVisible()
    assert not editor.detect_refresh_button.isVisible()
    guide.open_wizard(step_key="display")
    assert guide.step_stack.currentWidget() is guide.display_session_step_surface
    assert guide.step_count_label.text() == "Step 5 of 9"
    assert editor.isVisible()
    assert not editor.timing_controls.isVisible()
    assert guide.findChild(QPushButton, "setup_wizard_advanced_button") is None
    assert editor.card is None
    assert editor.detect_refresh_button.text() == "Check refresh rate"
    assert editor.refresh_verification_notice.isVisible()
    assert "fullscreen" in editor.refresh_verification_notice.text()
    assert "will not start" in editor.refresh_verification_notice.text()
    assert not guide.image_display_size_editor.isVisible()
    assert guide.session_structure_editor.isVisible()
    assert not editor.runtime_background_scope_label.isVisible()
    editor._on_refresh_detection_succeeded(
        _refresh_verification(60_000, 1_001, 59.94, 59.94)
    )
    assert "Approximate timing" in editor.timing_status_label.text()

    pages = (
        ("experiment", guide.experiment_step_surface, (guide.condition_timing_table,)),
        ("session", guide.display_session_step_surface, (editor, guide.session_structure_editor)),
        ("image_size", guide.image_size_step_surface, (guide.image_display_size_editor,)),
    )
    for width, height in ((1120, 820), (1180, 860)):
        window.resize(width, height)
        for key, surface, page_editors in pages:
            guide.open_wizard(step_key=key)
            QApplication.processEvents()
            assert guide.step_stack.currentWidget() is surface
            assert all(page_editor.isVisible() for page_editor in page_editors)
            assert guide.session_structure_editor.isVisible() == (key == "session")
            assert all(
                not other_editor.isVisible()
                for other_key, _, other_editors in pages for other_editor in other_editors
                if other_key != key
            )
            _assert_setup_wizard_vertical_scrolling_disabled(guide)
            _assert_balanced_setup_stepper(guide)
            assert guide.shell.page_container.scroll_area.horizontalScrollBar().maximum() == 0
            assert guide.shell.page_container.scroll_area.verticalScrollBar().maximum() == 0
            _assert_visible_children_within_parent(surface)
            for label in surface.findChildren(QLabel):
                if label.isVisible() and not label.wordWrap() and label.text():
                    assert label.contentsRect().width() >= label.fontMetrics().horizontalAdvance(
                        label.text()
                    ), label.objectName()

    guide.open_wizard(step_key="session")
    assert guide.step_stack.currentWidget() is guide.display_session_step_surface
    assert guide.step_count_label.text() == "Step 5 of 9"
    assert guide.session_settings_card.title_label.isVisible()
    assert guide.display_settings_card.title_label.isVisible()
    assert (guide.display_settings_card.geometry().right()
            < guide.session_settings_card.geometry().left())
    assert (guide.display_settings_card.geometry().top()
            == guide.session_settings_card.geometry().top())
    assert (guide.display_settings_card.geometry().bottom()
            == guide.session_settings_card.geometry().bottom())
    assert guide.display_settings_card.mapTo(
        guide.display_session_step_surface, guide.display_settings_card.rect().topLeft(),
    ).y() == 8
    session = guide.session_structure_editor
    assert session.block_count_spin.value() == 2
    session.block_count_spin.setValue(3)
    assert window.document.project.settings.session.block_count == 3
    assert not window.document.project.settings.session.show_condition_title_on_screen
    assert session.randomization_editor.isVisible()
    assert session.randomization_editor.condition_order_button.isVisible()
    assert len(session.randomization_editor.mode_combos) == 3
    assert all(combo.isVisible() for combo in session.randomization_editor.mode_combos.values())
    assert not session.show_condition_title_checkbox.isVisible()
    editor.runtime_background_color_combo.setFocus()
    qtbot.keyClick(editor.runtime_background_color_combo, Qt.Key.Key_Tab)
    assert guide.display_calibration_button.hasFocus()


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
@pytest.mark.parametrize("modality", [StimulusModality.IMAGE, StimulusModality.WORD])
def test_oddball_cadence_is_directly_editable_and_survives_reopen(
    qtbot, controller: StudioController, tmp_path: Path, modality, background,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Oddball cadence")
    document = window.document
    condition_id = document.create_condition()
    if modality == StimulusModality.WORD:
        document.set_condition_stimulus_modality(condition_id, modality=modality)
        document.update_condition_words(condition_id, role="base", words=["house", "tree"])
        document.update_condition_words(condition_id, role="oddball", words=["fear", "anger"])
    wizard = window.setup_wizard_page
    palette = wizard.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    wizard.setPalette(palette)
    window.show_setup_wizard(step_key="experiment")
    editor = wizard.runtime_settings_editor
    for width, height in ((1120, 820), (1180, 860)):
        window.resize(width, height)
        QApplication.processEvents()
        assert editor.oddball_every_n_spin.isVisible()
        assert editor.oddball_every_n_spin.isEnabled()
        label = editor.timing_form_layout.labelForField(editor.oddball_every_n_spin)
        assert label.text() == "Show an oddball every"
        assert label.contentsRect().width() >= label.fontMetrics().horizontalAdvance(label.text())
        table = window.setup_wizard_page.condition_timing_table
        frequency = table.shared_frequency_spin
        cadence = editor.oddball_every_n_spin
        frequency_rect = frequency.mapTo(table, frequency.rect().topLeft())
        cadence_rect = cadence.mapTo(table, cadence.rect().topLeft())
        assert frequency_rect.x() + frequency.width() < cadence_rect.x()
        assert frequency_rect.y() + frequency.height() == cadence_rect.y() + cadence.height()
        assert cadence_rect.y() + cadence.height() < table.table.geometry().top()
        assert cadence.width() >= cadence.fontMetrics().horizontalAdvance(
            f"{cadence.maximum()}{cadence.suffix()}",
        ) + 40
        frequency.setValue(5.0)
        assert table.discard_button.isEnabled()
        frequency.setFocus()
        qtbot.keyClick(frequency, Qt.Key.Key_Tab)
        assert cadence.hasFocus()
        qtbot.keyClick(cadence, Qt.Key.Key_Tab)
        assert table.discard_button.hasFocus()
        assert not hasattr(table, "condition_order_button")
        _assert_visible_children_within_parent(window.setup_wizard_page.experiment_step_surface)
        _assert_setup_wizard_vertical_scrolling_disabled(window.setup_wizard_page)
    editor.oddball_every_n_spin.setValue(4)
    assert document.project.settings.protocol.oddball_every_n == 4
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert reopened.project.settings.protocol.oddball_every_n == 4
    condition = reopened.get_condition(condition_id)
    assert reopened.get_stimulus_set(condition.base_stimulus_set_id).modality == modality


def test_contrast_modulation_background_guidance_fits_setup_minimum(
    monkeypatch,
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Contrast Background")
    guide = window.setup_wizard_page
    condition_id = guide._document.create_condition()
    guide._document.update_condition_timing_template(
        condition_id,
        DutyCycleMode.SINUSOIDAL,
    )

    window.resize(1120, 720)
    window.show_setup_wizard(step_key="display")
    editor = guide.runtime_settings_editor
    neutral_gray_index = editor.runtime_background_color_combo.findData("#808080")
    assert neutral_gray_index >= 0
    assert [
        editor.runtime_background_color_combo.itemText(index)
        for index in range(editor.runtime_background_color_combo.count())
    ] == ["Black", "Dark Gray", "Neutral Gray", "Custom…"]
    editor.runtime_background_color_combo.setCurrentIndex(neutral_gray_index)
    QApplication.processEvents()

    assert guide._document.project.settings.display.background_color == "#808080"
    assert editor.timing_report().duty_cycle_mode == DutyCycleMode.SINUSOIDAL
    note = editor.contrast_background_note_label
    assert note.isVisible()
    assert note.text() == "Contrast Modulation fades images to this background."
    required_note_height = note.fontMetrics().boundingRect(
        QRect(0, 0, max(1, note.contentsRect().width()), 1000),
        Qt.TextFlag.TextWordWrap,
        note.text(),
    ).height()
    assert note.contentsRect().height() >= required_note_height
    _assert_visible_children_within_parent(editor)

    combo = editor.runtime_background_color_combo
    colors = iter([QColor(), QColor("#12AB34"), QColor("#BD4567")])
    monkeypatch.setattr(QColorDialog, "getColor", lambda *_args: next(colors))
    combo.setCurrentIndex(combo.count() - 1)
    assert combo.currentData() == "#808080"
    assert guide._document.project.settings.display.background_color == "#808080"
    for expected in ("#12AB34", "#BD4567"):
        combo.setCurrentIndex(combo.count() - 1)
        QApplication.processEvents()
        assert combo.currentData() == expected
        assert combo.count() == 5
        assert guide._document.project.settings.display.background_color == expected
        _assert_visible_children_within_parent(editor)
    combo.setCurrentIndex(0)
    assert guide._document.project.settings.display.background_color == "#000000"


def test_fixation_limit_and_explicit_adjustment_fit_setup_minimum(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Fixation Limit Guidance")
    guide = window.setup_wizard_page
    condition_name = "Semantic Categories — High Familiarity and Low Visual Similarity Condition"
    condition_id = window.document.create_condition(name=condition_name)
    window.document.update_condition(
        condition_id, sequence_count=1, oddball_cycle_repeats_per_sequence=72
    )
    window.document.update_fixation_settings(
        target_count_mode="randomized", target_count_min=8, target_count_max=13,
        no_immediate_repeat_count=True,
    )
    window.show_setup_wizard(step_key="fixation")
    editor = guide.fixation_schedule_editor

    assert condition_name in editor.fixation_feasibility_label.toolTip()
    guidance = editor.fixation_feasibility_label.text()
    assert "Recommended maximum changes per condition: 7" in guidance
    assert editor.fixation_adjustment_label.isVisible()
    assert editor.apply_limit_button.isVisible()
    for width, height in ((1120, 720), (1180, 760)):
        window.resize(width, height)
        QApplication.processEvents()
        assert guide.shell.page_container.scroll_area.verticalScrollBar().maximum() == 0
        _assert_visible_children_within_parent(guide.fixation_step_surface)
        for label in (editor.fixation_feasibility_label, editor.fixation_adjustment_label):
            required = label.fontMetrics().boundingRect(
                QRect(0, 0, max(1, label.contentsRect().width()), 1000),
                Qt.TextFlag.TextWordWrap,
                label.text(),
            )
            assert label.contentsRect().height() >= required.height(), label.objectName()
    _assert_setup_wizard_vertical_scrolling_disabled(guide)


def test_setup_wizard_fpvs_rates_persist_and_report_exact_or_approximate_timing(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    measured_refresh = {"value": 143.92}
    windows_mode = {"numerator": 144, "denominator": 1, "signal": None}
    display_name = r"\\.\DISPLAY1"

    class _FakeEngine:
        def measure_refresh_hz(self, *, runtime_options=None) -> float:
            assert runtime_options == {
                "fullscreen": True, "display_index": None, "display_device_name": display_name,
            }
            return measured_refresh["value"]

    monkeypatch.setattr(
        "fpvs_studio.gui.runtime_settings_page.create_engine",
        lambda _engine_name: _FakeEngine(),
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.runtime_settings_page.ProgressTask",
        _ImmediateProgressTask,
    )
    monkeypatch.setattr(
        "fpvs_studio.runtime.display_refresh.query_primary_native_display_mode",
        lambda: NativeDisplayMode(
            platform_name="Windows",
            display_name=display_name,
            refresh_hz=windows_mode["numerator"] / windows_mode["denominator"],
            source_name="QueryDisplayConfig",
            exact_refresh=True,
            mode_reference=(
                f"{windows_mode['numerator']}/{windows_mode['denominator']}"
            ),
            signal_refresh_hz=windows_mode["signal"],
        ),
    )
    _, window = _open_created_project(controller, qtbot, tmp_path, "Configurable FPVS Timing")
    guide = window.setup_wizard_page
    window.show_setup_wizard(step_key="display")
    editor = guide.runtime_settings_editor

    editor.base_hz_spin.setValue(6.0)
    editor.oddball_every_n_spin.setValue(6)
    assert [
        editor.refresh_hz_combo.itemData(index) for index in range(editor.refresh_hz_combo.count())
    ] == [59.94, 60.0, 60.02, 100.0, 120.0, 144.0, 240.0]
    assert editor.refresh_is_verified() is False
    assert not editor.timing_status_label.isVisible()
    assert editor.timing_is_compatible()
    assert editor.timing_blocker() == ""
    messages = record_setup_validation_dialogs(monkeypatch)
    assert guide.setup_wizard_next_button.isEnabled()
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.image_size_step_surface
    assert messages == []
    guide.open_wizard(step_key="display", allow_step_jumps=True)

    editor.detect_refresh_button.click()
    QApplication.processEvents()

    protocol = window.document.project.settings.protocol
    assert protocol.base_hz == 6.0
    assert protocol.oddball_every_n == 6
    assert protocol.oddball_hz == 1.0
    assert editor.current_refresh_hz() == 144.0
    assert editor.refresh_is_verified() is True
    assert editor.timing_report().timing_is_exact is True
    assert "Windows mode 144.000 Hz (144/1)" in editor.timing_status_label.toolTip()
    assert "PsychoPy observed 143.920 Hz" in editor.timing_status_label.toolTip()
    assert "Display 1 verified at 144 Hz (measured 143.920 Hz)" in editor.timing_status_label.text()
    assert "24 frames/stimulus" in editor.timing_summary_label.text()
    assert "144 frames/oddball" in editor.timing_summary_label.text()
    assert "condition 146.0 s" in editor.timing_summary_label.text()
    assert guide.setup_wizard_next_button.isEnabled()

    editor._on_refresh_detection_succeeded(
        DisplayRefreshVerification(
            display_mode=NativeDisplayMode(
                platform_name="Linux",
                display_name="DP-2",
                refresh_hz=143.98,
                source_name="KScreen",
                exact_refresh=False,
            ),
            psychopy_measured_hz=143.92,
            approved_hz=144.0,
        )
    )
    QApplication.processEvents()
    assert "Linux mode 143.980 Hz (KScreen, DP-2)" in editor.timing_status_label.toolTip()
    assert guide.setup_wizard_next_button.isEnabled()

    editor.refresh_hz_combo.setCurrentIndex(editor.refresh_hz_combo.findData(59.94))
    QApplication.processEvents()
    assert editor.refresh_is_verified() is False
    assert guide.setup_wizard_next_button.isEnabled()
    messages.clear()
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert messages == []
    assert guide.step_stack.currentWidget() is guide.image_size_step_surface
    guide.open_wizard(step_key="display", allow_step_jumps=True)

    windows_mode.update({"numerator": 60_000, "denominator": 1_001})
    measured_refresh["value"] = 59.998
    editor.detect_refresh_button.click()
    QApplication.processEvents()

    report = editor.timing_report()
    assert report.compatible is True
    assert report.timing_is_exact is False
    assert report.realized_base_hz == pytest.approx(5.994)
    assert report.realized_oddball_hz == pytest.approx(0.999)
    assert editor.timing_status_label.isVisible()
    assert "Windows mode 59.940 Hz (60000/1001)" in editor.timing_status_label.toolTip()
    assert "PsychoPy observed 59.998 Hz" in editor.timing_status_label.toolTip()
    assert "whole-frame scheduling" in editor.timing_status_label.text()
    assert "dropped or late frames" in editor.timing_status_label.toolTip()
    assert guide.setup_wizard_next_button.isEnabled()

    windows_mode.update({"numerator": 60, "denominator": 1, "signal": 60.020425})
    measured_refresh["value"] = 60.018
    editor.detect_refresh_button.click()
    QApplication.processEvents()
    assert editor.refresh_is_verified()
    assert editor.current_refresh_hz() == 60.02
    assert editor.refresh_hz_combo.currentText() == "60.02 Hz"
    assert window.document.project.settings.display.preferred_refresh_hz == 60.02
    assert window.run_page.refresh_hz_combo.currentData() == 60.02
    status = editor.timing_status_label.text()
    assert "Display 1 verified at 60.02 Hz (measured 60.018 Hz)" in status
    assert "Toolbox uses a 60 Hz FFT basis" in editor.timing_status_label.text()
    assert editor.timing_status_label.property("statusState") == "warning"
    assert "Windows mode 60.000 Hz (60/1)" in editor.timing_status_label.toolTip()
    assert "Display signal 60.020 Hz" in editor.timing_status_label.toolTip()
    assert "PsychoPy observed 60.018 Hz" in editor.timing_status_label.toolTip()
    assert "36–38 ms in Studio timing tests" in editor.timing_status_label.toolTip()
    assert "6.002 Hz stream" in editor.timing_status_label.toolTip()
    assert editor.timing_report().realized_base_hz == pytest.approx(6.002)
    assert "condition 145.951 s" in editor.refresh_hz_combo.toolTip()
    assert guide.setup_wizard_next_button.isEnabled()

    for width, height in ((1120, 820), (1180, 860)):
        window.resize(width, height)
        QApplication.processEvents()
        assert guide.shell.page_container.scroll_area.verticalScrollBar().maximum() == 0
        assert guide.display_settings_card.width() <= guide.display_settings_card.maximumWidth()
        detect_button = editor.detect_refresh_button
        assert detect_button.width() >= detect_button.sizeHint().width()
        assert editor.refresh_hz_combo.width() >= (
            editor.refresh_hz_combo.fontMetrics().horizontalAdvance(
                editor.refresh_hz_combo.currentText(),
            ) + 32
        )
        qtbot.waitUntil(lambda: editor.height() >= editor.heightForWidth(editor.width()))
        _assert_visible_children_within_parent(editor)
        for label in (editor.refresh_verification_notice, editor.timing_status_label):
            required = label.fontMetrics().boundingRect(
                QRect(0, 0, max(1, label.contentsRect().width()), 1000),
                Qt.TextFlag.TextWordWrap,
                label.text(),
            )
            assert label.contentsRect().height() >= required.height(), label.objectName()

    editor.refresh_hz_combo.setCurrentIndex(editor.refresh_hz_combo.findData(60.0))
    assert window.document.project.settings.display.preferred_refresh_hz == 60.0
    assert not editor.refresh_is_verified()



@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
@pytest.mark.parametrize("mode", [
    "natural_width", "natural_height", "exact_box", "contain", "cover",
])
def test_image_size_groups_stimulus_and_display_calibration_without_clipping(
    qtbot, controller: StudioController, tmp_path: Path, background, mode,
):
    document, window = _open_created_project(controller, qtbot, tmp_path, "Image size grouping")
    guide = window.setup_wizard_page
    palette = guide.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    guide.setPalette(palette)
    window.resize(1120, 820)
    window.show_setup_wizard(step_key="image_size")
    QApplication.processEvents()
    editor = guide.image_display_size_editor
    editor.geometry_mode_combo.setCurrentIndex(editor.geometry_mode_combo.findData(mode))
    QApplication.processEvents()
    assert window.width() == 1120
    assert guide.image_size_step_surface.content.maximumWidth() == 1040
    assert editor.size_card.title_label.text() == "Stimulus size"
    assert editor.calibration_card.title_label.text() == "Display calibration"
    for form, fields in (
        (editor.form_layout, (editor.geometry_mode_combo, editor.width_degrees_spin,
         editor.height_degrees_spin)),
    ):
        for field in fields:
            label = form.labelForField(field)
            assert label.isVisible()
            assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
            if field is editor.geometry_mode_combo:
                option = QStyleOptionComboBox()
                option.initFrom(field)
                option.currentText = field.currentText()
                option.editable = field.isEditable()
                option.frame = field.hasFrame()
                contents = field.style().subControlRect(
                    QStyle.ComplexControl.CC_ComboBox, option,
                    QStyle.SubControl.SC_ComboBoxEditField, field,
                )
                assert contents.width() >= field.fontMetrics().horizontalAdvance(
                    field.currentText(),
                )
            else:
                assert field.width() <= 220
            assert label.mapTo(editor, label.rect().bottomLeft()).y() < (
                field.mapTo(editor, field.rect().topLeft()).y()
            )
    assert editor.preview_value_label.alignment() & Qt.AlignmentFlag.AlignLeft
    assert editor.presentation_summary_label.alignment() & Qt.AlignmentFlag.AlignLeft
    if mode == "natural_width":
        assert editor.presentation_summary_label.text() == "Natural aspect, 5 deg wide"
        defaults = document.project.settings.presentation.defaults
        document.update_presentation_settings(
            defaults=defaults.model_copy(update={"transform": StimulusTransform.ROT180}),
        )
        QApplication.processEvents()
        assert editor.presentation_summary_label.text() == (
            "Natural aspect, 5 deg wide · rotate 180 degrees"
        )
    assert not editor.calibration_card.isVisible()
    window.show_setup_wizard(step_key="display_session")
    guide.display_calibration_button.click()
    QApplication.processEvents()
    assert editor.calibration_card.isVisible()
    assert editor.use_current_resolution_checkbox.isVisible()
    assert guide.display_settings_card.isAncestorOf(editor.calibration_card)
    _assert_visible_children_within_parent(editor.calibration_card)
    assert guide.step_stack.currentWidget() is guide.display_session_step_surface
    guide.display_calibration_button.click()
    assert not editor.calibration_card.isVisible()
    window.show_setup_wizard(step_key="image_size")
    QApplication.processEvents()
    for control in (editor.width_degrees_spin, editor.height_degrees_spin):
        if not control.isEnabled():
            assert control.value() == control.minimum()
            assert control.specialValueText() == "From image"
            assert control.text() == "From image"
    for button in (editor.full_screen_preview_button, editor.configure_presentation_button):
        assert button.width() >= button.sizeHint().width()
    _assert_visible_children_within_parent(guide.image_size_step_surface)
    _assert_setup_wizard_vertical_scrolling_disabled(guide)


def test_setup_wizard_blocks_impossible_sub_frame_base_rate(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Invalid FPVS Timing")
    guide = window.setup_wizard_page
    window.show_setup_wizard(step_key="display")
    editor = guide.runtime_settings_editor

    editor.refresh_hz_combo.setCurrentIndex(editor.refresh_hz_combo.findData(60.0))
    window.document.update_protocol_settings(base_hz=120.0)
    QApplication.processEvents()

    assert editor.timing_is_compatible() is False
    assert "at least one display frame" in editor.timing_status_label.text()
    messages = record_setup_validation_dialogs(monkeypatch)
    assert guide.setup_wizard_next_button.isEnabled()
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert messages == [("Complete this setup step", editor.timing_blocker())]
    assert guide.step_stack.currentWidget() is guide.display_session_step_surface


def test_setup_wizard_refresh_detection_failure_is_actionable(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    class _FailingEngine:
        def measure_refresh_hz(self, *, runtime_options=None) -> float:
            raise RuntimeError("AttributeError: 'NoneType' object has no attribute 'refresh_hz'")

    monkeypatch.setattr(
        "fpvs_studio.gui.runtime_settings_page.create_engine",
        lambda _engine_name: _FailingEngine(),
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.runtime_settings_page.ProgressTask",
        _ImmediateProgressTask,
    )
    monkeypatch.setattr(
        "fpvs_studio.runtime.display_refresh.query_primary_native_display_mode",
        lambda: NativeDisplayMode(
            platform_name="Windows",
            display_name=r"\\.\DISPLAY1",
            refresh_hz=60.0,
            source_name="QueryDisplayConfig",
            exact_refresh=True,
            mode_reference="60/1",
        ),
    )
    _, window = _open_created_project(controller, qtbot, tmp_path, "Refresh Detection Error")
    guide = window.setup_wizard_page
    window.show_setup_wizard(step_key="display")
    editor = guide.runtime_settings_editor

    editor.detect_refresh_button.click()
    QApplication.processEvents()

    assert editor.refresh_is_verified() is False
    assert "AttributeError" not in editor.timing_status_label.text()
    assert "refresh_hz" not in editor.timing_status_label.text()
    assert "AttributeError" in editor.timing_status_label.toolTip()
    assert editor.timing_is_compatible()
    assert editor.timing_blocker() == ""
    messages = record_setup_validation_dialogs(monkeypatch)
    assert guide.setup_wizard_next_button.isEnabled()
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert messages == []
    assert guide.step_stack.currentWidget() is guide.image_size_step_surface
    guide.open_wizard(step_key="display", allow_step_jumps=True)
    window.resize(1120, 820)
    QApplication.processEvents()
    assert guide.shell.page_container.scroll_area.verticalScrollBar().maximum() == 0
    _assert_visible_children_within_parent(editor)


def test_setup_wizard_refresh_detection_busy_state_disables_controls(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    class _DeferredProgressTask(QObject):
        succeeded = Signal(object)
        failed = Signal(object)
        finished = Signal()
        active: _DeferredProgressTask | None = None

        def __init__(self, *, parent_widget, label, callback, **_kwargs) -> None:
            super().__init__(parent_widget)
            self.callback = callback
            self.label = label

        def start(self) -> None:
            _DeferredProgressTask.active = self

    monkeypatch.setattr(
        "fpvs_studio.gui.runtime_settings_page.ProgressTask",
        _DeferredProgressTask,
    )
    _, window = _open_created_project(controller, qtbot, tmp_path, "Refresh Detection Busy")
    guide = window.setup_wizard_page
    window.show_setup_wizard(step_key="display")
    editor = guide.runtime_settings_editor

    editor.detect_refresh_button.click()
    QApplication.processEvents()

    assert _DeferredProgressTask.active is not None
    assert editor.detect_refresh_button.isEnabled() is False
    assert editor.refresh_hz_combo.isEnabled() is False
    assert "Checking display timing" in editor.timing_status_label.text()
    assert guide.setup_wizard_next_button.isEnabled() is False
    assert not guide.setup_wizard_back_button.isEnabled()
    assert not guide.setup_wizard_return_home_button.isEnabled()
    assert not guide.flush_pending_edits()
    guide._go_back()
    assert guide.step_stack.currentWidget() is guide.display_session_step_surface

    _DeferredProgressTask.active.succeeded.emit(_refresh_verification(60, 1, 60.0, 60.0))
    _DeferredProgressTask.active.finished.emit()
    QApplication.processEvents()

    assert editor.refresh_is_verified() is True
    assert editor.detect_refresh_button.isEnabled()
    assert editor.refresh_hz_combo.isEnabled()
    assert guide.setup_wizard_back_button.isEnabled()


def test_setup_wizard_experiment_image_size_controls_update_preview_and_review(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Image Size Guided")
    guide = window.setup_wizard_page
    window.main_stack.setCurrentWidget(guide)
    guide.open_wizard(step_key="image_size")
    editor = guide.image_display_size_editor
    preview_captures: dict[str, object] = {}

    class _FakePreviewDialog:
        def __init__(self, document, parent=None) -> None:
            preview_captures["document"] = document
            preview_captures["parent"] = parent

        def setGeometry(self, geometry) -> None:  # noqa: N802
            preview_captures["geometry"] = geometry

        def windowState(self):  # noqa: N802
            return Qt.WindowState.WindowNoState

        def setWindowState(self, state) -> None:  # noqa: N802
            preview_captures["state"] = state

        def exec(self) -> int:
            preview_captures["exec_count"] = int(preview_captures.get("exec_count", 0)) + 1
            return 1

    monkeypatch.setattr(
        "fpvs_studio.gui.runtime_settings_page.ImageSizePreviewDialog",
        _FakePreviewDialog,
    )

    assert editor.width_degrees_spin.value() == pytest.approx(5.0, abs=0.01)
    assert editor.viewing_distance_spin.value() == pytest.approx(80.0, abs=0.01)
    assert editor.screen_width_spin.value() == pytest.approx(52.0, abs=0.01)
    image_size_labels = "\n".join(label.text() for label in editor.findChildren(QLabel))
    assert "Image width (deg)" in image_size_labels
    assert "Image height (deg)" in image_size_labels
    assert "Image sizing" in image_size_labels
    assert editor.geometry_mode_combo.currentData() == "natural_width"
    assert not editor.height_degrees_spin.isEnabled()
    assert "Viewing distance (cm)" not in image_size_labels
    assert "Screen width (cm)" not in image_size_labels
    assert "Resolution width (px)" not in image_size_labels
    assert "Resolution height (px)" not in image_size_labels
    original_preview_text = editor.preview_value_label.text()

    editor.width_degrees_spin.setValue(6.5)
    editor.viewing_distance_spin.setValue(75.0)
    editor.screen_width_spin.setValue(60.0)
    editor.screen_width_px_spin.setValue(1920)
    editor.screen_height_px_spin.setValue(1080)
    QApplication.processEvents()

    display = window.document.project.settings.display
    assert display.stimulus_width_degrees == pytest.approx(6.5, abs=0.01)
    assert display.viewing_distance_cm == pytest.approx(75.0, abs=0.01)
    assert display.screen_width_cm == pytest.approx(60.0, abs=0.01)
    assert display.screen_width_px == 1920
    assert display.screen_height_px == 1080
    assert display.use_current_screen_resolution is False
    assert editor.preview_value_label.text() != original_preview_text
    assert "cm wide" in editor.preview_value_label.text()
    assert "1920 px-wide display" in editor.preview_value_label.text()
    editor.full_screen_preview_button.click()
    assert preview_captures["document"] is window.document
    assert preview_captures["parent"] is editor
    assert preview_captures["exec_count"] == 1
    assert preview_captures["state"] & Qt.WindowState.WindowFullScreen

    guide.open_wizard(step_key="review")
    guide.review_pane.tabs.setCurrentIndex(1)
    labels = guide.review_checklist_container.findChildren(QLabel)
    review_labels = {label.text() for label in labels}
    assert "Natural aspect, 6.5 deg wide" in review_labels
    assert "Viewing distance: 75 cm · 1920 × 1080 px" in review_labels
    next_bottom = guide.setup_wizard_next_button.mapTo(
        guide,
        QPoint(0, guide.setup_wizard_next_button.height()),
    ).y()
    back_bottom = guide.setup_wizard_back_button.mapTo(
        guide,
        QPoint(0, guide.setup_wizard_back_button.height()),
    ).y()
    assert next_bottom <= guide.height()
    assert back_bottom <= guide.height()

    guide.open_wizard(step_key="fixation")
    assert guide.step_stack.currentWidget() is guide.fixation_step_surface
    assert guide.fixation_step_surface.content is guide.fixation_schedule_editor
    assert guide.findChild(QPushButton, "setup_wizard_advanced_button") is None
    _assert_setup_wizard_vertical_scrolling_disabled(guide)
    assert guide.shell.title_label.text() == "Fixation"
    assert guide.step_workspace.property("launchSurfaceFrame") is None
    assert guide.step_count_label.isVisible()
    assert not hasattr(guide.fixation_schedule_editor.fixation_panel, "title_label")
    assert guide.fixation_schedule_editor.fixation_panel.objectName() == "fixation_settings_panel"
    assert not guide.fixation_schedule_editor.fixation_enabled_checkbox.isVisible()
    assert not guide.fixation_schedule_editor.fixation_accuracy_checkbox.isVisible()
    assert guide.fixation_schedule_editor.preview_card is None
    assert guide.fixation_schedule_editor.preview_panel is None
    guide.fixation_schedule_editor.fixation_enabled_checkbox.setChecked(True)
    QApplication.processEvents()
    feasibility_card = guide.fixation_schedule_editor.findChild(
        QWidget,
        "fixation_feasibility_card",
    )
    assert feasibility_card is not None
    assert feasibility_card.maximumHeight() > 42
    assert (
        len(
            [
                widget
                for widget in guide.fixation_schedule_editor.findChildren(QWidget)
                if widget.property("fixationSettingsSection") == "true" and widget.isVisible()
            ]
        )
        == 2
    )
    label_text = "\n".join(
        label.text()
        for label in guide.fixation_schedule_editor.findChildren(QLabel)
        if label.isVisible()
    )
    assert "Fixation Cross" not in label_text
    assert "Behavior" in label_text
    assert "Timing" in label_text
    assert "Response" not in label_text
    assert "Appearance" not in label_text
    assert (guide.fixation_schedule_editor.fixation_behavior_panel.geometry().top()
            == guide.fixation_schedule_editor.fixation_timing_panel.geometry().top())
    _assert_visible_children_within_parent(guide.fixation_step_surface)

    guide.open_wizard(step_key="response")
    assert guide.step_stack.currentWidget() is guide.response_step_surface
    assert guide.response_step_surface.content is guide.fixation_response_editor
    assert guide.response_step_surface.content.maximumWidth() == 1040
    guide.fixation_response_editor.fixation_accuracy_checkbox.setChecked(True)
    QApplication.processEvents()
    assert not guide.fixation_response_editor.fixation_enabled_checkbox.isVisible()
    assert guide.fixation_response_editor.fixation_accuracy_checkbox.isVisible()
    assert not hasattr(guide.fixation_response_editor.fixation_panel, "title_label")
    assert guide.fixation_response_editor.preview_card is None
    assert guide.fixation_response_editor.preview_panel is not None
    assert guide.fixation_response_editor.preview_widget is not None
    assert guide.fixation_response_editor.preview_widget.height() >= (
        guide.fixation_response_editor.preview_widget.minimumHeight()
    )
    assert guide.findChild(QWidget, "fixation_cross_preview_card") is None
    assert guide.fixation_response_editor.preview_panel.property("fixationPreviewPanel") == "true"
    assert (
        len(
            [
                widget
                for widget in guide.fixation_response_editor.findChildren(QWidget)
                if widget.property("fixationSettingsSection") == "true" and widget.isVisible()
            ]
        )
        == 2
    )
    label_text = "\n".join(
        label.text()
        for label in guide.fixation_response_editor.findChildren(QLabel)
        if label.isVisible()
    )
    assert "Behavior" not in label_text
    assert "Timing" not in label_text
    assert "Response" in label_text
    assert "Fixation Cross Appearance" in label_text
    assert "Preview" in label_text
    assert "Response and Appearance" not in label_text
    assert "Color-change task, response, and cross appearance." not in label_text
    response_editor = guide.fixation_response_editor
    panels = (response_editor.fixation_response_panel,
              response_editor.fixation_appearance_panel, response_editor.preview_panel)
    origins = [panel.mapTo(response_editor, QPoint(0, 0)) for panel in panels]
    assert origins[0].y() == origins[2].y()
    assert origins[0].x() == origins[1].x()
    assert origins[0].y() + panels[0].height() < origins[1].y()
    assert origins[1].x() + panels[1].width() < origins[2].x()
    assert panels[2].height() >= panels[0].height() + panels[1].height()
    _assert_visible_children_within_parent(guide.response_step_surface)
    assert guide.fixation_response_editor.fixation_accuracy_checkbox.parentWidget() is (
        guide.fixation_response_editor.fixation_response_group
    )
    assert (
        guide.fixation_response_editor.findChild(QWidget, "fixation_response_key_row") is not None
    )
    section_titles = [
        label
        for label in guide.fixation_response_editor.findChildren(QLabel)
        if label.property("fixationSettingsSectionTitle") == "true" and label.isVisible()
    ]
    assert {label.text() for label in section_titles} == {
        "Response",
        "Fixation Cross Appearance",
    }
    assert all(label.alignment() & Qt.AlignmentFlag.AlignLeft for label in section_titles)
    title_offsets = {
        label.mapTo(label.parentWidget(), QPoint(0, 0)).y() for label in section_titles
    }
    assert len(title_offsets) == 1

    preview = guide.fixation_response_editor.preview_widget
    fixation = window.document.project.settings.fixation_task
    assert fixation.cross_size_px == 27
    assert fixation.line_width_px == 2
    assert preview.preview_state() == (
        "#000000",
        str(fixation.base_color),
        str(fixation.target_color),
        fixation.cross_size_px,
        fixation.line_width_px,
    )
    base_color_combo = guide.fixation_response_editor.base_color_combo
    target_color_combo = guide.fixation_response_editor.target_color_combo
    assert base_color_combo.findData("#0000FF") >= 0
    assert base_color_combo.findData("#FFFFFF") >= 0
    assert target_color_combo.findData("#FF0000") >= 0
    assert base_color_combo.toolTip()
    assert target_color_combo.toolTip()
    base_color_combo.setCurrentIndex(base_color_combo.findData("#FFFFFF"))
    guide.fixation_response_editor.cross_size_spin.setValue(72)
    guide.fixation_response_editor.line_width_spin.setValue(6)
    QApplication.processEvents()
    assert preview.preview_state() == ("#000000", "#FFFFFF", "#FF0000", 72, 6)

    for width, height in ((1120, 720), (1180, 760)):
        window.resize(width, height)
        QApplication.processEvents()
        fixation_page = guide.response_step_surface
        fixation_panel = guide.fixation_response_editor.fixation_panel
        preview_panel = guide.fixation_response_editor.preview_panel
        assert preview_panel is not None
        assert guide.shell.page_container.scroll_area.horizontalScrollBar().maximum() == 0
        fixation_right = fixation_panel.mapTo(
            fixation_page,
            QPoint(fixation_panel.width(), 0),
        ).x()
        preview_right = preview_panel.mapTo(
            fixation_panel,
            QPoint(preview_panel.width(), 0),
        ).x()
        assert fixation_right <= fixation_page.width()
        assert preview_right <= fixation_panel.width()


@pytest.mark.parametrize("surface", ["editor", "preview"])
@pytest.mark.parametrize("height_constrained", [False, True])
def test_image_size_calibration_preserves_geometry_and_recovers_from_failed_edits(
    qtbot, controller, tmp_path, monkeypatch, surface, height_constrained,
):
    document, window = _open_created_project(
        controller, qtbot, tmp_path, "Image Size Calibration With Precise Authored Geometry",
    )
    geometry = ImageGeometrySettings(
        mode=(
            ImageGeometryMode.NATURAL_ASPECT if height_constrained else ImageGeometryMode.EXACT_BOX
        ),
        width_degrees=None if height_constrained else 5.125,
        height_degrees=6.25,
    )
    document.set_project_presentation(ProjectPresentationSettings(
        defaults=StimulusPresentationDefaults(image_geometry=geometry),
    ))
    window.show_setup_wizard(step_key="image_size")
    window.resize(1120, 820)
    window.show()
    editor = window.setup_wizard_page.image_display_size_editor
    if surface == "preview":
        controls = ImageSizePreviewDialog(document, window)
        qtbot.addWidget(controls)
        controls.resize(1120, 820)
        controls.show()
    else:
        controls = editor
    QApplication.processEvents()
    _assert_visible_children_within_parent(controls)
    assert controls.width_degrees_spin.isEnabled() is not height_constrained
    assert controls.height_degrees_spin.isEnabled()
    assert controls.geometry_mode_combo.currentData() == (
        "natural_height" if height_constrained else "exact_box"
    )
    prefix = "preview_" if surface == "preview" else ""
    assert controls.width_degrees_spin.objectName() == f"{prefix}stimulus_width_degrees_spin"
    assert controls.height_degrees_spin.objectName() == f"{prefix}stimulus_height_degrees_spin"

    if not height_constrained:
        assert controls.width_degrees_spin.value() == 5.125
    assert controls.height_degrees_spin.value() == 6.25
    # Calibration must retain both precise authored axes and the chosen fit policy.
    controls.viewing_distance_spin.setValue(78.0)
    controls.screen_width_spin.setValue(60.25)
    controls.screen_width_px_spin.setValue(1600)
    controls.screen_height_px_spin.setValue(900)
    controls.use_current_resolution_checkbox.setChecked(True)
    QApplication.processEvents()
    assert document.project.settings.presentation.defaults.image_geometry == geometry
    display = document.project.settings.display
    assert display.viewing_distance_cm == 78.0
    assert display.screen_width_cm == 60.25
    assert display.screen_width_px == 1600
    assert display.screen_height_px == 900
    assert display.use_current_screen_resolution is True
    assert not controls.screen_width_px_spin.isEnabled()
    assert not controls.screen_height_px_spin.isEnabled()
    controls.use_current_resolution_checkbox.setChecked(False)
    assert controls.screen_width_px_spin.isEnabled()
    assert controls.screen_height_px_spin.isEnabled()

    if not height_constrained:
        controls.height_degrees_spin.setValue(6.5)
        assert document.project.settings.presentation.defaults.image_geometry.width_degrees == 5.125
        controls.width_degrees_spin.setValue(7.5)
        assert document.project.settings.display.stimulus_width_degrees == 7.5
        updated = document.project.settings.presentation.defaults.image_geometry
        assert updated.width_degrees == 7.5
        assert updated.height_degrees == 6.5
        assert updated.mode == ImageGeometryMode.EXACT_BOX
        assert editor.width_degrees_spin.value() == 7.5
        assert editor.height_degrees_spin.value() == 6.5
    else:
        controls.height_degrees_spin.setValue(7.5)
        updated = document.project.settings.presentation.defaults.image_geometry
        assert updated.width_degrees is None
        assert updated.height_degrees == 7.5
        assert updated.mode == ImageGeometryMode.NATURAL_ASPECT
        assert not editor.full_screen_preview_button.isEnabled()

    errors = []
    before_failure = document.project.model_copy(deep=True)

    def reject_update(**updates):
        raise ValueError("Calibration rejected")

    monkeypatch.setattr(document, "update_display_settings", reject_update)
    monkeypatch.setattr(
        "fpvs_studio.gui.runtime_settings_page._show_error_dialog",
        lambda parent, title, error: errors.append((parent, title, str(error))),
    )
    controls.viewing_distance_spin.setValue(90.0)
    QApplication.processEvents()
    assert errors == [(controls, "Image Size Error", "Calibration rejected")]
    assert document.project == before_failure
    assert controls.viewing_distance_spin.value() == 78.0
    _assert_visible_children_within_parent(controls)


def test_full_screen_image_size_preview_edits_sync_with_experiment_page(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Image Size Preview Edit")
    guide = window.setup_wizard_page
    guide.open_wizard(step_key="image_size")
    editor = guide.image_display_size_editor
    dialog = ImageSizePreviewDialog(window.document, editor)
    qtbot.addWidget(dialog)

    modal_labels = "\n".join(label.text() for label in dialog.findChildren(QLabel))
    assert "Image width (deg)" in modal_labels
    assert "Image height (deg)" in modal_labels
    assert "Image sizing" in modal_labels
    assert "Viewing distance (cm)" in modal_labels
    assert "Screen width (cm)" in modal_labels
    assert "Resolution width (px)" in modal_labels
    assert "Resolution height (px)" in modal_labels
    assert dialog.exit_button.text() == "Exit Preview"
    original_readout = dialog.preview_value_label.text()

    dialog.width_degrees_spin.setValue(10.0)
    dialog.viewing_distance_spin.setValue(100.0)
    dialog.screen_width_spin.setValue(60.0)
    dialog.screen_width_px_spin.setValue(1920)
    dialog.screen_height_px_spin.setValue(1080)
    QApplication.processEvents()

    display = window.document.project.settings.display
    assert display.stimulus_width_degrees == pytest.approx(10.0, abs=0.01)
    assert display.viewing_distance_cm == pytest.approx(100.0, abs=0.01)
    assert display.screen_width_cm == pytest.approx(60.0, abs=0.01)
    assert display.screen_width_px == 1920
    assert display.screen_height_px == 1080
    assert display.use_current_screen_resolution is False
    assert editor.width_degrees_spin.value() == pytest.approx(10.0, abs=0.01)
    assert editor.viewing_distance_spin.value() == pytest.approx(100.0, abs=0.01)
    assert editor.screen_width_spin.value() == pytest.approx(60.0, abs=0.01)
    assert editor.screen_width_px_spin.value() == 1920
    assert editor.screen_height_px_spin.value() == 1080
    assert dialog.preview_value_label.text() != original_readout
    assert "10 deg at 100.0 cm" in dialog.preview_value_label.text()
    assert "= 17.5 cm" in dialog.preview_value_label.text()

    dialog.use_current_resolution_checkbox.setChecked(True)
    QApplication.processEvents()
    assert window.document.project.settings.display.use_current_screen_resolution is True
    assert not dialog.screen_width_px_spin.isEnabled()
    assert not editor.screen_width_px_spin.isEnabled()


@pytest.mark.parametrize("surface", ["editor", "preview"])
@pytest.mark.parametrize("mode", [
    "natural_width", "natural_height", "exact_box", "contain", "cover",
])
def test_image_sizing_modes_and_axes_persist_without_changing_other_presentation(
    qtbot, controller, tmp_path, surface, mode,
):
    document, window = _open_created_project(controller, qtbot, tmp_path, "Independent image FOV")
    condition_id = document.create_condition(name="Condition with independent image overrides")
    override = ConditionPresentationSettings(common=StimulusPresentationOverride(
        transform=StimulusTransform.MIRROR_HORIZONTAL,
        image_geometry=ImageGeometrySettings(
            mode=ImageGeometryMode.EXACT_BOX, width_degrees=2.25, height_degrees=3.75,
        ),
    ))
    document.set_condition_presentation(condition_id, override)
    presentation = ProjectPresentationSettings(
        pre_stream_fixation_seconds=3.5,
        defaults=StimulusPresentationDefaults(
            image_geometry=ImageGeometrySettings(width_degrees=5.125),
            transform=StimulusTransform.MIRROR_VERTICAL,
            text_height=TextHeightScheduleSettings(values=[1.375]),
            text_color="#F0E68C", text_position=TextPositionSettings(x=0.25, y=-0.5),
        ),
    )
    document.set_project_presentation(presentation)
    window.show_setup_wizard(step_key="image_size")
    window.resize(1120, 820)
    window.show()
    editor = window.setup_wizard_page.image_display_size_editor
    preview = ImageSizePreviewDialog(document, window)
    qtbot.addWidget(preview)
    controls = preview if surface == "preview" else editor
    if surface == "preview":
        preview.resize(1120, 820)
        preview.show()
    controls.geometry_mode_combo.setCurrentIndex(controls.geometry_mode_combo.findData(mode))
    QApplication.processEvents()
    geometry = document.project.settings.presentation.defaults.image_geometry
    assert geometry.width_degrees == (None if mode == "natural_height" else 5.125)
    assert geometry.height_degrees == (None if mode == "natural_width" else 5.125)
    assert controls.width_degrees_spin.isEnabled() is (mode != "natural_height")
    assert controls.height_degrees_spin.isEnabled() is (mode != "natural_width")
    if mode != "natural_width":
        controls.height_degrees_spin.setValue(6.5)
        # Editing one axis must retain the other axis's precise authored value.
        assert document.project.settings.presentation.defaults.image_geometry.width_degrees == (
            None if mode == "natural_height" else 5.125
        )
    if mode != "natural_height":
        controls.width_degrees_spin.setValue(7.5)
        assert document.project.settings.display.stimulus_width_degrees == 7.5
    expected = ImageGeometrySettings(
        mode=ImageGeometryMode.NATURAL_ASPECT if mode.startswith("natural_") else mode,
        width_degrees=None if mode == "natural_height" else 7.5,
        height_degrees=None if mode == "natural_width" else 6.5,
    )
    controls.viewing_distance_spin.setValue(81.5)
    QApplication.processEvents()
    assert document.project.settings.presentation.defaults.image_geometry == expected
    for peer in (editor, preview):
        assert peer.geometry_mode_combo.currentData() == mode
        assert peer.width_degrees_spin.isEnabled() is (mode != "natural_height")
        assert peer.height_degrees_spin.isEnabled() is (mode != "natural_width")
        for control in (peer.width_degrees_spin, peer.height_degrees_spin):
            if not control.isEnabled():
                assert control.value() == control.minimum()
                assert control.specialValueText() == "From image"
                assert control.text() == "From image"
        if expected.height_degrees is not None:
            assert peer.height_degrees_spin.value() == expected.height_degrees
    unchanged_defaults = presentation.defaults.model_copy(update={"image_geometry": expected})
    assert document.project.settings.presentation.defaults == unchanged_defaults
    assert document.project.settings.presentation.pre_stream_fixation_seconds == 3.5
    assert document.project.conditions[0].presentation == override
    _assert_visible_children_within_parent(controls)
    if surface == "preview":
        assert preview.size().toTuple() == (1120, 820)
        combo = preview.geometry_mode_combo
        option = QStyleOptionComboBox()
        option.initFrom(combo)
        option.currentText = combo.currentText()
        option.editable = combo.isEditable()
        option.frame = combo.hasFrame()
        contents = combo.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option,
            QStyle.SubControl.SC_ComboBoxEditField, combo,
        )
        assert contents.width() >= combo.fontMetrics().horizontalAdvance(combo.currentText())
        label = preview.preview_value_label
        assert label.isVisible() and label.wordWrap()
        required = label.fontMetrics().boundingRect(
            QRect(0, 0, max(1, label.contentsRect().width()), 10000),
            Qt.TextFlag.TextWordWrap, label.text(),
        )
        assert label.contentsRect().height() >= required.height()
    document.save()
    reopened_document = ProjectDocument(
        project_root=document.project_root, project=load_project_file(document.project_file_path),
    )
    reopened = ImageDisplaySizeEditor(reopened_document)
    qtbot.addWidget(reopened)
    assert reopened.geometry_mode_combo.currentData() == mode
    assert reopened_document.project.settings.presentation == document.project.settings.presentation
    assert reopened_document.project.conditions[0].presentation == override


@pytest.mark.parametrize("surface", ["editor", "preview"])
def test_changing_height_natural_to_box_preserves_precise_height_and_seeds_width(
    qtbot, controller, tmp_path, surface,
):
    document, window = _open_created_project(controller, qtbot, tmp_path, "Height to image box")
    document.set_project_presentation(ProjectPresentationSettings(
        defaults=StimulusPresentationDefaults(image_geometry=ImageGeometrySettings(
            width_degrees=None, height_degrees=6.375,
        )),
    ))
    window.show_setup_wizard(step_key="image_size")
    controls = window.setup_wizard_page.image_display_size_editor
    if surface == "preview":
        controls = ImageSizePreviewDialog(document, window)
        qtbot.addWidget(controls)
    controls.geometry_mode_combo.setCurrentIndex(controls.geometry_mode_combo.findData("exact_box"))
    assert document.project.settings.presentation.defaults.image_geometry == ImageGeometrySettings(
        mode=ImageGeometryMode.EXACT_BOX, width_degrees=6.375, height_degrees=6.375,
    )
    assert document.project.settings.display.stimulus_width_degrees == 6.375


@pytest.mark.parametrize("surface", ["editor", "preview"])
@pytest.mark.parametrize("failure", ["zero_height", "mode_save"])
def test_image_sizing_rejected_changes_restore_controls_and_saved_geometry(
    qtbot, controller, tmp_path, monkeypatch, surface, failure,
):
    document, window = _open_created_project(controller, qtbot, tmp_path, "Image geometry recovery")
    document.set_project_presentation(ProjectPresentationSettings(
        defaults=StimulusPresentationDefaults(image_geometry=ImageGeometrySettings(
            mode=ImageGeometryMode.EXACT_BOX, width_degrees=5.125, height_degrees=6.375,
        )),
    ))
    window.show_setup_wizard(step_key="image_size")
    controls = window.setup_wizard_page.image_display_size_editor
    if surface == "preview":
        controls = ImageSizePreviewDialog(document, window)
        qtbot.addWidget(controls)
    before = document.project.model_copy(deep=True)
    errors = []
    monkeypatch.setattr(
        runtime_settings_page, "_show_error_dialog",
        lambda parent, title, error: errors.append((parent, title, str(error))),
    )
    if failure == "mode_save":
        def reject_presentation(_presentation):
            raise ValueError("Presentation rejected")

        monkeypatch.setattr(document, "set_project_presentation", reject_presentation)
        controls.geometry_mode_combo.setCurrentIndex(
            controls.geometry_mode_combo.findData("natural_height"),
        )
    else:
        controls.height_degrees_spin.setValue(0)
    QApplication.processEvents()
    assert len(errors) == 1
    assert errors[0][:2] == (controls, "Image Size Error")
    assert document.project == before
    assert controls.geometry_mode_combo.currentData() == "exact_box"
    assert controls.width_degrees_spin.value() == 5.125
    assert controls.height_degrees_spin.value() == 6.375


@pytest.mark.parametrize("dark", [False, True])
def test_timing_labels_are_grouped_and_design_recap_is_not_visible(
    qtbot, controller, tmp_path, dark, monkeypatch,
):
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QFormLayout

    from fpvs_studio.core.enums import ExperimentCategory

    document = controller.create_project(
        parent_dir=tmp_path, project_name="Timing hierarchy",
        experiment_category=ExperimentCategory.ATTENTIONAL_BLINK,
    )
    window = controller.main_window
    qtbot.addWidget(window)
    palette = QPalette(window.palette())
    palette.setColor(QPalette.ColorRole.Window, QColor("#202124" if dark else "#f4f7fb"))
    window.setPalette(palette)
    # Geometry needs one locally themed tree; global palette propagation is covered separately.
    window.setStyleSheet(studio_theme_stylesheet(palette))
    window.resize(1120, 820)
    window.show_setup_wizard(step_key="display")
    guide = window.setup_wizard_page
    guide.open_wizard(step_key="display", allow_step_jumps=True)
    window.show()
    QApplication.processEvents()
    editor = guide.runtime_settings_editor
    assert editor.form_layout.rowWrapPolicy() == QFormLayout.RowWrapPolicy.WrapAllRows
    assert editor.timing_summary_label.isHidden()
    assert guide.display_settings_card.title_label.isVisible()
    assert guide.display_settings_card.title_label.text() == "Display"
    assert guide.session_structure_editor.isVisible()
    subtitle = guide.display_settings_card.subtitle_label
    assert subtitle is None or not subtitle.isVisible()
    assert not editor.timing_status_label.isVisible()
    assert editor.timing_is_compatible()
    assert not any(
        label.isVisible() and label.text().startswith("To continue:")
        for label in guide.findChildren(QLabel)
    )
    assert "SOAs" in editor.refresh_hz_combo.toolTip()
    timing_index = guide._step_index_for_key("experiment")
    assert guide.progress_step_labels[timing_index].text() == "Timing"
    session = guide.session_structure_editor
    assert not guide.condition_timing_table.isVisible()
    for field in (editor.refresh_hz_combo.parentWidget(),
                  editor.runtime_background_color_combo):
        label = editor.form_layout.labelForField(field)
        label_bottom = label.mapTo(editor, label.rect().bottomLeft())
        field_top = field.mapTo(editor, field.rect().topLeft())
        assert field_top.y() > label_bottom.y()
        assert field_top.y() - label_bottom.y() <= 16
        assert field_top.x() == label_bottom.x()
    _assert_visible_children_within_parent(guide.display_session_step_surface)

    guide.open_wizard(step_key="session", allow_step_jumps=True)
    QApplication.processEvents()
    assert guide.step_stack.currentWidget() is guide.display_session_step_surface
    assert editor.isVisible()
    assert guide.session_settings_card.title_label.isVisible()
    assert session.isVisible()
    assert not session.randomization_editor.isVisible()
    assert not session.presentation_total_label.isVisible()
    assert session.block_count_spin.isVisible()
    editor.runtime_background_color_combo.setFocus()
    qtbot.keyClick(editor.runtime_background_color_combo, Qt.Key.Key_Tab)
    assert guide.display_calibration_button.hasFocus()
    assert session.session_layout.rowWrapPolicy() == QFormLayout.RowWrapPolicy.WrapAllRows
    assert session.block_count_spin.width() == 240
    label = session.session_layout.labelForField(session.block_count_spin)
    assert label.text() == "Bursts per SOA"
    assert label.mapTo(session, label.rect().bottomLeft()).y() < (
        session.block_count_spin.mapTo(session, session.block_count_spin.rect().topLeft()).y()
    )
    _assert_visible_children_within_parent(guide.display_session_step_surface)
    guide.open_wizard(step_key="display", allow_step_jumps=True)
    QApplication.processEvents()
    before = document.project.model_dump()
    editor.refresh()
    assert document.project.model_dump() == before
    # Unsupported native character timing must still be actionable inline.
    editor.refresh_hz_combo.setCurrentIndex(editor.refresh_hz_combo.findData(59.94))
    QApplication.processEvents()
    assert editor.timing_status_label.property("statusState") == "error"
    assert editor.timing_status_label.isVisible()
    messages = record_setup_validation_dialogs(monkeypatch)
    assert guide.setup_wizard_next_button.isEnabled()
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert messages == [("Complete this setup step", editor.timing_blocker())]
    assert guide.step_stack.currentWidget() is guide.display_session_step_surface
    _assert_visible_children_within_parent(editor)



@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"])
def test_character_size_next_explains_invalid_height_on_click(
    qtbot, controller, tmp_path, monkeypatch, background,
):
    from fpvs_studio.core.enums import ExperimentCategory

    document = controller.create_project(
        parent_dir=tmp_path, project_name="Character size requirement",
        experiment_category=ExperimentCategory.ATTENTIONAL_BLINK,
    )
    window = controller.main_window
    qtbot.addWidget(window)
    messages = record_setup_validation_dialogs(monkeypatch)
    window.show_setup_wizard(step_key="image_size")
    guide = window.setup_wizard_page
    editor = guide.image_display_size_editor
    palette = QPalette(QColor(background))
    window.setPalette(palette)
    guide.setPalette(palette)
    window.resize(1120, 820)
    window.show()
    QApplication.processEvents()
    for control in (editor.geometry_mode_combo, editor.width_degrees_spin,
                    editor.height_degrees_spin):
        assert control.isHidden()
        assert editor.form_layout.labelForField(control).isHidden()
    assert editor.size_card.mapTo(
        guide.image_size_step_surface, editor.size_card.rect().topLeft(),
    ).y() == 8
    _assert_visible_children_within_parent(guide.image_size_step_surface)
    # Commit the valid initial shared-editor seed state before testing a local error.
    assert guide.flush_pending_edits()
    QApplication.processEvents()
    editor.character_height_edit.setFocus()
    editor.character_height_edit.setText("0")
    before = document.project.model_copy(deep=True)
    QApplication.processEvents()
    assert guide.setup_wizard_next_button.isEnabled()
    assert messages == []
    qtbot.mouseClick(guide.setup_wizard_next_button, Qt.MouseButton.LeftButton)
    assert guide.step_stack.currentWidget() is guide.image_size_step_surface
    assert document.project.model_dump() == before.model_dump()
    assert messages == [
        ("Complete this setup step", "Enter a character height greater than zero."),
    ]
    assert editor.size_validation_label.isVisible()
    assert editor.size_card.isAncestorOf(editor.size_validation_label)
    _assert_visible_children_within_parent(guide.image_size_step_surface)
