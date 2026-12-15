"""Modal appearance editor for a detached participant task draft."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from PySide6.QtCore import QCoreApplication, QEvent, QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QScreen, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.participant_design import ScreenDesign
from fpvs_studio.core.participant_portability import portable_font_families
from fpvs_studio.core.participant_screen import Box, Element
from fpvs_studio.gui.components import (
    apply_designer_theme,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.condition_task_drafts import TaskStepDraft
from fpvs_studio.gui.designer_board import DesignerBoard
from fpvs_studio.gui.designer_edits import DesignerEdits, align_box
from fpvs_studio.gui.designer_inspector import Inspector
from fpvs_studio.gui.designer_layout import build_screen, default_design, layout, load_pictures
from fpvs_studio.gui.layout_library_dialog import LayoutLibraryDialog
from fpvs_studio.gui.participant_screen import ScreenView
from fpvs_studio.gui.workspace_dialog import WorkspaceDialog


def _button(text: str, name: str, *, primary: bool = False) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("designer_" + name)
    button.setAutoDefault(False)
    (mark_primary_action if primary else mark_secondary_action)(button)
    return button


def _caption(element: Element) -> str:
    if element.kind == "panel":
        return element.id.replace("-", " ").capitalize()
    if element.kind in ("choice", "rating", "image"):
        return element.text or element.alt or element.id.removeprefix("option-")
    return {
        "question": "Question", "answer": "Text response", "prompt": "Instructions",
        "heading": "Heading", "submit": "Submit button", "feedback": "Selection warning",
    }.get(element.id, element.text or element.id)


def edit_screen(
    root: Path, step: TaskStepDraft, parent: QWidget, *, page: str | None = None,
    appearance_only: bool = False,
) -> TaskStepDraft | None:
    """Return the detached result and release this editor before the caller can save."""
    dialog = ScreenDesignerDialog(
        root, step, parent=parent, page=page, appearance_only=appearance_only,
    )
    try:
        return dialog.result_step if dialog.exec() == QDialog.DialogCode.Accepted else None
    finally:
        # A nested modal loop can leave the board queued for deletion until an
        # outer worker is already completing. Drain just this dialog on the GUI thread.
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)


class ScreenDesignerDialog(WorkspaceDialog):
    """Apply to the caller's draft only. Its normal project transaction owns the save."""

    def __init__(
        self, project_root: Path, step: TaskStepDraft, parent: QWidget | None = None,
        *, page: str | None = None, appearance_only: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("participant_screen_designer")
        self.setWindowTitle("Screen designer")
        self.setModal(True)
        self.setMinimumSize(1024, 640)
        # Leave space for the native frame and taskbar at higher desktop scales.
        available = self.screen().availableGeometry().size() - QSize(24, 48)
        self.resize(QSize(1280, 780).boundedTo(available))
        self.root_path = project_root
        self.appearance_only = appearance_only
        self.edits = DesignerEdits(step, self.project_style)
        if page in self.edits.pages and page is not None:
            self.edits.select_page(page)
        self.result_step = copy.deepcopy(step)
        self._elements: tuple[Element, ...] = ()
        self._preview: ScreenView | None = None
        self._media: tuple[tuple[object, ...], ...] | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(1)
        outer.addWidget(self._toolbar())
        workspace = QHBoxLayout()
        workspace.setSpacing(1)
        workspace.addWidget(self._sidebar())
        workspace.addWidget(self._center(), 1)
        self.inspector = Inspector(self)
        self.inspector.changed.connect(self._change)
        workspace.addWidget(self.inspector)
        outer.addLayout(workspace, 1)
        outer.addWidget(self._footer())
        apply_designer_theme(self)
        self._refresh()

    def _toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("designer_bar")
        line = QHBoxLayout(bar)
        line.setContentsMargins(16, 12, 16, 12)
        line.setSpacing(8)
        label = QLabel("Screen designer")
        mark_text_role(label, "dialogTitle")
        line.addWidget(label)
        line.addSpacing(12)
        self.pages = QComboBox()
        self.pages.setAccessibleName("Task page")
        self.pages.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.pages.setMinimumWidth(125)
        for key, caption in self.edits.pages.items():
            self.pages.addItem(caption, key)
            self.pages.setItemData(self.pages.count() - 1, caption, Qt.ItemDataRole.ToolTipRole)
        self.pages.activated.connect(self._switch)
        line.addWidget(self.pages, 1)
        self.undo = _button("Undo", "undo")
        self.redo = _button("Redo", "redo")
        self.undo.clicked.connect(lambda: self._history(False))
        self.redo.clicked.connect(lambda: self._history(True))
        for button, sequence in ((self.undo, "Ctrl+Z"), (self.redo, "Ctrl+Y")):
            QShortcut(QKeySequence(sequence), self).activated.connect(button.click)
            button.setToolTip(f"{button.text()} ({sequence})")
            line.addWidget(button)
        line.addSpacing(10)
        self.target = QComboBox()
        self.target.setAccessibleName("Preview size or fullscreen display")
        self.target.setFixedWidth(186)
        for w, h in ((800, 500), (960, 600), (1280, 720)):
            self.target.addItem(f"{w} × {h} px", QSize(w, h))
        self.target.setCurrentIndex(1)
        for number, screen in enumerate(QGuiApplication.screens(), 1):
            self.target.addItem(f"Full screen {number}", screen)
            self.target.setItemData(
                self.target.count() - 1, screen.name(), Qt.ItemDataRole.ToolTipRole,
            )
        self.preview_button = _button("Preview", "preview")
        self.preview_button.clicked.connect(self.preview)
        line.addWidget(self.target)
        line.addWidget(self.preview_button)
        return bar

    def _sidebar(self) -> QWidget:
        side = QWidget()
        side.setObjectName("designer_layers")
        side.setFixedWidth(196)
        stack = QVBoxLayout(side)
        stack.setContentsMargins(12, 14, 12, 14)
        stack.setSpacing(9)
        self.defaults = _button("Screen defaults", "defaults")
        self.defaults.clicked.connect(lambda: self.select(""))
        stack.addWidget(self.defaults)
        stack.addSpacing(6)
        heading = QLabel("Layers")
        mark_text_role(heading, "sectionTitle")
        stack.addWidget(heading)
        self.layers = QListWidget()
        self.layers.setObjectName("layer_list")
        self.layers.setAccessibleName("Layers, front to back")
        self.layers.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.layers.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.layers.currentRowChanged.connect(self._select_row)
        stack.addWidget(self.layers, 1)
        layer_actions = QHBoxLayout()
        self.raise_layer = _button("Raise", "raise")
        self.lower_layer = _button("Lower", "lower")
        self.raise_layer.clicked.connect(lambda: self._layer(1))
        self.lower_layer.clicked.connect(lambda: self._layer(-1))
        layer_actions.addWidget(self.raise_layer)
        layer_actions.addWidget(self.lower_layer)
        stack.addLayout(layer_actions)
        self.remove_panel = _button("Remove panel", "remove_panel")
        self.remove_panel.clicked.connect(lambda: self._delete(self.edits.state.selected))
        stack.addWidget(self.remove_panel)
        self.add_panel = _button("Add panel", "add_panel")
        self.add_panel.clicked.connect(self._panel)
        stack.addWidget(self.add_panel)
        self.add_image = _button("Add picture…", "add_picture")
        self.add_image.setVisible(
            not self.appearance_only and self.edits.state.step.kind in {"instruction", "study"}
            and self.edits.state.step.layout_mode != "exact"
        )
        self.add_image.clicked.connect(self._add_picture)
        stack.addWidget(self.add_image)
        return side

    def _center(self) -> QWidget:
        desk = QWidget()
        desk.setObjectName("designer_desk")
        stack = QVBoxLayout(desk)
        stack.setContentsMargins(16, 14, 16, 14)
        tools = QHBoxLayout()
        self.columns = QSpinBox()
        self.columns.setAccessibleName("Grid columns")
        self.columns.setRange(0, 256)
        self.columns.setSpecialValueText("Auto")
        self.columns.setKeyboardTracking(False)
        self.columns.setFixedWidth(108)
        self.columns.valueChanged.connect(lambda value: self._change("columns", value or None))
        self.grid = QCheckBox("Grid")
        self.snap = QCheckBox("Snap")
        self.snap.setChecked(True)
        self.grid.toggled.connect(self._guides)
        self.snap.toggled.connect(self._guides)
        self.column_label = QLabel("Columns")
        tools.addWidget(self.column_label)
        tools.addWidget(self.columns)
        self.projected = QLabel("Approximate placement")
        self.projected.setToolTip("Playback keeps the calibrated task coordinates.")
        mark_text_role(self.projected, "metadata")
        tools.addWidget(self.projected)
        tools.addStretch()
        tools.addWidget(self.grid)
        tools.addWidget(self.snap)
        stack.addLayout(tools)
        self.board = DesignerBoard(desk)
        self.board.canvas.selected.connect(self.select)
        self.board.canvas.moved.connect(self._move)
        self.board.canvas.deleted.connect(self._delete)
        stack.addWidget(self.board, 1)
        self.message = QLabel()
        self.message.setObjectName("designer_problem")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setMaximumHeight(56)
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        stack.addWidget(self.message)
        self.reference = QLabel()
        mark_text_role(self.reference, "metadata")
        stack.addWidget(self.reference)
        return desk

    def _footer(self) -> QWidget:
        footer = QWidget()
        footer.setObjectName("designer_footer")
        row = QHBoxLayout(footer)
        row.setContentsMargins(16, 10, 16, 10)
        self.reset = _button("Reset page", "reset")
        self.reset.clicked.connect(self._reset)
        row.addWidget(self.reset)
        self.layouts = _button("Layouts…", "layouts")
        self.layouts.clicked.connect(self._open_layouts)
        self.layouts.setEnabled(self.layout_root is not None)
        if self.layout_root is None:
            self.layouts.setToolTip("Choose an FPVS Studio Root Folder in Settings.")
        row.addWidget(self.layouts)
        self.portable = _button("Replace local fonts", "portable")
        self.portable.setToolTip("Use Open Sans for every local font override on this page.")
        self.portable.clicked.connect(self._replace_fonts)
        row.addWidget(self.portable)
        row.addSpacing(10)
        info = QLabel(
            "Windows Studio uses saved layouts except on frame-timed screens."
        )
        info.setWordWrap(True)
        mark_text_role(info, "supporting")
        row.addWidget(info, 1)
        self.cancel = _button("Cancel", "cancel")
        self.cancel.clicked.connect(self.reject)
        self.apply = _button("Apply", "apply", primary=True)
        self.apply.clicked.connect(self.accept)
        row.addWidget(self.cancel)
        row.addWidget(self.apply)
        return footer

    def _guides(self) -> None:
        canvas = self.board.canvas
        canvas.snap = self.snap.isChecked()
        canvas.show_grid = self.grid.isChecked()
        canvas.update()

    def _switch(self, index: int) -> None:
        self.edits.select_page(str(self.pages.itemData(index)))
        self._refresh()

    def _history(self, forward: bool) -> None:
        self.edits.travel(forward=forward)
        self._refresh()

    def _reset(self) -> None:
        self.edits.save(None, "")
        self._refresh()

    def _replace_fonts(self) -> None:
        self.edits.replace_local_fonts()
        self._refresh()

    def _open_layouts(self) -> None:
        if self.layout_root is None:
            return
        state = self.edits.state
        target = self.target.currentData()
        size = target.size() if isinstance(target, QScreen) else target
        dialog = LayoutLibraryDialog(
            self.layout_root, state.step, state.page, self.edits.design,
            self.project_style, self.board.pictures, size, self,
        )
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_design is not None:
                self.edits.save(dialog.result_design, "")
                self._refresh()
        finally:
            dialog.deleteLater()

    def _layer(self, direction: int) -> None:
        self.edits.move_layer(direction)
        self._refresh()

    def _panel(self) -> None:
        self.edits.add_panel()
        self._refresh()

    def _delete(self, key: str) -> None:
        self.edits.delete_panel(key)
        self._refresh()

    def _add_picture(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Choose task picture", str(self.root_path / "stimuli"),
            "Pictures (*.jpg *.jpeg *.png)",
        )
        if filename:
            self.edits.add_image(Path(filename))
            self._refresh()

    def _move(self, key: str, box: Box) -> None:
        self.edits.change_element(key, box=box)
        self._refresh()

    def _change(self, name: str, value: Any) -> None:
        design = self.edits.design
        item = self._selected()
        if name == "text":
            self.edits.edit_text(value)
        elif name in ("background", "columns"):
            self.edits.save(design.model_copy(update={name: value}))
        elif name == "auto" and item:
            self.edits.change_element(item.id, box=None)
        elif name == "align_to" and item:
            self.edits.change_element(item.id, box=align_box(item, value, design))
        elif name in ("x", "y", "width", "height") and item:
            self.edits.change_element(item.id, box=item.box.model_copy(update={name: value}))
        else:
            self.edits.edit_style(name, value)
        self._refresh()

    def _selected(self) -> Element | None:
        return next((e for e in self._elements if e.id == self.edits.state.selected), None)

    def _select_row(self, row: int) -> None:
        if row >= 0:
            self.select(str(self.layers.item(row).data(Qt.ItemDataRole.UserRole)))

    def select(self, key: str) -> None:
        self.edits.select(key)
        item = self._selected()
        if item is None:
            self.edits.select("")
        design = self.edits.design
        self.board.view.rootObject().setProperty("inspected", self.edits.state.selected)
        self.board.canvas.set_scene(
            design.width, design.height, self._elements, self.edits.state.selected,
        )
        with QSignalBlocker(self.layers):
            row = next((i for i in range(self.layers.count())
                        if self.layers.item(i).data(Qt.ItemDataRole.UserRole) == key), -1)
            self.layers.setCurrentRow(row)
        self.remove_panel.setVisible(bool(item and item.kind == "panel"))
        for button, offset in ((self.raise_layer, -1), (self.lower_layer, 1)):
            neighbor = self.layers.item(row + offset) if row >= 0 else None
            button.setEnabled(bool(
                neighbor and item and (neighbor.data(Qt.ItemDataRole.UserRole) in design.panels)
                == (item.kind == "panel")
            ))
        editable = not self.appearance_only and key in {
            "heading", "prompt", "question", "answer", "submit",
        }
        self.inspector.display(
            design, item, text_editable=editable, task_font=self.edits.state.step.font_family,
            resolved=default_design(self.edits.state.step, design, self.project_style),
        )

    def _problem(self, error: Exception | None) -> None:
        if isinstance(error, ValidationError):
            detail = error.errors(include_input=False, include_url=False)[0]
            text = str(detail["msg"]).removeprefix("Value error, ")
        else:
            text = str(error) if error else ""
        self.message.setText(text)
        self.message.setToolTip(text)
        self.message.setVisible(bool(text))

    def _load_images(self) -> None:
        step = self.edits.state.step
        media = tuple((o.option_id, o.source_path, o.image_path, o.color_rgb)
                      for o in step.options)
        if media != self._media:
            pictures = load_pictures(self.root_path, step)
            self.board.pictures.clear()
            self.board.pictures.update(pictures)
            self._media = media

    def _refresh(self) -> None:
        state = self.edits.state
        design = default_design(state.step, self.edits.design, self.project_style)
        self.undo.setEnabled(bool(self.edits.undo))
        self.redo.setEnabled(bool(self.edits.redo))
        self.reset.setEnabled(state.page in state.step.screen_designs)
        raw = self.edits.design
        portable = portable_font_families()
        self.portable.setVisible(any(
            style.family and style.family not in portable
            for style in (raw.style, *(item.style for item in raw.elements.values()))
        ))
        captions = self.edits.pages
        for index in range(self.pages.count()):
            key = self.pages.itemData(index)
            if self.pages.itemText(index) != captions[key]:
                self.pages.setItemText(index, captions[key])
                self.pages.setItemData(index, captions[key], Qt.ItemDataRole.ToolTipRole)
        self.pages.setCurrentIndex(self.pages.findData(state.page))
        self.pages.setToolTip(self.pages.currentText())
        self.reference.setText(
            f"{design.width} × {design.height} px    ·    Arrows move    ·    "
            "Shift moves 10 px    ·    Alt bypasses snap"
        )
        with QSignalBlocker(self.columns):
            self.columns.setValue(design.columns or 0)
        try:
            self._elements = layout(state.step, state.page, design)
            self._load_images()
            self.board.show_page(
                design, self._elements, state.selected,
            )
        except (ValueError, OSError) as error:
            self._problem(error)
            self.board.hide()
            self.inspector.setEnabled(False)
            self.preview_button.setEnabled(False)
            self.apply.setEnabled(False)
            return
        self.board.show()
        self.inspector.setEnabled(True)
        exact = state.step.layout_mode == "exact" and state.step.kind != "questionnaire"
        self.projected.setVisible(exact)
        grid = not exact and any(
            e.id.startswith(("option-", "option_", "rating-")) for e in self._elements
        )
        self.column_label.setVisible(grid)
        self.columns.setVisible(grid)
        with QSignalBlocker(self.layers):
            self.layers.clear()
            ordered = sorted(self._elements, key=lambda e: (e.kind != "panel", e.layer))
            for element in reversed(ordered):
                caption = _caption(element)
                row = QListWidgetItem(" ".join(caption.split()))
                row.setToolTip(caption)
                row.setData(Qt.ItemDataRole.UserRole, element.id)
                self.layers.addItem(row)
        self.select(state.selected)
        try:
            build_screen(state.step, state.page, design)
        except ValueError as error:
            self._problem(error)
            self.apply.setEnabled(state.page not in state.step.screen_designs)
            self.preview_button.setEnabled(False)
        else:
            self._problem(None)
            self.apply.setEnabled(True)
            self.preview_button.setEnabled(True)

    def _view(self, page: str) -> ScreenView:
        step = self.edits.state.step
        design = default_design(step, step.screen_designs.get(page), self.project_style)
        screen = build_screen(step, page, design)
        target = self.target.currentData()
        size = target.size() if isinstance(target, QScreen) else target
        return ScreenView(screen, size=size, images=self.board.pictures)

    def preview(self) -> None:
        if self._preview is not None:
            return
        try:
            view = self._view(self.edits.state.page)
        except (ValueError, OSError) as error:
            self._problem(error)
            return
        self._problem(None)
        self._preview = view
        view.setTransientParent(self.windowHandle())
        view.setModality(Qt.WindowModality.WindowModal)
        view.submitted.connect(self._finish_preview)
        view.cancelled.connect(self._finish_preview)
        target = self.target.currentData()
        if isinstance(target, QScreen):
            view.setScreen(target)
            view.setPosition(target.geometry().topLeft())
            view.showFullScreen()
        else:
            view.show()
        view.requestActivate()

    def _finish_preview(self) -> None:
        # Defer destruction until the QML submit or close handler has returned.
        QTimer.singleShot(0, self._close_preview)

    def _close_preview(self) -> None:
        if self._preview is not None:
            view, self._preview = self._preview, None
            view.close()
            view.deleteLater()

    def accept(self) -> None:
        state = self.edits.state
        step = copy.deepcopy(state.step)
        try:
            for page in self.edits.pages:
                if page not in step.screen_designs:
                    continue
                step.screen_designs[page] = ScreenDesign.model_validate(step.screen_designs[page])
                view = self._view(page)
                view.deleteLater()
        except (ValueError, OSError) as error:
            if page != state.page:
                self.edits.select_page(page)
                self._refresh()
            self._problem(error)
            return
        self.result_step = step
        super().accept()

    def done(self, result: int) -> None:
        self._close_preview()
        super().done(result)
