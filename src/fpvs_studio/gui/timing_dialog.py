"""One place to position a detector, review a bench run and analyze saved evidence."""

from __future__ import annotations

import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path
from threading import Event

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Slot
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPaintEvent, QPen, QScreen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.optical_marker import OpticalSettings
from fpvs_studio.gui.components import (
    DialogHeader,
    apply_dialog_theme,
    mark_primary_action,
    mark_text_role,
)
from fpvs_studio.gui.monitor_selection_dialog import choose_experiment_display
from fpvs_studio.gui.photodiode_analysis import AnalysisPanel
from fpvs_studio.gui.photodiode_preview import (
    DetectorPreview,
    PreviewMode,
    patch_rect,
    scaled_patch_rect,
    screen_size_px,
)
from fpvs_studio.gui.refresh_recommendation_dialog import check_windows_refresh
from fpvs_studio.gui.window_helpers import _coerce_exception, _show_error_dialog
from fpvs_studio.gui.workers import ProgressTask

Review = Callable[[OpticalSettings, dict[str, str], str, bool], None]


def _text(value: str, *, heading: bool = False) -> QLabel:
    label = QLabel(value)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    mark_text_role(label, "subsectionTitle" if heading else "supporting")
    return label


def _number(value: int, minimum: int = 0, maximum: int = 16384) -> QSpinBox:
    box = QSpinBox()
    box.setRange(minimum, maximum)
    box.setValue(value)
    return box


def _field(
    grid: QGridLayout, row: int, column: int, name: str, field: QWidget, span: int = 1
) -> None:
    label = QLabel(name)
    label.setBuddy(field)
    grid.addWidget(label, row, column)
    grid.addWidget(field, row, column + 1, 1, span)


class _PositionDiagram(QWidget):
    """Scaled physical patch footprint. The locator and cross are diagram-only."""

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(195, 128)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.target = QSize(1920, 1080)
        self.settings: OpticalSettings | None = None
        self.bright = False
        self.setAccessibleName("Detector position diagram")

    def paintEvent(self, event: QPaintEvent) -> None:
        if not self.settings or self.target.isEmpty():
            return
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            size = self.target.scaled(
                self.width() - 28,
                self.height() - 36,
                Qt.AspectRatioMode.KeepAspectRatio,
            )
            viewport = QRectF(0, 0, size.width(), size.height())
            viewport.moveCenter(QPointF(self.width() / 2, self.height() / 2 - 7))
            frame = self.palette().text().color()
            frame.setAlpha(145)
            painter.setPen(QPen(frame, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            cx, base = viewport.center().x(), viewport.bottom() + 6
            painter.drawLine(QPointF(cx, base), QPointF(cx, base + 9))
            painter.drawLine(QPointF(cx - 18, base + 9), QPointF(cx + 18, base + 9))
            painter.setBrush(QColor(36, 47, 61))
            painter.drawRoundedRect(viewport.adjusted(-4, -4, 4, 4), 5, 5)
            painter.fillRect(viewport, QColor(128, 128, 128))
            cy = viewport.center().y()
            painter.setPen(QPen(QColor(235, 240, 245), 1.5))
            painter.drawLine(QPointF(cx - 5, cy), QPointF(cx + 5, cy))
            painter.drawLine(QPointF(cx, cy - 5), QPointF(cx, cy + 5))
            rect = scaled_patch_rect(viewport, self.target, self.settings)
            level = self.settings.white if self.bright else self.settings.black
            painter.fillRect(rect, QColor(level, level, level))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(91, 239, 211), 2))
            painter.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 2, 2)


