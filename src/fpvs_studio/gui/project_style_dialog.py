"""Edit participant defaults on the enclosing workspace's project draft."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.participant_design import ParticipantStyle
from fpvs_studio.core.participant_screen import Style
from fpvs_studio.gui.components import (
    ColorPickerButton,
    apply_designer_theme,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.condition_task_drafts import TaskQuestionDraft, TaskStepDraft
from fpvs_studio.gui.designer_board import DesignerBoard
from fpvs_studio.gui.designer_inspector import add_participant_fonts
from fpvs_studio.gui.designer_layout import default_design, layout


class ProjectStyleDialog(QDialog):
    """The sample is synthetic. Changing a default never edits a question."""

    def __init__(self, defaults: ParticipantStyle | None, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("participant_project_style")
        self.setWindowTitle("Project style")
        self.setMinimumSize(800, 430)
        self.resize(940, 492)
        self.value = defaults
        self._step = TaskStepDraft(
            "example", kind="questionnaire", title="", submit_label="Continue",
            questions=[TaskQuestionDraft(
                "rating", kind="rating", prompt="How confident are you?",
                minimum_label="Unsure", maximum_label="Certain",
            )],
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 18)
        outer.setSpacing(12)
        title = QLabel("Project style")
        mark_text_role(title, "dialogTitle")
        outer.addWidget(title)
        note = QLabel(
            "Applies across conditions. Masking backgrounds and page overrides take priority."
        )
        note.setWordWrap(True)
        mark_text_role(note, "supporting")
        outer.addWidget(note)
        center = QHBoxLayout()
        center.setSpacing(22)
        controls = QWidget()
        controls.setFixedWidth(282)
        form = QFormLayout(controls)
        form.setContentsMargins(0, 4, 0, 0)
        form.setVerticalSpacing(12)
        self.family = QComboBox()
        self.family.setAccessibleName("Participant font")
        self.family.addItem("Task font", None)
        add_participant_fonts(self.family)
        self.family.setMinimumContentsLength(12)
        self.family.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        form.addRow("&Font", self.family)
        self.background = ColorPickerButton("#122333", title="Page background")
        self.accent = ColorPickerButton("#80e1c6", title="Selection and submit color")
        form.addRow("&Background", self.background)
        form.addRow("&Accent", self.accent)
        self.radius = QSpinBox()
        self.radius.setRange(-1, 8192)
        self.radius.setSpecialValueText("By role")
        self.radius.setSuffix(" px")
        form.addRow("&Corners", self.radius)
        center.addWidget(controls)
        self.board = DesignerBoard(self)
        self.board.canvas.hide()
        center.addWidget(self.board, 1)
        outer.addLayout(center, 1)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        outer.addWidget(self.message)
        bottom = QHBoxLayout()
        self.reset = QPushButton("Reset defaults")
        self.reset.clicked.connect(lambda: self._load(None))
        bottom.addWidget(self.reset)
        bottom.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.apply = QPushButton("Apply to project")
        self.apply.clicked.connect(self.accept)
        for button in (self.reset, cancel, self.apply):
            button.setAutoDefault(False)
            (mark_primary_action if button is self.apply else mark_secondary_action)(button)
        bottom.addWidget(cancel)
        bottom.addWidget(self.apply)
        outer.addLayout(bottom)
        self.family.currentIndexChanged.connect(self._update)
        self.radius.valueChanged.connect(self._update)
        self.background.color_changed.connect(self._update)
        self.accent.color_changed.connect(self._update)
        apply_designer_theme(self)
        self._load(defaults)

    def _load(self, defaults: ParticipantStyle | None) -> None:
        self._loading = True
        self._source = defaults or ParticipantStyle()
        style = self._source.style
        family = style.family
        if family and self.family.findData(family) < 0:
            self.family.addItem(f"{family} (missing)", family)
        self.family.setCurrentIndex(max(0, self.family.findData(family)))
        self.radius.setValue(style.radius if style.radius is not None else -1)
        self.background.set_color(self._source.background or "#122333")
        self.accent.set_color(style.accent or "#80e1c6")
        self._loading = False
        self._update()

    def _update(self) -> None:
        if self._loading:
            return
        base = self._source
        background: str | None = self.background.color_hex()
        accent = self.accent.color_hex()
        radius = self.radius.value()
        style = base.style.model_copy(update={
            "family": self.family.currentData(),
            "accent": base.style.accent if accent == (base.style.accent or "#80e1c6").upper()
            else accent,
            "radius": radius if radius >= 0 else None,
        })
        if background == (base.background or "#122333").upper():
            background = base.background
        self.value = ParticipantStyle(background=background, style=style) if (
            background or style != Style()
        ) else None
        design = default_design(self._step, defaults=self.value)
        self.family.setToolTip(self.family.currentText())
        try:
            self.board.show_page(design, layout(self._step, "rating", design), None)
        except (ValueError, RuntimeError) as error:
            self.message.setText(str(error))
            self.message.show()
            self.board.hide()
            self.apply.setEnabled(False)
        else:
            self.message.hide()
            self.board.show()
            self.apply.setEnabled(True)
