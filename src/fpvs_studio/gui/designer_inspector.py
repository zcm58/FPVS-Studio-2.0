"""Screen defaults, element overrides and reference-pixel placement."""

from __future__ import annotations

from functools import partial
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFocusEvent, QFontDatabase
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.participant_design import ElementLayout, ScreenDesign
from fpvs_studio.core.participant_portability import portable_font_families
from fpvs_studio.core.participant_screen import Box, Element, Screen
from fpvs_studio.gui.components import ColorPickerButton, mark_secondary_action, mark_text_role
from fpvs_studio.gui.participant_screen import _resolve


def add_participant_fonts(combo: QComboBox) -> None:
    """Keep family names as data so a menu label never changes the saved style."""
    available = {"Open Sans", *QFontDatabase.families()}
    portable = portable_font_families()
    for name in sorted(available & portable):
        combo.addItem(name, name)
    local = sorted(available - portable)
    if local:
        combo.insertSeparator(combo.count())
    for name in local:
        combo.addItem(f"{name} (local only)", name)
        combo.setItemData(
            combo.count() - 1,
            f"{name} must be installed on this computer. "
            "For a portable study, choose Arial or Open Sans.",
            Qt.ItemDataRole.ToolTipRole,
        )


class _TextEditor(QPlainTextEdit):
    committed = Signal(str)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        if self.document().isModified():
            self.document().setModified(False)
            self.committed.emit(self.toPlainText())


def _title(name: str) -> QLabel:
    title = QLabel(name)
    mark_text_role(title, "sectionTitle")
    return title


def _spin(label: str, low: int, high: int) -> QSpinBox:
    field = QSpinBox()
    field.setRange(low, high)
    field.setKeyboardTracking(False)
    field.setAccessibleName(label)
    return field


