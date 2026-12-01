"""Asynchronous launch readiness for an optional paired recording PC."""
from __future__ import annotations

import secrets
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from time import monotonic
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from fpvs_studio.recording_companion import probe

if TYPE_CHECKING:
    from fpvs_studio.gui.document import ProjectDocument


_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="recording-check")


class CompanionGate(QObject):
    changed = Signal()
    version_received = Signal(str, str)
    playback_changed = Signal(str, bool)

    def __init__(self, parent: ProjectDocument) -> None:
        super().__init__(parent)
        self.document = parent
        self.family: str | None = None
        self.version_notice = ""
        self.version_received.connect(self._version_received)
        self.playing = False
        self.playback_changed.connect(self._set_playing)
        self.settings = (False, "", "")
        self.visit = secrets.token_hex(16)
        self.result = (False, "Checking the recording PC…")
        self.until = 0.0
        self.request_started = 0.0
        self.pending: Future[tuple[bool, str]] | None = None
        self.timer = QTimer(self)
        self.timer.setInterval(750)
        self.timer.timeout.connect(self.poll)

    def configure(self, enabled: bool, host: str, key: str) -> None:
        settings = enabled, host.strip(), key.strip()
        if self.settings != settings:
            self.settings = settings
            self.sync(force=True)

    def sync(self, *, force: bool = False) -> None:
        required = self.document.companion_required and not self.playing
        family = self.document.companion_family if required else None
        if force or self.family != family or self.timer.isActive() != required:
            self.family = family
            self.timer.stop()
            self.reset()
            if required:
                self.timer.start()
                self.poll()

    @Slot(str, str)
    def _version_received(self, visit: str, notice: str) -> None:
        if visit == self.visit and not self.playing and notice != self.version_notice:
            self.version_notice = notice
            self.changed.emit()

    def reset(self) -> None:
        self.version_notice = ""
        self.visit = secrets.token_hex(16)
        self.pending = None
        self.result = False, "Checking the recording PC…"
        self.until = 0
        self.changed.emit()

    def blocker(self) -> str:
        ready, message = self.result
        if ready and monotonic() >= self.until:
            return "Waiting for a fresh recording check."
        return "" if ready else message

    def verify_launch(self) -> None:
        """Recheck the selected recording in the launch worker before starting playback."""
        _, host, key = self.settings
        visit = self.visit
        family = self.family
        selected = self.result
        if family is None:
            raise ValueError("Check the recording setup and launch again.")
        ready, message = probe(host, key, visit, family)
        if not ready:
            raise ValueError(message)
        if self.visit != visit or self.result != selected or selected != (True, message):
            raise ValueError("The recording selection changed. Check the file and launch again.")

    @contextmanager
    def acquisition(self) -> Iterator[None]:
        visit = self.visit
        self.verify_launch()
        self.playback_changed.emit(visit, True)
        try:
            yield
        finally:
            self.playback_changed.emit(visit, False)

    @Slot(str, bool)
    def _set_playing(self, visit: str, playing: bool) -> None:
        if playing and visit == self.visit:
            self.playing = True
            self.timer.stop()
            self.pending = None
            self.result = False, "Experiment in progress."
            self.changed.emit()
        elif not playing and self.playing:
            self.playing = False
            self.sync(force=True)

    def poll(self) -> None:
        if self.playing or not self.timer.isActive():
            return
        if self.pending is not None:
            if not self.pending.done():
                if self.result[0] and monotonic() >= self.until:
                    self.result = False, "Waiting for a fresh recording check."
                    self.changed.emit()
                return
            result = self.pending.result()
            expires = self.request_started + 3
            now = monotonic()
            if result[0] and now >= expires:
                result = False, "Waiting for a fresh recording check."
            changed = self.result != result or (result[0] and now >= self.until)
            self.result = result
            self.until = expires
            if changed:
                self.changed.emit()
        _, host, key = self.settings
        self.request_started = monotonic()
        if self.family is not None:
            visit = self.visit
            self.pending = _pool.submit(
                probe, host, key, visit, self.family,
                lambda notice: self.version_received.emit(visit, notice),
            )
