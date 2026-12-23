"""Draft a special condition before adding it to the experiment."""

from __future__ import annotations

from secrets import randbelow
from typing import Any

from pydantic import ValidationError
from PySide6.QtCore import QRectF, QRegularExpression, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QHideEvent, QPainter, QPaintEvent, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStackedLayout,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.special_conditions import ExplicitDetection, fit_manual_targets
from fpvs_studio.core.trigger_codes import LOCKED_ODDBALL_TRIGGER_CODE
from fpvs_studio.gui.components import (
    DialogHeader,
    TextRole,
    apply_dialog_theme,
    mark_compact_action,
    mark_error_text,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
    mark_trial_role,
    widget_animation_duration,
)
from fpvs_studio.gui.design_system import resolve_studio_theme
from fpvs_studio.gui.detection_markers_dialog import DetectionMarkersDialog
from fpvs_studio.gui.detection_motion import PreviewValue
from fpvs_studio.gui.order_choices import populate_order_choices
from fpvs_studio.gui.workspace_icons import workspace_icon

_TRIAL_FIELDS = (
    ("trials", "Total trials", 1, 1000),
    ("target_trials", "Trials with oddball", 0, 1000),
    ("images_per_trial", "Images per trial", 1, 99),
    ("oddball_position", "Oddball position", 1, 99),
)


def _label(text: str, parent: QWidget, role: TextRole) -> QLabel:
    label = QLabel(text, parent)
    mark_text_role(label, role)
    return label


def _rule(parent: QWidget, *, vertical: bool = False) -> QFrame:
    line = QFrame(parent)
    line.setProperty("trialDivider", "true")
    if vertical:
        line.setFixedWidth(1)
    else:
        line.setFixedHeight(1)
    return line


