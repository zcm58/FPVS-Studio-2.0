"""Edit one image condition using a static spatial contrast preview."""

from __future__ import annotations

from math import exp
from pathlib import Path
from typing import Literal

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.enums import DutyCycleMode, StimulusModality
from fpvs_studio.core.image_layout import aperture_grid_issue
from fpvs_studio.core.models import (
    Condition,
    ConditionPresentationSettings,
    GaussianAperture,
    ImageAperture,
    SoftEdgeAperture,
)
from fpvs_studio.core.presentation import resolve_role_presentation
from fpvs_studio.gui.components import (
    apply_dialog_theme,
    mark_primary_action,
    mark_secondary_action,
)
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.gaussian_background_dialog import background_name
from fpvs_studio.gui.presentation_settings_dialog import (
    _PresentationPreview,
    _preview_background_color,
    active_image_preview_paths,
)
from fpvs_studio.gui.runtime_settings_page import display_pixel_size
from fpvs_studio.gui.window_helpers import _RUNTIME_BACKGROUND_COLOR_PRESETS
from fpvs_studio.gui.workspace_icons import color_swatch


class _PercentControl(QWidget):
    """Keep fine keyboard entry and slider exploration in sync."""

    def __init__(
        self, title: str, default: int, parent: QWidget, *, low: int = 1, high: int = 50,
    ) -> None:
        super().__init__(parent)
        self.label = QLabel(title, self)
        self.slider = QSlider(Qt.Orientation.Horizontal, self)
        self.spin = QSpinBox(self)
        self.label.setBuddy(self.spin)
        for control in (self.slider, self.spin):
            control.setAccessibleName(title)
            control.setRange(low, high)
            control.setValue(default)
        self.spin.setSuffix("%")
        self.spin.setKeyboardTracking(False)
        self.slider.valueChanged.connect(self.spin.setValue)
        self.spin.valueChanged.connect(self.slider.setValue)
        line = QHBoxLayout()
        line.addWidget(self.slider, 1)
        line.addWidget(self.spin)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.label)
        layout.addLayout(line)


