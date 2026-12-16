"""Draft a special condition before adding it to the experiment."""

from __future__ import annotations

from secrets import randbelow
from typing import Any

from pydantic import ValidationError
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.special_conditions import ExplicitDetection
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
)
from fpvs_studio.gui.design_system import resolve_studio_theme
from fpvs_studio.gui.workspace_icons import workspace_icon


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

    def show_design(
        self, design: ExplicitDetection | None, *, include_counts: bool = True,
    ) -> None:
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
        label_width = painter.fontMetrics().horizontalAdvance("1000 with oddball") + 12
        available = self.width() - label_width
        # The same columns always cover the same image positions in both rows.
        compact = available / n < max(20, painter.fontMetrics().horizontalAdvance("99") + 8)
        positions = (
            [(1, target - 1), (target, target), (target + 1, n)] if compact else
            [(i, i) for i in range(1, n + 1)]
        )
        positions = [(a, b) for a, b in positions if a <= b]
        step = available / len(positions)
        top = (self.height() - 88) / 2
        for column, (first, last) in enumerate(positions):
            rect = QRectF(label_width + column * step, top, step, 20)
            painter.setPen(QColor(theme.text_secondary))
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
                painter.setBrush(QColor(theme.primary if present else theme.surface_alt))
                painter.drawRoundedRect(box, 4, 4)
                if compact:
                    painter.setPen(QColor(theme.selected_text if present else theme.text_primary))
                    text = "Oddball" if present else f"{last - first + 1} base"
                    painter.drawText(box, center, text)
                elif present:
                    painter.setBrush(QColor(theme.selected_text))
                    painter.drawEllipse(box.center(), 4, 4)
        painter.end()


