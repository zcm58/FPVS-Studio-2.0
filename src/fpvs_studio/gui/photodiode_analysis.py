"""Offline evidence selection for the Photodiode Test dialog."""

from __future__ import annotations

import json
import math
from functools import partial
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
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

from fpvs_studio.gui import folder_actions
from fpvs_studio.gui.components import mark_primary_action, mark_text_role
from fpvs_studio.gui.window_helpers import _coerce_exception, _show_error_dialog
from fpvs_studio.gui.workers import BackgroundTask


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
    parts = [scope, f"{qc['valid_count']} / {qc['expected_count']} intervals"]
    if qc["long_count"] is not None:
        parts.append(f"{qc['long_count']} long")
    if "receiver" in run:
        rx = run["receiver"]
        stats = rx["delay_ms"]
        if stats["n"]:
            parts.append(f"{stats['n']} pairs, mean {stats['mean']:.3f} ms")
        else:
            parts.append(f"{rx['matched_edge_count']} / {rx['expected_edge_count']} edges")
    if run.get("warnings") or run.get("state") != "completed":
        parts.append("Review warnings")
    return path, "  ·  ".join(parts)


def _analyze(source: Path, **options: Any) -> tuple[Path, str]:
    from fpvs_studio.tools.timing_analysis import analyze_timing

    return _result(analyze_timing(source, **options))


def _label(text: str, *, heading: bool = False) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    mark_text_role(label, "subsectionTitle" if heading else "supporting")
    return label


def _field(
    grid: QGridLayout, row: int, col: int, text: str, widget: QWidget, span: int = 1
) -> None:
    label = QLabel(text)
    label.setBuddy(widget)
    grid.addWidget(label, row, col)
    grid.addWidget(widget, row, col + 1, 1, span)


