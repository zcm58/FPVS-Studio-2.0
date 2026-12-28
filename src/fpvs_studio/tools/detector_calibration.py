"""Identify the untimed Studio check in an independent, finalized recording.

The preview is only a polarity and level reference. It cannot measure trigger
latency, calibrate luminance, or adjust an external comparator voltage.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from math import ceil, isfinite
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from fpvs_studio.core.optical_marker import preview_steps
from fpvs_studio.tools.biosemi_status import SignalCapture, StatusEvents, read_status
from fpvs_studio.tools.biosemi_status import analog_channels as _bdf_channels
from fpvs_studio.tools.timing_csv import is_sample_csv, read_samples

_DWELLS = tuple(seconds for _, seconds in preview_steps("auto"))
_DURATION = sum(_DWELLS)
_CALIBRATION_LIMIT = 2_000_000
_WAVEFORM_LIMIT = 5_000_000
_SENSOR_PREFIXES = ("erg", "aux", "photo", "light", "diode", "sensor")


@dataclass(frozen=True, slots=True)
class Calibration:
    ok: bool
    message: str
    sample_rate_hz: float
    active_low: bool | None = None
    detector_mask: int | None = None
    detector_threshold: float | None = None
    channel: str | None = None
    units: str | None = None
    dark_level: float | None = None
    white_level: float | None = None
    first_light_sample: int | None = None

    # These display fields stay in the wizard, outside the saved scalar settings.
    trace: tuple[tuple[float, float], ...] = field(default=(), repr=False)
    issue: str = ""
    recovery: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            item.name: getattr(self, item.name)
            for item in fields(self)
            if item.name not in {"trace", "issue", "recovery"}
        }


def _trace(
    values: NDArray[np.float64] | NDArray[np.bool_], first: int, hz: float
) -> tuple[tuple[float, float], ...]:
    """Display only the matched check, with the first light transition at two seconds.

    Each bucket keeps the samples at its minimum and maximum in time order.
    This limits the graph to 484 points while retaining isolated excursions.
    No interpolation, filtering or change to the calibration data is involved.
    """
    start = max(0, first - int(_DWELLS[0] * hz))
    stop = min(len(values), first + ceil((_DURATION - _DWELLS[0]) * hz))
    stride = ceil((stop - start) / 240)
    indices = {start, first - 1, first, stop - 1}
    for i in range(start, stop, stride):
        window = values[i : min(i + stride, stop)]
        indices.add(i + int(window.argmin()))
        indices.add(i + int(window.argmax()))
    return tuple(((i - first) / hz + _DWELLS[0], float(values[i])) for i in sorted(indices))


def analog_channels(path: Path) -> list[str]:
    """List unique BDF channels compatible with Status, offering likely sensors first."""
    if is_sample_csv(path):
        return []
    return sorted(_bdf_channels(path), key=lambda s: not s.casefold().startswith(_SENSOR_PREFIXES))


def read_waveform_with_codes(
    path: Path,
    *,
    channel: str | None = None,
    start_sample: int = 0,
    stop_sample: int | None = None,
    code_mask: int = 0xFF,
) -> tuple[float, list[float], list[tuple[int, int]]]:
    """Return native Hz, physical samples and absolute trigger entries from one grid."""
    capture = SignalCapture(_WAVEFORM_LIMIT, keep_codes=True)
    if is_sample_csv(path):
        if channel is not None:
            raise ValueError("A sample CSV uses its detector column. Clear the BDF channel.")
        data, schema = read_samples(
            path,
            start_sample=start_sample,
            stop_sample=stop_sample,
            code_mask=code_mask,
            capture=capture,
        )
        if schema != "csv_analog":
            raise ValueError("Use an analog detector CSV for waveform analysis.")
    else:
        if not channel or channel.casefold() == "status":
            raise ValueError("Select the analog BDF detector channel for waveform analysis.")
        data = read_status(
            path,
            start_sample=start_sample,
            stop_sample=stop_sample,
            channel=channel,
            code_mask=code_mask,
            capture=capture,
        )
    return data.sample_rate_hz, capture.values, data.triggers


def read_waveform(
    path: Path,
    *,
    channel: str | None = None,
    start_sample: int = 0,
    stop_sample: int | None = None,
) -> tuple[float, list[float]]:
    """Physical-level samples without filtering, thresholding or resampling."""
    rate, values, _ = read_waveform_with_codes(
        path, channel=channel, start_sample=start_sample, stop_sample=stop_sample
    )
    return rate, values


def _first_edges(high: NDArray[np.bool_], hz: float) -> list[int]:
    """Check consecutive raw edges, allowing a little display scheduling variation.

    Extra time before the first black frame and after the final white frame is
    allowed. A single extra crossing *inside* the train breaks the match.
    """
    edges = np.flatnonzero(high[1:] != high[:-1]) + 1
    span = len(_DWELLS) - 1
    if len(edges) < span:
        return []
    gaps = np.diff(np.concatenate(([0], edges, [len(high)])))
    count = len(edges) - span + 1
    tolerance = hz * 0.12 + 1
    good = gaps[:count] >= hz * _DWELLS[0] - tolerance
    good &= gaps[span:] >= hz * _DWELLS[-1] - tolerance
    elapsed = 0
    for i, dwell in enumerate(_DWELLS[1:-1], 1):
        elapsed += dwell
        good &= np.abs(gaps[i : i + count] - dwell * hz) <= tolerance
        good &= np.abs(edges[i : i + count] - edges[:count] - elapsed * hz) <= tolerance
    return [int(edges[i]) for i in np.flatnonzero(good)[:2]]


def _analog_matches(values: NDArray[np.float64], data: StatusEvents) -> list[Calibration]:
    """Use local plateaus so pre/post-recording levels cannot set the cutoff."""
    hz = data.sample_rate_hz
    found: dict[int, Calibration] = {}
    # Two consecutive candidate windows overlap by nine seconds. Estimate the
    # two levels well inside their plateaus, then verify the final cutoff raw.
    for second in range(max(1, ceil(len(values) / hz - _DURATION) + 1)):
        lo = max(0, round((second - 1) * hz))
        hi = round((second + _DURATION + 1) * hz)
        block = values[lo:hi]
        core = values[round(second * hz) : round((second + _DURATION) * hz)]
        lower, upper = np.percentile(core, [20, 80])
        if upper == lower:
            continue
        for edge in _first_edges(block >= (lower / 2 + upper / 2), hz):
            dark: list[NDArray[np.float64]] = []
            white: list[NDArray[np.float64]] = []
            origin = edge / hz - _DWELLS[0]
            for i, duration in enumerate(_DWELLS):
                start = round((origin + 0.25) * hz)
                stop = round((origin + duration - 0.25) * hz)
                (white if i % 2 else dark).append(block[start:stop])
                origin += duration
            low, high = np.concatenate(dark), np.concatenate(white)
            black_level, white_level = float(np.median(low)), float(np.median(high))
            distance = abs(white_level - black_level)
            cutoff = black_level / 2 + white_level / 2
            if not isfinite(distance) or not distance:
                continue
            # At least 99% of each plateau must stay well away from the
            # midpoint. Neither a rail switch nor an analog ADC is a light meter.
            if any(
                np.percentile(np.abs(group - level), 99) > 0.35 * distance
                for group, level in ((low, black_level), (high, white_level))
            ):
                continue
            inverted = white_level < black_level
            bright = block <= cutoff if inverted else block >= cutoff
            verified = [
                x for x in _first_edges(bright, hz) if bright[x] and abs(x - edge) <= 0.12 * hz
            ]
            if len(verified) != 1:
                continue
            first = lo + verified[0]
            if first in found:
                continue
            sensor = data.channel or "detector column"
            polarity = "falls" if inverted else "rises"
            found[first] = Calibration(
                True,
                f"Signal found on {sensor}. It {polarity} in light. "
                f"Use a cutoff of {cutoff:.6g} {data.units or 'recorded units'}.",
                hz,
                inverted,
                detector_threshold=cutoff,
                channel=data.channel,
                units=data.units,
                dark_level=black_level,
                white_level=white_level,
                first_light_sample=first,
                trace=_trace(values, first, hz),
            )
            if len(found) > 1:
                return list(found.values())
    return list(found.values())


def _calibrate(path: Path, channel: str | None) -> Calibration:
    csv = is_sample_csv(path)
    explicit = channel is not None
    if csv and explicit:
        raise ValueError("Clear the BDF channel to calibrate a sample CSV.")
    if channel and channel.casefold() == "status":
        channel = None
    capture = SignalCapture(_CALIBRATION_LIMIT)
    if csv:
        data, schema = read_samples(path, capture=capture)
    else:
        data = read_status(path, channel=channel, capture=capture)
        schema = "bdf_analog" if channel else "bdf_status"
    hz = data.sample_rate_hz
    if hz < 10:
        return Calibration(
            False,
            "The recording has too few samples per second.",
            hz,
            issue="sample_rate",
            recovery="Set the recorder to at least 10 Hz and repeat the detector check.",
        )
    if data.sample_count < (_DURATION - 0.15) * hz:
        return Calibration(
            False,
            "The recording is shorter than the 10-second check.",
            hz,
            issue="too_short",
            recovery="Start saving before the check and wait for the patch to finish.",
        )
    if len(capture.values) > 120 * hz:
        return Calibration(
            False,
            "The recording is longer than two minutes.",
            hz,
            issue="too_long",
            recovery="Choose the short calibration file or record one new 10-second check.",
        )
    matches: list[Calibration] = []
    changed = False
    if schema.endswith("_analog"):
        changed = min(capture.values) != max(capture.values)
        matches = _analog_matches(np.asarray(capture.values, dtype=float), data)
    else:
        words = np.asarray(capture.values, dtype=np.uint32)
        logical = schema == "csv_logical"
        bits = [0] if logical else range(8, 32 if csv else 16)
        for bit in bits:
            mask = 1 << bit
            high = (words & mask) != 0
            changed |= bool(np.any(high != high[0]))
            for first in _first_edges(high, hz):
                active_low = not bool(high[first])
                if logical and active_low:
                    return Calibration(
                        False,
                        "The light column is reversed.",
                        hz,
                        issue="polarity",
                        recovery="Export the light column with 1 for light and 0 for dark.",
                    )
                polarity = "low" if active_low else "high"
                label = "Light column" if logical else f"Input {bit + 1}"
                matches.append(
                    Calibration(
                        True,
                        f"{label} matches the check. The signal goes {polarity} in light.",
                        hz,
                        active_low,
                        detector_mask=None if logical else mask,
                        first_light_sample=first,
                        trace=_trace(high, first, hz),
                    )
                )
    if not csv and not explicit and len(matches) < 2:
        # Never hunt through arbitrary EEG channels. Only inspect labeled sensors.
        sensors = [
            name for name in analog_channels(path) if name.casefold().startswith(_SENSOR_PREFIXES)
        ]
        if len(sensors) > 8:
            return Calibration(
                False,
                "Several sensor channels are available.",
                hz,
                issue="ambiguous",
                recovery="In advanced settings, choose Status or enter one detector channel.",
            )
        for name in sensors:
            signal = SignalCapture(_CALIBRATION_LIMIT)
            analog = read_status(path, channel=name, capture=signal)
            changed |= min(signal.values) != max(signal.values)
            matches.extend(_analog_matches(np.asarray(signal.values, dtype=float), analog))
            if len(matches) > 1:
                break
    if len(matches) > 1:
        return Calibration(
            False,
            "More than one signal or check matched the pattern.",
            hz,
            issue="ambiguous",
            recovery="Record a single check with one detector or select its channel manually.",
        )
    if matches:
        return matches[0]
    if not changed:
        return Calibration(
            False,
            "The signal stayed flat.",
            hz,
            issue="flat",
            recovery="Center the sensor over the patch. Check its connection and repeat.",
        )
    return Calibration(
        False,
        "The signal was noisy or incomplete.",
        hz,
        issue="unstable",
        recovery="Shield the sensor from room light and record the full check again.",
    )


def calibrate(path: Path, *, channel: str | None = None) -> Calibration:
    """Match one automatic preview in a finalized BDF or synchronized sample CSV."""
    before = path.stat()
    result = _calibrate(path, channel)
    after = path.stat()
    if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
        after.st_dev,
        after.st_ino,
        after.st_size,
        after.st_mtime_ns,
    ):
        raise ValueError("The calibration file changed. Stop saving, close the file and retry.")
    return result
