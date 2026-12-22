"""Fixation-task authoring widgets for the FPVS Studio GUI."""

from __future__ import annotations

from pydantic import ValidationError
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.models import FixationCue, FixationTaskSettings, PeripheralFixation
from fpvs_studio.core.peripheral_fixation import fixation_rectangles
from fpvs_studio.core.randomization import supports_independent_randomization
from fpvs_studio.core.validation import ConditionFixationGuidance
from fpvs_studio.gui.components import (
    PAGE_SECTION_GAP,
    FiniteDoubleSpinBox,
    SectionCard,
    apply_fixation_settings_theme,
    mark_compact_action,
    mark_secondary_action,
)
from fpvs_studio.gui.design_system import contrast_ratio, elide_middle
from fpvs_studio.gui.dialog_motion import open_dialog_from
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.window_helpers import (
    _FIXATION_FEASIBILITY_TOOLTIP_TEXT,
    _color_text,
    _select_color_combo_value,
    _set_form_row_visible,
    _show_error_dialog,
)
from fpvs_studio.gui.workspace_icons import color_swatch

_LAYOUT_NAMES = {
    "cross": "Fixation cross",
    "vertical_bars": "Vertical bars",
    "horizontal_bars": "Horizontal bars",
    "border": "Screen border",
}
_RULE_NAMES = {
    "both": "Both bars together",
    "single": "Exactly one bar",
    "any": "One or both bars",
}


def fixation_name(settings: FixationTaskSettings) -> str:
    return _LAYOUT_NAMES[settings.peripheral.layout if settings.peripheral else "cross"]


def fixation_rule_summary(settings: FixationTaskSettings) -> str:
    task = settings.peripheral
    if task is None or not settings.show_cross:
        return ""
    if task.layout == "border":
        return "The whole border changes together."
    if not settings.enabled:
        return "Color changes are off."
    low = high = settings.changes_per_sequence
    if settings.target_count_mode == "randomized":
        low, high = settings.target_count_min, settings.target_count_max
    if not high:
        return "Set changes in Fixation to schedule targets."
    if task.rule == "any":
        return "Every color change is a target."
    if high == 1:
        return "A single change is always a target. Use at least two for distractors."

    def amount(first: int, last: int, label: str) -> str:
        return (f"{first} {label}{'' if first == 1 else 's'}" if first == last
                else f"{first}–{last} {label}s")

    first, last = task.target_count(low), task.target_count(high)
    targets = amount(first, last, "target")
    distractors = amount(low - first, high - last, "distractor")
    return f"{targets} and {distractors} per condition."


def fixation_review(settings: FixationTaskSettings) -> str:
    task = settings.peripheral
    if task is None:
        return ""
    parts = [fixation_name(settings), f"{task.thickness_px} px"]
    if task.sides and settings.enabled:
        parts.append(_RULE_NAMES[task.rule])
        if task.rule != "any":
            parts.append(fixation_rule_summary(settings))
    return " · ".join(parts)


_BASE_COLOR_OPTIONS = (("Blue", "#0000FF"), ("White", "#FFFFFF"))
_TARGET_COLOR_OPTIONS = (("Red", "#FF0000"),)
_DEFAULT_BASE_COLOR = "#0000FF"
_DEFAULT_TARGET_COLOR = "#FF0000"
_BASE_COLOR_TOOLTIP = "Fixation color between changes."
_TARGET_COLOR_TOOLTIP = (
    "Color shown during a change."
)
_RESPONSE_KEY_TOOLTIP = (
    "Participants press this key when a target appears."
)
_KEYBOARD_ROWS = (
    (
        ("`", "`"),
        ("1", "1"),
        ("2", "2"),
        ("3", "3"),
        ("4", "4"),
        ("5", "5"),
        ("6", "6"),
        ("7", "7"),
        ("8", "8"),
        ("9", "9"),
        ("0", "0"),
        ("-", "-"),
        ("=", "="),
        ("Backspace", "backspace"),
    ),
    (
        ("Tab", "tab"),
        ("Q", "q"),
        ("W", "w"),
        ("E", "e"),
        ("R", "r"),
        ("T", "t"),
        ("Y", "y"),
        ("U", "u"),
        ("I", "i"),
        ("O", "o"),
        ("P", "p"),
        ("[", "["),
        ("]", "]"),
        ("\\", "\\"),
    ),
    (
        ("A", "a"),
        ("S", "s"),
        ("D", "d"),
        ("F", "f"),
        ("G", "g"),
        ("H", "h"),
        ("J", "j"),
        ("K", "k"),
        ("L", "l"),
        (";", ";"),
        ("'", "'"),
        ("Enter", "enter"),
    ),
    (
        ("Z", "z"),
        ("X", "x"),
        ("C", "c"),
        ("V", "v"),
        ("B", "b"),
        ("N", "n"),
        ("M", "m"),
        (",", ","),
        (".", "."),
        ("/", "/"),
    ),
    (("Space", "space"),),
)


def _preview_color(color_text: str, *, fallback: str) -> QColor:
    color = QColor(color_text)
    if color.isValid():
        return color
    return QColor(fallback)


def _settings_section(title: str, body: QWidget, *, parent: QWidget) -> QFrame:
    section = QFrame(parent)
    section.setObjectName(f"fixation_{title.lower()}_section")
    section.setProperty("fixationSettingsSection", "true")
    layout = QVBoxLayout(section)
    layout.setContentsMargins(10, 8, 10, 8)
    layout.setSpacing(6)
    title_label = QLabel(title, section)
    title_label.setProperty("sectionCardRole", "title")
    title_label.setProperty("fixationSettingsSectionTitle", "true")
    title_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    layout.addWidget(title_label)
    layout.addWidget(body, 0, Qt.AlignmentFlag.AlignTop)
    layout.addStretch(1)
    return section


def _color_combo(*, object_name: str, tooltip: str, parent: QWidget) -> QComboBox:
    combo = QComboBox(parent)
    combo.setObjectName(object_name)
    combo.setToolTip(tooltip)
    return combo


def _populate_color_combo(combo: QComboBox, options: tuple[tuple[str, str], ...]) -> None:
    combo.setProperty("presetCount", len(options))
    for label, color in options:
        combo.addItem(color_swatch(color), label, userData=color)
    combo.addItem("Custom…")


def _selected_color(
    combo: QComboBox, previous: str | tuple[int, int, int],
) -> str | tuple[int, int, int]:
    value = str(combo.currentData())
    return previous if value == _color_text(previous) else value


def _change_count(row: ConditionFixationGuidance) -> str:
    count = row.recommended_max_color_changes_per_condition
    return "1 change" if count == 1 else f"{count} changes"


def _fixation_settings_error_message(error: Exception) -> str | None:
    if not isinstance(error, ValidationError):
        return None
    for issue in error.errors():
        message = str(issue.get("msg", ""))
        if "target_count_min" in message and "target_count_max" in message:
            return (
                "Minimum changes per condition cannot be higher than maximum changes. "
                "Lower Minimum changes or increase Maximum changes, then try again."
            )
    return None


class ResponseKeyPickerPopover(QFrame):
    """Transient keyboard-style picker for fixation response keys."""

    key_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("response_key_picker_popover")
        self._key_buttons: dict[str, QPushButton] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)
        for row_index, row in enumerate(_KEYBOARD_ROWS):
            row_layout = QHBoxLayout()
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(4)
            if row_index == len(_KEYBOARD_ROWS) - 1:
                row_layout.addStretch(1)
            if row_index in {2, 3}:
                row_layout.addSpacing(18 if row_index == 2 else 34)
            for label, key in row:
                button = QPushButton(label, self)
                button.setObjectName(f"response_key_{key}_button")
                button.setToolTip(f"Assign {label} to fixation responses.")
                button.setMinimumHeight(28)
                if key == "space":
                    button.setMinimumWidth(150)
                elif len(label) > 1:
                    button.setMinimumWidth(74)
                else:
                    button.setMinimumWidth(36)
                button.clicked.connect(lambda _checked=False, value=key: self._select_key(value))
                self._key_buttons[key] = button
                row_layout.addWidget(button)
            row_layout.addStretch(1)
            layout.addLayout(row_layout)

    def key_button(self, key: str) -> QPushButton | None:
        return self._key_buttons.get(key)

    def key_values(self) -> set[str]:
        return set(self._key_buttons)

    def _select_key(self, key: str) -> None:
        self.key_selected.emit(key)
        self.close()


