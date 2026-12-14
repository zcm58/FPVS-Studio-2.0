"""Observe Studio's native engine and check outcomes outside the stimulus loop."""

from __future__ import annotations

import json
import logging
from contextlib import nullcontext
from time import perf_counter

from fpvs_studio.engines.psychopy_engine import PsychoPyEngine
from fpvs_studio.triggers.null_backend import NullBackend

from .check_frames import check_frames, validate_counts
from .desktop import cursor_visible


def ms(start, finish):
    return round((finish - start) * 1000, 3)


def record(**data):
    logging.getLogger("studio.handoff").info("PROBE %s", json.dumps(data))


class Cancelled(Exception):
    pass


class ProbeEngine(PsychoPyEngine):
    measured_hz = None

    def measure_refresh_hz(self, *, runtime_options=None):
        if self.measured_hz is not None:
            raise RuntimeError("Refresh was already checked for this launch.")
        self.measured_hz = super().measure_refresh_hz(runtime_options=runtime_options)
        return self.measured_hz

    def _log_timing_diagnostics(self, run_spec, **data):
        # Read already collected flip stamps after playback, outside the timed loop.
        onset = data["stream_onset_interval_s"]
        self.onset_ms = None if onset is None else round(1000 * onset, 3)
        self.warmup_outliers = sum(t > 0.025 for t in data["warmup_intervals"])
        super()._log_timing_diagnostics(run_spec, **data)


class ClockedNull(NullBackend):
    """Observe the three compiled callbacks without emitting any hardware output."""

    def __init__(self, display, interrupt):
        self.display = display
        self.interrupt = interrupt
        self.fullscreen = display.pages.fullscreen
        self.first = None
        self.markers = []

    def send_trigger(self, code, *, frame_index=None, **kwargs):
        display = self.display
        if frame_index == 0:
            self.first = perf_counter()
            if self.interrupt == "stream":
                display.interrupt_with_own_window()
        if self.fullscreen and not self.interrupt:
            # Only sample the three existing null callbacks. No Qt calls here.
            if display.foreground() != display.handle._hwnd:
                display.interrupt()
            display.cursor[f"marker{frame_index}"] = cursor_visible()
        self.markers.append((frame_index, code))


def play_condition(display, root, spec, options, args):
    interrupt = args.interrupt
    backend = ClockedNull(display, interrupt)
    if not args.auto and display.pages.fullscreen and not display.dual:
        display.handle.set_caption("Studio probe | PsychoPy | Sequence")
    start = perf_counter()
    display.begin_playback(interrupt, options, spec.display.background_color)
    acquired = perf_counter()
    audit = check_frames(display.win, display.pages.size) if args.check_draws else nullcontext()
    with audit as counts:
        summary = display.engine.run_condition(
            spec,
            root,
            runtime_options=options,
            trigger_backend=backend,
        )
    returned = perf_counter()
    if display.interrupted:
        raise Cancelled("Playback lost focus.")
    if summary.aborted:
        raise Cancelled("Playback cancelled.")
    if interrupt:
        raise RuntimeError("Did not detect interrupted playback.")
    # Compare PsychoPy's terminal flip stamp with the same PsychoPy clock
    # after the first recognition-page draw, including engine finalization.
    offset = float(display.win._frameTime)
    display.finish_playback()
    ready = perf_counter()
    offset_ms = ms(offset, display.engine._psychopy_logging.defaultClock.getTime())
    if not summary.runtime_metadata.test_mode or backend.first is None:
        raise RuntimeError("Missing Test Mode or frame-zero callback.")
    markers = backend.markers
    intervals = [i.interval_s for i in summary.frame_intervals]
    if (
        summary.completed_frames != spec.display.total_frames
        or len(intervals) != summary.completed_frames
    ):
        raise RuntimeError("Incomplete stream or flip measurements.")
    if markers != [(e.frame_index, e.code) for e in spec.trigger_events]:
        raise RuntimeError("Marker sequence changed.")
    metrics = dict(
        matched=display.matched,
        open_ms=display.open_ms,
        close_ms=display.close_ms,
        settle_ms=display.settle_ms,
        onset_ms=display.engine.onset_ms,
        first_ms=round(intervals[0] * 1000, 3),
        warmup_over_25_ms=display.engine.warmup_outliers,
        total_ms=ms(start, ready),
        enter_ms=ms(start, acquired),
        to_frame_zero_ms=ms(start, backend.first),
        return_ms=ms(returned, ready),
        offset_ms=offset_ms,
        frames=summary.completed_frames,
        markers=markers,
        hz=summary.playback_cadence.observed_refresh_hz,
        max_ms=round(max(intervals) * 1000, 3),
        over_25_ms=sum(t > 0.025 for t in intervals),
        stream_keys=len(summary.response_log),
    )
    if counts is not None:
        metrics["draw_check"] = validate_counts(counts)
    return metrics
