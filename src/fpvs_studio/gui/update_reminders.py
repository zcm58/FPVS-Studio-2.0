"""App-owned release checks. Only display facts and reminder times survive a restart."""

from __future__ import annotations

import time
from collections.abc import Callable

from packaging.version import InvalidVersion, Version
from PySide6.QtCore import QDateTime, QObject, QSettings, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from fpvs_studio import __version__
from fpvs_studio.gui.components import mark_compact_action, mark_secondary_action
from fpvs_studio.gui.update_lifecycle import UpdateTaskResult
from fpvs_studio.updates.models import UpdateCheckResult, UpdateIntegrityError

_DAY = 24 * 60 * 60
_RETRIES = (300, 1800, 7200)
_FAILURES = {
    "network": "Couldn’t reach GitHub. Check your internet connection.",
    "timeout": "The update check timed out.",
    "limit": "GitHub temporarily limited update checks.",
    "denied": "GitHub refused the update check.",
    "verify": "Studio couldn’t verify the release details.",
    "other": "Studio couldn’t check for updates.",
}


def _failure_kind(error: object) -> str:
    # Never persist exception text, which can contain local names and network details.
    if isinstance(error, UpdateIntegrityError):
        return "verify"
    text = str(error).lower()
    if "http 429" in text or "rate limit" in text:
        return "limit"
    if "http 403" in text:
        return "denied"
    if isinstance(error, TimeoutError) or "timed out" in text or "time limit" in text:
        return "timeout"
    if "could not reach github" in text or isinstance(error, ConnectionError):
        return "network"
    return "other"


def _local_time(epoch: int) -> str:
    return QDateTime.fromSecsSinceEpoch(epoch).toString("yyyy-MM-dd HH:mm")


class UpdateReminders(QObject):
    """One timer for retries, daily checks and delivery after a participant run."""

    changed = Signal()
    check_due = Signal()
    manual_requested = Signal(QWidget)
    prompt = Signal(object)

    def __init__(
        self, settings: QSettings, *, enabled: bool, busy: Callable[[], bool], parent: QObject,
    ) -> None:
        super().__init__(parent)
        self.enabled = enabled
        self._settings = settings
        self._busy = busy
        self._prefix = f"studioUpdates/{__version__}/"
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._due)
        self._deferred: UpdateTaskResult | None = None
        self._failures = 0
        self._stopped = False
        self.available = ""
        if enabled:
            previous = str(settings.value(self._prefix + "available", ""))
            try:
                if previous and len(previous) <= 40 and Version(previous) > Version(__version__):
                    self.available = str(Version(previous))
            except InvalidVersion:
                pass  # Ignore malformed or stale display metadata.

    def _timestamp(self, key: str) -> int:
        try:
            value = int(str(self._settings.value(self._prefix + key, 0)))
        except ValueError:
            return 0
        return value if 0 < value <= time.time() + _DAY else 0

    def status(self) -> str:
        if not self.enabled:
            return "Preview builds don’t check for stable releases."
        success = self._timestamp("success")
        lines = [
            f"Last successful check · {_local_time(success)}" if success
            else "No successful update check yet."
        ]
        error = str(self._settings.value(self._prefix + "failure", ""))
        if error in _FAILURES:
            failed = self._timestamp("failedAt")
            when = f"{_local_time(failed)} · " if failed else ""
            lines.append(when + _FAILURES[error] + " Studio will retry automatically.")
        elif self.available:
            lines.append(f"Studio {self.available} available")
        return "\n".join(lines)

    @Slot()
    def stop(self) -> None:
        self._stopped = True
        self._timer.stop()
        self._deferred = None

    @Slot()
    def manual_started(self) -> None:
        self._deferred = None
        if self.enabled and not self._stopped and not self._timer.isActive():
            # Keep an existing retry deadline if the manual dialog is cancelled.
            self._timer.start(_DAY * 1000)

    @Slot(str)
    def remind_later(self, version: str) -> None:
        if self._stopped or not self.enabled or not version or version != self.available:
            return
        self._settings.setValue(self._prefix + "later", version)
        self._settings.setValue(self._prefix + "until", int(time.time()) + _DAY)
        self._timer.start(_DAY * 1000)

    def defer_if_busy(self) -> bool:
        if not self._busy():
            return False
        self._timer.start(15_000)
        return True

    @Slot()
    def _due(self) -> None:
        if self._stopped or not self.enabled:
            return
        if self.defer_if_busy():
            return
        outcome, self._deferred = self._deferred, None
        if outcome is None:
            self.check_due.emit()
        else:
            self.checked(outcome, automatic=True)

    @Slot(object)
    def checked(self, outcome: object, *, automatic: bool = False) -> None:
        if self._stopped or not self.enabled or not isinstance(outcome, UpdateTaskResult):
            return
        if outcome.cancelled:
            return
        if automatic and self.defer_if_busy():
            self._deferred = outcome
            return
        result = outcome.value
        if outcome.error is not None or not isinstance(result, UpdateCheckResult):
            delay = _RETRIES[min(self._failures, len(_RETRIES) - 1)]
            self._failures += 1
            self._settings.setValue(self._prefix + "failure", _failure_kind(outcome.error))
            self._settings.setValue(self._prefix + "failedAt", int(time.time()))
            self._timer.start(delay * 1000)
            self.changed.emit()
            return

        self._failures = 0
        now = int(time.time())
        self._settings.setValue(self._prefix + "success", now)
        self._settings.remove(self._prefix + "failure")
        self._settings.remove(self._prefix + "failedAt")
        self.available = result.latest_version if result.update_available else ""
        self._settings.setValue(self._prefix + "available", self.available)
        until = self._timestamp("until")
        later = self._settings.value(self._prefix + "later", "")
        snoozed = bool(self.available and later == self.available and now < until)
        if not snoozed:
            self._settings.remove(self._prefix + "later")
            self._settings.remove(self._prefix + "until")
        self._timer.start((until - now if snoozed else _DAY) * 1000)
        self.changed.emit()
        if automatic and self.available and not snoozed:
            self.prompt.emit(result)


class UpdateStatus(QWidget):
    """Live Diagnostics readout. Recheck from the Welcome window without opening a study."""

    def __init__(self, reminders: UpdateReminders, parent: QWidget) -> None:
        super().__init__(parent)
        self._reminders = reminders
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.details = QLabel(self)
        self.details.setObjectName("update_check_status")
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setWordWrap(True)
        layout.addWidget(self.details, 1)
        self.check_button = QPushButton("Check for Updates", self)
        self.check_button.setAutoDefault(False)
        self.check_button.setVisible(reminders.enabled)
        mark_secondary_action(self.check_button)
        mark_compact_action(self.check_button)
        self.check_button.clicked.connect(self._request_check)
        layout.addWidget(self.check_button)
        reminders.changed.connect(self._refresh)
        self._refresh()

    @Slot()
    def _request_check(self) -> None:
        self._reminders.manual_requested.emit(self.window())

    @Slot()
    def _refresh(self) -> None:
        self.details.setText(self._reminders.status())
