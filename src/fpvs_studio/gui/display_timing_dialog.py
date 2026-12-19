"""Researcher-only, transient Windows display measurement."""

from __future__ import annotations

from functools import partial
from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.gui.components import (
    ActionFeedbackButton,
    DialogHeader,
    StatusBadgeLabel,
    apply_dialog_theme,
    mark_primary_action,
    mark_text_role,
)
from fpvs_studio.gui.monitor_selection_dialog import _monitor_label, selected_windows_monitor
from fpvs_studio.gui.workers import BackgroundTask, ProgressTask
from fpvs_studio.runtime.display_diagnostics import (
    JITTER_LIMIT_MS,
    DisplayReport,
    check_display,
    export_display_csv,
)
from fpvs_studio.runtime.windows_display import WindowsMonitor, query_windows_monitor_choices


def _vsync_detail(report: DisplayReport) -> str:
    interval = report.sample.swap_interval
    swap = "Driver interval unavailable" if interval is None else f"Driver interval {interval}"
    evidence = f"{report.measured_hz:.3f} Hz measured · {report.mode.hz:.3f} Hz nominal"
    signal = report.mode.signal_refresh_hz
    if signal is not None and abs(signal - report.mode.hz) > 0.001:
        evidence += f" · {signal:.3f} Hz signal"
    if not report.sample.wait_blanking or report.sample.vsync_requested is False:
        return f"{evidence}\n{swap} · Vertical sync request missing."
    if report.vsync == "Check VSync":
        return f"{evidence}\n{swap} · Check vertical sync in graphics settings."
    if report.sample.vsync_requested is None:
        return f"{evidence}\n{swap} · Sync request unknown."
    return f"{evidence}\n{swap} · VSync requested"


def _variable_detail(report: DisplayReport) -> str:
    source = report.driver.source
    if report.driver.permitted is None:
        driver = f"{source} setting unknown"
    elif report.driver.permitted:
        driver = f"{source} allowed"
    else:
        driver = f"{source} disabled"
    details = f"Windows dynamic refresh {report.windows_drr.lower()} · {driver}"
    if report.mode.dynamic_refresh_enabled:
        return details + "\nChoose a fixed rate in Windows Advanced display."
    if report.driver.permitted is not False:
        if source.startswith("NVIDIA"):
            return details + "\nCheck G-SYNC in NVIDIA Control Panel and on the monitor."
        if source.startswith("AMD"):
            return details + "\nCheck FreeSync in AMD Software and on the monitor."
        return details + "\nCheck G-SYNC or FreeSync in the driver and monitor."
    if not report.mode.dynamic_refresh_known:
        return details + "\nConfirm a fixed rate in Windows Advanced display."
    return details


def _stability_detail(report: DisplayReport) -> str:
    details = (
        f"{len(report.frames)} intervals · {report.jitter_ms:.3f} ms jitter (SD) · "
        f"{report.drift_ms:+.2f} ms drift\n"
        f"{report.short_count} short · {report.late_count} late · "
        f"{report.estimated_misses} estimated missed refreshes"
    )
    if report.late_count or report.short_count:
        return details + "\nClose other graphics applications and repeat the check."
    if report.jitter_ms > JITTER_LIMIT_MS:
        return details + f"\nJitter exceeded {JITTER_LIMIT_MS:g} ms. Retry with other apps closed."
    if abs(report.drift_ms) > report.expected_ms:
        return details + "\nTiming drift exceeded one refresh period."
    return details


