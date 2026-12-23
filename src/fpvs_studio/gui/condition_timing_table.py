"""Staged per-condition FPVS timing and total-presentation editing."""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.condition_timing import (
    ConditionStreamTiming,
    effective_condition_base_hz,
    propose_condition_timing,
    resolve_condition_stream_timing,
)
from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.frame_validation import on_off_frames
from fpvs_studio.core.masking import condition_masking
from fpvs_studio.core.models import Condition, ProjectFile
from fpvs_studio.core.randomization import (
    RandomizationSeeds,
    effective_randomization_modes,
    supports_independent_randomization,
)
from fpvs_studio.core.session_ordering import (
    active_saved_condition_order,
    condition_presentation_counts,
    effective_condition_presentation_count,
    validate_condition_presentation_counts,
    validate_saved_condition_order,
)
from fpvs_studio.gui.components import (
    CompactDecimalSpinBox,
    mark_compact_action,
    mark_error_text,
    mark_primary_action,
    mark_secondary_action,
)
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.stimulus_timing_preview import StimulusTimingPreview
from fpvs_studio.support.error_explanations import describe_error

_COMPACT_FIELD_WIDTH = 112

FREQUENCY_OVERRIDE_WARNING = (
    "Warning: you're about to change the stimulus presentation frequency of this condition. "
    "It will not match the other conditions in your experiment. Are you sure?"
)


