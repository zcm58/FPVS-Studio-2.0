"""Offline evidence selection for the Photodiode Test dialog."""

from __future__ import annotations

import json
import math
from functools import partial
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.paths import filesystem_path
from fpvs_studio.gui import folder_actions
from fpvs_studio.gui.bench_session import BenchSession
from fpvs_studio.gui.components import TextRole, mark_primary_action, mark_text_role
from fpvs_studio.gui.window_helpers import _coerce_exception, _show_error_dialog
from fpvs_studio.gui.workers import BackgroundTask
from fpvs_studio.tools.detector_calibration import Calibration
from fpvs_studio.tools.timing_review import guidance, history_path


def _result(path: Path) -> tuple[Path, str]:
    """Read the small summary on the worker. Never load the raw recording into Qt."""
    summary = json.loads((path.parent / "summary.json").read_text(encoding="utf-8"))
    runs = summary["runs"]
    count = len(runs)
    scope = str(summary["evidence"]).capitalize()
    if count != 1:
        return path, f"{scope}  ·  {count} runs  ·  See report for individual results."
    run = runs[0]
    qc = run["software"]
    parts = [f"Display  ·  {qc['valid_count']} / {qc['expected_count']} intervals"]
    if qc["long_count"] is not None:
        parts[0] += f"  ·  {qc['long_count']} long"
    if "receiver" in run:
        rx = run["receiver"]
        stats = rx["delay_ms"]
        if stats["n"]:
            parts.append(f"Light delay  ·  {stats['n']} pairs, mean {stats['mean']:.3f} ms")
        else:
            parts.append(f"{rx['matched_edge_count']} / {rx['expected_edge_count']} edges")
        if stats["sd"] is not None:
            parts[-1] += f"  ·  Jitter (SD) {stats['sd']:.3f} ms"
        if rx["unmatched_edge_count"] or rx["extra_edge_count"]:
            parts.append(f"{rx['unmatched_edge_count']} missing · {rx['extra_edge_count']} extra")
    if "waveform" in run:
        wave = run["waveform"]
        parts.append(f"Light {wave['measured_hz']:.3f} Hz · target {wave['planned_hz']:.3f} Hz")
        parts.append(f"Distortion {wave['thd_pct']:.2f}%")
    comparison = summary.get("comparison", {}).get("runs", [])
    if len(comparison) > 1:
        parts.append(f"{len(comparison)} comparable runs")
    if run.get("warnings") or run.get("state") != "completed":
        parts.append("Review warnings")
    return path, "\n".join([scope, *parts]) + "\n\n" + " ".join(guidance(run)[:2])


def _analyze(source: Path, **options: Any) -> tuple[Path, str]:
    from fpvs_studio.tools.timing_analysis import analyze_timing

    return _result(analyze_timing(source, history=history_path(), **options))


def _label(role: TextRole) -> QLabel:
    label = QLabel()
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    mark_text_role(label, role)
    return label


def _field(
    grid: QGridLayout, row: int, col: int, text: str, widget: QWidget, span: int = 1
) -> tuple[QLabel, QWidget]:
    label = QLabel(text)
    label.setBuddy(widget)
    grid.addWidget(label, row, col)
    grid.addWidget(widget, row, col + 1, 1, span)
    return label, widget