class DisplayTimingDialog(QDialog):
    """Inspect one monitor without modifying the next participant launch."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Display Timing")
        self.setObjectName("display_timing_dialog")
        self.setMinimumSize(620, 460)
        self.resize(680, 500)
        self._job: BackgroundTask | ProgressTask | None = None
        self._cancel: Event | None = None
        self._report: DisplayReport | None = None
        previous = selected_windows_monitor(parent)
        self._preferred = previous.device_name if previous else None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(DialogHeader(
            "Display timing",
            "A steady gray screen covers the selected display for about five seconds. "
            "Press Esc to stop.", parent=self,
        ))
        picker = QHBoxLayout()
        self.monitors = QComboBox(self)
        self.monitors.setAccessibleName("Display to check")
        self.monitors.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.monitors.currentIndexChanged.connect(self._selection_changed)
        self.refresh = QPushButton("Refresh list", self)
        self.refresh.clicked.connect(self._discover)
        picker.addWidget(self.monitors, 1)
        picker.addWidget(self.refresh)
        layout.addLayout(picker)

        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(2)
        self.states: list[StatusBadgeLabel] = []
        self.details: list[QLabel] = []
        for index, name in enumerate(("Vertical sync", "Variable refresh", "Frame stability")):
            label = QLabel(name, self)
            mark_text_role(label, "subsectionTitle")
            state = StatusBadgeLabel(parent=self, inline=True)
            state.setWordWrap(False)
            state.setAccessibleName(name)
            detail = QLabel(self)
            detail.setWordWrap(True)
            detail.setTextFormat(Qt.TextFormat.PlainText)
            detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            mark_text_role(detail, "body")
            grid.addWidget(label, index * 3, 0, 2, 1, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(state, index * 3, 1)
            grid.addWidget(detail, index * 3 + 1, 1)
            grid.setRowMinimumHeight(index * 3 + 2, 8)
            grid.setRowStretch(index * 3 + 2, 1 if index < 2 else 3)
            self.states.append(state)
            self.details.append(detail)
        self.details[0].setToolTip(
            "A driver interval of 1 requests one display refresh per flip. "
            "Consistent timing also requires a stable measured rate."
        )
        self.details[1].setToolTip(
            "Windows dynamic refresh and driver adaptive sync are separate settings. "
            "An allowed setting does not establish whether the monitor used it."
        )
        self.details[2].setToolTip(
            "Jitter is the standard deviation of frame intervals. Positive drift means "
            "the sample ran long. Short intervals are below half a refresh period, "
            "and late intervals exceed one and a half periods."
        )
        layout.addLayout(grid, 1)
        self.note = QLabel(self)
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        mark_text_role(self.note, "supporting")
        layout.addWidget(self.note)

        actions = QHBoxLayout()
        self.export = ActionFeedbackButton("Export CSV…", "CSV saved", self)
        self._saved_csv = False
        self.export.clicked.connect(self._choose_export)
        self.dismiss = QPushButton("Close", self)
        self.dismiss.clicked.connect(self.reject)
        self.run = QPushButton("Run check", self)
        self.run.clicked.connect(self._measure)
        mark_primary_action(self.run)
        for button in (self.refresh, self.export, self.dismiss, self.run):
            button.setAutoDefault(False)
        actions.addWidget(self.export)
        actions.addStretch(1)
        actions.addWidget(self.dismiss)
        actions.addWidget(self.run)
        layout.addLayout(actions)
        apply_dialog_theme(self)
        self._discover()

    def _sync_controls(self) -> None:
        idle = self._job is None
        selected = self.monitors.currentData()
        self.monitors.setEnabled(idle and self.monitors.count() > 0)
        self.refresh.setEnabled(idle)
        self.run.setEnabled(idle and selected is not None and selected.mode is not None)
        self.export.setEnabled(idle and self._report is not None)
        self.dismiss.setEnabled(idle)
        self.run.setText("Run again" if self._report else "Run check")

    def _clear(self) -> None:
        self._report = None
        self.export.reset_confirmation()
        self.note.setToolTip("")
        for state in self.states:
            state.hide()
        for label, text in zip(self.details, (
            "Compare driver settings with the measured refresh rate.",
            "Check Windows and the graphics driver for adaptive refresh.",
            "Measure jitter, drift and missed refreshes.",
        ), strict=True):
            label.setText(text)
        self._sync_controls()

    def _discover(self) -> None:
        if self._job is not None:
            return
        self.monitors.clear()
        self.monitors.setToolTip("")
        self.monitors.setPlaceholderText("Finding connected displays…")
        self._clear()
        self.note.clear()
        task = BackgroundTask(parent_widget=self, callback=query_windows_monitor_choices)
        task.succeeded.connect(self._found)
        task.failed.connect(self._discovery_failed)
        self._start(task)

    def _found(self, monitors: tuple[WindowsMonitor, ...]) -> None:
        if not monitors:
            self._discovery_failed(None)
            return
        self.monitors.setPlaceholderText("Choose a connected display")
        preferred = self._preferred
        chosen = -1
        self.monitors.blockSignals(True)
        try:
            for index, monitor in enumerate(monitors):
                self.monitors.addItem(_monitor_label(monitor, index), monitor)
                self.monitors.setItemData(
                    index, monitor.device_name, Qt.ItemDataRole.ToolTipRole,
                )
                if (
                    monitor.device_name.casefold() == preferred.casefold()
                    if preferred else monitor.primary
                ):
                    chosen = index
            self.monitors.setCurrentIndex(chosen)
        finally:
            self.monitors.blockSignals(False)
        self._selection_changed()

    def _discovery_failed(self, error: object) -> None:
        self.monitors.setPlaceholderText("No display available")
        self.note.setText("Check the monitor connection and refresh the list.")
        self.note.setToolTip(str(error or ""))

    def _selection_changed(self) -> None:
        self._clear()
        selected = self.monitors.currentData()
        if selected is None:
            self.note.setText("The previous display is unavailable. Select a connected display.")
            return
        self._preferred = selected.device_name
        self.monitors.setToolTip(selected.device_name)
        if selected.mode is None:
            self.note.setText(
                "Refresh rate unavailable. Check Windows display settings, then refresh the list."
            )
        else:
            self.note.setText("Results stay in this window unless you export a CSV.")

    def _measure(self) -> None:
        if self._job is not None or not self.run.isEnabled():
            return
        self._clear()
        self._cancel = Event()
        task = ProgressTask(
            parent_widget=self, label="Preparing the display check…",
            callback=partial(check_display, self.monitors.currentData(), self._cancel),
            window_title="Display Timing", persistent_thread=True, cancel_callback=self._cancel.set,
        )
        self.note.setText("Checking the display…")
        task.succeeded.connect(self._measured)
        task.failed.connect(self._measure_failed)
        self._start(task)

    def _measured(self, report: DisplayReport | None) -> None:
        if report is None:
            self.note.setText("Check stopped. No measurements were saved.")
            return
        self._report = report
        results = (
            (report.vsync, report.vsync == "Consistent", _vsync_detail(report)),
            (report.variable_refresh, report.variable_refresh == "Disabled in settings",
             _variable_detail(report)),
            ("Stable" if report.stable else "Review timing", report.stable,
             _stability_detail(report)),
        )
        for state, label, (status, good, text) in zip(
            self.states, self.details, results, strict=True,
        ):
            state.set_state("ready" if good else "warning", status)
            state.show()
            label.setText(text)
        self._show_scope(report)

    def _show_scope(self, report: DisplayReport) -> None:
        time = report.started_utc.astimezone().strftime("%H:%M:%S")
        self.note.setText(
            f"Checked at {time} · This test cannot verify active VRR or physical screen onset."
        )

    def _measure_failed(self, error: object) -> None:
        reason = str(error).strip()
        self.note.setText(
            reason if isinstance(error, (ValueError, RuntimeError)) and 0 < len(reason) <= 150
            else "Display check failed. Check the monitor connection and graphics settings, "
            "then refresh the list and retry."
        )
        self.note.setToolTip(str(error))

    def _choose_export(self) -> None:
        if self._job is not None or self._report is None:
            return
        dialog = QFileDialog(self, "Export Display Timing", "", "CSV files (*.csv)")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix("csv")
        stamp = self._report.started_utc.astimezone().strftime("%Y%m%d-%H%M%S")
        dialog.selectFile(f"display-timing-{stamp}.csv")
        dialog.fileSelected.connect(self._save)
        dialog.finished.connect(dialog.deleteLater)
        dialog.open()

    def _save(self, filename: str) -> None:
        if not filename or self._report is None or self._job is not None:
            return
        if Path(filename).suffix.lower() != ".csv":
            self.note.setText("Choose a file ending in .csv to export the measurements.")
            return
        self.export.reset_confirmation()
        self.note.setText("Saving measurements…")
        task = BackgroundTask(
            parent_widget=self, callback=partial(export_display_csv, Path(filename), self._report),
        )
        task.succeeded.connect(self._saved)
        task.failed.connect(self._save_failed)
        self._start(task)

    def _saved(self) -> None:
        self._saved_csv = True
        if self._report is not None:
            self._show_scope(self._report)
        self.note.setToolTip("")

    def _save_failed(self, error: object) -> None:
        self.note.setText("Could not save the CSV. Close it in Excel or choose another folder.")
        self.note.setToolTip(str(error))

    def _start(self, task: BackgroundTask | ProgressTask) -> None:
        self._job = task
        self._sync_controls()
        task.finished.connect(self._finished)
        task.start()

    def _finished(self) -> None:
        if self._cancel is not None and self._cancel.is_set():
            self._clear()
            self.note.setText("Check stopped. No measurements were saved.")
        self._job = self._cancel = None
        self._sync_controls()
        if self._saved_csv:
            self._saved_csv = False
            self.export.confirm()

    def reject(self) -> None:
        if self._job is None:
            super().reject()
        elif self._cancel is not None:
            self._cancel.set()
