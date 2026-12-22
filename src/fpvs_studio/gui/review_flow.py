"""Review's Qt timeline and native editing menus. No experiment is compiled here."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.session_ordering import session_presentation_count
from fpvs_studio.core.task_models import TaskPhase
from fpvs_studio.gui.components import mark_compact_action, mark_text_role
from fpvs_studio.gui.design_system import resolve_studio_theme
from fpvs_studio.gui.document import DocumentError, ProjectDocument
from fpvs_studio.gui.review_flow_model import Flow, Node, build_flow
from fpvs_studio.gui.review_flow_remove import UndoRemoval, removal_for
from fpvs_studio.gui.review_timeline import Timeline
from fpvs_studio.gui.workspace_icons import workspace_icon

if TYPE_CHECKING:
    from fpvs_studio.gui.condition_setup_step import ConditionSetupStep


class ReviewPane(QWidget):
    """Review the planned visit and the settings that produce it."""

    def __init__(
        self, document: ProjectDocument, summary: QWidget, conditions: ConditionSetupStep,
        prepare: Callable[[], bool], navigate: Callable[[str, str], None],
    ) -> None:
        super().__init__()
        self._document = document
        self._conditions = conditions
        self._prepare = prepare
        self._navigate = navigate
        self._undo: UndoRemoval | None = None
        self._seed = 0
        self._flow: Flow | None = None
        self._dirty = True
        self.tabs = QTabBar(self)
        self.tabs.setObjectName("review_views")
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.addTab("Experiment flow")
        self.tabs.addTab("Settings summary")
        self.caption = QLabel(self)
        self.caption.setObjectName("review_visit_counts")
        self.caption.setProperty("reviewVisitCounts", "true")
        self.caption.setWordWrap(True)
        mark_text_role(self.caption, "body")
        self.shuffle = QPushButton("Shuffle preview", self)
        self.shuffle.setObjectName("review_shuffle")
        self.shuffle.setToolTip("Only the preview changes. The saved order stays the same.")
        mark_compact_action(self.shuffle)
        self.shuffle.clicked.connect(self._shuffle)
        self.shuffle.hide()
        row = QHBoxLayout()
        row.addWidget(self.tabs)
        row.addStretch()
        row.addWidget(self.shuffle)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)
        self._layout.addWidget(self.caption)
        self._layout.addLayout(row)
        summary_content = QWidget(self)
        summary_content.setObjectName("review_summary_content")
        summary_layout = QVBoxLayout(summary_content)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        summary_layout.addWidget(summary)
        summary_layout.addStretch()
        self._summary = QScrollArea(self)
        self._summary.setObjectName("review_summary_scroll")
        self._summary.setWidgetResizable(True)
        self._summary.setFrameShape(QFrame.Shape.NoFrame)
        self._summary.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._summary.setWidget(summary_content)
        self._layout.addWidget(self._summary, 1)
        self._summary.hide()
        self.view = Timeline(self)
        self.view.canvas.requested.connect(self._request)
        self._layout.addWidget(self.view, 1)
        footer = QHBoxLayout()
        self.hint = QLabel(self)
        mark_text_role(self.hint, "metadata")
        self.undo = QPushButton("Undo removal", self)
        mark_compact_action(self.undo)
        self.undo.clicked.connect(self._restore)
        self.undo.hide()
        footer.addWidget(self.hint, 1)
        footer.addWidget(self.undo)
        self._layout.addLayout(footer)
        self.tabs.currentChanged.connect(self._switch)
        self._document.project_changed.connect(self._invalidate)
        self._document.saved.connect(self.clear_undo)
        self._shortcut = QShortcut(QKeySequence.StandardKey.Undo, self)
        self._shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._shortcut.activated.connect(self._restore)
        self._shortcut.setEnabled(False)

    def _invalidate(self) -> None:
        self._dirty = True
        if self._undo and not self._undo.can_undo(self._document):
            self.clear_undo()

    def clear_undo(self) -> None:
        self._undo = None
        self._sync_undo()

    def _sync_undo(self) -> None:
        enabled = self._undo is not None and self.tabs.currentIndex() == 0
        self._shortcut.setEnabled(enabled)
        self.undo.setVisible(enabled)

    def _switch(self, index: int) -> None:
        self._summary.setVisible(index == 1)
        self.view.setVisible(index == 0)
        self.hint.setVisible(index == 0)
        self._sync_undo()
        self.refresh()

    def refresh(self) -> None:
        project = self._document.project
        conditions = project.conditions
        condition_count = len(conditions)
        condition_label = "condition" if condition_count == 1 else "conditions"
        presentations = session_presentation_count(project)
        presentation_label = "presentation" if presentations == 1 else "presentations"
        before = sum(len(item.pre_task_bindings) for item in conditions)
        after = sum(len(item.post_task_bindings) for item in conditions)
        self.caption.setText(
            f"{condition_count} {condition_label} · {presentations} {presentation_label}"
            f"    Participant tasks: {before} before · {after} after"
        )
        if self.tabs.currentIndex():
            self.shuffle.hide()
            return
        self._update_icon()
        if self._dirty:
            self._publish(build_flow(self._document.project, preview_seed=self._seed))
        else:
            self.shuffle.setVisible(bool(self._flow and any(g.shuffled for g in self._flow.groups)))

    def _shuffle(self) -> None:
        if self._dirty or not self._flow:
            return
        for _ in range(8):
            self._seed += 1
            flow = build_flow(self._document.project, preview_seed=self._seed)
            if flow != self._flow:
                self._publish(flow, shuffle=True)
                return
        self.hint.setText("No different order found with the current constraints.")

    def _publish(self, flow: Flow, *, shuffle: bool = False) -> None:
        self._dirty = False
        self._flow = flow
        self.shuffle.setVisible(any(group.shuffled for group in flow.groups))

        self.hint.setText(
            "Hover over an arrow to add a screen. Right-click a screen for options."
            if any(row.can_add for group in flow.groups for row in group.rows) else
            "Select a screen to inspect its settings." if flow.groups else
            "Add a condition in Conditions to see its screens here."
        )
        self.view.canvas.present(flow, shuffle=shuffle)
        self._sync_undo()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "shuffle"):
            QTimer.singleShot(0, self, self._update_icon)

    def _update_icon(self) -> None:
        theme = resolve_studio_theme(self.window().palette())
        self.shuffle.setIcon(workspace_icon("shuffle", theme.text_secondary))

    def _request(self, target: Node, action: str, point: QPoint) -> None:
        if not self.isVisible() or self._dirty or self.tabs.currentIndex():
            return
        if not self._prepare() or self._dirty:
            return
        try:
            if action in {"before", "after"}:
                self._add(target, action, point)
            elif action == "menu" or len(target.pages) > 1:
                self._menu(target, point, action == "menu")
            else:
                self._open(target)
        except (DocumentError, ValueError) as error:
            QMessageBox.warning(self, "Review experiment", str(error))

    def _open(self, target: Node) -> None:
        if target.route in {"screen", "instructions"}:
            self._conditions.open_review_screen(
                target.condition_id, page=target.page, action=target.route,
            )
        elif target.route:
            self._navigate(target.route, target.condition_id)

    def _add(self, target: Node, side: str, point: QPoint) -> None:
        phase = TaskPhase.PRE_CONDITION if side == "before" else TaskPhase.POST_CONDITION
        menu = QMenu(self)
        menu.addSection(f"{side.title()} {target.label[:45]}")
        choices = {
            menu.addAction(title): key for title, key in (
                ("Instructions", "instruction"), ("Study words", "words"),
                ("Text answer", "text"), ("Yes / No", "yes_no"),
                ("Single choice", "single_choice"), ("Multiple choice", "choice"),
                ("Rating scale", "rating"), ("Break", "break"),
                ("Custom task…", "custom"), ("Activity library…", "library"),
            )
        }
        selected = menu.exec(point)
        menu.deleteLater()
        if selected in choices and not self._dirty:
            self._conditions.open_review_screen(
                target.condition_id, phase=phase, action=choices[selected],
            )

    def _menu(self, target: Node, point: QPoint, context: bool) -> None:
        menu = QMenu(self)
        pages = {
            menu.addAction(page.title[:70].replace("&", "&&")): page
            for page in target.pages
        } if len(target.pages) > 1 else {}
        edit = menu.addAction("Edit…") if not pages and target.route else None
        remove = removal_for(
            self._document.project, target.condition_id, target.page,
            instructions=target.route == "instructions",
        ) if context and target.route in {"instructions", "screen"} else None
        delete = None
        if remove:
            menu.addSeparator()
            delete = menu.addAction(remove.label)
        selected = menu.exec(point) if not menu.isEmpty() else None
        menu.deleteLater()
        if not selected or self._dirty:
            return
        if selected == edit:
            self._open(target)
        elif selected in pages:
            self._conditions.open_review_screen(target.condition_id, page=pages[selected])
        elif selected == delete and remove:
            if QMessageBox.question(
                self, remove.label, remove.confirmation,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            ) == QMessageBox.StandardButton.Yes:
                self._undo = remove.apply(self._document)
                self._sync_undo()

    def _restore(self) -> None:
        if not self._undo or not self._prepare():
            return
        try:
            self._undo.undo(self._document)
        except (DocumentError, ValueError) as error:
            QMessageBox.warning(self, "Undo removal", str(error))
        self.clear_undo()
