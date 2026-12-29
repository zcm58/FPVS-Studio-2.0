"""Frame-conversion helpers for the fixation engagement task. Compiler and validation use
these calculations to translate editable fixation settings into frame-based constraints
compatible with RunSpec timing. The module owns timing math only; realized scheduling,
scoring, and participant feedback stay in compiler or runtime layers."""

from __future__ import annotations

import math
from decimal import Decimal


def milliseconds_to_frames(milliseconds: int, refresh_hz: float) -> int:
    """Convert a millisecond duration to a positive frame count when needed."""

    if milliseconds <= 0:
        return 0
    return math.ceil(milliseconds * Decimal(str(refresh_hz)) / 1000)


def seconds_to_frames(seconds: float, refresh_hz: float) -> int:
    """Convert a second duration to a positive frame count when needed."""

    if seconds <= 0:
        return 0
    return math.ceil(Decimal(str(seconds)) * Decimal(str(refresh_hz)))


def onset_frame_bounds(
    total_frames: int, refresh_hz: float, earliest: float, latest: float,
) -> tuple[int, int]:
    """Inclusive frame bounds for times measured backwards from the terminal flip."""

    rate = Decimal(str(refresh_hz))
    return (
        total_frames - math.floor(Decimal(str(earliest)) * rate),
        total_frames - math.ceil(Decimal(str(latest)) * rate),
    )


def response_tail_frames(
    target_duration_frames: int, min_gap_frames: int, response_window_frames: int,
) -> int:
    """Additional space beyond the last target and its normal trailing gap."""

    return max(0, response_window_frames - target_duration_frames - min_gap_frames)


def fixation_start_spacing(
    target_duration_frames: int, min_gap_frames: int, response_window_frames: int,
    *, peripheral: bool,
) -> int:
    """Separate visible changes and protect each scored peripheral response."""

    return max(
        target_duration_frames + max(1, min_gap_frames),
        response_window_frames if peripheral else 0,
    )


def required_fixation_frames(
    *,
    color_change_count: int,
    target_duration_frames: int,
    min_gap_frames: int,
    response_window_frames: int = 0,
    peripheral: bool = False,
) -> int:
    """Return minimum frames required to fit color changes within one condition run."""

    if color_change_count <= 0:
        return min_gap_frames
    spacing = fixation_start_spacing(
        target_duration_frames, min_gap_frames, response_window_frames, peripheral=peripheral,
    )
    last_target = max(target_duration_frames + min_gap_frames, response_window_frames)
    return min_gap_frames + (color_change_count - 1) * spacing + last_target


def max_supported_color_changes(
    *,
    total_frames: int,
    target_duration_frames: int,
    min_gap_frames: int,
    response_window_frames: int = 0,
    peripheral: bool = False,
) -> int:
    """Return max color changes that fit one condition run under min-gap rules."""

    if total_frames <= 0 or target_duration_frames <= 0:
        return 0
    spacing = fixation_start_spacing(
        target_duration_frames, min_gap_frames, response_window_frames, peripheral=peripheral,
    )
    last_target = max(target_duration_frames + min_gap_frames, response_window_frames)
    available = total_frames - min_gap_frames - last_target
    return max(0, 1 + available // spacing)


def minimum_cycles_required(
    *,
    required_frames: int,
    frames_per_stimulus: int,
    oddball_every_n: int,
    condition_repeat_count: int,
) -> tuple[int, int]:
    """Return minimum oddball cycles needed as total and per-condition-repeat counts."""

    frames_per_cycle = frames_per_stimulus * oddball_every_n
    minimum_total_cycles = max(1, math.ceil(required_frames / frames_per_cycle))
    minimum_cycles_per_repeat = max(
        1,
        math.ceil(minimum_total_cycles / max(1, condition_repeat_count)),
    )
    return minimum_total_cycles, minimum_cycles_per_repeat
