"""One place to position a detector, review a bench run and analyze saved evidence."""

from __future__ import annotations

import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Slot
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPaintEvent, QPen, QScreen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.optical_marker import MarkerPattern, OpticalSettings
from fpvs_studio.core.validation import approved_monitor_refresh_rates_text
from fpvs_studio.gui.bench_session import BenchSession
from fpvs_studio.gui.biosemi_port_selector import BioSemiPortSelector
from fpvs_studio.gui.components import (
    DialogHeader,
    apply_dialog_theme,
    mark_primary_action,
    mark_text_role,
)
from fpvs_studio.gui.monitor_selection_dialog import (
    choose_experiment_display,
    selected_windows_monitor,
    windows_monitor_screen,
)
from fpvs_studio.gui.photodiode_analysis import AnalysisPanel
from fpvs_studio.gui.photodiode_guide import PhotodiodeGuide
from fpvs_studio.gui.photodiode_preview import (
    DetectorPreview,
    PreviewMode,
    patch_rect,
    scaled_patch_rect,
    screen_size_px,
)
from fpvs_studio.gui.refresh_recommendation_dialog import check_windows_refresh
from fpvs_studio.gui.window_helpers import _coerce_exception, _show_error_dialog
from fpvs_studio.gui.workers import BackgroundTask, ProgressTask
from fpvs_studio.runtime.display_mode import native_windows_mode
from fpvs_studio.runtime.display_refresh import approved_refresh_for_native_mode
from fpvs_studio.tools.detector_calibration import Calibration, calibrate

if TYPE_CHECKING:
    from fpvs_studio.gui.document import ProjectDocument

PATTERN_NAMES: dict[MarkerPattern, str] = {
    "oddball": "Oddball onset · recommended for trigger timing",
    "stimulus": "Every stimulus onset",
    "alternation": "Frame alternation · check for gaps",
    "waveform": "Contrast waveform · analog sensor only",
}

