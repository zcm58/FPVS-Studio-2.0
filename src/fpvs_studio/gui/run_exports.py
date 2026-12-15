"""The shared detailed export preference and on-demand image order browser."""

from __future__ import annotations

import logging
from collections.abc import Callable
from functools import partial
from pathlib import Path

from PySide6.QtCore import QDateTime, QSignalBlocker, Qt, QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.gui import folder_actions
from fpvs_studio.gui.components import (
    PathValueLabel,
    apply_dialog_theme,
    mark_primary_action,
    mark_secondary_action,
)
from fpvs_studio.gui.window_helpers import _show_error_dialog
from fpvs_studio.gui.workers import BackgroundTask
from fpvs_studio.runtime.image_order_exports import (
    ImageOrderExport,
    ImageOrderListing,
    checked_image_order_path,
    list_image_orders,
)

_LOGGER = logging.getLogger(__name__)


def run_export_checkbox(
    parent: QWidget, enabled: bool, on_changed: Callable[[bool], None] | None,
) -> QCheckBox:
    """Keep Settings and Diagnostics on the same app-level export choice."""
    checkbox = QCheckBox("Save image order, timing and trigger CSVs", parent)
    checkbox.setObjectName("detailed_run_exports_checkbox")
    checkbox.setToolTip(
        "Applies to future sessions in all projects. Participant results are always saved "
        "in logs/participant_summary.xlsx. Detailed folders include timing, events, responses "
        "and triggers. For FPVS images, image_order.csv compares planned order with completed "
        "frames. Find saved files under Diagnostics > Image Order."
    )
    checkbox.setChecked(enabled)

    def save(checked: bool) -> None:
        if on_changed is None:
            return
        try:
            on_changed(checked)
        except OSError as error:
            with QSignalBlocker(checkbox):
                checkbox.setChecked(not checked)
            _show_error_dialog(parent, "Save Run Exports", error)

    checkbox.toggled.connect(save)
    return checkbox


class ImageOrderDialog(QDialog):
    """Choose a saved image order without loading the contents or rebuilding history."""

    def __init__(
        self, project_root: Path, detailed: bool, on_changed: Callable[[bool], None] | None,
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("image_order_dialog")
        self.setWindowTitle("Image Order — FPVS Studio")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumSize(520, 320)
        self.resize(640, 400)
        self._root = project_root
        self._exports: tuple[ImageOrderExport, ...] = ()
        self._task: BackgroundTask | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        self.table = QTableWidget(0, 2, self)
        self.table.setObjectName("image_order_table")
        self.table.setAccessibleName("Saved image order files")
        self.table.setShowGrid(False)
        self.table.setHorizontalHeaderLabels(["Run folder", "File modified"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._sync_selection)
        self.table.itemActivated.connect(self._open_csv)
        layout.addWidget(self.table, 1)
        self.path = PathValueLabel(parent=self, single_line=True)
        layout.addWidget(self.path)
        self.message = QLabel(self)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        self.exports_checkbox = run_export_checkbox(self, detailed, on_changed)
        self.exports_checkbox.setText("Save image order, timing and trigger CSVs for all projects")
        self.exports_checkbox.setVisible(on_changed is not None)
        layout.addWidget(self.exports_checkbox)
        buttons = QHBoxLayout()
        self.refresh_button = QPushButton("Refresh", self)
        self.folder_button = QPushButton("Open Folder", self)
        self.open_button = QPushButton("Open CSV", self)
        close_button = QPushButton("Close", self)
        for button in (self.refresh_button, close_button, self.folder_button, self.open_button):
            button.setAutoDefault(False)
            if button is self.open_button:
                mark_primary_action(button)
            else:
                mark_secondary_action(button)
            buttons.addWidget(button)
        buttons.insertStretch(1)
        self.refresh_button.clicked.connect(self.refresh)
        self.folder_button.clicked.connect(self._open_folder)
        self.open_button.clicked.connect(self._open_csv)
        close_button.clicked.connect(self.close)
        layout.addLayout(buttons)
        apply_dialog_theme(self)

    def _message(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def _selection(self) -> ImageOrderExport | None:
        items = self.table.selectedItems()
        if items and items[0].row() < len(self._exports):
            return self._exports[items[0].row()]
        return None

    @Slot()
    def _sync_selection(self) -> None:
        selected = self._selection()
        self.path.setVisible(selected is not None)
        self.path.set_path_text(str(selected.path) if selected else "")
        ready = selected is not None and self._task is None
        self.open_button.setEnabled(ready)
        self.folder_button.setEnabled(ready)

    def _start(self, callback: Callable[[], object], ready: Callable[..., None]) -> None:
        task = BackgroundTask(parent_widget=self, callback=callback)
        self._task = task
        self.table.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self._sync_selection()
        task.succeeded.connect(ready)
        task.failed.connect(self._failed)
        task.finished.connect(self._finished)
        task.start()

    @Slot()
    def refresh(self) -> None:
        if self._task is not None:
            return
        self._exports = ()
        self.table.setRowCount(0)
        self.table.hide()
        self._message("Looking for saved image orders…")
        self._start(partial(list_image_orders, self._root), self._loaded)

    @Slot(object)
    def _loaded(self, result: ImageOrderListing) -> None:
        self._exports = result.exports
        self.table.setRowCount(len(self._exports))
        for row, export in enumerate(self._exports):
            time = QDateTime.fromMSecsSinceEpoch(export.modified_ns // 1_000_000)
            folder = QTableWidgetItem(export.path.parent.name)
            folder.setToolTip(export.path.parent.name)
            self.table.setItem(row, 0, folder)
            self.table.setItem(row, 1, QTableWidgetItem(time.toString("yyyy-MM-dd  HH:mm:ss")))
        if self._exports:
            self.table.show()
            self.table.setCurrentCell(0, 0)
        if result.incomplete:
            self._message(
                "Some files or folders were inaccessible or linked. Check access and refresh."
            )
        elif not self._exports:
            self._message(
                "No saved image orders in this project. To create one, run an FPVS image "
                "session with CSVs enabled."
            )
        else:
            self._message("")

    @Slot()
    def _open_csv(self) -> None:
        self._open_selected(self._launch_csv)

    @Slot()
    def _open_folder(self) -> None:
        self._open_selected(self._launch_folder)

    def _open_selected(self, ready: Callable[..., None]) -> None:
        selected = self._selection()
        if selected is None or self._task is not None:
            return
        self._message("")
        self._start(partial(checked_image_order_path, self._root, selected), ready)

    @Slot(object)
    def _launch_csv(self, path: Path) -> None:
        if self.isVisible() and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self._message(
                "Could not open the CSV. Choose Open Folder and open image_order.csv "
                "with a spreadsheet app."
            )

    @Slot(object)
    def _launch_folder(self, path: Path) -> None:
        if self.isVisible() and not folder_actions.open_folder(path.parent):
            self._message("Could not open the folder. Check the path above and folder access.")

    @Slot(object)
    def _failed(self, error: object) -> None:
        _LOGGER.warning("Image order lookup failed (%s)", type(error).__name__)
        if self._exports:
            self._message("The selected file changed or is unavailable. Refresh the list.")
        else:
            self._message("Could not read this project's runs folder. Check access and refresh.")

    @Slot()
    def _finished(self) -> None:
        self._task = None
        self.table.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self._sync_selection()
