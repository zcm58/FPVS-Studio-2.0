"""Keep nested participant editors on one surface with independent drafts."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt
from PySide6.QtWidgets import QApplication, QDialog, QStackedLayout, QVBoxLayout, QWidget
from shiboken6 import isValid

from fpvs_studio.core.participant_design import ParticipantStyle


class WorkspaceDialog(QDialog):
    """Stand-alone from Setup, a page when launched from another workspace.

    The outer dialog owns native modality. A child still finishes through its
    ordinary accept/reject path, so no partially edited model leaves the page.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.layout_root: Path | None = None
        self.project_style: ParticipantStyle | None = None
        if isinstance(parent, WorkspaceDialog):
            self.layout_root = parent.layout_root
            self.project_style = parent.child_style
        if isinstance(parent, WorkspaceDialog) and parent.isVisible():
            # Reparenting a populated editor would repolish all of its controls.
            self.setParent(parent, Qt.WindowType.Widget)
            self.hide()

    @property
    def child_style(self) -> ParticipantStyle | None:
        return self.project_style

    def workspace_layout(self) -> QVBoxLayout:
        """Build the top-level editor directly in its own page."""
        pages = QStackedLayout(self)
        pages.setContentsMargins(0, 0, 0, 0)
        body = QWidget(self)
        body.setObjectName("workspace_body")
        pages.addWidget(body)
        return QVBoxLayout(body)

    def exec(self) -> int:
        screen = self.screen()
        if screen is not None:
            room = max(640, screen.availableGeometry().height() - 44)
            if self.minimumHeight() > room:
                self.setMinimumHeight(room)
            if self.height() > room:
                self.resize(self.width(), room)
        owner = self.parentWidget()
        if not isinstance(owner, WorkspaceDialog) or not owner.isVisible():
            return super().exec()
        previous_focus = QApplication.focusWidget()
        pages = owner.layout()
        if not isinstance(pages, QStackedLayout):
            raise RuntimeError("The workspace must have a page before opening an editor.")
        previous = pages.currentWidget()
        assert previous is not None
        host = owner.window()
        title = host.windowTitle()
        self.setModal(False)
        if self.isWindow():
            self.setParent(owner, Qt.WindowType.Widget)
        pages.addWidget(self)
        pages.setCurrentWidget(self)
        host.setWindowTitle(self.windowTitle())
        loop = QEventLoop()
        self.finished.connect(loop.quit)
        self.destroyed.connect(loop.quit)
        host.installEventFilter(self)
        try:
            self.show()
            self.focusNextChild()
            if self.isVisible():
                loop.exec()
            return self.result() if isValid(self) else int(QDialog.DialogCode.Rejected)
        finally:
            if isValid(self):
                self.finished.disconnect(loop.quit)
                self.destroyed.disconnect(loop.quit)
                host.removeEventFilter(self)
                pages.removeWidget(self)
                self.hide()
            if isValid(pages) and isValid(previous):
                pages.setCurrentWidget(previous)
                host.setWindowTitle(title)
            if (previous_focus is not None and isValid(previous_focus)
                    and previous_focus.isVisible()):
                previous_focus.setFocus(Qt.FocusReason.OtherFocusReason)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        # Closing the outer window while editing backs out of the active draft.
        if (event.type() == QEvent.Type.Close and watched is self.window()
                and not self.isWindow() and self.isVisible()):
            event.ignore()
            self.reject()
            return True
        return super().eventFilter(watched, event)