class AnalysisPanel(QWidget):
    """Collect explicit input choices. The enclosing dialog owns the busy state."""

    busy_changed = Signal(bool)
    report_changed = Signal()
    calibration_cleared = Signal()

    def __init__(
        self,
        parent: QWidget,
        last_folder: Path | None,
        last_state: str | None = None,
        *,
        session: BenchSession | None = None,
        locate_recording: bool = True,
    ) -> None:
        super().__init__(parent)
        self.session = session or BenchSession()
        self._comparisons: tuple[Path, ...] = ()
        self._job: BackgroundTask | None = None
        self._report: Path | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        self.grid = QGridLayout()
        self.grid.setColumnStretch(1, 1)
        layout.addLayout(self.grid)
        self.source = self._path(self.grid, 0, "Studio folder", "Bench run or detailed export")
        self.bdf = self._path(
            self.grid, 1, "Recording", "Optional BDF, CSV or JSON mapping", file=True
        )
        self.bdf.setClearButtonEnabled(True)
        self.mapping_hint = _label("supporting")
        layout.addWidget(self.mapping_hint)
        self.status = _label("body")
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status.setAccessibleName("Analysis result")
        layout.addWidget(self.status)
        self.advanced = QCheckBox("Advanced settings")
        layout.addWidget(self.advanced)
        self.options = self._advanced_options()
        self.options.hide()
        self.advanced.toggled.connect(self.options.setVisible)
        layout.addWidget(self.options)
        layout.addStretch()
        self.export_report = QPushButton("Export PDF")
        self.export_report.setToolTip(
            "Save a validation PDF, tables and available draft methods beside this report."
        )
        self.export_report.clicked.connect(self._export)
        self.open_output = QPushButton("Show folder")
        self.open_output.clicked.connect(self._open_folder)
        self.open_report = QPushButton("Open report")
        mark_primary_action(self.open_report)
        self.open_report.clicked.connect(self._open_report)
        self.analyze = QPushButton("Analyze")
        mark_primary_action(self.analyze)
        self.analyze.clicked.connect(self._start)
        self.analyze_again.clicked.connect(self._start)
        for edit in (
            self.source,
            self.bdf,
            self.output,
            self.run_id,
            self.start_sample,
            self.stop_sample,
            self.code_mask,
            self.detector_mask,
            self.cutoff,
            self.channel,
        ):
            edit.textChanged.connect(self._changed)
        self.threshold.valueChanged.connect(self._changed)
        self.active_low.toggled.connect(self._changed)
        self._changed()
        if self.session.calibration:
            self.apply_calibration(self.session.calibration)
        if last_folder is not None:
            self._select_latest(last_folder, last_state)
            if (
                locate_recording
                and last_folder == self.session.result_folder
                and self.session.companion_file
            ):
                QTimer.singleShot(0, self, self._locate)

    def _select_latest(self, folder: Path, state: str | None) -> None:
        self.source.setText(str(folder))
        if not state:
            summary = "Latest bench run."
        elif state in {"completed", "incomplete"}:
            summary = f"Bench run {state}."
        else:
            summary = f"Bench run incomplete ({state})."
        report = folder / "analysis" / "report.html"
        try:
            available = filesystem_path(report).is_file()
        except OSError:
            available = False
        if available:
            instruction = "Add a recording to compare light and triggers."
            if folder == self.session.result_folder:
                instruction = (
                    "Stop saving, then select the timed recording and choose Analyze."
                    if self.session.live
                    else "To compare light and triggers, repeat with Send real markers checked."
                )
            self._set_result(report, f"{summary} Software timing only. {instruction}")
        else:
            self._set_result(
                None, f"{summary} Report unavailable. Check the folder and click Analyze."
            )

    @property
    def report_ready(self) -> bool:
        return self._report is not None

    def _advanced_options(self) -> QWidget:
        options = QWidget()
        grid = QGridLayout(options)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.run_id = QLineEdit()
        self.run_id.setPlaceholderText("Optional for a single run")
        self._run_fields = _field(grid, 0, 0, "Run ID", self.run_id, 3)
        self.start_sample, self.stop_sample = QLineEdit(), QLineEdit()
        for box in (self.start_sample, self.stop_sample):
            box.setMaxLength(18)
        self.start_sample.setPlaceholderText("0")
        self.stop_sample.setPlaceholderText("End of file")
        self._sample_fields = (
            *_field(grid, 1, 0, "First sample", self.start_sample),
            *_field(grid, 1, 2, "Stop (exclusive)", self.stop_sample),
        )
        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(1.01, 1000.0)
        self.threshold.setSingleStep(0.1)
        self.threshold.setValue(1.5)
        self.threshold.setSuffix(" × T")
        self.threshold.setToolTip("Flag intervals longer than this multiple of the frame period.")
        _field(grid, 2, 0, "Long interval", self.threshold)
        self.active_low = QCheckBox("Active-low detector")
        self.active_low.setChecked(True)
        grid.addWidget(self.active_low, 2, 2, 1, 2)
        self.code_mask, self.detector_mask = QLineEdit("0x00FF"), QLineEdit("0x0400")
        self._detector_fields = (
            self.active_low,
            *_field(grid, 3, 0, "Code mask", self.code_mask),
            *_field(grid, 3, 2, "Detector mask", self.detector_mask),
        )
        self.cutoff = QLineEdit()
        self.cutoff.setPlaceholderText("In recorded units")
        self.channel = QLineEdit()
        self.channel.setPlaceholderText("Blank for Status")
        self._channel_fields = _field(grid, 4, 2, "BDF channel", self.channel)
        self._cutoff_fields = _field(grid, 4, 0, "Analog cutoff", self.cutoff)
        destination = QGridLayout()
        destination.setColumnStretch(1, 1)
        grid.addLayout(destination, 5, 0, 1, 4)
        self.output = self._path(destination, 0, "Save under", "Automatic · new folder per report")
        self.output.setClearButtonEnabled(True)
        self.analyze_again = QPushButton("Analyze again")
        grid.addWidget(self.analyze_again, 6, 2, 1, 2, Qt.AlignmentFlag.AlignRight)
        self.preset = QPushButton("BioSemi · Input 11")
        self.preset.setToolTip("Codes on inputs 1–8, detector on input 11, active low")
        self.preset.clicked.connect(self._reset_detector)
        grid.addWidget(self.preset, 6, 0, 1, 2)
        self.compare = QPushButton("Compare other runs…")
        self.compare.clicked.connect(self._compare)
        grid.addWidget(self.compare, 7, 0, 1, 2)
        self.shared = QPushButton("Recording folder…")
        self.shared.clicked.connect(self._shared)
        grid.addWidget(self.shared, 7, 2, 1, 2)
        self.shared.setVisible(bool(self.session.companion_file))
        return options

    def _reset_detector(self) -> None:
        self.apply_calibration(None)
        self.calibration_cleared.emit()

    def apply_calibration(self, result: Calibration | None) -> None:
        self.session.calibration = None
        self.active_low.setChecked(bool(result.active_low) if result else True)
        self.code_mask.setText("0x00FF")
        self.detector_mask.setText(
            f"0x{result.detector_mask:04X}" if result and result.detector_mask else "0x0400"
        )
        self.channel.setText(result.channel if result and result.channel else "")
        self.cutoff.setText(
            str(result.detector_threshold)
            if result and result.detector_threshold is not None
            else ""
        )
        self.session.calibration = result
        self._changed()

    def _compare(self) -> None:
        if self._comparisons:
            self._comparisons = ()
            self.compare.setText("Compare other runs…")
            self._changed()
            return
        names, _ = QFileDialog.getOpenFileNames(
            self, "Choose other standard test results", "", "Timing summaries (summary.json)"
        )
        if names:
            self._comparisons = tuple(Path(name) for name in names)
            self.compare.setText(f"Compare {len(names)} files · Clear")
            self._changed()

    def _shared(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Folder containing Companion recordings")
        if folder:
            self.session.recording_folder = Path(folder)
            self._locate()

    def _locate(self) -> None:
        if (
            self._job
            or not self.session.companion_file
            or self.session.result_folder != Path(self.source.text())
        ):
            return
        job = BackgroundTask(parent_widget=self, callback=self.session.find_recording)
        self._run_job(job, self._located)

    def _located(self, path: Path | None) -> None:
        if path is not None:
            self.bdf.setText(str(path))
            self.mapping_hint.setText(
                "Companion found a match. Stop saving and confirm this file before Analyze."
            )
        else:
            self.status.setText(
                "Close and browse to the recording, or set its folder under Advanced settings."
            )

    def _export(self) -> None:
        if self._job or not self._report:
            return
        from fpvs_studio.tools.timing_export import export_validation

        job = BackgroundTask(parent_widget=self, callback=partial(export_validation, self._report))
        self._run_job(job, self._exported)

    def _exported(self, path: Path) -> None:
        self.status.setText(f"Export saved in {path.parent}")
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            folder_actions.open_folder(path.parent)

    def _path(
        self, grid: QGridLayout, row: int, label: str, placeholder: str, *, file: bool = False
    ) -> QLineEdit:
        field = QLineEdit()
        field.setPlaceholderText(placeholder)
        field.textChanged.connect(field.setToolTip)
        _field(grid, row, 0, label, field)
        browse = QPushButton("Browse…")
        browse.setAccessibleName(f"Choose {label}")
        grid.addWidget(browse, row, 2)

        def choose() -> None:
            if file:
                path, _ = QFileDialog.getOpenFileName(
                    self,
                    label,
                    "",
                    "Timing files (*.bdf *.BDF *.csv *.CSV *.json *.JSON)",
                )
            else:
                path = QFileDialog.getExistingDirectory(self, label)
            if path:
                field.setText(path)

        browse.clicked.connect(choose)
        return field

    def _buttons(self) -> None:
        idle = self._job is None
        self.analyze.setEnabled(bool(self.source.text().strip()) and idle)
        self.analyze_again.setVisible(self.report_ready and idle)
        self.export_report.setEnabled(self.report_ready and idle)
        self.open_output.setEnabled(self.report_ready and idle)
        self.open_report.setEnabled(self.report_ready and idle)

    def _set_result(self, report: Path | None, message: str) -> None:
        changed = self._report != report
        self._report = report
        self.status.setText(message)
        self.status.setToolTip(str(report) if report else "")
        self.status.setVisible(bool(message))
        self.mapping_hint.setVisible(not message)
        self._buttons()
        if changed:
            self.report_changed.emit()

    def _changed(self) -> None:
        if self.session.calibration and self.sender() in (
            self.active_low, self.detector_mask, self.channel, self.cutoff, self.code_mask
        ):
            self.session.calibration = None
            self.calibration_cleared.emit()
        selected = self.bdf.text().strip().lower()
        mapped = selected.endswith(".json")
        csv = selected.endswith(".csv")
        analog_bdf = selected.endswith(".bdf") and bool(self.channel.text().strip())
        for fields, relevant in (
            (self._run_fields, not mapped),
            (self._sample_fields, bool(selected) and not mapped),
            (self._detector_fields, bool(selected)),
            (self._cutoff_fields, csv or mapped or analog_bdf),
            (self._channel_fields, selected.endswith(".bdf") or mapped),
        ):
            for field in fields:
                field.setVisible(relevant)
                field.setEnabled(relevant)
        # Retain edits across analyses, but make reused overrides explicit.
        custom = (
            self.output.text().strip()
            or self.threshold.value() != 1.5
            or (not mapped and self.run_id.text().strip())
            or (selected and not mapped and (self.start_sample.text() or self.stop_sample.text()))
            or self._comparisons
            or analog_bdf
            or ((csv or mapped) and self.cutoff.text().strip())
            or (
                selected
                and (
                    not self.active_low.isChecked()
                    or self.code_mask.text() != "0x00FF"
                    or self.detector_mask.text() != "0x0400"
                )
            )
        )
        self.advanced.setText(
            "Advanced settings · Custom values in use" if custom else "Advanced settings"
        )
        if custom and not self.session.calibration and self.sender() in (self.source, self.bdf):
            self.advanced.setChecked(True)
        if self.session.calibration:
            hint = self.session.calibration.message + " Choose the separate timed recording."
        elif csv:
            hint = "For analog CSV data, enter the detector cutoff in Advanced settings."
        elif mapped:
            hint = "The mapping supplies the run IDs and sample ranges."
        elif selected:
            hint = "For a shared recording, set the run ID and sample range in Advanced settings."
        else:
            hint = "Add a recording to compare light and triggers. Leave blank for software timing."
        self.mapping_hint.setText(hint)
        self.mapping_hint.setToolTip(
            "Use one row per sample with sample,hz,code,light or sample,hz,status. "
            "For analog readings use sample,hz,code,detector."
            if csv
            else ""
        )
        self._set_result(None, "")

    def _open_folder(self) -> None:
        if self._report and not folder_actions.open_folder(self._report.parent):
            self._failed(ValueError(f"Open the report manually at {self._report}."))

    def _open_report(self) -> None:
        if self._report and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._report))):
            self._failed(ValueError(f"Open the report manually at {self._report}."))

    def _parameters(self) -> dict[str, Any]:
        selected = self.bdf.text().strip()
        mapping = Path(selected) if selected.lower().endswith(".json") else None
        bdf = None if mapping or not selected else Path(selected)
        first = self.start_sample.text().strip() if bdf else ""
        stop = self.stop_sample.text().strip() if bdf else ""
        if (first and not first.isdecimal()) or (stop and not stop.isdecimal()):
            raise ValueError("Sample boundaries must be nonnegative integers.")
        if stop and int(stop) <= int(first or "0"):
            raise ValueError("Stop must be greater than the first sample.")
        output = self.output.text().strip()
        params: dict[str, Any] = dict(
            bdf=bdf,
            mapping=mapping,
            output=Path(output) / "timing-analysis" if output else None,
            run_id=(self.run_id.text().strip() or None) if not mapping else None,
            start_sample=int(first or "0"),
            stop_sample=int(stop) if stop else None,
            threshold=self.threshold.value(),
            active_low=self.active_low.isChecked(),
        )
        if selected:
            try:
                params["code_mask"] = int(self.code_mask.text().strip(), 0)
                params["detector_mask"] = int(self.detector_mask.text().strip(), 0)
            except ValueError as exc:
                raise ValueError("Enter mask integers such as 0x00FF and 0x0400.") from exc
        if self.cutoff.isEnabled() and self.cutoff.text().strip():
            try:
                value = float(self.cutoff.text())
                if not math.isfinite(value):
                    raise ValueError
            except ValueError as exc:
                raise ValueError("Enter a finite numeric detector cutoff.") from exc
            params["detector_threshold"] = value
        if self.channel.isEnabled() and self.channel.text().strip():
            params["channel"] = self.channel.text().strip()
        calibration = self.session.calibration
        if (
            calibration
            and calibration.dark_level is not None
            and calibration.channel == params.get("channel")
            and calibration.detector_threshold == params.get("detector_threshold")
            and calibration.active_low == params["active_low"]
        ):
            params.update(dark_level=calibration.dark_level, white_level=calibration.white_level)
        if self._comparisons:
            params["comparisons"] = self._comparisons
        return params

    def _start(self) -> None:
        if self._job is not None or not self.analyze.isEnabled():
            return
        try:
            params = self._parameters()
        except ValueError as exc:
            self.advanced.setChecked(True)
            self._set_result(None, str(exc))
            self._failed(exc)
            return
        job = BackgroundTask(
            parent_widget=self,
            callback=partial(_analyze, Path(self.source.text().strip()), **params),
        )
        self._set_result(None, "Analyzing timing…")
        self._run_job(job, self._saved)

    def _run_job(self, job: BackgroundTask, done: Any) -> None:
        self._job = job
        self._buttons()
        self.busy_changed.emit(True)
        job.succeeded.connect(done)
        job.failed.connect(self._failed)
        job.finished.connect(self._finished)
        try:
            job.start()
        except Exception as error:
            self._finished()
            self._failed(error)

    def _failed(self, error: object) -> None:
        _show_error_dialog(self, "Analyze timing", _coerce_exception(error))

    def _saved(self, result: tuple[Path, str]) -> None:
        self.advanced.setChecked(False)
        self._set_result(*result)

    def _finished(self) -> None:
        self._job = None
        self.busy_changed.emit(False)
        self._buttons()
        if self._report is None and self.status.text() == "Analyzing timing…":
            self.status.setText("Analysis failed. Check the inputs and retry.")
