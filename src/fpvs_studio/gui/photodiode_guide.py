"""The default, linear photodiode walkthrough. Manual tools remain a separate view."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.recording_hardware import recording_hardware_definitions
from fpvs_studio.gui import folder_actions
from fpvs_studio.gui.components import mark_primary_action, mark_text_role
from fpvs_studio.gui.guided_recording import (
    GuidedResult,
    practice_check,
    practice_result,
    recorded_result,
)
from fpvs_studio.gui.photodiode_graphics import CalibrationPlot, SetupIllustration
from fpvs_studio.gui.photodiode_limits import LabLimitsDialog, load_limits
from fpvs_studio.gui.workers import BackgroundTask
from fpvs_studio.tools.detector_calibration import Calibration, calibrate
from fpvs_studio.tools.timing_criteria import ASSESSMENT_COLORS

if TYPE_CHECKING:
    from fpvs_studio.gui.timing_dialog import PhotodiodeTestDialog

_TITLES = (
    "Choose your recorder",
    "Connect and position the sensor",
    "Record the 10-second check",
    "Check the detector signal",
    "Run the timing test",
    "Review the results",
)
_FILES = "Detector recordings (*.bdf *.BDF *.csv *.CSV)"
_CSV = "Synchronized samples (*.csv *.CSV)"
_CSV_HELP = (
    "Export a CSV with one row per sample and columns sample,hz,code,detector "
    "or sample,hz,code,light or sample,hz,status."
)


def _label(text: str = "", *, title: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    mark_text_role(widget, "subsectionTitle" if title else "body")
    return widget


def _page(stack: QStackedWidget) -> QVBoxLayout:
    page = QWidget()
    body = QVBoxLayout(page)
    body.setContentsMargins(4, 4, 12, 4)
    body.setSpacing(10)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidget(page)
    stack.addWidget(scroll)
    return body


class PhotodiodeGuide(QWidget):
    """No direct access to presentation or marker devices. Reuse the reviewed launch."""

    def __init__(self, host: PhotodiodeTestDialog, *, results: bool) -> None:
        super().__init__(host)
        self.host = host
        self.session = host.session
        self.job: BackgroundTask | None = None
        self.step = 1
        self.calibration: Calibration | None = host.run_calibration if results else None
        self._sample: Calibration | None = None
        self.result: GuidedResult | None = None
        self.recording: Path | None = None
        self._limits: LabLimitsDialog | None = None
        document = host._document
        self.backend = (
            str(document.recording_configuration["recording_backend"]) if document else "serial"
        )
        self.biosemi = self.backend in {"serial", "biosemi_active_three"}
        self.file_filter = _FILES if self.biosemi else _CSV
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.heading = _label(title=True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 6)
        self.progress.setAccessibleName("Photodiode walkthrough")
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.pages = QStackedWidget()
        self.status = _label()
        self.status.setAccessibleName("What to do next")
        for widget in (self.heading, self.progress, self.pages, self.status):
            layout.addWidget(widget, 1 if widget is self.pages else 0)
        self._recorder_page()
        self._placement_page()
        capture = _page(self.pages)
        self.capture = _label()
        capture.addWidget(self.capture)
        capture.addWidget(
            _label("2 seconds black   ·   2 seconds white   ·   6 slow changes", title=True)
        )
        self.capture_note = _label()
        capture.addWidget(self.capture_note)
        capture.addStretch()
        check = _page(self.pages)
        self.check_hint = _label()
        check.addWidget(self.check_hint)
        self.choose_channel = QCheckBox("Advanced settings")
        self.channel = QLineEdit()
        self.channel.setPlaceholderText("Automatic detection")
        self.channel.setAccessibleName("Detector channel")
        self.channel_settings = QWidget()
        channel_layout = QVBoxLayout(self.channel_settings)
        channel_layout.setContentsMargins(0, 0, 0, 0)
        channel_layout.addWidget(_label("BDF only · Enter a sensor label such as Erg1 or Status."))
        channel_layout.addWidget(self.channel)
        self.channel_settings.hide()
        self.choose_channel.toggled.connect(self.channel_settings.setVisible)
        check.addWidget(self.choose_channel)
        check.addWidget(self.channel_settings)
        self.retry = QPushButton("Record a new check")
        self.retry.clicked.connect(lambda: self._go(3))
        check.addWidget(self.retry, 0, Qt.AlignmentFlag.AlignLeft)
        check.addStretch()
        timed = _page(self.pages)
        self.signal = _label()
        timed.addWidget(self.signal)
        self.plot = CalibrationPlot()
        timed.addWidget(self.plot, 1)
        self.duration = QComboBox()
        self.duration.setAccessibleName("Timing test")
        self.duration.addItem("Practice · 10 seconds · 12 oddballs", 12)
        self.duration.addItem("Validation · 100 seconds · 120 oddballs", 120)
        self.duration.setCurrentIndex(int(self.session.cycles == 120))
        timed.addWidget(self.duration)
        self.run_hint = _label()
        timed.addWidget(self.run_hint)
        self.live_slot = QVBoxLayout()
        timed.addLayout(self.live_slot)
        self._results_page()
        footer = QHBoxLayout()
        self.back = QPushButton("Back")
        self.back.clicked.connect(self._back)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(host.reject)
        self.next = QPushButton()
        mark_primary_action(self.next)
        self.next.clicked.connect(self._advance)
        footer.addWidget(self.back)
        footer.addStretch()
        footer.addWidget(self.close_button)
        footer.addWidget(self.next)
        layout.addLayout(footer)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.system.currentIndexChanged.connect(self._recorder_changed)
        host.analysis.bdf.textChanged.connect(self._suggest)
        self._recorder_changed()
        if results:
            self.system.setCurrentIndex(0)
            self._go(6)
        else:
            self._go(1)

    def _recorder_page(self) -> None:
        start = _page(self.pages)
        start.addWidget(
            _label(
                "Test the computer and display used for your experiment. "
                "Use a bench setup with no participant or electrodes attached."
            )
        )
        self.system = QComboBox()
        self.system.setAccessibleName("Recording system")
        configured = next(
            (
                item.label
                for item in recording_hardware_definitions()
                if item.recording_backend == self.backend
            ),
            "Configured recorder",
        )
        self.system.addItem(
            configured + " · configured recorder"
            if self.host._recording
            else "Check a connected detector",
            False,
        )
        self.system.addItem("Simulation · no equipment needed", True)
        self.system.setCurrentIndex(int(not self.host._recording or bool(self.host._blocker)))
        start.addWidget(self.system)
        self.description = _label()
        start.addWidget(self.description)
        start.addStretch()
        self.advanced = QCheckBox("Advanced settings")
        start.addWidget(self.advanced)
        controls = QWidget()
        row = QHBoxLayout(controls)
        row.setContentsMargins(0, 0, 0, 0)
        self.manual = QPushButton("Manual tools…")
        self.manual.setToolTip("Custom patch, saved experiment, waveform and offline analysis")
        self.manual.clicked.connect(lambda: self.host.set_manual(True))
        self.limits = QPushButton("Lab limits…")
        self.limits.clicked.connect(self._edit_limits)
        row.addWidget(self.limits)
        row.addWidget(self.manual)
        row.addStretch()
        self.advanced.toggled.connect(controls.setVisible)
        controls.hide()
        start.addWidget(controls)

    def _placement_page(self) -> None:
        setup = _page(self.pages)
        self.display = QComboBox()
        self.display.setAccessibleName("Test display")
        self.display.setModel(self.host.display.model())
        self.display.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.display.setMinimumContentsLength(12)
        self.display.setCurrentIndex(self.host.display.currentIndex())
        # Only user choices propagate to the source. A model reset can briefly select index -1.
        self.display.activated.connect(self.host.display.setCurrentIndex)
        self.host.display.currentIndexChanged.connect(self.display.setCurrentIndex)
        setup.addWidget(self.display)
        setup.addWidget(SetupIllustration(), 1)
        self.connect_hint = _label()
        setup.addWidget(self.connect_hint)

    def _results_page(self) -> None:
        results = _page(self.pages)
        self.instructions = _label()
        results.addWidget(self.instructions)
        self.pick = QPushButton("Choose a different recording…")
        self.pick.clicked.connect(self._pick_recording)
        results.addWidget(self.pick, 0, Qt.AlignmentFlag.AlignLeft)
        self.verdict = _label(title=True)
        self.metrics = _label()
        self.details = _label()
        for widget in (self.verdict, self.metrics, self.details):
            results.addWidget(widget)
        self.result_actions = QWidget()
        row = QHBoxLayout(self.result_actions)
        row.setContentsMargins(0, 0, 0, 0)
        for title, callback in (
            ("Open report", self._open_report),
            ("Show folder", self._folder),
            ("Run again", self._repeat),
        ):
            button = QPushButton(title)
            button.clicked.connect(callback)
            row.addWidget(button)
        row.addStretch()
        results.addWidget(self.result_actions)
        self.result_settings = QCheckBox("Advanced settings")
        results.addWidget(self.result_settings)
        edit = QPushButton("Lab limits…")
        edit.clicked.connect(self._edit_limits)
        self.result_settings.toggled.connect(edit.setVisible)
        edit.hide()
        results.addWidget(edit, 0, Qt.AlignmentFlag.AlignLeft)
        results.addStretch()

    @property
    def simulation(self) -> bool:
        return bool(self.system.currentData())

    def _recorder_changed(self) -> None:
        self.host.live.setChecked(False)
        if self.simulation:
            self.description.setText(
                "Practice all six steps with generated signals. No screen flashes, real markers "
                "or recorder are used. The report is labeled as a simulation."
            )
        elif self.host._blocker:
            self.description.setText(
                self.host._blocker + " Choose simulation to practice all six steps."
            )
        elif not self.host._recording:
            self.description.setText(
                "You can check the sensor. For timed tests, configure a recorder "
                "under Settings and exit Test Mode."
            )
        else:
            self.description.setText(
                "You’ll make two recordings. The first checks the sensor. The second measures "
                "when light reaches the detector after each trigger. Change recorders in Settings."
            )
        self.display.setVisible(not self.simulation)
        self.connect_hint.setText(
            "In the lab, the sensor covers the middle of the right edge. "
            "For this simulation, continue without connecting anything."
            if self.simulation
            else "Place the sensor facing the screen halfway down its right edge. "
            "Connect it to an approved recorder input. "
            + (
                "For BioSemi input 11, use a verified isolating adapter. The standard USB trigger "
                "cable grounds pin 11."
                if self.backend == "serial"
                else "Record both light and trigger codes on the same sample clock."
            )
        )
        self.capture.setText(
            "Studio will generate the same detector sequence you would record in the lab."
            if self.simulation
            else (
                "In ActiView, start saving a new BDF."
                if self.biosemi
                else "Start a new recording in your acquisition software."
            )
            + " Then start the check. Keep recording until the patch disappears."
        )
        self.capture_note.setText(
            "No action is needed in the acquisition software."
            if self.simulation
            else "No triggers are sent. Press Esc to stop and retry."
        )
        if not self.biosemi and not self.simulation:
            self.capture_note.setText(self.capture_note.text() + " " + _CSV_HELP)
        self.choose_channel.setVisible(self.biosemi and not self.simulation)
        self.choose_channel.setChecked(False)
        self.channel.clear()
        self._sample = None

    def _go(self, step: int) -> None:
        if step == 5 and (self.calibration is None or not self.calibration.ok):
            step = 4
        self.host._request_id += 1
        self.step = step
        self.pages.setCurrentIndex(step - 1)
        page = self.pages.currentWidget()
        if isinstance(page, QScrollArea):
            page.verticalScrollBar().setValue(0)
        self.progress.setValue(step)
        self.heading.setText(
            f"Step {step} of 6   ·   {_TITLES[step - 1]}"
            + ("   ·   Simulation" if self.simulation else "")
        )
        self._notice("")
        self.host.live.setChecked(False)
        self.host.live_panel.setVisible(step == 5 and not self.simulation)
        if step == 1:
            self.advanced.setChecked(False)
        if step == 2:
            self.display.setCurrentIndex(self.host.display.currentIndex())
        if step == 4:
            self.check_hint.setText(
                "Your 10-second sample recording is ready. Studio looks for the black and "
                "white pattern and learns which signal level means light."
                if self.simulation
                else "Stop saving and close the check recording. Select that file so Studio can "
                "identify the signal. Keep the detector in place."
            )
            self.retry.hide()
            self.choose_channel.setChecked(False)
        if step == 5 and self.calibration:
            self.signal.setText("Signal detected. Studio applied the detector settings.")
            self.plot.set_result(self.calibration)
            self.run_hint.setText(
                "Simulate a new recording. The patch flashes once every five images."
                if self.simulation
                else "Start a NEW recording. Keep the sensor in place. "
                "The patch flashes once every five images."
            )
        if step == 6:
            self._show_result()
        self.host._sync()

    def _notice(self, message: str) -> None:
        self.status.setText(message)
        self.status.setVisible(bool(message))

    def sync(self, busy: bool, pending: str) -> None:
        self.pages.setEnabled(not busy)
        self.back.setVisible(self.step > 1)
        self.back.setEnabled(not busy)
        self.close_button.setEnabled(not busy or self.host._cancel is not None)
        self.close_button.setText("Stop preview" if self.host._cancel else "Close")
        allowed = not busy
        caption = {
            1: "Continue",
            2: "I’m connected",
            3: "Start 10-second check",
            4: "Choose check recording…",
            5: "Review run…",
            6: "Choose timed recording…",
        }[self.step]
        if self.step == 1:
            self.heading.setText("Step 1 of 6   ·   Choose your recorder")
        if self.simulation:
            caption = {
                2: "Continue",
                3: "Simulate check",
                4: "Check sample signal",
                5: "Run simulation",
            }.get(self.step, caption)
        if self.step in (2, 3) and not self.simulation:
            allowed &= self.host.preview.isEnabled()
            if not busy and not self.host.preview.isEnabled():
                self._notice(self.host.setup_hint.text())
            elif self.step == 2 and self.status.text().startswith("Choose a connected display"):
                self._notice("")
        if self.step == 5:
            allowed &= bool(self.calibration and self.calibration.ok)
            if not self.simulation:
                allowed &= (
                    self.host.live.isChecked()
                    and not pending
                    and not self.host._blocker
                    and self.host.session.calibration is self.calibration
                )
                if not self.host._recording or self.host._blocker:
                    self._notice(
                        self.host._blocker
                        or "Exit Test Mode and configure your recorder in Settings."
                    )
        if self.step == 6:
            if self.result:
                caption = "Export PDF"
            elif self.simulation:
                caption = "Retry simulation"
            elif self.recording:
                caption = "Analyze recording"
            allowed &= bool(
                self.result
                or self.simulation
                or (
                    self.session.result_folder
                    and self.session.check_file
                    and self.calibration
                    and self.host._last_state in (None, "completed")
                )
            )
        self.next.setText(caption)
        self.next.setEnabled(allowed)

    def displays_changed(self) -> None:
        if self.simulation or self.step not in (3, 4, 5):
            return
        self._clear_check()
        self._go(2)
        self._notice("Displays changed. Confirm the test display and repeat the check.")

    def _back(self) -> None:
        if self.step == 6:
            self._repeat()
            return
        if self.step == 5:
            self._clear_check()
        self._go(max(1, self.step - 1))

    def _repeat(self) -> None:
        self.result = None
        self.recording = None
        if self.calibration and (self.simulation or self.session.calibration is self.calibration):
            self._go(5)
        else:
            self._go(2)

    def _clear_check(self) -> None:
        self.calibration = None
        self.plot.set_result(None)
        if not self.simulation:
            self.host.analysis.apply_calibration(None)
            self.session.check_file = None

    def _advance(self) -> None:
        if self.job or not self.next.isEnabled():
            return
        if self.step < 3:
            self._go(self.step + 1)
        elif self.step == 3:
            self._clear_check()
            if self.simulation:
                self._work(practice_check, self._sample_ready, "Generating a detector signal…")
            else:
                self.host._preview()
        elif self.step == 4:
            if self.simulation:
                if self._sample is not None:
                    self._checked(self._sample)
                else:
                    self._go(3)
                return
            path, _ = QFileDialog.getOpenFileName(
                self, "Select the closed check recording", "", self.file_filter
            )
            if path and self.step == 4:
                self._clear_check()
                self.session.check_file = Path(path)
                channel = self.channel.text().strip() if self.choose_channel.isChecked() else ""
                self._work(
                    partial(calibrate, Path(path), channel=channel or None),
                    self._checked,
                    "Checking the recorded signal…",
                )
        elif self.step == 5:
            if self.simulation:
                self._analyze()
            elif self.host.live.isChecked() and self.calibration and self.calibration.ok:
                self.host.protocol.setCurrentIndex(self.duration.currentIndex())
                self.host.patterns["oddball"].setChecked(True)
                self.host._choose()
        elif self.result:
            from fpvs_studio.tools.timing_export import export_validation

            self._work(
                partial(export_validation, self.result.report),
                self._exported,
                "Preparing the PDF and supporting tables…",
            )
        elif self.recording or self.simulation:
            self._analyze()
        else:
            self._pick_recording()

    def _sample_ready(self, sample: Calibration) -> None:
        self._sample = sample
        self._go(4)

    def preview_finished(self, completed: bool) -> None:
        if self.step != 3 or self.simulation:
            return
        if completed:
            self._go(4)
        else:
            self._notice("Check stopped. Start a fresh recording and run the full check again.")

    def _checked(self, result: Calibration) -> None:
        if self.step != 4:
            return
        if not result.ok:
            self._clear_check()
            self.retry.show()
            self._notice(" ".join(filter(None, (result.message, result.recovery))))
            return
        self.calibration = result
        if not self.simulation:
            self.host._calibrated(result)
        self._go(5)

    def _suggest(self, name: str) -> None:
        if (
            name
            and self.step == 6
            and not self.simulation
            and not self.recording
            and not self.result
        ):
            self.recording = Path(name)
            self._show_result()
            self.host._sync()

    def _pick_recording(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select the new timed recording", "", self.file_filter
        )
        if path:
            self.recording = Path(path)
            self._analyze()

    def _analyze(self) -> None:
        if not self.calibration or not self.calibration.ok:
            self._notice("Repeat the detector check before analyzing the timed recording.")
            return
        self.result = None
        if self.step == 6:
            self._show_result()
        if self.simulation:
            self._work(
                partial(
                    practice_result, self.duration.currentData(), self.calibration, load_limits()
                ),
                self._measured,
                "Generating practice data and checking the timing…",
            )
        elif self.recording and self.session.check_file and self.session.result_folder:
            self._work(
                partial(
                    recorded_result,
                    self.session.result_folder,
                    self.recording,
                    self.session.check_file,
                    self.calibration,
                    load_limits(),
                ),
                self._measured,
                "Comparing light changes with recorded triggers…",
            )

    def _measured(self, result: GuidedResult) -> None:
        self.result = result
        self._go(6)

    def _show_result(self) -> None:
        complete = self.result is not None
        self.result_settings.setChecked(False)
        self.instructions.setVisible(not complete)
        self.pick.setVisible(not self.simulation and self.recording is not None)
        for item in (
            self.verdict,
            self.metrics,
            self.details,
            self.result_actions,
            self.result_settings,
        ):
            item.setVisible(complete)
        if not self.result:
            if self.host._last_state not in (None, "completed") and not self.simulation:
                self.pick.hide()
                self.instructions.setText(
                    "The timing test did not finish. Stop saving and close the recording. "
                    "Go back to start a new test."
                )
            elif not self.calibration:
                self.instructions.setText(
                    "The setup changed. Go back and check the detector again."
                )
            elif self.recording:
                self.instructions.setText(
                    "Stop saving, close the recording and confirm the timed file below.\n"
                    + self.recording.name
                )
                self.instructions.setToolTip(str(self.recording))
            else:
                self.instructions.setText(
                    "Stop saving and close the timed recording. Choose the new file. "
                    + ("Keep your calibration file separate." if self.biosemi else _CSV_HELP)
                )
            return
        summary = self.result.summary
        outcome = summary["assessment"]
        self.verdict.setText(outcome["title"])
        self.verdict.setStyleSheet(
            f"background-color:{ASSESSMENT_COLORS[outcome['color']]};"
            "color:white; padding:8px 12px; border-radius:5px;"
        )
        run = summary["runs"][0]
        rx = run["receiver"]
        delay = rx["delay_ms"]

        def ms(key: str) -> str:
            value = delay[key]
            return "unavailable" if value is None else f"{value:.3f} ms"

        long_count = run["software"]["long_count"]
        self.metrics.setText(
            f"Matched oddballs   {delay['n']} of {run['oddball_count']}\n"
            f"Mean light delay   {ms('mean')}      Jitter (SD)   {ms('sd')}\n"
            f"Light changes   {rx['unmatched_edge_count']} missing, {rx['extra_edge_count']} extra"
            f"      Long frames   {long_count if long_count is not None else 'unavailable'}"
        )
        advice = list(dict.fromkeys([outcome["message"], *outcome["issues"]]))
        if self.simulation:
            advice = [outcome["message"]]
        advice.append("Delay is the time from trigger to light. Jitter is how much it varies.")
        self.details.setText("\n".join(advice[:3]))

    def _edit_limits(self) -> None:
        dialog = LabLimitsDialog(self)
        self._limits = dialog
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if self.step == 6:
            dialog.accepted.connect(self._analyze)
        dialog.open()

    def _open_report(self) -> None:
        if self.result:
            self._open(self.result.report)

    def _folder(self) -> None:
        if self.result and not folder_actions.open_folder(self.result.report.parent):
            self._notice(f"Open this folder manually · {self.result.report.parent}")

    def _exported(self, path: Path) -> None:
        self._notice(f"Saved to {path.parent}")
        self._open(path)

    def _open(self, path: Path) -> None:
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self._notice(f"Open the file manually · {path}")

    def _work(
        self,
        callback: Callable[[], object],
        success: Callable[[Any], None],
        message: str,
    ) -> None:
        if self.job is not None:
            return
        job = BackgroundTask(parent_widget=self, callback=callback)
        self.job = job
        self._notice(message)
        self.host._sync()
        job.succeeded.connect(success)
        job.failed.connect(self._failed)
        job.finished.connect(self._finished)
        try:
            job.start()
        except Exception as exc:
            self._failed(exc)
            self._finished()

    def _failed(self, error: object) -> None:
        if self.step == 4:
            self.retry.show()
            self._clear_check()
        self._notice(str(error) or "Check the selected recording and try again.")

    def _finished(self) -> None:
        self.job = None
        self.host._sync()