Review = Callable[..., None]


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
        last_state: str | None = None,
        show_results: bool = False,
        bench_blocker: str = "",
        recording_label: str = "",
        session: BenchSession | None = None,
        port_selector: QWidget | None = None,
        document: ProjectDocument | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Photodiode Test")
        self.setObjectName("photodiode_test_dialog")
        self.setMinimumSize(620, 460)
        self.resize(800, 600)
        self.session = session or BenchSession()
        self.guide: PhotodiodeGuide | None = None
        self.guided = not show_results or self.session.guided
        self._request_id = 0
        self._last_state = last_state
        self.run_calibration = self.session.calibration if show_results else None
        self._port_selector = port_selector
        self._document = document
        self._calibrating: BackgroundTask | None = None
        self._calibration_hint = ""
        self._native_display = ""
        self._review = review
        self._job: ProgressTask | None = None
        self._cancel: Event | None = None
        self._fullscreen: DetectorPreview | None = None
        self._analyzing = False
        self._checked_display = False
        self._project_blocker = bench_blocker
        self._blocker = ""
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
                "Bench use only · No participant",
                parent=self,
            )
        )
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self._setup_tab()
        self._bench_tab()
        self.analysis = AnalysisPanel(
            self, last_folder, last_state, session=self.session, locate_recording=show_results
        )
        self.analysis.busy_changed.connect(self._analysis_busy)
        self.analysis.calibration_cleared.connect(self._forget_calibration)
        analysis_tab = self._tab(self.analysis, "3   Results")
        if show_results:
            self.tabs.setCurrentIndex(analysis_tab)
        footer = QHBoxLayout()
        self.manual_footer = QWidget()
        self.manual_footer.setLayout(footer)
        footer.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.manual_footer)
        self.guided_button = QPushButton("Walkthrough")
        self.guided_button.clicked.connect(lambda: self.set_manual(False))
        footer.addWidget(self.guided_button)
        self.analysis.report_changed.connect(self._sync)
        self.calibrate = QPushButton("Calibrate from file…")
        self.calibrate.clicked.connect(self._calibrate)
        self.next_step = QPushButton("Next")
        self.next_step.clicked.connect(self._continue)
        self.preview = QPushButton("Start 10-second check")
        self.preview.clicked.connect(self._preview)
        self.review = QPushButton("Review run…")
        self.review.clicked.connect(self._choose)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        mark_primary_action(self.review)
        mark_primary_action(self.preview)
        footer.addWidget(self.calibrate)
        footer.addWidget(self.analysis.open_output)
        footer.addWidget(self.analysis.export_report)
        mark_primary_action(self.next_step)
        footer.addStretch()
        for button in (
            self.close_button,
            self.preview,
            self.next_step,
            self.review,
            self.analysis.analyze,
            self.analysis.open_report,
        ):
            footer.addWidget(button)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.tabs.currentChanged.connect(self._sync)
        self.protocol.currentIndexChanged.connect(self._sync)
        self._displays()
        if self.session.patch:
            saved = self.session.patch
            self.edge.setCurrentIndex(self.edge.findData(saved.edge))
            self.offset_px.setValue(saved.offset_px)
            self.width_px.setValue(saved.width_px)
            self.height_px.setValue(saved.height_px)
            self.black.setValue(saved.black)
            self.white.setValue(saved.white)
            remembered = selected_windows_monitor(self)
            matched = None
            if remembered and remembered.device_name == self.session.display:
                try:
                    matched = windows_monitor_screen(remembered)
                except RuntimeError:
                    pass
            for index in range(self.display.count()):
                screen = self.display.itemData(index)
                if isinstance(screen, QScreen) and (
                    screen is matched
                    or screen.name().casefold()
                    == (self.session.calibrated_screen or self.session.display).casefold()
                ):
                    self.display.setCurrentIndex(index)
                    break
            else:
                if self.session.calibration and self.session.display:
                    self.analysis.apply_calibration(None)
                    self._calibration_hint = "Display changed. Repeat the detector check."
        if self.session.calibration:
            self._calibration_hint = self.session.calibration.message
            self._checked_display = True
        self.preview_mode.currentIndexChanged.connect(self._setup_changed)
        self.pulse.valueChanged.connect(self._sync)
        self.inverted.toggled.connect(self._sync)
        self.condition.toggled.connect(self._sync)
        self.live.toggled.connect(self._sync)
        if isinstance(self._port_selector, BioSemiPortSelector):
            self._port_selector.port_changed.connect(self._sync)
        if document is not None:
            document.companion.changed.connect(self._sync)
        self.edge.currentIndexChanged.connect(self._setup_changed)
        for box in (self.width_px, self.height_px, self.offset_px, self.black, self.white):
            box.valueChanged.connect(self._setup_changed)
        self.display.currentIndexChanged.connect(self._setup_changed)
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.screenAdded.connect(self._displays)
            app.screenRemoved.connect(self._displays)
        # Keep the calibration used during this acquisition for analysis, even if
        # Windows has since removed the monitor. Repeat setup before a new run.
        self.guide = PhotodiodeGuide(self, results=show_results and self.guided)
        layout.addWidget(self.guide, 1)
        self.set_manual(not self.guided, initial=True)
        apply_dialog_theme(self)

    def set_manual(self, manual: bool, *, initial: bool = False) -> None:
        guide = self.guide
        if guide is None or guide.job or self._fullscreen or self._job or self._analyzing:
            return
        self.live.setChecked(False)
        self._request_id += 1
        self.guided = not manual
        self.tabs.setVisible(manual)
        self.manual_footer.setVisible(manual)
        guide.setVisible(not manual)
        if manual:
            self.bench_layout.insertWidget(self.live_position, self.live_panel)
            self.live_panel.show()
        else:
            guide.live_slot.addWidget(self.live_panel)
            self.live_panel.setVisible(guide.step == 5 and not guide.simulation)
            if not initial or guide.step == 1:
                self._reset()
                self.pulse.setValue(2)
                self.condition.setChecked(False)
                self.inverted.setChecked(False)
                self.show_notes.setChecked(False)
                guide._go(1)
        self._sync()

    def _tab(self, page: QWidget, name: str) -> int:
        scroll = QScrollArea(self.tabs)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        return self.tabs.addTab(scroll, name)

    def _setup_tab(self) -> None:
        page = QWidget()
        self._tab(page, "1   Set up detector")
        body = QVBoxLayout(page)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(8)
        grid = QGridLayout()
        self.display = QComboBox()
        self.display.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.display.setMinimumContentsLength(12)
        self.display.setPlaceholderText("Select a connected display")
        self.edge = QComboBox()
        for edge in ("right", "left", "top", "bottom"):
            self.edge.addItem(edge.title(), edge)
        _field(grid, 0, 0, "Display", self.display)
        _field(grid, 0, 2, "Position", self.edge)
        grid.setColumnStretch(1, 1)
        body.addLayout(grid)

        self.diagram = _PositionDiagram()
        body.addWidget(self.diagram, 1)
        self.location = _text("", heading=True)
        self.location.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self.location)
        self.setup_hint = _text("")
        self.setup_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self.setup_hint)

        self.adjust_patch = QCheckBox("Advanced settings")
        body.addWidget(self.adjust_patch)
        self.patch_options = QWidget()
        self.patch_options.hide()
        self.adjust_patch.toggled.connect(self.patch_options.setVisible)
        body.addWidget(self.patch_options)
        options = QGridLayout(self.patch_options)
        options.setContentsMargins(0, 0, 0, 0)
        options.setColumnStretch(1, 1)
        options.setColumnStretch(3, 1)
        self.preview_mode = QComboBox()
        for title, value in (
            ("Automatic", "auto"),
            ("Steady black", "black"),
            ("Steady white", "white"),
            ("Slow alternation", "slow"),
        ):
            self.preview_mode.addItem(title, value)
        self.width_px, self.height_px = _number(80, 1), _number(80, 1)
        self.offset_px = _number(0)
        self.black, self.white = _number(0, 0, 255), _number(255, 0, 255)
        for box in (self.width_px, self.height_px, self.offset_px):
            box.setSuffix(" px")
        _field(options, 0, 0, "Signal", self.preview_mode)
        _field(options, 0, 2, "Inset", self.offset_px)
        _field(options, 1, 0, "Width", self.width_px)
        _field(options, 1, 2, "Height", self.height_px)
        _field(options, 2, 0, "Black level", self.black)
        _field(options, 2, 2, "White level", self.white)
        self.reset = QPushButton("Reset patch")
        self.reset.clicked.connect(self._reset)
        self.channel = QLineEdit()
        self.channel.setPlaceholderText("Automatic")
        self.channel.setToolTip(
            "Optional BDF sensor label, e.g. ERG1. Leave blank for automatic selection."
        )
        _field(options, 3, 0, "BDF channel", self.channel)
        self.channel.textChanged.connect(self._setup_changed)
        options.addWidget(self.reset, 3, 3, Qt.AlignmentFlag.AlignRight)

    def _bench_tab(self) -> None:
        page = QWidget()
        self._tab(page, "2   Run test")
        body = QVBoxLayout(page)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(10)
        if self._blocker:
            body.addWidget(_text("Bench run unavailable", heading=True))
            body.addWidget(_text(self._blocker))
        self.bench_controls = QWidget(page)
        self.bench_controls.setEnabled(not self._blocker)
        self.bench_controls.setVisible(not self._blocker)
        body.addWidget(self.bench_controls)
        body.addStretch()
        layout = QVBoxLayout(self.bench_controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.protocol = QComboBox()
        self.protocol.setAccessibleName("Test sequence")
        self.protocol.addItem("Practice · 10 seconds · 12 oddballs", 12)
        self.protocol.addItem("Validation · 100 seconds · 120 oddballs", 120)
        if not self._project_blocker:
            self.protocol.addItem("My saved experiment", None)
        if self.session.cycles == 120:
            self.protocol.setCurrentIndex(1)
        elif not self._project_blocker and self.session.cycles is None:
            self.protocol.setCurrentIndex(2)
        layout.addWidget(self.protocol)
        self.sequence_hint = _text("")
        layout.addWidget(self.sequence_hint)
        layout.addWidget(_text("What do you want to measure?", heading=True))
        self.patterns: dict[MarkerPattern, QRadioButton] = {}
        for pattern, name in PATTERN_NAMES.items():
            option = QRadioButton(name)
            option.toggled.connect(self._sync)
            self.patterns[pattern] = option
            layout.addWidget(option)

        self.bench_heading = _text("")
        layout.addWidget(self.bench_heading)
        self.bench_layout = layout
        self.live_position = layout.count()
        self.live_panel = QWidget()
        recorder_layout = QVBoxLayout(self.live_panel)
        recorder_layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.live_panel)
        self.live = QCheckBox("Send real markers with the configured recorder", self.bench_controls)
        self.live.setEnabled(bool(self._recording))
        self.live.setVisible(bool(self._recording))
        self.live.setToolTip(self._recording)
        recorder_layout.addWidget(self.live)
        if self._port_selector is not None:
            recorder_layout.addWidget(self._port_selector)
            self._port_selector.hide()
            self.live.toggled.connect(self._port_selector.setVisible)
        self.output_hint = _text("")
        recorder_layout.addWidget(self.output_hint)

        self.adjust_pulse = QCheckBox("Pulse settings")
        layout.addWidget(self.adjust_pulse)
        self.pulse_options = QWidget()
        self.pulse_options.hide()
        layout.addWidget(self.pulse_options)
        self.adjust_pulse.toggled.connect(self.pulse_options.setVisible)
        form = QHBoxLayout(self.pulse_options)
        form.setContentsMargins(0, 0, 0, 0)
        self.pulse = _number(2, 1)
        label = QLabel("Frames")
        label.setBuddy(self.pulse)
        form.addWidget(label)
        form.addWidget(self.pulse)
        self.inverted = QCheckBox("Dark pulse on light")
        self.condition = QCheckBox("Include condition start")
        self.inverted.setToolTip("A dark pulse at frame zero cannot be distinguished from warm-up.")
        form.addWidget(self.inverted)
        form.addWidget(self.condition)
        form.addStretch()
        self.show_notes = QCheckBox("Add equipment notes")
        layout.addWidget(self.show_notes)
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
        layout.addWidget(details)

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
        if self.guide:
            self.guide.display.setCurrentIndex(index)
        if not initial:
            self._native_display = ""
            self._setup_changed()
            if self.guide and self.guided:
                self.guide.displays_changed()

    def _setup_changed(self) -> None:
        self._request_id += 1
        self._checked_display = False
        self._calibration_hint = ""
        if self.session.calibration:
            self.analysis.apply_calibration(None)
        if self.sender() is self.display:
            self._native_display = ""
        self._sync()

    def _reset(self) -> None:
        self.channel.clear()
        self.preview_mode.setCurrentIndex(0)
        self.edge.setCurrentIndex(0)
        for field, value in (
            (self.width_px, 80),
            (self.height_px, 80),
            (self.offset_px, 0),
            (self.black, 0),
            (self.white, 255),
        ):
            field.setValue(value)

    def _forget_calibration(self) -> None:
        self._checked_display = False
        self._calibration_hint = ""
        self._sync()

    def _analysis_busy(self, busy: bool) -> None:
        self._analyzing = busy
        self._sync()

    def _sync(self) -> None:
        active = self.tabs.currentIndex()
        busy = (
            self._job is not None
            or self._analyzing
            or self._fullscreen is not None
            or self._calibrating is not None
            or (self.guide is not None and self.guide.job is not None)
        )
        self.calibrate.setVisible(active == 0 and self.preview_mode.currentData() == "auto")
        self.calibrate.setEnabled(not busy)
        self.next_step.setVisible(active == 0 and self._checked_display and not self._blocker)
        self.next_step.setEnabled(not busy)
        self.sequence_hint.setText(
            "Built-in images · 6 per second · every fifth is an oddball."
            if self.protocol.currentData()
            else "Use the timing and images in your saved experiment."
        )
        self.tabs.setEnabled(not busy)
        self.close_button.setEnabled(not busy or self._cancel is not None)
        self.close_button.setText("Stop preview" if self._cancel else "Close")
        self.preview.setVisible(active == 0)
        self.review.setVisible(active == 1 and not self._blocker)
        ready = self.analysis.report_ready
        self.analysis.analyze.setVisible(active == 2 and not ready)
        for button in (
            self.analysis.open_report,
            self.analysis.open_output,
            self.analysis.export_report,
        ):
            button.setVisible(active == 2 and ready)

        pattern = self._pattern()
        oddball = pattern == "oddball"
        pulses = pattern in {"oddball", "stimulus"}
        self.adjust_pulse.setVisible(pulses)
        if not pulses:
            self.adjust_pulse.setChecked(False)
        self.pulse.setEnabled(pulses)
        self.condition.setVisible(oddball)
        self.condition.setEnabled(oddball)
        if not oddball:
            self.condition.setChecked(False)
        self.inverted.setVisible(oddball)
        self.inverted.setEnabled(oddball and not self.condition.isChecked())
        if not oddball or self.condition.isChecked():
            self.inverted.setChecked(False)
        pulse = f"{self.pulse.value()}-frame " + (
            "dark pulse" if self.inverted.isChecked() else "pulse"
        )
        if self.condition.isChecked():
            pulse += " including condition start"
        self.adjust_pulse.setText(f"Pulse settings · {pulse}")
        self.output_hint.setText(
            "Real markers ON · " + self._recording
            if self.live.isChecked()
            else (
                "Software only · Check the box above to measure light against triggers."
                if self._recording
                else "Software only · Exit Test Mode and configure a recorder for triggers."
            )
        )
        if self.guided and self._recording:
            self.output_hint.setText("Check the box to enable markers for this test only.")
        pending = ""
        if self.live.isChecked():
            prompt = "Start a new timed recording."
            doc = self._document
            if doc is not None and doc.companion_required:
                pending = doc.companion_blocker()
                prompt = (
                    "Start a new recording and select it in Companion. " + pending
                    if pending
                    else "Companion · " + doc.companion.result[1]
                )
            if (
                isinstance(self._port_selector, BioSemiPortSelector)
                and not self._port_selector.port
            ):
                pending = "Choose the USB trigger port shown in Device Manager."
                prompt = pending
            self.output_hint.setText(f"Real markers ON · {self._recording}\n{prompt}")
        self.bench_heading.setText(
            f"One session · {self.width_px.value()} × {self.height_px.value()} px"
            f" · {self.edge.currentText()} edge · {self.offset_px.value()} px inset"
        )
        if pattern == "waveform":
            self.bench_heading.setText(
                "Use an analog light recording with triggers. Digital switches cannot measure it."
            )
        self.review.setEnabled(not busy and not pending and not self._blocker and pattern != "off")
        self._update_diagram(busy)
        self.guided_button.setEnabled(not busy)
        if self.guide and self.guided:
            self.guide.sync(busy, pending)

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
        self.calibrate.setEnabled(False)
        self.preview.setText(
            "Repeat 10-second check" if self._checked_display else "Start 10-second check"
        )
        try:
            settings = self._settings(preview=True)
            if isinstance(screen, QScreen):
                patch_rect(size, settings)
            if not native and not isinstance(screen, QScreen):
                raise ValueError("Choose a connected display for detector setup.")
        except ValueError as exc:
            self.location.setText(
                "Check patch settings"
                if native or isinstance(screen, QScreen)
                else "No display selected"
            )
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
        position = f"{settings.width_px} × {settings.height_px} px · {settings.edge} edge"
        if settings.offset_px:
            position += f" · {settings.offset_px} px inset"
        if (settings.black, settings.white) != (0, 255):
            position += f" · levels {settings.black}–{settings.white}"
        self.location.setText(position + (" (illustration)" if native else ""))
        self.diagram.setAccessibleDescription(self.location.text())
        signal = {
            "auto": "black, white, then slow changes",
            "black": "a steady black patch",
            "white": "a steady white patch",
            "slow": "one change per second",
        }[self.preview_mode.currentData()]
        if self._checked_display:
            hint = (
                f"Check finished. Verify {signal} on your detector.\n"
                "Studio only displayed the patch."
            )
        else:
            hint = (
                f"Place the sensor on the outlined spot. Look for {signal}.\n"
                "Esc stops the check. No triggers are sent."
            )
        if self.preview_mode.currentData() == "auto":
            if self._checked_display:
                hint = "Check finished. Close the recording and choose Calibrate from file."
            else:
                hint = (
                    "Cover the outlined spot. Start a separate recording, then run the check. "
                    "Esc stops it. No triggers are sent."
                )
            if self._calibration_hint:
                hint = self._calibration_hint
        self.setup_hint.setText(hint)
        self.preview.setEnabled(not busy)
        self.calibrate.setEnabled(not busy)

    def _pattern(self) -> MarkerPattern:
        return next((key for key, option in self.patterns.items() if option.isChecked()), "off")

    def _settings(self, *, preview: bool = False) -> OpticalSettings:
        return OpticalSettings(
            pattern="off" if preview else self._pattern(),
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

    def _continue(self) -> None:
        if self._pattern() == "off":
            self.patterns["oddball"].setChecked(True)
        self.tabs.setCurrentIndex(1)

    def _calibrate(self) -> None:
        if self._calibrating:
            return
        name, _ = QFileDialog.getOpenFileName(
            self,
            "Select the finished 10-second check",
            "",
            "Detector recording (*.bdf *.BDF *.csv *.CSV)",
        )
        if not name:
            return
        self.analysis.apply_calibration(None)
        self._checked_display = False
        self._calibration_hint = "Checking the recorded signal…"
        job = BackgroundTask(
            parent_widget=self,
            callback=partial(
                calibrate,
                Path(name),
                channel=self.channel.text().strip() or None,
            ),
        )
        self._calibrating = job
        job.succeeded.connect(self._calibrated)
        job.failed.connect(self._calibration_failed)
        job.finished.connect(self._calibration_finished)
        self._sync()
        try:
            job.start()
        except Exception as exc:
            self._calibration_failed(exc)
            self._calibration_finished()

    def _calibration_failed(self, error: object) -> None:
        self._calibration_hint = f"Check the recording and try again. {error}"

    def _calibrated(self, result: Calibration) -> None:
        self._calibration_hint = result.message
        if result.ok:
            self.analysis.apply_calibration(result)
            self.session.patch = self._settings(preview=True)
            self.session.display = self._display_name()
            self.session.calibrated_screen = (
                self.session.display if isinstance(self.display.currentData(), QScreen) else ""
            )
            self._checked_display = True
            self._calibration_hint += " Settings applied. Choose Next to run the test."

    def _calibration_finished(self) -> None:
        self._calibrating = None
        self._sync()

    def _display_name(self) -> str:
        screen = self.display.currentData()
        return screen.name() if isinstance(screen, QScreen) else self._native_display

    def _preview(self) -> None:
        if not self.preview.isEnabled():
            return
        try:
            self._setup_changed()
            settings = self._settings(preview=True)
            mode = self.preview_mode.currentData()
            screen = self.display.currentData()
            if screen == "native":
                request_id = self._request_id

                def start(name: str | None) -> None:
                    if self._request_id == request_id:
                        self._preview_on(settings, mode, name)

                choose_experiment_display(self, start)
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
        self._checked_display = result == QDialog.DialogCode.Accepted and not message
        self._sync()
        if self.guide and self.guided:
            self.guide.preview_finished(self._checked_display)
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
        self._checked_display = False
        self._native_display = name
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
        self._job.succeeded.connect(self._preview_completed)
        self._job.failed.connect(self._failed)
        self._job.finished.connect(self._finished)
        self._sync()
        try:
            self._job.start()
        except Exception as error:
            self._finished()
            self._failed(error)

    @Slot(object)
    def _preview_completed(self, completed: bool) -> None:
        self._checked_display = completed and self._cancel is not None and not self._cancel.is_set()

    def _finished(self) -> None:
        self._job = self._cancel = None
        if self.guide and self.guided:
            self.guide.preview_finished(self._checked_display)
        self._sync()

    def reject(self) -> None:
        if self.guide and self.guide.job is not None:
            return
        if self._fullscreen:
            self._fullscreen.reject()
        elif self._cancel:
            self._cancel.set()
        elif not self._analyzing and self._job is None and self._calibrating is None:
            self._request_id += 1
            super().reject()

    def _guide_ready(self) -> bool:
        return bool(
            self.guide
            and self.guide.step == 5
            and not self.guide.simulation
            and self.guide.calibration
            and self.guide.calibration.ok
            and self.guide.calibration is self.session.calibration
            and self.session.check_file
            and self.live.isChecked()
            and self._pattern() == "oddball"
            and self.protocol.currentData() in (12, 120)
        )

    def _choose(self) -> None:
        if not self.review.isEnabled():
            return
        if self.guided and not self._guide_ready():
            return
        software_only = not self.live.isChecked()
        try:
            settings = self._settings()
        except ValueError as error:
            self._failed(error)
            return
        finally:
            for option in self.patterns.values():
                if option.isChecked():
                    option.setAutoExclusive(False)
                    option.setChecked(False)
                    option.setAutoExclusive(True)
            self.live.setChecked(False)
        notes = {
            k: v.text().strip()
            for k, v in self.notes.items()
            if self.show_notes.isChecked() and v.text().strip()
        }

        self._request_id += 1
        request_id = self._request_id
        cycles = self.protocol.currentData()

        def selected(name: str | None) -> None:
            if name and self._request_id == request_id:
                check_windows_refresh(self, lambda: submit(name), display_device_name=name)

        def submit(name: str) -> None:
            if self._request_id != request_id:
                return
            self._request_id += 1
            if self.guided and (
                not self.guide
                or self.guide.step != 5
                or self.guide.simulation
                or self.guide.duration.currentData() != cycles
                or self.session.calibration is None
                or self.session.calibration is not self.guide.calibration
            ):
                self._failed(ValueError("The setup changed. Repeat the detector check."))
                return
            if not software_only and self._document:
                blocker = self._document.companion_blocker()
                if blocker:
                    self._failed(ValueError(blocker))
                    return
            display = self.session.display
            monitor = selected_windows_monitor(self)
            if self.session.calibration and monitor and monitor.device_name == name:
                screen = self.display.currentData()
                if isinstance(screen, QScreen):
                    try:
                        if windows_monitor_screen(monitor) is not screen:
                            self._failed(ValueError("Choose the display you calibrated."))
                            return
                    except RuntimeError as exc:
                        self._failed(exc)
                        return
            if (
                self.session.calibration
                and display
                and display.casefold() != name.casefold()
                and display.upper().startswith("\\\\.\\DISPLAY")
            ):
                self._failed(
                    ValueError(
                        "Choose the display you calibrated or repeat setup on the new display."
                    )
                )
                return
            self.session.cycles = cycles
            hz = None
            if cycles and monitor and monitor.mode and monitor.device_name == name:
                hz = approved_refresh_for_native_mode(native_windows_mode(monitor.mode))
                if hz is None:
                    self._failed(
                        ValueError(
                            "Choose a fixed Windows refresh rate supported by Studio "
                            f"({approved_monitor_refresh_rates_text()}) and try again."
                        )
                    )
                    return
            self.session.guided = self.guided
            self.accept()
            if cycles is None:
                self._review(settings, notes, name, software_only)
            else:
                self._review(
                    settings, notes, name, software_only, standard_cycles=cycles, standard_hz=hz
                )

        choose_experiment_display(self, selected)