class ConditionTimingTable(QWidget):
    """Apply timing and count drafts together after validation and confirmation."""

    draft_changed = Signal()

    def __init__(
        self, document: ProjectDocument, parent: QWidget | None = None,
        *, cadence_controls: QWidget | None = None,
        defer_hidden_refresh: bool = False, show_stimulus_preview: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("condition_timing_table")
        self._document = document
        self._defer_hidden_refresh = defer_hidden_refresh
        self._compact_fields = show_stimulus_preview
        self._refresh_pending = True
        self._syncing = False
        self._applying = False
        self._shared_hz = document.project.settings.protocol.base_hz
        self._shared_dirty = False
        self._overrides: dict[str, float | None] = {}
        self._cycles: dict[str, int] = {}
        self._presentation_counts: dict[str, int] = {}
        self._display_cycles: dict[str, int] = {}
        self.frequency_spins: dict[str, QDoubleSpinBox] = {}
        self.custom_frequency_checks: dict[str, QCheckBox] = {}
        self.cycle_spins: dict[str, QSpinBox] = {}
        self.duration_labels: dict[str, QLabel] = {}
        self.presentation_count_spins: dict[str, QSpinBox] = {}
        self.total_stimulation_labels: dict[str, QLabel] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        toolbar = QWidget(self)
        toolbar.setProperty("timingToolbar", "true")
        shared = QHBoxLayout(toolbar)
        shared.setContentsMargins(14, 12, 14, 14)
        shared.setSpacing(14)
        heading = QLabel("Default stimulus frequency", self)
        heading.setProperty("setupMetricValue", "true")
        self.shared_frequency_spin = self._frequency_spin("shared_stimulus_frequency_spin")
        self.shared_frequency_spin.setValue(self._shared_hz)
        self._display_shared_hz = self.shared_frequency_spin.value()
        self.shared_frequency_spin.setAccessibleName("Default stimulus presentation frequency")
        self.shared_frequency_spin.setToolTip(
            "Stimuli per second, independent of monitor refresh.\n"
            "Changing this rate adjusts duration and keeps the cycle count.\n"
            "Custom rates stay fixed.",
        )
        heading.setBuddy(self.shared_frequency_spin)
        if cadence_controls is None:
            shared.addWidget(heading)
            shared.addWidget(self.shared_frequency_spin)
        else:
            frequency_controls = QVBoxLayout()
            frequency_controls.setSpacing(8)
            frequency_controls.addWidget(heading)
            frequency_controls.addWidget(self.shared_frequency_spin)
            shared.addLayout(frequency_controls)
            shared.addWidget(cadence_controls, 0, Qt.AlignmentFlag.AlignBottom)
        shared.addStretch(1)
        self.apply_button = QPushButton("Apply timing", self)
        self.apply_button.setObjectName("apply_condition_frequencies_button")
        self.apply_button.setToolTip(
            "Apply frequency, cycle count and presentation count together.",
        )
        mark_primary_action(self.apply_button)
        mark_compact_action(self.apply_button, inline=True)
        self.apply_button.clicked.connect(self.apply_pending_edits)
        self.discard_button = QPushButton("Discard", self)
        self.discard_button.setObjectName("discard_condition_frequencies_button")
        mark_secondary_action(self.discard_button)
        mark_compact_action(self.discard_button, inline=True)
        self.discard_button.clicked.connect(self.discard_pending_edits)
        shared.addWidget(self.discard_button, 0, Qt.AlignmentFlag.AlignBottom)
        shared.addWidget(self.apply_button, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addWidget(toolbar)
        self.table = QTableWidget(0, 6, self)
        self.table.setObjectName("condition_frequency_table")
        self.table.setHorizontalHeaderLabels([
            "Condition", "Custom frequency", "Oddball cycles", "Duration", "Presentations", "Total",
        ])
        name_header = self.table.horizontalHeaderItem(0)
        assert name_header is not None
        name_header.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38 if self._compact_fields else 44)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, self.table.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self.table, 1)
        self.error_label = QLabel(self)
        self.error_label.setObjectName("condition_frequency_error")
        self.error_label.setWordWrap(True)
        self.error_label.setMinimumWidth(0)
        self.error_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        mark_error_text(self.error_label)
        self.error_label.hide()
        layout.addWidget(self.error_label)
        self.preview = StimulusTimingPreview(self) if show_stimulus_preview else None
        if self.preview is not None:
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
            self.table.setSizeAdjustPolicy(QTableWidget.SizeAdjustPolicy.AdjustToContents)
            layout.addWidget(self.preview)
            self.preview.condition_combo.currentIndexChanged.connect(self._update_preview)
        self.shared_frequency_spin.valueChanged.connect(self._shared_frequency_changed)
        document.project_changed.connect(self._refresh_if_active)
        if defer_hidden_refresh:
            self._update_actions()
            if document.project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK:
                self.hide()
        else:
            self.refresh()

    def _frequency_spin(self, name: str) -> QDoubleSpinBox:
        spin = CompactDecimalSpinBox(self)
        spin.setObjectName(name)
        spin.setRange(0.01, 500)
        spin.setDecimals(4)
        spin.setSingleStep(0.1)
        spin.setSuffix(" Hz")
        if self._compact_fields:
            spin.setFixedWidth(_COMPACT_FIELD_WIDTH)
            spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        else:
            spin.setMinimumWidth(136)
        spin.setKeyboardTracking(False)
        return spin

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._defer_hidden_refresh or self._refresh_pending:
            self.refresh()

    def _refresh_if_active(self) -> None:
        self._refresh_pending = True
        if not self._defer_hidden_refresh or self.isVisible():
            self.refresh()

    def has_pending_edits(self) -> bool:
        return (self._shared_dirty or bool(self._overrides) or bool(self._cycles)
                or bool(self._presentation_counts))

    def refresh(self) -> None:
        if self._applying:
            return
        self._refresh_pending = False
        if self.has_pending_edits():
            self._sync_duration_cells()
            self._sync_presentation_count_cells()
            self._update_presentation_totals()
            return
        project = self._document.project
        self.setVisible(project.experiment_category != ExperimentCategory.ATTENTIONAL_BLINK)
        self._syncing = True
        self._shared_hz = project.settings.protocol.base_hz
        self.shared_frequency_spin.setValue(self._shared_hz)
        self._display_shared_hz = self.shared_frequency_spin.value()
        conditions = self._document.ordered_conditions()
        if self.preview is not None:
            self.preview.set_conditions(conditions)
        self.table.setRowCount(len(conditions))
        self.frequency_spins.clear()
        self.custom_frequency_checks.clear()
        self.cycle_spins.clear()
        self.duration_labels.clear()
        self.presentation_count_spins.clear()
        self.total_stimulation_labels.clear()
        self._display_cycles.clear()
        for row, condition in enumerate(conditions):
            name = QTableWidgetItem(condition.name)
            name.setToolTip(condition.name)
            font = self.table.font()
            font.setWeight(QFont.Weight.DemiBold)
            name.setFont(font)
            name.setData(Qt.ItemDataRole.AccessibleTextRole, condition.name)
            self.table.setItem(row, 0, name)
            spin = self._frequency_spin(f"condition_frequency_{condition.condition_id}")
            spin.setAccessibleName(f"Stimulus frequency for {condition.name}")
            spin.setToolTip(f"Set a custom rate for {condition.name}.")
            spin.setValue(effective_condition_base_hz(project, condition))
            spin.valueChanged.connect(
                lambda value, key=condition.condition_id:
                self._condition_frequency_changed(key, value),
            )
            self.frequency_spins[condition.condition_id] = spin
            custom = QCheckBox(self)
            custom.setObjectName(f"condition_custom_frequency_{condition.condition_id}")
            custom.setAccessibleName(f"Custom stimulus frequency for {condition.name}")
            custom.setToolTip("Enable a separate rate. Clear to use the default rate.")
            custom.toggled.connect(
                lambda checked, key=condition.condition_id:
                self._custom_frequency_toggled(key, checked),
            )
            self.custom_frequency_checks[condition.condition_id] = custom
            frequency_cell = QWidget(self.table)
            frequency_cell.setFocusProxy(custom)
            frequency_layout = QHBoxLayout(frequency_cell)
            frequency_layout.setContentsMargins(6, 0, 6, 0)
            frequency_layout.setSpacing(8)
            frequency_layout.addWidget(custom)
            frequency_layout.addWidget(spin, 1)
            custom.ensurePolished()
            spin.ensurePolished()
            # Reserve the editor's width even if the first row inherits the default.
            frequency_cell.setMinimumWidth(frequency_layout.sizeHint().width())
            self.table.setCellWidget(row, 1, frequency_cell)
            QWidget.setTabOrder(custom, spin)
            cycles = QSpinBox(self)
            cycles.setObjectName(f"condition_cycles_{condition.condition_id}")
            cycles.setAccessibleName(f"Oddball cycles per presentation for {condition.name}")
            cycles.setRange(1, 2_147_483_647)
            cycles.setKeyboardTracking(False)
            cycles.valueChanged.connect(
                lambda value, key=condition.condition_id: self._cycles_changed(key, value),
            )
            self.cycle_spins[condition.condition_id] = cycles
            self.table.setCellWidget(row, 2, cycles)
            duration = QLabel(self)
            duration.setObjectName(f"condition_duration_{condition.condition_id}")
            duration.setAccessibleName(f"Duration per presentation for {condition.name}")
            duration.setAlignment(Qt.AlignmentFlag.AlignCenter)
            duration.setMinimumWidth(104)
            self.duration_labels[condition.condition_id] = duration
            self.table.setCellWidget(row, 3, duration)
            count_spin = QSpinBox(self)
            count_spin.setObjectName(f"condition_presentations_{condition.condition_id}")
            count_spin.setAccessibleName(f"Total presentations for {condition.name}")
            count_spin.setRange(1, 2_147_483_647)
            count_spin.setKeyboardTracking(False)
            count_spin.setToolTip(
                "Includes the first presentation. Overrides shared repeats for this condition.",
            )
            count_spin.setValue(effective_condition_presentation_count(project, condition))
            if condition_masking(project, condition) is not None:
                count_spin.setEnabled(False)
                count_spin.setToolTip(
                    "Masking keeps its variant and catch grouping.\n"
                    "Set repeats in Session. Each catch runs once per variant.",
                )
            count_spin.valueChanged.connect(
                lambda value, key=condition.condition_id:
                self._presentation_count_changed(key, value),
            )
            self.presentation_count_spins[condition.condition_id] = count_spin
            self.table.setCellWidget(row, 4, count_spin)
            if self._compact_fields:
                for field in (cycles, count_spin):
                    field.setFixedWidth(_COMPACT_FIELD_WIDTH)
                    field.setAlignment(Qt.AlignmentFlag.AlignCenter)
            else:
                count_spin.ensurePolished()
                count_spin.setMinimumWidth(count_spin.sizeHint().width())
            total_label = QLabel(self)
            total_label.setAccessibleName(f"Total stimulation for {condition.name}")
            total_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            total_label.setMinimumWidth(100)
            self.total_stimulation_labels[condition.condition_id] = total_label
            self.table.setCellWidget(row, 5, total_label)
            row_height = self.table.verticalHeader().defaultSectionSize()
            self.table.setRowHeight(row, max(row_height, spin.sizeHint().height() + 2))
        self._fit_timing_columns()
        chrome_height = (
            self.table.horizontalHeader().sizeHint().height() + 2 * self.table.frameWidth()
        )
        if not conditions:
            chrome_height += 44
        visible_rows = min(3, len(conditions))
        self.table.setMinimumHeight(
            chrome_height + sum(self.table.rowHeight(row) for row in range(visible_rows)),
        )
        if self.preview is not None:
            self.table.setMaximumHeight(chrome_height + self.table.verticalHeader().length())
        self._syncing = False
        self._sync_duration_cells()
        self._sync_rows()
        self._update_presentation_totals()
        self._update_actions()
        self.error_label.hide()
        self.error_label.setToolTip("")
        if message := self.presentation_count_blocker(include_saved_order=False):
            self.error_label.setText(message)
            self.error_label.show()

    def _fit_timing_columns(self) -> None:
        header = self.table.horizontalHeader()
        for column in range(1, self.table.columnCount()):
            editor = self.table.cellWidget(0, column) if self.table.rowCount() else None
            if editor is None:
                header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
                continue
            # Index widgets can be wider than Qt's resize-to-contents result.
            # Editors in each column share the same range, suffix, and style.
            editor.ensurePolished()
            width_hint = min(editor.sizeHint().width(), editor.maximumWidth())
            width = max(editor.minimumWidth(), width_hint) + 2
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(column, max(width, header.sectionSizeHint(column)))

    def presentation_count_blocker(self, *, include_saved_order: bool = True) -> str:
        try:
            validate_condition_presentation_counts(self._document.project)
            if include_saved_order:
                active_saved_condition_order(self._document.project)
        except ValueError as error:
            return describe_error("Condition presentation counts", error)
        return ""

    def saved_order_blocker(self) -> str:
        """Classify an order-only conflict without changing timing or stored settings."""
        project = self._document.project
        saved = project.settings.session.saved_condition_order
        if (not supports_independent_randomization(project) or saved is None
                or effective_randomization_modes(project).condition_order != "fixed"):
            return ""
        try:
            draft = propose_condition_timing(
                project,
                shared_base_hz=self.shared_frequency_spin.value() if self._shared_dirty else None,
                overrides=dict(self._overrides), cycle_counts=dict(self._cycles),
                presentation_counts=dict(self._presentation_counts),
                clear_saved_condition_order=True,
                refresh_hz=project.settings.display.preferred_refresh_hz,
            )
        except ValueError:
            return ""
        try:
            validate_saved_condition_order(
                saved, condition_presentation_counts(draft),
                randomized_blocks=(
                    project.settings.session.condition_ordering == "randomized_blocks"
                ),
            )
        except ValueError:
            return (
                "The saved condition order no longer fits these conditions "
                "and presentation counts. "
                "Open Edit condition order in Session to update it."
            )
        return ""

    def _sync_presentation_count_cells(self) -> None:
        self._syncing = True
        for condition in self._document.ordered_conditions():
            key = condition.condition_id
            if key in self.presentation_count_spins and key not in self._presentation_counts:
                self.presentation_count_spins[key].setValue(
                    effective_condition_presentation_count(self._document.project, condition),
                )
        self._syncing = False

    def _sync_duration_cells(self) -> None:
        project = self._document.project
        refresh = project.settings.display.preferred_refresh_hz
        self._syncing = True
        for condition in self._document.ordered_conditions():
            key = condition.condition_id
            if key not in self.cycle_spins:
                continue
            spin = self.cycle_spins[key]
            recipe = condition.special_condition
            if recipe is not None:
                self._display_cycles[key] = recipe.trials
                spin.setRange(recipe.trials, recipe.trials)
                spin.setSpecialValueText(f"{recipe.trials} trials")
                spin.setAccessibleName(f"Trials for {condition.name}")
                spin.setToolTip("Change the trial design in Conditions.")
                spin.setEnabled(False)
                continue
            count = condition.sequence_count * condition.oddball_cycle_repeats_per_sequence
            prompt = "Complete oddball cycles per presentation. Each cycle includes one oddball."
            if condition.stream_duration_seconds is not None:
                count = 0
                prompt = "Select a display rate to resolve the saved duration."
                if refresh:
                    try:
                        timing = resolve_condition_stream_timing(project, condition, refresh)
                        count = timing.total_oddball_cycles
                        prompt = "Complete oddball cycles per presentation."
                    except ValueError as error:
                        prompt = f"{error} Choose cycles to replace the saved duration."
            self._display_cycles[key] = count
            spin.setMinimum(1 if count else 0)
            spin.setSpecialValueText("" if count else "Review" if refresh else "Set Hz")
            spin.setToolTip(prompt)
            spin.setValue(self._cycles.get(key, count))
        self._syncing = False

    def _default_frequency(self) -> float:
        return self.shared_frequency_spin.value() if self._shared_dirty else self._shared_hz

    def _sync_rows(self) -> None:
        self._syncing = True
        default = self._default_frequency()
        for condition in self._document.ordered_conditions():
            key = condition.condition_id
            if key not in self.frequency_spins:
                continue
            override = self._overrides.get(key, condition.base_hz)
            self.custom_frequency_checks[key].setChecked(override is not None)
            spin = self.frequency_spins[key]
            spin.setValue(default if override is None else override)
            spin.setVisible(override is not None)
        self._syncing = False

    def _shared_frequency_changed(self) -> None:
        if self._syncing:
            return
        self._shared_dirty = self.shared_frequency_spin.value() != self._display_shared_hz
        self._sync_rows()
        self._draft_changed()

    def _custom_frequency_toggled(self, condition_id: str, checked: bool) -> None:
        if self._syncing:
            return
        condition = self._document.get_condition(condition_id)
        if condition is None:
            return
        value = None
        if checked:
            # Restore a saved override if the researcher reverses a draft reset.
            value = (condition.base_hz if condition.base_hz is not None
                     else self._default_frequency())
        self._condition_frequency_changed(condition_id, value)
        if checked and self.custom_frequency_checks[condition_id].hasFocus():
            self.frequency_spins[condition_id].setFocus()

    def _condition_frequency_changed(self, condition_id: str, value: float | None) -> None:
        if self._syncing:
            return
        condition = self._document.get_condition(condition_id)
        if condition is None:
            return
        if value == condition.base_hz:
            self._overrides.pop(condition_id, None)
        else:
            self._overrides[condition_id] = value
        self._sync_rows()
        self._draft_changed()

    def _cycles_changed(self, condition_id: str, value: int) -> None:
        if self._syncing:
            return
        if value == self._display_cycles[condition_id]:
            self._cycles.pop(condition_id, None)
        else:
            self._cycles[condition_id] = value
        self._draft_changed()

    def _presentation_count_changed(self, condition_id: str, value: int) -> None:
        if self._syncing:
            return
        condition = self._document.get_condition(condition_id)
        if condition is None:
            return
        if value == effective_condition_presentation_count(self._document.project, condition):
            self._presentation_counts.pop(condition_id, None)
        else:
            self._presentation_counts[condition_id] = value
        self._draft_changed()

    def _update_presentation_totals(self) -> None:
        project = self._document.project
        for condition in self._document.ordered_conditions():
            key = condition.condition_id
            label = self.total_stimulation_labels.get(key)
            if label is None:
                continue
            count = self._presentation_counts.get(
                key, effective_condition_presentation_count(project, condition),
            )
            refresh = project.settings.display.preferred_refresh_hz
            cycles = self.cycle_spins[key].value()
            duration = self.duration_labels[key]
            seconds = None
            detail = self.cycle_spins[key].toolTip()
            if cycles and refresh:
                try:
                    timing = self._resolve_draft_stream(condition, refresh)
                except ValueError as error:
                    detail = str(error)
                else:
                    seconds = timing.duration_seconds
                    detail = (
                        f"{timing.total_stimuli} stimuli × {timing.frames_per_stimulus} frames "
                        f"at {refresh:g} Hz = {seconds:.12g} seconds. "
                        "Excludes lead-in, instructions, questions, waiting and feedback."
                    )
            elif not refresh:
                detail = "Select the display rate to calculate seconds."
            duration.setEnabled(seconds is not None)
            saved = condition.stream_duration_seconds
            duration.setText(
                f"{seconds:.8g} s" if seconds is not None else
                f"{saved:.8g} s" if saved is not None and not cycles else "—"
            )
            duration.setToolTip(detail)
            label.setText("Unresolved" if seconds is None else f"{count * seconds:g} s")
            label.setToolTip(
                "Set the refresh rate in Display to calculate the total."
                if seconds is None else
                f"{count} × {seconds:.12g} s of stimulation. "
                "Excludes lead-in, tasks, waiting and feedback.",
            )

        self._update_preview()

    def _resolve_draft_stream(
        self, condition: Condition, refresh_hz: float,
    ) -> ConditionStreamTiming:
        key = condition.condition_id
        override = self._overrides.get(key, condition.base_hz)
        draft = condition.model_copy(update={
            "sequence_count": 1,
            "oddball_cycle_repeats_per_sequence": self.cycle_spins[key].value(),
            "stream_duration_seconds": None,
            "base_hz": self._default_frequency() if override is None else override,
        })
        return resolve_condition_stream_timing(self._document.project, draft, refresh_hz)

    def _update_preview(self) -> None:
        preview = self.preview
        if preview is None:
            return
        key = preview.condition_combo.currentData()
        preview.condition_combo.setToolTip(preview.condition_combo.currentText())
        condition = self._document.get_condition(key) if key is not None else None
        project = self._document.project
        refresh = project.settings.display.preferred_refresh_hz
        if condition is None:
            preview.set_message("Add a condition to see its stimulus schedule.")
        elif condition.special_condition is not None:
            preview.set_message("Explicit Detection uses the trial design in Conditions.")
        elif refresh is None:
            preview.set_message("Select a refresh rate in Display to see the timeline.")
        elif not self.cycle_spins[key].value():
            preview.set_message("Choose a whole number of cycles to replace the saved duration.")
        else:
            try:
                timing = self._resolve_draft_stream(condition, refresh)
                on_off_frames(timing.frames_per_stimulus, condition.duty_cycle_mode)
            except ValueError as error:
                preview.set_message(str(error))
            else:
                preview.set_schedule(
                    timing, refresh_hz=refresh,
                    presentations=self.presentation_count_spins[key].value(),
                )

    def _draft_changed(self) -> None:
        self.error_label.hide()
        self._update_presentation_totals()
        self._update_actions()
        self.draft_changed.emit()

    def _update_actions(self) -> None:
        pending = self.has_pending_edits()
        self.apply_button.setEnabled(pending)
        self.discard_button.setEnabled(pending)

    def discard_pending_edits(self) -> None:
        self._overrides.clear()
        self._cycles.clear()
        self._presentation_counts.clear()
        self._shared_hz = self._document.project.settings.protocol.base_hz
        self._shared_dirty = False
        self._syncing = True
        self.shared_frequency_spin.setValue(self._shared_hz)
        self._display_shared_hz = self.shared_frequency_spin.value()
        self._syncing = False
        self.error_label.hide()
        self._update_actions()
        self._refresh_if_active()
        self.draft_changed.emit()

    def apply_pending_edits(self) -> bool:
        return self._apply_edits()

    def stimulus_planning_project(self) -> ProjectFile:
        """Use staged cycle counts in the calculator without applying them."""
        project = self._document.project
        if not self._cycles:
            return project
        conditions = [
            condition.model_copy(update={
                "sequence_count": 1,
                "oddball_cycle_repeats_per_sequence": self._cycles[condition.condition_id],
                "stream_duration_seconds": None,
            }) if condition.condition_id in self._cycles else condition
            for condition in project.conditions
        ]
        return project.model_copy(update={"conditions": conditions})

    def pending_presentation_counts(self) -> dict[str, int]:
        """Give the order editor the staged counts without committing timing."""

        return dict(self._presentation_counts)

    def order_edit_signature(self) -> tuple[object, ...]:
        """Reject an order derived before source or requested counts changed."""

        return (id(self._document.project), tuple(sorted(self._presentation_counts.items())))

    def apply_condition_order(
        self, order: list[str], seeds: RandomizationSeeds,
        *, condition_ordering: Literal["randomized_blocks"] | None = None,
    ) -> bool:
        """Validate and commit an exact order with all current timing/count drafts."""

        return self._apply_edits(
            saved_condition_order=order, order_seeds=seeds, condition_ordering=condition_ordering,
        )

    def clear_saved_order(self) -> bool:
        return self._apply_edits(clear_saved_condition_order=True)

    def _apply_edits(
        self, *, saved_condition_order: list[str] | None = None,
        order_seeds: RandomizationSeeds | None = None,
        clear_saved_condition_order: bool = False,
        condition_ordering: Literal["randomized_blocks"] | None = None,
    ) -> bool:
        if (not self.has_pending_edits() and saved_condition_order is None
                and not clear_saved_condition_order):
            return True
        shared = self.shared_frequency_spin.value() if self._shared_dirty else None
        overrides = dict(self._overrides)
        cycles = dict(self._cycles)
        presentation_counts = dict(self._presentation_counts)
        try:
            propose_condition_timing(
                self._document.project, shared_base_hz=shared, overrides=overrides,
                cycle_counts=cycles,
                presentation_counts=presentation_counts,
                saved_condition_order=saved_condition_order, order_seeds=order_seeds,
                clear_saved_condition_order=clear_saved_condition_order,
                condition_ordering=condition_ordering,
                refresh_hz=self._document.project.settings.display.preferred_refresh_hz,
            )
        except ValueError as error:
            self._show_timing_error(error)
            return False
        for condition_id, value in overrides.items():
            if value is None:
                continue
            condition = self._document.get_condition(condition_id)
            assert condition is not None
            current = effective_condition_base_hz(self._document.project, condition)
            if value in (current, self._default_frequency()):
                continue
            answer = QMessageBox.question(
                self, f"Condition frequency: {condition.name}", FREQUENCY_OVERRIDE_WARNING,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self._overrides.pop(condition_id, None)
                self._sync_rows()
                self._draft_changed()
                return False
        self._applying = True
        try:
            self._document.update_condition_timing(
                shared_base_hz=shared, overrides=overrides, cycle_counts=cycles,
                presentation_counts=presentation_counts,
                saved_condition_order=saved_condition_order, order_seeds=order_seeds,
                clear_saved_condition_order=clear_saved_condition_order,
                condition_ordering=condition_ordering,
                persist=saved_condition_order is not None,
            )
        except (ValueError, OSError) as error:
            self._show_timing_error(error)
            return False
        finally:
            self._applying = False
        self.discard_pending_edits()
        return True

    def _show_timing_error(self, error: ValueError | OSError) -> None:
        self.error_label.setText(describe_error("Condition timing", error))
        self.error_label.setToolTip(str(error))
        self.error_label.show()
