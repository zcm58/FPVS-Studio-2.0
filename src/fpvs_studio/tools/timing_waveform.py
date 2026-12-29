"""Compare a grayscale envelope command to an analog detector on the trigger clock.

The square tracks the frame-derived contrast command. It cannot establish stimulus
visibility or absolute luminance. Signal span uses the detector’s recorded units.
Positive phase and lag mean light follows the command, modulo one cycle. Rise and
fall characterize the modulated envelope. A step response needs a separate test.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from fpvs_studio.tools.detector_calibration import read_waveform_with_codes
from fpvs_studio.tools.timing_logs import Row, file_digest

_Vector = NDArray[np.float64]


def _command(path: Path, info: Row) -> _Vector:
    """Read the actual quantized draw commands. Do not synthesize an ideal sine."""
    if file_digest(path) != info["plan_sha256"]:
        raise ValueError("The waveform frame plan has changed. Restore the original file.")
    period = info["frames_per_stimulus"]
    frames = info["expected_frames"]
    if (
        info.get("state") != "completed"
        or info.get("completed_frames") != frames
        or period < 4
        or frames % period
        or frames < 8 * period
    ):
        raise ValueError("Use a complete sinusoidal test with at least eight images.")
    cycle: list[int] = []
    count = 0
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            level = int(row["commanded_level"])
            if int(row["frame_index"]) != count or not 0 <= level <= 255:
                raise ValueError("Invalid waveform command. Check the frame plan.")
            if count < period:
                cycle.append(level)
            elif cycle[count % period] != level:
                raise ValueError("This waveform needs a repeating per-image contrast ramp.")
            count += 1
    if count != frames or len(set(cycle)) < 3:
        raise ValueError("Choose the original grayscale waveform plan for this test.")
    return np.asarray(cycle, dtype=float)


def _peak(spectrum: _Vector, step: float) -> float:
    """Sub-bin peak estimate for a Hann window, excluding DC."""
    peak = int(np.argmax(spectrum[1:])) + 1
    if peak == 1 or peak == len(spectrum) - 1:
        raise ValueError("No resolvable optical peak. Check the channel and sampling rate.")
    left, center, right = np.log(np.maximum(spectrum[peak - 1 : peak + 2], 1e-30))
    curvature = left - 2 * center + right
    offset = 0.5 * (left - right) / curvature if curvature else 0.0
    return float((peak + offset) * step)


def _mean_cycle(values: _Vector, period_samples: float, bins: int) -> _Vector:
    """Average observed samples by phase without inventing intermediate samples."""
    phase = np.arange(values.size) * (bins / period_samples)
    indices = (phase + 0.5).astype(np.int64) % bins
    counts = np.bincount(indices, minlength=bins)
    if not counts.all():
        raise ValueError("Not enough samples to resolve the optical ramp.")
    return np.bincount(indices, weights=values, minlength=bins) / counts


def _transitions(cycle: _Vector, hz: float) -> tuple[float, float]:
    """10–90% and 90–10% crossing times in an average cycle."""
    rolled = np.roll(cycle, -int(cycle.argmin()))
    rolled = (rolled - rolled.min()) / np.ptp(rolled)
    peak = int(rolled.argmax())

    def span(v: _Vector) -> float:
        def crossing(value: float) -> float:
            i = int(np.argmax(v >= value))
            return float(i - 1 + (value - v[i - 1]) / (v[i] - v[i - 1]))

        return (crossing(0.9) - crossing(0.1)) * 1000 / (hz * len(cycle))

    return span(rolled[: peak + 1]), span(np.r_[rolled[0], rolled[: peak - 1 : -1]])


def _spectra(reference: _Vector, signal: _Vector, rate: float, target: float) -> Row:
    """Hann spectra in percent of each signal's strongest AC component."""
    length = len(signal)
    nfft = 1 << (length - 1).bit_length()
    step = rate / nfft
    window = np.hanning(length)

    def spectrum(values: _Vector) -> _Vector:
        data = np.abs(np.fft.rfft((values - values.mean()) * window, nfft))
        data[0] = 0.0
        if data.max() <= 0 or not np.isfinite(data).all():
            raise ValueError("No measurable light variation. Check detector placement.")
        return np.asarray(data * (100.0 / data.max()), dtype=float)

    recorded = spectrum(signal)
    observed = _peak(recorded, step)
    if round(rate / observed) < 8 or observed * length / rate < 4:
        raise ValueError("Check for a slow drift or undersampled signal. Use a faster recorder.")
    planned = spectrum(reference)
    # Compare like estimates. Even an exact optical copy can have a fitted peak
    # slightly off the command frequency in a short, non-integral detector grid.
    sampled_peak = _peak(planned, step)
    count = min(10, int((rate / 2 - step) / max(sampled_peak, observed)))

    def harmonics(data: _Vector, hz: float) -> _Vector:
        positions = np.arange(1, count + 1) * (hz / step)
        bins = np.rint(positions).astype(int)
        offsets = positions - bins
        left, center, right = (
            np.log(np.maximum(data[bins + delta], 1e-30)) for delta in (-1, 0, 1)
        )
        # Same three-bin log parabola used for the dominant peak.
        height = center + offsets * (right - left + offsets * (left - 2 * center + right)) / 2
        return np.asarray(100 * np.exp(height - height[0]), dtype=float)

    expected = harmonics(planned, sampled_peak)
    measured = harmonics(recorded, observed)
    # Keep common bins and the strongest line of each series in every plot bucket.
    size = min(len(planned), int(10.5 * max(target, observed) / step) + 1)
    stride = math.ceil(size / 320)
    offsets = np.arange(0, size, stride)
    retained = [offsets]
    for line in (planned, recorded):
        maxima = [i + line[i : i + stride].argmax() for i in offsets]
        retained.append(np.asarray(maxima))
    indices = np.unique(np.concatenate(retained))
    return {
        "measured_hz": observed,
        "sampled_plan_hz": sampled_peak,
        "planned_thd_pct": float(np.linalg.norm(expected[1:])),
        "thd_pct": float(np.linalg.norm(measured[1:])),
        "harmonics": [
            {
                "order": i,
                "planned_pct": float(a),
                "measured_pct": float(b),
                "planned_hz": target * i,
                "sampled_plan_hz": sampled_peak * i,
                "measured_hz": observed * i,
            }
            for i, (a, b) in enumerate(zip(expected, measured, strict=True), 1)
        ],
        "frequency_resolution_hz": rate / length,
        "spectrum_hz": (indices * step).tolist(),
        "planned_spectrum": planned[indices].tolist(),
        "measured_spectrum": recorded[indices].tolist(),
    }


