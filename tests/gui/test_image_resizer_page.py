"""Focused GUI workflow tests split from the former layout dashboard suite."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtCore import QAbstractAnimation, QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QContextMenuEvent, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QMenu,
    QTreeView,
    QWidget,
)
from tests.gui.helpers import (
    _assert_visible_children_within_parent,
    _ImmediateProgressTask,
    _open_created_project,
    _write_image_directory,
)

from fpvs_studio.gui.components import image_resizer_stylesheet
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.design_system import resolve_studio_theme
from fpvs_studio.gui.image_resizer_page import ImageResizerPage, _OutputFolderDialog


@pytest.mark.parametrize("dark", [False, True])
def test_return_home_stays_in_bottom_footer_when_resized(qtbot, dark):
    returns = []
    page = ImageResizerPage(on_return_home=lambda: returns.append(True))
    qtbot.addWidget(page)
    page.setPalette(QPalette(QColor("#202124" if dark else "#f4f7fb")))
    page.show()
    for width, height in ((960, 640), (1120, 720), (1120, 900)):
        page.resize(width, height)
        QApplication.processEvents()
        button = page.return_home_button
        assert button.parentWidget() is page
        assert page.height() - button.geometry().bottom() == 17
        assert button.x() == 32
        assert button.y() > page.surface_frame.geometry().bottom()
        _assert_visible_children_within_parent(page)
    qtbot.mouseClick(page.return_home_button, Qt.MouseButton.LeftButton)
    assert returns == [True]


def test_open_image_resizer_tracks_application_palette(qtbot, qapp):
    original_palette = QPalette(qapp.palette())
    page = ImageResizerPage()
    qtbot.addWidget(page)
    page.resize(960, 640)
    page.show()
    heading = page.findChild(QLabel, "image_resizer_controls_heading")
    assert heading is not None
    try:
        for background in ("#f4f7fb", "#202124", "#f4f7fb"):
            palette = QPalette(original_palette)
            palette.setColor(QPalette.ColorRole.Window, QColor(background))
            qapp.setPalette(palette)
            QApplication.processEvents()

            theme = resolve_studio_theme(palette)
            assert page.styleSheet() == image_resizer_stylesheet(theme)
            heading_color = heading.palette().color(QPalette.ColorRole.WindowText).name()
            assert heading_color == theme.text_primary
            _assert_visible_children_within_parent(page)
    finally:
        qapp.setPalette(original_palette)
        QApplication.processEvents()


def test_tools_menu_exposes_in_window_image_resizer(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Image Resizer Menu")

    assert [action.text() for action in window.menuBar().actions()] == [
        "File",
        "View",
        "Tools",
        "Diagnostics",
        "Help",
    ]
    assert [
        action.text() for action in window.tools_menu.actions() if not action.isSeparator()
    ] == [
        "Image Resizer", "Image Equalizer", "Trigger Tester", "Recording Companion (experimental)",
        "Condition Figure", "Stimulus Planning",
    ]

    window.image_resizer_action.trigger()

    assert window.main_stack.currentWidget() is window.image_resizer_page
    assert window.minimumWidth() == 960
    assert window.minimumHeight() == 640
    assert window.width() == 1120
    assert window.height() == 720
    qtbot.mouseClick(
        window.image_resizer_page.return_home_button,
        Qt.MouseButton.LeftButton,
    )
    assert window.main_stack.currentWidget() is window.home_page


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"], ids=["light", "dark"])
def test_image_resizer_uses_wide_two_column_workbench(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    background: str,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Image Resizer Layout")

    window.setPalette(QPalette(QColor(background)))
    window.image_resizer_action.trigger()
    QApplication.processEvents()
    page = window.image_resizer_page
    surface_frame = page.findChild(QWidget, "image_resizer_surface_frame")
    workbench = page.findChild(QWidget, "image_resizer_workbench")
    controls_panel = page.findChild(QWidget, "image_resizer_controls_panel")
    results_panel = page.findChild(QWidget, "image_resizer_results_panel")

    assert page.shell.page_container.width_preset == "full"
    assert page.property("launchSurfaceRoot") == "true"
    assert surface_frame is page.surface_frame
    assert surface_frame.property("launchSurfaceFrame") == "true"
    assert 'QFrame[launchSurfaceFrame="true"]' in page.styleSheet()
    assert "QScrollArea#page_container_scroll_area" in page.styleSheet()
    assert "QWidget#qt_scrollarea_viewport" in page.styleSheet()
    assert page.findChild(QWidget, "image_resizer_setup_card") is None
    assert page.findChild(QWidget, "image_resizer_result_card") is None
    assert workbench is not None
    assert controls_panel is not None
    assert results_panel is not None
    qtbot.waitUntil(
        lambda: workbench.width() > 0
        and controls_panel.width() > 0
        and results_panel.width() > 0
    )

    controls_right = controls_panel.mapTo(
        workbench,
        QPoint(controls_panel.width(), 0),
    ).x()
    results_left = results_panel.mapTo(workbench, QPoint(0, 0)).x()
    assert results_left > controls_right
    assert controls_panel.width() > results_panel.width()
    assert workbench.width() >= int(surface_frame.width() * 0.8)
    assert page.size_combo.accessibleName() == "Output size in pixels"
    assert page.size_combo.currentText() == "512 × 512"
    assert page.findChild(QLabel, "image_resizer_controls_copy") is None
    assert page.findChild(QLabel, "image_resizer_results_copy") is None

    window.resize(960, 640)
    QApplication.processEvents()
    empty_size_row_top = page.size_combo.y()
    source_dir = tmp_path / "Participant calibration images" / "Original stimulus images"
    source_dir.mkdir(parents=True)
    output_dir = tmp_path / "Prepared experimental stimuli" / "Resized stimulus images"
    page._set_source_dir(source_dir)
    page._set_output_dir(output_dir, user_selected=True)
    QApplication.processEvents()
    assert page.size_combo.y() == empty_size_row_top

    for size in ((960, 640), (1120, 720), (960, 640)):
        window.resize(*size)
        QApplication.processEvents()
        assert window.size().toTuple() == size
        for label, path in ((page.source_value, source_dir), (page.output_value, output_dir)):
            assert not label.wordWrap()
            assert "…" in label.text()
            assert label.toolTip() == str(path)
            assert label.accessibleName() == str(path)
            text_width = label.fontMetrics().horizontalAdvance(label.text())
            assert text_width <= label.contentsRect().width()
        for button in (page.source_button, page.output_button, page.optimize_button):
            assert 34 <= button.height() <= 40
            assert button.width() >= button.fontMetrics().horizontalAdvance(button.text())
        _assert_visible_children_within_parent(page)


def test_image_resizer_source_selection_suggests_output_folder(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Image Resizer Source")
    page = window.image_resizer_page
    source_dir = tmp_path / "raw-images"
    _write_image_directory(source_dir)
    monkeypatch.setattr(
        "fpvs_studio.gui.image_resizer_page.QFileDialog.getExistingDirectory",
        lambda *args, **kwargs: str(source_dir),
    )

    qtbot.mouseClick(page.source_button, Qt.MouseButton.LeftButton)

    expected_output = tmp_path / "raw-images-fpvs-optimized"
    assert page._source_dir == source_dir
    assert page._output_dir == expected_output
    assert page.optimize_button.isEnabled()


def test_output_picker_stages_typed_name_and_creates_folder_on_resize(
    qtbot, tmp_path, monkeypatch,
):
    monkeypatch.setattr("fpvs_studio.gui.image_resizer_page.ProgressTask", _ImmediateProgressTask)
    page = ImageResizerPage()
    qtbot.addWidget(page)
    page.show()
    source = tmp_path / "Source images"
    _write_image_directory(source)
    page._set_source_dir(source)
    original = page._output_dir
    new_folder = tmp_path / "Participant-ready images"

    def pick(dialog):
        qtbot.addWidget(dialog)
        dialog.show()
        field = dialog.findChild(QLineEdit, "fileNameEdit")
        field.setText(new_folder.name)
        if cancel:
            dialog.reject()
        else:
            box = dialog.findChild(QDialogButtonBox)
            choose = next(
                button for button in box.buttons()
                if box.buttonRole(button) == QDialogButtonBox.ButtonRole.AcceptRole
            )
            assert choose.isEnabled()
            qtbot.mouseClick(choose, Qt.MouseButton.LeftButton)
        return dialog.result()

    monkeypatch.setattr(_OutputFolderDialog, "exec", pick)
    cancel = True
    page.output_button.click()
    assert page._output_dir == original and not new_folder.exists()

    cancel = False
    page.output_button.click()
    assert page._output_dir == new_folder and not new_folder.exists()
    assert page.optimize_button.isEnabled()

    page.optimize_button.click()
    assert list(new_folder.glob("*.png"))
    assert page._successful_output_dir == new_folder


def test_output_picker_right_click_creates_and_selects_folder(qtbot, tmp_path):
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = _OutputFolderDialog(parent, tmp_path / "Suggested")
    qtbot.addWidget(dialog)
    dialog.show()
    view = dialog.findChild(QTreeView, "treeView")
    viewport = view.viewport()
    point = viewport.rect().center()
    new = tmp_path / "New Folder"

    def create_from_menu():
        menu = QApplication.activePopupWidget()
        if isinstance(menu, QMenu):
            action = next(
                (action for action in menu.actions()
                 if action.text().replace("&", "") == "New Folder"),
                None,
            )
            if action is not None:
                qtbot.mouseClick(
                    menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center(),
                )
            else:
                menu.close()

    QTimer.singleShot(0, create_from_menu)
    QApplication.sendEvent(viewport, QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse, point, viewport.mapToGlobal(point),
    ))
    qtbot.waitUntil(new.is_dir)
    dialog.selectFile(new.name)
    box = dialog.findChild(QDialogButtonBox)
    choose = next(
        button for button in box.buttons()
        if box.buttonRole(button) == QDialogButtonBox.ButtonRole.AcceptRole
    )
    qtbot.mouseClick(choose, Qt.MouseButton.LeftButton)
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert Path(dialog.selectedFiles()[0]) == new


@pytest.mark.parametrize("size", [(960, 640), (1120, 720)])
def test_custom_dimensions_create_a_separate_sibling_and_keep_manual_output(
    qtbot, tmp_path, monkeypatch, size,
):
    monkeypatch.setattr("fpvs_studio.gui.image_resizer_page.ProgressTask", _ImmediateProgressTask)
    page = ImageResizerPage()
    qtbot.addWidget(page)
    page.resize(*size)
    page.show()
    source = tmp_path / "faces"
    source.mkdir()
    Image.new("RGB", (193, 144), "green").save(source / "one.png")
    page._set_source_dir(source)
    assert not page.dimensions.isVisible()
    page.optimize_button.click()
    default = tmp_path / "faces-fpvs-optimized"
    assert len(list(default.glob("*.png"))) == 1
    page.size_combo.setCurrentIndex(page.size_combo.findText("Custom"))
    page.width_spin.setValue(421)
    page.height_spin.setValue(219)
    QApplication.processEvents()
    assert page.dimensions.isVisible()
    assert not page.open_output_button.isVisible()
    _assert_visible_children_within_parent(page.dimensions)
    expected = tmp_path / "faces-fpvs-optimized-421x219"
    assert page._output_dir == expected
    assert not expected.exists()
    page.optimize_button.click()
    with Image.open(next(expected.glob("*.png"))) as image:
        assert image.size == (421, 219)
    assert "421 × 219 px" in page.result_label.text()
    assert page.open_output_button.isVisible()
    assert page.size_combo.isEnabled()
    manual = tmp_path / "manual"
    page._set_output_dir(manual, user_selected=True)
    page.width_spin.setValue(500)
    page.size_combo.setCurrentIndex(0)
    assert page._output_dir == manual
    assert not page.dimensions.isVisible()


def test_image_resizer_disabled_state_explains_unavailable_optimization(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Image Resizer Disabled")
    page = window.image_resizer_page

    assert page.optimize_button.isEnabled() is False
    assert page.open_output_button.isHidden()
    assert page.result_label.text() == "Choose a source folder."

    source_dir = tmp_path / "raw-images"
    _write_image_directory(source_dir)
    page._set_source_dir(source_dir)
    page._set_output_dir(source_dir, user_selected=True)

    assert page.optimize_button.isEnabled() is False
    assert "different from the source folder" in page.result_label.text().lower()


@pytest.mark.parametrize("background", ["#f4f7fb", "#202124"], ids=["light", "dark"])
@pytest.mark.parametrize("size", [(960, 640), (1120, 720)], ids=["minimum", "default"])
def test_image_resizer_optimizes_folder_and_updates_results(
    qtbot,
    tmp_path: Path,
    monkeypatch,
    background,
    size,
) -> None:
    copied_paths: list[str] = []
    clipboard = SimpleNamespace(setText=copied_paths.append)
    monkeypatch.setattr(QApplication, "clipboard", lambda: clipboard)
    page = ImageResizerPage()
    qtbot.addWidget(page)
    page.setPalette(QPalette(QColor(background)))
    page.resize(*size)
    page.show()
    source_dir = tmp_path / "Participant calibration images" / "Original stimulus images"
    output_dir = tmp_path / "Prepared experimental stimuli" / "Resized stimulus images"
    opened_paths: list[Path] = []
    source_dir.mkdir(parents=True)
    Image.new("RGB", (96, 96), color=(20, 40, 60)).save(source_dir / "stimulus-01.png")

    class HeldFinishTask(_ImmediateProgressTask):
        def start(self) -> None:
            self.succeeded.emit(self._callback())

    monkeypatch.setattr(
        "fpvs_studio.gui.image_resizer_page.ProgressTask",
        HeldFinishTask,
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.folder_actions.open_folder",
        lambda path: opened_paths.append(Path(path)) or True,
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.components.widget_animation_duration", lambda _widget, limit: limit,
    )

    heading = page.results_heading
    feedback_states = []
    show_feedback = heading.show_feedback

    def record_feedback():
        feedback_states.append((
            page.result_label.text(), page.open_output_button.isVisible(),
            page.copy_output_button.isVisible(),
        ))
        show_feedback()
        heading._accent_animation.pause()

    monkeypatch.setattr(heading, "show_feedback", record_feedback)

    page._set_source_dir(source_dir)
    page._set_output_dir(output_dir, user_selected=True)
    QApplication.processEvents()
    heading_size = heading.sizeHint()
    qtbot.mouseClick(page.optimize_button, Qt.MouseButton.LeftButton)
    task = page._active_task
    assert isinstance(task, HeldFinishTask)
    assert page.result_label.text() == "Resized 1 image to 512 × 512 px."
    assert not feedback_states
    assert not page.optimize_button.isEnabled()
    task.finished.emit()
    QApplication.processEvents()

    assert page.size().toTuple() == size
    assert feedback_states == [(page.result_label.text(), True, True)]
    assert heading._accent_animation.state() == QAbstractAnimation.State.Paused
    assert 0 < heading._accent_animation.duration() <= 150
    assert heading._accent_opacity > 0
    assert heading.text() == "Results"
    assert heading.sizeHint() == heading_size
    assert heading.width() >= heading.fontMetrics().horizontalAdvance(heading.text())
    button = page.copy_output_button
    assert button.text() == "Copy Folder Path"
    assert not page.open_output_button.isHidden()
    assert not button.isHidden()
    assert page.open_output_button.isEnabled()
    assert button.isEnabled()
    initial_geometry = button.geometry()
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert copied_paths == [str(output_dir)]
    assert button.text() == "Copied"
    assert button.geometry() == initial_geometry
    assert button.width() >= button.fontMetrics().horizontalAdvance(button.text())
    _assert_visible_children_within_parent(page)

    qtbot.mouseClick(page.open_output_button, Qt.MouseButton.LeftButton)
    assert opened_paths == [output_dir]
    output_paths = sorted(output_dir.iterdir())
    assert len(output_paths) == 1
    assert output_paths[0].suffix == ".png"
    page._set_output_dir(tmp_path / "Another output folder", user_selected=True)
    assert page.result_label.text() == "No batch results yet."
    assert page.open_output_button.isHidden()
    assert button.isHidden()
    assert button.text() == "Copy Folder Path"
    assert heading._accent_animation.state() == QAbstractAnimation.State.Stopped
    assert heading._accent_opacity == 0.0

    page._set_output_dir(output_dir, user_selected=True)
    qtbot.mouseClick(page.optimize_button, Qt.MouseButton.LeftButton)
    task = page._active_task
    assert isinstance(task, HeldFinishTask)
    assert page.result_label.text() == "Resized 0 images to 512 × 512 px.\nFiles skipped: 1"
    task.finished.emit()
    assert len(feedback_states) == 1
    assert heading._accent_animation.state() == QAbstractAnimation.State.Stopped


@pytest.mark.parametrize("size", [(960, 640), (1120, 720)], ids=["minimum", "default"])
def test_image_resizer_retains_failure_until_inputs_change(qtbot, tmp_path, monkeypatch, size):
    from fpvs_studio.gui import image_resizer_page

    page = ImageResizerPage()
    qtbot.addWidget(page)
    page.resize(*size)
    page.show()
    errors = []
    feedback = []
    monkeypatch.setattr(page.results_heading, "show_feedback", lambda: feedback.append(True))

    def fail_batch(**_kwargs):
        assert page.result_label.text() == "Resizing images…"
        assert not page.optimize_button.isEnabled()
        raise RuntimeError("Output folder cannot be opened.")

    monkeypatch.setattr(image_resizer_page, "ProgressTask", _ImmediateProgressTask)
    monkeypatch.setattr(image_resizer_page, "optimize_image_folder_for_fpvs", fail_batch)
    monkeypatch.setattr(
        image_resizer_page,
        "_show_error_dialog",
        lambda _parent, _title, error: errors.append(error),
    )
    source_dir = tmp_path / "Participant calibration images" / "Original stimulus images"
    source_dir.mkdir(parents=True)
    page._set_source_dir(source_dir)
    QApplication.processEvents()

    qtbot.mouseClick(page.optimize_button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()

    assert page.size().toTuple() == size
    assert page.result_label.text() == "Batch failed."
    assert [str(error) for error in errors] == ["Output folder cannot be opened."]
    assert not feedback
    assert page.optimize_button.isEnabled()
    assert page.open_output_button.isHidden()
    assert page.copy_output_button.isHidden()
    for label in (page.source_value, page.output_value, page.result_label):
        assert label.height() >= label.heightForWidth(label.width())
    assert str(page._output_dir) in (page.output_value.text(), page.output_value.toolTip())
    _assert_visible_children_within_parent(page)

    page._set_output_dir(tmp_path / "Resized images", user_selected=True)
    assert page.result_label.text() == "No batch results yet."