class TrialOrderPreview(QWidget):
    """Show two rows at a time, with a bounded widget count even for 1,000 trials."""

    COLUMNS = 20
    PAGE_SIZE = COLUMNS * 2

    def __init__(self, parent: QWidget, shuffle_trials: QCheckBox) -> None:
        super().__init__(parent)
        self.order: tuple[bool, ...] = ()
        self.start = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(_label("Trial order", self, "sectionTitle"))
        header.addSpacing(4)
        for oddball, caption in ((True, "With oddball"), (False, "All base")):
            swatch = QLabel(self)
            swatch.setFixedSize(12, 12)
            mark_trial_role(swatch, oddball)
            header.addWidget(swatch)
            header.addWidget(_label(caption, self, "supporting"))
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
        self.shuffle.setToolTip("Change only the order of trials with and without an oddball.")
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
        header.addLayout(pager)
        header.addStretch()
        header.addWidget(shuffle_trials)
        header.addWidget(self.shuffle)
        layout.addLayout(header)

        grid = QGridLayout()
        grid.setSpacing(4)
        self.cells = []
        for index in range(self.PAGE_SIZE):
            cell = QLabel(self)
            cell.setAlignment(Qt.AlignmentFlag.AlignCenter)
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
        self.shuffle.setEnabled(bool(
            design and design.shuffle_trials and 0 < design.target_trials < design.trials
        ))
        order = design.trial_order() if design else ()
        if self.order == order:
            return
        if len(order) != len(self.order):
            self.start = 0
        self.order = order
        self._page(0)

    def _page(self, step: int) -> None:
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
            if index >= end:
                cell.clear()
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
        self, parent: QWidget, existing: ExplicitDetection | None = None,
    ) -> None:
        super().__init__(parent)
        self.setPalette(parent.palette())
        self.setWindowTitle("Explicit detection")
        self.setMinimumSize(720, 520)
        self.resize(810, 610)
        self.design: ExplicitDetection | None = None
        initial = existing or ExplicitDetection(trial_seed=randbelow(2**31))
        self._trial_seed = initial.trial_seed
        self.numbers: dict[str, QSpinBox] = {}
        self.options: dict[str, QCheckBox] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(0)
        heading = QHBoxLayout()
        heading.setSpacing(8)
        heading.addWidget(DialogHeader("Explicit detection", parent=self), 1)
        lock = QLabel(self)
        theme = resolve_studio_theme(self.palette())
        lock.setPixmap(workspace_icon("lock", theme.text_secondary).pixmap(16))
        heading.addWidget(lock)
        heading.addWidget(_label("Setup only. Trial playback is unavailable.", self, "supporting"))
        layout.addLayout(heading)
        self._separate(layout)

        study = QHBoxLayout()
        study.setSpacing(20)
        study.addLayout(self._settings(initial), 4)
        study.addWidget(_rule(self, vertical=True))
        study.addLayout(self._sequence(initial), 6)
        layout.addLayout(study)
        self._separate(layout)

        shuffle = self._option(initial, "shuffle_trials", "Shuffle trial order")
        self.order_preview = TrialOrderPreview(self, shuffle)
        self.setTabOrder(self.order_preview.next, shuffle)
        self.setTabOrder(shuffle, self.order_preview.shuffle)
        self.order_preview.shuffle.clicked.connect(self._reshuffle)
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
        for spin in self.numbers.values():
            spin.valueChanged.connect(self._refresh)
        for check in self.options.values():
            check.toggled.connect(self._refresh)
        self.question.textChanged.connect(self._refresh)
        self.question.textChanged.connect(self.question.setToolTip)
        self.question.setToolTip(self.question.text())
        apply_dialog_theme(self)
        self._refresh()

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
        for index, (key, caption, low, high) in enumerate((
            ("trials", "Total trials", 1, 1000),
            ("target_trials", "Trials with oddball", 0, 1000),
            ("images_per_trial", "Images per trial", 1, 99),
            ("oddball_position", "Oddball position", 1, 99),
        )):
            spin = QSpinBox(self)
            spin.setObjectName("detection_" + key)
            spin.setRange(low, high)
            spin.setValue(getattr(initial, key))
            caption_label = _label(caption, self, "body")
            caption_label.setBuddy(spin)
            row, column = divmod(index, 2)
            fields.addWidget(caption_label, 2 + 3 * row, column)
            fields.addWidget(spin, 3 + 3 * row, column)
            fields.setColumnStretch(column, 1)
            self.numbers[key] = spin
        return fields

    def _sequence(self, initial: ExplicitDetection) -> QVBoxLayout:
        section = QVBoxLayout()
        section.setSpacing(8)
        section.addWidget(_label("Image sequence", self, "sectionTitle"))
        self.preview = TrialPatterns(self)
        self.position_hint = _label("", self, "supporting")
        self.position_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.patterns = QStackedLayout()
        self.patterns.addWidget(self.preview)
        self.patterns.addWidget(self.position_hint)
        section.addLayout(self.patterns, 1)
        choices = QHBoxLayout()
        choices.setSpacing(16)
        choices.addWidget(self._option(initial, "shuffle_images", "Shuffle image order"))
        choices.addWidget(self._option(initial, "show_fixation", "Show fixation cross"))
        choices.addStretch()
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
        methods.addWidget(_label("Answer with", self, "supporting"))
        methods.addWidget(self._option(initial, "keyboard", "Y / N keys"))
        methods.addWidget(self._option(initial, "mouse", "Click Yes or No"))
        methods.addWidget(self._option(initial, "gamepad", "Gamepad"))
        methods.addStretch()
        response.addLayout(methods)
        self.options["gamepad"].setToolTip(
            "Save the gamepad preference. Button assignment and hardware testing are pending."
        )
        return response

    def _option(self, design: ExplicitDetection, key: str, caption: str) -> QCheckBox:
        option = QCheckBox(caption, self)
        option.setObjectName("detection_" + key)
        option.setChecked(getattr(design, key))
        self.options[key] = option
        return option

    def _reshuffle(self) -> None:
        if self.design is None or not self.order_preview.shuffle.isEnabled():
            return
        seed = randbelow(2**31)
        while self.design.trial_order(seed) == self.order_preview.order:
            seed = (seed + 1) % 2**31
        self._trial_seed = seed
        self._refresh()

    def _refresh(self) -> None:
        data: dict[str, Any] = {key: spin.value() for key, spin in self.numbers.items()}
        data.update({key: box.isChecked() for key, box in self.options.items()})
        data["question"] = self.question.text()
        data["trial_seed"] = self._trial_seed
        try:
            self.design = ExplicitDetection.model_validate(data)
        except ValidationError as exc:
            self.design = None
            message = exc.errors()[0]["msg"].removeprefix("Value error, ")
            self.error.setText(message if self.question.text().strip() else "Enter a question.")
            self.summary.clear()
        else:
            self.error.clear()
            recipe = self.design
            self.summary.setText(
                f"{recipe.image_count} images   ·   {recipe.image_count - recipe.target_trials} "
                f"base   ·   {recipe.target_trials} oddball   ·   {recipe.trials} questions"
            )
        self.summary.setVisible(self.design is not None)
        self.error.setVisible(self.design is None)
        self._update_previews(data)
        self.apply.setEnabled(self.design is not None)

    def _update_previews(self, data: dict[str, Any]) -> None:
        """An incomplete question or one bad field should not erase both diagrams."""

        counts_ok = data["target_trials"] <= data["trials"]
        position_ok = data["oddball_position"] <= data["images_per_trial"]
        preview = self.design
        if preview is None:
            # Validate only the parts each diagram uses. Never save this projection.
            values = {"trial_seed": self._trial_seed, "shuffle_trials": data["shuffle_trials"]}
            if counts_ok:
                values.update(trials=data["trials"], target_trials=data["target_trials"])
            if position_ok:
                values.update(
                    images_per_trial=data["images_per_trial"],
                    oddball_position=data["oddball_position"],
                )
            preview = ExplicitDetection.model_validate(values)
        if not position_ok:
            self.position_hint.setText(
                f"Choose an oddball position from 1 to {data['images_per_trial']}."
            )
        self.patterns.setCurrentIndex(0 if position_ok else 1)
        self.preview.show_design(preview if position_ok else None, include_counts=counts_ok)
        order = self.order_preview
        if not counts_ok:
            order.hint.setText(f"Choose between 0 and {data['trials']} trials with an oddball.")
        order.pages.setCurrentIndex(0 if counts_ok else 1)
        order.show_design(preview if counts_ok else None)
        if self.design is None:
            order.shuffle.setEnabled(False)
