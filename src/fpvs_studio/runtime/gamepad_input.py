"""Visit-scoped response buttons. Never synthesize keyboard or system input."""

from __future__ import annotations

import logging
from bisect import bisect_right
from collections.abc import Sequence
from threading import Event, Thread
from time import perf_counter, sleep

from fpvs_studio.core.execution import GamepadObservation, GamepadSamplingSummary
from fpvs_studio.core.run_spec import FixationEvent
from fpvs_studio.runtime.gamepad import (
    ButtonPress,
    ControllerError,
    Gamepad,
    GamepadVisit,
    button_name,
    current_visit,
    is_xinput,
)

FIXATION_BUTTON = "gamepad-fixation"


def fixation_button_name() -> str | None:
    visit = current_visit()
    if visit and not visit.lost_responses and visit.responses and visit.responses.fixation:
        return button_name(visit.responses.device, visit.responses.fixation)
    return None


class ResponsePress:
    """Fresh neutral state for each screen. Only listen for its declared response keys."""

    def __init__(self, visit: GamepadVisit, device: Gamepad, keys: dict[int, str]) -> None:
        self.visit = visit
        self.device = device
        self.keys = keys
        self.edge = ButtonPress()

    @classmethod
    def for_task(
        cls, allowed_keys: tuple[str, ...], visit: GamepadVisit | None = None,
    ) -> ResponsePress | None:
        visit = visit or current_visit()
        if (not allowed_keys or not visit or visit.lost_responses
                or not visit.response_device or not visit.responses):
            return None
        keys = {
            number: key for key, number in visit.responses.tasks.items() if key in allowed_keys
        }
        return cls(visit, visit.response_device, keys) if keys else None

    def poll(self) -> str | None:
        if self.visit.lost_responses:
            return None
        try:
            number = self.edge.poll(self.device.read())
        except (ControllerError, OSError) as exc:
            self.visit.lost_responses = True
            logging.getLogger(__name__).warning("%s Keyboard responses remain available.", exc)
            return None
        return self.keys.get(number) if number else None


class FixationSampler:
    """Sample off the presentation thread. Frame numbers are observations, never hardware RTs."""

    def __init__(self, reader: ResponsePress, frames: int) -> None:
        self.reader = reader
        self._flips = [0.0] * frames
        self._count = 0
        self._read_count = 0
        self._last_read: float | None = None
        self._gap_start = 0.0
        self._longest_gap = 0.0
        self._presses: list[tuple[float, float | None]] = []
        self._end: float | None = None
        self._stop = Event()
        self._thread = Thread(target=self._sample, name="Studio fixation input", daemon=True)

    @classmethod
    def start(cls, frames: int) -> FixationSampler | None:
        visit = current_visit()
        if (not visit or visit.lost_responses or not visit.response_device
                or not visit.responses or not visit.responses.fixation):
            return None
        sampler = cls(ResponsePress(
            visit, visit.response_device, {visit.responses.fixation: FIXATION_BUTTON},
        ), frames)
        sampler._thread.start()
        return sampler

    def present(self, frame: int) -> None:
        # Immediately after flip returns. No controller access, locking or scoring here.
        self._flips[frame] = perf_counter()
        self._count = frame + 1

    def _sample(self) -> None:
        previous = None
        while not self._stop.is_set():
            active = self._count > 0
            key = self.reader.poll()
            observed = perf_counter()
            if self.reader.visit.lost_responses:
                return
            if active and not self._stop.is_set():
                # Retain only the worst gap, including gaps that hide an entire tap.
                last = self._last_read if self._last_read is not None else self._flips[0]
                if observed - last > self._longest_gap:
                    self._longest_gap = observed - last
                    self._gap_start = last
                self._last_read = observed
                self._read_count += 1
                if key:
                    gap = observed - previous if previous is not None else None
                    self._presses.append((observed, gap))
            previous = observed
            # Event.wait(0.003) took a full 16 ms Windows tick in local trials.
            # Python 3.11 sleep uses a waitable timer. Only this worker sleeps.
            sleep(0.002)

    def sampling(self) -> GamepadSamplingSummary | None:
        if self._end is None or not self._count:
            return None
        first = self._flips[0]
        start = self._last_read if self._last_read is not None else first
        gap = self._end - start
        if self._longest_gap > gap:
            start, gap = self._gap_start, self._longest_gap
        return GamepadSamplingSummary(
            source="xinput" if is_xinput(self.reader.device.identity) else "joystick",
            button=next(iter(self.reader.keys)), read_count=self._read_count,
            gap_start_s=start - first, longest_gap_s=gap,
            disconnected=self.reader.visit.lost_responses,
        )

    def practice_rt(self) -> float | None:
        if self._presses:
            return self._presses[0][0] - self._flips[0]
        return None

    def observations(self) -> list[tuple[int, GamepadObservation]]:
        # Resolve the frame from times after playback, including a read spanning a flip.
        results = []
        for observed, gap in self._presses:
            if self._end is None or observed >= self._end:
                continue
            frame = bisect_right(self._flips, observed, hi=self._count) - 1
            if frame >= 0:
                results.append((frame, GamepadObservation(
                    source="xinput" if is_xinput(self.reader.device.identity) else "joystick",
                    button=next(iter(self.reader.keys)),
                    observed_s=observed - self._flips[0], poll_gap_s=gap,
                )))
        return results

    def onsets(self, events: Sequence[FixationEvent]) -> dict[int, float]:
        return {
            event.event_index: self._flips[event.start_frame] - self._flips[0]
            for event in events if event.start_frame < self._count
        }

    def finish(self) -> None:
        if self._end is None:
            self._end = perf_counter()
            self._stop.set()

    def close(self) -> None:
        self.finish()
        self._thread.join(timeout=0.1)
        if self._thread.is_alive():
            self.reader.visit.lost_responses = True
            logging.getLogger(__name__).warning("Controller driver did not finish the last read.")
