"""Plain-language participant reuse choices over the document randomization lifecycle."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.randomization import (
    RandomizationSeeds,
    configured_randomization_seeds,
    effective_randomization_modes,
    supports_independent_randomization,
)
from fpvs_studio.gui.components import (
    PAGE_SECTION_GAP,
    mark_error_text,
    mark_form_field_action,
    mark_secondary_action,
)
from fpvs_studio.gui.condition_order_dialog import ConditionOrderDialog
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.order_choices import populate_order_choices
from fpvs_studio.support.error_explanations import describe_error

if TYPE_CHECKING:
    from fpvs_studio.gui.condition_timing_table import ConditionTimingTable


SESSION_FORM_LABEL_WIDTH = 216
_SESSION_ORDER_FIELD_WIDTH = 340


class RandomizationEditor(QWidget):
    """Choose independently whether each pattern repeats across participants."""

    draft_changed = Signal()

    def __init__(self, document: ProjectDocument, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("randomization_editor")
        self._document = document
        self._syncing = False
        self._applying = False
        self._baseline: tuple[object, ...] = ()
        self._timing_table: ConditionTimingTable | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(PAGE_SECTION_GAP)
        self.mode_combos: dict[str, QComboBox] = {}
        self.heading_labels: dict[str, QLabel] = {}
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.condition_order_button = QPushButton("Edit condition order…", self)
        self.condition_order_button.setObjectName("condition_order_button")
        self.condition_order_button.setToolTip("Set the condition order for all participants.")
        mark_form_field_action(self.condition_order_button)

        self.clear_saved_order_button = QPushButton("Use automatic condition order", self)
        self.clear_saved_order_button.setObjectName("clear_saved_condition_order_button")
        self.clear_saved_order_button.setToolTip(
            "Remove the saved order. The choice in Condition order still applies."
        )
        mark_secondary_action(self.clear_saved_order_button)
        self.saved_order_status_label = QLabel(self)
        self.saved_order_status_label.setObjectName("saved_condition_order_status")
        self.saved_order_status_label.setProperty("setupMetricLabel", "true")
        self.saved_order_status_label.setWordWrap(True)
        self.saved_order_status_label.hide()

        for domain, title in (
            ("stimulus", "Image / word display order"),
            ("condition_order", "Condition order"),
            ("fixation", "Fixation cross color change timing"),
        ):
            label = QLabel(title, self)
            label.setObjectName(f"{domain}_randomization_heading")
            label.setProperty("setupMetricValue", "true")
            label.setFixedWidth(SESSION_FORM_LABEL_WIDTH)
            label.setWordWrap(True)
            combo = QComboBox(self)
            combo.setObjectName(f"{domain}_randomization_mode_combo")
            combo.setAccessibleName(title)
            populate_order_choices(combo, images=domain == "stimulus")
            combo.setFixedWidth(_SESSION_ORDER_FIELD_WIDTH)
            label.setBuddy(combo)
            self.mode_combos[domain] = combo
            self.heading_labels[domain] = label
            field: QWidget = combo
            if domain == "condition_order":
                field = QWidget(self)
                group = QVBoxLayout(field)
                group.setContentsMargins(0, 0, 0, 0)
                group.setSpacing(5)
                group.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
                controls = QHBoxLayout()
                controls.setSpacing(8)
                controls.addWidget(combo)
                controls.addWidget(self.condition_order_button)
                controls.addStretch(1)
                group.addLayout(controls)
                group.addWidget(self.saved_order_status_label)
                group.addWidget(
                    self.clear_saved_order_button, alignment=Qt.AlignmentFlag.AlignLeft,
                )
            form.addRow(label, field)
            combo.currentIndexChanged.connect(self._mode_changed)
        layout.addLayout(form)

        self.error_label = QLabel(self)
        self.error_label.setObjectName("randomization_error")
        self.error_label.setWordWrap(True)
        mark_error_text(self.error_label)
        self.error_label.hide()
        layout.addWidget(self.error_label)
        self.reset_patterns_button = QPushButton("Create new random patterns", self)
        self.reset_patterns_button.setToolTip(
            "Replace all saved patterns, including those reused across participants."
        )
        mark_secondary_action(self.reset_patterns_button)
        self.reset_patterns_button.hide()
        layout.addWidget(self.reset_patterns_button, alignment=Qt.AlignmentFlag.AlignLeft)
        QWidget.setTabOrder(self.mode_combos["stimulus"], self.mode_combos["condition_order"])
        self.condition_order_button.clicked.connect(self._edit_order)
        self.clear_saved_order_button.clicked.connect(self._clear_saved_order)
        self.reset_patterns_button.clicked.connect(self._reset_patterns)
        QWidget.setTabOrder(self.mode_combos["condition_order"], self.condition_order_button)
        QWidget.setTabOrder(self.condition_order_button, self.clear_saved_order_button)
        QWidget.setTabOrder(self.clear_saved_order_button, self.mode_combos["fixation"])
        QWidget.setTabOrder(self.mode_combos["fixation"], self.reset_patterns_button)
        document.project_changed.connect(self.refresh)
        self.refresh()

    def set_timing_table(self, table: ConditionTimingTable) -> None:
        self._timing_table = table

    def _edit_order(self) -> None:
        if not self.apply_pending_edits():
            return
        table = self._timing_table
        signature: Callable[[], object] = (table.order_edit_signature if table is not None
                                          else lambda: (id(self._document.project),))

        def save_order(order: list[str], seeds: RandomizationSeeds) -> None:
            if table is not None:
                if not table.apply_condition_order(
                    order, seeds, condition_ordering="randomized_blocks",
                ):
                    raise ValueError(table.error_label.text() or "Changes were not saved.")
            else:
                self._document.update_condition_timing(
                    saved_condition_order=order, order_seeds=seeds, persist=True,
                    condition_ordering="randomized_blocks",
                )

        dialog = ConditionOrderDialog(
            self._document.project, seeds=configured_randomization_seeds(self._document.project),
            presentation_counts=table.pending_presentation_counts() if table is not None else {},
            current_signature=signature, save_order=save_order, parent=self,
        )
        dialog.exec()

    def _clear_saved_order(self) -> None:
        if self._timing_table is not None:
            if not self._timing_table.clear_saved_order():
                self.error_label.setText(self._timing_table.error_label.text())
                self.error_label.setToolTip(self._timing_table.error_label.toolTip())
                self.error_label.show()
        else:
            try:
                self._document.update_condition_timing(clear_saved_condition_order=True)
            except ValueError as error:
                self.error_label.setText(describe_error("Clear condition order", error))
                self.error_label.setToolTip(str(error))
                self.error_label.show()

    def _state(self) -> tuple[object, ...]:
        return tuple(combo.currentData() for combo in self.mode_combos.values())

    def has_pending_edits(self) -> bool:
        return (bool(self._baseline) and supports_independent_randomization(self._document.project)
                and self._state() != self._baseline)

    def _mode_changed(self) -> None:
        if not self._syncing:
            self.error_label.hide()
            self._refresh_choice_details()
            self.draft_changed.emit()
            self.apply_pending_edits()

    def refresh(self) -> None:
        if self._applying:
            return
        eligible = supports_independent_randomization(self._document.project)
        self.setVisible(eligible)
        if not eligible:
            return
        conditions = self._document.project.conditions
        local = [item for item in conditions if item.special_condition is not None
                 and item.special_condition.image_order is not None]
        only_detection = bool(local) and len(local) == len(conditions)
        title = "Image / word display order"
        if only_detection:
            title = "Set image order in Conditions → Trial design"
        elif local:
            title += " (ordinary conditions)"
        fixation_title = (
            "Fixation timing and patterns"
            if self._document.project.settings.fixation_task.peripheral
            else "Fixation cross color change timing"
        )
        self.heading_labels["fixation"].setText(fixation_title)
        self.mode_combos["fixation"].setAccessibleName(fixation_title)
        self.heading_labels["stimulus"].setText(title)
        self.mode_combos["stimulus"].setAccessibleName(title)
        self.mode_combos["stimulus"].setVisible(not only_detection)
        if not self.has_pending_edits():
            modes = effective_randomization_modes(self._document.project)
            self._syncing = True
            for domain, combo in self.mode_combos.items():
                with QSignalBlocker(combo):
                    combo.setCurrentIndex(combo.findData(getattr(modes, domain)))
            self._baseline = self._state()
            self._syncing = False
            self.error_label.hide()
        self.clear_saved_order_button.setVisible(
            self._document.project.settings.session.saved_condition_order is not None,
        )
        self._refresh_choice_details()
        if self._validate_patterns() and self._timing_table is not None:
            if message := self._timing_table.saved_order_blocker():
                self.error_label.setText(message)
                self.error_label.setToolTip("")
                self.error_label.show()

    def _refresh_choice_details(self) -> None:
        saved = self._document.project.settings.session.saved_condition_order is not None
        for domain, combo in self.mode_combos.items():
            fixed = combo.currentData() == "fixed"
            if combo.currentData() == "sequential":
                detail = (
                    "Images follow filename order. Words follow list order.\n"
                    "Base and oddball lists each restart when they reach the end."
                )
            elif domain == "stimulus":
                detail = (
                    "Every participant receives the same image or word order for each presentation."
                    if fixed else "Studio shuffles images or words separately for each participant."
                )
            elif domain == "fixation" and self._document.project.settings.fixation_task.peripheral:
                detail = (
                    "Every participant sees the same changes at the same times."
                    if fixed else "Each participant gets a new pattern and timing of changes."
                )
            elif domain == "fixation":
                detail = (
                    "Every participant receives the same schedule of fixation color changes."
                    if fixed else "Studio varies the timing of color changes for each participant."
                )
            else:
                detail = (
                    "Every participant receives the same condition order."
                    if fixed else "Studio shuffles conditions separately for each participant."
                )
            if fixed:
                detail += "\nChanging project settings can change the pattern."
            combo.setToolTip(detail)
            combo.setAccessibleDescription(detail)
        fixed_order = self.mode_combos["condition_order"].currentData() == "fixed"
        self.saved_order_status_label.setText(
            "Saved order in use" if fixed_order else "Saved order inactive",
        )
        self.saved_order_status_label.setVisible(saved)

    def _validate_patterns(self) -> bool:
        try:
            configured_randomization_seeds(self._document.project)
        except ValueError:
            self.error_label.setText(
                "This project's stored random patterns need to be replaced. "
                "Choose Create new random patterns to continue."
            )
            self.error_label.setToolTip("")
            self.error_label.show()
            self.reset_patterns_button.show()
            return False
        self.reset_patterns_button.hide()
        return True

    def apply_pending_edits(self) -> bool:
        if self._syncing or not supports_independent_randomization(self._document.project):
            return True
        if not self._validate_patterns():
            return False
        if not self.has_pending_edits():
            return True
        self._applying = True
        try:
            self._document.update_randomization_settings(
                modes={domain: combo.currentData() for domain, combo in self.mode_combos.items()},
            )
        except ValueError as error:
            self.error_label.setText(describe_error("Save randomization settings", error))
            self.error_label.setToolTip(str(error))
            self.error_label.show()
            return False
        finally:
            self._applying = False
        self._baseline = self._state()
        self.error_label.hide()
        self.refresh()
        self.draft_changed.emit()
        return True

    def _reset_patterns(self) -> None:
        self._applying = True
        try:
            self._document.generate_new_randomization_seeds()
        except ValueError as error:
            self.error_label.setText(describe_error("Create randomization patterns", error))
            self.error_label.setToolTip(str(error))
            self.error_label.show()
            return
        finally:
            self._applying = False
        self.error_label.hide()
        if not self.apply_pending_edits():
            return
        self.refresh()
        self.draft_changed.emit()
