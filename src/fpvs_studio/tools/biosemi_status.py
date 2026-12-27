"""Read BioSemi Status transitions without calibration, filtering or resampling.

The classic BDF layout is described at https://www.biosemi.com/faq/file_format.htm.
Unlike Unicorn Recorder, Status is a stream of held 24-bit words. Only the selected
low 16 inputs matter. No EEG, text identifiers or physical calibration are needed.
"""

from __future__ import annotations

from dataclasses import dataclass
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

    def finish(self, rate: float, count: int, stop: int) -> StatusEvents:
        if self.code or self.light:
            self.warnings.append("Active at selection end. Trailing pulses may be clipped.")
        if not self.triggers:
            self.warnings.append("No code entries. Check the line, masks and recording selection.")
        if not self.optical:
            state = "active" if self.light else "inactive"
            self.warnings.append(
                f"Detector stuck {state} or missing. Verify baseline and input wiring."
            )
        return StatusEvents(
            rate, count, self.start, stop, self.triggers, self.optical, self.warnings
        )


@dataclass(frozen=True, slots=True)
class _Layout:
    header_size: int
    record_size: int
    status_offset: int
    status_samples: int
    sample_rate_hz: float
    sample_count: int


def _layout(stream: BinaryIO) -> _Layout:
    header = stream.read(256)
    if len(header) != 256 or header[:8] != b"\xffBIOSEMI":
        raise ValueError("Expected a complete 24-bit BioSemi BDF header.")
    if header[192:236].strip() not in {b"24BIT", b"BDF+C"}:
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
    return _Layout(
        size, record_size, 3 * sum(counts[:status]), counts[status], hz, whole * counts[status]
    )


def read_status(
    path: Path,
    *,
    start_sample: int = 0,
    stop_sample: int | None = None,
    code_mask: int = 0x00FF,
    detector_mask: int = 0x0400,
    active_low: bool = True,
) -> StatusEvents:
    """Extract absolute zero-based events within one half-open sample selection."""
    if not 0 < code_mask <= 0xFFFF or not 0 < detector_mask <= 0xFFFF:
        raise ValueError("Use nonzero masks within the 16 BioSemi trigger inputs.")
    if code_mask & detector_mask or detector_mask.bit_count() != 1:
        raise ValueError("Choose disjoint code inputs and exactly one detector bit.")
    reader = TransitionReader(start_sample)
    with path.open("rb") as stream:
        info = _layout(stream)
        stop = info.sample_count if stop_sample is None else stop_sample
        if not 0 <= start_sample < stop <= info.sample_count or stop - start_sample < 2:
            raise ValueError(f"Select at least two Status samples within [0, {info.sample_count}).")
        pos = start_sample
        while pos < stop:
            record, local = divmod(pos, info.status_samples)
            count = min(stop - pos, info.status_samples - local, 65536)
            stream.seek(
                info.header_size + record * info.record_size + info.status_offset + local * 3
            )
            block = stream.read(count * 3)
            if len(block) != count * 3:
                raise ValueError("Truncated Status channel while reading BDF.")
            for i in range(0, len(block), 3):
                word = block[i] | block[i + 1] << 8
                code = word & code_mask
                light = bool(word & detector_mask) != active_low
                reader.append(pos, code, light)
                pos += 1
    return reader.finish(info.sample_rate_hz, info.sample_count, stop)
