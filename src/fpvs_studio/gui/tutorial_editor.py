"""Embedded editor for the practice shown before the experiment."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.models import TutorialCross, TutorialSettings
from fpvs_studio.gui.components import (
    PAGE_SECTION_GAP,
    SectionCard,
    configure_setup_form,
    mark_compact_action,
    mark_error_text,
    mark_primary_action,
    mark_secondary_action,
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

_INTRODUCTION_LIMIT = 600


class TutorialEditor(QWidget):
    """Stage practice settings independently of the experiment fixation task."""

    draft_changed = Signal()

    def __init__(self, document: ProjectDocument, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("tutorial_editor")
        self._document = document
        self._loading = False
        self._invalid_control: QWidget | None = None
        self._baseline: tuple[object, ...] = ()
        self._saved: TutorialSettings | None = None
        self._custom_size = (0, 0)
        self._custom_colors: dict[QComboBox, str] = {}

        introduction = SectionCard(title="Tutorial introduction", parent=self)
        self.instructions = QPlainTextEdit(introduction)
        self.instructions.setObjectName("tutorial_introduction")
        self.instructions.setPlaceholderText("Leave blank for the standard introduction.")
        self.instructions.setAccessibleName("Tutorial introduction")
        self.instructions.setTabChangesFocus(True)
        self.instructions.setFixedHeight(122)
        introduction.title_label.setBuddy(self.instructions)
        introduction.body_layout.addWidget(self.instructions)

        self.prompt = QLabel(introduction)
        self.prompt.setTextFormat(Qt.TextFormat.PlainText)
        self.prompt.setMinimumWidth(0)
        self.prompt.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        mark_text_role(self.prompt, "supporting")
        self.count = QLabel(introduction)
        mark_text_role(self.count, "supporting")
        introduction_details = QHBoxLayout()
        introduction_details.setSpacing(8)
        introduction_details.addWidget(self.prompt, 1)
        introduction_details.addWidget(self.count)
        introduction.body_layout.addLayout(introduction_details)
        self.introduction_error = QLabel(introduction)
        self.introduction_error.setWordWrap(True)
        mark_error_text(self.introduction_error)
        self.introduction_error.hide()
        introduction.body_layout.addWidget(self.introduction_error)

        practice = SectionCard(title="Practice", parent=self)
        self.rounds = QSpinBox(practice)
        self.rounds.setRange(1, 10)
        self.rounds.setMaximumWidth(88)
        self.rounds.setAccessibleName("Practice rounds")
        rounds = QLabel("Rounds", practice)
        rounds.setBuddy(self.rounds)
        self.hits = QLabel(practice)
        mark_text_role(self.hits, "supporting")
        rounds_row = QHBoxLayout()
        rounds_row.addWidget(rounds)
        rounds_row.addWidget(self.rounds)
        rounds_row.addWidget(self.hits)
        rounds_row.addStretch(1)
        practice.body_layout.addLayout(rounds_row)
        self.practice_images = QCheckBox("Use condition images during practice", practice)
        self.practice_images.setObjectName("tutorial_use_condition_images")
        self.practice_images.setToolTip(
            "Shows the starting condition’s base and oddball images before the experiment. "
            "Available for standard FPVS image conditions."
        )
        self.repeat = QCheckBox("Allow R to repeat practice", practice)
        practice.body_layout.addWidget(self.practice_images)
        practice.body_layout.addWidget(self.repeat)

        self.appearance = SectionCard(title="Fixation cross", parent=self)
        self.inherit = QCheckBox("Use experiment settings", self.appearance)
        self.appearance.body_layout.addWidget(self.inherit)
        self.fields = QWidget(self.appearance)
        form = QFormLayout(self.fields)
        form.setContentsMargins(0, 0, 0, 0)
        self.base, self.target = QComboBox(self.fields), QComboBox(self.fields)
        _populate_color_combo(self.base, _BASE_COLOR_OPTIONS)
        _populate_color_combo(self.target, _TARGET_COLOR_OPTIONS)
        self.size_px, self.width_px = QSpinBox(self.fields), QSpinBox(self.fields)
        for spin in (self.size_px, self.width_px):
            spin.setRange(1, 1000)
            spin.setSuffix(" px")
            spin.valueChanged.connect(self._cross_size_changed)
        for caption, control in (
            ("Default color", self.base), ("Change color", self.target),
            ("Cross size", self.size_px), ("Line width", self.width_px),
        ):
            form.addRow(caption, control)
        configure_setup_form(form)
        self.base.activated.connect(self._change_color)
        self.target.activated.connect(self._change_color)
        self.appearance.body_layout.addWidget(self.fields)
        self.preview = FixationCrossPreview(self.appearance)
        self.preview.setMaximumHeight(180)
        self.appearance.body_layout.addWidget(self.preview)

        authoring = QVBoxLayout()
        authoring.setSpacing(PAGE_SECTION_GAP)
        authoring.addWidget(introduction)
        authoring.addWidget(practice)
        authoring.addStretch(1)
        columns = QHBoxLayout()
        columns.setSpacing(PAGE_SECTION_GAP)
        columns.addLayout(authoring, 1)
        columns.addWidget(self.appearance, 1, Qt.AlignmentFlag.AlignTop)

        self.error = QLabel(self)
        self.error.setWordWrap(True)
        mark_error_text(self.error)
        self.error.hide()
        self.discard_button = QPushButton("Discard", self)
        self.discard_button.clicked.connect(self.discard_pending_edits)
        mark_secondary_action(self.discard_button)
        mark_compact_action(self.discard_button)
        self.apply_button = QPushButton("Apply tutorial", self)
        self.apply_button.clicked.connect(self.apply_pending_edits)
        mark_primary_action(self.apply_button)
        mark_compact_action(self.apply_button)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(self.discard_button)
        actions.addWidget(self.apply_button)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(PAGE_SECTION_GAP)
        root.addLayout(columns)
        root.addWidget(self.error)
        root.addLayout(actions)

        self.instructions.textChanged.connect(self._fields_changed)
        self.rounds.valueChanged.connect(self._fields_changed)
        self.practice_images.toggled.connect(self._fields_changed)
        self.repeat.toggled.connect(self._fields_changed)
        self.inherit.toggled.connect(self._inheritance_changed)
        self._load()

    def _values(self) -> tuple[object, ...]:
        cross = None
        if not self.inherit.isChecked():
            cross = (self._custom_colors[self.base], self._custom_colors[self.target],
                     *self._custom_size)
        return (
            self.instructions.toPlainText().strip(), self.rounds.value(),
            self.repeat.isChecked(), self.practice_images.isChecked(), cross,
        )

    def has_pending_edits(self) -> bool:
        return self._values() != self._baseline

    def _load(self) -> None:
        fixation = self._document.project.settings.fixation_task
        self._saved = fixation.tutorial
        draft = self._saved or TutorialSettings()
        cross = draft.cross
        self._loading = True
        self.instructions.setPlainText(draft.instructions)
        self.rounds.setValue(draft.rounds)
        self.repeat.setChecked(draft.allow_repeat)
        self.practice_images.setChecked(draft.use_condition_images)
        self._custom_size = (
            (cross.cross_size_px, cross.line_width_px) if cross is not None
            else (fixation.cross_size_px, fixation.line_width_px)
        )
        self._custom_colors = {
            self.base: cross.default_color if cross is not None
            else _color_text(fixation.base_color),
            self.target: (
                cross.target_color if cross is not None else _color_text(fixation.target_color)
            ),
        }
        self.inherit.setChecked(cross is None)
        self._load_cross_display()
        self._baseline = self._values()
        self._loading = False
        self._update_draft_message()

    def refresh(self) -> None:
        fixation = self._document.project.settings.fixation_task
        if fixation.tutorial != self._saved and not self.has_pending_edits():
            self._load()
        else:
            self._load_cross_display()

    def _load_cross_display(self) -> None:
        fixation = self._document.project.settings.fixation_task
        self.appearance.title_label.setText(fixation_name(fixation))
        self.hits.setText("3 correct per round" if fixation.peripheral else "3 hits per round")
        prompt = f"Followed by the {fixation.response_key.title()} key prompt"
        set_truncated_label_text(self.prompt, prompt, max_length=44)
        self.prompt.setAccessibleName(prompt)
        self.inherit.setVisible(fixation.peripheral is None)
        inherit = self.inherit.isChecked() or fixation.peripheral is not None
        self.fields.setVisible(not inherit)
        self.fields.setEnabled(not inherit)
        size, width = ((fixation.cross_size_px, fixation.line_width_px) if inherit
                       else self._custom_size)
        base = _color_text(fixation.base_color) if inherit else self._custom_colors[self.base]
        target = _color_text(fixation.target_color) if inherit else self._custom_colors[self.target]
        with QSignalBlocker(self.size_px), QSignalBlocker(self.width_px):
            for spin, value in ((self.size_px, size), (self.width_px, width)):
                spin.setMaximum(max(spin.maximum(), value))
                spin.setValue(value)
        _select_color_combo_value(self.base, base)
        _select_color_combo_value(self.target, target)
        self._refresh_preview()

    def _inheritance_changed(self, _inherit: bool) -> None:
        if not self._loading:
            self._load_cross_display()
            self._fields_changed()

    def _cross_size_changed(self, _value: int) -> None:
        if not self._loading:
            self._custom_size = self.size_px.value(), self.width_px.value()
            self._refresh_preview()
            self._fields_changed()

    def _change_color(self, _index: int) -> None:
        combo = self.sender()
        if not isinstance(combo, QComboBox):
            return
        value = combo.currentData()
        if value is None:
            previous = self._custom_colors[combo]
            _select_color_combo_value(combo, previous)
            color = QColorDialog.getColor(
                QColor(previous), self, "Tutorial color",
                QColorDialog.ColorDialogOption.DontUseNativeDialog,
            )
            if not color.isValid():
                return
            value = color.name().upper()
            _select_color_combo_value(combo, value)
        self._custom_colors[combo] = str(value)
        self._refresh_preview()
        self._fields_changed()

    def _refresh_preview(self) -> None:
        settings = self._document.project.settings
        self.preview.set_preview_settings(
            peripheral=settings.fixation_task.peripheral,
            background_color=_color_text(settings.display.background_color),
            base_color=self.base.currentData(), target_color=self.target.currentData(),
            cross_size_px=self.size_px.value(), line_width_px=self.width_px.value(),
        )

    def _update_draft_message(self) -> None:
        length = len(self.instructions.toPlainText().strip())
        self.count.setText(f"{length} / {_INTRODUCTION_LIMIT}")
        self.count.setAccessibleName(f"{length} of {_INTRODUCTION_LIMIT} characters")
        self._invalid_control = self.instructions if length > _INTRODUCTION_LIMIT else None
        introduction_error = (
            f"Shorten the introduction to {_INTRODUCTION_LIMIT} characters or fewer."
            if self._invalid_control is not None else ""
        )
        self.introduction_error.setText(introduction_error)
        self.introduction_error.setVisible(bool(introduction_error))
        self.instructions.setAccessibleDescription(introduction_error)
        self.error.hide()
        pending = self.has_pending_edits()
        self.apply_button.setEnabled(pending)
        self.discard_button.setEnabled(pending)

    def _fields_changed(self) -> None:
        if not self._loading:
            self._update_draft_message()
            self.draft_changed.emit()

    def discard_pending_edits(self) -> None:
        self._load()
        self.draft_changed.emit()

    def focus_error(self) -> None:
        if self._invalid_control is not None:
            self._invalid_control.setFocus()

    def apply_pending_edits(self) -> bool:
        if not self.has_pending_edits():
            return True
        self._update_draft_message()
        if self._invalid_control is not None:
            self.focus_error()
            return False
        try:
            fixation = self._document.project.settings.fixation_task
            cross = fixation.tutorial.cross if fixation.peripheral and fixation.tutorial else None
            if fixation.peripheral is None and not self.inherit.isChecked():
                base, target = self._custom_colors[self.base], self._custom_colors[self.target]
                if QColor(base) == QColor(target):
                    self._invalid_control = self.target
                    raise ValueError("Choose two different tutorial colors.")
                cross = TutorialCross(
                    default_color=base, target_color=target,
                    cross_size_px=self._custom_size[0], line_width_px=self._custom_size[1],
                )
            draft = TutorialSettings(
                instructions=self.instructions.toPlainText().strip(), rounds=self.rounds.value(),
                allow_repeat=self.repeat.isChecked(), cross=cross,
                use_condition_images=self.practice_images.isChecked(),
            )
            self._document.update_fixation_settings(
                tutorial=None if draft == TutorialSettings() else draft,
            )
        except (ValueError, RuntimeError) as exc:
            self.error.setText(str(exc))
            self.error.show()
            self.focus_error()
            return False
        self._load()
        self.draft_changed.emit()
        return True