class PhotodiodeTestDialog(QDialog):
    """Only an explicit review can request timed playback. Never edits a project."""

    def __init__(
        self,
        parent: QWidget,
        review: Review,
        *,
        last_folder: Path | None = None,
        bench_blocker: str = "",
        recording_label: str = "",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Photodiode Test")
        self.setObjectName("photodiode_test_dialog")
        self.setMinimumSize(620, 460)
        self.resize(800, 600)
        self._review = review
        self._job: ProgressTask | None = None
        self._cancel: Event | None = None
        self._fullscreen: DetectorPreview | None = None
        self._analyzing = False
        self._blocker = bench_blocker
        if sys.platform != "win32":
            self._blocker = (
                "Timed runs require Windows and PsychoPy. Detector setup and analysis work here."
            )
        self._recording = recording_label
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(
            DialogHeader(
                "Photodiode Test",
                "Bench only · No participant. Detector setup sends no triggers.",
                parent=self,
            )
        )
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self._setup_tab()
        self._bench_tab()
        self.analysis = AnalysisPanel(self, last_folder)
        self.analysis.busy_changed.connect(self._analysis_busy)
        self._tab(self.analysis, "Analyze timing")
        footer = QHBoxLayout()
        layout.addLayout(footer)
        self.reset = QPushButton("Reset patch")
        self.reset.clicked.connect(self._reset)
        self.preview = QPushButton("Show full screen")
        self.preview.clicked.connect(self._preview)
        self.review = QPushButton("Review run…")
        self.review.clicked.connect(self._choose)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        mark_primary_action(self.review)
        mark_primary_action(self.preview)
        for button in (self.reset, self.analysis.open_report, self.analysis.open_output):
            footer.addWidget(button)
        footer.addStretch()
        for button in (self.close_button, self.preview, self.review, self.analysis.analyze):
            footer.addWidget(button)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.tabs.currentChanged.connect(self._sync)
        self.preview_mode.currentIndexChanged.connect(self._sync)
        self.pattern.currentIndexChanged.connect(self._sync)
        self.condition.toggled.connect(self._sync)
        self.live.toggled.connect(self._sync)
        self.edge.currentIndexChanged.connect(self._sync)
        for box in (self.width_px, self.height_px, self.offset_px, self.black, self.white):
            box.valueChanged.connect(self._sync)
        self.display.currentIndexChanged.connect(self._sync)
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.screenAdded.connect(self._displays)
            app.screenRemoved.connect(self._displays)
        self._displays()
        apply_dialog_theme(self)

    def _tab(self, page: QWidget, name: str) -> None:
        scroll = QScrollArea(self.tabs)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        self.tabs.addTab(scroll, name)

    def _setup_tab(self) -> None:
        page = QWidget()
        self._tab(page, "Detector setup")
        body = QVBoxLayout(page)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(12)
        grid = QGridLayout()
        self.display = QComboBox()
        self.display.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.display.setMinimumContentsLength(12)
        self.display.setPlaceholderText("Select a connected display")
        self.preview_mode = QComboBox()
        for title, value in (
            ("Steady black", "black"),
            ("Steady white", "white"),
            ("Slow alternation", "slow"),
        ):
            self.preview_mode.addItem(title, value)
        _field(grid, 0, 0, "Display", self.display)
        _field(grid, 0, 2, "Signal", self.preview_mode)
        grid.setColumnStretch(1, 1)
        body.addLayout(grid)
        placement = QHBoxLayout()
        placement.setSpacing(20)
        left = QVBoxLayout()
        self.diagram = _PositionDiagram()
        left.addWidget(self.diagram, 1)
        self.location = _text("")
        self.location.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left.addWidget(self.location)
        placement.addLayout(left, 1)
        right = QGridLayout()
        right.addWidget(_text("Patch in display pixels", heading=True), 0, 0, 1, 2)
        self.edge = QComboBox()
        for edge in ("right", "left", "top", "bottom"):
            self.edge.addItem(edge.title(), edge)
        self.width_px, self.height_px = _number(80, 1), _number(80, 1)
        self.offset_px = _number(0)
        self.black, self.white = _number(0, 0, 255), _number(255, 0, 255)
        for i, (name, field) in enumerate(
            (
                ("Edge", self.edge),
                ("Inset", self.offset_px),
                ("Width", self.width_px),
                ("Height", self.height_px),
                ("Black level", self.black),
                ("White level", self.white),
            ),
            1,
        ):
            _field(right, i, 0, name, field)
        right.setColumnStretch(1, 1)
        placement.addLayout(right, 1)
        body.addLayout(placement, 1)
        self.setup_hint = _text("")
        body.addWidget(self.setup_hint)

    def _bench_tab(self) -> None:
        page = QWidget()
        self._tab(page, "Bench run")
        body = QVBoxLayout(page)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(10)
        self.bench_heading = _text("", heading=True)
        body.addWidget(self.bench_heading)
        body.addWidget(
            _text(
                self._blocker
                or (
                    "Uses the saved image sequence once. Confirm the display before launch. "
                    "Results stay separate from participant data."
                )
            )
        )
        controls = QWidget()
        controls.setEnabled(not self._blocker)
        form = QGridLayout(controls)
        form.setContentsMargins(0, 0, 0, 0)
        form.setColumnStretch(1, 1)
        self.pattern = QComboBox()
        for title, key in (
            ("Off", "off"),
            ("Oddball onset", "oddball"),
            ("Every stimulus onset", "stimulus"),
            ("Frame alternation", "alternation"),
        ):
            self.pattern.addItem(title, key)
        self.pulse = _number(2, 1)
        _field(form, 0, 0, "Pattern", self.pattern)
        _field(form, 0, 2, "Pulse (frames)", self.pulse)
        self.inverted = QCheckBox("Dark pulse on light")
        self.condition = QCheckBox("Include condition start")
        self.inverted.setToolTip("A dark pulse at frame zero cannot be distinguished from warm-up.")
        form.addWidget(self.inverted, 1, 0, 1, 2)
        form.addWidget(self.condition, 1, 2, 1, 2)
        body.addWidget(controls)
        self.pattern_hint = _text("")
        body.addWidget(self.pattern_hint)
        self.live = QCheckBox("Send real markers with the configured recorder")
        self.live.setEnabled(bool(self._recording) and not self._blocker)
        body.addWidget(self.live)
        self.output_hint = _text("")
        body.addWidget(self.output_hint)
        self.show_notes = QCheckBox("Add equipment notes")
        body.addWidget(self.show_notes)
        details = QWidget()
        details.hide()
        self.show_notes.toggled.connect(details.setVisible)
        notes_grid = QGridLayout(details)
        notes_grid.setContentsMargins(0, 0, 0, 0)
        self.notes: dict[str, QLineEdit] = {}
        for row, (name, key) in enumerate(
            (
                ("Monitor model", "monitor"),
                ("Connection", "connection"),
                ("GPU", "gpu"),
                ("Variable refresh", "variable_refresh"),
                ("Sensor threshold", "sensor_threshold"),
                ("Sampling settings", "bdf_sampling"),
            )
        ):
            entry = QLineEdit()
            entry.setMaxLength(128)
            self.notes[key] = entry
            _field(notes_grid, row // 2, row % 2 * 2, name, entry)
        notes_grid.addWidget(
            _text("Equipment details only. Omit names and participant information."), 3, 0, 1, 4
        )
        body.addWidget(details)
        body.addStretch()

    @Slot()
    def _displays(self) -> None:
        previous = self.display.currentData()
        initial = self.display.count() == 0
        self.display.blockSignals(True)
        self.display.clear()
        screens = QGuiApplication.screens()
        for index, screen in enumerate(screens, 1):
            size = screen_size_px(screen)
            name = screen.name() or f"Display {index}"
            self.display.addItem(f"{name} · {size.width()} × {size.height()}", screen)
        if sys.platform == "win32":
            self.display.addItem("Choose in PsychoPy…", "native")
        if initial:
            primary = QGuiApplication.primaryScreen()
            index = screens.index(primary) if primary in screens else 0
        elif previous == "native":
            index = self.display.findData("native")
        else:
            index = screens.index(previous) if previous in screens else -1
        self.display.setCurrentIndex(index)
        self.display.blockSignals(False)
        self._sync()

    def _reset(self) -> None:
        self.edge.setCurrentIndex(0)
        for field, value in (
            (self.width_px, 80),
            (self.height_px, 80),
            (self.offset_px, 0),
            (self.black, 0),
            (self.white, 255),
        ):
            field.setValue(value)

    def _analysis_busy(self, busy: bool) -> None:
        self._analyzing = busy
        self._sync()

    def _sync(self) -> None:
        active = self.tabs.currentIndex()
        busy = self._job is not None or self._analyzing or self._fullscreen is not None
        self.tabs.setEnabled(not busy)
        self.close_button.setEnabled(not busy or self._cancel is not None)
        self.close_button.setText("Stop preview" if self._cancel else "Close")
        for button in (self.preview, self.reset):
            button.setVisible(active == 0)
        self.reset.setEnabled(not busy)
        self.review.setVisible(active == 1)
        for button in (self.analysis.analyze, self.analysis.open_report, self.analysis.open_output):
            button.setVisible(active == 2)
        pattern = self.pattern.currentData()
        self.condition.setEnabled(pattern == "oddball")
        if pattern != "oddball":
            self.condition.setChecked(False)
        self.inverted.setEnabled(pattern == "oddball" and not self.condition.isChecked())
        if not self.inverted.isEnabled():
            self.inverted.setChecked(False)
        self.pulse.setEnabled(pattern in {"oddball", "stimulus"})
        self.pattern_hint.setText(
            {
                "off": "Choose a pattern to enable the review. Each review resets this choice.",
                "oddball": "Pulse on each oddball’s first frame. Only mapped events trigger.",
                "stimulus": "Pulse for all images including bases. No extra triggers are sent.",
                "alternation": "Toggle every frame from white. Check both edge directions.",
            }[pattern]
        )
        if self._blocker:
            output = "Bench run unavailable for this setup."
        elif self.live.isChecked():
            output = "Real markers ON · " + self._recording
        elif self._recording:
            output = "Software only · No device opens. Recording preferences stay unchanged."
        else:
            output = "Software only · Real markers are disabled in Test and Pilot modes."
        self.output_hint.setText(output)
        self.bench_heading.setText(
            f"One session   ·   {self.width_px.value()} × {self.height_px.value()} px"
            f"   ·   {self.edge.currentText()} edge   ·   {self.offset_px.value()} px inset"
        )
        self.review.setEnabled(not busy and not self._blocker and pattern != "off")
        self._update_diagram(busy)

    def _update_diagram(self, busy: bool) -> None:
        screen = self.display.currentData()
        native = screen == "native"
        size = screen_size_px(screen) if isinstance(screen, QScreen) else QSize(1920, 1080)
        self.display.setToolTip(self.display.currentText())
        self.diagram.settings = None
        self.diagram.target = size
        self.diagram.bright = self.preview_mode.currentData() == "white"
        self.diagram.update()
        self.preview.setEnabled(False)
        try:
            settings = self._settings(preview=True)
            if isinstance(screen, QScreen):
                patch_rect(size, settings)
            if not native and not isinstance(screen, QScreen):
                raise ValueError("Choose a connected display for detector setup.")
        except ValueError as exc:
            self.location.setText("Check patch settings")
            self.setup_hint.setText(
                "Set black below white." if self.black.value() >= self.white.value() else str(exc)
            )
            return
        if native:
            # No monitor has been selected yet. Fit an illustration of a large patch too.
            side = settings.edge in ("left", "right")
            self.diagram.target = QSize(
                max(1920, settings.width_px + (settings.offset_px if side else 0)),
                max(1080, settings.height_px + (settings.offset_px if not side else 0)),
            )
        self.diagram.settings = settings
        self.location.setText(
            f"{settings.width_px} × {settings.height_px} px · {settings.edge} edge"
            + (" (illustration)" if native else "")
        )
        self.diagram.setAccessibleDescription(self.location.text())
        self.setup_hint.setText(
            "Place the detector on the patch. Check black, white, then slow alternation. "
            "Each preview lasts 10 seconds. Esc stops it. No timing measurements are taken."
        )
        self.preview.setEnabled(not busy)

    def _settings(self, *, preview: bool = False) -> OpticalSettings:
        return OpticalSettings(
            pattern="off" if preview else self.pattern.currentData(),
            width_px=self.width_px.value(),
            height_px=self.height_px.value(),
            edge=self.edge.currentData(),
            offset_px=self.offset_px.value(),
            black=self.black.value(),
            white=self.white.value(),
            pulse_frames=self.pulse.value() if self.pulse.isEnabled() and not preview else 2,
            include_condition_start=(
                not preview and self.condition.isEnabled() and self.condition.isChecked()
            ),
            inverted=not preview and self.inverted.isEnabled() and self.inverted.isChecked(),
        )

    def _failed(self, error: object) -> None:
        _show_error_dialog(self, self.windowTitle(), _coerce_exception(error))

    def _preview(self) -> None:
        if not self.preview.isEnabled():
            return
        try:
            settings = self._settings(preview=True)
            mode = self.preview_mode.currentData()
            screen = self.display.currentData()
            if screen == "native":
                choose_experiment_display(self, partial(self._preview_on, settings, mode))
            elif isinstance(screen, QScreen):
                self._fullscreen = DetectorPreview(self, screen, settings, mode)
                self._fullscreen.finished.connect(self._level_done)
                self._sync()
                self._fullscreen.open()
        except Exception as error:
            self._fullscreen = None
            self._sync()
            self._failed(error)

    @Slot(int)
    def _level_done(self, result: int) -> None:
        message = self._fullscreen.error_message if self._fullscreen else None
        self._fullscreen = None
        self._sync()
        if message:
            self._failed(ValueError(message))

    def _preview_on(
        self,
        settings: OpticalSettings,
        mode: PreviewMode,
        name: str | None,
    ) -> None:
        from fpvs_studio.engines.optical_marker import preview_marker

        if not name or self._job is not None:
            return
        self._cancel = Event()
        self._job = ProgressTask(
            parent_widget=self,
            label="Previewing the optical marker…",
            window_title="Detector setup",
            persistent_thread=True,
            callback=partial(
                preview_marker,
                settings,
                mode,
                display_device_name=name,
                cancel=self._cancel,
            ),
            cancel_callback=self._cancel.set,
        )
        self._job.failed.connect(self._failed)
        self._job.finished.connect(self._finished)
        self._sync()
        try:
            self._job.start()
        except Exception as error:
            self._finished()
            self._failed(error)

    def _finished(self) -> None:
        self._job = self._cancel = None
        self._sync()

    def reject(self) -> None:
        if self._fullscreen:
            self._fullscreen.reject()
        elif self._cancel:
            self._cancel.set()
        elif not self._analyzing and self._job is None:
            super().reject()

    def _choose(self) -> None:
        if not self.review.isEnabled():
            return
        software_only = not self.live.isChecked()
        try:
            settings = self._settings()
        except ValueError as error:
            self._failed(error)
            return
        finally:
            self.pattern.setCurrentIndex(0)
            self.live.setChecked(False)
        notes = {
            k: v.text().strip()
            for k, v in self.notes.items()
            if self.show_notes.isChecked() and v.text().strip()
        }

        def selected(name: str | None) -> None:
            if name:
                check_windows_refresh(self, lambda: submit(name), display_device_name=name)

        def submit(name: str) -> None:
            self.accept()
            self._review(settings, notes, name, software_only)

        choose_experiment_display(self, selected)
