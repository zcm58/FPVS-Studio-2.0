"""Stage a project-wide event marker map and preview the first stimulus onsets."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.enums import StimulusModality
from fpvs_studio.core.masking import condition_masking
from fpvs_studio.core.models import Condition, ProjectFile
from fpvs_studio.core.presentation import resolve_pre_stream_fixation_seconds
from fpvs_studio.core.special_conditions import DetectionMarkerCodes
from fpvs_studio.core.trigger_codes import (
    LOCKED_ODDBALL_TRIGGER_CODE,
    assigned_event_marker_codes,
    event_marker_assignment_error,
    reserved_assignments,
    reserved_code_message,
    supports_every_image_markers,
)
from fpvs_studio.gui.components import (
    DialogHeader,
    apply_dialog_theme,
    mark_compact_action,
    mark_error_text,
    mark_secondary_action,
    mark_text_role,
    refresh_widget_style,
)
from fpvs_studio.gui.detection_markers_dialog import DetectionMarkersDialog
from fpvs_studio.gui.dialog_motion import open_dialog_from
from fpvs_studio.gui.stimulus_code import StimulusCodeSpinBox

if TYPE_CHECKING:
    from fpvs_studio.gui.document import ProjectDocument

_PREVIEW_COUNT = 5


def marker_map_error(project: ProjectFile) -> str:
    for condition in project.conditions:
        code = condition.trigger_code
        if type(code) is not int or not 1 <= code <= 255:
            return f"Choose a start code from 1 to 255 for “{condition.name}”."
    if error := event_marker_assignment_error(project):
        return error
    if reserved := reserved_assignments(project):
        field, code = next(iter(reserved.items()))
        return reserved_code_message(code, field)
    return ""


class EventMarkersEditor(QWidget):
    """Stage marker assignments together for Setup or display a locked map."""

    draft_changed = Signal()

    def __init__(
        self, document: ProjectDocument, *, editable: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("event_markers_editor")
        self._document = document
        self._project = document.project
        self._editable = editable
        self._baseline: tuple[object, ...] | None = None
        self._conditions: tuple[Condition, ...] = ()
        self._eligible: set[str] = set()
        self._ordinary: set[str] = set()
        self._modality: dict[str, StimulusModality] = {}
        self._starts: dict[str, StimulusCodeSpinBox] = {}
        self._bases: dict[str, QSpinBox] = {}
        self._detection: dict[str, DetectionMarkerCodes | None] = {}
        self._detection_buttons: dict[str, QPushButton] = {}
        self._preview: list[tuple[QLabel, QLabel]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        options_row = QFrame(self)
        options_row.setObjectName("event_markers_options")
        options = QHBoxLayout(options_row)
        options.setContentsMargins(14, 10, 14, 10)
        options.setSpacing(16)
        modes = QVBoxLayout()
        modes.setSpacing(5)
        mode_label = QLabel("Send markers for", self)
        mark_text_role(mode_label, "subsectionTitle")
        modes.addWidget(mode_label)
        radio_row = QHBoxLayout()
        radio_row.setSpacing(14)
        self.standard = QRadioButton("Starts + oddballs", self)
        self.standard.setObjectName("event_markers_standard")
        self.every_image = QRadioButton("Every image", self)
        self.every_image.setObjectName("event_markers_every_image")
        self.standard.setEnabled(editable)
        self.every_image.setToolTip("Mark each image in standard FPVS image conditions.")
        self._mode_group = QButtonGroup(self)
        for radio in (self.standard, self.every_image):
            self._mode_group.addButton(radio)
            radio_row.addWidget(radio)
        radio_row.addStretch(1)
        modes.addLayout(radio_row)
        options.addLayout(modes, 1)
        oddball_layout = QVBoxLayout()
        oddball_layout.setSpacing(5)
        oddball_label = QLabel("Shared oddball code", self)
        self.oddball = self._code_input(
            "event_markers_oddball_code", self._project.settings.triggers.oddball_trigger_code,
        )
        oddball_label.setBuddy(self.oddball)
        oddball_layout.addWidget(oddball_label)
        oddball_layout.addWidget(self.oddball)
        options.addLayout(oddball_layout)

        fixation_layout = QVBoxLayout()
        fixation_layout.setSpacing(5)
        self.fixation_enabled = QCheckBox("Fixation lead-in", self)
        self.fixation_enabled.setObjectName("event_markers_fixation_enabled")
        self.fixation_enabled.setToolTip(
            "Send a marker when the timed fixation first appears before the stimulus stream."
        )
        fixation_code = self._project.settings.triggers.fixation_lead_in_code
        self.fixation_enabled.setChecked(fixation_code is not None)
        self.fixation_enabled.setEnabled(editable)
        self.fixation_code = self._code_input(
            "event_markers_fixation_code", fixation_code or 0, optional=True,
        )
        self.fixation_code.setAccessibleName("Fixation lead-in code")
        self.fixation_code.setEnabled(self.fixation_enabled.isChecked())
        fixation_layout.addWidget(self.fixation_enabled)
        fixation_layout.addWidget(self.fixation_code)
        options.addLayout(fixation_layout)
        layout.addWidget(options_row)

        self.table = QTableWidget(0, 4, self)
        self.table.setObjectName("event_markers_code_table")
        self.table.setAccessibleName("Condition marker codes")
        self.table.setHorizontalHeaderLabels([
            "Condition", "Start code", "Base image code", "Trial markers",
        ])
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(39)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        )
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            self.table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents,
            )
        self.table.setMinimumHeight(110)
        layout.addWidget(self.table, 1)

        self.preview_panel = QFrame(self)
        self.preview_panel.setObjectName("event_markers_preview")
        preview_layout = QVBoxLayout(self.preview_panel)
        preview_layout.setContentsMargins(10, 8, 10, 8)
        preview_layout.setSpacing(6)
        preview_heading = QHBoxLayout()
        self.preview_title = QLabel("Onset preview", self.preview_panel)
        mark_text_role(self.preview_title, "subsectionTitle")
        preview_heading.addWidget(self.preview_title)
        preview_heading.addStretch(1)
        self.preview_context = QLabel(self.preview_panel)
        self.preview_context.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )
        mark_text_role(self.preview_context, "metadata")
        preview_heading.addWidget(self.preview_context)
        preview_layout.addLayout(preview_heading)
        self.preview_message = QLabel(self.preview_panel)
        self.preview_message.setWordWrap(True)
        mark_text_role(self.preview_message, "supporting")
        preview_layout.addWidget(self.preview_message)
        self.preview_track = QWidget(self.preview_panel)
        track = QHBoxLayout(self.preview_track)
        track.setContentsMargins(0, 0, 0, 0)
        track.setSpacing(8)

        self.preview_fixation = QWidget(self.preview_track)
        fixation_preview_layout = QHBoxLayout(self.preview_fixation)
        fixation_preview_layout.setContentsMargins(0, 0, 0, 0)
        fixation_preview_layout.setSpacing(5)
        self.preview_fixation_code = QLabel(self.preview_fixation)
        self.preview_fixation_code.setObjectName("event_markers_preview_fixation_code")
        self.preview_fixation_code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_fixation_code.setProperty("eventMarkerCode", True)
        self.preview_fixation_code.setMinimumSize(30, 27)
        fixation_preview_layout.addWidget(self.preview_fixation_code)
        fixation_preview_layout.addWidget(QLabel("Fixation", self.preview_fixation), 1)
        track.addWidget(self.preview_fixation, 1)
        for index in range(_PREVIEW_COUNT):
            tile = QWidget(self.preview_track)
            tile_layout = QHBoxLayout(tile)
            tile_layout.setContentsMargins(0, 0, 0, 0)
            tile_layout.setSpacing(5)
            code = QLabel(tile)
            code.setObjectName(f"event_markers_preview_code_{index + 1}")
            code.setAlignment(Qt.AlignmentFlag.AlignCenter)
            code.setProperty("eventMarkerCode", True)
            code.setMinimumSize(30, 27)
            role = QLabel(tile)
            role.setObjectName(f"event_markers_preview_role_{index + 1}")
            tile_layout.addWidget(code)
            tile_layout.addWidget(role, 1)
            track.addWidget(tile, 1)
            self._preview.append((code, role))
        preview_layout.addWidget(self.preview_track)
        layout.addWidget(self.preview_panel)

        self.error = QLabel(self)
        self.error.setObjectName("event_markers_error")
        self.error.setWordWrap(True)
        self.error.setMinimumWidth(0)
        self.error.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.error.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        mark_error_text(self.error)
        layout.addWidget(self.error)

        self.discard_button = QPushButton("Discard marker edits", self)
        self.discard_button.setObjectName("event_markers_discard")
        self.discard_button.setAutoDefault(False)
        mark_secondary_action(self.discard_button)
        mark_compact_action(self.discard_button)
        self.discard_button.clicked.connect(self._reload)
        layout.addWidget(self.discard_button, alignment=Qt.AlignmentFlag.AlignRight)
        layout.addStretch()
        self.discard_button.hide()
        self.every_image.toggled.connect(self._change_mode)
        self.oddball.valueChanged.connect(self._update)
        self.fixation_enabled.toggled.connect(self._change_fixation_marker)
        self.fixation_code.valueChanged.connect(self._update)
        self.table.currentCellChanged.connect(self._update_preview)

    def refresh(self, condition_id: str | None = None) -> None:
        if self._baseline is None or self._project is not self._document.project:
            if self.has_pending_edits():
                self._update()
            else:
                self._reload()
        if condition_id is not None:
            for row, condition in enumerate(self._conditions):
                if condition.condition_id == condition_id:
                    self.table.setCurrentCell(row, 0)
                    break

    def _reload(self) -> None:
        selected = self.table.currentRow()
        condition_id = (
            self._conditions[selected].condition_id
            if 0 <= selected < len(self._conditions) else None
        )
        project = self._project = self._document.project
        self._conditions = tuple(self._document.ordered_conditions())
        self._modality = {item.set_id: item.modality for item in project.stimulus_sets}
        self._ordinary = {
            row.condition_id for row in self._conditions
            if row.attentional_blink is None and row.special_condition is None
            and not row.masking_catch and condition_masking(project, row) is None
        }
        self._eligible = {
            row.condition_id for row in self._conditions
            if row.condition_id in self._ordinary and supports_every_image_markers(project, row)
        }
        self._detection = {
            row.condition_id: row.special_condition.event_markers
            for row in self._conditions if row.special_condition is not None
        }
        self._starts.clear()
        self._bases.clear()
        self._detection_buttons.clear()
        triggers = project.settings.triggers
        dense = triggers.marker_mode == "every_image"
        with (
            QSignalBlocker(self.standard), QSignalBlocker(self.every_image),
            QSignalBlocker(self.oddball), QSignalBlocker(self.fixation_enabled),
            QSignalBlocker(self.fixation_code), QSignalBlocker(self.table),
        ):
            self.every_image.setChecked(dense)
            self.standard.setChecked(not dense)
            self.oddball.setValue(triggers.oddball_trigger_code)
            self.fixation_enabled.setChecked(triggers.fixation_lead_in_code is not None)
            self.fixation_code.setValue(triggers.fixation_lead_in_code or 0)
            self.table.setRowCount(0)
            self.table.setRowCount(len(self._conditions))
            for row, condition in enumerate(self._conditions):
                self._add_condition_row(row, condition)
            if self._conditions:
                initial = next((
                    row for row, condition in enumerate(self._conditions)
                    if condition.condition_id == condition_id
                ), 0)
                self.table.setCurrentCell(initial, 0)
        self.every_image.setEnabled(self._editable and bool(self._eligible))
        self.table.setColumnHidden(3, not self._detection)
        self.table.setVisible(bool(self._conditions))
        natural_height = (
            self.table.horizontalHeader().sizeHint().height()
            + self.table.verticalHeader().defaultSectionSize() * len(self._conditions) + 2
        )
        self.table.setMinimumHeight(min(110, natural_height))
        self.table.setMaximumHeight(natural_height)
        self._baseline = self._draft_signature()
        self._update()

    def _add_condition_row(self, row: int, condition: Condition) -> None:
        key = condition.condition_id
        title = QTableWidgetItem(condition.name)
        title.setToolTip(condition.name)
        self.table.setItem(row, 0, title)
        start = StimulusCodeSpinBox(self)
        start.setKeyboardTracking(True)
        code = condition.trigger_code
        if type(code) is int and 1 <= code <= 255:
            start.setValue(code)
        else:
            start.setMinimum(0)
            start.setSpecialValueText("Unset")
            start.setValue(0)
        self._add_code(start, row, 1, f"Start code for {condition.name}")
        self._starts[key] = start
        if key in self._eligible:
            base = self._code_input(
                f"event_markers_code_{row}_2", condition.base_trigger_code or 0, optional=True,
            )
            self._add_code(base, row, 2, f"Base image code for {condition.name}")
            self._bases[key] = base
        else:
            self.table.setItem(row, 2, QTableWidgetItem("—"))
        if key in self._detection:
            if self._editable:
                action = QPushButton("Edit markers…", self.table)
                action.setObjectName(f"event_markers_detection_{row}")
                action.setAccessibleName(f"Edit Explicit Detection markers for {condition.name}")
                action.setAutoDefault(False)
                mark_secondary_action(action)
                mark_compact_action(action, inline=True)
                action.clicked.connect(lambda _checked=False, c=condition: self._edit_detection(c))
                self.table.setCellWidget(row, 3, action)
                self._detection_buttons[key] = action
            else:
                summary = QTableWidgetItem(self._detection_summary(key))
                summary.setToolTip(summary.text())
                self.table.setItem(row, 3, summary)
        elif self._detection:
            self.table.setItem(row, 3, QTableWidgetItem("—"))

    @property
    def marker_mode(self) -> str:
        return "every_image" if self.every_image.isChecked() else "standard"

    @property
    def fixation_lead_in_code(self) -> int | None:
        return (self.fixation_code.value() or None) if self.fixation_enabled.isChecked() else None

    def _code_input(self, name: str, value: int, *, optional: bool = False) -> QSpinBox:
        field = QSpinBox(self)
        field.setObjectName(name)
        field.setRange(0 if optional else 1, 255)
        if optional:
            field.setSpecialValueText("Unset")
        field.setValue(value)
        field.setReadOnly(not self._editable)
        return field

    def _add_code(self, field: QSpinBox, row: int, column: int, name: str) -> None:
        field.setObjectName(f"event_markers_code_{row}_{column}")
        field.setAccessibleName(name)
        field.setReadOnly(not self._editable)
        if self._editable:
            for widget in (field, field.findChild(QLineEdit)):
                if widget is not None:
                    widget.setProperty("eventMarkerRow", row)
                    widget.installEventFilter(self)
        cell = QWidget(self.table)
        cell_layout = QHBoxLayout(cell)
        cell_layout.setContentsMargins(5, 3, 5, 3)
        cell_layout.addWidget(field)
        self.table.setCellWidget(row, column, cell)
        field.valueChanged.connect(self._update)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.FocusIn:
            row = watched.property("eventMarkerRow")
            if isinstance(row, int) and row != self.table.currentRow():
                self.table.setCurrentCell(row, 0)
        return super().eventFilter(watched, event)

    def condition_codes(self) -> dict[str, tuple[int, int | None]]:
        return {
            condition.condition_id: (
                self._starts[condition.condition_id].value(),
                self._bases[condition.condition_id].value() or None
                if condition.condition_id in self._bases else condition.base_trigger_code,
            )
            for condition in self._conditions
        }

    def _project_for_codes(self) -> ProjectFile:
        codes = self.condition_codes()
        triggers = self._project.settings.triggers.model_copy(update={
            "marker_mode": self.marker_mode,
            "oddball_trigger_code": self.oddball.value(),
            "fixation_lead_in_code": self.fixation_lead_in_code,
            "allow_nonstandard_oddball_trigger_code": (
                self.oddball.value() != LOCKED_ODDBALL_TRIGGER_CODE
            ),
        })
        conditions = []
        for condition in self._project.conditions:
            key = condition.condition_id
            start, base = codes[key]
            recipe = condition.special_condition
            if recipe is not None and recipe.event_markers != self._detection[key]:
                recipe = recipe.model_copy(update={"event_markers": self._detection[key]})
            conditions.append(condition.model_copy(update={
                "trigger_code": start, "base_trigger_code": base, "special_condition": recipe,
            }))
        return self._project.model_copy(update={
            "settings": self._project.settings.model_copy(update={"triggers": triggers}),
            "conditions": conditions,
        })

    def _draft_signature(self) -> tuple[object, ...]:
        return (
            self.marker_mode, self.oddball.value(), self.fixation_enabled.isChecked(),
            self.fixation_lead_in_code, self.condition_codes(), self._detection.copy(),
        )

    def has_pending_edits(self) -> bool:
        return (
            self._editable and self._baseline is not None
            and self._draft_signature() != self._baseline
        )

    def _detection_summary(self, key: str) -> str:
        markers = self._detection[key]
        if markers is None:
            return "Starts + oddballs"
        return (
            f"Trial {markers.trial_start_code} · Base {markers.base_image_code}"
            f" · Neutral {markers.matched_neutral_code}"
        )

    def _edit_detection(self, condition: Condition) -> None:
        key = condition.condition_id
        recipe = condition.special_condition
        if recipe is None:
            return
        button = self._detection_buttons[key]
        self.table.setCurrentCell(next(
            row for row, item in enumerate(self._conditions) if item.condition_id == key
        ), 0)
        dialog = DetectionMarkersDialog(
            self, self._detection[key],
            occupied_codes=assigned_event_marker_codes(
                self._project_for_codes(), omit_detection_for=key,
            ),
            condition_code=self._starts[key].value(), target_code=self.oddball.value(),
            target_position=recipe.oddball_position,
        )

        def stage_markers() -> None:
            self._detection[key] = dialog.codes
            self._update()

        dialog.accepted.connect(stage_markers)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        open_dialog_from(dialog, button)

    def _change_mode(self, enabled: bool) -> None:
        if enabled:
            occupied = assigned_event_marker_codes(self._project_for_codes())
            available = iter(code for code in range(1, 256) if code not in occupied)
            for spin in self._bases.values():
                if not spin.value():
                    with QSignalBlocker(spin):
                        spin.setValue(next(available, 0))
        self._update()

    def _change_fixation_marker(self, enabled: bool) -> None:
        if enabled and not self.fixation_code.value():
            occupied = assigned_event_marker_codes(self._project_for_codes())
            # Prefer higher codes so the suggestion leaves common start codes free.
            candidates = (*range(101, 256), *range(1, 101))
            with QSignalBlocker(self.fixation_code):
                self.fixation_code.setValue(next((n for n in candidates if n not in occupied), 0))
        self._update()

    def _validation_message(self, project: ProjectFile) -> str:
        if self._document.project is not self._project:
            return "Setup changed. Discard marker edits to load the current map."
        if self.fixation_enabled.isChecked() and self.fixation_lead_in_code is None:
            return "Choose a code for the fixation lead-in."
        return marker_map_error(project)

    def _update(self) -> None:
        self.table.setColumnHidden(2, not self.every_image.isChecked())
        self.fixation_code.setEnabled(self.fixation_enabled.isChecked())
        pending = self.has_pending_edits()
        was_pending = not self.discard_button.isHidden()
        self.discard_button.setVisible(pending)
        for key, button in self._detection_buttons.items():
            button.setToolTip(self._detection_summary(key))
        project = self._project_for_codes()
        if self._editable:
            occupied = assigned_event_marker_codes(project)
            for start in self._starts.values():
                start.unavailable_codes = occupied
        self._set_error(self._validation_message(project))
        self._update_preview()
        if pending or was_pending:
            self.draft_changed.emit()

    def _set_error(self, message: str) -> None:
        self.error.setText(message)
        self.error.setVisible(bool(message))

    def focus_error(self) -> None:
        if self.error.text():
            self.error.setFocus()

    def _update_preview(self) -> None:
        row = self.table.currentRow()
        condition = self._conditions[row] if 0 <= row < len(self._conditions) else None
        cadence = self._project.settings.protocol.oddball_every_n
        if condition is None:
            message = "Add a condition in Conditions to preview its markers."
        elif condition.special_condition is not None:
            key = condition.condition_id
            start = self._starts[key].value() or "—"
            message = f"Start {start} · Oddball {self.oddball.value()}"
            if self._detection[key] is not None:
                message += f" · {self._detection_summary(key)}"
        elif condition.condition_id not in self._ordinary:
            message = "This paradigm uses its own onset sequence."
        elif cadence == 1:
            message = (
                "Condition start and oddball share the first stimulus. "
                "Set the oddball interval to at least 2 in Timing."
            )
        else:
            message = ""
        self.preview_track.setVisible(not message)
        self.preview_context.setVisible(not message)
        self.preview_message.setText(message)
        self.preview_message.setVisible(bool(message))
        if condition is None or message:
            return

        key = condition.condition_id
        modality = self._modality.get(condition.base_stimulus_set_id)
        unit = "stimulus" if modality == StimulusModality.WORD else "image"
        preview_context = f"First oddball at {unit} {cadence}"
        show_fixation = False
        if self.fixation_enabled.isChecked():
            seconds = resolve_pre_stream_fixation_seconds(
                self._project.settings.presentation, condition.presentation,
            )
            show_fixation = seconds > 0 and self._project.settings.fixation_task.show_cross
            lead_in = f"{seconds:g} s lead-in" if show_fixation else "No visible fixation lead-in"
            preview_context = f"{lead_in} · {preview_context}"
            code = self.fixation_lead_in_code
            self.preview_fixation_code.setText(str(code) if code is not None else "—")
            self.preview_fixation_code.setAccessibleName(
                f"Fixation lead-in code {code}" if code is not None else "Fixation code unset"
            )
        self.preview_fixation.setVisible(show_fixation)
        self.preview_context.setText(preview_context)

        start_code = self._starts[key].value() or None
        base_input = self._bases.get(key)
        base = (base_input.value() or None) if self.every_image.isChecked() and base_input else None
        positions = (
            range(1, _PREVIEW_COUNT + 1) if cadence <= _PREVIEW_COUNT else (1, 2, 3, None, cadence)
        )
        value: int | None
        for position, (chip, role) in zip(positions, self._preview, strict=True):
            if position is None:
                chip.setText("…")
                chip.setAccessibleName(f"Positions 4 through {cadence - 1} omitted from preview")
                self._set_preview_role(chip, role, "")
                continue
            if position == 1:
                value, label = start_code, "Start"
            elif position % cadence == 0:
                value, label = self.oddball.value(), "Oddball"
            else:
                value, label = base, "Base"
            chip.setText(str(value) if value is not None else "—")
            marker = f"code {value}" if value is not None else "no marker"
            chip.setAccessibleName(f"{unit.capitalize()} {position}, {label}, {marker}")
            self._set_preview_role(chip, role, label)

    @staticmethod
    def _set_preview_role(chip: QLabel, role: QLabel, label: str) -> None:
        if role.text() != label:
            role.setText(label)
            chip.setProperty("eventMarkerOddball", label == "Oddball")
            refresh_widget_style(chip)

    def flush_pending_edits(self) -> bool:
        for field in self._starts.values():
            field.interpretText()
        if not self.has_pending_edits():
            return True
        if message := self._validation_message(self._project_for_codes()):
            self._set_error(message)
            return False
        try:
            self._document.set_event_markers(
                self.marker_mode, self.oddball.value(), self.condition_codes(),
                fixation_lead_in_code=self.fixation_lead_in_code, detection_codes=self._detection,
            )
        except (OSError, ValueError) as error:
            self._set_error(str(error))
            return False
        self._reload()
        return True


class EventMarkersDialog(QDialog):
    """View the marker map from the locked-setup summary."""

    def __init__(
        self, document: ProjectDocument, *, parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if parent is not None:
            self.setPalette(parent.palette())
        self.setObjectName("event_markers_dialog")
        self.setWindowTitle("Event Markers")
        self.resize(720, 470)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)
        layout.addWidget(DialogHeader("Event Markers", parent=self))
        self.editor = EventMarkersEditor(document, editable=False, parent=self)
        self.editor.refresh()
        layout.addWidget(self.editor, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        mark_secondary_action(buttons.button(QDialogButtonBox.StandardButton.Close))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        apply_dialog_theme(self)
