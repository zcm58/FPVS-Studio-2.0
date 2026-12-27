"""Transient optical setup and offline timing analysis for Diagnostics."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from pathlib import Path
from threading import Event
from typing import Literal

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.optical_marker import OpticalSettings
from fpvs_studio.gui import folder_actions
from fpvs_studio.gui.components import (
    DialogHeader,
    apply_dialog_theme,
    mark_primary_action,
    mark_text_role,
)
from fpvs_studio.gui.monitor_selection_dialog import choose_experiment_display
from fpvs_studio.gui.refresh_recommendation_dialog import check_windows_refresh
from fpvs_studio.gui.window_helpers import _coerce_exception, _show_error_dialog
from fpvs_studio.gui.workers import BackgroundTask, ProgressTask

PreviewMode = Literal["black", "white", "slow"]


def _field(
    grid: QGridLayout, row: int, name: str, field: QWidget, *, column: int = 0, span: int = 1,
) -> None:
    label = QLabel(name)
    mark_text_role(label, "body")
    label.setBuddy(field)
    grid.addWidget(label, row, column)
    grid.addWidget(field, row, column + 1, 1, span)


def _number(value: int, minimum: int = 0, maximum: int = 16384) -> QSpinBox:
    box = QSpinBox()
    box.setRange(minimum, maximum)
    box.setValue(value)
    return box


class _TimingDialog(QDialog):
    """Own one asynchronous action, including any native preview cleanup."""

    def __init__(self, parent: QWidget, title: str, subtitle: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(620, 460)
        self.resize(680, 520)
        self._job: BackgroundTask | ProgressTask | None = None
        self._cancel: Event | None = None
        self.content = QVBoxLayout(self)
        self.content.setContentsMargins(20, 16, 20, 16)
        self.content.addWidget(DialogHeader(title, subtitle, parent=self))
        self.panel = QWidget(self)
        self.content.addWidget(self.panel, 1)
        self.buttons = QHBoxLayout()
        self.buttons.addStretch()
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        self.buttons.addWidget(self.close_button)
        self.content.addLayout(self.buttons)

    def _start(self, job: BackgroundTask | ProgressTask) -> None:
        self._job = job
        self.panel.setEnabled(False)
        self.close_button.setEnabled(self._cancel is not None)
        job.failed.connect(self._failed)
        job.finished.connect(self._finished)
        try:
            job.start()
        except Exception as error:
            self._finished()
            self._failed(error)

    def _failed(self, error: object) -> None:
        _show_error_dialog(self, self.windowTitle(), _coerce_exception(error))

    def _finished(self) -> None:
        self._job = self._cancel = None
        self.panel.setEnabled(True)
        self.close_button.setEnabled(True)

    def reject(self) -> None:
        if self._job is None:
            super().reject()
        elif self._cancel is not None:
            self._cancel.set()


class TimingValidationDialog(_TimingDialog):
    """One-shot configuration. No connection to authoring or saved preferences."""

    def __init__(
        self, parent: QWidget, review: Callable[[OpticalSettings, dict[str, str], str], None],
    ) -> None:
        super().__init__(
            parent, "Timing validation (bench only)",
            "No participant. Preview without sending triggers or review one image session. "
            "Each preview lasts 10 seconds. Esc stops it.",
        )
        self._review = review
        layout = QVBoxLayout(self.panel)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        marker = QWidget()
        self.tabs.addTab(marker, "Optical marker")
        grid = QGridLayout(marker)
        self.pattern = QComboBox()
        for caption, key in (
            ("Off", "off"), ("Oddball onset", "oddball"),
            ("Every stimulus onset", "stimulus"), ("Frame alternation", "alternation"),
        ):
            self.pattern.addItem(caption, key)
        _field(grid, 0, "Pattern", self.pattern, span=3)
        self.width_px, self.height_px = _number(80, 1), _number(80, 1)
        self.edge = QComboBox()
        for edge in ("right", "left", "top", "bottom"):
            self.edge.addItem(edge.title(), edge)
        self.offset_px = _number(0)
        self.black, self.white = _number(0, 0, 255), _number(255, 0, 255)
        self.pulse = _number(2, 1)
        _field(grid, 1, "Width (px)", self.width_px)
        _field(grid, 1, "Height (px)", self.height_px, column=2)
        _field(grid, 2, "Edge", self.edge)
        _field(grid, 2, "Inset (px)", self.offset_px, column=2)
        _field(grid, 3, "Black (0–255)", self.black)
        _field(grid, 3, "White (0–255)", self.white, column=2)
        _field(grid, 4, "Pulse (frames)", self.pulse)
        self.inverted = QCheckBox("Dark pulse on light")
        self.condition = QCheckBox("Include condition start")
        self.inverted.setToolTip(
            "Dark pulses require oddball onsets without a condition-start pulse."
        )
        self.condition.setToolTip(
            "Include the first frame only if the compiled trigger maps unambiguously."
        )
        grid.addWidget(self.inverted, 4, 2, 1, 2)
        grid.addWidget(self.condition, 5, 0, 1, 4)
        notes = QWidget()
        self.tabs.addTab(notes, "Equipment notes (optional)")
        form = QGridLayout(notes)
        self.notes: dict[str, QLineEdit] = {}
        for row, (name, key) in enumerate((
            ("Monitor model", "monitor"), ("Connection", "connection"),
            ("GPU", "gpu"), ("Variable refresh", "variable_refresh"),
            ("Sensor threshold", "sensor_threshold"), ("BDF sampling", "bdf_sampling"),
        )):
            entry = QLineEdit()
            entry.setMaxLength(128)
            self.notes[key] = entry
            _field(form, row, name, entry)
        notice = QLabel("Equipment details only. Omit names and participant information.")
        notice.setWordWrap(True)
        mark_text_role(notice, "supporting")
        form.addWidget(notice, 6, 0, 1, 2)
        self.preview_mode = QComboBox()
        self.preview_mode.setAccessibleName("Detector setup")
        self.preview_mode.addItem("Steady black", "black")
        self.preview_mode.addItem("Steady white", "white")
        self.preview_mode.addItem("Slow alternation", "slow")
        self.preview = QPushButton("Preview…")
        self.preview.clicked.connect(self._preview)
        self.buttons.insertWidget(0, self.preview_mode)
        self.buttons.insertWidget(1, self.preview)
        self.review = QPushButton("Review launch…")
        mark_primary_action(self.review)
        self.buttons.addWidget(self.review)
        self.review.clicked.connect(self._choose)
        self.pattern.currentIndexChanged.connect(self._sync)
        self.condition.toggled.connect(self._sync)
        self._sync()
        apply_dialog_theme(self)

    def _sync(self) -> None:
        pattern = self.pattern.currentData()
        self.condition.setEnabled(pattern == "oddball")
        if pattern != "oddball":
            self.condition.setChecked(False)
        self.inverted.setEnabled(pattern == "oddball" and not self.condition.isChecked())
        if not self.inverted.isEnabled():
            self.inverted.setChecked(False)
        self.pulse.setEnabled(pattern in {"oddball", "stimulus"})
        self.review.setEnabled(self._job is None and pattern != "off")
        self.preview.setEnabled(self._job is None)
        self.preview_mode.setEnabled(self._job is None)

    def _finished(self) -> None:
        super()._finished()
        self._sync()

    def _settings(self, *, preview: bool = False) -> OpticalSettings:
        return OpticalSettings(
            pattern="off" if preview else self.pattern.currentData(),
            width_px=self.width_px.value(), height_px=self.height_px.value(),
            edge=self.edge.currentData(),
            offset_px=self.offset_px.value(), black=self.black.value(), white=self.white.value(),
            pulse_frames=self.pulse.value() if self.pulse.isEnabled() and not preview else 2,
            include_condition_start=(
                not preview and self.condition.isEnabled() and self.condition.isChecked()
            ),
            inverted=not preview and self.inverted.isEnabled() and self.inverted.isChecked(),
        )

    def _preview(self) -> None:
        if self._job is not None:
            return
        try:
            settings = self._settings(preview=True)
        except ValueError as error:
            self._failed(error)
            return
        mode = self.preview_mode.currentData()
        choose_experiment_display(self, partial(self._preview_on, settings, mode))

    def _preview_on(
        self, settings: OpticalSettings, mode: PreviewMode, name: str | None,
    ) -> None:
        from fpvs_studio.engines.optical_marker import preview_marker

        if not name or self._job is not None:
            return
        self._cancel = Event()
        self.review.setEnabled(False)
        self.preview.setEnabled(False)
        self.preview_mode.setEnabled(False)
        self._start(ProgressTask(
            parent_widget=self, label="Previewing the optical marker…",
            window_title="Detector setup", persistent_thread=True,
            callback=partial(
                preview_marker, settings, mode, display_device_name=name, cancel=self._cancel,
            ),
            cancel_callback=self._cancel.set,
        ))

    def _choose(self) -> None:
        if self._job is not None or not self.review.isEnabled():
            return
        try:
            settings = self._settings()
        except ValueError as error:
            self._failed(error)
            return
        finally:
            # Even a cancelled display selection consumes this one-shot request.
            self.pattern.setCurrentIndex(0)
        notes = {k: v.text().strip() for k, v in self.notes.items() if v.text().strip()}

        def selected(name: str | None) -> None:
            if name:
                check_windows_refresh(
                    self, lambda: submit(name), display_device_name=name,
                )

        def submit(name: str) -> None:
            self.accept()
            self._review(settings, notes, name)

        choose_experiment_display(self, selected)


class AnalyzeTimingDialog(_TimingDialog):
    """Analyze finalized files without preparing or launching a session."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(
            parent, "Analyze timing",
            "Choose a bench folder or detailed Studio logs. Add a BDF or JSON run mapping "
            "for recorded timing. For a shared BDF, specify a run ID and sample range.",
        )
        self.grid = QGridLayout(self.panel)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.source = self._path(0, "Studio folder")
        self.bdf = self._path(1, "BDF or mapping", file=True)
        self.bdf.setPlaceholderText("Leave blank for software-only results")
        self.output = self._path(2, "Save under")
        self.output.setPlaceholderText("Automatic or choose a parent folder")
        self.run_id = QLineEdit()
        self.run_id.setPlaceholderText("Run ID from the export (optional)")
        _field(self.grid, 3, "Run ID", self.run_id, span=3)
        self.start_sample, self.stop_sample = QLineEdit(), QLineEdit()
        self.start_sample.setMaxLength(18)
        self.stop_sample.setMaxLength(18)
        self.start_sample.setPlaceholderText("0")
        self.stop_sample.setPlaceholderText("End of file")
        _field(self.grid, 4, "First sample", self.start_sample)
        _field(self.grid, 4, "Stop (exclusive)", self.stop_sample, column=2)
        self.active_low = QCheckBox("Active-low detector")
        self.active_low.setChecked(True)
        self.grid.addWidget(self.active_low, 5, 2, 1, 2)
        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(1.01, 1000.0)
        self.threshold.setSingleStep(0.1)
        self.threshold.setValue(1.5)
        _field(self.grid, 5, "Threshold (× T)", self.threshold)
        self.status = QLineEdit()
        self.status.setReadOnly(True)
        self.status.setAccessibleName("Report status")
        self.status.setPlaceholderText("A new report is created for each analysis.")
        self.grid.addWidget(self.status, 6, 0, 1, 4)
        self.open_output = QPushButton("Show report folder")
        self.open_output.clicked.connect(self._open_report)
        self.open_output.setEnabled(False)
        self.buttons.insertWidget(0, self.open_output)
        self.analyze = QPushButton("Analyze")
        mark_primary_action(self.analyze)
        self.analyze.clicked.connect(self._analyze)
        self.buttons.addWidget(self.analyze)
        self._report: Path | None = None
        self.source.textChanged.connect(self._sync)
        self.bdf.textChanged.connect(self._sync)
        self._sync()
        apply_dialog_theme(self)

    def _path(self, row: int, label: str, *, file: bool = False) -> QLineEdit:
        field = QLineEdit()
        field.textChanged.connect(field.setToolTip)
        _field(self.grid, row, label, field, span=2)
        browse = QPushButton("Browse…")
        browse.setAccessibleName(f"Choose {label}")
        self.grid.addWidget(browse, row, 3)

        def choose() -> None:
            if file:
                path, _ = QFileDialog.getOpenFileName(
                    self, label, "", "BioSemi (*.bdf *.BDF);;Run mapping (*.json *.JSON)",
                )
            else:
                path = QFileDialog.getExistingDirectory(self, label)
            if path:
                field.setText(path)

        browse.clicked.connect(choose)
        return field

    def _sync(self) -> None:
        selected = self.bdf.text().strip()
        mapped = selected.lower().endswith(".json")
        self.active_low.setEnabled(bool(selected))
        self.run_id.setEnabled(not mapped)
        self.start_sample.setEnabled(bool(selected) and not mapped)
        self.stop_sample.setEnabled(bool(selected) and not mapped)
        self.analyze.setEnabled(bool(self.source.text().strip()) and self._job is None)

    def _open_report(self) -> None:
        if self._report and not folder_actions.open_folder(self._report.parent):
            self._failed(ValueError(f"Open the report manually at {self._report}."))

    def _analyze(self) -> None:
        if self._job is not None or not self.analyze.isEnabled():
            return
        from fpvs_studio.tools.timing_analysis import analyze_timing

        selected = self.bdf.text().strip()
        mapping = Path(selected) if selected.lower().endswith(".json") else None
        bdf = None if mapping or not selected else Path(selected)
        first = self.start_sample.text().strip() if bdf else ""
        stop = self.stop_sample.text().strip() if bdf else ""
        if (first and not first.isdecimal()) or (stop and not stop.isdecimal()):
            self._failed(ValueError("Sample boundaries must be nonnegative integers."))
            return
        output = self.output.text().strip()
        job = BackgroundTask(
            parent_widget=self,
            callback=partial(
                analyze_timing, Path(self.source.text().strip()),
                bdf=bdf, mapping=mapping,
                output=Path(output) / "timing-analysis" if output else None,
                run_id=(self.run_id.text().strip() or None) if not mapping else None,
                start_sample=int(first or "0"), stop_sample=int(stop) if stop else None,
                threshold=self.threshold.value(), active_low=self.active_low.isChecked(),
            ),
        )
        self._report = None
        self.analyze.setEnabled(False)
        self.open_output.setEnabled(False)
        self.status.setText("Analyzing timing…")
        self.status.setToolTip("")
        job.succeeded.connect(self._saved)
        self._start(job)

    def _saved(self, report: Path) -> None:
        self._report = report
        self.status.setText(str(report))
        self.status.setToolTip(str(report))

    def _finished(self) -> None:
        super()._finished()
        self._sync()
        self.open_output.setEnabled(self._report is not None)
        if self._report is None:
            self.status.setText("Analysis failed. Check the inputs and retry.")