def _measure(
    cycle: _Vector,
    raw: _Vector,
    refresh: float,
    rate: float,
    active_low: bool,
    dark_level: float | None,
    white_level: float | None,
    warnings: list[str],
) -> Row:
    planned_hz = refresh / len(cycle)
    period_samples = rate / planned_hz
    if period_samples < 8:
        raise ValueError("Waveform analysis needs at least eight detector samples per image.")
    if not np.isfinite(raw).all():
        raise ValueError("The analog channel contains non-finite readings.")
    # Exclude the first and last image so black boundaries do not drive the spectrum.
    trim = math.ceil(period_samples)
    recorded = raw[trim:-trim]
    samples = np.arange(trim, len(raw) - trim)
    frames = np.floor(samples * refresh / rate + 1e-10).astype(np.int64)
    reference = cycle[frames % len(cycle)]
    del samples, frames
    plan_low, plan_high = np.percentile(reference, [0.5, 99.5])
    if plan_high <= plan_low:
        raise ValueError("The detector grid cannot resolve the planned optical ramp.")
    reference = (reference - plan_low) / (plan_high - plan_low)
    low, high = np.percentile(recorded, [0.5, 99.5])
    span = float(high - low)
    if not math.isfinite(span) or span <= 0 or len(np.unique(recorded[:100000])) < 3:
        raise ValueError("A varying analog signal is required. Check the detector and channel.")
    light = (high - recorded) / span if active_low else (recorded - low) / span
    depth = None
    if dark_level is not None and white_level is not None:
        delta = white_level - dark_level
        if not math.isfinite(delta) or not delta or (delta < 0) != active_low:
            raise ValueError("Check the analog calibration polarity and recorded levels.")
        depth = 100.0 * span / abs(delta)
    elif dark_level is not None or white_level is not None:
        raise ValueError("Supply both dark and white calibration levels or leave both blank.")

    result = _spectra(reference, light, rate, planned_hz)
    observed_hz = result["measured_hz"]
    bins = int(period_samples)
    ideal = _mean_cycle(reference, period_samples, bins)
    phase = lag = ramp_error = None
    if abs(observed_hz - planned_hz) * len(light) / rate > 0.25:
        warnings.append(
            "The dominant frequency departs by more than a quarter cycle across the "
            "analysis window. A single phase delay and aligned ramp error are unavailable."
        )
        observed_period = rate / observed_hz
        actual = _mean_cycle(light, observed_period, int(observed_period))
        cycle_hz = observed_hz
    else:
        # Use the same frequency and sample origin for both timing estimates.
        actual = _mean_cycle(light, period_samples, bins)
        ideal_fft = np.fft.rfft(ideal)
        phase = float(np.angle(ideal_fft[1] * np.fft.rfft(actual)[1].conjugate(), deg=True))
        lag = 1000.0 * phase / (360.0 * planned_hz)
        # Shift detector samples before folding. Rolling a binned cycle can
        # misalign identical ramps when the period spans a fractional sample.
        shift = round(phase * period_samples / 360.0)
        if shift:
            overlap = len(light) - abs(shift)
            left, right = max(0, -shift), max(0, shift)

            def aligned_cycle(values: _Vector, start: int) -> _Vector:
                # Unpaired endpoints can change the percentile range even
                # when the two ramps match exactly on the shared interval.
                shared = values[start : start + overlap]
                low, high = np.percentile(shared, [0.5, 99.5])
                if high <= low:
                    raise ValueError("No measurable ramp over the aligned detector samples.")
                return _mean_cycle((shared - low) / (high - low), period_samples, bins)

            ideal = aligned_cycle(reference, left)
            actual = aligned_cycle(light, right)
        cycle_hz = planned_hz
        ramp_error = float(np.sqrt(np.mean((ideal - actual) ** 2)) * 100)
    if abs(np.fft.rfft(actual)[1]) / len(actual) < 0.025:
        raise ValueError("No stable optical cycle detected. Check placement, gain and recording.")
    rise, fall = _transitions(actual, cycle_hz)
    ideal_rise, ideal_fall = _transitions(ideal, planned_hz)
    length = min(len(light), math.ceil(2 * period_samples))
    points = np.arange(0, length, math.ceil(length / 640))
    return {
        **result,
        "planned_hz": planned_hz,
        "phase_deg": phase,
        "lag_ms": lag,
        "phase_step_ms": 1000 / rate,
        "signal_span": span,
        "modulation_depth_pct": depth,
        "planned_depth_pct": float(np.ptp(cycle) * 100 / 255),
        "planned_rise_ms": ideal_rise,
        "planned_fall_ms": ideal_fall,
        "rise_ms": rise,
        "fall_ms": fall,
        "waveform_rmse_pct": float(np.sqrt(np.mean((reference - light) ** 2)) * 100),
        "ramp_rmse_pct": ramp_error,
        "time_ms": (points * 1000.0 / rate).tolist(),
        "planned_trace": (reference[points] * 100).tolist(),
        "measured_trace": (light[points] * 100).tolist(),
    }


