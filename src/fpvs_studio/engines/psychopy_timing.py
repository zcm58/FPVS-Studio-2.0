"""Timing helpers for the PsychoPy engine."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from math import fsum, isfinite
from sys import float_info
from typing import Any

from fpvs_studio.core.execution import FrameIntervalRecord, PlaybackCadence
from fpvs_studio.core.run_spec import RunSpec

WARMUP_SETTLE_FRAMES = 30
# Keep the existing compositor settling allowance, then observe six stable intervals.
# An authored lead-in is a separate minimum and always runs in full.
DEFAULT_WARMUP_FRAMES = WARMUP_SETTLE_FRAMES + 6


def measure_window_refresh_hz(window: Any) -> float:
    """Measure a PsychoPy window's stable actual frame rate."""

    get_actual_frame_rate = getattr(window, "getActualFrameRate", None)
    if not callable(get_actual_frame_rate):
        raise RuntimeError("PsychoPy cannot measure the connected display refresh rate.")
    measured = get_actual_frame_rate(
        nIdentical=20,
        nMaxFrames=240,
        nWarmUpFrames=60,
        threshold=0.5,
        infoMsg="FPVS Studio is measuring this display's refresh rate...",
    )
    if measured is None:
        raise RuntimeError(
            "PsychoPy could not obtain a stable display refresh measurement. "
            "Close other graphics-intensive applications and try again."
        )
    try:
        measured_hz = float(measured)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("PsychoPy returned an invalid display refresh measurement.") from exc
    if not isfinite(measured_hz) or measured_hz <= 0:
        raise RuntimeError("PsychoPy returned an invalid display refresh measurement.")
    return measured_hz


@dataclass(frozen=True)
class TimingConfig:
    strict_timing: bool
    strict_timing_warmup: bool
    expected_interval_s: float
    miss_threshold_multiplier: float
    miss_threshold_s: float
    warmup_frames: int
    warmup_settle_frames: int


def completion_screen_seconds(options: Mapping[str, object]) -> float:
    duration = options.get("completion_screen_seconds", 0.5)
    if (isinstance(duration, bool) or not isinstance(duration, (int, float))
            or not 0 <= duration <= float_info.max):
        raise ValueError("completion_screen_seconds must be a finite non-negative number.")
    return float(duration)


def validate_timing_options(options: Mapping[str, object]) -> tuple[bool, bool, float, int]:
    """Check explicit overrides before opening a recorder or starting playback."""
    strict = options.get("strict_timing", True)
    warmup_qc = options.get("strict_timing_warmup", True)
    if not isinstance(strict, bool):
        raise ValueError("strict_timing must be a boolean.")
    if not isinstance(warmup_qc, bool):
        raise ValueError("strict_timing_warmup must be a boolean.")
    multiplier = options.get("timing_miss_threshold_multiplier", 1.5)
    if not isinstance(multiplier, (int, float)) or not 1.0 < multiplier <= float_info.max:
        raise ValueError("timing_miss_threshold_multiplier must be finite and greater than 1.0.")
    warmup = options.get("timing_warmup_frames", DEFAULT_WARMUP_FRAMES)
    if type(warmup) is not int or warmup < 0:
        raise ValueError("timing_warmup_frames must be a non-negative integer.")
    completion_screen_seconds(options)
    return strict, warmup_qc, float(multiplier), warmup


def timing_config_for_run(
    run_spec: RunSpec,
    runtime_options: Mapping[str, object],
) -> TimingConfig:
    """Resolve runtime timing-QC settings for one run."""

    strict_timing, strict_timing_warmup, multiplier, warmup_frames = validate_timing_options(
        runtime_options,
    )
    expected_interval_s = 1.0 / run_spec.display.refresh_hz
    return TimingConfig(
        strict_timing=strict_timing,
        strict_timing_warmup=strict_timing_warmup,
        expected_interval_s=expected_interval_s,
        miss_threshold_multiplier=multiplier,
        miss_threshold_s=expected_interval_s * multiplier,
        warmup_frames=warmup_frames,
        warmup_settle_frames=min(WARMUP_SETTLE_FRAMES, warmup_frames),
    )


