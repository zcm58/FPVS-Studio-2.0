"""Read BioSemi Status and optional same-clock analog data without resampling.

The classic BDF layout is described at https://www.biosemi.com/faq/file_format.htm.
Unlike Unicorn Recorder, Status is a stream of held 24-bit words. Only the selected
low 16 inputs matter. Only an explicitly selected detector uses physical scaling.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from math import isfinite
from os import SEEK_END
from pathlib import Path
from typing import BinaryIO


@dataclass(frozen=True, slots=True)
class StatusEvents:
    sample_rate_hz: float
    sample_count: int
    start_sample: int
    stop_sample: int
    triggers: list[tuple[int, int]]
    optical: list[tuple[int, str]]
    warnings: list[str]
    channel: str | None = None
    units: str | None = None
    sample_period_ms: Fraction | None = None

    def elapsed_ms(self, samples: int) -> float:
        """Round once, including when the BDF rate is a recurring decimal."""
        period = self.sample_period_ms
        if period is None:
            return 1000 * samples / self.sample_rate_hz
        return samples * period.numerator / period.denominator


@dataclass(slots=True)
class SignalCapture:
    """Bounded raw input for calibration and waveform analysis, without edge extraction."""

    limit: int
    values: list[float] = field(default_factory=list)
    keep_codes: bool = False

    def add(self, value: float) -> None:
        if len(self.values) >= self.limit:
            raise ValueError(f"Select a shorter recording of at most {self.limit:,} samples.")
        self.values.append(value)


class TransitionReader:
    """Count entries into nonzero codes and light transitions on one saved clock."""

    def __init__(self, start: int) -> None:
        self.start = start
        self.triggers: list[tuple[int, int]] = []
        self.optical: list[tuple[int, str]] = []
        self.warnings: list[str] = []
        self.code = 0
        self.light = False

    def append(self, sample: int, code: int, light: bool) -> None:
        if sample == self.start:
            if light or code:
                self.warnings.append("Active at selection start. Initial onsets may be clipped.")
        else:
            if code and code != self.code:
                self.triggers.append((sample, code))
            if light != self.light:
                self.optical.append((sample, "rising" if light else "falling"))
        self.code, self.light = code, light

    def finish(
        self,
        rate: float | Fraction,
        count: int,
        stop: int,
        *,
        channel: str | None = None,
        units: str | None = None,
        captured: bool = False,
    ) -> StatusEvents:
        if self.code or self.light:
            self.warnings.append("Active at selection end. Trailing pulses may be clipped.")
        if not self.triggers:
            self.warnings.append("No code entries. Check the line, masks and recording selection.")
        if not self.optical and not captured:
            state = "active" if self.light else "inactive"
            self.warnings.append(
                f"Detector stuck {state} or missing. Verify baseline and input wiring."
            )
        return StatusEvents(
            float(rate),
            count,
            self.start,
            stop,
            self.triggers,
            self.optical,
            self.warnings,
            channel,
            units,
            1000 / rate if isinstance(rate, Fraction) else None,
        )


@dataclass(frozen=True, slots=True)
class _Analog:
    offset: int
    units: str
    slope: int
    intercept: int
    denominator: int

    def level(self, block: bytes, index: int) -> float:
        # BDF signal samples are little-endian, signed 24-bit integers. Status is not.
        raw = int.from_bytes(block[index : index + 3], "little", signed=True)
        level = (raw * self.slope + self.intercept) / self.denominator
        if not isfinite(level):
            raise ValueError("Invalid BDF detector scale. Check the physical range.")
        return level


@dataclass(frozen=True, slots=True)
class _Layout:
    header_size: int
    record_size: int
    status_offset: int
    status_samples: int
    sample_rate_hz: Fraction
    sample_count: int
    analog: dict[str, _Analog]

    def block(self, stream: BinaryIO, record: int, offset: int, local: int, count: int) -> bytes:
        stream.seek(self.header_size + record * self.record_size + offset + local * 3)
        block = stream.read(count * 3)
        if len(block) != count * 3:
            raise ValueError("Truncated Status or detector channel while reading BDF.")
        return block


def _analog_signals(fields: bytes, counts: list[int], status: int) -> dict[str, _Analog]:
    """Only unambiguous, calibrated signals on the original Status grid are eligible."""
    n = len(counts)

    def column(start: int, index: int, width: int = 8) -> bytes:
        pos = start * n + index * width
        return fields[pos : pos + width].strip()

    labels = [column(0, i, 16).decode("latin-1") for i in range(n)]
    multiplicity = Counter(label.casefold() for label in labels)
    analog: dict[str, _Analog] = {}
    offset = 0
    for i, label in enumerate(labels):
        pos = offset
        offset += 3 * counts[i]
        if (
            not label
            or multiplicity[label.casefold()] != 1
            or counts[i] != counts[status]
            or label.casefold() in {"status", "bdf annotations", "edf annotations"}
        ):
            continue
        try:
            lo, hi = float(column(104, i)), float(column(112, i))
            dmin, dmax = int(column(120, i)), int(column(128, i))
        except ValueError:
            continue
        if not (-8388608 <= dmin < dmax <= 8388607) or hi == lo or not isfinite(hi - lo):
            continue
        # Keep the decimal header calibration exact until the final conversion.
        # An intermediate float offset can put a sample just below its threshold.
        low = Fraction(str(lo))
        gain = (Fraction(str(hi)) - low) / (dmax - dmin)
        slope = gain.numerator * low.denominator
        intercept = low.numerator * gain.denominator - dmin * slope
        analog[label] = _Analog(
            pos,
            column(96, i).decode("latin-1"),
            slope,
            intercept,
            gain.denominator * low.denominator,
        )
    return analog


def _check_record_clock(
    stream: BinaryIO, layout: _Layout, timing: list[tuple[int, int]], duration: Fraction,
) -> None:
    """Check only annotation channels, before treating BDF+C as one sample grid."""
    expected = None
    for record in range(layout.sample_count // layout.status_samples):
        for index, (offset, count) in enumerate(timing):
            data = layout.block(stream, record, offset, 0, count)
            if not data.endswith(b"\0"):
                raise ValueError("Unterminated BDF+ annotations.")
            if index == 0:
                # The first empty annotation timestamps the record (EDF+ section 2.2.4).
                clock = re.match(rb"([+-]\d+(?:\.\d+)?)\x14\x14", data)
                if clock is None:
                    raise ValueError("Missing or invalid BDF+ record timestamp.")
                onset = Fraction(clock[1].decode("ascii"))
                if expected is None:
                    if not 0 <= onset < 1:
                        raise ValueError("First BDF+ record must start within the first second.")
                elif onset != expected:
                    raise ValueError(f"BDF+ record {record + 1} is not contiguous.")
                expected = onset + duration
            if re.search(rb"\x14\s*bad_acq_skip", data, re.IGNORECASE):
                raise ValueError("BDF+ BAD_ACQ_SKIP indicates missing samples.")


def _layout(
    stream: BinaryIO, *, with_analog: bool = False, header_only: bool = False,
) -> _Layout:
    header = stream.read(256)
    if len(header) != 256 or header[:8] != b"\xffBIOSEMI":
        raise ValueError("Expected a complete 24-bit BioSemi BDF header.")
    variant = header[192:236].strip()
    if variant not in {b"24BIT", b"BDF+C"}:
        raise ValueError("Use a continuous BioSemi BDF. Discontinuous BDF+D is unsupported.")
    try:
        size, records = int(header[184:192]), int(header[236:244])
        seconds, channels = float(header[244:252]), int(header[252:256])
    except ValueError as exc:
        raise ValueError("Malformed BDF header fields.") from exc
    if channels < 1 or size != (channels + 1) * 256:
        raise ValueError("Incorrect BDF channel count or header size.")
    if not isfinite(seconds) or seconds <= 0 or records < -1:
        raise ValueError("Invalid BDF record duration or count.")
    fields = stream.read(size - 256)
    if len(fields) != size - 256:
        raise ValueError("Truncated BDF channel descriptors.")
    labels = [fields[i : i + 16].strip().lower() for i in range(0, channels * 16, 16)]
    if labels.count(b"status") != 1:
        raise ValueError("Select a BDF containing exactly one raw Status channel.")
    status = labels.index(b"status")
    try:
        counts = [int(fields[i : i + 8]) for i in range(216 * channels, 224 * channels, 8)]
    except ValueError as exc:
        raise ValueError("Malformed BDF channel sample count.") from exc
    hz = counts[status] / seconds
    if min(counts) <= 0 or not isfinite(hz) or hz <= 0:
        raise ValueError("Invalid BDF channel samples or Status sample rate.")
    record_size = sum(counts) * 3
    whole, tail = divmod(stream.seek(0, SEEK_END) - size, record_size)
    if tail or not whole or records not in {-1, whole}:
        raise ValueError("Truncated or inconsistent BDF records. Use a finalized continuous file.")
    duration = Fraction(header[244:252].decode("ascii").strip())
    layout = _Layout(
        size,
        record_size,
        3 * sum(counts[:status]),
        counts[status],
        counts[status] / duration,
        whole * counts[status],
        _analog_signals(fields, counts, status) if with_analog else {},
    )
    timing = [
        (3 * sum(counts[:i]), counts[i])
        for i, label in enumerate(labels) if label in {b"bdf annotations", b"edf annotations"}
    ]
    if bool(timing) != (variant == b"BDF+C"):
        raise ValueError("BDF+ format and annotation channels disagree.")
    if timing and not header_only:
        if record_size > 15 * 1024 * 1024:
            raise ValueError("BDF+ record exceeds the 15 MiB format limit.")
        _check_record_clock(stream, layout, timing, duration)
    return layout


def analog_channels(path: Path) -> list[str]:
    """Read eligible channel labels from the header only. Selection stays explicit."""
    with path.open("rb") as stream:
        return list(_layout(stream, with_analog=True, header_only=True).analog)


def read_status(
    path: Path,
    *,
    start_sample: int = 0,
    stop_sample: int | None = None,
    code_mask: int = 0x00FF,
    detector_mask: int = 0x0400,
    active_low: bool = True,
    channel: str | None = None,
    detector_threshold: float | None = None,
    capture: SignalCapture | None = None,
) -> StatusEvents:
    """Extract absolute zero-based events within one half-open sample selection."""
    if channel is not None:
        if capture is None and (detector_threshold is None or not isfinite(detector_threshold)):
            raise ValueError("Set a finite detector threshold in the chosen BDF channel’s units.")
    elif detector_threshold is not None:
        raise ValueError("Use a detector threshold only for an analog detector CSV or BDF channel.")
    if not 0 < code_mask <= 0xFFFF or (channel is None and not 0 < detector_mask <= 0xFFFF):
        raise ValueError("Use nonzero masks within the 16 BioSemi trigger inputs.")
    if channel is None and (code_mask & detector_mask or detector_mask.bit_count() != 1):
        raise ValueError("Choose disjoint code inputs and exactly one detector bit.")
    reader = TransitionReader(start_sample)
    with path.open("rb") as stream:
        info = _layout(stream, with_analog=channel is not None)
        if channel is not None:
            channel = next(
                (key for key in info.analog if key.casefold() == channel.casefold()), channel
            )
        signal = info.analog.get(channel) if channel is not None else None
        if channel is not None and signal is None:
            raise ValueError(
                "Select a unique analog BDF channel with valid scaling and the same sample "
                "rate as Status. Check the channel name."
            )
        stop = info.sample_count if stop_sample is None else stop_sample
        if not 0 <= start_sample < stop <= info.sample_count or stop - start_sample < 2:
            raise ValueError(f"Select at least two Status samples within [0, {info.sample_count}).")
        pos = start_sample
        # A selection may begin in the initial START EPOCH pulse. A later
        # rising edge denotes a pause of unknown duration, even across records.
        previous_epoch = True
        while pos < stop:
            record, local = divmod(pos, info.status_samples)
            count = min(stop - pos, info.status_samples - local, 65536)
            block = info.block(stream, record, info.status_offset, local, count)
            sensor = info.block(stream, record, signal.offset, local, count) if signal else b""
            for i in range(0, len(block), 3):
                epoch = bool(block[i + 2] & 1)
                if epoch and not previous_epoch:
                    raise ValueError(
                        f"New BioSemi epoch at sample {pos}. Select a continuous interval."
                    )
                previous_epoch = epoch
                word = block[i] | block[i + 1] << 8
                code = word & code_mask
                if capture is not None:
                    capture.add(signal.level(sensor, i) if signal else word)
                    if capture.keep_codes:
                        reader.append(pos, code, False)
                elif signal is not None and detector_threshold is not None:
                    value = signal.level(sensor, i)
                    bright = (
                        value <= detector_threshold if active_low else value >= detector_threshold
                    )
                    reader.append(pos, code, bright)
                else:
                    reader.append(pos, code, bool(word & detector_mask) != active_low)
                pos += 1
    return reader.finish(
        info.sample_rate_hz,
        info.sample_count,
        stop,
        channel=channel,
        units=signal.units if signal else None,
        captured=capture is not None,
    )
