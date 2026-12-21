"""In-window image folder optimizer for FPVS-ready PNG stimuli."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QDir, Slot
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.gui import folder_actions
from fpvs_studio.gui.components import (
    ActionFeedbackButton,
    NonHomePageShell,
    PathValueLabel,
    ResultFeedbackLabel,
    apply_image_resizer_theme,
    mark_compact_action,
    mark_primary_action,
    mark_secondary_action,
)
from fpvs_studio.gui.window_helpers import _coerce_exception, _show_error_dialog
from fpvs_studio.gui.workers import ProgressTask
from fpvs_studio.preprocessing.normalization import (
    MAX_RESIZER_DIMENSION,
    ImageFolderOptimizationResult,
    optimize_image_folder_for_fpvs,
)


class _OutputFolderDialog(QFileDialog):
    """Choose an existing destination or stage the name of a new one."""

    def __init__(self, parent: QWidget, initial: Path) -> None:
        super().__init__(parent, "Choose Output Folder")
        self.setOption(QFileDialog.Option.DontUseNativeDialog)
        # Existing-folder mode disables the action for a new name. Keep the
        # standard folder view and New Folder actions and accept typed names.
        self.setFileMode(QFileDialog.FileMode.AnyFile)
        self.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        self.setFilter(
            QDir.Filter.AllDirs | QDir.Filter.Dirs | QDir.Filter.Drives | QDir.Filter.NoDotAndDotDot
        )
        self.setNameFilter("Folders (*)")
        self.setLabelText(QFileDialog.DialogLabel.FileType, "Show:")
        self.setLabelText(QFileDialog.DialogLabel.FileName, "Folder name:")
        self.setLabelText(QFileDialog.DialogLabel.Accept, "Choose Folder")
        self.setDirectory(str(initial.parent))
        self.selectFile(str(initial))

    def accept(self) -> None:
        # Names are only staged here. The resize worker owns folder creation.
        QDialog.accept(self)


class ImageResizerPage(QWidget):
    """Standalone Studio-native image resizer page."""

    def __init__(
        self,
        *,
        on_return_home: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("image_resizer_page")
        self.setProperty("launchSurfaceRoot", "true")
        self.setProperty("imageTool", "true")
        self._on_return_home = on_return_home
        self._source_dir: Path | None = None
        self._output_dir: Path | None = None
        self._output_was_user_selected = False
        self._successful_output_dir: Path | None = None
        self._active_task: ProgressTask | None = None
        self._result_feedback_pending = False

        self.shell = NonHomePageShell(
            title="Image Resizer",
            subtitle="Save center-cropped square PNG copies for FPVS.",
            width_preset="full",
            parent=self,
        )

        workbench = QWidget(self)
        workbench.setObjectName("image_resizer_workbench")
        workbench_layout = QHBoxLayout(workbench)
        workbench_layout.setContentsMargins(16, 8, 16, 8)
        workbench_layout.setSpacing(22)

        controls_panel = QWidget(workbench)
        controls_panel.setObjectName("image_resizer_controls_panel")
        controls_panel.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        controls_layout = QVBoxLayout(controls_panel)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(12)
        controls_heading = QLabel("Batch Setup", controls_panel)
        controls_heading.setObjectName("image_resizer_controls_heading")
        controls_layout.addWidget(controls_heading)

        form = QGridLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(12)
        form.setColumnStretch(0, 0)
        form.setColumnStretch(1, 1)
        form.setColumnStretch(2, 0)

        self.source_value = PathValueLabel(controls_panel, single_line=True)
        self.source_value.setObjectName("image_resizer_source_value")
        self.source_button = QPushButton("Choose Source Folder", controls_panel)
        self.source_button.setObjectName("image_resizer_source_button")
        self.source_button.clicked.connect(self._choose_source_folder)
        mark_secondary_action(self.source_button)
        _add_field_row(
            form,
            0,
            "Source folder",
            self.source_value,
            self.source_button,
            controls_panel,
        )

        self.output_value = PathValueLabel(controls_panel, single_line=True)
        self.output_value.setObjectName("image_resizer_output_value")
        self.output_button = QPushButton("Choose Output Folder", controls_panel)
        self.output_button.setObjectName("image_resizer_output_button")
        self.output_button.clicked.connect(self._choose_output_folder)
        mark_secondary_action(self.output_button)
        _add_field_row(
            form,
            1,
            "Output folder",
            self.output_value,
            self.output_button,
            controls_panel,
        )

        self.size_combo = QComboBox(controls_panel)
        self.size_combo.setObjectName("image_resizer_size_combo")
        self.size_combo.setAccessibleName("Output size in pixels")
        self.size_combo.addItem("512 × 512", userData=512)
        self.size_combo.addItem("256 × 256", userData=256)
        self.size_combo.addItem("1024 × 1024", userData=1024)
        self.size_combo.addItem("Custom")
        self.size_combo.setToolTip("Crops from the center to fit without stretching.")
        size_label = _field_label("Output size (px)", controls_panel)
        size_label.setBuddy(self.size_combo)
        form.addWidget(size_label, 2, 0)
        form.addWidget(self.size_combo, 2, 1, 1, 2)
        self.dimensions = QWidget(controls_panel)
        dimensions_layout = QHBoxLayout(self.dimensions)
        dimensions_layout.setContentsMargins(0, 0, 0, 0)
        self.width_spin = QSpinBox(self.dimensions)
        self.height_spin = QSpinBox(self.dimensions)
        for label, field in (("Width", self.width_spin), ("Height", self.height_spin)):
            field.setRange(1, MAX_RESIZER_DIMENSION)
            field.setValue(512)
            field.setObjectName(f"image_resizer_{label.lower()}_px")
            field.setAccessibleName(f"{label} in pixels")
            field.setKeyboardTracking(False)
            field.valueChanged.connect(self._size_changed)
            caption = _field_label(label, self.dimensions)
            caption.setBuddy(field)
            dimensions_layout.addWidget(caption)
            dimensions_layout.addWidget(field, 1)
        form.addWidget(self.dimensions, 3, 0, 1, 3)
        self.dimensions.hide()
        self.size_combo.currentIndexChanged.connect(self._size_changed)
        controls_layout.addLayout(form)

        self.optimize_button = QPushButton("Resize Images", controls_panel)
        self.optimize_button.setObjectName("image_resizer_optimize_button")
        self.optimize_button.clicked.connect(self._start_optimization)
        mark_primary_action(self.optimize_button)
        self.return_home_button = QPushButton("Return Home", self)
        self.return_home_button.setObjectName("image_resizer_return_home_button")
        self.return_home_button.clicked.connect(self._return_home)
        mark_secondary_action(self.return_home_button)
        button_row = QHBoxLayout()
        button_row.setContentsMargins(0, 8, 0, 0)
        button_row.addStretch(1)
        button_row.addWidget(self.optimize_button)
        controls_layout.addLayout(button_row)
        controls_layout.addStretch(1)

        separator = QFrame(workbench)
        separator.setObjectName("image_resizer_column_separator")
        separator.setFrameShape(QFrame.Shape.VLine)

        results_panel = QWidget(workbench)
        results_panel.setObjectName("image_resizer_results_panel")
        results_panel.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        results_layout = QVBoxLayout(results_panel)
        results_layout.setContentsMargins(0, 0, 0, 0)
        results_layout.setSpacing(12)
        self.results_heading = ResultFeedbackLabel("Results", results_panel)
        self.results_heading.setObjectName("image_resizer_results_heading")
        results_layout.addWidget(self.results_heading)

        self.result_label = QLabel(results_panel)
        self.result_label.setObjectName("image_resizer_result_label")
        self.result_label.setWordWrap(True)
        results_layout.addWidget(self.result_label)
        results_layout.addStretch(1)
        self.open_output_button = QPushButton("Open Folder", results_panel)
        self.open_output_button.setObjectName("image_resizer_open_output_button")
        self.open_output_button.clicked.connect(self._open_output_folder)
        mark_secondary_action(self.open_output_button)
        self.copy_output_button = ActionFeedbackButton("Copy Folder Path", "Copied", results_panel)
        self.copy_output_button.setObjectName("image_resizer_copy_output_button")
        self.copy_output_button.clicked.connect(self._copy_output_folder)
        mark_secondary_action(self.copy_output_button)
        result_action_row = QHBoxLayout()
        result_action_row.setContentsMargins(0, 0, 0, 0)
        result_action_row.addStretch(1)
        result_action_row.addWidget(self.open_output_button)
        result_action_row.addWidget(self.copy_output_button)
        results_layout.addLayout(result_action_row)

        workbench_layout.addWidget(controls_panel, 3)
        workbench_layout.addWidget(separator)
        workbench_layout.addWidget(results_panel, 2)
        self.shell.add_content_widget(workbench, stretch=1)

        self.surface_frame = QFrame(self)
        self.surface_frame.setObjectName("image_resizer_surface_frame")
        self.surface_frame.setProperty("launchSurfaceFrame", "true")
        surface_layout = QHBoxLayout(self.surface_frame)
        surface_layout.setContentsMargins(0, 0, 0, 0)
        surface_layout.addWidget(self.shell)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 32, 32, 16)
        layout.setSpacing(16)
        layout.addWidget(self.surface_frame, 1)
        footer = QHBoxLayout()
        footer.addWidget(self.return_home_button)
        footer.addStretch(1)
        layout.addLayout(footer)
        for button in (
            self.source_button, self.output_button, self.optimize_button, self.return_home_button,
            self.open_output_button, self.copy_output_button,
        ):
            mark_compact_action(button)
        apply_image_resizer_theme(self)
        self._refresh_paths()
        self._refresh_enabled_state()

    @Slot()
    def _return_home(self) -> None:
        if self._on_return_home is not None:
            self._on_return_home()

    @Slot()
    def _choose_source_folder(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self,
            "Choose Source Image Folder",
            str(self._source_dir or Path.home()),
        )
        if not directory:
            return
        self._set_source_dir(Path(directory))

    @Slot()
    def _choose_output_folder(self) -> None:
        start_dir = self._output_dir or self._suggested_output_dir() or Path.home()
        picker = _OutputFolderDialog(self, start_dir)
        try:
            if picker.exec() and (paths := picker.selectedFiles()):
                self._set_output_dir(Path(paths[0]), user_selected=True)
        finally:
            picker.deleteLater()

    def _set_source_dir(self, source_dir: Path) -> None:
        self._source_dir = source_dir
        self._successful_output_dir = None
        if not self._output_was_user_selected:
            suggested_output = self._suggested_output_dir()
            if suggested_output is not None:
                self._output_dir = suggested_output
        self._refresh_paths()
        self._refresh_enabled_state()

    def _set_output_dir(self, output_dir: Path, *, user_selected: bool) -> None:
        self._output_dir = output_dir
        self._successful_output_dir = None
        if user_selected:
            self._output_was_user_selected = True
        self._refresh_paths()
        self._refresh_enabled_state()

    @Slot()
    def _size_changed(self) -> None:
        self.dimensions.setVisible(self.size_combo.currentData() is None)
        self._successful_output_dir = None
        if not self._output_was_user_selected:
            self._output_dir = self._suggested_output_dir()
        self._refresh_paths()
        self._refresh_enabled_state()

    def _suggested_output_dir(self) -> Path | None:
        if self._source_dir is None:
            return None
        folder_name = self._source_dir.name or "fpvs-optimized-images"
        suffix = ""
        if self.size_combo.currentData() is None:
            suffix = f"-{self.width_spin.value()}x{self.height_spin.value()}"
        if self._source_dir.parent == self._source_dir:
            return self._source_dir / f"fpvs-optimized-images{suffix}"
        return self._source_dir.parent / f"{folder_name}-fpvs-optimized{suffix}"

    def _set_inputs_enabled(self, enabled: bool) -> None:
        for widget in (self.source_button, self.output_button, self.size_combo, self.dimensions):
            widget.setEnabled(enabled)

    def _refresh_paths(self) -> None:
        source_text = str(self._source_dir) if self._source_dir is not None else "Not selected"
        output_text = str(self._output_dir) if self._output_dir is not None else "Not selected"
        self.source_value.set_path_text(source_text)
        self.output_value.set_path_text(output_text)

    def _refresh_enabled_state(self) -> None:
        reason = self._disabled_reason()
        self.optimize_button.setEnabled(self._active_task is None and reason is None)
        self._refresh_output_actions()
        if self._active_task is None:
            self.result_label.setText(reason or "No batch results yet.")

    def _disabled_reason(self) -> str | None:
        if self._source_dir is None:
            return "Choose a source folder."
        if self._output_dir is None:
            return "Choose an output folder."
        if not self._source_dir.exists():
            return "The selected source folder no longer exists."
        if not self._source_dir.is_dir():
            return "The selected source path is not a folder."
        if self._source_dir.resolve() == self._output_dir.resolve(strict=False):
            return "The output folder must be different from the source folder."
        if self._output_dir.exists() and not self._output_dir.is_dir():
            return "A file already uses the output folder name."
        return None

    def _refresh_output_actions(self) -> None:
        has_output = self._successful_output_dir is not None
        self._result_feedback_pending = False
        self.results_heading.reset_feedback()
        self.copy_output_button.reset_confirmation()
        self.open_output_button.setEnabled(has_output)
        self.copy_output_button.setEnabled(has_output)
        self.open_output_button.setVisible(has_output)
        self.copy_output_button.setVisible(has_output)

    @Slot()
    def _start_optimization(self) -> None:
        if self._source_dir is None or self._output_dir is None:
            return
        self._successful_output_dir = None
        self._refresh_output_actions()
        preset = self.size_combo.currentData()
        target_size = (
            int(preset) if preset is not None
            else (self.width_spin.value(), self.height_spin.value())
        )
        source_dir = self._source_dir
        output_dir = self._output_dir
        task = ProgressTask(
            parent_widget=self,
            label="Resizing images…",
            callback=lambda: optimize_image_folder_for_fpvs(
                input_dir=source_dir,
                output_dir=output_dir,
                target_size=target_size,
            ),
            window_title="Resizing Images",
        )
        self._active_task = task
        self._set_inputs_enabled(False)
        self.optimize_button.setEnabled(False)
        self.result_label.setText("Resizing images…")
        task.succeeded.connect(self._on_optimization_succeeded)
        task.failed.connect(self._on_optimization_failed)
        task.finished.connect(self._on_optimization_finished)
        task.start()

    @Slot(object)
    def _on_optimization_succeeded(self, result: object) -> None:
        if not isinstance(result, ImageFolderOptimizationResult):
            self.result_label.setText("Batch failed. Studio received an unexpected result.")
            self._successful_output_dir = None
            self._refresh_output_actions()
            return
        self._successful_output_dir = result.output_dir
        self.result_label.setText(_format_result(result))
        self._refresh_output_actions()
        self._result_feedback_pending = result.processed_count > 0

    @Slot(object)
    def _on_optimization_failed(self, error: object) -> None:
        self.result_label.setText("Batch failed.")
        self._successful_output_dir = None
        self._refresh_output_actions()
        _show_error_dialog(self, "Image Resizer Error", _coerce_exception(error))

    @Slot()
    def _on_optimization_finished(self) -> None:
        self._active_task = None
        self._set_inputs_enabled(True)
        self.optimize_button.setEnabled(self._disabled_reason() is None)
        if self._result_feedback_pending:
            self._result_feedback_pending = False
            self.results_heading.show_feedback()

    @Slot()
    def _open_output_folder(self) -> None:
        if self._successful_output_dir is not None:
            folder_actions.open_folder(self._successful_output_dir)

    @Slot()
    def _copy_output_folder(self) -> None:
        if self._successful_output_dir is not None:
            QApplication.clipboard().setText(str(self._successful_output_dir))
            self.copy_output_button.confirm()


def _field_label(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setProperty("imageResizerFieldLabel", "true")
    return label


def _add_field_row(
    form: QGridLayout,
    row: int,
    label_text: str,
    path_label: PathValueLabel,
    button: QPushButton,
    parent: QWidget,
) -> None:
    form.addWidget(_field_label(label_text, parent), row, 0)
    form.addWidget(path_label, row, 1)
    form.addWidget(button, row, 2)


def _format_result(result: ImageFolderOptimizationResult) -> str:
    image_count = result.processed_count
    image_label = "image" if image_count == 1 else "images"
    size = result.target_size
    width, height = size if isinstance(size, tuple) else (size, size)
    parts = [f"Resized {image_count} {image_label} to {width} × {height} px."]
    if result.skipped_files:
        parts.append(f"Files skipped: {len(result.skipped_files)}")
    if result.failed_files:
        parts.append(f"Files failed: {len(result.failed_files)}")
    return "\n".join(parts)
