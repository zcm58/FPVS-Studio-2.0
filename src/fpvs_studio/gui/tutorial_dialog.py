"""Stage practice settings without changing the experiment fixation task."""

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.models import TutorialCross, TutorialSettings
from fpvs_studio.gui.components import apply_dialog_theme, mark_error_text
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.fixation_settings_page import (
    _BASE_COLOR_OPTIONS,
    _TARGET_COLOR_OPTIONS,
    FixationCrossPreview,
    _populate_color_combo,
)
from fpvs_studio.gui.window_helpers import _color_text, _select_color_combo_value


class TutorialDialog(QDialog):
    def __init__(self, document: ProjectDocument, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit participant tutorial")
        self.setMinimumSize(600, 480)
        self.resize(680, 520)
        self.document = document
        fixation = document.project.settings.fixation_task
        draft = fixation.tutorial or TutorialSettings()
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        self.instructions = QPlainTextEdit(draft.instructions, self)
        self.instructions.setPlaceholderText("Leave blank for the standard introduction.")
        self.instructions.setAccessibleName("Tutorial introduction")
        self.instructions.setMaximumHeight(100)
        root.addWidget(QLabel(f"Introduction before the {fixation.response_key.title()} "
                              "response instructions", self))
        root.addWidget(self.instructions)
        self.rounds = QSpinBox(self)
        self.rounds.setRange(1, 10)
        self.rounds.setValue(draft.rounds)
        self.rounds.setAccessibleName("Practice rounds")
        self.repeat = QCheckBox("Allow R to repeat after practice", self)
        self.repeat.setChecked(draft.allow_repeat)
        practice = QHBoxLayout()
        practice.addWidget(QLabel("Rounds of 3 hits", self))
        practice.addWidget(self.rounds)
        practice.addStretch()
        practice.addWidget(self.repeat)
        root.addLayout(practice)
        self.inherit = QCheckBox("Use the experiment fixation cross", self)
        self.inherit.setChecked(draft.cross is None)
        root.addWidget(self.inherit)
        self.fields = QWidget(self)
        form = QFormLayout(self.fields)
        form.setContentsMargins(0, 0, 0, 0)
        self.base, self.target = QComboBox(self), QComboBox(self)
        _populate_color_combo(self.base, _BASE_COLOR_OPTIONS)
        _populate_color_combo(self.target, _TARGET_COLOR_OPTIONS)
        self.size_px, self.width_px = QSpinBox(self), QSpinBox(self)
        for spin, value in (
            (self.size_px, draft.cross.cross_size_px if draft.cross else fixation.cross_size_px),
            (self.width_px, draft.cross.line_width_px if draft.cross else fixation.line_width_px),
        ):
            spin.setRange(1, max(1000, value))
            spin.setSuffix(" px")
            spin.setValue(value)
            spin.valueChanged.connect(self._preview)
        self.colors = {
            self.base: draft.cross.default_color if draft.cross
            else _color_text(fixation.base_color),
            self.target: draft.cross.target_color if draft.cross
            else _color_text(fixation.target_color),
        }
        for combo, color in self.colors.items():
            _select_color_combo_value(combo, color)
            combo.activated.connect(self._change_color)
        form.addRow("Default color", self.base)
        form.addRow("Change color", self.target)
        form.addRow("Cross size", self.size_px)
        form.addRow("Line width", self.width_px)
        row = QHBoxLayout()
        row.addWidget(self.fields, 1)
        self.preview = FixationCrossPreview(self)
        row.addWidget(self.preview, 1)
        root.addLayout(row, 1)
        self.error = QLabel(self)
        self.error.setWordWrap(True)
        mark_error_text(self.error)
        self.error.hide()
        root.addWidget(self.error)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel, self,
        )
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self._apply)
        root.addWidget(self.buttons)
        self.inherit.toggled.connect(self._preview)
        self._preview()
        apply_dialog_theme(self)

    def _change_color(self) -> None:
        combo = self.sender()
        if not isinstance(combo, QComboBox):
            return
        value = combo.currentData()
        if value is None:
            previous = self.colors[combo]
            _select_color_combo_value(combo, previous)
            color = QColorDialog.getColor(
                QColor(previous), self, "Tutorial color",
                QColorDialog.ColorDialogOption.DontUseNativeDialog,
            )
            if not color.isValid():
                return
            value = color.name().upper()
            _select_color_combo_value(combo, value)
        self.colors[combo] = str(value)
        self._preview()

    def _preview(self) -> None:
        settings = self.document.project.settings
        fixation = settings.fixation_task
        inherit = self.inherit.isChecked()
        self.fields.setEnabled(not inherit)
        self.preview.set_preview_settings(
            background_color=_color_text(settings.display.background_color),
            base_color=_color_text(fixation.base_color) if inherit else self.colors[self.base],
            target_color=(_color_text(fixation.target_color) if inherit
                          else self.colors[self.target]),
            cross_size_px=fixation.cross_size_px if inherit else self.size_px.value(),
            line_width_px=fixation.line_width_px if inherit else self.width_px.value(),
        )

    def _apply(self) -> None:
        try:
            text = self.instructions.toPlainText().strip()
            if len(text) > 600:
                raise ValueError("Shorten the introduction to 600 characters or fewer.")
            cross = None
            if not self.inherit.isChecked():
                if QColor(self.colors[self.base]) == QColor(self.colors[self.target]):
                    raise ValueError("Choose two different tutorial colors.")
                cross = TutorialCross(
                    default_color=self.colors[self.base], target_color=self.colors[self.target],
                    cross_size_px=self.size_px.value(), line_width_px=self.width_px.value(),
                )
            draft = TutorialSettings(
                instructions=text, rounds=self.rounds.value(),
                allow_repeat=self.repeat.isChecked(), cross=cross,
            )
            self.document.update_fixation_settings(
                tutorial=None if draft == TutorialSettings() else draft,
            )
        except (ValueError, RuntimeError) as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.accept()