class Inspector(QScrollArea):
    changed = Signal(str, object)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._sync = False
        self._key = ""
        self.setWidgetResizable(True)
        self.setObjectName("designer_inspector")
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setFixedWidth(318)
        panel = QWidget()
        panel.setObjectName("designer_properties")
        self.setWidget(panel)
        stack = QVBoxLayout(panel)
        stack.setContentsMargins(16, 14, 16, 18)
        stack.setSpacing(10)
        self.heading = _title("Screen defaults")
        stack.addWidget(self.heading)
        self.content = _TextEditor()
        self.content.setObjectName("designer_content")
        self.content.setAccessibleName("Participant text")
        self.content.setFixedHeight(76)
        self.content.setTabChangesFocus(True)
        self.content.committed.connect(partial(self._send, "text"))
        stack.addWidget(self.content)

        self.geometry_group = QWidget()
        grid = QGridLayout(self.geometry_group)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(7)
        grid.setVerticalSpacing(7)
        self.position: dict[str, QSpinBox] = {}
        grid.addWidget(QLabel("Position and size (px)"), 0, 0, 1, 4)
        for index, name in enumerate(("x", "y", "width", "height")):
            row, col = 1 + index // 2, (index % 2) * 2
            field = _spin(name.title() + " in reference pixels", 0, 16384)
            field.setObjectName("designer_" + name)
            axis = QLabel(name[0].upper())
            axis.setBuddy(field)
            grid.addWidget(axis, row, col)
            grid.addWidget(field, row, col + 1)
            field.valueChanged.connect(partial(self._send, name))
            self.position[name] = field
        self.align_to = QComboBox()
        self.align_to.setAccessibleName("Align to screen")
        for label, value in (
            ("Align to screen…", ""), ("Left edge", "left"), ("Horizontal center", "center"),
            ("Right edge", "right"), ("Top edge", "top"), ("Vertical center", "middle"),
            ("Bottom edge", "bottom"),
        ):
            self.align_to.addItem(label, value)
        self.align_to.activated.connect(self._align)
        self.auto = QPushButton("Auto position")
        mark_secondary_action(self.auto)
        self.auto.clicked.connect(lambda: self._send("auto", None))
        grid.addWidget(self.align_to, 3, 0, 1, 2)
        grid.addWidget(self.auto, 3, 2, 1, 2)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        stack.addWidget(self.geometry_group)

        self.background = ColorPickerButton("#122333", title="Screen background")
        self.background.color_changed.connect(partial(self._send, "background"))
        self.background_row = QWidget()
        background = QHBoxLayout(self.background_row)
        background.setContentsMargins(0, 0, 0, 0)
        background.addWidget(QLabel("Background"))
        background.addWidget(self.background, 1)
        stack.addWidget(self.background_row)
        self.subtitle = _title("Appearance")
        stack.addWidget(self.subtitle)
        self.style_fields: dict[str, QWidget] = {}
        self.rows: dict[str, tuple[QWidget, QToolButton]] = {}
        for key, label in (
            ("family", "Font"), ("size", "Size (px)"), ("bold", "Weight"),
            ("align", "Alignment"), ("line_height", "Line height"),
            ("color", "Text"), ("fill", "Fill"), ("accent", "Accent"),
            ("padding", "Inset (px)"), ("radius", "Radius (px)"),
        ):
            widget = self._style_field(key, label)
            widget.setObjectName("designer_" + key)
            widget.setAccessibleName(label)
            widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            widget.setMinimumWidth(108)
            self.style_fields[key] = widget
            line = QWidget()
            row_layout = QHBoxLayout(line)
            row_layout.setContentsMargins(0, 0, 0, 0)
            caption = QLabel(label)
            caption.setFixedWidth(78)
            caption.setBuddy(widget)
            row_layout.addWidget(caption)
            row_layout.addWidget(widget, 1)
            clear = QToolButton()
            clear.setAutoRaise(True)
            clear.setFixedWidth(44)
            clear.setAccessibleName("Reset " + label)
            clear.setToolTip("Remove this override and inherit the default.")
            clear.clicked.connect(partial(self._reset, key))
            row_layout.addWidget(clear)
            self.rows[key] = line, clear
            stack.addWidget(line)
        stack.addStretch()
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def _send(self, key: str, value: object) -> None:
        if not self._sync:
            self.changed.emit(key, value)

    def _reset(self, key: str) -> None:
        self._send(key, None)

    def _align(self, index: int) -> None:
        action = self.align_to.itemData(index)
        self.align_to.setCurrentIndex(0)
        if action:
            self._send("align_to", action)

    def _style_field(self, key: str, label: str) -> QWidget:
        if key in ("color", "fill", "accent"):
            swatch = ColorPickerButton("#122333", title=label)
            swatch.color_changed.connect(partial(self._send, key))
            return swatch
        if key in ("family", "bold", "align"):
            combo = QComboBox()
            combo.addItem("By role", None)
            if key == "family":
                add_participant_fonts(combo)
            elif key == "bold":
                combo.addItem("Regular", False)
                combo.addItem("Bold", True)
            else:
                for name in ("left", "center", "right"):
                    combo.addItem(name.title(), name)
            combo.activated.connect(lambda index: self._send(key, combo.itemData(index)))
            return combo
        if key == "line_height":
            real = QDoubleSpinBox()
            real.setRange(0.5, 4)
            real.setSingleStep(0.05)
            real.setKeyboardTracking(False)
            real.valueChanged.connect(partial(self._send, key))
            return real
        number = _spin(label, 1 if key == "size" else 0, 1024 if key == "size" else 8192)
        number.valueChanged.connect(partial(self._send, key))
        return number

    def display(
        self, design: ScreenDesign, item: Element | None, *, text_editable: bool, task_font: str,
        resolved: ScreenDesign | None = None,
    ) -> None:
        self._sync = True
        try:
            key = item.id if item else ""
            if self._key != key:
                self.verticalScrollBar().setValue(0)
                self._key = key
            self.background_row.setVisible(not item)
            self.background.set_color(design.background)
            self.geometry_group.setVisible(bool(item))
            self.content.setVisible(text_editable)
            override = design.elements.get(key, ElementLayout())
            self.auto.setEnabled(override.box is not None)
            self.auto.setVisible(key not in design.panels)
            style = override.style if item else design.style
            base = Screen.model_construct(
                width=design.width, height=design.height, background=design.background,
                style=(resolved or design).style, elements=(),
            )
            sample = item or Element.model_construct(
                id="sample", kind="instructions", box=Box(x=0, y=0, width=400, height=90),
                text="Sample",
            )
            defaults = _resolve(base, sample, QSize(design.width, design.height), validate=False)
            if not base.style.family and (not item or not item.style.family):
                defaults["family"] = task_font
            if item:
                name = {"question": "Question", "answer": "Text response",
                        "feedback": "Selection warning"}.get(key, item.kind.title())
                self.heading.setText(name)
                if text_editable and self.content.toPlainText() != item.text:
                    self.content.setPlainText(item.text)
                box = item.box
                for name, span in (("x", design.width - box.width),
                                   ("y", design.height - box.height),
                                   ("width", design.width - box.x),
                                   ("height", design.height - box.y)):
                    field = self.position[name]
                    field.setRange(int(name in ("width", "height")), span)
                    field.setValue(getattr(box, name))
            else:
                self.heading.setText("Screen defaults")
            for name, (row, reset) in self.rows.items():
                if item and item.kind == "panel":
                    row.setVisible(name in {"fill", "radius"})
                elif item and item.image_key and not item.text:
                    row.setVisible(name in {"fill", "radius", "padding", "align"} or (
                        item.kind == "choice" and name in {"accent", "color"}
                    ))
                else:
                    row.setVisible(True)
                explicit = getattr(style, name)
                reset.setText("Reset" if explicit is not None else "Auto")
                reset.setEnabled(explicit is not None)
                inherited = defaults[name] if item or name not in ("bold", "align") else None
                self._show_value(name, explicit if explicit is not None else inherited, design)
        finally:
            self._sync = False

    def _show_value(self, name: str, value: Any, design: ScreenDesign) -> None:
        field = self.style_fields[name]
        if isinstance(field, QComboBox):
            field.setCurrentIndex(max(0, field.findData(value)))
            field.setToolTip(field.currentText())
        elif isinstance(field, ColorPickerButton):
            field.set_color(design.background if value == "transparent" else value)
            if value == "transparent":
                field.setText("No fill")
            else:
                field.setText(str(value).upper())
        elif isinstance(field, (QDoubleSpinBox, QSpinBox)):
            field.setValue(value)
