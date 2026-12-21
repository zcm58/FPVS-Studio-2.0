"""Stage practice settings without changing the experiment fixation task."""

from PySide6.QtCore import QSignalBlocker, Qt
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
from fpvs_studio.gui.components import (
    apply_dialog_theme,
    mark_error_text,
    mark_primary_action,
    mark_text_role,
)
from fpvs_studio.gui.design_system import set_truncated_label_text
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.fixation_settings_page import (
    _BASE_COLOR_OPTIONS,
    _TARGET_COLOR_OPTIONS,
    FixationCrossPreview,
    _populate_color_combo,
    fixation_name,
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
        root.setSpacing(10)
        self.instructions = QPlainTextEdit(draft.instructions, self)
        self.instructions.setObjectName("tutorial_introduction")
        self.instructions.setPlaceholderText("Leave blank for the standard introduction.")
        self.instructions.setAccessibleName("Tutorial introduction")
        self.instructions.setMaximumHeight(100)
        intro = QHBoxLayout()
        title = QLabel("Tutorial introduction", self)
        title.setBuddy(self.instructions)
        mark_text_role(title, "sectionTitle")
        intro.addWidget(title)
        key = QLabel(self)
        key.setTextFormat(Qt.TextFormat.PlainText)
        prompt = f"Followed by the {fixation.response_key.title()} key prompt"
        set_truncated_label_text(key, prompt, max_length=38)
        key.setAccessibleName(prompt)
        mark_text_role(key, "supporting")
        intro.addWidget(key)
        intro.addStretch()
        self.count = QLabel(self)
        mark_text_role(self.count, "supporting")
        intro.addWidget(self.count)
        root.addLayout(intro)
        root.addWidget(self.instructions)
        self.rounds = QSpinBox(self)
        self.rounds.setRange(1, 10)
        self.rounds.setValue(draft.rounds)
        self.rounds.setAccessibleName("Practice rounds")
        self.repeat = QCheckBox("Allow R to repeat practice", self)
        self.repeat.setChecked(draft.allow_repeat)
        practice = QHBoxLayout()
        rounds = QLabel("Practice rounds", self)
        mark_text_role(rounds, "body")
        rounds.setBuddy(self.rounds)
        practice.addWidget(rounds)
        practice.addWidget(self.rounds)
        hits = QLabel("3 correct per round" if fixation.peripheral else "3 hits per round", self)
        mark_text_role(hits, "supporting")
        practice.addWidget(hits)
        practice.addStretch()
        practice.addWidget(self.repeat)
        root.addLayout(practice)
        self.practice_images = QCheckBox("Use condition images during practice", self)
        self.practice_images.setObjectName("tutorial_use_condition_images")
        self.practice_images.setChecked(draft.use_condition_images)
        self.practice_images.setToolTip(
            "Shows the starting condition’s base and oddball images before the experiment. "
            "Available for standard FPVS image conditions."
        )
        root.addWidget(self.practice_images)
        cross = QHBoxLayout()
        heading = QLabel(fixation_name(fixation), self)
        mark_text_role(heading, "sectionTitle")
        cross.addWidget(heading)
        cross.addStretch()
        self.inherit = QCheckBox("Use experiment settings", self)
        self.inherit.setChecked(draft.cross is None or fixation.peripheral is not None)
        self.inherit.setVisible(fixation.peripheral is None)
        cross.addWidget(self.inherit)
        root.addLayout(cross)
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
        for caption, control in (
            ("Default color", self.base), ("Change color", self.target),
            ("Cross size", self.size_px), ("Line width", self.width_px),
        ):
            label = QLabel(caption, self.fields)
            mark_text_role(label, "body")
            label.setBuddy(control)
            form.addRow(label, control)
        row = QHBoxLayout()
        self.fields.setVisible(fixation.peripheral is None)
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
        apply = self.buttons.button(QDialogButtonBox.StandardButton.Apply)
        mark_primary_action(apply)
        apply.clicked.connect(self._apply)
        root.addWidget(self.buttons)
        self.instructions.textChanged.connect(self._count_text)
        self._count_text()
        self._custom_size = self.size_px.value(), self.width_px.value()
        self.inherit.toggled.connect(self._switch_cross)
        self._switch_cross(self.inherit.isChecked())
        apply_dialog_theme(self)

    def _count_text(self) -> None:
        length = len(self.instructions.toPlainText().strip())
        self.count.setText(f"{length} / 600")
        self.count.setAccessibleName(f"{length} of 600 characters")
        if length > 600:
            self.error.setText("Shorten the introduction to 600 characters or fewer.")
            self.error.show()
        else:
            self.error.hide()

    def _switch_cross(self, inherit: bool) -> None:
        """Display the effective values and retain the practice draft across toggles."""
        fixation = self.document.project.settings.fixation_task
        if inherit:
            self._custom_size = self.size_px.value(), self.width_px.value()
            size, width = fixation.cross_size_px, fixation.line_width_px
            base, target = _color_text(fixation.base_color), _color_text(fixation.target_color)
        else:
            size, width = self._custom_size
            base, target = self.colors[self.base], self.colors[self.target]
        with QSignalBlocker(self.size_px), QSignalBlocker(self.width_px):
            for spin, value in ((self.size_px, size), (self.width_px, width)):
                spin.setMaximum(max(spin.maximum(), value))
                spin.setValue(value)
        _select_color_combo_value(self.base, base)
        _select_color_combo_value(self.target, target)
        self.fields.setEnabled(not inherit)
        self._preview()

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
        self.preview.set_preview_settings(
            peripheral=settings.fixation_task.peripheral,
            background_color=_color_text(settings.display.background_color),
            base_color=self.base.currentData(), target_color=self.target.currentData(),
            cross_size_px=self.size_px.value(), line_width_px=self.width_px.value(),
        )
        if len(self.instructions.toPlainText().strip()) <= 600:
            self.error.hide()

    def _apply(self) -> None:
        try:
            text = self.instructions.toPlainText().strip()
            if len(text) > 600:
                self._count_text()
                self.instructions.setFocus()
                return
            fixation = self.document.project.settings.fixation_task
            cross = fixation.tutorial.cross if fixation.peripheral and fixation.tutorial else None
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
                use_condition_images=self.practice_images.isChecked(),
            )
            self.document.update_fixation_settings(
                tutorial=None if draft == TutorialSettings() else draft,
            )
        except (ValueError, RuntimeError) as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.accept()
