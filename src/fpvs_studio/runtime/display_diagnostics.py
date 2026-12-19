"""Assess an independent Windows display check and optionally save its evidence."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import UTC, datetime
from io import StringIO
from itertools import pairwise
from math import floor, isclose, isfinite, ulp
from pathlib import Path
from statistics import pstdev
from threading import Event

from fpvs_studio.core.serialization import atomic_text_write
from fpvs_studio.engines.display_probe import FlipSample, capture_display_flips
from fpvs_studio.runtime.display_mode import native_windows_mode
from fpvs_studio.runtime.display_refresh import PSYCHOPY_STABILITY_RELATIVE_TOLERANCE
from fpvs_studio.runtime.windows_adaptive_sync import AdaptiveSync, query_adaptive_sync
from fpvs_studio.runtime.windows_display import (
    WindowsDisplayMode,
    WindowsMonitor,
    query_windows_monitor_choices,
)

JITTER_LIMIT_MS = 0.5
LATE_MULTIPLE = 1.5
SHORT_MULTIPLE = 0.5


def _clock_roundoff_ms(sample: FlipSample) -> float:
    """Allow two clock ticks of floating-point error, capped at one nanosecond."""
    first, last = sample.timestamps_s[0], sample.timestamps_s[-1]
    return min(1e-6, 2000 * max(ulp(first), ulp(last), ulp(last - first)))


@dataclass(frozen=True)
class FrameInterval:
    elapsed_ms: float
    duration_ms: float
    drift_ms: float
    short: bool
    late: bool
    estimated_misses: int


@dataclass(frozen=True)
class DisplayReport:
    started_utc: datetime
    mode: WindowsDisplayMode
    size: tuple[int, int]
    driver: AdaptiveSync
    sample: FlipSample
    frames: tuple[FrameInterval, ...]
    measured_hz: float
    jitter_ms: float

    @property
    def expected_ms(self) -> float:
        return 1000 / self.mode.hz

    @property
    def rate_matches(self) -> bool:
        return isclose(
            self.measured_hz, self.mode.hz, rel_tol=PSYCHOPY_STABILITY_RELATIVE_TOLERANCE,
        )

    @property
    def short_count(self) -> int:
        return sum(frame.short for frame in self.frames)

    @property
    def late_count(self) -> int:
        return sum(frame.late for frame in self.frames)

    @property
    def estimated_misses(self) -> int:
        return sum(frame.estimated_misses for frame in self.frames)

    @property
    def drift_ms(self) -> float:
        return self.frames[-1].drift_ms

    @property
    def stable(self) -> bool:
        tolerance = _clock_roundoff_ms(self.sample)
        return (
            self.rate_matches and not self.short_count and not self.late_count
            and self.jitter_ms <= JITTER_LIMIT_MS + tolerance
            and abs(self.drift_ms) <= self.expected_ms + tolerance
        )

    @property
    def vsync(self) -> str:
        """Only corroborate synchronization when both configuration and timing agree."""
        if (
            not self.sample.wait_blanking or self.sample.vsync_requested is False
            or self.sample.swap_interval not in (None, 1)
            or not self.rate_matches or self.short_count
        ):
            return "Check VSync"
        if (
            self.sample.swap_interval is None or self.sample.vsync_requested is None
            or not self.stable
        ):
            return "Unconfirmed"
        return "Consistent"

    @property
    def variable_refresh(self) -> str:
        if self.mode.dynamic_refresh_enabled:
            return "Windows DRR on"
        if self.driver.permitted:
            return "Check driver"
        if not self.mode.dynamic_refresh_known or self.driver.permitted is None:
            return "Unconfirmed"
        return "Disabled in settings"

    @property
    def windows_drr(self) -> str:
        if self.mode.dynamic_refresh_enabled:
            return "On"
        return "Off" if self.mode.dynamic_refresh_known else "Unknown"


def assess_flips(
    mode: WindowsDisplayMode, size: tuple[int, int], driver: AdaptiveSync,
    sample: FlipSample, started: datetime,
) -> DisplayReport:
    stamps = sample.timestamps_s
    if len(stamps) < 3 or not all(isfinite(t) for t in stamps):
        raise ValueError("Incomplete display timing sample. Run the check again.")
    expected_ms = 1000 / mode.hz
    tolerance = _clock_roundoff_ms(sample) / expected_ms
    frames = []
    for index, (before, after) in enumerate(pairwise(stamps), 1):
        duration_ms = (after - before) * 1000
        elapsed_ms = (after - stamps[0]) * 1000
        if duration_ms <= 0 or not isfinite(elapsed_ms):
            raise ValueError("Invalid display clock readings. Run the check again.")
        multiple = duration_ms / expected_ms
        # Keep exact half periods inclusive and round ties up for missed refreshes.
        # Only the classification uses the tolerance. All measurements stay raw.
        half = floor(multiple) + 0.5
        if isclose(multiple, half, rel_tol=0, abs_tol=tolerance):
            multiple = half
        short = multiple < SHORT_MULTIPLE
        late = multiple > LATE_MULTIPLE
        frames.append(FrameInterval(
            elapsed_ms, duration_ms, elapsed_ms - index * expected_ms, short, late,
            floor(multiple + 0.5) - 1 if late else 0,
        ))
    return DisplayReport(
        started, mode, size, driver, sample, tuple(frames),
        len(frames) * 1000 / frames[-1].elapsed_ms,
        pstdev(frame.duration_ms for frame in frames),
    )


def _verify_selection(selected: WindowsMonitor) -> WindowsDisplayMode:
    current = next((
        item for item in query_windows_monitor_choices()
        if item.device_name.casefold() == selected.device_name.casefold()
    ), None)
    if current != selected or selected.mode is None or (
        selected.mode.display_device_name.casefold() != selected.device_name.casefold()
    ):
        raise RuntimeError(
            "The selected display or its mode changed. "
            "Refresh the display list and choose the monitor again."
        )
    return selected.mode


def check_display(selected: WindowsMonitor, cancel: Event) -> DisplayReport | None:
    """One explicit run, with no launch, project, trigger or recording state."""
    if cancel.is_set():
        return None
    mode = _verify_selection(selected)
    size = selected.pixel_width, selected.pixel_height
    driver = query_adaptive_sync(selected.device_name)
    started = datetime.now(UTC)
    sample = capture_display_flips(native_windows_mode(mode), size, cancel)
    if sample is None or cancel.is_set():
        return None
    _verify_selection(selected)
    return assess_flips(mode, size, driver, sample, started)


def _setting(value: bool | None) -> str:
    return "Unknown" if value is None else "Yes" if value else "No"


def export_display_csv(path: Path, report: DisplayReport) -> None:
    """Opt-in Excel CSV with a summary followed by one row per measured interval."""
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    mode, sample = report.mode, report.sample
    display = mode.display_device_name
    if display.lstrip().startswith(("=", "+", "-", "@")):
        display = "'" + display
    writer.writerows((
        ("FPVS Studio display timing", "Neutral fullscreen screen flips"),
        ("Start UTC", report.started_utc.isoformat()),
        ("Windows display", display),
        ("Width px", report.size[0]), ("Height px", report.size[1]),
        ("Mode numerator", mode.numerator), ("Mode denominator", mode.denominator),
        ("Windows Hz", mode.hz), ("Signal Hz", mode.signal_refresh_hz or "Unknown"),
        ("Observed Hz", report.measured_hz), ("Expected interval ms", report.expected_ms),
        ("Warm-up flips excluded", sample.warmup_flips),
        ("Measured intervals", len(report.frames)),
        ("Elapsed ms", report.frames[-1].elapsed_ms),
        ("VSync", report.vsync), ("Wait for blanking", _setting(sample.wait_blanking)),
        ("VSync requested", _setting(sample.vsync_requested)),
        ("WGL swap interval", "Unknown" if sample.swap_interval is None else sample.swap_interval),
        ("Variable refresh", report.variable_refresh), ("Windows DRR", report.windows_drr),
        ("Driver", report.driver.source),
        ("Adaptive sync allowed", _setting(report.driver.permitted)),
        ("Frame stability", "Stable" if report.stable else "Review"),
        ("Jitter SD ms", report.jitter_ms), ("Final drift ms", report.drift_ms),
        ("Short intervals", report.short_count), ("Late intervals", report.late_count),
        ("Estimated missed refreshes", report.estimated_misses),
        ("Short below ms", SHORT_MULTIPLE * report.expected_ms),
        ("Late above ms", LATE_MULTIPLE * report.expected_ms),
        ("Jitter limit ms", JITTER_LIMIT_MS), ("Drift limit ms", report.expected_ms),
        ("Rate tolerance percent", 100 * PSYCHOPY_STABILITY_RELATIVE_TOLERANCE),
        ("Scope", "Host flip times and settings only. Panel timing and active VRR unverified."),
        (),
        ("Interval", "Elapsed ms", "Interval ms", "Error ms", "Cumulative drift ms",
         "Short", "Late", "Estimated missed refreshes"),
    ))
    for index, frame in enumerate(report.frames, 1):
        writer.writerow((
            index, frame.elapsed_ms, frame.duration_ms, frame.duration_ms - report.expected_ms,
            frame.drift_ms, int(frame.short), int(frame.late), frame.estimated_misses,
        ))
    atomic_text_write(path, "\ufeff" + stream.getvalue(), newline="")
