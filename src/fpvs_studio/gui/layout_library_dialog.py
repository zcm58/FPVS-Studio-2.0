"""Browse independent layout snapshots against the destination page's content."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path

from pydantic import ValidationError
from PySide6.QtCore import QSignalBlocker, QSize, Qt
from PySide6.QtGui import QCloseEvent, QImage
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.participant_design import ParticipantStyle, ScreenDesign
from fpvs_studio.core.screen_templates import (
    ScreenTemplate,
    TemplateCatalog,
    copy_screen_template,
    list_screen_templates,
    save_screen_template,
)
from fpvs_studio.gui.components import (
    apply_designer_theme,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.condition_task_drafts import TaskStepDraft
from fpvs_studio.gui.designer_board import DesignerBoard
from fpvs_studio.gui.designer_layout import build_screen, default_design, layout
from fpvs_studio.gui.designer_templates import apply_template, capture_template
from fpvs_studio.gui.participant_screen import ScreenView
from fpvs_studio.gui.workers import BackgroundTask


class LayoutLibraryDialog(QDialog):
    """Save writes a library copy. Apply returns only a validated page design."""

    def __init__(
        self, root: Path, step: TaskStepDraft, page: str, current: ScreenDesign,
        defaults: ParticipantStyle | None, pictures: Mapping[str, QImage],
        target: QSize, parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Screen layouts")
        self.setMinimumSize(860, 500)
        self.resize(1000, 575)
        self.root, self.step, self.page = root, step, page
        self.current, self.defaults, self.target = current, defaults, target
        self.catalog = TemplateCatalog()
        self.result_design: ScreenDesign | None = None
        self._candidate: ScreenDesign | None = None
        self._task: BackgroundTask | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 18)
        outer.setSpacing(14)
        body = QHBoxLayout()
        body.setSpacing(22)
        side = QWidget()
        side.setFixedWidth(258)
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        title = QLabel("Screen layouts")
        mark_text_role(title, "dialogTitle")
        column.addWidget(title)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a layout")
        self.search.setAccessibleName("Find a layout")
        self.search.setClearButtonEnabled(True)
        column.addWidget(self.search)
        self.entries = QListWidget()
        self.entries.setAccessibleName("Saved layouts")
        self.entries.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.entries.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        column.addWidget(self.entries, 1)
        self.name = QLineEdit()
        self.name.setMaxLength(100)
        self.name.setAccessibleName("New layout name")
        self.name.setPlaceholderText("New layout name")
        column.addWidget(self.name)
        self.save = QPushButton("Save layout")
        self.save.setEnabled(False)
        column.addWidget(self.save)
        body.addWidget(side)
        preview = QVBoxLayout()
        bar = QHBoxLayout()
        label = QLabel("Preview on this page")
        mark_text_role(label, "sectionTitle")
        bar.addWidget(label, 1)
        self.style_only = QCheckBox("Style only")
        self.style_only.setToolTip("Keep the current positions, panels and element overrides.")
        bar.addWidget(self.style_only)
        preview.addLayout(bar)
        self.board = DesignerBoard(self)
        self.board.pictures.update(pictures)
        self.board.canvas.hide()
        preview.addWidget(self.board, 1)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.message.setObjectName("designer_problem")
        self.message.hide()
        preview.addWidget(self.message)
        self.warning = QLabel()
        self.warning.setTextFormat(Qt.TextFormat.PlainText)
        self.warning.hide()
        preview.addWidget(self.warning)
        body.addLayout(preview, 1)
        outer.addLayout(body, 1)
        bottom = QHBoxLayout()
        note = QLabel(
            "Saved layouts stay in your library even if you cancel. "
            "They exclude text and pictures."
        )
        note.setWordWrap(True)
        mark_text_role(note, "supporting")
        bottom.addWidget(note, 1)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.reject)
        self.apply = QPushButton("Apply to page")
        self.apply.setEnabled(False)
        self.apply.clicked.connect(self.accept)
        for button in (self.save, self.cancel, self.apply):
            button.setAutoDefault(False)
            (mark_primary_action if button is self.apply else mark_secondary_action)(button)
        bottom.addWidget(self.cancel)
        bottom.addWidget(self.apply)
        outer.addLayout(bottom)
        self.name.textChanged.connect(lambda text: self.save.setEnabled(bool(text.strip())))
        self.name.returnPressed.connect(self.save.click)
        self.save.clicked.connect(self._save)
        self.search.textChanged.connect(self._filter)
        self.entries.currentRowChanged.connect(self._select)
        self.style_only.toggled.connect(self._preview)
        apply_designer_theme(self)
        self._run(partial(list_screen_templates, root))

    def _run(self, callback: Callable[[], object]) -> None:
        task = BackgroundTask(parent_widget=self, callback=callback)
        self._task = task
        self.setEnabled(False)
        task.succeeded.connect(self._loaded)
        task.failed.connect(self._error)
        task.finished.connect(self._finished)
        task.start()

    def _finished(self) -> None:
        self._task = None
        self.setEnabled(True)

    def _error(self, error: object) -> None:
        if isinstance(error, ValidationError):
            detail = error.errors(include_input=False, include_url=False)[0]
            text = str(detail["msg"]).removeprefix("Value error, ")
        else:
            text = str(error)
        self.message.setText(text)
        self.message.setToolTip(text)
        self.message.show()

    def _loaded(self, value: object) -> None:
        row = 0
        if isinstance(value, TemplateCatalog):
            self.catalog = value
        elif isinstance(value, ScreenTemplate):
            ordered = sorted((*self.catalog.templates, value), key=lambda t: t.name.casefold())
            self.catalog = TemplateCatalog(tuple(ordered), self.catalog.issues)
            row = ordered.index(value) + 1
        if self.catalog.issues:
            self.warning.setText(f"Unreadable layouts skipped ({len(self.catalog.issues)}).")
            self.warning.setToolTip("\n".join(self.catalog.issues))
            self.warning.show()
        with QSignalBlocker(self.entries):
            self.search.clear()
            self.entries.clear()
            self.entries.addItem("Current page")
            for entry in self.catalog.templates:
                item = QListWidgetItem(entry.name)
                item.setToolTip(entry.name)
                self.entries.addItem(item)
        self.entries.setCurrentRow(row)

    def _filter(self, text: str) -> None:
        for row in range(1, self.entries.count()):
            item = self.entries.item(row)
            item.setHidden(text.strip().casefold() not in item.text().casefold())
        if self.entries.currentItem() and self.entries.currentItem().isHidden():
            self.entries.setCurrentRow(0)

    def _select(self, row: int) -> None:
        self.name.clear()
        self.save.setText("Save copy" if row > 0 else "Save layout")
        self.style_only.setEnabled(row > 0)
        with QSignalBlocker(self.style_only):
            self.style_only.setChecked(False)
        self._preview()

    def _preview(self) -> None:
        self.message.hide()
        self.apply.setEnabled(False)
        self._candidate = None
        row = self.entries.currentRow()
        candidate = self.current
        try:
            if row > 0:
                candidate = apply_template(
                    self.catalog.templates[row - 1], self.step, self.page,
                    styles_only=self.style_only.isChecked(), current_design=self.current,
                )
            resolved = default_design(self.step, candidate, self.defaults)
            self.board.show_page(resolved, layout(self.step, self.page, resolved), None)
        except (ValueError, OSError) as error:
            self.board.hide()
            self._error(error)
            return
        self.board.show()
        if row > 0:
            self._candidate = candidate
            self.apply.setEnabled(True)

    def _save(self) -> None:
        row = self.entries.currentRow()
        name = self.name.text().strip()
        if not name or self._task or row < 0:
            return
        if row > 0:
            source = self.catalog.templates[row - 1]
            self._run(partial(copy_screen_template, self.root, source, name))
            return
        try:
            resolved = default_design(self.step, self.current, self.defaults)
            snapshot = capture_template(self.step, self.page, resolved, name)
        except ValueError as error:
            self._error(error)
            return
        self._run(partial(save_screen_template, self.root, snapshot))

    def accept(self) -> None:
        if self._task or self._candidate is None:
            return
        try:
            design = default_design(self.step, self._candidate, self.defaults)
            view = ScreenView(
                build_screen(self.step, self.page, design),
                size=self.target, images=self.board.pictures,
            )
            view.deleteLater()
        except (ValueError, OSError) as error:
            self._error(error)
            return
        self.result_design = self._candidate
        super().accept()

    def reject(self) -> None:
        if self._task is None:
            super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._task is not None:
            event.ignore()
        else:
            super().closeEvent(event)