class AnalysisPanel(QWidget):
    """Collect explicit input choices. The enclosing dialog owns the busy state."""

    busy_changed = Signal(bool)

    def __init__(self, parent: QWidget, last_folder: Path | None) -> None:
        super().__init__(parent)
        self._job: BackgroundTask | None = None
        self._report: Path | None = None
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(_label("Timing evidence", heading=True))
        layout.addWidget(
            _label(
                "Select a timing folder for software results. Add a recording from the same "
                "bench run to compare light and trigger samples."
            )
        )
        self.grid = QGridLayout()
        self.grid.setColumnStretch(1, 1)
        layout.addLayout(self.grid)
        self.source = self._path(0, "Studio folder", "Bench or detailed Studio export")
        self.bdf = self._path(1, "Recording", "Optional BDF, sample CSV or JSON mapping", file=True)
        self.output = self._path(2, "Save under", "Automatic · each report gets a new folder")
        self.mapping_hint = _label("")
        layout.addWidget(self.mapping_hint)
        self.advanced = QCheckBox("Sample range, detector and timing settings")
        layout.addWidget(self.advanced)
        self.options = QWidget()
        self.options.hide()
        self.advanced.toggled.connect(self.options.setVisible)
        layout.addWidget(self.options)
        grid = QGridLayout(self.options)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.run_id = QLineEdit()
        self.run_id.setPlaceholderText("Exact run ID for a shared recording")
        _field(grid, 0, 0, "Run ID", self.run_id, 3)
        self.start_sample, self.stop_sample = QLineEdit(), QLineEdit()
        for box in (self.start_sample, self.stop_sample):
            box.setMaxLength(18)
        self.start_sample.setPlaceholderText("0")
        self.stop_sample.setPlaceholderText("End of file")
        _field(grid, 1, 0, "First sample", self.start_sample)
        _field(grid, 1, 2, "Stop (exclusive)", self.stop_sample)
        self.active_low = QCheckBox("Active-low detector")
        self.active_low.setChecked(True)
        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(1.01, 1000.0)
        self.threshold.setSingleStep(0.1)
        self.threshold.setValue(1.5)
        self.threshold.setSuffix(" × T")
        _field(grid, 2, 0, "Long interval", self.threshold)
        grid.addWidget(self.active_low, 2, 2, 1, 2)
        self.code_mask, self.detector_mask = QLineEdit("0x00FF"), QLineEdit("0x0400")
        _field(grid, 3, 0, "Code mask", self.code_mask)
        _field(grid, 3, 2, "Detector mask", self.detector_mask)
        self.cutoff = QLineEdit()
        self.cutoff.setPlaceholderText("Analog CSV only, in recorded units")
        _field(grid, 4, 0, "Analog cutoff", self.cutoff, 3)
        self.status = _label("")
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status.setAccessibleName("Analysis result")
        layout.addWidget(self.status)
        layout.addStretch()
        self.open_output = QPushButton("Show folder")
        self.open_output.clicked.connect(self._open_folder)
        self.open_report = QPushButton("Open report")
        self.open_report.clicked.connect(self._open_report)
        self.analyze = QPushButton("Analyze")
        mark_primary_action(self.analyze)
        self.analyze.clicked.connect(self._start)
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
        ):
            edit.textChanged.connect(self._changed)
        self.threshold.valueChanged.connect(self._changed)
        self.active_low.toggled.connect(self._changed)
        self._changed()
        if last_folder is not None:
            self.source.setText(str(last_folder))
            self._report = last_folder / "analysis" / "report.html"
            self.status.setText("Last bench session selected. Its software report is ready.")
            self.status.setToolTip(str(self._report))
            self._buttons()

    def _path(self, row: int, label: str, placeholder: str, *, file: bool = False) -> QLineEdit:
        field = QLineEdit()
        field.setPlaceholderText(placeholder)
        field.textChanged.connect(field.setToolTip)
        _field(self.grid, row, 0, label, field)
        browse = QPushButton("Browse…")
        browse.setAccessibleName(f"Choose {label}")
        self.grid.addWidget(browse, row, 2)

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
        self.analyze.setEnabled(bool(self.source.text().strip()) and self._job is None)
        self.open_output.setEnabled(self._report is not None)
        self.open_report.setEnabled(self._report is not None)

    def _changed(self) -> None:
        self._report = None
        self.status.clear()
        self.status.setToolTip("")
        selected = self.bdf.text().strip().lower()
        mapped = selected.endswith(".json")
        self.active_low.setEnabled(bool(selected))
        self.run_id.setEnabled(not mapped)
        self.start_sample.setEnabled(bool(selected) and not mapped)
        self.stop_sample.setEnabled(bool(selected) and not mapped)
        self.cutoff.setEnabled(selected.endswith(".csv") or mapped)
        for mask in (self.detector_mask, self.code_mask):
            mask.setEnabled(bool(selected))
        if selected.endswith(".csv"):
            hint = (
                "Use one row per sample with sample,hz,code,light or sample,hz,status. "
                "For sample,hz,code,detector, enter the analog cutoff below."
            )
        elif mapped:
            hint = "The mapping supplies run IDs and non-overlapping sample ranges."
        elif selected:
            hint = "For a shared file, enter the run ID and sample range below."
        else:
            hint = "No recording selected. Only Studio flip timing will be analyzed."
        self.mapping_hint.setText(hint)
        self._buttons()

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
        return params

    def _start(self) -> None:
        if self._job is not None or not self.analyze.isEnabled():
            return
        try:
            params = self._parameters()
        except ValueError as exc:
            self.advanced.setChecked(True)
            self._failed(exc)
            return
        job = BackgroundTask(
            parent_widget=self,
            callback=partial(_analyze, Path(self.source.text().strip()), **params),
        )
        self._job = job
        self._report = None
        self._buttons()
        self.status.setText("Analyzing timing…")
        self.status.setToolTip("")
        self.busy_changed.emit(True)
        job.succeeded.connect(self._saved)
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
        self._report, message = result
        self.status.setText(message)
        self.status.setToolTip(str(self._report))

    def _finished(self) -> None:
        self._job = None
        self.busy_changed.emit(False)
        self._buttons()
        if self._report is None:
            self.status.setText("Analysis failed. Check the inputs and retry.")