def analyze_waveform(
    path: Path,
    plan_path: Path,
    info: Row,
    refresh_hz: float,
    *,
    channel: str | None = None,
    active_low: bool = True,
    start_sample: int = 0,
    stop_sample: int | None = None,
    code_mask: int = 255,
    dark_level: float | None = None,
    white_level: float | None = None,
) -> Row:
    """Analyze a complete recorded waveform, anchored to the received condition code.

    Crossing times reflect the mean cycle's 10–90% ramps. Modulation depth is the
    observed 0.5th–99.5th percentile span as a percent of the independently measured
    dark–white calibration span. It is unavailable without both calibration levels.
    The trace error compares normalized trigger-referenced samples. Ramp error compares
    averaged cycles after correcting the wrapped phase lag to the nearest detector sample.
    """
    if not math.isfinite(refresh_hz) or refresh_hz <= 0:
        raise ValueError("Verify the measured refresh rate for waveform analysis.")
    cycle = _command(plan_path, info)
    planned = info["triggers"]
    starts = [t for t in planned if t["label"] == "condition_start"]
    codes = [t["code"] for t in planned]
    if len(starts) != 1 or codes.count(starts[0]["code"]) != 1:
        raise ValueError("A unique condition-start marker is required for waveform analysis.")
    if any(not 0 < code <= 255 or code & ~code_mask for code in codes):
        raise ValueError("Check that the code mask contains all planned trigger bits.")
    rate, values, received = read_waveform_with_codes(
        path,
        channel=channel,
        start_sample=start_sample,
        stop_sample=stop_sample,
        code_mask=code_mask,
    )
    markers = [sample for sample, code in received if code == starts[0]["code"]]
    if len(markers) != 1:
        raise ValueError("Select one run including exactly one received condition start.")
    onset = markers[0] - round(starts[0]["frame_index"] * rate / refresh_hz)
    begin = onset - start_sample
    end = begin + round(info["expected_frames"] * rate / refresh_hz)
    if begin < 0 or end > len(values):
        raise ValueError("Keep the condition start and the entire waveform in the recording.")
    warnings = []
    matches = [code for _, code in received] == codes
    if not matches:
        warnings.append("Received codes differ from the plan. Check run boundaries and triggers.")
    selection_stop = start_sample + len(values)
    raw = np.asarray(values[begin:end], dtype=float)
    del values
    metrics = _measure(cycle, raw, refresh_hz, rate, active_low, dark_level, white_level, warnings)
    return {
        "requested_hz": info["requested_base_hz"],
        "sample_rate_hz": rate,
        "start_sample": start_sample,
        "stop_sample": selection_stop,
        "condition_sample": markers[0],
        "code_mask": code_mask,
        "active_low": active_low,
        "dark_level": dark_level,
        "white_level": white_level,
        "trigger_count": len(received),
        "code_sequence_match": matches,
        "warnings": warnings,
        **metrics,
    }