class ImageApertureDialog(QDialog):
    """Preview base and oddball images without mutating the document."""

    def __init__(
        self, document: ProjectDocument, condition: Condition, parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Image aperture")
        self.setObjectName("image_aperture_dialog")
        self._original = condition.presentation
        color = _preview_background_color(document.project.settings.display.background_color)
        self._timing = condition.duty_cycle_mode
        self._settings = document.project.settings
        self._screen_width = display_pixel_size(self._settings.display, self)[0]
        self._base = document.get_condition_stimulus_set(condition.condition_id, "base")
        self._oddball = document.get_condition_stimulus_set(condition.condition_id, "oddball")
        current = self._original.aperture
        saved = self._original.gaussian_background
        self.kind = QComboBox(self)
        self.kind.setObjectName("image_aperture_kind")
        self.kind.setAccessibleName("Image aperture")
        self.kind.addItem("None", "none")
        self.kind.addItem("Gaussian", "gaussian")
        self.kind.addItem("Soft edge", "soft_edge")
        if saved:
            self.kind.addItem(f"Keep saved {background_name(saved).lower()}", "saved")
        self.kind.setCurrentIndex(self.kind.findData(
            "saved" if saved else current.kind if current else "none"
        ))
        gaussian = current if isinstance(current, GaussianAperture) else GaussianAperture()
        soft = current if isinstance(current, SoftEdgeAperture) else SoftEdgeAperture()
        self.width_control = _PercentControl("Gaussian width (σ)", gaussian.sigma_percent, self)
        self.radius = _PercentControl(
            "Full-contrast radius", soft.inner_radius_percent, self, high=49,
        )
        self.fade = _PercentControl("Edge width (σ)", soft.sigma_percent, self)
        self.hint = QLabel(self)
        self.hint.setWordWrap(True)
        self.edge_note = QLabel(self)
        self.edge_note.setWordWrap(True)
        self.legacy_note = QLabel("Applying this choice replaces the saved background.", self)
        self.legacy_note.setWordWrap(True)
        self.background_label = QLabel("Preview background", self)
        self.background = QComboBox(self)
        self.background_label.setBuddy(self.background)
        self.background.setAccessibleName("Preview background")
        presets = _RUNTIME_BACKGROUND_COLOR_PRESETS
        study = QColor(color).name().upper()
        name = next((label for label, hex_code in presets if hex_code == study), color)
        self.background.addItem(color_swatch(color), f"{name} · Study setting", color)
        for label, hex_code in presets:
            if hex_code != study:
                self.background.addItem(color_swatch(hex_code), label, hex_code)
        self.background_note = QLabel(
            "For playback, set the background in Display & Session.", self,
        )
        self.background_note.setWordWrap(True)
        self.sample = QComboBox(self)
        self.sample.setAccessibleName("Preview image")
        self.sample.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._samples: list[tuple[Literal["base", "oddball"], Path | None]] = []
        for role, source in (("base", self._base), ("oddball", self._oddball)):
            paths = active_image_preview_paths(document, source, condition.stimulus_variant)
            samples: list[Path | None] = [*paths] if paths else [None]
            for path in samples:
                label = path.name if path else "Sample pattern"
                self.sample.addItem(f"{role.title()} · {label}")
                self._samples.append(("base" if role == "base" else "oddball", path))
        self.preview = _PresentationPreview(self, inspect_aperture=True)
        self.preview.setAccessibleName("Image aperture preview")
        self.preview.setMinimumSize(320, 280)
        self.contrast = _PercentControl("Preview contrast", 100, self, low=0, high=100)
        self.contrast.setVisible(self._timing == DutyCycleMode.SINUSOIDAL)
        self.blank = QCheckBox("Show blank frame", self)
        self.blank.setVisible(self._timing == DutyCycleMode.BLANK_50)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self,
        )
        apply = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        apply.setText("Apply")
        mark_primary_action(apply)
        mark_secondary_action(self.buttons.button(QDialogButtonBox.StandardButton.Cancel))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        controls = QVBoxLayout()
        controls.setSpacing(12)
        controls.addWidget(self.kind)
        controls.addWidget(self.hint)
        for row in (self.width_control, self.radius, self.fade):
            controls.addWidget(row)
        controls.addWidget(self.edge_note)
        controls.addWidget(self.legacy_note)
        controls.addStretch()
        controls.addWidget(self.background_label)
        controls.addWidget(self.background)
        controls.addWidget(self.background_note)
        example = QVBoxLayout()
        example.addWidget(self.sample)
        example.addWidget(self.preview, 1)
        example.addWidget(self.contrast)
        example.addWidget(self.blank)
        body = QHBoxLayout()
        body.setSpacing(22)
        body.addLayout(controls, 4)
        body.addLayout(example, 5)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(16)
        layout.addLayout(body, 1)
        layout.addWidget(self.buttons)
        apply_dialog_theme(self)
        self.resize(768, 490)
        self.kind.currentIndexChanged.connect(self._refresh)
        self.sample.currentIndexChanged.connect(self._refresh)
        self.background.currentIndexChanged.connect(self._refresh)
        self.blank.toggled.connect(self._refresh)
        for row in (self.width_control, self.radius, self.fade, self.contrast):
            row.spin.valueChanged.connect(self._refresh)
        self._refresh()

    def selection(self) -> ConditionPresentationSettings:
        kind = self.kind.currentData()
        if kind == "saved":
            return self._original
        aperture: ImageAperture | None = None
        if kind == "gaussian":
            aperture = GaussianAperture(sigma_percent=self.width_control.spin.value())
        elif kind == "soft_edge":
            aperture = SoftEdgeAperture(
                inner_radius_percent=self.radius.spin.value(), sigma_percent=self.fade.spin.value(),
            )
        return self._original.model_copy(update={"aperture": aperture, "gaussian_background": None})

    def _refresh(self) -> None:
        draft = self.selection()
        value = draft.aperture
        soft = isinstance(value, SoftEdgeAperture)
        self.width_control.setVisible(isinstance(value, GaussianAperture))
        self.radius.setVisible(soft)
        self.fade.setVisible(soft)
        if value:
            effect = (
                "Keep the center at full contrast, then fade toward the edges."
                if soft else "Fade from the center. A wider aperture shows more of the image."
            )
            self.hint.setText(f"{effect} Values use the shorter image side.")
            radius = value.inner_radius_percent if isinstance(value, SoftEdgeAperture) else 0
            edge = round(100 * exp(-0.5 * ((50 - radius) / value.sigma_percent) ** 2))
            self.edge_note.setText(
                f"About {edge}% contrast remains at the nearest edge. "
                "The image boundary may be visible." if edge >= 5 else ""
            )
        elif draft.gaussian_background:
            self.hint.setText("Choose None to return to the display color.")
        else:
            self.hint.setText("Show the entire image without fading its edges.")
        issue = aperture_grid_issue(
            self._settings, draft, self._base, self._oddball, screen_width_px=self._screen_width,
        )
        dynamic = self._settings.display.use_current_screen_resolution
        if issue:
            self.edge_note.setText(f"Selected display estimate. {issue}" if dynamic else issue)
        # Dynamic resolution is verified against the drawable during preload.
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not issue or dynamic)
        self.edge_note.setVisible(bool(value and self.edge_note.text()))
        self.legacy_note.setVisible(
            self._original.gaussian_background is not None and draft.gaussian_background is None
        )
        solid = draft.gaussian_background is None
        self.background_label.setVisible(solid)
        self.background.setVisible(solid)
        self.background_note.setVisible(solid and self.background.currentIndex() != 0)
        role, path = self._samples[self.sample.currentIndex()]
        self.sample.setToolTip(self.sample.currentText())
        settings = resolve_role_presentation(self._settings.presentation, draft, role)
        self.preview.set_preview(
            settings=settings, modality=StimulusModality.IMAGE, value=path,
            height_value=settings.text_height.values[0], background=self.background.currentData(),
            field=draft.gaussian_background, aperture=value,
            opacity=0.0 if self.blank.isChecked() else self.contrast.spin.value() / 100,
        )