class TrialPatterns(QWidget):
    """Show the position of the oddball on the same axis as the all-base trial."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setMinimumHeight(88)
        self.setAccessibleName("Image order within a trial")
        self.design: ExplicitDetection | None = None
        self.include_counts = True
        self.marker = PreviewValue(self)

    def show_design(
        self, design: ExplicitDetection | None, *, include_counts: bool = True,
    ) -> None:
        previous = self.design
        if not design or not previous or previous.images_per_trial != design.images_per_trial:
            self.marker.move_to(design.oddball_position if design else 0, animate=False)
        elif previous.oddball_position != design.oddball_position:
            self.marker.move_to(
                design.oddball_position, animate=not self._compact(design.images_per_trial),
            )
        self.design = design
        self.include_counts = include_counts
        description = "Check the oddball position."
        if design:
            description = f"Oddball at {design.oddball_position} of {design.images_per_trial}."
            if include_counts:
                description += (
                    f" {design.trials - design.target_trials} all-base trials,"
                    f" {design.target_trials} with an oddball."
                )
        self.setAccessibleDescription(description)
        self.update()

    def _label_width(self) -> int:
        return self.fontMetrics().horizontalAdvance("1000 with oddball") + 12

    def _compact(self, count: int) -> bool:
        available = self.width() - self._label_width()
        return available / count < max(20, self.fontMetrics().horizontalAdvance("99") + 8)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        design = self.design
        if design is None:
            return
        theme = resolve_studio_theme(self.window().palette())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = Qt.AlignmentFlag.AlignCenter
        n = design.images_per_trial
        target = design.oddball_position
        label_width = self._label_width()
        available = self.width() - label_width
        # The same columns always cover the same image positions in both rows.
        compact = self._compact(n)
        positions = (
            [(1, target - 1), (target, target), (target + 1, n)] if compact else
            [(i, i) for i in range(1, n + 1)]
        )
        positions = [(a, b) for a, b in positions if a <= b]
        step = available / len(positions)
        top = (self.height() - 88) / 2
        for column, (first, last) in enumerate(positions):
            rect = QRectF(label_width + column * step, top, step, 20)
            color = theme.primary if first == last == target else theme.text_secondary
            painter.setPen(QColor(color))
            painter.drawText(rect, center, str(first) if first == last else f"{first}–{last}")
        for row, count in enumerate((design.trials - design.target_trials, design.target_trials)):
            y = top + 22 + row * 36
            painter.setPen(QColor(theme.text_primary))
            label = "With oddball" if row else "All base"
            if self.include_counts:
                label = f"{count} {label.lower()}"
            painter.drawText(
                QRectF(0, y, label_width, 30),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label,
            )
            for column, (first, last) in enumerate(positions):
                present = design.is_oddball(first, target_present=bool(row))
                box = QRectF(label_width + column * step + 2, y, step - 4, 30)
                painter.setPen(Qt.PenStyle.NoPen)
                fill = theme.primary if present and compact else theme.surface_alt
                painter.setBrush(QColor(fill))
                painter.drawRoundedRect(box, 4, 4)
                if compact:
                    painter.setPen(QColor(theme.selected_text if present else theme.text_primary))
                    text = "Oddball" if present else f"{last - first + 1} base"
                    painter.drawText(box, center, text)
        if not compact:
            # The destination number changes immediately. Only the marker travels.
            x = label_width + (self.marker.value - 1) * step + 2
            box = QRectF(x, top + 58, step - 4, 30)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.primary))
            painter.drawRoundedRect(box, 4, 4)
            painter.setBrush(QColor(theme.selected_text))
            painter.drawEllipse(box.center(), 4, 4)
        painter.end()


class _TrialCell(QToolButton):
    """A short underline identifies changed roles without covering the trial number."""

    emphasis = 0.0

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        if self.emphasis <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.palette().windowText())
        width = min(self.width() - 6, 18) * self.emphasis
        tick = QRectF((self.width() - width) / 2, self.height() - 5, width, 2)
        painter.drawRoundedRect(tick, 1, 1)
        painter.end()


class TrialOrderPreview(QWidget):
    """Show two rows at a time, with a bounded widget count even for 1,000 trials."""

    swapped = Signal(int, int)
    COLUMNS = 20
    PAGE_SIZE = COLUMNS * 2

    def __init__(self, parent: QWidget, mode: QComboBox) -> None:
        super().__init__(parent)
        self._mode = mode
        self._manual = False
        self._selected: int | None = None
        self._changed: list[_TrialCell] = []
        self._highlight = QVariantAnimation(self)
        self._highlight.valueChanged.connect(self._emphasize)
        self._clear = QTimer(self)
        self._clear.setSingleShot(True)
        self._clear.timeout.connect(self._reset_highlight)
        self.order: tuple[bool, ...] = ()
        self.start = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        controls = QHBoxLayout()
        title = _label("Trial order", self, "sectionTitle")
        title.setBuddy(mode)
        controls.addWidget(title)
        controls.addSpacing(6)
        controls.addWidget(mode)
        controls.addStretch()
        header = QHBoxLayout()
        header.setSpacing(8)
        for oddball, caption in ((True, "With oddball"), (False, "All base")):
            swatch = QLabel(self)
            swatch.setFixedSize(12, 12)
            mark_trial_role(swatch, oddball)
            header.addWidget(swatch)
            header.addWidget(_label(caption, self, "supporting"))
        header.addSpacing(8)
        self.guide = _label("", self, "supporting")
        header.addWidget(self.guide)
        header.addStretch()
        theme = resolve_studio_theme(parent.palette())
        self.previous = QPushButton(workspace_icon("left", theme.text_primary), "", self)
        self.previous.setAccessibleName("Previous trials")
        self.previous.clicked.connect(lambda: self._page(-1))
        self.range_label = _label("", self, "body")
        self.next = QPushButton(workspace_icon("right", theme.text_primary), "", self)
        self.next.setAccessibleName("Next trials")
        self.next.clicked.connect(lambda: self._page(1))
        self.shuffle = QPushButton(workspace_icon("shuffle", theme.primary), "Shuffle again", self)
        self.shuffle.setToolTip("Shuffle only which trials contain an oddball.")
        for button in (self.previous, self.next, self.shuffle):
            button.setAutoDefault(False)
            mark_secondary_action(button)
            mark_compact_action(button, inline=True)
        for button in (self.previous, self.next):
            button.setToolTip(button.accessibleName())
            button.setFixedWidth(32)
        pager = QHBoxLayout()
        pager.setSpacing(4)
        pager.addWidget(self.previous)
        pager.addWidget(self.range_label)
        pager.addWidget(self.next)
        controls.addWidget(self.shuffle)
        controls.addLayout(pager)
        layout.addLayout(controls)
        layout.addLayout(header)

        grid = QGridLayout()
        grid.setSpacing(4)
        self.cells = []
        for index in range(self.PAGE_SIZE):
            cell = _TrialCell(self)
            cell.setProperty("trialCell", "true")
            cell.setCheckable(True)
            cell.setEnabled(False)
            cell.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            cell.clicked.connect(lambda _, i=index: self._select(i))
            cell.setFixedHeight(28)
            cell.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            grid.addWidget(cell, index // self.COLUMNS, index % self.COLUMNS)
            grid.setColumnStretch(index % self.COLUMNS, 1)
            self.cells.append(cell)
        self.hint = _label("", self, "supporting")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cells = QWidget(self)
        cells.setLayout(grid)
        grid.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedLayout()
        self.pages.addWidget(cells)
        self.pages.addWidget(self.hint)
        layout.addLayout(self.pages)

    def show_design(self, design: ExplicitDetection | None) -> None:
        mode = self._mode.currentData()
        editable = bool(design and 0 < design.target_trials < design.trials)
        manual = mode == "manual" and editable
        self.shuffle.setVisible(mode != "manual")
        self.shuffle.setEnabled(mode != "manual" and editable)
        self.shuffle.setText("New example" if mode == "new" else "Shuffle again")
        self.shuffle.setToolTip(
            "Preview another order. Each participant gets a new draw." if mode == "new" else
            "Replace the saved trial order for all participants."
        )
        order = design.trial_order() if design else ()
        if self.order == order and self._manual == manual:
            self._update_guide()
            return
        self._manual = manual
        self._selected = None
        self._update_guide()
        previous = self.order
        if len(order) != len(previous):
            self.start = 0
        self.order = order
        self._page(0)
        if self.isVisible() and len(order) == len(previous):
            self._changed = [
                cell for i, cell in enumerate(self.cells, self.start)
                if i < len(order) and order[i] != previous[i]
            ]
            if self._changed:
                duration = widget_animation_duration(self, 140)
                if duration:
                    self._highlight.setDuration(duration * 2 + 600)
                    fraction = duration / self._highlight.duration()
                    self._highlight.setKeyValues([
                        (0.0, 0.25), (fraction, 1.0), (1.0 - fraction, 1.0), (1.0, 0.0),
                    ])
                    self._highlight.start()
                else:
                    self._emphasize(1.0)
                    self._clear.start(740)

    def _update_guide(self) -> None:
        text = ""
        if self._manual:
            text = "Select two trials to swap their roles."
            if self._selected is not None:
                role = "an all-base" if self.order[self._selected] else "an oddball"
                text = f"Swap trial {self._selected + 1} with {role} trial."
        elif self._mode.currentData() == "new" and self.shuffle.isEnabled():
            text = "Example order only"
        self.guide.setText(text)

    def _select(self, offset: int) -> None:
        index = self.start + offset
        first = self._selected
        if first is not None and self.order[first] != self.order[index]:
            self._selected = None
            self.swapped.emit(first, index)
            return
        self._selected = None if first == index else index
        self._update_guide()
        self._page(0)

    def _emphasize(self, amount: float) -> None:
        for cell in self._changed:
            cell.emphasis = amount
            cell.update()

    def _reset_highlight(self) -> None:
        self._highlight.stop()
        self._clear.stop()
        self._emphasize(0.0)
        self._changed.clear()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self._reset_highlight()
        super().hideEvent(event)

    def _page(self, step: int) -> None:
        self._reset_highlight()
        self.start += self.PAGE_SIZE * step
        end = min(len(self.order), self.start + self.PAGE_SIZE)
        paged = len(self.order) > self.PAGE_SIZE
        for widget in (self.previous, self.next, self.range_label):
            widget.setVisible(paged)
        visible = f"{self.start + 1}–{end}"
        self.range_label.setText(visible)
        self.range_label.setAccessibleName(f"Trials {visible} of {len(self.order)}")
        self.range_label.setToolTip(self.range_label.accessibleName())
        self.previous.setEnabled(self.start > 0)
        self.next.setEnabled(end < len(self.order))
        for index, cell in enumerate(self.cells, self.start):
            active = self._manual and index < end
            cell.setEnabled(active)
            cell.setChecked(index == self._selected)
            cell.setFocusPolicy(Qt.FocusPolicy.StrongFocus if active else Qt.FocusPolicy.NoFocus)
            cell.setCursor(
                Qt.CursorShape.PointingHandCursor if active else Qt.CursorShape.ArrowCursor
            )
            if index >= end:
                cell.setText("")
                mark_trial_role(cell, None)
                cell.setToolTip("")
                cell.setAccessibleName("")
                continue
            present = self.order[index]
            role = "With oddball" if present else "All base"
            label = f"Trial {index + 1} · {role}"
            cell.setText(str(index + 1))
            cell.setAccessibleName(label)
            cell.setToolTip(label)
            mark_trial_role(cell, present)


class ExplicitDetectionDialog(QDialog):
    """Keep partially edited designs isolated until the researcher chooses Apply."""

    def __init__(
        self, parent: QWidget, existing: ExplicitDetection | None = None, *,
        project_image_mode: str = "new",
        occupied_marker_codes: set[int] | None = None,
        condition_code: int | None = None,
        target_code: int = LOCKED_ODDBALL_TRIGGER_CODE,
        include_marker_controls: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setPalette(parent.palette())
        self.setWindowTitle("Explicit detection")
        self.setMinimumSize(720, 520)
        self.resize(810, 610)
        self.design: ExplicitDetection | None = None
        initial = existing or ExplicitDetection(trial_seed=randbelow(2**31))
        self._marker_codes = initial.event_markers
        self._occupied_marker_codes = (occupied_marker_codes or set()) | {target_code}
        self._condition_code = condition_code
        self._target_code = target_code
        if condition_code is not None:
            self._occupied_marker_codes.add(condition_code)
        self._trial_seed = initial.trial_seed
        self._example_seed = randbelow(2**31)
        self._manual_targets = initial.manual_targets
        if initial.trial_order_mode == "manual" and self._manual_targets is None:
            self._manual_targets = tuple(i for i, v in enumerate(initial.trial_order(), 1) if v)
        self._legacy_image_mode = "new" if project_image_mode == "new" else "fixed"
        self.numbers: dict[str, QLineEdit] = {}
        self.options: dict[str, QCheckBox] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(0)
        heading = QHBoxLayout()
        heading.setSpacing(8)
        heading.addWidget(DialogHeader("Explicit detection", parent=self), 1)
        self.marker_summary = _label("", self, "metadata")
        heading.addWidget(self.marker_summary)
        self.event_markers = QPushButton("EEG markers…", self)
        self.event_markers.setObjectName("detection_event_markers")
        self.event_markers.setAutoDefault(False)
        mark_secondary_action(self.event_markers)
        mark_compact_action(self.event_markers, inline=True)
        self.event_markers.clicked.connect(self._edit_event_markers)
        heading.addWidget(self.event_markers)
        self.marker_summary.setVisible(include_marker_controls)
        self.event_markers.setVisible(include_marker_controls)
        self.gamepad_setup = QPushButton("Yes / No buttons…", self)
        mark_secondary_action(self.gamepad_setup)
        mark_compact_action(self.gamepad_setup, inline=True)
        self.gamepad_setup.setAutoDefault(False)
        self.gamepad_setup.clicked.connect(self._setup_gamepad)
        layout.addLayout(heading)
        self._separate(layout)

        study = QHBoxLayout()
        study.setSpacing(20)
        study.addLayout(self._settings(initial), 4)
        study.addWidget(_rule(self, vertical=True))
        study.addLayout(self._sequence(initial), 6)
        layout.addLayout(study)
        self._separate(layout)

        self.trial_order = QComboBox(self)
        self.trial_order.setAccessibleName("Trial order")
        self.trial_order.setObjectName("detection_trial_order")
        populate_order_choices(self.trial_order, trials=True)
        self.trial_order.setCurrentIndex(self.trial_order.findData(initial.trial_order_mode))
        self.order_preview = TrialOrderPreview(self, self.trial_order)
        self.setTabOrder(self.trial_order, self.order_preview.shuffle)
        self.setTabOrder(self.order_preview.shuffle, self.order_preview.previous)
        self.setTabOrder(self.order_preview.previous, self.order_preview.next)
        self.order_preview.shuffle.clicked.connect(self._reshuffle)
        self.order_preview.swapped.connect(self._swap_trials)
        self.trial_order.currentIndexChanged.connect(self._trial_mode_changed)
        self.image_order.currentIndexChanged.connect(self._refresh)
        layout.addWidget(self.order_preview)
        self._separate(layout)

        layout.addLayout(self._response(initial))
        self._separate(layout)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.summary = _label("", self, "supporting")
        self.summary.setWordWrap(True)
        footer.addWidget(self.summary, 1)
        self.error = QLabel(self)
        self.error.setWordWrap(True)
        self.error.setPalette(self.palette())
        mark_error_text(self.error)
        footer.addWidget(self.error, 1)
        self.cancel = QPushButton("Cancel", self)
        self.cancel.clicked.connect(self.reject)
        mark_secondary_action(self.cancel)
        footer.addWidget(self.cancel)
        self.apply = QPushButton("Apply changes" if existing else "Add condition", self)
        mark_primary_action(self.apply)
        self.apply.setDefault(True)
        self.apply.clicked.connect(self.accept)
        footer.addWidget(self.apply)
        layout.addLayout(footer)
        for field in self.numbers.values():
            field.textChanged.connect(self._refresh)
        for check in self.options.values():
            check.toggled.connect(self._refresh)
        self.question.textChanged.connect(self._refresh)
        self.question.textChanged.connect(self.question.setToolTip)
        self.question.setToolTip(self.question.text())
        apply_dialog_theme(self)
        self._refresh()
        self.setTabOrder(self.options["gamepad"], self.gamepad_setup)
        if include_marker_controls:
            self.setTabOrder(self.gamepad_setup, self.event_markers)
            self.setTabOrder(self.event_markers, self.cancel)
        else:
            self.setTabOrder(self.gamepad_setup, self.cancel)
        self.numbers["trials"].setFocus()

    def _edit_event_markers(self) -> None:
        editor = DetectionMarkersDialog(
            self, self._marker_codes, occupied_codes=self._occupied_marker_codes,
            condition_code=self._condition_code, target_code=self._target_code,
            target_position=self.design.oddball_position if self.design else None,
        )
        try:
            if editor.exec():
                self._marker_codes = editor.codes
                self._refresh()
        finally:
            editor.deleteLater()

    def _setup_gamepad(self) -> None:
        from fpvs_studio.gui.gamepad_dialog import GamepadDialog

        editor = GamepadDialog(self)
        try:
            if editor.exec():
                self.options["gamepad"].setChecked(not editor.cleared)
        finally:
            editor.deleteLater()

    def _separate(self, layout: QVBoxLayout) -> None:
        layout.addStretch()
        layout.addWidget(_rule(self))
        layout.addStretch()

    def _settings(self, initial: ExplicitDetection) -> QGridLayout:
        fields = QGridLayout()
        fields.setHorizontalSpacing(12)
        fields.setVerticalSpacing(4)
        fields.addWidget(_label("Trial design", self, "sectionTitle"), 0, 0, 1, 2)
        fields.setRowStretch(1, 1)
        fields.setRowStretch(4, 1)
        for index, (key, caption, low, high) in enumerate(_TRIAL_FIELDS):
            field = QLineEdit(str(getattr(initial, key)), self)
            field.setObjectName("detection_" + key)
            field.setValidator(QRegularExpressionValidator(QRegularExpression("[0-9]+"), field))
            field.setInputMethodHints(Qt.InputMethodHint.ImhDigitsOnly)
            field.setProperty("trialRange", "true")
            field.setPlaceholderText(f"{low}–{high}")
            field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            caption_label = _label(caption, self, "body")
            caption_label.setBuddy(field)
            row, column = divmod(index, 2)
            fields.addWidget(caption_label, 2 + 3 * row, column)
            fields.addWidget(field, 3 + 3 * row, column)
            fields.setColumnStretch(column, 1)
            self.numbers[key] = field
        return fields

    def _sequence(self, initial: ExplicitDetection) -> QVBoxLayout:
        section = QVBoxLayout()
        section.setSpacing(5)
        heading = QHBoxLayout()
        heading.addWidget(_label("Image sequence", self, "sectionTitle"), 1)
        heading.addWidget(self._option(initial, "show_fixation", "Show fixation cross"))
        section.addLayout(heading)
        self.preview = TrialPatterns(self)
        self.position_hint = _label("", self, "supporting")
        self.position_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.position_hint.setWordWrap(True)
        self.patterns = QStackedLayout()
        self.patterns.addWidget(self.preview)
        self.patterns.addWidget(self.position_hint)
        section.addLayout(self.patterns, 1)
        choices = QHBoxLayout()
        choices.setSpacing(8)
        label = _label("Image order", self, "body")
        self.image_order = QComboBox(self)
        self.image_order.setObjectName("detection_image_order")
        self.image_order.setAccessibleName("Image order")
        self.image_order.setToolTip(
            "For this condition, Sequential follows filename order in each folder."
        )
        self.image_order.setAccessibleDescription(self.image_order.toolTip())
        populate_order_choices(self.image_order, images=True)
        mode = initial.image_order or self._legacy_image_mode
        self.image_order.setCurrentIndex(self.image_order.findData(mode))
        self.image_order.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        label.setBuddy(self.image_order)
        choices.addWidget(label)
        choices.addWidget(self.image_order, 1)
        section.addLayout(choices)
        return section

    def _response(self, initial: ExplicitDetection) -> QVBoxLayout:
        response = QVBoxLayout()
        response.setSpacing(8)
        question_label = _label("Question after every trial", self, "sectionTitle")
        response.addWidget(question_label)
        self.question = QLineEdit(initial.question, self)
        self.question.setObjectName("detection_question")
        self.question.setMaxLength(500)
        self.question.setCursorPosition(0)
        question_label.setBuddy(self.question)
        response.addWidget(self.question)
        methods = QHBoxLayout()
        methods.setSpacing(24)
        methods.addWidget(self._option(initial, "keyboard", "Keyboard (Y / N)"))
        methods.addWidget(self._option(initial, "mouse", "Mouse (Yes / No)"))
        methods.addWidget(self._option(initial, "gamepad", "Gamepad"))
        methods.addWidget(self.gamepad_setup)
        methods.addStretch()
        response.addLayout(methods)
        self.options["gamepad"].setToolTip(
            "Assign Yes and No on this computer. Check the buttons before each visit."
        )
        return response

    def _option(self, design: ExplicitDetection, key: str, caption: str) -> QCheckBox:
        option = QCheckBox(caption, self)
        option.setObjectName("detection_" + key)
        option.setChecked(getattr(design, key))
        self.options[key] = option
        return option

    def _trial_mode_changed(self) -> None:
        if self.trial_order.currentData() == "manual" and self._manual_targets is None:
            order = self.order_preview.order
            if order:
                self._manual_targets = tuple(i for i, present in enumerate(order, 1) if present)
        self._refresh()

    def _swap_trials(self, first: int, second: int) -> None:
        order = list(self.order_preview.order)
        order[first], order[second] = order[second], order[first]
        self._manual_targets = tuple(i for i, present in enumerate(order, 1) if present)
        self._refresh()

    def _reshuffle(self) -> None:
        if self.design is None or not self.order_preview.shuffle.isEnabled():
            return
        seed = randbelow(2**31)
        while self.design.trial_order(seed) == self.order_preview.order:
            seed = (seed + 1) % 2**31
        if self.trial_order.currentData() == "new":
            self._example_seed = seed
        else:
            self._trial_seed = seed
        self._refresh()

    def _refresh(self) -> None:
        data: dict[str, Any] = {}
        issues: dict[str, str] = {}
        for key, caption, low, high in _TRIAL_FIELDS:
            field = self.numbers[key]
            # Avoid truncating a paste or converting an unbounded digit string.
            digits = field.text().lstrip("0") or "0"
            if field.hasAcceptableInput() and len(digits) <= len(str(high)):
                value = int(digits)
                if low <= value <= high:
                    data[key] = value
                    continue
            data[key] = None
            issues[key] = f"{caption} must be between {low} and {high}."
        data.update({key: box.isChecked() for key, box in self.options.items()})
        data["question"] = self.question.text()
        data["event_markers"] = self._marker_codes
        self.marker_summary.setText(
            "Every image" if self._marker_codes is not None else "Start and oddballs"
        )
        self.event_markers.setAccessibleDescription(self.marker_summary.text())
        data["trial_seed"] = self._trial_seed
        data["image_order"] = self.image_order.currentData()
        data["trial_order_mode"] = self.trial_order.currentData()
        if (data["trial_order_mode"] == "manual" and self._manual_targets is not None
                and data["trials"] is not None and data["target_trials"] is not None
                and data["target_trials"] <= data["trials"]):
            data["manual_targets"] = fit_manual_targets(
                self._manual_targets, data["trials"], data["target_trials"],
            )
        try:
            self.design = None if issues else ExplicitDetection.model_validate(data)
        except ValidationError as exc:
            self.design = None
            message = exc.errors()[0]["msg"].removeprefix("Value error, ")
            self.error.setText(message if self.question.text().strip() else "Enter a question.")
        else:
            self.error.clear()
        if self.design is None:
            self.summary.clear()
        else:
            recipe = self.design
            self.summary.setText(
                f"{recipe.image_count} images   ·   {recipe.image_count - recipe.target_trials} "
                f"base   ·   {recipe.target_trials} oddball   ·   {recipe.trials} questions"
            )
        # Keep the footer layout stable when the range hint is in the preview.
        self.summary.setVisible(not self.error.text())
        self.error.setVisible(bool(self.error.text()))
        self._update_previews(data, issues)
        self.apply.setEnabled(self.design is not None)

    def _update_previews(self, data: dict[str, Any], issues: dict[str, str]) -> None:
        """An incomplete question or one bad field should not erase both diagrams."""

        counts_issue = issues.get("trials") or issues.get("target_trials")
        position_issue = issues.get("images_per_trial") or issues.get("oddball_position")
        counts_ok = not counts_issue and data["target_trials"] <= data["trials"]
        position_ok = not position_issue and data["oddball_position"] <= data["images_per_trial"]
        preview = self.design
        if preview is None:
            # Validate only the parts each diagram uses. Never save this projection.
            values = {"trial_seed": self._trial_seed, "trial_order_mode": data["trial_order_mode"]}
            if counts_ok:
                values.update(
                    trials=data["trials"], target_trials=data["target_trials"],
                    manual_targets=data.get("manual_targets"),
                )
            if position_ok:
                values.update(
                    images_per_trial=data["images_per_trial"],
                    oddball_position=data["oddball_position"],
                )
            preview = ExplicitDetection.model_validate(values)
        if not position_ok:
            self.position_hint.setText(
                position_issue
                or f"Choose an oddball position from 1 to {data['images_per_trial']}."
            )
        self.patterns.setCurrentIndex(0 if position_ok else 1)
        self.preview.show_design(preview if position_ok else None, include_counts=counts_ok)
        order = self.order_preview
        if not counts_ok:
            order.hint.setText(
                counts_issue or f"Choose between 0 and {data['trials']} trials with an oddball."
            )
        order.pages.setCurrentIndex(0 if counts_ok else 1)
        if preview.trial_order_mode == "new":
            preview = preview.model_copy(update={"trial_seed": self._example_seed})
        order.show_design(preview if counts_ok else None)
        if self.design is None:
            order.shuffle.setEnabled(False)