def timing_violation_reason(
    *,
    phase: str,
    frame_index: int,
    interval_s: float,
    timing_config: TimingConfig,
) -> str:
    """Build the strict-timing violation message."""

    return (
        "Strict timing QC flagged playback during "
        f"{phase}: frame interval at index {frame_index} was {interval_s:.6f} s, "
        f"exceeding {timing_config.miss_threshold_multiplier:.2f}x expected "
        f"{timing_config.expected_interval_s:.6f} s."
    )


def estimate_refresh_hz(
    intervals: list[float],
    *,
    fallback_intervals: list[float] | None = None,
) -> float | None:
    """Estimate measured refresh rate from frame intervals."""

    source_intervals = [interval for interval in intervals if interval > 0]
    if not source_intervals and fallback_intervals is not None:
        source_intervals = [interval for interval in fallback_intervals if interval > 0]
    if not source_intervals:
        return None
    return 1.0 / (sum(source_intervals) / len(source_intervals))


def measure_playback_cadence(
    run_spec: RunSpec,
    *,
    completed_frames: int,
    frame_intervals: Sequence[FrameIntervalRecord],
    flip_timestamps_complete: bool,
) -> PlaybackCadence:
    """Measure a complete stream from the first flip through the terminal flip."""
    total_frames = run_spec.display.total_frames
    refresh_hz = run_spec.display.refresh_hz
    expected_duration_s = total_frames / refresh_hz
    if not total_frames or completed_frames != total_frames:
        return PlaybackCadence(
            status="incomplete_playback", expected_duration_s=expected_duration_s,
        )
    if (
        not flip_timestamps_complete
        or len(frame_intervals) != total_frames
        or any(
            interval.frame_index != index
            or not isfinite(interval.interval_s)
            or interval.interval_s <= 0
            for index, interval in enumerate(frame_intervals)
        )
    ):
        return PlaybackCadence(
            status="incomplete_flip_timing", expected_duration_s=expected_duration_s,
        )

    durations = [interval.interval_s for interval in frame_intervals]
    observed_duration_s = fsum(durations)
    duration_error_ms = 1000 * (observed_duration_s - expected_duration_s)
    elapsed_s = 0.0
    earliest_offset_ms = min(0.0, duration_error_ms)
    latest_offset_ms = max(0.0, duration_error_ms)
    for boundary in range(1, total_frames):
        elapsed_s += durations[boundary - 1]
        offset_ms = 1000 * (elapsed_s - boundary / refresh_hz)
        earliest_offset_ms = min(earliest_offset_ms, offset_ms)
        latest_offset_ms = max(latest_offset_ms, offset_ms)

    return PlaybackCadence(
        status="measured",
        expected_duration_s=expected_duration_s,
        observed_duration_s=observed_duration_s,
        duration_error_ms=duration_error_ms,
        observed_refresh_hz=total_frames / observed_duration_s,
        observed_oddball_hz=_measure_oddball_hz(run_spec, durations),
        earliest_offset_ms=earliest_offset_ms,
        latest_offset_ms=latest_offset_ms,
    )


def _measure_oddball_hz(run_spec: RunSpec, durations: list[float]) -> float | None:
    if run_spec.detection is not None:
        # Even equally spaced targets are separated by self-paced questions.
        return None
    frames = [
        event.frame_index for event in run_spec.trigger_events if event.label == "oddball_onset"
    ]
    if len(frames) < 2 or not 0 <= frames[0] < frames[-1] < len(durations):
        return None
    gap = frames[1] - frames[0]
    if gap <= 0 or any(right - left != gap for left, right in pairwise(frames)):
        return None
    return (len(frames) - 1) / fsum(durations[frames[0] : frames[-1]])
