"""Review human assignments for visits without a recorded version."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from html import escape
from itertools import groupby
from sqlite3 import Error as DatabaseError

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QSignalBlocker, Qt
from PySide6.QtGui import QKeySequence, QShortcut, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.study_visit_versions import MAX_VERSION_REASON_LENGTH, VisitVersionDecision
from fpvs_studio.gui.components import (
    ResultFeedbackLabel,
    apply_dialog_theme,
    mark_compact_action,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.runtime.study_handoff import ReviewableVisitVersion


def _participant_order(number: str) -> tuple[int, int, str, str]:
    if number.isascii() and number.isdecimal():
        digits = number.lstrip("0")
        return 0, len(digits), digits, number
    return 1, 0, number.casefold(), number


def _visit_labels(
    visits: Iterable[ReviewableVisitVersion],
) -> list[tuple[ReviewableVisitVersion, str]]:
    ordered = sorted(visits, key=lambda visit: (
        _participant_order(visit.participant_number), visit.visit_number or 0,
        visit.session_id or "", visit.visit_id,
    ))
    labels = [
        f"Visit {visit.visit_number}" if visit.visit_number else "Visit number unavailable"
        for visit in ordered
    ]
    repeats = Counter((visit.participant_number, visit.visit_number) for visit in ordered)
    for index, visit in enumerate(ordered):
        if repeats[visit.participant_number, visit.visit_number] > 1 or visit.visit_number is None:
            labels[index] += f" · {visit.session_id or 'Session unavailable'}"
    repeats_with_session = Counter(
        (visit.participant_number, label) for visit, label in zip(ordered, labels, strict=True)
    )
    return [
        (
            visit,
            f"{label} · {visit.visit_id.removeprefix('historical-')[:8]}"
            if repeats_with_session[visit.participant_number, label] > 1 else label,
        )
        for visit, label in zip(ordered, labels, strict=True)
    ]


class AssignedVisitsPage(QWidget):
    def __init__(
        self, title: str, visits: list[ReviewableVisitVersion], back: Callable[[], None],
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("version_assigned_visits_page")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        heading = QLabel("Manually assigned visits", self)
        mark_text_role(heading, "sectionTitle")
        header.addWidget(heading, 1)
        back_button = QPushButton("Back to version details", self)
        mark_secondary_action(back_button)
        mark_compact_action(back_button)
        back_button.setAutoDefault(False)
        back_button.clicked.connect(back)
        header.addWidget(back_button)
        layout.addLayout(header)

        version = QLabel(title, self)
        version.setTextFormat(Qt.TextFormat.PlainText)
        version.setWordWrap(True)
        version.setToolTip(escape(title))
        mark_text_role(version, "supporting")
        layout.addWidget(version)

        self.table = QTableWidget(len(visits), 2, self)
        self.table.setObjectName("version_assigned_visits")
        self.table.setAccessibleName("Manually assigned participants and visits")
        self.table.setHorizontalHeaderLabels(("Participant", "Visit"))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        column_header = self.table.horizontalHeader()
        column_header.setSectionsClickable(False)
        column_header.setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        )
        column_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        column_header.resizeSection(0, 144)
        column_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for row, (visit, label) in enumerate(_visit_labels(visits)):
            for column, text in enumerate((visit.participant_number, label)):
                cell = QTableWidgetItem(text)
                cell.setToolTip(escape(text))
                self.table.setItem(row, column, cell)
        self.table.setCurrentCell(0, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
        layout.addWidget(self.table, 1)
        shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(back)


class VisitVersionReviewDialog(QDialog):
    _CLEAR_CHOICE = 1

    def __init__(
        self,
        parent: QWidget,
        visits: list[ReviewableVisitVersion],
        versions: list[tuple[str, str]],
        save: Callable[
            [Mapping[str, int | None], str | None, str], dict[str, VisitVersionDecision],
        ],
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Review visit versions")
        self.setMinimumSize(560, 360)
        self.resize(660, 435)
        self._save_assignment = save
        self._selected: list[int] = []
        self._assigned: list[int] = []
        ordered = _visit_labels(visits)
        self._visits = [visit for visit, _ in ordered]
        self._labels = [
            f"Participant {visit.participant_number} · {label}" for visit, label in ordered
        ]
        self._unassigned = {
            row for row, visit in enumerate(self._visits)
            if visit.decision is None or visit.decision.version_id is None
        }

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self._select_unassigned_button = QPushButton("Select unassigned", self)
        self._select_unassigned_button.setToolTip(
            "Select all unassigned visits. Use Shift for a range, or Ctrl or Command "
            "to toggle individual visits."
        )
        self._select_unassigned_button.clicked.connect(self._select_unassigned)
        self._clear_selection_button = QPushButton("Clear selection", self)
        for button in (self._select_unassigned_button, self._clear_selection_button):
            button.setAutoDefault(False)
            mark_secondary_action(button)
            mark_compact_action(button)
            tools.addWidget(button)
        tools.addStretch()
        self._selection_count = ResultFeedbackLabel("", self)
        self._selection_count.setObjectName("visit_version_selection_count")
        tools.addWidget(self._selection_count)
        layout.addLayout(tools)

        self._rows = QListWidget(self)
        self._rows.setObjectName("visit_version_rows")
        self._rows.setAccessibleName("Visits without a recorded version")
        self._rows.setAccessibleDescription(
            "Use Shift to select a range, or Ctrl-click or Command-click to toggle a visit."
        )
        self._rows.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._rows.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._clear_selection_button.clicked.connect(self._rows.clearSelection)
        for index in range(len(self._visits)):
            self._rows.addItem("")
            self._update_row(index)
        layout.addWidget(self._rows, 1)

        self._form = QFormLayout()
        self._version = QComboBox(self)
        self._version.setObjectName("visit_version")
        self._version.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon,
        )
        self._version.setMinimumContentsLength(20)
        self._version.addItem("Choose a saved version…", None)
        self._version.addItem("No version assigned", None)
        model = self._version.model()
        assert isinstance(model, QStandardItemModel)
        self._clear_choice = model.item(self._CLEAR_CHOICE)
        for version_id, label in versions:
            self._version.addItem(label, version_id)
            self._version.setItemData(
                self._version.count() - 1, escape(label), Qt.ItemDataRole.ToolTipRole,
            )
        self._form.addRow("&Saved version", self._version)
        self._previous_reason = QLineEdit(self)
        self._previous_reason.setReadOnly(True)
        self._form.addRow("Last review reason", self._previous_reason)
        self._reason = QLineEdit(self)
        self._reason.setObjectName("visit_version_reason")
        self._reason.setMaxLength(MAX_VERSION_REASON_LENGTH)
        self._form.addRow("&Reason", self._reason)
        layout.addLayout(self._form)

        if not versions:
            note = QLabel("Save an experiment version before assigning a visit.", self)
            note.setWordWrap(True)
            layout.addWidget(note)

        footer = QHBoxLayout()
        footer.addStretch()
        close = QPushButton("Close", self)
        close.clicked.connect(self.reject)
        mark_secondary_action(close)
        self._commit = QPushButton("Assign version", self)
        self._commit.clicked.connect(self._commit_change)
        mark_primary_action(self._commit)
        for button in (close, self._commit):
            button.setAutoDefault(False)
            mark_compact_action(button)
            footer.addWidget(button)
        layout.addLayout(footer)

        self._rows.itemSelectionChanged.connect(self._selection_changed)
        self._version.currentIndexChanged.connect(self._refresh_action)
        self._reason.textChanged.connect(self._refresh_action)
        self._rows.setCurrentRow(0)
        self._selection_changed()
        self._rows.setFocus(Qt.FocusReason.OtherFocusReason)
        apply_dialog_theme(self)

    def reviewed_visits(self) -> tuple[ReviewableVisitVersion, ...]:
        """Include decisions saved since this review opened."""
        return tuple(self._visits)

    def _update_row(self, index: int) -> None:
        decision = self._visits[index].decision
        label = self._labels[index]
        status = (
            f"{decision.version_label} · Manually assigned"
            if decision and decision.version_id else "No version assigned"
        )
        item = self._rows.item(index)
        item.setText(f"{label}\n{status}")
        tip = f"{escape(label)}<br>{escape(status)}"
        if decision:
            tip += f"<br>{escape(decision.reason)}"
        item.setToolTip(tip)

    def _select_unassigned(self) -> None:
        unassigned = sorted(self._unassigned)
        if not unassigned:
            return
        selection = QItemSelection()
        model = self._rows.model()
        for _, run in groupby(enumerate(unassigned), lambda item: item[1] - item[0]):
            rows = [row for _, row in run]
            selection.select(model.index(rows[0], 0), model.index(rows[-1], 0))
        self._rows.selectionModel().select(
            selection, QItemSelectionModel.SelectionFlag.ClearAndSelect,
        )
        if self._rows.currentRow() not in self._unassigned:
            first = unassigned[0]
            self._rows.setCurrentRow(first, QItemSelectionModel.SelectionFlag.NoUpdate)
            self._rows.scrollToItem(self._rows.item(first))
        self._rows.setFocus()
        self._selection_count.show_feedback()

    def _selection_changed(self) -> None:
        self._selected = sorted(self._rows.row(item) for item in self._rows.selectedItems())
        self._assigned = [
            row for row in self._selected
            if (decision := self._visits[row].decision) and decision.version_id
        ]
        count = len(self._selected)
        selected_label = f"{count:,} selected"
        if self._assigned:
            selected_label += f" · {len(self._assigned):,} already assigned"
        self._selection_count.reset_feedback()
        self._selection_count.setText(selected_label)
        self._select_unassigned_button.setEnabled(bool(self._unassigned))
        self._clear_selection_button.setEnabled(bool(count))
        self._clear_choice.setEnabled(bool(self._assigned))
        self._version.setEnabled(bool(count and (self._version.count() > 2 or self._assigned)))
        decision = self._visits[self._selected[0]].decision if count == 1 else None
        chosen = (
            self._version.findData(decision.version_id) if decision and decision.version_id else 0
        )
        with QSignalBlocker(self._version), QSignalBlocker(self._reason):
            self._version.setCurrentIndex(max(0, chosen))
            self._reason.clear()
        self._form.setRowVisible(self._previous_reason, decision is not None)
        self._previous_reason.setText(decision.reason if decision else "")
        self._previous_reason.setToolTip(escape(decision.reason) if decision else "")
        self._refresh_action()

    def _refresh_action(self) -> None:
        clearing = self._version.currentIndex() == self._CLEAR_CHOICE
        version_id = self._version.currentData()
        count = len(self._assigned if clearing else self._selected)
        self._version.setToolTip(escape(self._version.currentText()))
        if clearing:
            action = f"Clear {count:,} assignments" if count > 1 else "Clear assignment"
            prompt = "Why are you clearing this assignment?"
        else:
            action = f"Assign to {count:,} visits" if count > 1 else "Assign version"
            if count and count == len(self._assigned):
                action = f"Update {count:,} assignments" if count > 1 else "Update assignment"
            prompt = "What confirms this version?" if version_id else "Choose a saved version first"
        self._commit.setText(action)
        self._reason.setPlaceholderText(prompt)
        self._reason.setEnabled(bool(count and (clearing or version_id)))
        self._commit.setEnabled(self._reason.isEnabled() and bool(self._reason.text().strip()))

    def _commit_change(self) -> None:
        clearing = self._version.currentIndex() == self._CLEAR_CHOICE
        rows = self._assigned if clearing else self._selected
        version_id = self._version.currentData()
        reason = self._reason.text()
        expected = {}
        for row in rows:
            visit = self._visits[row]
            expected[visit.visit_id] = visit.decision.decision_id if visit.decision else None
        try:
            self.setEnabled(False)
            try:
                decisions = self._save_assignment(expected, version_id, reason)
            finally:
                self.setEnabled(True)
        except (DatabaseError, OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "Review visit versions", str(error))
            return
        for row in rows:
            visit = self._visits[row]
            self._visits[row] = replace(visit, decision=decisions[visit.visit_id])
            self._update_row(row)
        if clearing:
            self._unassigned.update(rows)
        else:
            self._unassigned.difference_update(rows)
        self._selection_changed()
        self._selection_count.show_feedback()
