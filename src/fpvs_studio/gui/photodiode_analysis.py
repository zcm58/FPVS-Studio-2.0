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

from fpvs_studio.core.paths import filesystem_path
from fpvs_studio.gui import folder_actions
from fpvs_studio.gui.components import TextRole, mark_primary_action, mark_text_role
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

    def __init__(
        self, parent: QWidget, last_folder: Path | None, last_state: str | None = None
    ) -> None:
        super().__init__(parent)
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
        ):
            edit.textChanged.connect(self._changed)
        self.threshold.valueChanged.connect(self._changed)
        self.active_low.toggled.connect(self._changed)
        self._changed()
        if last_folder is not None:
            self._select_latest(last_folder, last_state)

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
            self._set_result(
                report,
                f"{summary} Software timing only. Add a recording to compare light and triggers.",
            )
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
        self.cutoff.setPlaceholderText("Analog CSV only, in recorded units")
        self._cutoff_fields = _field(grid, 4, 0, "Analog cutoff", self.cutoff, 3)
        destination = QGridLayout()
        destination.setColumnStretch(1, 1)
        grid.addLayout(destination, 5, 0, 1, 4)
        self.output = self._path(destination, 0, "Save under", "Automatic · new folder per report")
        self.output.setClearButtonEnabled(True)
        self.analyze_again = QPushButton("Analyze again")
        grid.addWidget(self.analyze_again, 6, 2, 1, 2, Qt.AlignmentFlag.AlignRight)
        return options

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
        selected = self.bdf.text().strip().lower()
        mapped = selected.endswith(".json")
        csv = selected.endswith(".csv")
        for fields, relevant in (
            (self._run_fields, not mapped),
            (self._sample_fields, bool(selected) and not mapped),
            (self._detector_fields, bool(selected)),
            (self._cutoff_fields, csv or mapped),
        ):
            for field in fields:
                field.setVisible(relevant)
                field.setEnabled(relevant)
        # Retain edits across analyses, but make reused overrides explicit.
        custom = (
            self.output.text().strip() or self.threshold.value() != 1.5
            or (not mapped and self.run_id.text().strip())
            or (selected and not mapped and (self.start_sample.text() or self.stop_sample.text()))
            or ((csv or mapped) and self.cutoff.text().strip())
            or (selected and (
                not self.active_low.isChecked() or self.code_mask.text() != "0x00FF"
                or self.detector_mask.text() != "0x0400"
            ))
        )
        self.advanced.setText(
            "Advanced settings · Custom values in use" if custom else "Advanced settings"
        )
        if custom and self.sender() in (self.source, self.bdf):
            self.advanced.setChecked(True)
        if csv:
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
        self._job = job
        self._set_result(None, "Analyzing timing…")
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
        self.advanced.setChecked(False)
        self._set_result(*result)

    def _finished(self) -> None:
        self._job = None
        self.busy_changed.emit(False)
        self._buttons()
        if self._report is None:
            self.status.setText("Analysis failed. Check the inputs and retry.")