class FixationCrossPreview(QWidget):
    """Preview changes and the expected response without playing the stimulus stream."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("fixation_cross_preview")
        self.setMinimumSize(220, 150)
        self.setMaximumHeight(300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.background_color = "#000000"
        self.base_color = _DEFAULT_BASE_COLOR
        self.target_color = _DEFAULT_TARGET_COLOR
        self.cross_size_px = 44
        self.line_width_px = 3
        self.show_cross = True
        self.peripheral: PeripheralFixation | None = None
        self.scored = True

    def set_preview_settings(
        self,
        *,
        background_color: str,
        base_color: str,
        target_color: str,
        cross_size_px: int,
        line_width_px: int,
        show_cross: bool = True,
        peripheral: PeripheralFixation | None = None,
        scored: bool = True,
    ) -> None:
        self.background_color = background_color
        self.base_color = base_color
        self.target_color = target_color
        self.cross_size_px = cross_size_px
        self.line_width_px = line_width_px
        self.show_cross = show_cross
        self.peripheral = peripheral
        self.scored = scored
        self.setAccessibleName("Fixation preview")
        self.setAccessibleDescription(
            _RULE_NAMES[peripheral.rule] if peripheral and peripheral.sides
            else "Whole border changes" if peripheral else "Cross changes color"
        )
        self.update()

    def preview_state(self) -> tuple[str, str, str, int, int]:
        return (
            self.background_color,
            self.base_color,
            self.target_color,
            self.cross_size_px,
            self.line_width_px,
        )

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        background = _preview_color(self.background_color, fallback="#000000")
        painter.fillRect(self.rect(), background)
        caption_color = QColor(
            "#000000" if contrast_ratio("#000000", background.name()) >= 4.5 else "#FFFFFF"
        )
        if not self.show_cross:
            painter.setPen(caption_color)
            text = "Fixation off" if self.peripheral else "Fixation cross off"
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, text)
            return

        if self.peripheral is not None:
            self._paint_peripheral(painter, self.peripheral)
            return

        half_width = max(1, self.width() // 2)
        centers = (
            (half_width // 2, self.height() // 2),
            (half_width + half_width // 2, self.height() // 2),
        )
        labels = (("Default", self.base_color), ("Change", self.target_color))
        max_cross_size = max(8, min(half_width, self.height()) - 56)
        cross_size = max(4, min(self.cross_size_px, max_cross_size))
        line_width = max(1, min(self.line_width_px, 24))

        painter.setPen(caption_color)
        painter.drawText(0, 10, half_width, 20, Qt.AlignmentFlag.AlignCenter, labels[0][0])
        painter.drawText(
            half_width,
            10,
            half_width,
            20,
            Qt.AlignmentFlag.AlignCenter,
            labels[1][0],
        )

        for center, (_label, color_text) in zip(centers, labels, strict=True):
            pen = QPen(_preview_color(color_text, fallback="#FFFFFF"))
            pen.setWidth(line_width)
            pen.setCapStyle(Qt.PenCapStyle.SquareCap)
            painter.setPen(pen)
            center_x, center_y = center
            radius = cross_size // 2
            painter.drawLine(center_x - radius, center_y, center_x + radius, center_y)
            painter.drawLine(center_x, center_y - radius, center_x, center_y + radius)


    def _paint_peripheral(self, painter: QPainter, task: PeripheralFixation) -> None:
        # Separate small screens make simultaneous and one-sided changes comparable
        # without relying on color alone or introducing a repeating flash in Setup.
        painter.fillRect(self.rect(), self.palette().window())
        painter.setPen(self.palette().windowText().color())
        examples: list[tuple[str, FixationCue | None]] = [("Default", None)]
        rows = 2 if task.sides and self.height() >= 270 else 1
        if task.sides:
            if rows == 2:
                examples.append(("Both bars", task.cue_for("both")))
                for side in task.sides:
                    examples.append((f"{side.title()} only", task.cue_for(side)))
            else:
                examples.extend([
                    ("One bar", task.cue_for(task.sides[0])), ("Both bars", task.cue_for("both")),
                ])
        else:
            examples.append(("Change", task.cue_for("border")))
        columns = len(examples) // rows
        cell = self.width() // columns
        row_height = self.height() // rows
        width = max(24, min(cell - 20, (row_height - 64) * 16 // 9))
        height = width * 9 // 16
        # Keep thin edges legible even when the monitor is scaled down.
        thickness = max(3, min(height // 3, round(width * task.thickness_px / 640)))
        sample = task.model_copy(update={"thickness_px": thickness})
        rectangles = fixation_rectangles(sample, width, height)
        for index, (label, cue) in enumerate(examples):
            left = cell * (index % columns)
            center_y = row_height * (index // columns) + row_height // 2
            x, y = left + (cell - width) // 2, center_y - height // 2
            painter.drawText(left, y - 28, cell, 24, Qt.AlignmentFlag.AlignCenter, label)
            painter.fillRect(x, y, width, height, QColor(self.background_color))
            for side, dx, dy, w, h in rectangles:
                changed = cue and cue.region in (side, "both")
                color = self.target_color if changed else self.base_color
                painter.fillRect(x + dx, y + dy, w, h, QColor(color))
            if cue and self.scored:
                answer = "Press" if cue.role == "target" else "Wait"
                painter.drawText(
                    left, y + height + 4, cell, 24, Qt.AlignmentFlag.AlignCenter, answer,
                )


class FixationSettingsEditor(QWidget):
    """Reusable fixation-task settings editor."""

    def __init__(
        self,
        document: ProjectDocument,
        *,
        schedule_row_behavior: str = "hide",
        layout_mode: str = "grid",
        title: str = "Fixation Cross Task",
        subtitle: str | None = "Task enablement, behavior, timing, response, and appearance.",
        compact: bool = False,
        framed: bool = True,
        show_preview: bool = False,
        preview_dialog: bool = False,
        section_mode: str = "all",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if schedule_row_behavior not in {"hide", "disable"}:
            raise ValueError(f"Unsupported schedule_row_behavior: {schedule_row_behavior}")
        if layout_mode not in {"grid", "single_column"}:
            raise ValueError(f"Unsupported fixation layout mode: {layout_mode}")
        if section_mode not in {"all", "fixation", "response"}:
            raise ValueError(f"Unsupported fixation section mode: {section_mode}")
        self._document = document
        self._schedule_row_behavior = schedule_row_behavior
        self._layout_mode = layout_mode
        self._section_mode = section_mode
        card_margin_y = 6 if compact else 10
        card_spacing = 5 if compact else 8
        form_spacing = 8 if compact and not preview_dialog else 7
        section_spacing = 12 if compact and not preview_dialog else 8

        self.task_combo = QComboBox(self)
        self.task_combo.setObjectName("fixation_task_combo")
        self.task_combo.setAccessibleName("Fixation task")
        for layout_key, label in _LAYOUT_NAMES.items():
            self.task_combo.addItem(label, layout_key)
        self.task_combo.currentIndexChanged.connect(self._select_task)
        self.rule_combo = QComboBox(self)
        self.rule_combo.setObjectName("fixation_rule_combo")
        self.rule_combo.setAccessibleName("Respond to")
        for rule, label in _RULE_NAMES.items():
            self.rule_combo.addItem(label, rule)
        self.rule_combo.currentIndexChanged.connect(
            lambda: self._change_task(rule=self.rule_combo.currentData())
        )
        self.target_share = QSpinBox(self)
        self.target_share.setObjectName("fixation_target_share")
        self.target_share.setRange(1, 99)
        self.target_share.setSuffix("%")
        self.target_share.setAccessibleName("Target share")
        self.target_share.setToolTip(
            "Targets require a response. Distractors are changes to ignore.\n"
            "Studio rounds to the nearest change. With two or more changes,\n"
            "each condition gets at least one of each."
        )
        self.target_share.valueChanged.connect(
            lambda value: self._change_task(target_percent=value)
        )
        self.thickness = QSpinBox(self)
        self.thickness.setObjectName("fixation_thickness")
        self.thickness.setRange(1, 200)
        self.thickness.setAccessibleName("Thickness in pixels")
        self.thickness.valueChanged.connect(lambda value: self._change_task(thickness_px=value))
        self.rule_note = QLabel(self)
        self.rule_note.setObjectName("fixation_rule_note")
        self.rule_note.setWordWrap(True)
        self.rule_note.setMinimumWidth(0)
        self.rule_note.setProperty("setupMetricLabel", "true")

        self.fixation_enabled_checkbox = QCheckBox(
            "Enable fixation color changes per condition", self
        )
        self.fixation_enabled_checkbox.setObjectName("fixation_enabled_checkbox")
        self.fixation_enabled_checkbox.stateChanged.connect(self._on_fixation_enabled_toggled)
        self.fixation_enabled_checkbox.setVisible(False)
        self.show_cross_checkbox = QCheckBox("Show fixation cross", self)
        self.show_cross_checkbox.setObjectName("show_fixation_cross_checkbox")
        self.show_cross_checkbox.setToolTip(
            "Turning fixation off also disables color changes, scoring and the tutorial."
        )
        self.show_cross_checkbox.toggled.connect(self._apply_cross_visibility)

        self.fixation_accuracy_checkbox = QCheckBox(
            "Enable fixation accuracy task",
            self,
        )
        self.fixation_accuracy_checkbox.setObjectName("fixation_accuracy_checkbox")
        self.fixation_accuracy_checkbox.stateChanged.connect(self._on_fixation_controls_changed)
        self.fixation_accuracy_checkbox.setVisible(section_mode in {"all", "response"})
        self._recommended_change_cap: int | None = None
        self._feasible_change_cap: int | None = None

        self.target_count_mode_combo = QComboBox(self)
        self.target_count_mode_combo.setObjectName("target_count_mode_combo")
        self.target_count_mode_combo.addItem("Same number per condition", userData="fixed")
        self.target_count_mode_combo.addItem("Vary within a range", userData="randomized")
        self.target_count_mode_combo.setAccessibleName("Number of color changes")
        count_tooltip = "Choose a fixed count or a range for each presentation."
        if supports_independent_randomization(document.project):
            count_tooltip += (
                " Display & Session controls whether counts and timing repeat across participants."
            )
        self.target_count_mode_combo.setToolTip(count_tooltip)
        self.target_count_mode_combo.setAccessibleDescription(count_tooltip)
        self.target_count_mode_combo.currentIndexChanged.connect(
            self._on_fixation_controls_changed
        )

        self.changes_per_sequence_spin = QSpinBox(self)
        self.changes_per_sequence_spin.setObjectName("changes_per_sequence_spin")
        self.changes_per_sequence_spin.setRange(0, 1000)
        self.changes_per_sequence_spin.valueChanged.connect(self._apply_fixation_settings)

        self.target_count_min_spin = QSpinBox(self)
        self.target_count_min_spin.setObjectName("target_count_min_spin")
        self.target_count_min_spin.setRange(0, 1000)
        self.target_count_min_spin.valueChanged.connect(self._apply_fixation_settings)

        self.target_count_max_spin = QSpinBox(self)
        self.target_count_max_spin.setObjectName("target_count_max_spin")
        self.target_count_max_spin.setRange(0, 1000)
        self.target_count_max_spin.valueChanged.connect(self._apply_fixation_settings)

        for spin in (
            self.changes_per_sequence_spin, self.target_count_min_spin, self.target_count_max_spin,
        ):
            spin.setKeyboardTracking(False)

        self.no_repeat_count_checkbox = QCheckBox(
            "Use different change counts in consecutive runs",
            self,
        )
        self.no_repeat_count_checkbox.setObjectName("no_immediate_repeat_count_checkbox")
        self.no_repeat_count_checkbox.stateChanged.connect(self._apply_fixation_settings)

        self.target_duration_spin = QSpinBox(self)
        self.target_duration_spin.setObjectName("target_duration_spin")
        self.target_duration_spin.setRange(0, 10000)
        self.target_duration_spin.valueChanged.connect(self._apply_fixation_settings)

        self.min_gap_spin = QSpinBox(self)
        self.min_gap_spin.setObjectName("min_gap_spin")
        self.min_gap_spin.setRange(0, 10000)
        self.min_gap_spin.setToolTip(
            "Leave this gap before the first change, between changes and\n"
            "after the last. For two seconds, enter 2000 ms."
        )
        self.min_gap_spin.setAccessibleDescription(self.min_gap_spin.toolTip())
        self.min_gap_spin.valueChanged.connect(self._apply_fixation_settings)

        self.pre_stream_fixation_spin = FiniteDoubleSpinBox(minimum=0.0, parent=self)
        self.pre_stream_fixation_spin.setObjectName("pre_stream_fixation_seconds_spin")
        self.pre_stream_fixation_spin.setSingleStep(0.25)
        self.pre_stream_fixation_spin.setSuffix(" s")
        self.pre_stream_fixation_spin.setToolTip("Time from Continue to the first stimulus.")
        self.pre_stream_fixation_spin.valueChanged.connect(self._apply_pre_stream_fixation)

        self.max_gap_spin = QSpinBox(self)
        self.max_gap_spin.setObjectName("max_gap_spin")
        self.max_gap_spin.setRange(0, 10000)
        self.max_gap_spin.setVisible(False)

        self.base_color_combo = _color_combo(
            object_name="fixation_base_color_combo",
            tooltip=_BASE_COLOR_TOOLTIP,
            parent=self,
        )
        _populate_color_combo(self.base_color_combo, _BASE_COLOR_OPTIONS)
        self.base_color_combo.currentIndexChanged.connect(
            lambda: self._change_color(self.base_color_combo)
        )

        self.target_color_combo = _color_combo(
            object_name="fixation_target_color_combo",
            tooltip=_TARGET_COLOR_TOOLTIP,
            parent=self,
        )
        _populate_color_combo(self.target_color_combo, _TARGET_COLOR_OPTIONS)
        self.target_color_combo.currentIndexChanged.connect(
            lambda: self._change_color(self.target_color_combo)
        )

        self.response_key_edit = QLineEdit(self)
        self.response_key_edit.setObjectName("response_key_edit")
        self.response_key_edit.setReadOnly(True)
        self.response_key_edit.setToolTip(_RESPONSE_KEY_TOOLTIP)
        self.response_key_edit.setText("space")
        self.response_key_edit.setMinimumWidth(72)
        self.response_key_button = QPushButton("Choose Key...", self)
        self.response_key_button.setObjectName("response_key_choose_button")
        self.response_key_button.setToolTip(_RESPONSE_KEY_TOOLTIP)
        self.response_key_button.setMinimumWidth(112)
        mark_secondary_action(self.response_key_button)
        self.response_key_button.clicked.connect(self._show_response_key_picker)
        self.response_key_popover = ResponseKeyPickerPopover(self)
        self.response_key_popover.key_selected.connect(self._set_response_key)

        self.response_window_spin = QDoubleSpinBox(self)
        self.response_window_spin.setObjectName("response_window_seconds_spin")
        self.response_window_spin.setRange(0.1, 10.0)
        self.response_window_spin.setDecimals(2)
        self.response_window_spin.setSingleStep(0.1)
        self.response_window_spin.valueChanged.connect(
            lambda value: self._update_fixation(response_window_seconds=value)
        )

        self.cross_size_spin = QSpinBox(self)
        self.cross_size_spin.setObjectName("cross_size_spin")
        self.cross_size_spin.setRange(1, 1000)
        self.cross_size_spin.valueChanged.connect(
            lambda value: self._update_fixation(cross_size_px=value)
        )

        self.line_width_spin = QSpinBox(self)
        self.line_width_spin.setObjectName("line_width_spin")
        self.line_width_spin.setRange(1, 1000)
        self.line_width_spin.valueChanged.connect(
            lambda value: self._update_fixation(line_width_px=value)
        )

        if framed:
            self.fixation_panel: SectionCard | QWidget = SectionCard(
                title=title,
                subtitle=subtitle,
                object_name="fixation_settings_panel",
                parent=self,
            )
            self.fixation_panel.card_layout.setContentsMargins(
                12,
                card_margin_y,
                12,
                card_margin_y,
            )
            self.fixation_panel.card_layout.setSpacing(card_spacing)
            fixation_panel_layout = self.fixation_panel.body_layout
        else:
            self.fixation_panel = QWidget(self)
            self.fixation_panel.setObjectName("fixation_settings_panel")
            fixation_panel_layout = QVBoxLayout(self.fixation_panel)
            fixation_panel_layout.setContentsMargins(0, 0, 0, 0)
        fixation_panel_layout.setSpacing(PAGE_SECTION_GAP if not framed else section_spacing)

        enablement_layout = QVBoxLayout() if compact else QHBoxLayout()
        enablement_layout.setContentsMargins(0, 0, 0, 0)
        enablement_layout.setSpacing(5 if compact else 6)
        if section_mode in {"all", "fixation"}:
            self.fixation_enabled_checkbox.setParent(self.fixation_panel)
            enablement_layout.addWidget(self.show_cross_checkbox)
        if not compact:
            enablement_layout.addStretch(1)

        self.fixation_behavior_group = QWidget(self.fixation_panel)
        self.fixation_behavior_layout = QFormLayout(self.fixation_behavior_group)
        self.fixation_behavior_layout.setVerticalSpacing(form_spacing)
        self.fixation_behavior_layout.addRow("Fixation task", self.task_combo)
        self.fixation_behavior_layout.addRow(
            "Number of color changes", self.target_count_mode_combo,
        )
        self.fixation_behavior_layout.addRow(
            "Changes per condition", self.changes_per_sequence_spin
        )
        self.fixation_behavior_layout.addRow("Minimum changes", self.target_count_min_spin)
        self.fixation_behavior_layout.addRow("Maximum changes", self.target_count_max_spin)
        self.fixation_behavior_layout.addRow(self.no_repeat_count_checkbox)

        self.fixation_timing_group = QWidget(self.fixation_panel)
        timing_layout = QFormLayout(self.fixation_timing_group)
        timing_layout.setVerticalSpacing(form_spacing)
        timing_layout.addRow("Color change duration (ms)", self.target_duration_spin)
        timing_layout.addRow("Minimum gap (ms)", self.min_gap_spin)
        timing_layout.addRow("Before condition starts", self.pre_stream_fixation_spin)
        self.pre_stream_fixation_note = QLabel(self.fixation_timing_group)
        self.pre_stream_fixation_note.setObjectName("pre_stream_fixation_note")
        self.pre_stream_fixation_note.setWordWrap(True)
        self.pre_stream_fixation_note.setToolTip(
            "The first stimulus and condition marker normally start on frame zero.\n"
            "With distractor markers enabled, the condition marker moves to the\n"
            "neutral flip immediately before frame zero."
        )
        timing_layout.addRow(self.pre_stream_fixation_note)

        self.fixation_response_group = QWidget(self.fixation_panel)
        response_group_layout = QVBoxLayout(self.fixation_response_group)
        response_group_layout.setContentsMargins(0, 0, 0, 0)
        response_group_layout.setSpacing(form_spacing + 2)
        if section_mode in {"all", "response"}:
            response_group_layout.addWidget(self.fixation_accuracy_checkbox)
        self.response_controls_group = QWidget(self.fixation_response_group)
        response_layout = QFormLayout(self.response_controls_group)
        response_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        response_layout.setHorizontalSpacing(PAGE_SECTION_GAP)
        response_layout.setVerticalSpacing(form_spacing)
        response_key_row = QWidget(self.fixation_response_group)
        response_key_row.setObjectName("fixation_response_key_row")
        response_key_row.setMinimumWidth(210)
        response_key_row_layout = QHBoxLayout(response_key_row)
        response_key_row_layout.setContentsMargins(0, 0, 0, 0)
        response_key_row_layout.setSpacing(8)
        response_key_row_layout.addWidget(self.response_key_edit, 1)
        response_key_row_layout.addWidget(self.response_key_button)
        if compact:
            self.response_key_edit.setMaximumWidth(120)
            response_key_row.setMaximumWidth(280)
            response_key_row_layout.addStretch(1)
        self.response_layout = response_layout
        response_layout.addRow("Respond to", self.rule_combo)
        response_layout.addRow("Target share", self.target_share)
        response_layout.addRow(self.rule_note)
        response_layout.addRow("Response key", response_key_row)
        response_layout.addRow("Response window (s)", self.response_window_spin)
        response_group_layout.addWidget(self.response_controls_group)

        self.fixation_appearance_group = QWidget(self.fixation_panel)
        appearance_layout = QFormLayout(self.fixation_appearance_group)
        appearance_layout.setVerticalSpacing(form_spacing)
        appearance_layout.addRow("Default color", self.base_color_combo)
        appearance_layout.addRow("Change color", self.target_color_combo)
        self.appearance_layout = appearance_layout
        appearance_layout.addRow("Thickness (px)", self.thickness)
        appearance_layout.addRow("Cross size (px)", self.cross_size_spin)
        appearance_layout.addRow("Line width (px)", self.line_width_spin)
        for form in (self.fixation_behavior_layout, timing_layout, response_layout,
                     appearance_layout):
            form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if compact:
            for control in (self.changes_per_sequence_spin, self.target_count_min_spin,
                            self.target_count_max_spin, self.target_duration_spin,
                            self.min_gap_spin, self.pre_stream_fixation_spin,
                            self.response_window_spin, self.cross_size_spin, self.line_width_spin):
                control.setMaximumWidth(160)
            self.task_combo.setMaximumWidth(240)
            self.rule_combo.setMinimumWidth(185)
            self.rule_combo.setMaximumWidth(240)
            self.target_share.setMaximumWidth(160)
            self.thickness.setMaximumWidth(160)
            self.target_count_mode_combo.setMaximumWidth(240)
            self.base_color_combo.setMaximumWidth(160)
            self.target_color_combo.setMaximumWidth(160)

        feasibility_card = QFrame(self.fixation_panel)
        feasibility_card.setObjectName("fixation_feasibility_card")
        feasibility_card.setToolTip(_FIXATION_FEASIBILITY_TOOLTIP_TEXT)
        feasibility_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        feasibility_layout = QVBoxLayout(feasibility_card)
        feasibility_layout.setContentsMargins(10, 4, 10, 4)
        feasibility_layout.setSpacing(0)
        self.fixation_feasibility_label = QLabel(feasibility_card)
        self.fixation_feasibility_label.setObjectName("fixation_feasibility_label")
        self.fixation_feasibility_label.setToolTip(_FIXATION_FEASIBILITY_TOOLTIP_TEXT)
        self.fixation_feasibility_label.setWordWrap(True)
        self.fixation_feasibility_label.setTextFormat(Qt.TextFormat.PlainText)
        self.fixation_feasibility_label.setAlignment(
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        )
        feasibility_layout.addWidget(self.fixation_feasibility_label)
        self.condition_limits: QComboBox | None = None
        self._shown_limits: tuple[tuple[str, str], ...] = ()
        if compact and not framed and (section_mode == "fixation" or preview_dialog):
            # Keep the selected comparison local. It never changes the active condition.
            self.condition_limits = QComboBox(feasibility_card)
            self.condition_limits.setObjectName("fixation_condition_limits")
            self.condition_limits.setAccessibleName("Compare per-condition change limits")
            self.condition_limits.setToolTip("Compare change limits by condition.")
            self.condition_limits.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            self.condition_limits.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed,
            )
            self.condition_limits.setMinimumContentsLength(24)
            self.condition_limits.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            feasibility_layout.setContentsMargins(14, 10, 14, 10)
            feasibility_layout.setSpacing(8)
            feasibility_layout.addWidget(self.condition_limits)

        self.fixation_adjustment_label = QLabel(self.fixation_panel)
        self.fixation_adjustment_label.setObjectName("fixation_adjustment_label")
        self.fixation_adjustment_label.setTextFormat(Qt.TextFormat.PlainText)
        self.fixation_adjustment_label.setWordWrap(True)
        self.fixation_adjustment_label.setMinimumWidth(0)
        self.fixation_adjustment_label.setProperty("statusBadge", "true")
        self.fixation_adjustment_label.setProperty("statusState", "info")
        self.fixation_adjustment_label.setVisible(False)
        self.apply_limit_button = QPushButton(self.fixation_panel)
        self.apply_limit_button.setObjectName("apply_fixation_limit")
        mark_secondary_action(self.apply_limit_button)
        self.apply_limit_button.clicked.connect(self._apply_recommended_change_cap)
        self.apply_limit_button.hide()
        adjustment = QHBoxLayout()
        adjustment.addWidget(self.fixation_adjustment_label, 1)
        adjustment.addWidget(self.apply_limit_button)

        settings_column = QWidget(self.fixation_panel)
        settings_column_layout = QVBoxLayout(settings_column)
        settings_column_layout.setContentsMargins(0, 0, 0, 0)
        settings_column_layout.setSpacing(section_spacing)
        settings_column_layout.addLayout(enablement_layout)
        guidance_after_sections = compact and not framed and (
            section_mode == "fixation" or preview_dialog
        )
        if section_mode in {"all", "fixation"}:
            if not guidance_after_sections:
                settings_column_layout.addWidget(feasibility_card)
                settings_column_layout.addLayout(adjustment)
        else:
            feasibility_card.setVisible(False)
        self.fixation_behavior_panel = _settings_section(
            "Behavior",
            self.fixation_behavior_group,
            parent=self.fixation_panel,
        )
        self.fixation_timing_panel = _settings_section(
            "Timing",
            self.fixation_timing_group,
            parent=self.fixation_panel,
        )
        self.fixation_response_panel = _settings_section(
            "Response",
            self.fixation_response_group,
            parent=self.fixation_panel,
        )
        self.fixation_appearance_panel = _settings_section(
            "Fixation Cross Appearance",
            self.fixation_appearance_group,
            parent=self.fixation_panel,
        )
        if section_mode == "fixation":
            visible_panels: tuple[QFrame, ...] = (
                self.fixation_behavior_panel,
                self.fixation_timing_panel,
            )
        elif section_mode == "response":
            visible_panels = (
                self.fixation_response_panel,
                self.fixation_appearance_panel,
            )
        else:
            visible_panels = (
                self.fixation_behavior_panel,
                self.fixation_timing_panel,
                self.fixation_response_panel,
                self.fixation_appearance_panel,
            )
        split_preview = compact and not framed and section_mode == "response" and show_preview
        if split_preview or preview_dialog:
            appearance_layout.setHorizontalSpacing(response_layout.horizontalSpacing())
            labels = []
            for form in (response_layout, appearance_layout):
                for row in range(form.rowCount()):
                    item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
                    if item is not None and (field_label := item.widget()) is not None:
                        labels.append(field_label)
            label_width = max(label.sizeHint().width() for label in labels)
            for field_label in labels:
                field_label.setFixedWidth(label_width + 12)
        if preview_dialog:
            columns = QHBoxLayout()
            columns.setSpacing(PAGE_SECTION_GAP)
            preview_actions = QHBoxLayout()
            preview_actions.setSpacing(8)
            for panels in (
                (self.fixation_behavior_panel, self.fixation_timing_panel),
                (self.fixation_response_panel, self.fixation_appearance_panel),
            ):
                column = QVBoxLayout()
                column.setSpacing(section_spacing)
                for panel in panels:
                    column.addWidget(panel)
                if self.fixation_appearance_panel in panels:
                    column.addLayout(preview_actions)
                column.addStretch(1)
                columns.addLayout(column, 1)
            settings_column_layout.addLayout(columns)
        elif self._layout_mode == "single_column":
            settings_layout = QVBoxLayout()
            settings_layout.setContentsMargins(0, 0, 0, 0)
            settings_layout.setSpacing(section_spacing)
            for panel in visible_panels:
                settings_layout.addWidget(panel)
            settings_column_layout.addLayout(settings_layout)
        else:
            settings_grid = QGridLayout()
            settings_grid.setContentsMargins(0, 0, 0, 0)
            settings_grid.setHorizontalSpacing(PAGE_SECTION_GAP)
            settings_grid.setVerticalSpacing(section_spacing)
            for index, panel in enumerate(visible_panels):
                if split_preview:
                    settings_grid.addWidget(panel, index, 0)
                elif compact and not framed:
                    settings_grid.addWidget(panel, index // 2, index % 2)
                else:
                    settings_grid.addWidget(
                        panel, index // 2, index % 2, Qt.AlignmentFlag.AlignTop,
                    )
            if section_mode == "fixation" and not framed:
                settings_grid.setColumnStretch(0, 3)
                settings_grid.setColumnStretch(1, 2)
            elif section_mode == "response" and not framed:
                settings_grid.setColumnStretch(0, 4)
                settings_grid.setColumnStretch(1, 3)
                if split_preview:
                    settings_grid.setColumnStretch(1, 4)
            else:
                settings_grid.setColumnStretch(0, 1)
                settings_grid.setColumnStretch(1, 1)
            settings_column_layout.addLayout(settings_grid)
        if guidance_after_sections:
            settings_column_layout.addWidget(feasibility_card)
            settings_column_layout.addLayout(adjustment)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.preview_card: SectionCard | None = None
        self.preview_panel: QFrame | None = None
        self.preview_widget: FixationCrossPreview | None = None
        self.participant_tutorial_checkbox: QCheckBox | None = None
        self.edit_tutorial: QPushButton | None = None
        if preview_dialog:
            dialog = QDialog(self)
            dialog.setWindowTitle("Fixation preview")
            dialog.setMinimumSize(420, 300)
            dialog.resize(560, 380)
            dialog_layout = QVBoxLayout(dialog)
            self.preview_widget = FixationCrossPreview(dialog)
            dialog_layout.addWidget(self.preview_widget, 1)
            close = QPushButton("Close", dialog)
            close.clicked.connect(dialog.accept)
            dialog_layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
            self.preview_button = QPushButton("Preview fixation…", self)
            self.preview_button.setObjectName("fixation_preview_button")
            mark_secondary_action(self.preview_button)
            mark_compact_action(self.preview_button)
            self.preview_button.clicked.connect(
                lambda: open_dialog_from(dialog, self.preview_button),
            )
            preview_actions.addWidget(self.preview_button)
            preview_actions.addSpacing(4)

            self.participant_tutorial_checkbox = QCheckBox("Enable participant tutorial", self)
            self.participant_tutorial_checkbox.setObjectName("participant_tutorial_checkbox")
            self.participant_tutorial_checkbox.setToolTip(
                "Practice before the first condition. Each round requires three\n"
                "correct responses. Turn on fixation accuracy tracking to use it."
            )
            self.participant_tutorial_checkbox.toggled.connect(
                lambda enabled: self._update_fixation(participant_tutorial_enabled=enabled),
            )
            self.edit_tutorial = QPushButton("Edit tutorial…", self)
            self.edit_tutorial.setObjectName("edit_participant_tutorial")
            mark_secondary_action(self.edit_tutorial)
            mark_compact_action(self.edit_tutorial)
            self.edit_tutorial.clicked.connect(self._edit_tutorial)
            preview_actions.addWidget(self.participant_tutorial_checkbox)
            preview_actions.addWidget(self.edit_tutorial)
            preview_actions.addStretch(1)
            fixation_panel_layout.addWidget(settings_column)
            layout.addWidget(self.fixation_panel)
        elif show_preview:
            self.preview_panel = QFrame(self)
            self.preview_panel.setObjectName("fixation_cross_preview_panel")
            self.preview_panel.setProperty("fixationPreviewPanel", "true")
            inline_preview = compact and section_mode == "response" and self._layout_mode == "grid"
            if not inline_preview:
                self.preview_panel.setMaximumHeight(220 if compact else 360)
            preview_panel_layout = QVBoxLayout(self.preview_panel)
            preview_panel_layout.setContentsMargins(10, 8, 10, 8)
            preview_panel_layout.setSpacing(8)
            preview_title = QLabel("Preview", self.preview_panel)
            preview_title.setProperty("sectionCardRole", "title")
            preview_panel_layout.addWidget(preview_title)

            self.preview_widget = FixationCrossPreview(self.preview_panel)
            if compact and not inline_preview:
                self.preview_widget.setMaximumHeight(170)
            preview_panel_layout.addWidget(self.preview_widget, 1)

            self.fixation_panel.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Preferred,
            )
            self.preview_panel.setMinimumWidth(280)
            self.preview_panel.setSizePolicy(
                QSizePolicy.Policy.Preferred,
                QSizePolicy.Policy.Expanding,
            )
            if compact:
                if section_mode == "response" and self._layout_mode == "grid":
                    if split_preview:
                        self.preview_widget.setMaximumHeight(480)
                        settings_grid.addWidget(self.preview_panel, 0, 1, 2, 1)
                    else:
                        settings_grid.addWidget(self.preview_panel, 0, 2)
                else:
                    fixation_panel_layout.addWidget(self.preview_panel)
                fixation_panel_layout.insertWidget(0, settings_column)
            else:
                content_layout = QHBoxLayout()
                content_layout.setContentsMargins(0, 0, 0, 0)
                content_layout.setSpacing(PAGE_SECTION_GAP)
                content_layout.addWidget(settings_column, 2)
                content_layout.addWidget(self.preview_panel, 1)
                fixation_panel_layout.addLayout(content_layout)
            layout.addWidget(self.fixation_panel)
        else:
            fixation_panel_layout.addWidget(settings_column)
            layout.addWidget(self.fixation_panel)

        apply_fixation_settings_theme(self)

        self._document.project_changed.connect(self.refresh)
        self.refresh()

    def _edit_tutorial(self) -> None:
        from fpvs_studio.gui.tutorial_dialog import TutorialDialog

        TutorialDialog(self._document, self).exec()

    def _select_task(self) -> None:
        layout = self.task_combo.currentData()
        if layout == "cross":
            self._update_fixation(peripheral=None)
            return
        old = self._document.project.settings.fixation_task.peripheral
        rule = old.rule if old and old.sides else "both"
        self._update_fixation(peripheral=PeripheralFixation(
            layout=layout, rule="any" if layout == "border" else rule,
            thickness_px=old.thickness_px if old else 20,
            target_percent=old.target_percent if old else 50,
        ))

    def _change_task(self, **updates: object) -> None:
        task = self._document.project.settings.fixation_task.peripheral
        if task:
            self._update_fixation(peripheral={**task.model_dump(), **updates})

    def _refresh_task(self, fixation: FixationTaskSettings) -> None:
        task = fixation.peripheral
        bars = bool(task and task.sides)
        with QSignalBlocker(self.task_combo):
            layout = task.layout if task else "cross"
            self.task_combo.setCurrentIndex(self.task_combo.findData(layout))
        with QSignalBlocker(self.rule_combo):
            self.rule_combo.setCurrentIndex(self.rule_combo.findData(task.rule if task else "both"))
        with QSignalBlocker(self.target_share):
            self.target_share.setValue(task.target_percent if task else 50)
        with QSignalBlocker(self.thickness):
            self.thickness.setValue(task.thickness_px if task else 20)
        self.show_cross_checkbox.setText("Show fixation task" if task else "Show fixation cross")
        title = self.fixation_appearance_panel.findChild(
            QLabel, options=Qt.FindChildOption.FindDirectChildrenOnly,
        )
        if title:
            title.setText(
                f"{fixation_name(fixation)} appearance" if task else "Fixation Cross Appearance"
            )
        self.rule_note.setText(fixation_rule_summary(fixation))
        self.rule_note.setToolTip(
            self.target_share.toolTip() if task and task.rule != "any" else ""
        )
        _set_form_row_visible(self.response_layout, self.rule_combo, bars)
        _set_form_row_visible(self.response_layout, self.rule_note, bars)
        _set_form_row_visible(
            self.response_layout, self.target_share, bool(bars and task and task.rule != "any"),
        )
        _set_form_row_visible(self.appearance_layout, self.thickness, task is not None)
        for control in (self.cross_size_spin, self.line_width_spin):
            _set_form_row_visible(self.appearance_layout, control, task is None)

    def refresh(self) -> None:
        fixation = self._document.project.settings.fixation_task
        self._refresh_task(fixation)
        self.show_cross_checkbox.setVisible(
            self._document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
            and self._section_mode in {"all", "fixation"}
        )
        with QSignalBlocker(self.show_cross_checkbox):
            self.show_cross_checkbox.setChecked(fixation.show_cross)
        with QSignalBlocker(self.fixation_enabled_checkbox):
            self.fixation_enabled_checkbox.setChecked(fixation.show_cross)
        with QSignalBlocker(self.fixation_accuracy_checkbox):
            self.fixation_accuracy_checkbox.setChecked(fixation.accuracy_task_enabled)
        with QSignalBlocker(self.target_count_mode_combo):
            self.target_count_mode_combo.setCurrentIndex(
                self.target_count_mode_combo.findData(fixation.target_count_mode)
            )
        with QSignalBlocker(self.no_repeat_count_checkbox):
            self.no_repeat_count_checkbox.setChecked(fixation.no_immediate_repeat_count)
        with QSignalBlocker(self.target_duration_spin):
            self.target_duration_spin.setValue(fixation.target_duration_ms)
        with QSignalBlocker(self.min_gap_spin):
            self.min_gap_spin.setValue(fixation.min_gap_ms)
        with QSignalBlocker(self.pre_stream_fixation_spin):
            self.pre_stream_fixation_spin.setValue(
                self._document.project.settings.presentation.pre_stream_fixation_seconds
            )
        with QSignalBlocker(self.max_gap_spin):
            self.max_gap_spin.setValue(fixation.max_gap_ms)
        _select_color_combo_value(self.base_color_combo, _color_text(fixation.base_color))
        _select_color_combo_value(self.target_color_combo, _color_text(fixation.target_color))
        with QSignalBlocker(self.response_key_edit):
            self.response_key_edit.setText(fixation.response_key)
        with QSignalBlocker(self.response_window_spin):
            self.response_window_spin.setValue(fixation.response_window_seconds)
        with QSignalBlocker(self.cross_size_spin):
            self.cross_size_spin.setValue(fixation.cross_size_px)
        with QSignalBlocker(self.line_width_spin):
            self.line_width_spin.setValue(fixation.line_width_px)
        if self.participant_tutorial_checkbox is not None:
            with QSignalBlocker(self.participant_tutorial_checkbox):
                self.participant_tutorial_checkbox.setChecked(fixation.participant_tutorial_enabled)
            self.participant_tutorial_checkbox.setEnabled(fixation.show_cross)
        if self.edit_tutorial is not None:
            self.edit_tutorial.setEnabled(fixation.show_cross)
        self._update_fixation_visibility_state()
        self._refresh_condition_guidance()
        self._refresh_count_controls()
        self._refresh_preview()

    def _update_fixation_visibility_state(self) -> None:
        show_cross = self._document.project.settings.fixation_task.show_cross
        self.fixation_accuracy_checkbox.setEnabled(show_cross)
        task = self._document.project.settings.fixation_task.peripheral
        note = "Shows the fixation cross before the stream starts."
        if task and task.sides:
            location = "left and right" if task.layout == "vertical_bars" else "top and bottom"
            note = f"Bars appear at the {location}. Choose the target rule in Response."
        elif task:
            note = "The whole border changes together."
        self.pre_stream_fixation_note.setText(
            note if show_cross else "Shows a blank screen before the stream starts."
        )
        show_fixation_sections = self._section_mode in {"all", "fixation"}
        for group, panel in (
            (self.fixation_behavior_group, self.fixation_behavior_panel),
            (self.fixation_timing_group, self.fixation_timing_panel),
        ):
            visible = show_fixation_sections
            group.setVisible(visible)
            group.setEnabled(visible)
            panel.setVisible(visible)
            panel.setEnabled(visible)
        self.fixation_behavior_panel.setEnabled(show_fixation_sections and show_cross)
        self.target_duration_spin.setEnabled(show_cross)
        self.min_gap_spin.setEnabled(show_cross)

        show_response_sections = self._section_mode in {"all", "response"}
        appearance_visible = show_response_sections
        self.fixation_appearance_group.setVisible(appearance_visible)
        self.fixation_appearance_group.setEnabled(appearance_visible and show_cross)
        self.fixation_appearance_panel.setVisible(appearance_visible)
        self.fixation_appearance_panel.setEnabled(appearance_visible and show_cross)

        randomized_mode = self.target_count_mode_combo.currentData() == "randomized"
        if self._schedule_row_behavior == "hide":
            _set_form_row_visible(
                self.fixation_behavior_layout,
                self.changes_per_sequence_spin,
                not randomized_mode,
            )
            _set_form_row_visible(
                self.fixation_behavior_layout,
                self.target_count_min_spin,
                randomized_mode,
            )
            _set_form_row_visible(
                self.fixation_behavior_layout,
                self.target_count_max_spin,
                randomized_mode,
            )
            _set_form_row_visible(
                self.fixation_behavior_layout,
                self.no_repeat_count_checkbox,
                randomized_mode,
            )
        else:
            _set_form_row_visible(
                self.fixation_behavior_layout, self.changes_per_sequence_spin, True
            )
            _set_form_row_visible(self.fixation_behavior_layout, self.target_count_min_spin, True)
            _set_form_row_visible(self.fixation_behavior_layout, self.target_count_max_spin, True)
            _set_form_row_visible(
                self.fixation_behavior_layout,
                self.no_repeat_count_checkbox,
                True,
            )
            self.changes_per_sequence_spin.setEnabled(not randomized_mode)
            self.target_count_min_spin.setEnabled(randomized_mode)
            self.target_count_max_spin.setEnabled(randomized_mode)
            self.no_repeat_count_checkbox.setEnabled(randomized_mode)

        accuracy_enabled = self.fixation_accuracy_checkbox.isChecked()
        self.fixation_response_panel.setVisible(show_response_sections)
        self.fixation_response_panel.setEnabled(show_response_sections)
        self.fixation_response_group.setVisible(show_response_sections)
        self.fixation_response_group.setEnabled(show_response_sections)
        self.response_controls_group.setEnabled(
            show_response_sections and accuracy_enabled and show_cross
        )
        if not accuracy_enabled:
            self.response_key_popover.close()

    def _build_compact_feasibility_text(
        self,
        *,
        guidance_rows: list[ConditionFixationGuidance] | None,
        guidance_error: Exception | None,
    ) -> str:
        label = "Recommended maximum changes per condition"
        if guidance_error is not None:
            return f"{label}: unavailable ({guidance_error})"
        if not guidance_rows:
            return f"{label}: unavailable (add a condition)."
        cap = min(row.recommended_max_color_changes_per_condition for row in guidance_rows)
        limiting = [
            row for row in guidance_rows
            if row.recommended_max_color_changes_per_condition == cap
        ]
        first = limiting[0]
        condition_name = elide_middle(first.condition_name, 54)
        others = f" (+{len(limiting) - 1} more)" if len(limiting) > 1 else ""
        return (
            f"{label}: {cap}\n"
            f"Limited by {condition_name}{others} ({first.condition_duration_seconds:g} s)."
        )

    def _recommended_project_change_cap(
        self,
        guidance_rows: list[ConditionFixationGuidance] | None,
        guidance_error: Exception | None,
    ) -> int | None:
        if guidance_error is not None or not guidance_rows:
            return None
        return min(row.recommended_max_color_changes_per_condition for row in guidance_rows)

    def _refresh_condition_guidance(self) -> None:
        refresh_hz = self._document.project.settings.display.preferred_refresh_hz or 60.0
        guidance_rows: list[ConditionFixationGuidance] | None = None
        guidance_error: Exception | None = None
        try:
            guidance_rows = self._document.fixation_guidance(refresh_hz=refresh_hz)
        except Exception as error:
            guidance_error = error
        self._feasible_change_cap = min(
            (row.estimated_max_color_changes_per_condition for row in guidance_rows or ()),
            default=None,
        )
        self._recommended_change_cap = self._recommended_project_change_cap(
            guidance_rows,
            guidance_error,
        )
        self.fixation_feasibility_label.setText(
            self._build_compact_feasibility_text(
                guidance_rows=guidance_rows,
                guidance_error=guidance_error,
            )
        )
        details = _FIXATION_FEASIBILITY_TOOLTIP_TEXT
        if guidance_rows:
            details += "\nThe lowest limit sets the project recommendation.\n" + "\n".join(
                f"{row.condition_name}: {_change_count(row)} "
                f"({row.condition_duration_seconds:g} s)"
                for row in guidance_rows
            )
        self.fixation_feasibility_label.setToolTip(details)
        if self.condition_limits is not None:
            limits = tuple(
                (row.condition_id,
                 f"Up to {_change_count(row)}"
                 f"   ·   {row.condition_duration_seconds:g} s   ·   {row.condition_name}")
                for row in (guidance_rows or ())
            )
            combo = self.condition_limits
            if limits != self._shown_limits:
                previous = combo.currentData()
                self._shown_limits = limits
                combo.clear()
                for condition_id, summary in limits:
                    combo.addItem(summary, userData=condition_id)
                    combo.setItemData(combo.count() - 1, summary, Qt.ItemDataRole.ToolTipRole)
                if limits:
                    combo.setCurrentIndex(max(0, combo.findData(previous)))
            combo.setVisible(len(limits) > 1)

    def _refresh_count_controls(self) -> None:
        """Display authored counts intact, including values above today's recommendation."""
        fixation = self._document.project.settings.fixation_task
        cap = self._recommended_change_cap
        limit = cap if cap is not None else 1000
        for spin, count in (
            (self.changes_per_sequence_spin, fixation.changes_per_sequence),
            (self.target_count_min_spin, fixation.target_count_min),
            (self.target_count_max_spin, fixation.target_count_max),
        ):
            with QSignalBlocker(spin):
                spin.setMaximum(max(limit, count))
                spin.setValue(count)
        randomized = fixation.target_count_mode == "randomized"
        current = fixation.target_count_max if randomized else fixation.changes_per_sequence
        offer = (
            cap is not None and current > cap and fixation.show_cross
            and self._section_mode in {"all", "fixation"}
        )
        self.fixation_adjustment_label.setVisible(offer)
        self.apply_limit_button.setVisible(offer)
        if not offer or cap is None:
            return
        if fixation.target_onset_window is not None:
            self.apply_limit_button.hide()
            self.fixation_adjustment_label.setText(
                "The target window requires one change. Lengthen the condition to fit it."
            )
            return
        if randomized:
            low = min(fixation.target_count_min, cap)
            value = f"{low}–{cap}" if low != cap else str(cap)
            note = f"The current range is {fixation.target_count_min}–{current}."
            if low == cap and fixation.no_immediate_repeat_count:
                note += " Using one count allows consecutive repeats."
        else:
            value = str(cap)
            note = f"The current count of {current} exceeds the recommended limit."
        required = fixation.target_count_min if randomized else current
        if self._feasible_change_cap is not None and required > self._feasible_change_cap:
            note += " The changes do not fit. Lengthen the stream or reduce the count."
        self.fixation_adjustment_label.setText(note)
        self.apply_limit_button.setText(f"Use {value} per condition")

    def _apply_recommended_change_cap(self) -> None:
        cap = self._recommended_change_cap
        if cap is None:
            return
        fixation = self._document.project.settings.fixation_task
        if fixation.target_count_mode == "randomized" and fixation.target_count_max > cap:
            low = min(fixation.target_count_min, cap)
            self._update_fixation(
                target_count_min=low,
                target_count_max=cap,
                no_immediate_repeat_count=fixation.no_immediate_repeat_count and low < cap,
            )
        elif fixation.target_count_mode == "fixed" and fixation.changes_per_sequence > cap:
            self._update_fixation(changes_per_sequence=cap)

    def _change_color(self, combo: QComboBox) -> None:
        if combo.currentData() is None:
            fixation = self._document.project.settings.fixation_task
            base = combo is self.base_color_combo
            previous = _color_text(fixation.base_color if base else fixation.target_color)
            # Restore before entering the modal loop so cancel preserves the draft.
            _select_color_combo_value(combo, previous)
            color = QColorDialog.getColor(
                QColor(previous), self, "Default color" if base else "Change color",
                QColorDialog.ColorDialogOption.DontUseNativeDialog,
            )
            if not color.isValid() or color == QColor(previous):
                return
            _select_color_combo_value(combo, color.name().upper())
        fixation = self._document.project.settings.fixation_task
        if combo is self.base_color_combo:
            self._update_fixation(base_color=_selected_color(combo, fixation.base_color))
        else:
            self._update_fixation(target_color=_selected_color(combo, fixation.target_color))

    def _refresh_preview(self) -> None:
        if self.preview_widget is None:
            return
        fixation = self._document.project.settings.fixation_task
        background_color = self._document.project.settings.display.background_color
        self.preview_widget.set_preview_settings(
            background_color=_color_text(background_color),
            base_color=_color_text(fixation.base_color),
            target_color=_color_text(fixation.target_color),
            cross_size_px=fixation.cross_size_px,
            line_width_px=fixation.line_width_px,
            show_cross=fixation.show_cross,
            peripheral=fixation.peripheral,
            scored=fixation.accuracy_task_enabled,
        )

    def _apply_cross_visibility(self, checked: bool) -> None:
        updates: dict[str, object] = {"show_cross": checked}
        if not checked:
            updates.update(
                enabled=False, accuracy_task_enabled=False, participant_tutorial_enabled=False
            )
        self._update_fixation(**updates)

    def _on_fixation_enabled_toggled(self) -> None:
        if not self.fixation_enabled_checkbox.isChecked():
            with QSignalBlocker(self.fixation_enabled_checkbox):
                self.fixation_enabled_checkbox.setChecked(True)
        self._update_fixation_visibility_state()
        self._apply_fixation_settings()

    def _on_fixation_controls_changed(self) -> None:
        self._update_fixation_visibility_state()
        self._apply_fixation_settings()

    def _show_response_key_picker(self) -> None:
        if self.response_key_popover.isVisible():
            self.response_key_popover.close()
            return
        self.response_key_popover.adjustSize()
        position = self.response_key_button.mapToGlobal(
            self.response_key_button.rect().bottomLeft()
        )
        self.response_key_popover.move(position)
        self.response_key_popover.show()
        self.response_key_popover.raise_()

    def _set_response_key(self, key: str) -> None:
        normalized = key.strip().lower() or "space"
        with QSignalBlocker(self.response_key_edit):
            self.response_key_edit.setText(normalized)
        self._update_fixation(response_key=normalized, response_keys=[normalized])

    def _normalized_target_count_values(self) -> tuple[int, int, bool]:
        target_min = self.target_count_min_spin.value()
        target_max = self.target_count_max_spin.value()
        no_immediate_repeat = self.no_repeat_count_checkbox.isChecked()
        if self.target_count_mode_combo.currentData() != "randomized":
            return target_min, target_max, no_immediate_repeat
        if target_min > target_max:
            target_max = target_min
            with QSignalBlocker(self.target_count_max_spin):
                self.target_count_max_spin.setValue(target_max)
        if target_min == target_max and no_immediate_repeat:
            no_immediate_repeat = False
            with QSignalBlocker(self.no_repeat_count_checkbox):
                self.no_repeat_count_checkbox.setChecked(False)
        return target_min, target_max, no_immediate_repeat

    def _apply_fixation_settings(self) -> None:
        fixation = self._document.project.settings.fixation_task
        target_min, target_max, no_repeat = self._normalized_target_count_values()
        self._update_fixation(
            enabled=fixation.show_cross,
            accuracy_task_enabled=(
                fixation.show_cross and self.fixation_accuracy_checkbox.isChecked()
            ),
            target_count_mode=self.target_count_mode_combo.currentData(),
            changes_per_sequence=self.changes_per_sequence_spin.value(),
            target_count_min=target_min,
            target_count_max=target_max,
            no_immediate_repeat_count=no_repeat,
            target_duration_ms=self.target_duration_spin.value(),
            min_gap_ms=self.min_gap_spin.value(),
        )

    def _update_fixation(self, **updates: object) -> None:
        try:
            self._document.update_fixation_settings(**updates)
            self._refresh_preview()
        except Exception as error:
            display_error = error
            if message := _fixation_settings_error_message(error):
                display_error = ValueError(message)
            _show_error_dialog(
                self,
                "Fixation Settings Error",
                display_error,
            )
            self.refresh()

    def _apply_pre_stream_fixation(self) -> None:
        try:
            self._document.update_presentation_settings(
                pre_stream_fixation_seconds=self.pre_stream_fixation_spin.value()
            )
        except Exception as error:
            _show_error_dialog(self, "Pre-stream Fixation Error", error)
            self.refresh()


class FixationCrossSettingsPage(FixationSettingsEditor):
    """Fixation-task settings page."""

    def __init__(self, document: ProjectDocument, parent: QWidget | None = None) -> None:
        super().__init__(document, schedule_row_behavior="hide", parent=parent)
