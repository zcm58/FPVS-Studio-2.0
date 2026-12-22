"""Project identity and internal notes for Setup."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSignalBlocker, QSize, Qt
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.experiment_categories import experiment_category_label
from fpvs_studio.gui.components import (
    PathValueLabel,
    configure_setup_form,
    mark_error_text,
)
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.window_helpers import (
    DebouncedTextCommitter,
    LeftToRightPlainTextEdit,
    _show_error_dialog,
    _sync_text_editor_contents,
)


class _ProjectFolderValueLabel(PathValueLabel):
    """Fit the folder path to its card while retaining the complete value."""

    def __init__(self, parent: QWidget) -> None:
        self._full_path = ""
        super().__init__(parent)
        self.setIndent(0)

    def set_full_path(self, path: str) -> None:
        self._full_path = path
        self.setToolTip(path)
        self.setAccessibleDescription(path)
        self._fit_path()

    def _fit_path(self) -> None:
        if self._full_path:
            available_width = max(0, self.contentsRect().width() - 2 * self.margin())
            self.setText(self.fontMetrics().elidedText(
                self._full_path, Qt.TextElideMode.ElideMiddle, available_width,
            ))

    def sizeHint(self) -> QSize:  # noqa: N802
        hint = super().sizeHint()
        hint.setWidth(0)
        return hint

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        hint = super().minimumSizeHint()
        hint.setWidth(0)
        return hint

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() in (
            QEvent.Type.Resize, QEvent.Type.FontChange,
            QEvent.Type.StyleChange, QEvent.Type.ContentsRectChange,
        ):
            self._fit_path()
        return handled


class ProjectOverviewEditor(QWidget):
    """Edit the project name and internal description."""

    def __init__(
        self,
        document: ProjectDocument,
        *,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._document = document

        self.project_name_edit = QLineEdit(self)
        self.project_name_edit.setObjectName("project_name_edit")
        self.project_name_edit.editingFinished.connect(self._apply_project_name)
        self.project_name_edit.textChanged.connect(self._clear_name_error_when_filled)
        self.project_name_error = QLabel("Enter a project name.", self)
        self.project_name_error.setObjectName("project_name_error")
        mark_error_text(self.project_name_error)
        self.project_name_error.hide()
        self.experiment_category_value = QLabel(self)
        self.experiment_category_value.setObjectName("project_experiment_category")
        self.experiment_category_value.setToolTip(
            "The category is fixed. To change it, create a new experiment."
        )

        self.project_description_edit = LeftToRightPlainTextEdit(self)
        self.project_description_edit.setObjectName("project_description_edit")
        self.project_description_edit.setPlaceholderText(
            "Enter a brief description of your project here for internal use."
        )
        self.project_description_edit.setTabChangesFocus(True)
        self.project_description_edit.setFixedHeight(104)
        self.project_description_edit.setMaximumBlockCount(20)
        self._description_committer = DebouncedTextCommitter(
            self.project_description_edit,
            self._apply_project_description,
        )
        self.project_description_edit.textChanged.connect(self._description_committer.schedule)

        self.project_root_value = _ProjectFolderValueLabel(self)
        self.project_root_value.setObjectName("project_root_value")
        self.project_root_value.setWordWrap(False)
        self.project_root_value.setFixedHeight(32)
        self.project_root_value.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        self.project_workspace = QWidget(self)
        self.project_workspace.setObjectName("project_details_workspace")
        self.project_workspace.setMaximumWidth(640)
        column = QVBoxLayout(self.project_workspace)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(20)

        fields = QFormLayout()
        fields.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        fields.addRow("Project name", self.project_name_edit)
        fields.addRow(self.project_name_error)
        fields.addRow("Internal description (optional)", self.project_description_edit)
        configure_setup_form(fields, stacked=True)
        column.addLayout(fields)

        details = QFormLayout()
        details.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        details.addRow("Experiment category", self.experiment_category_value)
        details.addRow("Project folder", self.project_root_value)
        configure_setup_form(details, stacked=True)
        column.addLayout(details)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.project_workspace, 1, Qt.AlignmentFlag.AlignTop)
        layout.addStretch()
        QWidget.setTabOrder(self.project_name_edit, self.project_description_edit)

        self._document.project_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        project = self._document.project
        self.experiment_category_value.setText(
            experiment_category_label(project.experiment_category)
        )
        if not self.project_name_edit.isModified():
            with QSignalBlocker(self.project_name_edit):
                self.project_name_edit.setText(project.meta.name)
            self._clear_name_error_when_filled(project.meta.name)
        if not self._description_committer.pending:
            _sync_text_editor_contents(self.project_description_edit, project.meta.description)
        self.project_root_value.set_full_path(str(self._document.project_root))

    def validate_name(self) -> bool:
        if self.project_name_edit.text().strip():
            return True
        self.project_name_error.show()
        self.project_name_edit.setAccessibleDescription(self.project_name_error.text())
        self.project_name_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        return False

    def _clear_name_error_when_filled(self, text: str) -> None:
        if text.strip() and not self.project_name_error.isHidden():
            self.project_name_error.hide()
            self.project_name_edit.setAccessibleDescription("")

    def flush_pending_edits(self) -> None:
        self._description_committer.flush()

    def has_pending_edits(self) -> bool:
        return (
            self._description_committer.pending
            or self.project_name_edit.text() != self._document.project.meta.name
        )

    def _apply_project_name(self) -> None:
        if not self.project_name_edit.text().strip():
            return
        if self.project_name_edit.text() == self._document.project.meta.name:
            self.project_name_edit.setModified(False)
            return
        try:
            self._document.update_project_name(self.project_name_edit.text())
            self.project_name_edit.setModified(False)
        except Exception as error:  # pragma: no cover - exercised via GUI tests
            _show_error_dialog(self, "Project Name Error", error)
            self.project_name_edit.setModified(False)
            self.refresh()

    def _apply_project_description(self) -> None:
        description = self.project_description_edit.toPlainText()
        if description == self._document.project.meta.description:
            return
        try:
            self._document.update_project_description(description)
        except Exception as error:  # pragma: no cover - exercised via GUI tests
            _show_error_dialog(self, "Project Description Error", error)
            self.refresh()
