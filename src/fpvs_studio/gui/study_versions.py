"""Review protocol edits and browse local experiment versions."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from sqlite3 import Error as DatabaseError
from typing import TYPE_CHECKING, TypeVar

from PySide6.QtCore import QEventLoop, QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.setup_lock import read_setup_lock
from fpvs_studio.core.study_versions import (
    ProtocolDraft,
    StudyVersion,
    commit_setup_change,
    create_from_version,
    has_pending_setup_save,
    historical_draft,
    keep_saved_stimuli,
    list_versions,
    list_working_revisions,
    name_version,
    read_version_protocol,
    restore_version,
    saved_version_count,
    set_version_archived,
)
from fpvs_studio.core.study_visit_versions import (
    VisitVersionDecision,
    read_visit_version_decisions,
    version_display_name,
)
from fpvs_studio.gui.components import (
    ResultFeedbackLabel,
    apply_dialog_theme,
    mark_compact_action,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.document_support import DocumentError
from fpvs_studio.gui.visit_version_review_dialog import AssignedVisitsPage, VisitVersionReviewDialog
from fpvs_studio.gui.workers import BackgroundTask, ProgressTask
from fpvs_studio.preprocessing.manifest import create_empty_manifest
from fpvs_studio.runtime.participant_results import research_visits_by_version
from fpvs_studio.runtime.study_handoff import (
    ReviewableVisitVersion,
    decide_visit_versions,
    reviewable_visit_versions,
)

if TYPE_CHECKING:
    from fpvs_studio.gui.main_window import StudioMainWindow

_Result = TypeVar("_Result")


_FIELD_AREAS = {
    "conditions": "Conditions",
    "condition_modifiers": "Conditions",
    "demographics_questions": "Participant questions",
    "stimulus_sets": "Stimuli",
    "task_modules": "Participant tasks",
}
_SETTING_AREAS = {
    "display": "Display",
    "fixation_task": "Fixation and responses",
    "presentation": "Participant screens",
    "protocol": "Timing",
    "recording": "Recording",
    "session": "Session setup",
    "triggers": "Recording",
}


def _format_saved_at(saved_at: str) -> str:
    try:
        stamp = datetime.fromisoformat(saved_at.removesuffix(" UTC"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        local = stamp.astimezone()
    except (ValueError, OverflowError, OSError):
        return "Save date unavailable"
    hour = local.hour % 12 or 12
    period = "am" if local.hour < 12 else "pm"
    return f"{local:%B} {local.day}, {local.year} at {hour}:{local.minute:02d}{period}"


def _history_summary(version: StudyVersion, visit_count: int | None = None) -> str:
    sections: list[str] = []
    if reason := version.reason.strip():
        reason_text = "<br>".join(escape(line) for line in reason.splitlines())
        sections.append(f"<p><b>Reason for change</b><br>{reason_text}</p>")

    areas: dict[str, None] = {}
    for change in version.changes:
        if change == "First saved protocol":
            continue
        path = change.partition(":")[0]
        group, _, field = path.partition(" / ")
        if group == "settings":
            area = _SETTING_AREAS.get(field.partition(" / ")[0], "Experiment settings")
        elif group.startswith("Participant "):
            area = "Participant screens"
        elif group.startswith("Stimulus "):
            area = "Stimuli"
        else:
            area = _FIELD_AREAS.get(group.removesuffix(" order"), "Experiment settings")
        areas[area] = None

    if areas:
        sections.append(f"<p><b>What changed</b><br>{', '.join(areas)}</p>")
    elif "First saved protocol" in version.changes:
        sections.append("<p>First saved setup</p>")
    if visit_count is not None:
        visits = f"{visit_count:,} research {'visit' if visit_count == 1 else 'visits'}"
        sections.append(f"<p>{visits if visit_count else 'No recorded research visits'}</p>")
    return "".join(sections)


@dataclass(frozen=True)
class _VisitAssignmentSummary:
    remaining: int | None = None
    by_version: dict[str, list[ReviewableVisitVersion]] | None = field(default_factory=dict)

    @classmethod
    def from_visits(cls, visits: Iterable[ReviewableVisitVersion]) -> _VisitAssignmentSummary:
        remaining = 0
        by_version: dict[str, list[ReviewableVisitVersion]] = {}
        for visit in visits:
            version_id = visit.decision.version_id if visit.decision else None
            if version_id:
                by_version.setdefault(version_id, []).append(visit)
            else:
                remaining += 1
        return cls(remaining, by_version)

    @property
    def assigned(self) -> int:
        return sum(map(len, self.by_version.values())) if self.by_version else 0


class _VersionHistoryLayout(QVBoxLayout):
    def hasHeightForWidth(self) -> bool:  # noqa: N802
        # The history and roster scroll within the dialog's explicit size limits.
        return False


class ProtocolReviewCancelled(DocumentError):
    """The author kept the original study active."""


class _StudyCopied(ProtocolReviewCancelled):
    """The source was already restored and the new study is ready to open."""


class StudyVersionController:
    def __init__(
        self, window: StudioMainWindow, open_project: Callable[[Path], object] | None
    ) -> None:
        self.window = window
        self.document = window.document
        self.root = self.document.project_root
        self.open_project = open_project

    def _work(self, label: str | None, callback: Callable[[], _Result]) -> _Result:
        # Save callers need a synchronous decision. Native Qt continues to service
        # paints, events and the worker while this window-modal operation runs.
        loop = QEventLoop()
        values: list[_Result] = []
        errors: list[Exception] = []
        task = (
            ProgressTask(parent_widget=self.window, label=label, callback=callback)
            if label is not None else BackgroundTask(parent_widget=self.window, callback=callback)
        )
        task.succeeded.connect(values.append)
        task.failed.connect(errors.append)
        task.finished.connect(loop.quit)
        self.window.destroyed.connect(loop.quit)
        task.start()
        if not values and not errors:
            flags = QEventLoop.ProcessEventsFlag
            loop.exec(flags.AllEvents if label is not None else flags.ExcludeUserInputEvents)
        if errors:
            raise errors[0]
        if not values:
            raise ProtocolReviewCancelled("Version review closed.")
        return values[0]

    def review(
        self,
        draft: ProtocolDraft,
        *,
        version_id: str | None = None,
        on_fork: Callable[[ProtocolDraft], None] | None = None,
    ) -> str:
        first = QMessageBox(self.window)
        first.setIcon(QMessageBox.Icon.Warning)
        first.setWindowTitle("Review changes to this study")
        first.setText(
            "Participant data has already been collected. "
            "Save as a new study to keep the cohorts separate."
        )
        first.setTextFormat(Qt.TextFormat.PlainText)
        summary = list(draft.changes[:5])
        if len(draft.changes) > len(summary):
            summary.append(f"Show Details for all {len(draft.changes)} changes.")
            first.setDetailedText("\n".join(draft.changes))
        first.setInformativeText("\n".join(summary))
        new_study = first.addButton("Save as new study…", QMessageBox.ButtonRole.ActionRole)
        mark_primary_action(new_study)
        same = first.addButton(
            "Reviewed — continue in this study…", QMessageBox.ButtonRole.AcceptRole
        )
        cancel = first.addButton(QMessageBox.StandardButton.Cancel)
        first.setDefaultButton(cancel)
        first.setEscapeButton(cancel)
        first.exec()
        if first.clickedButton() is new_study:
            if on_fork is not None:
                on_fork(draft)
            elif self._copy(draft, version_id=version_id, restore_source_assets=version_id is None):
                self._reload()
                raise _StudyCopied("Saved as a separate study.")
            raise ProtocolReviewCancelled("The original study was kept.")
        if first.clickedButton() is not same:
            raise ProtocolReviewCancelled("The original study was kept.")
        second = QDialog(self.window)
        second.setWindowTitle("Confirm the risk to earlier data")
        second.setMinimumWidth(440)
        layout = QVBoxLayout(second)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)
        warning = QLabel("Earlier visits used a different protocol. Their data may be unusable "
                         "for your analysis. Pooling them with future visits may invalidate "
                         "the comparison.")
        warning.setWordWrap(True)
        layout.addWidget(warning)
        layout.addSpacing(4)
        label = QLabel("Why are you changing this study?")
        reason = QLineEdit()
        label.setBuddy(reason)
        layout.addWidget(label)
        layout.addWidget(reason)
        acknowledge = QCheckBox("I understand the risk to earlier data.")
        layout.addWidget(acknowledge)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        apply = buttons.addButton("Apply to future visits", QDialogButtonBox.ButtonRole.AcceptRole)
        apply.setAutoDefault(False)
        apply.setEnabled(False)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)

        def ready() -> None:
            apply.setEnabled(bool(reason.text().strip()) and acknowledge.isChecked())

        reason.textChanged.connect(ready)
        acknowledge.toggled.connect(ready)
        buttons.accepted.connect(second.accept)
        buttons.rejected.connect(second.reject)
        layout.addWidget(buttons)
        apply_dialog_theme(second)
        second.resize(460, 190)
        if second.exec() != QDialog.DialogCode.Accepted:
            raise ProtocolReviewCancelled("The original study was kept.")
        return reason.text().strip()

    def _choose_checkpoint(self) -> bool:
        dialog = QMessageBox(self.window)
        dialog.setWindowTitle("Save a project version?")
        dialog.setText("Keep a rollback copy of this setup?")
        dialog.setInformativeText(
            "Save changes only updates the project you open next time. "
            "Saving a project version also keeps a copy of the settings and stimuli "
            "that you can restore from Manage Projects."
        )
        version = dialog.addButton("Save project version", QMessageBox.ButtonRole.ActionRole)
        working = dialog.addButton("Save changes only", QMessageBox.ButtonRole.AcceptRole)
        cancel = dialog.addButton(QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(working)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        if dialog.clickedButton() is version:
            return True
        if dialog.clickedButton() is working:
            return False
        raise ProtocolReviewCancelled("Setup is still open.")

    def save(self, project: ProjectFile, completed_setup: bool) -> None:
        authorization = self.document.setup_edit_authorization

        def prepare() -> tuple[ProtocolDraft, bool, bool, bool] | None:
            draft = self.document.prepare_protocol_change(project)
            if not completed_setup and not draft.changes:
                commit_setup_change(
                    self.root, project, draft, "", research_visits_by_version,
                    save_version=False, completed_setup=False,
                    setup_authorization=authorization,
                )
                return None
            collected = bool(draft.changes) and bool(research_visits_by_version(self.root))
            first = completed_setup and saved_version_count(self.root) == 0
            pending = completed_setup and has_pending_setup_save(self.root)
            return draft, collected, first, pending

        reviewed = self._work(None, prepare)
        if reviewed is None:
            return
        draft, collected, first_version, pending = reviewed
        reason = ""
        if collected:
            try:
                reason = self.review(draft)
            except _StudyCopied:
                raise
            except ProtocolReviewCancelled:
                recovered = self._work(
                    "Keeping the saved protocol…",
                    lambda: keep_saved_stimuli(self.root, draft),
                )
                if recovered is not None:
                    self._reload()
                    self.window.statusBar().showMessage(f"Unapplied stimulus files: {recovered}")
                raise
        checkpoint = first_version or (
            completed_setup and (bool(draft.changes) or pending)
            and (authorization is not None or self._choose_checkpoint())
        )

        def persist() -> None:
            commit_setup_change(
                self.root, project, draft, reason, research_visits_by_version,
                save_version=checkpoint, completed_setup=completed_setup,
                setup_authorization=authorization,
            )

        if checkpoint:
            label = "Saving Project version 1…" if first_version else "Saving project version…"
            self._work(label, persist)
        else:
            self._work(None, persist)

    def _reload(self) -> None:
        _, project, manifest = self.document.read_existing(self.root)
        self.document.accept_library_project_update(
            project, manifest or create_empty_manifest(project.meta.project_id)
        )

    def _copy(
        self,
        draft: ProtocolDraft,
        *,
        version_id: str | None = None,
        restore_source_assets: bool = False,
        open_after: bool = True,
    ) -> Path | None:
        name, ok = QInputDialog.getText(self.window, "Save as new study", "New study name")
        if not ok:
            return None
        parent = (
            self.window._on_load_fpvs_root_dir()
            if self.window._on_load_fpvs_root_dir
            else self.root.parent
        )
        path = self._work(
            "Creating separate study…",
            lambda: create_from_version(
                self.root,
                Path(parent or self.root.parent),
                name,
                draft,
                source_version_id=version_id,
                restore_source_assets=restore_source_assets,
            ),
        )
        open_project = self.open_project
        if open_after and open_project is not None:
            QTimer.singleShot(0, lambda: open_project(path))
        return path

    def show_history(self) -> None:
        try:
            self._history()
        except ProtocolReviewCancelled:
            return
        except (OSError, ValueError, RuntimeError, DatabaseError) as error:
            QMessageBox.warning(self.window, "Experiment version history", str(error))

    def _review_visits(self, parent: QDialog) -> _VisitAssignmentSummary | None:
        try:
            versions, visits = self._work(
                "Reading research visits…",
                lambda: (list_versions(self.root), reviewable_visit_versions(self.root)),
            )
        except (DatabaseError, OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(parent, "Review visit versions", str(error))
            return None
        if not visits:
            QMessageBox.information(
                parent, "Review visit versions", "No research visits need a version review.",
            )
            return _VisitAssignmentSummary.from_visits(())
        choices = [
            (
                version.version_id,
                f"{version_display_name(number, version.label)} · "
                f"{_format_saved_at(version.saved_at)}",
            )
            for number, version in reversed(list(enumerate(versions, 1))) if not version.archived
        ]

        def save(
            expected: Mapping[str, int | None], version_id: str | None, reason: str,
        ) -> dict[str, VisitVersionDecision]:
            return self._work(
                "Saving version review…",
                lambda: decide_visit_versions(self.root, expected, version_id, reason),
            )

        review = VisitVersionReviewDialog(parent, visits, choices, save)
        review.exec()
        result = _VisitAssignmentSummary.from_visits(review.reviewed_visits())
        review.deleteLater()
        return result

    def _saved_visit_assignments(self) -> _VisitAssignmentSummary:
        try:
            if not read_visit_version_decisions(self.root):
                return _VisitAssignmentSummary()
            visits = reviewable_visit_versions(self.root)
        except (DatabaseError, OSError, RuntimeError, ValueError):
            logging.getLogger(__name__).warning(
                "visit_assignment_counts_unavailable", exc_info=True,
            )
            return _VisitAssignmentSummary(by_version=None)
        return _VisitAssignmentSummary.from_visits(visits)

    def _history(self) -> None:
        def load() -> tuple[
            list[StudyVersion], list[StudyVersion], dict[str, set[str]], str | None,
            _VisitAssignmentSummary,
        ]:
            lock = read_setup_lock(self.root)
            return (
                list_versions(self.root)[::-1], list_working_revisions(self.root)[::-1],
                research_visits_by_version(self.root), lock.version_id if lock else None,
                self._saved_visit_assignments(),
            )

        versions, revisions, visits, locked_version, assignments = self._work(
            "Reading experiment history…", load,
        )
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Experiment version history")
        dialog.setMinimumSize(560, 360)
        dialog.resize(660, 460)
        root_layout = _VersionHistoryLayout(dialog)
        root_layout.setContentsMargins(0, 0, 0, 0)
        pages = QStackedWidget(dialog)
        pages.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        root_layout.addWidget(pages)
        history_page = QWidget(pages)
        pages.addWidget(history_page)
        layout = QVBoxLayout(history_page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        lineage = self.window.document.study_lineage()
        if lineage:
            origin = QLabel("Created from " + lineage)
            origin.setTextFormat(Qt.TextFormat.PlainText)
            origin.setWordWrap(True)
            layout.addWidget(origin)
        if versions or visits.get("") or assignments.remaining or assignments.assigned:
            visit_header = QHBoxLayout()
            visit_header.setSpacing(8)
            visit_status = QLabel(dialog)
            visit_status.setObjectName("history_visit_assignment_status")
            visit_status.setWordWrap(True)
            visit_header.addWidget(visit_status, 1)
            review = QPushButton("Review visits…", dialog)
            mark_secondary_action(review)
            mark_compact_action(review)
            review.setAutoDefault(False)
            visit_header.addWidget(review)
            layout.addLayout(visit_header)

            def show_assignment_counts(counts: tuple[int, int]) -> None:
                remaining, assigned = counts
                labels = []
                if remaining:
                    visits_need = "visit needs" if remaining == 1 else "visits need"
                    labels.append(f"{remaining:,} {visits_need} a version assignment")
                if assigned and remaining:
                    labels.append(f"{assigned:,} manually assigned")
                elif assigned:
                    noun = "visit" if assigned == 1 else "visits"
                    labels.append(f"{assigned:,} {noun} manually assigned")
                visit_status.setText(" · ".join(labels))
                visit_status.setToolTip("")

            def open_visit_review() -> None:
                nonlocal assignments
                result = self._review_visits(dialog)
                if result is not None:
                    assignments = result
                    show_assignment_counts((result.remaining or 0, result.assigned))
                    scroll = summary.verticalScrollBar()
                    position = scroll.value()
                    refresh()
                    scroll.setValue(position)

            if assignments.remaining is not None:
                show_assignment_counts((assignments.remaining, assignments.assigned))
            elif visits.get(""):
                count = len(visits[""])
                visit_status.setText(
                    "1 research visit has no recorded version" if count == 1
                    else f"{count:,} research visits have no recorded version"
                )
                visit_status.setToolTip(", ".join(sorted(visits[""])))
            review.clicked.connect(open_visit_review)
        items = QListWidget()
        items.setAccessibleName("Saved versions")
        items.setTextElideMode(Qt.TextElideMode.ElideRight)
        details = QLabel()
        details.setObjectName("study_version_summary")
        details.setAccessibleName("Selected version summary")
        details.setTextFormat(Qt.TextFormat.RichText)
        details.setWordWrap(True)
        details.setAlignment(Qt.AlignmentFlag.AlignTop)
        details.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        summary = QScrollArea()
        summary.setFrameShape(QFrame.Shape.NoFrame)
        summary.setWidgetResizable(True)
        summary.setWidget(details)
        summary.setMinimumHeight(64)
        def update_row(index: int) -> None:
            version = versions[index]
            stamp = _format_saved_at(version.saved_at)
            title = version_display_name(len(versions) - index, version.label)
            if version.archived:
                stamp += " · Archived"
            item = items.item(index)
            item.setText(f"{title}\n{stamp}")
            item.setToolTip(f"{escape(title)}<br>{escape(stamp)}")

        for index in range(len(versions)):
            items.addItem("")
            update_row(index)
        working_records = [
            version for version in revisions if version.reason or visits.get(version.version_id)
        ]
        if working_records:
            items.addItem("Setups without a saved version")
        saved_heading = QLabel("Saved versions", dialog)
        mark_text_role(saved_heading, "sectionTitle")
        saved_heading.setBuddy(items)
        archive_feedback = ResultFeedbackLabel("", dialog)
        archive_feedback.setObjectName("version_archive_feedback")
        show_archived = QCheckBox("Show archived", dialog)
        archive_action = QPushButton("Archive", dialog)
        archive_action.setAutoDefault(False)
        mark_compact_action(archive_action)
        mark_secondary_action(archive_action)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(saved_heading)
        actions.addStretch()
        actions.addWidget(archive_feedback)
        if versions:
            actions.addWidget(show_archived)
            actions.addWidget(archive_action)
        else:
            show_archived.hide()
            archive_action.hide()
        saved_section = QVBoxLayout()
        saved_section.setSpacing(6)
        saved_section.addLayout(actions)
        saved_section.addWidget(items, 1)
        layout.addLayout(saved_section, 1)

        details_heading = QLabel("Version details", dialog)
        mark_text_role(details_heading, "sectionTitle")
        details_heading.setBuddy(summary)
        recorded_count = QLabel(history_page)
        recorded_count.setObjectName("version_recorded_visit_count")
        mark_text_role(recorded_count, "supporting")
        manual_count = QLabel(history_page)
        manual_count.setObjectName("version_manual_visit_count")
        mark_text_role(manual_count, "supporting")
        show_manual = QPushButton(history_page)
        show_manual.setObjectName("show_version_manual_visits")
        mark_secondary_action(show_manual)
        mark_compact_action(show_manual)
        show_manual.setAutoDefault(False)
        show_manual.setToolTip("Show the participants and visits assigned to this version.")
        details_header = QHBoxLayout()
        details_header.setSpacing(10)
        details_header.addWidget(details_heading)
        details_header.addStretch()
        details_header.addWidget(recorded_count)
        details_header.addWidget(manual_count)
        details_header.addWidget(show_manual)
        details_section = QVBoxLayout()
        details_section.setSpacing(6)
        details_section.addLayout(details_header)
        details_section.addWidget(summary, 1)
        layout.addLayout(details_section, 1)

        def selected() -> StudyVersion:
            return versions[items.currentRow()]

        def open_manual_visits() -> None:
            row = items.currentRow()
            version = selected()
            assigned_visits = (assignments.by_version or {}).get(version.version_id, [])
            if not assigned_visits:
                return
            title = version_display_name(len(versions) - row, version.label)

            def back() -> None:
                pages.setCurrentWidget(history_page)
                pages.removeWidget(roster)
                roster.deleteLater()
                show_manual.setFocus()

            roster = AssignedVisitsPage(title, assigned_visits, back, pages)
            pages.addWidget(roster)
            pages.setCurrentWidget(roster)
            roster.table.setFocus()

        show_manual.clicked.connect(open_manual_visits)

        def refresh() -> None:
            row = items.currentRow()
            is_snapshot = 0 <= row < len(versions)
            version = versions[row] if is_snapshot else None
            archivable = bool(version and row > 0 and version.version_id != locked_version)
            archived = bool(version and version.archived)
            archive_action.setText("Unarchive" if archived else "Archive")
            archive_action.setAccessibleName("Unarchive version" if archived else "Archive version")
            archive_action.setEnabled(archivable or archived)
            if version and not archivable and not archived:
                archive_action.setToolTip(
                    "This version is pinned by the setup lock."
                    if version.version_id == locked_version
                    else "Save a newer version before archiving this one."
                )
            else:
                archive_action.setToolTip(
                    "Return this version to the saved list." if archived else
                    "Hide this version from the saved list and new assignments."
                )
            for action in (inspect, rename, restore, copy):
                action.setEnabled(is_snapshot)
            assigned_visits = (
                (assignments.by_version or {}).get(version.version_id, []) if version else []
            )
            recorded_count.setVisible(is_snapshot)
            manual_count.setVisible(is_snapshot and not assigned_visits)
            show_manual.setVisible(bool(assigned_visits))
            show_manual.setEnabled(bool(assigned_visits))
            if version:
                recorded = visits.get(version.version_id, set())
                noun = "visit" if len(recorded) == 1 else "visits"
                recorded_count.setText(f"{len(recorded):,} recorded {noun}")
                recorded_count.setToolTip(escape(", ".join(sorted(recorded))))
                if assigned_visits:
                    count = len(assigned_visits)
                    show_manual.setText(f"{count:,} manually assigned…")
                    noun = "visit" if count == 1 else "visits"
                    show_manual.setAccessibleName(f"Show {count:,} manually assigned {noun}")
                else:
                    manual_count.setText(
                        "Manual count unavailable" if assignments.by_version is None
                        else "0 manually assigned"
                    )
                details.setText(_history_summary(version))
                details.setToolTip("")
            elif working_records:
                sections = [
                    f"<p><b>{escape(_format_saved_at(record.saved_at))}</b></p>"
                    + _history_summary(record, len(visits.get(record.version_id, ())))
                    for record in working_records
                ]
                details.setText("<hr>".join(sections))
                details.setToolTip("")
            else:
                details.setText("No saved versions yet. Save the project at the end of Setup.")
                details.setToolTip("")
            summary.setVisible(bool(details.text()))
            layout.setStretchFactor(details_section, 1 if details.text() else 0)
            summary.verticalScrollBar().setValue(0)

        inspect = QPushButton("Open read-only…", dialog)
        inspect.clicked.connect(
            lambda: self._inspect_version(dialog, selected(), len(versions) - items.currentRow())
        )
        mark_primary_action(inspect)
        rename = QPushButton("Name…", dialog)
        rename.setAccessibleName("Name version")
        restore = QPushButton("Restore…", dialog)
        restore.setAccessibleName("Restore selected version")
        copy = QPushButton("Save as new study…", dialog)
        close = QPushButton("Close", dialog)
        close.clicked.connect(dialog.reject)
        footer = QHBoxLayout()
        footer.setSpacing(6)
        choice: QPushButton | None = None

        def choose(button: QPushButton) -> None:
            nonlocal choice
            choice = button
            dialog.accept()

        for action in (rename, restore, copy):
            action.clicked.connect(lambda _checked=False, button=action: choose(button))
            footer.addWidget(action)
        footer.addStretch(1)
        footer.addWidget(close)
        footer.addWidget(inspect)
        for action in (rename, restore, copy, close):
            mark_secondary_action(action)
        for action in (rename, restore, copy, close, inspect):
            mark_compact_action(action)
            action.setAutoDefault(False)
        dialog.setTabOrder(close, inspect)
        layout.addLayout(footer)

        def filter_archived() -> None:
            archived_count = sum(version.archived for version in versions)
            caption = f"Show archived ({archived_count:,})" if archived_count else "Show archived"
            show_archived.setText(caption)
            show_archived.setEnabled(bool(archived_count))
            if not archived_count:
                with QSignalBlocker(show_archived):
                    show_archived.setChecked(False)
            row = items.currentRow()
            with QSignalBlocker(items):
                for index, version in enumerate(versions):
                    items.item(index).setHidden(version.archived and not show_archived.isChecked())
                if items.count() and (row < 0 or items.item(row).isHidden()):
                    nearest = min(
                        (i for i in range(items.count()) if not items.item(i).isHidden()),
                        key=lambda i: abs(i - row),
                    )
                    items.setCurrentRow(nearest)
                    items.scrollToItem(items.item(nearest))
            refresh()

        def archive_selected() -> None:
            row = items.currentRow()
            version = selected()
            archive = not version.archived
            try:
                self._work(
                    "Updating version history…",
                    lambda: set_version_archived(self.root, version.version_id, archived=archive),
                )
            except (OSError, ValueError, RuntimeError, DatabaseError) as error:
                QMessageBox.warning(dialog, "Experiment version history", str(error))
                return
            versions[row] = replace(version, archived=archive)
            update_row(row)
            filter_archived()
            action = "archived" if archive else "unarchived"
            archive_feedback.setText(f"Version {len(versions) - row} {action}")
            archive_feedback.show_feedback()
            items.setFocus()

        archive_action.clicked.connect(archive_selected)
        show_archived.toggled.connect(filter_archived)
        items.currentRowChanged.connect(refresh)
        filter_archived()
        apply_dialog_theme(dialog)
        items.setFocus()
        result = dialog.exec()
        row = items.currentRow()
        dialog.deleteLater()
        if result != QDialog.DialogCode.Accepted or not choice:
            return
        version = versions[row]
        if choice is rename:
            label, ok = QInputDialog.getText(
                self.window, "Name experiment version", "Optional name", text=version.label
            )
            if ok:
                name_version(self.root, version.version_id, label)
            return
        if self.window.is_launch_busy():
            raise DocumentError("Finish the current visit before switching experiment versions.")
        if not self.window.flush_pending_edits() or self.document.dirty:
            raise DocumentError(
                "Save or discard open edits before switching to another experiment version."
            )
        draft = self._work(
            "Checking the selected version…",
            lambda: historical_draft(self.root, version.version_id),
        )
        if choice is copy:
            self._copy(draft, version_id=version.version_id)
            return
        if draft.changes:
            authorization = None
            if self.document.setup_locked:
                if self.document.setup_edit_authorization is not None:
                    raise DocumentError("Save or discard setup edits before restoring a version.")
                if not self.window._setup_lock.authorize(keep_for_edit=True):
                    return
                authorization = self.document.setup_edit_authorization
                self.document.setup_edit_authorization = None
            if not visits and draft.previous not in {v.version_id for v in versions}:
                number = len(versions) - row
                answer = QMessageBox.question(
                    self.window, f"Restore Version {number}?",
                    f"Replace the current working settings and stimuli with Version {number}? "
                    "Changes made since the last saved version will be lost.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            reason = self.review(draft, version_id=version.version_id) if visits else ""
            self._work(
                "Restoring the saved experiment…",
                lambda: restore_version(
                    self.root, draft, reason, research_visits_by_version,
                    setup_authorization=authorization,
                ),
            )
            self._reload()

    def _inspect_version(self, parent: QDialog, version: StudyVersion, number: int) -> None:
        try:
            protocol = self._work(
                "Reading saved settings…",
                lambda: read_version_protocol(self.root, version.version_id),
            )
        except (OSError, ValueError, RuntimeError, DatabaseError) as error:
            QMessageBox.warning(parent, "Unable to open saved version", str(error))
            return
        dialog = QDialog(parent)
        dialog.setWindowTitle(f"Version {number} — read-only")
        dialog.setMinimumSize(420, 300)
        dialog.resize(660, 460)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        tree = QTreeWidget(dialog)
        tree.setAccessibleName("Saved experiment settings")
        tree.setHeaderLabels(["Setting", "Saved value"])
        layout.addWidget(tree)
        groups: dict[QTreeWidgetItem, dict | list] = {}

        def add(parent_item: QTreeWidgetItem, key: str, value: object) -> QTreeWidgetItem:
            item = QTreeWidgetItem(parent_item, [key])
            if isinstance(value, (dict, list)):
                if value:
                    groups[item] = value
                    item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            else:
                display = "—" if value is None else str(value)
                item.setText(1, display)
                item.setToolTip(1, display)
            item.setToolTip(0, key)
            return item

        def expand(item: QTreeWidgetItem) -> None:
            value = groups.pop(item, None)
            if isinstance(value, dict):
                for name, child in value.items():
                    add(item, name.replace("_", " "), child)
            elif isinstance(value, list):
                for index, child in enumerate(value, 1):
                    name = child.get("name") if isinstance(child, dict) else None
                    add(item, str(name or index), child)

        tree.itemExpanded.connect(expand)
        for name, value in protocol.items():
            item = add(tree.invisibleRootItem(), name.replace("_", " "), value)
            if name == "settings":
                item.setExpanded(True)
                for index in range(item.childCount()):
                    child = item.child(index)
                    if child is not None and child.toolTip(0) == "protocol":
                        child.setExpanded(True)
        tree.setColumnWidth(0, 260)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        apply_dialog_theme(dialog)
        dialog.exec()
        dialog.deleteLater()
